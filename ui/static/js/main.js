/* Tela Studio · 页面初始化与事件绑定（最后加载） */
async function init(){
  try {
    await loadHtmlPartials();
  } catch (err) {
    if (typeof showPartialsLoadError === "function") showPartialsLoadError(err);
    else console.error(err);
    return;
  }
  mountHighlight($("#prompt"));
  mountHighlight($("#promptBig"));
  initPromptExpand();
  initVoiceRef();
  initVoiceExtract();
  initPhotoPreview();
  initAiPrompt();
  initAiPoseMatch();
  initAiGlobalHistory();
  document.querySelectorAll("#modeSeg button").forEach(b => b.onclick = () => {
    if (b.dataset.mode === state.mode) return;
    setMode(b.dataset.mode, false);
  });

  // 提示词管理事件
  $("#promptSelect").onchange = () => {
    const id = $("#promptSelect").value;
    const p = state.prompts.find(x => x.id === id);
    if (p) {
      if ((p.mode || "ref") !== state.mode) setMode(p.mode || "ref", true);
      loadPromptIntoEditor(p, true);
      renderPromptSelect();
    } else {
      state.selectedPromptId = "";
      $("#promptName").value = "";
    }
  };
  $("#btnPromptSave").onclick = () => savePrompt(false);
  $("#btnPromptSaveAs").onclick = () => savePrompt(true);
  $("#btnPromptDelete").onclick = deletePrompt;
  const btnPromptNew = $("#btnPromptNew");
  if (btnPromptNew) btnPromptNew.onclick = newPromptEntry;
  const btnPromptReset = $("#btnPromptReset");
  if (btnPromptReset) btnPromptReset.onclick = resetPromptEditor;
  $("#prompt").addEventListener("input", () => { $("#prompt").dataset.auto = "0"; });

  // 导入提示词（单段 / 多段）
  const importInput = $("#promptImportFile");
  $("#btnPromptImport").onclick = () => importInput.click();
  importInput.onchange = async () => {
    const file = importInput.files && importInput.files[0];
    if (!file) return;
    try {
      const raw = await file.text();
      await importPromptText(raw, file.name);
    } catch(e) {
      uiToast("读取文件失败：" + e, "error");
    }
    importInput.value = "";
  };

  // 提示词放大 / 全屏编辑
  $("#btnPromptExpand").onclick = () => openPromptModal();
  const btnPromptFsEdit = $("#btnPromptFullscreenEdit");
  if (btnPromptFsEdit) btnPromptFsEdit.onclick = () => openPromptModal({ fullscreen: true });
  $("#btnPromptModalClose").onclick = closePromptModal;
  $("#btnPromptModalCancel").onclick = closePromptModal;
  $("#btnPromptModalApply").onclick = applyPromptModal;

  // 图片隐藏/显示
  applyPhotoVisibility();
  $("#btnPhotoHide").onclick = () => {
    state.photosHidden = !state.photosHidden;
    try { localStorage.setItem("tela_photos_hidden_v4", state.photosHidden ? "1" : "0"); } catch(e){}
    applyPhotoVisibility();
  };

  // 姿态库选择器
  applyPoseVisibility();
  $("#btnPoseHide").onclick = () => {
    state.poseHidden = !state.poseHidden;
    try { localStorage.setItem("tela_pose_hidden_v1", state.poseHidden ? "1" : "0"); } catch(e){}
    applyPoseVisibility();
  };
  $("#btnPoseLib").onclick = () => openPoseModal();
  const btnPoseFs = $("#btnPoseFullscreen");
  if (btnPoseFs) btnPoseFs.onclick = () => toggleModalFullscreen("poseModal", "btnPoseFullscreen");
  $("#btnPoseModalClose").onclick = closePoseModal;
  // 单段参考图选择（逐段续写）
  $("#btnSegPhotoClose").onclick = closeSegPhotoModal;
  $("#btnSegPhotoDone").onclick = closeSegPhotoModal;
  $("#btnSegPhotoClear").onclick = () => {
    if (!state.segPick) return;
    state.segmentPhotos[state.segPick.seg] = [];
    delete state.segUseMain[state.segPick.seg];
    renderSegPhotoPool();
    renderChainPrompts();
  };
  $("#segUseMain").onchange = () => { if (state.segPick) setSegUseMain(state.segPick.seg, $("#segUseMain").checked); };
  $("#btnSegPhotoPose").onclick = () => {
    const seg = state.segPick ? state.segPick.seg : null;
    closeSegPhotoModal();
    if (seg) openPoseModal(seg);
  };
  $("#btnPoseSearch").onclick = () => { state.poseLib.q = $("#poseSearch").value.trim(); loadPoseLibrary(true); };
  $("#poseSearch").oninput = () => {
    clearTimeout(poseSearchTimer);
    poseSearchTimer = setTimeout(() => { state.poseLib.q = $("#poseSearch").value.trim(); loadPoseLibrary(true); }, 280);
  };
  $("#poseSearch").onkeydown = e => {
    if (e.key === "Enter") { clearTimeout(poseSearchTimer); state.poseLib.q = $("#poseSearch").value.trim(); loadPoseLibrary(true); }
  };
  $("#poseSystem").onchange = () => { state.poseLib.system = $("#poseSystem").value; loadPoseLibrary(true); };
  $("#poseCategory").onchange = () => { state.poseLib.category = $("#poseCategory").value; loadPoseLibrary(true); };
  $("#btnPoseMore").onclick = () => loadPoseLibrary(false);

  // 参考图片批量管理
  $("#btnPhotoManage").onclick = openPhotoModal;
  const btnPhotoFs = $("#btnPhotoFullscreen");
  if (btnPhotoFs) btnPhotoFs.onclick = () => toggleModalFullscreen("photoModal", "btnPhotoFullscreen");
  $("#btnPhotoModalClose").onclick = closePhotoModal;
  $("#mgrSearch").oninput = () => { state.mgrKeyword = $("#mgrSearch").value; renderMgrGrid(); };
  $("#mgrSelectAll").onchange = () => {
    const list = mgrFiltered();
    if ($("#mgrSelectAll").checked) list.forEach(u => state.mgrSelected.add(u.name));
    else list.forEach(u => state.mgrSelected.delete(u.name));
    renderMgrGrid();
  };
  $("#btnMgrDelete").onclick = mgrDeleteSelected;
  const mgrInput = $("#mgrFileInput");
  $("#btnMgrUpload").onclick = () => mgrInput.click();
  mgrInput.onchange = () => { mgrUploadFiles(mgrInput.files); mgrInput.value = ""; };
  const mgrRepInput = $("#mgrReplaceFile");
  if (mgrRepInput) {
    mgrRepInput.onchange = () => {
      const f = mgrRepInput.files && mgrRepInput.files[0];
      mgrRepInput.value = "";
      if (f) mgrReplaceByFile(f);
    };
  }
  // 替换参考图弹窗
  $("#btnReplaceClose").onclick = closeReplaceModal;
  $("#btnReplaceUpload").onclick = () => { const inp = $("#replaceFileInput"); inp.value = ""; inp.click(); };
  $("#replaceFileInput").onchange = () => {
    const f = $("#replaceFileInput").files && $("#replaceFileInput").files[0];
    if (f) replaceByUpload(f);
  };
  // 分类设置弹窗
  $("#btnCatModalClose").onclick = closeCatModal;
  $("#btnCatCancel").onclick = closeCatModal;
  $("#btnCatAdd").onclick = () => addCatFromModal();
  $("#catNewName").onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); addCatFromModal(); } };
  $("#btnCatSave").onclick = saveCatModal;
  $("#btnMgrSetCat").onclick = () => { if (state.mgrSelected.size) openCatModal(Array.from(state.mgrSelected)); };
  // 新增 / 编辑分类弹框
  $("#btnCatEditClose").onclick = closeCatEditModal;
  $("#btnCatEditCancel").onclick = closeCatEditModal;
  $("#catEditInput").oninput = () => { $("#catEditErr").textContent = ""; updateCatEditCounter(); };
  $("#catEditInput").onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); submitCatEditModal(); } };
  $("#btnCatEditSave").onclick = submitCatEditModal;
  $("#btnCatEditDelete").onclick = () => { if (state.catEditState && state.catEditState.oldName) deleteCategory(state.catEditState.oldName); };
  $("#btnCatEditAddImg").onclick = () => {
    const cat = state.catEditState && state.catEditState.oldName;
    if (!cat) return;
    closeCatEditModal();
    openCatAddImgModal(cat);
  };
  // 向分类添加图片弹框
  $("#btnPhotoAddToCat").onclick = () => { if (state.photoCatFilter && state.photoCatFilter !== "__none__") openCatAddImgModal(state.photoCatFilter); };
  $("#btnMgrAddToCat").onclick = () => { if (state.mgrCatFilter && state.mgrCatFilter !== "__none__") openCatAddImgModal(state.mgrCatFilter); };
  $("#btnCatAddImgClose").onclick = closeCatAddImgModal;
  $("#btnCatAddImgCancel").onclick = closeCatAddImgModal;
  $("#btnCatAddImgConfirm").onclick = confirmCatAddImg;
  document.querySelectorAll("#catAddScope .chip").forEach(c => c.onclick = () => {
    if (!state.catAddImg) return;
    document.querySelectorAll("#catAddScope .chip").forEach(x => x.classList.remove("on"));
    c.classList.add("on");
    state.catAddImg.scope = c.dataset.scope;
    renderCatAddGrid();
  });
  $("#catAddSearch").oninput = () => { if (state.catAddImg) { state.catAddImg.keyword = $("#catAddSearch").value; renderCatAddGrid(); } };
  $("#catAddSelectAll").onchange = () => {
    if (!state.catAddImg) return;
    const list = catAddCandidates();
    if ($("#catAddSelectAll").checked) list.forEach(u => state.catAddImg.selected.add(u.name));
    else list.forEach(u => state.catAddImg.selected.delete(u.name));
    renderCatAddGrid();
  };
  const catAddDrop = $("#catAddDrop"), catAddInp = $("#catAddFileInput");
  catAddDrop.onclick = () => { catAddInp.value = ""; catAddInp.click(); };
  catAddInp.onchange = () => { if (catAddInp.files.length) catAddUploadFiles(catAddInp.files); catAddInp.value = ""; };
  catAddDrop.ondragover = e => { e.preventDefault(); catAddDrop.classList.add("over"); };
  catAddDrop.ondragleave = () => catAddDrop.classList.remove("over");
  catAddDrop.ondrop = e => { e.preventDefault(); catAddDrop.classList.remove("over"); if (e.dataTransfer.files.length) catAddUploadFiles(e.dataTransfer.files); };
  // 通用输入弹框
  $("#btnInputModalClose").onclick = () => closeInputModal(null);
  $("#btnInputModalCancel").onclick = () => closeInputModal(null);
  $("#btnInputModalOk").onclick = () => closeInputModal($("#inputModalField").value);
  $("#inputModalField").onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); closeInputModal($("#inputModalField").value); } };
  // 自定义删除 / 确认弹框
  $("#btnConfirmClose").onclick = () => closeConfirmModal(false);
  $("#btnConfirmCancel").onclick = () => closeConfirmModal(false);
  $("#btnConfirmOk").onclick = () => closeConfirmModal(true);
  const mgrDrop = $("#mgrDrop");
  mgrDrop.onclick = () => mgrInput.click();
  mgrDrop.ondragover = e => { e.preventDefault(); mgrDrop.classList.add("over"); };
  mgrDrop.ondragleave = () => mgrDrop.classList.remove("over");
  mgrDrop.ondrop = e => { e.preventDefault(); mgrDrop.classList.remove("over"); mgrUploadFiles(e.dataTransfer.files); };
  document.addEventListener("keydown", e => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter" && $("#promptModal").classList.contains("open")) {
      e.preventDefault();
      applyPromptModal();
      return;
    }
    if (e.key === "Escape") {
      if ($("#confirmModal").classList.contains("open")) { closeConfirmModal(false); return; }
      if ($("#promptModal").classList.contains("open")) {
        if ($("#promptModal").classList.contains("modal-fullscreen") && typeof setModalFullscreen === "function") { setModalFullscreen("promptModal", "btnPromptFullscreen", false); return; }
        closePromptModal(); return;
      }
      if ($("#voiceExtractModal").classList.contains("open")) { closeVoiceExtractModal(); return; }
      if ($("#voicePickModal").classList.contains("open")) { closeVoicePickModal(); return; }
      if ($("#photoPreviewModal").classList.contains("open")) { closePhotoPreview(); return; }
      if ($("#aiConfigModal").classList.contains("open")) { closeAiConfigModal(); return; }
      if ($("#aiGlobalHistoryModal").classList.contains("open")) { closeAiGlobalHistoryModal(); return; }
      if ($("#inputModal").classList.contains("open")) { closeInputModal(null); return; }
      if ($("#catAddImgModal").classList.contains("open")) { closeCatAddImgModal(); return; }
      if ($("#catEditModal").classList.contains("open")) { closeCatEditModal(); return; }
      if ($("#importWarnModal").classList.contains("open")) { closeImportWarnModal(); return; }
      if ($("#catModal").classList.contains("open")) { closeCatModal(); return; }
      if ($("#replaceModal").classList.contains("open")) { closeReplaceModal(); return; }
      if ($("#segApplyMainModal").classList.contains("open")) { closeSegApplyMainModal(); return; }
      if ($("#segPhotoModal").classList.contains("open")) { closeSegPhotoModal(); return; }
      if ($("#poseModal").classList.contains("open")) {
        if ($("#poseModal").classList.contains("modal-fullscreen") && typeof setModalFullscreen === "function") { setModalFullscreen("poseModal", "btnPoseFullscreen", false); return; }
        closePoseModal(); return;
      }
      if ($("#qPromptModal").classList.contains("open")) { closeQueuePromptModal(); return; }
      if ($("#histPromptModal").classList.contains("open")) { closeHistoryPromptModal(); return; }
      if ($("#aiPromptModal").classList.contains("open")) {
        if ($("#aiPromptModal").classList.contains("ai-fullscreen") && typeof setAiFullscreen === "function") { setAiFullscreen(false); return; }
        closeAiPromptModal(); return;
      }
      if ($("#voiceModal").classList.contains("open")) {
        if ($("#voiceModal").classList.contains("modal-fullscreen") && typeof setModalFullscreen === "function") { setModalFullscreen("voiceModal", "btnVoiceFullscreen", false); return; }
        closeVoiceModal(); return;
      }
      if ($("#photoModal").classList.contains("open")) {
        if ($("#photoModal").classList.contains("modal-fullscreen") && typeof setModalFullscreen === "function") { setModalFullscreen("photoModal", "btnPhotoFullscreen", false); return; }
        closePhotoModal(); return;
      }
      if (playerState.theater) { toggleTheater(false); return; }
      closePromptModal(); closeTemplateModal(); closeJsonModal();
      return;
    }
    if ($("#photoPreviewModal").classList.contains("open") && !$("#voicePickModal").classList.contains("open")) {
      if (e.key === "ArrowLeft") { e.preventDefault(); stepPhotoPreview(-1); return; }
      if (e.key === "ArrowRight") { e.preventDefault(); stepPhotoPreview(1); return; }
    }
    const tag = (document.activeElement && document.activeElement.tagName) || "";
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (document.activeElement && document.activeElement.isContentEditable)) return;
    if (document.querySelector(".modal-mask.open")) return;
    if (playerState.collapsed && !playerState.theater) return;
    const p = $("#player");
    if (!p || p.style.display === "none") return;
    if (e.code === "Space") { e.preventDefault(); togglePlayerPlay(); }
    else if (e.key === "," || e.key === "ArrowLeft") { e.preventDefault(); stepPlayerFrame(e.shiftKey ? -24 : -1); }
    else if (e.key === "." || e.key === "ArrowRight") { e.preventDefault(); stepPlayerFrame(e.shiftKey ? 24 : 1); }
    else if (e.key === "l" || e.key === "L") { e.preventDefault(); $("#pBtnLoop").click(); }
    else if (e.key === "m" || e.key === "M") { e.preventDefault(); $("#pBtnMute").click(); }
    else if (e.key === "f" || e.key === "F") { e.preventDefault(); toggleTheater(); }
  });
  $("#btnImportWarnClose").onclick = closeImportWarnModal;
  $("#btnImportWarnOk").onclick = closeImportWarnModal;
  $("#btnQueueStart").onclick = startQueueNow;
  $("#btnQPromptClose").onclick = closeQueuePromptModal;
  $("#btnQPromptCancel").onclick = closeQueuePromptModal;
  $("#btnQPromptSave").onclick = saveQueuePromptModal;

  // 历史记录查看/编辑提示词、保存、导入与继续/再生成弹窗
  $("#btnHpClose").onclick = () => closeHistoryPromptModal(false);
  $("#btnHpClose2").onclick = () => closeHistoryPromptModal(false);
  $("#btnHpAddSeg").onclick = () => {
    if (!_hpData || _hpData.kind !== "chain" || _hpSegs.length >= 20) return;
    const nextIdx = _hpSegs.length + 1;
    _hpSegs.push({ index: nextIdx, prompt: "", photos: [], generated: false });
    _hpFilterIdx = 0;
    _hpDirty = true;
    renderHistoryPromptBody();
    const ta = document.querySelector(`#hpList textarea[data-seg="${nextIdx}"]`);
    if (ta) { ta.scrollIntoView({ behavior: "smooth", block: "center" }); ta.focus(); }
    $("#hpStatus").textContent = `已新增第 ${nextIdx} 段（点击「保存修改」保存，或直接点「继续生成」自动保存并开始）`;
  };
  $("#btnHpCopyAll").onclick = async () => {
    if (!_hpData) return;
    const exp = buildHpExport();
    if (!exp.has_prompt) return;
    const ok = await copyTextSafe(exp.export_txt || "");
    $("#hpStatus").textContent = ok ? "✓ 已复制全部提示词" : "复制失败";
  };
  $("#btnHpExportTxt").onclick = () => {
    if (!_hpData) return;
    const exp = buildHpExport();
    if (!exp.has_prompt) return;
    const fn = safeExportBase(_hpData) + "_提示词.txt";
    downloadTextFile(fn, exp.export_txt || "", "text/plain;charset=utf-8");
    $("#hpStatus").textContent = `✓ 已导出 ${fn}`;
  };
  $("#btnHpExportJson").onclick = () => {
    if (!_hpData) return;
    const exp = buildHpExport();
    if (!exp.has_prompt) return;
    const fn = safeExportBase(_hpData) + "_提示词.json";
    downloadTextFile(fn, JSON.stringify(exp.export_obj || {}, null, 2), "application/json;charset=utf-8");
    $("#hpStatus").textContent = `✓ 已导出 ${fn}`;
  };
  $("#btnHpSaveLib").onclick = saveHistoryPromptToLibrary;
  $("#btnHpApply").onclick = async () => {
    if (!_hpData) return;
    const exp = buildHpExport();
    if (!exp.has_prompt) return;
    const jsonStr = JSON.stringify(exp.export_obj || {}, null, 2);
    const fn = safeExportBase(_hpData) + ".json";
    closeHistoryPromptModal(true);
    await importPromptText(jsonStr, fn);
    const pEl = $("#prompt");
    if (pEl) pEl.scrollIntoView({ behavior: "smooth", block: "center" });
  };
  $("#btnHpSave").onclick = () => saveHistoryPromptEdits(false);
  $("#btnHpResume").onclick = async () => {
    if (!_hpData || _hpData.kind !== "chain") return;
    if (_hpDirty) {
      const saved = await saveHistoryPromptEdits(true);
      if (!saved) return;
    }
    await resumeHistoryChain(_hpData.id, _hpData.title || "", $("#btnHpResume"), { closeModalOnOk: true });
  };
  $("#btnHpRegen").onclick = async () => {
    if (!_hpData) return;
    if (_hpDirty) {
      const saved = await saveHistoryPromptEdits(true);
      if (!saved) return;
    }
    const newSeed = $("#hpNewSeed") ? $("#hpNewSeed").checked : true;
    await regenerateHistoryItem(_hpData.kind, _hpData.key, _hpData.title || "", newSeed, $("#btnHpRegen"), { closeModalOnOk: true });
  };

  // 查看提示词导入模板
  $("#btnPromptTemplateView").onclick = openTemplateModal;
  $("#btnTemplateModalClose").onclick = closeTemplateModal;
  $("#btnTemplateModalClose2").onclick = closeTemplateModal;
  $("#btnTemplateCopy").onclick = copyTemplateText;
  $("#btnTemplateDownload").onclick = () => { const a = document.createElement("a"); a.href = "/prompt_import_template.txt"; a.download = "提示词导入模板.txt"; document.body.appendChild(a); a.click(); a.remove(); };

  // 查看 JSON 模板示例与书写建议
  $("#btnPromptJsonView").onclick = openJsonModal;
  $("#btnJsonModalClose").onclick = closeJsonModal;
  $("#btnJsonModalClose2").onclick = closeJsonModal;
  $("#btnJsonCopy").onclick = copyJsonTemplate;
  $("#btnJsonDownload").onclick = () => { const a = document.createElement("a"); a.href = "/prompt_import_template.json"; a.download = "提示词导入示例.json"; document.body.appendChild(a); a.click(); a.remove(); };

  // 时长
  document.querySelectorAll("#durChips .chip").forEach(c => c.onclick = () => {
    document.querySelectorAll("#durChips .chip").forEach(x => x.classList.remove("on"));
    c.classList.add("on");
    state.frames = c.dataset.frames === "custom" ? "custom" : parseInt(c.dataset.frames, 10);
    $("#customFramesWrap").style.display = c.dataset.frames === "custom" ? "block" : "none";
    updateFramesLabel();
  });
  $("#customFrames").oninput = updateFramesLabel;

  // 逐段续写
  document.querySelectorAll("#chainChips .chip").forEach(c => c.onclick = () => {
    document.querySelectorAll("#chainChips .chip").forEach(x => x.classList.remove("on"));
    c.classList.add("on");
    const custom = c.dataset.segs === "custom";
    state.chainSegs = custom ? "custom" : parseInt(c.dataset.segs, 10);
    $("#customSegsWrap").style.display = custom ? "block" : "none";
    updateChainUI();
  });
  $("#customSegs").oninput = updateChainUI;
  $("#extendSource").onchange = () => {
    state.extendSource = $("#extendSource").value;
    updateExtSrcHint();
    updateChainUI();
  };
  document.querySelectorAll("#mergeChips .chip").forEach(c => c.onclick = () => {
    document.querySelectorAll("#mergeChips .chip").forEach(x => x.classList.remove("on"));
    c.classList.add("on");
    state.merge = c.dataset.merge === "1";
    updateChainUI();
  });
  $("#btnAllUseMain").onclick = () => openSegApplyMainModal();
  $("#btnAllNoMain").onclick = () => setAllSegUseMain(false);
  // 一键使用主参考图（按位置替换弹框）
  $("#btnSegApplyMainClose").onclick = closeSegApplyMainModal;
  $("#btnSegApplyMainCancel").onclick = closeSegApplyMainModal;
  $("#btnSegApplyMainConfirm").onclick = applySegApplyMainModal;
  document.querySelectorAll("#samModeChips .chip").forEach(c => c.onclick = () => {
    if (!_samState) return;
    _samState.mode = c.dataset.samMode === "prepend" ? "prepend" : "replace";
    renderSegApplyMainModal();
  });
  $("#btnSamSelectAll").onclick = () => {
    if (!_samState) return;
    _samState.rows.forEach(r => { if (!r.missing) r.checked = true; });
    renderSegApplyMainModal();
  };
  $("#btnSamSelectNone").onclick = () => {
    if (!_samState) return;
    _samState.rows.forEach(r => { r.checked = false; });
    renderSegApplyMainModal();
  };
  $("#btnSamResetSlots").onclick = () => {
    if (!_samState) return;
    _samState.rows.forEach(r => { r.segIdx = r.mainIdx; });
    renderSegApplyMainModal();
  };
  $("#btnSamSegAll").onclick = () => {
    if (!_samState) return;
    for (let i = 2; i <= _samState.segTotal; i++) _samState.selectedSegs.add(i);
    renderSegApplyMainModal();
  };
  $("#btnSamSegNone").onclick = () => {
    if (!_samState) return;
    _samState.selectedSegs.clear();
    renderSegApplyMainModal();
  };
  document.querySelectorAll("#continueChips .chip").forEach(c => c.onclick = () => {
    document.querySelectorAll("#continueChips .chip").forEach(x => x.classList.remove("on"));
    c.classList.add("on");
    state.chainContinue = c.dataset.continue === "1";
    updateChainUI();
  });

  // 右侧输出标签页（生成队列 / 删除列表 / 运行日志 / 历史作品）
  document.querySelectorAll("#outTabs .out-tab").forEach(b => b.onclick = () => switchOutTab(b.dataset.panel));

  // 历史作品分类与搜索
  document.querySelectorAll("#histTabs .chip").forEach(c => c.onclick = () => {
    document.querySelectorAll("#histTabs .chip").forEach(x => x.classList.remove("on"));
    c.classList.add("on");
    state.histTab = c.dataset.tab;
    renderHistory();
  });
  const histSearch = $("#histSearch"), histSearchClear = $("#btnHistSearchClear");
  if (histSearch) {
    histSearch.oninput = () => {
      state.histQuery = histSearch.value.trim();
      if (histSearchClear) histSearchClear.classList.toggle("show", !!state.histQuery);
      renderHistory();
    };
  }
  if (histSearchClear) {
    histSearchClear.onclick = () => {
      if (histSearch) { histSearch.value = ""; histSearch.focus(); }
      state.histQuery = "";
      histSearchClear.classList.remove("show");
      renderHistory();
    };
  }

  // 随机种子快捷掷骰子
  const btnSeedRand = $("#btnSeedRandom");
  if (btnSeedRand) {
    btnSeedRand.onclick = () => {
      const n = Math.floor(Math.random() * 999999) + 1;
      $("#seed").value = String(n);
      uiToast(`已切换随机种子：${n}`, "info");
    };
  }

  // 提示词实时字数统计与一键复制
  const updatePromptCharCount = () => {
    const el = $("#promptCharCount"), ta = $("#prompt");
    if (!el || !ta) return;
    const txt = `${ta.value.length} 字`;
    if (el.textContent !== txt) el.textContent = txt;
  };
  const promptTa = $("#prompt");
  if (promptTa) {
    promptTa.addEventListener("input", updatePromptCharCount);
    new MutationObserver(updatePromptCharCount).observe(promptTa, { attributes: true, attributeFilter: ["data-auto"] });
    setInterval(updatePromptCharCount, 1200);
    updatePromptCharCount();
  }
  const btnPromptCopy = $("#btnPromptCopyQuick");
  if (btnPromptCopy) {
    btnPromptCopy.onclick = async () => {
      const txt = ($("#prompt").value || "").trim();
      if (!txt) { uiToast("主提示词为空", "warn"); return; }
      try {
        await navigator.clipboard.writeText(txt);
        uiToast("已复制主提示词", "ok");
      } catch(e) {
        uiToast("复制失败，请手动选中复制", "warn");
      }
    };
  }

  // 图片上传/拖拽
  const drop = $("#drop"), fi = $("#fileInput");
  drop.onclick = () => fi.click();
  fi.onchange = () => { if (fi.files.length) uploadFiles(fi.files); fi.value = ""; };
  drop.ondragover = e => { e.preventDefault(); drop.classList.add("over"); };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = e => { e.preventDefault(); drop.classList.remove("over"); if (e.dataTransfer.files.length) uploadFiles(e.dataTransfer.files); };

  // 按钮
  $("#btnRender").onclick = () => startRender(false);
  $("#btnEnqueue").onclick = () => startRender(true);
  $("#btnCancel").onclick = stopRender;
  $("#btnFolder").onclick = async () => {
    try {
      const r = await fetch("/api/openfolder", { method:"POST" });
      const d = await r.json().catch(() => ({}));
      if (d.error) uiToast(d.error, "error");
    } catch(e) { uiToast("无法打开输出文件夹：" + e, "error"); }
  };
  $("#btnClearPreview").onclick = clearPreview;
  $("#btnClearLog").onclick = () => {
    const lines = (state.lastJobSnapshot && Array.isArray(state.lastJobSnapshot.log)) ? state.lastJobSnapshot.log.length : 0;
    state.logClearOffset = lines;
    state.logShown = [];
    state.logDomCount = 0;
    $("#log").textContent = "日志已清空";
  };

  // 工作室视频播放器交互
  (function bindStudioPlayer(){
    const p = $("#player"), seek = $("#pSeekWrap"), tip = $("#pSeekTip");
    syncPlayerSettings();
    syncPlayerCollapseUI();
    p.onclick = togglePlayerPlay;
    p.ondblclick = () => toggleTheater();
    p.addEventListener("play", syncPlayerPlayState);
    p.addEventListener("pause", syncPlayerPlayState);
    p.addEventListener("timeupdate", syncPlayerProgress);
    p.addEventListener("progress", syncPlayerProgress);
    p.addEventListener("loadedmetadata", () => {
      syncPlayerSettings();
      syncPlayerProgress();
      const vi = $("#metaVideoInfo");
      if (vi && p.videoWidth && p.videoHeight) {
        const dur = Number.isFinite(p.duration) ? p.duration : 0;
        vi.style.display = "inline-block";
        vi.innerHTML = `<b>${p.videoWidth}×${p.videoHeight}</b> · ${dur.toFixed(1)}s · 约 ${Math.round(dur * 24)} 帧`;
      }
    });
    p.addEventListener("ended", () => {
      syncPlayerPlayState();
      if (playerState.autoNext && playerState.playlist.length > 1) {
        const nextIdx = playerState.playlistIdx + 1;
        if (nextIdx < playerState.playlist.length) { playPlaylistIndex(nextIdx); return; }
        if (playerState.loop) {
          const firstSeg = playerState.playlist.findIndex(x => x.label && x.label.startsWith("第 "));
          playPlaylistIndex(firstSeg >= 0 ? firstSeg : 0);
        }
      }
    });
    const seekToClientX = (clientX, doSeek) => {
      const rect = seek.getBoundingClientRect();
      const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / Math.max(1, rect.width)));
      const dur = Number.isFinite(p.duration) && p.duration > 0 ? p.duration : 0;
      const t = ratio * dur;
      if (tip) {
        tip.style.left = Math.max(8, Math.min(92, ratio * 100)) + "%";
        tip.textContent = `${fmtClock(t)} · 第 ${Math.round(t * 24)} 帧`;
      }
      if (doSeek && dur) { p.currentTime = t; syncPlayerProgress(); }
    };
    let dragging = false;
    seek.addEventListener("pointermove", e => seekToClientX(e.clientX, dragging));
    seek.addEventListener("pointerdown", e => {
      dragging = true;
      seek.classList.add("dragging");
      try { seek.setPointerCapture(e.pointerId); } catch(err){}
      seekToClientX(e.clientX, true);
    });
    const endDrag = e => {
      if (!dragging) return;
      dragging = false;
      seek.classList.remove("dragging");
      try { seek.releasePointerCapture(e.pointerId); } catch(err){}
    };
    seek.addEventListener("pointerup", endDrag);
    seek.addEventListener("pointercancel", endDrag);

    $("#pBtnPlay").onclick = togglePlayerPlay;
    $("#pBtnPrevFrame").onclick = () => stepPlayerFrame(-1);
    $("#pBtnNextFrame").onclick = () => stepPlayerFrame(1);
    $("#pBtnPrevItem").onclick = () => playPlaylistIndex(playerState.playlistIdx - 1);
    $("#pBtnNextItem").onclick = () => playPlaylistIndex(playerState.playlistIdx + 1);
    $("#pBtnLoop").onclick = () => {
      playerState.loop = !playerState.loop;
      try { localStorage.setItem("tela_player_loop_v1", playerState.loop ? "1" : "0"); } catch(e){}
      syncPlayerSettings();
      showPlayerHud(playerState.loop ? "↻ 循环播放：开" : "↻ 循环播放：关");
    };
    $("#pBtnRate").onclick = () => {
      const i = PLAYER_RATES.indexOf(playerState.rate);
      playerState.rate = PLAYER_RATES[(i + 1) % PLAYER_RATES.length];
      syncPlayerSettings();
      showPlayerHud(`倍速 ${playerState.rate}×`);
    };
    $("#pBtnMute").onclick = () => {
      playerState.muted = !playerState.muted;
      if (!playerState.muted && playerState.volume === 0) playerState.volume = 0.8;
      try { localStorage.setItem("tela_player_muted_v1", playerState.muted ? "1" : "0"); } catch(e){}
      syncPlayerSettings();
      showPlayerHud(playerState.muted ? "🔇 已静音" : "🔊 取消静音");
    };
    $("#pVolRange").oninput = () => {
      const v = parseFloat($("#pVolRange").value);
      playerState.volume = Number.isFinite(v) ? v : 1;
      playerState.muted = playerState.volume === 0;
      try {
        localStorage.setItem("tela_player_vol_v1", String(playerState.volume));
        localStorage.setItem("tela_player_muted_v1", playerState.muted ? "1" : "0");
      } catch(e){}
      syncPlayerSettings();
    };
    $("#pBtnGrabRef").onclick = () => grabCurrentFrame(true);
    $("#pBtnGrabPng").onclick = () => grabCurrentFrame(false);
    $("#pBtnFull").onclick = () => {
      const wrap = $("#playerWrap");
      if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
      else if (wrap.requestFullscreen) wrap.requestFullscreen().catch(() => {});
      else if (p.requestFullscreen) p.requestFullscreen().catch(() => {});
    };
    $("#btnPlayerTheater").onclick = () => toggleTheater();
    $("#btnPlayerCollapse").onclick = () => togglePlayerCollapse();
    $("#playerCollapsedInfo").onclick = () => togglePlayerCollapse(false);
    $("#theaterMask").onclick = () => toggleTheater(false);
    $("#btnUseAsExtend").onclick = () => {
      const path = $("#btnUseAsExtend").dataset.path;
      if (!path) return;
      state.extendSource = path;
      if (currentChainSegs() > 1) setChainSegs(1);
      const sel = $("#extendSource");
      if (sel) sel.value = path;
      updateExtSrcHint();
      updateChainUI();
      if (playerState.theater) toggleTheater(false);
      showPlayerToast("✓ 已设为左侧「续写源」");
    };
  })();

  // 初始状态（不加载默认参考图）
  try {
    const res = await fetch("/api/state");
    const data = await res.json();
    const doc = data.doctor || {};
    if (doc.gpu) $("#badgeGpu").innerHTML = `<span class="dot"></span><b>${escapeHtml(doc.gpu)}</b> · ${doc.vram_free_mb}/${doc.vram_total_mb} MB 可用`;
    else $("#badgeGpu").innerHTML = '<span class="dot bad"></span>未检测到 GPU';
    $("#badgeVer").innerHTML = `tela <b>v${escapeHtml(doc.version || "?")}</b> · ${(doc.checkpoints||[]).length} 个模型`;
    $("#badgeFfmpeg").innerHTML = doc.ffmpeg ? '<span class="dot"></span>ffmpeg 就绪' : '<span class="dot bad"></span>ffmpeg 缺失';
    applyUploadsPayload({ uploads: data.uploads || [], categories: data.upload_categories || [], pinned: data.upload_pinned });
    try {
      const savedCat = localStorage.getItem("tela_photo_cat_v1") || "";
      if (savedCat && (savedCat === "__none__" || (state.uploadCategories || []).includes(savedCat))) {
        state.photoCatFilter = savedCat;
      }
    } catch(e) {}
    state.prompts = data.prompts || [];
    state.sources = data.sources || [];
    state.queue = data.queue || [];
    state.trash = data.trash || [];
    renderPhotoGrid();
    renderExtendSources();
    renderQueueList();
    setMode("ref", false);
    updateFramesLabel();
    loadHistory();
    if (data.job) { renderJob(data.job); if (data.job.status === "running" || data.job.status === "starting") pollJob(); }
  } catch(e) { console.error(e); }
}
init();
