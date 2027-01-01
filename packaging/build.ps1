# Run from a Windows x64 host with a 3.12 venv, dotnet SDK 10+ and PowerShell 7.
[CmdletBinding()]
param([switch]$NoRestore, [switch]$StageOnly)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root
$deps = Join-Path $root '_work\deps'
New-Item -ItemType Directory -Path $deps -Force | Out-Null
function Get-BuildInput([string]$Name, [string]$Url, [string]$Digest) {
    $file = Join-Path $deps $Name
    if (!(Test-Path -LiteralPath $file)) {
        Invoke-WebRequest -Uri $Url -OutFile $file -TimeoutSec 900
    }
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $Digest) {
        throw "SHA256 mismatch: $file"
    }
}
Get-BuildInput 'python312.zip' 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip' '4ACBED6DD1C744B0376E3B1CF57CE906F9DC9E95E68824584C8099A63025A3C3'
Get-BuildInput 'wv.cab' 'https://msedge.sf.dl.delivery.mp.microsoft.com/filestreamingservice/files/bedba21e-005c-4139-81c2-3d01146d4940/Microsoft.WebView2.FixedVersionRuntime.159.0.4402.78.x64.cab' 'D54077F554CD2C9091184320396A4264DC21507C21C5985B487287AB9840682A'
Get-BuildInput 'inno.zip' 'https://api.nuget.org/v3-flatcontainer/tools.innosetup/6.4.3/tools.innosetup.6.4.3.nupkg' '9D67A2B1155CA5BC825475CEB907AA357C5FEB42E474CFD5347EDDEEF5AD92A5'
Get-BuildInput 'jieba-license.txt' 'https://raw.githubusercontent.com/fxsjy/jieba/master/LICENSE' '18BA0984839F85853B29FADAF992F7DBA8FD0CA0FBEAE34DE2B8735222DC7A37'
$translation = 'https://raw.githubusercontent.com/kira-96/Inno-Setup-Chinese-Simplified-Translation/52c929308ced309500323884beb178ae43893e83'
Get-BuildInput 'ChineseSimplified.isl' "$translation/ChineseSimplified.isl" '6FB157329964F6AB5655BDB4FD79755CB0F88FFC42936E7E9AE9B016E9CB04FD'
Get-BuildInput 'zh-license.txt' "$translation/LICENSE" '02F0DD3B98833040147D01DAF91243C24392A33DDCED674152220B5216782C6A'
if (!(Test-Path "$deps\fixed\Microsoft.WebView2.FixedVersionRuntime.159.0.4402.78.x64\msedgewebview2.exe")) {
    New-Item -ItemType Directory -Path "$deps\fixed" -Force | Out-Null
    expand.exe "$deps\wv.cab" -F:* "$deps\fixed" | Out-Null
    if ($LASTEXITCODE) { throw 'Cannot extract WebView2' }
}
if (!(Test-Path "$deps\inno\tools\ISCC.exe")) {
    Expand-Archive -LiteralPath "$deps\inno.zip" -DestinationPath "$deps\inno"
}
$payload = Join-Path $root ("_work\package-" + [guid]::NewGuid().ToString('N').Substring(0,8))
$env:DOTNET_CLI_HOME = Join-Path $root '.dotnet'
if (!$env:NUGET_PACKAGES) { $env:NUGET_PACKAGES = "$HOME\.nuget\packages" }
$buildArgs = @('desktop','-r','win-x64','-p:SelfContained=true','-p:RuntimeFrameworkVersion=10.0.16')
if (!$NoRestore) {
    dotnet restore @buildArgs
    if ($LASTEXITCODE) { throw 'NuGet restore failed' }
}
dotnet publish @buildArgs -c Release --no-restore -p:UiSmoke=false -p:DebugType=None -p:DebugSymbols=false -o $payload
if ($LASTEXITCODE) { throw 'Self-contained publish failed' }
& .\.venv\Scripts\python.exe packaging\stage.py $payload
if ($LASTEXITCODE) { throw 'Python staging failed' }
$notices = @{
    'dotnet-license.txt' = 'microsoft.netcore.app.runtime.win-x64\10.0.16\LICENSE.TXT'
    'dotnet-notices.txt' = 'microsoft.netcore.app.runtime.win-x64\10.0.16\THIRD-PARTY-NOTICES.TXT'
    'wpf-license.txt' = 'microsoft.windowsdesktop.app.runtime.win-x64\10.0.16\LICENSE'
    'webview2-sdk-license.txt' = 'microsoft.web.webview2\1.0.4402.50\LICENSE.txt'
    'webview2-sdk-notice.txt' = 'microsoft.web.webview2\1.0.4402.50\NOTICE.txt'
}
foreach ($key in $notices.Keys) {
    Copy-Item -LiteralPath (Join-Path $env:NUGET_PACKAGES $notices[$key]) -Destination (Join-Path $payload $key)
}
Copy-Item -LiteralPath "$deps\inno\tools\license.txt" -Destination "$payload\inno-license.txt"
Write-Output "Payload $payload"
if ($StageOnly) { return }
& "$deps\inno\tools\ISCC.exe" /Qp "/DPayload=$payload" "$PSScriptRoot\ChatInsight.iss"
if ($LASTEXITCODE) { throw 'Setup compiler failed' }
$installer = Get-Item "$root\dist\ChatInsight-1.0.0-win11-x64-setup.exe"
$hash = (Get-FileHash $installer.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
"$hash  $($installer.Name)" | Set-Content -Encoding ascii -LiteralPath ($installer.FullName + '.sha256')
Write-Output "$($installer.FullName)  $hash"
