// Hide a line suffix and compare two rankers on identical in-file candidates.
const {localTail}=require("../extension/out/localTail");
const {readFileSync,readdirSync}=require("node:fs");
const path=require("node:path");
const dataset=process.argv.includes("--tests")?"tests/unit":"src";
const dir=path.join(__dirname,"..",dataset);
const files=readdirSync(dir).filter(f=>f.endsWith(".py")).sort();
for(const cut of [4,8,12]){
    const metrics={dataset,cut,files:files.length,targets:0,suggested:0,nearestExact:0,contextExact:0,changed:0,automatic:0,automaticExact:0};
    for(const file of files){
        const lines=readFileSync(path.join(dir,file),"utf8").split(/\r?\n/);
        for(let row=0;row<lines.length;row++){
            const raw=lines[row].trimEnd(),text=raw.trimStart();
            if(text.startsWith("#") || text.length<cut+3 || raw.length>160){continue;}
            const prefix=raw.slice(0,raw.length-text.length+cut);
            if(prefix.trim().length<4){continue;}
            const start=Math.max(0,row-120),sample=lines.slice(start,row+121);
            sample[row-start]=prefix;
            const nearest=localTail(sample,row-start,false),context=localTail(sample,row-start);
            const auto=localTail(sample,row-start,true,true);
            if(auto){metrics.automatic++;}
            if(prefix+auto===raw){metrics.automaticExact++;}
            metrics.targets++;
            if(context){metrics.suggested++;}
            if(context!==nearest){metrics.changed++;}
            if(prefix+nearest===raw){metrics.nearestExact++;}
            if(prefix+context===raw){metrics.contextExact++;}
        }
    }
    console.log(JSON.stringify(metrics));
}
