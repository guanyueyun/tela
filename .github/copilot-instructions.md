# Tela Studio · Copilot 开发规范

请严格遵守根目录 `AGENTS.md` 与项目 Skill `.agents/skills/tela-studio-dev/SKILL.md` 中的全部规范：

1. **严禁使用浏览器原生弹框**：禁止在 `ui/static/js/*.js` 或 `ui/index.html` 中调用 `alert()`、`confirm()`、`prompt()`（含 `window.*`）。必须使用 `ui/static/js/dialogs.js` 提供的自定义组件：`uiToast(msg, type)`（默认首选）、`uiAlert(msgOrOpts)`、`uiConfirm(opts)`、`uiPrompt(opts)`。
2. **保持模块化拆分**：后端逻辑拆入 `ui/studio/` 与 `ui/studio/routes/`（`ui/server.py` 仅作启动入口）；前端拆入 `ui/static/css/` 与 `ui/static/js/`（`ui/index.html` 仅保留结构与外链，`main.js` 最后加载）。
3. **分段参考图保护**：批量应用主参考图须按位置选择映射替换（`ui/static/js/seg-apply-main.js`），不得整组覆盖各段原有姿势图。
4. **交付前验证**：确认前端零原生弹框调用且所有 JS 文件通过 `node --check`。
