import * as vscode from "vscode";
import {registerInline} from "./inline";
import {registerChat} from "./chat";
import {register} from "./commands/fix";

export function activate(context: vscode.ExtensionContext) {
    registerInline(context);
    const controller=register(context);
    registerChat(context,controller.design);
}
