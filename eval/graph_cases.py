"""Development labels frozen against v8.2 before implementing call expansion.

Each question requires the entry and the named definitions. No labels are sent
to retrieval. These cases are correlated slices of one repository, not a holdout.
"""

REVISION = "3e5d4ddf282b3bb61be7b546ff1b52d29711e499"
BUDGETS = (1500, 3000, 6000)
CASES = [
    ("stamp 如何生成指纹", "staged.stamp verify.snapshot_id"),
    ("matrix 如何判断变异结果", "amplify.matrix challenge.classify"),
    ("replay.prepare 怎样读取版本文件", "replay.prepare staged.read_files"),
    ("edit.propose 怎样检查模型的候选", "edit.propose engine.checked_candidate"),
    ("edit.verify 怎样执行测试", "edit.verify verify.run_tests"),
    ("packing.pack 是否超出预留", "packing.pack budget.estimate"),
    ("diagnose_worker.chat_context 如何选择片段", "diagnose_worker.chat_context diagnose_worker.preview engine.locate"),
    ("staged.staged 怎样决定指纹", "staged.staged staged.stamp verify.snapshot_id"),
    ("replay.replay 怎么归属测试结果", "replay.replay origins.attribute"),
    ("challenge.classify 哪个函数构造命中矩阵", "challenge.classify amplify.matrix"),
    ("verify.snapshot_id 暂存指纹从哪里调用", "verify.snapshot_id staged.stamp"),
    ("engine.checked_candidate 如何用于生成修改", "engine.checked_candidate edit.propose"),
]
