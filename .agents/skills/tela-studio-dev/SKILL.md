---
name: tela-studio-dev
description: >-
  Tela Studio 项目开发与 UI 规范技能。在修改或新增 Tela Studio 的前端页面、CSS/JS、后端 Python 模块或交互提示时必须遵守：严禁使用浏览器原生 alert/confirm/prompt 弹框、保持前后端模块化拆分、以及分段参考图按位置映射约定。
---

# Tela Studio 项目开发规范

在对本项目（`ui/` 下的前端与后端代码）进行任何开发、修改或重构时，必须严格遵守以下规范。

## 1. 严禁使用浏览器原生弹框（铁律）

- **禁止**在任何前端代码（`ui/static/js/*.js`、`ui/index.html`）中调用浏览器原生弹框：
  - `alert(...)` / `window.alert(...)`
  - `confirm(...)` / `window.confirm(...)`
  - `prompt(...)` / `window.prompt(...)`
- 浏览器原生弹框会出现 `127.0.0.1:7860 显示` 标题、破坏暗色主题并阻塞整个标签页，**绝不允许重新引入**。
- **必须统一使用** `ui/static/js/dialogs.js` 提供的自定义暗色交互组件：

| 场景 | 必须使用的 API | 示例 |
| --- | --- | --- |
| 校验提醒、数量上限、操作成功/失败反馈（**默认首选，不阻塞操作**） | `uiToast(message, type)` | `uiToast("请先选择主参考图", "warn")` / `uiToast(data.error, "error")` / `uiToast("已保存", "ok")` |
| 需要用户停下来阅读的多行报错或长说明（单按钮确认） | `uiAlert(msgOrOpts)` | `uiAlert({ title: "JSON 格式解析失败", desc: errMsg, type: "error" })` |
| 删除、停止任务等危险或重要二次确认 | `await uiConfirm(opts)` | `await uiConfirm({ title: "停止任务", desc: "...", danger: true })` |
| 重命名、填写名称等文本输入 | `await uiPrompt(opts)` | `await uiPrompt({ title: "重命名", value: oldName })` |

- `uiToast` 的 `type` 可选值：`"warn"`（默认，琥珀色）、`"error"`（红色）、`"ok"`（绿色）、`"info"`（蓝色）。

## 2. 模块化组织规范（禁止把逻辑堆到单文件）

- **后端（Python，仅使用标准库）**：
  - `ui/server.py` 仅作为薄启动入口（调用 `studio.app.main()`），禁止把业务逻辑或路由写回 `ui/server.py`。
  - 业务模块按职责放在 `ui/studio/`（如 `config.py`、`state.py`、`job.py`、`runner.py`、`job_queue.py`、`media.py`、`history.py`、`uploads.py`、`poselib.py`、`importer.py` 等）。
  - 运行时可变全局状态（`CURRENT`、`QUEUE`、`TRASH`、`MERGING_CHAINS`、`CURRENT_LOCK`）统一通过 `from . import state` 访问，避免循环依赖。
  - HTTP 接口按业务拆分在 `ui/studio/routes/*.py`，统一在 `ui/studio/routes/__init__.py` 注册，`http_handler.py` 只负责响应输出与分发。
- **前端（原生 HTML / CSS / JS，无构建步骤）**：
  - `ui/index.html` 仅保留 HTML 结构与外链 `<link>` / `<script>`，禁止重新内联大段 `<style>` 或 `<script>`。
  - 样式拆分在 `ui/static/css/*.css`；脚本拆分在 `ui/static/js/*.js`（classic script 共享全局作用域，注意 `ui/index.html` 的引入顺序，`main.js` 必须最后加载）。
  - 新增较复杂弹窗或独立功能时，新建独立 JS 文件（如 `seg-apply-main.js`），并在 `ui/static/css/base.css` 的 `body.photos-hidden` 规则中同步兼容含参考图缩略图的新弹窗，同时在 `main.js` 中补全 `Escape` 键关闭支持。

## 3. 多段续写参考图约定

- 批量将主参考图应用到第 2–N 段时，不得简单把全部主参考图整组覆盖/前置到所有分段（否则各段姿势参考图与人物会全部雷同）。
- 必须通过 `ui/static/js/seg-apply-main.js` 的按位置映射弹框（`#segApplyMainModal`），让用户选择主图哪几个位置替换分段哪些位置（或显式选择「前置插入」），保留各段独立参考图。

## 4. 提交前必做检查

修改前端或后端代码后，执行以下验证：

1. **原生弹框零命中检查**（必须无任何输出）：
   - PowerShell：
     `Select-String -Path ui\static\js\*.js, ui\index.html -Pattern '\b(window\.)?(alert|confirm|prompt)\s*\('`
   - Bash / ripgrep：
     `rg '\b(window\.)?(alert|confirm|prompt)\s*\(' ui/static/js ui/index.html`
2. **JS 语法检查**：对所有 `ui/static/js/*.js` 运行 `node --check`。
3. **Python 静态检查**：对 `ui/server.py` 与 `ui/studio/` 运行语法/导入检查（如 `python -m py_compile` 或 `pyflakes`）。
