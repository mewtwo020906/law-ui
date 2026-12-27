# Open WebUI 页面联调

`openwebui_law_workbench_pipe.py` 是可直接粘贴到 Open WebUI Functions 的 Pipe Function。它把案件选择、会话元数据、工作台研究接口和来源段落接到 `法律研究工作台` 模型。

## 本机启动

```powershell
python platform/launch.py --data-dir data/openwebui --no-browser
```

在 Open WebUI 中打开 Settings、Functions，创建一个 Pipe Function，粘贴本目录下的 `openwebui_law_workbench_pipe.py` 并启用。模型选择器中会出现 `法律研究工作台`。

## 地址和案件选择

- Open WebUI 与工作台运行在同一台机器时，`WORKBENCH_BASE_URL` 使用 `http://127.0.0.1:8765/openwebui`。
- Open WebUI 使用 Docker 时，`WORKBENCH_BASE_URL` 使用 `http://host.docker.internal:8765/openwebui`。
- `WORKBENCH_BRIDGE_ROOT` 用于动态读取案件下拉列表。Docker 联调时默认值已经指向 `host.docker.internal:8765`。
- 选择 `法律研究工作台` 后，在模型控件中选择 `CASE_ID`。每个新会话都应先固定案件，再提交问题。

## 多用户身份和案件权限

- Open WebUI 会把 `__user__` 中的 `id`、`email` 和 `role` 传给 Pipe。Pipe 将这些字段放入请求 `metadata`，并发送为 `X-OpenWebUI-User-ID`、`X-OpenWebUI-User-Email` 和 `X-OpenWebUI-User-Role` 请求头。
- 生产或联调环境必须在 Pipe 的 `WORKBENCH_TOKEN` 和 Open WebUI 进程的 `WORKBENCH_OPENWEBUI_TOKEN` 中使用同一个 Bearer Token。后端只在令牌通过时信任用户身份头，身份字段和可信请求头不一致会返回 `identity_mismatch`。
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

## 双账号登录验收

- 本机验收容器使用 `WEBUI_AUTH=true`。创建测试账号时临时打开 `ENABLE_SIGNUP=true`，两个账号均批准为普通 `user`，不把密码写入项目或日志。
- 由于共享 Pipe 模型默认受 Open WebUI 模型可见性控制，本机验收临时使用 `BYPASS_MODEL_ACCESS_CONTROL=true`。生产环境应改成最小化的函数可见范围配置，并关闭公开注册。
- Open WebUI 会把函数源码持久化到自己的数据库。更新仓库里的 Pipe 后必须在 Settings → Functions 重新保存或重新导入，否则页面可能继续运行旧版本，导致身份请求头缺失。
- 给甲用户授予 `ui-case-a`，给乙用户授予 `ui-case-b`。甲用户的 `CASE_ID` 下拉只能出现公开资料和甲案，乙用户只能出现公开资料和乙案。
- 甲用户访问乙案时页面显示 `403 case_access_denied`。乙用户回答只含乙案材料和来源。
- 甲用户创建的历史会话可以再次打开。乙用户的侧栏不出现甲会话，直接打开甲会话 URL 会回到新对话页。后端自动化还覆盖同一 `conversation_id` 的同用户重开和跨用户复用拒绝。
