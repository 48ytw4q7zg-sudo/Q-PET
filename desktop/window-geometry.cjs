'use strict';
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const heightOf = width => width * 13 / 12;

// 以 2K（2560 × 1600）为基准：角色宽度 329～1246.5 物理像素。其他分辨率按物理宽高比例中较小者换算。
// 返回值为 DIP（= 物理像素 ÷ Windows 缩放），同一分辨率在任何缩放下角色物理大小一致；2K@150% 即 219⅓～831 DIP。
// 角色保留小数 DIP；只有原生窗口外框取整，否则 150% 下的最小宽度会被截成 328.5 物理像素。
// 不设屏幕四分之一上限；角色由 reachable() 保证头部位置在屏幕内。
// displayBounds 为 Electron DIP 坐标；scaleFactor 为该显示器的 Windows 缩放（1.5 即 150%）。
const BASE_WIDTH = 2560;
const BASE_HEIGHT = 1600;
const BASE_MIN_WIDTH = 329;
const BASE_MAX_WIDTH = 1246.5;
const MIN_LEVEL = 1;
const MAX_LEVEL = 200;
const SIZE_VERSION = 2;

function limits(displayBounds, scaleFactor = 1) {
  const factor = Number.isFinite(scaleFactor) && scaleFactor > 0 ? scaleFactor : 1;
  const scale = Math.min(displayBounds.width * factor / BASE_WIDTH, displayBounds.height * factor / BASE_HEIGHT);
  return {
    minWidth: Math.max(1, BASE_MIN_WIDTH * scale / factor),
    maxWidth: Math.max(1, BASE_MAX_WIDTH * scale / factor)
  };
}
function widthOf(width, displayBounds, scaleFactor) {
  const {minWidth, maxWidth} = limits(displayBounds, scaleFactor);
  return clamp(Number.isFinite(width) ? width : minWidth, minWidth, maxWidth);
}
function levelOf(width, displayBounds, scaleFactor) {
  const {minWidth, maxWidth} = limits(displayBounds, scaleFactor);
  if (maxWidth <= minWidth || !Number.isFinite(width)) return MIN_LEVEL;
  return clamp(MIN_LEVEL + (width - minWidth) / (maxWidth - minWidth) * (MAX_LEVEL - MIN_LEVEL), MIN_LEVEL, MAX_LEVEL);
}
function widthForLevel(level, displayBounds, scaleFactor) {
  const {minWidth, maxWidth} = limits(displayBounds, scaleFactor);
  const normalized = clamp(Number.isFinite(level) ? level : MIN_LEVEL, MIN_LEVEL, MAX_LEVEL);
  return minWidth + (normalized - MIN_LEVEL) / (MAX_LEVEL - MIN_LEVEL) * (maxWidth - minWidth);
}
function fit(avatar, displayBounds, scaleFactor) {
  // Version 1 saved only width in DIP. Migrate it once on the current display;
  // from then on sizeLevel is authoritative, including after DPI or monitor changes.
  const sizeLevel = Number.isFinite(avatar?.sizeLevel)
    ? clamp(avatar.sizeLevel, MIN_LEVEL, MAX_LEVEL)
    : levelOf(avatar?.width, displayBounds, scaleFactor);
  return {...avatar, sizeVersion:SIZE_VERSION, sizeLevel, width:widthForLevel(sizeLevel, displayBounds, scaleFactor)};
}
function integerBounds({x, y, width, height}) {
  const left = Math.floor(x), top = Math.floor(y);
  return {x:left, y:top, width:Math.max(1, Math.ceil(x + width) - left), height:Math.max(1, Math.ceil(y + height) - top)};
}

function restore(saved, primary, displays, workAreas = displays, displayBounds = displays, primaryBounds = primary, scaleFactors = [], primaryScaleFactor = 1) {
  const containsSaved = d => Number.isFinite(saved?.x) && Number.isFinite(saved?.y) && saved.x >= d.x && saved.x < d.x + d.width && saved.y >= d.y && saved.y < d.y + d.height;
  let areaIndex = workAreas.findIndex(containsSaved);
  if (areaIndex < 0) areaIndex = displayBounds.findIndex(containsSaved);
  const bounds = areaIndex >= 0 ? displayBounds[areaIndex] : primaryBounds;
  const factor = areaIndex >= 0 ? scaleFactors[areaIndex] : primaryScaleFactor;
  const size = fit({width:saved?.width, sizeLevel:saved?.sizeLevel}, bounds, factor);
  const x = Number.isFinite(saved?.x) ? saved.x : primary.x + primary.width - size.width - 16;
  const y = Number.isFinite(saved?.y) ? saved.y : primary.y + primary.height - heightOf(size.width) - 16;
  const avatar = {...size,x,y,pinned:saved?.pinned !== false};
  return reachable(avatar, displays);
}
function reachable(avatar, displays) {
  // Keep the head accessible after unplugging a display, including layouts with negative origins.
  const headX = avatar.x + avatar.width / 2, headY = avatar.y + heightOf(avatar.width) / 4;
  const height=heightOf(avatar.width);
  const covered=displays.reduce((area,d)=>area+
    Math.max(0,Math.min(avatar.x+avatar.width,d.x+d.width)-Math.max(avatar.x,d.x))*
    Math.max(0,Math.min(avatar.y+height,d.y+d.height)-Math.max(avatar.y,d.y)),0);
  if(covered+1e-7>=avatar.width*height)return avatar;
  const owner=displays.find(d=>headX>=d.x&&headX<d.x+d.width&&headY>=d.y&&headY<d.y+d.height);
  if(owner){
    if(avatar.width>owner.width||height>owner.height)return avatar;
    return {...avatar,x:clamp(avatar.x,owner.x,owner.x+owner.width-avatar.width),y:clamp(avatar.y,owner.y,owner.y+owner.height-height)};
  }
  const candidates = displays.map(d => {
    const marginX=Math.min(16,d.width/2),marginY=Math.min(16,d.height/2);
    const x = clamp(headX, d.x+marginX, d.x+d.width-marginX), y = clamp(headY, d.y+marginY, d.y+d.height-marginY);
    return {x,y,distance:(headX-x)**2+(headY-y)**2};
  });
  const target = candidates.sort((a,b)=>a.distance-b.distance)[0];
  if(!target)return avatar;
  const placed={...avatar,x:avatar.x+target.x-headX,y:avatar.y+target.y-headY};
  const targetDisplay=displays.find(d=>target.x>=d.x&&target.x<d.x+d.width&&target.y>=d.y&&target.y<d.y+d.height);
  return targetDisplay&&placed.width<=targetDisplay.width&&height<=targetDisplay.height?{...placed,
    x:clamp(placed.x,targetDisplay.x,targetDisplay.x+targetDisplay.width-placed.width),y:clamp(placed.y,targetDisplay.y,targetDisplay.y+targetDisplay.height-height)}:placed;
}
function resize(avatar, requested, displayBounds, scaleFactor) {
  if (!Number.isFinite(requested)) return avatar;
  return resizeLevel(avatar, levelOf(requested, displayBounds, scaleFactor), displayBounds, scaleFactor);
}
function resizeLevel(avatar, requested, displayBounds, scaleFactor) {
  if (!Number.isFinite(requested)) return avatar;
  const sized = fit({...avatar, sizeLevel:requested}, displayBounds, scaleFactor);
  return {...sized,x:avatar.x+(avatar.width-sized.width)/2,y:avatar.y+(heightOf(avatar.width)-heightOf(sized.width))/2};
}
function layout(avatar, display, expanded, taskCount) {
  const {x,y,width}=avatar, height=heightOf(width);
  if(expanded) {
    const w=Math.min(display.width,Math.max(430,width)), h=Math.min(display.height,Math.max(510,height));
    return {bounds:integerBounds({x:clamp(x+width-w,display.x,display.x+display.width-w),y:clamp(y+height-h,display.y,display.y+display.height-h),width:w,height:h}),notificationSpace:0,notificationSide:'above'};
  }
  const count=clamp(Number.isFinite(taskCount)?Math.trunc(taskCount):0,0,3);
  if(!count){
    const bounds=integerBounds({x,y,width,height});
    return {bounds,avatarLeft:x-bounds.x,avatarTop:y-bounds.y,cardLeft:0,cardTop:0,cardWidth:0,notificationSpace:0,notificationSide:'above'};
  }
  const space=count*62+5,cardWidth=Math.min(420,display.width);
  const cardX=clamp(Math.round(x+(width-cardWidth)/2),display.x,display.x+display.width-cardWidth);
  const above=y-display.y>=space||display.y+display.height-y-height<space&&y-display.y>display.y+display.height-y-height;
  const cardY=clamp(above?y-space:y+height,display.y,Math.max(display.y,display.y+display.height-space));
  const left=Math.min(x,cardX),top=Math.min(y,cardY);
  const bounds=integerBounds({x:left,y:top,width:Math.max(x+width,cardX+cardWidth)-left,height:Math.max(y+height,cardY+space)-top});
  return {bounds,avatarLeft:x-bounds.x,avatarTop:y-bounds.y,cardLeft:cardX-bounds.x,cardTop:cardY-bounds.y,cardWidth,
    notificationSpace:space,notificationSide:above?'above':'below'};
}
module.exports={limits,widthOf,heightOf,levelOf,widthForLevel,fit,integerBounds,restore,reachable,resize,resizeLevel,layout};
