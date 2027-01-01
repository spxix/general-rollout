# IF Multi Constraints Upto5

[发布来源](https://huggingface.co/datasets/allenai/IF_multi_constraints_upto5/tree/2e3a77407b7fce69f95b248d64a884e3ae1c2423) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

AllenAI 的 IF_multi_constraints_upto5，train 多约束指令。库存 79,454 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为约束得分。使用冻结的指令检查器验证各项限制，保留原始聚合分值。
