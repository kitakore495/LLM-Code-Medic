// Run with --extensionTestsPath on a disposable copy of examples/checkout.
const vscode = require("vscode");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {register} = require("./out/commands/fix");
exports.run = async function() {
    const root = vscode.workspace.workspaceFolders[0].uri.fsPath;
    assert.equal(path.basename(root),"medic-smoke-checkout");
    const items = ["rates","receipt"].map(n=>vscode.Uri.file(path.join(root,"shop",n+".py")));
    const originals = items.map(uri=>fs.readFileSync(uri.fsPath,"utf8"));
    const ctx={extensionPath:__dirname,subscriptions:[]};
    let confirm="放弃", errors=[];
    const view=register(ctx,{
        showInputBox:async()=>"threshold",
        showQuickPick:async()=>"replay",
        showWarningMessage:async()=>"继续",
        showInformationMessage:async()=>confirm,
        showErrorMessage:(err)=>errors.push(err)
    },"medic-test");
    const command = action=>vscode.commands.executeCommand("medic-test."+action,items[0]);
    const read = async()=>Promise.all(items.map(async uri=>(await vscode.workspace.openTextDocument(uri)).getText()));
    await command("diagnose");
    assert.deepEqual(errors,[]);
    const group=view.getChildren().find(n=>n.item.label==="定位依据");
    assert.ok(group && group.children.length);
    const jump=group.children[0].item.command;
    assert.equal(jump.command,"vscode.open");
    assert.ok(jump.arguments[1].selection.start.line>=0);
    await command("diagnose");
    assert.ok(view.getChildren().some(n=>n.item.description?.includes("重建 0")));
    await command("fix");
    assert.deepEqual(errors,[]);
    assert.deepEqual(await read(), originals);
    confirm="应用全部";
    await command("fix");
    assert.deepEqual(errors,[]);
    assert.deepEqual(await read(),originals.map(s=>s.replace("> FREE_FROM",">= FREE_FROM")));
    await command("undo");
    assert.deepEqual(errors,[]);
    assert.deepEqual(await read(), originals);
    for(const d of ctx.subscriptions)d.dispose();
    console.log("MEDIC_COMMANDS_OK: diagnose, cancel, apply, undo");
};
