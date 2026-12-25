#requires -Version 7.0
[CmdletBinding()]
param([switch] $Publish)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$repo = 'zhouzhangning/Ky_Auto_Platform'

function Assert-RelayExit([string]$operation) {
    if ($LASTEXITCODE -ne 0) { throw "$operation 未完成。若涉及网络写入，请先检查远端状态。" }
}
function Confirm-RelaySource([string]$commit) {
    $changes = git status --porcelain
    Assert-RelayExit '读取 Git 状态'
    $current = git rev-parse HEAD
    Assert-RelayExit '读取 HEAD'
    if ($changes -or $current -ne $commit) { throw '源文件或提交有改动，请完成审查和提交后再发布。' }
    $remote = gh api "repos/$repo/commits/main" --jq .sha
    Assert-RelayExit '读取远端 main'
    if ($commit -cne $remote) { throw '本地提交与目标仓库 main 不一致。' }
    $tagInfo = gh api "repos/$repo/git/matching-refs/tags/$tag" --jq '.[].ref'
    Assert-RelayExit '核对版本标签'
    if (@($tagInfo) -ccontains "refs/tags/$tag") { throw '此版本已存在，请勿覆盖。' }
}
Push-Location -LiteralPath $PSScriptRoot
try {
    $version = (Get-Content VERSION -Raw).Trim()
    if ($version -notmatch '^\d+\.\d+\.\d+$') { throw '请检查 VERSION。' }
    $tag = "v$version"
    $notes = Join-Path $PSScriptRoot "releases/$tag.md"
    if (!(Test-Path -LiteralPath $notes -PathType Leaf)) { throw "缺少版本说明 $notes" }
    $commit = git rev-parse HEAD
    Assert-RelayExit '读取源码提交'
    if ($Publish) { Confirm-RelaySource $commit }
    $stage = Join-Path $PSScriptRoot ('.build/release-' + [guid]::NewGuid().ToString('N').Substring(0,8))
    $null = New-Item -ItemType Directory -Path $stage
    $source = Join-Path $stage 'src'
    $zip = Join-Path $stage 'src.zip'
    git archive --format=zip "--output=$zip" $commit
    Assert-RelayExit '导出已提交的源码'
    [IO.Compression.ZipFile]::ExtractToDirectory($zip, $source)
    if ((Get-Content (Join-Path $source 'VERSION') -Raw).Trim() -cne $version) { throw 'VERSION 尚未提交。' }
    $file = "Relay-$tag-win-x64.exe"
    $exe = Join-Path $stage $file
    Push-Location -LiteralPath $source
    try {
        python -B -X utf8 -m unittest
        Assert-RelayExit '后端回归'
        node test_ui.cjs
        Assert-RelayExit '交互回归'
        pwsh -NoProfile -File ./build.ps1 -OutputPath $exe
        Assert-RelayExit '生成程序'
        python -B -X utf8 test_exe.py $exe
        Assert-RelayExit '独立目录验收'
    } finally { Pop-Location }
    $sha = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant()
    "$sha  $file" | Set-Content -LiteralPath "$exe.sha256" -Encoding ascii
    Write-Host "验收通过 $exe"
    if ($Publish) {
        Confirm-RelaySource $commit
        if ((Get-FileHash -LiteralPath $exe).Hash -ne $sha) { throw '文件已改变，停止发布。' }
        gh release create $tag $exe "$exe.sha256" --repo $repo --target $commit --title "Relay 发布助手 $tag" --notes-file $notes
        Assert-RelayExit '创建 GitHub Release'
        $published = gh api "repos/$repo/releases/tags/$tag" | ConvertFrom-Json
        Assert-RelayExit '读取 Release'
        $assets = @($published.assets | Where-Object { $_.name -ceq $file })
        $remoteTag = gh api "repos/$repo/commits/$tag" --jq .sha
        Assert-RelayExit '核对远程标签'
        if ($published.draft -or $assets.Count -ne 1 -or $assets[0].digest -ne "sha256:$sha" -or $remoteTag -ne $commit) {
            throw '已请求发布，远端信息尚未通过核对。请先检查已有 Release。'
        }
        Write-Host "已核对版本、提交与 SHA256 $($published.html_url)"
    }
} finally { Pop-Location }
