import * as vscode from "vscode";
import {mkdtemp,mkdir,copyFile} from "node:fs/promises";
import {tmpdir} from "node:os";
import * as path from "node:path";
import {runtime} from "./setup";

export async function sampleCopy(engine:string){
    const demo=await mkdtemp(path.join(tmpdir(),"medic-checkout-"));
    await mkdir(path.join(demo,"shop"));
    await mkdir(path.join(demo,"tests"));
    for(const name of ["shop/quote.py","shop/rates.py","shop/receipt.py","tests/test_delivery.py"]){
        await copyFile(path.join(engine,"examples","checkout",name),path.join(demo,name));
    }
    return demo;
}

export function registerSample(ctx:vscode.ExtensionContext){
    ctx.subscriptions.push(vscode.commands.registerCommand("llm-code-medic.sample",async()=>{
        try{
            const {engine}=runtime(ctx);
            const go=await vscode.window.showInformationMessage(
                "在临时目录创建独立示例，不修改当前项目。新窗口中打开 Code Medic，点「验证修复」，输入 delivery_fee，选择 Agent · replay-feedback。无需密钥。",
                {modal:true},"打开示例");
            if(go!=="打开示例"){return;}
            const folder=await sampleCopy(engine);
            await vscode.commands.executeCommand("vscode.openFolder",vscode.Uri.file(folder),true);
        }catch(e){void vscode.window.showErrorMessage(String(e));}
    }));
}
