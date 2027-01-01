# ORBIT 20K

[发布来源](https://huggingface.co/datasets/orbit-ai/orbit-20k/tree/de2220c6f0210a03941fe9ac0f350833ba30e73f) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

train 中经外部核验、附页覆盖检查点的检索任务。库存 1,594 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为证据通过。逐条核对原始事实、引用和答案。全部事实获得支持、引用有效且答案正确才得分。
