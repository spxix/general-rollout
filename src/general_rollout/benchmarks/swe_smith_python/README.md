# SWE-smith Python

[发布来源](https://huggingface.co/datasets/SWE-bench/SWE-smith/tree/699b53400d3855206a0fbf3ff4beaf1a52f4f232) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

2025 论文版 train，Python 仓库的 Procedural 和 LM Rewrite 注错子集。库存 4,928 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。每个新题单都须按源镜像和摘要建立对应绑定。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为测试通过。采集相对于初始提交的改动，独立还原原始项目并运行冻结的修复测试。
