# 两个 Python 项目的检查实测 · v7.16

这次想回答两个问题。准备提交的改动有多少能被当前规则检查？看到前四处结果之后，继续等能换来什么？

**日常提交中，20 次只有 1 次有可检查的条件。** 在另做的一组大范围比较中，前四处之外找到六个可以用具体输入重现的测试盲区。两个结果的分母不同。不能据此声称日常使用每次都能找到问题。

## 日常提交

固定 [more-itertools v10.5.0](https://github.com/more-itertools/more-itertools/tree/4998a257373f36e91edef7324572ed8df10f39d1) 和 [MarkupSafe 3.0.2](https://github.com/pallets/markupsafe/tree/28ace20b140d15c083e1cbc163ee6b7778ba098c)。从发布提交往前沿第一父提交链各取 10 对相邻版本，合并提交与其第一父提交比较。用旧版本作为临时仓库 HEAD，把新版本的树读入暂存区，调用正常的预览和检查流程。没有手挑“容易出结果”的提交。

| 项目 | 总提交 | 有可编辑 Python 源码变化 | 有支持的条件 | 超过 4 处 |
|---|---:|---:|---:|---:|
| more-itertools | 10 | 8 | 1 | 0 |
| MarkupSafe | 10 | 1 | 0 | 0 |

唯一命中的是 [sort_together 新增 strict 选项](https://github.com/more-itertools/more-itertools/commit/2ff5c5a2df0ba40f4ec44cd91b9ffeef8ae67014)。原测试通过 662 项，关闭严格模式后测试失败。检查耗时 4.757 秒。其余 19 次没有适用位置，没有发起变异测试，不能当作 19 次检查通过。其中 11 次没有可编辑 Python 源码变化，其余 8 次有源码变化但未命中规则。仅这一组数据不足以比较排序算法。

## 大范围比较，单列两个跨版本差异

为了测超过一批的情况，另将 more-itertools v8.14.0 对比 v10.5.0，MarkupSafe 2.1.5 对比 3.0.2。后者没有支持的位置。以下全部数字只来自前者，同一行的两个比较算两个位置。

| 检查范围 | 检查点 | 原测试能发现 | 原测试仍通过 | 无法判断 | 批次耗时 |
|---|---:|---:|---:|---:|---:|
| 前 4 处 | 4 | 3 | 1 | 0 | 14.437 秒 |
| 继续检查 | 38 | 23 | 15 | 0 | 113.915 秒 |
| 合计 | 42 | 26 | 16 | 0 | 128.352 秒 |

每批先复测基线，原测试通过 663 项。共 11 批、53 次 pytest。快速模式直接取同一次完整运行的第一批，避免对随机行为做两次不同的抽样。计时含各批重新读取快照、创建副本和执行测试，不含初始预览、界面等待和后续确认。Windows、Python 3.13.2、pytest 9.2.0 下的一次记录。运行时间和涉及随机数的结果可能变化。

### 16 处没报警，哪些值得补测试

看过结果后，按公开函数的行为**人工设计**六个断言，先在原始发布版验证六个均通过，再只用这六条分别检查原先幸存的 16 个变体。没有训练模型或让模型在线生成补丁。每条变体只修改一个位置。

| 检查点序号 | 使用的边界 | 结果 |
|---|---|---|
| 9 | 分组时最小和最大组长都等于 1 | 把允许相等改为禁止相等后，原本合法的分组消失 |
| 12、13、15 | 严格抽样，从一个元素中取一个，分别用普通、权重和计数模式 | 三种路径都不应把“刚好够”判为“不够” |
| 20、21 | 可重复组合的长度为 0 或刚好等于输入长度 | 两个合法端点被各自变体拒绝 |

这六处都在第一批之后。第一个有新断言支持的遗漏位于第 3 批，累计 37.261 秒。这是事后对照，用户仍需时间判断业务预期。例子见 [more.py](https://github.com/more-itertools/more-itertools/blob/4998a257373f36e91edef7324572ed8df10f39d1/more_itertools/more.py#L3333) 和 [补充实验脚本](../eval/boundary_control.py)。六条样例是看到结果后专门编写的，不能算对陌生缺陷的独立检出率，也不能说发现了上游六个 Bug。

另外十处未被这些断言区分。例如第 3 处使用窗口步长与宽度比较，两者相等时两条分支都取同一个填充长度。改变等号不会改变这里的数值结果。其余位置可能涉及等价行为、运行版本或缺少有效输入，不统一标成误报或真实缺陷。

## 一个真实旧错误，为什么工具没查到

[MarkupSafe 的修复](https://github.com/pallets/markupsafe/commit/54bb00bfafe57582bc196ac92eda32cb942f0025)改变了识别普通字符串的方式。代理对象可以报告被代理对象的类型，实际类型却不同。这里用的是身份比较，当前边界与开关规则没有生成变体。事后选此例，用相同测试分别运行修复前后的 Python 实现。只替换测试目录，保留各版本的实现及配置。

| 测试来源 | 修复前 | 修复后 |
|---|---|---|
| 修复当时 | 37 通过，37 跳过 | 37 通过，37 跳过 |
| [后来补充的测试](https://github.com/pallets/markupsafe/commit/e85aff4d878aa458d5c1e879bf475d8483647f71) | 38 通过，1 失败，39 跳过 | 39 通过，39 跳过 |

失败的是纯 Python 路径的 test_proxy。跳过的加速扩展路径没有验证。这个例子使用上游已有的回归测试，未参与上述六条样例的设计。它证明旧测试确实漏过一个真实问题，也暴露了工具的覆盖边界。**下一步先试验用同一批测试分别检查改动前后的真实行为**，观察能否保护新修复。不能把旧版也通过一律视为问题，重构可能本来就应该保持行为。

## 复现

在已安装依赖的项目根目录用 PowerShell 运行。仓库克隆保留各自许可证，见 [MIT](https://github.com/more-itertools/more-itertools/blob/4998a257373f36e91edef7324572ed8df10f39d1/LICENSE) 和 [BSD-3-Clause](https://github.com/pallets/markupsafe/blob/28ace20b140d15c083e1cbc163ee6b7778ba098c/LICENSE.txt)。本项目未打包上游源码，脚本使用指定提交，不修改原克隆的工作树。

~~~powershell
git clone --no-checkout --depth 50 --branch v10.5.0 https://github.com/more-itertools/more-itertools.git runs/trial/more
git -C runs/trial/more fetch --depth=1 origin refs/tags/v8.14.0:refs/tags/v8.14.0
git clone --no-checkout --depth 50 --branch 3.0.2 https://github.com/pallets/markupsafe.git runs/trial/markup
git -C runs/trial/markup fetch --depth=1 origin refs/tags/2.1.5:refs/tags/2.1.5
$py = '.\.venv\Scripts\python.exe'
& $py -m eval.review_trial runs/trial
~~~

上一步只读 Git 做预览。用 git show 审查对应版本的源码、测试与配置。只有确认可信后才运行下列命令，临时副本无法限制本机或网络访问。使用 PowerShell 7，保留输出文件以便复核。若本次幸存位置与报告不同，边界复查依然针对报告中固定的 16 处。

~~~powershell
& $py -m eval.review_trial runs/trial --trusted | Set-Content -Encoding utf8 runs/trial.jsonl
& $py -m eval.review_trial --summary runs/trial.jsonl
& $py -m eval.boundary_control runs/trial/more --trusted
& $py -m eval.history_control runs/trial/markup --trusted
~~~

摘要按项目和样本组独立统计。first 指首批，extra 指其余批次。未运行的预览只有位置计数。出现 error、aborted 或 UNKNOWN 请单独检查原始记录，不应当作未发现错误。

## v7.17 修复前后对照

使用与扩展相同的 src.replay.replay 路径，在独立临时仓库中预览、确认快照，交替运行暂存版和旧版两轮。每组固定同一份测试和配置。以下是特意选取的机制检查，不能据此推算现实项目的准确率。

| 对照 | 两边均通过 | 涉及跳过 | 仅旧版失败 |
|---|---:|---:|---|
| MarkupSafe，修复当时的测试 | 37 | 37 | 无 |
| MarkupSafe，同一修复加后来测试 | 38 | 39 | test_proxy 在旧实现的 _native.py 第 3 行抛出 AttributeError |
| more-itertools，[all_equal 迭代次数](https://github.com/more-itertools/more-itertools/commit/35f8e41dc6cad3310d8fbe9a618c121a2b8d379c) | 662 | 1 | test_groupby_calls 在 test_recipes.py 第 176 行断言失败 |
| more-itertools，[sort_together 新参数](https://github.com/more-itertools/more-itertools/commit/2ff5c5a2df0ba40f4ec44cd91b9ffeef8ae67014) | 661 | 1 | test_strict 在 test_more.py 第 2180 行抛出 TypeError |

第二行是已知旧错误，表现为属性异常。第三行断言约束内部调用次数，不足以说明对外返回值变化。第四行使用了旧接口没有的参数。失败形式只能帮助定位，判断是否防住目标错误仍要看具体需求。未执行的加速扩展路径没有纳入判断。

使用上文已审查的两个克隆，分别运行以下命令。脚本不会改动原克隆，也不需要模型。

~~~powershell
& $py -m eval.history_control runs/trial/markup --trusted --replay
& $py -m eval.history_control runs/trial/more --trusted --more
~~~

## v7.18 定位到具体测试函数

用上节两条命令重新运行同样四组历史对照，在 JSON 中核对 definitions、unmapped 和每个旧版失败的 origin。下表中的行号取自本次暂存测试定义，失败位置取自运行时调用栈。

| 样本 | 观察到的新增定义 | 运行结果 |
|---|---|---|
| MarkupSafe 修复当时 | 无 | 37 项两版通过，37 项涉及跳过 |
| MarkupSafe 后来补测 | tests/test_escape.py 的 test_proxy 第 50 行、test_subclass 第 64 行 | 前者在旧实现抛出属性异常，后者在两版均通过。各有一项加速扩展用例跳过 |
| more-itertools 迭代次数 | tests/test_recipes.py 的 AllEqualTests.test_groupby_calls 第 163 行 | 第 176 行断言仅旧版失败 |
| more-itertools 新参数 | tests/test_more.py 的 SortTogetherTest.test_strict 第 2176 行 | 旧版不接受该参数，第 2180 行触发 TypeError |

四组均没有无法定位的用例。这是对已知案例的回放，没有逐个手工核验所有未改动定义，不能据此推算定位准确率。工具不根据失败形式认定业务缺陷。

另有人工构造的混合对照，见 tests/unit/test_replay.py 的 test_mixed_replay。测试文件里同时有新增方法、只修改了参数装饰器的函数、仅因辅助函数变化而使用不同输入的原有函数，以及另一个类里的同名方法。新增方法与修改定义各有一项旧版失败，原有函数也有一项。修改定义的另一组参数仍在两版通过。文件级别标注会丢失这些区别。

## v8.0 两组草稿对照

在已安装开发依赖并配置本地引擎的源码目录中运行 `cd extension`、`npm run compile`、`node headless.cjs`。脚本模拟 VS Code 交互，在两个独立临时 Git 仓库运行真实引擎、Git 和 pytest，检查报告内容、导出文件、索引不变及草稿未写入仓库。

| 构造仓库 | HEAD → 暂存实现 | 确认输入（均期望 true） | 精简后 | 发现本批模拟改动 | 草稿仅旧版断言失败 |
| --- | --- | --- | --- | --- | --- |
| delivery | x > 100 → x >= 100 | 100、120 | 100 | 1/1 | 1 |
| quota | x < 11 → x <= 10 | 10、3 | 10 | 1/1 | 0 |

两个项目的原有测试分别只检查 120 和 3。第一组把 >= 改成 >，刚好恢复旧行为。第二组把 <= 改成 <，输入 10 可以发现模拟改动，但旧版和暂存版对 10 都返回 true。若业务允许小数，10.5 可以区分两版。若输入只允许整数，两种写法在这个范围内等价。10.5 是手算分析，未加入表中实验。

精简按每批能发现的模拟改动集合选择最少样例，不保证保留所有能区分旧实现的输入。这里验证流程和反例，不估计真实项目中的检错率。
