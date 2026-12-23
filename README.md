# Tela Studio

基于 [Sfumato `tela`](https://github.com/sfumato-ai/tela) 与 **MiniMax-H3** 的本地视频生成 Web 工作台。

后端仅使用 Python 标准库（零第三方依赖），前端采用原生 HTML / CSS / JavaScript（无需构建工具），支持人物参考（Ref2VA）、首帧图生视频（I2V）、文生视频（T2V）、多段逐段续写与分段视频无缝合并、参考图与姿态库管理、按参考图绑定音色、AI 辅助生成符合 MiniMax-H3 规范的提示词、任务队列、历史作品断点续跑与工作室播放器。

---

## 核心功能

- **三种生成模式**
  - **人物参考（Ref2VA）**：支持最多 8 张参考图（`<Picture 1>` / `<Subject 1>` …），搭配 Pika 6 步加速，支持多人物与姿势参考。
  - **首帧图生视频（I2V）**：上传首帧图驱动画面运动（FL2VA + Turbo 8 步加速）。
  - **文生视频（T2V）**：纯文本生成视频与音频。
- **参考图片库、大图预览与姿态库**
  - 拖拽 / 批量上传、替换指定槽位（保持 `<Picture N>` 顺序不变）、排序与删除/替换占用保护（阻止修改运行中或排队任务正在使用的图片）。
  - 支持自定义图片分类、常用分类置顶（★）、按分类批量添图、分类筛选记忆、**参考图大图预览（缩放 / 左右切换 / 快捷绑定音色）**与隐私「隐藏图片」模式（全弹窗联动遮罩）。
  - 支持对接本地姿态库（`TELA_POSELIB_DIR`），按体系 / 分类 / 关键词与多视角筛选并一键导入。
- **按参考图绑定音色（音色管理）**
  - 支持上传 WAV / MP3 / M4A / AAC / FLAC / OGG 音频到音色库并在弹框内试听管理（删除时自动校验任务占用）。
  - 任意参考图均可单独绑定音色；Ref2VA 渲染时自动按 `<Subject N>` 注入 `<Audio N>` 音色绑定，未绑定图片保持 AI 自动音色。
- **AI 生成提示词（MiniMax-H3 规范引擎）**
  - 对接任意 OpenAI 兼容接口（配置保存在本地 `ui/ai_config.json`，支持环境变量覆盖），支持「AI 生成整体描述 / 分段描述」与「整组 / 单段生成或局部修改提示词」。
  - 内置 **MiniMax-H3 规范与防变形/防手脚畸形规则**：自动带入各段参考图、音色、时长（含 `17k+5` 帧网格换算）与衔接方式；提供「标准 H3 规范 / 单镜头连续 POV / 电影感多镜头叙事」预设；支持按关键词轻量化检索本地参考库（`.md` / `.txt` 词库与 7860 `.json` 范例）。
  - 生成后自动执行 **H3 规范校验**（字段完整性与顺序、`[Shot 1]` 与切镜时间戳、悬空 `<Picture N>`、正文语言规范、负面防畸形词与输出截断检测），支持一键应用到编辑区或导出 7860 兼容 `.json`。
  - **分段视频合并（无缝衔接）**：AI 弹窗开启后，多段提示词按一条连续长镜头规划——第 2 段起精确承接上一段最后一帧的姿态、位置、机位、光线、环境声与动作阶段，跨段禁止重复动作与台词；台词脚本按段顺序生成并跨段去重，新增跨段重复台词与淡出/黑场/结束语等断点校验并自动修复；自动匹配姿势参考图时全部分段共用同一姿势；超过 4 段时改为顺序逐段生成并传递上一段提示词结尾。应用结果时自动开启「取前段视频（段间衔接）」与「自动拼接成片」，并清空冲突的续写源；导出 JSON 同步带上 `merge` 与 `chain_continue`。
- **多段生成与逐段续写（最多 20 段）**
  - 支持「每段独立」或「段间续写」；开启段间续写且各分段参考图一致时，优先通过 tela 故事板（`--shots` + `continue`）**一次性连续生成全部段落**，再按帧精确切分为 `seg_01`、`seg_02`… 并保留连续成片，段间零差异、零重叠、无重复帧，合并后的成片像一次连续生成。
  - 若各分段参考图不一致、断点续跑、首帧图模式或自定义帧数不在 `5+17k` 网格上，自动回退逐段 `--extend` 流程（截取上一段末尾 39 帧作为续写条件，生成后精确裁掉 39 帧锁定前缀，每段只保留新生成画面），同样保证每段帧数精确、零重叠。
  - 支持自动拼接成片 / 仅分段输出；分段与拼接均采用临时文件原子落盘，失败/取消不留损坏半成品；每段生成后校验帧数，合并后校验成片帧数 = 各段帧数之和，并自动执行音频响度归一化（目标 -17 LUFS）。
  - **时长上限**：单段最多 651 帧（24fps ≈ 27.1 秒）；段间续写/无缝合并每段按预留 39 帧校验最多 612 帧（`5+17k` 网格实际最大 600 帧 ≈ 25 秒）；最多 20 段。
  - 支持从历史成片作为「续写源」继续延展（单段，锁定原片帧 + 新增帧总长不超过 651 帧 ≈ 27.1 秒）。
  - **一键使用主参考图（按位置替换 / 前置插入）**：可视化选择主参考图哪几个位置替换分段哪些位置，自动识别各段不同的姿势槽位避免误覆盖，并提供实时「替换前 → 替换后」预览。
- **提示词管理与导入导出**
  - 内置常用模板、支持按模式过滤的提示词库（保存 / 另存为 / 删除）、主提示词实时字数统计与一键复制、放大编辑弹窗（支持 `Ctrl+Enter` 快捷应用）与随机种子一键生成（🎲）。
  - 支持导入 UTF-8 编码的 `.txt`（`--- 第N段 ---` 分段）与 `.json`（含全局参考图、分段参考图、帧数与续写参数），缺失图片保留原槽位占位并给出位置提示。
- **队列、历史与工作室播放器**
  - **生成队列 & 删除列表**：支持排队、调整顺序、编辑任务提示词/参考图、移入删除列表与恢复（`ui/trash.json` 持久化）。
  - **历史作品**：支持实时关键词搜索、按类型筛选、查看/编辑历史提示词（自动剥离音色注入块）、导入到编辑区、未完成分段任务「继续生成」、一键「再生成一份」、后期「拼接分段」、自定义重命名与定位输出目录。
  - **内置播放器**：支持收起/展开并记忆状态、逐帧步进（`←`/`→` 或 `,`/`.`）、倍速、循环（`L`）、静音（`M`）、大屏影院模式（`F`）、截取当前帧保存 PNG 或直接加入参考图库、分段播放列表与「以此续写」。
- **运行日志与 GPU 监控**
  - **分级轮转日志**：服务主日志写入 `cache/logs/tela-studio.log`，警告与错误写入 `cache/logs/error.log`，单任务日志归档至 `cache/logs/jobs/`，并捕获未处理线程异常。
  - **GPU 监控日志**：渲染期间通过 `nvidia-smi` 定时采样并记录到 `cache/gpu/<job_id>.csv`，任务结束自动输出 GPU 利用率、显存峰值与 PCIe 链路汇总。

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
| `TELA_LOG_LEVEL` | 后端运行日志级别（`DEBUG` / `INFO` / `WARNING` / `ERROR`） | `INFO` |
| `TELA_AI_BASE_URL` | AI 提示词生成接口地址（优先于 `ui/ai_config.json`） | `https://api.initapi.ai/v1` |
| `TELA_AI_API_KEY` | AI 接口密钥（优先于 `ui/ai_config.json`，不写盘） | 未设置 |
| `TELA_AI_MODEL` | AI 生成模型名称 | `deepseek-v4.1-flash-abliterated` |
| `TELA_AI_REF_DIRS` | 本地参考库目录列表（分号或换行分隔） | 未设置 |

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
│   │   ├── http_handler.py            # 请求响应、JSON 校验与路由分发
│   │   ├── logging_setup.py           # 轮转运行日志、错误日志与异常钩子
│   │   ├── config.py                  # 路径、模型与窗口参数常量
│   │   ├── state.py                   # 运行时共享状态（当前任务 / 队列 / 删除列表）
│   │   ├── job.py / job_queue.py      # 任务模型、进度解析与队列调度
│   │   ├── runner.py / command.py     # 渲染执行（原子落盘、tela --shots 故事板连续生成）与 tela render 命令构造
│   │   ├── media.py / gpu.py          # ffprobe/ffmpeg 裁剪拼接与 GPU 监控
│   │   ├── history.py / history_prompt.py  # 历史清单、提示词编辑与续跑/再生成
│   │   ├── prompts.py / titles.py     # 提示词库与自定义标题持久化
│   │   ├── trash_store.py             # 删除列表本地 JSON 持久化（ui/trash.json）
│   │   ├── uploads.py / poselib.py    # 参考图分类元数据与本地姿态库检索导入
│   │   ├── voice_refs.py              # 音色库管理、图片-音色绑定与提示词注入/剥离
│   │   ├── ai_prompt.py               # AI 提示词与分镜描述生成（OpenAI 兼容接口）
│   │   ├── ai_h3_rules.py             # MiniMax-H3 规范、防变形约束与输出校验
│   │   ├── ai_ref_library.py          # 本地提示词参考库与 7860 范例轻量化检索
│   │   ├── importer.py / doctor.py    # JSON 导入解析与环境检测
│   │   └── routes/                    # HTTP 路由按业务拆分（state / jobs / history / prompts / uploads / voice / ai / poselib / system / static / assets）
│   └── static/
│       ├── css/                       # 拆分样式表（base / modal / polish / photos / dialogs / voice-ref / photo-preview / ai-prompt / studio-theme）
│       └── js/                        # 拆分前端脚本（core / dialogs / photos / photo-manager / poselib / segment-photos / seg-apply-main / prompts / import / player / queue / voice-ref / photo-preview / ai-prompt / render / history / main）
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
