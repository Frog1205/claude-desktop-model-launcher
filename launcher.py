# -*- coding: utf-8 -*-
"""入口：单实例检测 → HTTP 服务（只绑 127.0.0.1）→ 自动打开浏览器。

- pythonw 下无 stdout/stderr：全项目只用 logging，BaseHTTPRequestHandler 的
  log_message/handle_error 必须重写，否则会写 sys.stderr 抛异常。
- 单实例：端口被占时探测 /api/ping 的 magic 串，是自身实例则只开浏览器退出。
"""
import argparse
import http.client
import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

# embeddable Python（._pth 隔离模式）不会把脚本所在目录放进 sys.path，
# 手动补上，保证发布 zip 内嵌 Python 等任何运行方式都能 import core/desktop。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import core
import desktop

log = logging.getLogger("launcher")

_mutation_lock = threading.Lock()
_index_html_cache = {"mtime": None, "body": b""}


_ui_queue = queue.Queue()


def _open_gui_window(url: str) -> None:
    """以原生窗口打开 GUI：tkinter 界面（系统 Python 自带，无 pip 依赖）。
    tkinter 不可用或运行失败时退回 Edge 应用模式，再退默认浏览器。"""
    try:
        port = int(url.rstrip("/").rsplit(":", 1)[1])
    except (ValueError, IndexError):
        port = core.DEFAULT_PORT
    try:
        import gui  # 延迟导入：--no-browser 场景不需要 tkinter
    except Exception:
        log.warning("tkinter 界面不可用，退回 Edge 应用模式", exc_info=True)
        _open_edge_app(url)
        return
    try:
        gui.run(port, _ui_queue)
    except Exception:
        log.critical("tkinter 界面运行失败，退回 Edge 应用模式", exc_info=True)
        _open_edge_app(url)


def _open_edge_app(url: str) -> None:
    """Edge 应用模式窗口（无地址栏/标签页）；Edge 不可用时退回默认浏览器。

    macOS 上没有可靠的 Edge 应用模式，直接用默认浏览器打开（web 版界面）。
    """
    if sys.platform == "darwin":
        webbrowser.open(url)
        log.info("macOS：已用默认浏览器打开界面 %s", url)
        return
    for exe in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
        if os.path.isfile(exe):
            try:
                subprocess.Popen([exe, f"--app={url}", "--window-size=1180,800"])
                log.info("Edge 应用模式窗口已打开: %s", url)
                return
            except OSError:
                log.warning("Edge 应用模式启动失败，退回默认浏览器", exc_info=True)
                break
    webbrowser.open(url)


class LauncherServer(ThreadingHTTPServer):
    """allow_reuse_address 必须为 False：Windows 上 SO_REUSEADDR 会让第二个进程
    绑定成功，单实例检测就失效了。必须在构造前以类属性设定。"""
    daemon_threads = True
    allow_reuse_address = False


# ---------------------------------------------------------------------------
# HTTP Handler
# ---------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "ClaudeDesktopLauncher/" + core.APP_VERSION

    # pythonw 兼容：禁止写 sys.stderr
    def log_message(self, fmt, *args):  # noqa: D102
        log.debug("%s %s", self.address_string(), fmt % args)

    def handle_error(self, request, client_address):  # noqa: D102
        log.error("请求处理异常", exc_info=True)

    # ---- 工具 ----

    def _send_json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > 1024 * 1024:
            return None
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return None

    def _serve_index(self):
        try:
            body = _read_index_html()
        except OSError as e:
            self._send_json({"error": f"读取界面文件失败: {e}"}, 500)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_favicon(self):
        """窗口/任务栏图标：web/icon.ico（Edge 应用模式窗口按页面 favicon 显示）。"""
        ico = core.INDEX_HTML.parent / "icon.ico"
        try:
            data = ico.read_bytes()
        except OSError:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "image/x-icon")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # ---- 路由 ----

    def do_GET(self):  # noqa: D102
        path, query = self._route()
        try:
            if path == "/":
                self._serve_index()
            elif path == "/favicon.ico":
                self._serve_favicon()
            elif path == "/api/presets":
                self._api_presets()
            elif path == "/api/ping":
                self._send_json({"app": core.APP_NAME, "version": core.APP_VERSION})
            elif path == "/api/status":
                self._api_status()
            elif path == "/api/profiles":
                self._api_profiles_get()
            elif path == "/api/logs":
                self._api_logs(query)
            else:
                self._send_json({"error": "未知接口"}, 404)
        except Exception:
            log.error("GET %s 异常", self.path, exc_info=True)
            try:
                self._send_json({"error": "服务器内部错误"}, 500)
            except Exception:
                pass

    def do_POST(self):  # noqa: D102
        path, _query = self._route()
        body = self._read_body()
        if body is None:
            self._send_json({"error": "请求体不是合法 JSON"}, 400)
            return
        try:
            if path == "/api/focus":
                _ui_queue.put(("focus",))
                self._send_json({"ok": True})
            elif path == "/api/profiles":
                self._api_profile_save(body)
            elif path == "/api/launch":
                self._api_launch(body)
            elif path == "/api/kill":
                self._api_kill()
            elif path.endswith("/toggle") and path.startswith("/api/profiles/"):
                pid = path.split("/")[3]
                self._api_profile_toggle(pid)
            else:
                self._send_json({"error": "未知接口"}, 404)
        except Exception:
            log.error("POST %s 异常", self.path, exc_info=True)
            try:
                self._send_json({"error": "服务器内部错误"}, 500)
            except Exception:
                pass

    def do_DELETE(self):  # noqa: D102
        path, _query = self._route()
        try:
            if path.startswith("/api/profiles/"):
                pid = path.split("/")[3]
                self._api_profile_delete(pid)
            else:
                self._send_json({"error": "未知接口"}, 404)
        except Exception:
            log.error("DELETE %s 异常", self.path, exc_info=True)
            try:
                self._send_json({"error": "服务器内部错误"}, 500)
            except Exception:
                pass

    def _route(self):
        parsed = urlparse(self.path)
        return parsed.path, parse_qs(parsed.query)

    # ---- API 实现 ----

    def _api_status(self):
        procs = desktop.find_desktop_processes()
        running = bool(procs)
        with _mutation_lock:
            state = core.load_state()
            running_profile = state.get("runningProfile")
            if running_profile and not running:
                # 桌面端被手动退出，自动校正状态灯
                state["runningProfile"] = None
                core.save_state(state)
                log.info("检测到桌面端已退出，清空 runningProfile")
                running_profile = None
        self._send_json({
            "running": running,
            "runningProfile": running_profile,
            "appDir": desktop.running_app_dir() if running else None,
            "launcherPid": os.getpid(),
            "port": self.server.server_address[1],
            "lastProfile": state.get("lastProfile"),
            "lastError": state.get("lastError"),
            "version": core.APP_VERSION,
        })

    def _api_presets(self):
        # 预设模板：minimax/deepseek 的模型槽位按网关实际路由名回填
        # （与 desktop.GATEWAY_ROUTE_MODELS 保持同一事实来源），
        # 避免前端展示含厂商词的模型名误导用户。
        data = json.loads(json.dumps(core.PRESETS))
        for key in ("minimax", "deepseek"):
            routes = desktop.GATEWAY_ROUTE_MODELS.get(key) or {}
            if routes:
                p = data[key]
                p["model"] = routes.get("main", "")
                p["opusModel"] = routes.get("opus", "")
                p["sonnetModel"] = routes.get("sonnet", "")
                p["haikuModel"] = routes.get("haiku", "")
                p["subagentModel"] = routes.get("main", "")
        self._send_json(data)

    def _api_profiles_get(self):
        store = core.load_profiles()
        out = {"lastProfile": store.get("lastProfile"), "profiles": []}
        for p in store["profiles"]:
            d = dict(p)
            d.pop("authTokenLiteral", None)  # 明文 key 永不下发前端
            if p.get("official"):
                d["keyResolved"] = None
                d["keyPreview"] = ""
                d["keyError"] = ""
            else:
                key, preview, err = desktop.resolve_profile_key(p)
                d["keyResolved"] = bool(key)
                d["keyPreview"] = preview
                d["keyError"] = err or ""
                d["authTokenLiteralSet"] = bool(p.get("authTokenLiteral"))
            out["profiles"].append(d)
        self._send_json(out)

    def _api_profile_save(self, body):
        if body.get("official"):
            self._send_json({"error": "官方 profile 不允许新建或编辑"}, 400)
            return
        name = str(body.get("name") or "").strip()
        if not name:
            self._send_json({"error": "名称不能为空"}, 400)
            return
        base_url = str(body.get("baseUrl") or "").strip()
        if base_url and not base_url.startswith("https://"):
            self._send_json({"error": "Base URL 必须以 https:// 开头"}, 400)
            return
        extra_env = body.get("extraEnv") or {}
        if not isinstance(extra_env, dict):
            self._send_json({"error": "extraEnv 格式错误"}, 400)
            return
        extra_env = {str(k).strip(): str(v) for k, v in extra_env.items() if str(k).strip()}

        with _mutation_lock:
            store = core.load_profiles()
            prof = None
            if body.get("id"):
                prof = next((p for p in store["profiles"] if p["id"] == body["id"]), None)
                if prof and prof.get("official"):
                    self._send_json({"error": "官方 profile 不允许编辑"}, 400)
                    return
            if prof is None:
                prof = {"id": core.new_profile_id(), "createdAt": core.now_iso()}
                store["profiles"].append(prof)
            prof.update({
                "name": name,
                "enabled": bool(body.get("enabled", prof.get("enabled", True))),
                "preset": str(body.get("preset") or prof.get("preset") or "custom"),
                "baseUrl": base_url,
                "authTokenEnvVar": str(body.get("authTokenEnvVar") or "").strip(),
                "model": str(body.get("model") or "").strip(),
                "opusModel": str(body.get("opusModel") or "").strip(),
                "sonnetModel": str(body.get("sonnetModel") or "").strip(),
                "haikuModel": str(body.get("haikuModel") or "").strip(),
                "subagentModel": str(body.get("subagentModel") or "").strip(),
                "extraEnv": extra_env,
                "updatedAt": core.now_iso(),
            })
            # 明文 key：仅当用户提交了新值才覆盖；clearLiteral 显式清空
            if body.get("clearLiteral"):
                prof["authTokenLiteral"] = ""
            elif body.get("authTokenLiteral") not in (None, ""):
                prof["authTokenLiteral"] = str(body["authTokenLiteral"]).strip()
            core.save_profiles(store)
            log.info("保存 profile: %s (%s)", prof["name"], prof["id"])
        self._send_json({"ok": True, "id": prof["id"]})

    def _api_profile_delete(self, pid):
        with _mutation_lock:
            store = core.load_profiles()
            prof = next((p for p in store["profiles"] if p["id"] == pid), None)
            if prof is None:
                self._send_json({"error": "profile 不存在"}, 404)
                return
            if prof.get("official"):
                self._send_json({"error": "官方 profile 不可删除"}, 400)
                return
            store["profiles"].remove(prof)
            if store.get("lastProfile") == pid:
                store["lastProfile"] = None
            core.save_profiles(store)
            state = core.load_state()
            if state.get("runningProfile") == pid:
                state["runningProfile"] = None
                core.save_state(state)
            log.info("删除 profile: %s (%s)", prof.get("name"), pid)
        self._send_json({"ok": True})

    def _api_profile_toggle(self, pid):
        with _mutation_lock:
            store = core.load_profiles()
            prof = next((p for p in store["profiles"] if p["id"] == pid), None)
            if prof is None:
                self._send_json({"error": "profile 不存在"}, 404)
                return
            prof["enabled"] = not bool(prof.get("enabled", True))
            prof["updatedAt"] = core.now_iso()
            core.save_profiles(store)
            log.info("切换启用状态: %s -> %s", prof.get("name"), prof["enabled"])
        self._send_json({"ok": True, "enabled": prof["enabled"]})

    def _api_launch(self, body):
        profile_id = body.get("profileId")
        if not profile_id:
            self._send_json({"error": "缺少 profileId"}, 400)
            return
        ring = _current_ring()
        start_seq = ring.seq if ring else 0
        store = core.load_profiles()
        prof = next((p for p in store["profiles"] if p["id"] == profile_id), None)
        if prof is None:
            self._send_json({"error": "profile 不存在"}, 404)
            return
        if not prof.get("enabled"):
            self._send_json({"error": "profile 已停用，请先启用"}, 400)
            return
        log.info("===== 开始切换: %s =====", prof.get("name"))
        ok, msg = desktop.kill_desktop()
        log.info("关闭旧实例: %s", msg)
        # 3p 桌面端的推理后端来自受管配置库（configLibrary），环境变量无效，
        # 必须在「杀进程后、启动前」改写它，否则切换不生效。
        if ok and desktop.gateway_available():
            if prof.get("official"):
                ok, msg = desktop.write_gateway_official()
            else:
                key, _preview, key_err = desktop.resolve_profile_key(prof)
                if key_err:
                    ok, msg = False, key_err
                else:
                    ok, msg = desktop.write_gateway_for_profile(prof, key)
            log.info("写入受管配置: %s", msg)
        elif ok:
            log.warning("未检测到 3p 受管配置库（configLibrary），跳过改写，仅注入环境变量")
        if ok:
            ok, msg = desktop.launch_desktop(prof)
            log.info("启动结果: %s", msg)
        with _mutation_lock:
            state = core.load_state()
            if ok:
                state.update(lastProfile=profile_id, runningProfile=profile_id,
                             startedAt=core.now_iso(), lastError=None)
            else:
                state["runningProfile"] = None
                state["lastError"] = msg
            core.save_state(state)
        payload = {"ok": ok, "error": None if ok else msg}
        if ring:
            payload["log"] = ring.since(start_seq)
        self._send_json(payload)

    def _api_kill(self):
        ring = _current_ring()
        start_seq = ring.seq if ring else 0
        ok, msg = desktop.kill_desktop()
        log.info("停止桌面端: %s", msg)
        with _mutation_lock:
            state = core.load_state()
            state["runningProfile"] = None
            if not ok:
                state["lastError"] = msg
            core.save_state(state)
        payload = {"ok": ok, "error": None if ok else msg}
        if ring:
            payload["log"] = ring.since(start_seq)
        self._send_json(payload)

    def _api_logs(self, query):
        try:
            since = int((query.get("since") or ["0"])[0])
        except ValueError:
            since = 0
        ring = _current_ring()
        entries = ring.since(since) if ring else []
        self._send_json({"entries": entries, "latest": ring.seq if ring else 0})


def _current_ring():
    for h in logging.getLogger().handlers:
        if isinstance(h, core.RingBufferHandler):
            return h
    return None


def _read_index_html() -> bytes:
    mtime = core.INDEX_HTML.stat().st_mtime
    if _index_html_cache["mtime"] != mtime or not _index_html_cache["body"]:
        with open(core.INDEX_HTML, "rb") as f:
            _index_html_cache["body"] = f.read()
        _index_html_cache["mtime"] = mtime
    return _index_html_cache["body"]


# ---------------------------------------------------------------------------
# 单实例 / 端口绑定
# ---------------------------------------------------------------------------

def _ping_ours(port: int) -> bool:
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
        conn.request("GET", "/api/ping")
        resp = conn.getresponse()
        body = json.loads(resp.read().decode("utf-8", errors="replace"))
        conn.close()
        return body.get("app") == core.APP_NAME
    except Exception:
        return False


def _focus_existing(port: int) -> None:
    """通知已有实例把 GUI 窗口唤到前台（POST /api/focus）。"""
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        conn.request("POST", "/api/focus")
        conn.getresponse().read()
        conn.close()
    except Exception:
        log.warning("通知已有实例聚焦窗口失败", exc_info=True)


def bind_server(preferred_port: int):
    """绑定端口。返回 (server, port)；若自身实例已在运行返回 (None, port)。

    注意：HTTPServer 默认 allow_reuse_address=1，在 Windows 上会允许第二个进程
    绑定同一端口（SO_REUSEADDR 语义差异），导致单实例检测失效，必须显式关闭；
    另在尝试绑定前先 ping 一次，双保险且免走异常路径。
    """
    if _ping_ours(preferred_port):
        log.info("启动器已在运行（端口 %s），通知聚焦窗口后退出", preferred_port)
        _focus_existing(preferred_port)
        return None, preferred_port
    port = preferred_port
    for _attempt in range(21):
        try:
            server = LauncherServer(("127.0.0.1", port), Handler)
            return server, port
        except OSError as e:
            # 端口占用：Windows 10048（WSAEADDRINUSE）/ POSIX 48（EADDRINUSE）
            if e.errno not in (10048, 48) and getattr(e, "winerror", None) not in (10048,):
                raise
            if _ping_ours(port):
                log.info("启动器已在运行（端口 %s），通知聚焦窗口后退出", port)
                _focus_existing(port)
                return None, port
            log.warning("端口 %s 被其他程序占用，尝试 %s", port, port + 1)
            port += 1
    raise OSError("连续 21 个端口均被占用，无法启动")


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Claude Desktop 模型启动器（本地 Web GUI）")
    parser.add_argument("--port", type=int, default=None, help="指定端口（默认沿用上次）")
    parser.add_argument("--no-browser", action="store_true", help="启动时不打开 GUI 窗口（仅后台服务）")
    args = parser.parse_args(argv)

    core.setup_logging()
    state = core.load_state()
    preferred = args.port or int(state.get("port") or core.DEFAULT_PORT)
    server, port = bind_server(preferred)
    url = f"http://127.0.0.1:{port}/"
    if server is None:
        # 已有实例：bind_server 已通知其聚焦窗口
        return 0

    with _mutation_lock:
        state = core.load_state()
        state["port"] = port
        core.save_state(state)
    threading.Thread(target=server.serve_forever, name="http", daemon=True).start()
    log.info("%s v%s 已启动: %s", core.APP_NAME, core.APP_VERSION, url)
    if not args.no_browser:
        # 主线程跑 tkinter 主循环；窗口关闭 → 服务随之退出（桌面端不受影响）
        try:
            _open_gui_window(url)
        except KeyboardInterrupt:
            log.info("收到中断信号，退出")
    else:
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            log.info("收到中断信号，退出")
    server.shutdown()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        logging.getLogger("launcher").critical("未捕获异常", exc_info=True)
        sys.exit(1)
