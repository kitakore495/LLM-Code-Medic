# LLM Code Medic · V6 开发版

面向可信 Python 项目的故障定位和补丁审查工具。输入报错时可以离线定位文件。要求修复时，先在副本运行 pytest，再生成受限编辑，用新副本验证同一批测试。最终由用户在 VS Code 中决定是否写入缓冲区。

[阶段 01 · 复试讲义与数据](docs/01-verification.md) · [VS Code 使用方法](extension/README.md) · [开发实验](eval/dev.py)

## Windows 快速开始

本机开发目录是 D:\python project\LLM Code Medic V6，安装完成后可直接从第二组命令开始。全新安装需 Python 3.12、Node 22 和 npm。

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

## 模型

按 .env.example 在引擎根目录新建 .env，使用供应商官方密钥。已有环境变量优先。旧项目使用的第三方聚合平台密钥和地址不直接复用。默认模型为 [DeepSeek Flash](https://api-docs.deepseek.com/quick_start/pricing) 和 [Gemini Hydrogen](https://ai.google.dev/gemini-api/docs/models/gemini-4-hydrogen)，Gemini 使用[兼容端点](https://ai.google.dev/gemini-api/docs/openai)。默认标识分别为 `deepseek-flash` 和 `gemini-4-hydrogen`。通过 MEDIC_DEEPSEEK_MODEL、MEDIC_GEMINI_MODEL 覆盖。若沿用旧配置，请更新或移除旧模型覆盖值。Gemini 提供[免费层](https://ai.google.dev/gemini-api/docs/pricing#gemini-4-hydrogen)，实际配额和计费以所用项目为准。命令行显式选择一个供应商，不自动切换。两者均为模拟协议测试，尚未验证真实账户、地区或额度。

~~~powershell
.\.venv\Scripts\python.exe -m src.main repair examples/checkout --trusted --provider deepseek
.\.venv\Scripts\python.exe -m src.main repair examples/checkout --trusted --provider gemini --attempts 2
~~~

在线命令会上传部分代码及日志并可能产生费用。默认只调用一次，第二次仅在指定两轮且候选未通过测试时触发。供应商错误不自动重试。生成代码在本机以当前权限运行，人工确认发生在写回前。临时目录没有系统级隔离能力。密钥过滤只是启发式检查。不要对不可信项目执行修复，不要发送敏感代码。离线只读诊断不调用模型，不导入目标项目。

## 接口与结构

扩展直接启动本仓 .venv 的 Python CLI，不需要常驻服务。独立 HTTP 服务供集成测试或其他本地客户端使用。在 .env 设置 MEDIC_ROOT 为一个可信目录的绝对路径、MEDIC_TOKEN 为随机会话密钥。只绑定回环地址。

~~~powershell
.\.venv\Scripts\python.exe -m uvicorn server.app:app --host 127.0.0.1 --env-file .env
~~~

GET /health 无需鉴权。POST /diagnose 需要 X-Medic-Token，JSON 请求体示例为 {"error_message":"delivery_fee","variant":"graph"}。POST /repair 还需要 provider、trusted=true、send_code=true。请求不能自选目录。旧版任意 repo_root 请求已停用。

|模块|职责|
|---|---|
|src/workspace.py|快照、路径与编辑范围、唯一匹配、重叠和语法检查|
|src/retrieval.py|标识符检索、显式导入绑定、图传播和多窗口片段|
|src/engine.py|诊断与修复分流、反馈上限、累计 Diff 与状态|
|src/verify.py|独立副本、子进程、JUnit XML 节点对比|
|src/models.py|官方端点和调用用量|
|src/main.py、server/app.py、extension/|CLI、本机 API 与编辑器|

当前限制包括最多 2,000 个快照文件、12 MB、单文件 500 KiB，仅复制 UTF-8 Python 源码和少量 pytest 配置。测试使用引擎解释器并禁用第三方插件自动发现，依赖外部数据、插件或其他 Python 环境的项目可能无法复现。只支持已有文件，拒改常见测试与配置路径。签名变化和其他业务风险须自行审查。代码预算以字符计算，整次修改最多 3 文件、12 块、120 行增删。VERIFIED 仅表示本轮检查通过。未找到测试或未复现故障时为 UNVERIFIED，策略拒绝或回归为 REJECTED，证据不足为 NEEDS_INPUT。

历史版本位于提交 9938b76。demo、旧 PDF、tests/benchmark_project_v* 是历史材料，含答案提示，不作为盲测成绩。V6 替换了旧 LangGraph 主链、逐文件补测、自动回退和部分语义规则，保留原许可与历史。后续工作见阶段记录。
