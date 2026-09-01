# Claude Desktop 模型启动器

本地原生窗口 GUI（tkinter），通过界面切换 **Claude Desktop（claude.ai 客户端）** 的后端与模型：
选 profile → 一键「关闭旧实例 → 改写受管配置 → 重新启动」。适合第三方端点额度耗尽、账号异常时的快速切换。

## 切换机制（重要）

本机的 Claude Desktop 是 **3p 版**（`%LOCALAPPDATA%\Claude-3p\` 目录为证），它的推理后端**不读 `ANTHROPIC_BASE_URL` 等环境变量**，而是读受管配置库：

```
%LOCALAPPDATA%\Claude-3p\configLibrary\_meta.json   ← appliedId 指向生效条目
%LOCALAPPDATA%\Claude-3p\configLibrary\<条目id>.json ← inferenceGatewayBaseUrl / ApiKey / 模型
```

（运行证据：客户端 `logs/main.log` 里的 `inference apiHost=...` 行；实测注入 MiniMax 环境变量后 apiHost 仍是 openai-next。）

因此本工具在「杀进程后、启动前」改写该受管配置库：
- 第三方 profile → 写 `inferenceProvider: "gateway"` + 对应 baseUrl/key/模型；
- 官方 profile → 写 `inferenceProvider: "anthropic"`（客户端走 claude.ai 账号 OAuth 登录，可能需重新登录一次）。
- 首次改写前自动把整个配置库备份到 `config/backups/gateway-original/`。
- 原 OpenAI-Next 条目原样保留，随时可切回。

**与 Claude Code CLI 启动器体系完全并行**：本工具只读写自身 `config/` 目录与桌面端自己的受管配置库，不写 `.bashrc`、不改 `~/.claude/settings.json`、不改系统环境变量。CLI 的 `ds` / `glm` / `qwen` / `minimax` 别名照常可用。

## 快速开始

1. 接管开始菜单（只需一次）：
   ```powershell
   powershell -ExecutionPolicy Bypass -File "D:\airesearch\AI工具链部署\claude-desktop-model-launcher\scripts\take_over_start_menu.ps1"
   ```
2. 点击开始菜单的 **Claude** 图标 → 自动打开**原生窗口**（tkinter，真正的程序窗口，无浏览器痕迹）进入 GUI。建议把该图标右键「固定到任务栏」，一点即出窗口；重复点击只会把已有窗口唤到前台。
3. 顶栏有**浅色/深色主题切换按钮**，选择持久化在 `config/ui.json`；深色配色按 Claude 客户端截图像素实测，浅色为 Claude 设计规范值。
3. 左侧选一个 profile，点「一键切换并启动」。
4. 也可以不接管快捷方式，直接双击运行 `launcher.py`（或 `python launcher.py` 调试）。

## 内置预设

| 预设 | 端点 | 模型 | key 环境变量 |
|---|---|---|---|
| 官方 claude.ai | provider=anthropic（账号 OAuth 登录） | 账号默认 | 无 |
| DeepSeek | `https://api.deepseek.com/anthropic` | 路由名 claude-opus-4-6→v4-pro；claude-sonnet-4-6 / claude-haiku-4-5→v4-flash | `DEEPSEEK_API_KEY` |
| OpenAI-Next | `https://api.openai-next.com` | claude-sonnet-4-6 等 | `OPENDEV_API_KEY` |
| GLM (z.ai) | `https://api.z.ai/api/anthropic` | 路由名 claude-opus-4-6 等（网关是否接受未经实测，本机无 key） | `ZAI_API_KEY`（本机未设） |
| MiniMax | `https://api.minimaxi.com/anthropic` | 路由名 claude-opus-4-6 / claude-sonnet-4-6 / claude-haiku-4-5，实测任意 claude-* 名 → 统一 MiniMax-M3 | `MINIMAX_API_KEY` |
| 通义千问 Coding Plan | `https://coding.dashscope.aliyuncs.com/apps/anthropic` | 路由名 claude-opus-4-6 等（网关是否接受未经实测） | `DASHSCOPE_API_KEY`（本机未设） |
| 通义千问（百炼按量） | `https://dashscope.aliyuncs.com/apps/anthropic` | 同上 | `DASHSCOPE_API_KEY` |

注意：客户端会把含厂商词（deepseek/minimax/qwen…）的模型名全部剔除——连 `/v1/models` 发现的结果也一样过滤（实测 MiniMax 返回 8 个模型被判 0 usable），所以一律填 Anthropic 风格路由名，实际模型由网关按名字路由。

## key 管理

- 推荐：key 放在 Windows **用户级环境变量**里，profile 只填变量名。GUI 实时读取（`setx` 后无需重启 GUI）：
  ```cmd
  setx ZAI_API_KEY "你的key"
  ```
- 备选：编辑区展开「明文 key」折叠项直接粘贴（红色警示，明文存在本机 `config/profiles.json`，不建议）。
- GUI 永不显示完整 key，只显示 `sk-4c1***` 这样的脱敏预览。

## 配置与日志

- `config/profiles.json` — profile 配置（自动生成，含 .bak 备份）
- `config/state.json` — 端口/上次使用记录
- `logs/launcher.log` — 运行日志（GUI 底部面板实时显示）
- 默认端口 8765，只绑定 127.0.0.1（不弹防火墙）；端口被占用时自动 +1，重复启动时只聚焦已开页面。

## 回滚 / 还原开始菜单

```powershell
# 用接管前的备份还原
powershell -ExecutionPolicy Bypass -File "D:\airesearch\AI工具链部署\claude-desktop-model-launcher\scripts\rollback_start_menu.ps1"

# 或无视备份，直接重建标准 Claude 快捷方式
powershell -ExecutionPolicy Bypass -File "D:\airesearch\AI工具链部署\claude-desktop-model-launcher\scripts\rollback_start_menu.ps1" -ResetToOriginal
```

## 故障排查

| 现象 | 处理 |
|---|---|
| Claude 大版本更新后开始菜单图标打不开 GUI | 重跑 `take_over_start_menu.ps1`（Squirrel 更新只重建 `Anthropic\Claude.lnk`，不动顶层这个；但保险起见重跑一次） |
| 点「启动」提示环境变量不存在 | `setx 变量名 "key"` 后直接重试（GUI 实时读注册表，不用重启） |
| 切换后桌面端没起来 | 看 GUI 底部日志 / `logs/launcher.log`；确认没有残留进程（任务管理器搜 claude.exe，注意别误杀 CLI 的） |
| 切换后客户端仍报旧端点的额度/授权错误 | 看 `%LOCALAPPDATA%\Claude-3p\logs\main.log` 的 `inference apiHost=` 行确认已切到新端点；**必须用 GUI 切换**——手动直启 claude.exe 会沿用上一次的受管配置 |
| 切换后模型选择器是空的 | 该网关不支持 `/v1/models` 发现且模型名被客户端剔除；把模型槽位改成 Anthropic 风格路由名（参考 DeepSeek 预设），或换支持发现的网关 |
| 想回到原样 | 跑 rollback 脚本还原快捷方式即可；受管配置库原样备份在 `config/backups/gateway-original/` |
| 桌面端提示额度/账号错误 | 换一个 profile（如切到 DeepSeek），或切「官方 claude.ai」走登录账号 |

## 安全说明

- **key 会以明文写入桌面端自己的受管配置库**（`%LOCALAPPDATA%\Claude-3p\configLibrary\<条目id>.json`）——这是 3p 客户端的机制要求（原来的 OpenAI-Next 条目里就是明文存的 key），与客户端自身的存储方式一致；本项目自身 `config/profiles.json` 仍默认只存环境变量名。
- 首次改写受管配置库前自动备份到 `config/backups/gateway-original/`。
- 全量 key 永不出本项目后端、永不下发前端（GUI 只显示脱敏预览）。
- 服务只监听 127.0.0.1 回环地址。
- 切换后端会强制关闭当前 Claude Desktop（未保存内容会丢失），GUI 启动前有确认弹窗。

## 技术实现

系统 Python 3.13 标准库 only（`http.server` + winreg + subprocess），无 venv、无 pip 依赖。GUI 是 **tkinter 原生窗口**（`gui.py`，tkinter 随系统 Python 安装）；tkinter 不可用时自动退回 Edge 应用模式窗口（`msedge --app=<url>`），web 版界面仍可通过 `http://127.0.0.1:8765/` 访问。窗口/任务栏图标取自 `web/icon.ico`。桌面端启动链：根 stub `claude.exe` → Update.exe → 最新 `app-x.y.z\claude.exe`；进程查杀按 `ExecutablePath` 前缀过滤，绝不误杀 Claude Code CLI 的同名进程。3p 客户端推理端点来自 `configLibrary` 受管配置（对 app.asar 1.40609.0 反查证实），启动流程 = 杀进程 → 原子改写 `_meta.json`/条目文件（tmp + `os.replace`）→ 带环境变量兜底启动。
