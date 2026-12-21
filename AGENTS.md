# Tela Studio · AI 协作与项目开发规范

> 跨平台项目规则（适用于 Antigravity / Gemini、OpenAI Codex、Claude Code、Cursor、GitHub Copilot、Windsurf、OpenCode 等）。完整开发指南见项目 Skill：[`.agents/skills/tela-studio-dev/SKILL.md`](.agents/skills/tela-studio-dev/SKILL.md)。

## 强制红线

1. **严禁使用浏览器原生弹框**
   - 严禁在 `ui/static/js/*.js` 或 `ui/index.html` 中调用 `alert()`、`confirm()`、`prompt()`（含 `window.alert` / `window.confirm` / `window.prompt`）。
   - 所有提示、报错、确认与输入必须使用 `ui/static/js/dialogs.js` 提供的应用内暗色组件：
     - 轻提示（校验提醒、数量限制、接口错误/反馈，**默认首选**）：`uiToast(msg, "warn" | "error" | "ok" | "info")`
     - 单按钮提示弹框（多行报错详情、重要说明）：`uiAlert({ title, desc, type })`
     - 二次确认弹框（删除、停止等）：`await uiConfirm(opts)`
     - 文本输入弹框（重命名等）：`await uiPrompt(opts)`
   - 提交前必须自检：`\b(window\.)?(alert|confirm|prompt)\s*\(` 在 `ui/static/js/` 与 `ui/index.html` 中命中数为 **0**。

2. **禁止把逻辑堆砌到单个文件**
   - 后端（仅 Python 标准库）：`ui/server.py` 只保留启动入口；业务拆分在 `ui/studio/`，HTTP 路由拆分在 `ui/studio/routes/`，运行时共享状态统一经由 `ui/studio/state.py` 访问。
   - 前端（原生 HTML/CSS/JS）：`ui/index.html` 只保留结构与外链；CSS 拆分在 `ui/static/css/`，JS 拆分在 `ui/static/js/`（`main.js` 最后加载）。新增独立弹窗或功能应拆出独立 JS 模块，并同步适配 `body.photos-hidden` 与 `Escape` 关闭。

3. **多段续写参考图按位置替换**
   - 批量同步主参考图到分段时，不得用全部主图整组覆盖各段（避免覆盖各段独立姿势图），须沿用 `ui/static/js/seg-apply-main.js` 的按位置映射替换机制。

## 修改后验证

- 原生弹框检查：`ui/static/js/` 与 `ui/index.html` 中禁止出现原生 `alert(` / `confirm(` / `prompt(`。
- 前端语法检查：对 `ui/static/js/*.js` 执行 `node --check`。
- 后端检查：确保 `ui/studio/` 无语法错误与循环导入。
