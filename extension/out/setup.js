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
exports.setupHint = exports.binding = exports.version = void 0;
exports.resolveEngine = resolveEngine;
exports.runtime = runtime;
exports.providers = providers;
exports.check = check;
exports.describeHealth = describeHealth;
const vscode = __importStar(require("vscode"));
const node_child_process_1 = require("node:child_process");
const node_fs_1 = require("node:fs");
const node_os_1 = require("node:os");
const path = __importStar(require("node:path"));
exports.version = "7.12";
exports.binding = path.join((0, node_os_1.homedir)(), ".llm-code-medic", "engine.json");
exports.setupHint = "请在可信的 Code Medic v" + exports.version + " 根目录使用 .venv 中的 Python 运行 -m src.doctor --bind";
function resolveEngine(raw) {
    const data = JSON.parse(raw);
    if (data?.version !== exports.version || typeof data.engine !== "string" || !path.isAbsolute(data.engine)) {
        throw new Error(exports.setupHint);
    }
    return data.engine;
}
function runtime(ctx) {
    let engine;
    // A production installation never uses the open repository as an executable engine.
    if (ctx.extensionMode !== undefined && ctx.extensionMode === vscode.ExtensionMode.Production) {
        try {
            engine = resolveEngine((0, node_fs_1.readFileSync)(exports.binding, "utf8"));
        }
        catch {
            throw new Error(exports.setupHint);
        }
    }
    else {
        engine = path.dirname(ctx.extensionPath);
    }
    const python = path.join(engine, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
    if (!(0, node_fs_1.existsSync)(python) || !(0, node_fs_1.existsSync)(path.join(engine, "src", "doctor.py"))) {
        throw new Error(exports.setupHint);
    }
    return { engine, python };
}
function providers(ctx) {
    return ctx.globalState?.get("medic.provider") === "gemini" ? ["gemini", "deepseek"] : ["deepseek", "gemini"];
}
async function check(ctx) {
    try {
        const { engine, python } = runtime(ctx);
        const raw = await new Promise((resolve, reject) => {
            (0, node_child_process_1.execFile)(python, ["-X", "utf8", "-m", "src.doctor"], { cwd: engine, windowsHide: true, timeout: 10000, maxBuffer: 8192 }, (error, stdout) => error ? reject(error) : resolve(stdout));
        });
        const report = JSON.parse(raw);
        if (report.version !== exports.version) {
            throw new Error();
        }
        if (!report.ready) {
            return { ready: false, providers: {}, reason: "需要 Python 3.12+，请检查依赖 " + report.missing.join(", ") };
        }
        return { ready: true, providers: report.providers, python: report.python };
    }
    catch {
        return { ready: false, reason: exports.setupHint, providers: {} };
    }
}
function describeHealth(report, provider) {
    if (!report.ready) {
        return report.reason ?? exports.setupHint;
    }
    const item = report.providers[provider];
    const status = item?.state === "configured" ? "已配置，未联网验证" : item?.state === "invalid" ? "配置异常" : "未配置密钥";
    return "Python " + report.python + " · " + (item?.model ?? provider) + " · " + status;
}
//# sourceMappingURL=setup.js.map