"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.activate = activate;
const fix_1 = require("./commands/fix");
function activate(context) {
    (0, fix_1.register)(context);
}
//# sourceMappingURL=extension.js.map