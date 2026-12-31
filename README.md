# General Rollout

在 Abra 上评测模型。[标准配方 v2](recipes/general_eval_v2/README.md) 包含 **11 个基准、2,679 题**，默认使用 AbraLite。

[首次使用](#首次使用) · [切换模型](#切换模型) · [运行评测](#运行评测) · [中断恢复](#中断恢复) · [查看结果](#查看结果) · [基准目录](#基准目录)

## 首次使用

在 **Linux x86_64** 上运行。先检查 Git 和 uv。

```bash
git --version
uv --version
```

确认 OpenSSH 客户端可用、Abra CLI 已安装并登录。已有工具可直接使用，`setup` 会一次列出缺失或无法运行的工具。Python 解释器、项目依赖、数据集和判分环境由程序自动准备。

确认本机能访问 GitHub、Python 包源、Hugging Face、Abra、分析机和模型服务。准备以下凭据，首次执行 `setup` 后填入 `.private/config.yaml`。

| 准备项 | 所需权限或凭据 | 配置项 |
|---|---|---|
| AgenticFS | 已挂载评测会话的分析机地址、SSH 用户名和密码 | `agenticfs.host`、`agenticfs.user`、`agenticfs.password` |
| 数据集 | 有受限数据集读取权限的 Hugging Face 令牌 | `data.hf_token` |
| 模型服务 | 能调用示例模型和固定裁判的 Simplex 网关密钥 | `providers.simplex_gateway.apiKey` |

首次 SSH 连接时，核对并确认主机指纹。

```bash
git clone --single-branch --branch general-eval-v2 https://github.com/spxix/general-rollout.git
cd general-rollout
uv sync --locked

# 首次执行生成配置文件
uv run rollout setup

# 用编辑器打开 .private/config.yaml，按上表填写并保存，再执行
uv run rollout setup

# 确认 ready 为 true，按可用额度调整三项并发，再提交全套评测
uv run rollout run --name my-eval \
  --model deepseek-v4.1-flash-1214 \
  --slots 400 \
  --judge-slots 16 \
  --verification-slots 16
```

重复执行 `setup` 会保留现有配置。评测结束后，用浏览器打开 `runs/my-eval/summary.html`。

## 切换模型

在同一份 `.private/config.yaml` 的 `providers` 下[登记模型](docs/models.md)。同一网关的模型追加到 `models` 数组，保留固定裁判 `deepseek-v4.1-flash-1214`。用以下命令查看原始模型 ID 并预检目标模型。

```bash
uv run rollout models
uv run rollout doctor --model deepseek-v4.1-flash-1214 --online
```

## 运行评测

每个新批次都要指定 `--name` 和原始模型 ID `--model`。按所选基准填写并发数，所有并发参数均为正整数。

| 参数 | 用途 | 必填范围 |
|---|---|---|
| `--slots` | 模型作答 | 所有评测 |
| `--judge-slots` | 模型裁判 | BrowseComp-Plus、HLE-Diamond、AA-LCR v1.1、AA-Omniscience Public v1.1 中任一项 |
| `--verification-slots` | 独立沙盒验证 | DeepSWE v1.1 |

运行全套时三项都要填写。作答和裁判共用服务时，服务并发按两者之和计算。沙盒并发按作答与独立验证之和计算。

默认运行全部基准。用 `--dataset` 选择[单项](#基准目录)，可重复指定。以下示例只测 AA-Omniscience Public v1.1。

```bash
uv run rollout run --name my-omniscience \
  --model deepseek-v4.1-flash-1214 --slots 32 --judge-slots 4 \
  --dataset aa_omniscience_public_v1_1
```

切换到 AbraNext 时，使用新批次名并加上 `--repo abranext`。如需指定提交，使用[配方锁定的版本](recipes/general_eval_v2/builds/)。

```bash
uv run rollout run --name my-next --model deepseek-v4.1-flash-1214 --slots 400 \
  --judge-slots 16 --verification-slots 16 \
  --repo abranext --commit dfed971a449e83620d13d2982086f9894b70b789
```

### 单独校验数据

```bash
# 准备并校验全部数据
uv run rollout data verify
# 仅复验本地数据
uv run rollout data verify --offline
```

<details>
<summary>使用已有快照或独立数据盘</summary>

将 `SNAPSHOT` 设为已授权的快照根目录，按以下方式准备评测。平台预检仍需联网。

```bash
uv run rollout setup --source "$SNAPSHOT" --offline-data
```

若使用独立数据盘，在首次 `setup` 前将 `ROLLOUT_HOME` 设为工作目录的绝对路径，后续命令沿用同一目录。

</details>

## 中断恢复

在同一工作目录查看进度。若程序已退出，使用原代码版本、配置和批次名恢复。并发沿用该批次的记录。

```bash
uv run rollout status my-eval
uv run rollout resume my-eval
```

`scored` 是已判题数，`certified` 表示结果已封存，`retired` 表示资源已核销。若读取原件失败，检查 `runs/my-eval/incidents/` 中的异常，恢复 SSH 连接和挂载后再执行 `resume`。

## 查看结果

打开 `runs/my-eval/summary.html` 查看各基准得分和输出 token 统计。`report.json` 保存汇总，`report-samples.json` 保存逐题明细。批次目录含受限材料，请妥善保管。

保留完整批次目录即可离线重建报告。对照批次须使用相同配方、协议、题序和材料。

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
