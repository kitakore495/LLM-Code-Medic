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
        entry("Code Medic","选中代码后点击「＋ 选区」，或右键选择「解释选中代码」。\n\n仅发送经你确认的问题、选区和最近两轮对话。不会自动读取仓库。","welcome");
    }
    for(const turn of s.history){
        entry(turn.role==="user"?"你":"Code Medic",turn.content,turn.role);
    }
    if(s.busy){live=entry("Code Medic",s.partial,"assistant");}
    el("provider").value=s.provider;
    el("note").textContent=s.note;
    el("clip").hidden=el("remove").hidden=!s.selection;
    el("label").textContent="选区快照 · "+s.selection.length+" 字符";
    el("code").textContent=s.selection;
    if(draft.value!==s.draft){draft.value=s.draft;}
    for(const id of ["draft","provider","attach","remove"]){el(id).disabled=s.busy;}
    el("stop").hidden=!s.busy;
    el("ask").hidden=s.busy;
    refresh();
    thread.scrollTop=thread.scrollHeight;
});
for(const id of ["attach","clear","remove","stop"]){el(id).onclick=()=>send(id);}
el("provider").onchange=e=>send("provider",{value:e.target.value});
el("ask").onclick=()=>send("ask",{text:draft.value});
draft.oninput=()=>{refresh();send("draft",{text:draft.value});};
draft.onkeydown=e=>{
    if(e.key==="Enter" && !e.shiftKey && !e.isComposing && e.keyCode!==229){
        e.preventDefault();el("ask").click();
    }
};
send("ready");
