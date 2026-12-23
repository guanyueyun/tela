/* Tela Studio · 提示词编辑框：放大编辑 / 全屏编辑（通用） */
/* 所有提示词 textarea 可通过 enhancePromptEditor 挂载「放大编辑」「全屏编辑」按钮，
   共用一个 #promptModal（支持亮色高亮 overlay、只读查看、全屏切换、Ctrl+Enter 应用） */

let _peSource = null;

function _peUpdateCount(){
  const big = $("#promptBig"), el = $("#promptBigCount");
  if (big && el) el.textContent = `${(big.value || "").length} 字`;
}

function openPromptEditor(source, opts){
  opts = opts || {};
  const modal = $("#promptModal");
  const big = $("#promptBig");
  if (!source || !modal || !big) return;
  _peSource = source;
  const titleEl = $("#promptModalTitle");
  if (titleEl) titleEl.textContent = opts.title || "放大编辑提示词";
  const subEl = $("#promptModalSub");
  if (subEl) subEl.textContent = source.readOnly ? "只读" : "";
  big.readOnly = !!source.readOnly;
  big.value = source.value;
  if (typeof big._hlSync === "function") big._hlSync();
  const applyBtn = $("#btnPromptModalApply");
  if (applyBtn) applyBtn.style.display = source.readOnly ? "none" : "";
  const hint = $("#promptModalHint");
  if (hint) hint.textContent = source.readOnly
    ? "当前为只读状态 · Esc 关闭"
    : "Ctrl+Enter 应用到编辑框 · Esc 关闭";
  _peUpdateCount();
  if (typeof setModalFullscreen === "function") {
    setModalFullscreen("promptModal", "btnPromptFullscreen", !!opts.fullscreen);
  } else {
    modal.classList.toggle("modal-fullscreen", !!opts.fullscreen);
  }
  modal.classList.add("open");
  setTimeout(() => {
    try {
      big.focus();
      const n = big.value.length;
      big.setSelectionRange(n, n);
    } catch (e) {}
  }, 40);
}

function closePromptEditor(){
  const modal = $("#promptModal");
  if (modal) modal.classList.remove("open");
  if (typeof setModalFullscreen === "function") {
    setModalFullscreen("promptModal", "btnPromptFullscreen", false);
  } else if (modal) {
    modal.classList.remove("modal-fullscreen");
  }
  _peSource = null;
}

function applyPromptEditor(){
  const src = _peSource;
  const big = $("#promptBig");
  if (src && big && !src.readOnly) {
    const v = big.value;
    if (src.value !== v) {
      src.value = v;
      try { src.dispatchEvent(new Event("input", { bubbles: true })); } catch (e) {}
      try { src.dispatchEvent(new Event("change", { bubbles: true })); } catch (e) {}
    }
    if (src.id === "prompt") src.dataset.auto = "0";
  }
  closePromptEditor();
}

/* 为某个提示词 textarea 挂载「放大编辑 / 全屏编辑」工具条（幂等） */
function enhancePromptEditor(ta, opts){
  opts = opts || {};
  if (!ta || ta.dataset.peTools === "1") return;
  if (ta.id === "prompt" || ta.id === "promptBig") return; // 主提示词使用卡片标题栏按钮
  if (ta.closest("#promptModal")) return;
  if (!ta.parentNode) return;
  ta.dataset.peTools = "1";
  const title = opts.title || "提示词";
  const row = document.createElement("div");
  row.className = "pe-tools";
  row.innerHTML =
    `<button type="button" class="pe-btn" data-pe-open title="放大编辑：${escapeHtml(title)}（Ctrl+Enter 应用）">⤢ 放大编辑</button>` +
    `<button type="button" class="pe-btn" data-pe-full title="全屏编辑：${escapeHtml(title)}（Ctrl+Enter 应用）">⛶ 全屏编辑</button>`;
  row.querySelector("[data-pe-open]").onclick = (e) => {
    e.preventDefault();
    e.stopPropagation();
    openPromptEditor(ta, { title, fullscreen: false });
  };
  row.querySelector("[data-pe-full]").onclick = (e) => {
    e.preventDefault();
    e.stopPropagation();
    openPromptEditor(ta, { title, fullscreen: true });
  };
  const anchor = ta.closest(".hl-editor") || ta;
  anchor.insertAdjacentElement("afterend", row);
}

function initPromptExpand(){
  const big = $("#promptBig");
  if (big) big.addEventListener("input", _peUpdateCount);
  const fsBtn = $("#btnPromptFullscreen");
  if (fsBtn) fsBtn.onclick = () => {
    if (typeof toggleModalFullscreen === "function") toggleModalFullscreen("promptModal", "btnPromptFullscreen");
  };
  _peUpdateCount();
}
