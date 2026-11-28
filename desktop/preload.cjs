'use strict';
const {contextBridge,ipcRenderer}=require('electron');
window.addEventListener('DOMContentLoaded',()=>{
  const stage=document.getElementById('stage');if(!stage)return;
  const report=()=>ipcRenderer.send('qpet:ready',{renderer:stage.dataset.renderer||'loading',modelReady:stage.dataset.modelReady==='true'});
  new MutationObserver(report).observe(stage,{attributes:true,attributeFilter:['data-renderer','data-model-ready']});report();
});
contextBridge.exposeInMainWorld('qPetDesktop',Object.freeze({
  setExpanded: value=>ipcRenderer.send('qpet:expanded',value===true),
  setPinned: value=>ipcRenderer.send('qpet:pinned',value===true),
  openSettings: ()=>ipcRenderer.send('qpet:settings'),
  hide: ()=>ipcRenderer.send('qpet:hide'),
  reconnect: ()=>ipcRenderer.send('qpet:reconnect'),
  quit: ()=>ipcRenderer.send('qpet:quit')
}));
