# 项目协作说明

更新日期：2026-12-05。当前程序版本以 `backend/version.py` 为准；源码修改不等于已发布新安装器。

后续源码改进见`docs/CONTINUOUS_IMPROVEMENTS.md`。本地`local-e5`是可选实验检索方式，编码在本机、对话仍用文字服务；共享团队E5文件但账号索引隔离。开发报告需校验源码指纹；回环HTTPS与五题真实问答不可冒充独立准确率或跨电脑验收。

## 阅读入口与事实依据

- 产品与启动：`README.md`、`docs/CURRENT_USER_GUIDE.md`。
- 当前架构与改进顺序：`docs/DEVELOPMENT_BASELINE.md`。
- 数据与部署：`SECURITY.md`、`docs/OPERATIONS.md`、`docs/OPERATIONS_DEPLOYMENT_ROUND5.md`。
- 专项实现：`docs/CONVERSATION_AGENT.md`、`docs/MEMORY_EVOLUTION.md`、`docs/TODO_ALARMS.md`。

`HANDOFF.md` 是忽略提交的本机交接记录，不是干净克隆必备文件；不得把历史机器路径、运行状态和用户授权当成当前环境事实。实现与旧文档冲突时先核对当前代码，并同步修正文档。

## 当前架构

- Python 3.11+、FastAPI；Windows 是主要桌面验证环境，CI 使用 Python 3.13、Node 24。
- 主界面 `frontend/` 使用原生 ES Modules，不整体迁移前端框架。
- `resume-app/` 是 Vue 3 + TypeScript + Vite 子应用；构建到 `resume-app/dist/`，需复制到 `frontend/resume/` 才能由 `/resume/` 提供服务。不要把 Vue 依赖引入主界面。
- `backend/main.py` 注册 API、账号隔离中间件和静态资源；`runtime_paths.py` 使用 ContextVar 区分账号。
- 个人记忆、分类和待办以账号内 `core.sqlite3` 为事务数据源；`JsonlStore` 是兼容接口，旧 JSONL/JSON 是迁移输入，不能直接编辑旧文件来修改当前数据。
- 向量索引由 NumPy/文件存储维护；任务、团队、用量等有各自的 SQLite 存储；附件和生成文件仍保存在账号目录。
- 个人向量必须携带`embedding_space`指纹（服务地址、模型、声明维度，不含密钥），查询、去重和所有写入路径均核对。旧来源未知的索引用关键词回退，再由设置页显式分批补建，不能仅凭相同维度混用。查询向量只在账号内短时缓存，失败不缓存。见`docs/RETRIEVAL_ROUND2.md`。
- 三层记忆：working 近期对话、episodic 历史摘要、semantic 长期事实。长期事实由 `memory/knowledge.py` 核对用户或附件来源，不能把助手生成内容当成用户事实。
- 主对话原文另由`conversation_history.py`在账号任务SQLite中归档；摘要只定位，搜索及分段读取可回查原文。仅归档本任务自己的发言，不能把继承的上下文复制为新原话；旧任务缺失的历史不能凭空恢复。备份随Agent任务，语义索引手动分批建立，见`docs/LONG_CONVERSATION_MEMORY.md`。
- 主对话走 `conversation_agent.py` ReAct 循环；`/api/chat` 保留兼容路径，不能仅修改旧入口就声称已修复主对话。
- `ToolRegistry` 统一模型工具发现、Schema、权限和分发；`agent_policy.py` 决定自动操作与确认。默认自动工作流并非所有写操作都逐次确认，代码执行、覆盖及敏感操作仍需核对。
- `llm/transport.py` 统一模型网络请求、预算预留、用量结算和诊断；新增付费模型调用必须接入，不能直接绕过预算发 HTTP。
- 视觉配置由 `Config.get_vision_cfg()` 解析；复用文字凭据仍保留独立视觉模型名。OCR 仅在未指定视觉地址/密钥、未开启复用时兼容旧 embedding 凭据，不跨服务商拼接地址和密钥。
- 团队版为独立目录的单进程 HTTPS 局域网服务，不默认具备公网、高可用或多进程一致性。

## 开发与验证

Windows 准备环境：`./scripts/setup-dev.ps1 -Python C:/path/to/python.exe`。已有依赖时可用 `-SkipInstall` 重新构建并部署简历静态资源。

免费开发检查：`.venv/Scripts/python.exe scripts/check_local.py`。加 `--full-backend` 运行全部后端单元回归；报告与日志在独立的 `build/local-check/<运行号>/`。

完整发布门禁仍为 `scripts/quality_gate.py`，还需要 `packaging/requirements-build.txt`、可选团队模型、QA 依赖和浏览器等。开发检查不能替代完整发布门禁，单元测试不能表述成真实模型准确率或跨电脑部署成功。

测试必须隔离 `PM_DATA_DIR`、`PM_SKILLS_DIR` 和应用目录；免费用例只用合成资料与模拟服务。Windows DPAPI 应在正常用户上下文验证；不要为了适配受限测试环境而关闭生产密钥保护。

## 数据、模型和发布约定

- 源码默认 `backend/data`，安装版默认 `%LOCALAPPDATA%/PersonalMemory/data`，团队版独立目录；开发检查不指向这些真实目录。
- 账号、会话、原文、附件、密钥、证书、备份、模型权重和本机日志不提交。密钥框留空表示保留旧值。
- 持久化修改沿用事务或临时文件原子发布机制；未知外部操作中断后不能盲目重放。
- 保留失败样例与费用分母；语义复核使用 `scripts/review_semantics.py`，不能拿引文存在或关键词命中代替全文正确性。
- 真实模型评测需要可用服务、明确的预算与合成样例；不要读取其他项目中的模型凭据。
- 不自动推送、部署团队服务、安装新版桌面程序、修改防火墙或信任证书。发布前按对应发布流程重新验证。
