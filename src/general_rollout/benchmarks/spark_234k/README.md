# SPARK-234K

[发布来源](https://huggingface.co/datasets/OpenDataArena/Spark-234K/tree/9cbf7513c53bdb8d0074906d7db92edeb97aa706) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

训练集全部十个学科，按原始科研问题及参考解判分。库存 600 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为裁判正确。裁判按原题和参考解核对科学推理。明确报告参考冲突时保留复核状态。
