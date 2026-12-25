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
    let verify=false,apply=false,decisions=0;
    const view=register(ctx,{
        showQuickPick:async()=>"replay-feature",
        showWarningMessage:async(msg,opts)=>{
            assert.ok(opts.detail.includes("shipping_fee"));
            return "生成预览";
        },
        showInformationMessage:async(msg,...buttons)=>{
            if(buttons.includes("运行验证")){return verify?"运行验证":"放弃";}
            if(buttons.includes("应用全部")){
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
        await chat.receive({type:"lookup",text:"shipping_label shipping_fee 增加加急选项"});
        assert.ok(chat.sources.length>=2,chat.note);
        await chat.receive({type:"design"});
        assert.ok(chat.note.includes("未执行候选"),chat.note);
        assert.equal(decisions,0);
        assert.deepEqual(text(),originals);
        verify=true;
        await chat.receive({type:"design"});
        assert.ok(chat.note.includes("未写入"),chat.note);
        assert.equal(decisions,1);
        assert.deepEqual(text(),originals);
        apply=true;
        await chat.receive({type:"design"});
        assert.ok(chat.note.includes("已应用"),chat.note);
        assert.equal(decisions,2);
        assert.ok(text().every(s=>s.includes("express=False")));
        await vscode.commands.executeCommand("medic-design-test.undo");
        assert.deepEqual(text(),originals);
        console.log("MEDIC_FEATURE_OK: review decline verify discard apply undo");
    }finally{
        chat.dispose();
        for(const d of ctx.subscriptions)d.dispose();
    }
};
