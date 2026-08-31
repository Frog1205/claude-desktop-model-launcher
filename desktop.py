# -*- coding: utf-8 -*-
"""桌面端控制：环境变量解析（winreg 实时读）、进程查杀（路径前缀过滤）、带 env 启动、存活探测。

安全铁律：
- 击杀一律按 ExecutablePath 前缀 ``AnthropicClaude\\*`` 过滤，绝不用 ``taskkill /IM claude.exe``
  （CLI 的 npm claude.exe 同名，会误杀）。
- 启动永远用根 stub（claude.exe → Update.exe → 最新 app-x.y.z），不写死版本号。
- 环境变量只通过 ``Popen(env=...)`` 传给子进程，绝不 setx / 改注册表 / 写 shell 配置。
"""
import base64
import json
import logging
import os
import shutil
import subprocess
import time
import uuid
import winreg
from pathlib import Path

import core
from core import ANTHROPIC_ENV_VARS, mask_key

log = logging.getLogger(__name__)

DESKTOP_ROOT = Path(os.environ.get("LOCALAPPDATA", "")) / "AnthropicClaude"
DESKTOP_STUB = DESKTOP_ROOT / "claude.exe"

CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0x08000000

# ---------------------------------------------------------------------------
# 3p 受管配置库（configLibrary）—— 桌面端推理端点的真正来源
# ---------------------------------------------------------------------------
# 事实（app.asar 1.40609.0 反查 + 运行时 main.log 双重证实）：
# - 3p 版桌面端的推理后端由 %LOCALAPPDATA%\Claude-3p\configLibrary\_meta.json 的
#   appliedId 指向的条目文件决定（inferenceGatewayBaseUrl / inferenceGatewayApiKey）。
#   每次启动日志 "Credentials loaded from managed config" + "inference apiHost=..."
#   即其证据；实测注入 ANTHROPIC_BASE_URL=minimax 后 apiHost 仍是 openai-next。
# - ANTHROPIC_BASE_URL / ANTHROPIC_AUTH_TOKEN 环境变量对推理路径无效（app 内部会
#   覆盖重写），所以切换后端必须改写这里的受管配置，env 注入只是兜底。
# - 官方 claude.ai = 条目 {"inferenceProvider": "anthropic"}（交互式 OAuth 登录）。
# - 条目 id 形如 00000000-0000-4000-8000-000000XXXXXX，_meta.json 的 appliedId
#   决定生效条目；桌面端运行时独占配置库，必须「杀进程 → 改写 → 启动」严格按序。

GATEWAY_DIR = Path(os.environ.get("LOCALAPPDATA", "")) / "Claude-3p" / "configLibrary"
GATEWAY_META = GATEWAY_DIR / "_meta.json"

# 各预设网关是否支持 /v1/models 模型发现（实测：MiniMax 支持；DeepSeek 404 不支持）。
# 不支持的走写死模型列表 inferenceModels；客户端会校验剔除不认识的名字（见运行时日志），
# 最终可用性以实测为准。
# 哪些预设走 /v1/models 模型发现。注意：客户端对发现结果同样按 Anthropic 命名过滤
# （实测 MiniMax 的 /v1/models 返回 8 个模型被全部判为 0 usable → 选择器为空），
# 所以厂商模型名（含 minimax/deepseek/qwen 等词）一律无效，只有支持路由名的网关
# 能走 discovery=False + GATEWAY_ROUTE_MODELS 这条路。
GATEWAY_DISCOVERY = {
    "minimax": False,
    "deepseek": False,
    "openai-next": False,
    "glm": False,
    "qwen-coding-plan": False,
    "qwen-bailian": False,
    "custom": False,
}

# 客户端只接受 Anthropic 风格命名（"Name routes to match the underlying model"），
# 由网关按名字路由到真实模型。实测：
# - DeepSeek：claude-opus-4-6 → v4-pro；claude-sonnet-4-6 / claude-haiku-4-5 → v4-flash
# - MiniMax：任意 claude-* 名 → 统一 MiniMax-M3
# GLM/千问的网关是否接受 claude-* 路由名未经实测（本机无 key）；若网关不接受，
# 该预设在本 3p 桌面端上不可用（CLI 启动器不受此限制）。
GATEWAY_ROUTE_MODELS = {
    "deepseek": {
        "opus": "claude-opus-4-6",
        "sonnet": "claude-sonnet-4-6",
        "haiku": "claude-haiku-4-5",
        "main": "claude-sonnet-4-6",
    },
    "minimax": {
        "opus": "claude-opus-4-6",
        "sonnet": "claude-sonnet-4-6",
        "haiku": "claude-haiku-4-5",
        "main": "claude-sonnet-4-6",
    },
}


def gateway_available() -> bool:
    """本机是否为 3p 桌面端（存在 configLibrary）。1p 官方版无此目录。"""
    return GATEWAY_META.exists()


def _gw_write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _new_gateway_id() -> str:
    """沿用现有条目 id 的样式：00000000-0000-4000-8000- + 12 位十六进制。"""
    return "00000000-0000-4000-8000-" + uuid.uuid4().hex[-12:]


def _read_gateway_meta() -> dict:
    try:
        with open(GATEWAY_META, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def _read_gateway_entry(entry_id: str) -> dict:
    if not entry_id:
        return {}
    try:
        with open(GATEWAY_DIR / f"{entry_id}.json", "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def _backup_gateway_library() -> str:
    """首次改写前把整个受管配置库备份到项目 config/backups/gateway-original/。"""
    backup_root = core.CONFIG_DIR / "backups" / "gateway-original"
    marker = backup_root / "_meta.json"
    if not marker.exists():
        backup_root.mkdir(parents=True, exist_ok=True)
        for f in GATEWAY_DIR.glob("*.json"):
            try:
                shutil.copy2(f, backup_root / f.name)
            except OSError as e:
                log.warning("备份受管配置失败: %s", e)
    return str(backup_root)


def _apply_gateway_entry(entry_id: str, name: str):
    """把 _meta.json 的 appliedId 指向指定条目。返回 (ok, message)。"""
    meta = _read_gateway_meta()
    if not meta:
        meta = {"appliedId": "", "entries": []}
    entries = [e for e in meta.get("entries", []) if isinstance(e, dict) and e.get("id")]
    if not any(e["id"] == entry_id for e in entries):
        entries.append({"id": entry_id, "name": name})
    else:
        for e in entries:
            if e["id"] == entry_id:
                e["name"] = name
    meta["entries"] = entries
    meta["appliedId"] = entry_id
    _gw_write_json(GATEWAY_META, meta)
    return True, f"受管配置已切换（appliedId={entry_id}, name={name}）"


def _build_inference_models(profile: dict) -> list:
    """生成 inferenceModels（按 Opus/Sonnet/Haiku/主模型槽位）。

    客户端加载时会剔除非 Anthropic 命名的模型（main.log 会出现 "was removed
    from the list"），因此不支持 /v1/models 发现的网关必须用 Anthropic 风格
    路由名（GATEWAY_ROUTE_MODELS），由网关端路由到真实模型。
    """
    preset = profile.get("preset") or "custom"
    routes = GATEWAY_ROUTE_MODELS.get(preset) or {}
    slots = [
        ("opusModel", "opus", routes.get("opus")),
        ("sonnetModel", "sonnet", routes.get("sonnet")),
        ("haikuModel", "haiku", routes.get("haiku")),
    ]
    seen = set()
    out = []
    for field, tier, route in slots:
        name = route or (profile.get(field) or "").strip()
        if name and name not in seen:
            seen.add(name)
            out.append({"name": name, "anthropicFamilyTier": tier})
    main = routes.get("main") or (profile.get("model") or "").strip()
    if main and main not in seen:
        out.append({"name": main, "anthropicFamilyTier": "sonnet"})
    return out


def _write_gateway_entry_file(profile: dict, key: str) -> str:
    """生成/更新第三方 profile 的受管配置条目并落盘，返回条目 id。"""
    meta = _read_gateway_meta()
    # 复用现有 gateway 条目的非推理字段（chatTabEnabled 等），没有则用默认值
    base = {}
    for e in meta.get("entries", []):
        cand = _read_gateway_entry(e.get("id"))
        if cand.get("inferenceProvider") == "gateway":
            base = cand
            break
    base = {k: v for k, v in base.items()
            if k not in ("inferenceGatewayBaseUrl", "inferenceGatewayApiKey",
                         "modelDiscoveryEnabled", "inferenceModels",
                         "inferenceProvider", "inferenceCredentialKind",
                         "inferenceGatewayAuthScheme")}
    base.setdefault("chatTabEnabled", True)
    base.setdefault("autoModeEnabled", True)
    base.setdefault("coworkEgressAllowedHosts", ["*"])

    preset = profile.get("preset") or "custom"
    entry = dict(base)
    entry.update({
        "inferenceGatewayBaseUrl": str(profile.get("baseUrl") or "").strip(),
        "inferenceGatewayApiKey": key,
        "modelDiscoveryEnabled": GATEWAY_DISCOVERY.get(preset, False),
        "inferenceModels": _build_inference_models(profile),
        "inferenceProvider": "gateway",
        "inferenceCredentialKind": "static",
    })

    # 条目 id 复用策略：state.json 映射 > 同 baseUrl 的旧条目 > 新建
    state = core.load_state()
    mapping = state.get("gatewayEntries") or {}
    entry_id = mapping.get(profile["id"])
    if not entry_id or not _read_gateway_entry(entry_id):
        entry_id = None
    if not entry_id:
        for e in meta.get("entries", []):
            cand = _read_gateway_entry(e.get("id"))
            if (cand.get("inferenceProvider") == "gateway"
                    and cand.get("inferenceGatewayBaseUrl") == entry["inferenceGatewayBaseUrl"]):
                entry_id = e["id"]
                break
        else:
            entry_id = _new_gateway_id()
    _gw_write_json(GATEWAY_DIR / f"{entry_id}.json", entry)
    if mapping.get(profile["id"]) != entry_id:
        mapping[profile["id"]] = entry_id
        state["gatewayEntries"] = mapping
        core.save_state(state)
    return entry_id


def write_gateway_for_profile(profile: dict, key: str):
    """把桌面端受管配置切换为第三方 profile。返回 (ok, message)。"""
    try:
        _backup_gateway_library()
        if not (profile.get("baseUrl") or "").strip():
            return False, "profile 缺少 baseUrl，无法写入受管配置"
        entry_id = _write_gateway_entry_file(profile, key)
        return _apply_gateway_entry(entry_id, str(profile.get("name") or "未命名"))
    except OSError as e:
        log.error("写入受管配置失败: %s", e)
        return False, f"写入受管配置失败: {e}"


def write_gateway_official():
    """把桌面端受管配置切换为官方 claude.ai（交互式 OAuth 登录）。"""
    try:
        _backup_gateway_library()
        meta = _read_gateway_meta()
        entry_id = None
        for e in meta.get("entries", []):
            cand = _read_gateway_entry(e.get("id"))
            if cand.get("inferenceProvider") == "anthropic":
                entry_id = e["id"]
                break
        if not entry_id:
            entry_id = _new_gateway_id()
            _gw_write_json(GATEWAY_DIR / f"{entry_id}.json",
                           {"inferenceProvider": "anthropic"})
        return _apply_gateway_entry(entry_id, "Claude API")
    except OSError as e:
        log.error("写入官方受管配置失败: %s", e)
        return False, f"写入官方受管配置失败: {e}"


# profile 字段 → 桌面端环境变量的映射（AUTH_TOKEN 单独解析）
_FIELD_FOR_VAR = {
    "ANTHROPIC_BASE_URL": "baseUrl",
    "ANTHROPIC_MODEL": "model",
    "ANTHROPIC_DEFAULT_OPUS_MODEL": "opusModel",
    "ANTHROPIC_DEFAULT_SONNET_MODEL": "sonnetModel",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL": "haikuModel",
    "CLAUDE_CODE_SUBAGENT_MODEL": "subagentModel",
}


# ---------------------------------------------------------------------------
# 环境变量解析
# ---------------------------------------------------------------------------

def _read_reg(root, subkey, name):
    try:
        with winreg.OpenKey(root, subkey) as k:
            value, value_type = winreg.QueryValueEx(k, name)
        if value_type == winreg.REG_EXPAND_SZ:
            value = winreg.ExpandEnvironmentStrings(value)
        return str(value)
    except FileNotFoundError:
        return None


def resolve_env_var(name: str):
    """实时读取环境变量：HKCU → HKLM → 当前进程。返回 (value, scope)。

    用 winreg 而不是 os.environ 快照：用户刚 setx 完无需重启 GUI 也能读到。
    """
    value = _read_reg(winreg.HKEY_CURRENT_USER, "Environment", name)
    if value is not None:
        return value, "用户级环境变量"
    value = _read_reg(
        winreg.HKEY_LOCAL_MACHINE,
        r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment", name)
    if value is not None:
        return value, "系统级环境变量"
    if name in os.environ:
        return os.environ[name], "当前进程"
    return None, None


def resolve_profile_key(profile: dict):
    """解析 profile 的 key：环境变量名优先，其次明文。返回 (key, preview, error)。"""
    if profile.get("authTokenEnvVar"):
        value, _scope = resolve_env_var(profile["authTokenEnvVar"])
        if value:
            return value, mask_key(value), None
        return None, "", (
            f"环境变量 {profile['authTokenEnvVar']} 不存在。"
            "请在 Windows 系统设置中创建该变量（setx），或在编辑区改用明文 key")
    if profile.get("authTokenLiteral"):
        return profile["authTokenLiteral"], mask_key(profile["authTokenLiteral"]), None
    return None, "", "未配置 key：请填写 key 的环境变量名，或启用明文 key"


# ---------------------------------------------------------------------------
# 进程查找 / 击杀（PowerShell Get-CimInstance，路径前缀过滤）
# ---------------------------------------------------------------------------

def _run_ps(script: str, timeout: int = 60):
    """用 -EncodedCommand 执行 PowerShell（免引号转义），返回 (stdout, stderr)。"""
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive",
             "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
            capture_output=True, timeout=timeout, creationflags=CREATE_NO_WINDOW)
    except FileNotFoundError:
        log.error("找不到 powershell.exe")
        return None, None
    except subprocess.TimeoutExpired:
        log.error("PowerShell 执行超时（%ss）", timeout)
        return None, None
    out = proc.stdout.decode("utf-8", errors="replace")
    err = proc.stderr.decode("utf-8", errors="replace")
    if proc.returncode != 0:
        log.warning("PowerShell rc=%s stderr=%s", proc.returncode, err.strip()[:200])
    return out, err


def find_desktop_processes() -> list:
    """查找桌面端进程（按 ExecutablePath 前缀）。返回 [{"pid": int, "path": str}]。"""
    prefix = str(DESKTOP_ROOT).replace("'", "''")
    script = (
        "$ErrorActionPreference='SilentlyContinue'\n"
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8\n"
        "$procs = @(Get-CimInstance Win32_Process -Filter \"Name='claude.exe'\""
        " | Where-Object { $_.ExecutablePath -like '" + prefix + "\\*' }"
        " | Select-Object ProcessId, ExecutablePath)\n"
        "$procs | ConvertTo-Json -Compress\n"
    )
    out, _err = _run_ps(script)
    if out is None or not out.strip():
        # WMI 在进程消亡瞬间可能返回空，属正常瞬时状态，静默视为无进程
        return []
    try:
        data = json.loads(out.strip())
    except json.JSONDecodeError:
        log.warning("解析进程列表失败: %s", out[:200])
        return []
    if isinstance(data, dict):
        data = [data]
    result = []
    for p in data:
        try:
            result.append({"pid": int(p["ProcessId"]), "path": p.get("ExecutablePath") or ""})
        except (KeyError, TypeError, ValueError):
            continue
    return result


def running_app_dir() -> str:
    """当前运行中的 app 版本目录名（如 app-1.40609.0）；未运行返回 None。"""
    for p in find_desktop_processes():
        name = Path(p["path"]).parent.name
        if name.startswith("app-"):
            return name
    return None


def _wait_gone(pids: set, seconds: float) -> bool:
    deadline = time.time() + seconds
    while time.time() < deadline:
        remaining = {p["pid"] for p in find_desktop_processes()} & pids
        if not remaining:
            return True
        time.sleep(0.5)
    return False


def kill_desktop():
    """关闭桌面端。返回 (ok, message)。"""
    procs = find_desktop_processes()
    if not procs:
        return True, "桌面端未在运行"
    pids = {p["pid"] for p in procs}
    log.info("关闭桌面端：%d 个进程（PID %s）", len(pids), ", ".join(str(p) for p in sorted(pids)))
    _run_ps(
        "$ErrorActionPreference='SilentlyContinue'\n"
        f"Stop-Process -Id {','.join(str(p) for p in pids)} -Force\n"
    )
    if _wait_gone(pids, 8):
        return True, f"已关闭 {len(pids)} 个桌面端进程"
    log.warning("Stop-Process 后仍有存活，降级 taskkill /F /T")
    for pid in pids:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(pid)],
            capture_output=True, creationflags=CREATE_NO_WINDOW)
    if _wait_gone(pids, 3):
        return True, "taskkill 兜底关闭成功"
    return False, "仍有桌面端进程存活，请手动关闭 Claude Desktop 后重试"


# ---------------------------------------------------------------------------
# 启动
# ---------------------------------------------------------------------------

def build_child_env(profile: dict) -> dict:
    """构造子进程 env。先剔除全部 ANTHROPIC_*（防继承脏变量），再按 profile 注入。"""
    env = {k: v for k, v in os.environ.items() if k not in ANTHROPIC_ENV_VARS}
    if profile.get("official"):
        return env
    for var, field in _FIELD_FOR_VAR.items():
        value = profile.get(field)
        if value:
            env[var] = str(value)
    for k, v in (profile.get("extraEnv") or {}).items():
        if v:
            env[str(k)] = str(v)
    return env


def launch_desktop(profile: dict):
    """带 profile 环境变量启动桌面端。返回 (ok, message)。

    要求调用方已先 kill_desktop()（Squirrel 单实例：旧进程活着时新 env 不生效）。
    """
    if not DESKTOP_STUB.exists():
        return False, f"找不到 Claude Desktop 启动器: {DESKTOP_STUB}"
    env = build_child_env(profile)
    if profile.get("official"):
        log.info("以官方模式启动桌面端（不注入任何环境变量）")
    else:
        key, preview, err = resolve_profile_key(profile)
        if err:
            return False, err
        env["ANTHROPIC_AUTH_TOKEN"] = key
        log.info("启动桌面端: profile=%s baseUrl=%s key=%s",
                 profile.get("name"), profile.get("baseUrl"), preview)
    try:
        subprocess.Popen(
            [str(DESKTOP_STUB)], cwd=str(DESKTOP_ROOT), env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        log.error("启动失败: %s", e)
        return False, f"启动失败: {e}"
    deadline = time.time() + 10
    while time.time() < deadline:
        if find_desktop_processes():
            app_dir = running_app_dir()
            return True, f"桌面端已启动（{app_dir or '版本目录探测中'}）"
        time.sleep(0.5)
    return False, "启动超时：10s 内未检测到桌面端进程"
