# 启动模型体验（局域网可访问）
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "已生成 .env，请先填好 Key 再重新运行。" -ForegroundColor Yellow
    exit 1
}

$ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object {
        $_.IPAddress -notlike "127.*" -and
        $_.IPAddress -notlike "169.254.*" -and
        $_.InterfaceAlias -notmatch "VMnet|Loopback|vEthernet"
    } |
    Select-Object -ExpandProperty IPAddress

Write-Host ""
Write-Host "模型体验已启动" -ForegroundColor Green
Write-Host "  本机：   http://127.0.0.1:8300"
foreach ($ip in $ips) {
    Write-Host "  局域网： http://${ip}:8300"
}
Write-Host "  访问口令：见 .env 里的 APP_PASSWORD（留空则不需要）"
Write-Host ""
Write-Host "按 Ctrl+C 停止服务" -ForegroundColor DarkGray
Write-Host ""

uv run uvicorn app.main:app --host 0.0.0.0 --port 8300
