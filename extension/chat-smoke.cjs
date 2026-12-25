// Use the real webview script, a disposable editor and a deterministic fake transport.
const assert=require("node:assert/strict");
const vscode=require("vscode");
const {Chat}=require("./out/chat");

exports.run=async function(editor){
    const requests=[];
    let approve=false,block=false,release;
    const chat=new Chat({extensionPath:__dirname,extensionUri:vscode.Uri.file(__dirname)},async(_,req,signal,delta)=>{
        requests.push(req);
        delta("片段");
        if(req.messages.at(-1).content.includes("Repository excerpts")){
            delta("[S1] [S1] [S99999]");
        }
        if(block){await new Promise(resolve=>release=resolve);}
        delta("<b>unsafe</b>");
        return "test-model";
    },async()=>approve);
    const panel=vscode.window.createWebviewPanel("medic-test-chat","Chat test",vscode.ViewColumn.Beside,
        {enableScripts:true,localResourceRoots:[vscode.Uri.joinPath(vscode.Uri.file(__dirname),"media")]});
    let timer;
    try{
        const ready=new Promise((resolve,reject)=>{
            timer=setTimeout(()=>reject(new Error("chat webview did not load")),12000);
            panel.webview.onDidReceiveMessage(m=>{if(m.type==="ready"){resolve();}});
        });
        chat.resolveWebviewView(panel);
        await ready;
        clearTimeout(timer);
        await chat.attach(editor,true);
        assert.ok(chat.selection.includes("delivery_fee"));
        await chat.receive({type:"ask",text:"解释"});
        assert.equal(requests.length,0);
        approve=true;
        for(const text of ["解释","边界","条件","确认"]){
            await chat.receive({type:"ask",text});
        }
        assert.deepEqual(requests.map(r=>r.messages.length),[1,3,5,5]);
        assert.ok(requests[0].messages[0].content.includes("delivery_fee"));
        assert.ok(!JSON.stringify(requests[3]).includes("delivery_fee"));
        await chat.receive({type:"provider",value:"gemini"});
        assert.equal(chat.history.length,0);
        block=true;
        const pending=chat.receive({type:"ask",text:"取消"});
        await new Promise(resolve=>setImmediate(resolve));
        await chat.receive({type:"stop"});
        release();
        await pending;
        assert.equal(chat.history.length,0);
        assert.equal(chat.partial,"");
        await chat.receive({type:"clear"});
        assert.equal(chat.draft,"");
        block=false;
        await chat.receive({type:"keywords",text:"delivery_fee quote receipt"});
        const question="满额时订单价格和收据是否一致？";
        await chat.receive({type:"lookup",text:question});
        assert.ok(chat.sources.length>=3,chat.note);
        assert.equal(chat.draft,question);
        const first=chat.sources[0],last=chat.sources.at(-1);
        const {reachable,pack,references}=require("./out/sources");
        const entry=chat.sources.find(s=>s.path==="shop/quote.py");
        const rates=chat.sources.find(s=>s.path==="shop/rates.py");
        assert.ok(entry && rates);
        assert.ok(pack(chat.sources).includes("imports ["+rates.id+"]"));
        assert.ok(!pack([entry]).includes("imports ["));
        assert.deepEqual(reachable(chat.sources,entry.id).map(s=>s.path).sort(),["shop/quote.py","shop/rates.py"]);
        assert.equal(references("参考 S1 和 [S2, S3]",chat.sources).length,3);
        assert.equal(references("ignored XS1a S9999",chat.sources).length,0);
        await chat.receive({type:"drop",id:last.id});
        await chat.receive({type:"ask",text:question});
        const sent=requests.at(-1).messages.at(-1).content;
        assert.ok(sent.includes(first.path) && !sent.includes(last.path));
        assert.ok(!sent.includes(first.root));
        assert.equal(chat.sources.length,0);
        const links=chat.citations.get(chat.history.at(-1));
        assert.equal(links.length,1);
        assert.equal(links[0].id,first.id);
        await chat.receive({type:"open",id:first.id});
        assert.equal(vscode.window.activeTextEditor.document.uri.fsPath,
            require("node:path").resolve(first.root,first.path));
        await chat.receive({type:"ask",text:"请简述"});
        assert.ok(!JSON.stringify(requests.at(-1)).includes("Repository excerpts"));
        await chat.receive({type:"clear"});
        await chat.receive({type:"lookup",text:"delivery_fee"});
        const definition=chat.sources.find(s=>s.symbols?.some(a=>a.name==="delivery_fee" && a.complete));
        assert.ok(definition);
        await chat.receive({type:"definitions"});
        assert.deepEqual(chat.sources.map(s=>s.path),["shop/rates.py"]);
        await chat.receive({type:"drop",id:definition.id});
        await chat.receive({type:"definitions"});
        assert.deepEqual(chat.sources,[]);
        await chat.receive({type:"lookup",text:"delivery_fee"});
        await chat.receive({type:"lookup",text:"quote"});
        const seed=chat.sources.find(s=>s.symbols?.some(sym=>sym.name==="quote"));
        const prior=requests.length;
        await chat.receive({type:"trace",id:seed.id,line:seed.symbols.find(sym=>sym.name==="quote").line});
        assert.deepEqual(chat.sources.map(s=>s.path),["shop/quote.py","shop/rates.py","shop/rates.py"]);
        const [caller,callee,constant]=chat.sources;
        assert.ok(constant.text.includes("FREE_FROM = 100"));
        assert.ok(pack(chat.sources).includes("读取 ["+constant.id+"]"));
        assert.ok(pack(chat.sources).includes("调用 ["+callee.id+"]"));
        assert.equal(reachable(chat.sources,caller.id).length,3);
        await chat.receive({type:"drop",id:callee.id});
        assert.ok(!pack(chat.sources).includes(callee.id));
        assert.equal(requests.length,prior);
        console.log("MEDIC_TRACE_OK: preview link drop no upload");
        await chat.receive({type:"lookup",text:"delivery_fee"});
        console.log("MEDIC_DEFINITION_OK: complete filter remove");
        const quote=chat.sources.find(s=>s.path==="shop/quote.py");
        await chat.receive({type:"chain",id:quote.id});
        assert.deepEqual(chat.sources.map(s=>s.path).sort(),["shop/quote.py","shop/rates.py"]);
        const file=require("node:path").resolve(quote.root,quote.path);
        const fs=require("node:fs");
        const original=fs.readFileSync(file);
        const count=requests.length;
        try{
            fs.appendFileSync(file,"\n# stale context\n");
            await chat.receive({type:"ask",text:question});
            assert.equal(requests.length,count);
            assert.ok(chat.note.includes("改变"),chat.note);
        }finally{fs.writeFileSync(file,original);}
        assert.equal(require("node:path").basename(quote.root),"medic-smoke-checkout");
        const duplicate=require("node:path").resolve(quote.root,"other_rates.py");
        fs.writeFileSync(duplicate,"def delivery_fee(x): return 19\n",{flag:"wx"});
        try{
            await chat.receive({type:"lookup",text:"delivery_fee"});
            assert.ok(chat.search.choices.includes("shop.rates.delivery_fee"));
            await chat.receive({type:"resolve",id:"not.a.choice"});
            assert.equal(chat.keywords,"");
            await chat.receive({type:"resolve",id:"shop.rates.delivery_fee"});
            assert.equal(chat.draft,"delivery_fee");
            assert.equal(chat.sources[0].path,"shop/rates.py");
            assert.ok(chat.sources[0].symbols[0].complete);
            assert.equal(requests.length,count);
            console.log("MEDIC_CHOICES_OK: local collision resolve");
        }finally{fs.unlinkSync(duplicate);}
        console.log("MEDIC_SOURCES_OK: preview remove citation jump history stale");
        console.log("MEDIC_CHAT_OK: ready selection consent history switch stop");
    } finally {
        clearTimeout(timer);
        chat.dispose();
        panel.dispose();
    }
};
