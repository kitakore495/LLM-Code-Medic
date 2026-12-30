// Run with --extensionTestsPath on a disposable copy of examples/checkout.
const vscode = require("vscode");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const installed=vscode.version && vscode.extensions.getExtension("kitakore.llm-code-medic");
const {register} = require(installed?path.join(installed.extensionPath,"out","commands","fix"):"./out/commands/fix");
exports.run = async function() {
    const root = vscode.workspace.workspaceFolders[0].uri.fsPath;
    assert.equal(path.basename(root),"medic-smoke-checkout");
    if (vscode.version) {
        const extension = vscode.extensions.getExtension("kitakore.llm-code-medic");
        assert.ok(extension);
        await extension.activate();
        await vscode.commands.executeCommand("medic.chat.focus");
        await vscode.commands.executeCommand("medic.evidence.focus");
    }
    const items = ["rates","receipt"].map(n=>vscode.Uri.file(path.join(root,"shop",n+".py")));
    const originals = items.map(uri=>fs.readFileSync(uri.fsPath,"utf8"));
    const ctx={extensionPath:installed?installed.extensionPath:__dirname,subscriptions:[],
        extensionMode:installed?.extensionMode??(installed?vscode.ExtensionMode.Production:undefined)};
    let source="replay-feedback",pickCount=0,lastValue;
    let confirm="放弃", errors=[], interfere=false;
    let asked=false, changeTest=false;
    const view=register(ctx,{
        showInputBox:async opts=>{lastValue=opts.value;return opts.value===""?"delivery fee":"threshold";},
        showQuickPick:async opts=>{pickCount++;return opts.includes("replay")?source:"gemini";},
        showWarningMessage:async(msg,opts)=>{
            if(opts.detail){asked=true;assert.equal(opts.detail,"delivery fee");return undefined;}
            return "继续";
        },
        showInformationMessage:async(message,...actions)=>{
            if(changeTest && actions.length){
                fs.appendFileSync(path.join(root,"tests","test_delivery.py"),"\n# external edit\n");
            }
            if(interfere && actions.length){
                const edit=new vscode.WorkspaceEdit();
                edit.insert(items[1],new vscode.Position(0,0),"# local edit\n");
                assert.ok(await vscode.workspace.applyEdit(edit));
            }
            return confirm;
        },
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
    if(vscode.version){
        await vscode.commands.executeCommand(jump.command,...jump.arguments);
        const editor=vscode.window.activeTextEditor;
        assert.equal(editor.document.uri.fsPath,jump.arguments[0].fsPath);
        assert.equal(editor.selection.start.line,jump.arguments[1].selection.start.line);
    }
    await command("diagnose");
    assert.ok(view.getChildren().some(n=>n.item.description?.includes("重建 0")));
    await command("suggest");
    assert.ok(asked);
    assert.deepEqual(errors,[]);
    await command("symptom");
    assert.deepEqual(errors,[]);
    const results=view.getChildren().find(n=>n.item.label==="定位依据");
    const rate=results.children.find(n=>n.item.label==="rates.py");
    assert.ok(rate.item.tooltip.includes("delivery_fee"));
    const span=rate.children[0].item.command;
    if(vscode.version){
        await vscode.commands.executeCommand(span.command,...span.arguments);
        const editor=vscode.window.activeTextEditor;
        assert.ok(editor.document.getText(editor.selection).includes("def delivery_fee"));
        await vscode.commands.executeCommand("llm-code-medic.explain");
        await require("./chat-smoke.cjs").run(editor);
        await vscode.commands.executeCommand("medic.evidence.focus");
    }
    assert.ok(view.getChildren().some(n=>n.item.command?.command==="medic-test.continueFix"));
    confirm=undefined;
    await command("continueFix");
    assert.equal(lastValue,"delivery fee");
    assert.deepEqual(errors,[]);
    assert.ok(view.getChildren().some(n=>n.item.command?.command==="medic-test.resume"));
    const count=pickCount;
    confirm="放弃";
    await command("resume");
    assert.equal(pickCount,count);
    assert.ok(!view.getChildren().some(n=>n.item.command?.command==="medic-test.resume"));
    assert.deepEqual(await read(), originals);
    const attempts=view.getChildren().filter(n=>n.item.label.startsWith("第 "));
    assert.equal(attempts.length,2);
    assert.ok(attempts[0].item.label.includes("REJECTED"));
    assert.ok(attempts[1].item.label.includes("VERIFIED"));
    assert.ok(attempts[1].children.some(n=>n.item.label==="复测通过"));
    source="replay-combine";
    confirm="稍后审查";
    await command("fix");
    assert.deepEqual(await read(),originals);
    confirm="应用全部";
    await command("resume");
    assert.ok(view.getChildren().some(n=>n.item.command?.command==="medic-test.undo"));
    assert.deepEqual(errors,[]);
    assert.ok(view.getChildren().some(n=>n.item.label==="本地组合 · VERIFIED"));
    source="replay";
    assert.deepEqual(await read(),originals.map(s=>s.replace("> FREE_FROM",">= FREE_FROM")));
    await command("undo");
    assert.deepEqual(errors,[]);
    assert.deepEqual(await read(), originals);
    if(vscode.version){
        for(const uri of items){
            const doc=await vscode.workspace.openTextDocument(uri);
            if(doc.isDirty) assert.ok(await doc.save());
        }
        confirm="稍后审查";
        await command("fix");
        const tests=path.join(root,"tests","test_delivery.py");
        const saved=fs.readFileSync(tests);
        fs.appendFileSync(tests,"\n# stale pending\n");
        confirm="应用全部";
        await command("resume");
        assert.match(errors.pop(),/测试已改变/);
        assert.ok(!view.getChildren().some(n=>n.item.command?.command==="medic-test.resume"));
        assert.deepEqual(await read(),originals);
        fs.writeFileSync(tests,saved);
        console.log("MEDIC_PENDING_OK");
        changeTest=true;
        await command("fix");
        assert.equal(errors.length,1);
        assert.match(errors.pop(),/测试已改变/);
        assert.deepEqual(await read(),originals);
        console.log("MEDIC_STALE_TEST_OK");
        changeTest=false;
        interfere=true;
        await command("fix");
        assert.equal(errors.length,1);
        assert.match(errors[0],/文件已改变/);
        const [first,second]=await read();
        assert.equal(first,originals[0]);
        assert.equal(second.replace(/\r\n/g,"\n"),"# local edit\n"+originals[1].replace(/\r\n/g,"\n"));
        console.log("MEDIC_CONFLICT_OK");
    }
    for(const d of ctx.subscriptions)d.dispose();
    console.log("MEDIC_COMMANDS_OK: diagnose, decline online suggestions, symptom, select, cancel, apply, undo");
};
