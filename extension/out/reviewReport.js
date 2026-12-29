"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.ReviewReports = void 0;
exports.draftSummary = draftSummary;
exports.blindSummary = blindSummary;
exports.comparisonSummary = comparisonSummary;
function draftSummary(review, result) {
    const d = result.draftOutcomes;
    if (!review.drafts.length) {
        return "";
    }
    if (!d) {
        throw new Error("缺少草稿对照结果，请检查引擎版本");
    }
    const count = review.drafts.reduce((n, b) => n + b.selected.length, 0);
    if (count !== d.assertions + d.others + d.both + d.skipped) {
        throw new Error("草稿对照数量不一致");
    }
    const outcome = d.assertions ? "存在仅旧版断言失败的草稿，请核对断言与目标缺陷。" :
        "草稿没有出现仅旧版断言失败的情况。能发现模拟改动，仍可能无法区分真实版本。" +
            (d.others || d.skipped ? "先核对运行异常和跳过原因。" : "请检查两版实现输出不同的输入范围，按需求补充样例。");
    return "### 临时回归草稿（未写入仓库）\n\n" + outcome +
        "\n\n草稿共 " + count + " 条，旧版断言失败 " + d.assertions + "，其他异常 " + d.others +
        "，均通过 " + d.both + "，涉及跳过 " + d.skipped + "。" +
        rows(review.drafts.map(b => location(b.filename) + " · 保留 " + b.selected.length + "/" + b.checks.length +
            " 条，发现本批 " + b.covered + "/" + b.total + " 处漏检改动")) +
        "\n\n### 合计（含临时草稿，盲区检查使用原暂存测试）\n\n";
}
const origins = { added: "新增定义", modified: "修改定义", unchanged: "定义未改", unknown: "来源不明" };
// Only accept relative file names with an optional line number. Keep dynamic rows in code blocks.
function location(value) {
    return /^(?:[\p{L}\p{N}_. -]+\/)*[\p{L}\p{N}_. -]+(?::\d+)?$/u.test(value)
        && !value.includes("..") ? value : "位置已隐藏";
}
function rows(items) {
    if (!items.length) {
        return "";
    }
    const lines = items.slice(0, 200).map(s => "    " + s);
    if (items.length > 200) {
        lines.push("    另有 " + (items.length - 200) + " 条未列出");
    }
    return "\n\n" + lines.join("\n");
}
function blindSummary(stage, probes, stopped = false) {
    const total = stage.locations.length;
    const caught = probes.filter(p => p.status === "CAUGHT").length;
    const missed = probes.filter(p => p.status === "SURVIVED").length;
    const notes = stage.notes.map(note => {
        const [file, reason] = note.split(" · ");
        return location(file) + " · " + (reason?.startsWith("删除") ? "已删除" : reason?.startsWith("测试") ?
            "测试或配置" : reason?.startsWith("未纳入") ? "快照范围外" : "没有可检查的新行");
    });
    return "暂存变化 " + stage.changed + " 个路径。" + (total ?
        (stopped ? "已停止。" : "") + "已检查 " + probes.length + "/" + total + " 处，未检查 " + (total - probes.length) +
            " 处。测试发现 " + caught + " 处，测试未发现 " + missed + " 处，无法判断 " + (probes.length - caught - missed) + " 处。" :
        "没有支持的条件，未运行测试。") +
        rows(stage.locations.map((site, i) => {
            const p = probes[i];
            const label = !p ? "未检查" : p.status === "SURVIVED" ? "测试未发现" : p.status === "CAUGHT" ? "测试发现" : "无法判断";
            return "#" + (i + 1) + " " + label + " · " + location(site);
        })) + (notes.length ? "\n\n其他路径" + rows(notes) : "") +
        "\n\n仅检查支持的变更条件。测试未发现差异时，请核对边界输入和预期结果。";
}
function comparisonSummary(scope, result) {
    const assertions = result.assertions ?? [], others = result.others ?? [];
    const defs = result.definitions ?? [];
    const failures = [...assertions, ...others].map(f => (origins[f.origin] ?? origins.unknown) + " · " + (f.kind === "assertion" ? "断言失败" : "其他异常") + " · " + location(f.site));
    return "固定暂存测试与配置。旧版断言失败、新版通过 " + assertions.length + " 项，其他旧版异常 " + others.length +
        " 项，两版均通过 " + result.both + " 项，涉及跳过 " + result.skipped + " 项，无法定位 " + (result.unmapped ?? 0) + " 项。" +
        rows([...scope.sources.map(s => "实现 · " + location(s)), ...scope.suite.map(s => "测试或配置 · " + location(s))]) +
        (failures.length ? "\n\n旧版失败位置" + rows(failures) : "") +
        "\n\n测试函数按定义归类，参数用例分开计数。共享夹具或辅助函数变化也可能影响结果。" +
        rows(defs.map(d => origins[d.origin] + " · " + location(d.path) + ":" + d.line + " · " +
            (/^[\p{L}\p{N}_.]+$/u.test(d.name) ? d.name : "名称已隐藏") + " · 断言失败 " + d.assertions +
            "，其他异常 " + d.others + "，均通过 " + d.both + "，跳过 " + d.skipped));
}
class ReviewReports {
    entries = new Map();
    clear(root) { this.entries.delete(root); }
    begin(root, scope, key) {
        let entry = this.entries.get(root);
        if (entry?.token !== scope.token) {
            entry = { token: scope.token, base: scope.base };
            this.entries.set(root, entry);
        }
        delete entry[key];
        return (body) => { entry[key] = new Date().toISOString() + "\n\n" + body; };
    }
    render(root, token) {
        const e = this.entries.get(root);
        if (!e || (!e.blind && !e.comparison)) {
            throw new Error("请先检查 Git 暂存改动或运行测试对照");
        }
        if (!token || e.token !== token) {
            throw new Error("基准或暂存内容已变化，请重新检查");
        }
        return ["# Code Medic 暂存审查报告", "基准 " + e.base + " · 快照 " + token,
            "仅含本次会话的暂存检查，忽略未暂存修改。结果不能证明修复正确。",
            "## 测试盲区", e.blind ?? "未运行或未完成。", "## 修复前后对照", e.comparison ?? "未运行或未完成。", ""].join("\n\n");
    }
}
exports.ReviewReports = ReviewReports;
//# sourceMappingURL=reviewReport.js.map