# 一键建表.ps1
# 读取同目录下的 凭据.txt（第 1 行 app_id，第 2 行 app_secret），
# 创建多维表格 Base、四张数据表、43 行示例数据、3 个视图，并写 飞书配置.json。
# Secret 只在本进程内传递，不回显、不落日志。

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$credPath = Join-Path $PSScriptRoot "凭据.txt"
if (-not (Test-Path $credPath)) {
    Write-Host "缺少 凭据.txt" -ForegroundColor Red
    Write-Host "请建一个文本文件，第 1 行写 app_id，第 2 行写 app_secret。"
    exit 1
}

$lines = @(Get-Content $credPath -Encoding UTF8 | ForEach-Object { $_.Trim() } | Where-Object { $_ -ne "" })
if ($lines.Count -lt 2) {
    Write-Host "凭据.txt 需要两行：第 1 行 app_id，第 2 行 app_secret" -ForegroundColor Red
    exit 1
}
$appId  = $lines[0]
$secret = $lines[1]

$py = "C:\Users\LYHch\AppData\Local\Programs\Python\Python313\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

Write-Host ""
Write-Host "App ID : $appId"
Write-Host "Secret : 已读取（不回显）"
Write-Host "Python : $py"
Write-Host ""

& $py -u setup_bitable.py --app-id $appId --app-secret $secret
$code = $LASTEXITCODE

Write-Host ""
if ($code -eq 0) {
    Write-Host "完成。配置文件：飞书配置.json" -ForegroundColor Green
} else {
    Write-Host "失败（退出码 $code），把上面的报错发给助手。" -ForegroundColor Red
}
exit $code
