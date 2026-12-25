import * as vscode from "vscode";
import {registerChat} from "./chat";
import {register} from "./commands/fix";

export function activate(context: vscode.ExtensionContext) {
    const controller=register(context);
    registerChat(context,controller.design);
}
