---
name: deploy-appservice
description: 将 daily_stock_analysis 最新确认提交发布到已有 Azure App Service。用户要求更新现有 Azure 网站、部署最新代码或重新发布应用时使用；复用本地部署计划和 ZIP/Oryx 流程，不创建基础设施。
---

# Deploy App Service

- 规则真源：[`AGENTS.md`](../../../AGENTS.md)。
- 本 Skill 只更新已有站点的应用包；部署目标与本地工具来自 [部署记录](../../../.azure/deployment-plan.md)，使用说明见 [发布指南](../../../docs/azure-appservice-deploy.md)。
- 不用确认git 状态，直接部署本地最新代码。
- 只部署代码到 Azure App Service (/subscriptions/7b5ba9ec-6289-410f-a3ed-09a7fe9d3b02/resourceGroups/tools/providers/Microsoft.Web/sites/daily-stock-tools-ea)，不做额外操作。
- 部署前确认数据结构和线上结构是否一致，线上数据库连接字符串可以通过 .env.prod 配置文件获取。如果不一致，那么停止并询问如何处理。
- 部署完成后，把部署记录写回到.azure/deployment-plan.md，以便下次部署的时候，可以快速对齐代码版本。
