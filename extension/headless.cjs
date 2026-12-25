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
smoke.run().then(()=>{
    assert.equal(diffs,4);
    assert.equal(lines.filter(l=>l.includes("failure → passed")).length,4);
    assert.deepEqual(lines.filter(l=>l==="LOCATED "||l==="VERIFIED "),["LOCATED ","LOCATED ","LOCATED ","VERIFIED ","VERIFIED "]);
    assert.ok(lines.some(l=>l.includes("重建 0")));
    console.log("HEADLESS_OK",diffs,"diffs");
}).catch(err=>{console.error(err);process.exitCode=1;});
