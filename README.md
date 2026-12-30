# LLM Code Medic · V9.4

**为什么修复停了？** 输出面板会标出哪一轮编辑没进入测试，并区分原文不存在、出现多次、没有变化和编辑越界。新增离线评测可检查当时的源码片段能否容纳一份经过验证的参考补丁。[检索、修改与验收分阶段复核](docs/AUDIT.md)

**第二轮修复会额外发送哪些代码？** Agent 在确认前单列相对首轮新增的行号。我们还用相同的首轮补丁，比较了固定范围和根据测试重新定位的实际 DeepSeek 回答。三个受控定位案例受益，一个提前停止的案例错过了修复，两个真实发行包中两组结果相同。[结果与复核](docs/SECOND_ROUND.md)

**第一轮增删代码后，测试在同一文件的另一行失败？** Agent 现在会把候选行号换算回原始文件，只用能对应到完整原文的行决定是否重新定位。在输出面板查看行号变化。[多阶段故障对照与边界](docs/DECISION_TRIAL.md)

**测试变绿后，补丁还会在哪些输入上出错？** v9.1 用三个历史发行包对照四种修复策略。普通单轮与 Agent 各有两题通过可见测试，加入留出用例后分别剩两题和一题。样本很小，且 Agent 未触发第二轮，暂时保留普通模式为默认。[实验方法、误修分析与复现](docs/UPSTREAM_TRIAL.md)

**修了一处，测试又在别处失败？** 在「验证并预览修复」中选 Agent，将 codeMedic.maxAttempts 设为 2。工具会对照两次测试，选择保留当前范围、按新调用栈重新找代码或提前停止。每轮确认文件和费用，最后人工审核差异。也可以继续使用普通修复。[使用方法、失败案例和离线对照](docs/REPAIR_AGENT.md)

**只有问题，没有函数名？** 用「本地定位」描述需求。侧栏会尝试推断入口，显示候选位置、匹配词和自动线索的处理方式。建议先核对入口，再决定是否发送。若已知准确函数名，直接填写本地检索词。[入口选择与独立复测](docs/ENTRY_SELECTION.md)

**v8.4 调用图基线。** 在四个外部 Python 包的 16 道题上，给定正确入口、预算 3000 字符时，找齐全部目标函数的题数从 1 增至 8。只给英文问题时，两组均为 0。建议先用「本地定位」核对入口。[外部检索评估与复现](docs/EXTERNAL_RETRIEVAL.md)

**只知道入口函数名？** 在「问仓库」「改代码」或「本地定位」里检索 shipping_label 等函数名，预览会尝试在字符预算内补齐调用链，并标出选入理由。可以关闭 codeMedic.graphContext。[如何使用](extension/README.md#调用图检索) · [对照实验与局限](docs/GRAPH_CONTEXT.md)

**这个函数由谁调用？** 在「本地定位」或「问仓库」检索后，展开片段的「静态调用关系」，可跳到候选定义和调用位置。支持显式导入别名、相对导入和转导出，跳转前重新核对快照。[使用与边界](extension/README.md#静态调用关系) · [索引实验](docs/BINDING_INDEX.md)

**从一句需求开始。** 在 VS Code 打开已保存的 Python 文件，选择「问仓库」「改代码」或「本地定位」。描述任务后按 Enter，先在本机查找相关代码，核对范围再决定是否发送。也可以直接选择「普通聊天」。[任务入口](extension/README.md#任务入口) · [技术路线](docs/ROADMAP.md)

**准备提交修复？** 保存并暂存改动，在 Code Medic 侧栏选择「提交前审查」。工具检查测试盲区，根据你确认的预期值精简测试，并用同一批临时草稿对照 HEAD 和暂存实现。报告分别列出模拟改动和真实版本差异。支持手写、Code Medic 或其他工具生成的 Python 修改。无需模型密钥。[从修复到报告](extension/README.md#提交前审查)

**提交前想留一份检查记录？** 在同一个 VS Code 窗口完成暂存区盲区检查或测试对照，运行「Code Medic: 预览并导出暂存审查报告」。报告分别列出未检查的位置、测试没有发现的变化和仅在旧版失败的测试。只合并同一份暂存快照的结果。[保存本地 Markdown](extension/README.md#暂存审查报告)

**哪些新测试能分辨修复前后的差别？** 测试对照会列出本次新增、修改的测试函数，标出定义位置，并按参数用例统计旧版断言失败、其他异常、两版均通过和跳过。原有测试也可能因共享辅助函数变化而出现差异。[如何解读测试来源](extension/README.md#如何解读测试来源)

**新写的测试能抓住旧错误吗？** 在可信 Git 仓库中暂存修复和测试，运行「Code Medic: 对照修复前后的测试结果」。工具将同一批测试分别放到上次提交和暂存实现上，列出只在旧版失败的断言与其他异常。无需模型。[操作示例与结果解读](extension/README.md#对照修复前后的测试结果)

**什么时候值得检查全部？** 在一次 42 处的跨版本检查中，补写的六条边界测试能抓到第一批以后的六个人为错误。另取的 20 次日常提交中，仅一次有适用位置。[查看两个开源项目的对照、耗时与局限](docs/REVIEW_TRIAL.md)

**提交之前，试试把刚改过的条件写错，看看测试会不会报警。** 在可信 Python 仓库中暂存改动，打开 VS Code 命令「Code Medic: 检查 Git 暂存改动的测试盲区」。先预览可检查的位置，选择检查全部或快速检查前 4 处，在临时副本运行 pytest。可继续用确认过的业务样例生成回归测试草稿。适用于自己或其他助手写的代码，不调用模型。[查看范围和限制](extension/README.md#检查-git-暂存改动的测试盲区)

**不知道正确答案，也能找出错误吗？** 在可信 Python 项目里运行「Code Medic: 检查行为关系并缩减反例」。确认换序或重复不应改变结果后，工具会对比两次输出，并尝试删掉无关元素。全程无需模型。[示例和适用范围](extension/README.md#检查行为关系并缩减反例)

**第二轮还够用吗？** 可在首次请求前给重试留一半额度。若失败反馈使第二轮超额，可在首次已发送的代码中重选，保留第一轮修改的原文，再确认是否发送。[配置两轮预算](extension/README.md#两轮修复预算)

**预测和实际相差多少？** 修复结束后查看 Code Medic 输出面板。如果实际用量超过预留，或模型输出达到上限，会提示你核对补丁完整性。参见[预算验收与限制](docs/BUDGET_ACCEPTANCE.md)。

**这轮修复大概要花多少钱？** 发送前可查看输入、预留量和历史输出对应的费用。结束后按服务返回的用量折算。支持默认的 DeepSeek 和 Gemini 文本模型。[查看价格依据与限制](extension/README.md#修复费用)

**本轮可能用多少 Token？** 在线修复会在发送前显示估算输入。相似记录满 5 条后，还能看到历史输出中位数和本轮总量参考。实际消耗可能超出历史范围。[查看本地预测设置](extension/README.md#本地用量预测)

**测试通过了，补丁有没有绕开原逻辑？** 如果候选在函数开头提前返回，导致原调用不可达，Code Medic 会在 Diff 审查中标出相关行。在线修复结束后可查看各轮已知的总 Token 用量和预算余额。参见[使用说明](extension/README.md#修复用量与审查提示)与[隐藏测试对照](docs/ROADMAP.md#v78-已交付--修复结果对照)。

**超出预算，哪些代码值得留下？** 在线修复首轮超过设置的 Token 软预算时，选择「按预算选取」。Code Medic 会比较不同文件组合，优先保留相关片段及其调用的模块，展示新的预留量和保留文件，等你确认后再发送。[使用方法](extension/README.md#按预算选取)

**先看预算再发代码。** 在线修复在本地复现故障后，会逐轮展示输入 Token 估算、输出上限和预留量。可先缩减源码再决定是否发送，在设置中用 codeMedic.tokenBudget 限制预留。详见[修复预算](extension/README.md#修复预算)。

**出错的输入太长？** 在已保存的 Python 文件中运行[缩减故障输入](extension/README.md#缩减故障输入)。提供函数名和一条会抛异常的列表或字符串，Code Medic 会在临时副本里尝试删掉无关部分，报告可复制的输入、异常位置和执行次数。仅适用于可信项目。

**测试全绿，能挡住下一次改错吗？** Code Medic 可以在临时副本里把满 100 元免运费改成超过 100 元免运费。如果测试仍然通过，它会指出哪一行值得补测。无论代码来自你、其他编程助手还是 Code Medic，都能在 VS Code 中选中已保存的 Python 源码运行「检查测试盲区」。无需模型密钥。

**从漏检到回归测试**　输入并核对业务样例，Code Medic 会把它们变成可运行的 pytest 测试，在副本里验证哪些样例能发现漏检的改动，并复测最小组合。运行 python -m eval.amplify 可离线复现。详见[使用步骤](extension/README.md#生成回归测试)与[技术路线](docs/ROADMAP.md)。

[试用测试盲区检查](extension/README.md#检查测试盲区) · [离线对照脚本](eval/challenge.py)

也支持行内补全、仓库问答、多文件编辑、故障定位与修复。生成修改时先审查 Diff，再验证，最后决定是否写入。修复模式会先执行测试。只在可信项目上运行。

### 把改动交给测试试一试

在仓库根目录运行 python -m eval.challenge。脚本保持运费实现不变，对比基础测试、只加门槛测试、只加加急测试、两者都加四组情况。每组分别关掉加急分支、改变免运费比较符，报告哪些用例会失败。

这种方法称为变异测试。可参考 [mutmut 的项目文档](https://mutmut.readthedocs.io/en/latest/index.html)。本项目自行实现了针对选区和候选补丁改动行的有限检查，复用自己的 pytest 副本与结果比对逻辑，没有引入 mutmut 依赖。仅覆盖少数条件，不替代全面测试或代码审查。

[试用行内补全](extension/README.md#python-行内补全) · [试用加急配送功能编辑](extension/README.md#用自然语言修改多个文件) · [VS Code 快速上手](extension/README.md) · [离线示例](examples/checkout) · [配对评测](#配对评测)

## Windows 快速开始

使用安装版请准备同版本源码和 VSIX，按[安装与自检](extension/README.md#安装与自检)绑定引擎。已安装 VSIX 时无需 Node 或 F5。侧栏提供模型状态、只读诊断、验证修复和撤销入口。

以下为源码开发流程，建议使用 Python 3.13、Node 22 和 npm。在仓库根目录执行以下命令。只使用 CLI 时可以省略两条 npm 命令。

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm.cmd ci --prefix extension --ignore-scripts
npm.cmd run compile --prefix extension
~~~

~~~powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m src.main diagnose examples/checkout --error delivery_fee
.\.venv\Scripts\python.exe -m src.main repair examples/checkout --trusted --replay examples/checkout/replay.json
.\.venv\Scripts\python.exe -m eval.dev
node extension/headless.cjs
~~~

示例中订单金额正好 100 时应免运费且显示免费。预期原测试 2 失败、2 通过，参考补丁修改 rates.py 和 receipt.py，复验 4 项通过。replay 只替换生成环节。CLI 不改项目源码。可用 --report 新文件路径将结果保存在目标项目之外，报告可能含源码，应妥善保管。

编译后可在 extension 目录使用已安装的 @vscode/vsce 运行 vsce package --no-dependencies 生成 VSIX。包内不含 Python 环境和密钥。

## 在 VS Code 中问代码

配置好下方模型后，打开 extension 文件夹按 F5。在启动的示例中，选中 shop/rates.py 里的 delivery_fee 函数，右键选择「Code Medic: 解释选中代码」。在活动栏的 Code Medic 侧栏中检查选区，选择 DeepSeek 或 Gemini，输入问题并确认发送。可以追问“订单金额正好为 100 时会发生什么？”。聊天只输出文本，不执行或写入代码。

问答使用在线接口，可能产生费用。不会自动检索项目。发送前可查看问题、选区和实际附带的历史内容。若需避免将之前的代码再次发送，请先点击「新对话」。请勿上传敏感内容。网络不可用时仍可使用资源管理器中的只读诊断与离线补丁回放。

### 跨文件问答

1. 在示例工作区的聊天侧栏输入“金额为 100 时，报价和收据会怎样？请说明调用链并引用源码”。在本地检索词栏输入 quote delivery_fee receipt。检索词留空时会使用问题本身。
2. 点击「检索仓库」。本地进程只分析已保存的 Python 快照，不运行项目，也不调用模型。展开片段检查相对路径、行区间、匹配线索和正文。可以移除不需要的测试或同名实现。
3. 若只关心报价，可在 shop/quote.py 片段下点击「只留依赖链」。该操作仅在当前片段中保留入口文件和可见的静态导入目标，会排除独立的收据逻辑。再次检索可重置。
4. 确认后，模型收到问题、选中的片段和确认框列出的其他上下文。点击回答下方的来源按钮可跳回相应行。引用只表示回答提到该来源，不能保证解释正确。若引用文件已修改，请保存并重新检索。

仓库片段只附在本轮请求。历史回答可能引用或复述代码，开始无历史的会话请使用「新对话」。检索以关键词为主，中文问题遇到英文源码时建议单独填写标识符。不会自动翻译或向服务商发送本地检索词字段。

## 从报错跳到相关代码

~~~powershell
.\.venv\Scripts\python.exe -m src.main diagnose examples/checkout --error "delivery_fee shop/rates.py:5" --budget 2000
~~~

默认的 focused 策略结合堆栈行号、Python 定义与调用位置、关键词和显式导入关系。ranking 给出候选文件，evidence 列出实际选入的行区间。排名靠前也可能因预算不足而未入选。--budget 限制源代码片段的总字符数（1 到 48000，默认 12000），不包括指令、日志和 JSON 包装，不能直接作为计费 token 上限。保留 --variant graph 用于旧版对照。

同一扩展会话连续诊断时会重新读取磁盘快照，复用未变化文件的解析结果。新增、删除或重命名 Python 文件会重建索引。只读进程闲置两分钟后退出。单次 CLI 和单独的修复进程不共享缓存。语法错误会触发词法降级，疑似含凭证的文件会被排除。动态导入、运行时分派或同名函数可能导致误判。

## 只有现象描述时

在 VS Code 命令面板选择「Code Medic: 按故障描述查找代码」。例如输入 delivery fee for free orders，展开「定位依据」查看匹配词、关联位置和实际入选的源码范围。点击范围可以选中对应代码。这个命令在本机工作，适合描述与源码共享关键词的场景。对准确的符号和堆栈仍推荐默认的只读诊断。

~~~powershell
.\.venv\Scripts\python.exe -m src.main diagnose examples/checkout --variant symptom --error "delivery fee for free orders" --budget 6000
~~~

symptom 对 Python 函数和方法建立词项倒排表，结合名称命中与函数体中的词频排序，并将少量可能相关的调用位置纳入窗口。遇到预算紧张时优先保留高分位置周围的代码。静态调用关系只是线索，可能受同名、重绑定、动态分派影响。此模式也可用于 POST /diagnose 的 variant 参数。默认 focused 保持原行为。

### 可选的在线检索词建议

对于中文描述与英文代码，或描述和源码用词不同的场景，使用「Code Medic: 在线建议英文检索词并本地查找」。输入一行描述，选择服务商，检查将要发送的内容并确认。扩展不会自动附加当前选区、路径或文件。建议词可编辑，确认后只在本地搜索。服务商会收到输入的描述，可能计费，请勿输入凭证、私有代码或敏感数据。此操作不运行项目、不生成补丁。命令行可单独获取建议，随后手动将所需词语用于上面的 diagnose 命令。

~~~powershell
.\.venv\Scripts\python.exe -m src.main suggest --provider deepseek --send-description --error "订单满额后仍收取运费"
~~~

## 模型

按 .env.example 在引擎根目录新建 .env，使用供应商官方密钥。已有环境变量优先。旧项目使用的第三方聚合平台密钥和地址不直接复用。默认模型为 [DeepSeek Flash](https://api-docs.deepseek.com/quick_start/pricing) 和 [Gemini 3.5 Flash-Lite](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite)，Gemini 使用[兼容端点](https://ai.google.dev/gemini-api/docs/openai)。默认标识分别为 `deepseek-flash` 和 `gemini-3.5-flash-lite`。通过 MEDIC_DEEPSEEK_MODEL、MEDIC_GEMINI_MODEL 覆盖。若沿用旧配置，请更新或移除旧模型覆盖值。Gemini 提供[免费层](https://ai.google.dev/gemini-api/docs/pricing#gemini-3.5-flash-lite)，实际配额和计费以所用项目为准。命令行显式选择一个供应商，不自动切换。已在合成样例中测试两家真实接口。不同账号、地区与时间的可用性可能变化。

~~~powershell
.\.venv\Scripts\python.exe -m src.main repair examples/checkout --trusted --provider deepseek
.\.venv\Scripts\python.exe -m src.main repair examples/checkout --trusted --provider gemini --attempts 2
~~~

在线命令会上传部分代码及日志并可能产生费用。默认只调用一次，第二次仅在指定两轮且候选未通过测试时触发。供应商错误不自动重试。生成代码在本机以当前权限运行，人工确认发生在写回前。临时目录没有系统级隔离能力。密钥过滤只是启发式检查。不要对不可信项目执行修复，不要发送敏感代码。离线只读诊断不调用模型，不导入目标项目。

## 两轮修复与复测

在仓库根目录运行以下离线示例。命令执行项目测试，不用密钥，不改工作区。默认只使用一个候选。--events 把进度写入标准错误流，标准输出仍为一份 JSON。

~~~powershell
.\.venv\Scripts\python.exe -m src.main repair examples/checkout --trusted --replay examples/checkout/retry.json --attempts 2 --repeat --events
.\.venv\Scripts\python.exe -m src.main repair examples/checkout --trusted --replay examples/checkout/combine.json --attempts 2 --combine --repeat
~~~

- 第一条命令回放部分修复和完整修复。每一轮都相对同一份原始源码验证。在线模式第二轮会额外发送截断的失败编辑、部分测试名称和测试日志。不要发送敏感项目。模型调用失败、重复候选、测试增减、新增跳过或环境异常会停止流程。
- 第二条命令回放两份各自只改一个文件的候选。--combine 允许在两个候选都未通过时额外验证一个本地组合。要求文件不重叠、没有新回归，且双方覆盖对方仍失败的用例。组合仍须通过原有修改边界检查和全套可见测试。此步骤不调用模型，结果在 attempts 中标为 local。前两个候选不能单独应用。
- --repeat 在新副本复测基线和通过的候选，对比用例状态及退出码。不一致时返回 UNVERIFIED。复测能发现部分不稳定行为，无法排除偶发故障。只有最终 VERIFIED 结果带有可应用的 changes。隐藏测试仅用于评测，普通修复不会运行。
- POST /repair 可选 attempts（1 或 2）、repeat、combine，默认分别为 1、false、false。实际最大在线请求次数取决于 attempts，即使额外验证组合也最多两次。

## 接口与结构

扩展直接启动本仓 .venv 的 Python CLI，不需要常驻服务。独立 HTTP 服务供集成测试或其他本地客户端使用。在 .env 设置 MEDIC_ROOT 为一个可信目录的绝对路径、MEDIC_TOKEN 为随机会话密钥。只绑定回环地址。

~~~powershell
.\.venv\Scripts\python.exe -m uvicorn server.app:app --host 127.0.0.1 --env-file .env
~~~

GET /health 无需鉴权。POST /diagnose 需要 X-Medic-Token，JSON 请求体示例为 {"error_message":"delivery_fee","variant":"focused","budget":6000}。POST /repair 还需要 provider、trusted=true、send_code=true。请求不能自选目录。旧版任意 repo_root 请求已停用。

|模块|职责|
|---|---|
|src/workspace.py|快照、路径与编辑范围、唯一匹配、重叠和语法检查|
|src/symptoms.py、src/suggest.py|函数级检索、调用位置扩展与独立的在线检索词建议|
|src/index.py|内容摘要、倒排索引、符号行号和跨文件预算分配|
|src/retrieval.py|标识符检索、显式导入绑定、图传播和多窗口片段|
|src/engine.py|诊断与修复分流、反馈上限、累计 Diff 与状态|
|src/verify.py|独立副本、子进程、JUnit XML 节点对比|
|extension/src/sources.ts、src/diagnose_worker.py|本地预览、导入链筛选、引用与内容摘要检查|
|extension/src/chat.ts、src/chat.py|内存会话、已确认选区与只读流式问答|
|src/models.py|官方端点和调用用量|
|src/main.py、server/app.py、extension/|CLI、本机 API 与编辑器|

当前限制包括最多 2,000 个快照文件、12 MB、单文件 500 KiB，仅复制 UTF-8 Python 源码和少量 pytest 配置。测试使用引擎解释器并禁用第三方插件自动发现，依赖外部数据、插件或其他 Python 环境的项目可能无法复现。只支持已有文件，拒改常见测试与配置路径。签名变化和其他业务风险须自行审查。代码预算以字符计算，整次修改最多 3 文件、12 块、120 行增删。VERIFIED 仅表示本轮检查通过。未找到测试或未复现故障时为 UNVERIFIED，策略拒绝或回归为 REJECTED，证据不足为 NEEDS_INPUT。

## 配对评测

以下命令依次验证六组人工构造的故障和参考补丁、向两个供应商发送三个合成任务、在人工审查后运行保存的补丁。第一步无需密钥。第二步会产生 API 用量。第三步会执行本地代码，请先检查 runs/trial 下的 JSON 文件中的 edits。

~~~powershell
.\.venv\Scripts\python.exe -m eval.paired audit
.\.venv\Scripts\python.exe -m eval.paired generate --folder runs/trial --allow-api
.\.venv\Scripts\python.exe -m eval.paired score --folder runs/trial --reviewed
~~~

每次实验使用新的空目录。生成阶段只接收可见测试日志和定位片段。评分阶段先检查可见测试，再追加独立断言。HIDDEN_FAILED 表示补丁通过了已有测试，却没有满足附加条件。普通 repair 命令不使用这组评测专用断言。

### 单例和离线定位评测

使用 generate --case checkout 可以把在线实验限制到一个案例，追加 --provider deepseek 或 --provider gemini 只调用一家。生成默认使用 focused，可用 --variant graph 对照，每种策略使用独立目录。score 按记录中的策略重新建立上下文，旧记录默认使用 graph。

运行 python -m eval.scale 可在已安装的固定版本 FastAPI、HTTPX 和 pytest 源码上离线测量定位质量。输出为逐行 JSON。graph 是旧流程，rerank 只替换文件排序并保留旧窗口，focused 同时启用新窗口。rerank 额外计算并丢弃了一次新窗口，耗时不适合横向比较。

file_top3 表示全部目标文件排进前三，complete 要求所有标注行都入选，surround 还要求每行上下各两行也在同一片段内。任务包含明确符号和部分行号，只衡量已知位置的导航能力。请分开报告定位指标与补丁验证结果。

### 复现描述检索评测

激活虚拟环境后执行。下面的命令在本机读取已安装依赖，不调用模型。请使用空的结果目录。Windows Terminal 中使用 PowerShell 运行。

~~~powershell
New-Item -ItemType Directory runs/search
python -m eval.scale --descriptions --variants focused function expanded symptom | Set-Content -Encoding ascii runs/search/description.jsonl
python -m eval.scale --paraphrases --variants focused symptom | Set-Content -Encoding ascii runs/search/paraphrase.jsonl
python -m eval.summary runs/search/description.jsonl runs/search/paraphrase.jsonl
~~~

在原有三个包上增加 Starlette。选项 --descriptions 使用接近源码用词的描述，--paraphrases 对相同的目标位置换用较间接的说法。function 使用函数级排序及导入邻居，expanded 叠加同文件直接调用，symptom 再根据预算控制锚点数量。前两种为评测专用。不同预算共享任务，汇总时按组比较。每条记录都含源码摘要和查询。汇总器拒绝重复、越界和组间不一致的样本。

以下第一行将 16 条固定的改写描述一次发给指定供应商，可能产生费用。第二行仅使用已保存的检索词离线评估，不运行生成代码。已有词表可跳过第一行。批量结果不能代表编辑器逐条提问的效果。

~~~powershell
python -m eval.expand runs/search/terms.json --provider gemini --allow-api
python -m eval.expand runs/search/terms.json | Set-Content -Encoding ascii runs/search/replay.jsonl
python -m eval.summary runs/search/paraphrase.jsonl runs/search/replay.jsonl
~~~

### 执行反馈对照

在激活虚拟环境后运行 python -m eval.feedback audit，可离线检查两个手写的首轮补丁各修好一项且保留一项失败。以下命令对 checkout 和 inventory 进行受控的第二轮对照。blind 只收到原始故障和代码，feedback 还收到前一次编辑和执行反馈。两组均不提供隐藏测试。首轮部分编辑为人工设定，不代表模型首轮表现。

~~~powershell
python -m eval.feedback generate --folder runs/study --allow-api
~~~

上面的生成步骤需要新目录，默认向每家供应商各请求四次，可能计费。可加 --provider deepseek 或 --provider gemini 限定单个供应商，评分时沿用同一选项。先审查每份记录的 answer.edits。确认接受本机执行后再运行以下离线命令，score 分别验证两组，combine 使用 feedback 组的原始输出和固定首轮补丁检查组合策略。两者都会对通过可见测试的候选追加隐藏检查。评分代码会以当前用户权限运行补丁，务必只使用可信的记录。

~~~powershell
python -m eval.feedback score --folder runs/study --reviewed
python -m eval.feedback combine --folder runs/study --reviewed
~~~

### 跨文件问答对照

激活虚拟环境后运行 python -m eval.qa，离线查看两个固定合成项目的请求摘要、编号和相对文件名。添加 --allow-api 会分别发送入口文件和跨文件上下文，默认每家四次请求。添加 --linked 改为只运行附带导入关系的组，每家两次。可加 --provider deepseek 或 --provider gemini 限制供应商。联网命令可能计费，只发送 eval/qa.py 内置的合成示例。

评分字段 all_required_cited 检查每个必要文件是否都有独立的方括号编号，all_required_linkable 还识别单独的 S1 和并列编号。两者均不判断结论真伪。需另行核对发票金额是否为 112、路由结果是否为 cedar。仅给出入口时，缺失被调函数实现，说明信息不足是合理行为。

## 行内补全

在可信工作区的 Python 文件行末输入代码。本地建议从同一文件的前后各 120 行中挑选已有的续写，按前文、缩进和距离排序。自动提示要求前一行匹配，或相同续写至少出现两次且占候选的三分之二以上。手动运行 VS Code 的触发行内建议命令可查看较弱的匹配。设置 codeMedic.inlineLocal 可关闭本地建议。

需要新代码时运行「Code Medic: 请求一次在线行内补全」。选择模型并确认片段后才会请求一次。建议以灰字显示，检查后按 Tab 接受或 Esc 取消。补全不会自动执行测试，适合小范围输入。涉及多个文件或需要回归检查时请使用「生成修改」。

编译扩展后运行 node eval/inline.cjs 或 node eval/inline.cjs --tests，对 src 和 tests/unit 下的 Python 文件分别做行尾遮盖测试。保留 4、8、12 个非缩进前缀字符，隐藏同一行余下内容，允许读取周边完整行。每档单独统计可评估行数 targets、未筛选提示数 suggested、仅距离和上下文排序的完整命中数 nearestExact 与 contextExact，以及筛选后提示数 automatic 和完整命中数 automaticExact。各档可能重复采样同一行。完整命中率反映原行复现能力，无法衡量用户采纳率。

## 追踪跨文件调用

只知道入口函数时，可以先检索其名称，展开片段，再点「追踪调用」。例如在 examples/checkout 中检索 quote，可以一起查看订单总价和 delivery_fee 的运费规则。追踪在本机静态读取 Python 代码，不导入目标模块，不执行项目。确认发送前可以移除无关片段。

在项目根目录运行 python -m eval.calltrace，可对同一份源码快照和相同预算比较普通检索与追踪。脚本使用 8 条人工选定的调用路径，检查一个片段是否完整覆盖各目标函数，以及是否找齐整条路径。追踪使用已选入口，普通检索使用限定名。该实验仅衡量入口明确时的上下文覆盖，不代表实际执行顺序或回答准确率。

## 按函数名查实现

在侧栏检索 Python 函数名或限定名，如 RepositoryIndex.retrieve。命中唯一函数时优先展示定义，摘要会区分「定义完整」和「定义截断」。同名函数可通过模块名重新检索。「只留定义片段」会移除其他片段，需要查看调用方和依赖时请保留原结果。发送前请检查实际代码。

运行 python -m eval.symbols 可在当前源码树上离线比较原检索与定义优先策略。脚本用 src 和 server 下的顶层函数与直接类方法生成问题，检索范围还包括 eval、tests/unit 和 examples。每个预算分别报告目标文件首位、定义行命中、单个片段覆盖完整定义、字符总量与排除数。各组使用相同文件快照，不运行目标函数。这项测试衡量已知名称下的源码覆盖，无法预测自然语言问答或补丁质量。

## 接续修改

在侧栏选择「改代码」，输入需求并按 Enter。第一步只在本地选择上下文，可移除无关片段，再点击「生成修改」。主动移除全部片段后，需手动检索或接续。

应用修改并保存后，可以输入「再把加急价格改成 18」这样的后续需求，点「接续上次」重新读取上次改动附近的代码。检查片段后可只读提问或生成下一份补丁。接续只覆盖最近一次成功应用的功能修改，切换服务商或新建对话会清空记录。文件已变动时请重新检索。需要查看其他模块、依赖或测试时请用「检索仓库」。

运行 `python -m eval.follow` 可离线比较两种检索方式在同一示例上的文件命中和片段字符数。该比较不调用模型，也不衡量最终补丁质量。

## 功能编辑与验收

对原本能通过 pytest 的项目，可从侧栏选择「改代码」，检索后点击「生成修改」。模型只接收本次需求和确认过的仓库片段，验收样例留在本机。生成阶段不运行目标项目。先审查全部 Diff，再决定是否在临时副本执行测试，最后单独确认应用。副本沿用本机权限，只在信任项目和补丁时执行。

原测试至少要有一条通过，修改后测试节点与结果必须保持一致。未提供样例时，REGRESSION_PASSED 只表示通过回归检查。有样例时，原版须至少失败一条，候选须全部通过才会得到 VERIFIED。样例无法区分新旧行为或执行环境异常时，请检查验证详情。通过只覆盖实际测试的行为。

离线执行 `python -m eval.feature audit` 可对照完整补丁与漏改配送标签的补丁，分别运行有无验收样例的四种组合。复现在线生成需配置两个供应商的密钥，以下第一步会发送示例并可能计费。请逐一检查输出 JSON 的 edits，确认可以在本机执行后再运行第二步。

```powershell
python -m eval.feature generate --folder runs/feature67 --allow-api
python -m eval.feature score --folder runs/feature67 --reviewed
```
