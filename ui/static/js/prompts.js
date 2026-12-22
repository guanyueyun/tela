/* Tela Studio · 提示词放大编辑、提示词库、导入模板与 JSON 示例 */
/* ---------- 提示词放大编辑 ---------- */
function openPromptModal(){
  $("#promptBig").value = $("#prompt").value;
  $("#promptModal").classList.add("open");
  setTimeout(() => $("#promptBig").focus(), 60);
}
function closePromptModal(){ $("#promptModal").classList.remove("open"); }
function applyPromptModal(){
  $("#prompt").value = $("#promptBig").value;
  $("#prompt").dataset.auto = "0";
  closePromptModal();
}

/* ---------- 提示词管理 ---------- */
function renderPromptSelect(){
  const sel = $("#promptSelect");
  const list = state.prompts.filter(p => (p.mode || "ref") === state.mode);
  sel.innerHTML = '<option value="">— 新建 / 选择提示词 —</option>' +
    list.map(p => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.name)}</option>`).join("");
  if (state.selectedPromptId && list.some(p => p.id === state.selectedPromptId)) {
    sel.value = state.selectedPromptId;
  } else {
    state.selectedPromptId = "";
  }
}

function loadPromptIntoEditor(p, allowMulti){
  const raw = p.text || "";
  $("#promptName").value = p.name || "";
  $("#prompt").dataset.auto = "1";
  state.selectedPromptId = p.id || "";
  if (allowMulti && /^[ \t]*(?:-{3,}|={3,})[ \t]*第[ \t]*\d+[ \t]*段[ \t]*(?:-{3,}|={3,})[ \t]*$/m.test(raw)) {
    const parsed = parseImportedPrompt(raw, "");
    const segs = (parsed.segments || []).slice(0, 20);
    if (segs.length > 1) {
      $("#prompt").value = segs[0] || "";
      setChainSegs(segs.length);
      for (let i = 2; i <= segs.length; i++) {
        const t = document.querySelector(`#chainPrompts textarea[data-seg="${i}"]`);
        if (t) t.value = segs[i - 1] || "";
      }
      renderChainPrompts();
      return;
    }
  }
  $("#prompt").value = raw;
}

function applyDefaultPromptForMode(){
  const list = state.prompts.filter(p => (p.mode || "ref") === state.mode);
  if (list.length) loadPromptIntoEditor(list[0]);
  else { $("#prompt").value = ""; $("#promptName").value = ""; state.selectedPromptId = ""; }
  renderPromptSelect();
}

function setMode(mode, keepPrompt){
  const prevMode = state.mode;
  state.mode = mode;
  document.querySelectorAll("#modeSeg button").forEach(b => b.classList.toggle("on", b.dataset.mode === mode));
  $("#modeHint").textContent = MODE_HINTS[mode];
  $("#photoLabel").textContent = mode === "ref" ? "人物参考照片（可多选）" : (mode === "i2v" ? "首帧图片" : "参考图片（文生视频不需要）");
  if (mode !== "ref" && state.photos.length > 1) state.photos = state.photos.slice(0, 1);
  renderSelected(); renderPhotoGrid();
  if (currentChainSegs() > 1) renderChainPrompts();
  const sizeSel = $("#size");
  if (mode === "t2v") {
    if (sizeSel.value === "0.92mp") sizeSel.value = "1280x704";
  } else if (prevMode === "t2v" && sizeSel.value === "1280x704") {
    sizeSel.value = "0.92mp";
  }
  const ta = $("#prompt");
  const userEdited = ta && ta.dataset.auto === "0" && ta.value.trim().length > 0;
  if (!keepPrompt && !userEdited) applyDefaultPromptForMode();
  else renderPromptSelect();
}

async function savePrompt(asNew){
  const name = $("#promptName").value.trim();
  const text = $("#prompt").value.trim();
  if (!name) { uiToast("请填写提示词名称", "warn"); $("#promptName").focus(); return; }
  if (!text) { uiToast("提示词内容为空", "warn"); return; }
  const id = (!asNew && state.selectedPromptId) ? state.selectedPromptId : "";
  try {
    const res = await fetch("/api/prompts/save", {
      method:"POST", headers:{"Content-Type":"application/json"},
      body: JSON.stringify({ id, name, mode: state.mode, text })
    });
    const data = await res.json();
    if (data.error) { uiToast(data.error, "error"); return; }
    state.prompts = data.prompts || [];
    const match = state.prompts.find(p => p.name === name && (p.mode || "ref") === state.mode && p.text === text);
    state.selectedPromptId = match ? match.id : "";
    renderPromptSelect();
    uiToast(asNew ? `已另存为「${name}」` : `提示词「${name}」已保存`, "ok");
  } catch(e) {
    uiToast("保存提示词失败：" + e, "error");
  }
}

function clearSegmentPromptTexts(){
  const n = currentChainSegs();
  for (let i = 2; i <= n; i++) {
    const t = document.querySelector(`#chainPrompts textarea[data-seg="${i}"]`);
    if (t) t.value = "";
  }
}

function promptEditorSnapshot(){
  const segs = [];
  const n = currentChainSegs();
  for (let i = 2; i <= n; i++) {
    const t = document.querySelector(`#chainPrompts textarea[data-seg="${i}"]`);
    segs.push(t ? String(t.value || "").trim() : "");
  }
  return {
    name: $("#promptName").value.trim(),
    text: $("#prompt").value.trim(),
    segs,
  };
}

function promptEditorHasContent(){
  const s = promptEditorSnapshot();
  return !!(s.name || s.text || s.segs.some(Boolean) || state.selectedPromptId);
}

function promptEditorMatchesSaved(p){
  if (!p) return false;
  const snap = promptEditorSnapshot();
  if (snap.name !== (p.name || "")) return false;
  const raw = String(p.text || "");
  const multiRe = /^[ \t]*(?:-{3,}|={3,})[ \t]*第[ \t]*\d+[ \t]*段[ \t]*(?:-{3,}|={3,})[ \t]*$/m;
  if (multiRe.test(raw)) {
    const parsed = parseImportedPrompt(raw, "");
    const segs = (parsed.segments || []).slice(0, 20);
    if (segs.length > 1) {
      if (snap.text !== String(segs[0] || "").trim()) return false;
      const savedSegs = segs.slice(1).map(x => String(x || "").trim());
      if (currentChainSegs() !== segs.length) return false;
      if (snap.segs.length !== savedSegs.length) return false;
      for (let i = 0; i < savedSegs.length; i++) {
        if (snap.segs[i] !== savedSegs[i]) return false;
      }
      return true;
    }
  }
  if (snap.text !== raw.trim()) return false;
  return !snap.segs.some(Boolean);
}

async function newPromptEntry(){
  if (promptEditorHasContent()) {
    const ok = await uiConfirm({
      title: "新增空白提示词",
      desc: "将清空当前提示词名称与编辑内容（含主提示词和各分段提示词），准备新建空白提示词。",
      note: "不会删除提示词库中已保存的内容，也不会改动参考图与生成参数。",
      tone: "warn",
      danger: false,
      okText: "确认新建",
      cancelText: "取消",
    });
    if (!ok) return;
  }
  $("#promptName").value = "";
  $("#prompt").value = "";
  $("#prompt").dataset.auto = "0";
  $("#prompt").dispatchEvent(new Event("input", { bubbles: true }));
  clearSegmentPromptTexts();
  state.selectedPromptId = "";
  renderPromptSelect();
  setTimeout(() => { const el = $("#promptName"); if (el) el.focus(); }, 30);
  uiToast("已新建空白提示词，填写名称与内容后点击「保存」", "ok");
}

async function resetPromptEditor(){
  const p = state.selectedPromptId ? state.prompts.find(x => x.id === state.selectedPromptId) : null;
  if (p) {
    if (promptEditorMatchesSaved(p)) {
      uiToast("当前内容与提示词库已保存内容一致，无需重置", "info");
      return;
    }
    const ok = await uiConfirm({
      title: "重置提示词编辑",
      desc: `将放弃当前未保存的修改，恢复为提示词库中「${p.name}」的已保存内容（含名称与多段提示词）。`,
      note: "仅恢复当前提示词编辑区，不会改动参考图、参数或提示词库内容。",
      tone: "warn",
      danger: false,
      okText: "恢复已保存内容",
      cancelText: "取消",
    });
    if (!ok) return;
    loadPromptIntoEditor(p, true);
    const raw = String(p.text || "");
    const multiRe = /^[ \t]*(?:-{3,}|={3,})[ \t]*第[ \t]*\d+[ \t]*段[ \t]*(?:-{3,}|={3,})[ \t]*$/m;
    if (!multiRe.test(raw)) clearSegmentPromptTexts();
    $("#prompt").dispatchEvent(new Event("input", { bubbles: true }));
    uiToast(`已重置为「${p.name}」的已保存内容`, "ok");
    return;
  }
  if (!promptEditorHasContent()) {
    uiToast("当前提示词编辑区已是空白，无需重置", "info");
    return;
  }
  const ok = await uiConfirm({
    title: "重置提示词编辑",
    desc: "当前未选择提示词库条目，重置将清空提示词名称、主提示词与各分段提示词。",
    note: "仅清空当前编辑区，不会删除提示词库中已保存的内容，也不会改动参考图与参数。",
    tone: "warn",
    danger: false,
    okText: "确认清空",
    cancelText: "取消",
  });
  if (!ok) return;
  $("#promptName").value = "";
  $("#prompt").value = "";
  $("#prompt").dataset.auto = "0";
  $("#prompt").dispatchEvent(new Event("input", { bubbles: true }));
  clearSegmentPromptTexts();
  state.selectedPromptId = "";
  renderPromptSelect();
  uiToast("已重置提示词编辑区", "ok");
}

async function deletePrompt(){
  if (!state.selectedPromptId) { uiToast("请先在下拉框选择一个提示词", "warn"); return; }
  const p = state.prompts.find(x => x.id === state.selectedPromptId);
  if (!(await uiConfirm({
    title: "删除提示词",
    desc: `确定删除提示词「${p ? p.name : ""}」吗？`,
    note: "删除后将从本地提示词库永久移除，此操作不可恢复。",
    danger: true,
    okText: "确认删除",
  }))) return;
  try {
    const res = await fetch("/api/prompts/delete", { method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify({ id: state.selectedPromptId }) });
    const data = await res.json();
    if (data.error) { uiToast(data.error, "error"); return; }
    state.prompts = data.prompts || [];
    state.selectedPromptId = "";
    renderPromptSelect();
    $("#promptName").value = "";
    uiToast("已删除提示词", "ok");
  } catch(e) {
    uiToast("删除提示词失败：" + e, "error");
  }
}

/* ---------- 查看导入模板 ---------- */
async function openTemplateModal(){
  const box = $("#templateView");
  const status = $("#templateCopyStatus");
  if (status) status.textContent = "";
  try {
    const res = await fetch("/prompt_import_template.txt?t=" + Date.now());
    box.value = await res.text();
  } catch(e) {
    box.value = "模板加载失败：" + e;
  }
  $("#templateModal").classList.add("open");
}
function closeTemplateModal(){ $("#templateModal").classList.remove("open"); }
async function copyTemplateText(){
  const box = $("#templateView");
  const status = $("#templateCopyStatus");
  try {
    await navigator.clipboard.writeText(box.value);
    if (status) status.textContent = "已复制到剪贴板";
  } catch(e) {
    box.focus();
    box.select();
    try { document.execCommand("copy"); if (status) status.textContent = "已复制到剪贴板"; }
    catch(err) { if (status) status.textContent = "复制失败，请手动全选复制"; }
  }
}

/* ---------- 查看 JSON 模板示例与书写建议 ---------- */
async function openJsonModal(){
  const box = $("#jsonTemplateView");
  const status = $("#jsonCopyStatus");
  if (status) status.textContent = "";
  try {
    const res = await fetch("/prompt_import_template.json?t=" + Date.now());
    const txt = await res.text();
    try { box.value = JSON.stringify(JSON.parse(txt), null, 2); } catch(e) { box.value = txt; }
  } catch(e) {
    box.value = "JSON 示例加载失败：" + e;
  }
  $("#jsonModal").classList.add("open");
}
function closeJsonModal(){ $("#jsonModal").classList.remove("open"); }
async function copyJsonTemplate(){
  const box = $("#jsonTemplateView");
  const status = $("#jsonCopyStatus");
  try {
    await navigator.clipboard.writeText(box.value);
    if (status) status.textContent = "已复制 JSON";
  } catch(e) {
    box.focus();
    box.select();
    try { document.execCommand("copy"); if (status) status.textContent = "已复制 JSON"; }
    catch(err) { if (status) status.textContent = "复制失败，请手动全选复制"; }
  }
}
