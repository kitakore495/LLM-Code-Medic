import * as vscode from "vscode";
import {register} from "./commands/fix";

export function activate(context: vscode.ExtensionContext) {
    register(context);
}
