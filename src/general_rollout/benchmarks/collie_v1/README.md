# COLLIE v1

[发布来源](https://github.com/princeton-nlp/Collie/tree/efce1c882e995cca65e1244545167a95dba72df9) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

英文单轮指令，覆盖句、段、篇结构约束。库存 1,307 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为约束通过。使用发布方 COLLIE 检查器，只加载冻结的约束数据。
