# AA-LCR v1.1

[标准横评 v2](../../../../recipes/general_eval_v2/README.md) · 闭卷 · 100 题 · 裁判正确率

## 来源与范围

上游为 ArtificialAnalysis/AA-LCR。全量评测。仅在有权使用该版本数据的环境准备，使用条件以发布方为准。

取题表及 30 组材料，按 CSV 顺序拼接带编号的全文和问题，全程不检索、不摘要。

## 判分

使用官方模板与配方裁判比较问题、修订标答和终答，读取 JSON verdict。裁判不重读全文。

## 入口

从仓库根目录运行 `uv run rollout data verify --recipe general_eval_v2 --dataset aa_lcr_v1_1`，仅准备本项并核验逐题材料。需要离线导入时参见[单独校验数据](../../../../docs/development.md#单独校验数据)。

[版本清单](source.lock.json) · [准备脚本](prepare.py) · [输入与判分](adapter.py)
