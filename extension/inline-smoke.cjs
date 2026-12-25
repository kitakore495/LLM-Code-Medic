const vscode=require("vscode");
const assert=require("node:assert/strict");
const path=require("node:path");
const {registerInline}=require("./out/inline");
const {localTail}=require("./out/localTail");

exports.run=async()=>{
    const root=vscode.workspace.workspaceFolders[0].uri.fsPath;
    assert.equal(path.basename(root),"medic-smoke-feature");
    const ctx={subscriptions:[]};
    const doc=await vscode.workspace.openTextDocument(vscode.Uri.file(path.join(root,"shop","fees.py")));
    const editor=await vscode.window.showTextDocument(doc);
    const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
    let requests=0,approve=false,slow=false;
    const api=registerInline(ctx,async(payload,signal)=>{
        requests++;
        assert.equal(payload.provider,"deepseek");
        assert.ok(payload.prefix.endsWith("    total = "));
        if(slow){
            await editor.edit(edit=>edit.insert(editor.selection.active,"9"));
            await sleep(80);
            assert.ok(signal.aborted);
        }
        return "17";
    },{
        showQuickPick:async()=>"deepseek",
        showWarningMessage:async(_,opts)=>{assert.ok(opts.detail.includes("▏"));return approve?"发送一次":undefined;},
        showInformationMessage:s=>assert.match(s,/10 次/),
        showErrorMessage:s=>assert.fail(s)
    },"medic-inline-test");
    const set=async text=>{
        await editor.edit(edit=>edit.replace(new vscode.Range(0,0,doc.lineCount,0),text));
        const p=doc.lineAt(doc.lineCount-1).range.end;
        editor.selection=new vscode.Selection(p,p);
        await sleep(350);
    };
    const suggest=async(cancel=false)=>api.provider.provideInlineCompletionItems(doc,editor.selection.active,
        {triggerKind:vscode.InlineCompletionTriggerKind.Invoke},{isCancellationRequested:cancel});
    const commit=async()=>{
        await vscode.commands.executeCommand("editor.action.inlineSuggest.trigger");
        await sleep(550);
        await vscode.commands.executeCommand("editor.action.inlineSuggest.commit");
        await sleep(150);
    };
    try{
        assert.equal(localTail(["if a:","    return 12","    return 42","if a:","    retu"],4),"rn 12");
        assert.equal(localTail(["password='demo'","pass"],1),"");
        assert.equal(localTail(["return 1","return 2","retu"],2,true,true),"");
        await set("def a():\n    return 42\n\ndef b():\n    return 42\n\ndef c():\n    retu");
        assert.equal((await suggest())[0].insertText,"rn 42");
        assert.deepEqual(await suggest(true),[]);
        const source=new vscode.CancellationTokenSource();
        const auto=()=>api.provider.provideInlineCompletionItems(doc,editor.selection.active,
            {triggerKind:vscode.InlineCompletionTriggerKind.Automatic},source.token);
        const pending=auto(),latest=auto();
        assert.deepEqual(await pending,[]);
        assert.equal((await latest)[0].insertText,"rn 42");
        const interrupted=auto();
        source.cancel();
        assert.deepEqual(await interrupted,[]);
        source.dispose();
        console.log("MEDIC_INLINE_DEBOUNCE_OK");
        await commit();
        assert.ok(doc.getText().endsWith("return 42"),"local commit failed");
        console.log("MEDIC_INLINE_LOCAL_OK");
        await set("def f():\n    total = ");
        await api.online();
        assert.equal(requests,0);
        approve=true;
        await api.online();
        await api.online();
        assert.equal(requests,1);
        assert.equal((await suggest())[0].insertText,"17");
        await commit();
        assert.ok(doc.getText().endsWith("total = 17"),"online commit failed");
        console.log("MEDIC_INLINE_CACHE_OK");
        await set("def g():\n    total = ");
        slow=true;
        await api.online();
        assert.equal(requests,2);
        assert.ok(doc.getText().endsWith("total = 9"));
        assert.deepEqual(await suggest(),[]);
        console.log("MEDIC_INLINE_STALE_OK");
        slow=false;
        for(let i=0;i<9;i++){
            await set("def cap"+i+"():\n    total = ");
            await api.online();
        }
        assert.equal(requests,10);
        console.log("MEDIC_INLINE_CAP_OK");
    }finally{ctx.subscriptions.forEach(d=>d.dispose());}
};
