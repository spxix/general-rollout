# HotpotQA v1 Distractor

[发布来源](https://huggingface.co/datasets/hotpotqa/hotpot_qa/tree/1908d6afbbead072334abe2965f91bd2709910ab) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

distractor 配置的 train 多跳检索与支持句。库存 68,136 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为联合精确。答案和支持事实须同时精确匹配。保留答案、证据及联合 F1。
