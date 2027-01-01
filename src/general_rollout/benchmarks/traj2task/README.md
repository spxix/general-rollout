# Traj2Task

[版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

unified-202612-final 终筛代码任务，覆盖 Python、Node.js、Go、Rust、C++、Shell 和混合技术栈，按禁网容器内的隐藏测试判分。库存 1,178 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。逐题核对动态清单与受保护材料。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为测试通过。依据动态来源清单还原代码任务，独立保护隐藏文件，按 Harbor 验证结果计分。
