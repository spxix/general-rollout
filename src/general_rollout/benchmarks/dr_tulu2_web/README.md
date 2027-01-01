# DR Tulu2 Web

[发布来源](https://huggingface.co/datasets/allenai/dr-tulu2-web/tree/3107632776b7d985ca7c575223912aab5617a290) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

web 题集的 questions.jsonl。库存 1,021 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为发布方得分。根据原始题型路由短答提取与等价判断或分项裁判，分项按发布方权重聚合。
