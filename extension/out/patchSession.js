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
exports.PatchSession = exports.hash = void 0;
const vscode = __importStar(require("vscode"));
const path = __importStar(require("node:path"));
const node_crypto_1 = require("node:crypto");
const promises_1 = require("node:fs/promises");
const medicClient_1 = require("./medicClient");
const hash = (text) => (0, node_crypto_1.createHash)("sha256").update(text, "utf8").digest("hex");
exports.hash = hash;
// Store only the last verified repair and one undo set, never write a patch to disk.
class PatchSession {
    ctx;
    scheme;
    previews;
    pending;
    applied;
    constructor(ctx, scheme, previews) {
        this.ctx = ctx;
        this.scheme = scheme;
        this.previews = previews;
    }
    get undoRoot() { return this.applied?.root; }
    folder(root) {
        const folder = vscode.workspace.workspaceFolders?.find(f => f.uri.fsPath === root && f.uri.scheme === "file");
        if (!vscode.workspace.isTrusted || !folder) {
            throw new Error("原项目已关闭或不受信任，请重新验证");
        }
        return folder;
    }
    async validate(root, result) {
        this.folder(root);
        const current = await (0, medicClient_1.run)(this.ctx, ["snapshot", root], "");
        if (!result.baseline?.snapshot || result.baseline.snapshot !== current.snapshot) {
            throw new Error("工作区代码或测试已改变，请重新验证");
        }
        const folder = this.folder(root);
        if (vscode.workspace.textDocuments.some(d => d.isDirty && vscode.workspace.getWorkspaceFolder(d.uri) === folder)) {
            throw new Error("文件已改变，请保存后重新验证");
        }
    }
    async preview(root, changes) {
        const items = [];
        const base = await (0, promises_1.realpath)(root);
        for (const change of changes) {
            const file = path.resolve(root, change.path);
            const rel = path.relative(base, await (0, promises_1.realpath)(file));
            if (rel === ".." || rel.startsWith(".." + path.sep) || path.isAbsolute(rel)) {
                throw new Error("路径超出工作区");
            }
            const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(file));
            if (doc.isDirty || (0, exports.hash)(doc.getText()) !== change.before ||
                (0, exports.hash)(await (0, promises_1.readFile)(file, "utf8")) !== change.before || (0, exports.hash)(change.text) !== change.after) {
                throw new Error("基线冲突或编码不兼容，已停止");
            }
            items.push({ doc, old: doc.getText(), version: doc.version, change });
        }
        for (const { change, doc } of items) {
            const preview = vscode.Uri.from({ scheme: this.scheme, path: "/" + (0, node_crypto_1.randomUUID)() + "/" + change.path });
            this.previews.set(preview.toString(), change.text);
            try {
                await vscode.commands.executeCommand("vscode.diff", doc.uri, preview, "Code Medic · " + change.path, { preview: false });
            }
            catch (e) {
                this.previews.delete(preview.toString());
                throw e;
            }
        }
        return items;
    }
    async commit(root, items, result) {
        await this.validate(root, result);
        for (const { doc, change } of items) {
            if ((0, exports.hash)(await (0, promises_1.readFile)(doc.uri.fsPath, "utf8")) !== change.before) {
                throw new Error("磁盘内容已改变，停止应用");
            }
        }
        await this.write({ root, items }, false);
        this.pending = undefined;
    }
    async undo() {
        if (!this.applied) {
            throw new Error("本次会话没有可撤销的补丁");
        }
        await this.write(this.applied, true);
    }
    async write(set, reverse) {
        this.folder(set.root);
        const edit = new vscode.WorkspaceEdit();
        for (const { doc, change, old, version, savedVersion } of set.items) {
            if (doc.isClosed || doc.version !== (reverse ? savedVersion : version) ||
                (0, exports.hash)(doc.getText()) !== (reverse ? change.after : change.before)) {
                throw new Error("文件已改变或关闭，为保护新编辑已停止");
            }
            const range = new vscode.Range(doc.positionAt(0), doc.positionAt(doc.getText().length));
            edit.replace(doc.uri, range, reverse ? old : change.text);
        }
        if (!await vscode.workspace.applyEdit(edit)) {
            throw new Error("编辑未完成，请核对编辑器状态");
        }
        this.applied = undefined;
        for (const item of set.items) {
            item.savedVersion = item.doc.version;
            if ((0, exports.hash)(item.doc.getText()) !== (reverse ? item.change.before : item.change.after)) {
                throw new Error("编辑内容与预期不符，请使用编辑器撤销并检查差异");
            }
        }
        if (!reverse) {
            this.applied = set;
        }
    }
}
exports.PatchSession = PatchSession;
//# sourceMappingURL=patchSession.js.map