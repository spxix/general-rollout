# Nemotron RL Structured Outputs v2

[版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

历史版本的结构化输出题，沿用原有清洗与准入结果。库存 35,220 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为结构通过。使用隔离的 NeMo Gym 校验器判定生成结果，锁定已验收数据摘要。
