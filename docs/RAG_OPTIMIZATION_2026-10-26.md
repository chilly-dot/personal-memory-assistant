# RAG优化与独立复测（2026-10-26）

本轮实际修改生产检索，共5个生产文件；模型、数据格式及既有记忆保持兼容，不需要重新入库。原V2报告、缓存和原始结果保持不变。没有重建安装包，也没有修改正在安装使用的软件或真实个人资料。

## 核心结论

万条高干扰新确认集（语义200正40负、历史96正24负，正例宏平均）中，语义Recall@5由67.75%提升到92.75%，历史58.33%提升到96.61%；无答案非空率分别100%→0/40和75%→1/24。它们是固定合成基准的结果，不是生产成功率。

旧低干扰语义Recall@5仍从90.94%降到83.52%，说明更严格的范围筛选与混合排序存在召回取舍；旧高干扰则从25.65%升到83.87%。确认集高干扰本地P95语义5.53→24.61ms，历史235.51→13.28ms。本轮是有可量化收益和剩余退步的源码改进，尚未重新生成安装包。

## 实现

1. 语义检索采用固定128条向量候选与128条BM25关键词候选的联合池，使用相对关键词分数、排名融合、加权词项覆盖和很小的重要度权重排序；扩大候选池而不是只在TopK内重排。
2. 身份、参与状态与时间范围进行保守筛选：明确他人、非实际经历及已失效偏好不会作为当前本人事实；询问朋友、计划或历史时采用相应范围，混合正反陈述保留。规则仅使用原文和已有业务元数据，不读取测试标签、synthetic、family、difficulty。
3. 历史对话建立账户内存倒排索引，写入、更新、删除、清空及替换数据后失效；后续查询复用分词、词频与证据特征，避免每题重扫分词。
4. 类别补全只用于明确聚合问题，并经过同一身份/时间/主题检查；工具coverage改为scope_filtered_category，避免宣称未经验证的整类完整性。
5. 长资料采用可追溯原文摘录，保留开头、结尾和相关中间段落，标明省略；不改写事实、不改变磁盘原文。

## 实验隔离与口径

- 开发360题用于调试和参数选择，第一轮另冻结新增360题（语义240、历史对话120）作为prospective复测；这批题经过首轮反馈后，最终只作为新增回归对照。
- 首轮未通过回归门槛：旧基准万条低干扰语义Recall@5从90.94%降至60.70%，正例空返回率25%。该失败未删除，见round1-rejected.csv、round1-policy-frozen.json和raw/round1-*。修正覆盖分母被陌生说明文字支配的问题，并处理无需文字匹配的普通类别列举。
- 修正前再建立全新confirmation360题，更换实体、数量及噪声种子，增加独立说明文字；中间版本曾计算该套数据但没有查看排序及指标；最终生产代码在查看确认结果前冻结，并以optimized-release重新全量执行。该套在1,000与10,000条、两种干扰下全量比较两版。它仍共享合成设计，不称第三方盲测。
- 第二轮旧题万条低干扰语义Recall@5仍仅76.95%，因此又按旧回归用例修正历史偏好有效期：截至日期按区间判断并测试月份边界；向量候选也先筛掉明确不符范围的资料，增加词项与前5向量共同支持时的保留规则（覆盖≥0.04）。保留第二轮结果round2-rejected.csv，确认集未用于这些诊断。
- 原600题和新增360题均在100/1,000/5,000/10,000条、低/高两种干扰下测试；开发集不并入测试均值。原600题此前已公开分析，因此只能作为回归对照，不能再称全新盲测。
- 原基准baseline质量复用完整V2原始记录，优化版使用相同资料与缓存向量；新增题的baseline使用本轮改动前源码快照重新执行，与优化版共享完全相同向量。正式排序使用真实服务缓存，不用随机向量。
- 报告P/R/Hit/MRR@K/NDCG@K，K=1/3/5/10/20/50；保留等级≥1与仅等级2两种口径、相关数量分组、Precision理论上限。MRR@50不称作无截断MRR，固定候选池外未作全库排名保证。
- 正例按题宏平均，无答案题单独报非空返回率；正例空返回率只表示直接返回空，不能代替所有错答/漏召回。
- 聚类bootstrap1000次，时间偏好变体按同一偏好聚类；其余按事实锚点。聚合题仍与别题共享事实，区间仅反映固定合成基准内部波动。
- 开发集扫描覆盖阈值0.08/0.10/0.14/0.18、语义补救0.70/0.78/0.85，目标为四个记忆/干扰单元等权的NDCG@5−0.5×负例非空率−0.25×正例空返回率；并列选择较保守补救阈值，整改后最终0.14与0.85；短查询覆盖下限0.18。各轮网格及冻结记录均保留；前5向量与最低0.04覆盖的共同支持条件为固定工程规则，没有通过确认集选参。
- 新资料预检修正了重名同期经历和长文主体丢失，发生在新题任何排序之前；开发集随后修正否定句与长文长度惩罚。弃用文本可能仍留在嵌入缓存，正式语料按冻结文件确定。

## 万条资料：生产检索K=5

|题集|记忆|干扰|版本|P@5|R@5|Hit@5|MRR@5|NDCG@5|
|---|---|---|---|---:|---:|---:|---:|---:|
|旧600题|语义|low|baseline|34.31%|90.94%|96.88%|0.7472|0.7432|
|旧600题|语义|low|optimized|32.75%|83.52%|90.31%|0.7761|0.7000|
|旧600题|语义|high|baseline|15.06%|25.65%|35.00%|0.3105|0.2528|
|旧600题|语义|high|optimized|33.38%|83.87%|90.00%|0.7649|0.7040|
|旧600题|历史对话|low|baseline|22.50%|90.62%|100.00%|0.9062|0.8624|
|旧600题|历史对话|low|optimized|25.00%|93.75%|100.00%|0.8750|0.8701|
|旧600题|历史对话|high|baseline|14.75%|61.88%|71.25%|0.7000|0.6286|
|旧600题|历史对话|high|optimized|25.00%|93.75%|100.00%|0.8438|0.8471|
|新增回归360题|语义|low|baseline|22.30%|99.25%|99.50%|0.8379|0.8697|
|新增回归360题|语义|low|optimized|21.90%|97.25%|97.50%|0.9712|0.9638|
|新增回归360题|语义|high|baseline|16.80%|72.25%|73.00%|0.6241|0.6387|
|新增回归360题|语义|high|optimized|19.40%|90.75%|97.00%|0.8967|0.8669|
|新增回归360题|历史对话|low|baseline|30.00%|100.00%|100.00%|1.0000|1.0000|
|新增回归360题|历史对话|low|optimized|30.00%|100.00%|100.00%|1.0000|1.0000|
|新增回归360题|历史对话|high|baseline|25.00%|81.25%|87.50%|0.8750|0.8266|
|新增回归360题|历史对话|high|optimized|27.50%|96.88%|100.00%|1.0000|0.9790|
|新确认360题|语义|low|baseline|22.40%|99.50%|99.50%|0.8567|0.8852|
|新确认360题|语义|low|optimized|22.00%|97.50%|97.50%|0.9712|0.9647|
|新确认360题|语义|high|baseline|15.50%|67.75%|70.50%|0.6096|0.6094|
|新确认360题|语义|high|optimized|20.20%|92.75%|97.00%|0.9208|0.8956|
|新确认360题|历史对话|low|baseline|30.00%|100.00%|100.00%|1.0000|1.0000|
|新确认360题|历史对话|low|optimized|30.00%|100.00%|100.00%|1.0000|1.0000|
|新确认360题|历史对话|high|baseline|16.67%|58.33%|62.50%|0.6250|0.5959|
|新确认360题|历史对话|high|optimized|27.29%|96.61%|100.00%|1.0000|0.9770|

## 规模变化：高干扰Recall@5

|题集|记忆|版本|100条|1000条|5000条|10000条|
|---|---|---|---:|---:|---:|---:|
|original|semantic|baseline|90.94%|49.95%|27.99%|25.65%|
|original|semantic|optimized|88.84%|83.79%|83.87%|83.87%|
|original|episodic|baseline|93.75%|70.31%|61.88%|61.88%|
|original|episodic|optimized|96.88%|93.75%|93.75%|93.75%|
|prospective|semantic|baseline|99.25%|84.25%|74.25%|72.25%|
|prospective|semantic|optimized|96.75%|96.25%|90.75%|90.75%|
|prospective|episodic|baseline|100.00%|81.25%|81.25%|81.25%|
|prospective|episodic|optimized|100.00%|100.00%|98.96%|96.88%|
|confirmation|semantic|baseline|—|78.25%|—|67.75%|
|confirmation|semantic|optimized|—|97.75%|—|92.75%|
|confirmation|episodic|baseline|—|58.33%|—|58.33%|
|confirmation|episodic|optimized|—|97.14%|—|96.61%|

## 无答案与误拒：万条高干扰K=5

|题集|记忆|版本|无答案非空率|正例空返回率|
|---|---|---|---:|---:|
|original|semantic|baseline|100.00%|0.00%|
|original|semantic|optimized|30.00%|0.00%|
|original|episodic|baseline|100.00%|0.00%|
|original|episodic|optimized|20.00%|0.00%|
|prospective|semantic|baseline|100.00%|0.00%|
|prospective|semantic|optimized|0.00%|0.00%|
|prospective|episodic|baseline|75.00%|0.00%|
|prospective|episodic|optimized|4.17%|0.00%|
|confirmation|semantic|baseline|100.00%|0.00%|
|confirmation|semantic|optimized|0.00%|0.00%|
|confirmation|episodic|baseline|75.00%|0.00%|
|confirmation|episodic|optimized|4.17%|0.00%|

## 同题本地延迟

|题集|记忆|干扰|版本|条数|题数|P50 ms|P95 ms|
|---|---|---|---|---:|---:|---:|---:|
|confirmation|episodic|high|baseline|10000|120|188.75|235.51|
|confirmation|episodic|low|baseline|10000|120|147.43|189.84|
|confirmation|semantic|high|baseline|10000|240|4.96|5.53|
|confirmation|semantic|low|baseline|10000|240|4.90|5.58|
|confirmation|episodic|high|optimized|10000|120|8.01|13.28|
|confirmation|episodic|low|optimized|10000|120|0.68|0.92|
|confirmation|semantic|high|optimized|10000|240|17.86|24.61|
|confirmation|semantic|low|optimized|10000|240|17.88|19.33|
|original|episodic|high|baseline|10000|40|267.29|333.52|
|original|episodic|low|baseline|10000|40|230.51|266.90|
|original|semantic|high|baseline|10000|40|6.28|7.07|
|original|semantic|low|baseline|10000|40|6.60|7.14|
|original|episodic|high|optimized|10000|40|11.05|17.57|
|original|episodic|low|optimized|10000|40|3.85|4.90|
|original|semantic|high|optimized|10000|40|16.00|28.37|
|original|semantic|low|optimized|10000|40|19.03|21.96|
|prospective|episodic|high|baseline|10000|120|195.06|244.83|
|prospective|episodic|low|baseline|10000|120|148.94|193.94|
|prospective|semantic|high|baseline|10000|240|5.25|5.86|
|prospective|semantic|low|baseline|10000|240|4.98|5.71|
|prospective|episodic|high|optimized|10000|120|7.36|12.21|
|prospective|episodic|low|optimized|10000|120|0.71|0.90|
|prospective|semantic|high|optimized|10000|240|17.62|22.25|
|prospective|semantic|low|optimized|10000|240|18.01|19.45|

原基准耗时在同日重新执行改动前快照，每单元40道按原题序等距抽取的问题；优化版耗时只取这相同40题。新增集两版均全量测量。每题测一次，索引预热、每个K清空排序缓存，不含网络嵌入、回答生成及并发压力；不能把本地P95称为端到端响应时间。首次索引构建时间另保存在原始done清单，不混入热检索分布。

## 最终上下文：万条高干扰

|题集|记忆|版本|路径|资料Recall|证据组Recall|自动足以回答率|平均资料数|
|---|---|---|---|---:|---:|---:|---:|
|confirmation|episodic|baseline|legacy_prompt|58.33%|58.33%|50.00%|4.0|
|confirmation|semantic|baseline|legacy_prompt|68.00%|68.00%|65.00%|12.7|
|confirmation|semantic|baseline|tool_context|69.50%|69.50%|66.50%|12.0|
|confirmation|episodic|optimized|legacy_prompt|96.61%|96.61%|87.50%|3.5|
|confirmation|semantic|optimized|legacy_prompt|97.00%|97.00%|97.00%|4.7|
|confirmation|semantic|optimized|tool_context|100.00%|100.00%|100.00%|10.2|
|original|episodic|baseline|legacy_prompt|61.88%|61.88%|58.75%|4.0|
|original|semantic|baseline|legacy_prompt|55.35%|55.00%|50.94%|316.4|
|original|semantic|baseline|tool_context|32.40%|31.51%|28.44%|19.7|
|original|episodic|optimized|legacy_prompt|93.75%|93.75%|87.50%|3.7|
|original|semantic|optimized|legacy_prompt|91.32%|88.57%|86.25%|6.7|
|original|semantic|optimized|tool_context|90.81%|88.18%|86.25%|7.7|
|prospective|episodic|baseline|legacy_prompt|81.25%|81.25%|75.00%|4.0|
|prospective|semantic|baseline|legacy_prompt|71.75%|71.75%|71.50%|12.7|
|prospective|semantic|baseline|tool_context|73.50%|73.50%|73.00%|12.0|
|prospective|episodic|optimized|legacy_prompt|96.88%|96.88%|87.50%|3.4|
|prospective|semantic|optimized|legacy_prompt|97.00%|97.00%|97.00%|4.8|
|prospective|semantic|optimized|tool_context|100.00%|100.00%|100.00%|10.6|

## 退步项与限制

- 生产K=5的规模/干扰/题集单元中，Recall或NDCG下降的单元数：12；详见paired-deltas.csv，未删除退步和失败样例。
- confirmation/semantic/low/1000：Recall差-2.00个百分点，NDCG差+0.0820。
- confirmation/semantic/low/10000：Recall差-2.00个百分点，NDCG差+0.0796。
- original/semantic/high/100：Recall差-2.10个百分点，NDCG差+0.0451。
- original/semantic/low/100：Recall差-2.10个百分点，NDCG差+0.0451。
- original/semantic/low/1000：Recall差-3.09个百分点，NDCG差-0.0179。
- original/semantic/low/5000：Recall差-7.07个百分点，NDCG差-0.0393。
- original/semantic/low/10000：Recall差-7.42个百分点，NDCG差-0.0431。
- prospective/semantic/high/100：Recall差-2.50个百分点，NDCG差+0.0920。
- prospective/semantic/low/100：Recall差-2.50个百分点，NDCG差+0.0920。
- prospective/semantic/low/1000：Recall差-2.00个百分点，NDCG差+0.0939。
- prospective/semantic/low/5000：Recall差-2.00个百分点，NDCG差+0.0941。
- prospective/semantic/low/10000：Recall差-2.00个百分点，NDCG差+0.0941。
- 受控模板资料和规则标注不代表真实个人记忆分布；两套新题虽有不同实体与措辞，仍由同一设计者生成，不是第三方自然流量或独立人工盲标。负例类型和主题数量有限。
- 身份、否定和时间处理为保守规则，复杂引述、多人物同文及没有明确日期的资料仍可能判断错误；未知元数据不强行过滤，也不按最近时间覆盖所有历史。
- 加权覆盖及语义补救阈值来自固定开发集，不是概率校准，也不保证任意模型同一阈值适用。高相似向量但词面完全不同的资料仍可能漏掉。
- 固定候选池使TopK稳定，但全库复杂聚合仍依赖范围补全和分页；scope_filtered_category是规则筛选后的候选集合，不是人工确认的完整答案。
- 自动上下文充分率检查正确证据及字段是否保留，不测模型最终生成、Faithfulness或拒答行为；人工复核字段留空。
- 批量嵌入沿用V2已披露的数值差异限制；旧报告的6项严格批量/逐条一致性失败保持失败，本轮没有宣称修复服务端数值差异。
- 本轮热检索耗时不覆盖首次索引构建、持久化写入放大和并发账户压力；内存索引增加运行内存，重启后重建，不迁移磁盘格式。

## 验证

完整后端单元测试508项：506通过、2项Windows符号链接权限跳过，0失败、0错误，耗时51.69秒；日志见[evaluation/rag-optimization-v3/final-full-tests.log](evaluation/rag-optimization-v3/final-full-tests.log)。最终原题、新回归及确认集均要求生产源码哈希从开始到结束一致。看板另做离线交互与窄屏检查。

## 文件与复现

- [离线对比看板](evaluation/rag-optimization-v3/dashboard.html)、[完整结果JSON](evaluation/rag-optimization-v3/comparison.json)
- [逐题指标](evaluation/rag-optimization-v3/query-metrics.csv)、[按题型](evaluation/rag-optimization-v3/by-kind.csv)、[按相关条数](evaluation/rag-optimization-v3/by-required-count.csv)、[成对差值及区间](evaluation/rag-optimization-v3/paired-deltas.csv)
- [上下文复核表](evaluation/rag-optimization-v3/query-context-review.csv)、[无答案](evaluation/rag-optimization-v3/negatives.csv)、[延迟](evaluation/rag-optimization-v3/latency.csv)、[失败样例](evaluation/rag-optimization-v3/failures.csv)
- [冻结策略](evaluation/rag-optimization-v3/frozen-policy.json)、[开发集网格](evaluation/rag-optimization-v3/development-calibration-final.json)、[首轮失败结果](evaluation/rag-optimization-v3/round1-rejected.csv)、[代码差异](evaluation/rag-optimization-v3/code-changes.diff)。raw目录包含原始评测、新增语料、首轮失败及改动前源码压缩副本。

```powershell
backend/.venv/Scripts/python.exe -m backend.evaluation.optimization_benchmark embed
backend/.venv/Scripts/python.exe -m backend.evaluation.optimization_calibration
backend/.venv/Scripts/python.exe -m backend.evaluation.optimization_benchmark run --variant optimized-release --split original
backend/.venv/Scripts/python.exe -m backend.evaluation.optimization_benchmark run --variant optimized-release --split prospective
backend/.venv/Scripts/python.exe -m backend.evaluation.optimization_benchmark run --variant baseline --split prospective --source-root "build/rag-optimization-v3/baseline-source"
backend/.venv/Scripts/python.exe -m backend.evaluation.optimization_benchmark run --variant baseline-timing --split original --source-root "build/rag-optimization-v3/baseline-source" --sample 40 --timing-only
backend/.venv/Scripts/python.exe -m backend.evaluation.optimization_benchmark run --variant optimized-release --split confirmation --scales 1000,10000
backend/.venv/Scripts/python.exe -m backend.evaluation.optimization_benchmark run --variant baseline --split confirmation --scales 1000,10000 --source-root "build/rag-optimization-v3/baseline-source"
backend/.venv/Scripts/python.exe -m backend.evaluation.optimization_report
```

复现需原向量缓存；更换源码/资料或评测器版本必须采用新的variant或独立目录，不能覆盖冻结基线。baseline/prospective使用的早期评测器哈希已保存在原frozen.json；当前评测器新增确认集支持后，若重跑baseline命令应把variant换为baseline-replay，否则冻结检查会拒绝覆盖。参考：[Microsoft混合检索与排名融合](https://learn.microsoft.com/en-us/azure/search/hybrid-search-ranking)；本项目实现包含额外相对词项分数与覆盖权重，不称为纯RRF算法。

## 导出与界面核验

40个最终测试单元及133个当前生产文件通过哈希核对，364800行指标与30400行上下文核验通过；详情见[integrity-audit.json](evaluation/rag-optimization-v3/integrity-audit.json)。看板36组筛选组合、空结果搜索、确认集规模限制、深色模式及390px无横向页面溢出检查通过；界面截图和browser-checks.json保留在同目录。

[字段说明](evaluation/rag-optimization-v3/DATA_DICTIONARY.md) · [逐题CSV压缩下载](evaluation/rag-optimization-v3/query-metrics.csv.gz) · [上下文CSV压缩下载](evaluation/rag-optimization-v3/query-context-review.csv.gz)。
