/* Tela Studio · 通用弹窗全屏切换（姿态库 / 音色管理等） */
function setModalFullscreen(maskId, btnId, on){
  const mask = maskId ? document.getElementById(maskId) : null;
  if (!mask) return;
  const active = !!on;
  mask.classList.toggle("modal-fullscreen", active);
  const btn = btnId ? document.getElementById(btnId) : null;
  if (btn) {
    btn.textContent = active ? "⤡ 退出全屏" : "⤢ 全屏";
    btn.title = active ? "退出全屏" : "全屏显示";
    btn.setAttribute("aria-pressed", active ? "true" : "false");
    btn.setAttribute("aria-label", active ? "退出全屏" : "全屏显示");
  }
}

function toggleModalFullscreen(maskId, btnId){
  const mask = maskId ? document.getElementById(maskId) : null;
  if (!mask) return;
  setModalFullscreen(maskId, btnId, !mask.classList.contains("modal-fullscreen"));
}
