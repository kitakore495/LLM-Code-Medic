"use strict";
var __createBinding = (this && this.__createBinding) || (Object.create ? (function(o, m, k, k2) {
    if (k2 === undefined) k2 = k;
    var desc = Object.getOwnPropertyDescriptor(m, k);
    if (!desc || ("get" in desc ? !m.__esModule : desc.writable || desc.configurable)) {
      desc = { enumerable: true, get: function() { return m[k]; } };
    }
    Object.defineProperty(o, k2, desc);
}) : (function(o, m, k, k2) {
    if (k2 === undefined) k2 = k;
    o[k2] = m[k];
}));
var __setModuleDefault = (this && this.__setModuleDefault) || (Object.create ? (function(o, v) {
    Object.defineProperty(o, "default", { enumerable: true, value: v });
}) : function(o, v) {
    o["default"] = v;
});
var __importStar = (this && this.__importStar) || (function () {
    var ownKeys = function(o) {
        ownKeys = Object.getOwnPropertyNames || function (o) {
            var ar = [];
            for (var k in o) if (Object.prototype.hasOwnProperty.call(o, k)) ar[ar.length] = k;
            return ar;
        };
        return ownKeys(o);
    };
    return function (mod) {
        if (mod && mod.__esModule) return mod;
        var result = {};
        if (mod != null) for (var k = ownKeys(mod), i = 0; i < k.length; i++) if (k[i] !== "default") __createBinding(result, mod, k[i]);
        __setModuleDefault(result, mod);
        return result;
    };
})();
Object.defineProperty(exports, "__esModule", { value: true });
exports.register = register;
const vscode = __importStar(require("vscode"));
const node_crypto_1 = require("node:crypto");
const promises_1 = require("node:fs/promises");
const path = __importStar(require("node:path"));
const evidence_1 = require("../evidence");
const medicClient_1 = require("../medicClient");
const hash = (text) => (0, node_crypto_1.createHash)("sha256").update(text, "utf8").digest("hex");
const full = (doc) => new vscode.Range(doc.positionAt(0), doc.positionAt(doc.getText().length));
const summary = (test) => {
    const states = Object.values(test?.cases ?? {});
    return ["passed", "failure", "skipped"].map(k => k + " " + states.filter(x => x === k).length).join(" / ");
};
function register(ctx, dialogs = vscode.window, id = "llm-code-medic") {
    const output = vscode.window.createOutputChannel("Code Medic");
    const previews = new Map();
    let undo = [];
    let busy = false;
    const worker = new medicClient_1.DiagnosticWorker(ctx);
    const view = new evidence_1.EvidenceView();
    ctx.subscriptions.push(worker, view);
    if (id === "llm-code-medic") {
        ctx.subscriptions.push(vscode.window.registerTreeDataProvider("medic.evidence", view));
    }
    ctx.subscriptions.push(vscode.workspace.onDidCloseTextDocument(doc => {
        if (doc.uri.scheme === id) {
            previews.delete(doc.uri.toString());
        }
    }));
    ctx.subscriptions.push(output, vscode.workspace.registerTextDocumentContentProvider(id, {
        provideTextDocumentContent(uri) { return previews.get(uri.toString()); }
    }));
    async function apply(items, reverse = false) {
        const edit = new vscode.WorkspaceEdit();
        for (const { doc, change, old, version, savedVersion } of items) {
            if (doc.isClosed || doc.version !== (reverse ? savedVersion : version) ||
                hash(doc.getText()) !== (reverse ? change.after : change.before)) {
                throw new Error("文件已改变或关闭，为保护新编辑已停止");
            }
            edit.replace(doc.uri, full(doc), reverse ? old : change.text);
        }
        if (!await vscode.workspace.applyEdit(edit)) {
            throw new Error("编辑未完成，请核对编辑器状态");
        }
        undo = reverse ? [] : items;
        for (const item of items) {
            item.savedVersion = item.doc.version;
            if (hash(item.doc.getText()) !== (reverse ? item.change.before : item.change.after)) {
                throw new Error("编辑内容与预期不符，请使用编辑器撤销并检查差异");
            }
        }
        view.mark(reverse ? "已撤销补丁" : "已应用至编辑器");
        dialogs.showInformationMessage(reverse ? "已撤销本次补丁" : "补丁已写入编辑器，尚未自动保存");
    }
    async function execute(action, uri) {
        if (!vscode.workspace.isTrusted) {
            throw new Error("需要受信的工作区");
        }
        if (action === "undo") {
            if (!undo.length) {
                throw new Error("本次会话没有可撤销的补丁");
            }
            return apply(undo, true);
        }
        const target = uri?.fsPath ? uri : vscode.window.activeTextEditor?.document.uri;
        const folder = (target && vscode.workspace.getWorkspaceFolder(target)) ?? vscode.workspace.workspaceFolders?.[0];
        if (!folder || folder.uri.scheme !== "file") {
            throw new Error("请先打开本地 Python 项目");
        }
        const root = folder.uri.fsPath;
        const focus = target && target.fsPath.endsWith(".py") && vscode.workspace.getWorkspaceFolder(target) === folder ?
            path.relative(root, target.fsPath).split(path.sep).join("/") : "";
        const repair = action === "fix";
        const describe = action === "symptom" || action === "suggest";
        const budget = vscode.workspace.getConfiguration("codeMedic", folder.uri).get("contextChars", 12000);
        const args = ["repair", root, "--events", "--focus", focus, "--budget", String(budget)];
        if (vscode.workspace.textDocuments.some(d => d.isDirty && vscode.workspace.getWorkspaceFolder(d.uri) === folder)) {
            throw new Error("存在未保存的内容，请先保存再运行");
        }
        const editor = vscode.window.activeTextEditor;
        const selection = editor && editor.document.uri.toString() === target?.toString() &&
            !editor.selection.isEmpty ? editor.document.getText(editor.selection).slice(0, 6000) : "";
        let error = !repair && !describe && selection ? selection : await dialogs.showInputBox({
            prompt: describe ? "描述故障，尽量使用源码语言，例如 delivery fee for free orders" : "输入报错或符号名。修复模式会运行 pytest", value: describe ? "" : focus
        });
        if (error === undefined) {
            return;
        }
        if (action === "suggest") {
            if (!error.trim() || error.length > 500) {
                throw new Error("请输入 1 到 500 个字符");
            }
            const provider = await dialogs.showQuickPick(["deepseek", "gemini"], { title: "选择检索词建议服务" });
            if (!provider) {
                return;
            }
            const description = error;
            const consent = await dialogs.showWarningMessage("仅向 " + provider + " 发送下方描述以生成英文检索词。请检查敏感内容，可能产生费用。", { modal: true, detail: description }, "发送描述");
            if (consent !== "发送描述") {
                return;
            }
            const suggested = await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: "获取检索词" }, () => (0, medicClient_1.run)(ctx, ["suggest", "--provider", provider, "--send-description"], description));
            if (!suggested.terms?.length) {
                throw new Error(suggested.reason ?? "未获得检索词");
            }
            error = await dialogs.showInputBox({ prompt: "确认或修改检索词，接下来仅在本地搜索", value: suggested.terms.join(" ") });
            if (!error?.trim()) {
                return;
            }
        }
        if (repair) {
            const provider = await dialogs.showQuickPick(["replay", "replay-feedback", "replay-combine", "deepseek", "gemini"], { title: "选择补丁来源，replay 仅用于 checkout 示例" });
            if (!provider) {
                return;
            }
            const offline = provider.startsWith("replay");
            const config = vscode.workspace.getConfiguration("codeMedic", folder.uri);
            const rounds = provider === "replay-combine" || provider === "replay-feedback" ? 2 : offline ? 1 : config.get("maxAttempts", 1) === 2 ? 2 : 1;
            const combine = provider === "replay-combine" || (!offline && rounds === 2 && config.get("combineEdits", false));
            if (combine) {
                args.push("--combine");
            }
            const repeat = provider === "replay-combine" || provider === "replay-feedback" || config.get("repeatChecks", false);
            args.push("--attempts", String(rounds));
            if (repeat) {
                args.push("--repeat");
            }
            const msg = offline ? "离线回放将执行示例补丁和项目测试。" :
                "将向 " + provider + " 发送代码片段和错误日志，并在本机执行模型生成的代码。可能产生费用。";
            if (await dialogs.showWarningMessage(root + "\n" + msg + " 最多 " + rounds + " 轮。" + (rounds === 2 && !offline ? "第二轮将发送失败编辑及测试反馈。" : "") + (combine ? "可能额外测试一次本地组合。" : "") + (repeat ? "会复测基线和通过的补丁。" : "") + " 临时副本不隔离系统权限。", { modal: true }, "继续") !== "继续") {
                return;
            }
            args.push("--trusted");
            if (offline) {
                args.push("--replay", path.join(path.dirname(ctx.extensionPath), "examples/checkout", combine ? "combine.json" : rounds === 2 ? "retry.json" : "replay.json"));
            }
            else {
                args.push("--provider", provider);
            }
        }
        const query = error;
        view.state(repair ? "正在验证补丁" : "正在建立索引");
        const result = await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: "Code Medic 正在分析项目" }, progress => repair ? (0, medicClient_1.run)(ctx, args, query, (stage, round) => {
            const names = { combine: "本地组合互补修改", baseline: "复现测试", baseline_repeat: "复测基线", locate: "定位代码", replay: "读取示例候选", generate: "请求模型", verify: "验证补丁", verify_repeat: "复测候选", feedback: "整理失败反馈" };
            if (!Object.hasOwn(names, stage)) {
                return;
            }
            const message = (round ? "第 " + round + " 轮 · " : "") + names[stage];
            view.state(message);
            progress?.report({ message });
        }) : worker.query(root, focus, query, budget, describe ? "symptom" : "focused"));
        view.show(root, result);
        if (id === "llm-code-medic") {
            await vscode.commands.executeCommand("medic.evidence.focus").then(undefined, () => undefined);
        }
        output.clear();
        output.appendLine(result.status + " " + (result.reason ?? ""));
        for (const row of result.ranking ?? []) {
            const block = result.evidence?.find(b => b.path === row.path);
            output.appendLine(row.score + "  " + path.join(root, row.path) + ":" + (row.line ?? block?.start ?? 1) + "  " + (row.definition ? "定义命中 " : "") + row.reason);
        }
        if (result.baseline) {
            output.appendLine("基线  " + summary(result.baseline));
        }
        if (result.code_chars !== undefined) {
            output.appendLine("上下文代码量  " + result.code_chars + " 字符");
        }
        for (const a of result.attempts ?? []) {
            const model = a.served || a.model || "离线回放";
            const usage = a.usage?.total_tokens;
            output.appendLine([model, usage == null ? "" : usage + " tokens",
                a.elapsed_ms == null ? "" : a.elapsed_ms + " ms"].filter(Boolean).join(" · "));
            if (a.check) {
                output.appendLine("候选  " + summary(a.check));
                const before = result.baseline?.cases ?? {};
                const after = a.check.cases;
                for (const key of new Set([...Object.keys(before), ...Object.keys(after)])) {
                    if (before[key] !== after[key]) {
                        output.appendLine("  " + key + "  " + (before[key] ?? "缺失") + " → " + (after[key] ?? "缺失"));
                    }
                }
            }
        }
        if (result.index?.files !== undefined) {
            output.appendLine("索引 " + result.index.files + " · 重建 " + result.index.reparsed);
        }
        if (result.reason || id !== "llm-code-medic") {
            output.show(true);
        }
        if (result.status !== "VERIFIED" || !result.changes?.length) {
            return;
        }
        const items = [];
        for (const change of result.changes) {
            const file = path.resolve(root, change.path);
            const rel = path.relative(await (0, promises_1.realpath)(root), await (0, promises_1.realpath)(file));
            if (rel.startsWith("..") || path.isAbsolute(rel)) {
                throw new Error("路径超出工作区");
            }
            const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(file));
            if (doc.isDirty || hash(doc.getText()) !== change.before || hash(await (0, promises_1.readFile)(file, "utf8")) !== change.before ||
                hash(change.text) !== change.after) {
                throw new Error("基线冲突或编码不兼容，已停止");
            }
            items.push({ doc, old: doc.getText(), version: doc.version, change });
            const preview = vscode.Uri.from({ scheme: id, path: "/" + (0, node_crypto_1.randomUUID)() + "/" + change.path });
            previews.set(preview.toString(), change.text);
            for (const warning of change.warnings) {
                output.appendLine(change.path + "  " + warning);
            }
            await vscode.commands.executeCommand("vscode.diff", doc.uri, preview, "Code Medic · " + change.path, { preview: false });
        }
        const confirm = await dialogs.showInformationMessage("请检查所有 Diff，确认后写入 " + items.length + " 个文件", "应用全部", "放弃");
        if (confirm === "应用全部") {
            const current = await (0, medicClient_1.run)(ctx, ["snapshot", root], "");
            if (!result.baseline?.snapshot || result.baseline.snapshot !== current.snapshot) {
                throw new Error("工作区代码或测试已改变，请重新验证");
            }
            if (vscode.workspace.textDocuments.some(d => d.isDirty && vscode.workspace.getWorkspaceFolder(d.uri) === folder)) {
                throw new Error("文件已改变，请保存后重新验证");
            }
            for (const item of items) {
                if (hash(await (0, promises_1.readFile)(item.doc.uri.fsPath, "utf8")) !== item.change.before) {
                    throw new Error("磁盘内容已改变，停止应用");
                }
            }
            await apply(items);
        }
        else {
            view.mark("已放弃，未写入");
        }
    }
    for (const action of ["fix", "diagnose", "symptom", "suggest", "undo"]) {
        ctx.subscriptions.push(vscode.commands.registerCommand(id + "." + action, async (uri) => {
            if (busy) {
                return;
            }
            busy = true;
            try {
                await execute(action, uri);
            }
            catch (e) {
                view.mark("操作已停止");
                dialogs.showErrorMessage(String(e));
            }
            finally {
                busy = false;
            }
        }));
    }
    return view;
}
//# sourceMappingURL=fix.js.map