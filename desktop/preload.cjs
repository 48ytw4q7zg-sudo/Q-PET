'use strict';
const {contextBridge,ipcRenderer}=require('electron');
window.addEventListener('DOMContentLoaded',()=>{
  const stage=document.getElementById('stage');if(!stage)return;
  const report=()=>ipcRenderer.send('qpet:ready',{renderer:stage.dataset.renderer||'loading',modelReady:stage.dataset.modelReady==='true'});
  new MutationObserver(report).observe(stage,{attributes:true,attributeFilter:['data-renderer','data-model-ready']});report();
});
contextBridge.exposeInMainWorld('qPetDesktop',Object.freeze({
  getWindowState: ()=>ipcRenderer.invoke('qpet:window-state'),
  onWindowState: callback=>{const listener=(_event,state)=>callback(state);ipcRenderer.on('qpet:window-state',listener);return ()=>ipcRenderer.removeListener('qpet:window-state',listener);},
  setSize: value=>ipcRenderer.send('qpet:size',value),
  setSizeLevel: value=>ipcRenderer.send('qpet:size-level',value),
  onCursor: callback=>{const listener=(_event,point)=>callback(point);ipcRenderer.on('qpet:cursor',listener);return ()=>ipcRenderer.removeListener('qpet:cursor',listener);},
  setHitTest: result=>ipcRenderer.send('qpet:hit-test',result),
  setInputCapture: value=>ipcRenderer.send('qpet:input-capture',value===true),
  setTaskCount: value=>ipcRenderer.send('qpet:task-count',value),
  startPointer: mode=>ipcRenderer.send('qpet:pointer-start',mode),
  updatePointer: ()=>ipcRenderer.send('qpet:pointer-update'),
  endPointer: ()=>ipcRenderer.send('qpet:pointer-end'),
  setExpanded: (value,kind)=>ipcRenderer.send('qpet:expanded',value===true,kind==='tasks'?'tasks':'chat'),
  setPinned: value=>ipcRenderer.send('qpet:pinned',value===true),
  openSettings: ()=>ipcRenderer.send('qpet:settings'),
  openMaintenance: ()=>ipcRenderer.send('qpet:maintenance'),
  hide: ()=>ipcRenderer.send('qpet:hide'),
  reconnect: ()=>ipcRenderer.send('qpet:reconnect'),
  quit: ()=>ipcRenderer.send('qpet:quit')
}));
