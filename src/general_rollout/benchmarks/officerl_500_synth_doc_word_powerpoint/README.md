# OfficeRL 500 Synth Doc Word PowerPoint

[发布来源](https://huggingface.co/datasets/baidu-frontier-research/OfficeRL-500/tree/f6af880165628ee53ff3423dd45af20b043c3e23) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

synth-doc 中的 Word 和 PowerPoint 文档任务。库存 312 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为文档通过。检查生成的 Word 或 PowerPoint 文档，在独立环境使用发布方规则及其 XML 模式文件验证。
