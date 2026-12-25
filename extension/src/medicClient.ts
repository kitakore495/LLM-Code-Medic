import {spawn} from "node:child_process";
import * as path from "node:path";
import * as vscode from "vscode";

export interface Change {
    path: string; before: string; after: string; text: string; warnings: string[];
}
export interface Check { cases: Record<string, string>; }
export interface Result {
    status: string; reason?: string; changes?: Change[]; baseline?: Check;
    code_chars?: number;
    attempts?: {
        provider: string; served?: string; model?: string; elapsed_ms?: number;
        usage?: {total_tokens?: number}; check?: Check;
    }[];
    ranking?: {path: string; reason: string; score: number; definition: boolean}[];
    evidence?: {path: string; start: number; end: number}[];
}
export function run(ctx: vscode.ExtensionContext, args: string[], error: string): Promise<Result> {
    const engine = path.dirname(ctx.extensionPath);
    const python = path.join(engine, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
    return new Promise((resolve, reject) => {
        const proc = spawn(python, ["-X","utf8","-m","src.main", ...args, "--stdin"], {
            cwd: engine, windowsHide: true, timeout: 150000
        });
        let output = "", log = "";
        proc.stdout.setEncoding("utf8").on("data", chunk => output += chunk);
        proc.stderr.setEncoding("utf8").on("data", chunk => log += chunk);
        proc.on("error", reject);
        proc.stdin.on("error", reject);
        proc.on("close", () => {
            try {resolve(JSON.parse(output));}
            catch {reject(new Error(log.slice(-600) || "后端超时或未返回有效结果，请检查 .venv"));}
        });
        proc.stdin.end(error, "utf8");
    });
}
