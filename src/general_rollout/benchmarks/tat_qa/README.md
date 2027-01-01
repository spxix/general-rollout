# TAT-QA

[发布来源](https://github.com/NExTplusplus/TAT-QA/tree/870accc41953dcde885aabeb963d94aabdc0fbc3) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

dataset_raw 的 train 财务表格及段落推理。库存 12,875 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为精确匹配。使用锁定的 TAT-QA 官方度量模块，另计 F1 与数量级匹配。
