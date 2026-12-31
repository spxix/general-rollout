# BrowseComp-Plus

[标准横评 v2](../../../../recipes/general_eval_v2/README.md) · 工具 · 150 / 830 题 · 裁判正确率

## 来源与范围

上游为 Tevatron/browsecomp-plus。按配方的分层规则和种子 20261208 无放回抽取，核对入选集合和题序。仅在有权使用该版本数据的环境准备，使用条件以发布方为准。

先校验原始分片及发布方转换程序，在本地生成题库并校验全文摘要。使用 `--runtime` 另取语料、BM25 索引和搜索代码。断网沙盒只开放 search，每次最多五条，每条截取开头最多 512 个 Qwen3 tokens。

## 判分

沿用发布方无全文模板，100 轮上限，未采用示例的累计 10,000 输出限制。使用配方中的独立 DeepSeek 裁判替换 GPT-4.1，保留置信度，不另计引用分。

## 入口

从仓库根目录运行 `uv run rollout data verify --recipe general_eval_v2 --dataset browsecomp_plus`，仅准备本项并核验逐题材料。需要离线导入时参见[单独校验数据](../../../../docs/development.md#单独校验数据)。

[版本清单](source.lock.json) · [准备脚本](prepare.py) · [输入与判分](adapter.py) · [运行材料](runtime/)
