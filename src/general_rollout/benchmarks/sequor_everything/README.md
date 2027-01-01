# SEQUOR Everything

[发布来源](https://github.com/deep-spin/SEQUOR/tree/6574f28abcc128f2a497ef8a7bf5b628aa432903) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

Everything 测试集的 50 轮约束跟踪任务。库存 59 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为全轮通过。逐轮裁判当前有效的限制条件，包括新增、替换和撤回。每轮全部满足才通过。
