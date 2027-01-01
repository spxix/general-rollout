# PhysReason Full Medium Difficult

[发布来源](https://huggingface.co/datasets/zhibei1204/PhysReason/tree/b63b7fa6e6bc99563038cafb1e136b060da2f91d) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

PhysReason-full 的 medium、difficult 层，含文本与图文题。库存 558 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为全部正确。模型接收原图，按小问判定并保留发布方权重得分，全部小问正确才得主分。
