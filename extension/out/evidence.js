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
exports.EvidenceView = void 0;
exports.usageLabel = usageLabel;
const vscode = __importStar(require("vscode"));
const path = __importStar(require("node:path"));
const medicClient_1 = require("./medicClient");
function branch(title, icon, detail = "", children = []) {
    const item = new vscode.TreeItem(title, children.length ?
        vscode.TreeItemCollapsibleState.Expanded : vscode.TreeItemCollapsibleState.None);
    item.iconPath = new vscode.ThemeIcon(icon);
    item.description = detail;
    return { item, children };
}
const labels = {
    REGRESSION_PASSED: "仅回归通过，需求未验收", PROPOSED: "等待审查", LOCATED: "已完成定位", VERIFIED: "验证通过，待审查", REJECTED: "候选未通过",
    BUDGET: "预算不足，已停止", CANCELLED: "已取消", UNVERIFIED: "缺少验证证据", NEEDS_INPUT: "需要补充信息", ERROR: "执行失败"
};
function usageLabel(m) {
    const used = m.missing ? "已知 " + m.known + " Token · " + m.missing + " 轮用量未知" : "实际共 " + m.known + " Token";
    if (m.limit === null) {
        return used;
    }
    if (m.over) {
        return used + " · 超出软预算" + (m.missing ? "至少 " : " ") + (m.known - m.limit);
    }
    return used + (m.missing ? " · 软预算 " + m.limit : " · 剩余 " + (m.limit - m.known));
}
class EvidenceView {
    changes = new vscode.EventEmitter();
    onDidChangeTreeData = this.changes.event;
    nodes = [];
    shortcuts = [];
    actions(id, diagnosis, changes, pending, undo) {
        const link = (action, label, icon, root) => {
            const node = branch(label, icon, path.basename(root));
            node.item.tooltip = root;
            node.item.command = { command: id + "." + action, title: label };
            return node;
        };
        this.shortcuts = [];
        if (pending && changes) {
            const resume = link("resume", "继续审查 · " + changes.length + " 个文件", "diff", pending);
            this.shortcuts.push(resume, link("discard", "放弃待审补丁", "close", pending));
        }
        else {
            if (diagnosis) {
                this.shortcuts.push(link("continueFix", "用本次诊断修复", "tools", diagnosis));
            }
            if (undo) {
                this.shortcuts.push(link("undo", "撤销上次补丁", "discard", undo));
            }
        }
        this.changes.fire(undefined);
    }
    getTreeItem(node) { return node.item; }
    getChildren(node) { return node?.children ?? [...this.shortcuts, ...this.nodes]; }
    dispose() { this.changes.dispose(); }
    state(title) {
        this.nodes = [branch(title, "loading~spin")];
        this.changes.fire(undefined);
    }
    show(root, result) {
        const rows = [];
        const info = result.index;
        const status = branch(labels[result.status] ?? result.status, result.status === "VERIFIED" ? "pass" : result.status === "LOCATED" ? "search" : "warning", path.basename(root));
        status.item.tooltip = root;
        rows.push(status);
        if (result.baseline) {
            const counts = (test) => Object.values(test).filter(v => v === "failure").length;
            const before = counts(result.baseline.cases);
            const last = result.attempts?.at(-1);
            rows.push(branch("失败用例", "beaker", before + " → " + (last?.check ? counts(last.check.cases) : "末轮未验证")));
        }
        if (result.changes?.length) {
            rows.push(branch("补丁文件", "diff", String(result.changes.length), result.changes.map(c => branch(c.path, c.warnings.length ? "warning" : "file-code", c.warnings.join(" · ")))));
        }
        for (const d of result.decisions ?? []) {
            if (d.action === "locate") {
                continue;
            }
            rows.push(branch("Agent · " + d.reason, "compass", d.fixed === undefined ? "" : "恢复 " + d.fixed + " · 剩余 " + d.remaining + " · 回归 " + d.regressions));
        }
        if (result.meter) {
            const m = result.meter;
            rows.push(branch("费用参考", "info", (0, medicClient_1.costLabel)(result.cost)));
            rows.push(branch("修复用量", m.over || m.missing ? "warning" : "dashboard", usageLabel(m)));
        }
        if (result.reason) {
            rows.push(branch(result.reason, "info"));
        }
        if (info?.files !== undefined) {
            const perf = branch("代码索引", "database", info.files + " 个文件 · " + (info.functions ?? 0) + " 个函数 · 重建 " + info.reparsed);
            perf.item.tooltip = "更新 " + info.index_ms + " ms · 查询 " + info.search_ms + " ms · 语法降级 " + info.syntax_fallbacks;
            rows.push(perf);
            if (info.excluded) {
                rows.push(branch("已排除可能含密钥的文件", "shield", String(info.excluded)));
            }
        }
        if (result.code_chars !== undefined) {
            rows.push(branch("代码字符", "symbol-string", result.code_chars + " / " + result.budget));
        }
        const files = [];
        for (const hit of result.ranking ?? []) {
            const blocks = (result.evidence ?? []).filter(b => b.path === hit.path);
            const line = hit.line ?? blocks[0]?.start ?? 1;
            const uri = vscode.Uri.file(path.join(root, hit.path));
            const spans = blocks.map(b => {
                const child = branch("L" + b.start + "–" + b.end, "selection", b.start <= line && line <= b.end ? hit.match : "");
                child.item.command = { command: "vscode.open", title: "选中片段", arguments: [
                        uri, { selection: new vscode.Range(b.start - 1, 0, b.end, 0), preview: true }
                    ] };
                return child;
            });
            const node = branch(path.basename(hit.path), "file-code", "L" + line + " · " + hit.score.toFixed(3), spans);
            if (spans.length) {
                node.item.collapsibleState = vscode.TreeItemCollapsibleState.Collapsed;
            }
            const details = [hit.path, hit.match, hit.reason,
                blocks.length ? "片段 " + blocks.map(b => b.start + "–" + b.end).join(", ") : "未纳入上下文"];
            node.item.tooltip = details.filter(Boolean).join("\n");
            node.item.command = { command: "vscode.open", title: "查看源码", arguments: [
                    vscode.Uri.file(path.join(root, hit.path)),
                    { selection: new vscode.Range(line - 1, 0, line - 1, 0), preview: true }
                ] };
            files.push(node);
        }
        if (files.length) {
            rows.push(branch("定位依据", "references", String(files.length), files));
        }
        if (result.acceptance) {
            const { before, after } = result.acceptance;
            const checks = Object.keys(before).sort().map((key, i) => branch("样例 " + (i + 1), after[key] === "passed" ? "pass" : "error", before[key] + " → " + (after[key] ?? "缺失")));
            rows.push(branch("需求验收", "checklist", String(checks.length), checks));
        }
        for (const a of result.attempts ?? []) {
            const tests = [];
            const before = result.baseline?.cases ?? {};
            const after = a.check?.cases ?? {};
            if (a.check) {
                for (const k of new Set([...Object.keys(before), ...Object.keys(after)])) {
                    if (before[k] === after[k]) {
                        continue;
                    }
                    tests.push(branch(k.split("::").pop() ?? k, after[k] === "passed" ? "pass" : "error", (before[k] ?? "缺失") + " → " + (after[k] ?? "缺失")));
                }
            }
            if (a.delta) {
                for (const key of a.delta.remaining ?? []) {
                    tests.push(branch(key, "error", "仍失败"));
                }
                for (const key of a.delta.regressions ?? []) {
                    tests.push(branch(key, "warning", "新增回归"));
                }
            }
            if (a.additional_ranges?.length) {
                tests.push(branch("新增源码行", "diff-added", a.additional_ranges.join("、")));
            }
            if (a.reason) {
                tests.push(branch(a.reason, "info", a.rejection ? "未执行编辑" : ""));
            }
            if (a.repeat_check) {
                tests.push(branch(a.status === "VERIFIED" ? "复测通过" : "复测未通过", "beaker"));
            }
            const title = (a.provider === "local" ? "本地组合" : "第 " + a.round + " 轮 · " + (a.served || a.model || a.provider || "离线回放")) + " · " + (a.status ?? "");
            rows.push(branch(title, "beaker", a.usage?.total_tokens ? a.usage.total_tokens + " tokens" : "", tests));
        }
        for (const c of result.changes ?? []) {
            for (const warning of c.warnings) {
                rows.push(branch(warning, "warning", c.path));
            }
        }
        this.nodes = rows;
        this.changes.fire(undefined);
    }
    mark(text) {
        if (this.nodes.length) {
            this.nodes[0].item.label = text;
            this.changes.fire(undefined);
        }
    }
}
exports.EvidenceView = EvidenceView;
//# sourceMappingURL=evidence.js.map