# 个人记忆助手 · Personal Memory Assistant

面向个人与小型团队的 AI 知识工作助手，集成记忆检索、工具执行、待办提醒、文档输出和学术汇报生成。

项目同时提供 Windows 桌面运行方式与独立的局域网 HTTPS 团队服务。个人资料按账号隔离，团队资料通过明确发布或共享进入团队空间。

当前桌面版本 **1.0.29**：[使用说明](docs/CURRENT_USER_GUIDE.md) · [版本说明](docs/RELEASE_1.0.29.md)。桌面安装器不自动部署局域网服务，也不携带团队检索模型权重。下方开发记录中的历史测试与构建标识对应各轮当时的源码快照，1.0.29发布范围以版本说明及Release验收附件为准。

源码开发新增：[当前开发基线](docs/DEVELOPMENT_BASELINE.md)，包括环境准备、免费本地检查、OCR配置/预算修复、核心流程回归和独立人工语义复核；这些源码修改尚未制作新安装器。

[第二轮记忆纠正与偏好管理](docs/MEMORY_PREFERENCES_ROUND2.md)：纠正前预览待办与建议影响，保留新旧版本和有效期；设置中管理长期偏好，对话可查看本次选用记录。

[第三轮目标工作台](docs/GOAL_WORKSPACE_ROUND3.md)：明确关联记忆、待办、饮食与求职准备，查看有来源的进展；候选行动编辑确认后才创建待办，并保护重复提交与过期依据。

[第四轮日常流程与复盘](docs/ROUTINES_ROUND4.md)：无代码组合本地步骤、可选AI协助、执行记录与7天复盘；启动和继续共享本次预算，刷新不自动重跑。

[长对话记忆增强](docs/LONG_CONVERSATION_MEMORY.md)：近期上下文缩短后仍能检索已保存原话，支持角色与日期筛选、分段回查及引用定位；摘要只作线索，原文独立保留。

[Harness 第一轮（开发版）](docs/HARNESS_PHASE1.md)：安卓设备配对、独立设备权限、待办离线队列与双向同步协议，以及云端协调服务的部署取舍。现有桌面安装包未包含这些改动，跨网络真机验收待完成。

[当前软件复盘与本地优化](docs/USABILITY_REVIEW_2026_12.md)：新增待办的保存恢复、短窗口导航和保存按钮、失败重试、搜索防抖，以及跳过不可见3D背景加载。同步和云部署暂缓，源码尚未制作新安装器。

[本地编辑安全与恢复](docs/EDITOR_SAFETY_ROUND2.md)：待办多窗口编辑冲突保护、待办与记忆回收站、编辑草稿恢复及合成数据验收；这些改动尚未制作新安装器。

[检索设置与任务侧栏调整](docs/TASK_ACTIVITY_UX.md)：本地/远程检索配置分开展示，对话执行区域合并到右侧任务与事件，窄窗口提供抽屉入口，并验证公共外框稳定。

[第一轮可靠性改进](docs/RELIABILITY_ROUND1.md)：流式游标与持久恢复、任务启动防重、刷新关联当前任务、长文本基线和开发构建标识；当前为开发源码，未重打安装包。

[第二轮检索改进](docs/RETRIEVAL_ROUND2.md)：向量来源隔离、查询缓存、普通查询分页、日期筛选，以及设置页的分批索引补建与真实状态提示。

[后续改进与验收](docs/CONTINUOUS_IMPROVEMENTS.md)：可选本地CPU检索、真实模型对照、客户端HTTPS检查与带源码指纹的完整开发回归。

持续改进源码：[当前使用指南](docs/CURRENT_USER_GUIDE.md) · [实习展示与架构](docs/PROJECT_SHOWCASE.md)。后续增加任务清单、原文定位、反馈和部署自检；已有1.0.26安装包尚未包含这些源码修改。

[本轮使用体验与展示改进](docs/PRODUCT_SHOWCASE_ROUND6.md)新增帮助页、任务草稿示例和独立合成演示数据，并记录本次回归结果。

## 核心能力

- **饮食记录（当前源码）**：个人固定热量食物库、克重与份量、确认后记账、训练/休息日目标、体重趋势、饮食建议和聊天查询，见[使用说明](docs/DIET_RECORDS.md)与[验收记录](docs/DIET_VALIDATION.md)。

- **记忆与 RAG**：工作记忆、历史摘要和语义记忆；支持向量与关键词检索、身份/时间筛选和原文摘录，未配置嵌入服务时使用关键词回退。
- **对话 Agent**：联网搜索、资料检索、PDF 读取、Word 输出和待办操作；支持工具参数检查、风险确认、执行记录、费用预算与中断恢复。
- **对话状态动画**：处理回复时播放猫咪机器人挥爪GIF，等待或结束后恢复静态，历史头像保持静止。
- **个人工作台**：自定义记忆分类、记忆合并、今日/明日提醒、文件关联、岗位准备和简历编辑。
- **关键时间闹钟（当前源码）**：一个事项多个时间点、四档重要程度、手动锁定与偏好样例、分阶段提醒和恢复补发，见[使用与验证说明](docs/TODO_ALARMS.md)。
- **主动建议与关怀（当前源码）**：结合近14天事项与相关经历给建议、原文依据可查、每天最多3条、明确低落时温和鼓励，行动须确认，见[功能说明](docs/PROACTIVE_SUGGESTIONS.md)与[测试报告](docs/PROACTIVE_SUGGESTIONS_EVALUATION.md)。
- **学术 PPT**：基本信息、素材导入、大纲检查、生成四步流程，支持编辑、阶段检查点与成品下载。
- **团队协作**：独立登录会话、四种角色、一次性邀请、共享空间、资料版本冲突保护、检索、下载和操作记录。
- **可靠性与运维**：事务存储、重复操作保护、加密团队备份、恢复预览、独立副本恢复及脱敏运行诊断。

## 技术结构

| 部分 | 实现 |
|---|---|
| API 与任务 | Python、FastAPI、异步任务、SSE |
| 主界面 | 原生 ES Modules、HTML/CSS |
| 简历子应用 | Vue 3、TypeScript、Vite |
| 检索与存储 | NumPy 向量检索、关键词索引、SQLite/FTS5、账号内文件存储 |
| 模型接入 | OpenAI 兼容接口，模型与凭据由用户自行配置 |
| 文档与桌面 | PDF/Word 解析输出、PPTX 渲染、Windows 桌面包装 |

个人记忆与团队检索的实现不同：团队使用 FTS5/BM25，并可配置固定版本的本地跨语言模型、资料向量持久缓存与选择性重排；未准备相应模型时保留关键词检索。见 [缓存与重排说明](docs/RAG_CACHE_SELECTIVE_RERANK.md)。个人记忆的评测不能直接当作团队检索成绩。

## 本地启动

以下命令在仓库根目录执行；Windows 是主要桌面与页面回归验证环境。

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r backend/requirements.txt
npm ci --prefix resume-app
npm run build --prefix resume-app
New-Item -ItemType Directory -Path frontend/resume -Force | Out-Null
Copy-Item -Path resume-app/dist/* -Destination frontend/resume -Recurse -Force
npm ci --prefix backend/pptgen/assets
.venv/Scripts/python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

打开 http://127.0.0.1:8000/，注册本机账号后在「设置」中配置模型。源码不包含真实 API Key。嵌入配置可以暂时留空，模型调用功能需要自行提供可用服务。

需先准备 Python 3.11+。Windows 也可执行 `./scripts/setup-dev.ps1 -Python C:/path/to/python.exe` 完成虚拟环境、依赖安装、简历构建与静态资源复制；已有依赖时使用 `-SkipInstall`。

免费开发验证：`.venv/Scripts/python.exe scripts/check_local.py`，加 `--full-backend` 可运行全部后端单元回归。使用隔离临时数据，输出 `build/local-check/<运行号>/report.json` 和分项日志；不调用真实模型，不替代下文完整发布门禁。

PDF/PPT 渲染、桌面打包及完整质量检查还需要对应外部工具；参见 [运行手册](docs/OPERATIONS.md) 和 [桌面生命周期](docs/DESKTOP_LIFECYCLE.md)。

## 团队版

团队版使用独立数据目录，不自动共享或迁移桌面版资料。启动示例：

```powershell
.venv/Scripts/python.exe -m backend.team_server --lan-ip 192.168.1.100 --port 8443 --openssl C:/path/to/openssl.exe
```

将示例 IP 替换为服务电脑的局域网 IPv4；访问地址与证书指纹以实际启动输出为准。首次使用自签名证书需要核对指纹；程序不会自动修改系统信任或防火墙。

- [团队协作与权限说明](docs/TEAM_COLLABORATION_ROUND4.md)
- [团队备份恢复与运行诊断](docs/TEAM_RELIABILITY_ROUND5.md)

## 测试与评测

验证分为程序回归、真实模型任务和部署检查，口径分别记录：

| 证据 | 结果与范围 |
|---|---|
| 真实模型任务 | 第四轮固定20题，两次完整运行均19项符合预期；长通知修复后仅单题复测通过，总费用保守估算3.66元 |
| 部署与权限 | 第五轮后端884项中882通过、2条件跳过；后补8项专项，同机HTTPS浏览器7项；不证明跨电脑可达 |
| 当前源码 | 第六轮使用独立临时目录，结果与源码指纹见本机`build/round6-validation.json`，不与其他快照数量相加 |
| 历史页面检查 | 较早快照曾完成40组截图和186项界面检查；不是当前源码的整套最新成绩 |

没有把关键词命中、逐字引文或脚本模拟决策称为完整语义忠实度或真实模型自主规划成功率。详情见[展示证据说明](docs/PROJECT_SHOWCASE.md)。

完整质量门禁会检查后端、固定 AI 控制集、团队 RAG 回归、前端逻辑、简历构建和页面回归：

```powershell
.venv/Scripts/python.exe -m pip install -r packaging/requirements-build.txt
npm ci --prefix qa
.venv/Scripts/python.exe scripts/quality_gate.py
```

门禁使用独立临时数据，不应指向真实个人数据目录；检查产物在 `build/quality/`，不随源码提交。页面基线需要 Windows 与 Chrome。

团队检索最新的提速、本地跨语言补充、v4 迁移与复现步骤见 [提速与跨语言说明](docs/RAG_SPEED_CROSS_LANGUAGE.md)；此前句段版见 [历史优化记录](docs/RAG_PASSAGE_FOLLOWUP.md)。完整门禁需要先安装可选 CPU 依赖并运行模型准备命令，CI 会校验和缓存公共模型文件，不调用付费 API。

后续开发分支补充了 [并发与真实 Agent 回答评测](docs/RAG_CONCURRENCY_REAL_ANSWERS.md)：读写分离与受限并发、中英混合路由、团队专用问答提示词，以及实际 DeepSeek Flash 的固定合成资料前后对照。来源有效性和关键词得分不等于全文语义忠实度，完整边界与费用记录见该说明。

跨环境第一名波动的后续修复见 [排序稳定性说明](docs/RAG_RANK_STABILITY.md)：逐片段独立编码、离线转换的浮点矩阵计算、内容同分排序，以及 40 题 × 六种顺序/缓存/线程场景的完整前八名指纹门禁；干扰集仍有三题第一名错误，稳定性和正确率分别记录。

后续 [向量持久化与选择性重排](docs/RAG_CACHE_SELECTIVE_RERANK.md) 增加重启复用、保存后后台预热及少量候选比较；记录提速、准确率增益、直接重排失败和剩余方位混淆，保留原基础排序门禁。

- [第一轮：自动检查与诊断](docs/QUALITY_ROUND1.md)
- [第二轮：事务与任务恢复](docs/RELIABILITY_ROUND2.md)
- [第三轮：AI 质量、成本与安全](docs/AI_CONTROLS_ROUND3.md)
- [第六轮：团队 RAG 离线对照与已知退步](docs/RAG_CONTINUOUS_ROUND6.md)
- [历史 RAG 排序与规模评测](docs/RAG_RANKING_EVALUATION_V2_2026-10-25.md)
- [历史 RAG 优化对照与已知退步](docs/RAG_OPTIMIZATION_2026-10-26.md)
- [评测产物与复现边界](docs/evaluation/README.md)

历史大规模 RAG 报告使用固定合成数据。个人记忆的自动 AI 回归仍为小规模关键词回退与程序约束检查，尚未持续覆盖完整向量链路、真实模型回答与语义忠实度。

第六轮开发分支新增团队检索对照：88 道固定合成题、100～10,000 条资料、两种干扰、六个 K，输出逐题 CSV 与离线交互报告；四种规模及独立跨语言集均接入门禁。大规模仍有排序退步与延迟代价，详见报告，尚不代表完整语义 RAG 或生成回答验证。

## 隐私与适用范围

运行数据、账号、会话、密钥、备份、日志、证书与本机交接记录不应进入源码仓库。测试里的演示联系方式与明确标为合成的材料不是真实用户资料，详见 [安全与隐私说明](SECURITY.md)。

当前团队版是单机、单进程的局域网协作实现；同机双浏览器验证不证明另一台物理电脑可达，也不代表高可用、长期运行或大规模并发已经通过验证。团队备份是手动资料逻辑备份，恢复会创建新团队，不恢复原成员权限或账号系统。

后续重点：完整 RAG 持续评测、团队混合检索、Agent 业务任务评测、全流程追踪及部署验证。

对话文件能力新增[原文定位与真实任务评测](docs/EVIDENCE_AND_WORKFLOWS_ROUND2.md)：PDF真实页、Word段落/表格、PPT演示顺序与文本行号，点击核对引文和文件当前状态；保留14项实际DeepSeek Flash任务的基线、失败调试轮和最终结果，并明确小样本、逐字匹配及成本估算的边界。

后续[第三轮Agent可靠性改进](docs/AGENT_RELIABILITY_ROUND3.md)增加用户原话任务清单、常见交付数量检查、同参文档生成凭据与中断恢复、限定数字/日期/否定一致性及来源冲突提示；免费离线36场景进入质量门禁，明确区分程序验证、脚本模型决策与真实模型质量。

[第四轮真实模型与反馈闭环](docs/AGENT_EXPERIENCE_ROUND4.md)补充20题真实模型实测、长通知分页修复、同错限次、执行状态提示，以及当前账号本地反馈和经手工确认的测试样例导出；保留完整运行失败与定向复测结果，不把多轮拼接成整体100%成功率。

[第五轮权限与部署自检](docs/OPERATIONS_DEPLOYMENT_ROUND5.md)补充浏览器会话撤销、共享写入提前鉴权、启动来源校验、本地证书握手预检与管理员只读就绪接口；已验证同机临时HTTPS及独立浏览器会话，保留跨物理电脑、系统信任和高可用尚未验证的边界。
