# Open WebUI 目标部署验收记录模板

这份记录用于目标部署的真实目录账号、组权限和跨平台换机验收。当前 Windows 本机容器已经完成配置验证，真实目录连接和原生 macOS 记录仍需在目标环境填写。

目录接入配置模板位于 `integrations/openwebui.directory.env.example`。LDAP 使用 Open WebUI 的 `ENABLE_LDAP` 和 `LDAP_*` 配置，SCIM 使用 `ENABLE_SCIM`、`SCIM_TOKEN` 和 `SCIM_AUTH_PROVIDER`。启用前必须完成 TLS 证书校验或 SCIM 令牌注入，先运行 `python integrations/validate_directory_config.py --env-file <directory.env>`，再执行 `openwebui_group_provision.py --check-only`，确认组已同步且至少有一名成员，再执行授权更新。

## 0. 目录连接预检

1. 复制模板到目标部署的密钥管理或容器环境配置中。LDAP 和 SCIM 只启用一种，另一种保持 `false`。
2. LDAP 使用 LDAPS 时填写 CA 文件并保持 `LDAP_VALIDATE_CERT=true`。SCIM 使用 Bearer Token 时把 Token 注入运行时环境，不把 Token 写入仓库、镜像层或验收记录。
3. 重启 Open WebUI 后，从 Settings 或管理员配置接口核对持久化 `config` 表中的目录配置。已有数据卷中的配置可能覆盖容器环境默认值。
4. 确认目录同步已创建目标组，并至少同步一名测试成员。先执行只读预检。

```bash
python integrations/validate_directory_config.py --env-file integrations/openwebui.directory.env.example --allow-none
python integrations/accept_openwebui_directory.py --platform windows --env-file <runtime-env-file> --require-provider --record records/windows-directory.json
python integrations/openwebui_group_provision.py --check-only
```

模板校验使用 `--allow-none` 只适用于配置准备阶段。目标部署真正启用目录时，去掉该参数，校验器会要求恰好启用一种目录提供方。再运行组同步预检。脚本需要放在 Open WebUI 后端环境，并设置 `PYTHONPATH=/app/backend`。预检输出应包含模型 ID、组 ID、组名、成员数量和 `"mode": "check"`。通过后再去掉 `--check-only` 执行授权更新，并记录授权更新前后的 `access_grant` 摘要。

## 1. 目录组和工作台模型

先由 Open WebUI 管理员创建目录映射组。组的名称应与企业目录中的稳定组标识保持一致，成员由目录同步或 SCIM 管理，不在工作台数据库中维护人员名单。

| 项目 | 记录值 |
| --- | --- |
| 目录组名称 | `legal-research-workbench` |
| Open WebUI group ID | 待目标部署填写 |
| 甲用户目录 ID | 待目标部署填写 |
| 乙用户目录 ID | 待目标部署填写 |
| 工作台模型 ID | `law_workbench_case_aware.law-workbench` |

管理员在 Open WebUI 中创建模型访问授权时，只保留一条组级 `read` grant。模型 ID 必须使用 Pipe manifold 的实际 ID。

```json
{
  "id": "law_workbench_case_aware.law-workbench",
  "access_grants": [
    {
      "principal_type": "group",
      "principal_id": "DIRECTORY_GROUP_ID",
      "permission": "read"
    }
  ]
}
```

验收需要确认 `access_grant` 中不存在同一模型的用户级 grant，也不存在 `principal_id` 为 `*` 的公开 grant。组成员变更后，退出并重新登录，或刷新 Open WebUI 的会话和模型缓存。

## 2. Windows 验收

在 Windows Chrome 中使用真实目录账号完成以下步骤，并保存页面截图和响应记录。

1. 甲用户登录 Open WebUI，模型选择器显示法律研究工作台。
2. 甲用户的案件下拉包含甲案，不包含乙案。
3. 甲用户研究甲案，回答显示甲案引用和 `x_workbench.case_id`。
4. 甲用户请求乙案，后端返回 `403 case_access_denied`，没有创建任务和模型调用。
5. 退出甲用户，登录乙用户，重复上述检查，案件和历史会话不交叉。
6. 从 Open WebUI 退出后重新登录，历史会话仍只显示当前用户的会话。
7. 修改目录组成员，重新登录后确认模型可见范围和案件范围随组成员变化。

记录字段包括 Windows 版本、Chrome 版本、Open WebUI 版本、目录用户标识、组 ID、案件 ID、模型选择器截图、403 响应和历史会话 URL。

自动化权限夹具可以在 Windows 上运行。

```powershell
python -m unittest tests.test_cross_platform_acceptance -q
```

这组测试使用反向代理身份合同验证组成员和组外用户的案件权限。真实目录登录仍需使用目标 Open WebUI 页面完成上述步骤并保存截图。

真实目录现场记录可以同时运行以下命令。`DIRECTORY_USER_ID`、`DIRECTORY_USER_EMAIL`、`CASE_A_ID` 和 `CASE_B_ID` 由目标部署填写。

```powershell
python integrations/accept_openwebui_directory.py --platform windows --env-file <runtime-env-file> --require-provider --check-scim --user-id DIRECTORY_USER_ID --user-email DIRECTORY_USER_EMAIL --case-id CASE_A_ID --forbidden-case-id CASE_B_ID --record records/windows-directory.json
```

## 3. macOS 验收

在目标 macOS 上使用原生 Chrome 和目标部署的 `.command` 入口完成同一组检查。需要额外记录以下项目。

- macOS 版本和 CPU 架构
- Chrome 版本和原生可执行文件路径
- `platform/start_macos.command --check` 输出
- 前后端健康响应和退出后的进程列表
- 甲乙账号登录、案件下拉、跨案 403 和历史会话截图
- Open WebUI 容器或反向代理的实际地址和 CORS 来源

目标 macOS 上可以先运行跨平台恢复测试，再运行原生浏览器测试。

```bash
chmod +x platform/start_macos.command platform/start_openwebui.command
mkdir -p records/macos-chrome
export WORKBENCH_MACOS_EVIDENCE_DIR="$PWD/records/macos-chrome"
python -m unittest tests.test_cross_platform_acceptance -q
python -m unittest tests.test_macos_chrome_e2e -v
WORKBENCH_MACOS_OPENWEBUI_E2E=1 OPENWEBUI_EMAIL=<test-email> OPENWEBUI_PASSWORD=<test-password> WORKBENCH_OPENWEBUI_TOKEN=<runtime-token> WORKBENCH_DATA_DIR="$HOME/Library/Application Support/LawWorkbench/data" python -m unittest tests.test_macos_openwebui_e2e -v
python integrations/accept_openwebui_directory.py --platform macos --env-file <runtime-env-file> --require-provider --check-scim --user-id DIRECTORY_USER_ID --user-email DIRECTORY_USER_EMAIL --case-id CASE_A_ID --forbidden-case-id CASE_B_ID --record records/macos-directory.json
```

`test_macos_chrome_e2e` 会先通过 `platform/start_macos.command --check` 验证原生启动入口，然后使用系统安装的 Google Chrome 完成页面连接、资料导入、检索、供应商连接、S00–S09 研究、Word 下载、外发确认、刷新和历史会话回查。设置 `WORKBENCH_MACOS_EVIDENCE_DIR` 后，测试会写入 `macos-chrome-e2e.json`、研究结果截图和历史会话截图。证据文件不保存密钥或模型请求正文。

`test_macos_openwebui_e2e` 只在设置 `WORKBENCH_MACOS_OPENWEBUI_E2E=1` 的目标 Mac 上运行。它会先执行 `start_openwebui.command --check --no-browser`，等待 Docker 容器和工作台健康，再启动工作台后台进程，通过真实 Chrome 登录现有 Open WebUI 账号，检查 `法律研究工作台` Pipe、公开资料和案件下拉、带来源引用的流式回答以及刷新后的历史会话。该测试要求目标 Open WebUI 已完成 Pipe 配置，测试账号已存在，`WORKBENCH_DATA_DIR` 指向准备好的验收数据目录。证据写入 `WORKBENCH_MACOS_EVIDENCE_DIR`，不会把密码、Token 或回答正文写入 JSON。

目标机器不能把 Windows 的测试数据库、浏览器 cookie 或 Open WebUI secret 复制到 macOS。换机前后只迁移工作台备份包和经过审核的 Open WebUI 配置。

## 4. 换机恢复

1. 在 Windows 创建一个包含原始文件、案件成员、研究任务和 Word 导出的备份包。
2. 记录备份包校验摘要，并确认备份包中包含 `originals` 和 `export_records` 数据。
3. 在 macOS 新建数据目录，解压同一应用包，使用 `restore_backup_package` 恢复备份。
4. 启动后核对原始文件 SHA-256、导出记录、案件成员和历史任务。
5. 用甲用户登录并打开原会话，确认引用可回查。用乙用户登录，确认甲案会话不可见，直接打开甲会话 URL 不返回内容。
6. 将 Open WebUI 组 ID 和模型组级授权重新应用到目标实例。不要把测试容器的用户 UUID 或浏览器 cookie 迁移到目标实例。

换机时单独备份经过审核的 Open WebUI 配置和目录组映射。工作台 ZIP 只负责案件、案件成员、原始文件、研究任务和导出记录。新机器完成目录同步后，重新运行 `openwebui_group_provision.py --check-only`，确认目标组 ID 和成员数量，再应用组级授权。

恢复通过条件是原始文件和导出文件可读，记录数量一致，校验摘要一致，甲乙用户的案件和历史会话隔离保持不变。

## 5. 当前证据边界

- Windows 本机已经验证组授权数据结构、模型过滤逻辑、案件权限和换机恢复代码路径。
- 当前测试容器使用本地测试用户，尚未连接企业目录或 SCIM。真实目录组的创建、同步、禁用用户和组成员变更仍需目标部署记录。
- macOS 原生 Chrome 流程在 Windows 上跳过。目标 macOS 需要执行 `tests/test_macos_chrome_e2e.py` 和本记录中的人工登录步骤。
