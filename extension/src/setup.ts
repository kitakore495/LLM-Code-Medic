import * as vscode from "vscode";
import {execFile} from "node:child_process";
import {existsSync,readFileSync} from "node:fs";
import {homedir} from "node:os";
import * as path from "node:path";

export const version="7.11";
export const binding=path.join(homedir(),".llm-code-medic","engine.json");
export const setupHint="请在可信的 Code Medic v"+version+" 根目录使用 .venv 中的 Python 运行 -m src.doctor --bind";
export function resolveEngine(raw:string):string{
    const data=JSON.parse(raw);
    if(data?.version!==version || typeof data.engine!=="string" || !path.isAbsolute(data.engine)){
        throw new Error(setupHint);
    }
    return data.engine;
}

export function runtime(ctx:vscode.ExtensionContext){
    let engine:string;
    // A production installation never uses the open repository as an executable engine.
    if(ctx.extensionMode!==undefined && ctx.extensionMode===vscode.ExtensionMode.Production){
        try{engine=resolveEngine(readFileSync(binding,"utf8"));}
        catch{throw new Error(setupHint);}
    }else{engine=path.dirname(ctx.extensionPath);}
    const python=path.join(engine,".venv",process.platform==="win32"?"Scripts/python.exe":"bin/python");
    if(!existsSync(python) || !existsSync(path.join(engine,"src","doctor.py"))){throw new Error(setupHint);}
    return {engine,python};
}

export function providers(ctx:vscode.ExtensionContext){
    return ctx.globalState?.get("medic.provider")==="gemini"?["gemini","deepseek"]:["deepseek","gemini"];
}

export type Health={ready:boolean;python?:string;reason?:string;providers:Record<string,{state:string;model:string}>};
export async function check(ctx:vscode.ExtensionContext):Promise<Health>{
    try{
        const {engine,python}=runtime(ctx);
        const raw=await new Promise<string>((resolve,reject)=>{
            execFile(python,["-X","utf8","-m","src.doctor"],{cwd:engine,windowsHide:true,timeout:10000,maxBuffer:8192},
                (error,stdout)=>error?reject(error):resolve(stdout));
        });
        const report=JSON.parse(raw);
        if(report.version!==version){throw new Error();}
        if(!report.ready){return {ready:false,providers:{},reason:"需要 Python 3.12+，请检查依赖 "+report.missing.join(", ")};}
        return {ready:true,providers:report.providers,python:report.python};
    }catch{return {ready:false,reason:setupHint,providers:{}};}
}

export function describeHealth(report:Health,provider:string){
    if(!report.ready){return report.reason??setupHint;}
    const item=report.providers[provider];
    const status=item?.state==="configured"?"已配置，未联网验证":item?.state==="invalid"?"配置异常":"未配置密钥";
    return "Python "+report.python+" · "+(item?.model??provider)+" · "+status;
}
