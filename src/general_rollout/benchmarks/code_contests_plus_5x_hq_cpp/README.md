# Code Contests Plus 5x HQ CPP

[发布来源](https://huggingface.co/datasets/ByteDance-Seed/Code-Contests-Plus/tree/96c850540fade31d384a25766461e0da6b08f5fc) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

CodeContests⁺ 的 ccplus_5x 高质量子集，使用 C++ 作答。库存 3,966 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。已有测试可随快照导入，未提供时在线准备从分析机提取。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为测试通过。只接收一份 C++17 程序。按完整分片摘要、行号和 checker 摘要提取全量测试，在独立容器内编译并逐例判题。
