# Open WebUI 页面联调

`openwebui_law_workbench_pipe.py` 是可直接粘贴到 Open WebUI Functions 的 Pipe Function。它把案件选择、会话元数据、工作台研究接口和来源段落接到 `法律研究工作台` 模型。

Pipe 需要 Open WebUI Functions 可安装 `httpx` 和 `pydantic`。脚本顶部的 `requirements` 声明会供支持自动安装依赖的 Open WebUI 版本读取。若目标版本不自动安装，请在其 Python 环境执行 `python -m pip install -r integrations/requirements.txt`，或直接安装这两个包。

## 最短接入路径

以下步骤适合先在一台 Windows 或 macOS 机器上完成单实例联调。工作台和 Open WebUI 可以在同一台主机运行，也可以让 Open WebUI 运行在 Docker 中。

1. 先启动工作台后端，并在同一个启动环境注入共享令牌。

   ```powershell
   $env:WORKBENCH_OPENWEBUI_TOKEN = "在密钥管理器中生成的随机值"
   python platform/launch.py --data-dir data/openwebui --no-browser
   ```

2. 在 Open WebUI 的 `Settings → Functions` 新建 Pipe，把本文件的完整内容粘贴进去并保存。

3. 在 Pipe 的 Valves 中填写 `WORKBENCH_TOKEN`，值必须与工作台的 `WORKBENCH_OPENWEBUI_TOKEN` 完全一致。`WORKBENCH_BASE_URL` 按运行方式填写。

   | Open WebUI 运行位置 | `WORKBENCH_BASE_URL` | `WORKBENCH_BRIDGE_ROOT` |
   | --- | --- | --- |
   | 与工作台同机直接运行 | `http://127.0.0.1:8765/openwebui` | `http://127.0.0.1:8765` |
   | Docker 容器 | `http://host.docker.internal:8765/openwebui` | `http://host.docker.internal:8765` |

4. Open WebUI 进程还需要能读取 `WORKBENCH_OPENWEBUI_TOKEN` 和 `WORKBENCH_BRIDGE_ROOT`。这是案件下拉调用 `list_cases` 时使用的环境。只填写 Pipe Valves 不足以让动态案件下拉完成鉴权。

   Docker 启动参数示例：

   ```powershell
   docker run --name law-workbench-openwebui `
     -p 3000:8080 `
     -e WEBUI_NAME="法律研究工作台" `
     -e WORKBENCH_OPENWEBUI_TOKEN="$env:WORKBENCH_OPENWEBUI_TOKEN" `
     -e WORKBENCH_BRIDGE_ROOT="http://host.docker.internal:8765" `
     -v open-webui:/app/backend/data `
     ghcr.io/open-webui/open-webui:main
   ```

   如果已经有按旧示例创建的 `open-webui` 容器，无需重建容器。启动时使用 `--container-name open-webui` 即可复用它。

5. 选择 `法律研究工作台`，先在 `CASE_ID` 控件固定案件，再开始新会话。回答末尾会显示来源段落，案件 ID、引用和流式响应会由工作台后端校验。

Pipe 更新后必须在 Open WebUI 的 Functions 页面重新保存。Open WebUI 会把函数源码持久化到自己的数据库，直接修改工作区文件不会自动更新已保存的函数。

## 日常一键启动

首次完成上面的容器和 Pipe 配置后，日常不需要再手动输入端口或令牌。

- Windows 双击 `platform/start_openwebui_windows.cmd`
- macOS Finder 双击 `platform/LawWorkbench.app`

Windows 启动器和 macOS Finder 应用会检查 Docker 引擎，启动或复用 `law-workbench-openwebui` 容器，从容器环境读取工作台令牌，启动本地工作台，然后打开无 Open WebUI 字样的法律研究工作台自有前端壳。它们也会自动识别旧名称 `workbench-openwebui` 和 `open-webui`。需要检查原生容器页面时，可以在命令行增加 `--openwebui`。Windows 双击入口会在后台运行，失败时弹窗并把诊断写入 `%LOCALAPPDATA%\LawWorkbench\logs\openwebui-launcher.log`。启动器不会删除容器、数据卷或资料。容器使用其他名称时，可以在命令行增加 `--container-name <名称>`。

Windows 的 Docker Desktop 权限只需配置一次。若弹窗提示无法访问 Docker Engine，请使用启动 Docker Desktop 的同一桌面账户双击 `platform/start_openwebui_windows.cmd`。若当前 Docker Desktop 版本启用 `docker-users` 组，再确认该账户已加入并重新登录 Windows。`--check` 仍保留给验收脚本使用，会在命令窗口中输出健康检查 JSON。

在目标 macOS 上可以先运行 `platform/start_openwebui.command --check --no-browser` 做现场预检。预检会等待 Open WebUI HTTP 健康接口和工作台健康接口都可访问，然后输出容器名称、Open WebUI 地址和工作台地址。它会退出工作台进程，但不会停止或删除 Open WebUI 容器。Finder 双击 `platform/LawWorkbench.app` 时，启动过程在后台运行，日志位于 `~/Library/Logs/LawWorkbench/openwebui-launcher.log`。

真实页面验收使用 `tests/test_macos_openwebui_e2e.py`。先在目标容器中保存 Pipe，并准备一个只含脱敏材料的工作台数据目录，再注入测试账号和运行时 Token：

```bash
export WORKBENCH_MACOS_OPENWEBUI_E2E=1
export OPENWEBUI_EMAIL='test@example.test'
export OPENWEBUI_PASSWORD='从密钥管理器临时注入'
export WORKBENCH_OPENWEBUI_TOKEN='从密钥管理器临时注入'
export WORKBENCH_DATA_DIR="$HOME/Library/Application Support/LawWorkbench/data"
export WORKBENCH_MACOS_EVIDENCE_DIR="$PWD/records/macos-openwebui"
python -m unittest tests.test_macos_openwebui_e2e -v
```

测试失败时先查看 `~/Library/Logs/LawWorkbench/start-openwebui.log` 和 Docker 容器日志。不要把账号密码、Token 或浏览器 Cookie 复制到验收记录。

## 本机启动

```powershell
python platform/launch.py --data-dir data/openwebui --no-browser
```

工作台本身也可以直接双击 `platform/start_windows.cmd` 或 `platform/start_macos.command` 一键启动。Open WebUI 容器仍按上面的 Docker 命令单独启动，脚本不会自动创建、停止或删除任何容器，也不会覆盖显式传入的 `--data-dir`。

在 Open WebUI 中打开 Settings、Functions，创建一个 Pipe Function，粘贴本目录下的 `openwebui_law_workbench_pipe.py` 并启用。模型选择器中会出现 `法律研究工作台`。

## 地址和案件选择

- Open WebUI 与工作台运行在同一台机器时，`WORKBENCH_BASE_URL` 使用 `http://127.0.0.1:8765/openwebui`。
- Open WebUI 使用 Docker 时，`WORKBENCH_BASE_URL` 使用 `http://host.docker.internal:8765/openwebui`。
- `WORKBENCH_BRIDGE_ROOT` 用于动态读取案件下拉列表。Docker 联调时默认值已经指向 `host.docker.internal:8765`。
- 选择 `法律研究工作台` 后，在模型控件中选择 `CASE_ID`。每个新会话都应先固定案件，再提交问题。

## 多用户身份和案件权限

- Open WebUI 会把 `__user__` 中的 `id`、`email` 和 `role` 传给 Pipe。Pipe 将这些字段放入请求 `metadata`，并发送为 `X-OpenWebUI-User-ID`、`X-OpenWebUI-User-Email` 和 `X-OpenWebUI-User-Role` 请求头。
- 生产或联调环境必须在 Pipe 的 `WORKBENCH_TOKEN` 和 Open WebUI 进程的 `WORKBENCH_OPENWEBUI_TOKEN` 中使用同一个 Bearer Token。后端只在令牌通过时信任用户身份头，身份字段和可信请求头不一致会返回 `identity_mismatch`。
- 反向代理必须先完成 Open WebUI 登录，再剥离客户端传入的 `X-OpenWebUI-User-*`，由受信代理重新注入这三个头，并同时附带工作台 Bearer Token。工作台不读取通用的 `X-Forwarded-User`，缺少或错误令牌返回 401，令牌正确但身份缺失返回 403。
- 生产 Open WebUI 必须使用 `WEBUI_AUTH=true`、`ENABLE_SIGNUP=false`、`ENABLE_LOGIN_FORM=true` 和 `BYPASS_MODEL_ACCESS_CONTROL=false`。`WEBUI_SECRET_KEY` 应由部署密钥管理持久化，不能依赖 `start.sh` 临时生成，否则容器重建会使登录会话失效。`CORS_ALLOW_ORIGIN` 应设置为实际页面地址，不要保留通配符。
- Pipe 的函数记录和 Pipe 模型是两层数据。`is_global` 只控制函数动作或过滤器的启用范围，不提供模型访问控制。关闭 `BYPASS_MODEL_ACCESS_CONTROL` 后，管理员应在 `/api/v1/models/create` 建立 `law_workbench_case_aware.law-workbench` 模型记录，再只授予目录用户组 `read` 权限。不要使用 `user:*`，也不要把函数源码更新当成模型授权更新。

管理员创建最小模型记录时，使用实际 manifold ID。目录同步完成后，把 `principal_type` 设为 `group`，`principal_id` 使用 Open WebUI 中同步出来的组 ID。创建后刷新模型列表或重启 Open WebUI，使访问控制缓存重新加载。

```json
{
  "id": "law_workbench_case_aware.law-workbench",
  "name": "法律研究工作台",
  "base_model_id": null,
  "meta": {},
  "params": {},
  "is_active": true,
  "access_grants": [
    {"principal_type": "group", "principal_id": "DIRECTORY_GROUP_ID", "permission": "read"}
  ]
}
```

真实部署先接入 LDAP 或 SCIM 目录组，再运行 `openwebui_group_provision.py --check-only`。脚本只按组名查找已同步组，确认至少有一个同步成员后，把工作台模型的授权替换为该组的 `read` grant，不接收本地用户 UUID 列表。检查通过后去掉 `--check-only` 应用授权。示例夹具位于 `tests/fixtures/openwebui_directory_group.json`。LDAP 组管理要求启用组属性同步，SCIM 组同步要求使用 Open WebUI 的 `/api/v1/scim/v2/Groups` 端点。
- Open WebUI v0.14.3 的 LDAP 配置使用 `ENABLE_LDAP`、`LDAP_SERVER_*`、`LDAP_SEARCH_BASE`、`LDAP_APP_DN`、`LDAP_USE_TLS`、`LDAP_CA_CERT_FILE`、`LDAP_VALIDATE_CERT` 和 `LDAP_ATTRIBUTE_FOR_GROUPS` 等环境变量。SCIM 使用 `ENABLE_SCIM=true`、`SCIM_TOKEN` 和 `SCIM_AUTH_PROVIDER`。完整占位模板位于 `integrations/openwebui.directory.env.example`。真实密码、CA 文件和 SCIM Token 必须从密钥管理系统注入。
- 运行时配置可以先用 `python integrations/validate_directory_config.py --env-file <env-file>` 校验。该校验器要求 LDAP 与 SCIM 只能启用一种，LDAP 必须使用 TLS 和证书校验，SCIM Token 不能保留占位符。
- 目录配置模板默认关闭 LDAP 和 SCIM。目标部署注入参数后，先运行 `python integrations/validate_directory_config.py --env-file <directory.env>`，它会拒绝同时启用两种协议、关闭 TLS 校验、占位密钥、空组名和不安全的 `LDAP_CIPHERS=ALL`。模板本身可用 `--allow-none` 做静态预检。
- 现场验收使用 `python integrations/accept_openwebui_directory.py --platform windows|macos --env-file <runtime-env> --require-provider --record <record.json>`。需要验证 SCIM 组时加上 `--check-scim`，需要验证案件可见性时同时传入 `--user-id`、`--user-email`、`--case-id` 和 `--forbidden-case-id`。输出和记录文件只保存状态、数量和案件可见性，不保存 Token。
- Open WebUI 启用持久化配置时，已有 `config` 表值会覆盖后续环境变量默认值。目标部署重启现有数据卷后，必须通过管理员配置接口或 Settings 页面核对 `ldap.enable`、LDAP 主机、TLS 校验和组属性，不能只修改容器环境变量。
- LDAP 和 SCIM 连接验收需要记录 TLS 校验、组同步结果、禁用用户行为和组成员变更。当前项目环境没有企业目录端点或凭据，因此只完成配置模板、组级授权脚本和本地目录组夹具，不能将本机夹具当作真实目录登录证据。
- 案件下拉使用 `GET /openwebui/v1/cases`。普通用户只看到 `case_members` 中包含自己用户 ID 的案件，管理员可以看到全部案件。没有可信身份时，私有案件请求返回 `case_identity_required`。
- 案件成员由管理员通过 `POST /api/cases/{case_id}/members` 管理，成员角色包括 `owner`、`editor` 和 `viewer`。普通用户直接选择无权案件时，研究接口返回 `403 case_access_denied`，不会创建任务或调用模型。
- 新建案件时可以由管理员提交 `owner_user_id`。成员关系会随 ZIP 迁移包备份和恢复。

## 页面行为

- Pipe 从 `__metadata__.base_user_prompt` 读取用户问题，并把 `chat_id` 或 `session_id` 转成 `metadata.conversation_id`。
- `CASE_ID` 会进入工作台请求的 `metadata.case_id`，后端按案件范围检索并拒绝跨案引用。
- 外发默认关闭。只有同时打开外发、确认接收方和用途，并填写预览得到的材料标识时，后端才允许外发。
- SSE 流式回答保留 OpenAI delta，结束前提供工作台的结构化 `sources`。页面末尾同时显示简洁的 Markdown 来源段落，便于回查标题、段落和原文摘录。

## 当前验证

本轮使用 `ghcr.io/open-webui/open-webui:main` 的 Open WebUI v0.14.3 容器在 Windows 本机验证。`ui-case-a` 和 `ui-case-b` 两个案件分别返回各自的私有材料，未观察到跨案件内容混入。目标部署仍需按同样步骤记录用户身份映射、权限策略和真实数据脱敏结果。

自动化验收覆盖成员列表过滤、管理员全量可见、未授权案件 403、身份伪造拒绝、成员管理权限和 Pipe 身份字段映射。Windows 本机已完成真实密码账号登录和用户 ID 记录，生产反向代理信任边界仍需现场复验。

### 生产配置收口验收

- 当前 Windows Docker 验收实例使用 `ENABLE_SIGNUP=false` 和 `BYPASS_MODEL_ACCESS_CONTROL=false`。匿名 `POST /api/v1/auths/signup` 返回 403。
- `model` 表中只为 `law_workbench_case_aware.law-workbench` 建立一条工作台模型记录，所有者是管理员，`access_grant` 仅授予 `legal-research-workbench` 目录组 `read`。甲、乙测试用户属于该组，管理员、甲用户和乙用户的模型过滤与聊天访问检查均通过，未授权普通用户不可见且访问检查拒绝。
- 反向代理信任边界已验证。无 Bearer Token 返回 401，错误 Token 返回 401，只有通用 `X-Forwarded-User` 返回 403，可信身份头与 metadata 不一致返回 403，跨案件访问返回 403。代理必须先认证并剥离客户端伪造的 `X-OpenWebUI-User-*`，再注入真实身份头和工作台 Token。

## 双账号登录验收

- 本机测试账号创建阶段曾临时打开 `ENABLE_SIGNUP=true`，账号建立后已关闭。生产环境必须保持 `ENABLE_SIGNUP=false`，不把密码写入项目或日志。
- 早期页面验收曾临时使用 `BYPASS_MODEL_ACCESS_CONTROL=true`。当前验收已改为 `false`，并通过模型记录和两个用户级 `read` 授权保留最小可见范围。
- Open WebUI 会把函数源码持久化到自己的数据库。更新仓库里的 Pipe 后必须在 Settings → Functions 重新保存或重新导入，否则页面可能继续运行旧版本，导致身份请求头缺失。
- 给甲用户授予 `ui-case-a`，给乙用户授予 `ui-case-b`。甲用户的 `CASE_ID` 下拉只能出现公开资料和甲案，乙用户只能出现公开资料和乙案。
- 甲用户访问乙案时页面显示 `403 case_access_denied`。乙用户回答只含乙案材料和来源。
- 甲用户创建的历史会话可以再次打开。乙用户的侧栏不出现甲会话，直接打开甲会话 URL 会回到新对话页。后端自动化还覆盖同一 `conversation_id` 的同用户重开和跨用户复用拒绝。
