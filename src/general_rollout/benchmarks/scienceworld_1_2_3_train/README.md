# ScienceWorld 1.2.3 Train

[发布来源](https://pypi.org/project/scienceworld/1.2.3/) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

train 的物态、测温与电路实验任务。库存 1,464 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为终态满分。首次作答前要求初始观测与锁定摘要相符。检查动作次序、奖励累计与终态，完成且终态为 100 才得分。
