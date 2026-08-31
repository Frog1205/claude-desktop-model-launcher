# 还原开始菜单 Claude 快捷方式。
#
# 默认：用 config\backups\ 里最新的备份 .bak 覆盖顶层 Claude.lnk。
# 参数 -ResetToOriginal：无视备份，直接重建为指向原始 claude.exe 的标准快捷方式。
# 运行方式：powershell -ExecutionPolicy Bypass -File scripts\rollback_start_menu.ps1 [-ResetToOriginal]

param(
    [switch]$ResetToOriginal
)

$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$backupDir   = Join-Path $projectRoot "config\backups"
$lnkPath     = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Claude.lnk"
$claudeRoot  = Join-Path $env:LOCALAPPDATA "AnthropicClaude"
$claudeExe   = Join-Path $claudeRoot "claude.exe"

Write-Host "== Claude Desktop 模型启动器：还原开始菜单 =="

# 还原前把当前（已被接管的）快捷方式再备一份，防止误操作
if (Test-Path -LiteralPath $lnkPath) {
    $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $safetyBak = Join-Path $backupDir ("Current-Claude.lnk." + $stamp + ".bak")
    if (-not (Test-Path -LiteralPath $backupDir)) {
        New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
    }
    Copy-Item -LiteralPath $lnkPath -Destination $safetyBak -Force
    Write-Host "当前快捷方式已另存 -> $safetyBak"
}

if ($ResetToOriginal) {
    # 双保险：重建标准形态快捷方式（直指根 claude.exe，无参数）
    if (-not (Test-Path -LiteralPath $claudeExe)) {
        Write-Host "[错误] 找不到 Claude Desktop 启动器：$claudeExe" -ForegroundColor Red
        exit 1
    }
    $ws = New-Object -ComObject WScript.Shell
    $sc = $ws.CreateShortcut($lnkPath)
    $sc.TargetPath       = $claudeExe
    $sc.Arguments        = ""
    $sc.WorkingDirectory = $claudeRoot
    $sc.IconLocation     = "$claudeExe,0"
    $sc.Description      = "Desktop application for Claude.ai"
    $sc.Save()
    Write-Host "[完成] 已重建为原始 Claude Desktop 快捷方式" -ForegroundColor Green
} else {
    # 默认：用最新备份还原
    $latest = Get-ChildItem -LiteralPath $backupDir -Filter "Programs-Claude.lnk.*.bak" -ErrorAction SilentlyContinue |
        Sort-Object Name -Descending | Select-Object -First 1
    if (-not $latest) {
        Write-Host "[错误] 没有找到备份文件。可改用 -ResetToOriginal 参数重建原始快捷方式。" -ForegroundColor Red
        exit 1
    }
    Copy-Item -LiteralPath $latest.FullName -Destination $lnkPath -Force
    Write-Host ("[完成] 已用备份还原 -> " + $latest.Name) -ForegroundColor Green
}
