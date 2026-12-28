# billvsme/law_ai 组合方式

当前工作台保留唯一的内置前端和唯一启动入口。`billvsme/law_ai` 的法律手册可以作为用户本地的公开资料源导入现有 SQLite 检索体系，研究结果继续使用当前的段落引用、原文回查、外发确认和事实校验。

## 为什么不直接合并原项目

上游使用旧版 LangChain、Chroma、Gradio、OpenAI 和 DuckDuckGo Search。它还带有独立的 Gradio 启动器，默认监听 `0.0.0.0`，默认账号密码为 `username/password`。直接合并会引入第二套前端、第二个启动入口、旧依赖和未审计的自动联网流程。

上游仓库没有明确的 LICENSE 文件。`Law-Book` 中的法律文本也缺少当前工作台所需的来源核验元数据，因此不会复制进本项目或公开打包。

## 使用本地 Law-Book

先自行取得上游仓库，然后在工作台项目目录执行一次性导入。导入器只读源目录，不会修改源文件。

```powershell
git clone https://github.com/billvsme/law_ai.git ..\law_ai
python platform/import_law_ai.py --source-dir ..\law_ai --dry-run
python platform/import_law_ai.py --source-dir ..\law_ai
```

macOS 使用同一条 Python 命令，路径改为本机路径即可。

导入结果会写入当前工作台数据目录，资料范围为公开资料。文件夹名写入类别，文件名中的日期会写入施行日期，来源标记为 `billvsme/law_ai Law-Book`。重复文件会跳过，版本变化会保留为新版本。

先做小规模验收可以使用 `--limit 10`。使用指定数据目录可以增加 `--data-dir <目录>`。日常启动仍然只使用 `platform/start_windows.cmd` 或 `platform/start_macos.command`。

## 网页搜索边界

上游的 DuckDuckGo 搜索没有直接并入。当前工作台默认只使用已保存的本地资料。任何外部模型调用都必须开启外发、预览材料并完成确认，后续如需接入网页搜索，也应沿用同一确认、审计和事实校验流程。
