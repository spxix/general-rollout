# HLE-Diamond

[标准横评 v2](../../../../recipes/general_eval_v2/README.md) · 闭卷 · 1,000 题 · 裁判正确率

## 来源与范围

上游为 cais/hle-diamond。全量评测。仅在有权使用该版本数据的环境准备，使用条件以发布方为准。

按发布方版本准备 728 道文字题和 272 道图文题，包含原图。官方系统提示要求解释、终答和置信度。

## 判分

裁判只看问题文字、参考与回答，沿用官方 correct 指标。以独立 DeepSeek 裁判替换 o3-mini。

## 入口

从仓库根目录运行 `uv run rollout data verify --recipe general_eval_v2 --dataset hle_diamond`，仅准备本项并核验逐题材料。需要离线导入时参见[单独校验数据](../../../../docs/development.md#单独校验数据)。

[版本清单](source.lock.json) · [准备脚本](prepare.py) · [输入与判分](adapter.py)
