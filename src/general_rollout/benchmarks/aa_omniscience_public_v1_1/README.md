# AA-Omniscience Public v1.1

[标准横评 v2](../../../../recipes/general_eval_v2/README.md) · 闭卷 · 300 题 · 每百题净分

## 来源与范围

上游为 ArtificialAnalysis/AA-Omniscience-Public-v1.1。全量评测。仅在有权使用该版本数据的环境准备，使用条件以发布方为准。

取公开 CSV 和同版本 README 中的两个模板。将领域与子主题填入系统提示，按原问题要求简答或明确未知。

## 判分

配方裁判给出 A 正确、B 错误、C 部分正确或 D 未尝试。每百题净分为 100 × (A − B) / 计划题数。C、D 及规则零分均计零，未决单列。

## 入口

从仓库根目录运行 `uv run rollout data verify --recipe general_eval_v2 --dataset aa_omniscience_public_v1_1`，仅准备本项并核验逐题材料。需要离线导入时参见[单独校验数据](../../../../docs/development.md#单独校验数据)。

[版本清单](source.lock.json) · [准备脚本](prepare.py) · [输入与判分](adapter.py)
