# 本机配置模板

在仓库根目录执行 `uv run rollout setup config`。模板会复制到工作目录的 `.private/`，重复执行保留已有文件。只编辑私有副本。

| 模板 | 私有副本 | 用途 |
|---|---|---|
| [environment.json](environment.json) | `environment.json` | 账号、分析机、镜像读取方式和模型别名 |
| [models.json](models.json) | `models.json` | 网关服务和模型能力 |
| [service.env.example](service.env.example) | `llm/ds_flash_1214_gateway.env` | 网关地址与令牌，默认令牌为空 |

目录权限 0700，文件权限 0600。其他服务在 [模型登记](../docs/models.md) 中有完整示例。数据源、分析机密码、分词器和镜像访问的设置见[环境与数据](../docs/environment.md)。
