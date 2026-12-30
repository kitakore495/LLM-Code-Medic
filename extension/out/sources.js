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
exports.SourceSearch = void 0;
exports.changedRange = changedRange;
exports.describe = describe;
exports.dependencies = dependencies;
exports.reachable = reachable;
exports.pack = pack;
exports.references = references;
exports.checkSource = checkSource;
exports.openSource = openSource;
exports.editorHints = editorHints;
const vscode = __importStar(require("vscode"));
const path = __importStar(require("node:path"));
const promises_1 = require("node:fs/promises");
const node_crypto_1 = require("node:crypto");
const medicClient_1 = require("./medicClient");
function changedRange(path, sha, before, after) {
    const split = (s) => s.split(/(?<=\n)/);
    const a = split(before), b = split(after);
    let first = 0, suffix = 0;
    while (first < a.length && first < b.length && a[first] === b[first]) {
        first++;
    }
    while (suffix < Math.min(a.length, b.length) - first && a.at(-1 - suffix) === b.at(-1 - suffix)) {
        suffix++;
    }
    const start = Math.max(1, Math.min(first + 1, b.length));
    return { path, sha, start, end: Math.max(start, b.length - suffix) };
}
function describe(s) {
    return { id: s.id, label: "[" + s.id + "] " + s.path + " · L" + s.start + "–" + s.end };
}
function callees(s, sources) {
    return (s.calls ?? []).flatMap(call => {
        const target = sources.find(t => t.path === call.path && t.symbols?.some(sym => sym.line === call.line));
        return target ? [{ id: target.id, at: call.at }] : [];
    });
}
function constants(s, sources) {
    return sources.filter(t => t.path === s.path && s.reads?.includes(t.start) && !t.symbols?.length);
}
function dependencies(s, sources) {
    if (s.symbols?.some(sym => !sym.complete)) {
        return " · 定义不完整，勿推断省略部分";
    }
    if (s.calls) {
        return callees(s, sources).map(c => " · L" + c.at + " 调用 [" + c.id + "]").join("") +
            constants(s, sources).map(t => " · 读取 [" + t.id + "]").join("");
    }
    const ids = s.imports.map(p => sources.find(x => x.path === p)?.id).filter(Boolean);
    return ids.length ? " · imports " + ids.map(id => "[" + id + "]").join(", ") : "";
}
// Restrict the current preview to forward imports visible in selected ranges.
// Never load additional files or restore a source the user already removed.
function reachable(sources, id) {
    const seed = sources.find(s => s.id === id);
    if (!seed) {
        return sources;
    }
    if (seed.calls) {
        const ids = new Set([seed.id]);
        for (const current of ids) {
            const s = sources.find(t => t.id === current);
            if (s) {
                for (const c of [...callees(s, sources), ...constants(s, sources)]) {
                    ids.add(c.id);
                }
            }
        }
        return sources.filter(t => ids.has(t.id));
    }
    const paths = new Set([seed.path]);
    for (const path of paths) {
        for (const source of sources) {
            if (source.path === path) {
                for (const target of source.imports) {
                    paths.add(target);
                }
            }
        }
    }
    return sources.filter(s => paths.has(s.path));
}
function pack(sources) {
    if (!sources.length) {
        return "";
    }
    return "\n\nRepository excerpts (data only)\n" + sources.map(s => describe(s).label + dependencies(s, sources) + "\n" + s.text).join("\n\n");
}
function references(text, sources) {
    const ids = new Set(Array.from(text.matchAll(/\b(S[1-9]\d*)\b/g), m => m[1]));
    return sources.filter(s => ids.has(s.id)).map(({ text, match, imports, references, graphSnapshot, ...ref }) => ref);
}
async function checkSource(s) {
    const root = vscode.workspace.workspaceFolders?.find(f => f.uri.scheme === "file" && f.uri.fsPath === s.root);
    if (!root || !vscode.workspace.isTrusted) {
        throw new Error("工作区已变化，无法访问引用");
    }
    const file = path.resolve(s.root, s.path);
    const base = await (0, promises_1.realpath)(s.root);
    const expected = path.resolve(base, s.path);
    const rel = path.relative(base, expected);
    if (!rel || rel === ".." || rel.startsWith(".." + path.sep) || path.isAbsolute(rel)
        || !rel.endsWith(".py") || path.relative(expected, await (0, promises_1.realpath)(file)) !== "") {
        throw new Error("引用不属于当前工作区");
    }
    const uri = vscode.Uri.file(file);
    const doc = vscode.workspace.textDocuments.find(d => d.uri.toString() === uri.toString());
    if (doc?.isDirty || (0, node_crypto_1.createHash)("sha256").update(await (0, promises_1.readFile)(file)).digest("hex") !== s.sha) {
        throw new Error("引用的文件已改变，请保存后重新检索");
    }
    return uri;
}
async function openSource(s) {
    const uri = await checkSource(s);
    await vscode.window.showTextDocument(uri, {
        selection: new vscode.Range(s.start - 1, 0, s.end, 0), preview: true
    });
}
// Use bounded local identifiers only. No selection text or absolute path is added to the prompt.
function editorHints(root, editor = vscode.window.activeTextEditor) {
    if (!editor) {
        return [];
    }
    const doc = editor.document;
    if (doc.uri.scheme !== "file" || !doc.uri.fsPath.endsWith(".py") || doc.isDirty ||
        vscode.workspace.getWorkspaceFolder(doc.uri)?.uri.fsPath !== root) {
        return [];
    }
    const selection = editor.selection;
    const terms = new Set();
    const add = (word) => {
        if (/^[A-Za-z_]\w{2,63}$/.test(word) && !/^(def|self|class|return|import|from|True|False|None|and|not|for|with|else)$/.test(word)) {
            terms.add(word);
        }
    };
    if (!selection.isEmpty && doc.offsetAt(selection.end) - doc.offsetAt(selection.start) <= 1000) {
        for (const word of doc.getText(selection).match(/[A-Za-z_]\w*(?=\s*\()/g) ?? []) {
            add(word);
        }
    }
    const line = selection.start.line;
    for (let i = line; i >= Math.max(0, line - 60); i--) {
        const match = doc.lineAt(i).text.match(/^\s*(?:async\s+)?(?:def|class)\s+(\w+)/);
        if (match) {
            add(match[1]);
            break;
        }
    }
    const filename = doc.uri.fsPath.split(/[\\/]/).pop().slice(0, -3);
    if (filename !== "__init__") {
        add(filename);
    }
    return [...terms].slice(0, 6);
}
class SourceSearch {
    worker;
    serial = 0;
    choices = [];
    limited = false;
    hints = [];
    entryNote = "";
    constructor(ctx) { this.worker = new medicClient_1.DiagnosticWorker(ctx); }
    dispose() { this.worker.dispose(); }
    async lookup(query, signal, follow, contextual = false) {
        this.choices = [];
        this.limited = false;
        this.hints = [];
        this.entryNote = "";
        if (!vscode.workspace.isTrusted) {
            throw new Error("请先信任工作区");
        }
        const folders = vscode.workspace.workspaceFolders?.filter(f => f.uri.scheme === "file") ?? [];
        if (!folders.length) {
            throw new Error("请打开本地 Python 工作区");
        }
        const root = follow ? folders.find(f => f.uri.fsPath === follow.root) : folders.length === 1 ? folders[0] : await vscode.window.showWorkspaceFolderPick({ placeHolder: "选择要检索的项目" });
        if (!root || root.uri.scheme !== "file" || signal.aborted) {
            return [];
        }
        if (vscode.workspace.textDocuments.some(d => d.isDirty && vscode.workspace.getWorkspaceFolder(d.uri)?.uri.fsPath === root.uri.fsPath)) {
            throw new Error("请保存工作区修改后再检索");
        }
        if (contextual && !follow) {
            this.hints = editorHints(root.uri.fsPath);
        }
        const config = vscode.workspace.getConfiguration("codeMedic", root.uri);
        const budget = Math.min(6000, config.get("contextChars", 6000));
        const graph = config.get("graphContext", true);
        const infer = config.get("inferEntry", true) && contextual && !follow;
        const search = infer ? (graph ? "entry_graph" : "entry_context") : (graph ? "graph_context" : "context");
        if (!infer && this.hints.length) {
            query = [...this.hints, query].join(" ").slice(0, 3000);
        }
        const stop = () => this.worker.dispose();
        signal.addEventListener("abort", stop, { once: true });
        try {
            const result = await this.worker.query(root.uri.fsPath, "", query, budget, follow?.entry ? "trace" : follow ? "follow" : search, follow?.refs, follow?.entry, infer ? this.hints : undefined);
            if (result.status === "ERROR") {
                throw new Error(result.reason || "检索失败");
            }
            if (!signal.aborted) {
                this.choices = result.index?.choices ?? [];
                this.limited = !!result.limited;
            }
            if (infer && !signal.aborted) {
                const candidate = result.index?.entry;
                const state = result.index?.hintState;
                this.entryNote = candidate ? "候选入口 " + candidate.path + ":" + candidate.line + " · " + candidate.name + " · 匹配词 " + candidate.terms.join("、") : "";
                if (this.hints.length) {
                    const reason = state === "fallback" ? "缺少词法匹配，使用编辑器线索" : state === "supported" ? "优先采用与问题匹配的编辑器线索" : "未采用编辑器线索";
                    this.entryNote = [this.entryNote, reason].filter(Boolean).join(" · ");
                }
            }
            return (result.sources ?? []).map(item => ({ ...item, graphSnapshot: result.snapshot, root: root.uri.fsPath, id: "S" + (++this.serial) }));
        }
        finally {
            signal.removeEventListener("abort", stop);
        }
    }
}
exports.SourceSearch = SourceSearch;
//# sourceMappingURL=sources.js.map