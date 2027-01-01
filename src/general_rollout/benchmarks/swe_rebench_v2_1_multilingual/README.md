# SWE-rebench V2.1 Multilingual

[发布来源](https://huggingface.co/datasets/ibragim-bad/SWE-rebench-V2.1/tree/26c0145ded93168b0d5d095420155901ad2d5a2f) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

train 中的 Python、Go、TypeScript、JavaScript 与 Rust，按 Harbor 清单核验。库存 18,187 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。每个新题单都须按源镜像和摘要建立对应绑定。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为测试通过。按原分片行还原多语言项目和发布方 Harbor 环境，作答结束后注入测试，读取发布方验证报告。
