# Tela Studio

基于 [Sfumato `tela`](https://github.com/sfumato-ai/tela) 与 **MiniMax-H3** 的本地视频生成 Web 工作台。

后端仅使用 Python 标准库（零第三方依赖），前端采用原生 HTML / CSS / JavaScript（无需构建工具），支持人物参考（Ref2VA）、首帧图生视频（I2V）、文生视频（T2V）、多段逐段续写、参考图与姿态库管理、任务队列、历史作品断点续跑与工作室播放器。

---

## 核心功能

- **三种生成模式**
  - **人物参考（Ref2VA）**：支持最多 8 张参考图（`<Picture 1>` / `<Subject 1>` …），搭配 Pika 6 步加速，支持多人物与姿势参考。
  - **首帧图生视频（I2V）**：上传首帧图驱动画面运动（FL2VA + Turbo 8 步加速）。
  - **文生视频（T2V）**：纯文本生成视频与音频。
- **参考图片库与姿态库**
  - 拖拽 / 批量上传、替换指定槽位（保持 `<Picture N>` 顺序不变）、排序与删除保护（阻止删除运行中或排队任务正在使用的图片）。
  - 支持自定义图片分类、常用分类置顶（★）、按分类批量添图与隐私「隐藏图片」模式。
  - 支持对接本地姿态库（`TELA_POSELIB_DIR`），按体系 / 分类 / 关键词与多视角筛选并一键导入。
- **多段生成与逐段续写（最多 20 段）**
  - 支持「每段独立」或「段间续写（自动取上一段末尾 39 帧衔接并裁除锁定前缀）」，以及自动拼接成片 / 仅分段输出。
  - 支持从历史成片作为「续写源」继续延展。
  - **一键使用主参考图（按位置替换 / 前置插入）**：可视化选择主参考图哪几个位置替换分段哪些位置，自动识别各段不同的姿势槽位避免误覆盖，并提供实时「替换前 → 替换后」预览。
- **提示词管理与导入导出**
  - 内置常用模板、支持按模式过滤的提示词库（保存 / 另存为 / 删除）与放大编辑弹窗。
  - 支持导入 UTF-8 编码的 `.txt`（`--- 第N段 ---` 分段）与 `.json`（含全局参考图、分段参考图、帧数与续写参数），自动校验缺失图片并给出位置提示。
- **队列、历史与工作室播放器**
  - **生成队列 & 删除列表**：支持排队、调整顺序、编辑任务提示词/参考图、移入删除列表与恢复。
  - **历史作品**：支持查看/编辑历史提示词、导入到编辑区、未完成分段任务「继续生成」、一键「再生成一份」、后期「拼接分段」、自定义重命名与定位输出目录。
  - **内置播放器**：支持逐帧步进（`←`/`→` 或 `,`/`.`）、倍速、循环（`L`）、静音（`M`）、大屏影院模式（`F`）、截取当前帧保存 PNG 或直接加入参考图库、分段播放列表与「以此续写」。
- **GPU 监控日志**
  - 渲染期间通过 `nvidia-smi` 定时采样并记录到 `cache/gpu/<job_id>.csv`，任务结束自动输出 GPU 利用率、显存峰值与 PCIe 链路汇总。

---

## 环境准备

由于模型权重与二进制文件体积较大，仓库不包含以下目录（已在 `.gitignore` 中忽略），运行前需自行放置到项目根目录：

- `bin/`：`tela.exe`、`ffmpeg.exe`、`ffprobe.exe` 及 CUDA 运行时 DLL
- `models/`：MiniMax-H3 checkpoints 与 LoRA 权重（或在 `COMFYUI_MODELS` 目录中共享）
- **Python 3.10+**（后端仅使用标准库；若替换上传图片时需自动转码不同后缀，可选安装 `Pillow`）

---

## 快速启动

### 方式一：命令行启动（推荐）

在项目根目录执行：

```powershell
python ui/server.py
```

默认监听 `http://127.0.0.1:7860`（若端口被占用会自动顺延尝试后续端口）。如需自动打开浏览器，可设置环境变量 `TELA_GUI_OPEN_BROWSER=1`。

### 方式二：使用 Windows 启动脚本

- 双击或运行 `tela-gui.cmd` 启动本地工作台并自动打开浏览器（脚本中默认路径为 `d:\tela`，如部署在其他目录请按需修改脚本内路径）。
- 使用 `render-ref.cmd` 进行命令行快速单段渲染：
  ```cmd
  render-ref.cmd <prompt_file> [frames] [output.mp4]
  ```

### 常用环境变量

| 环境变量 | 说明 | 默认值 |
| --- | --- | --- |
| `TELA_GUI_PORT` | Web 服务监听起始端口 | `7860` |
| `TELA_GUI_OPEN_BROWSER` | 设为 `1` 时启动后自动打开浏览器 | 未开启 |
| `TELA_GUI_NO_BROWSER` | 设为 `1` 时强制不自动打开浏览器 | 未设置 |
| `TELA_POSELIB_DIR` | 本地姿态库目录路径 | `D:\AI\姿态库` |

> 其他默认路径与采样参数见 `ui/studio/config.py`（如 `COMFY_MODELS`、窗口参数 `WINDOW_*`、帧数上限 `MAX_FRAMES` 等）。

---

## 提示词导入格式

- **TXT 模板**：见 [`ui/prompt_import_template.txt`](ui/prompt_import_template.txt)，使用 `--- 第1段 ---`、`--- 第2段 ---` 分隔多段提示词。
- **JSON 模板**：见 [`ui/prompt_import_template.json`](ui/prompt_import_template.json)，支持同时指定全局 `photos` 与每段 `segments[].photos`（可填已上传图片文件名、姿态库姿势 ID 或本地图片绝对路径）：

```json
{
  "name": "两段人物参考示例",
  "title": "示例作品标题",
  "mode": "ref",
  "frames": 73,
  "merge": true,
  "chain_continue": false,
  "photos": ["person_ref.jpg"],
  "segments": [
    { "prompt": "第 1 段提示词...", "photos": ["person_ref.jpg", "full_single_P001_diag"] },
    { "prompt": "第 2 段提示词...", "photos": ["person_ref.jpg", "full_sexy_P002_front"] }
  ]
}
```

---

## 项目结构

```text
.
├── ui/
│   ├── server.py                      # 后端薄启动入口
│   ├── index.html                     # 前端页面结构与外链入口
│   ├── prompt_import_template.txt     # TXT 提示词导入模板
│   ├── prompt_import_template.json    # JSON 提示词导入示例
│   ├── studio/                        # 后端业务模块（Python 标准库）
│   │   ├── app.py                     # HTTP 服务启动与单实例检测
│   │   ├── http_handler.py            # 请求响应与路由分发
│   │   ├── config.py                  # 路径、模型与窗口参数常量
│   │   ├── state.py                   # 运行时共享状态（当前任务 / 队列 / 删除列表）
│   │   ├── job.py / job_queue.py      # 任务模型、进度解析与队列调度
│   │   ├── runner.py / command.py     # 渲染执行与 tela render 命令构造
│   │   ├── media.py / gpu.py          # ffprobe/ffmpeg 裁剪拼接与 GPU 监控
│   │   ├── history.py / history_prompt.py  # 历史清单、提示词编辑与续跑/再生成
│   │   ├── prompts.py / titles.py     # 提示词库与自定义标题持久化
│   │   ├── uploads.py / poselib.py    # 参考图分类元数据与本地姿态库检索导入
│   │   ├── importer.py / doctor.py    # JSON 导入解析与环境检测
│   │   └── routes/                    # HTTP 路由按业务拆分（state / jobs / history / prompts / uploads / poselib / system / static）
│   └── static/
│       ├── css/                       # 拆分样式表（base / modal / polish / photos / dialogs）
│       └── js/                        # 拆分前端脚本（core / dialogs / photos / photo-manager / poselib / segment-photos / seg-apply-main / prompts / import / player / queue / render / history / main）
├── presets/                           # tela CLI 预设参数（default / anyflow2 / ideogram4.6 / viggle-remake）
├── tela-gui.cmd                       # Windows GUI 快捷启动脚本
├── render-ref.cmd                     # Windows CLI 人物参考渲染脚本
├── AGENTS.md / CLAUDE.md              # 跨平台 AI 协作开发规范
├── .agents/skills/tela-studio-dev/    # 开放标准项目开发 Skill（同步镜像于 .claude/skills/）
├── .cursor/rules/                     # Cursor 项目规则
├── .github/copilot-instructions.md    # GitHub Copilot 项目指令
├── LICENSE                            # Business Source License 1.1
├── LICENSE.LGPL-2.1                   # LGPL 2.1 许可声明（FFmpeg）
└── THIRD_PARTY_NOTICES.txt            # 第三方组件与模型许可声明
```

---

## 开发规范与检查

项目已内置跨平台 AI 协作规则与开发 Skill（详见 [`AGENTS.md`](AGENTS.md) 与 [`.agents/skills/tela-studio-dev/SKILL.md`](.agents/skills/tela-studio-dev/SKILL.md)），核心约定如下：

1. **严禁使用浏览器原生弹框**：禁止在前端调用 `alert()` / `confirm()` / `prompt()`，统一使用 `ui/static/js/dialogs.js` 中的 `uiToast`、`uiAlert`、`uiConfirm`、`uiPrompt`。
2. **保持前后端模块化**：不将业务逻辑重新堆回 `ui/server.py` 或 `ui/index.html`；新增弹窗需同步兼容 `body.photos-hidden` 与 `Escape` 关闭。
3. **提交前验证**：
   ```powershell
   # 1. 原生弹框零命中检查
   Select-String -Path ui\static\js\*.js, ui\index.html -Pattern '\b(window\.)?(alert|confirm|prompt)\s*\('

   # 2. 前端 JS 语法检查
   Get-ChildItem ui\static\js\*.js | ForEach-Object { node --check $_.FullName }

   # 3. 后端模块导入检查
   python -c "import sys; sys.path.insert(0, 'ui'); import studio.app, studio.routes"
   ```

---

## 许可证

- 本项目遵循 [`LICENSE`](LICENSE) 中的 **Business Source License 1.1** 条款。
- 第三方组件与预训练模型权重许可详情请参阅 [`THIRD_PARTY_NOTICES.txt`](THIRD_PARTY_NOTICES.txt) 与 [`LICENSE.LGPL-2.1`](LICENSE.LGPL-2.1)。
