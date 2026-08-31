# 接管开始菜单 Claude 图标：
# 点击开始菜单的 Claude → 打开「Claude Desktop 模型启动器」GUI → 选模型 → 启动对应后端。
#
# 说明：
# - 只接管顶层 Programs\Claude.lnk（Squirrel 应用更新会重建 Anthropic\Claude.lnk，但不会动顶层这个）。
# - 接管前自动把原快捷方式备份到 项目\config\backups\，可用 rollback_start_menu.ps1 还原。
# - 运行方式：powershell -ExecutionPolicy Bypass -File scripts\take_over_start_menu.ps1

$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$launcherPy  = Join-Path $projectRoot "launcher.py"
$backupDir   = Join-Path $projectRoot "config\backups"
$lnkPath     = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Claude.lnk"
$claudeRoot  = Join-Path $env:LOCALAPPDATA "AnthropicClaude"
$iconPath    = Join-Path $claudeRoot "app.ico"

Write-Host "== Claude Desktop 模型启动器：接管开始菜单 =="

# 1. 校验启动器文件
if (-not (Test-Path -LiteralPath $launcherPy)) {
    Write-Host "[错误] 找不到 launcher.py：$launcherPy" -ForegroundColor Red
    exit 1
}

# 2. 定位 pythonw.exe（无控制台窗口）
$pythonw = $null
$cmd = Get-Command pythonw.exe -ErrorAction SilentlyContinue
if ($cmd) { $pythonw = $cmd.Source }
if (-not $pythonw -or -not (Test-Path -LiteralPath $pythonw)) {
    $candidate = Join-Path $env:LOCALAPPDATA "Programs\Python\Python313\pythonw.exe"
    if (Test-Path -LiteralPath $candidate) { $pythonw = $candidate }
}
if (-not $pythonw) {
    Write-Host "[错误] 找不到 pythonw.exe，请确认已安装系统 Python（Python313）" -ForegroundColor Red
    exit 1
}
Write-Host "pythonw: $pythonw"

# 3. 备份原快捷方式
if (Test-Path -LiteralPath $lnkPath) {
    if (-not (Test-Path -LiteralPath $backupDir)) {
        New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
    }
    $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $bak = Join-Path $backupDir ("Programs-Claude.lnk." + $stamp + ".bak")
    Copy-Item -LiteralPath $lnkPath -Destination $bak -Force
    Write-Host "已备份原快捷方式 -> $bak"
} else {
    Write-Host "[提示] 顶层 Claude 快捷方式不存在，将直接创建"
}

# 4. 重写快捷方式：指向 pythonw 运行 launcher.py（图标保留 Claude 原样）
$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($lnkPath)
$sc.TargetPath       = $pythonw
$sc.Arguments        = '"' + $launcherPy + '"'
$sc.WorkingDirectory = $projectRoot
$sc.IconLocation     = "$iconPath,0"
$sc.Description      = "Claude Desktop 模型启动器"
$sc.Save()

Write-Host "[完成] 开始菜单 Claude 图标已指向模型启动器 GUI" -ForegroundColor Green
Write-Host "现在点击开始菜单的 Claude 图标，会先打开选模型界面。"
Write-Host "如需还原，运行：scripts\rollback_start_menu.ps1"
