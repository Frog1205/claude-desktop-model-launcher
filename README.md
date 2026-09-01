# Claude Desktop 模型启动器

一个窗口，一键把 **Claude Desktop（claude.ai 客户端）** 换成你自己的模型后端：
MiniMax / DeepSeek / GLM / 通义千问 / OpenAI-Next / 官方 claude.ai。

- 官方额度用完了？切到第三方端点继续用。
- 账号要重新登录？切「官方 claude.ai」模式。
- 多个后端轮流用？每个后端一个方案（profile），点一下就换。

> 读源码、扩展厂商？看 **[DEVELOPER.md](DEVELOPER.md)**。
> 把操作交给 WorkBuddy / Codex 等 AI Agent 执行？把 **[AGENT.md](AGENT.md)** 发给它即可。

## 下载与启动（无需安装任何东西）

### Windows

1. 打开 [Releases 页面](https://github.com/Frog1205/claude-desktop-model-launcher/releases)，
   下载 **`claude-desktop-model-launcher-win-x64.zip`**
2. 解压到任意文件夹（请先解压，不要直接在压缩包里运行）
3. 双击 **`启动.bat`** → 打开操作窗口
   - zip 自带精简 Python，**不用安装 Python**
   - 机器上已装 Python 的自动用原生窗口界面；没装的自动用 Edge 窗口（功能完全一样）
4. 建议：右键 `启动.bat` → 发送到 → 桌面快捷方式，以后双击桌面图标即可

### macOS（Apple Silicon / Intel）

1. 打开 [Releases 页面](https://github.com/Frog1205/claude-desktop-model-launcher/releases)，
   下载 **`claude-desktop-model-launcher-mac-apple-silicon.zip`**
2. 解压后双击 **`run.command`**（首次：右键 → 打开 → 打开）
3. 如果提示没有 python3：执行一次 `xcode-select --install`（Apple 官方一键安装），装完再双击

> ⚠ macOS 版本按 Electron 平台标准映射开发，**尚未在 Mac 实机实测**。第一次使用如遇异常，
> 请把窗口底部日志发回，实测清单见 DEVELOPER.md「平台差异」节。

## 第一次使用（启动后 3 步）

1. 打开窗口（Windows 双击 `启动.bat` / macOS 双击 `run.command`）
2. 左侧选一个方案 → 点「一键切换并启动」→ 确认
3. 客户端自动重启（约 10 秒），起来后在模型选择器里选个档位（Opus / Sonnet / Haiku）就能聊天

## 日常怎么用

- **切换模型**：打开窗口 → 左侧选方案 → 「一键切换并启动」→ 确认。
  ⚠ 切换会关闭正在运行的客户端，**未保存的对话会丢失**（窗口会先弹确认）。
- **界面速览**：
  - 顶部：状态灯（绿 = 运行中）+ 当前模型 + 停止按钮 + 主题切换按钮
  - 左侧：方案列表 —— `▶ xxx（运行中）` 绿色高亮 / `●` 已启用 / `○` 已停用（灰色）
  - 右侧：选中方案的配置（一般不用动）
  - 底部：运行日志
- **必须通过本窗口切换**：手动直启客户端会沿用上一次的配置，切换不生效。

## 内置方案

| 方案 | 说明 | key 环境变量 |
|---|---|---|
| 官方 claude.ai | 走你的 Claude 账号登录 | 无 |
| MiniMax | 三个档位都跑 MiniMax-M3 | `MINIMAX_API_KEY` |
| DeepSeek | Opus 档 = v4-pro，其余 = v4-flash | `DEEPSEEK_API_KEY` |
| OpenAI-Next | claude-sonnet-4-6 等（默认停用） | `OPENDEV_API_KEY` |
| GLM (z.ai) | 网关兼容性未实测，用前需验证 | `ZAI_API_KEY` |
| 通义千问 | 网关兼容性未实测，用前需验证 | `DASHSCOPE_API_KEY` |

## 怎么配置 key

**推荐：放在系统环境变量里**（窗口只存变量名，不存 key）：

- Windows：命令行执行 `setx MINIMAX_API_KEY "你的key"`
- macOS：终端执行 `open -e ~/.zshrc`，加一行 `export MINIMAX_API_KEY="你的key"`，保存

设置后在窗口右侧填变量名、点「检测」看到 `✓ 已解析` 即可，**不用重启窗口**。

备选：窗口里展开「明文 key」直接粘贴（key 会明文存在本机 `config/profiles.json`，不推荐）。

## 常见问题

| 现象 | 怎么办 |
|---|---|
| 切完客户端还报旧端点的额度/授权错误 | 必须用本窗口切换；看窗口底部日志确认「切换完成」 |
| 模型选择器是空的 | 换一个方案；该网关的模型名没被客户端接受（见 DEVELOPER.md 2.2） |
| 提示环境变量不存在 | 按上面「怎么配置 key」设置后回窗口点「检测」重试 |
| 双击 `启动.bat` 没反应 | 先解压到本地文件夹再双击（别在压缩包里直接运行） |
| mac 双击 `run.command` 提示无法打开 | 右键 → 打开 → 打开；或终端执行 `chmod +x run.command` 后再双击 |
| 客户端提示额度/账号错误 | 换一个方案（如切 DeepSeek），或切「官方 claude.ai」重新登录账号 |
| 想恢复原样 | 不再通过启动器打开客户端即可，客户端本身不受影响（Windows 开发机的开始菜单接管回滚见 DEVELOPER.md） |

## 协议

[MIT License](LICENSE)
