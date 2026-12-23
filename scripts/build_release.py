# -*- coding: utf-8 -*-
"""构建 Windows / macOS 发布 zip（GitHub Release 资产）。

用法：``python scripts/build_release.py``（在项目根目录执行）

- Windows zip 内嵌 python.org embeddable 3.13（约 10MB；无 tkinter，GUI 自动退回
  Edge 应用模式窗口），机器上装了 Python 则「启动.bat」优先用系统 pythonw
  （tkinter 原生窗口）。
- macOS zip 不含运行时（Mac 用系统 python3），run.command 自动探测最佳 python3。
- 产物：build/release/claude-desktop-model-launcher-{win-x64,mac-apple-silicon}.zip
- 版本号取 core.APP_VERSION，改版本时同步更新 PYTHON_EMBED_VERSION（如需要）。
"""
import io
import shutil
import stat
import sys
import urllib.request
import zipfile
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
BUILD_DIR = PROJECT_DIR / "build"
EMBED_ZIP = BUILD_DIR / "embed" / "python-embed.zip"
EMBED_DIR = BUILD_DIR / "embed" / "python313"
RELEASE_DIR = BUILD_DIR / "release"
ZIP_ROOT = "claude-desktop-model-launcher"

PYTHON_EMBED_VERSION = "3.13.15"
EMBED_URL = (f"https://www.python.org/ftp/python/{PYTHON_EMBED_VERSION}/"
             f"python-{PYTHON_EMBED_VERSION}-embed-amd64.zip")

# 打包时排除：运行时生成目录、git、构建缓存、QA 调试残留
EXCLUDE_NAMES = {
    ".git", "__pycache__", "config", "logs", "build",
    "_fail.json", "_launch_req.json", "_gui_check.js",
}
EXCLUDE_SUFFIXES = (".pyc", ".bak", ".tmp")

MAC_EXECUTABLES = {"macos/run.command"}


def _log(msg: str) -> None:
    print(msg, flush=True)


def _iter_project_files():
    """项目文件（相对路径），排除运行时/构建产物。"""
    for p in sorted(PROJECT_DIR.rglob("*")):
        rel = p.relative_to(PROJECT_DIR)
        if any(part in EXCLUDE_NAMES for part in rel.parts):
            continue
        if p.is_dir() or p.suffix in EXCLUDE_SUFFIXES or p.name.endswith("~"):
            continue
        yield rel


def _add_file(zf: zipfile.ZipFile, src: Path, arcname: str, mode: int = 0o644) -> None:
    info = zipfile.ZipInfo(arcname)
    info.compress_type = zipfile.ZIP_DEFLATED
    # 固定标记为 Unix 来源：在 Windows 上默认是 0，解压工具会忽略下面的 0755，
    # Mac 用户双击 run.command 会提示没有权限。
    info.create_system = 3
    info.external_attr = (stat.S_IFREG | mode) << 16
    zf.writestr(info, src.read_bytes())


def _ensure_embed_python() -> None:
    """下载并解压 python.org embeddable 3.13（幂等）。"""
    if (EMBED_DIR / "python.exe").exists():
        return
    if not EMBED_ZIP.exists():
        _log(f"下载 embeddable Python {PYTHON_EMBED_VERSION} ...")
        EMBED_ZIP.parent.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(
            EMBED_URL, headers={"User-Agent": "claude-desktop-model-launcher-builder"})
        with urllib.request.urlopen(req, timeout=600) as resp, open(EMBED_ZIP, "wb") as f:
            shutil.copyfileobj(resp, f)
    _log("解压 embeddable Python ...")
    EMBED_DIR.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(EMBED_ZIP) as zf:
        zf.extractall(EMBED_DIR)


def _build_win() -> Path:
    _ensure_embed_python()
    out = RELEASE_DIR / f"{ZIP_ROOT}-win-x64.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel in _iter_project_files():
            _add_file(zf, PROJECT_DIR / rel, f"{ZIP_ROOT}/{rel.as_posix()}")
        for p in sorted(EMBED_DIR.rglob("*")):
            if p.is_dir():
                continue
            rel = p.relative_to(EMBED_DIR)
            _add_file(zf, p, f"{ZIP_ROOT}/python/{rel.as_posix()}")
    return out


def _build_mac() -> Path:
    out = RELEASE_DIR / f"{ZIP_ROOT}-mac-apple-silicon.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel in _iter_project_files():
            mode = 0o755 if rel.as_posix() in MAC_EXECUTABLES else 0o644
            _add_file(zf, PROJECT_DIR / rel, f"{ZIP_ROOT}/{rel.as_posix()}", mode)
    return out


def main() -> int:
    if sys.platform == "win32":
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    win_zip = _build_win()
    _log(f"Windows: {win_zip} ({win_zip.stat().st_size / 1024 / 1024:.1f} MB)")
    mac_zip = _build_mac()
    _log(f"macOS:   {mac_zip} ({mac_zip.stat().st_size / 1024 / 1024:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
