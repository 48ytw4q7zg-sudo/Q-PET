'use strict';
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const heightOf = width => Math.round(width * 13 / 12);

// 2560 × 1600 为角色大小的基准分辨率
const BASE_WIDTH = 2560;
const BASE_HEIGHT = 1600;
const BASE_MIN_WIDTH = 217;
const BASE_MAX_WIDTH = 1000;

// 按当前显示器的物理分辨率缩放目标范围，使 217～369 在任何 DPI 下对应相同的物理尺寸。
// displayBounds 为 Electron DIP 坐标；scaleFactor 为该显示器的 Windows 缩放（1.5 即 150%）。
function limits(displayBounds, scaleFactor = 1) {
  const factor = Number.isFinite(scaleFactor) && scaleFactor > 0 ? scaleFactor : 1;
  const physicalWidth = displayBounds.width * factor, physicalHeight = displayBounds.height * factor;
  const scale = Math.min(physicalWidth / BASE_WIDTH, physicalHeight / BASE_HEIGHT);
  const targetMin = Math.round(Math.round(BASE_MIN_WIDTH * scale) / factor);
  const targetMax = Math.round(Math.round(BASE_MAX_WIDTH * scale) / factor);
  const screenMax = Math.max(1, Math.floor(Math.min(displayBounds.width / 4, Math.floor(displayBounds.height / 4) * 12 / 13)));
  const maxWidth = Math.min(targetMax, screenMax);
  const minWidth = Math.min(targetMin, maxWidth);
  return {minWidth, maxWidth};
}
function widthOf(width, displayBounds, scaleFactor) {
  const {minWidth, maxWidth} = limits(displayBounds, scaleFactor);
  return clamp(Math.round(width), minWidth, maxWidth);
}

function restore(saved, primary, displays, workAreas = displays, displayBounds = displays, primaryBounds = primary, scaleFactors = [], primaryScaleFactor = 1) {
  const raw = Number.isFinite(saved?.width) ? saved.width : 240;
  const areaIndex = workAreas.findIndex(d => Number.isFinite(saved?.x) && Number.isFinite(saved?.y) && saved.x >= d.x && saved.x < d.x + d.width && saved.y >= d.y && saved.y < d.y + d.height);
  const bounds = areaIndex >= 0 ? displayBounds[areaIndex] : primaryBounds;
  const factor = areaIndex >= 0 ? scaleFactors[areaIndex] : primaryScaleFactor;
  const width = widthOf(raw, bounds, factor);
  const x = Number.isFinite(saved?.x) ? Math.round(saved.x) : primary.x + primary.width - width - 16;
  const y = Number.isFinite(saved?.y) ? Math.round(saved.y) : primary.y + primary.height - heightOf(width) - 16;
  const avatar = {x,y,width,pinned:saved?.pinned !== false};
  return reachable(avatar, displays);
}
function reachable(avatar, displays) {
  // Keep the head accessible after unplugging a display, including layouts with negative origins.
  const headX = avatar.x + avatar.width / 2, headY = avatar.y + heightOf(avatar.width) / 4;
  const height=heightOf(avatar.width);
  const covered=displays.reduce((area,d)=>area+
    Math.max(0,Math.min(avatar.x+avatar.width,d.x+d.width)-Math.max(avatar.x,d.x))*
    Math.max(0,Math.min(avatar.y+height,d.y+d.height)-Math.max(avatar.y,d.y)),0);
  if(covered>=avatar.width*height)return avatar;
  const owner=displays.find(d=>headX>=d.x&&headX<d.x+d.width&&headY>=d.y&&headY<d.y+d.height);
  if(owner){
    if(avatar.width>owner.width||height>owner.height)return avatar;
    return {...avatar,x:clamp(avatar.x,owner.x,owner.x+owner.width-avatar.width),y:clamp(avatar.y,owner.y,owner.y+owner.height-height)};
  }
  const candidates = displays.map(d => {
    const x = clamp(headX, d.x+16, d.x+d.width-16), y = clamp(headY, d.y+16, d.y+d.height-16);
    return {x,y,distance:(headX-x)**2+(headY-y)**2};
  });
  const target = candidates.sort((a,b)=>a.distance-b.distance)[0];
  if(!target)return avatar;
  const placed={...avatar,x:Math.round(avatar.x+target.x-headX),y:Math.round(avatar.y+target.y-headY)};
  const targetDisplay=displays.find(d=>target.x>=d.x&&target.x<d.x+d.width&&target.y>=d.y&&target.y<d.y+d.height);
  return targetDisplay&&placed.width<=targetDisplay.width&&height<=targetDisplay.height?{...placed,
    x:clamp(placed.x,targetDisplay.x,targetDisplay.x+targetDisplay.width-placed.width),y:clamp(placed.y,targetDisplay.y,targetDisplay.y+targetDisplay.height-height)}:placed;
}
function resize(avatar, requested, displayBounds, scaleFactor) {
  if (!Number.isFinite(requested)) return avatar;
  const width = widthOf(requested, displayBounds, scaleFactor);
  return {...avatar,width,x:Math.round(avatar.x+(avatar.width-width)/2),y:Math.round(avatar.y+(heightOf(avatar.width)-heightOf(width))/2)};
}
function layout(avatar, display, expanded, taskCount) {
  const {x,y,width}=avatar, height=heightOf(width);
  if(expanded) {
    const w=Math.min(display.width,Math.max(430,width)), h=Math.min(display.height,Math.max(510,height));
    return {bounds:{x:clamp(x+width-w,display.x,display.x+display.width-w),y:clamp(y+height-h,display.y,display.y+display.height-h),width:w,height:h},notificationSpace:0,notificationSide:'above'};
  }
  const count=clamp(taskCount,0,3);
  if(!count)return {bounds:{x,y,width,height},avatarLeft:0,avatarTop:0,cardLeft:0,cardTop:0,cardWidth:0,notificationSpace:0,notificationSide:'above'};
  const space=count*62+5,cardWidth=Math.min(420,display.width);
  const cardX=clamp(Math.round(x+(width-cardWidth)/2),display.x,display.x+display.width-cardWidth);
  const above=y-display.y>=space||display.y+display.height-y-height<space&&y-display.y>display.y+display.height-y-height;
  const cardY=clamp(above?y-space:y+height,display.y,Math.max(display.y,display.y+display.height-space));
  const left=Math.min(x,cardX),top=Math.min(y,cardY);
  const bounds={x:left,y:top,width:Math.max(x+width,cardX+cardWidth)-left,height:Math.max(y+height,cardY+space)-top};
  return {bounds,avatarLeft:x-left,avatarTop:y-top,cardLeft:cardX-left,cardTop:cardY-top,cardWidth,
    notificationSpace:space,notificationSide:above?'above':'below'};
}
module.exports={limits,widthOf,heightOf,restore,reachable,resize,layout};
