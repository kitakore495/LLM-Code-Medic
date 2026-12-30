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
const reviewReport_1 = require("../reviewReport");
const path = __importStar(require("node:path"));
const evidence_1 = require("../evidence");
const sources_1 = require("../sources");
const setup_1 = require("../setup");
const medicClient_1 = require("../medicClient");
const hash = (text) => (0, node_crypto_1.createHash)("sha256").update(text, "utf8").digest("hex");
const full = (doc) => new vscode.Range(doc.positionAt(0), doc.positionAt(doc.getText().length));
const summary = (test) => {
    const states = Object.values(test?.cases ?? {});
    return ["passed", "failure", "skipped"].map(k => k + " " + states.filter(x => x === k).length).join(" / ");
};
function register(ctx, dialogs = vscode.window, id = "llm-code-medic") {
    const output = vscode.window.createOutputChannel("Code Medic");
    const reports = new reviewReport_1.ReviewReports();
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
        dialogs.showInformationMessage(reverse ? "已撤销本次补丁" : "补丁已写入编辑器。核对并保存后，在 Git 暂存要提交的文件，再点侧栏「提交前审查」");
    }
    async function challenge(root, request, scope, examples = [], detail = "", known, flow) {
        const invoke = (req) => (0, medicClient_1.run)(ctx, ["challenge", root, "--trusted"], JSON.stringify(req));
        const preview = known ?? await invoke({ ...request, preview: true });
        const { planId, batchSize, total } = preview;
        if (!planId || !batchSize || !total) {
            return preview.reason ?? "没有可检查的条件";
        }
        const full = "检查全部 " + total + " 处";
        const quick = "只查前 " + batchSize + " 处";
        const choices = total > batchSize ? [full, quick] : ["运行检查"];
        const consent = await dialogs.showWarningMessage("检查测试盲区 · " + scope, {
            modal: true, detail: detail + "共 " + total + " 处支持的条件，按顺序每批最多 " + batchSize + " 处，每批先复测原测试，再逐处改动。全部检查最多运行 " +
                (total + Math.ceil(total / batchSize)) + " 次 pytest，每次限 15 秒。取消后本批结束即停止。\n仅限可信代码。在临时副本以本机权限运行。不改原文件、不调用模型、不包含临时验收样例。"
        }, ...choices);
        if (!consent || !choices.includes(consent)) {
            return "已取消检查";
        }
        const stage = known?.stage;
        if (stage && flow) {
            reports.clear(root);
            flow.token = stage.token;
            flow.base = stage.base;
        }
        const record = stage && reports.begin(root, stage, "blind");
        const target = consent === quick ? batchSize : total;
        const groups = [];
        const dirty = () => vscode.workspace.textDocuments.some(d => d.isDirty && vscode.workspace.getWorkspaceFolder(d.uri)?.uri.fsPath === root);
        const started = performance.now();
        const elapsed = () => ((performance.now() - started) / 1000).toFixed(1) + " 秒";
        let done = 0, missed = 0, unknown = 0;
        output.appendLine("\n测试盲区 · " + scope);
        const stopped = await vscode.window.withProgress({
            location: vscode.ProgressLocation.Notification, title: "Code Medic 正在检查测试盲区", cancellable: true
        }, async (progress, cancel) => {
            while (done < target) {
                if (cancel?.isCancellationRequested) {
                    return true;
                }
                const end = Math.min(target, done + batchSize);
                progress?.report({ message: "第 " + (done + 1) + "–" + end + " 处，共 " + target + " 处" });
                const req = { ...request, planId, offset: done, baselineId: groups[0]?.result.baselineId };
                const result = await invoke(req);
                if (!result.probes || result.planId !== planId || result.offset !== done ||
                    result.total !== total || result.probes.length !== end - done || !result.reviewed ||
                    !result.baselineId || (stage && result.reviewed !== stage.token) || dirty()) {
                    throw new Error(result.reason ?? "检查范围或文件发生变化，请重新检查");
                }
                if (groups.length && groups[0].result.baselineId !== result.baselineId) {
                    throw new Error("各批原测试的用例或状态不一致，请检查测试稳定性");
                }
                const label = "第 " + (done + 1) + "–" + end + " 处";
                groups.push({ result, request: { ...req, baselineId: result.baselineId }, label });
                output.appendLine(label + " · 原测试通过 " + result.passed + " 项 · 累计 " + elapsed());
                for (const [i, r] of result.probes.entries()) {
                    if (r.status === "SURVIVED") {
                        missed++;
                    }
                    if (r.status === "UNKNOWN") {
                        unknown++;
                    }
                    const finding = r.status === "SURVIVED" ? "测试仍通过 · " + r.hint :
                        r.status === "CAUGHT" ? "测试失败 · " + r.failed.join(", ") : "无法判断 · 测试执行或集合异常";
                    output.appendLine("#" + (done + i + 1) + " · " + r.path + ":" + r.line + "  " + r.old + " → " + r.new + "  " + finding);
                }
                progress?.report({ increment: (end - done) * 100 / target });
                done = end;
                if (cancel?.isCancellationRequested) {
                    return true;
                }
            }
            return false;
        }).then(value => value, (error) => {
            output.appendLine("本轮未完成，以上记录不能作为当前版本的完整结论。" + String(error));
            output.show(true);
            throw error;
        });
        if (flow) {
            flow.stopped = stopped;
        }
        if (stage && record) {
            record((0, reviewReport_1.blindSummary)(stage, groups.flatMap(g => g.result.probes ?? []), stopped));
        }
        const report = (stopped ? "已停止 · " : "") + "检查 " + done + "/" + total + " 处，测试未发现 " + missed +
            " 处，无法判断 " + unknown + " 处，未检查 " + (total - done) + " 处 · 耗时 " + elapsed();
        output.appendLine(report);
        output.appendLine((detail ? "仅检查暂存快照，行号对应暂存源码。" : "只检查已保存的仓库测试。") + "未发现变化也可能是等价行为，不代表一定有缺陷。");
        output.show(true);
        if (!missed || stopped) {
            return report;
        }
        const next = await dialogs.showInformationMessage(report, "生成回归测试", "仅看报告");
        if (next !== "生成回归测试") {
            return report;
        }
        const pending = groups.filter(g => g.result.probes?.some(r => r.status === "SURVIVED"));
        let summary = report;
        while (pending.length) {
            const group = pending.shift();
            if (groups.length > 1) {
                const paths = group.result.probes.flatMap((r, i) => r.status === "SURVIVED" ? ["#" + ((group.result.offset ?? 0) + i + 1) + " " + r.path + ":" + r.line] : []);
                const choice = await dialogs.showInformationMessage(group.label + " · " + paths.join("、"), "处理本批", "跳过本批", "结束");
                if (choice === "跳过本批") {
                    continue;
                }
                if (choice !== "处理本批") {
                    break;
                }
            }
            summary = await draft(root, group.request, group.result, examples, report, flow);
            if (groups.length > 1) {
                output.appendLine(group.label + " · " + summary);
            }
        }
        return groups.length > 1 ? report + "。各批草稿结果见输出。" : summary;
    }
    async function draft(root, request, result, examples, report, flow) {
        const rows = result.probes;
        const missed = rows.filter(r => r.status === "SURVIVED").length;
        const seeds = rows.flatMap(r => r.seed ? [[...r.seed, "待填写"]] : []);
        const prefill = examples.length ? examples : seeds;
        const raw = await dialogs.showInputBox({
            title: "核对预期结果 · 每条为 [模块.函数, 位置参数, 期望值]",
            prompt: "最多 8 条。请根据需求填写期望值，不要照抄可能错误的当前输出。",
            value: prefill.length ? JSON.stringify(prefill) : "",
            placeHolder: '[["shop.fees.shipping_fee",[100],0]]',
            validateInput: value => {
                try {
                    const checks = JSON.parse(value);
                    if (Array.isArray(checks) && checks.some(c => c?.[2] === "待填写")) {
                        return "请替换待填写的期望值，或删除该条";
                    }
                    if (Array.isArray(checks) && checks.length > 0 && checks.length <= 8 && checks.every(c => Array.isArray(c) && c.length === 3 && Array.isArray(c[1]))) {
                        return;
                    }
                }
                catch { }
                return "请输入 1 到 8 条 JSON 样例";
            }
        });
        if (!raw) {
            return report;
        }
        const checks = JSON.parse(raw);
        const yes = await dialogs.showWarningMessage("核对后验证并精简回归测试？", {
            modal: true, detail: "将在临时副本以本机权限额外运行最多 15 次 pytest，每次限 8 秒。不会写入项目。\n" + JSON.stringify(checks)
        }, "验证并精简");
        if (yes !== "验证并精简") {
            return report;
        }
        const missedRows = rows.filter(r => r.status === "SURVIVED");
        const survivors = missedRows.map(r => [r.path, r.line, r.col]);
        const payload = { scope: request, checks, reviewed: result.reviewed, survivors };
        const amplified = await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: "Code Medic 正在逐个验证、精简并复测样例" }, () => (0, medicClient_1.run)(ctx, ["amplify", root, "--trusted"], JSON.stringify(payload)));
        if (!amplified.code || !amplified.filename || !amplified.matrix || !amplified.selected) {
            return report + "。" + (amplified.reason ?? "未生成用例");
        }
        if (vscode.workspace.textDocuments.some(d => d.isDirty && vscode.workspace.getWorkspaceFolder(d.uri)?.uri.fsPath === root)) {
            return report + "。工作区有新修改，请重新检查";
        }
        const summary = "保留 " + amplified.selected.length + "/" + checks.length + " 条，能发现 " + amplified.covered + "/" + missed + " 处漏检改动";
        output.appendLine(summary);
        amplified.matrix.forEach((hits, i) => {
            const names = hits.map(n => "#" + ((result.offset ?? 0) + rows.indexOf(missedRows[n]) + 1) + " " + survivors[n][0] + ":" + survivors[n][1]);
            output.appendLine("样例 " + (i + 1) + (amplified.selected?.includes(i) ? " · 保留" : " · 未选") + " → " + (names.join(", ") || "无"));
        });
        if (flow) {
            if (flow.drafts.length >= 8) {
                return report + "。已到 8 批上限，当前草稿未加入";
            }
            const filename = amplified.filename;
            if (flow.drafts.some(d => d.filename === filename)) {
                return report + "。已跳过重复草稿";
            }
            const include = await dialogs.showInformationMessage(summary, { modal: true,
                detail: "请核对草稿。加入后仅在两版临时副本运行，不自动写入项目或暂存。\n\n" + amplified.code
            }, "加入两版对照");
            if (include === "加入两版对照") {
                flow.drafts.push({ filename, code: amplified.code, checks, selected: amplified.selected,
                    covered: amplified.covered ?? 0, total: missed });
            }
            return report + "。" + summary;
        }
        const open = await dialogs.showInformationMessage(summary, { modal: true,
            detail: "这是针对本次变体的最少样例组合。请审查其他业务场景。应用并保存相应源码后，可将草稿保存到项目根目录 " + amplified.filename + "。\n\n" + amplified.code
        }, "打开未保存草稿");
        if (open === "打开未保存草稿") {
            const doc = await vscode.workspace.openTextDocument({ language: "python", content: amplified.code });
            await vscode.window.showTextDocument(doc, { preview: false });
            output.appendLine("建议另存为 " + path.join(root, amplified.filename));
        }
        return report + "。" + summary;
    }
    async function execute(action, uri, flow) {
        if (!vscode.workspace.isTrusted) {
            throw new Error("需要受信的工作区");
        }
        if (action === "clearUsage") {
            const yes = await dialogs.showWarningMessage("清空本机所有项目的修复用量历史？", { modal: true, detail: "仅清空预测统计，不影响代码、设置和运行报告。" }, "清空历史");
            if (yes !== "清空历史") {
                return;
            }
            const cleared = await (0, medicClient_1.run)(ctx, ["clear-usage"], "");
            if (cleared.status !== "CLEARED") {
                throw new Error(cleared.reason ?? "无法清空用量历史");
            }
            void dialogs.showInformationMessage("已清空本地修复用量历史");
            return;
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
        const checking = action === "relation";
        if (action === "reduce" || checking) {
            if (!focus || !editor || editor.document.uri.toString() !== target?.toString()) {
                throw new Error("请打开目标 Python 文件");
            }
            const sha = hash(editor.document.getText());
            const name = await dialogs.showInputBox({ prompt: "当前文件中的公开同步函数名，接收一个位置参数" });
            if (!name) {
                return;
            }
            const rules = ["输入逆序后，输出应相同", "整份输入重复一次后，输出应相同"];
            const rule = checking ? await dialogs.showQuickPick(rules, { title: "仅选择函数必须满足的规则" }) : undefined;
            if (checking && !rule) {
                return;
            }
            const relation = rule === rules[0] ? "reverse" : rule ? "duplicate" : undefined;
            const inputJson = await dialogs.showInputBox({ prompt: checking ?
                    '输入 JSON 字符串或整数、字符串列表，例如 [3,1,2]。请勿包含敏感信息' : '触发异常的 JSON 列表或字符串，例如 [0,1,2] 或 "abc"。请勿输入敏感信息' });
            if (!inputJson) {
                return;
            }
            const button = checking ? "确认规则并检查" : "运行缩减";
            const title = checking ? "检查行为关系" : "缩减故障输入";
            const consent = await dialogs.showWarningMessage(title + " · " + focus + " · " + name, {
                modal: true, detail: (rule ? "确认 " + rule + "。函数须确定、无副作用，删项后的非空输入及其变换也须符合业务前提。\n" : "") + "仅限可信代码。按本机权限在临时副本中导入并运行函数，最多 48 次，每次限 2 秒。代码仍可访问网络和本机文件。结果会显示在本地输出面板。"
            }, button);
            if (consent !== button) {
                return;
            }
            const result = await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: "Code Medic 正在" + title }, () => (0, medicClient_1.run)(ctx, ["reduce", root, "--trusted"], JSON.stringify({ path: focus, name, inputJson, sha, relation })));
            const r = result.reduction;
            if (checking && !r && result.status === "matched" && result.reason) {
                await dialogs.showInformationMessage(result.reason);
                return;
            }
            if (!r) {
                throw new Error(result.reason ?? "无法复现");
            }
            const state = { minimal: "单步不可再删", budget: "达到执行上限", inconclusive: "部分执行不确定" }[r.status];
            output.appendLine(focus + " · " + name + " · " + r.failure);
            if (r.relation) {
                output.appendLine("仅在所选规则成立时有效 · " + r.original + " → " + Array.from(r.value).length + " 项 · " + r.calls + " 次成对检查 · " + state);
                output.appendLine(r.valueJson + " → " + r.leftJson);
                output.appendLine(r.otherJson + " → " + r.rightJson);
                output.show(true);
                return;
            }
            output.appendLine("快照输入长度 " + r.original + " → " + Array.from(r.value).length + " · " + r.calls + " 次执行 · " + state);
            output.appendLine(r.valueJson);
            output.show(true);
            return;
        }
        if (action === "review") {
            const review = { token: "", base: "", drafts: [] };
            output.appendLine("\n提交前审查 · 1/3 检查暂存条件与确认样例");
            await execute("staged", folder.uri, review);
            if (!review.token) {
                return;
            }
            if (!review.stopped) {
                output.appendLine("提交前审查 · 2/3 对照旧版和暂存版 · 临时草稿 " + review.drafts.length + " 批");
                try {
                    await execute("replay", folder.uri, review);
                }
                catch (error) {
                    output.appendLine("对照未完成 · " + String(error));
                    void dialogs.showWarningMessage("对照未完成，将尝试显示已完成的检查。" + String(error));
                }
            }
            if (review.drafts.length && !review.compared) {
                reports.begin(root, { token: review.token, base: review.base }, "comparison")("未完成两版对照。已确认 " + review.drafts.length +
                    " 批临时草稿，仅验证了模拟改动，尚不能判断能否区分旧版与暂存版。");
            }
            output.appendLine("提交前审查 · 3/3 核对快照并预览报告");
            await execute("report", folder.uri, review);
            for (const draft of review.drafts) {
                const choice = await dialogs.showInformationMessage("需要保留 " + draft.filename + " 吗？", "打开未保存草稿");
                if (choice === "打开未保存草稿") {
                    const doc = await vscode.workspace.openTextDocument({ language: "python", content: draft.code });
                    await vscode.window.showTextDocument(doc, { preview: false });
                    output.appendLine("建议另存为 " + path.join(root, draft.filename));
                }
            }
            return;
        }
        if (action === "report") {
            const current = async () => {
                const state = await (0, medicClient_1.run)(ctx, ["replay", root, "--trusted"], JSON.stringify({ identity: true }));
                if (state.status !== "SNAPSHOT") {
                    throw new Error(state.reason ?? "无法核对暂存快照");
                }
                return reports.render(root, state.reviewed);
            };
            const body = await current();
            const preview = vscode.Uri.from({ scheme: id, path: "/" + (0, node_crypto_1.randomUUID)() + "/Code-Medic.md" });
            previews.set(preview.toString(), body);
            try {
                await vscode.window.showTextDocument(preview, { preview: false });
            }
            catch (error) {
                previews.delete(preview.toString());
                throw error;
            }
            const save = "另存为 Markdown";
            if (await dialogs.showInformationMessage("请核对报告中的相对路径和函数名。仅保存到新的本地文件。", save) !== save) {
                return;
            }
            const dest = await dialogs.showSaveDialog({ filters: { Markdown: ["md"] }, saveLabel: "保存审查报告" });
            if (!dest) {
                return;
            }
            if (dest.scheme !== "file" || path.extname(dest.fsPath).toLowerCase() !== ".md") {
                throw new Error("请选择本地 .md 文件");
            }
            if (await current() !== body) {
                throw new Error("报告已更新，请重新预览");
            }
            try {
                await (0, promises_1.writeFile)(dest.fsPath, body, { encoding: "utf8", flag: "wx" });
            }
            catch (error) {
                if (error.code === "EEXIST") {
                    throw new Error("文件已存在，请选择新文件名");
                }
                throw error;
            }
            void dialogs.showInformationMessage("已保存审查报告");
            return;
        }
        if (action === "replay") {
            const replay = (request) => (0, medicClient_1.run)(ctx, ["replay", root, "--trusted"], JSON.stringify(request));
            const preview = await replay({ preview: true });
            const scope = preview.replay;
            if (!scope) {
                throw new Error(preview.reason ?? "无法读取暂存区");
            }
            if (flow && scope.token !== flow.token) {
                throw new Error("审查期间暂存区已变化，请重新检查");
            }
            const title = "测试对照 · " + scope.base + " → 暂存区 " + scope.token.slice(0, 10);
            output.appendLine("\n" + title + " · " + root);
            output.appendLine("切换实现版本\n" + scope.sources.join("\n"));
            output.appendLine("固定使用暂存区的测试与配置。相关变动\n" + (scope.suite.join("\n") || "无"));
            output.show(true);
            const confirm = await dialogs.showWarningMessage(title, {
                modal: true, detail: root + (flow ? "\n额外加入临时草稿 " + flow.drafts.length + " 批，结果包含草稿。" : "") + "\n切换 " + scope.sources.length + " 个实现文件，测试或配置变动 " + scope.suite.length + " 个。请先在输出面板核对分组。两版共用暂存测试和配置，忽略未暂存内容。\n仅限两版都可信的项目。临时副本中最多运行 4 次 pytest，每次限 20 秒，仍可访问本机和网络。不会改写项目或调用模型。"
            }, "运行对照");
            if (confirm !== "运行对照") {
                return;
            }
            const record = reports.begin(root, scope, "comparison");
            const result = await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: "Code Medic 正在对照并复测两版代码" }, () => replay({ token: scope.token, drafts: flow?.drafts.map(({ checks, selected }) => ({ checks, selected })) }));
            if (result.status !== "COMPARED" || !result.assertions || !result.others) {
                const reason = result.reason ?? "未能完成对照";
                output.appendLine(reason);
                throw new Error(reason);
            }
            const extra = flow ? (0, reviewReport_1.draftSummary)(flow, result) : "";
            record(extra + (0, reviewReport_1.comparisonSummary)(scope, result));
            if (flow) {
                flow.compared = true;
            }
            if (extra) {
                output.appendLine(extra);
            }
            const summary = "旧版测试断言失败、新版通过 " + result.assertions.length + " 项，其他旧版异常 " + result.others.length +
                " 项，两版均通过 " + result.both + " 项，涉及跳过 " + result.skipped + " 项";
            output.appendLine(summary);
            const labels = { added: "新增定义", modified: "修改定义", unchanged: "定义未改", unknown: "来源不明" };
            if (result.definitions) {
                const changes = result.definitions.filter(d => d.origin !== "unchanged");
                const signals = changes.filter(d => d.assertions > 0);
                output.appendLine("已收集的新增或修改测试函数 " + changes.length + " 个，其中 " + signals.length + " 个有仅旧版失败的测试断言。无法定位的用例 " + result.unmapped + " 项。");
                for (const d of result.definitions) {
                    output.appendLine(labels[d.origin] + " · " + d.path + ":" + d.line + " · " + d.name +
                        " · 旧版断言失败 " + d.assertions + "，其他异常 " + d.others + "，均通过 " + d.both + "，跳过 " + d.skipped);
                }
                output.appendLine("按函数定义比较，含装饰器。共享辅助函数和夹具的变化可能影响原有测试。");
            }
            for (const item of [...result.assertions, ...result.others]) {
                const label = item.kind === "assertion" ? "核对失败断言" : item.kind === "interface" ? "可能涉及接口或类型变化" :
                    item.kind === "environment" ? "可能涉及运行环境" : "待核对运行异常";
                output.appendLine((labels[item.origin] ?? "来源不明") + " · " + label + " · " + item.case + " · " + item.type + " · " + item.site);
            }
            output.appendLine("请核对失败是否对应目标缺陷。两版都通过也可能是符合预期的重构。");
            void dialogs.showInformationMessage(summary);
            return;
        }
        if (action === "staged") {
            const preview = await (0, medicClient_1.run)(ctx, ["challenge", root, "--trusted"], JSON.stringify({ staged: true, preview: true }));
            const stage = preview.stage;
            if (!stage) {
                throw new Error(preview.reason ?? "无法预览暂存改动");
            }
            const scope = "Git 暂存区 · 基准 " + stage.base + " · 快照 " + stage.token.slice(0, 10);
            const selected = stage.locations.slice(0, preview.batchSize);
            output.appendLine("\n" + scope + " · " + root);
            output.appendLine("暂存变化 " + stage.changed + " 个路径，可检查 " + stage.locations.length + " 处条件。仅使用暂存的源码、测试和配置。");
            for (const note of stage.notes) {
                output.appendLine(note);
            }
            stage.locations.forEach((site, i) => output.appendLine("候选 " + (i + 1) + " · " + site));
            output.show(true);
            if (flow && stage.changed && !selected.length) {
                reports.clear(root);
                flow.token = stage.token;
                flow.base = stage.base;
            }
            if (!selected.length) {
                if (stage.changed) {
                    reports.begin(root, stage, "blind")((0, reviewReport_1.blindSummary)(stage, []));
                }
                void dialogs.showInformationMessage(stage.changed ? "暂存改动中没有支持的条件，未运行测试。详见输出。" : "暂无 Git 暂存改动。");
                return;
            }
            const info = "仓库 " + root + "\n不包含未暂存的修改。测试文件也取自暂存区。\n" +
                "首批 " + selected.length + "/" + stage.locations.length + " 处，按暂存行号\n" + selected.join("\n") + "\n" +
                (stage.notes.length ? "其他路径说明见 Code Medic 输出面板。\n" : "");
            const msg = await challenge(root, { staged: true, token: stage.token }, scope, [], info, preview, flow);
            if (flow) {
                output.appendLine(msg);
            }
            else {
                void dialogs.showInformationMessage(msg);
            }
            return;
        }
        if (action === "challenge") {
            if (!editor || !focus || editor.document.uri.toString() !== target?.toString() || editor.selections.length !== 1) {
                throw new Error("请打开单个 Python 源文件，选择要检查的行或留空检查全文件");
            }
            const selection = editor.selection;
            const start = selection.isEmpty ? 1 : selection.start.line + 1;
            const end = selection.isEmpty ? editor.document.lineCount : selection.end.line + (selection.end.character === 0 ? 0 : 1);
            const msg = await challenge(root, { path: focus, sha: hash(editor.document.getText()), start, end }, focus + " L" + start + "–" + end);
            void dialogs.showInformationMessage(msg);
            return;
        }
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
            const provider = await dialogs.showQuickPick((0, setup_1.providers)(ctx), { title: "选择检索词建议服务" });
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
            const choices = (0, setup_1.providers)(ctx);
            const source = await dialogs.showQuickPick(["replay", "replay-feedback", "replay-combine", ...choices,
                "Agent · replay-feedback", ...choices.map(name => "Agent · " + name)], { title: "选择补丁来源，Agent 根据测试重新定位，replay 仅用于 checkout 示例" });
            if (!source) {
                return;
            }
            const agent = source.startsWith("Agent · ");
            const provider = agent ? source.slice("Agent · ".length) : source;
            if (agent) {
                args.push("--agent");
            }
            const offline = provider.startsWith("replay");
            const config = vscode.workspace.getConfiguration("codeMedic", folder.uri);
            const rounds = provider === "replay-combine" || provider === "replay-feedback" ? 2 : offline ? 1 : config.get("maxAttempts", 1) === 2 ? 2 : 1;
            const combine = provider === "replay-combine" || (!agent && !offline && rounds === 2 && config.get("combineEdits", false));
            if (agent && rounds === 2 && config.get("correctNoop", false)) {
                args.push("--correct-noop");
            }
            if (combine) {
                args.push("--combine");
            }
            const repeat = provider === "replay-combine" || provider === "replay-feedback" || config.get("repeatChecks", false);
            args.push("--attempts", String(rounds));
            if (repeat) {
                args.push("--repeat");
            }
            const msg = offline ? "离线回放将执行示例补丁和项目测试。" :
                "先执行本地测试。逐轮确认预算后才向 " + provider + " 发送代码和错误日志并执行生成的代码，可能产生费用。";
            if (await dialogs.showWarningMessage(root + "\n" + msg + (agent ? " Agent 可根据测试重新选择文件，每轮独立审核。" : "") + " 最多 " + rounds + " 轮。" + (rounds === 2 && !offline ? "第二轮将发送失败编辑及测试反馈。" : "") + (combine ? "可能额外测试一次本地组合。" : "") + (repeat ? "会复测基线和通过的补丁。" : "") + " 临时副本不隔离系统权限。", { modal: true }, "继续") !== "继续") {
                return;
            }
            args.push("--trusted");
            if (offline) {
                args.push("--replay", path.join((0, setup_1.runtime)(ctx).engine, "examples/checkout", combine ? "combine.json" : rounds === 2 ? "retry.json" : "replay.json"));
            }
            else {
                if (rounds === 2 && config.get("reserveRetry", false)) {
                    args.push("--reserve-retry");
                }
                if (config.get("usageHistory", true)) {
                    args.push("--usage-history");
                }
                args.push("--provider", provider, "--confirm-tokens", "--token-budget", String(config.get("tokenBudget", 0)));
            }
        }
        const query = error;
        view.state(repair ? "正在验证补丁" : "正在建立索引");
        const result = await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: "Code Medic 正在分析项目" }, progress => repair ? (0, medicClient_1.run)(ctx, args, query, (stage, round) => {
            const names = { correct: "纠正未产生变化的编辑", relocate: "根据新调用栈重新定位", retry: "保留原范围重试", stop: "停止重试", combine: "本地组合互补修改", baseline: "复现测试", baseline_repeat: "复测基线", locate: "定位代码", replay: "读取示例候选", generate: "准备模型请求", verify: "验证补丁", verify_repeat: "复测候选", feedback: "整理失败反馈" };
            if (!Object.hasOwn(names, stage)) {
                return;
            }
            const message = (round ? "第 " + round + " 轮 · " : "") + names[stage];
            view.state(message);
            progress?.report({ message });
        }, async (q) => {
            const parts = q.parts;
            const available = q.remaining == null ? "未设置任务上限" : "任务剩余 " + q.remaining;
            const detail = [
                q.decision ? "Agent · " + q.decision.reason : "",
                q.additional_ranges ? (q.additional_ranges.length ? "相比首轮新增的源码行\n" + q.additional_ranges.join("\n") : "本轮没有新增源码行，仍会发送测试反馈。") : "",
                q.ranges ? "本轮源码范围（文件与行号）\n" + q.ranges.join("\n") : "",
                (0, medicClient_1.forecastLabel)(q.forecast),
                (0, medicClient_1.priceLabel)(q.price),
                q.price ? q.price.as_of + " 官方标准文本价 · " + (q.price.currency === "USD" ? "免费层额度内免收，以上为付费层参考，账户额度未知" : "空闲至高峰两个时段") : "",
                "约 " + q.input + " 输入 Token · 余量 " + q.margin + " · 输出上限 " + q.output_limit + " · 本轮预留 " + q.reserved,
                "代码与位置 " + parts.files + " · 故障 " + parts.failure + " · 系统 " + parts.system + " · 反馈 " + (parts.feedback ?? 0),
                available + (q.round > 1 ? " · 上轮实际 " + (q.spent ?? "未知") : ""),
                q.held ? "本轮可用 " + q.allowance + " · 已留 " + q.held + " 给重试（可释放后重估）" : "",
                q.required_edits ? "重试按最新失败信息排序，需保留 " + q.required_edits + " 处首轮修改原文及反馈，放不下则停止。" : "",
                q.packed ? "按预算选取 · 预留 " + q.packed.before + " → " + q.reserved + " · 片段 " + q.packed.from_blocks + " → " + q.blocks + "，可能丢失线索。" : "",
                q.packed ? "保留文件 " + q.packed.paths.join("、").slice(0, 360) : "",
                q.can_fit ? "按预算选取会保留相关片段或关键行附近的窗口，再次确认后才发送。" : "",
                q.over ? "超过本轮额度，已阻止发送。" : "本地字符估算，实际用量可能不同。仅本轮授权。",
                q.can_shrink ? "缩减会将当前源码字符量减半并重新检索，可能丢失线索。" : ""
            ].filter(Boolean).join("\n");
            const choices = [...(q.over ? [] : ["发送本轮"]), ...(q.can_fit ? ["按预算选取"] : []), ...(q.held ? ["释放重试预留"] : []), ...(q.can_shrink ? ["缩减后重估"] : [])];
            const choice = await dialogs.showWarningMessage(q.model + " · 修复预算 " + q.round + "/" + q.rounds, { modal: true, detail }, ...choices);
            return choice === "释放重试预留" ? "release" : choice === "发送本轮" ? "send" : choice === "按预算选取" ? "fit" : choice === "缩减后重估" ? "shrink" : "cancel";
        }) : worker.query(root, focus, query, budget, describe ? "symptom" : "focused"));
        view.show(root, result);
        if (id === "llm-code-medic") {
            await vscode.commands.executeCommand("medic.evidence.focus").then(undefined, () => undefined);
        }
        output.clear();
        output.appendLine(result.status + " " + (result.reason ?? ""));
        if (result.meter) {
            output.appendLine((0, evidence_1.usageLabel)(result.meter));
            output.appendLine((0, medicClient_1.costLabel)(result.cost));
        }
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
        for (const d of result.decisions ?? []) {
            for (const site of d.origins ?? []) {
                output.appendLine("候选行 → 原始行 · " + site.path + " · " + site.candidate + " → " + site.original);
            }
            output.appendLine("Agent · " + d.action + " · " + d.reason + (d.fixed === undefined ? "" : " · 已修复 " + d.fixed + " · 剩余 " + d.remaining + " · 新失败 " + d.regressions));
        }
        for (const a of result.attempts ?? []) {
            if (a.rejection) {
                output.appendLine("第 " + a.round + " 轮 · 编辑未进入测试 · " + (a.reason ?? a.rejection));
            }
            if (a.additional_ranges) {
                output.appendLine("相比首轮新增的源码行 · " + (a.additional_ranges.join("、") || "无"));
            }
            if (a.ranges) {
                output.appendLine("本轮源码范围 " + a.ranges.join("、"));
            }
            const model = a.served || a.model || a.estimate?.model || a.provider;
            if (a.estimate?.price) {
                output.appendLine((0, medicClient_1.priceLabel)(a.estimate.price) + " · " + a.estimate.price.source);
            }
            if (a.estimate?.forecast) {
                output.appendLine((0, medicClient_1.forecastLabel)(a.estimate.forecast));
            }
            if (a.history_status === "unavailable") {
                output.appendLine("本轮用量历史写入失败");
            }
            if (a.history_status === "different_model") {
                output.appendLine("实际模型与请求不同，本轮未纳入历史");
            }
            if (a.estimate?.packed) {
                output.appendLine("按预算选取 · 预留 " + a.estimate.packed.before + " → " + a.estimate.reserved + " · 保留 " + a.estimate.blocks + " 个片段");
            }
            if (a.estimate) {
                output.appendLine("预计输入 " + a.estimate.input + " · 实际输入 " + (a.usage?.prompt_tokens ?? "未知") + " · 实际输出 " + (a.usage?.completion_tokens ?? "未知"));
            }
            const comparison = (0, medicClient_1.comparisonLabel)(a.comparison);
            if (comparison) {
                output.appendLine(comparison);
            }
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
        if (result.attempts?.some(a => a.estimate) || result.reason || id !== "llm-code-medic") {
            output.show(true);
        }
        if (result.status !== "VERIFIED" || !result.changes?.length) {
            return;
        }
        const items = await preview(root, result.changes);
        await applyReviewed(folder, items, result, "请检查所有 Diff");
    }
    async function preview(root, changes) {
        const items = [];
        for (const change of changes) {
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
        return items;
    }
    async function applyReviewed(folder, items, result, notice, examples = []) {
        const root = folder.uri.fsPath;
        const alerts = items.flatMap(item => item.change.warnings.map(w => item.change.path + " · " + w));
        if (alerts.length) {
            notice += "。审查提示 " + alerts.length + " 条，" + alerts[0];
        }
        let confirm = await dialogs.showInformationMessage(notice + "，确认后写入 " + items.length + " 个文件", "应用全部", "检查测试盲区", "放弃");
        if (confirm === "检查测试盲区") {
            const summary = await challenge(root, { snapshot: result.baseline?.snapshot,
                changes: items.map(({ change: { path, text, after } }) => ({ path, text, after })) }, "候选补丁中新增或修改的行", examples);
            confirm = await dialogs.showInformationMessage(notice + "。" + summary + "。仍要应用吗？", "应用全部", "放弃");
        }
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
            return true;
        }
        view.mark("已放弃，未写入");
        return false;
    }
    async function design(task, sources, provider, checks) {
        if (busy) {
            throw new Error("已有诊断或修改正在进行");
        }
        if (!sources.length || !vscode.workspace.isTrusted) {
            throw new Error("请先在受信工作区检索仓库");
        }
        const root = sources[0].root;
        const folder = vscode.workspace.workspaceFolders?.find(f => f.uri.fsPath === root);
        if (!folder || sources.some(s => s.root !== root)) {
            throw new Error("请重新选择工作区");
        }
        const ensureClean = () => {
            if (vscode.workspace.textDocuments.some(d => d.isDirty && vscode.workspace.getWorkspaceFolder(d.uri) === folder)) {
                throw new Error("请先保存工作区修改");
            }
        };
        busy = true;
        try {
            ensureClean();
            const choice = await dialogs.showQuickPick([provider, "replay-feature", "replay-follow"], { title: "生成修改 · 离线示例先选 replay-feature，保存后选 replay-follow" });
            if (!choice) {
                return "已取消生成";
            }
            const demo = choice === "replay-feature" || choice === "replay-follow";
            const replay = path.join((0, setup_1.runtime)(ctx).engine, "examples/feature", choice === "replay-follow" ? "follow.json" : "task.json");
            const sample = demo ? JSON.parse(await (0, promises_1.readFile)(replay, "utf8")) : undefined;
            let acceptance;
            try {
                acceptance = demo ? sample.checks : JSON.parse(checks.trim() || "[]");
            }
            catch {
                throw new Error("验收样例不是有效 JSON 数组");
            }
            if (!Array.isArray(acceptance)) {
                throw new Error("验收样例需要 JSON 数组");
            }
            const refs = sources.map(({ path, start, end, sha }) => ({ path, start, end, sha }));
            const request = { task: demo ? sample.task : task, sources: refs, checks: acceptance };
            const detail = [request.task, ...sources.map(s => (0, sources_1.describe)(s).label + "\n" + s.text)].join("\n\n");
            const title = demo ? "离线回放固定的加急配送需求和样例，覆盖本次输入。" : "向 " + provider + " 发送以下需求和源码以生成补丁，可能计费。验收样例仅在本机使用。";
            if (await dialogs.showWarningMessage(title, { modal: true, detail }, "生成预览") !== "生成预览") {
                return "已取消，未生成修改";
            }
            await Promise.all(sources.map(sources_1.checkSource));
            view.state("正在生成修改");
            const args = demo ? ["--replay", replay] : ["--provider", provider];
            const proposal = await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: "Code Medic 正在生成修改" }, () => (0, medicClient_1.run)(ctx, ["propose", root, ...args], JSON.stringify(request)));
            view.show(root, proposal);
            if (proposal.status !== "PROPOSED" || !proposal.changes?.length || !proposal.edits) {
                return proposal.reason || "没有可用修改";
            }
            const items = await preview(root, proposal.changes);
            const consent = await dialogs.showInformationMessage("请先审查全部 Diff。验证将在临时副本以本机权限运行补丁和测试。验收样例 " + acceptance.length + " 条。", "运行验证", "放弃");
            if (consent !== "运行验证") {
                view.mark("已放弃，未执行候选");
                return "已放弃，未执行候选";
            }
            ensureClean();
            const verified = await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: "Code Medic 正在验证回归与需求样例" }, () => (0, medicClient_1.run)(ctx, ["verify", root, "--trusted"], JSON.stringify({ ...request, snapshot: proposal.snapshot, edits: proposal.edits })));
            view.show(root, verified);
            if (verified.status !== "VERIFIED" && verified.status !== "REGRESSION_PASSED") {
                return verified.reason || "修改没有通过验证";
            }
            if (verified.changes?.length !== items.length || items.some(i => !verified.changes?.some(c => c.path === i.change.path && c.after === i.change.after))) {
                throw new Error("验证内容与预览不一致，已停止");
            }
            const notice = verified.status === "VERIFIED" ? "原测试与 " + acceptance.length + " 条验收样例通过" : "仅原测试通过，未验证新需求";
            const applied = await applyReviewed(folder, items, verified, notice, acceptance);
            if (!applied) {
                return notice + "，未写入";
            }
            const ranges = items.map(({ old, change }) => (0, sources_1.changedRange)(change.path, change.after, old, change.text));
            return { notice: notice + "，已应用到编辑器，可撤销。保存后可接续。", follow: { root, refs: ranges } };
        }
        catch (e) {
            view.mark("操作已停止");
            throw e;
        }
        finally {
            busy = false;
        }
    }
    for (const action of ["fix", "diagnose", "symptom", "suggest", "undo", "challenge", "reduce", "relation", "staged", "replay", "review", "report", "clearUsage"]) {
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
    return Object.assign(view, { design });
}
//# sourceMappingURL=fix.js.map