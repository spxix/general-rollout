# PolyMath

[发布来源](https://huggingface.co/datasets/AIMO-Corpus/PolyMath/tree/22e85180acdc366c18df90701fac7f70c1307dfb) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

normal 训练集中的竞赛题。库存 800 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为等价匹配。使用隔离的 Math-Verify，按原始数学表达式的等价性计分。
