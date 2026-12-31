# IFBench

[标准横评 v2](../../../../recipes/general_eval_v2/README.md) · 闭卷 · 300 题 · 宽松、严格

## 来源与范围

上游为 allenai/IFBench_test。全量评测。仅在有权使用该版本数据的环境准备，使用条件以发布方为准。

评测题位于发布方 train 分片。按原顺序直接传入提示，另准备官方检查器和语言资源。

## 判分

语言检测种子固定为 0。整题约束均满足才通过。主列采用允许移除首尾行或星号等变体的宽松口径，另报原文严格分。

## 入口

从仓库根目录运行 `uv run rollout data verify --recipe general_eval_v2 --dataset ifbench`，仅准备本项并核验逐题材料。需要离线导入时参见[单独校验数据](../../../../docs/development.md#单独校验数据)。

[版本清单](source.lock.json) · [准备脚本](prepare.py) · [输入与判分](adapter.py)
