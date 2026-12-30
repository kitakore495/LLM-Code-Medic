"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.DiagnosticWorker = exports.runtime = void 0;
exports.forecastLabel = forecastLabel;
exports.priceLabel = priceLabel;
exports.costLabel = costLabel;
exports.comparisonLabel = comparisonLabel;
exports.run = run;
const node_child_process_1 = require("node:child_process");
const setup_1 = require("./setup");
var setup_2 = require("./setup");
Object.defineProperty(exports, "runtime", { enumerable: true, get: function () { return setup_2.runtime; } });
function forecastLabel(f) {
    if (!f) {
        return "";
    }
    if (f.unavailable) {
        return "本地历史不可用，无法预测输出";
    }
    if (f.output == null) {
        return "相似记录 " + f.count + "/" + f.minimum + " · 暂无法预测输出";
    }
    return "本轮总量参考 " + f.total + " Token · 输出中位数 " + f.output + " · 历史最少 " + f.smallest + "、最多 " + f.largest + "（" + f.count + " 条，实际可超出）";
}
function money(range) {
    const clean = (x) => x.includes(".") ? x.replace(/0+$/, "").replace(/\.$/, "") : x;
    return range[0] === range[1] ? clean(range[0]) : range.map(clean).join("–");
}
function priceLabel(p) {
    if (!p) {
        return "模型价格未知，无法估费";
    }
    const preview = p.expected ? "本轮参考 " + money(p.expected) : "仅输入 " + money(p.input) + "，输出样本不足或未启用预测";
    return p.currency + " · " + preview + " · 预留对应 " + money(p.reserved) + "（按未命中缓存）";
}
function costLabel(cost) {
    if (!cost) {
        return "实际价格或计量信息不足，无法核算总费用";
    }
    const tier = cost.currency === "USD" ? "付费层参考，未核实免费额度" : "空闲至高峰时段";
    return "按用量折算 " + cost.currency + " " + money(cost.range) + " · " + tier + (cost.cache_unknown ? " · 缓存命中数未知" : "") + " · 非账单";
}
function comparisonLabel(c) {
    if (!c) {
        return "";
    }
    const items = [];
    const delta = c.forecast_delta;
    if (delta != null) {
        items.push(delta === 0 ? "实际与历史参考一致" : "实际比历史参考" + (delta > 0 ? "多 " : "少 ") + Math.abs(delta) + " Token");
    }
    if (c.reserve_delta != null && c.reserve_delta > 0) {
        items.push("超过本轮预留 " + c.reserve_delta + " Token");
    }
    if (c.at_output_limit) {
        items.push("达到输出上限，请检查补丁是否完整");
    }
    return items.join(" · ");
}
function run(ctx, args, error, onStage, approve) {
    const { engine, python } = (0, setup_1.runtime)(ctx);
    return new Promise((resolve, reject) => {
        const interactive = args.includes("--confirm-tokens");
        if (interactive && !approve) {
            reject(new Error("缺少预算确认回调"));
            return;
        }
        const proc = (0, node_child_process_1.spawn)(python, ["-X", "utf8", "-m", ["propose", "verify"].includes(args[0]) ? "src.edit" : args[0] === "replay" ? "src.replay" : args[0] === "challenge" ? "src.challenge" : args[0] === "reduce" ? "src.reduce" : args[0] === "amplify" ? "src.amplify" : "src.main", ...args, "--stdin"], {
            cwd: engine, windowsHide: true, timeout: onStage ? 330000 : 150000
        });
        let output = "", log = "";
        proc.stdout.setEncoding("utf8").on("data", chunk => output += chunk);
        let pending = "";
        proc.stderr.setEncoding("utf8").on("data", chunk => {
            pending += chunk;
            const parts = pending.split("\n");
            pending = parts.pop() ?? "";
            for (const line of parts) {
                try {
                    const event = JSON.parse(line);
                    if (interactive && event.quote && approve) {
                        const reply = (choice) => { if (proc.stdin.writable) {
                            proc.stdin.write(choice + "\n");
                        } };
                        approve(event.quote).then(reply, () => reply("cancel"));
                    }
                    if (onStage && typeof event.stage === "string" && Number.isInteger(event.round)) {
                        onStage(event.stage, event.round);
                    }
                }
                catch {
                    log = (log + line).slice(-600);
                }
            }
        });
        proc.on("error", reject);
        proc.stdin.on("error", reject);
        proc.on("close", () => {
            try {
                resolve(JSON.parse(output));
            }
            catch {
                reject(new Error(log.slice(-600) || "后端超时或未返回有效结果，请检查 .venv"));
            }
        });
        if (interactive) {
            proc.stdin.write(JSON.stringify(error) + "\n", "utf8");
        }
        else {
            proc.stdin.end(error, "utf8");
        }
    });
}
// A single in-flight query is guaranteed by the command controller.
// Only static diagnosis is persistent. Repair runs in a separate process.
class DiagnosticWorker {
    ctx;
    process;
    pending;
    idle;
    constructor(ctx) {
        this.ctx = ctx;
    }
    stop(message) {
        clearTimeout(this.idle);
        const old = this.process;
        this.process = undefined;
        old?.kill();
        const pending = this.pending;
        this.pending = undefined;
        if (pending) {
            clearTimeout(pending.timer);
            pending.reject(new Error(message));
        }
    }
    dispose() { this.stop("诊断已停止"); }
    start() {
        const { engine, python } = (0, setup_1.runtime)(this.ctx);
        const child = (0, node_child_process_1.spawn)(python, ["-X", "utf8", "-m", "src.diagnose_worker"], { cwd: engine, windowsHide: true });
        this.process = child;
        let buffer = "";
        const fail = (reason) => {
            if (this.process === child) {
                this.stop("只读诊断进程退出，请检查 .venv (" + reason + ")");
            }
        };
        child.on("error", fail);
        child.on("close", fail);
        child.stdin.on("error", fail);
        child.stdout.setEncoding("utf8").on("data", chunk => {
            if (child !== this.process || !this.pending) {
                return;
            }
            buffer += chunk;
            if (!buffer.includes("\n")) {
                return;
            }
            try {
                const data = JSON.parse(buffer);
                buffer = "";
                clearTimeout(this.pending.timer);
                this.pending.resolve(data);
                this.pending = undefined;
                this.idle = setTimeout(() => this.dispose(), 120000);
                this.idle.unref();
            }
            catch {
                this.stop("诊断输出无效");
            }
        });
        child.stderr.resume();
    }
    query(root, focus, error, budget, variant = "focused", refs, entry, hints) {
        if (this.pending) {
            return Promise.reject(new Error("诊断正在执行"));
        }
        clearTimeout(this.idle);
        if (!this.process) {
            this.start();
        }
        return new Promise((resolve, reject) => {
            this.pending = { resolve, reject, timer: setTimeout(() => this.stop("诊断超时"), 60000) };
            this.process.stdin.write(JSON.stringify({ root, focus, error, budget, variant, refs, entry, hints }) + "\n", "utf8");
        });
    }
}
exports.DiagnosticWorker = DiagnosticWorker;
//# sourceMappingURL=medicClient.js.map