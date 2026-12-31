# ArXivMath

[标准横评 v2](../../../../recipes/general_eval_v2/README.md) · 闭卷 · 151 题 · 数学等价正确率

## 来源与范围

上游为 MathArena/arxivmath 与 MathArena/arxivmath-0626。全量评测。仅在有权使用该版本数据的环境准备，使用条件以发布方为准。

按配方顺序拼接两版共 103 + 48 题。保留各自 YAML 与原题格式，要求末答入框。

## 判分

按配置处理列表、分隔符和非严格格式，仅比较末答。与 Apex 共用本地隔离的 MathArena 环境。

## 入口

从仓库根目录运行 `uv run rollout data verify --recipe general_eval_v2 --dataset arxivmath`，仅准备本项并核验逐题材料。需要离线导入时参见[单独校验数据](../../../../docs/development.md#单独校验数据)。

[版本清单](source.lock.json) · [准备脚本](prepare.py) · [输入与判分](adapter.py)
