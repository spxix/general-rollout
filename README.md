# General Rollout

用 Abra `eval-pre` 评测模型，默认使用 AbraLite。[标准配方 v2](recipes/general_eval_v2/README.md) 包含 **11 个基准、2,679 题**。作答模型和并发数由每次运行显式指定。运行结束后打开 `runs/<批次名>/summary.html` 查看结果。

[首次使用](#首次使用) · [填写配置](#填写配置) · [切换模型](#切换模型) · [运行评测](#运行评测) · [中断恢复](#中断恢复) · [查看结果](#查看结果) · [基准目录](#基准目录)

## 首次使用

默认分支 `main` 用于开发。以下命令直接检出独立评测分支 `general-eval-v2`。

使用 Linux x86_64，安装 Git、uv、OpenSSH 客户端和原生 Abra CLI，先用 `abra login https://eval-pre.simplexfoundry.com` 登录。已有有效登录的用户可直接开始。账号需要有提交任务、读取会话原件和使用配方镜像的权限。本机需要能访问数据源、被测服务、固定裁判和挂载了 AgenticFS 的分析机。

```bash
git clone --single-branch --branch general-eval-v2 https://github.com/spxix/general-rollout.git
cd general-rollout
uv sync --locked
uv run rollout setup
# 按下表编辑刚生成的 .private/config.yaml，保存后继续
uv run rollout setup
# 确认 ready 为 true 后再提交正式评测。将 400 换成本批获准的作答并发数
uv run rollout run --name my-eval \
  --model deepseek-v4.1-flash-1214 \
  --slots 400
# 结束后用浏览器打开 runs/my-eval/summary.html
```

第一次 `setup` 用[脱敏模板](config.example.yaml)创建唯一需要填写的文件 `.private/config.yaml`。填好后再次执行同一命令。它会复用原生登录，准备 11 个基准、隔离判分环境和版本锁，检查账号、AgenticFS 挂载、平台模板和在途量。重复执行会复用缓存并保留配置文件原文。若 CLI 未安装、账号过期或登录环境不对，按提示在原生 CLI 处理后重试。

正式评测由 Abra 拉取锁定镜像，在平台作答、用工具和执行独立测试。分析机通过 SSH 临时执行监控、采集和轨迹核验程序。数学和确定性判分、固定裁判调用、统计和报告生成都在本机完成。`setup` 不发题，无法预先证明新会话的原件可读。

## 填写配置

在仓库根目录执行命令。用编辑器打开 `.private/config.yaml`，将字符串写在引号内。保留 `.private/` 权限 `0700` 和配置权限 `0600`。登录会话由 Abra CLI 自动管理。首次连接 AgenticFS 时，在交互终端按 OpenSSH 提示核对主机指纹，确认后由 SSH 写入 `known_hosts`。后续连接自动校验。指纹变化时会停止连接，请先向管理员核实。

| 配置项 | 填写内容 |
|---|---|
| `agenticfs.host`、`agenticfs.user`、`agenticfs.password` | 分析机主机名、SSH 用户名和密码。远端需要 Python 3.11 以上，`~/MOUNTS.txt` 中应有当前账号的 `eval-pre` Sessions 挂载 |
| `data.hf_token` | 具有受限数据集访问权的 Hugging Face 令牌 |
| `providers.simplex_gateway.apiKey` | 网关令牌。保留固定裁判模型。同一网关的其他模型追加到该 provider 的 `models` 数组，共用地址和令牌 |
| `providers` 下的其他服务 | 直接使用原生 `models.json` 中的 provider 和 `models` 数组，按需[登记更多模型](docs/models.md) |

<details>
<summary>网络和其他工作目录</summary>

- 首次安装需要访问 Python 包源。uv 管理 Python 3.12 和 AutomationBench v1.0.6 专用的 3.13。普通评测无需填写 `registry`，也无需安装镜像管理工具。
- 默认工作目录为当前目录。使用独立数据盘时，将 `ROLLOUT_HOME` 设为其绝对路径。配置在 `.private/`，数据在 `.data/`，依赖与缓存在 `.local/`，运行记录与报告在 `runs/`。切换工作目录不会切换 Abra 账号。

</details>

## 切换模型

把原生 `models.json` 的 `providers` 对象按原字段和层级写成 YAML，合入同一个 `.private/config.yaml`。详见[模型示例](docs/models.md)。用以下命令列出已登记的原始模型 ID，或单独预检一个模型。

```bash
uv run rollout models
uv run rollout doctor --model deepseek-v4.1-flash-1214 --online
```

`setup` 检查所有登记项并准备评测环境，不选择作答模型，也不分配并发。预检不请求模型。

## 运行评测

`run` 必须同时指定新批次名 `--name`、原始模型 ID `--model` 和作答并发数 `--slots`。模型 ID 必须与一个 `models[].id` 完全一致。缺参、ID 未登记或匹配多次、并发超出范围都会在创建批次前报错。

```bash
uv run rollout run --name my-omniscience --model deepseek-v4.1-flash-1214 --slots 32 --dataset aa_omniscience_public_v1_1
```

上例只测 AA-Omniscience Public v1.1。多项可重复使用 `--dataset`，`setup` 和 `doctor` 也支持该选项。作答并发为 1 至 700 的整数。全套另需为独立验证和模型裁判各留出最多 16 路并发。`run` 核对配方、题序和运行环境后自动派发、收集、判分、复核并生成报告。

### 选择 Harness

Harness 是沙盒内执行评测任务的程序。省略 `--repo` 时，v2 使用 AbraLite（`c3532280db9ecc7c5e259faed59a33feb907f58c`）。切换到 AbraNext 时复用同一份数据、模型配置和判分环境。程序自动使用[已验证构建](recipes/general_eval_v2/builds/)中的提交及镜像。要指定确切版本，可同时传入 `--repo` 和 `--commit`，不匹配时在派发前退出。

```bash
uv run rollout doctor --repo abranext --online
uv run rollout run --name my-next --model deepseek-v4.1-flash-1214 --slots 400 \
  --repo abranext --commit dfed971a449e83620d13d2982086f9894b70b789
```

`setup`、`doctor` 和 `run` 支持相同的版本选择参数。切换时使用新批次名，`resume` 始终沿用原批次的版本。两者的工具题上下文窗口、压缩预留和记忆行为见[配方说明](recipes/general_eval_v2/README.md)。

### 单独校验数据

仅准备数据时，完成锁定安装并用首次 `setup` 生成配置，按数据源要求填写令牌即可跳过平台登录。以下命令不发题。第一条准备并校验全部 11 项，第二条仅用本地材料复验。首次联网需要能访问 Hugging Face、GitHub、PyPI 和所选数据源。

```bash
uv run rollout data verify
uv run rollout data verify --offline
```

<details>
<summary>离线导入与缓存</summary>

将 `SNAPSHOT` 设为已授权的快照根目录。按完整基准 ID 保留 `.data/raw/<基准 ID>/` 的目录结构，以及所需的 `.local/browsecomp_plus/`、`.local/validators/official/`、`.local/validators/nltk/` 压缩包和 `.local/math/sources/`。离线机器需要缓存对应的 Python 解释器和 uv 依赖。程序在本机重建隔离环境、派生数据与题单。

```bash
uv run rollout setup --source "$SNAPSHOT" --offline-data
uv run --offline rollout data verify --source "$SNAPSHOT" --offline
```

第一条用于完整准备，平台预检仍需联网。第二条只验数据，两个 `--offline` 分别限制 uv 和数据下载。仅准备数据可用 `data prepare`。正式运行加 `--offline-data` 可禁止准备阶段下载，平台和模型仍需联网。数据源返回 401 或 403 时，核对数据集访问权限和令牌。

</details>

## 中断恢复

另开终端在同一工作目录查看进度。控制器退出后，使用原批次名、代码版本、账号和配置接续。

```bash
uv run rollout status my-eval
uv run rollout resume my-eval
```

`status` 读取本地快照。`scored` 是已判题数，`certified` 表示裁决已封存，`retired` 表示资源已核销。已核销的批次可以离线查看或重建报告。

若原件读取失败，在批次的 `incidents/` 核对异常。检查 SSH 连接、挂载和账号，恢复访问后使用 `resume` 按原账本续读。缺少原件或归属证明时保留未决状态，不为补文件重发题。

<details>
<summary>暂停、额度耗尽与提交异常</summary>

- 在 `runs/my-eval/` 创建空文件 `pause-controller` 可暂停本地控制器。平台在途任务继续运行。待控制器退出，移走该文件后再接续。
- 额度耗尽时，先补足额度或更换凭据，再执行 `uv run rollout recover my-eval --quota answer` 或 `--quota judge`。这会调用一次对应服务验证恢复，随后执行 `resume`。
- 提交状态不明时保留原回执，先用 `resume` 接续。核实未受理后才使用 `uv run rollout recover my-eval --run-id "$RUN_ID"`。其他基础设施故障按[恢复条件](src/general_rollout/engine/reconcile.py)核对证据。不要修改账本或为已有有效作答重新发题。

</details>

## 查看结果

在浏览器中打开本地文件 `runs/my-eval/summary.html`，查看各项得分、分母、未决数和输出长度。每题累计被测模型逐轮返回的 `completion_tokens`，缺少该字段时取同轮 `usage.output`。整题缺测单列，工具返回和裁判用量不计入。

| 批次目录中的文件 | 内容 |
|---|---|
| `analysis.md`、`feishu.md` | 结果分析与简报 |
| `report.json`、`report-samples.json` | 机器可读汇总和按样本摘要关联的明细 |
| `artifacts/` | 受限输入、作答索引、会话原件摘要、工具产物、独立测试与判分证据 |

完整轨迹保留在 AgenticFS，重新复核原件需能访问原挂载。批次目录含受限材料，目录和文件权限分别为 `0700`、`0600`。保留整个批次目录即可离线重建报告，无需登录。对照批次须使用相同配方、协议、题序和材料。以下命令只更新派生报告，不调用模型。

```bash
uv run rollout report my-eval
uv run rollout report my-eval --baseline runs/previous/report.json
```

## 基准目录

点击名称查看来源、评分与适用范围。部分抽样基准以入选量 / 库存量表示题量。

| 基准 | `--dataset` | 模式 | 题量 | 主指标与补充指标 |
|---|---|---|---:|---|
| [DeepSWE v1.1](src/general_rollout/benchmarks/deepswe_v1_1/README.md) | `deepswe_v1_1` | 工具 | 113 | 隐藏测试通过率 |
| [OfficeQA Pro v1](src/general_rollout/benchmarks/officeqa_pro_v1/README.md) | `officeqa_pro_v1` | 工具 | 133 | 1% 容差、精确 |
| [BrowseComp-Plus](src/general_rollout/benchmarks/browsecomp_plus/README.md) | `browsecomp_plus` | 工具 | 150 / 830 | 裁判正确率 |
| [AutomationBench v1.0.6](src/general_rollout/benchmarks/automationbench_v1_0_6/README.md) | `automationbench_v1_0_6` | 工具 | 120 / 600 | 严格通过率 |
| [Apex 2025](src/general_rollout/benchmarks/apex_2025/README.md) | `apex_2025` | 闭卷 | 12 | 数学等价正确率 |
| [ArXivMath](src/general_rollout/benchmarks/arxivmath/README.md) | `arxivmath` | 闭卷 | 151 | 数学等价正确率 |
| [HLE-Diamond](src/general_rollout/benchmarks/hle_diamond/README.md) | `hle_diamond` | 闭卷 | 1,000 | 裁判正确率 |
| [MMMU-Pro Vision-only](src/general_rollout/benchmarks/mmmu_pro_vision_only/README.md) | `mmmu_pro_vision_only` | 闭卷 | 300 / 1,730 | 选项正确率 |
| [IFBench](src/general_rollout/benchmarks/ifbench/README.md) | `ifbench` | 闭卷 | 300 | 宽松、严格 |
| [AA-LCR v1.1](src/general_rollout/benchmarks/aa_lcr_v1_1/README.md) | `aa_lcr_v1_1` | 闭卷 | 100 | 裁判正确率 |
| [AA-Omniscience Public v1.1](src/general_rollout/benchmarks/aa_omniscience_public_v1_1/README.md) | `aa_omniscience_public_v1_1` | 闭卷 | 300 | 每百题净分 |

[评测协议与版本](recipes/general_eval_v2/README.md) · [新增基准与维护配方](docs/development.md)
