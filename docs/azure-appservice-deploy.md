# 更新已有 Azure App Service

仓库级 Skill：[`deploy-appservice`](../.agents/skills/deploy-appservice/SKILL.md)。Claude 兼容副本位于 [`.claude/skills/deploy-appservice`](../.claude/skills/deploy-appservice/SKILL.md)，两份内容保持一致。

## 使用方式

在仓库中向支持项目 Skill 的助手发出：

> 使用 deploy-appservice，将当前分支最新确认提交部署到已有 Azure App Service，按本地 deployment-plan.md 核对目标，保持现有配置不变。

也可以明确指定要发布的分支或完整提交 SHA。Skill 会 fetch 并比较远端基线、确认发布版本和目标、构建前后端一致的 ZIP、执行本轮验证，获得发布批准后再上传。此过程可能重启站点；创建或编辑 Skill 本身不会触发部署。

## 本地前提

- 已登录的 Azure CLI、Git、满足前端清单要求的 Node/npm，以及项目 Python 环境。
- 已有 Linux Python App Service、PostgreSQL、Files 挂载与访问控制。
- 本克隆的 [`.azure/deployment-plan.md`](../.azure/deployment-plan.md)、`.azure/stock-site.py` 和 [`.azure/stock-start.sh`](../.azure/stock-start.sh)。
- 可调用的 `azure-validate`、`azure-deploy` Skill；每次发布都需要针对本轮制品重新验证，历史成功记录不是本轮许可。

其中部署记录和打包器可能仅保存在本机、被 Git 排除。新克隆须从操作人自己的安全备份恢复缺失文件；本 Skill 不包含订阅 ID、账号、密钥或部署目标的固定副本。目标取自本地记录并与 Azure 实际状态核对，不沿用过期规格。

## 流程与边界

1. **确认源码**：明确分支与完整 SHA；既有打包器从 HEAD 打包后端，不能自动包含未提交代码。影响发布的本地修改须先处理，无关文件保留。
2. **保留线上状态**：核对数据库、挂载、`ENV_FILE`、认证和网络；在进程内计算发布前配置摘要，不保存明文秘密。不重跑初始化模板，也不自动改变计划规格、Always On、身份或应用设置。
3. **构建和验证**：设置本轮 `DSA_WEB_REVISION`，运行前端 lint、测试、构建及相关后端离线测试，复用 `stock-site.py package`。核对 ZIP、前后端 revision、线上 Python 语法兼容性及静态引用。保留本站部署专用的 `azure-identity` 依赖，防止后续发布重新出现缺包错误。
4. **单次发布**：确认制品 SHA-256、回退包和重启影响后上传一次。CLI 超时或 504 时，先查询同一次 Kudu 部署，不重复提交。
5. **验收**：核对 Kudu 成功终态、新进程启动与健康、实际运行版本和发布后配置摘要。匿名 401/403 不代表应用健康；没有执行的登录、模型调用或数据库集成测试明确列为未验证。
6. **回退**：经批准重新上传已核实的上一成功 ZIP。回退代码不回退数据库或文件；如本次代码会触发迁移，发布前需另外确认备份与恢复路径。部署完成后保留发布包及回退包。

发布证据追加到本地部署记录，不将运行日志、凭据、探针或一次性验收产物加入仓库。具体命令、检查顺序和完成标准以 Skill 为准。

本文是中文仓库操作指南，当前无对应英文版本；不改动通用依赖、API、Web/Desktop 行为或 CI/Docker 发布流程。
