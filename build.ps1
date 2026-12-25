#requires -Version 7.0
[CmdletBinding()]
param(
    [string]$OutputPath,
    [string]$BuildRoot,
    [string]$WebRoot
)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
$root = $PSScriptRoot
if (!$OutputPath) { $OutputPath = Join-Path $root "发布助手.exe" }
if (!$BuildRoot) { $BuildRoot = Join-Path $root ".build" }
if (!$WebRoot) { $WebRoot = Join-Path $root "web" }
$OutputPath = [IO.Path]::GetFullPath($OutputPath, $PWD.Path)
$BuildRoot = [IO.Path]::GetFullPath($BuildRoot, $PWD.Path)
$WebRoot = (Get-Item -LiteralPath $WebRoot).FullName
if (![IO.Path]::GetExtension($OutputPath).Equals('.exe', [StringComparison]::OrdinalIgnoreCase)) {
    throw '输出路径须为单个 EXE 文件。'
}
$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$hostDir = Join-Path $root "host"
$sdk = Join-Path $hostDir "sdk"
$version = (Get-Content -Raw -LiteralPath (Join-Path $root "VERSION")).Trim()
if ($version -notmatch '^\d+\.\d+\.\d+$') { throw "VERSION 需使用三段数字。" }
$icon = Join-Path $root "app.ico"
$manifest = Join-Path $hostDir 'app.manifest'
$config = "Relay-" + $version + "-" + [guid]::NewGuid().ToString('N').Substring(0,8)
$work = Join-Path $BuildRoot $config
$bundle = Join-Path $work "files"
$engine = Join-Path $bundle "engine"
$dist = Join-Path $work "backend"
$ui = Join-Path $bundle "web"
$target = Join-Path $work "Relay.exe"
$hashes = Join-Path $work "checksums.txt"
$zip = Join-Path $work "contents.zip"
$meta = Join-Path $work "AssemblyInfo.cs"
$sources = @("backend.py", "desktop_core.py", "ship.py", "app.ico", "VERSION", "host\Launcher.cs", "host\Folder.cs", "host\RelayWindow.cs", "host\app.manifest")
foreach ($name in $sources) {
    if (!(Test-Path -LiteralPath (Join-Path $root $name) -PathType Leaf)) { throw "缺少文件 $name" }
}
if (!(Test-Path -LiteralPath (Join-Path $WebRoot 'index.html') -PathType Leaf)) { throw '未找到前端入口。' }
$page = Get-Content -Raw -LiteralPath (Join-Path $WebRoot 'index.html')
foreach ($asset in [regex]::Matches($page, '(?:src|href)\s*=\s*["'']([^"'']+)["'']')) {
    $url = $asset.Groups[1].Value
    if ($url.StartsWith('#') -or $url.StartsWith('data:')) { continue }
    $local = $url.Split([char[]]'?#')[0]
    if ($local -match '(^[\\/]|:|(?:^|[\\/])\.\.([\\/]|$))' -or
        !(Test-Path -LiteralPath (Join-Path $WebRoot $local) -PathType Leaf)) {
        throw "缺少本地界面资源或出现外部链接 $url"
    }
}
if (!(Test-Path -LiteralPath $csc -PathType Leaf)) { throw '缺少 .NET Framework x64 编译器。' }
$expected = @{
    'Microsoft.Web.WebView2.Core.dll' = '88A3B62F45225A811CDB85DF6DFD95C2BFF9A0E43E3B04F813B125EACA56CC9F'
    'Microsoft.Web.WebView2.WinForms.dll' = '29FC954C3FDE1749817D158F3DD5EBE9EFD3B3CE9708D86092FB1E9F023A1CB0'
    'WebView2Loader.dll' = '462B36FD1BE6CA9F7563466A89E57C41EF4A4DEF3E0A84FA885D203AEA4A3AAF'
    'LICENSE.txt' = '0AF8F1B807512AAE39C2AC1AA4D0CAE65CABECB6FD554B8439A5162A0D6ECA55'
    'NOTICE.txt' = '106423785C5B7EBA0A8E61D1837F2132E9C828E20AD530F565D981C1DF60DD90'
}
foreach ($name in $expected.Keys) {
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $sdk $name)).Hash -ne $expected[$name]) {
        throw "本机 WebView2 SDK 校验失败 $name"
    }
}
$python = (Get-Command python -CommandType Application | Select-Object -First 1).Source
$licenses = & $python -B -c "from pathlib import Path;import sys,struct,importlib.metadata as m;assert sys.version_info>=(3,11) and struct.calcsize('P')==8;print(Path(sys.base_prefix,'LICENSE.txt'));d=m.distribution('PyInstaller');assert d.version.startswith('6.');print(next(str(d.locate_file(f)) for f in d.files if f.name=='COPYING.txt'))"
if ($LASTEXITCODE) { throw '需要 x64 Python 3.11 或更高版本及 PyInstaller 6。' }
New-Item -ItemType Directory -Path $ui, $dist -Force | Out-Null
foreach ($name in $expected.Keys) {
    Copy-Item -LiteralPath (Join-Path $sdk $name) -Destination $bundle
}
Copy-Item -LiteralPath $licenses[0] -Destination (Join-Path $bundle 'Python-LICENSE.txt')
Copy-Item -LiteralPath $licenses[1] -Destination (Join-Path $bundle 'PyInstaller-COPYING.txt')
# Only ship browser assets. Never include state, Git metadata, keys, local fixtures or CI output.
foreach ($file in (Get-ChildItem -LiteralPath $WebRoot -File -Recurse)) {
    $relative = [IO.Path]::GetRelativePath($WebRoot, $file.FullName)
    if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint -or
        $relative -match '(^|[\\/])(\.|node_modules[\\/])' -or
        $file.Extension -notin '.html','.js','.mjs','.svg','.css','.woff2','.webp','.png','.ico','.txt') {
        throw "发现非发布资源，请移出 web 文件夹 $relative"
    }
    $dst = Join-Path $ui $relative
    New-Item -ItemType Directory -Path (Split-Path -Parent $dst) -Force | Out-Null
    Copy-Item -LiteralPath $file.FullName -Destination $dst
}

@"
using System.Reflection;
[assembly: AssemblyTitle("发布助手 · Relay")]
[assembly: AssemblyProduct("Relay")]
[assembly: AssemblyVersion("$version.0")]
[assembly: AssemblyFileVersion("$version.0")]
[assembly: AssemblyInformationalVersion("$version")]
"@ | Set-Content -LiteralPath $meta -Encoding utf8
$compiler = @("/nologo", "/platform:x64", "/codepage:65001", "/optimize+", "/warnaserror+", "/r:System.Windows.Forms.dll")
$webCore = Join-Path $bundle "Microsoft.Web.WebView2.Core.dll"
$webForms = Join-Path $bundle "Microsoft.Web.WebView2.WinForms.dll"
$shell = Join-Path $bundle 'RelayShell.dll'
& $csc @compiler /target:library "/out:$shell" "/r:$webCore" "/r:$webForms" /r:System.Web.Extensions.dll /r:System.Drawing.dll $meta (Join-Path $hostDir "RelayWindow.cs") (Join-Path $hostDir "Folder.cs")
if ($LASTEXITCODE) { throw '桌面窗口编译失败。' }

Push-Location -LiteralPath $root
try {
    & $python -B -m PyInstaller --log-level WARN --noconfirm --onedir --console --noupx --name relay-engine --workpath (Join-Path $work "pyi") --specpath $work --distpath $dist --icon $icon --add-data "$root\VERSION:." --exclude-module tkinter --exclude-module PySide6 --exclude-module PyQt6 --exclude-module matplotlib --exclude-module numpy --exclude-module PIL (Join-Path $root "backend.py")
    if ($LASTEXITCODE) { throw '后端打包失败。' }
} finally { Pop-Location }
Copy-Item -LiteralPath (Join-Path $dist 'relay-engine') -Destination $engine -Recurse
if ((Get-Content -LiteralPath (Join-Path $engine '_internal\VERSION') -Raw).Trim() -ne $version) {
    throw '后端版本与宿主版本不一致。'
}

$inventory = foreach ($file in (Get-ChildItem -LiteralPath $bundle -File -Recurse | Sort-Object FullName)) {
    (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash + " " + [IO.Path]::GetRelativePath($bundle, $file.FullName)
}
$inventory | Set-Content -LiteralPath $hashes -Encoding utf8NoBOM
[IO.Compression.ZipFile]::CreateFromDirectory($bundle, $zip, [IO.Compression.CompressionLevel]::Optimal, $false)
& $csc @compiler /target:winexe "/out:$target" "/win32manifest:$manifest" "/win32icon:$icon" /r:System.IO.Compression.dll "/resource:$zip,bundle" "/resource:$hashes,checksums" $meta (Join-Path $hostDir 'Launcher.cs')
if ($LASTEXITCODE) { throw '独立 EXE 编译失败。' }
New-Item -ItemType Directory -Path (Split-Path -Parent $OutputPath) -Force | Out-Null
Copy-Item -LiteralPath $target -Destination $OutputPath -Force
$verified = (Get-FileHash -LiteralPath $OutputPath -Algorithm SHA256).Hash
if ($verified -ne (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash) {
    throw '可执行文件复制后校验失败。'
}
[pscustomobject]@{
    Version = $version
    File = $OutputPath
    FileCount = $inventory.Count
    Size = (Get-Item -LiteralPath $OutputPath).Length
    SHA256 = $verified
    Build = $work
} | Format-List
