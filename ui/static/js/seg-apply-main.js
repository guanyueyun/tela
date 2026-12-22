/* Tela Studio · 一键使用主参考图（按位置替换 / 前置插入分段参考图） */
/* ---------- 一键使用主参考图（按位置映射到分段） ---------- */
let _samState = null;
let _samToastTimer = null;

function isPoseRefPhoto(p){
  if (!isValidPhoto(p)) return false;
  if (typeof isPosePhotoName === "function") return isPosePhotoName(p.name);
  if (/^pose_/i.test(p.name || "")) return true;
  const u = (state.uploads || []).find(x => x.path === p.path || x.name === p.name);
  return u ? uploadCatsOf(u).includes("姿势") : false;
}

function showSegBulkToast(text){
  const el = $("#segBulkToast");
  if (!el) return;
  el.textContent = text || "";
  clearTimeout(_samToastTimer);
  if (text) _samToastTimer = setTimeout(() => { if ($("#segBulkToast")) $("#segBulkToast").textContent = ""; }, 4500);
}

function inspectSegSlot(segIdx, segNums){
  const unique = new Map();
  const missingRefs = new Set();
  let emptyCnt = 0;
  let missingCnt = 0;
  let poseCnt = 0;
  for (const s of segNums) {
    const arr = state.segmentPhotos[s] || [];
    const p = arr[segIdx] || null;
    if (!p) {
      emptyCnt++;
    } else if (isMissingPhoto(p)) {
      missingCnt++;
      missingRefs.add(p.ref || p.name || "缺失图片");
    } else {
      if (!unique.has(p.path)) unique.set(p.path, p);
      if (isPoseRefPhoto(p)) poseCnt++;
    }
  }
  const filledCnt = segNums.length - emptyCnt - missingCnt;
  return { unique, emptyCnt, missingCnt, missingRefs, filledCnt, poseCnt };
}

function describeSegSlot(segIdx, segNums){
  const slotNum = segIdx + 1;
  if (!segNums.length) return { text: `未选择目标分段`, warn: false };
  const info = inspectSegSlot(segIdx, segNums);
  if (info.filledCnt === 0) {
    if (info.missingCnt > 0) {
      const refs = Array.from(info.missingRefs).slice(0, 2).map(shortName).join("、") + (info.missingRefs.size > 2 ? " 等" : "");
      return {
        text: `目标分段位置 ${slotNum} 当前有 ${info.missingCnt} 段为缺失占位（${refs}）`
          + (info.emptyCnt ? `，另有 ${info.emptyCnt} 段为空` : "")
          + `，勾选后将直接补齐`,
        warn: false,
      };
    }
    return { text: `目标分段位置 ${slotNum} 当前均为空（将直接填入）`, warn: false };
  }
  const tailNote = [];
  if (info.missingCnt) tailNote.push(`${info.missingCnt} 段缺失占位`);
  if (info.emptyCnt) tailNote.push(`${info.emptyCnt} 段为空`);
  const extra = tailNote.length ? `（另有 ${tailNote.join("、")}）` : "";
  if (info.unique.size === 1) {
    const only = Array.from(info.unique.values())[0];
    const base = `目标分段位置 ${slotNum} 当前${tailNote.length ? `${info.filledCnt} 段` : "均"}为：${shortName(only.name)}${extra}`;
    if (info.poseCnt > 0) return { text: base + "（疑似姿势图）", warn: true };
    return { text: base, warn: false };
  }
  return {
    text: `⚠ 目标分段位置 ${slotNum} 当前有 ${info.unique.size} 种不同图${extra}，勾选后将会覆盖`,
    warn: true,
  };
}

function computeSegApplyResult(seg, plan){
  const base = (state.segmentPhotos[seg] || []).map(clonePhotoSlot).filter(Boolean);
  const limit = maxPhotos();
  const active = (plan.rows || []).filter(r => r.checked && isValidPhoto(state.photos[r.mainIdx]));
  if (!active.length) {
    return { before: base, after: base.slice(), changedIdx: new Set(), shifted: false, overflow: false, overwroteExisting: false };
  }
  if (plan.mode === "prepend" && state.mode === "ref") {
    const picked = active.map(r => {
      const p = state.photos[r.mainIdx];
      return { path: p.path, url: p.url, name: p.name };
    });
    const seen = new Set(picked.map(p => p.path));
    const rest = base.filter(p => isValidPhoto(p) && !seen.has(p.path));
    const combined = picked.concat(rest);
    const out = combined.slice(0, limit);
    const changedIdx = new Set();
    for (let i = 0; i < Math.min(picked.length, limit); i++) changedIdx.add(i);
    return { before: base, after: out, changedIdx, shifted: false, overflow: combined.length > limit, overwroteExisting: false };
  }
  // 按位置替换模式（缺失占位对象在 arr 中保留原槽位，避免后续位置编号错位）
  const sorted = active.slice().sort((a, b) => a.segIdx - b.segIdx);
  const arr = base.slice();
  const replacedSlotSet = new Set();
  let shifted = false;
  let overwroteExisting = false;
  for (const r of sorted) {
    const p = state.photos[r.mainIdx];
    const copy = { path: p.path, url: p.url, name: p.name };
    if (r.segIdx < base.length && isValidPhoto(base[r.segIdx])) overwroteExisting = true;
    if (r.segIdx > arr.length) shifted = true;
    arr[r.segIdx] = copy;
    replacedSlotSet.add(r.segIdx);
  }
  const out = [];
  const changedIdx = new Set();
  for (let k = 0; k < arr.length; k++) {
    if (!arr[k]) continue;
    if (out.length >= limit) break;
    if (replacedSlotSet.has(k)) changedIdx.add(out.length);
    out.push(arr[k]);
  }
  const totalNonEmpty = arr.filter(Boolean).length;
  return { before: base, after: out, changedIdx, shifted, overflow: totalNonEmpty > limit, overwroteExisting };
}

function getSamDuplicateTargets(st){
  if (!st || st.mode !== "replace") return new Set();
  const counts = {};
  (st.rows || []).forEach(r => {
    if (!r.checked) return;
    counts[r.segIdx] = (counts[r.segIdx] || 0) + 1;
  });
  const dups = new Set();
  Object.keys(counts).forEach(k => { if (counts[k] > 1) dups.add(parseInt(k, 10)); });
  return dups;
}

function openSegApplyMainModal(){
  const n = currentChainSegs();
  if (n <= 1 || state.mode === "t2v") return;
  if (!state.photos.some(isValidPhoto)) {
    uiToast("请先在上方选择至少 1 张主参考图，再执行「一键使用主参考图」", "warn");
    return;
  }
  const segs = [];
  for (let i = 2; i <= n; i++) segs.push(i);
  const mainList = state.mode === "ref" ? state.photos.slice(0, maxPhotos()) : state.photos.slice(0, 1);

  const slot0Info = inspectSegSlot(0, segs);
  const preferPrepend = state.mode === "ref"
    && segs.every(s => segUsesMain(s))
    && slot0Info.filledCnt > 0
    && slot0Info.missingCnt === 0
    && slot0Info.poseCnt === slot0Info.filledCnt
    && isValidPhoto(mainList[0])
    && !isPoseRefPhoto(mainList[0]);

  const rows = mainList.map((p, mIdx) => {
    if (!isValidPhoto(p)) {
      return { mainIdx: mIdx, segIdx: mIdx, checked: false, missing: true, skipHint: `主参考图位置 ${mIdx + 1}（${p ? (p.ref || p.name) : "缺失"}）尚未补选` };
    }
    const info = inspectSegSlot(mIdx, segs);
    const mainIsPose = isPoseRefPhoto(p);
    let skip = false;
    let skipHint = "";
    if (preferPrepend) {
      if (mainIsPose) {
        skip = true;
        skipHint = `主图 ${mIdx + 1} 为姿势参考图，默认不插入各段`;
      }
    } else if (info.unique.size > 1) {
      skip = true;
      skipHint = `各段位置 ${mIdx + 1} 有 ${info.unique.size} 种不同图，默认保留原图`;
    } else if (mainIsPose && (info.poseCnt > 0 || (mainList.length > 1 && info.filledCnt === 0 && info.missingCnt === 0))) {
      skip = true;
      skipHint = `主图 ${mIdx + 1} 为姿势参考图，默认不覆盖各段`;
    } else if (mainList.length > 1 && info.filledCnt > 0 && info.poseCnt === info.filledCnt && !mainIsPose) {
      skip = true;
      skipHint = `各段位置 ${mIdx + 1} 当前为姿势图，默认不覆盖`;
    }
    return { mainIdx: mIdx, segIdx: mIdx, checked: !skip, missing: false, skipHint };
  });

  _samState = {
    segTotal: n,
    mode: preferPrepend ? "prepend" : "replace",
    rows,
    selectedSegs: new Set(segs),
  };
  renderSegApplyMainModal();
  $("#segApplyMainModal").classList.add("open");
}

function closeSegApplyMainModal(){
  const m = $("#segApplyMainModal");
  if (m) m.classList.remove("open");
  _samState = null;
}

function samTargetSegList(){
  if (!_samState) return [];
  const out = [];
  for (let i = 2; i <= _samState.segTotal; i++) {
    if (_samState.selectedSegs.has(i)) out.push(i);
  }
  return out;
}

function renderSegApplyMainModal(){
  const st = _samState;
  if (!st) return;
  if (!state.photos.some(isValidPhoto) || currentChainSegs() <= 1) {
    closeSegApplyMainModal();
    return;
  }
  const limit = maxPhotos();
  const isRef = state.mode === "ref";
  if (!isRef) st.mode = "replace";

  // 模式切换区
  const modeWrap = $("#samModeChips");
  if (modeWrap) {
    modeWrap.style.display = isRef ? "flex" : "none";
    modeWrap.querySelectorAll(".chip").forEach(c => {
      c.classList.toggle("on", c.dataset.samMode === st.mode);
    });
  }
  const resetBtn = $("#btnSamResetSlots");
  if (resetBtn) resetBtn.style.display = (isRef && st.mode === "replace") ? "" : "none";
  const modeDesc = $("#samModeDesc");
  if (modeDesc) {
    modeDesc.textContent = st.mode === "prepend"
      ? "前置插入：把勾选的主参考图按顺序插到每个分段已有图的最前面（适合各段目前只选了姿势图时），超过上限将截断。"
      : "按位置替换：把勾选的主参考图替换到分段的指定位置（<Picture N>），保留各段其他位置原有参考图（如姿势图）。";
  }
  const voiceNoteEl = $("#samVoiceNote");
  if (voiceNoteEl) {
    const voiced = (st.rows || [])
      .filter(r => r.checked && isValidPhoto(state.photos[r.mainIdx]))
      .map(r => ({ r, v: typeof voiceBound === "function" ? voiceBound(state.photos[r.mainIdx].name) : null }))
      .filter(x => x.v);
    if (voiced.length) {
      voiceNoteEl.style.display = "block";
      voiceNoteEl.textContent = "♪ " + voiced.map(x => `主参考图 ${x.r.mainIdx + 1} 已绑定音色「${x.v.title}」`).join("、")
        + "：套用到分段后，这些分段会共用同一音色（音色绑定跟随图片文件，无需重复绑定；之后更换或解除该图音色会同步影响这些分段）。";
    } else {
      voiceNoteEl.style.display = "none";
      voiceNoteEl.textContent = "";
    }
  }

  const targetSegs = samTargetSegList();
  const dups = getSamDuplicateTargets(st);

  // 主图映射行
  const listBox = $("#samMapList");
  let prependPos = 0;
  listBox.innerHTML = st.rows.map((r, rIdx) => {
    const p = state.photos[r.mainIdx];
    if (!p) return "";
    if (!isValidPhoto(p)) {
      const ref = p.ref || p.name || "缺失图片";
      return `<div class="sam-row miss-main" data-ridx="${rIdx}">
        <label class="sam-chk-wrap" title="该主图位置尚未补选，暂不可套用">
          <input type="checkbox" disabled>
        </label>
        <div class="sam-thumb miss">
          <span class="num">主${r.mainIdx + 1}</span>
          <span class="miss-txt">缺失</span>
        </div>
        <div class="sam-mid">
          <div class="sam-name" title="${escapeHtml(ref)}">
            <b>主参考图 ${r.mainIdx + 1}</b>
            <span>${escapeHtml(ref)}（缺失占位）</span>
          </div>
          <div class="sam-slot-info warn">请先在左侧主参考图补选位置 ${r.mainIdx + 1} 后再套用到各段</div>
        </div>
      </div>`;
    }
    const isDup = st.mode === "replace" && r.checked && dups.has(r.segIdx);
    const slotInfo = st.mode === "replace" ? describeSegSlot(r.segIdx, targetSegs) : null;
    if (st.mode === "prepend" && r.checked) prependPos++;
    const opts = Array.from({ length: limit }, (_, k) =>
      `<option value="${k}" ${r.segIdx === k ? "selected" : ""}>分段位置 ${k + 1} (&lt;Picture ${k + 1}&gt;)</option>`
    ).join("");
    const rightCtrl = st.mode === "replace"
      ? `<div class="sam-target">
           <span class="sam-arrow">→ 替换</span>
           <select class="sam-sel" data-ridx="${rIdx}">${opts}</select>
         </div>`
      : `<div class="sam-target">
           <span class="sam-prepend-tag ${r.checked ? "on" : ""}">${r.checked ? `前置到分段位置 ${prependPos}` : "不插入"}</span>
         </div>`;
    const subHint = st.mode === "replace"
      ? `<div class="sam-slot-info ${slotInfo.warn ? "warn" : ""}">${escapeHtml(slotInfo.text)}</div>`
      : `<div class="sam-slot-info">${r.checked ? "将插入到各段现有参考图之前（若段内已有相同图则自动去重）" : (r.skipHint ? escapeHtml(r.skipHint) : "未勾选，不插入各段")}</div>`;
    return `<div class="sam-row ${r.checked ? "on" : ""} ${isDup ? "err" : ""}" data-ridx="${rIdx}">
      <label class="sam-chk-wrap" title="勾选以套用主参考图第 ${r.mainIdx + 1} 张">
        <input type="checkbox" class="sam-chk" data-ridx="${rIdx}" ${r.checked ? "checked" : ""}>
      </label>
      <div class="sam-thumb" data-short="${escapeHtml(shortName(p.name))}">
        <img src="${imgSrc(p)}" loading="lazy">
        <span class="num">主${r.mainIdx + 1}</span>
      </div>
      <div class="sam-mid">
        <div class="sam-name" title="${escapeHtml(p.name)}">
          <b>主参考图 ${r.mainIdx + 1}</b>
          <span>${escapeHtml(p.name)}</span>
          ${isPoseRefPhoto(p) ? '<span class="sam-tag pose">姿势</span>' : ""}
        </div>
        ${subHint}
      </div>
      ${rightCtrl}
    </div>`;
  }).join("");

  listBox.querySelectorAll(".sam-chk").forEach(chk => {
    chk.onchange = () => {
      const idx = parseInt(chk.dataset.ridx, 10);
      if (st.rows[idx]) { st.rows[idx].checked = chk.checked; renderSegApplyMainModal(); }
    };
  });
  listBox.querySelectorAll(".sam-sel").forEach(sel => {
    sel.onchange = () => {
      const idx = parseInt(sel.dataset.ridx, 10);
      if (st.rows[idx]) {
        st.rows[idx].segIdx = parseInt(sel.value, 10) || 0;
        st.rows[idx].checked = true;
        renderSegApplyMainModal();
      }
    };
  });
  listBox.querySelectorAll(".sam-row:not(.miss-main)").forEach(rowEl => {
    rowEl.onclick = (e) => {
      if (e.target.closest("input,select,label,button")) return;
      const idx = parseInt(rowEl.dataset.ridx, 10);
      if (st.rows[idx] && !st.rows[idx].missing) { st.rows[idx].checked = !st.rows[idx].checked; renderSegApplyMainModal(); }
    };
  });

  // 生效分段选择
  const totalSegs = st.segTotal - 1;
  $("#samSegTitle").textContent = `生效分段（已选 ${targetSegs.length}/${totalSegs} 段）`;
  const segChips = $("#samSegChips");
  let segHtml = "";
  for (let i = 2; i <= st.segTotal; i++) {
    const on = st.selectedSegs.has(i);
    segHtml += `<button type="button" class="sam-seg-chip ${on ? "on" : ""}" data-seg="${i}">第${i}段</button>`;
  }
  segChips.innerHTML = segHtml;
  segChips.querySelectorAll(".sam-seg-chip").forEach(b => {
    b.onclick = () => {
      const s = parseInt(b.dataset.seg, 10);
      if (st.selectedSegs.has(s)) st.selectedSegs.delete(s);
      else st.selectedSegs.add(s);
      renderSegApplyMainModal();
    };
  });

  // 预览与校验
  const activeRows = st.rows.filter(r => r.checked && isValidPhoto(state.photos[r.mainIdx]));
  const errEl = $("#samErr");
  const warnEl = $("#samWarn");
  const prevBox = $("#samPreview");
  const confirmBtn = $("#btnSegApplyMainConfirm");
  const statusEl = $("#samStatus");

  let errMsg = "";
  if (dups.size > 0) {
    const list = Array.from(dups).sort((a, b) => a - b).map(k => `位置 ${k + 1}`).join("、");
    errMsg = `目标分段 ${list} 被多个主图重复指定，请为每张勾选的主图选择不同的目标位置`;
  }
  errEl.textContent = errMsg;
  errEl.style.display = errMsg ? "block" : "none";

  let shiftedCnt = 0, overflowCnt = 0, singlePoseOverwriteCnt = 0;
  const previewRows = targetSegs.map(s => {
    const res = computeSegApplyResult(s, st);
    if (res.shifted) shiftedCnt++;
    if (res.overflow) overflowCnt++;
    if (st.mode === "replace" && res.before.length === 1 && isPoseRefPhoto(res.before[0]) && res.overwroteExisting) {
      singlePoseOverwriteCnt++;
    }
    return { seg: s, res };
  });

  const warns = [];
  if (singlePoseOverwriteCnt > 0 && isRef) {
    warns.push(`有 ${singlePoseOverwriteCnt} 个分段原本仅有 1 张姿势图，按位置替换会覆盖该姿势图；如需保留姿势图并把主图放到前面，请切换上方「前置插入」。`);
  }
  if (shiftedCnt > 0) {
    warns.push(`有 ${shiftedCnt} 个分段原有图数量少于目标位置编号，对应主图将按顺序紧接在末尾填入。`);
  }
  if (overflowCnt > 0) {
    warns.push(`有 ${overflowCnt} 个分段合并后超过 ${limit} 张上限，超出部分已自动截断。`);
  }
  warnEl.textContent = warns.join(" ");
  warnEl.style.display = warns.length ? "block" : "none";

  const renderMiniList = (arr, highlightSet, tagText) => {
    if (!arr.length) return '<span class="sam-empty-slot">无本段图</span>';
    return arr.map((p, idx) => {
      const hi = highlightSet && highlightSet.has(idx);
      if (isMissingPhoto(p)) {
        const ref = p.ref || p.name || "缺失图片";
        return `<div class="sam-mini miss" title="位置 ${idx + 1}：缺失占位（${escapeHtml(ref)}）">
          <span class="num">${idx + 1}</span>
          <span class="miss-txt">缺</span>
        </div>`;
      }
      return `<div class="sam-mini ${hi ? "hi" : ""}" title="位置 ${idx + 1}：${escapeHtml(p.name)}" data-short="${escapeHtml(shortName(p.name))}">
        <img src="${imgSrc(p)}" loading="lazy">
        <span class="num">${idx + 1}</span>
        ${hi ? `<span class="chg">${tagText}</span>` : ""}
      </div>`;
    }).join("");
  };

  if (!targetSegs.length) {
    prevBox.innerHTML = '<div class="hintline">请在上方选择至少 1 个生效分段</div>';
  } else {
    const chgTag = st.mode === "prepend" ? "插" : "换";
    prevBox.innerHTML = previewRows.map(({ seg, res }) => `<div class="sam-prev-row">
      <span class="sam-prev-seg">第 ${seg} 段</span>
      <div class="sam-prev-list">${renderMiniList(res.before, null, "")}</div>
      <span class="sam-prev-arrow">→</span>
      <div class="sam-prev-list">${renderMiniList(res.after, res.changedIdx, chgTag)}</div>
    </div>`).join("");
  }

  const canConfirm = activeRows.length > 0 && targetSegs.length > 0 && !errMsg;
  confirmBtn.disabled = !canConfirm;
  if (!activeRows.length) {
    statusEl.textContent = "请勾选至少 1 张要套用的主参考图";
    confirmBtn.textContent = "确认应用";
  } else if (!targetSegs.length) {
    statusEl.textContent = "请至少选择 1 个目标分段";
    confirmBtn.textContent = "确认应用";
  } else if (errMsg) {
    statusEl.textContent = "请先解决目标位置冲突";
    confirmBtn.textContent = "确认应用";
  } else {
    const mapText = st.mode === "prepend"
      ? activeRows.map(r => `主${r.mainIdx + 1}`).join("、") + " 前置插入"
      : activeRows.slice().sort((a, b) => a.segIdx - b.segIdx).map(r => `主${r.mainIdx + 1}→位${r.segIdx + 1}`).join("、");
    statusEl.textContent = `规则：${mapText} · 应用到 ${targetSegs.length} 个分段`;
    confirmBtn.textContent = st.mode === "prepend"
      ? `确认插入到 ${targetSegs.length} 个分段`
      : `确认替换 ${targetSegs.length} 个分段`;
  }
}

function applySegApplyMainModal(){
  const st = _samState;
  if (!st) return;
  const activeRows = st.rows.filter(r => r.checked && isValidPhoto(state.photos[r.mainIdx]));
  const targetSegs = samTargetSegList();
  if (!activeRows.length || !targetSegs.length) return;
  if (getSamDuplicateTargets(st).size > 0) return;

  targetSegs.forEach(seg => {
    const res = computeSegApplyResult(seg, st);
    state.segmentPhotos[seg] = res.after;
    state.segUseMain[seg] = false;
  });

  const summary = st.mode === "prepend"
    ? activeRows.map(r => `主${r.mainIdx + 1}`).join("、") + " 已前置插入"
    : activeRows.slice().sort((a, b) => a.segIdx - b.segIdx).map(r => `主${r.mainIdx + 1}→位${r.segIdx + 1}`).join("、");
  const segCount = targetSegs.length;

  closeSegApplyMainModal();
  renderChainPrompts();
  if (state.segPick) renderSegPhotoPool();
  const voicedCnt = activeRows.filter(r => typeof voiceBound === "function" && voiceBound(state.photos[r.mainIdx].name)).length;
  showSegBulkToast(`✓ 已更新 ${segCount} 个分段（${summary}）` + (voicedCnt ? " · 已绑定音色随之共用" : ""));
}
