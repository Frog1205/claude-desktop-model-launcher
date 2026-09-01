# Claude Desktop 模型启动器

一个窗口，一键把 **Claude Desktop（claude.ai 客户端）** 换成你自己的模型后端：
MiniMax / DeepSeek / GLM / 通义千问 / OpenAI-Next / 官方 claude.ai。

- 官方额度用完了？切到第三方端点继续用。
- 账号要重新登录？切「官方 claude.ai」模式。
- 多个后端轮流用？每个后端一个方案（profile），点一下就换。

> 读源码、扩展厂商？看 **[DEVELOPER.md](DEVELOPER.md)**。
> 把操作交给 WorkBuddy / Codex 等 AI Agent 执行？把 **[AGENT.md](AGENT.md)** 发给它即可。

## 第一次使用（3 步）

1. **接管开始菜单**（只需一次，用 PowerShell 运行）：
   ```powershell
   powershell -ExecutionPolicy Bypass -File "D:\airesearch\AI工具链部署\claude-desktop-model-launcher\scripts\take_over_start_menu.ps1"
   ```
2. **点开始菜单的 Claude 图标** → 打开一个原生窗口（顶栏右侧可切浅色/深色）。
3. **左侧选一个方案 → 点「一键切换并启动」** → 客户端自动重启，起来后在模型选择器里选个档位（Opus / Sonnet / Haiku）就能聊天。

> 建议：把开始菜单的 Claude 图标右键「固定到任务栏」，以后一点即出；重复点击只会把窗口唤到前台。

## 日常怎么用

- **切换模型**：打开窗口 → 左侧选方案 → 「一键切换并启动」→ 确认。约 10 秒完成。
  ⚠ 切换会关闭正在运行的客户端，**未保存的对话会丢失**（窗口会先弹确认）。
- **界面速览**：
  - 顶部：状态灯（绿 = 运行中）+ 当前模型 + 停止按钮 + 主题切换按钮
  - 左侧：方案列表 —— `▶ xxx（运行中）` 绿色高亮 / `●` 已启用 / `○` 已停用（灰色）
  - 右侧：选中方案的配置（一般不用动）
  - 底部：运行日志
- **必须通过本窗口切换**：手动直启 claude.exe 会沿用上一次的配置，切换不生效。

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

**推荐：放在 Windows 用户环境变量里**（窗口只存变量名，不存 key）：

```cmd
setx MINIMAX_API_KEY "你的key"
```

设置后在窗口右侧填变量名、点「检测」看到 `✓ 已解析` 即可，**不用重启窗口**。

备选：窗口里展开「明文 key」直接粘贴（key 会明文存在本机 `config/profiles.json`，不推荐）。

## 常见问题

| 现象 | 怎么办 |
|---|---|
| 切完客户端还报旧端点的额度/授权错误 | 必须用本窗口切换；看窗口底部日志确认「切换完成」 |
| 模型选择器是空的 | 换一个方案；该网关的模型名没被客户端接受（见 DEVELOPER.md 2.2） |
| 提示环境变量不存在 | `setx 变量名 "key"` 后直接重试，不用重启窗口 |
| 开始菜单图标打不开窗口 | 客户端大版本更新后需重跑一次接管脚本（同上命令） |
| 客户端提示额度/账号错误 | 换一个方案（如切 DeepSeek），或切「官方 claude.ai」重新登录账号 |
| 想恢复原样 | 运行回滚脚本：`powershell -ExecutionPolicy Bypass -File "D:\airesearch\AI工具链部署\claude-desktop-model-launcher\scripts\rollback_start_menu.ps1"` |

## macOS（Apple Silicon）安装

1. **前提**：Mac 上已安装 Claude Desktop（`/Applications/Claude.app`）。
2. **拷贝项目**：把整个 `claude-desktop-model-launcher` 文件夹拷到 Mac（或从 GitHub 下载）。
3. **安装 Python**（建议，界面更好用）：到 [python.org](https://www.python.org/downloads/) 下载 macOS 版 Python 3.13 并安装。
   不装也能用：界面会退化成浏览器网页版，功能完全一样。
4. **启动**：双击 `macos/run.command`（首次右键 → 打开 → 打开）。
5. 之后和 Windows 完全一样：左侧选方案 → 「一键切换并启动」→ 在模型选择器选档位聊天。
6. **配置 key**（和 Windows 的 setx 对应）：在终端执行 `open -e ~/.zshrc`，加一行
   ```bash
   export MINIMAX_API_KEY="你的key"
   ```
   保存后回窗口点「检测」即可（不用重启窗口）。或者直接在窗口里用明文 key。

> ⚠ macOS 版本按 Electron 平台标准映射开发，**尚未在 Mac 实机实测**。第一次使用如遇异常，
> 请把窗口底部日志发回，实测清单见 DEVELOPER.md「平台差异」节。

## 协议

[MIT License](LICENSE)
