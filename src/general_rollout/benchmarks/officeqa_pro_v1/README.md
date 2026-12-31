# OfficeQA Pro v1

[标准横评 v2](../../../../recipes/general_eval_v2/README.md) · 工具 · 133 题 · 1% 容差、精确

## 来源与范围

上游为 databricks/officeqa。全量评测。仅在有权使用该版本数据的环境准备，使用条件以发布方为准。

准备题表与发布方奖励函数。使用 `--runtime` 可另取 697 份只读公报。沿用 Hermit 指引，路径改为容器内目录，移除网页搜索。断网开放文件和 shell，需外部数值的题仍计入。

匿名访问可能返回 HTTP 401。请先取得 databricks/officeqa 的访问权，并将 Hugging Face 令牌写入`.private/config.yaml` 的 `data.hf_token`，或按[离线导入](../../../../docs/development.md#单独校验数据)使用授权快照。

## 判分

按官方奖励函数提取最后一个完整答案标签，缺失时检查正文。主列使用 1% 相对容差，同时报告零容差的精确分。

## 入口

从仓库根目录运行 `uv run rollout data verify --recipe general_eval_v2 --dataset officeqa_pro_v1`，仅准备本项并核验逐题材料。需要离线导入时参见[单独校验数据](../../../../docs/development.md#单独校验数据)。

[版本清单](source.lock.json) · [准备脚本](prepare.py) · [输入与判分](adapter.py)
