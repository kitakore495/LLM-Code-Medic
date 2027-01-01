// Run in a disposable extension host after installing the VSIX with an engine bound.
const assert=require("node:assert/strict");
const path=require("node:path");
const vscode=require("vscode");

exports.run=async()=>{
    const extension=vscode.extensions.getExtension("kitakore.llm-code-medic");
    assert.equal(extension?.packageJSON.version,"10.8.0");
    const api=await extension.activate();
    const location=path.join(extension.extensionPath,"out");
    const {comparisonLabel}=require(path.join(location,"medicClient"));
    assert.match(comparisonLabel({forecast_delta:42,at_output_limit:true}),/多 42 Token.*达到输出上限/);
    assert.equal(comparisonLabel({forecast_delta:null,reserve_delta:-10}),"");
    console.log("MEDIC_COMPARISON_OK");
    const {usageLabel}=require(path.join(location,"evidence"));
    assert.match(usageLabel({known:3200,limit:3000,missing:0,over:true}),/超出软预算 200/);
    assert.doesNotMatch(usageLabel({known:120,limit:3000,missing:1,over:null}),/剩余/);
    console.log("MEDIC_METER_INSTALLED_OK");
    const {resolveEngine,providers}=require(path.join(location,"setup"));
    assert.throws(()=>resolveEngine('{"version":"10.8","engine":".."}'));
    assert.throws(()=>resolveEngine('{"version":"6.9","engine":"."}'));
    assert.equal(providers({globalState:{get:()=>"gemini"}})[0],"gemini");
    const status=await api.health();
    assert.ok(status.ready,status.reason);
    const {sampleCopy}=require(path.join(location,"sample"));
    const {runtime}=require(path.join(location,"setup"));
    const sample=await sampleCopy(runtime({extensionPath:extension.extensionPath,extensionMode:vscode.ExtensionMode.Production}).engine);
    assert.deepEqual(require("node:fs").readdirSync(sample).sort(),["shop","tests"]);
    for(const name of ["resume","discard","continueFix","sample"]){
        assert.ok((await vscode.commands.getCommands()).includes("llm-code-medic."+name));
    }
    console.log("MEDIC_WORKSPACE_OK");
    assert.deepEqual(Object.keys(status.providers).sort(),["deepseek","gemini"]);
    const root=vscode.workspace.workspaceFolders[0].uri.fsPath;
    assert.equal(path.basename(root),"medic-smoke-feature");
    const {DiagnosticWorker}=require(path.join(location,"medicClient"));
    const {run}=require(path.join(location,"medicClient"));
    const client={extensionPath:extension.extensionPath,extensionMode:vscode.ExtensionMode.Production};
    const worker=new DiagnosticWorker({extensionPath:extension.extensionPath,extensionMode:vscode.ExtensionMode.Production});
    try{
        const {Chat}=require(path.join(location,"chat"));
        const requests=[],edits=[];
        const chat=new Chat(client,async(_,request,_signal,delta)=>{
            requests.push(request);delta("ok");return "mock";
        },async()=>true,async(task,sources)=>{edits.push({task,sources});return "preview";});
        try{
            const editor=await vscode.window.showTextDocument(vscode.Uri.file(path.join(root,"shop","fees.py")));
            editor.selection=new vscode.Selection(0,0,0,25);
            const task=text=>chat.receive({type:"task",text});
            const mode=value=>chat.receive({type:"mode",value});
            await task("解释运费");
            assert.ok(chat.search.hints.includes("shipping_fee"));
            assert.match(chat.search.entryNote,/使用编辑器线索/);
            assert.ok(chat.sources.some(s=>s.path==="shop/fees.py"),chat.note);
            assert.equal(requests.length,0);
            await task("换一个问题");
            assert.equal(requests.length,0);
            await task("换一个问题");
            assert.equal(requests.length,1);
            await mode("local");
            await task("定位运费");await task("定位运费");
            assert.equal(requests.length,1);
            await mode("edit");
            await task("调整免邮门槛");
            assert.equal(edits.length,0);
            await task("调整免邮门槛");
            assert.equal(edits.length,1);
            assert.ok(edits[0].sources.some(s=>s.path==="shop/fees.py"));
            await chat.receive({type:"discard"});
            await task("调整免邮门槛");
            assert.equal(chat.sources.length,0);
            await mode("chat");
            await task("普通问题");
            assert.equal(requests.at(-1).messages.at(-1).content,"普通问题");
            await mode("local");
            await chat.receive({type:"keywords",text:"shipping_label shipping_fee"});
            await task("查找运费调用关系");
            const caller=chat.sources.find(s=>s.path==="shop/receipt.py");
            const index=caller.references.findIndex(r=>r.kind==="definition" && r.path==="shop/fees.py");
            assert.ok(index>=0);
            const target=chat.sources.find(s=>s.path==="shop/fees.py");
            const back=target.references.findIndex(r=>r.kind==="caller" && r.path===caller.path);
            assert.ok(back>=0);
            await chat.receive({type:"binding",id:target.id,index:back});
            assert.equal(path.basename(vscode.window.activeTextEditor.document.uri.fsPath),"receipt.py");
            await chat.receive({type:"binding",id:caller.id,index});
            assert.equal(path.basename(vscode.window.activeTextEditor.document.uri.fsPath),"fees.py");
            assert.equal(requests.length,2);
            const disk=require("node:fs");
            const extra=path.join(root,"binding_change.py");
            disk.writeFileSync(extra,"pass",{flag:"wx"});
            try{
                await chat.receive({type:"binding",id:target.id,index:back});
                assert.match(chat.note,/已过期/);
                assert.equal(path.basename(vscode.window.activeTextEditor.document.uri.fsPath),"fees.py");
            }finally{disk.unlinkSync(extra);}
            console.log("MEDIC_BINDINGS_INSTALLED_OK");
            console.log("MEDIC_TASK_INSTALLED_OK");
        }finally{chat.dispose();}
        const checkout=path.join(root,"..","budget-sample");
        require("node:fs").cpSync(path.resolve(__dirname,"../examples/checkout"),checkout,{recursive:true,errorOnExist:true,force:false});
        const agent=await run(client,["repair",checkout,"--agent","--trusted","--replay",path.join(checkout,"retry.json")],"threshold");
        assert.equal(agent.status,"VERIFIED");
        assert.equal(agent.decisions[1].action,"retry");
        assert.ok(agent.attempts[1].ranges.length);
        assert.deepEqual(agent.attempts[1].additional_ranges,[]);
        const replayDisk=require("node:fs");
        const attempts=JSON.parse(replayDisk.readFileSync(path.join(checkout,"retry.json"),"utf8"));
        attempts[0].edits[0].new=attempts[0].edits[0].old;
        const correction=path.join(checkout,"noop.json");
        replayDisk.writeFileSync(correction,JSON.stringify(attempts));
        const corrected=await run(client,["repair",checkout,"--agent","--correct-noop","--trusted","--replay",correction],"threshold");
        assert.equal(corrected.decisions[1].action,"correct");
        assert.equal(corrected.status,"VERIFIED");
        assert.equal(corrected.attempts[0].rejection,"unchanged");
        assert.equal(corrected.attempts[0].check,undefined);
        console.log("MEDIC_AGENT_INSTALLED_OK");
        const budgetResult=await run(client,["repair",checkout,"--provider","gemini","--trusted","--usage-history","--confirm-tokens","--focus","shop/rates.py"],
            "threshold",undefined,async q=>{
                console.log("MEDIC_BUDGET_QUOTE",JSON.stringify(q));
                return "cancel";
            });
        assert.equal(budgetResult.status,"CANCELLED");
        assert.ok((await vscode.commands.getCommands()).includes("llm-code-medic.clearUsage"));
        const {forecastLabel}=require(path.join(location,"medicClient"));
        assert.ok(budgetResult.attempts[0].estimate.forecast);
        assert.match(forecastLabel({count:5,minimum:5,smallest:60,largest:500,output:123,total:423}),/总量参考 423/);
        const {priceLabel,costLabel}=require(path.join(location,"medicClient"));
        const price=budgetResult.attempts[0].estimate.price;
        if(budgetResult.attempts[0].estimate.model==="gemini-3.5-flash-lite"){
            assert.match(priceLabel(price),/USD/);
            assert.match(priceLabel(price),/预留对应/);
        }
        assert.match(costLabel(null),/无法核算/);
        console.log("MEDIC_PRICE_OK");
        console.log("MEDIC_FORECAST_OK");
        assert.ok(budgetResult.attempts[0].estimate.input>0);
        const limit=budgetResult.attempts[0].estimate.reserved-120;
        const packed=await run(client,["repair",checkout,"--provider","gemini","--trusted","--confirm-tokens",
            "--token-budget",String(limit),"--focus","shop/rates.py"],"threshold",undefined,async q=>q.can_fit?"fit":"cancel");
        assert.equal(packed.status,"CANCELLED");
        const quote=packed.attempts[0].estimate;
        assert.ok(quote.reserved<=limit && quote.packed.before>limit && quote.packed.paths.length);
        console.log("MEDIC_PACKING_INSTALLED_OK",JSON.stringify(quote));
        const split=await run(client,["repair",checkout,"--provider","gemini","--trusted","--confirm-tokens",
            "--attempts","2","--reserve-retry","--token-budget","5000","--focus","shop/rates.py"],
            "threshold",undefined,async q=>q.held?"release":"cancel");
        assert.equal(split.status,"CANCELLED");
        assert.equal(split.attempts[0].estimate.allowance,5000);
        console.log("MEDIC_RESERVE_INSTALLED_OK");
        console.log("MEDIC_BUDGET_INSTALLED_OK");
        assert.ok((await vscode.commands.getCommands()).includes("llm-code-medic.reduce"));
        require("node:fs").writeFileSync(path.join(root,"sample_reduce.py"),
            "def first(x): return x[0]\ndef check(x):\n    if '!' in x: raise ValueError()\n",{flag:"wx"});
        const reduced=await run(client,["reduce",root,"--trusted"],JSON.stringify({
            path:"sample_reduce.py",name:"check",inputJson:'"abc!xyz"'}));
        assert.equal(reduced.reduction.valueJson,'"!"');
        assert.equal(reduced.reduction.status,"minimal");
        assert.ok((await vscode.commands.getCommands()).includes("llm-code-medic.relation"));
        const pair=await run(client,["reduce",root,"--trusted"],JSON.stringify({
            path:"sample_reduce.py",name:"first",inputJson:'[4,1,3]',relation:"reverse"}));
        assert.equal(pair.reduction.valueJson,"[1, 3]");
        assert.equal(pair.reduction.otherJson,"[3, 1]");
        assert.ok((await vscode.commands.getCommands()).includes("llm-code-medic.staged"));
        const io=require("node:fs");
        const gitRoot=io.mkdtempSync(path.join(require("node:os").tmpdir(),"medic-index-"));
        const gitEnv=Object.fromEntries(Object.entries(process.env).filter(([key])=>!key.toUpperCase().startsWith("GIT_")));
        const git=(...args)=>require("node:child_process").execFileSync("git",["-C",gitRoot,...args],{env:gitEnv});
        git("init","-q");
        io.writeFileSync(path.join(gitRoot,"sample.py"),"def fee(x): return x >= 100\n"+"limit = 5 >= 0\n".repeat(4));
        io.writeFileSync(path.join(gitRoot,"test_sample.py"),"from sample import fee\ndef test_threshold(): assert fee(100)");
        git("add","sample.py","test_sample.py");
        io.writeFileSync(path.join(gitRoot,"sample.py"),"broken!");
        const staged=(payload)=>run(client,["challenge",gitRoot,"--trusted"],JSON.stringify({staged:true,...payload}));
        const preview=await staged({preview:true});
        assert.equal(preview.stage.locations.length,5);
        const tail=await staged({token:preview.stage.token,planId:preview.planId,offset:4});
        assert.equal(tail.probes[0].line,5);
        console.log("MEDIC_BATCH_INSTALLED_OK");
        assert.equal((await staged({token:preview.stage.token})).probes[0].status,"CAUGHT");
        assert.ok((await vscode.commands.getCommands()).includes("llm-code-medic.replay"));
        git("-c","user.name=Fixture","-c","user.email=test@example.org","-c","commit.gpgsign=false","commit","-qm","before");
        io.writeFileSync(path.join(gitRoot,"sample.py"),"def fee(x): return x >= 99\n");
        io.writeFileSync(path.join(gitRoot,"test_sample.py"),"from sample import fee\ndef test_boundary(): assert fee(99)");
        git("add","sample.py","test_sample.py");
        const replay=(data)=>run(client,["replay",gitRoot,"--trusted"],JSON.stringify(data));
        const scope=await replay({preview:true});
        const compared=await replay({token:scope.replay.token});
        assert.equal(compared.assertions[0].site,"test_sample.py:2");
        assert.equal(compared.assertions[0].origin,"added");
        assert.equal(compared.definitions[0].name,"test_boundary");
        assert.equal(compared.definitions[0].line,2);
        assert.ok((await vscode.commands.getCommands()).includes("llm-code-medic.report"));
        const state=await replay({identity:true});
        assert.equal(state.reviewed,scope.replay.token);
        assert.equal(state.status,"SNAPSHOT");
        assert.ok((await vscode.commands.getCommands()).includes("llm-code-medic.review"));
        const overlay=await replay({token:scope.replay.token,
            drafts:[{checks:[["sample.fee",[99],true]],selected:[0]}]});
        assert.equal(overlay.draftOutcomes?.assertions,1,overlay.reason);
        assert.equal(overlay.assertions.length,2);
        console.log("MEDIC_REVIEW_INSTALLED_OK");
        console.log("MEDIC_REPORT_INSTALLED_OK");
        console.log("MEDIC_ORIGINS_INSTALLED_OK");
        console.log("MEDIC_REPLAY_INSTALLED_OK");
        console.log("MEDIC_STAGED_INSTALLED_OK");
        console.log("MEDIC_RELATION_INSTALLED_OK");
        console.log("MEDIC_REDUCE_OK",JSON.stringify(reduced));
        const inferred=await worker.query(root,"","How is the shipping fee calculated?",6000,"entry_graph",undefined,undefined,["unrelated"]);
        assert.equal(inferred.index.entry.name,"shipping_fee");
        assert.equal(inferred.index.hintState,"weak");
        assert.ok(inferred.sources.some(s=>s.symbols.some(f=>f.name==="shipping_fee" && f.complete)));
        console.log("MEDIC_ENTRY_INSTALLED_OK");
        const expanded=await worker.query(root,"","shipping_label",6000,"graph_context");
        const source=expanded.sources.find(s=>s.path==="shop/fees.py");
        assert.ok(source.symbols.some(s=>s.complete && s.route?.includes("shipping_label 调用 shipping_fee")));
        const plain=await worker.query(root,"","shipping_label",6000,"context");
        assert.ok(!plain.index.routes);
        console.log("MEDIC_GRAPH_INSTALLED_OK");
        const result=await worker.query(root,"","shipping_label shipping_fee",6000,"context");
        assert.ok(result.sources.some(r=>r.path==="shop/receipt.py"));
        assert.ok(result.sources.some(r=>r.symbols?.some(s=>s.name==="shipping_fee" && s.complete)));
        const entry=result.sources.find(r=>r.symbols?.some(s=>s.name==="shipping_label"));
        const line=entry.symbols.find(s=>s.name==="shipping_label").line;
        const traced=await worker.query(root,"","",6000,"trace",[],{path:entry.path,sha:entry.sha,line});
        assert.deepEqual(traced.sources.map(s=>s.path),["shop/receipt.py","shop/fees.py"]);
        assert.equal(traced.sources[0].calls[0].line,traced.sources[1].symbols[0].line);
        const fee=traced.sources[1];
        const report=await run(client,["challenge",root,"--trusted"],JSON.stringify({path:fee.path,start:1,end:2,sha:fee.sha}));
        assert.equal(report.probes[0].status,"CAUGHT");
        console.log("MEDIC_INSTALLED_CHALLENGE_OK: threshold caught");
        console.log("MEDIC_TRACE_INSTALLED_OK: label to fee");
        console.log("MEDIC_AST_OK: complete definition from installed engine");
        await vscode.commands.executeCommand("medic.chat.focus");
        console.log("MEDIC_INSTALLED_OK: production activation, binding, health, worker, sidebar");
    }finally{worker.dispose();}
};
