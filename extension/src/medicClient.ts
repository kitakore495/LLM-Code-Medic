import {spawn} from "node:child_process";
import {runtime} from "./setup";
export {runtime} from "./setup";
import * as vscode from "vscode";

export type Entry={path:string;line:number;sha:string};
export type ChangedRange = Pick<Excerpt,"path"|"sha"|"start"|"end">;
export interface Change {
    path: string; before: string; after: string; text: string; warnings: string[];
}
export interface Check { snapshot?:string; cases: Record<string, string>; }
export interface Excerpt {
    symbols?:{name:string;complete:boolean;line:number}[];
    reads?:number[];
    calls?:{path:string;line:number;at:number}[];
    path:string; start:number; end:number; sha:string; text:string; match:string; imports:string[];
}
export type Forecast={unavailable:true}|{unavailable?:false;count:number;minimum:number;smallest?:number;largest?:number;output?:number;low?:number;high?:number;total?:number};
export function forecastLabel(f?:Forecast):string {
    if(!f){return "";}
    if(f.unavailable){return "本地历史不可用，无法预测输出";}
    if(f.output==null){return "相似记录 "+f.count+"/"+f.minimum+" · 暂无法预测输出";}
    return "本轮总量参考 "+f.total+" Token · 输出中位数 "+f.output+" · 历史最少 "+f.smallest+"、最多 "+f.largest+"（"+f.count+" 条，实际可超出）";
}
export interface Quote {
    forecast?:Forecast;
    model:string; margin:number; input:number; output_limit:number; reserved:number; round:number; rounds:number;
    can_fit:boolean; blocks:number; packed?:{paths:string[];before:number;from_blocks:number;from_chars:number};
    remaining:number|null; spent:number|null; over:boolean; can_shrink:boolean;
    parts:{system:number;failure:number;files:number;feedback?:number};
}
export interface Result {
    meter?: {known:number;missing:number;limit:number|null;over:boolean|null};
    reduction?: {original:number; value:string|unknown[]; valueJson:string; calls:number;
        status:"minimal"|"budget"|"inconclusive"; failure:string};
    reviewed?:string;filename?:string;code?:string;matrix?:number[][];selected?:number[];covered?:number;targets?:[string,number,number][];
    probes?:{seed?:[string,unknown[]];col:number;path:string;line:number;old:string;new:string;hint:string;status:string;failed:string[]}[];
    total?:number; passed?:number;
    limited?:boolean;
    sources?:Excerpt[];
    edits?:{path:string;old:string;new:string}[];
    acceptance?:{before:Record<string,string>;after:Record<string,string>};
    status: string; snapshot?:string; terms?:string[]; reason?: string; changes?: Change[]; baseline?: Check;
    code_chars?: number; budget?:number;
    index?: {choices?:string[];files:number; functions?:number; reparsed:number; excluded:number; syntax_fallbacks:number; index_ms:number; search_ms:number};
    attempts?: {
        round?:number; status?:string; reason?:string; repeat_check?:Check; delta?: Record<string,string[]>; provider: string; served?: string; model?: string; elapsed_ms?: number;
        history_status?:string; estimate?: Quote; usage?: {total_tokens?: number; prompt_tokens?:number; completion_tokens?:number}; check?: Check;
    }[];
    ranking?: {path: string; reason: string; score: number; definition: boolean; line?:number; match?:string}[];
    evidence?: {path: string; start: number; end: number}[];
}
export function run(ctx: vscode.ExtensionContext, args: string[], error: string, onStage?:(stage:string,round:number)=>void,
    approve?:(q:Quote)=>Promise<string>): Promise<Result> {
    const {engine,python}=runtime(ctx);
    return new Promise((resolve, reject) => {
        const interactive=args.includes("--confirm-tokens");
        if(interactive && !approve){reject(new Error("缺少预算确认回调"));return;}
        const proc = spawn(python, ["-X","utf8","-m",["propose","verify"].includes(args[0])?"src.edit":args[0]==="challenge"?"src.challenge":args[0]==="reduce"?"src.reduce":args[0]==="amplify"?"src.amplify":"src.main", ...args, "--stdin"], {
            cwd: engine, windowsHide: true, timeout: onStage?330000:150000
        });
        let output = "", log = "";
        proc.stdout.setEncoding("utf8").on("data", chunk => output += chunk);
        let pending="";
        proc.stderr.setEncoding("utf8").on("data", chunk => {
            pending+=chunk;
            const parts=pending.split("\n");
            pending=parts.pop()??"";
            for(const line of parts){
                try {
                    const event=JSON.parse(line);
                    if(interactive && event.quote && approve){
                        const reply=(choice:string)=>{if(proc.stdin.writable){proc.stdin.write(choice+"\n");}};
                        approve(event.quote).then(reply,()=>reply("cancel"));
                    }
                    if(onStage && typeof event.stage==="string" && Number.isInteger(event.round)){
                        onStage(event.stage,event.round);
                    }
                } catch {log=(log+line).slice(-600);}
            }
        });
        proc.on("error", reject);
        proc.stdin.on("error", reject);
        proc.on("close", () => {
            try {resolve(JSON.parse(output));}
            catch {reject(new Error(log.slice(-600) || "后端超时或未返回有效结果，请检查 .venv"));}
        });
        if(interactive){proc.stdin.write(JSON.stringify(error)+"\n","utf8");}
        else {proc.stdin.end(error, "utf8");}
    });
}

// A single in-flight query is guaranteed by the command controller.
// Only static diagnosis is persistent. Repair runs in a separate process.
export class DiagnosticWorker implements vscode.Disposable {
    private process?: import("node:child_process").ChildProcessWithoutNullStreams;
    private pending?: {resolve:(result:Result)=>void;reject:(err:Error)=>void; timer:NodeJS.Timeout};
    private idle?: NodeJS.Timeout;
    constructor(private readonly ctx:vscode.ExtensionContext) {}
    private stop(message:string) {
        clearTimeout(this.idle);
        const old=this.process;
        this.process=undefined;
        old?.kill();
        const pending=this.pending;
        this.pending=undefined;
        if(pending) {clearTimeout(pending.timer); pending.reject(new Error(message));}
    }
    dispose(){this.stop("诊断已停止");}
    private start(){
        const {engine,python}=runtime(this.ctx);
        const child=spawn(python,["-X","utf8","-m","src.diagnose_worker"],{cwd:engine,windowsHide:true});
        this.process=child;
        let buffer="";
        const fail=(reason:Error|number|null)=>{
            if(this.process===child){this.stop("只读诊断进程退出，请检查 .venv ("+reason+")");}
        };
        child.on("error",fail);
        child.on("close",fail);
        child.stdin.on("error",fail);
        child.stdout.setEncoding("utf8").on("data",chunk=>{
            if(child!==this.process || !this.pending) {return;}
            buffer+=chunk;
            if(!buffer.includes("\n")) {return;}
            try{
                const data=JSON.parse(buffer);
                buffer="";
                clearTimeout(this.pending.timer);
                this.pending.resolve(data);
                this.pending=undefined;
                this.idle=setTimeout(()=>this.dispose(),120000);
                this.idle.unref();
            }catch{this.stop("诊断输出无效");}
        });
        child.stderr.resume();
    }
    query(root:string,focus:string,error:string,budget:number,variant="focused",refs?:ChangedRange[],entry?:Entry):Promise<Result>{
        if(this.pending) {return Promise.reject(new Error("诊断正在执行"));}
        clearTimeout(this.idle);
        if(!this.process){this.start();}
        return new Promise((resolve,reject)=>{
            this.pending={resolve,reject,timer:setTimeout(()=>this.stop("诊断超时"),60000)};
            this.process!.stdin.write(JSON.stringify({root,focus,error,budget,variant,refs,entry})+"\n","utf8");
        });
    }
}
