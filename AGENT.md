# AGENT.md —— AI Agent 执行手册（WorkBuddy / Codex / Claude Code 通用）

> **用法**：把本文件全部内容直接交给任意 AI Agent（WorkBuddy、Codex CLI、Claude Code 等），
> Agent 应能仅凭本文件独立完成「查看状态 / 切换并启动 Claude Desktop / 停止 / 诊断」。
> 不要求 Agent 阅读源码；出现本手册未覆盖的异常时，如实报告并附 `/api/logs` 内容，不要自行改代码。

## 0. 任务与红线

常见任务：① 把 Claude Desktop 启动到某个模型方案（profile）；② 停止桌面端；③ 查看当前状态；④ 诊断切换不生效。

**红线（违反即失败；遇到红线冲突直接停下来向用户报告，不要硬来）：**

1. 绝不执行 `taskkill /IM claude.exe`、`pkill -f claude` 等**按进程名**击杀——会误杀 Claude Code CLI 的同名进程。击杀桌面端一律走本工具 API（`POST /api/kill`）。
2. 绝不直接编辑客户端受管配置库（Windows `%LOCALAPPDATA%\Claude-3p\configLibrary\`；macOS `~/Library/Application Support/Claude-3p/configLibrary/`）——切换必须走 API。
3. 绝不把完整 API key 输出到报告/日志/屏幕（只允许 `sk-4c1***` 形式的预览）。
4. 绝不动 `~/.claude/`、`.bashrc`、`~/.zshrc`、系统/用户环境变量。
5. 一切操作通过 127.0.0.1 的 HTTP API 完成，不直接 import 项目 Python 模块操作。

## 1. 前置检查（每次会话开始先做）

```bash
curl -s http://127.0.0.1:8765/api/status
```

- 返回 JSON 且含 `"running"` 字段 → 服务在线，进入第 2 节。
- 连接失败 → 先启动服务（在项目目录）：
  - Windows cmd/PowerShell：`start "" pythonw launcher.py --no-browser`
  - Windows git bash：`pythonw launcher.py --no-browser &`
  - macOS：`nohup python3 launcher.py --no-browser >/dev/null 2>&1 &`
  - 等 2 秒后重试 curl；仍失败则报告用户。

## 2. 查看状态

```bash
curl -s http://127.0.0.1:8765/api/status    # 桌面端运行状态
curl -s http://127.0.0.1:8765/api/profiles  # 全部模型方案
```

`/api/status` 关键字段：`running`（桌面端是否在运行）、`runningProfile`（当前生效的 profile id）、`appDir`、`lastError`。
`/api/profiles` 关键字段：`id`、`name`、`enabled`、`keyResolved`、`keyError`（key 没配上时这里会有提示）。

## 3. 切换并启动桌面端（最常用任务）

1. 查 `/api/profiles`，按用户意图（如「切 DeepSeek」）找到对应 id（用 `name` 匹配）。
2. 若该 profile `enabled == false` → 先启用：`POST /api/profiles/<id>/toggle`。
3. 切换并启动：

```bash
curl -s -X POST http://127.0.0.1:8765/api/launch -d "{\"profileId\":\"<id>\"}"
```

   预期 10 秒内返回 `{"ok": true, ...}`。
4. **三证据校验（全部满足才算成功）**：
   - 返回体 `ok == true`；
   - 返回体 `log` 里出现「桌面端已启动」；
   - 再查 `/api/status`，`running == true` 且 `runningProfile == <id>`。

**失败分支表：**

| `ok:false` 时的 error | 处理 |
|---|---|
| `profile 已停用，请先启用` | 先 `POST /api/profiles/<id>/toggle` 再重试 |
| `环境变量 XXX 不存在…` | 告诉用户配 key：Windows `setx XXX "key"`；macOS 在 `~/.zshrc` 加 `export XXX="key"`。或让用户在 GUI 改用明文 key |
| `找不到 Claude Desktop 启动器/不存在` | 客户端未安装或路径变了，报告用户 |
| `启动超时…` | 等 3 秒再查一次 `/api/status`；仍 `running:false` 则报告用户并附日志 |
| `仍有桌面端进程存活…` | 报告用户手动关闭 Claude Desktop 后重试 |

## 4. 停止桌面端

```bash
curl -s -X POST http://127.0.0.1:8765/api/kill
```

预期 `{"ok": true}`；再查 `/api/status` 确认 `running == false`。

## 5. 诊断指南

- **「切了还是旧端点」**：拉日志 `curl -s "http://127.0.0.1:8765/api/logs?since=0"`，确认有「开始切换」「写入受管配置: 受管配置已切换」「启动结果: 桌面端已启动」。若桌面端是用户用任务管理器/其他方式直启的，切换不生效属预期——必须由本工具启动。
- **「模型选择器为空」**：该网关的模型名被客户端过滤（客户端只接受 Anthropic 风格路由名）——建议用户换 DeepSeek / MiniMax / 官方方案。
- **key 状态**：看 `/api/profiles` 的 `keyResolved` / `keyError`；`keyError` 非空按第 3 节失败分支处理。
- **日志里有「未检测到 3p 受管配置库…仅注入环境变量」**：属预期降级（非 3p 版客户端走纯环境变量注入），继续观察客户端行为即可。

## 6. 汇报格式（每次任务结束，向用户/主控报告）

1. **做了什么**（一句话）；
2. **依据**：哪个 API 返回了什么关键字段；
3. **三证据校验结果**（ok / log / status）；
4. **红线声明**：未做任何红线操作（如有越界风险，列出并请示）。

## 7. macOS 备注

- 前提：Mac 上已安装 Claude Desktop（`/Applications/Claude.app`）；服务用 `python3` 启动。
- API 与命令与上述完全一致（端口、路径、响应结构相同）。
- macOS 支持**未经实机实测**：如遇异常，如实报告并附 `/api/logs` 内容与 `ps -Ao pid=,command=` 中 Claude 相关行，不要自行修改代码后声称已修复。
