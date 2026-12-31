# MMMU-Pro Vision-only

[标准横评 v2](../../../../recipes/general_eval_v2/README.md) · 闭卷 · 300 / 1,730 题 · 选项正确率

## 来源与范围

上游为 MMMU/MMMU_Pro。按配方的分层规则和种子 20261208 无放回抽取，核对入选集合和题序。仅在有权使用该版本数据的环境准备，使用条件以发布方为准。

按学科各取 10 题，另核对标准分片的选项数量。保留原图，使用官方视觉指令，要求末行给出字母。

## 判分

用独立检查环境运行官方选项映射和解析逻辑，取消随机猜测，提取失败记零。

## 入口

从仓库根目录运行 `uv run rollout data verify --recipe general_eval_v2 --dataset mmmu_pro_vision_only`，仅准备本项并核验逐题材料。需要离线导入时参见[单独校验数据](../../../../docs/development.md#单独校验数据)。

[版本清单](source.lock.json) · [准备脚本](prepare.py) · [输入与判分](adapter.py)
