# Multi-IF Chinese

[发布来源](https://huggingface.co/datasets/facebook/Multi-IF/tree/0ab97ce0b45c7f57772e8ba2ac1616f4b00bd3aa) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

multiIF_20241018.csv 中语言为 Chinese 的三轮指令。库存 452 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为全轮通过。基于真实多轮作答逐轮执行发布方严格指令检查。所有轮次都通过才得分。
