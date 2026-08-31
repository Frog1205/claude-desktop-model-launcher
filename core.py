# -*- coding: utf-8 -*-
"""Claude Desktop 模型启动器 —— 核心模块：厂商预设、配置存储、key 脱敏、日志。

与 Claude Code CLI 启动器体系（~/.claude/claude-*.sh 等）完全隔离：
本模块只在项目目录内读写 config/ 与 logs/，绝不触碰 shell 配置与系统环境变量。
"""
import json
import logging
import os
import shutil
import sys
import threading
import uuid
from collections import deque
from datetime import datetime
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
CONFIG_DIR = PROJECT_DIR / "config"
LOGS_DIR = PROJECT_DIR / "logs"
PROFILES_PATH = CONFIG_DIR / "profiles.json"
STATE_PATH = CONFIG_DIR / "state.json"
INDEX_HTML = PROJECT_DIR / "web" / "index.html"

APP_NAME = "claude-desktop-model-launcher"
APP_VERSION = "1.0.0"
DEFAULT_PORT = 8765

# 官方模式 profile 固定 id，禁止删除、禁止新建第二个官方 profile
OFFICIAL_PROFILE_ID = "official"

# Claude Desktop 启动时会读取的环境变量。
# 官方模式必须把这些全部从子进程 env 中剔除（防止 GUI 从 ds 等 shell 启动时继承脏变量）；
# 第三方模式下也先全部剔除，再按 profile 逐项注入，避免未配置的槽位泄漏继承值。
ANTHROPIC_ENV_VARS = (
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_MODEL",
    "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL",
    "ANTHROPIC_SMALL_FAST_MODEL",
    "CLAUDE_CODE_SUBAGENT_MODEL",
)

# 内置厂商预设。端点/模型以本机实测脚本为准（skill 文档已出现偏差，如 glm-5.1 → 5.2）。
# key 以「Windows 用户级环境变量名」引用，不存明文；建议名未设置的厂商首次检测时会引导用户 setx。
PRESETS = {
    "official": {
        "name": "官方 claude.ai",
        "official": True,
    },
    "deepseek": {
        "name": "DeepSeek",
        "baseUrl": "https://api.deepseek.com/anthropic",
        "authTokenEnvVar": "DEEPSEEK_API_KEY",
        "model": "deepseek-v4-pro",
        "opusModel": "deepseek-v4-pro",
        "sonnetModel": "deepseek-v4-pro",
        "haikuModel": "deepseek-v4-flash",
        "subagentModel": "deepseek-v4-pro",
    },
    "openai-next": {
        "name": "OpenAI-Next",
        "baseUrl": "https://api.openai-next.com",
        "authTokenEnvVar": "OPENDEV_API_KEY",
        "model": "claude-sonnet-4-6",
        "opusModel": "claude-opus-4-6",
        "sonnetModel": "claude-sonnet-4-6",
        "haikuModel": "claude-haiku-4-5",
        "subagentModel": "claude-sonnet-4-6",
    },
    "glm": {
        "name": "GLM (z.ai)",
        "baseUrl": "https://api.z.ai/api/anthropic",
        "authTokenEnvVar": "ZAI_API_KEY",
        "model": "glm-5.2",
        "opusModel": "glm-5.2",
        "sonnetModel": "glm-5.2",
        "haikuModel": "glm-5.2",
        "subagentModel": "glm-5.2",
    },
    "minimax": {
        "name": "MiniMax",
        "baseUrl": "https://api.minimaxi.com/anthropic",
        "authTokenEnvVar": "MINIMAX_API_KEY",
        "model": "MiniMax-M3[1m]",
        "opusModel": "MiniMax-M3[1m]",
        "sonnetModel": "MiniMax-M3[1m]",
        "haikuModel": "MiniMax-M3[1m]",
        "subagentModel": "MiniMax-M3[1m]",
    },
    "qwen-coding-plan": {
        "name": "通义千问 Coding Plan",
        "baseUrl": "https://coding.dashscope.aliyuncs.com/apps/anthropic",
        "authTokenEnvVar": "DASHSCOPE_API_KEY",
        "model": "qwen3.6-plus",
        "opusModel": "qwen3.6-plus",
        "sonnetModel": "qwen3.6-plus",
        "haikuModel": "qwen3-coder-next",
        "subagentModel": "qwen3.6-plus",
    },
    "qwen-bailian": {
        "name": "通义千问（百炼按量）",
        "baseUrl": "https://dashscope.aliyuncs.com/apps/anthropic",
        "authTokenEnvVar": "DASHSCOPE_API_KEY",
        "model": "qwen3.6-plus",
        "opusModel": "qwen3.6-plus",
        "sonnetModel": "qwen3.6-plus",
        "haikuModel": "qwen3-coder-next",
        "subagentModel": "qwen3.6-plus",
    },
    "custom": {
        "name": "自定义",
        "baseUrl": "",
        "authTokenEnvVar": "",
    },
}

# 首次运行时的种子 profile（openai-next 额度已耗尽，默认停用）
SEED_PRESETS = ["official", "deepseek", "openai-next", "glm", "minimax", "qwen-coding-plan"]
SEED_DISABLED = {"openai-next"}

_store_lock = threading.Lock()


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def new_profile_id() -> str:
    return uuid.uuid4().hex[:8]


def mask_key(key: str) -> str:
    """key 脱敏：只展示前 6 位。全量 key 永不出后端、永不下发前端。"""
    if not key:
        return ""
    if len(key) <= 8:
        return "****"
    return key[:6] + "***"


def _atomic_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    bak = path.with_suffix(path.suffix + ".bak")
    if path.exists():
        try:
            shutil.copy2(path, bak)
        except OSError:
            pass
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _load_json(path: Path, default: dict) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except (json.JSONDecodeError, OSError) as e:
        logging.getLogger(__name__).error("配置损坏 %s: %s，尝试 .bak 恢复", path, e)
        try:
            with open(path.with_suffix(path.suffix + ".bak"), "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError):
            return default


def _profile_from_preset(preset_key: str) -> dict:
    preset = PRESETS[preset_key]
    prof = {
        "id": OFFICIAL_PROFILE_ID if preset.get("official") else new_profile_id(),
        "name": preset.get("name", "未命名"),
        "enabled": True,
        "preset": preset_key,
        "createdAt": now_iso(),
        "updatedAt": now_iso(),
    }
    if preset.get("official"):
        prof["official"] = True
    else:
        prof.update({
            "baseUrl": preset.get("baseUrl", ""),
            "authTokenEnvVar": preset.get("authTokenEnvVar", ""),
            "authTokenLiteral": "",
            "model": preset.get("model", ""),
            "opusModel": preset.get("opusModel", ""),
            "sonnetModel": preset.get("sonnetModel", ""),
            "haikuModel": preset.get("haikuModel", ""),
            "subagentModel": preset.get("subagentModel", ""),
            "extraEnv": {},
        })
    return prof


def load_profiles() -> dict:
    """读取 profiles.json；文件不存在时用内置预设做种子。"""
    with _store_lock:
        default = {"version": 1, "lastProfile": None, "profiles": []}
        store = _load_json(PROFILES_PATH, default)
        if not store.get("profiles"):
            store["profiles"] = []
            for key in SEED_PRESETS:
                prof = _profile_from_preset(key)
                if key in SEED_DISABLED:
                    prof["enabled"] = False
                store["profiles"].append(prof)
            _atomic_write_json(PROFILES_PATH, store)
            logging.getLogger(__name__).info("首次运行：已生成默认 profile（%s）", ", ".join(SEED_PRESETS))
        # 保证官方 profile 恒在
        if not any(p.get("official") for p in store["profiles"]):
            store["profiles"].insert(0, _profile_from_preset("official"))
            _atomic_write_json(PROFILES_PATH, store)
        return store


def save_profiles(store: dict) -> None:
    with _store_lock:
        _atomic_write_json(PROFILES_PATH, store)


def load_state() -> dict:
    with _store_lock:
        return _load_json(STATE_PATH, {
            "port": DEFAULT_PORT,
            "lastProfile": None,
            "runningProfile": None,
            "startedAt": None,
            "lastError": None,
        })


def save_state(state: dict) -> None:
    with _store_lock:
        _atomic_write_json(STATE_PATH, state)


# ---------------------------------------------------------------------------
# 日志：文件 + 内存环形缓冲（前端 /api/logs 增量拉取用）
# ---------------------------------------------------------------------------

class RingBufferHandler(logging.Handler):
    def __init__(self, maxlen: int = 200):
        super().__init__()
        self.entries = deque(maxlen=maxlen)
        self.seq = 0
        self._lock = threading.Lock()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            with self._lock:
                self.seq += 1
                self.entries.append({
                    "seq": self.seq,
                    "ts": datetime.now().strftime("%H:%M:%S"),
                    "level": record.levelname,
                    "msg": self.format(record),
                })
        except Exception:
            self.handleError(record)

    def since(self, n: int) -> list:
        with self._lock:
            return [e for e in self.entries if e["seq"] > n]


def setup_logging() -> RingBufferHandler:
    """配置全局日志：落盘 logs/launcher.log + 内存环形缓冲；有控制台才加 StreamHandler。

    pythonw 下 sys.stdout 为 None，print 会抛异常，因此全项目只用 logging。
    """
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    if root.handlers:  # 重复调用（测试等场景）不重复加 handler
        for h in root.handlers:
            if isinstance(h, RingBufferHandler):
                return h
    root.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    fh = logging.FileHandler(LOGS_DIR / "launcher.log", encoding="utf-8")
    fh.setFormatter(fmt)
    root.addHandler(fh)
    ring = RingBufferHandler()
    ring.setFormatter(fmt)
    root.addHandler(ring)
    if sys.stdout is not None:
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(fmt)
        root.addHandler(sh)
    return ring
