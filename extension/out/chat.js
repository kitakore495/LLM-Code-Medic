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
exports.Chat = exports.stream = void 0;
exports.registerChat = registerChat;
const vscode = __importStar(require("vscode"));
const medicClient_1 = require("./medicClient");
const node_child_process_1 = require("node:child_process");
const node_crypto_1 = require("node:crypto");
const sources_1 = require("./sources");
const setup_1 = require("./setup");
const stream = (ctx, req, signal, delta) => {
    const { engine, python } = (0, setup_1.runtime)(ctx);
    return new Promise((resolve, reject) => {
        const child = (0, node_child_process_1.spawn)(python, ["-X", "utf8", "-m", "src.chat"], { cwd: engine, windowsHide: true, timeout: 100000, signal });
        let buffer = "", model = "", failure = "";
        child.on("error", () => reject(new Error("无法启动聊天进程，请检查 Python 环境")));
        child.stderr.resume();
        child.stdin.on("error", () => reject(new Error("聊天进程无法接收输入")));
        child.stdout.setEncoding("utf8").on("data", chunk => {
            buffer += chunk;
            const lines = buffer.split("\n");
            buffer = lines.pop() ?? "";
            for (const line of lines) {
                try {
                    const item = JSON.parse(line);
                    if (item.type === "delta" && typeof item.text === "string") {
                        delta(item.text);
                    }
                    else if (item.type === "done") {
                        model = item.model;
                    }
                    else if (item.type === "error") {
                        failure = item.text;
                    }
                    else {
                        throw new Error();
                    }
                }
                catch {
                    failure = "无法解析回答，请重试";
                    child.kill();
                }
            }
        });
        child.on("close", code => {
            if (code === 0 && model && !failure) {
                resolve(model);
            }
            else {
                reject(new Error(failure || "连接中断或超时，回答未完成"));
            }
        });
        child.stdin.end(JSON.stringify(req), "utf8");
    });
};
exports.stream = stream;
class Chat {
    ctx;
    send;
    confirm;
    design;
    view;
    provider;
    health;
    checking = false;
    history = [];
    search;
    sources = [];
    citations = new Map();
    searching = false;
    editing = false;
    follow;
    removed = false;
    checks = "";
    keywords = "";
    selection = "";
    draft = "";
    mode = "repo";
    prepared;
    taskKey() { return JSON.stringify([this.mode, this.draft.trim(), this.keywords.trim()]); }
    partial = "";
    note = "";
    active;
    ready = false;
    constructor(ctx, send = exports.stream, confirm = async (provider, detail) => await vscode.window.showWarningMessage("发送至 " + provider + "？可能产生费用，请检查下列对话和代码。", { modal: true, detail }, "发送") === "发送", design) {
        this.ctx = ctx;
        this.send = send;
        this.confirm = confirm;
        this.design = design;
        this.search = new sources_1.SourceSearch(ctx);
        this.provider = (0, setup_1.providers)(ctx)[0];
    }
    async inspect() {
        if (this.checking) {
            return;
        }
        this.checking = true;
        this.render();
        this.health = await (0, setup_1.check)(this.ctx);
        this.checking = false;
        this.render();
        return this.health;
    }
    render() {
        if (!this.ready) {
            return;
        }
        void this.view?.webview.postMessage({ type: "state", provider: this.provider, mode: this.mode,
            prepared: this.prepared === this.taskKey() && !!this.sources.length,
            hints: this.sources.length ? this.search.hints : [], entryNote: this.sources.length ? this.search.entryNote : "",
            status: this.checking ? "正在检查本机配置…" : this.health ? (0, setup_1.describeHealth)(this.health, this.provider) : "本机配置未检查",
            configured: this.health?.ready, checking: this.checking,
            history: this.history.map(t => ({ ...t, links: this.citations.get(t)?.map(sources_1.describe) })),
            choices: this.search.choices, sources: this.sources.map(s => ({ ...(0, sources_1.describe)(s), links: s.references?.map(r => "L" + r.at + " · " + r.via + (r.kind === "caller" ? " ← 调用方 " : " → 定义 ") + r.path + ":" + r.line + " · " + r.name), text: s.text, symbols: s.symbols, match: s.match + (0, sources_1.dependencies)(s, this.sources) })), searching: this.searching, keywords: this.keywords,
            follow: this.mode === "chat" ? undefined : this.follow?.refs.map(r => r.path), removed: this.removed, selection: this.selection, draft: this.draft, partial: this.partial, note: this.note, checks: this.checks, editing: this.editing, busy: !!this.active || this.editing });
    }
    cancel() {
        const old = this.active;
        this.active = undefined;
        this.searching = false;
        old?.abort();
        this.partial = "";
    }
    reset() {
        this.cancel();
        this.follow = undefined;
        this.removed = false;
        this.prepared = undefined;
        this.checks = "";
        this.history = [];
        this.citations.clear();
        this.sources = [];
        this.search.choices = [];
        this.keywords = "";
        this.selection = "";
        this.draft = "";
        this.note = "";
    }
    dispose() { this.reset(); this.search.dispose(); this.ready = false; this.view = undefined; }
    resolveWebviewView(view) {
        this.view = view;
        this.ready = false;
        const base = vscode.Uri.joinPath(this.ctx.extensionUri, "media");
        const web = view.webview;
        web.options = { enableScripts: true, localResourceRoots: [base] };
        const asset = (name) => web.asWebviewUri(vscode.Uri.joinPath(base, name)).toString();
        const nonce = (0, node_crypto_1.randomBytes)(18).toString("base64");
        const listener = web.onDidReceiveMessage(m => this.receive(m));
        view.onDidDispose(() => { listener.dispose(); if (this.view === view) {
            this.dispose();
        } });
        web.html = html(nonce, web.cspSource, asset("chat.css"), asset("chat.js"));
    }
    async attach(editor = vscode.window.activeTextEditor, explain = false) {
        if (this.active || this.editing) {
            return;
        }
        this.selection = "";
        if (!vscode.workspace.isTrusted || !editor || editor.selection.isEmpty ||
            editor.document.uri.scheme !== "file" || !vscode.workspace.getWorkspaceFolder(editor.document.uri)) {
            this.note = "请先在受信工作区的本地文件中选中代码";
        }
        else {
            if (/(?:^|[\\/])\.env(?:\.|$)/i.test(editor.document.uri.fsPath)) {
                this.note = "不能附加环境配置文件";
                this.render();
                return;
            }
            const text = editor.document.getText(editor.selection);
            if (text.length > 8000) {
                this.note = "选区超过 8000 字符，请缩小范围";
            }
            else {
                this.selection = text;
                if (explain) {
                    this.mode = "chat";
                    this.sources = [];
                    this.search.choices = [];
                    this.prepared = undefined;
                    this.draft = "请解释这段代码的执行流程，并指出值得测试的边界情况。";
                }
                this.note = "已附加选区快照，尚未发送";
            }
        }
        this.render();
    }
    async retrieve(text, follow, contextual = false) {
        this.prepared = undefined;
        if (!follow?.entry) {
            this.sources = [];
            this.search.choices = [];
        }
        this.draft = text;
        const q = this.keywords.trim() || text.trim();
        if (!q && !follow) {
            this.note = "请先输入问题，建议包含函数名或英文关键词";
            this.render();
            return;
        }
        const controller = new AbortController();
        this.active = controller;
        this.searching = true;
        this.note = "正在本地检索…";
        this.render();
        try {
            const found = await this.search.lookup(follow ? "" : q, controller.signal, follow, contextual && !this.keywords.trim());
            if (controller.signal.aborted) {
                return;
            }
            if (follow?.entry && !found.length) {
                this.note = "无法追踪，请重新检索";
                return;
            }
            this.sources = found;
            this.removed = false;
            if (found.length) {
                this.prepared = this.taskKey();
                if (contextual) {
                    this.note = this.mode === "local" ? "已定位候选代码，点击位置查看。未调用模型。" :
                        "已找到 " + found.length + " 个片段。核对后再次按 Enter，确认" + (this.mode === "edit" ? "修改范围" : "发送内容") + "。";
                    return;
                }
            }
            if (follow?.entry) {
                this.note = "静态追踪至多两层，共 " + found.length + " 个片段。" + (this.search.limited ? "已达预算或数量上限。" : "") + "请核对后发送。";
                return;
            }
            this.note = found.length ? (follow ? "已从磁盘读取上次改动附近的代码，请检查片段" : "已附加本轮片段，请检查后发送") : "没有匹配的片段，请补充源码关键词";
        }
        catch (e) {
            if (!controller.signal.aborted) {
                this.note = e instanceof Error ? e.message : "检索失败";
            }
        }
        finally {
            if (this.active === controller) {
                this.active = undefined;
                this.searching = false;
                this.render();
            }
        }
    }
    async receive(m) {
        if (!m || typeof m.type !== "string") {
            return;
        }
        if (m.type === "ready") {
            this.ready = true;
            this.render();
            if (!this.health) {
                void this.inspect();
            }
            return;
        }
        if (m.type === "health") {
            await this.inspect();
            return;
        }
        if (m.type === "tool" && !this.active && !this.editing && ["diagnose", "fix", "resume", "undo", "challenge", "review", "report", "sample"].includes(m.action)) {
            await vscode.commands.executeCommand("llm-code-medic." + m.action);
            return;
        }
        if (this.editing) {
            return;
        }
        if (m.type === "clear") {
            this.reset();
            this.render();
            return;
        }
        if (m.type === "stop" && this.active) {
            this.cancel();
            this.note = "已停止，未完成的回答不会用于追问";
            this.render();
            return;
        }
        if (this.active || this.editing) {
            return;
        }
        if (m.type === "mode" && ["repo", "edit", "local", "chat"].includes(m.value)) {
            this.mode = m.value;
            if (this.mode === "chat") {
                this.keywords = "";
            }
            this.prepared = undefined;
            this.sources = [];
            this.search.choices = [];
            this.removed = false;
            this.note = "";
            this.render();
            return;
        }
        if (m.type === "task" && typeof m.text === "string" && m.text.trim() && m.text.length <= 3000) {
            this.draft = m.text;
            if (this.mode === "chat") {
                return this.receive({ type: "ask", text: m.text });
            }
            if (this.mode === "edit" && this.selection) {
                this.note = "修改使用仓库片段，请先移除手动选区";
                this.render();
                return;
            }
            if (this.removed && (!this.sources.length || this.prepared !== this.taskKey())) {
                this.note = "已调整检索范围，请主动点击检索仓库";
                this.render();
                return;
            }
            if (this.mode === "local" || !this.sources.length || this.prepared !== this.taskKey()) {
                return this.retrieve(m.text, undefined, true);
            }
            return this.receive({ type: this.mode === "edit" ? "design" : "ask", text: m.text });
        }
        if (m.type === "checks" && typeof m.text === "string") {
            this.checks = m.text.slice(0, 3000);
            return;
        }
        if (m.type === "follow" && this.follow) {
            return this.retrieve(this.draft, this.follow);
        }
        if (m.type === "design" && this.design) {
            if (!this.draft.trim() || this.selection) {
                this.note = "请输入需求。生成修改仅使用仓库片段，请移除手动选区。";
                this.render();
                return;
            }
            if (!this.sources.length) {
                if (this.removed) {
                    this.note = "片段已移除，请主动重新检索或接续。";
                    this.render();
                    return;
                }
                // A first click retrieves locally. Only a second click can open the provider dialog.
                return this.retrieve(this.draft);
            }
            this.editing = true;
            this.note = "正在准备修改预览";
            this.render();
            try {
                const result = await this.design(this.draft.trim(), this.sources.slice(), this.provider, this.checks);
                if (typeof result === "string") {
                    this.note = result;
                }
                else {
                    this.note = result.notice;
                    this.follow = result.follow;
                    this.draft = "";
                    this.checks = "";
                    this.keywords = "";
                    this.sources = [];
                    this.search.choices = [];
                    this.removed = false;
                }
            }
            catch (error) {
                this.note = error instanceof Error ? error.message : "修改停止";
            }
            finally {
                this.editing = false;
                this.render();
            }
            return;
        }
        if (m.type === "keywords" && typeof m.text === "string") {
            this.keywords = m.text.slice(0, 300);
            this.prepared = undefined;
            return;
        }
        if (m.type === "lookup" && typeof m.text === "string" && m.text.length <= 3000) {
            return this.retrieve(m.text);
        }
        if (m.type === "trace") {
            const s = this.sources.find(item => item.id === m.id);
            const symbol = s?.symbols?.find(sym => sym.line === m.line && !sym.name.includes("."));
            if (s && symbol) {
                return this.retrieve(this.draft, { root: s.root, refs: [], entry: { path: s.path, sha: s.sha, line: symbol.line } });
            }
            return;
        }
        if (m.type === "resolve" && this.search.choices.includes(m.id)) {
            this.keywords = m.id;
            return this.retrieve(this.draft);
        }
        if (m.type === "definitions") {
            const selected = this.sources.filter(s => s.symbols?.some(symbol => !symbol.route));
            if (!selected.length) {
                return;
            }
            this.sources = selected;
            this.removed = true;
            this.note = "已只保留含命中定义的片段，依赖与调用方可能被移除。";
            this.render();
            return;
        }
        if (m.type === "chain") {
            this.sources = (0, sources_1.reachable)(this.sources, m.id);
            this.note = "已保留当前片段及可达依赖，重新检索可恢复全部结果";
            this.render();
            return;
        }
        if (m.type === "drop") {
            this.sources = this.sources.filter(s => s.id !== m.id);
            this.removed = true;
            this.note = "已移除片段";
            this.render();
            return;
        }
        if (m.type === "discard") {
            this.sources = [];
            this.search.choices = [];
            this.removed = true;
            this.note = "已移除本轮仓库片段";
            this.render();
            return;
        }
        if (m.type === "binding") {
            const source = this.sources.find(s => s.id === m.id);
            const ref = source?.references?.[m.index];
            if (!source?.graphSnapshot || !Number.isInteger(m.index) || !ref) {
                return;
            }
            try {
                await (0, sources_1.checkSource)(source);
                const current = await (0, medicClient_1.run)(this.ctx, ["snapshot", source.root], "");
                if (current.snapshot !== source.graphSnapshot || !this.sources.includes(source) ||
                    vscode.workspace.textDocuments.some(d => d.isDirty &&
                        vscode.workspace.getWorkspaceFolder(d.uri)?.uri.fsPath === source.root)) {
                    throw new Error();
                }
                await (0, sources_1.openSource)({ root: source.root, id: source.id, path: ref.path, sha: ref.sha, start: ref.line, end: ref.line });
            }
            catch {
                this.note = "调用关系可能已过期，请保存并重新检索";
                this.render();
            }
            return;
        }
        if (m.type === "open") {
            const source = this.sources.find(s => s.id === m.id) ??
                [...this.citations.values()].flat().find(s => s.id === m.id);
            if (!source) {
                return;
            }
            try {
                await (0, sources_1.openSource)(source);
            }
            catch {
                this.note = "引用已过期或文件不可用，请保存后重新检索";
                this.render();
            }
            return;
        }
        if (m.type === "draft" && typeof m.text === "string") {
            this.draft = m.text.slice(0, 3000);
            this.prepared = undefined;
            return;
        }
        if (m.type === "attach") {
            return this.attach();
        }
        if (m.type === "remove") {
            this.selection = "";
            this.note = "";
            this.render();
            return;
        }
        if (m.type === "provider" && ["deepseek", "gemini"].includes(m.value)) {
            if (m.value !== this.provider) {
                this.history = [];
                this.citations.clear();
                this.sources = [];
                this.search.choices = [];
                this.follow = undefined;
                this.removed = false;
                this.prepared = undefined;
                this.provider = m.value;
                this.note = "已切换服务并清空历史和仓库片段";
                await this.ctx.globalState?.update("medic.provider", this.provider);
            }
            this.render();
            return;
        }
        if (m.type !== "ask" || typeof m.text !== "string" || !m.text.trim() || m.text.length > 3000) {
            return;
        }
        if (!vscode.workspace.isTrusted) {
            this.note = "请使用受信工作区";
            this.render();
            return;
        }
        this.draft = m.text;
        const question = this.draft.trim() + (this.selection ? "\n\n选中代码\n" + this.selection : "");
        const sources = this.sources.slice();
        const content = question + (0, sources_1.pack)(sources);
        if (content.length > 12000) {
            this.note = "本轮超过 12000 字符，请移除部分片段或缩短选区";
            this.render();
            return;
        }
        let last = this.history.slice(-4);
        while (last.length && last.reduce((n, x) => n + x.content.length, content.length) > 24000) {
            last = last.slice(2);
        }
        const messages = [...last, { role: "user", content }];
        const detail = messages.map(t => (t.role === "user" ? "你" : "助手") + "\n" + t.content).join("\n\n");
        const controller = new AbortController();
        this.active = controller;
        this.note = "等待确认";
        this.render();
        try {
            const allowed = await this.confirm(this.provider, detail);
            if (controller.signal.aborted) {
                return;
            }
            if (!allowed) {
                this.note = "已取消，未发送";
                return;
            }
            await Promise.all(sources.map(sources_1.checkSource));
            if (controller.signal.aborted) {
                return;
            }
            this.note = "正在回答";
            this.render();
            const model = await this.send(this.ctx, { provider: this.provider, messages }, controller.signal, text => {
                if (controller.signal.aborted) {
                    return;
                }
                this.partial += text;
                void this.view?.webview.postMessage({ type: "delta", text });
            });
            if (controller.signal.aborted) {
                return;
            }
            if (!this.partial.trim()) {
                throw new Error("未收到回答");
            }
            const reply = { role: "assistant", content: this.partial };
            this.history = [...last, { role: "user", content: question }, reply];
            for (const turn of this.citations.keys()) {
                if (!this.history.includes(turn)) {
                    this.citations.delete(turn);
                }
            }
            const refs = (0, sources_1.references)(this.partial, sources);
            if (refs.length) {
                this.citations.set(reply, refs);
            }
            this.sources = [];
            this.search.choices = [];
            this.removed = false;
            this.selection = "";
            this.keywords = "";
            this.draft = "";
            this.note = model + (sources.length ? (refs.length ? " · " + refs.length + " 处引用，请核对原文" : " · 未匹配本轮引用") : " · 仅保留最近三轮");
        }
        catch (e) {
            if (!controller.signal.aborted) {
                this.note = e instanceof Error ? e.message : "提问失败";
            }
        }
        finally {
            if (this.active === controller) {
                this.active = undefined;
                this.partial = "";
                this.render();
            }
        }
    }
}
exports.Chat = Chat;
function registerChat(ctx, design) {
    const chat = new Chat(ctx, undefined, undefined, design);
    ctx.subscriptions.push(vscode.commands.registerCommand("llm-code-medic.health", async () => {
        const report = await chat.inspect();
        if (!report) {
            return;
        }
        const detail = report.ready ? (0, setup_1.providers)(ctx).map(p => p + " · " + (0, setup_1.describeHealth)(report, p)).join("\n") : report.reason;
        void vscode.window.showInformationMessage("Code Medic · 本地自检", { modal: true, detail });
        return report.ready;
    }));
    ctx.subscriptions.push(chat, vscode.window.registerWebviewViewProvider("medic.chat", chat), vscode.commands.registerTextEditorCommand("llm-code-medic.explain", editor => {
        void chat.attach(editor, true);
        void vscode.commands.executeCommand("medic.chat.focus");
    }));
}
function html(nonce, source, css, js) {
    return '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">' +
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src ' + source + '; script-src \'nonce-' + nonce + '\';">' +
        '<link href="' + css + '" rel="stylesheet"></head><body>' +
        '<header><select id="provider" aria-label="服务商"><option value="deepseek">DeepSeek</option><option value="gemini">Gemini</option></select>' +
        '<button id="clear">新对话</button></header>' +
        '<div class="engine"><small role="status" id="status"></small><button id="health" title="重新检查本机引擎与模型配置">自检</button></div>' +
        '<nav aria-label="修复流程"><button id="diagnose" title="只读定位，不执行测试">只读诊断</button><button id="fix" title="复现测试并验证修改">验证修复</button><button id="resume" title="重新打开待审补丁，不重复请求模型">继续审查</button></nav><details id="tools"><summary>离线示例与更多工具</summary><nav aria-label="仓库工具"><button id="sample">离线示例</button><button id="undo">撤销补丁</button><button id="challenge">测试盲区</button><button id="review">提交前审查</button><button id="report">审查报告</button></nav></details>' +
        '<main id="thread" role="log"></main>' +
        '<footer><div id="note" role="status"></div><section id="sources" hidden></section><details id="clip" hidden><summary id="label"></summary><pre id="code"></pre></details>' +
        '<div class="actions"><select id="mode" aria-label="任务类型"><option value="repo">问仓库</option><option value="edit">改代码</option><option value="local">本地定位</option><option value="chat">普通聊天</option></select><small id="phase"></small></div>' +
        '<small id="hints"></small><input id="keywords" maxlength="300" aria-label="本地检索词" placeholder="本地检索词（可选，如 delivery_fee）">' +
        '<textarea id="draft" aria-label="问题" rows="4" maxlength="3000" placeholder="询问代码或描述问题…"></textarea>' +
        '<details id="contract"><summary>修改验收 · 可选，仅本机</summary><small>每项为 [模块.函数, 参数数组, 预期值]。旧代码需至少一项不通过。</small>' +
        '<textarea id="checks" rows="3" maxlength="3000" aria-label="验收样例" placeholder=\'[[&quot;shop.fees.shipping_fee&quot;,[120,true],15]]\'></textarea></details>' +
        '<div class="actions"><button id="follow" hidden>接续上次</button><button id="lookup">检索仓库</button><button id="attach">＋ 选区</button><button id="remove" hidden>移除</button>' +
        '<button id="stop" hidden>停止</button><button id="ask">发送 ↵</button></div>' +
        '<small>Shift + Enter 换行 · 发送代码前需确认</small></footer>' +
        '<script nonce="' + nonce + '" src="' + js + '"></script></body></html>';
}
//# sourceMappingURL=chat.js.map