# 法律研究工作台

这是一个本机运行的前后端分离工作台。后端只监听 `127.0.0.1`，前端通过本地 JSON API 访问。法律代码目录保持只读，资料库默认保存在项目的 `data/workbench.sqlite3`，该目录已加入忽略规则。Word 导出有内置 OOXML 后备实现，PDF、DOCX 的正文提取优先使用环境中已安装的 `PyMuPDF`、`pypdf` 和 `python-docx`。

## 启动

日常使用只需要一个标准入口。双击对应系统的「启动工作台」脚本，脚本会启动前后端、保持窗口运行，并在终端显示浏览器地址。然后在 Windows 或 macOS 的 Chrome 地址栏输入该地址即可进入同一套 Vant Vue 工作台页面。

如果只想先观察界面和操作流程，可以运行静态 Demo。它只使用模拟数据，不启动真实后端，不访问模型、网页或本机数据库：

```powershell
python platform/demo.py
```

然后打开终端显示的 `http://127.0.0.1:5174/demo.html`。macOS 使用 `python3 platform/demo.py`。关闭时按 `Ctrl+C`。

正式前端也支持演示模式。启动标准工作台后，打开 `http://127.0.0.1:5173/?demo=1`，或在页面内打开「演示模式」。演示模式可以关闭开关返回正式流程。模型设置已经迁移到 Vant 页面，可直接配置、切换并测试 OpenAI 兼容服务。完整的旧版工具和高级功能仍保留在 `http://127.0.0.1:5173/classic.html?backend=...`。

网页端使用 Vue 3 和 Vant 4 组件库，Vant 依赖已打包到项目内，启动时不需要从 CDN 下载。Vant Weapp 是微信小程序版本，当前浏览器工作台使用对应的 Vant Vue 版本。

- Windows 双击 `platform/start_windows.cmd`，默认资料目录为 `%LOCALAPPDATA%\LawWorkbench\data`
- macOS 双击 `platform/start_macos.command`，默认资料目录为 `~/Library/Application Support/LawWorkbench/data`
- 两个入口都默认不自动打开浏览器，终端会显示 `http://127.0.0.1:5173/`。使用自定义后端端口时，显示的地址会带上 `backend` 参数
- 关闭工作台时回到启动窗口按 `Ctrl+C`。macOS Finder 双击 `.command` 时会打开终端窗口，保持该窗口运行即可

命令行启动仍然可用。Windows PowerShell：

```powershell
python platform/launch.py --no-browser
```

macOS：

```bash
python3 platform/launch.py --no-browser
```

检查前后端是否能启动：

```powershell
python platform/launch.py --check --no-browser
```

启动器会从自身所在目录定位项目，因此可以在任意工作目录执行。需要把资料库、原件和导出文件放到指定位置时，可增加 `--data-dir <目录>`。如果使用脚本，也可以预先设置 `WORKBENCH_DATA_DIR`。显式 `--data-dir` 的优先级高于环境变量。启动器会分别运行后端和静态前端，使用标准入口时由用户手动输入终端显示的地址。

macOS 目标机的启动、原生 Chrome、WPS/Word、模型和跨系统迁移验收步骤见 [macOS 目标机验收](docs/macos-acceptance.md)。

完整的日常操作步骤见 [MVP 使用说明](docs/使用说明.md)。

## 跨平台源码包

项目提供 Windows 和 macOS 共用的 ZIP 源码包。构建时会写入 `package-manifest.json`，其中包含每个文件的大小和 SHA-256。包内不包含 `data`、`work`、SQLite 文件、`.env`、密钥文件或 Git 元数据。

```powershell
python platform/package.py --platform all --output-dir dist
```

将对应 ZIP 解压到目标目录后，Windows 双击 `platform/start_windows.cmd`，macOS 双击 `platform/start_macos.command`，或者使用同一条命令行检查：

```bash
python3 platform/launch.py --check --no-browser --data-dir "$HOME/LawWorkbenchData"
```

源码包要求 Python 3.12 或更新版本。PDF、DOCX 和浏览器联调依赖仍按本机需要安装，源码包不会携带虚拟环境或用户资料。

## 当前已实现

- SQLite 资料库，公开资料与 `case_id` 私人资料隔离
- PDF、DOCX、TXT、MD 导入，支持一批文件
- Vant 页面提供本地文件和文件夹导入入口，大文件自动分批上传，避免浏览器单次 JSON 请求过大
- Vant 页面支持微信小程序源码 ZIP 或项目文件夹导入，自动识别 `project.config.json`、`app.json` 和页面清单
- 小程序导入只保存 WXML、WXSS、JS、TS、JSON、CSS 等文本，跳过图片、依赖目录和 `.wxapkg` 编译包并说明原因
- 导入资料和带原始字节的案例会在 SQLite 同级 `originals` 目录保存原件，数据库保存相对路径、大小和 SHA-256
- 历史格式的标题、类别、来源、原链接、发布日期、施行日期元数据
- 重复内容幂等处理，更新内容创建新版本，不静默覆盖旧版本
- 自然语言本地检索，结果含标题、来源、类别、版本、段落或 PDF 页码定位、原链接和原文
- 研究任务持久化，记录步骤、状态、引用和失败原因
- S00–S09 研究流程按问题复杂度调度，简单查询跳过不适用步骤，复杂任务记录 completed、skipped、blocked 和阻塞原因
- 写法卡 CRUD、适用文书、争点、步骤和禁用情形，首张卡固定加入两条证据与反方审查步骤
- 备份恢复支持公开资料、历史版本、段落、写法卡、官方法源、限定学者著作和任务记录，私人资料需要显式选择案件范围
- 官方历史法源适配层按争议日期选择已核验施行版本，明确区分 blocked、missing_law、missing_version、not_configured 和 unavailable
- 案例半自动导入识别案号、法院、裁判日期、来源和正文状态，摘要或链接记录会保留为待补全文并排除在正文检索之外
- 限定学者模式只检索用户导入且明确勾选的著作，分开标记原话、转述和本案推演，并保留版本和页码定位
- 外发开关默认关闭。开启时必须由使用者确认材料范围，模型失败会将任务标为 blocked
- 设置页支持清除当前供应商的内存密钥和非敏感引用，清除后需要重新输入
- 可编辑 Word 草稿导出，引用和待核实状态随结果写入
- 重开网页后可查看历史任务
- 历史任务可按关键词、创建日期范围和当前案件筛选
- 不依赖外部模型也能导入、检索和导出
- 本机命令行检索，复用网页同一 SQLite 资料库

## API

- `GET /api/health`
- `GET /api/info`
- `GET /api/law-code/manifest` returns the optional read-only legal-code file manifest
- `GET /api/cases`，`POST /api/cases`
- `GET /api/documents?case_id=...`，`DELETE /api/documents/<id>/versions/<version_id>` 查询资料并软删除版本
- `GET /api/law-sources/status`，`GET /api/law-sources`，`POST /api/law-sources/query`，`POST /api/law-sources/register`
- `GET /api/case-records?case_id=...`，`POST /api/case-records/import`
- `GET /api/scholars`，`GET /api/scholars/books?scholar=...`，`POST /api/scholars/import`，`POST /api/scholars/search`
- `GET /api/search?q=...`，`POST /api/search`
- `POST /api/import`，JSON 结构为 `{"files":[{"filename":"a.txt","content_base64":"..."}],"case_id":null,"visibility":"public"}`
- `POST /api/wechat-miniprogram/import`，JSON 结构为 `{"files":[{"filename":"project.zip","content_base64":"..."}],"case_id":null,"visibility":"public"}`。也可以把项目文件夹中的多个相对路径文件放在 `files` 数组中
- `POST /api/research`，JSON 结构为 `{"question":"...","case_id":null,"external_allowed":false,"external_confirmed":false,"law_name":null,"law_date":null,"law_article":null}`。提供法源字段时，S04 会按指定日期查询官方历史版本
- `GET /api/tasks?q=...&created_from=YYYY-MM-DD&created_to=YYYY-MM-DD&case_id=...` 查询历史任务，`GET /api/tasks/<id>`，`DELETE /api/tasks/<id>` 删除会话并保留软删除快照
- `GET /api/cards`，`POST /api/cards`，`GET/POST/DELETE /api/cards/<id>` 用于保存和管理用户确认后的通用写法卡
- `GET /api/backup?include_private=1&case_id=...` 下载 JSON 备份
- JSON 备份只包含原件路径、大小和 SHA-256，不包含原始二进制。迁移时需要一并复制 `originals` 目录
- `GET /api/backup?format=zip&include_private=1&case_id=...` 下载跨 Windows 和 macOS 的 ZIP 迁移包，包含原始文件、导出文件和 `export_records`
- `GET /api/documents/{document_id}/versions/{version_id}/original?case_id=...` 下载资料版本原件
- `GET /api/case-records/{case_record_id}/original?case_id=...` 下载案例原件
- `POST /api/restore` 合并恢复备份并在写入前校验整包 SHA-256 和正文哈希
- `POST /api/restore` 也接受 `backup_package_base64`，用于恢复 ZIP 迁移包
- `GET /api/tasks/<id>/export`
- `GET /api/providers`，`POST /api/provider`，`POST /api/provider/test`，`POST /api/providers/switch`
- `POST /api/provider/clear-key` 清除当前或指定供应商的内存密钥和密钥引用
- `POST /api/chat` 保留基础 OpenAI 兼容聊天接口
- `POST /api/echo` 用于链路检查

## 本地命令行检索

命令不调用外部模型，返回固定字段：

```powershell
python backend/cli.py --query "行政处理的事实依据" --db data/workbench.sqlite3
python backend/cli.py --query "公司法" --case-id case_xxx
```

成功返回 `title`、`source`、`paragraph_text`、`location`、`original_url`。没有可靠命中时 `status` 为 `no_hit`，不会伪造段落。

## 模型设置和保密

Vant 页面中的「模型设置」使用 OpenAI 兼容的 `/chat/completions`，可以填写服务名称、API 地址、模型名和 API Key，保存后直接发起连接测试，也可以切换已保存供应商或清除当前密钥。API 密钥只保存在当前后端进程的内存中，不写入源码、SQLite、日志或 Word。没有配置模型时，本机资料导入、检索、历史和导出仍然可用。外发关闭时，研究接口不会调用模型服务。演示模式会禁用真实配置和测试，关闭演示模式后才会连接本机后端。

## 法律技能库

Vant 页面内置 Legal-Skills-Chinese 中最适合日常研究的 8 项高价值技能，覆盖事实整理、争点识别、证据审查、证据论证链、法源效力核查、法律解释、风险排序和多文档综合。可在「法律技能」页签多选，并点击「方法」查看适用方式和验收要点。选中的技能会随 `skill_ids` 进入研究请求，生成研究计划时会形成对应的 K01、K02 等方法步骤。

后端仍保留上游目录的 38 项只读技能和 `GET /api/legal-skills`、`GET /api/legal-skills/{skill_id}` 接口。技能正文只在确认外发后作为模型系统提示上下文使用，不会作为事实材料、法律法源或引用写入研究结果。外发关闭时，技能选择只用于记录本次任务，确定性本机流程保持原样。

技能原文和上游说明保存在 `integrations/legal-skills-chinese/`，适配 API 为 `GET /api/legal-skills` 和 `GET /api/legal-skills/{skill_id}`。技能库遵循上游的中国大陆法域、`[待检索]`/`[待查]` 标记和专业人员复核要求。上游贡献指南声明整体列表和文档采用 CC BY-NC-ND 4.0，使用或再分发前请核对最新许可，不要把 MCP token 或 API key 提交到仓库。

## 组合 billvsme/law_ai 的法律手册

`billvsme/law_ai` 的 `Law-Book` 可以作为用户本地资料导入当前 SQLite 检索体系。工作台不引入它的 Gradio、Chroma、LangChain 旧依赖或第二个启动入口，也不会把上游法律手册复制进本仓库。取得上游仓库后执行一次性导入：

```powershell
python platform/import_law_ai.py --source-dir ..\law_ai --dry-run
python platform/import_law_ai.py --source-dir ..\law_ai
```

导入器保留法律手册的类别、文件名日期和来源标记，重复文件会跳过，版本变化会形成新版本。网页检索也已接入研究任务，但只有开启外部模型、勾选 DuckDuckGo 网页检索并完成确认后才会访问搜索服务。完整说明见 [law_ai 组合方式](docs/law-ai-integration.md)。

## 测试

在项目目录运行：

```powershell
python -m unittest discover -s tests -v
```

当前测试覆盖后端健康和聊天契约、资料导入与案件隔离、重复和版本、原始文件保存与下载、并发导入、无命中、写法卡、S00–S09 流程、备份恢复、官方历史法源、案例元数据导入、限定学者检索与 PDF 页码、外发失败状态和 Word 导出。`tests/test_e2e_features.py` 使用真实 HTTP 服务串联三项功能和恢复后的再次查询。本阶段额外覆盖备份整包校验失败拒绝恢复、会话和资料版本软删除、引用快照保留、Windows/macOS 源码包清单、随机工作目录启动和解包后换机恢复。

浏览器联调需要本机安装 Playwright Python 包和 Chrome 或 Edge。安装测试依赖后运行：

```powershell
python -m pip install -r tests/requirements-e2e.txt
python -m unittest tests.test_browser_e2e -v
python -m unittest tests.test_macos_chrome_e2e -v
```

浏览器测试会通过页面表单和文件选择器验证多供应商配置、切换和配置元数据持久化、供应商错误分类、重启后密钥重新输入、供应商配置备份模板、OpenAI 兼容连接测试、外部模型成功调用和外发确认、模型超时失败、外发审计日志、官方历史版本查询、三份案例导入与重复提示、限定学者选书检索、学者 PDF 页码定位、S00–S09 完整研究流程、Word 报告章节、外发材料清单、外部模型失败状态、备份恢复、引用回查、历史任务回查和案件隔离。新增模型路径使用本地确定性的 OpenAI 兼容假服务，验证真实 `ModelProvider` 请求，不依赖第三方密钥。供应商名称、协议、地址、模型名和不含秘密的密钥引用会保存到 SQLite，API 密钥只保留在当前后端进程内，重启后需要重新输入密钥。`tests.test_macos_chrome_e2e` 只在 macOS 且检测到本机 Chrome 时启动真实分离前后端并做原生 smoke test。没有 Playwright 或 Chrome 的环境会跳过这组可选测试。

`tests/test_platform_compat.py` 检查 Chrome 可用的跨平台路径、后端地址编码和 macOS 下不使用 Windows 专属进程标志。浏览器联调证据记录在 `docs/browser_e2e_evidence.md`。当前开发环境是 Windows，macOS Chrome 需要在 macOS 上执行同一浏览器命令完成原生验证。

## 当前边界

这是按需求文档完成的下一阶段开发。官方历史法源当前通过已授权官方接口或已核验记录接入，未授权时不会自动联网，也不会绕过登录或验证码。案例导入是用户提供文件后的半自动识别流程，尚未连接需要授权的人民法院案例库。限定学者模式只使用用户导入并明确勾选的著作，尚未实现模型自动生成的完整学术论证。当前 S00–S09 在本机资料范围内执行确定性步骤，缺少法源或案例时会标为 blocked，不用现行法或近似材料替代。外部模型调用会发送选中的本地命中片段，用户需要在开启外发前完成确认。当前研究结果是带原文引用的草稿，必须由用户或律师复核，不自动作出法律决定或对外发送。


## AI-01 to AI-05

The current stage includes an editable research plan and material scope. `POST /api/research/preview` returns `steps`, `step_ids`, and a material manifest. The browser can deselect workflow steps or passages, and the final research request persists the selected scope.

Research results persist `answer_meta` with local material facts, legal sources, external materials, claims, citation status, pending review items, and model call status. The external answer guard checks amounts, dates, case numbers, law versions, and named entities against the question and supplied sources. Unsupported concrete facts block the task and preserve the local citations. Missing citations remain explicitly pending for review.

Coverage includes API tests, direct guard unit tests, and Chrome browser E2E tests for editable plans, material scope, citation metadata, and unsupported external facts.

## AI-06 failure handling

Provider HTTP failures, timeouts, malformed JSON, and invalid chat-completion shapes are classified as blocked model calls. Completed local search steps and citations remain stored in the task. The provider adapter does not retry these calls automatically.


## AC-12 law-code manifest

The optional legal-code directory is configured with the `LAW_CODE_DIR` environment variable. `GET /api/law-code/manifest` returns a read-only manifest containing each regular file's relative POSIX path, byte size, UTC modification time, SHA-256 digest, and an aggregate digest. The same manifest is exposed in `GET /api/info`.

The adapter never writes, copies, moves, or caches files in that directory. Symbolic links are skipped, and file contents are never returned. If `LAW_CODE_DIR` is unset, the manifest reports `not_configured` and performs no scan.
The browser workbench now shows the manifest status, relative file paths, file sizes, UTC modification times, per-file SHA-256 values, and the aggregate digest. A refresh re-reads the directory through the same read-only API. Missing directories, partial reads, and refresh failures are shown as explicit states with the API error detail. After a temporary refresh failure, a later refresh can recover to the ready state. Multiple skipped files report their aggregate count, and a transient partial read can be retried without restarting the workbench. Boundary coverage includes the unconfigured state, invalid file paths, and symlink exclusion.
