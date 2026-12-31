# General Rollout

用 Abra `eval-pre` 评测模型。[标准配方 v2](recipes/general_eval_v2/README.md) 包含 **11 个基准、2,679 题**。作答模型和并发数由每次运行显式指定。运行结束后打开 `runs/<批次名>/summary.html` 查看结果。

[首次使用](#首次使用) · [填写配置](#填写配置) · [切换模型](#切换模型) · [运行评测](#运行评测) · [中断恢复](#中断恢复) · [查看结果](#查看结果) · [基准目录](#基准目录)

## 首次使用

使用 Linux x86_64，准备 Git、uv、SSH 客户端和带 npm 的 Node.js 22.9 以上版本。全套评测需要 eval-pre 账号、模型与题库授权、能读取轨迹的分析机和镜像读取权限。

```bash
git clone --single-branch --branch general-eval-v2 https://github.com/spxix/abra-rollout.git general-rollout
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

第一次 `setup` 用[脱敏模板](config.example.yaml)创建唯一需要填写的文件 `.private/config.yaml`。填好后再运行同一命令，按提示完成首次登录。程序会按需安装 Abra CLI、准备数据与判分环境，核对账号、分析机、镜像和在途量。看到 `ready` 为 `true` 后即可运行。失败时按提示修改原文件，重复 `setup` 会复用已有状态，保留文件内容。

## 填写配置

在仓库根目录执行命令。用编辑器打开 `.private/config.yaml`，将字符串写在引号内。保留 `.private/` 权限 `0700` 和配置权限 `0600`。登录会话由 Abra CLI 自动管理。

| 配置项 | 填写内容 |
|---|---|
| `abra.tenant` | AgenticFS 的租户 ID。`owner`、`email` 留空时使用当前登录账号，填写后将校验是否一致 |
| `analysis` | 填分析机的 `host`、`user`、`password`、经管理员确认的 SSH 主机公钥 `host_key`，核对挂载根目录 `mount`。账号要能读取 `<mount>/<tenant>/<owner>/sessions` |
| `registry` | 默认由分析机读取镜像。填阿里云 `access_key_id` 和 `access_key_secret`，需有获取临时授权和读取镜像的权限 |
| `data.hf_token` | 具有受限数据集访问权的 Hugging Face 令牌 |
| `providers.ds_flash_1214_gateway.apiKey` | 网关令牌。四个基准固定用它判分，示例命令也选择该服务作答 |
| `providers` 下的其他服务 | 直接使用原生 `models.json` 中的 provider 和 `models` 数组，按需[登记更多模型](docs/models.md) |

<details>
<summary>网络、分析机和其他工作目录</summary>

- 首次安装需要访问 Python 包源。uv 管理 Python 3.12 及 AutomationBench 专用的 3.13。找不到 `abra` 时，自动从内部 npm 源安装 `@spxix/abra-cli@0.1.21` 到 `.local/abra`。
- 分析机需要 Linux x86_64、Python 3.11 或更新版本、可执行的 `~/bin/crane` 和 ACR 内网访问权。Apex 和 ArXivMath 会在分析机的 `~/.private/general-rollout/math` 安装数学判分依赖，需有写权限。
- 开发机可直接访问镜像仓库时，安装 skopeo，将 `registry.mode` 设为 `local`，在同一区域填镜像仓库的 `username` 和 `password`，可省略 AccessKey 和 crane。轨迹复核仍需要分析机。
- 默认工作目录是当前目录。使用独立数据盘或其他账号时，首次执行前将 `ROLLOUT_HOME` 设为独立目录的绝对路径。配置和登录在 `.private/`，数据在 `.data/`，依赖与缓存在 `.local/`，运行记录与报告在 `runs/`，都相对该工作目录。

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
uv run rollout run --name my-aa --model deepseek-v4.1-flash-1214 --slots 32 --dataset aa
```

上例只测 AA-Omniscience。多项可重复使用 `--dataset`，`setup` 和 `doctor` 也支持该选项。作答并发为 1 至 700 的整数。全套另需为独立验证和模型裁判各留出最多 16 路并发。`run` 核对配方、题序和运行环境后自动派发、收集、判分、复核并生成报告。

### 单独校验数据

仅准备数据时，完成锁定安装并用首次 `setup` 生成配置，按数据源要求填写令牌即可跳过平台登录。以下命令不发题。第一条准备并校验全部 11 项，第二条仅用本地材料复验。首次联网需要能访问 Hugging Face、GitHub、PyPI 和所选数据源。

```bash
uv run rollout data verify
uv run rollout data verify --offline
```

<details>
<summary>离线导入与缓存</summary>

将 `SNAPSHOT` 设为已授权的快照根目录。保留 `.data/raw/` 的原始目录结构，以及所需的 `.local/browsecomp/`、`.local/validators/official/`、`.local/validators/nltk/` 压缩包和 `.local/math/sources/`。离线机器需要缓存对应的 Python 解释器和 uv 依赖。程序在本机重建隔离环境、派生数据与题单。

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

`status` 读取本地快照。`scored` 是已判题数，`certified` 表示裁决已封存，`retired` 表示资源已核销。已核销的批次可以直接查看或重建报告。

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
