// Use the real webview script, a disposable editor and a deterministic fake transport.
const assert=require("node:assert/strict");
const vscode=require("vscode");
const {Chat}=require("./out/chat");

exports.run=async function(editor){
    const requests=[];
    let approve=false,block=false,release;
    const chat=new Chat({extensionUri:vscode.Uri.file(__dirname)},async(_,req,signal,delta)=>{
        requests.push(req);
        delta("片段");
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
        console.log("MEDIC_CHAT_OK: ready selection consent history switch stop");
    } finally {
        clearTimeout(timer);
        chat.dispose();
        panel.dispose();
    }
};
