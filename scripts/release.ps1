#!/usr/bin/env pwsh
<#
.SYNOPSIS
    发运单生成器 一键构建、校验、发布 GitHub Release 与推送 johnhowe.online 更新清单脚本（pwsh 7+）。

.EXAMPLE
    # 仅本地构建与生成 latest.json / SHA256SUMS.txt 预演（不推送远程）
    pwsh ./scripts/release.ps1 -Notes "新增在线检查更新与一键静默覆盖升级" -DryRun

    # 正式发布（默认服务器仅托管 ~1KB 的 latest.json，安装包 100% 走 GitHub Releases，0 服务器包流量）
    pwsh ./scripts/release.ps1 -Notes "新增在线检查更新与一键静默覆盖升级"

    # 可选：若希望服务器仅在 GitHub 不可达时作为 fallback_url 兜底（平时仍 0 流量）
    pwsh ./scripts/release.ps1 -Notes "..." -FallbackMirrorOnServer
#>
[CmdletBinding()]
param(
    [string]$Notes = "",
    [string]$NotesFile = "",
    [string]$MinSupportedVersion = "2.8.0",
    [switch]$Mandatory,
    [switch]$FallbackMirrorOnServer,
    [string]$Python = "D:\Program Files\Python311\python.exe",
    [switch]$SkipSign,
    [switch]$SkipTests,
    [switch]$SkipBuild,
    [switch]$SkipGithub,
    [switch]$SkipServer,
    [switch]$DryRun,
    [string]$SshHost = "62.234.0.69",
    [string]$RemoteUpdatesRoot = "/opt/1panel/apps/openresty/openresty/www/sites/johnhowe.online/updates",
    [string]$BaseUpdatesUrl = "https://johnhowe.online/updates",
    [string]$GithubRepo = "johnhowe197/fayundan-generator"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$VersionPy = Join-Path $RepoRoot "version.py"
$IssPath = Join-Path $RepoRoot "_local\packaging\installer.iss"
$BuildPs1 = Join-Path $RepoRoot "_local\packaging\build_release.ps1"
$ReleaseOutDir = Join-Path $RepoRoot "dist\release"

if (-not (Test-Path $Python)) {
    $pyCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($pyCmd) { $Python = $pyCmd.Source }
}

Write-Host "==> [1/6] 校验版本号一致性..." -ForegroundColor Cyan
$verMatch = Select-String -Path $VersionPy -Pattern "APP_VERSION\s*=\s*['""]([^'""]+)['""]"
if (-not $verMatch) { throw "无法从 version.py 解析 APP_VERSION" }
$Version = $verMatch.Matches[0].Groups[1].Value

$issMatch = Select-String -Path $IssPath -Pattern '#define\s+AppVersion\s+"([^"]+)"'
if (-not $issMatch) { throw "无法从 installer.iss 解析 AppVersion" }
$IssVersion = $issMatch.Matches[0].Groups[1].Value

if ($Version -ne $IssVersion) {
    throw "版本号不一致：version.py=$Version，installer.iss=$IssVersion，请先同步！"
}
$Tag = "v$Version"
Write-Host "    统一版本号：$Version ($Tag)" -ForegroundColor Green

if ($NotesFile) {
    $Notes = (Get-Content -Path $NotesFile -Raw -Encoding UTF8).Trim()
}
if (-not $Notes) {
    $Notes = "发运单生成器 $Tag 正式发布。"
}

if (-not $SkipTests) {
    Write-Host "==> [2/6] 运行预提交验证与自动化测试..." -ForegroundColor Cyan
    Push-Location $RepoRoot
    try {
        & $Python pre_commit_verify.py
        if ($LASTEXITCODE -ne 0) { throw "pre_commit_verify.py 失败" }
        & $Python run_tests.py
        if ($LASTEXITCODE -ne 0) { throw "run_tests.py 失败" }
    } finally { Pop-Location }
}

if (-not $SkipBuild) {
    Write-Host "==> [3/6] 构建 onedir 与 Inno Setup 安装包..." -ForegroundColor Cyan
    $buildParams = @{ Python = $Python }
    if ($SkipSign) { $buildParams["SkipSign"] = $true }
    & $BuildPs1 @buildParams
    if ($LASTEXITCODE -ne 0) { throw "安装包构建失败" }
}

$AssetFilename = "ShippingOrderGenerator-$Version-setup.exe"
$BuiltSetup = Join-Path $RepoRoot "dist\installer\$AssetFilename"
if (-not (Test-Path $BuiltSetup)) {
    throw "未找到构建产物：$BuiltSetup"
}

Write-Host "==> [4/6] 整理发布产物、计算 SHA-256 并生成 latest.json..." -ForegroundColor Cyan
New-Item -ItemType Directory -Path $ReleaseOutDir -Force | Out-Null
$AssetPath = Join-Path $ReleaseOutDir $AssetFilename
Copy-Item -Path $BuiltSetup -Destination $AssetPath -Force

$Sha256 = (Get-FileHash -Path $AssetPath -Algorithm SHA256).Hash.ToLowerInvariant()
$FileSize = (Get-Item -Path $AssetPath).Length
$PubDate = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")

$ShaSumsPath = Join-Path $ReleaseOutDir "SHA256SUMS.txt"
"$($Sha256.ToUpperInvariant())  $AssetFilename" | Set-Content -Path $ShaSumsPath -Encoding UTF8

$GithubDownloadUrl = "https://github.com/$GithubRepo/releases/download/$Tag/$AssetFilename"
$MirrorUrl = "$BaseUpdatesUrl/packages/fayundan-generator/$AssetFilename"
$PrimaryUrl = $GithubDownloadUrl
$FallbackUrl = if ($FallbackMirrorOnServer) { $MirrorUrl } else { $null }

$AssetEntry = [ordered]@{
    kind = "inno_setup"
    filename = $AssetFilename
    url = $PrimaryUrl
    sha256 = $Sha256
    size = $FileSize
}
if ($FallbackUrl) {
    $AssetEntry["fallback_url"] = $FallbackUrl
}

$ManifestObj = [ordered]@{
    schema_version = 1
    app = "fayundan-generator"
    version = $Version
    channel = "stable"
    min_supported_version = $MinSupportedVersion
    mandatory = [bool]$Mandatory
    pub_date = $PubDate
    notes = $Notes
    release_page = "https://github.com/$GithubRepo/releases/tag/$Tag"
    assets = [ordered]@{
        windows_x64 = $AssetEntry
    }
}
$LatestJsonPath = Join-Path $ReleaseOutDir "latest.json"
$ManifestObj | ConvertTo-Json -Depth 6 | Set-Content -Path $LatestJsonPath -Encoding UTF8

Write-Host "    产物：$AssetPath ($FileSize 字节)" -ForegroundColor Green
Write-Host "    SHA256：$Sha256" -ForegroundColor Green
Write-Host "    清单：$LatestJsonPath" -ForegroundColor Green

if ($DryRun) {
    Write-Host "==> DryRun 模式结束，未推送到 GitHub 或服务器。" -ForegroundColor Yellow
    exit 0
}

if (-not $SkipGithub) {
    Write-Host "==> [5/6] 发布到 GitHub Releases ($Tag)..." -ForegroundColor Cyan
    gh release view $Tag -R $GithubRepo *> $null
    if ($LASTEXITCODE -eq 0) {
        gh release upload $Tag $AssetPath $ShaSumsPath $LatestJsonPath -R $GithubRepo --clobber
    } else {
        gh release create $Tag $AssetPath $ShaSumsPath $LatestJsonPath -R $GithubRepo `
            --title "$Tag — 发运单生成器" `
            --notes $Notes
    }
    if ($LASTEXITCODE -ne 0) { throw "GitHub Release 发布失败" }
}

if (-not $SkipServer) {
    Write-Host "==> [6/6] 原子推送更新清单到 $SshHost ($RemoteUpdatesRoot)..." -ForegroundColor Cyan
    if ($FallbackMirrorOnServer) {
        $remotePkg = "$RemoteUpdatesRoot/packages/fayundan-generator/$AssetFilename"
        scp $AssetPath "${SshHost}:${remotePkg}.tmp"
        if ($LASTEXITCODE -ne 0) { throw "上传安装包到备用镜像失败" }
        ssh $SshHost "mv -f '$remotePkg.tmp' '$remotePkg'"
        if ($LASTEXITCODE -ne 0) { throw "原子切换备用镜像安装包失败" }
    }

    $remoteJson = "$RemoteUpdatesRoot/fayundan-generator/latest.json"
    scp $LatestJsonPath "${SshHost}:${remoteJson}.tmp"
    if ($LASTEXITCODE -ne 0) { throw "上传 latest.json 失败" }
    ssh $SshHost "mv -f '$remoteJson.tmp' '$remoteJson'"
    if ($LASTEXITCODE -ne 0) { throw "原子切换 latest.json 失败" }

    Write-Host "==> 验证线上清单可达性..." -ForegroundColor Cyan
    $liveUrl = "$BaseUpdatesUrl/fayundan-generator/latest.json"
    $live = Invoke-RestMethod -Uri $liveUrl -TimeoutSec 15
    if ($live.version -ne $Version) {
        throw "线上清单版本校验失败：期望 $Version，实际 $($live.version)"
    }
    Write-Host "    线上清单验证通过：$liveUrl (version=$($live.version))" -ForegroundColor Green
}

Write-Host "`n发布完成：$Tag" -ForegroundColor Green
