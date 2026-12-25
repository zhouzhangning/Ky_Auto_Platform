# Relay 发布助手

一个管理 GitHub 项目的 Windows 桌面工作台。从远端指定分支开始新迭代，把独立工作区交给 Codex。开发完成后，在同一窗口核对提交、送审、查看版本记录和上线结果。

**[下载最新 Windows x64 版](https://github.com/zhouzhangning/Ky_Auto_Platform/releases/latest)** · [版本说明](releases/v1.0.1.md) · [设计与验收](桌面版设计.md)

![发布工作台的演练空间，所有项目均为示例](docs/workbench.png)

## 第一次打开

1. 下载 Release 中的 EXE，放到一个独立、可写的文件夹，例如 `D:\Tools\Relay`。也可以在发布助手自己的 Git 仓库根目录运行。用 PowerShell 的 `Get-FileHash` 和随附的 `.sha256` 文件核对。当前程序未做代码签名。
2. 双击运行。界面使用 [Microsoft Edge WebView2](https://developer.microsoft.com/microsoft-edge/webview2/)。不需要自行安装 Python、Node 或数据库。点「体验演练」即可试用，模拟数据仅保留到本次关闭，演练不访问 GitHub。
3. 接入真实项目之前，安装 [Git](https://git-scm.com/download/win) 和 [GitHub CLI](https://cli.github.com/)，配置好 Git 访问权限并运行 `gh auth login`。用 `gh auth status` 核对登录。检测到命令只代表工具存在。
4. 点「接入本地项目」，选可信 Git 仓库的根目录。多个项目放在同一父目录时，可按「查找项目」扫描直接子目录。程序会自动识别 Git 远程，只有多个远程时才需要选择。核对仓库、基线分支、工作流文件、工作区及部署目标，例如 `worker:my-api, pages:my-web`。同一目标不能分配给多个项目。接入只保存本机配置。

## 每次开发

| 操作 | 会发生什么 |
| --- | --- |
| 新建迭代 | 选项目，填写标题、版本和需求。程序从已登记分支抓取最新提交，建立独立的 `codex/t-…` 分支与 Git 工作树。原目录里的未提交改动不会被带入。 |
| 复制 Codex 指令 | 将目录、任务、分支和测试要求交给 Codex。在新目录开发、测试并提交。原目录和旧任务可继续使用。 |
| 检查并送审 | 预览提交、文件清单、仓库、目标和目录。确认时再次核对本地提交及远端基线。通过后只推任务分支，创建或更新同仓 PR。 |
| 验收 | 在 GitHub 核对代码、检查结果和预览，认可后由人合并。需要修改时在同一任务继续提交，再点「核对变更」更新原 PR。 |
| 等待结果 | 合并触发业务仓库的主干工作流。程序按合并提交、工作流、运行编号及本次尝试确认每一个目标。可暂停查询或关闭窗口，云端仍继续执行。 |
| 下一版本 | 在版本记录里按项目和状态筛选，复制更新说明，或从项目页新建下一版。版本号是本机标签，补丁、次版本、主版本按已有三段版本号建议，不修改包版本或 Git 标签。 |

`Ctrl K` 查项目、版本、PR 或提交，`Ctrl N` 新建迭代。自动查询仅在正式工作区打开时运行，同时最多自动查询两个任务。关闭软件后重开可继续查询。标题栏刷新重读本地记录，详情中的刷新查询单个任务。

## 业务部署接口

适用于 GitHub.com 上已配置 GitHub Actions 的同仓项目。每个仓库登记一条基线分支和一个生产工作流，可包含多个部署目标。需要 Git 能读取远端和推送任务分支，GitHub CLI 能读仓库与 Actions、创建和查看 PR。建议保护基线分支，审查工作流改动，限制生产密钥使用范围。请勿将凭据写入远程 URL 或版本说明。

工作流在基线分支收到 `push` 时运行。Cloudflare Workers、Pages 或其他平台的构建、部署、密钥、回滚逻辑留在业务仓库。若同一目标已启用平台 Git 自动部署，请核实只有一个生产发布入口。本工具不创建云端资源，也不会向没有工作流的仓库自动安装部署脚本。

**如何得到「已验证」**　部署完成后，每个目标恰有一个成功的真实线上检查步骤。以下片段放在业务仓库原有部署步骤之后。假定线上接口响应体为部署时写入的完整 Git 提交号，且 `/health` 能实际检查服务是否可用。先将示例域名和目标名改为项目配置，按业务补充验收。检查失败应让工作流失败。

```yaml
- name: verify-live worker:my-api ${{ github.sha }}
  shell: bash
  env:
    EXPECTED_SHA: ${{ github.sha }}
    SITE: https://api.example.com
  run: |
    set -euo pipefail
    for attempt in {1..12}; do
      if current=$(curl -fsS --max-time 8 "$SITE/version?check=$EXPECTED_SHA-$attempt") &&
         [ "$current" = "$EXPECTED_SHA" ] &&
         curl -fsS --max-time 8 "$SITE/health" >/dev/null; then
        exit 0
      fi
      sleep 5
    done
    exit 1
```

另一个目标如 `pages:my-web` 需要自己的检查步骤和地址。助手读取 GitHub 返回的步骤证据，真实检查的有效性取决于业务工作流。工作流全绿但漏检、跳过或重复同名步骤时，会显示「待核实」。同一提交有多条匹配运行时需要人工核对。本仓库 `checks.yml` 仅测试发布助手本身。要管理桌面版请选择 `release.yml` 和 `desktop:relay`。两个工作流均不部署 Cloudflare 业务。

## 常见恢复操作

- **基线前进**　保留旧任务，基于最新远端新建迭代，将已审查的改动迁移过去并复测。旧任务固定创建时的提交，在原任务内变基不能更新这条记录。
- **网络中断或送审结果不明**　先查现有任务、GitHub 远端分支与 PR。已创建 PR 时不要重复创建。若推送成功但没有 PR，可先在 GitHub 开同仓 PR，再回到任务查询。
- **发布失败**　检查运行日志、每个目标的实际版本与平台状态。需要回退时走业务仓库的回滚流程。重新执行时，全部目标须在新的运行尝试中重新通过检查。
- **程序升级**　设置中的「查看新版」打开官方 Release。关闭应用，保留旧 EXE 作为回退，备份 `state` 并保留 `work` 和原仓库，原位替换 EXE。工作树与原仓库有关联，不要直接移动。需要回退可换回原程序。不会后台下载或自动安装新版。

## 本机数据与开发

配置和记录保存在数据根目录的 `state`，普通项目的任务位于 `work`。数据根默认是 EXE 所在目录，也可提前设置绝对路径 `SHIP_HOME`。当数据根正好是被管理的 Git 仓库根目录，新任务改在仓库外同级的 `<仓库名>.relay-work` 内创建，已有任务不迁移。三处均应保留。若数据根位于被管理项目的内部子目录，请选仓库之外的独立数据目录。设置页显示实际目录。程序文件释放到 `%LOCALAPPDATA%\Relay\versions`，WebView2 的显示偏好保存在同一缓存根下。锁定的项目路径、远程和目标不会随项目改名而改变。

源码版 `python -B ship.py --help` 提供 `info`、`bind`、`start`、`submit`、`status`、`watch` 等命令。共享同一个 `SHIP_HOME` 即可与桌面版共用任务。`submit` 会执行真实推送，普通开发请使用界面确认送审。

### 构建和发布桌面软件

Windows x64、PowerShell 7、.NET Framework 4.x 编译器、Python 3.11+ x64、PyInstaller 6、Node.js 24、Edge、Playwright、Git 与 GitHub CLI。构建使用仓库内带校验的 Microsoft WebView2 SDK 文件。可在项目目录安装开发依赖。

```powershell
python -m pip install "PyInstaller>=6,<7"
npm install --no-save --package-lock=false playwright
python -B -X utf8 -m unittest -v
node test_ui.cjs
pwsh -NoProfile -File .\build.ps1
python -B -X utf8 test_exe.py
```

`test_exe.py` 默认在临时副本中离线验证接入、保存和重启。加 `--read-public` 时仅读取公开的本仓库，检查远端基线与独立工作区，不推送。`RELAY_PLAYWRIGHT` 可指定已安装模块的绝对路径。`.build` 包含可重建的输出。

更新 `VERSION` 和 `releases/v版本号.md`，完成审核并合入主干。执行 `pwsh -NoProfile -File .\release.ps1` 可在本机从 Git 当前提交导出干净源码并完成测试和打包。维护者显式加 `-Publish` 才向本仓库创建 GitHub Release。该选项要求本地干净、提交与远端 main 一致、标签未使用，发布后核对远程 SHA-256 与提交。发行脚本不会替你提交或推送源代码。

### GitHub Actions 发布桌面程序

在 Actions 中选择 **Relay Windows Release → Run workflow**，选择 main。默认不开启 publish，只做构建和测试。勾选 publish 才会创建 GitHub Release。工作流与本机发布脚本共用同一套测试。每个版本只使用一个入口，已存在的标签不会覆盖。

若希望审核合并后自动发布，在仓库 Settings → Secrets and variables → Actions → Variables 建立仓库变量 `RELAY_AUTO_RELEASE`，值设为 `true`。只在推送 main 且 VERSION 变更时触发发布。请先限制对主干和工作流文件的修改权限。合并前更新版本说明。工作流会重新下载程序，对照本次构建、提交与 SHA-256。未启用时自动发布任务会跳过，手动运行不会与推送合并的记录自动关联。

### 私有仓库

切换为私有不要求修改同一仓库的 Git 地址。Git 与 GitHub CLI 均需有访问权。若 Git 未识别已登录的 GitHub 账号，先检查 `gh auth status`，需要时可用 `gh auth setup-git --hostname github.com` 配置 Git 凭据助手。不要在地址中加入令牌。私有版本的下载者也需要仓库读取权限。匿名验收选项 `--read-public` 仅适用于公开仓库，默认离线验收及发布脚本不需要匿名克隆。

### 组件

应用使用 WebView2、Python、PyInstaller 和 Lucide 图标。第三方许可随程序释放，源码中保留 [WebView2 许可](host/sdk/LICENSE.txt)、[NOTICE](host/sdk/NOTICE.txt) 和 [图标许可](web/lucide-license.txt)。
