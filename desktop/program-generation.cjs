'use strict';
const nativeFs=require('node:fs');
const nativePath=require('node:path');
const nativeCrypto=require('node:crypto');

// This module only reads installation evidence. A single suite pointer selects
// both programs and components; it never mutates the stable personal home.
function createResolver({fs=nativeFs,path=nativePath,crypto=nativeCrypto}={}){
  const fail=()=>{throw new Error('Invalid Q-PET program generation');};
  const commit=/^[a-f0-9]{40}$/,hash=/^[a-f0-9]{64}$/,job=/^[a-f0-9]{32}$/;
  const same=(a,b)=>process.platform==='win32'?a.toLowerCase()===b.toLowerCase():a===b;
  function absolute(value){
    if(typeof value!=='string'||!path.isAbsolute(value)||/[\0\r\n]/.test(value))fail();
    return path.resolve(value);
  }
  function plain(value){
    let current=absolute(value);
    while(true){
      try{if(fs.lstatSync(current).isSymbolicLink())fail();}catch(error){if(error.code!=='ENOENT')throw error;}
      const parent=path.dirname(current);if(parent===current)break;current=parent;
    }
    return value;
  }
  function read(file){
    plain(file);
    try{
      if(fs.statSync(file).size>4*1024*1024)fail();
      const value=JSON.parse(fs.readFileSync(file,'utf8'));
      if(!value||typeof value!=='object'||Array.isArray(value))fail();
      return value;
    }catch(error){if(error.code==='ENOENT')return null;throw error;}
  }
  function relative(root,name){
    if(typeof name!=='string'||!name||name.length>1024||/[\\:\0\r\n]/.test(name)||
      name.split('/').some(part=>!part||part==='.'||part==='..'||/[ .]$/.test(part)))fail();
    const file=path.resolve(root,...name.split('/'));
    if(!same(file.slice(0,root.length+1),root+path.sep))fail();
    return plain(file);
  }
  function digest(file){
    const hash=crypto.createHash('sha256'),buffer=Buffer.allocUnsafe(64*1024),handle=fs.openSync(file,'r');
    try{
      let position=0,count;
      while((count=fs.readSync(handle,buffer,0,buffer.length,position))>0){hash.update(buffer.subarray(0,count));position+=count;}
      return hash.digest('hex');
    }finally{fs.closeSync(handle);}
  }
  function owned(root,home){
    const value=read(path.join(root,'state','install.json'));
    if(!value||value.schemaVersion!==1||!same(absolute(value.root),root)||!same(absolute(value.qpetHome),home)||
      fs.existsSync(path.join(root,'state','relocation-pending.json')))fail();
    return value;
  }
  function anchorFor(root,home){
    const value=owned(root,home),anchor=value.localUpdateRoot?absolute(value.localUpdateRoot):root;
    if(same(root,anchor))return anchor;
    const generation=path.basename(path.dirname(root));
    if(!job.test(generation)||!same(root,path.join(anchor,'updates',generation,'suite')))fail();
    owned(anchor,home);
    const owner=read(path.join(root,'state','local-upstream-owner.json'));
    if(!owner||owner.schemaVersion!==1||!same(absolute(owner.anchorRoot),anchor)||owner.generation!==generation)fail();
    return anchor;
  }
  function legacy(root,home){
    const desktop=path.join(home,'desktop'),runtime=read(path.join(desktop,'runtime.json'));
    if(!runtime)return null;
    const assembly=plain(absolute(runtime.assembly)),dotnet=plain(absolute(runtime.dotnet));
    const builds=path.join(home,'builds')+path.sep;
    if(!same(assembly.slice(0,builds.length),builds)||path.basename(assembly)!=='QPet.Panel.dll'||
      path.basename(dotnet).toLowerCase()!=='dotnet.exe'||!fs.existsSync(assembly)||!fs.existsSync(dotnet)||
      (runtime.qpetHome&&!same(absolute(runtime.qpetHome),home)))fail();
    return {root,home,programRoot:home,assembly,desktop,dotnet,electron:path.join(desktop,'node_modules','electron','dist','electron.exe'),sourceCommit:'',legacy:true};
  }
  function atRoot(root,home,verifyFiles=true){
    root=absolute(root);home=absolute(home);plain(root);plain(home);
    const installation=owned(root,home),manifest=read(path.join(root,'state','qpet-program.json'));
    if(!manifest){
      if(installation.localUpdateRoot&&!same(absolute(installation.localUpdateRoot),root))fail();
      return legacy(root,home);
    }
    const programRoot=path.join(root,'apps','qpet');
    if(manifest.schemaVersion!==1||!commit.test(manifest.sourceCommit)||manifest.sourceCommit!==installation.repositoryCommit||
      !same(absolute(manifest.root),root)||!same(absolute(manifest.qpetHome),home)||!same(absolute(manifest.programRoot),programRoot)||
      manifest.assembly!=='panel/QPet.Panel.dll'||manifest.desktop!=='desktop'||!manifest.files||
      typeof manifest.files!=='object'||Array.isArray(manifest.files))fail();
    const dotnet=plain(absolute(manifest.dotnet)),runtimeRoot=path.join(root,'runtime')+path.sep;
    if(!same(dotnet.slice(0,runtimeRoot.length),runtimeRoot)||path.basename(dotnet).toLowerCase()!=='dotnet.exe'||
      !fs.existsSync(dotnet)||!hash.test(manifest.dotnetSha256))fail();
    const entries=Object.entries(manifest.files),seen=new Set();
    if(entries.length<10||entries.length>25000)fail();
    for(const [name,checksum] of entries){
      if(seen.has(name.toLowerCase())||typeof checksum!=='string'||!hash.test(checksum))fail();
      seen.add(name.toLowerCase());const file=relative(programRoot,name);
      if(!fs.statSync(file).isFile()||(verifyFiles&&digest(file)!==checksum))fail();
    }
    for(const name of ['panel/QPet.Panel.dll','panel/QPet.Panel.deps.json','panel/QPet.Panel.runtimeconfig.json',
      'desktop/package.json','desktop/main.cjs','desktop/program-generation.cjs','desktop/preload.cjs','desktop/window-geometry.cjs',
      'desktop/runtime.json','desktop/node_modules/electron/dist/electron.exe'])if(!seen.has(name.toLowerCase()))fail();
    if(verifyFiles){
      if(digest(dotnet)!==manifest.dotnetSha256)fail();
      const actual=new Set(),pending=[programRoot];
      while(pending.length){
        const directory=pending.pop();
        for(const name of fs.readdirSync(directory)){
          const file=plain(path.join(directory,name)),stat=fs.statSync(file);
          if(stat.isDirectory())pending.push(file);else if(stat.isFile())actual.add(path.relative(programRoot,file).split(path.sep).join('/').toLowerCase());else fail();
        }
      }
      if(actual.size!==seen.size||[...actual].some(name=>!seen.has(name)))fail();
    }
    const assembly=relative(programRoot,'panel/QPet.Panel.dll'),desktop=path.join(programRoot,'desktop');
    const runtime=read(path.join(desktop,'runtime.json'));
    if(!runtime||!same(absolute(runtime.assembly),assembly)||!same(absolute(runtime.dotnet),dotnet)||
      !same(absolute(runtime.qpetHome),home)||!same(absolute(runtime.qpetProgramManifest),path.join(root,'state','qpet-program.json')))fail();
    return {root,home,programRoot,assembly,desktop,dotnet,electron:path.join(desktop,'node_modules','electron','dist','electron.exe'),sourceCommit:manifest.sourceCommit,legacy:false};
  }
  function resolve({home,configuredRoot,verifyFiles=true}){
    home=plain(absolute(home));
    let configured=configuredRoot||read(path.join(home,'suite-location.json'))?.root;
    if(!configured&&fs.existsSync(path.join(home,'suite','state','install.json')))configured=path.join(home,'suite');
    if(!configured)return legacy('',home);
    const root=absolute(configured);
    if(!fs.existsSync(path.join(root,'state','install.json'))&&!fs.existsSync(path.join(root,'state','local-upstream-active.json')))return legacy('',home);
    const anchor=anchorFor(root,home),pointer=read(path.join(anchor,'state','local-upstream-active.json'));
    if(!pointer)return atRoot(anchor,home,verifyFiles);
    const target=path.join(anchor,'updates',String(pointer.generation),'suite');
    if(pointer.schemaVersion!==1||!job.test(pointer.generation)||!commit.test(pointer.sourceCommit)||
      !same(absolute(pointer.anchorRoot),anchor)||!same(absolute(pointer.qpetHome),home)||
      !same(absolute(pointer.activeRoot),target)||!same(anchorFor(target,home),anchor))fail();
    const selected=atRoot(target,home,verifyFiles);
    if(!selected||selected.sourceCommit!==pointer.sourceCommit)fail();
    return selected;
  }
  return {resolve,atRoot};
}
module.exports={...createResolver(),createResolver};
