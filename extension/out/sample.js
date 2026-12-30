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
exports.sampleCopy = sampleCopy;
exports.registerSample = registerSample;
const vscode = __importStar(require("vscode"));
const promises_1 = require("node:fs/promises");
const node_os_1 = require("node:os");
const path = __importStar(require("node:path"));
const setup_1 = require("./setup");
async function sampleCopy(engine) {
    const demo = await (0, promises_1.mkdtemp)(path.join((0, node_os_1.tmpdir)(), "medic-checkout-"));
    await (0, promises_1.mkdir)(path.join(demo, "shop"));
    await (0, promises_1.mkdir)(path.join(demo, "tests"));
    for (const name of ["shop/quote.py", "shop/rates.py", "shop/receipt.py", "tests/test_delivery.py"]) {
        await (0, promises_1.copyFile)(path.join(engine, "examples", "checkout", name), path.join(demo, name));
    }
    return demo;
}
function registerSample(ctx) {
    ctx.subscriptions.push(vscode.commands.registerCommand("llm-code-medic.sample", async () => {
        try {
            const { engine } = (0, setup_1.runtime)(ctx);
            const go = await vscode.window.showInformationMessage("在临时目录创建独立示例，不修改当前项目。新窗口中打开 Code Medic，点「验证修复」，输入 delivery_fee，选择 Agent · replay-feedback。无需密钥。", { modal: true }, "打开示例");
            if (go !== "打开示例") {
                return;
            }
            const folder = await sampleCopy(engine);
            await vscode.commands.executeCommand("vscode.openFolder", vscode.Uri.file(folder), true);
        }
        catch (e) {
            void vscode.window.showErrorMessage(String(e));
        }
    }));
}
//# sourceMappingURL=sample.js.map