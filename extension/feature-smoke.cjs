// Run with a disposable examples/feature workspace and real extension host.
const vscode=require("vscode");
const assert=require("node:assert/strict");
const path=require("node:path");
const {register}=require("./out/commands/fix");
const {Chat}=require("./out/chat");

exports.run=async function(){
    const root=vscode.workspace.workspaceFolders[0].uri.fsPath;
    assert.equal(path.basename(root),"medic-smoke-feature");
    const ctx={extensionPath:__dirname,subscriptions:[]};
    let checked=false,amplified=false;
    let second=false,verify=false,apply=false,decisions=0;
    const view=register(ctx,{
        showInputBox:async opts=>{
            assert.equal(JSON.parse(opts.value).length,2);
            return opts.value;
        },
        showQuickPick:async()=>second?"replay-follow":"replay-feature",
        showWarningMessage:async(msg,opts)=>{
            if(msg.includes("验证并精简")){return "验证并精简";}
            if(msg.includes("检查测试盲区")){return "运行检查";}
            assert.ok(opts.detail.includes("shipping_fee"));
            return "生成预览";
        },
        showInformationMessage:async(msg,...buttons)=>{
            if(buttons.includes("生成回归测试")){return "生成回归测试";}
            if(buttons.includes("打开未保存草稿")){
                assert.ok(msg.includes("能发现 2/2"),msg);
                assert.ok(buttons[0].detail.includes("shipping_fee(120, True)"));
                amplified=true;
                return "打开未保存草稿";
            }
            if(msg.includes("检查 1/1 处") && msg.includes("测试未发现 0 处")){checked=true;}
            if(buttons.includes("运行验证")){return verify?"运行验证":"放弃";}
            if(buttons.includes("应用全部")){
                if(verify && !apply && buttons.includes("检查测试盲区")){return "检查测试盲区";}
                if(verify && !apply){
                    assert.ok(msg.includes("测试未发现 2 处"),msg);
                    console.log("MEDIC_PATCH_CHALLENGE_OK: two express branches survived");
                }
                decisions++;
                assert.ok(msg.includes("2 条验收样例通过"));
                return apply?"应用全部":"放弃";
            }
        },
        showErrorMessage:err=>assert.fail(err)
    },"medic-design-test");
    const chat=new Chat(ctx,undefined,undefined,view.design);
    const items=await Promise.all(["fees","receipt"].map(file=>
        vscode.workspace.openTextDocument(vscode.Uri.file(path.join(root,"shop",file+".py")))));
    const text=()=>items.map(d=>d.getText());
    const originals=text();
    try{
        const editor=await vscode.window.showTextDocument(items[0]);
        editor.selection=new vscode.Selection(1,0,1,items[0].lineAt(1).text.length);
        await vscode.commands.executeCommand("medic-design-test.challenge");
        assert.ok(checked,"standalone selection challenge failed");
        assert.deepEqual(text(),originals);
        console.log("MEDIC_SELECTION_CHALLENGE_OK: threshold covered, no writes");
        await chat.receive({type:"draft",text:"shipping_label shipping_fee 增加加急选项"});
        await chat.receive({type:"design"});
        assert.ok(chat.sources.length>=2,chat.note);
        await chat.receive({type:"discard"});
        await chat.receive({type:"design"});
        assert.equal(chat.sources.length,0);
        await chat.receive({type:"lookup",text:chat.draft});
        assert.ok(chat.sources.length>=2,chat.note);
        await chat.receive({type:"design"});
        assert.ok(chat.note.includes("未执行候选"),chat.note);
        assert.equal(decisions,0);
        assert.deepEqual(text(),originals);
        verify=true;
        await chat.receive({type:"design"});
        assert.ok(chat.note.includes("未写入"),chat.note);
        assert.equal(decisions,1);
        assert.ok(amplified,chat.note);
        const draft=vscode.window.activeTextEditor.document;
        assert.ok(draft.isUntitled && draft.getText().includes("shipping_label(60, True)"));
        await vscode.commands.executeCommand("workbench.action.revertAndCloseActiveEditor");
        console.log("MEDIC_AMPLIFY_OK: verified patch, untitled test draft, original unchanged");
        assert.deepEqual(text(),originals);
        apply=true;
        await chat.receive({type:"design"});
        assert.ok(chat.note.includes("已应用"),chat.note);
        assert.equal(decisions,2);
        assert.ok(text().every(s=>s.includes("express=False")));
        assert.equal(chat.sources.length,0);
        assert.equal(chat.follow.refs.length,2);
        await chat.receive({type:"draft",text:"再把加急价格改成 18"});
        await chat.receive({type:"follow"});
        assert.equal(chat.sources.length,0);
        assert.match(chat.note,/保存/);
        for(const doc of items){assert.ok(await doc.save());}
        await chat.receive({type:"follow"});
        assert.equal(chat.sources.length,2,chat.note);
        assert.ok(chat.sources.every(s=>s.text.includes("express=False")));
        assert.equal(chat.draft,"再把加急价格改成 18");
        const first=text();
        second=true;
        await chat.receive({type:"design"});
        assert.ok(chat.note.includes("已应用"),chat.note);
        assert.equal(decisions,3);
        assert.ok(text()[0].includes("return 18"));
        assert.equal(text()[1],first[1]);
        assert.equal(chat.follow.refs.length,1);
        await vscode.commands.executeCommand("medic-design-test.undo");
        for(const doc of items){assert.ok(await doc.save());}
        await chat.receive({type:"follow"});
        assert.equal(chat.sources.length,0);
        assert.match(chat.note,/撤销/);
        await chat.receive({type:"clear"});
        assert.equal(chat.follow,undefined);
        console.log("MEDIC_FOLLOW_OK: local preview remove dirty save refresh undo stale clear");
        assert.deepEqual(text(),first);
        console.log("MEDIC_TWO_ROUNDS_OK: 15 -> 18 -> undo to 15");
        console.log("MEDIC_FEATURE_OK: review decline verify discard apply undo");
    }finally{
        chat.dispose();
        for(const d of ctx.subscriptions)d.dispose();
    }
};
