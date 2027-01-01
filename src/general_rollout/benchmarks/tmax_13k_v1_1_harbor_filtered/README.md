# TMax 13K v1.1 Harbor Filtered

[发布来源](https://huggingface.co/datasets/TMaxxx/tmax-13k-v1.1-harbor/tree/5305c26042bf4c312fe24cb1b6e3191a0057040a) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

Harbor train 包，按 v1.1 metadata 选用 filtered 子集并排除已知验证缺陷。库存 6,851 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。每个新题单都须按源镜像和摘要建立对应绑定。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为测试通过。固定每题基础镜像与工作目录封装层，在作答后注入发布方 Harbor 验证器并检查测试证据。
