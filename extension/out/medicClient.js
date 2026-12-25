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
exports.DiagnosticWorker = void 0;
exports.runtime = runtime;
exports.run = run;
const node_child_process_1 = require("node:child_process");
const path = __importStar(require("node:path"));
function runtime(ctx) {
    const engine = path.dirname(ctx.extensionPath);
    const python = path.join(engine, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
    return { engine, python };
}
function run(ctx, args, error, onStage) {
    const { engine, python } = runtime(ctx);
    return new Promise((resolve, reject) => {
        const proc = (0, node_child_process_1.spawn)(python, ["-X", "utf8", "-m", ["propose", "verify"].includes(args[0]) ? "src.edit" : "src.main", ...args, "--stdin"], {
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
        proc.stdin.end(error, "utf8");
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
        const { engine, python } = runtime(this.ctx);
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
    query(root, focus, error, budget, variant = "focused", refs) {
        if (this.pending) {
            return Promise.reject(new Error("诊断正在执行"));
        }
        clearTimeout(this.idle);
        if (!this.process) {
            this.start();
        }
        return new Promise((resolve, reject) => {
            this.pending = { resolve, reject, timer: setTimeout(() => this.stop("诊断超时"), 60000) };
            this.process.stdin.write(JSON.stringify({ root, focus, error, budget, variant, refs }) + "\n", "utf8");
        });
    }
}
exports.DiagnosticWorker = DiagnosticWorker;
//# sourceMappingURL=medicClient.js.map