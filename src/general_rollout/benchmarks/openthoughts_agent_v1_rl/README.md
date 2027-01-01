# OpenThoughts Agent v1 RL

[发布来源](https://huggingface.co/datasets/open-thoughts/OpenThoughts-Agent-v1-RL/tree/39ab71434e90d8f87d2cd69c13b6d8a0cb2c238f) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

train 分区的终端任务，使用原始指令、环境与测试。库存 711 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为输出匹配。对照发布方只读任务的目标输出检查实际捕获的命令结果。
