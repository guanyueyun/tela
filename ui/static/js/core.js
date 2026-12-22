/* Tela Studio · 全局状态、DOM 工具与常用分类本地存储 */
const $ = s => document.querySelector(s);
const state = {
  mode:"ref", photos:[], frames:73, chainSegs:1, merge:true, chainContinue:false, photosHidden:(function(){ try { return localStorage.getItem("tela_photos_hidden_v4") === "1"; } catch(e) { return false; } })(), running:false, pollTimer:null,
  history:[], historyData:{history:[], chains:[]}, histTab:"all",
  uploads:[], uploadCategories:[], pinnedCategories:[], photoCatsExpanded:false, photoCatFilter:"", mgrCatFilter:"", replaceCatFilter:"", segCatFilter:"", mgrReplaceName:"", replaceTarget:null, catTarget:null, catChecked:new Set(), catTriState:null, catEditState:null, catAddImg:null, uploadVer:0, prompts:[], selectedPromptId:"", lastJobStatus:"", pollErrCount:0, pollNextTries:0,
  sources:[], extendSource:"", voices:[], voiceBindings:{}, voiceTarget:"",
  queue:[], trash:[], editingTarget:null, editingPhotos:[], lastJobId:"", lastOutsKey:"",
  lastFillPct:"", logShown:[], logDomCount:0, logClearOffset:0, _queueSig:null, _trashSig:null,
  mgrSelected:new Set(), mgrKeyword:"",
  poseHidden:(function(){ try { return localStorage.getItem("tela_pose_hidden_v1") === "1"; } catch(e){ return false; } })(),
  poseTarget:null, segmentPhotos:{}, segUseMain:{}, segPick:null, editingSegPhotos:null,
  poseLib:{ items:[], total:0, offset:0, loading:false, importing:false, token:0, q:"", system:"", category:"", anglesByKey:{} }
};

const MODE_HINTS = {
  ref:"上传人物照片作为参考，保持长相、服装生成新场景视频（Ref2VA + Pika 6步加速）。",
  i2v:"上传一张图片作为视频第一帧，让画面动起来（FL2VA + Turbo 8步加速；首帧图模式不引用绑定音色）。",
  t2v:"纯文字描述生成视频，无需图片（FL2VA + Turbo 8步加速）。"
};
const MODE_NAMES = { ref:"人物参考", i2v:"首帧图生视频", t2v:"文生视频" };

function escapeHtml(s){ return String(s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c])); }
function setElText(el, text){ if (el && el.textContent !== text) el.textContent = text; }
function isMissingPhoto(p){ return !!(p && p.missing); }
function isValidPhoto(p){ return !!(p && !p.missing && p.path); }
function makeMissingPhoto(ref){
  const r = String(ref || "").trim() || "缺失图片";
  return { missing: true, ref: r, name: r, path: "", url: "" };
}
function clonePhotoSlot(p){
  if (!p) return null;
  if (isMissingPhoto(p)) return makeMissingPhoto(p.ref || p.name);
  return { path: p.path, url: p.url, name: p.name };
}

const PINNED_CATS_KEY = "tela_pinned_cats_v1";
const PRESET_CATS = ["人物", "男主", "女主", "姿势", "场景", "服装", "道具", "特写", "全身", "表情", "构图", "光影"];
function loadLocalPinned(){
  try {
    const raw = localStorage.getItem(PINNED_CATS_KEY);
    if (raw === null) return null;
    const arr = JSON.parse(raw);
    return Array.isArray(arr) ? arr.map(x => String(x || "").trim()).filter(Boolean) : null;
  } catch(e) { return null; }
}
function saveLocalPinned(arr){
  try { localStorage.setItem(PINNED_CATS_KEY, JSON.stringify(Array.isArray(arr) ? arr : [])); } catch(e){}
}
