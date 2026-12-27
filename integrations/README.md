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

## 页面行为

- Pipe 从 `__metadata__.base_user_prompt` 读取用户问题，并把 `chat_id` 或 `session_id` 转成 `metadata.conversation_id`。
- `CASE_ID` 会进入工作台请求的 `metadata.case_id`，后端按案件范围检索并拒绝跨案引用。
- 外发默认关闭。只有同时打开外发、确认接收方和用途，并填写预览得到的材料标识时，后端才允许外发。
- SSE 流式回答保留 OpenAI delta，结束前提供工作台的结构化 `sources`。页面末尾同时显示简洁的 Markdown 来源段落，便于回查标题、段落和原文摘录。

## 当前验证

本轮使用 `ghcr.io/open-webui/open-webui:main` 的 Open WebUI v0.14.3 容器在 Windows 本机验证。`ui-case-a` 和 `ui-case-b` 两个案件分别返回各自的私有材料，未观察到跨案件内容混入。目标部署仍需按同样步骤记录用户身份映射、权限策略和真实数据脱敏结果。
