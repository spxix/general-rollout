# General Rollout

在 Abra `eval-pre` 上运行通用评测。默认配方 [general_eval_v2](recipes/general_eval_v2/README.md) 共 **11 项、2,679 题**。一次评测对应一个目录，数据准备、运行、恢复和离线报告共用 `rollout` 入口。

## 从一个数据集开始

在仓库根目录使用 Linux 与 uv。以下命令只安装和验证数据，不提交评测。首次准备需要访问发布方数据源，也可[导入授权快照](docs/environment.md#离线导入)。

```bash
uv sync --locked
uv run rollout data verify --dataset aa
```

去掉 `--dataset aa` 可核验整套题单、题序和材料摘要。多次指定 `--dataset` 可选多项，仍按配方顺序执行。先看 [环境与数据](docs/environment.md) 配好自己的账号、服务、分析机与分词器，再做在线只读检查。

```bash
uv run rollout doctor --model flash --online
```

## 正式评测

`run` 会实际提交。示例中的 `flash` 是[配置样例](examples/README.md)中的模型别名。先核对共享额度，将 `SLOTS` 设为本批已获分配的作答并发数。每次新评测使用不同名称。

```bash
uv run rollout run --name my-eval --model flash --slots "${SLOTS:?set SLOTS}"
uv run rollout status my-eval
```

中断后执行 `uv run rollout resume my-eval`。复核完成后打开 `runs/my-eval/summary.html`。重新生成、对比另一批及处理异常见[运行与恢复](docs/operations.md)。报告和群发文案均只落在本机。

## 基准目录

每项的说明、来源锁、准备脚本和适配器在同一目录。题量列按入选量 / 库存量列出子集。

| 基准 | 模式 | 题量 | 主指标与补充指标 |
|---|---|---:|---|
| [DeepSWE v1.1](src/general_rollout/benchmarks/deepswe/README.md) | 工具 | 113 | 隐藏测试通过率 |
| [OfficeQA Pro v1](src/general_rollout/benchmarks/office/README.md) | 工具 | 133 | 1% 容差、精确 |
| [BrowseComp-Plus](src/general_rollout/benchmarks/browsecomp/README.md) | 工具 | 150 / 830 | 裁判正确率 |
| [AutomationBench v1.0.6](src/general_rollout/benchmarks/automation/README.md) | 工具 | 120 / 600 | 严格通过率 |
| [Apex 2025](src/general_rollout/benchmarks/apex/README.md) | 闭卷 | 12 | 数学等价正确率 |
| [ArXivMath](src/general_rollout/benchmarks/arxivmath/README.md) | 闭卷 | 151 | 数学等价正确率 |
| [HLE-Diamond](src/general_rollout/benchmarks/hle_diamond/README.md) | 闭卷 | 1,000 | 裁判正确率 |
| [MMMU-Pro Vision-only](src/general_rollout/benchmarks/mmmu_pro/README.md) | 闭卷 | 300 / 1,730 | 选项正确率 |
| [IFBench](src/general_rollout/benchmarks/ifbench/README.md) | 闭卷 | 300 | 宽松、严格 |
| [AA-LCR v1.1](src/general_rollout/benchmarks/aa_lcr/README.md) | 闭卷 | 100 | 裁判正确率 |
| [AA-Omniscience Public v1.1](src/general_rollout/benchmarks/aa/README.md) | 闭卷 | 300 | 每百题净分 |

## 仓库导航

```text
recipes/                 版本化协议、库存对照、外层构建凭证
examples/                环境与模型档案样例
src/general_rollout/
  cli.py                 统一命令
  benchmarks/            每个基准一个目录
  data/                  下载、导入、校验与抽样
  engine/                派发、收集、账本、重放与核销
  abra/                  平台、沙盒、分析机与请求审计
  grading/               共用检查器、裁判与计量
  reporting/             汇总、对比与页面
tests/                   不依赖平台凭据的合成测试
docs/                    环境、运行与维护
```

[新增基准与发布配方](docs/development.md) · [查看命令定义](src/general_rollout/cli.py)
