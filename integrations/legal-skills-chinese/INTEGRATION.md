# Legal-Skills-Chinese 集成说明

本目录以只读方式随工作台集成 [THUYRan/Legal-Skills-Chinese](https://github.com/THUYRan/Legal-Skills-Chinese) 的中文法律 Agent Skills。

- 上游快照：`91545b6b1fadc5928d159a2957d4878e562881e3`
- 技能数量：38 个
- 原始技能文件：`skills/*/SKILL.md`
- 运行时入口：工作台后端的 `GET /api/legal-skills` 与 `GET /api/legal-skills/{skill_id}`

工作台不会改写 `SKILL.md`。在研究任务中选择的技能只会在用户明确允许外部模型、确认发送范围后，作为方法论上下文加入模型系统提示。技能正文不是事实材料，也不是法律法源，不会进入引用列表或本地资料库。默认本地模式不会发送技能内容。

上游仓库的 README、AGENTS、CONTRIBUTING 和 MCP-PKULAW 文档保留在本目录。上游贡献指南声明整体列表和文档采用 CC BY-NC-ND 4.0，各技能可能有单独许可。使用或再分发本目录前，请核对上游最新许可和你的使用场景。不得把北大法宝或其他 MCP 的 token、API key 写入仓库。

技能库默认面向中国大陆成文法体系，输出只能作为供执业法律专业人员复核的草稿。没有可靠法源时必须保留 `[待检索]` 或 `[待查]`，不能把模型记忆当作已核验法律依据。
