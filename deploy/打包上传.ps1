$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$out = Join-Path $root "deploy.zip"
if (Test-Path $out) { Remove-Item $out -Force }

$stage = Join-Path $env:TEMP ("lymtrix_deploy_" + [guid]::NewGuid().ToString("N").Substring(0, 8))
New-Item -ItemType Directory -Path $stage | Out-Null

# 打包时一律换成纯英文名：Windows 打的 zip 在 Linux 上解包会把中文名解成乱码
$map = @(
    @{ src = "server.py";            dst = "server.py" },
    @{ src = "store_sqlite.py";      dst = "store_sqlite.py" },
    @{ src = "crypto_store.py";      dst = "crypto_store.py" },
    @{ src = "工作台.html";           dst = "index.html" },
    @{ src = "管理后台.html";         dst = "admin.html" },
    @{ src = "种子数据.json";          dst = "seed.json" },
    @{ src = "digest.py";            dst = "digest.py" },
    @{ src = "部署\lymtrix.service";  dst = "lymtrix.service" },
    @{ src = "部署\Caddyfile";        dst = "Caddyfile" },
    @{ src = "部署\服务器部署.md";      dst = "DEPLOY.md" }
)

# 注意：config.json 不打包 —— 服务器上那份可能含 crypto.key/邀请码/日报设置，
# 覆盖了会导致数据读不出来。首次部署请照 部署\服务器部署.md 手工放。
if (-not (Test-Path -LiteralPath (Join-Path $root "config.json"))) {
    if (Test-Path -LiteralPath (Join-Path $root "飞书配置.json")) {
        Copy-Item -LiteralPath (Join-Path $root "飞书配置.json") -Destination (Join-Path $root "config.json") -Force
        Write-Host "  * 已生成 config.json（飞书配置.json 的英文副本）" -ForegroundColor DarkGray
    }
}

$copied = 0
foreach ($m in $map) {
    $src = Join-Path $root $m.src
    if (Test-Path -LiteralPath $src) {
        Copy-Item -LiteralPath $src -Destination (Join-Path $stage $m.dst) -Force
        $copied++
        $shown = $m.src
        if ($m.src -ne $m.dst) { $shown = "$($m.src)  →  $($m.dst)" }
        Write-Host ("  + " + $shown) -ForegroundColor DarkGray
    }
}
if ($copied -eq 0) {
    Write-Host "没找到要打包的文件，确认脚本放在 飞书\部署\ 目录下。" -ForegroundColor Red
    if (-not [Console]::IsInputRedirected) { Read-Host "按回车关闭" }
    exit 1
}

Compress-Archive -Path (Join-Path $stage "*") -DestinationPath $out -Force
Remove-Item -LiteralPath $stage -Recurse -Force

$kb = [int]((Get-Item $out).Length / 1KB)
Write-Host ""
Write-Host ("已生成 " + $out + "  (" + $kb + " KB，" + $copied + " 个文件，全部纯英文名)") -ForegroundColor Green
Write-Host ""
Write-Host "下一步，上传到服务器（把 1.2.3.4 换成你的服务器 IP）：" -ForegroundColor Cyan
Write-Host "   scp deploy.zip root@1.2.3.4:/tmp/"
Write-Host ""
Write-Host "传完照着 部署\服务器部署.md 第三到第五步做。"
Write-Host ""
if (-not [Console]::IsInputRedirected) { Read-Host "按回车关闭" }
