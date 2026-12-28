<#
.SYNOPSIS
    发运单生成器 一键打包（安装包版）：onedir 构建 → 签主 EXE → Inno Setup 安装包 → 签 setup。
.DESCRIPTION
    只构建安装包所需的 onedir 产物；使用说明、配置说明、更新日志由 installer.iss 一并打包。
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File _local\packaging\build_release.ps1
    powershell -ExecutionPolicy Bypass -File _local\packaging\build_release.ps1 -SkipSign
#>
param(
    [string]$Python = 'D:\Program Files\Python311\python.exe',
    [string]$CertThumbprint = 'C5182106A62FD0B978F24BAD9AA6457FEE9E508F',
    [switch]$SkipSign
)

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = (Resolve-Path (Join-Path $here '..\..')).Path

function Fail($msg) { Write-Host "ERROR: $msg" -ForegroundColor Red; exit 1 }
function Step($msg) { Write-Host "`n=== $msg ===" -ForegroundColor Cyan }

if (-not (Test-Path $Python)) { Fail "找不到 Python：$Python" }
$versionPy = Join-Path $root 'version.py'
if (-not (Test-Path $versionPy)) { Fail "找不到 version.py" }
$m = Select-String -Path $versionPy -Pattern "APP_VERSION\s*=\s*['""]([^'""]+)['""]"
if (-not $m) { Fail "无法从 version.py 读取 APP_VERSION" }
$version = $m.Matches[0].Groups[1].Value
Write-Host "版本：$version"

$onedirSpec = Join-Path $here "发运单生成器v${version}-onedir.spec"
$iss = Join-Path $here 'installer.iss'
if (-not (Test-Path $onedirSpec)) { Fail "缺少 onedir spec：$onedirSpec" }
if (-not (Test-Path $iss)) { Fail "缺少 installer.iss" }

$isccCandidates = @(
    (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 7\ISCC.exe'),
    'C:\Program Files\Inno Setup 7\ISCC.exe',
    'C:\Program Files (x86)\Inno Setup 7\ISCC.exe',
    'C:\Program Files (x86)\Inno Setup 6\ISCC.exe'
)
$iscc = $isccCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { Fail "找不到 ISCC.exe（请安装 Inno Setup）" }

$signtoolCmd = Get-Command signtool -ErrorAction SilentlyContinue
$signtool = if ($signtoolCmd) { $signtoolCmd.Source } else { $null }
if (-not $signtool) {
    $signtool = Get-ChildItem 'C:\Program Files (x86)\Windows Kits\10\bin\x64' -Filter signtool.exe -ErrorAction SilentlyContinue |
        Select-Object -First 1 -ExpandProperty FullName
}
$cert = Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert -ErrorAction SilentlyContinue |
    Where-Object { $_.Thumbprint -eq $CertThumbprint } | Select-Object -First 1
$doSign = (-not $SkipSign) -and $signtool -and $cert
if (-not $SkipSign -and -not $doSign) {
    Write-Host "WARNING: 未找到签名证书或 signtool，跳过签名（可用 -SkipSign 显式跳过）" -ForegroundColor Yellow
}

function Sign-File($path) {
    if (-not $doSign) { return }
    if (-not (Test-Path $path)) { Fail "待签名文件不存在：$path" }
    Write-Host "签名：$path"
    & $signtool sign /sha1 $CertThumbprint /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 $path
    if ($LASTEXITCODE -ne 0) {
        Write-Host "时间戳失败，改为不带时间戳重签" -ForegroundColor Yellow
        & $signtool sign /sha1 $CertThumbprint /fd SHA256 $path
        if ($LASTEXITCODE -ne 0) { Fail "签名失败：$path" }
    }
    $status = (Get-AuthenticodeSignature $path).Status
    Write-Host "签名状态：$status"
    if ($status -ne 'Valid') { Fail "签名无效：$path（$status）" }
}

$dist = Join-Path $root 'dist'
$onedirDir = Join-Path $dist "ShippingOrderGenerator${version}"
$onedirExe = Join-Path $onedirDir "ShippingOrderGenerator.exe"
$setup = Join-Path $dist "installer\ShippingOrderGenerator-${version}-setup.exe"

Step "构建 onedir"
& $Python -m PyInstaller --noconfirm $onedirSpec
if ($LASTEXITCODE -ne 0) { Fail "onedir 构建失败" }

# 清理 onedir 根与 dist 根运行期残留（绝不触碰 _internal\config 出厂种子），
# 防止测试运行产生的 config/progress 混入安装包并覆盖用户已有配置
$runtimeArtifacts = @(
    (Join-Path $onedirDir 'config'),
    (Join-Path $onedirDir 'progress'),
    (Join-Path $onedirDir 'error.log'),
    (Join-Path $onedirDir 'app.lock'),
    (Join-Path $dist 'config'),
    (Join-Path $dist 'error.log')
)
foreach ($p in $runtimeArtifacts) {
    if (Test-Path $p) { Remove-Item $p -Recurse -Force }
}

# 构建安装包前强校验：根级运行期 config/progress 必须不存在，杜绝覆盖用户配置
foreach ($forbidden in @((Join-Path $onedirDir 'config'), (Join-Path $onedirDir 'progress'))) {
    if (Test-Path $forbidden) {
        Fail "onedir 根目录残留运行期数据，已中止打包以防覆盖用户配置：$forbidden"
    }
}
if (-not (Test-Path (Join-Path $onedirDir '_internal\config\entity_definition.json'))) {
    Fail "缺少出厂配置种子：_internal\config\entity_definition.json"
}

Sign-File $onedirExe

Step "编译安装包（含使用说明/更新日志）"
& $iscc "/DAppVersion=$version" $iss
if ($LASTEXITCODE -ne 0) { Fail "Inno Setup 编译失败" }

Sign-File $setup

Step "产物汇总"
$rows = foreach ($o in @($onedirExe, $setup)) {
    if (Test-Path $o) {
        $item = Get-Item $o
        [PSCustomObject]@{
            文件 = $item.FullName
            MB   = [math]::Round($item.Length / 1MB, 1)
            签名 = if ($doSign) { (Get-AuthenticodeSignature $o).Status } else { '-' }
        }
    } else {
        Write-Host "缺少产物：$o" -ForegroundColor Yellow
    }
}
$rows | Format-Table -AutoSize
Write-Host "`n完成。" -ForegroundColor Green
