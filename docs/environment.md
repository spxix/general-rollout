# 环境与数据

[首页](../README.md) · [运行与恢复](operations.md) · [配方](../recipes/general_eval_v2/README.md)

只做数据准备时，主机需要 Linux x86_64、Git、uv、Python 3.12 和所选来源的访问权。AutomationBench 另用 Python 3.13。uv 可以在首次安装时获取解释器。正式运行还需要 Abra CLI、模型服务、分析机、K3 分词器和镜像仓库的读取权限。

## 工作目录

在仓库根目录执行 `uv sync --locked`。默认工作目录为当前目录。若要隔离不同账号或使用独立数据盘，在首次执行前设置 `ROLLOUT_HOME` 为固定绝对路径，此后所有命令和配置沿用该路径。本文中的私有路径均相对工作目录。

| 路径 | 内容 |
|---|---|
| `.data/raw/` | 按发布版本校验的题库、原始材料与上游文件 |
| `.data/processed/` | 本地转换结果、逐题输入、参考及判分证据 |
| `.data/pools/` | 以摘要命名的题单 |
| `.private/` | 私有配置、密码与密钥 |
| `.local/` | 独立 Python 环境、校验器、分词器与额度状态 |
| `runs/` | 运行账本、回执、异常与报告 |

这些目录均排除在 Git 之外。首次运行会创建私有目录并检查权限，私有目录用 0700，数据和凭据文件用 0600。整套含检索语料的本地数据约 12 GiB，另需环境、派生材料和每次作答的归档空间。不要将整个工作目录打包分享。

## 来源与校验

```bash
uv run rollout data prepare --dataset office
uv run rollout data verify --dataset office
uv run rollout data verify --runtime
```

`prepare` 按所选基准获取缺失文件，校验缓存并生成题单。`verify` 额外装配每题的可见输入与隔离参考，按配方核对摘要。两者都不提交作答。默认使用预置工具镜像，`--runtime` 额外准备 OfficeQA 全部公报、BrowseComp-Plus 语料、索引和搜索代码，供镜像维护使用。它不会构建镜像。

数据和检查程序来自 Hugging Face、GitHub 与 PyPI。受限库需账号获准访问，并将单行令牌写入 `.private/hf_token.key`。令牌只用于 Hugging Face 请求。遇到 401 或 403 时核对数据集授权，或使用同版本授权快照。缓存摘要不符时只隔离报错文件，再执行准备。不要修改版本清单来接受不同数据。

## 离线导入

在有权使用相同数据的环境中，先准备主依赖和所选基准需要的独立环境。uv 在断网时需要已有包缓存或内部包源。下列第一组命令覆盖完整配方，单独评测 AA 时可省略。

```bash
uv run rollout setup automation
uv run rollout setup validators
uv run rollout setup math
```

快照根目录只需保留以下文件的相对路径。按所选基准读取，缺项时指出缺少的文件。独立环境在本机重建，无需迁移虚拟环境。

- `.data/raw/` 中选中基准的原始文件。DeepSWE 支持上游归档或逐文件导入。
- `.local/browsecomp/` 中的检索和转换源码。
- `.local/validators/official/` 下的检查器、`.local/validators/nltk/` 下锁定的压缩包。
- `.local/math/sources/` 下的 MathArena 解析代码。

```bash
uv run --offline rollout data verify --source "$SNAPSHOT" --offline --runtime
uv run --offline rollout data verify --offline
```

第一个 `--offline` 限制 uv，第二个限制数据下载。原始文件通过校验后导入本机。派生题库、题单和运行材料由当前版本重建。不要导入他人的 `.private/`、运行目录或凭据。

## 平台与模型

1. 用 Abra CLI 登录 `eval-pre`，确认当前 owner、邮箱和租户。按[样例说明](../examples/README.md)准备 `.private/environment.json`、`.private/models.json`、`.private/llm/` 下的服务文件及 `.private/analysis-ssh.key`。不需要函数计算或镜像仓库的管理权限。
2. 分析机应能按租户和 owner 只读访问 AgenticFS 的 sessions 目录。使用核实过的 SSH 主机公钥。计量依赖分析机上的 Python 3.11 和 Linux x86_64。
3. 在有访问权的网络执行 `skopeo login acr-spx-cnsh-registry-vpc.cn-shanghai.cr.aliyuncs.com`，交互输入自己的只读凭据。`uv run rollout images --check` 只读校验配方引用的 manifest。单项可加 `--dataset`。
4. 从已授权的 Kimi-K3.1-Pro 目录安装计量文件。只复制[清单](../src/general_rollout/grading/tokenizer.json)中列出的分词器和所需依赖，跳过模型权重。默认从 PyPI 取锁定的两个 wheel，离线时追加 `--wheels "$WHEELS" --offline`。
5. 评测 Apex 或 ArXivMath 时需要在分析机部署锁定数学环境。`setup analysis-math` 会通过 SSH 向当前账号的 `~/.private/general-rollout/math` 安装，已有环境只做检查。该操作需有分析机写入权限，日常评测无需重复安装。

```bash
uv run rollout setup tokenizer --source "$K3_DIR"
uv run rollout setup analysis-math
uv run rollout doctor --model flash
uv run rollout doctor --model flash --online
```

`doctor` 默认只检查本机，缺少必要项时退出码为 1。加 `--online` 后在本机检查通过时读取平台身份、当前模板、分析机、镜像和在途数量。不会发题或调用模型。运行单项时在所有检查和运行命令中保持相同的 `--dataset` 选择。
