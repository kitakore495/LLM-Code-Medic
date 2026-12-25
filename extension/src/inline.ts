import * as vscode from "vscode";
import {spawn} from "node:child_process";
import {runtime} from "./medicClient";

type Payload={prefix:string;suffix:string;provider:string};
type Sender=(payload:Payload,signal:AbortSignal)=>Promise<string>;
const sensitive=/(?:api[_-]?key|password|secret|access_token|token|authorization)['"]?\s*[:=]|sk-[\w-]{12,}|AIza[\w-]{30,}|BEGIN .*PRIVATE KEY/i;

// Rank exact line continuations by preceding context, indentation, then proximity.
export function localTail(lines:string[],row:number):string{
    const line=lines[row],prefix=line.trimStart();
    if(prefix.trim().length<4 || prefix.startsWith("#") || sensitive.test(line)){return "";}
    let best="",score=0;
    for(let i=0;i<lines.length;i++){
        const raw=lines[i];
        if(i===row || raw.length>500 || sensitive.test(raw)){continue;}
        const candidate=raw.trimStart();
        if(!candidate.startsWith(prefix)){continue;}
        const tail=candidate.slice(prefix.length).trimEnd();
        if(!tail || tail.length>160 || /[;\x00-\x1f\u202a-\u202e\u2066-\u2069]/.test(tail)){continue;}
        let rank=1/(1+Math.abs(row-i));
        if(raw.length-candidate.length===line.length-prefix.length){rank+=1;}
        for(let n=1;n<=2 && i>=n && row>=n;n++){
            if(lines[row-n].length>500 || lines[i-n].length>500){break;}
            const previous=lines[row-n].trim();
            if(!previous || previous!==lines[i-n].trim()){break;}
            rank+=2;
        }
        if(rank>score){score=rank;best=tail;}
    }
    return best;
}

function eligible(doc:vscode.TextDocument,pos:vscode.Position){
    return vscode.workspace.isTrusted && doc.languageId==="python" && doc.uri.scheme==="file" &&
        !!vscode.workspace.getWorkspaceFolder(doc.uri) && !doc.isClosed &&
        !/(?:^|[\\/])(?:\.env[^\\/]*|(?:secrets?|settings|credentials|config)\.py)$/i.test(doc.fileName) &&
        pos.character>0 && pos.character<=500 && pos.isEqual(doc.lineAt(pos).range.end);
}

function send(ctx:vscode.ExtensionContext,payload:Payload,signal:AbortSignal):Promise<string>{
    const {engine,python}=runtime(ctx);
    return new Promise((resolve,reject)=>{
        const child=spawn(python,["-X","utf8","-m","src.inline"],{cwd:engine,windowsHide:true,timeout:20000,signal});
        let output="";
        child.stdout.setEncoding("utf8").on("data",s=>output+=s);
        child.stderr.resume();
        const failure=()=>reject(new Error("补全进程不可用或超时"));
        child.on("error",failure);
        child.stdin.on("error",failure);
        child.on("close",code=>{
            if(code!==0){return failure();}
            try{
                const result=JSON.parse(output);
                if(typeof result.insert!=="string"){reject(new Error(result.error||"无效建议"));return;}
                resolve(result.insert);
            }catch{failure();}
        });
        child.stdin.end(JSON.stringify(payload),"utf8");
    });
}

export function registerInline(ctx:vscode.ExtensionContext,
    request:Sender=(payload,signal)=>send(ctx,payload,signal),dialogs=vscode.window,command="llm-code-medic.inline"){
    let last:{doc:vscode.TextDocument;version:number;pos:vscode.Position;text:string;until:number}|undefined;
    let active:AbortController|undefined,used=0;
    let cancelDelay:(()=>void)|undefined;
    const cached=(d:vscode.TextDocument,p:vscode.Position)=>last?.doc===d && last.version===d.version &&
        last.pos.isEqual(p) && Date.now()<last.until ? last.text : "";
    const provider:vscode.InlineCompletionItemProvider={
        async provideInlineCompletionItems(doc,pos,context,token){
            cancelDelay?.();
            if(context.selectedCompletionInfo || !eligible(doc,pos)){return [];}
            const version=doc.version;
            if(!cached(doc,pos) && context.triggerKind===vscode.InlineCompletionTriggerKind.Automatic){
                const ready=await new Promise<boolean>(resolve=>{
                    const timer=setTimeout(()=>finish(true),240);
                    const finish=(ok:boolean)=>{
                        clearTimeout(timer);
                        cancelDelay=undefined;
                        listener.dispose();
                        resolve(ok);
                    };
                    cancelDelay=()=>finish(false);
                    const listener=token.onCancellationRequested(cancelDelay);
                });
                if(!ready){return [];}
            }
            if(token.isCancellationRequested || doc.isClosed || doc.version!==version || !eligible(doc,pos)){return [];}
            let text=cached(doc,pos);
            if(!text && vscode.workspace.getConfiguration("codeMedic").get("inlineLocal",true)){
                const start=Math.max(0,pos.line-120),end=Math.min(doc.lineCount,pos.line+121);
                const lines=[];
                for(let i=start;i<end;i++){lines.push(doc.lineAt(i).text);}
                text=localTail(lines,pos.line-start);
            }
            return text?[new vscode.InlineCompletionItem(text,new vscode.Range(pos,pos))]:[];
        }
    };
    async function online(){
        if(active){return;}
        const editor=vscode.window.activeTextEditor;
        if(!editor || editor.selections.length!==1 || !editor.selection.isEmpty ||
            !eligible(editor.document,editor.selection.active)){
            return dialogs.showInformationMessage("请在可信工作区的 Python 代码行末使用单个光标");
        }
        const doc=editor.document,pos=editor.selection.active,version=doc.version;
        const trigger=()=>vscode.commands.executeCommand("editor.action.inlineSuggest.trigger");
        if(cached(doc,pos)){return trigger();}
        if(used>=10){return dialogs.showInformationMessage("本次扩展会话的 10 次在线补全已用完");}
        const offset=doc.offsetAt(pos);
        const prefix=doc.getText(new vscode.Range(doc.positionAt(Math.max(0,offset-1800)),pos));
        const suffix=doc.getText(new vscode.Range(pos,doc.positionAt(offset+600)));
        if(!doc.lineAt(pos).text.trim() || sensitive.test(prefix+suffix) || /[\u202a-\u202e\u2066-\u2069]/.test(prefix+suffix)){
            return dialogs.showInformationMessage("当前行为空、含方向控制字符或上下文疑似包含凭证，未发送");
        }
        const controller=new AbortController();
        active=controller;
        const current=()=>!controller.signal.aborted && vscode.window.activeTextEditor===editor &&
            !doc.isClosed && doc.version===version && editor.selections.length===1 &&
            editor.selection.isEmpty && editor.selection.active.isEqual(pos) && eligible(doc,pos);
        const watch=[
            vscode.workspace.onDidChangeTextDocument(e=>{if(e.document===doc && e.contentChanges.length){controller.abort();}}),
            vscode.window.onDidChangeTextEditorSelection(e=>{if(e.textEditor===editor && !current()){controller.abort();}}),
            vscode.window.onDidChangeActiveTextEditor(e=>{if(e!==editor){controller.abort();}})
        ];
        try{
            const choice=await dialogs.showQuickPick(["deepseek","gemini"],{title:"单次在线补全 · 剩余 "+(10-used)+" 次"});
            if(!choice || !current()){return;}
            const ok=await dialogs.showWarningMessage("发送至 "+choice+" 生成一行建议？可能计费。",{
                modal:true,detail:prefix+"▏"+suffix},"发送一次");
            if(ok!=="发送一次" || !current()){return;}
            const text=await vscode.window.withProgress({location:vscode.ProgressLocation.Notification,
                title:"Code Medic 正在补全",cancellable:true},async(_,token)=>{
                const listener=token.onCancellationRequested(()=>controller.abort());
                try{
                    if(!current() || token.isCancellationRequested){return "";}
                    used++;
                    return await request({prefix,suffix,provider:choice},controller.signal);
                }finally{listener.dispose();}
            });
            if(!current()){return;}
            if(!text){return dialogs.showInformationMessage("没有合适的补全");}
            last={doc,pos,version,text,until:Date.now()+30000};
            await trigger();
        }catch(e){
            if(!controller.signal.aborted){void dialogs.showErrorMessage(e instanceof Error?e.message:"补全失败");}
        }finally{watch.forEach(w=>w.dispose());active=undefined;}
    }
    ctx.subscriptions.push(vscode.languages.registerInlineCompletionItemProvider({scheme:"file",language:"python"},provider),
        vscode.commands.registerCommand(command,online),
        vscode.workspace.onDidCloseTextDocument(d=>{if(last?.doc===d){last=undefined;}}),
        {dispose(){cancelDelay?.();active?.abort();last=undefined;}});
    return {provider,online};
}
