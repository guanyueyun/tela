/* Tela Studio · 弹窗 HTML 分片加载（index.html 仅保留主结构与外链） */
const MODAL_PARTIAL_FILES = [
  "prompt-modals.html",
  "photo-manage-modals.html",
  "history-queue-modals.html",
  "photo-edit-modals.html",
  "common-modals.html",
  "ai-modals.html",
  "voice-modals.html",
];

const REQUIRED_MODAL_IDS = [
  "promptModal",
  "templateModal",
  "jsonModal",
  "photoModal",
  "poseModal",
  "segPhotoModal",
  "segApplyMainModal",
  "histPromptModal",
  "qPromptModal",
  "replaceModal",
  "catModal",
  "catEditModal",
  "catAddImgModal",
  "inputModal",
  "confirmModal",
  "importWarnModal",
  "aiPromptModal",
  "aiGlobalHistoryModal",
  "aiConfigModal",
  "voiceModal",
  "photoPreviewModal",
  "voicePickModal",
  "voiceExtractModal",
];

let _modalPartialsPromise = null;

async function loadHtmlPartials(){
  if (_modalPartialsPromise) return _modalPartialsPromise;
  _modalPartialsPromise = (async () => {
    const root = document.getElementById("modalsRoot");
    if (!root) throw new Error("缺少弹窗挂载节点 #modalsRoot");
    const htmls = await Promise.all(MODAL_PARTIAL_FILES.map(async (name) => {
      const url = "/static/partials/" + name;
      let res;
      try {
        res = await fetch(url, { cache: "no-store" });
      } catch (e) {
        throw new Error(`加载 ${name} 失败：${e && e.message ? e.message : e}`);
      }
      if (!res.ok) throw new Error(`加载 ${name} 失败（HTTP ${res.status}）`);
      return await res.text();
    }));
    root.innerHTML = htmls.join("\n");
    const missing = REQUIRED_MODAL_IDS.filter(id => !root.querySelector("#" + id));
    if (missing.length) throw new Error("弹窗分片缺少节点：" + missing.join("、"));
  })();
  try {
    await _modalPartialsPromise;
  } catch (err) {
    _modalPartialsPromise = null;
    throw err;
  }
}

function showPartialsLoadError(err){
  const root = document.getElementById("modalsRoot");
  const msg = "页面弹窗加载失败：" + (err && err.message ? err.message : String(err))
    + "。请确认 Tela Studio 服务已更新后刷新页面重试。";
  if (root) {
    const box = document.createElement("div");
    box.className = "partials-error";
    box.setAttribute("role", "alert");
    box.textContent = msg;
    root.replaceChildren(box);
  }
  console.error("[Tela Studio] 弹窗分片加载失败:", err);
}
