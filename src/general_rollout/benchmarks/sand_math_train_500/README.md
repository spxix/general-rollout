# SAND MATH Train 500

[发布来源](https://huggingface.co/datasets/amd/SAND-MATH/tree/deb9b3de36297b3fcc7ee64a8ca7d0020854165c) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

sand_math_500.json 数学推理题。库存 402 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为等价匹配。复用冻结的 DeepMath 校验协议，在隔离进程中比较结果。
