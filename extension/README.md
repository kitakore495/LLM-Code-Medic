# Code Medic · 本地开发扩展

需使用完整 V6 源码目录，安装步骤见[项目说明](../README.md)。当前为开发模式，未发布独立 VSIX。

1. 在 VS Code 打开 V6 下的 extension 文件夹，按 F5。启动配置会在开发宿主打开 examples/checkout。
2. 在示例打开 shop/quote.py，命令面板运行 Code Medic: 只读诊断，输入 delivery_fee。展开资源管理器里的 Code Medic，点击「定位依据」下的文件跳转到对应行。悬停可查看相对路径、匹配原因和入选片段。再次诊断同一项目时，可在「代码索引」检查重建数。
3. 运行 Code Medic: 验证并预览修复，选 replay，只在自带示例确认执行。查看基线与候选的节点计数及两个 Diff，选择应用全部或放弃。
4. 应用后暂不保存，使用 Code Medic: 撤销最近补丁。撤销只保留当前会话最近一次操作，文件已变更或关闭时停止，避免覆盖用户编辑。
5. 若改用 deepseek 或 gemini，需在引擎目录设置官方密钥。供应商收到报错与代码片段，返回的补丁在本机执行测试。仅用于可信且允许发送源码的项目。

可在设置中搜索 codeMedic.contextChars 调整源码字符预算。命令对工作区根运行，选中文件作为焦点。未保存修改需要先处理。VS Code 自身开启自动保存时仍可能写入磁盘。扩展不自动提交 Git。每次调整源码后从仓库根执行 npm.cmd run compile --prefix extension。

headless.cjs 使用模拟编辑器和实际 Python 子进程覆盖命令流程。smoke.cjs 供 VS Code Extension Tests 使用，测试工作区必须为独立的 medic-smoke-checkout 示例副本。
