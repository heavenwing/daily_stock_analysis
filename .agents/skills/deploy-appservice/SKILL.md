---
name: deploy-appservice
description: 将 daily_stock_analysis 最新确认提交发布到已有 Azure App Service。用户要求更新现有 Azure 网站、部署最新代码或重新发布应用时使用；复用本地部署计划和 ZIP/Oryx 流程，不创建基础设施。
---

# Deploy App Service

规则真源：[`AGENTS.md`](../../../AGENTS.md)。本 Skill 只更新已有站点的应用包；部署目标与本地工具来自 [部署记录](../../../.azure/deployment-plan.md)，使用说明见 [发布指南](../../../docs/azure-appservice-deploy.md)。

## 1. 确认部署条件

1. 读取部署记录的最新日期段落，再读取 `.azure/stock-site.py` 的 `package` 分支和 `.azure/stock-start.sh`。记录包含历史配置与故障，不能将旧表格当作当前状态。
2. 必须存在 `.azure/deployment-plan.md`、`.azure/stock-site.py`、`.azure/stock-start.sh`。这些文件不一定全部纳入 Git；缺失时停止，请操作人从安全备份恢复，不重写一套打包或初始化实现。
3. 检查 Git、Azure CLI、Node/npm 与项目 Python。优先使用已有 `.venv\Scripts\python.exe`；依赖安装只在缺包或依赖清单改变后进行。
4. 本轮执行顺序为本 Skill 的源码与制品预检 → `azure-validate` → `azure-deploy` 的 `azcli` 既有站点流程。所需 Skill 不可用时明确报告阻塞。历史 `Deployed`、`Recovered` 或旧的 `Validated` 不能替代本轮验证；只有 `azure-validate` 实际通过后才能记录本轮 `Validated`。

完成条件：本地工具可用，明确本次是代码更新而非新建、扩容、修复认证或数据迁移。

## 2. 锁定“最新代码”

```powershell
git status --short
git fetch --all --prune
git branch --show-current
git rev-parse HEAD
git rev-parse --abbrev-ref --symbolic-full-name '@{upstream}'
git log -1 --format="%H %s"
```

- 每条原生命令都检查 `$LASTEXITCODE`；fetch 失败时停止，不能把缓存 ref 称为最新。
- 比较当前 HEAD、上游与用户指定来源的完整 SHA，列出 ahead/behind。未指定来源时，通过 `ask_user` 确认发布哪个分支/提交；不默认切到 `main`，不沿用历史分支。
- 既有打包器从 **HEAD 的 Git archive** 读取后端，从工作树读取新构建的 `static` 和启动脚本。检查暂存、未暂存及未跟踪文件：影响后端、前端、依赖、静态文件或启动脚本的改动须先处理，不能混包或悄悄漏发。无关本地文件保留并说明。
- HEAD 不是确认的提交时，先征得用户同意再同步或切换；只在工作区安全且可快进时执行获准的 `git pull --ff-only`。不自动提交、stash、reset 或覆盖本地修改。
- 固定本轮 `$releaseSha`，构建前与上传前再次核对 HEAD。构建期间源码发生变化则重新验证制品。

完成条件：用户确认唯一完整 SHA，且打包读取的工作树内容与该版本一致。

## 3. 只读核对线上基线与回退

从部署记录提取目标候选值，通过 `ask_user` 确认订阅、资源组、站点、生产环境重启影响；本次明确确认可复用，历史授权不可复用。所有 Azure 命令显式传 `--subscription`，站点命令同时传 `--resource-group`、`--name`。不通过全局 `az account set` 改变共享终端上下文。

使用 `az account show`、`az webapp show` / `config show`、`az appservice plan show`、`az postgres flexible-server show` 及 ARM 只读查询核对：

- 订阅/租户、Linux Python 运行时、站点与计划绑定、当前实例状态。
- PostgreSQL 当前可用性、Files 实际挂载及启动脚本依赖；数据库为 `Stopped` 时先询问是否允许恢复计费，不擅自启动。
- Oryx 构建设置、启动命令、健康路径、持久化 `ENV_FILE`。缺项时停止，配置修复须另行确认。
- 全量 App Settings 及槽位标志、Easy Auth、网络规则、挂载、运行时、启动配置、Always On、计划规格及已有托管身份角色的发布前基线。敏感响应仅在进程内处理，按资源规范化 JSON 后计算整组 SHA-256；仅保留摘要，不输出或落盘明文设置、挂载密钥、令牌、数据库 URL。
- 当前活动 Kudu 部署 ID，以及上一成功版本可实际使用的 ZIP、SHA-256、代码 SHA。旧记录里的路径不等于文件仍存在；没有回退包时先恢复并验证，无法恢复则报告风险并要求用户明确决定是否继续。

比较上一版本到本次提交的数据库初始化/自动迁移、依赖和启动逻辑。涉及持久化变更时，先说明触发时机、备份及恢复办法，获得批准后再继续；上传代码也可能在启动时触发迁移。

完成条件：目标确认，依赖可用，保密基线与真实回退路径明确；不为对齐历史模板改写线上漂移。

## 4. 构建与验证唯一制品

在仓库根目录执行，`$python` 为已核实的项目解释器，`$artifactRoot` 为本轮会话制品目录或唯一临时目录。以下原生命令任一非零即停止；构建前后核对源码状态。

```powershell
$previousRevision = $env:DSA_WEB_REVISION
$env:DSA_WEB_REVISION = $releaseSha
Push-Location .\apps\dsa-web
try {
    npm run lint
    if ($LASTEXITCODE -ne 0) { throw 'Frontend lint failed' }
    npm test
    if ($LASTEXITCODE -ne 0) { throw 'Frontend tests failed' }
    npm run build
    if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed' }
} finally {
    Pop-Location
    $env:DSA_WEB_REVISION = $previousRevision
}
$zip = Join-Path $artifactRoot ("dsa-{0}-{1}.zip" -f $releaseSha, [guid]::NewGuid().ToString('N'))
& $python .\.azure\stock-site.py package --out $zip
if ($LASTEXITCODE -ne 0) { throw 'Deployment packaging failed' }
& $python .\scripts\check_static_assets.py .\static
if ($LASTEXITCODE -ne 0) { throw 'Static asset validation failed' }
Get-FileHash -LiteralPath $zip -Algorithm SHA256
```

使用现有打包器的部署专用 `azure-identity` 追加逻辑，保留该提交原有 requirements；通用依赖已包含它时核对无冲突。不能用临时容器内的手动安装替代持久发布依赖，也不改成 API Key 绕过托管身份。

执行并记录：

```powershell
& $python -m pytest -q tests\test_api_health.py tests\test_static_assets_consistency.py tests\test_postgresql.py -m "not network"
& $python -m pytest -q tests\test_llm_cloud_native.py -k "azure and (credential or auth)"
```

分别检查退出码。PostgreSQL 集成测试只使用隔离测试库，不能指向生产；缺少测试库导致的 skip 单独列出，不计为通过。按 `AGENTS.md` §5 补充本次代码改动相关验证。

额外检查 ZIP CRC、重复成员、必要入口及静态引用；允许 `.env.example`，拒绝实际 `.env`、凭据、数据库、日志、报告、虚拟环境和本地部署记录。包内全部 Python 用线上实际 Python 版本进行语法兼容检查；`static/build-info.json` 的 revision 必须等于 `$releaseSha`，后端内容须对应同一提交，部署专用 requirements 和启动脚本差异单独列明。

调用 `azure-validate`，将本轮命令、结果、时间、目标、代码 SHA、ZIP SHA-256、跳过项与回退证据追加到本地部署记录的本轮 `Validation Proof`。既有站点仅换包时，初始化 Bicep 部署、ARM what-if、AZD、Docker 可注明不适用；不为满足形式重跑初始化模板。

完成条件：本轮为 `Validated`，且即将上传的同一个 ZIP 已通过检查；验证后不再改包。

## 5. 上传一次并跟踪真实状态

上传前汇总目标、SHA、制品摘要、回退版本与重启/持久化影响，通过 `ask_user` 获得本轮发布批准。复核 HEAD、ZIP SHA-256 及线上基线无未确认变化后，交给 `azure-deploy` 的 `azcli` 流程执行：

```powershell
az webapp deploy --subscription $subscriptionId --resource-group $resourceGroup --name $appName --src-path $zip --type zip --track-status false --async true --deploymentTag $releaseSha --only-show-errors
```

- 保存提交时间、CLI 结果和本次部署 ID；异步返回或 CLI 退出码 0 仅证明请求已接受。
- 超时、504 或响应不明时，先按时间/部署标签查 `az webapp log deployment list/show` 或 Kudu API 的**同一次部署**；不盲目重复上传。
- 有界轮询，默认每 15 秒、最多 20 分钟；到期报告“待确认”并保留部署 ID，不能当作成功或自动重发。Kudu 必须达到 `status=4`、`complete=true`、`active=true`，再检查应用启动。
- 通过已有 Entra/CLI 身份读取部署状态；保留 SCM/FTP 基本认证关闭状态。不输出部署凭据或访问令牌。

完成条件：确认本次部署终态；失败时进入下一步故障处理，不能宣称发布完成。

## 6. 验收、故障处理与交付

成功必须同时具备：

1. 本次 Kudu 成功记录，以及属于**本次新进程**的数据库就绪、应用启动完成、实例 READY 和健康端点 200 证据。
2. 从实际运行制品（Oryx 可能使用 `output.tar.zst`）回读 `static/build-info.json` 的完整 revision，并核对至少一个本次变更后端文件的字节 SHA-256 与 ZIP 一致。没有后端变更时选后端入口核对。不把 SCM 目录或旧缓存当作运行版本。
3. 通过已获准的认证会话检查页面/受保护 API；匿名 401/403 只能证明访问受限，不证明应用健康。外部访问被限制时采用当前应用容器探针或同一新进程的内部健康日志，并明确外部登录尚未验收。
4. 发布前后配置摘要和资源核对一致。发现并发变更时报告差异类别，请用户确认；不覆盖、不自动恢复其他操作者的改动。
5. 确认 `azure-identity` 已安装在实际 Oryx 运行环境，而不只是在 ZIP requirements 中。取令牌或最小模型调用需用户另行批准，避免使用业务数据或触发真实股票分析；未执行则明确不代表 LLM 端到端通过。

失败时先看当前数据库状态、部署 ID、本轮构建/启动日志，区分上传、构建、挂载、数据库、身份和业务故障。旧日志中的错误不是本轮根因。原始日志先脱敏，避免泄露配置或认证信息。

需要回退时，说明原因和数据兼容风险，经用户确认后，使用同一上传流程发布已验证的上一 ZIP，再做相同验收。应用包回退不恢复数据库、文件、身份或计划规格。未经单独批准，不执行 `fresh`、`finish-new-database`、`identity`、`attach-files.py`、基础设施部署、配置/角色/网络写入、升降配或数据库启停。

按 `AGENTS.md` §8 交付：完整代码 SHA、ZIP SHA-256、目标与 `https://` 站点地址、部署 ID/终态/时间、验收命令及结果、配置保持情况、未验证项、回退包位置与持久化影响。只在实际验收后追加本轮 `Deployed` 记录，保留历史。清理本轮唯一命名的探针与隧道进程，保留发布与回退 ZIP；不清理共享环境中的其他文件或进程。
