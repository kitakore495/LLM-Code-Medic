# LLM Code Medic · v10.8

在 VS Code 里从一条失败的 Python 测试出发，定位相关代码、验证跨文件补丁，再决定是否写入编辑器。可选用 DeepSeek 或 Gemini。只读定位和离线示例不需要密钥。

[安装与操作](extension/README.md) · [实验结果](docs/AUDIT.md) · [开发与 CLI](REFERENCE.md) · [技术路线](docs/ROADMAP.md)

## Windows 快速开始

准备 Python 3.12 或更高版本（推荐 3.13）、VS Code 和可在终端运行的 code.cmd。请使用可信的源码和安装包。完整发行包解压到准备长期保留的目录，在该目录的 PowerShell 中运行以下命令。

~~~powershell
.\setup.ps1
~~~

脚本在当前目录创建或使用 .venv，安装锁定的依赖，执行离线示例，安装同目录下的 llm-code-medic-10.8.0.vsix，再绑定当前用户的 Python 引擎。下载依赖需要网络。自检不成功时不会切换引擎。安装后重新加载 VS Code 窗口。使用 .\setup.ps1 -CheckOnly 可复查现有环境，不安装、不绑定。

**从 GitHub 源码安装**时，仓库不包含 VSIX。可以只用下方 CLI，或使用 Node.js 22 和 npm 在项目根目录构建扩展后安装。

~~~powershell
npm.cmd ci --prefix extension --ignore-scripts
npm.cmd run compile --prefix extension
Push-Location extension
npm.cmd exec --yes --package=@vscode/vsce -- vsce package --no-dependencies --out ../llm-code-medic-10.8.0.vsix
Pop-Location
.\setup.ps1
~~~

## 用一个边界错误走完整条流程

结算示例在订单金额恰好为 100 时仍收运费，收据也没有显示免运费。

1. 在命令面板运行「Code Medic: 在新窗口打开离线示例」。只复制示例文件到新的临时目录。确认信任后，在新窗口打开 Code Medic。
2. 点击「只读诊断」，输入 delivery_fee。展开下方「修复记录」查看相关文件，点击「用本次诊断修复」，确认输入。
3. 选择 Agent · replay-feedback。示例用两份预写回答替代模型，真实运行 pytest。两项失败会依次减少到一项、零项。检查 rates.py 和 receipt.py 的差异。
4. 可选「稍后审查」，再点「继续审查」。不会重新调用模型。原始源码或测试已改变时，需要重新验证。
5. 点击「应用全部」写入编辑器，核对后自行保存。也可以撤销最近一次修改。待审和撤销记录只在当前窗口会话有效。删除临时示例目录不影响引擎。

## 在自己的项目中使用

打开可信的本地 Python 项目，先保存修改。按 .env.example 在**引擎目录**配置供应商密钥，重新自检。自检只检查本机配置，未验证账户余额或服务可用性。

- **定位**。选择报错或输入符号名。只有自然语言时使用「本地定位」。已知函数名和文件行号时建议明确提供。
- **修复**。选择普通供应商可优先尝试一次。允许两轮时设置 codeMedic.maxAttempts 为 2。选择 Agent 后，系统根据用例变化和失败位置决定保留范围、重新检索或停止。每轮检查待发送范围与费用估算。codeMedic.tokenBudget 为软预算。
- **审查**。查看失败用例变化、各轮结果和所有文件的 Diff。验证仅覆盖实际运行的测试。输出面板会区分编辑越界、引用错误版本、没有有效修改和测试仍失败。

**信任边界**。模型请求可能包含代码、日志和编辑反馈。不要发送敏感数据。pytest 与生成的代码会在临时副本中以当前用户权限执行，临时目录不能隔离系统权限。只对可信代码使用。安装版绑定信息保存在用户主目录的 .llm-code-medic/engine.json。移动引擎后需要重新绑定。

## 仅用命令行

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m src.doctor --self-test
.\.venv\Scripts\python.exe -m src.main diagnose examples/checkout --error delivery_fee
.\.venv\Scripts\python.exe -m src.main repair examples/checkout --trusted --agent --replay examples/checkout/retry.json
~~~

修复命令输出 JSON，不写回项目。在线 CLI 直接请求供应商时没有扩展的逐轮弹窗，建议先用 --preview 核对预估。自检会执行随包提供的示例测试，预期两轮、两个文件、四项测试通过，原始示例保持不变。

命令行实验选项 [--normalize-undo](docs/REVERT.md) 适用于两轮 Agent。第二轮明确撤销首轮唯一编辑时，引擎可以检查剩余修改是否与完整回答产生相同文件，再决定是否运行测试。默认关闭。

[v10.8 行为回归复核](docs/PRESERVATION.md)比较可见测试和追加样例的结果。运行 `python -m eval.preservation` 可离线重算检出和误拒。

[v10.7 独立项目修复对照](docs/LIVE.md)比较两种检索方式生成补丁后的测试结果。执行 `python -m eval.fusion_live` 可在本地重算汇总，无需模型密钥。

[v10.6 多路检索融合](docs/FUSION.md)可在 Agent 首轮用 `--fusion` 合并任务、失败信息和联合检索的函数候选。默认关闭。

[v10.5 定位线索对照](docs/CLUES.md)分别检验任务描述、失败信息和测试调用关系。运行 `python -m eval.clue_trial` 可直接重算统计。

[v10.4 检索范围复核](docs/SCOPE.md)检查六个真实缺陷的参考修复能否在模型收到的片段内完成，提供无需模型密钥的离线对照。

[v10.3 断言距离实验](docs/PROGRESS.md)提供可选的 Agent 重试规则和离线正反例。默认关闭。

[v10.2 新项目对照](docs/TRANSFER.md)记录了四种修复策略在六个历史缺陷上的表现。运行 `python -m eval.transfer_summary` 即可离线重算统计。

## 两个设计问题

|问题|实现|已知边界|
|---|---|---|
|有限上下文里怎样找到需要一起修改的代码？|[静态绑定](docs/BINDING_INDEX.md)、[调用扩展](docs/GRAPH_CONTEXT.md)与[入口推断](docs/ENTRY_SELECTION.md)|动态调用和错误入口可能导致遗漏。命中函数不保证取到所需原文。|
|第一次修复失败后应该看哪里？|[用例对照](docs/REPAIR_AGENT.md)、[行号映射](docs/DECISION_TRIAL.md)与[真实第二轮对照](docs/SECOND_ROUND.md)|受控样例里重新定位有收益，也出现过早停止。两个历史发行包上两种第二轮策略结果相同。|

[分阶段复核](docs/AUDIT.md)区分源码范围、编辑合法性、可见测试和留出验收。完整项目修复与预设首轮的实验分开报告。更多用法见[扩展指南](extension/README.md)。
