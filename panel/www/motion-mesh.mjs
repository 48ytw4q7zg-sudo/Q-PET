// Every pose uses the same reference vertices, with its own measured texture coordinates.
let shared;
export function loadMotionMesh(){
  if(!shared)shared=readMesh().catch(error=>{shared=null;throw error;});
  return shared;
}
async function readMesh(){
  const [header,data]=await Promise.all([fetch('/hd/motion.json'),fetch('/hd/motion-grid.bin')]);
  if(!header.ok||!data.ok)throw new Error('动作位移数据尚未载入。');
  const m=await header.json(),raw=await data.arrayBuffer();
  const {columns:cols,rows}=m,n=cols*rows;
  if(m.version!==1||cols!==33||rows!==37||m.unit!==32767||m.poses.length!==105||raw.byteLength!==105*n*4)throw new Error('动作网格格式无效。');
  const dataHash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',raw)),v=>v.toString(16).padStart(2,'0')).join('');
  if(dataHash!==m.sha256)throw new Error('动作网格与角色素材版本不一致。');
  const words=new DataView(raw),poses=new Map(),indices=new Uint16Array((cols-1)*(rows-1)*6);
  const coreRows=[0,12,24,32,40,48,56,64,80,104,136,172,208];
  const coarse=new Uint16Array(n),weights=new Float32Array(n*2),rest=new Float32Array(234);
  for(let y=0;y<13;y++)for(let x=0;x<9;x++){const i=(y*9+x)*2;rest[i]=x/4-1;rest[i+1]=1-coreRows[y]/104;}
  let j=0;
  for(let y=0;y<rows;y++)for(let x=0;x<cols;x++){
    const k=y*cols+x,u=x/(cols-1),v=y/(rows-1),cx=Math.min(7,Math.floor(u*8));
    let cy=0;while(cy<11&&coreRows[cy+1]<v*208)cy++;
    coarse[k]=(cy*9+cx)*2;weights[2*k]=u*8-cx;weights[2*k+1]=(v*208-coreRows[cy])/(coreRows[cy+1]-coreRows[cy]);
    if(x<cols-1&&y<rows-1){indices.set([k,k+1,k+cols+1,k,k+cols+1,k+cols],j);j+=6;}
  }
  m.poses.forEach((name,p)=>{
    const uv=new Float32Array(n*2);let off=p*n*4;
    for(let y=0;y<rows;y++)for(let x=0;x<cols;x++){
      const k=(y*cols+x)*2;uv[k]=x/(cols-1)+words.getInt16(off,true)/m.unit;
      uv[k+1]=y/(rows-1)+words.getInt16(off+2,true)/m.unit;off+=4;
    }poses.set(name,uv);
  });
  return {poses,indices,cols,rows,rest,coarse,weights};
}

export function positionMesh(mesh,uv,opacity,coreClip,output,fitX=1,fitY=1){
  const [a,b,c,d]=uv,[wa,wb,wc,wd]=opacity;
  for(let i=0;i<mesh.coarse.length;i++){
    const k=2*i;let dx=0,dy=0;
    if(coreClip){
      const n=mesh.coarse[i],fx=mesh.weights[k],fy=mesh.weights[k+1],r=mesh.rest;
      const q0=(1-fx)*(1-fy),q1=fx*(1-fy),q2=(1-fx)*fy,q3=fx*fy;
      dx=q0*(coreClip[n]-r[n])+q1*(coreClip[n+2]-r[n+2])+q2*(coreClip[n+18]-r[n+18])+q3*(coreClip[n+20]-r[n+20]);
      dy=q0*(coreClip[n+1]-r[n+1])+q1*(coreClip[n+3]-r[n+3])+q2*(coreClip[n+19]-r[n+19])+q3*(coreClip[n+21]-r[n+21]);
    }
    output[k]=(2*(wa*a[k]+wb*b[k]+wc*c[k]+wd*d[k])-1+dx)*fitX;
    output[k+1]=(1-2*(wa*a[k+1]+wb*b[k+1]+wc*c[k+1]+wd*d[k+1])+dy)*fitY;
  }
  return output;
}
