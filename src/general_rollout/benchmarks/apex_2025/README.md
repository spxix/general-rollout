# Apex 2025

[标准横评 v2](../../../../recipes/general_eval_v2/README.md) · 闭卷 · 12 题 · 数学等价正确率

## 来源与范围

上游为 MathArena/apex_2025。全量评测。仅在有权使用该版本数据的环境准备，使用条件以发布方为准。

准备 train 全量及赛事 YAML。原题前加入赛事要求，末答入框。使用配方的闭卷预算。

## 判分

与 ArXivMath 共用 MathArena 解析器，按完整末答的数学等价性计分。首次 setup 会在本地安装锁定的判分环境。

## 入口

从仓库根目录运行 `uv run rollout data verify --recipe general_eval_v2 --dataset apex_2025`，仅准备本项并核验逐题材料。需要离线导入时参见[单独校验数据](../../../../docs/development.md#单独校验数据)。

[版本清单](source.lock.json) · [准备脚本](prepare.py) · [输入与判分](adapter.py)
