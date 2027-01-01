# DR Tulu2 Finance

[发布来源](https://huggingface.co/datasets/allenai/dr-tulu2-finance/tree/42ea10d51164c24986ea0958342e4a5f6d5e31ac) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

finance 题集的 questions.jsonl。库存 100 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为发布方得分。沿用该子集的检索工具和分阶段判分，按短答提取或发布方加权检查项计分。
