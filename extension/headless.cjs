// In-memory VS Code surface. The compiled extension launches the real Python CLI.
const Module=require("node:module");
const path=require("node:path");
const fs=require("node:fs");
const assert=require("node:assert/strict");
const os=require("node:os");
const tmp=fs.mkdtempSync(path.join(os.tmpdir(),"medic-host-"));
const root=path.join(tmp,"medic-smoke-checkout");
fs.cpSync(path.resolve(__dirname,"../examples/checkout"),root,{recursive:true});
const file=fsPath=>({scheme:"file",fsPath,toString:()=>fsPath});
const folder={uri:file(root)};
const docs=new Map(), commands=new Map(), providers=new Map();
const lines=[];
let diffs=0;
const disposable={dispose(){}};
const mock={
    Uri:{file,from:({path})=>file(path)},
    Range:class {constructor(line){this.start={line};}},
    EventEmitter:class {fire(){} dispose(){}},
    TreeItem:class {constructor(label){this.label=label;}},
    TreeItemCollapsibleState:{None:0,Expanded:2},
    ThemeIcon:class {},
    ProgressLocation:{Notification:1},
    WorkspaceEdit:class {edits=[];replace(uri,range,text){this.edits.push([uri,text]);}},
    window:{
        createOutputChannel:()=>({...disposable,clear(){},show(){},appendLine(s){lines.push(s);}}),
        withProgress:(opts,fn)=>fn()
    },
    commands:{
        registerCommand(k,cb){commands.set(k,cb);return disposable;},
        async executeCommand(k,...args){
            if(k==="vscode.diff"){
                const text=providers.get("medic-test").provideTextDocumentContent(args[1]);
                assert.ok(text.includes(">= FREE_FROM"));diffs++;return;
            }
            return commands.get(k)(...args);
        }
    },
    workspace:{
        getConfiguration:()=>({get:(_,value)=>value}),
        onDidCloseTextDocument:()=>disposable,
        isTrusted:true,workspaceFolders:[folder],textDocuments:[],
        getWorkspaceFolder:()=>folder,
        registerTextDocumentContentProvider(k,v){providers.set(k,v);return disposable;},
        async openTextDocument(uri){
            if(!docs.has(uri.fsPath)){
                docs.set(uri.fsPath,{uri,version:1,positionAt:i=>i,
                    text:fs.readFileSync(uri.fsPath,"utf8"),getText(){return this.text;}});
            }
            return docs.get(uri.fsPath);
        },
        async applyEdit(edit){
            assert.equal(edit.edits.length,2);
            for(const [uri,text] of edit.edits){
                const doc=docs.get(uri.fsPath);doc.text=text;doc.version++;
            }
            return true;
        }
    }
};
const load=Module._load;
Module._load=function(name,...rest){return name==="vscode"?mock:load.call(this,name,...rest);};
const smoke=require("./smoke.cjs");
Module._load=load;
smoke.run().then(async()=>{
    const uri=file(path.join(root,"reduce_sample.py"));
    fs.writeFileSync(uri.fsPath,"def first(xs): return xs[0]\ndef check(xs):\n    if 9007199254740993 in xs: raise ValueError()\n");
    mock.window.activeTextEditor={document:await mock.workspace.openTextDocument(uri)};
    const ctx={extensionPath:__dirname,subscriptions:[]};
    const inputs=["check","[1,9007199254740993,2]"];
    let consent,previewText,saveReport,reportError,reviewing=false;
    mock.window.showTextDocument=async uri=>{previewText=providers.get("reduce-test").provideTextDocumentContent(uri);};
    const report=()=>mock.commands.executeCommand("reduce-test.report");
    require("./out/commands/fix").register(ctx,{
        showInputBox:async()=>inputs.shift(),
        showQuickPick:async items=>items[0],
        showWarningMessage:async(_title,_opts,first)=>reviewing?first:consent,
        showInformationMessage:async(_title,...options)=>reviewing?
            options.find(o=>["生成回归测试","加入两版对照","另存为 Markdown"].includes(o)):
            saveReport?"另存为 Markdown":undefined,
        showSaveDialog:async()=>saveReport(),
        showErrorMessage:s=>{if(reportError){assert.match(s,reportError);reportError=null;}else{assert.fail(s);}}
    },"reduce-test");
    const size=lines.length;
    await mock.commands.executeCommand("reduce-test.reduce");
    assert.equal(lines.length,size);
    consent="运行缩减";
    inputs.push("check","[1,9007199254740993,2]");
    await mock.commands.executeCommand("reduce-test.reduce");
    assert.equal(lines.at(-1),"[9007199254740993]");
    inputs.push("first","[1,2,3]");
    await mock.commands.executeCommand("reduce-test.relation");
    assert.equal(lines.at(-1),"[9007199254740993]");
    consent="确认规则并检查";
    inputs.push("first","[1,2,3]");
    await mock.commands.executeCommand("reduce-test.relation");
    assert.equal(lines.at(-2),"[2, 3] → 2");
    assert.equal(lines.at(-1),"[3, 2] → 3");
    const stageRoot=fs.mkdtempSync(path.join(tmp,"staged-"));
    folder.uri=file(stageRoot);
    const localGit=(...args)=>require("node:child_process").execFileSync("git",["-C",stageRoot,...args]);
    localGit("init","-q");
    fs.writeFileSync(path.join(stageRoot,"price.py"),"def fee(x): return x >= 100\n");
    fs.writeFileSync(path.join(stageRoot,"test_price.py"),"from price import fee\ndef test_price(): assert fee(120)\n");
    localGit("add","price.py","test_price.py");
    fs.writeFileSync(path.join(stageRoot,"price.py"),"broken!");
    consent=undefined;
    await mock.commands.executeCommand("reduce-test.staged");
    assert.equal(lines.at(-1),"候选 1 · price.py:1");
    consent="运行检查";
    await mock.commands.executeCommand("reduce-test.staged");
    assert.ok(lines.some(x=>x.includes("price.py:1  >= → >") && x.includes("测试仍通过")));
    const fees=Array.from({length:5},(_,i)=>"def fee"+i+"(x): return x >= 100").join("\n");
    fs.writeFileSync(path.join(stageRoot,"price.py"),fees);
    fs.writeFileSync(path.join(stageRoot,"test_price.py"),"import price\n"+Array.from({length:4},(_,i)=>"def test_fee"+i+"(): assert price.fee"+i+"(100)").join("\n"));
    localGit("add","price.py","test_price.py");
    consent="只查前 4 处";
    await mock.commands.executeCommand("reduce-test.staged");
    assert.ok(lines.at(-2).includes("检查 4/5 处，测试未发现 0 处，无法判断 0 处，未检查 1 处"));
    consent="检查全部 5 处";
    const previous=mock.window.withProgress;
    let cancelled=false;
    mock.window.withProgress=(opts,fn)=>fn({report:p=>{if(p.increment){cancelled=true;}}},
        {get isCancellationRequested(){return cancelled;}});
    await mock.commands.executeCommand("reduce-test.staged");
    assert.ok(lines.at(-2).startsWith("已停止 · 检查 4/5 处"));
    await report();
    assert.match(previewText,/已停止。已检查 4\/5 处，未检查 1 处/);
    assert.match(previewText,/#5 未检查 · price.py:5/);
    mock.window.withProgress=previous;
    await mock.commands.executeCommand("reduce-test.staged");
    assert.ok(lines.at(-2).includes("检查 5/5 处，测试未发现 1 处，无法判断 0 处，未检查 0 处"));
    assert.ok(lines.at(-3).includes("#5 · price.py:5  >= → >  测试仍通过"));
    assert.match(lines.at(-2),/耗时 \d+\.\d 秒/);
    localGit("-c","user.name=Fixture","-c","user.email=test@example.org","-c","commit.gpgsign=false","commit","-qm","before");
    fs.writeFileSync(path.join(stageRoot,"price.py"),fees.replace(">= 100","> 99"));
    fs.writeFileSync(path.join(stageRoot,"test_price.py"),"import price\ndef test_new(): assert price.fee0(99.5)\n");
    localGit("add","price.py","test_price.py");
    consent=undefined;
    await mock.commands.executeCommand("reduce-test.replay");
    assert.ok(lines.at(-1).includes("test_price.py"));
    consent="运行对照";
    await mock.commands.executeCommand("reduce-test.replay");
    assert.ok(lines.at(-2).includes("核对失败断言") && lines.at(-2).includes("test_price.py:2"));
    assert.ok(lines.some(x=>x.includes("新增定义 · test_price.py:2 · test_new")));
    await report();
    assert.match(previewText,/测试盲区\n\n未运行或未完成/);
    assert.match(previewText,/新增定义 · test_price.py:2 · test_new/);
    assert.doesNotMatch(previewText,/99\.5|::|AssertionError/);
    consent="运行检查";
    await mock.commands.executeCommand("reduce-test.staged");
    const destination=path.join(stageRoot,"report.md");
    saveReport=()=>file(destination);
    await report();
    assert.match(previewText,/已检查 1\/1/);
    assert.match(previewText,/旧版断言失败、新版通过 1 项/);
    assert.equal(fs.readFileSync(destination,"utf8"),previewText);
    reportError=/文件已存在/;
    await report();
    assert.equal(reportError,null);
    saveReport=()=>{localGit("add","report.md");return file(destination+".md");};
    reportError=/暂存内容已变化/;
    await report();
    assert.equal(reportError,null);
    assert.ok(!fs.existsSync(destination+".md"));
    reportError=/暂存内容已变化/;
    await report();
    assert.equal(reportError,null);
    saveReport=undefined;
    const {ReviewReports,comparisonSummary,blindSummary}=require("./out/reviewReport");
    const cache=new ReviewReports();
    const scope={base:"abcd",token:"same",sources:["../hidden","ok.py"],suite:[]};
    const summary=comparisonSummary(scope,{assertions:[{case:"test[secret]",kind:"assertion",origin:"added",
        site:"C:\\hidden:3",type:"secret"}],others:[],both:0,skipped:1});
    assert.doesNotMatch(summary,/hidden|secret/);
    cache.begin("first",scope,"comparison")(summary);
    assert.throws(()=>cache.render("second",scope.token));
    cache.begin("first",scope,"comparison");
    assert.throws(()=>cache.render("first",scope.token));
    const many=blindSummary({changed:1,notes:[],locations:Array(202).fill("a.py:2")},[{status:"UNKNOWN",seed:["secret"]}]);
    assert.match(many,/无法判断 1 处/);
    assert.match(many,/另有 2 条未列出/);
    assert.doesNotMatch(many,/secret/);
    reviewing=true;
    for(const [mod,fn,old,fixed,edge,ordinary,hits] of [
        ["delivery","free","x > 100","x >= 100",100,120,1],
        ["quota","allowed","x < 11","x <= 10",10,3,0]
    ]){
        const repo=fs.mkdtempSync(path.join(tmp,mod+"-"));
        folder.uri=file(repo);
        const git=(...args)=>require("node:child_process").execFileSync("git",["-C",repo,...args]);
        const write=expr=>fs.writeFileSync(path.join(repo,mod+".py"),"def "+fn+"(x): return "+expr+"\n");
        git("init","-q");
        write(old);
        fs.writeFileSync(path.join(repo,"test_base.py"),"from "+mod+" import "+fn+"\ndef test_base(): assert "+fn+"("+ordinary+")\n");
        git("add",".");
        git("-c","user.name=Fixture","-c","user.email=test@example.org","-c","commit.gpgsign=false","commit","-qm","base");
        write(fixed);
        git("add",mod+".py");
        const index=git("write-tree").toString();
        const target=mod+"."+fn;
        inputs.push(JSON.stringify([[target,[edge],true],[target,[ordinary],true]]));
        const out=path.join(repo,"review.md");
        saveReport=()=>file(out);
        await mock.commands.executeCommand("reduce-test.review");
        assert.match(previewText,/保留 1\/2 条，发现本批 1\/1/);
        assert.ok(previewText.includes("草稿共 1 条，旧版断言失败 "+hits),previewText);
        assert.ok(!previewText.includes(target+"("));
        assert.equal(fs.readFileSync(out,"utf8"),previewText);
        assert.equal(index,git("write-tree").toString());
        assert.ok(!fs.readdirSync(repo).some(n=>n.startsWith("test_medic_")));
        console.log("MEDIC_REVIEW_OK",mod,"draft assertions",hits);
    }
    reviewing=false;
    saveReport=undefined;
    console.log("MEDIC_REPORT_OK");
    console.log("MEDIC_ORIGINS_OK");
    console.log("MEDIC_REPLAY_OK");
    console.log("MEDIC_ALL_BATCHES_OK");
    console.log("MEDIC_STAGED_OK");
    folder.uri=file(root);
    for(const d of ctx.subscriptions)d.dispose();
    console.log("MEDIC_REDUCE_COMMAND_OK MEDIC_RELATION_OK");
    assert.equal(diffs,4);
    assert.equal(lines.filter(l=>l.includes("failure → passed")).length,7);
    assert.deepEqual(lines.filter(l=>l==="LOCATED "||l==="VERIFIED "),["LOCATED ","LOCATED ","LOCATED ","VERIFIED ","VERIFIED "]);
    assert.ok(lines.some(l=>l.includes("重建 0")));
    const budgetCtx={extensionPath:__dirname,subscriptions:[]};
    let previews=0;
    mock.window.activeTextEditor=undefined;
    require("./out/commands/fix").register(budgetCtx,{
        showInputBox:async()=>"threshold\nsend\n中文",
        showQuickPick:async()=>"deepseek",
        showWarningMessage:async(msg,options,...actions)=>{
            if(!options.detail){return "继续";}
            assert.match(options.detail,/输入 Token/);
            assert.match(options.detail,/相似记录|本轮总量参考|历史不可用/);
            assert.ok(actions.includes("缩减后重估"));
            return ++previews===1?"缩减后重估":undefined;
        },
        showErrorMessage:s=>assert.fail(s)
    },"budget-test");
    await mock.commands.executeCommand("budget-test.fix",file(path.join(root,"shop","rates.py")));
    assert.equal(previews,2);
    assert.ok(lines.some(l=>l.startsWith("CANCELLED ")));
    mock.workspace.getConfiguration=()=>({get:(key,defaultValue)=>key==="tokenBudget"?3340:defaultValue});
    let fitted=false;
    require("./out/commands/fix").register(budgetCtx,{
        showInputBox:async()=>"threshold",
        showQuickPick:async()=>"deepseek",
        showWarningMessage:async(msg,options,...actions)=>{
            if(!options.detail){return "继续";}
            if(actions.includes("按预算选取")){
                assert.ok(!actions.includes("发送本轮"));
                return "按预算选取";
            }
            assert.match(options.detail,/保留文件/);
            assert.ok(actions.includes("发送本轮"));
            fitted=true;
            return undefined;
        },
        showErrorMessage:s=>assert.fail(s)
    },"packing-test");
    await mock.commands.executeCommand("packing-test.fix",file(path.join(root,"shop","rates.py")));
    assert.ok(fitted);
    console.log("MEDIC_PACKING_COMMAND_OK");
    mock.workspace.getConfiguration=()=>({get:(key,def)=>({maxAttempts:2,tokenBudget:5000,reserveRetry:true}[key]??def)});
    let released=false;
    require("./out/commands/fix").register(budgetCtx,{
        showInputBox:async()=>"threshold",
        showQuickPick:async()=>"gemini",
        showWarningMessage:async(msg,options,...actions)=>{
            if(!options.detail){return "继续";}
            if(actions.includes("释放重试预留")){
                assert.match(options.detail,/已留 2500/);
                assert.ok(!actions.includes("发送本轮"));
                released=true;
                return "释放重试预留";
            }
            assert.ok(released && actions.includes("发送本轮"));
            return undefined;
        },
        showErrorMessage:s=>assert.fail(s)
    },"reserve-test");
    await mock.commands.executeCommand("reserve-test.fix",file(path.join(root,"shop","rates.py")));
    assert.ok(released);
    for(const d of budgetCtx.subscriptions)d.dispose();
    console.log("MEDIC_RESERVE_COMMAND_OK");
    console.log("MEDIC_BUDGET_COMMAND_OK");
    const {usageLabel}=require("./out/evidence");
    assert.match(usageLabel({known:90,missing:0,limit:100,over:false}),/剩余 10/);
    assert.match(usageLabel({known:120,missing:0,limit:100,over:true}),/超出软预算 20/);
    assert.doesNotMatch(usageLabel({known:90,missing:1,limit:100,over:null}),/剩余/);
    console.log("MEDIC_METER_OK");
    const {priceLabel,costLabel}=require("./out/medicClient");
    assert.match(priceLabel(null),/价格未知/);
    assert.match(costLabel({currency:"CNY",range:["0.00000010","0.00000020"],cache_unknown:true}),/0\.0000001–0\.0000002/);
    console.log("MEDIC_PRICE_COMMAND_OK");
    console.log("HEADLESS_OK",diffs,"diffs");
}).catch(err=>{console.error(err);process.exitCode=1;});
