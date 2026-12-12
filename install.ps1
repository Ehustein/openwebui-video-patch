# Open WebUI 视频补丁 - Windows 启动器
# 用法: .\install.ps1 apply   /   .\install.ps1 status   /   .\install.ps1 revert
$Script = Join-Path $PSScriptRoot "patch_openwebui_video.py"

$candidates = @(
    "$env:APPDATA\open-webui\python\python.exe",   # Windows 独立安装包
    "python"                                        # 系统 / pip 环境
)

foreach ($py in $candidates) {
    if (Get-Command $py -ErrorAction SilentlyContinue) {
        & $py $Script @args
        exit $LASTEXITCODE
    }
}
Write-Error "未找到可用的 Python（既没有独立版安装包，也没有系统 Python）"