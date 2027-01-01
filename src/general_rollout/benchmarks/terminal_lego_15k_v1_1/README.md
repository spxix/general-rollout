# Terminal Lego 15K v1.1

[发布来源](https://huggingface.co/datasets/TMaxxx/agent-task-terminal-lego-15k-v1.1/tree/d0821c2e67f4a735b04c9f308ec7c80605bc9007) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

Lego-X/Terminal-Lego-15k 任务，使用 TMaxxx 的 agent-task-terminal-lego-15k-v1.1 转换包。库存 13,498 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为测试通过。非特权用户在隔离工作区中使用 shell，作答结束后注入原测试和必要的发布方初始化脚本。检查 pytest 退出码与 CTRF 测试报告。
