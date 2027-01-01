# SheetCopilot

[发布来源](https://github.com/BraveGroup/SheetCopilot/tree/09d38708a17e6a8a2aac25084849b929de3f04f2) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

Excel 工作簿编辑，使用发布方 v2 参考与 Linux 评测。库存 221 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为工作簿通过。将原生 XLSX 产物交给独立环境中的发布方 evaluate_one_task 验证。
