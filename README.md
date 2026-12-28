# 法律研究工作台

这是一个本机运行的前后端分离工作台。后端只监听 `127.0.0.1`，前端通过本地 JSON API 访问。法律代码目录保持只读，资料库默认保存在项目的 `data/workbench.sqlite3`，该目录已加入忽略规则。Word 导出有内置 OOXML 后备实现，PDF、DOCX 的正文提取优先使用环境中已安装的 `PyMuPDF`、`pypdf` 和 `python-docx`。

## 启动

最简单的方式是双击对应脚本。脚本会从自身所在目录启动前后端并打开浏览器，运行资料默认保存到用户资料目录，不会写入源码包：

- Windows 双击 `platform/start_windows.cmd`，默认目录为 `%LOCALAPPDATA%\LawWorkbench\data`
- Windows Open WebUI 双击 `platform/start_openwebui_windows.cmd`，它会后台启动工作台并打开 Open WebUI，不需要先打开终端
- macOS 双击 `platform/start_macos.command`，默认目录为 `~/Library/Application Support/LawWorkbench/data`
- macOS 需要无终端启动 Open WebUI 时，双击 `platform/LawWorkbench.app`。它会在后台启动已配置的 Open WebUI 容器和工作台，并把启动日志写入 `~/Library/Logs/LawWorkbench/openwebui-launcher.log`

命令行启动仍然可用。Windows PowerShell：

```powershell
python platform/launch.py
```

macOS：

```bash
python3 platform/launch.py
```

检查前后端是否能启动：

```powershell
python platform/launch.py --check --no-browser
```

启动器会从自身所在目录定位项目，因此可以在任意工作目录执行。需要把资料库、原件和导出文件放到指定位置时，可增加 `--data-dir <目录>`。如果使用脚本，也可以预先设置 `WORKBENCH_DATA_DIR`。显式 `--data-dir` 的优先级高于环境变量。启动器会分别运行后端和静态前端，并在浏览器打开工作台。

日常使用 Open WebUI 时，首次完成一次容器和 Pipe 配置后，Windows 直接双击 `platform/start_openwebui_windows.cmd`，macOS 直接双击 `platform/LawWorkbench.app`。Windows 入口使用后台进程启动，不会留下终端窗口。它会复用名为 `law-workbench-openwebui` 的容器，启动工作台并打开 Open WebUI 页面。普通工作台仍可直接双击 `platform/start_windows.cmd`。macOS 的 `.command` 入口保留给命令行验收和故障排查。

Windows 双击启动失败时会显示弹窗，诊断日志位于 `%LOCALAPPDATA%\LawWorkbench\logs\openwebui-launcher.log`。如果提示账户无法访问 Docker Engine，需要启动 Docker Desktop，并把当前 Windows 账户加入 `docker-users` 组后重新登录一次。此项是 Docker Desktop 的系统权限要求，完成后日常仍然只需双击启动器。

macOS Finder 用户也可以双击 `platform/LawWorkbench.app`，不需要打开终端。命令行验收使用 `platform/start_openwebui.command --check --no-browser`，它会检查 Docker、Open WebUI 和工作台健康状态后退出，并保持 Open WebUI 容器不变。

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
- `POST /api/provider`，`POST /api/provider/test`
- `POST /api/provider/clear-key` 清除当前或指定供应商的内存密钥和密钥引用
- `POST /api/chat` 保留基础 OpenAI 兼容聊天接口
- `GET /openwebui/v1/models` 提供 Open WebUI 可选择的 `law-workbench` 模型
- `POST /openwebui/v1/chat/completions` 提供 OpenAI Chat Completions 适配层，问题从最后一条 user 消息读取
- `POST /api/echo` 用于链路检查

## Open WebUI 集成试验

Open WebUI 的 OpenAI 连接可以把 API 地址设置为 `http://127.0.0.1:8765/openwebui`，模型选择 `law-workbench`。适配层支持普通 JSON 和简单 SSE 流式响应，案件和安全字段放在请求 `metadata` 中：

```json
{
  "model": "law-workbench",
  "messages": [{"role": "user", "content": "本案的解除条件是什么？"}],
  "metadata": {
    "case_id": "case_example",
    "conversation_id": "conversation_example",
    "external_allowed": false,
    "external_confirmed": false
  }
}
```

适配层只调用现有研究流程，不调用裸的 `/api/chat`。响应中的 `x_workbench` 保存任务 ID、案件 ID、真实引用、外发材料和引用防护状态。客户端提交的 `citations` 不会被信任。一个 `conversation_id` 首次绑定案件后不能切换到另一案件。配置 `WORKBENCH_OPENWEBUI_TOKEN` 后，适配端点要求 `Authorization: Bearer <token>`，未配置时保持本机开发模式。

外发必须同时提交 `external_allowed=true`、`external_confirmed=true` 和来自预览结果的 `external_material_ids`。适配层会再次按当前案件检索并校验材料顺序，未确认、跨案件材料、无可靠命中或材料发生变化都会拒绝请求。

真实 Open WebUI 页面联调使用 [integrations/openwebui_law_workbench_pipe.py](integrations/openwebui_law_workbench_pipe.py)，导入和 Docker 地址说明见 [integrations/README.md](integrations/README.md)。Open WebUI 容器的主显示名称配置为“法律研究工作台”。当前上游版本会在名称后保留 `(Open WebUI)` 归属标识，项目不修改或遮挡该受许可保护的标识。

## 本地命令行检索

命令不调用外部模型，返回固定字段：

```powershell
python backend/cli.py --query "行政处理的事实依据" --db data/workbench.sqlite3
python backend/cli.py --query "公司法" --case-id case_xxx
```

成功返回 `title`、`source`、`paragraph_text`、`location`、`original_url`。没有可靠命中时 `status` 为 `no_hit`，不会伪造段落。

## 模型设置和保密

模型设置页面使用 OpenAI 兼容的 `/chat/completions`。API 密钥只保存在当前后端进程的内存中，不写入源码、SQLite、日志或 Word。没有配置模型时，本机资料导入、检索、历史和导出仍然可用。外发关闭时，研究接口不会调用模型服务。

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
