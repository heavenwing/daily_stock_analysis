# 本地 Azure Files 挂载脚本依赖

本说明适用于本地部署辅助脚本 `.azure/attach-files.py`。`.azure/` 被 Git 忽略，不属于仓库随附脚本；没有该文件的检出无需执行以下命令。

## 使用 uv 运行

在项目根目录的交互式 PowerShell 中执行：

```powershell
az login
uv run .\.azure\attach-files.py
```

已登录时无需再次执行 `az login`。脚本需要 Python 3.11+，通过 PEP 723 内联元数据声明 `azure-core`、`azure-storage-file-share` 和 `requests`；`uv` 自动创建独立环境并安装依赖，不修改项目主依赖。首次运行需要下载依赖。

`azure.storage.fileshare` 来自 `azure-storage-file-share`，不是 `azure` 或 `azure-storage`。获取令牌时调用 PATH 中已安装的 `az`，无需在脚本环境中重复安装 Azure CLI。找不到 `az` 时脚本明确报错并退出；先安装 Azure CLI 并完成登录。

## 验证与安全边界

仅准备依赖，不访问 Azure 或修改挂载：

```powershell
uv sync --script .\.azure\attach-files.py
```

实际运行必须使用自己的交互式终端；不要重定向输入或将密钥放入命令行、日志、文档或对话。依赖修复不改变脚本的共享创建、挂载替换或主站关闭检查，也不意味着远端挂载已经验证成功。执行前须核对脚本目标资源与现有挂载，并保留恢复原挂载所需的配置及凭据。
