'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const os=require('node:os');
const crypto=require('node:crypto');
const resolver=require('./program-generation.cjs');

function fixture(t){
  const directory=fs.mkdtempSync(path.join(os.tmpdir(),'qpet-desktop-generation-'));
  t.after(()=>fs.rmSync(directory,{recursive:true,force:true}));
  const home=path.join(directory,'home'),anchor=path.join(directory,'suite'),job='a'.repeat(32),commit='b'.repeat(40);
  const candidate=path.join(anchor,'updates',job,'suite'),programRoot=path.join(candidate,'apps','qpet');
  const manifestFile=path.join(candidate,'state','qpet-program.json'),pointerFile=path.join(anchor,'state','local-upstream-active.json');
  const write=(file,value)=>{fs.mkdirSync(path.dirname(file),{recursive:true});fs.writeFileSync(file,typeof value==='string'?value:JSON.stringify(value));};
  const hash=file=>crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
  const legacyAssembly=path.join(home,'builds','retained','QPet.Panel.dll'),legacyDotnet=path.join(directory,'system-runtime','dotnet.exe');
  write(legacyAssembly,'retained panel');write(legacyDotnet,'retained dotnet');
  write(path.join(home,'desktop','runtime.json'),{assembly:legacyAssembly,dotnet:legacyDotnet,qpetHome:home});
  write(path.join(home,'suite-location.json'),{schemaVersion:1,root:anchor});
  write(path.join(anchor,'state','install.json'),{schemaVersion:1,root:anchor,qpetHome:home});
  write(path.join(candidate,'state','install.json'),{schemaVersion:1,root:candidate,qpetHome:home,localUpdateRoot:anchor,repositoryCommit:commit});
  write(path.join(candidate,'state','local-upstream-owner.json'),{schemaVersion:1,anchorRoot:anchor,generation:job});
  const assembly=path.join(programRoot,'panel','QPet.Panel.dll'),dotnet=path.join(candidate,'runtime','dotnet','dotnet.exe');
  const files={};write(dotnet,'candidate host');
  for(const relative of ['panel/QPet.Panel.dll','panel/QPet.Panel.deps.json','panel/QPet.Panel.runtimeconfig.json',
    'desktop/package.json','desktop/main.cjs','desktop/program-generation.cjs','desktop/preload.cjs','desktop/window-geometry.cjs',
    'desktop/node_modules/electron/dist/electron.exe']){
    const file=path.join(programRoot,...relative.split('/'));write(file,relative);files[relative]=hash(file);
  }
  write(path.join(programRoot,'desktop','runtime.json'),{assembly,dotnet,qpetHome:home,qpetProgramManifest:manifestFile});
  files['desktop/runtime.json']=hash(path.join(programRoot,'desktop','runtime.json'));
  const manifest={schemaVersion:1,root:candidate,qpetHome:home,programRoot,sourceCommit:commit,
    assembly:'panel/QPet.Panel.dll',desktop:'desktop',dotnet,dotnetSha256:hash(dotnet),files};
  write(manifestFile,manifest);
  const pointer={schemaVersion:1,anchorRoot:anchor,activeRoot:candidate,previousRoot:anchor,qpetHome:home,generation:job,
    sourceCommit:commit,activatedAt:new Date().toISOString()};
  return {home,anchor,candidate,programRoot,assembly,dotnet,legacyAssembly,manifestFile,pointerFile,manifest,pointer,write,hash};
}

test('real restart and rollback resolve one program generation and retain old and new private data',t=>{
  const f=fixture(t),privateFile=path.join(f.home,'social','settings.json');
  f.write(privateFile,'private exact bytes');const before=f.hash(privateFile);
  assert.equal(resolver.resolve({home:f.home}).assembly,f.legacyAssembly);
  f.write(f.pointerFile,f.pointer);
  const selected=resolver.resolve({home:f.home});
  assert.equal(selected.assembly,f.assembly);assert.equal(selected.dotnet,f.dotnet);assert.equal(selected.home,f.home);
  assert.equal(resolver.resolve({home:f.home,configuredRoot:f.candidate}).assembly,f.assembly);
  const history=path.join(f.candidate,'instances','maibot','history.json');f.write(history,'new conversation');
  fs.unlinkSync(f.pointerFile);
  assert.equal(resolver.resolve({home:f.home,configuredRoot:f.candidate}).assembly,f.legacyAssembly);
  assert.equal(f.hash(privateFile),before);assert.equal(fs.readFileSync(history,'utf8'),'new conversation');assert.ok(fs.existsSync(f.assembly));
});

test('desktop refuses changed program bytes, unlisted code and mismatched activation SHA',t=>{
  const f=fixture(t);f.write(f.pointerFile,f.pointer);
  f.write(f.assembly,'tampered');assert.throws(()=>resolver.resolve({home:f.home}));
  f.write(f.assembly,'panel/QPet.Panel.dll');
  f.write(f.dotnet,'tampered host');assert.throws(()=>resolver.resolve({home:f.home}));f.write(f.dotnet,'candidate host');
  const extra=path.join(f.programRoot,'extra.cjs');f.write(extra,'unlisted code');assert.throws(()=>resolver.resolve({home:f.home}));fs.unlinkSync(extra);
  f.write(f.pointerFile,{...f.pointer,sourceCommit:'c'.repeat(40)});assert.throws(()=>resolver.resolve({home:f.home}));
  fs.unlinkSync(f.pointerFile);assert.equal(resolver.resolve({home:f.home}).assembly,f.legacyAssembly);
});

test('candidate cannot fall back without a manifest or traverse an external linked program directory',t=>{
  const f=fixture(t);f.write(f.pointerFile,f.pointer);
  fs.unlinkSync(f.manifestFile);assert.throws(()=>resolver.resolve({home:f.home}));f.write(f.manifestFile,f.manifest);
  const external=path.join(f.home,'external-code');fs.mkdirSync(external);
  const link=path.join(f.programRoot,'linked-code');
  fs.symlinkSync(external,link,process.platform==='win32'?'junction':'dir');
  assert.throws(()=>resolver.resolve({home:f.home}));
  fs.unlinkSync(link);assert.equal(resolver.resolve({home:f.home}).assembly,f.assembly);
});
