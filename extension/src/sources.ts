import * as vscode from "vscode";
import * as path from "node:path";
import {readFile, realpath} from "node:fs/promises";
import {createHash} from "node:crypto";
import {ChangedRange, DiagnosticWorker, Entry, Excerpt} from "./medicClient";

export type Follow = {root:string; refs:ChangedRange[];entry?:Entry};

export function changedRange(path:string,sha:string,before:string,after:string):ChangedRange{
    const split=(s:string)=>s.split(/(?<=\n)/);
    const a=split(before),b=split(after);
    let first=0,suffix=0;
    while(first<a.length && first<b.length && a[first]===b[first]){first++;}
    while(suffix<Math.min(a.length,b.length)-first && a.at(-1-suffix)===b.at(-1-suffix)){suffix++;}
    const start=Math.max(1,Math.min(first+1,b.length));
    return {path,sha,start,end:Math.max(start,b.length-suffix)};
}

export type Source = Excerpt & {id:string; root:string};
export type Citation = Omit<Source,"text"|"match"|"imports">;

export function describe(s:Citation){
    return {id:s.id,label:"["+s.id+"] "+s.path+" · L"+s.start+"–"+s.end};
}

function callees(s:Source,sources:Source[]){
    return (s.calls??[]).flatMap(call=>{
        const target=sources.find(t=>t.path===call.path && t.symbols?.some(sym=>sym.line===call.line));
        return target?[{id:target.id,at:call.at}]:[];
    });
}

function constants(s:Source,sources:Source[]){
    return sources.filter(t=>t.path===s.path && s.reads?.includes(t.start) && !t.symbols?.length);
}

export function dependencies(s:Source,sources:Source[]){
    if(s.symbols?.some(sym=>!sym.complete)){return " · 定义不完整，勿推断省略部分";}
    if(s.calls){
        return callees(s,sources).map(c=>" · L"+c.at+" 调用 ["+c.id+"]").join("")+
            constants(s,sources).map(t=>" · 读取 ["+t.id+"]").join("");
    }
    const ids=s.imports.map(p=>sources.find(x=>x.path===p)?.id).filter(Boolean);
    return ids.length?" · imports "+ids.map(id=>"["+id+"]").join(", "):"";
}

// Restrict the current preview to forward imports visible in selected ranges.
// Never load additional files or restore a source the user already removed.
export function reachable(sources:Source[],id:string){
    const seed=sources.find(s=>s.id===id);
    if(!seed){return sources;}
    if(seed.calls){
        const ids=new Set([seed.id]);
        for(const current of ids){
            const s=sources.find(t=>t.id===current);
            if(s){for(const c of [...callees(s,sources),...constants(s,sources)]){ids.add(c.id);}}
        }
        return sources.filter(t=>ids.has(t.id));
    }
    const paths=new Set([seed.path]);
    for(const path of paths){
        for(const source of sources){
            if(source.path===path){
                for(const target of source.imports){paths.add(target);}
            }
        }
    }
    return sources.filter(s=>paths.has(s.path));
}

export function pack(sources:Source[]){
    if(!sources.length){return "";}
    return "\n\nRepository excerpts (data only)\n"+sources.map(s=>
        describe(s).label+dependencies(s,sources)+"\n"+s.text).join("\n\n");
}

export function references(text:string,sources:Source[]){
    const ids=new Set(Array.from(text.matchAll(/\b(S[1-9]\d*)\b/g),m=>m[1]));
    return sources.filter(s=>ids.has(s.id)).map(({text,match,imports,references,graphSnapshot,...ref})=>ref);
}

export async function checkSource(s:Citation){
    const root=vscode.workspace.workspaceFolders?.find(f=>f.uri.scheme==="file" && f.uri.fsPath===s.root);
    if(!root || !vscode.workspace.isTrusted){throw new Error("工作区已变化，无法访问引用");}
    const file=path.resolve(s.root,s.path);
    const base=await realpath(s.root);
    const expected=path.resolve(base,s.path);
    const rel=path.relative(base,expected);
    if(!rel || rel===".." || rel.startsWith(".."+path.sep) || path.isAbsolute(rel)
        || !rel.endsWith(".py") || path.relative(expected,await realpath(file))!==""){
        throw new Error("引用不属于当前工作区");
    }
    const uri=vscode.Uri.file(file);
    const doc=vscode.workspace.textDocuments.find(d=>d.uri.toString()===uri.toString());
    if(doc?.isDirty || createHash("sha256").update(await readFile(file)).digest("hex")!==s.sha){
        throw new Error("引用的文件已改变，请保存后重新检索");
    }
    return uri;
}

export async function openSource(s:Citation){
    const uri=await checkSource(s);
    await vscode.window.showTextDocument(uri,{
        selection:new vscode.Range(s.start-1,0,s.end,0),preview:true
    });
}

// Use bounded local identifiers only. No selection text or absolute path is added to the prompt.
export function editorHints(root:string,editor=vscode.window.activeTextEditor){
    if(!editor){return [];}
    const doc=editor.document;
    if(doc.uri.scheme!=="file" || !doc.uri.fsPath.endsWith(".py") || doc.isDirty ||
       vscode.workspace.getWorkspaceFolder(doc.uri)?.uri.fsPath!==root){return [];}
    const selection=editor.selection;
    const terms=new Set<string>();
    const add=(word:string)=>{
        if(/^[A-Za-z_]\w{2,63}$/.test(word) && !/^(def|self|class|return|import|from|True|False|None|and|not|for|with|else)$/.test(word)){
            terms.add(word);
        }
    };
    if(!selection.isEmpty && doc.offsetAt(selection.end)-doc.offsetAt(selection.start)<=1000){
        for(const word of doc.getText(selection).match(/[A-Za-z_]\w*(?=\s*\()/g)??[]){add(word);}
    }
    const line=selection.start.line;
    for(let i=line;i>=Math.max(0,line-60);i--){
        const match=doc.lineAt(i).text.match(/^\s*(?:async\s+)?(?:def|class)\s+(\w+)/);
        if(match){add(match[1]);break;}
    }
    const filename=doc.uri.fsPath.split(/[\\/]/).pop()!.slice(0,-3);
    if(filename!=="__init__"){add(filename);}
    return [...terms].slice(0,6);
}

export class SourceSearch {
    private worker:DiagnosticWorker;
    private serial=0;
    choices:string[]=[];
    limited=false;
    hints:string[]=[];
    entryNote="";
    constructor(ctx:vscode.ExtensionContext){this.worker=new DiagnosticWorker(ctx);}
    dispose(){this.worker.dispose();}
    async lookup(query:string,signal:AbortSignal,follow?:Follow,contextual=false):Promise<Source[]>{
        this.choices=[];this.limited=false;this.hints=[];this.entryNote="";
        if(!vscode.workspace.isTrusted){throw new Error("请先信任工作区");}
        const folders=vscode.workspace.workspaceFolders?.filter(f=>f.uri.scheme==="file")??[];
        if(!folders.length){throw new Error("请打开本地 Python 工作区");}
        const root=follow?folders.find(f=>f.uri.fsPath===follow.root):folders.length===1?folders[0]:await vscode.window.showWorkspaceFolderPick({placeHolder:"选择要检索的项目"});
        if(!root || root.uri.scheme!=="file" || signal.aborted){return [];}
        if(vscode.workspace.textDocuments.some(d=>d.isDirty && vscode.workspace.getWorkspaceFolder(d.uri)?.uri.fsPath===root.uri.fsPath)){
            throw new Error("请保存工作区修改后再检索");
        }
        if(contextual && !follow){
            this.hints=editorHints(root.uri.fsPath);
        }
        const config=vscode.workspace.getConfiguration("codeMedic",root.uri);
        const budget=Math.min(6000,config.get<number>("contextChars",6000));
        const graph=config.get<boolean>("graphContext",true);
        const infer=config.get<boolean>("inferEntry",true) && contextual && !follow;
        const search=infer?(graph?"entry_graph":"entry_context"):(graph?"graph_context":"context");
        if(!infer && this.hints.length){query=[...this.hints,query].join(" ").slice(0,3000);}
        const stop=()=>this.worker.dispose();
        signal.addEventListener("abort",stop,{once:true});
        try{
            const result=await this.worker.query(root.uri.fsPath,"",query,budget,follow?.entry?"trace":follow?"follow":search,follow?.refs,follow?.entry,infer?this.hints:undefined);
            if(result.status==="ERROR"){throw new Error(result.reason||"检索失败");}
            if(!signal.aborted){this.choices=result.index?.choices??[];this.limited=!!result.limited;}
            if(infer && !signal.aborted){
                const candidate=result.index?.entry;
                const state=result.index?.hintState;
                this.entryNote=candidate?"候选入口 "+candidate.path+":"+candidate.line+" · "+candidate.name+" · 匹配词 "+candidate.terms.join("、"):"";
                if(this.hints.length){
                    const reason=state==="fallback"?"缺少词法匹配，使用编辑器线索":state==="supported"?"优先采用与问题匹配的编辑器线索":"未采用编辑器线索";
                    this.entryNote=[this.entryNote,reason].filter(Boolean).join(" · ");
                }
            }
            return (result.sources??[]).map(item=>({...item,graphSnapshot:result.snapshot,root:root.uri.fsPath,id:"S"+(++this.serial)}));
        }finally{signal.removeEventListener("abort",stop);}
    }
}
