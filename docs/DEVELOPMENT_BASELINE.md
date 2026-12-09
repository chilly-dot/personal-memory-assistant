# 当前开发基线与改进验证

日期：2026-12-04；基于提交 `d306c1b`、程序 1.0.27 的本地源码改进，未重新制作安装器。

## 优先打磨的产品流程

先围绕“导入文件 → 核对草稿 → 保存记忆 → 检索 → 创建关联待办 → 查看原件与截止时间”做持续验收。求职、PPT 和团队功能保留，后续按实际使用频率决定投入顺序。

该链路的 HTTP/真实存储回归在 `backend/tests/test_core_journey.py`：使用合成资料和模拟模型，验证导入、入库、关键词检索、待办附件、原件字节、切换账号后的访问隔离及重新登录后的数据。它不是自主规划质量或完整浏览器体验评测。

同时修复文件存档页面的附件字段映射：服务端返回 `attachments`，旧界面预览/提交使用 `_attachments`，导致确认入库时原件关联被空数组覆盖。现在预览和提交都保留真实附件；前端回归检查实际提交请求中的文件ID。

## 当前数据与执行结构

个人记忆、分类和待办存入各账号的 `core.sqlite3`；`persistence/jsonl_store.py` 保留旧接口但调用事务存储。旧 JSONL/JSON 只作为有校验与备份的迁移输入。向量文件是派生索引，任务和用量等有独立数据库。主对话使用工具注册表及 ReAct 循环，兼容 `/api/chat` 是另一条保留路径。

本轮不改为多进程：内存中的账号服务、任务与缓存仍有单进程假设。扩大并发前，应先用真实负载确定延迟、内存和锁等待瓶颈，再设计缓存一致性与任务队列。

## 环境和可重复检查

要求 Python 3.11+、Node/npm；CI 的 Python 3.13、Node 24 可作为开发参照。

```powershell
# 在仓库根目录；指定已安装的兼容解释器，不修改系统 Python
./scripts/setup-dev.ps1 -Python C:/path/to/python.exe
.venv/Scripts/python.exe scripts/check_local.py
# 较慢：全部后端回归，再运行相同前端、简历和 HTTP 检查
.venv/Scripts/python.exe scripts/check_local.py --full-backend
```

准备脚本安装后端、简历和 PPT 依赖；构建简历后复制 `resume-app/dist` 到实际服务目录 `frontend/resume`，避免只构建却仍收到 503。已有依赖可执行 `./scripts/setup-dev.ps1 -SkipInstall`。

检查脚本创建新的隔离目录，不使用个人账号与数据；输出独立报告和分项日志。末尾启动临时回环 HTTP 服务，验证健康接口、首页、导入模块和简历入口，并退出该进程。它不修改系统信任或防火墙，也不验证跨物理电脑访问。

完整发布门禁没有删减：仍需可选模型、桌面构建/渲染工具和浏览器等，按 README 运行 `scripts/quality_gate.py`。本地开发检查通过不能称为发布验证通过。

## OCR 修复与费用边界

- OCR 现在遵守视觉配置中的“复用文字模型凭据”，视觉模型名仍独立；明确配置的服务地址与密钥不会再与 embedding 服务交叉拼接。
- 旧用户没有填写视觉地址/密钥且未启用复用时，继续兼容 embedding 平台和旧视觉默认型号。配置不完整时跳过识别，保留原件。
- 按实际图片格式发送 MIME，图片损坏时不发请求；OCR 走统一模型传输、用量账本及诊断，日志不输出上游异常正文。
- 同一次文件存档 HTTP 请求共享预算；已有 Agent 预算不重置。预算停止时保留原件和文件名草稿，返回警告，不额外调用文字模型；界面保留已生成草稿并停止继续上传所选余下文件。
- 预算是任务/HTTP 批次范围，不是全账号每日总额。浏览器普通多文件导入逐文件发请求；遇到预算警告才停止后续请求。
- 图片 token 在发送前不能可靠估计；开启费用上限而缺少可靠估价时，统一控制会阻止请求。没有服务商 usage 时保留估计/未知费用，不虚报零费用。此轮未新增图片专用价格表。

单张合成 JPEG 的真实识别评测可使用 `scripts/evaluate_ocr.py`；不加 `--live` 只记录计划。真实调用必须显式提供本机配置文件、预算、账本和新输出路径。与其他评测共享同一账本及相同上限，才能合并限制整轮开支；命令示例：

```powershell
.venv/Scripts/python.exe scripts/evaluate_ocr.py --live --settings-file build/local-model-settings.json --ledger build/live-validation-budget.sqlite3 --budget-cny 8 --output build/ocr-live-new.json
```

DeepSeek 提取请求关闭思考模式，避免有限输出预算被推理内容占满；视觉与文字评测均按官方2026-12-04核对的高峰输入2元/百万token、输出8元/百万token作保守估算，实际账单可能更低。

## 语义质量复核

已有真实任务评测的 `success`、`facts_correct` 和 `evidence_located` 主要检查业务、关键词和来源定位。本轮新增独立人工语义复核：

```powershell
.venv/Scripts/python.exe scripts/review_semantics.py --report build/my-evaluation/report.json --output build/my-review.json
# 人工打开固定合成原件，填写 reviews 中的 reviewer、reason、ratings
.venv/Scripts/python.exe scripts/review_semantics.py --report build/my-evaluation/report.json --review build/my-review.json --output build/my-review-summary.json
```

输入报告由 `scripts/evaluate_workflows.py` 使用默认固定题集生成；兼容非付费 planned-only 报告。默认题集外的专项报告不可混入。输出文件必须为新文件，不覆盖旧证据。

三个维度分别是结论被来源支持、用户要求覆盖完整、人物/项目/年份/否定/条件范围正确；标签只能为 `pass/fail/unknown`。部分标注仍算未完成复核。自动程序成绩不会代填标签；非 unknown 标签必须填写复核人与理由；未执行任务不能被评为通过或失败。

题集、答案、证据和状态有指纹约束，修改原报告或复核表证据会被拒绝。摘要同时给出复核覆盖率、已复核题通过率和全部计划题的确认通过比例，失败与未执行任务不从计划分母消失。这是人工复核工具，不是盲审、独立外部标注或已经完成的真实模型质量成绩。

## 团队部署下一步

先在服务电脑按 `team_server --check` 和 `scripts/team_doctor.py` 做只读配置/证书/存储检查。再用另一台物理电脑核对证书指纹、登录、检索、下载、撤权和会话撤销；记录服务地址、网络环境、版本与结果，不把本机回环检查算成跨电脑成功。

跨电脑实测需要第二台设备和可用网络；并发、高可用与长期运行仍须后续实验。本轮补齐可重复本地检查与验收步骤，没有把部署边界改写成已解决。

## 本轮实际验证记录

所有模型任务使用合成资料。2026-12-04 的最终开发检查见本机 `build/local-check/1796390670086294200/report.json`：74项核心后端回归、29项前端回归、简历输出与4项流式工作进程检查、简历类型检查/构建以及临时真实HTTP服务检查通过。该报告不是完整发布门禁。

较早源码快照曾运行全部979项后端回归：970通过、8条件跳过、1个过期证书夹具错误，原日志保留在 `build/local-check/1796389679847393700/backend.log`。已定位为本机OpenSSL 1.1不自动提供原证书的Subject Key Identifier，修复夹具中可选的Authority Key Identifier后，严格的过期错误码10检查及最终核心回归通过。未把专项复测拼接为“最终源码981项全部重跑通过”。

真实 `deepseek-flash` 首次完整14题为13项符合预期，资料未说明题在引文修正中连续失败；原报告保留在 `build/live-workflows-full/report.json`。定向复现有一次自行成功，说明该问题具有模型波动，不能只按一次成功判断已解决。随后增加明确的按读取范围回答未知、修正message与claim的指导及离线恢复回归，最终完整14题全部符合预设行为，见 `build/live-workflows-final/report.json`；其中扫描件题按预期等待用户补充文字，并非14题都交付了答案或文件。小样本、非盲审、关键词和程序验收边界仍然适用。

最终OCR实测见 `build/live-ocr-final.json` 与同名JPEG：生产请求未经评测器改写，正确抽取合成项目名、金额和截止日期并保留原件。早期OCR评测器有一次热重载顺序错误，未发送请求；失败报告同样保留。单张图片不代表普遍OCR准确率。

本轮所有真实探针、失败、定向复测、两次完整集及OCR共用8元账本 `build/live-validation-budget.sqlite3`：88次实际请求，按官方高峰价保守估算合计 **1.920028元**，没有未确定用量；不是服务商实际账单。密钥仅DPAPI加密保存在忽略目录，816个受跟踪或待提交源码文件检查未发现该明文密钥。

最终真实报告已生成独立语义复核表 `build/live-workflows-final/semantic-review.json`，标签保留unknown，没有把程序通过率伪装为人工语义审核成绩。生成物、账本、凭据和日志均不提交；此次未生成新安装器、推送仓库或部署局域网服务。
