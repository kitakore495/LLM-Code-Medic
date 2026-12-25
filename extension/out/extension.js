"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.activate = activate;
const inline_1 = require("./inline");
const chat_1 = require("./chat");
const fix_1 = require("./commands/fix");
function activate(context) {
    (0, inline_1.registerInline)(context);
    const controller = (0, fix_1.register)(context);
    (0, chat_1.registerChat)(context, controller.design);
}
//# sourceMappingURL=extension.js.map