# 环境与数据

[首页](../README.md) · [运行与恢复](operations.md) · [配方](../recipes/general_eval_v2/README.md)

只做数据准备时，主机需要 Linux x86_64、Git、uv、Python 3.12 和所选来源的访问权。AutomationBench 另用 Python 3.13。uv 可以在首次安装时获取解释器。正式运行还需要 Abra CLI、模型服务、分析机、K3 分词器和镜像仓库的读取权限。

## 工作目录

在仓库根目录执行 `uv sync --locked`，再运行 `uv run rollout setup config`。配置模板只补缺失文件，重复执行保留已有配置。默认工作目录为当前目录。若要隔离不同账号或使用独立数据盘，在首次执行前设置 `ROLLOUT_HOME` 为固定绝对路径，此后所有命令和配置沿用该路径。本文中的私有路径均相对工作目录。

| 路径 | 内容 |
|---|---|
| `.data/raw/` | 按发布版本校验的题库、原始材料与上游文件 |
| `.data/processed/` | 本地转换结果、逐题输入、参考及判分证据 |
| `.data/pools/` | 以摘要命名的题单 |
| `.private/` | 私有配置、密码与密钥 |
| `.local/` | 独立 Python 环境、校验器、分词器与额度状态 |
| `runs/` | 运行账本、回执、异常与报告 |

这些目录均排除在 Git 之外。建议先执行 `umask 077`。首次运行会创建私有目录并检查权限，私有目录用 0700，数据和凭据文件用 0600。整套含检索语料的本地数据约 12 GiB，另需环境、派生材料和每次作答的归档空间。不要将整个工作目录打包分享。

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

## 登录与账号

使用 Node.js 22.9 以上版本，本次环境为 Node.js 24.22.3、Abra CLI 0.1.21。已有同版本 `abra` 时可跳过安装。从内部 npm 源安装到本地时，每次打开新终端需重新设置 PATH。

```bash
npm config set @spxix:registry https://npm.simplexfoundry.com/
npm install --prefix "$PWD/.local/abra" @spxix/abra-cli@0.1.21 --no-audit --no-fund
export PATH="$PWD/.local/abra/node_modules/.bin:$PATH"
npm ls --prefix "$PWD/.local/abra" @spxix/abra-cli --depth=0
abra login --help
uv run rollout login
```

`rollout login` 调用 Abra 的交互登录，可追加 `--email "$EMAIL"`。会话保存在工作目录的 `.private/spx-lab-orchestrator/session.json`。平台提交、查状态和取回答使用同一个 eval-pre 账号，忽略其他目录和全局 Abra 登录。会话过期时在同一目录重新登录原账号。换账号请使用新工作目录。

编辑 `.private/environment.json`。将 `owner` 和 `email` 分别填为 eval-pre 账号 ID 与邮箱（对应平台 `/api/v1/auth/me` 的 `id` 和 `email`）。`tenant` 填该项目在 AgenticFS 的租户 ID。三者须与实际作业归属一致。检查[模型登记](models.md)，填写网关或自有服务凭据。

## 分析机与计量

- 在 `analysis` 中填写主机、用户名、经管理员核实的 SSH 主机公钥（如 `ssh-ed25519 AAAA…`）和 eval-pre 挂载根目录。将登录密码单行写入 `.private/analysis-ssh.key`，权限 0600。程序固定核对主机公钥。分析机需要 Linux x86_64、Python 3.11 和该租户及 owner 的 sessions 目录读取权限。
- 将 `K3_DIR` 设为已授权的 Kimi-K3.1-Pro 快照目录。只提取[计量清单](../src/general_rollout/grading/tokenizer.json)列出的文件，不复制权重。默认下载两份锁定的 wheel，离线可追加 `--wheels "$WHEELS" --offline`。
- Apex 和 ArXivMath 还需在分析机准备数学判分环境。先运行本机的 `setup math`。下列最后一步通过 SSH 向当前账号的 `~/.private/general-rollout/math` 安装，需有写入权限。已有环境时只做检查。

```bash
uv run rollout setup tokenizer --source "$K3_DIR"
uv run rollout setup math
uv run rollout setup analysis-math
```

## 镜像读取

在 `.private/environment.json` 的 `registry` 里选择一种方式。完整配方核验 110 个镜像清单的摘要，不下载镜像层，也不创建云资源。

- **分析机访问**。样例默认 `mode` 为 `analysis`，`instance` 为配方镜像所在的上海 ACR 实例。分析机需要能访问镜像内网地址，并有可执行的 `~/bin/crane`。本地将授权凭据保存在 `.private/Aliyun-AccessKey.csv`，文件权限 0600，首行为列名，第二行为 AccessKey ID 和 Secret 两列。账号需可调用 GetAuthorizationToken 并读取目标仓库。仅将短期授权通过 SSH 标准输入发往分析机。
- **本机访问**。本机可直连镜像 VPC 域名时，可改用 `"registry": {"mode": "local"}` 并安装 skopeo。交互登录时用下面的命令指定工作目录的凭据文件。此模式无需上述 CSV 和 crane。

```bash
umask 077
skopeo login --authfile "${ROLLOUT_HOME:-$PWD}/.private/registry.json" acr-spx-cnsh-registry-vpc.cn-shanghai.cr.aliyuncs.com
```

## 提交前检查

```bash
uv run rollout models
uv run rollout doctor --model flash
uv run rollout doctor --model flash --online
```

`doctor` 默认检查本机，必要项缺失时退出码为 1。加 `--online` 后还会读取平台身份、模板、分析机、镜像和在途数量。账号历史较长时完整扫描可能需要几分钟。单独核对镜像可用 `uv run rollout images --check`。只评部分基准时，对检查和运行命令传入相同的 `--dataset` 选项。预检不会发题，也不会向模型发送探测请求。
