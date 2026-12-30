"use strict";
const host=acquireVsCodeApi();
const el=id=>document.getElementById(id);
const thread=el("thread"),draft=el("draft");
let live;
function send(type,data={}){host.postMessage({type,...data});}
function entry(label,text,role){
    const article=document.createElement("article");
    article.className=role;
    const head=document.createElement("strong");
    head.textContent=label;
    article.append(head);
    const body=document.createElement("div");
    article.append(body);
    thread.append(article);
    for(const [index,part] of text.split("\x60\x60\x60").entries()){
        const node=document.createElement(index%2?"pre":"span");
        node.textContent=part;
        body.append(node);
    }
    return body;
}
function action(label,type,id){
    const button=document.createElement("button");
    button.textContent=label;
    button.onclick=()=>send(type,{id});
    return button;
}
function preview(sources,choices=[]){
    const section=el("sources");
    section.replaceChildren();
    section.hidden=!sources.length&&!choices.length;
    if(choices.length){
        const block=document.createElement("details");
        block.open=true;
        const header=document.createElement("summary");
        header.textContent="找到同名定义 · 选择后重新检索";
        block.append(header);
        for(const key of choices){block.append(action(key,"resolve",key));}
        section.append(block);
    }
    if(!sources.length){return;}
    const summary=document.createElement("summary");
    summary.textContent="本轮 · "+sources.length+" 个片段 · "+sources.reduce((n,s)=>n+Array.from(s.text).length,0)+" 字符";
    const list=document.createElement("details");
    list.open=true;
    list.append(summary);
    const direct=s=>s.symbols?.some(symbol=>!symbol.route);
    if(sources.some(direct) && sources.some(s=>!direct(s))){
        list.append(action("只留定义片段","definitions"));
    }
    list.append(action("全部移除","discard"));
    for(const s of sources){
        const item=document.createElement("details");
        const heading=document.createElement("summary");
        heading.textContent=s.label;
        for(const symbol of s.symbols??[]){
            const badge=document.createElement("span");
            badge.className=symbol.complete?"whole":"partial";
            badge.textContent=symbol.name+(symbol.complete?" · 定义完整":" · 定义截断");
            heading.append(badge);
            if(symbol.route){
                const why=document.createElement("small");
                why.textContent="调用图 · "+symbol.route;
                heading.append(why);
            }
        }
        const code=document.createElement("pre");
        code.textContent=s.text;
        const reason=document.createElement("small");
        reason.textContent=s.match;
        item.append(heading,reason,code,action("定位","open",s.id),action("只留依赖链","chain",s.id),action("移除","drop",s.id));
        if(s.links?.length){
            const links=document.createElement("details");
            const title=document.createElement("summary");
            title.textContent="静态调用关系 · "+s.links.length+" 条（最多 12 条）";
            links.append(title);
            s.links.forEach((label,index)=>{
                const button=document.createElement("button");
                button.textContent=label;
                button.title="打开检索时的候选位置，不附加代码";
                button.onclick=()=>send("binding",{id:s.id,index});
                links.append(button);
            });
            item.append(links);
        }
        for(const sym of s.symbols??[]){
            if(sym.name.includes(".")){continue;}
            const trace=document.createElement("button");
            trace.textContent="追踪调用 · "+sym.name;
            trace.title="重新读取工作区，用入口和被调用函数替换当前片段。仅在本地执行。";
            trace.onclick=()=>send("trace",{id:s.id,line:sym.line});
            item.append(trace);
        }
        list.append(item);
    }
    section.append(list);
}
function refresh(){el("ask").disabled=draft.disabled||!draft.value.trim();}
window.addEventListener("message",({data:s})=>{
    if(s.type==="delta" && live){
        const tail=thread.scrollHeight-thread.scrollTop-thread.clientHeight<50;
        live.append(document.createTextNode(s.text));
        if(tail){thread.scrollTop=thread.scrollHeight;}
        return;
    }
    if(s.type!=="state"){return;}
    live=undefined;
    thread.replaceChildren();
    if(!s.history.length && !s.busy){
        entry("Code Medic","遇到失败测试？先点「只读诊断」，从修复记录继续。想试用时，可在更多工具中打开离线示例。\n\n仓库片段仅附加到本轮。发送前可检查问题、代码和历史。","welcome");
    }
    for(const turn of s.history){
        const body=entry(turn.role==="user"?"你":"Code Medic",turn.content,turn.role);
        for(const ref of turn.links??[]){
            body.append(action(ref.label,"open",ref.id));
        }
    }
    preview(s.sources,s.choices);
    el("follow").hidden=!s.follow;
    el("follow").title="重新读取上次应用的文件，替换当前片段 "+(s.follow??[]).join("、");
    el("mode").value=s.mode;
    const chat=s.mode==="chat",edit=s.mode==="edit",local=s.mode==="local";
    const ready=s.prepared && !local;
    el("phase").textContent=s.busy?(s.searching?"本地检索中":s.editing?"处理修改中":"正在处理"):
        chat?"不自动检索":local?"仅本机":ready?"2/2 核对片段":"1/2 描述任务";
    el("hints").textContent=[s.entryNote,s.hints.length?"本地线索 · "+s.hints.join(" · "):""].filter(Boolean).join(" · ");
    el("ask").textContent=chat?"发送 ↵":local?"本地定位 ↵":!ready?"查找代码 ↵":edit?"生成修改 ↵":"确认提问 ↵";
    el("contract").hidden=!edit;
    el("keywords").hidden=el("lookup").hidden=chat;
    el("attach").hidden=edit||local;
    if(s.busy && !s.searching && !s.editing){live=entry("Code Medic",s.partial,"assistant");}
    el("provider").value=s.provider;
    el("status").textContent=s.status;
    el("status").className=s.configured===false?"warn":"";
    el("health").disabled=s.checking;
    for(const id of ["diagnose","fix","resume","undo","challenge","review","report","sample"]){el(id).disabled=s.busy;}
    el("note").textContent=s.note;
    el("clip").hidden=el("remove").hidden=!s.selection;
    el("label").textContent="选区快照 · "+s.selection.length+" 字符";
    el("code").textContent=s.selection;
    if(el("keywords").value!==s.keywords){el("keywords").value=s.keywords;}
    if(draft.value!==s.draft){draft.value=s.draft;}
    if(el("checks").value!==s.checks){el("checks").value=s.checks;}
    el("clear").disabled=s.editing;
    for(const id of ["follow","mode","checks","keywords","draft","provider","attach","remove","lookup"]){el(id).disabled=s.busy;}

    for(const button of document.querySelectorAll("section button,article button")){button.disabled=s.busy;}
    el("stop").hidden=!s.busy||s.editing;
    el("ask").hidden=s.busy;
    refresh();
    thread.scrollTop=thread.scrollHeight;
});
for(const id of ["follow","attach","clear","remove","stop"]){el(id).onclick=()=>send(id);}
el("provider").onchange=e=>send("provider",{value:e.target.value});
el("checks").oninput=e=>send("checks",{text:e.target.value});
el("keywords").oninput=e=>{
    if(["repo","edit"].includes(el("mode").value)){
        el("ask").textContent="查找代码 ↵";el("phase").textContent="1/2 描述任务";
    }
    send("keywords",{text:e.target.value});
};
el("keywords").onkeydown=e=>{
    if(e.key==="Enter" && !e.isComposing && e.keyCode!==229){e.preventDefault();el("lookup").click();}
};
el("lookup").onclick=()=>send("lookup",{text:draft.value});
el("mode").onchange=e=>send("mode",{value:e.target.value});
el("ask").onclick=()=>send("task",{text:draft.value});
draft.oninput=()=>{if(["repo","edit"].includes(el("mode").value)){el("ask").textContent="查找代码 ↵";el("phase").textContent="1/2 描述任务";}refresh();send("draft",{text:draft.value});};
draft.onkeydown=e=>{
    if(e.key==="Enter" && !e.shiftKey && !e.isComposing && e.keyCode!==229){
        e.preventDefault();el("ask").click();
    }
};
el("health").onclick=()=>send("health");
for(const action of ["diagnose","fix","resume","undo","challenge","review","report","sample"]){el(action).onclick=()=>send("tool",{action});}
send("ready");
