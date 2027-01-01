# FinQA

[发布来源](https://github.com/czyssrs/FinQA/tree/0f16e2867befa6840783e58be38c9efb9229d742) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

dataset/train.json 财报检索与数值推理。库存 5,920 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为执行正确。布尔结果忽略大小写，有限数值与参考执行结果均舍入至五位小数再比较。
