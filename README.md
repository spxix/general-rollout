# General Rollout

用 Abra `eval-pre` 评测模型。[标准配方 v2](recipes/general_eval_v2/README.md) 包含 **11 个基准、2,679 题**。默认模型 `flash` 是网关 DeepSeek V4.1 Flash 1214。运行结束后打开 `runs/<批次名>/summary.html` 查看结果。

[安装](#安装) · [环境配置](#环境配置) · [登记和切换模型](#登记和切换模型) · [运行评测](#运行评测) · [中断恢复](#中断恢复) · [查看结果](#查看结果) · [基准目录](#基准目录)

## 安装

使用 Linux x86_64，准备 Git、uv、SSH 客户端和 Node.js 22.9 以上版本。uv 管理 Python 3.12、AutomationBench 所需的 3.13 及各自的依赖。正式运行需要 eval-pre 账号、模型和题库访问权、能读取该账号轨迹的分析机以及镜像读取权限。

```bash
git clone --single-branch --branch general-eval-v2 https://github.com/spxix/abra-rollout.git general-rollout
cd general-rollout
uv sync --locked
uv run rollout setup
uv run rollout login
```

在仓库根目录运行所有命令。`setup` 从 [configs/](configs/) 创建本地配置，重复执行保留已有文件。找不到 `abra` 时，自动用 npm 从内部源安装 `@spxix/abra-cli@0.1.21` 到工作目录。按登录提示授权，程序会用登录账号填入配置中的 `owner` 和 `email` 占位符。已填写的账号不一致时会停止并提示核对。

## 环境配置

只编辑 `.private/` 里的副本。新建私有文件前执行 `umask 077`，目录权限为 `0700`，文件为 `0600`。用编辑器填写凭据，避免写入命令历史。

| 文件 | 首次填写的内容 |
|---|---|
| `environment.json` | 将 `tenant` 设为 AgenticFS 租户 ID。在 `analysis` 中填分析机的 `host`、`user`、经管理员确认的 SSH 公钥 `host_key` 和挂载根目录 `mount` |
| `analysis-ssh.key` | 新建文件，单行写入分析机登录密码。该账号需要能读取 `<mount>/<tenant>/<owner>/sessions` |
| `llm/ds_flash_1214_gateway.env` | 保留网关地址，在 `token=` 后填服务令牌。全套评测还用它做裁判 |
| `hf_token.key` | 单行写入有权访问受限数据集的 Hugging Face 令牌 |
| `Aliyun-AccessKey.csv` | 默认镜像模式使用。第一行是表头，第二行依次填 AccessKey ID 和 Secret，需有获取临时授权和读取镜像的权限 |

默认通过分析机读取镜像。分析机需要 Linux x86_64、Python 3.11 或更新版本、可执行的 `~/bin/crane` 和 ACR 内网访问权。Apex 与 ArXivMath 首次运行会在该账号的 `~/.private/general-rollout/math` 安装数学判分依赖，需有写权限。

<details>
<summary>更换工作目录、本机读取镜像或只准备数据</summary>

- 默认工作目录是当前目录。使用其他数据盘或账号时，先将 `ROLLOUT_HOME` 设为独立目录的绝对路径，再执行 `setup` 和 `login`。文中的 `.private/`、`.data/`、`.local/` 和 `runs/` 都相对该目录。
- 开发机能直接访问镜像仓库时，可以安装 skopeo，将 `environment.json` 中的 `registry` 改为 `{"mode":"local"}`，执行下面的交互登录。此模式省去 CSV 和 crane，轨迹复核仍需分析机。
- 只做数据准备时，安装 Git 和 uv，执行 `uv sync --locked` 和 `uv run rollout setup config` 即可。按数据源要求配置授权，可跳过平台登录和模型配置。

```bash
umask 077
skopeo login --authfile "${ROLLOUT_HOME:-$PWD}/.private/registry.json" acr-spx-cnsh-registry-vpc.cn-shanghai.cr.aliyuncs.com
```

</details>

## 登记和切换模型

使用默认 `flash` 可直接进入预检。接入其他模型时，按[模型登记示例](docs/models.md)完成三处配置。

1. 在 `.private/llm/<服务名>.env` 填写服务地址和令牌。
2. 在 `.private/models.json` 的 `providers` 下用同名键登记协议和模型 ID。
3. 在 `.private/environment.json` 的 `models` 下新增别名，填写服务名 `service`、模型 ID `model` 和共享额度名 `quota`。之后将命令中的 `flash` 换成该别名。

```bash
uv run rollout models
uv run rollout doctor --model flash --online
```

`models` 列出可选别名。`doctor` 检查本机配置，`--online` 还会只读核验账号、模板、分析机、镜像和在途量，不请求模型。确认 `ready` 为 `true` 并有 `online` 结果。若返回 `false`，按 `checks` 中未通过的项检查对应配置。数学环境显示 `install_on_run` 时，首次运行自动安装。

## 运行评测

**以下 `run` 命令会提交正式评测。** 将示例中的 `32` 换成本批可用的作答并发数，最多 700。全套评测还需为独立验证和模型裁判各留出最多 16 路并发。每次新评测使用新批次名。

```bash
uv run rollout run --name my-eval --model flash --slots 32
```

`run` 按需准备数据和判分环境，校验题单、顺序和材料后派发，自动收集、判分、复核和生成报告。只测一项可追加 `--dataset aa`，多项可重复使用 `--dataset`。预检时传入相同的选项。

### 单独校验数据

以下命令不发题。第一条准备并校验全部 11 项，第二条仅用本地材料复验。首次联网需要能访问 Hugging Face、GitHub、PyPI 和所选数据源。

```bash
uv run rollout data verify
uv run rollout data verify --offline
```

<details>
<summary>离线导入与缓存</summary>

将 `SNAPSHOT` 设为已授权的快照根目录。保留 `.data/raw/` 的原始目录结构，以及所需的 `.local/browsecomp/`、`.local/validators/official/`、`.local/validators/nltk/` 压缩包和 `.local/math/sources/`。离线机器需要缓存对应的 Python 解释器和 uv 依赖。程序在本机重建隔离环境、派生数据与题单。

```bash
uv run --offline rollout data verify --source "$SNAPSHOT" --offline
```

第一个 `--offline` 限制 uv，第二个限制数据与判分依赖下载。仅准备数据可用 `data prepare`。正式运行加 `--offline-data` 可禁止准备阶段下载，平台和模型仍需联网。数据源返回 401 或 403 时，核对数据集访问权限和令牌。

</details>

## 中断恢复

另开终端在同一工作目录查看进度。控制器退出后，使用原批次名、代码版本、账号和配置接续。

```bash
uv run rollout status my-eval
uv run rollout resume my-eval
```

`status` 读取本地快照。`scored` 是已判题数，`certified` 表示裁决已封存，`retired` 表示资源已核销。已核销的批次可以直接查看或重建报告。

<details>
<summary>暂停、额度耗尽与提交异常</summary>

- 在 `runs/my-eval/` 创建空文件 `pause-controller` 可暂停本地控制器。平台在途任务继续运行。待控制器退出，移走该文件后再接续。
- 额度耗尽时，先补足额度或更换凭据，再执行 `uv run rollout recover my-eval --quota answer` 或 `--quota judge`。这会调用一次对应服务验证恢复，随后执行 `resume`。
- 提交状态不明时保留原回执，先用 `resume` 接续。核实未受理后才使用 `uv run rollout recover my-eval --run-id "$RUN_ID"`。其他基础设施故障按[恢复条件](src/general_rollout/engine/reconcile.py)核对证据。不要修改账本或为已有有效作答重新发题。

</details>

## 查看结果

在浏览器中打开 本地文件 `runs/my-eval/summary.html`，查看各项得分、分母、未决数和输出长度。每题累计被测模型逐轮返回的 `completion_tokens`，缺少该字段时取同轮 `usage.output`。整题缺测单列，工具返回和裁判用量不计入。

| 批次目录中的文件 | 内容 |
|---|---|
| `analysis.md`、`feishu.md` | 结果分析与简报 |
| `report.json`、`report-samples.json` | 机器可读汇总和按样本摘要关联的明细 |
| `artifacts/` | 受限原始输入、作答和判分证据，保留用于复核 |

保留整个批次目录即可离线重建报告。对照批次须使用相同配方、协议、题序和材料。以下命令只更新派生报告，不调用模型。

```bash
uv run rollout report my-eval
uv run rollout report my-eval --baseline runs/previous/report.json
```

## 基准目录

点击名称查看来源、评分与适用范围。部分抽样基准以入选量 / 库存量表示题量。

| 基准 | `--dataset` | 模式 | 题量 | 主指标与补充指标 |
|---|---|---|---:|---|
| [DeepSWE v1.1](src/general_rollout/benchmarks/deepswe/README.md) | `deepswe` | 工具 | 113 | 隐藏测试通过率 |
| [OfficeQA Pro v1](src/general_rollout/benchmarks/office/README.md) | `office` | 工具 | 133 | 1% 容差、精确 |
| [BrowseComp-Plus](src/general_rollout/benchmarks/browsecomp/README.md) | `browsecomp` | 工具 | 150 / 830 | 裁判正确率 |
| [AutomationBench v1.0.6](src/general_rollout/benchmarks/automation/README.md) | `automation` | 工具 | 120 / 600 | 严格通过率 |
| [Apex 2025](src/general_rollout/benchmarks/apex/README.md) | `apex` | 闭卷 | 12 | 数学等价正确率 |
| [ArXivMath](src/general_rollout/benchmarks/arxivmath/README.md) | `arxivmath` | 闭卷 | 151 | 数学等价正确率 |
| [HLE-Diamond](src/general_rollout/benchmarks/hle_diamond/README.md) | `hle_diamond` | 闭卷 | 1,000 | 裁判正确率 |
| [MMMU-Pro Vision-only](src/general_rollout/benchmarks/mmmu_pro/README.md) | `mmmu_pro` | 闭卷 | 300 / 1,730 | 选项正确率 |
| [IFBench](src/general_rollout/benchmarks/ifbench/README.md) | `ifbench` | 闭卷 | 300 | 宽松、严格 |
| [AA-LCR v1.1](src/general_rollout/benchmarks/aa_lcr/README.md) | `aa_lcr` | 闭卷 | 100 | 裁判正确率 |
| [AA-Omniscience Public v1.1](src/general_rollout/benchmarks/aa/README.md) | `aa` | 闭卷 | 300 | 每百题净分 |

[评测协议与版本](recipes/general_eval_v2/README.md) · [新增基准与维护配方](docs/development.md)
