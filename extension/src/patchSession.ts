import * as vscode from "vscode";
import * as path from "node:path";
import {createHash,randomUUID} from "node:crypto";
import {readFile,realpath} from "node:fs/promises";
import {Change,Result,run} from "./medicClient";

export const hash=(text:string)=>createHash("sha256").update(text,"utf8").digest("hex");
export type Item={doc:vscode.TextDocument;old:string;change:Change;version:number;savedVersion?:number};
type Pending={root:string;result:Result;notice:string};
type EditSet={root:string;items:Item[]};

// Store only the last verified repair and one undo set, never write a patch to disk.
export class PatchSession {
    pending?:Pending;
    private applied?:EditSet;
    constructor(private ctx:vscode.ExtensionContext,private scheme:string,private previews:Map<string,string>){}
    get undoRoot(){return this.applied?.root;}

    folder(root:string){
        const folder=vscode.workspace.workspaceFolders?.find(f=>f.uri.fsPath===root && f.uri.scheme==="file");
        if(!vscode.workspace.isTrusted || !folder){throw new Error("原项目已关闭或不受信任，请重新验证");}
        return folder;
    }

    async validate(root:string,result:Result){
        this.folder(root);
        const current=await run(this.ctx,["snapshot",root],"");
        if(!result.baseline?.snapshot || result.baseline.snapshot!==current.snapshot){
            throw new Error("工作区代码或测试已改变，请重新验证");
        }
        const folder=this.folder(root);
        if(vscode.workspace.textDocuments.some(d=>d.isDirty && vscode.workspace.getWorkspaceFolder(d.uri)===folder)){
            throw new Error("文件已改变，请保存后重新验证");
        }
    }

    async preview(root:string,changes:Change[]){
        const items:Item[]=[];
        const base=await realpath(root);
        for(const change of changes){
            const file=path.resolve(root,change.path);
            const rel=path.relative(base,await realpath(file));
            if(rel===".." || rel.startsWith(".."+path.sep) || path.isAbsolute(rel)){
                throw new Error("路径超出工作区");
            }
            const doc=await vscode.workspace.openTextDocument(vscode.Uri.file(file));
            if(doc.isDirty || hash(doc.getText())!==change.before ||
                hash(await readFile(file,"utf8"))!==change.before || hash(change.text)!==change.after){
                throw new Error("基线冲突或编码不兼容，已停止");
            }
            items.push({doc,old:doc.getText(),version:doc.version,change});
        }
        for(const {change,doc} of items){
            const preview=vscode.Uri.from({scheme:this.scheme,path:"/"+randomUUID()+"/"+change.path});
            this.previews.set(preview.toString(),change.text);
            try{
                await vscode.commands.executeCommand("vscode.diff",doc.uri,preview,"Code Medic · "+change.path,{preview:false});
            }catch(e){this.previews.delete(preview.toString());throw e;}
        }
        return items;
    }

    async commit(root:string,items:Item[],result:Result){
        await this.validate(root,result);
        for(const {doc,change} of items){
            if(hash(await readFile(doc.uri.fsPath,"utf8"))!==change.before){
                throw new Error("磁盘内容已改变，停止应用");
            }
        }
        await this.write({root,items},false);
        this.pending=undefined;
    }

    async undo(){
        if(!this.applied){throw new Error("本次会话没有可撤销的补丁");}
        await this.write(this.applied,true);
    }

    private async write(set:EditSet,reverse:boolean){
        this.folder(set.root);
        const edit=new vscode.WorkspaceEdit();
        for(const {doc,change,old,version,savedVersion} of set.items){
            if(doc.isClosed || doc.version!==(reverse?savedVersion:version) ||
                hash(doc.getText())!==(reverse?change.after:change.before)){
                throw new Error("文件已改变或关闭，为保护新编辑已停止");
            }
            const range=new vscode.Range(doc.positionAt(0),doc.positionAt(doc.getText().length));
            edit.replace(doc.uri,range,reverse?old:change.text);
        }
        if(!await vscode.workspace.applyEdit(edit)){throw new Error("编辑未完成，请核对编辑器状态");}
        this.applied=undefined;
        for(const item of set.items){
            item.savedVersion=item.doc.version;
            if(hash(item.doc.getText())!==(reverse?item.change.before:item.change.after)){
                throw new Error("编辑内容与预期不符，请使用编辑器撤销并检查差异");
            }
        }
        if(!reverse){this.applied=set;}
    }
}
