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
    references?:{kind:"definition"|"caller";name:string;via:string;at:number;path:string;line:number;sha:string}[];
    graphSnapshot?:string;
    symbols?:{name:string;complete:boolean;line:number;route?:string}[];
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
type PriceRange=[string,string];
type Price={currency:string;as_of:string;source:string;expected:PriceRange|null;input:PriceRange;reserved:PriceRange};
function money(range:PriceRange){
    const clean=(x:string)=>x.includes(".")?x.replace(/0+$/,"").replace(/\.$/,""):x;
    return range[0]===range[1]?clean(range[0]):range.map(clean).join("–");
}
export function priceLabel(p?:Price|null){
    if(!p){return "模型价格未知，无法估费";}
    const preview=p.expected?"本轮参考 "+money(p.expected):"仅输入 "+money(p.input)+"，输出样本不足或未启用预测";
    return p.currency+" · "+preview+" · 预留对应 "+money(p.reserved)+"（按未命中缓存）";
}
export function costLabel(cost:Result["cost"]){
    if(!cost){return "实际价格或计量信息不足，无法核算总费用";}
    const tier=cost.currency==="USD"?"付费层参考，未核实免费额度":"空闲至高峰时段";
    return "按用量折算 "+cost.currency+" "+money(cost.range)+" · "+tier+(cost.cache_unknown?" · 缓存命中数未知":"")+" · 非账单";
}
type Decision={origins?:{path:string;candidate:number;original:number}[];action:string;reason:string;fixed?:number;remaining?:number;regressions?:number};
export interface Quote {
    decision?:Decision; ranges?:string[]; additional_ranges?:string[];
    price?:Price|null;
    forecast?:Forecast;
    model:string; margin:number; input:number; output_limit:number; reserved:number; round:number; rounds:number;
    can_fit:boolean; blocks:number; packed?:{paths:string[];before:number;from_blocks:number;from_chars:number};
    allowance:number|null; held:number; required_edits:number;
    remaining:number|null; spent:number|null; over:boolean; can_shrink:boolean;
    parts:{system:number;failure:number;files:number;feedback?:number};
}
type Comparison={forecast_delta?:number|null;reserve_delta?:number|null;at_output_limit?:boolean};
export function comparisonLabel(c?:Comparison) {
    if(!c){return "";}
    const items:string[]=[];
    const delta=c.forecast_delta;
    if(delta!=null){items.push(delta===0?"实际与历史参考一致":"实际比历史参考"+(delta>0?"多 ":"少 ")+Math.abs(delta)+" Token");}
    if(c.reserve_delta!=null && c.reserve_delta>0){items.push("超过本轮预留 "+c.reserve_delta+" Token");}
    if(c.at_output_limit){items.push("达到输出上限，请检查补丁是否完整");}
    return items.join(" · ");
}
type Origin="added"|"modified"|"unchanged"|"unknown";
type ReplayCase={origin:Origin;case:string;kind:string;type:string;site:string};
export interface Result {
    draftOutcomes?:{assertions:number;others:number;both:number;skipped:number};
    replay?:{token:string;base:string;sources:string[];suite:string[]};
    definitions?:{path:string;line:number;name:string;origin:Origin;assertions:number;others:number;both:number;skipped:number}[];
    unmapped?:number;
    assertions?:ReplayCase[];others?:ReplayCase[];both?:number;skipped?:number;
    cost?:{currency:string;range:PriceRange;cache_unknown:boolean;as_of:string}|null;
    meter?: {known:number;missing:number;limit:number|null;over:boolean|null};
    reduction?: {original:number; value:string|unknown[]; valueJson:string; calls:number;
        relation?:string; otherJson?:string; leftJson?:string; rightJson?:string;
        status:"minimal"|"budget"|"inconclusive"; failure:string};
    planId?:string;batchSize?:number;offset?:number;baselineId?:string;
    stage?:{base:string;token:string;notes:string[];locations:string[];changed:number};
    reviewed?:string;filename?:string;code?:string;matrix?:number[][];selected?:number[];covered?:number;targets?:[string,number,number][];
    probes?:{seed?:[string,unknown[]];col:number;path:string;line:number;old:string;new:string;hint:string;status:string;failed:string[]}[];
    total?:number; passed?:number;
    limited?:boolean;
    sources?:Excerpt[];
    edits?:{path:string;old:string;new:string}[];
    acceptance?:{before:Record<string,string>;after:Record<string,string>};
    status: string; snapshot?:string; terms?:string[]; reason?: string; changes?: Change[]; baseline?: Check;
    code_chars?: number; budget?:number;
    index?: {entry?:{name:string;path:string;line:number;terms:string[]};hintState?:string;choices?:string[];files:number; functions?:number; reparsed:number; excluded:number; syntax_fallbacks:number; index_ms:number; search_ms:number};
    decisions?:Decision[];
    attempts?: {
        ranges?:string[]; additional_ranges?:string[];
        round?:number; status?:string; reason?:string; rejection?:string; repeat_check?:Check; delta?: Record<string,string[]>; provider: string; served?: string; model?: string; elapsed_ms?: number;
        comparison?:Comparison; history_status?:string; estimate?: Quote; usage?: {total_tokens?: number; prompt_tokens?:number; completion_tokens?:number}; check?: Check;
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
        const proc = spawn(python, ["-X","utf8","-m",["propose","verify"].includes(args[0])?"src.edit":args[0]==="replay"?"src.replay":args[0]==="challenge"?"src.challenge":args[0]==="reduce"?"src.reduce":args[0]==="amplify"?"src.amplify":"src.main", ...args, "--stdin"], {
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
    query(root:string,focus:string,error:string,budget:number,variant="focused",refs?:ChangedRange[],entry?:Entry,hints?:string[]):Promise<Result>{
        if(this.pending) {return Promise.reject(new Error("诊断正在执行"));}
        clearTimeout(this.idle);
        if(!this.process){this.start();}
        return new Promise((resolve,reject)=>{
            this.pending={resolve,reject,timer:setTimeout(()=>this.stop("诊断超时"),60000)};
            this.process!.stdin.write(JSON.stringify({root,focus,error,budget,variant,refs,entry,hints})+"\n","utf8");
        });
    }
}
