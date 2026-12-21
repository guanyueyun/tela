---
name: tela-studio-dev
description: >-
  Tela Studio 项目开发与 UI 规范技能。在修改或新增 Tela Studio 的前端页面、CSS/JS、后端 Python 模块或交互提示时必须遵守：严禁使用浏览器原生 alert/confirm/prompt 弹框、保持前后端模块化拆分、以及分段参考图按位置映射约定。
---

# Tela Studio 项目开发规范

> 本文件与 `.agents/skills/tela-studio-dev/SKILL.md` 保持同步，供 Claude Code 等平台自动发现。

## 1. 严禁使用浏览器原生弹框（铁律）

- **禁止**在任何前端代码（`ui/static/js/*.js`、`ui/index.html`）中调用 `alert()`、`confirm()`、`prompt()`（含 `window.*`）。
- **必须统一使用** `ui/static/js/dialogs.js` 中的自定义暗色组件：
  - `uiToast(message, type)`：悬浮轻提示（`"warn"` / `"error"` / `"ok"` / `"info"`），校验提醒与状态反馈**默认首选**，不阻塞操作。
  - `uiAlert(msgOrOpts)`：自定义单按钮暗色提示弹框，适用于多行报错或需用户确认的长说明。
  - `uiConfirm(opts)`：自定义确认弹框，适用于删除、停止等二次确认。
  - `uiPrompt(opts)`：自定义输入弹框，适用于重命名、命名输入。

## 2. 模块化组织规范

- 禁止把大量逻辑写回单个文件：`ui/server.py` 仅保留启动入口，后端业务放在 `ui/studio/`、接口放在 `ui/studio/routes/`；`ui/index.html` 仅保留 HTML 与外链，样式放 `ui/static/css/`、脚本放 `ui/static/js/`（`main.js` 最后加载）。
- 含缩略图的新弹窗须兼容 `ui/static/css/base.css` 中的 `body.photos-hidden` 隐藏模式，并在 `main.js` 中支持 `Escape` 关闭。

## 3. 分段参考图约定

- 批量同步主参考图到分段时，必须通过 `ui/static/js/seg-apply-main.js` 按位置选择映射替换，禁止把全部主图整组强制覆盖到所有分段。

## 4. 修改后必做检查

1. 确认 `\b(window\.)?(alert|confirm|prompt)\s*\(` 在 `ui/static/js/` 和 `ui/index.html` 中 0 命中。
2. 对 `ui/static/js/*.js` 运行 `node --check` 确认无语法错误。
3. 后端变更需确认 `ui/studio/` 可正常导入且无循环依赖。
