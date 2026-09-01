# Claude Desktop 模型启动器 —— 开发者 / Agent 手册

本手册面向需要**读源码、扩展厂商、审计安全、或协助维护**的读者。
普通用户请看 [README.md](README.md)；把操作交给 WorkBuddy / Codex 等 AI Agent 执行请看 [AGENT.md](AGENT.md)。

## 1. 架构总览

```
GUI（gui.py，tkinter 原生窗口，默认入口）
  │  HTTP JSON API（127.0.0.1:8765，仅回环）
  ▼
launcher.py（HTTP 服务 + 进程编排：杀旧实例 → 改写受管配置 → 启动）
  ├─ core.py     预设、config/ 存储、key 脱敏、环形日志
  └─ desktop.py  进程查找击杀（路径前缀过滤）、启动、受管配置读写、网关路由映射
web/index.html   网页版 fallback UI（tkinter 不可用时自动退回）
scripts/         开始菜单接管与回滚（PowerShell）
```

**硬约束**：系统 Python 3.13 标准库 only（无 venv/pip）；服务只绑 127.0.0.1；
与 Claude Code CLI 启动器体系**完全并行**——不写 `.bashrc`、不改 `~/.claude/settings.json`、不改系统环境变量。

## 2. 关键机制（本机踩坑实录）

### 2.1 推理端点来自「受管配置库」，环境变量无效

本机桌面端是 3p 版（`%LOCALAPPDATA%\Claude-3p\`），推理后端读的是受管配置库：

```
%LOCALAPPDATA%\Claude-3p\configLibrary\_meta.json     ← appliedId 指向生效条目
%LOCALAPPDATA%\Claude-3p\configLibrary\<条目id>.json  ← inferenceGatewayBaseUrl / ApiKey / inferenceModels / inferenceProvider
```

- 运行证据：客户端 `logs/main.log` 的 `inference apiHost=...` 行；实测注入 MiniMax 环境变量后 apiHost 仍指向旧端点。
- 因此切换 = **杀进程 → 原子写受管配置（tmp + `os.replace`）→ 带 env 兜底启动**（`desktop.py` 的 gateway 系列函数）。
- 官方模式 = 条目 `{"inferenceProvider": "anthropic"}`（走账号 OAuth，apiHost 变 api.anthropic.com）。
- 首次改写前自动备份整个配置库到 `config/backups/gateway-original/`；原 OpenAI-Next 条目原样保留，随时可切回。

### 2.2 客户端只接受 Anthropic 风格模型名

app.asar 里的校验（`ro()` 正则）会剔除含厂商词（deepseek/minimax/qwen/glm…）的模型名，
**连 `/v1/models` 发现结果也过同一道过滤**（实测 MiniMax 返回 8 个模型被判 0 usable，选择器为空）。

解法：填 Anthropic 风格**路由名**，由网关映射真实模型（`desktop.py` 的 `GATEWAY_ROUTE_MODELS`）：

| 网关 | claude-opus-4-6 | claude-sonnet-4-6 / claude-haiku-4-5 |
|---|---|---|
| DeepSeek | v4-pro | v4-flash |
| MiniMax | MiniMax-M3 | MiniMax-M3 |

> GLM / 千问网关是否接受 claude-* 路由名**未经实测**（本机无 key）。新增厂商前先直测，
> 不接受则该预设在本 3p 客户端不可用（CLI 启动器不受此限制）。

### 2.3 启动链与进程安全

- 启动链：根 stub `claude.exe` → Update.exe → 最新 `app-x.y.z\claude.exe`（版本目录会漂移，代码一律用根 stub，不写死版本号）。
- 杀进程必须按 `ExecutablePath` 前缀 `...\AnthropicClaude\*` 过滤——**绝不 `taskkill /IM claude.exe`**（Claude Code CLI 的 npm claude.exe 同名，会误杀）。

### 2.4 平台差异（Windows / macOS）

macOS（Apple Silicon/Intel）分支已实现，**未经 Mac 实机实测**，推断处置信度中：

| 事项 | Windows | macOS |
|---|---|---|
| 桌面端形态 | `%LOCALAPPDATA%\AnthropicClaude\` 根 stub | app bundle（候选 `MAC_APP_CANDIDATES`：/Applications/Claude.app 等），二进制取 Contents/MacOS 下第一个可执行 |
| 受管配置库 | `%LOCALAPPDATA%\Claude-3p\configLibrary` | `~/Library/Application Support/Claude-3p/configLibrary`（Electron 平台标准映射；不存在时自动降级纯 env 注入） |
| 进程查找/击杀 | PowerShell Get-CimInstance + 路径前缀 | `ps -Ao pid=,command=` + `<bundle>.app/Contents/MacOS/` 标记 + SIGTERM→SIGKILL |
| 启动 | Popen 根 stub（带 env） | Popen bundle 二进制（`open -a` 不传递自定义 env） |
| key 解析 | winreg HKCU→HKLM→进程 | 进程 env → `~/.zshenv/.zshrc/.zprofile/.bash_profile` 的 export 行 |
| GUI | tkinter → Edge 应用模式 | tkinter（需 python.org Python）→ 默认浏览器 web 版 |
| 端口占用 errno | 10048 | 48（已兼容） |

**macOS 实测清单**（拿到 Mac 依次验证，每项过了才改下一项）：

1. `python3 -c "import desktop; print(desktop.gateway_available(), desktop._detect_mac_bundle())"` —— 配置库是否在、bundle 是否探测到；
2. 启动服务后 `curl -s http://127.0.0.1:8765/api/status` 正常返回；
3. 切 DeepSeek 一键启动，三证据：客户端日志 apiHost、模型选择器有档位、发消息成功；
4. 官方模式来回切换正常；杀桌面端后确认 CLI 进程无损（`pgrep -fl node | grep claude`）；
5. 双击 `macos/run.command` 能开窗口，终端关闭后 GUI 存活。

## 3. HTTP API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/ping` | 单实例探测（magic 串） |
| GET | `/api/status` | 桌面端运行状态 + runningProfile + appDir（每次实测进程，自动校正） |
| GET | `/api/profiles` | profile 列表（key 只回 `keyResolved/keyPreview` 脱敏预览，全量永不下发） |
| GET | `/api/presets` | 内置预设模板（minimax/deepseek 按 `GATEWAY_ROUTE_MODELS` 回填路由名，单一事实来源） |
| GET | `/api/logs?since=N` | 增量日志（内存环形 200 条） |
| POST | `/api/profiles` | 新建/保存 profile（官方 profile 禁止编辑） |
| POST | `/api/profiles/<id>/toggle` | 启用/停用（停用后 `/api/launch` 硬拒绝） |
| POST | `/api/launch` | 一键切换：杀 → 写受管配置 → 启动（`{profileId}`） |
| POST | `/api/kill` | 停止桌面端 |
| POST | `/api/focus` | 把已有 GUI 窗口唤到前台（单实例复用） |
| DELETE | `/api/profiles/<id>` | 删除 profile |

## 4. 目录结构

```
claude-desktop-model-launcher/
├── launcher.py           入口：单实例检测 → HTTP 服务 → GUI 主循环
├── gui.py                tkinter 原生窗口（深浅主题 / 三态标识 / 增量日志）
├── core.py               预设、profiles.json/state.json 读写、key 脱敏、环形日志
├── desktop.py            Windows/macOS 双平台：进程击杀、启动、受管配置库读写、网关路由映射
├── web/index.html        网页版 fallback UI（单文件，零依赖）
├── web/icon.ico          窗口/任务栏图标
├── 启动.bat              Windows zip 版的双击入口（优先系统 pythonw，退回内嵌 Python）
├── AGENT.md              交给 WorkBuddy/Codex 等 AI Agent 的执行手册
├── macos/run.command     macOS 双击启动脚本（多路径 python3 探测）
├── scripts/take_over_start_menu.ps1   开发机：接管开始菜单 Claude 图标（先备份）
├── scripts/rollback_start_menu.ps1    开发机：还原快捷方式（-ResetToOriginal 重建原样）
├── scripts/build_release.py           构建 win/mac 发布 zip（自动下载 embeddable Python）
├── config/               运行时生成（profiles.json / state.json / ui.json / backups）—— 整目录 gitignore
├── logs/                 运行时生成（launcher.log）—— gitignore
└── build/                发布构建产物（embed Python / release zip）—— gitignore
```

## 5. 新增一个厂商（步骤）

1. `core.py` 的 `PRESETS` 加预设（name / baseUrl / authTokenEnvVar / 模型槽位）。
2. **先直测网关**：用 `claude-opus-4-6` 路由名 + Bearer key 请求 `<网关>/anthropic/v1/messages`，确认 200 且实际路由到目标模型。
3. `desktop.py`：支持模型发现的网关设 `GATEWAY_DISCOVERY[key] = True`；否则在 `GATEWAY_ROUTE_MODELS` 配 opus/sonnet/haiku/main 路由名。
4. `launcher.py` 的 `_api_presets`：需要回填路由名的把 key 加进对应元组。
5. GUI 里「新建」选该预设实测；检查客户端 `logs/main.log` 的 `picker = N (inferenceModels)`。
6. 更新 README 内置方案表。

## 6. 安全模型

- `config/` 整体 gitignore：profiles.json 可能存明文 key；backups/gateway-original/ 含客户端受管配置原文（明文 key）——**均不入库**。
- 全量 key 永不出后端（GUI 只见 `sk-4c1***` 脱敏预览）。
- 服务只绑 127.0.0.1 回环地址。
- key 以明文写入客户端自身 configLibrary 是 **3p 机制要求**（与客户端原条目存储方式一致），非本项目引入的额外暴露。
- 切换会强杀客户端，未保存内容丢失（GUI 有确认弹窗）。

## 7. 调试与验证

- 前台调试：`python launcher.py`（控制台看日志）；`--no-browser` 只起服务不起窗口；`--port` 指定端口。
- 日志：`logs/launcher.log`（GUI 底部面板同步显示；pythonw 下只能靠文件日志）。
- 客户端侧：`%LOCALAPPDATA%\Claude-3p\logs\main.log` —— `inference apiHost=` 确认端点、`picker = N` 确认模型数。
- **端点生效三证据**：① main.log 的 apiHost 行指向新网关；② 模型选择器出现档位；③ 实际发消息成功。

## 8. 主题与换肤

- 深色 = Claude 3p 客户端**截图像素采样实测**（bg #101018 / panel #181820 / panel2 #202028 / border #383838 / text #f0f0f8 / dim #808898 / accent #d97757）。
- 浅色 = Claude 设计 token 近似值，未经像素实测。
- 换肤 = 取消全部 after 轮询 → 销毁重建控件 → 恢复选中项与日志；持久化在 `config/ui.json`。

## 9. 开发机集成（Windows 开始菜单接管，可选）

只适合本机自用（开发机）。发布给别人的 zip 不需要此步骤（zip 版入口是 `启动.bat`）。

- 接管：在项目根目录运行
  ```powershell
  powershell -ExecutionPolicy Bypass -File "scripts\take_over_start_menu.ps1"
  ```
  点开始菜单 Claude 图标 → 打开本工具窗口（重复点击只聚焦，单实例）。
  脚本会先备份原快捷方式到 `config/backups/`；客户端大版本更新后图标失效时重跑一次即可。
- 回滚：
  ```powershell
  powershell -ExecutionPolicy Bypass -File "scripts\rollback_start_menu.ps1"              # 还原最近备份
  powershell -ExecutionPolicy Bypass -File "scripts\rollback_start_menu.ps1" -ResetToOriginal  # 重建原样
  ```

## 10. 发布打包与 Release

```bash
python scripts/build_release.py   # 在项目根目录运行
```

- 产物：`build/release/claude-desktop-model-launcher-win-x64.zip`（内嵌 python.org
  embeddable 3.13，约 10MB，无 tkinter → GUI 自动退回 Edge 应用模式）与
  `claude-desktop-model-launcher-mac-apple-silicon.zip`（run.command 以 0755 权限入包）。
- 排除项：config/、logs/、build/、__pycache__、`_*.json`/`_*.js` 调试残留。
- 发布：改版本号 `core.APP_VERSION` → 构建 → 打 tag → 上传资产：
  ```bash
  git tag v1.0.0 && git push origin v1.0.0
  gh release create v1.0.0 build/release/*.zip --title "v1.0.0" --notes "..."
  ```
- 内嵌 Python 版本号在 `build_release.py` 的 `PYTHON_EMBED_VERSION`（与 python.org
  最新 3.13.x 保持一致；emscript 下载走 https://www.python.org/ftp/python/）。

## 11. Git 提交清单（Agent 协作必读）

提交前逐项确认：

1. `git status`：无 config/、logs/、`_*.json`、`_*.js` 类调试残留被暂存；
2. `git grep -E "sk-[A-Za-z0-9]{6,}|gho_|ghp_|AKIA"` 无命中；
3. 提交信息中文、一行摘要；
4. 推送目标：https://github.com/Frog1205/claude-desktop-model-launcher （main 分支）。
