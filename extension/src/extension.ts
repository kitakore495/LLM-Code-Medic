import * as vscode from "vscode";
import {registerSample} from "./sample";
import {check} from "./setup";
import {registerInline} from "./inline";
import {registerChat} from "./chat";
import {register} from "./commands/fix";

export function activate(context: vscode.ExtensionContext) {
    registerSample(context);
    registerInline(context);
    const controller=register(context);
    registerChat(context,controller.design);
    return {health:()=>check(context)};
}
