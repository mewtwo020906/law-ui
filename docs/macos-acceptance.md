# macOS 跨平台验收清单

这份清单用于确认 macOS 与 Windows 使用同一套网页工作台、研究流程和资料迁移格式。系统启动外壳可以不同，页面中的操作和结果应保持一致。

## 1. 启动器

在项目根目录执行以下检查。

```bash
python3 -m unittest tests.test_platform_compat -v
python3 -m unittest tests.test_macos_chrome_e2e.MacOSNativeLauncherSmokeTests -v
platform/start_macos.command --check --no-browser
```

验收记录应包含 Python 版本、macOS 版本、CPU 架构、启动命令输出、后端健康响应和退出后端口已释放的结果。`--check` 只检查启动和退出，不会保留后台进程。

## 2. 原生 Chrome

目标机器需要安装 Google Chrome、Playwright Python 包和可用的本机资料目录。设置证据目录后运行完整联调。

```bash
python3 -m pip install -r tests/requirements-e2e.txt
export WORKBENCH_MACOS_EVIDENCE_DIR="$PWD/work/macos-evidence"
python3 -m unittest tests.test_macos_chrome_e2e -v
```

测试会使用同一个 `platform/launch.py` 启动前后端，并检查资料导入、检索、供应商连接、S00–S09 研究、引用、Word 下载、外发确认、页面刷新和历史任务回查。测试使用本机确定性的 OpenAI 兼容假服务，不会把第三方密钥写入证据。

验收记录应保存 `macos-chrome-e2e.json`、研究结果截图和历史会话截图。Chrome 路径应为 `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome`，或用户目录下的同名路径。

## 3. WPS 文档

先执行跨平台 OOXML 检查。

```bash
export WORKBENCH_WPS_EVIDENCE_DIR="$PWD/work/macos-evidence/wps"
python3 -m unittest tests.test_wps_compatibility -v
```

该检查会分别验证 `python-docx` 导出和标准库 OOXML 后备导出。它会确认压缩包路径、正文 XML、中文内容、引用标识和待核实提示均可读取。设置证据目录后会保留两份样本文档。

在目标 macOS 的 WPS Office 中打开这两份文档，并记录以下结果。

- 文档能够打开并可编辑
- 中文标题、正文和引用标识显示正常
- “法源或资料”“正反分析”“初步判断”“待核实与证据缺口”“来源与原文定位”章节顺序稳定
- 引用位置、原文摘录和待核实提示没有丢失
- 另存为新文件后可以重新打开

需要保存 WPS 版本、macOS 版本、CPU 架构、文件名和至少三处引用抽查结果。自动化 OOXML 通过不等于 WPS 实机验收通过。

## 4. 模型兼容性

Windows 和 macOS 使用同一个 OpenAI 兼容协议。两端分别配置同一个服务地址、模型名和密钥后运行以下检查。

```bash
python3 -m unittest tests.test_model_provider tests.test_api_workbench -v
```

模型服务需要接受 `POST /v1/chat/completions`，请求包含 `model`、`messages`、`temperature`、`top_p`、`max_tokens` 和 `stream=false`，响应使用标准 `choices[0].message.content` 字符串。地址可以带或不带结尾斜杠，界面中填写 API 根地址，例如 `https://provider.example/v1`。

目标供应商验收需要记录连接成功、模型名称、一次本地研究结果、一次超时或错误分类，以及密钥未写入 SQLite、日志和 Word 文件。没有配置模型时，资料导入、检索、历史和 Word 导出仍应可用。

## 5. 换机和结果对照

不要复制正在使用的 SQLite 文件、浏览器 Cookie 或 Open WebUI secret。Windows 先下载包含原件和导出记录的 ZIP 迁移包，在 macOS 新建资料目录并恢复该包。随后用同一个问题、同一组材料和同一个模型配置分别研究，核对引用数量、定位、Word 章节和待核实状态。

当前 Windows 自动化可以证明代码路径和包格式一致。原生 macOS Chrome、WPS、Docker 和真实供应商的结果必须在目标 macOS 上执行后再标为通过。
