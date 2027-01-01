# OpenResearcher

[发布来源](https://huggingface.co/datasets/OpenResearcher/OpenResearcher-Dataset/tree/1edca18c5d7c9c105762da4f3c5c2b83855b3c6e) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

seed_42 问答，基于全量官方语料进行评测隔离后使用 Lucene BM25 离线检索。库存 1,000 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为裁判正确。使用带有冻结检索索引和网页的工具镜像，结合检索记录核验作答并按锁定裁判判分。
