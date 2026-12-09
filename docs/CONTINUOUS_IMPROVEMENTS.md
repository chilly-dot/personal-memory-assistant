# 后续改进与验收

本轮补齐真实本地模型、个人记忆检索验证、分类汇总、时间状态与引用纠错、客户端部署检查和回归报告。没有改动真实个人数据、推送代码或安装桌面新版。

## 本地检索

设置 → 模型 API → Embedding → 运行方式，可选“本地CPU模型（E5，实验）”。默认仍为远程接口/关键词回退，不自动改变用户已有设置。

```powershell
./scripts/setup-dev.ps1 -LocalSemantic
# 已有基础依赖时也可分开准备：
.venv/Scripts/python.exe -m pip install -r backend/requirements-semantic.txt
.venv/Scripts/python.exe scripts/prepare_team_semantic.py
```

准备阶段显式下载固定版本文件并核对SHA256；推理不下载、不调用付费Embedding接口。复用团队检索的multilingual-e5-small、便携ONNX图与锁；查询加`query:`前缀，正文分窗口编码、平均并归一化。单条上限60000字符，超长保留原文并回退关键词。`PM_TEAM_SEMANTIC=off`也会禁用共享本地模型。

先选本地方式并点击“测试联通”，确认实际加载/推理，再保存并按每批最多10条补建索引。缺模型或依赖时显示关键词回退。模型/编码策略有独立指纹，不混用远程旧向量，也不使用保留的远程密钥；OCR不会误用这些凭据。

仅检索编码在本机执行。AI对话仍使用文字模型，检索正文可能作为上下文发送给文字模型，不能宣称整个AI助手完全离线。

## 真实模型证据

固定49条合成记录、50题，其中40题有标注答案、10题无答案；走生产个人记忆写入、补建、检索入口，实际运行E5。检索评测禁止远程调用。以下为分类别名修复后的同版本两种模式对照。

| 指标 | 关键词 | 本地E5候选召回 |
|---|---:|---:|
| 有答案题 Hit@8 | 27/40（67.5%） | 39/40（97.5%） |
| 有答案题平均 Recall@8 | 62.9% | 93.3% |
| 有答案题 Hit@1 | 20/40（50%） | 23/40（57.5%） |
| 跨语言题 Hit@8 | 0/4 | 4/4 |
| 无答案题返回空候选 | 8/10 | 0/10 |

初次实验沿用远程模型绝对余弦阈值，跨语言4题均漏检，保留在`build/continuous/semantic-baseline/report.json`。改为本地E5独立、最多16条向量候选参与排序，保留关键词通道和人物/时间/合并过滤。`build/continuous/semantic-live/report.json`记录早期65%对95%的对照，后续分类别名修复后的对照在`build/continuous/semantic-verified/report.json`；失败和中间实验都保留。

相近候选不代表原文包含所问事实。首批5题记录在`semantic-live/`；最终固定10题增加语言能力、技能证书汇总、教育与个人信息汇总、当前学籍/在职状态。最终生产Agent报告为`build/continuous/semantic-final-acceptance/report.json`：10/10完成。Codex逐文复核为同目录`source-review.json`：9题确认通过，1题保留unknown。unknown题正确回答了当前学籍未知，但附带“当时在校”的推断与学制举例，不计为整题事实均已确认。复核非盲审、非独立外部评测；10/10是执行完成率，不能当作回答准确率。

全部实验沿用`build/continuous-improvements-budget.sqlite3`，上限8元。包括失败在内共95次DeepSeek Flash请求，保守估算2.494144元，无未知用量；按2026-12-05复核的[官方高峰单价](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)估算，并非账单。本地实验费用为0。已见标签的小样本、首条命中率57.5%、仍有1题漏检均是当前限制，不能宣称97.5%的最终回答准确率。

后续专项如实保留两类失败：把入学时间推断为目前在读，以及引用校验失败导致没有最终答复。已为主对话及兼容问答补充时间状态约束；日期空格误拦及来源纠错也已修复。所有轮次索引为`build/continuous/acceptance-history.json`，共41次重复合成任务尝试，38次完成、3次执行失败；完成中还包含已发现语义问题或未完整确认的结果。它们不是41个独立样本，也不是38个全部正确答案。单次复现成功和最终完成不删除先前失败。

分类汇总现在识别“教育背景/教育经历”“技能和证书/技能与证书”，补取对应类别；具体学校或主题仍参与筛选。日期校验识别`2024年9月`与`2024-09`、`2024 年`与`2024年`等价，仍拒绝不同月份、凭空补日及错误数字；不会把`1 2`拼成`12`。检索结果明确提供`source_id`。错误反馈指出从0开始的无效引用位置及本任务已读来源ID（最多100项，超出有截断标记），仍要求逐字匹配引文；没有读过的来源不能直接引用。

```powershell
.venv/Scripts/python.exe scripts/evaluate_personal_semantic.py --output build/my-personal-semantic
```

输出必须为新目录。真实问答显式加`--live-answers --settings-file <本机加密设置路径>`，默认不调用付费模型；重跑沿用同一`--ledger`，不能重置8元上限。

## 客户端与回归

另一台电脑只需Python标准库、`team_doctor.py`和核对过指纹的公开证书，无需服务端数据库、私钥或模型密钥：

```powershell
python team_doctor.py --client-only --url https://192.168.1.10:8443 --cert server.crt --output client-check-new.json
```

检查证书/主机名、健康响应、匿名访问401。输出SHA256与目标类型，但`physical_remote_verified`始终为false，IP地址不证明物理第二台电脑。客户端检查不登录、不改系统信任/防火墙，拒绝覆盖输出；原有服务端`--data-dir`检查保留。

`scripts/check_https.py --output build/my-https-check.json`用临时证书和合成账号启动真实应用，仅监听回环，验证匿名拒绝、认证访问和Secure Cookie。报告明确会写入独立合成数据；已加入开发检查。

```powershell
.venv/Scripts/python.exe scripts/check_local.py --full-backend
.venv/Scripts/python.exe scripts/check_local.py --verify-existing build/local-check/<运行号>/report.json
```

报告绑定源码/模型指纹；独立步骤失败/超时后继续，保留日志；构建失败则HTTP资源检查标记跳过。缺项、跳过、未完成、失败、源码变化均不能通过。源码扫描在进入目录前排除依赖/生成物，避免遍历整个`node_modules`。

收尾曾出现HTTP服务30秒内未就绪，整份报告如实failed。现已保留HTTP服务日志和失败详情，并将有界就绪等待调整为90秒；进程退出仍立即失败，资源访问仍须实际通过。相同应用源码的独立复测耗时55.94秒，不能当作性能SLA。全量应用回归后仅调整了检查脚本及其测试，后续开发检查单独留有新指纹，不覆盖旧报告；应用代码未变化的逐文件证据也保留在`build/continuous/`。

最终回归见[持续改进清单](IMPROVEMENT_TRACKER.md)：应用全量后端1024项中1022通过、2条件跳过；仅修正检查器后，最终135项核心、前端35项、构建和真实HTTP/HTTPS全部通过，并经`--verify-existing`确认当前源码匹配。完整发布仍须另跑`quality_gate.py`；开发检查、固定合成问答和同机HTTPS不能替代发布门禁、第二台物理电脑或长期负载实验。原始证据仅存在本机忽略的`build/`，不提交用户资料/密钥。
