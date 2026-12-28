# 当前开发基线与验收矩阵

更新时间：2026-12-28

## 1. 基线结论

当前开发基线是 `cross-platform-workbench`。本文件只描述这套项目的当前状态，`605工作台` 暂作历史实现、方法参考和旧版试装资料。

Open WebUI 集成试验第一轮已纳入本基线。适配层只做 OpenAI 协议转换，案件隔离、引用回查、外发确认和 Word 导出仍由工作台后端负责。

当前版本未达到正式发布条件。现有自动化测试证明了大量本机功能，真实 macOS、真实供应商、WPS、脱敏案件和现场验收仍需补证。

## 2. 基线身份

| 项目 | 当前值 |
| --- | --- |
| 仓库 | `cross-platform-workbench` |
| 分支 | `main` |
| 提交 | 本轮最终提交 |
| 提交说明 | `feat: close Open WebUI production access boundaries` |
| 提交时间 | 2026-12-27 |
| 工作区状态 | 干净，跟踪 `origin/main` |
| Python | 3.12.7 |
| python-docx | 1.2.0 |
| PyMuPDF | 1.27.2.3 |
| 测试命令 | `python -m unittest discover -s tests -q` |
| 最近测试结果 | 174 项，171 项通过，3 项跳过，耗时 130.264 秒 |
| 浏览器证据 | Windows Chrome，Playwright，Open WebUI v0.14.3 Docker 实例，工作台本地 HTTP 服务 |

最近一次测试的完整结果是 `OK (skipped=3)`。跳过项与 Windows 无法执行 macOS 原生 Chrome 和 macOS 目标部署流程，以及符号链接权限有关。

## 3. 当前架构

```text
浏览器前端
  frontend/index.html
  frontend/app.js
  frontend/style.css
        |
        | 本机 JSON API
        v
后端服务
  backend/server.py
  backend/storage.py
  backend/research_flow.py
  backend/model_provider.py
  backend/exporter.py
        |
        +-- SQLite 资料库
        +-- 原始文件目录 originals
        +-- 本地资料检索与引用
        +-- 外部模型适配器
        +-- Word 导出
        +-- 备份恢复

平台启动
  platform/launch.py
  platform/start_windows.cmd
  platform/start_macos.command
  backend/openwebui_adapter.py
  integrations/openwebui_law_workbench_pipe.py
```

当前已覆盖的主要能力包括案件和公开资料隔离、PDF/DOCX/TXT/MD 导入、重复和版本处理、自然语言检索、稳定引用、研究计划、外发确认、模型失败保留、历史会话、Word 导出、备份恢复和法律代码只读清单。

日常跨平台入口已统一为 `platform/start_windows.cmd` 和 `platform/start_macos.command`。两个入口都调用同一套 `platform/launch.py`，默认不自动打开浏览器，在终端输出可手动输入的工作台地址。Open WebUI 保留为可选集成，不参与普通工作台的启动流程。macOS 实机检查步骤见 `docs/macos-acceptance.md`。

## 4. 已知限制和待办

| 编号 | 问题 | 优先级 | 位置 | 处理方式 |
| --- | --- | --- | --- | --- |
| GAP-01 | 普通资料导入页面只显示汇总计数，没有逐文件显示状态和原因，也没有文件夹选择入口 | 已完成 | `frontend/index.html`、`frontend/app.js`、`tests/test_browser_e2e.py` | 已支持文件夹选择、相对路径和逐文件结果 |
| GAP-02 | 启动器缺少真实启动、重复启动和清理进程的 smoke test | P0 | `platform/launch.py`、`tests/test_launcher_smoke.py` | 已覆盖 `--check`、后端和前端端口占用、重复启动失败以及活动实例清理 |
| GAP-03 | 外发关闭、未确认外发和失败分类已有测试，仍需补无可靠命中时禁止空材料外发的边界 | 已完成 | `backend/server.py`、`backend/storage.py`、`tests/test_api_workbench.py` | 无可靠命中时在创建任务前阻断外发，`key_ref` 由服务端生成且不接受客户端秘密 |
| GAP-04 | 空文字或扫描 PDF 有时返回通用正文为空，未统一提示没有文字层和未执行 OCR | 已完成 | `backend/storage.py`、`tests/test_storage.py`、`tests/test_case_import.py` | 区分普通空正文和扫描 PDF，统一返回明确提示并禁止创建空资料 |
| GAP-05 | `counterarguments` 当前固定为空，Word 会回退成需要人工补充 | 已完成 | `backend/answer_guard.py`、`backend/exporter.py`、`tests/test_answer_guard.py`、`tests/test_exporter.py` | 生成带状态、引用 ID、依据类型和待核原因的结构化反方核查项，并写入 Word |
| GAP-06 | Word 每次在临时目录生成，没有 `export_records` 持久化记录 | 已完成 | `backend/server.py`、`backend/storage.py`、`tests/test_storage.py`、`tests/test_api_workbench.py` | 使用稳定导出目录和导出记录表，支持查询与下载 |
| GAP-07 | 当前资料版本保存抽取正文，原始二进制保存策略尚未决定 | 已完成 | `backend/storage.py`、`backend/server.py`、`tests/test_storage.py`、`tests/test_case_import.py`、`tests/test_api_workbench.py`、`tests/test_backup.py` | 原始字节保存到稳定 `originals` 目录，SQLite 保存相对路径、大小和 SHA-256，支持原件下载和路径隔离 |
| GAP-08 | 当前浏览器证据使用本地假模型，未连接真实供应商 | 发布闸门 | `docs/browser_e2e_evidence.md` | 取得授权后完成一次真实模型闭环 |
| GAP-09 | macOS 原生 Chrome 流程在 Windows 上跳过 | 发布闸门 | `tests/test_macos_chrome_e2e.py` | 在目标 macOS 执行同一命令 |
| GAP-10 | WPS 实际排版、脱敏现场案件、真实 macOS 换机和 A 到 H 现场验收未完成 | 发布闸门 | `02_项目资料/`、`03_测试与验收/` | 形成现场记录和签收结论 |
| GAP-11 | Windows 和 macOS 的源码包、双击入口和换机路径需要真实目标机器记录 | P1 | `platform/package.py`、`tests/test_packaging.py` | 自动化已覆盖包清单、随机工作目录、Windows `.cmd` 和解包恢复，macOS 原生入口仍需现场执行 |
| GAP-12 | Open WebUI 目标部署的真实目录账号和脱敏案件验收仍未完成 | 发布闸门 | `backend/openwebui_adapter.py`、`backend/storage.py`、`integrations/openwebui_law_workbench_pipe.py`、`tests/test_openwebui_adapter.py`、`tests/test_openwebui_pipe.py` | Windows 本机已完成两个真实密码账号登录、最小模型可见范围、身份映射、`case_members`、成员过滤、反向代理信任边界、跨案 403 和历史会话隔离。目标部署仍需记录真实目录用户和数据脱敏结果 |

### P0-02 已完成

- 资料导入页现在支持单文件和文件夹两种入口。
- 文件夹导入保留 `webkitRelativePath`，逐项显示相对路径、状态、标题、版本和失败原因。
- 同一文件在两个入口重复选择时，前端按路径、大小和修改时间去重。
- 文件读取失败会作为单独的失败项展示，不会掩盖同批次其他文件结果。
- 后端 `/api/import` 协议未改变，继续使用逐项 `items` 和汇总 `counts`。
- 新增 API 测试和浏览器测试，覆盖三份文本资料重复导入、一个不支持格式和逐文件状态。

### P0-03 已完成
- `tests/test_launcher_smoke.py` 通过进程级测试覆盖 `--check` 启动前后端并在退出后释放端口。
- 后端端口或前端端口被占用时，启动器返回失败并保留现有监听者。
- 重复启动失败时，第一个实例依然可用，测试结束后后端和前端子进程均被回收。
- `platform/launch.py` 在启动前增加端口预检，`backend/server.py` 禁止同时重用同一监听端口。

### P0-04 已完成
- `external_allowed=true` 且没有可靠本地命中时，后端在创建任务和调用外部模型前返回错误，不发送空材料或问题。
- 供应商配置忽略客户端提供的 `key_ref`，只保存服务端生成的 `memory:<provider_id>` 标记，清除密钥后保存空引用。
- 新增 API 回归，验证无命中外发不会调用模型、不会创建任务，恶意 `key_ref` 不会进入 API 响应或 SQLite 文件。

### P0-05 已完成
- PDF 提取成功但正文为空时，识别为无文字层或疑似扫描件，提示当前未执行 OCR，并拒绝保存资料。
- 普通空 TXT、MD 或 DOCX 返回明确的空正文提示，案例导入不会把扫描 PDF 二进制回退成可搜索文本。
- 新增文字 PDF 保持页码定位的回归，以及普通资料导入、案例导入和扫描 PDF 的失败结果测试。

### P0-06 已完成
- `answer_meta.counterarguments` 和 `answer_meta.sections.counterarguments` 现在始终有结构化结果。
- 反方项只基于已有支持性材料生成核查问题，明确标记 `pending_review`，不会虚构相反事实或法源。
- Word 导出读取任务中的 `answer_meta`，在“正反分析”章节输出带引用标记的待核反方意见。

### P1-01 已完成

- 导出目录默认位于 SQLite 数据库目录下的 `exports`，也可使用 `WORKBENCH_EXPORT_DIR` 配置。
- `export_records` 持久化任务、案件、格式、文件名、相对路径、状态、文件大小、引用数量、警告和错误。
- 现有任务导出接口继续返回 Word 文件，同时写入完成或失败记录并返回记录 ID 响应头。每次导出使用记录目录保存，下载文件名保持 `research-{task_id}.docx`。
- 新增 `/api/exports` 查询和单条记录下载接口，查询遵循公开资料和当前案件隔离规则。
- 旧 JSON 备份接口仍不携带导出二进制文件，ZIP 迁移包已在 P1-03 携带并验证原始文件、导出文件和记录。

### P1-02 已完成

- 普通资料的原始 TXT、MD、DOCX 和 PDF 字节保存到数据库同级 `originals` 目录，目录可通过 `WORKBENCH_ORIGINALS_DIR` 配置。
- `document_versions` 和 `case_records` 保存原件相对路径、原件大小和 SHA-256，不把原始二进制塞入 SQLite 或 JSON 备份。
- 原件写入使用临时文件后原子替换，路径解析会阻止 `..` 和越过 `originals` 根目录的符号链接。
- 案例正文导入复用资料版本原件，待补案例只要带有原始字节也会保存原始字节。
- 新增资料版本和案例原件下载接口，下载仍遵循公开资料与当前案件隔离规则，并在发送前核对文件大小和 SHA-256。
- JSON 备份保留原件元数据并标记 `originals.binary_included=false`。换机迁移时需要连同 `originals` 目录一起复制并核对 SHA-256。自定义 `WORKBENCH_ORIGINALS_DIR` 时也要复制该目录。
- 旧数据库已有的正文记录不会凭空回填原件。重新导入原始文件后，系统会为该版本补保存原始字节和校验信息。

### P1-03 已完成

- 旧 JSON 备份接口继续可用，新增 ZIP 迁移包包含 `manifest.json`、原始文件、导出文件和 `export_records`。
- ZIP 内只使用相对路径和 `/` 分隔符，不携带 Windows 盘符或 macOS 绝对路径，Windows 和 macOS 使用同一包格式。
- 恢复前校验 manifest 摘要、清单路径、文件大小和 SHA-256。目标目录已有相同哈希文件时复用，内容不同则拒绝覆盖。
- 恢复按公开资料和当前案件作用域过滤文件，禁止孤立文件、越界路径和未声明 ZIP 成员进入目标目录。
- 前端新增 ZIP 迁移包下载与恢复入口，现有 JSON 下载与恢复仍保留。

### P1-04 已完成

- 新增 `platform/package.py`，可分别或同时构建 Windows 和 macOS ZIP 源码包。
- 包内使用统一的 POSIX 相对路径和 `package-manifest.json`，记录版本、目标平台、文件大小和 SHA-256。用户资料、数据库、导出文件、原件、环境文件、密钥和 Git 元数据不会进入包。
- `platform/launch.py` 新增 `--data-dir`，统一指定 SQLite、`originals` 和 `exports` 目录，启动时仍从启动器自身路径定位后端和前端。
- 修正 Windows 启动脚本的虚拟环境路径，并保留 `ZAXI_PYTHON`、系统 Python 和 `py -3.12` 的回退顺序。
- macOS 启动脚本在源码检出和 ZIP 解包时保留可执行权限。
- `tests/test_packaging.py` 覆盖两个目标包的清单哈希和排除规则、从随机工作目录启动、Windows `.cmd` smoke test、macOS shell 入口路径检查，以及解包应用在新数据目录恢复 ZIP 迁移包后再次启动。
- 当前 Windows 自动化证据已完成。macOS 原生 shell 和 Chrome 仍需要在目标 macOS 执行同一命令并保留现场输出。

### Open WebUI 集成试验第一轮已完成

- 新增 `/openwebui/v1/models` 和 `/openwebui/v1/chat/completions`，使用 OpenAI Chat Completions 形状，支持普通 JSON 和简单 SSE 流式响应。
- 新增 `backend/openwebui_adapter.py`，只解析模型、消息、案件、安全元数据和会话标识。适配层不直接调用裸 `/api/chat`，而是复用 `/api/research` 使用的共享研究路径。
- 请求通过 `metadata.case_id` 固定案件范围。搜索、任务、外发材料和响应引用都来自当前案件，客户端提交的引用字段会被忽略。
- 响应通过 `x_workbench` 返回任务 ID、案件 ID、引用列表、外发材料、`citation_status`、`guard_status` 和模型调用状态。每条引用保留 `document_id`、`version_id`、`passage_id`、`case_id` 和定位信息。
- 响应同时提供 Open WebUI 原生 `sources` 结构。Pipe 在页面回答末尾补充 Markdown 来源段落，显示标题、段落位置和摘录，避免当前页面版本把 `<source>` 标签直接当作普通文本。
- `external_allowed=true` 必须同时提供明确确认和预览后的 `external_material_ids`。跨案件材料、无可靠命中、材料顺序变化和未确认外发都会在创建任务或调用模型前拒绝。
- `conversation_id` 首次绑定案件后禁止切换案件。配置 `WORKBENCH_OPENWEBUI_TOKEN` 后适配端点启用 Bearer 鉴权。
- 会话绑定当前保存在后端进程内存中，后端重启后需要由 Open WebUI 重新建立会话绑定。
- `tests/test_openwebui_adapter.py` 覆盖案件隔离、引用绑定、伪造引用忽略、跨案材料拒绝、无命中外发拒绝、确认边界、会话换案、SSE 和可选令牌。
- `integrations/openwebui_law_workbench_pipe.py` 支持动态 `CASE_ID` 下拉、`metadata.case_id`、会话标识、流式代理、原生 `sources` 和页面来源段落。`tests/test_openwebui_pipe.py` 覆盖动态案件列表、案件绑定、引用和 SSE。
- `__user__` 的 `id`、`email` 和 `role` 会进入 Pipe 请求 metadata，并通过 `X-OpenWebUI-User-*` 请求头传给工作台。`WORKBENCH_OPENWEBUI_TOKEN` 通过后才信任这些身份头，metadata 与可信请求头不一致时返回 `identity_mismatch`。
- 新增 `case_members` 表和 `/openwebui/v1/cases`。普通用户只能看到成员案件，管理员可以查看全部案件。研究请求会在创建任务前检查案件成员关系，无权限时返回 `403 case_access_denied`。
- 管理员可以通过 `/api/cases/{case_id}/members` 管理 `owner`、`editor` 和 `viewer` 成员，成员关系纳入 ZIP 迁移包。`tests/test_openwebui_adapter.py` 覆盖用户列表过滤、管理员全量可见、未授权案件、可信身份伪造、成员管理和公共 API 兼容边界。

### Open WebUI 页面联调已完成

- 在 Windows 本机启动官方 Open WebUI v0.14.3 Docker 实例，容器通过 `host.docker.internal:8765` 访问工作台模型和案件列表。
- Settings → Functions 导入并启用 `法律研究工作台` Pipe。模型控件中的 `CASE_ID` 动态下拉显示公开资料、页面联调甲案和页面联调乙案。
- 甲案页面会话返回 `ui-case-a` 私有材料和来源段落。乙案新会话只返回 `ui-case-b` 私有材料，未出现甲案内容。
- 页面请求使用 Open WebUI 的 `base_user_prompt`、`chat_id` 和流式响应路径。后端 `x_workbench.case_id`、结构化 `sources` 和完成状态已通过本机 HTTP 与页面结果交叉核对。
- 当前页面实例使用 `WEBUI_AUTH=true` 和本地测试账号，已确认管理员及普通用户的 `__user__.id`、`role` 会进入 Pipe。甲用户下拉显示公开资料和甲案，乙用户下拉显示公开资料和乙案。生产目录登录、真实模型和脱敏资料仍属于发布闸门。

### Open WebUI 身份与案件权限验收已完成

- 自动化测试为用户 A 和用户 B 分配不同 `case_members`，分别验证案件下拉只显示有权案件，用户 A 选择用户 B 的案件时在研究前得到 `403 case_access_denied`。
- 管理员身份可以查看全部案件并管理成员。没有 Bearer Token 的身份字段被拒绝，可信请求头与 metadata 不一致时返回 `identity_mismatch`。
- Pipe 已把 Open WebUI `__user__` 的 `id`、`email` 和 `role` 传到后端，后端将用户 ID 写入 `x_workbench.user_id`，并以同一身份执行案件范围检索和引用绑定。
- Windows 实时后端已用真实管理员身份创建 `live-user-a` 的甲案成员关系，实时 `/openwebui/v1/cases` 只返回甲案，访问乙案返回 `403`。这验证了页面令牌注入、身份头和成员过滤的联通路径。
- 成员关系随备份恢复，旧的普通 `/api/cases` 在没有 Open WebUI 身份上下文时保持原有本机管理行为。
- Windows 本机已完成 A、B 两个密码账号的登录和退出切换。A 用户的历史会话含 `ui-case-a` 材料和来源，B 用户的历史侧栏只显示乙案会话，直接打开 A 会话 URL 会回到新对话页。当前容器使用 `BYPASS_MODEL_ACCESS_CONTROL=false`，通过 `law_workbench_case_aware.law-workbench` 模型记录和 `legal-research-workbench` 目录组的 `read` 授权保留最小可见范围。公开注册已关闭。

### Open WebUI 生产配置收口已完成

- 当前 Windows Docker 验收实例使用 `WEBUI_AUTH=true`、`ENABLE_SIGNUP=false`、`ENABLE_LOGIN_FORM=true` 和 `BYPASS_MODEL_ACCESS_CONTROL=false`。匿名注册请求返回 403。
- Open WebUI 的函数记录仍只有 `law_workbench_case_aware`。另建的模型记录使用 manifold 实际 ID `law_workbench_case_aware.law-workbench`，所有者为管理员，`access_grant` 只包含 `legal-research-workbench` 目录组的 `read` 权限。甲、乙测试用户属于该组，管理员、甲用户和乙用户均可见，未授权普通用户不可见。
- 反向代理信任验收已覆盖无令牌 401、错误令牌 401、通用 `X-Forwarded-User` 伪造 403、身份与 metadata 不一致 403、跨案件访问 403，以及正确身份头和令牌的成员列表访问。
- 代理必须先完成 Open WebUI 登录，剥离客户端传入的 `X-OpenWebUI-User-*`，再注入真实身份头和工作台 Bearer Token。工作台不读取通用 `X-Forwarded-User`。
- `docs/openwebui-target-acceptance.md` 记录目标 Windows、macOS 登录、案件权限、历史会话和换机恢复步骤。当前 Windows 使用目录组夹具完成了后端权限与换机恢复测试，真实 LDAP、SCIM 和原生 macOS 登录仍需在目标部署执行。

## 5. AC-01 到 AC-12 验收矩阵

状态说明如下。

- **已通过** 表示当前证据覆盖了该 AC 的操作条件。
- **部分验证** 表示本机或假服务已覆盖，真实环境或某个边界仍缺证。
- **待验证** 表示当前只有代码或局部测试，尚未完成约定的操作证据。

| AC | 验收范围 | 当前自动化证据 | 当前手工或真实证据 | 状态 | 下一步 |
| --- | --- | --- | --- | --- | --- |
| AC-01 | Windows 启动、前后端健康、退出后无残留进程 | `tests/test_launcher_smoke.py` 覆盖 `--check`、重复启动、端口占用和清理，`tests/test_packaging.py` 通过真实 `cmd.exe` 调用 `.cmd` | 仍需目标 Windows 双击记录和目标 macOS shell 记录 | 部分验证 | 在两种目标机器上完成双击启动记录 |
| AC-02 | 配置 OpenAI 兼容服务、连接测试、密钥不落盘 | `tests/test_model_provider.py`、`tests/test_api_workbench.py`、浏览器供应商配置测试覆盖密钥清除、恶意 `key_ref` 和磁盘扫描 | 使用本地确定性假服务，未连接真实供应商 | 部分验证 | 先保留假服务证据，再补真实供应商授权和数据保留确认 |
| AC-03 | 三份 TXT/MD 批量导入两次，显示新增和重复 | `tests/test_storage.py`、`tests/test_api_workbench.py`、`test_browser_folder_import_and_per_file_results` 覆盖幂等、版本和逐项状态 | Windows Chrome 已验证文件夹批量导入、重复导入和失败文件并行展示 | 已通过 | 后续可补大目录性能和真实用户资料演示 |
| AC-04 | 文字 PDF 和 DOCX 导入后按独特短语检索，显示页码或段落 | `tests/test_storage.py` 覆盖文字 PDF 页码定位，`tests/test_api_workbench.py` 覆盖导入结果 | 浏览器证据已验证正文定位和引用回查 | 已通过 | 保留扫描 PDF 作为 OCR 边界，不扩大 AC-04 含义 |
| AC-05 | 对未预置答案的问题进行研究，引用当前材料，未引用内容待核 | `tests/test_answer_guard.py`、`tests/test_api_workbench.py`、`tests/test_exporter.py` 覆盖反方结构和待核导出 | 使用本地确定性假服务 | 部分验证 | 在真实供应商环境复核复杂问题的事实、法源、分析、反方和待核断言 |
| AC-06 | 外发关闭时不发送外部请求，本地检索仍可用 | `tests/test_api_workbench.py` 和浏览器研究流程测试覆盖 `external_allowed=false`，新增无可靠命中外发阻断 | 当前证据为本地 HTTP 服务和假模型 | 已通过 | 在真实供应商环境复核授权范围和数据保留 |
| AC-07 | 甲乙两案隔离，乙案内容不进入甲案回答、外发清单和 Word | `test_browser_case_isolation_for_documents_search_and_research`、外发清单测试、`tests/test_openwebui_adapter.py`、`tests/test_openwebui_pipe.py` | Windows 本机两个真实密码账号分别显示有权案件，甲用户访问乙案返回 403，乙用户回答只含乙案材料和来源 | 部分验证 | 在目标部署使用真实目录账号重跑隔离场景并核对多用户权限 |
| AC-08 | 401、429、超时和响应格式错误分类，保留检索且不自动重试 | `tests/test_model_provider.py`、API 测试、浏览器失败测试 | 使用本地假服务模拟故障 | 已通过 | 将无命中和未确认边界纳入同一组安全回归 |
| AC-09 | 关闭页面后重新打开历史会话，已完成结果可读，未完成状态真实 | 历史筛选、研究流程、恢复和浏览器刷新测试，`test_same_user_can_reopen_history_but_other_user_cannot_reuse_it` 覆盖同用户重开、跨用户复用会话 ID拒绝，身份与案件权限测试覆盖成员关系 | Windows 本机已用两个真实密码账号登录。A 会话可显示甲案回答和来源，B 侧栏只显示乙会话，直接打开 A URL 不返回内容 | 部分验证 | 在目标部署重开两个真实目录账号的会话并核对任务 ID、案件 ID、来源和权限 |
| AC-10 | 导出可编辑 Word，章节稳定，至少三处引用可回查 | `tests/test_exporter.py`、`tests/test_storage.py`、`tests/test_api_workbench.py`、浏览器研究和 Word 导出测试 | 已用 Python 重新打开 DOCX，未用目标 WPS 实测 | 部分验证 | 完成 WPS 实机检查，并在另一目录或另一台机器验证记录与文件恢复 |
| AC-11 | 备份和恢复资料、会话、引用，校验失败时拒绝覆盖 | `tests/test_backup.py`、`tests/test_storage.py`、`tests/test_api_workbench.py`、浏览器备份恢复和篡改拒绝测试，`tests/test_packaging.py` 覆盖解包应用在新数据目录恢复后启动 | Windows 临时目录已完成应用包加迁移包组合验证，macOS 仍需目标机器实测 | 部分验证 | 在目标 macOS 使用同一应用包和 ZIP 包恢复并核对原件、Word 导出和记录 |
| AC-12 | 法律代码目录只读，文件摘要和修改时间可见且不被修改 | `tests/test_backend.py`、法律代码 manifest 浏览器测试 | Windows 本机已验证，符号链接分支因权限跳过 | 部分验证 | 在有符号链接权限的环境补跑，保留当前跳过原因 |

## 6. 发布闸门

当前版本只有在以下条件全部完成后才可进入正式现场验收。

1. GAP-01 到 GAP-07 已修复并有自动化测试
2. AC-01 到 AC-08 在 Windows 本机完成复验
3. AC-09 到 AC-12 的现有证据已补齐限制说明
4. 目标 macOS 原生 Chrome 测试通过
5. 真实供应商边界和密钥策略得到确认
6. 脱敏案件完成一次从导入到 Word 的闭环
7. WPS 能打开文档并完成至少三处引用抽查
8. ZIP 迁移包在另一目录或另一台机器恢复，并核对原件和导出文件哈希
9. 现场 A 到 H 验收表填写输入、操作、结果、证据和未通过项

## 7. 第一批执行顺序

1. 固定本文件对应的提交和测试结果
2. 完善逐文件导入和文件夹导入
3. 增加启动器 smoke test
4. 已完成 P0-04 外发无命中和密钥边界回归
5. 已完成 P0-05 扫描 PDF 的统一提示
6. 已完成 P0-06 反方分析结构
7. 已完成 P1-01 导出记录持久化
8. 已完成 P1-02 原始文件保存策略
9. 已完成 P1-03 跨平台备份迁移包
10. 已完成 P1-04 Windows 和 macOS 源码包、启动和换机自动化验收
11. 重新执行 AC-01 到 AC-08
12. 已完成 Open WebUI 适配层第一轮边界试验
13. 已在 Windows 本机真实 Open WebUI 页面完成案件选择、`metadata.case_id`、来源显示和流式响应联调
14. 已完成 Open WebUI 身份映射、`case_members` 和案件权限自动化验收
15. 已完成 Windows 本机双账号登录、案件权限和历史会话验收
16. 在目标部署补充真实目录身份映射、多用户权限和历史会话验收

Open WebUI 集成应以当前后端 API 为业务边界。它不能替代案件隔离、引用绑定、外发确认和任务状态保存。
