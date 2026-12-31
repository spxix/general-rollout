# General Rollout

在 Abra 上评测模型。[标准配方 v2](recipes/general_eval_v2/README.md) 包含 **11 个基准、2,679 题**。推荐使用 AbraLite。

## 首次使用

运行环境为 Linux x86_64。请预先安装 Git、uv、OpenSSH 客户端和 Abra CLI，并完成 Abra CLI 登录。

```bash
git clone --single-branch --branch general-eval-v2 https://github.com/spxix/general-rollout.git
cd general-rollout

uv sync --locked
uv run rollout init

# 填写 .private/config.yaml

uv run rollout setup --recipe general_eval_v2

uv run rollout run \
  --name my-eval \
  --recipe general_eval_v2 \
  --repo abralite \
  --provider simplex_gateway \
  --model deepseek-v4.1-flash-1214 \
  --slots 400 \
  --judge-slots 16 \
  --verification-slots 16
```

已有 `.private/config.yaml` 可跳过 `init`。首次填写以下三项。

| 配置 | 填写内容 |
|---|---|
| `agenticfs` | 已挂载评测会话的分析机 `host`、`user` 和 `password`。主机指纹须已核实并录入 SSH `known_hosts` |
| `data.hf_token` | 有权读取受限数据集的 Hugging Face 令牌 |
| `providers.simplex_gateway.apiKey` | 有权调用示例模型和固定裁判的网关密钥 |

Python、项目依赖、数据集和判分环境由 uv 和 `setup` 自动准备。`setup` 会集中报告缺失工具，在线预检返回 `ready: true` 后再按可用额度调整并发并运行评测。结果见 `runs/my-eval/summary.html`。

## 切换模型

在同一份 `.private/config.yaml` 的 `providers` 下[登记模型](docs/models.md)。同一网关的模型追加到 `models` 数组，保留固定裁判 `deepseek-v4.1-flash-1214`。用以下命令查看已登记的服务名和原始模型 ID。

```bash
uv run rollout models
```

## 运行评测

`--name` 是评测名称，结果保存在 `runs/<name>/`。每次运行都要指定配方 `--recipe`、Harness `--repo`、服务 `--provider` 和原始模型 ID `--model`。`run` 在提交前校验构建、模型能力和所需的固定裁判。

按所选基准填写并发数，所有并发参数均为正整数。

| 参数 | 用途 | 必填范围 |
|---|---|---|
| `--slots` | 模型作答 | 所有评测 |
| `--judge-slots` | 模型裁判 | BrowseComp-Plus、HLE-Diamond、AA-LCR v1.1、AA-Omniscience Public v1.1 中任一项 |
| `--verification-slots` | 独立沙盒验证 | DeepSWE v1.1 |

运行全套时三项都要填写。作答和裁判共用服务时，服务并发按两者之和计算。沙盒并发按作答与独立验证之和计算。

省略 `--dataset` 时运行配方全套。用它选择[单项](#基准目录)，可重复指定。以下示例只测 AA-Omniscience Public v1.1。

```bash
uv run rollout run --name my-omniscience --recipe general_eval_v2 --repo abralite \
  --provider simplex_gateway --model deepseek-v4.1-flash-1214 --slots 32 --judge-slots 4 \
  --dataset aa_omniscience_public_v1_1
```

### 单独校验数据

```bash
# 准备并校验全部数据
uv run rollout data verify --recipe general_eval_v2
# 仅复验本地数据
uv run rollout data verify --recipe general_eval_v2 --offline
```

<details>
<summary>使用已有快照或独立数据盘</summary>

将 `SNAPSHOT` 设为已授权的快照根目录，按以下方式准备评测。平台预检仍需联网。

```bash
uv run rollout setup --recipe general_eval_v2 --source "$SNAPSHOT" --offline-data
```

若使用独立数据盘，在 `init` 前将 `ROLLOUT_HOME` 设为工作目录的绝对路径，后续命令沿用同一目录。

</details>

## 调整运行中的并发

在同一工作目录另开终端，按需调整一项或多项并发。

```bash
uv run rollout scale my-eval --slots 200
uv run rollout scale my-eval --slots 400 --judge-slots 16 --verification-slots 16
```

未指定的并发保持不变。调度器在下一轮按新值补位，缩容时等待在途任务自然结束。`resume` 沿用最后一次调整。

## 恢复评测

在原工作目录使用评测名称查看进度。若程序已退出，使用原代码版本和配置执行 `resume`，沿用已保存的评测参数。

```bash
uv run rollout status my-eval
uv run rollout resume my-eval
```

`scored` 是已判题数，`certified` 表示结果已封存，`retired` 表示资源已核销。若读取原件失败，检查 `runs/my-eval/incidents/` 中的异常，恢复 SSH 连接和挂载后再执行 `resume`。

## 查看评测结果

打开 `runs/my-eval/summary.html` 查看各基准得分、作答并发峰值和输出 token 统计。`report.json` 保存服务名、模型 ID 和汇总，`report-samples.json` 保存逐题明细。评测目录含受限材料，请妥善保管。

保留完整的评测目录即可离线重建报告。比较两次评测时，配方、协议、题序和材料须一致。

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
