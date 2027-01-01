# SWE-Gym Verified

[发布来源](https://huggingface.co/datasets/Arist12/SWE-Gym-Verified/tree/faf31c3d3b9147909304983cee0392645ff90518) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

Python 软件修复。使用 Verified 的 tasks 与 fp_tests，沿用冻结的独立验证协议。库存 382 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。每个新题单都须按源镜像和摘要建立对应绑定。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为测试通过。按 Verified 任务在独立环境应用模型提交的补丁，核对原始项目测试结果。
