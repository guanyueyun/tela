/* Tela Studio · 提示词结构语法高亮（textarea 高亮 overlay，纯原生实现，无第三方依赖） */
/* 规则：方括号前缀 [xxx] / 尖括号引用标签 <Subject N> <Picture N> <d> / (SN) / H3 结构字段名 */

const HL_RE = /(\[[^\]\n]*\])|(<[^<>\n]*>)|(\(SN\))|(\b(?:subject_definitions|summary|retention_analysis|detailed_description|non_diegetic_music)\b)/g;

function highlightPrompt(text){
  if (!text) return "";
  return String(text).replace(HL_RE, function(m, p1, p2, p3, p4){
    const cls = p1 ? "hl-bracket" : (p2 ? "hl-tag" : (p3 ? "hl-sn" : "hl-field"));
    return '<span class="' + cls + '">' + escapeHtml(m) + '</span>';
  });
}

/* 把 textarea 包装成「透明文字 + 高亮底层」的编辑器，滚动与程序化赋值均自动同步 */
function mountHighlight(ta){
  if (!ta || ta._hl) return;
  ta._hl = true;
  const cs = getComputedStyle(ta);

  const wrap = document.createElement("div");
  wrap.className = "hl-editor";
  wrap.style.backgroundColor = cs.backgroundColor;
  wrap.style.borderRadius = cs.borderRadius;

  const bd = document.createElement("div");
  bd.className = "hl-backdrop";
  bd.setAttribute("aria-hidden", "true");
  bd.style.top = cs.borderTopWidth;
  bd.style.left = cs.borderLeftWidth;
  bd.style.right = cs.borderRightWidth;
  bd.style.bottom = cs.borderBottomWidth;
  bd.style.paddingTop = cs.paddingTop;
  bd.style.paddingRight = cs.paddingRight;
  bd.style.paddingBottom = cs.paddingBottom;
  bd.style.paddingLeft = cs.paddingLeft;
  bd.style.font = cs.font;
  bd.style.lineHeight = cs.lineHeight;
  bd.style.letterSpacing = cs.letterSpacing;

  ta.style.color = "transparent";
  ta.style.backgroundColor = "transparent";
  ta.style.caretColor = cs.color;

  ta.parentNode.insertBefore(wrap, ta);
  wrap.appendChild(bd);
  wrap.appendChild(ta);

  const sync = function(){
    bd.innerHTML = highlightPrompt(ta.value) + "\n";
    bd.scrollTop = ta.scrollTop;
    bd.scrollLeft = ta.scrollLeft;
  };
  ta._hlSync = sync;

  ta.addEventListener("input", sync);
  ta.addEventListener("scroll", function(){ bd.scrollTop = ta.scrollTop; bd.scrollLeft = ta.scrollLeft; });

  /* 拦截 value 赋值：让程序化写入（如 .value = x）也触发高亮同步 */
  const desc = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value");
  Object.defineProperty(ta, "value", {
    get: desc.get,
    set: function(v){ desc.set.call(this, v); if (this._hlSync) this._hlSync(); },
    configurable: true
  });

  sync();
}
