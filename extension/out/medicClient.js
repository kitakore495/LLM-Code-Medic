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
exports.run = run;
const node_child_process_1 = require("node:child_process");
const path = __importStar(require("node:path"));
function run(ctx, args, error) {
    const engine = path.dirname(ctx.extensionPath);
    const python = path.join(engine, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
    return new Promise((resolve, reject) => {
        const proc = (0, node_child_process_1.spawn)(python, ["-X", "utf8", "-m", "src.main", ...args, "--stdin"], {
            cwd: engine, windowsHide: true, timeout: 150000
        });
        let output = "", log = "";
        proc.stdout.setEncoding("utf8").on("data", chunk => output += chunk);
        proc.stderr.setEncoding("utf8").on("data", chunk => log += chunk);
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
//# sourceMappingURL=medicClient.js.map