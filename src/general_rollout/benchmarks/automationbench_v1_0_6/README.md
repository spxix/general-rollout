# AutomationBench v1.0.6

[标准横评 v2](../../../../recipes/general_eval_v2/README.md) · 工具 · 120 / 600 题 · 严格通过率

## 来源与范围

上游为 zapier/AutomationBench。按配方的分层规则和种子 20261208 无放回抽取，核对入选集合和题序。仅在有权使用该版本数据的环境准备，使用条件以发布方为准。

按 Git blob 摘要取发布方代码和题库，用独立 Python 3.13 环境还原初态。六个领域各 20 题。保留原 system 与 user，隔离隐藏断言，断网仅开放 api_search、api_fetch、base64_encode。

## 判分

达到 50 轮步限且未提交记零。正常提交后独立检查服务范围与终态，按官方严格全通过计分。

## 入口

从仓库根目录运行 `uv run rollout data verify --recipe general_eval_v2 --dataset automationbench_v1_0_6`，仅准备本项并核验逐题材料。需要离线导入时参见[单独校验数据](../../../../docs/development.md#单独校验数据)。

[版本清单](source.lock.json) · [准备脚本](prepare.py) · [输入与判分](adapter.py) · [运行材料](runtime/)
