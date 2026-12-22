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

const PARTIAL_LOAD_ATTEMPTS = 3;
const PARTIAL_RETRY_DELAY_MS = 150;

let _modalPartialsPromise = null;

function partialSleep(ms){
  return new Promise(resolve => setTimeout(resolve, ms));
}

async function fetchPartialText(name){
  const url = "/static/partials/" + name;
  let lastErr = "";
  for (let attempt = 1; attempt <= PARTIAL_LOAD_ATTEMPTS; attempt++) {
    try {
      const res = await fetch(url, { cache: "no-store" });
      if (res.ok) return await res.text();
      lastErr = `HTTP ${res.status}`;
    } catch (e) {
      lastErr = e && e.message ? e.message : String(e);
    }
    if (attempt < PARTIAL_LOAD_ATTEMPTS) {
      await partialSleep(PARTIAL_RETRY_DELAY_MS * attempt);
    }
  }
  throw new Error(`加载 ${name} 失败（${lastErr || "未知错误"}，已重试 ${PARTIAL_LOAD_ATTEMPTS - 1} 次）`);
}

async function loadHtmlPartials(){
  if (_modalPartialsPromise) return _modalPartialsPromise;
  _modalPartialsPromise = (async () => {
    const root = document.getElementById("modalsRoot");
    if (!root) throw new Error("缺少弹窗挂载节点 #modalsRoot");
    const htmls = await Promise.all(MODAL_PARTIAL_FILES.map(fetchPartialText));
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
    + "。请确认 Tela Studio 服务已更新后点击「重新加载」或刷新页面重试。";
  if (root) {
    const box = document.createElement("div");
    box.className = "partials-error";
    box.setAttribute("role", "alert");
    const text = document.createElement("div");
    text.className = "partials-error-msg";
    text.textContent = msg;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn primary small partials-retry-btn";
    btn.textContent = "重新加载";
    btn.onclick = async () => {
      btn.disabled = true;
      btn.textContent = "加载中…";
      try {
        await loadHtmlPartials();
        if (typeof init === "function") init();
      } catch (e) {
        showPartialsLoadError(e);
      }
    };
    box.append(text, btn);
    root.replaceChildren(box);
  }
  console.error("[Tela Studio] 弹窗分片加载失败:", err);
}
