# AppWorld 0.2.0 Train

[发布来源](https://github.com/StonyBrookNLP/appworld/tree/42b5bcf3cd334fee33f0c37c02070a9f5807add5) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

0.2.0 数据包中的 train 应用任务，通过 Python 操作 API。库存 90 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为任务通过。在独立应用环境中执行动作，作答结束后注入该任务的官方评估器，按最终应用状态计分。
