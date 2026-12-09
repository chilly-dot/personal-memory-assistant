# 跨环境排序稳定性修复

本次处理团队跨语言本地 E5 检索的第一名波动。沿用同一份校验通过的 `intfloat/multilingual-e5-small` 量化权重，将矩阵运算转换为浮点计算；没有训练或调用付费模型。个人记忆向量检索和用户数据格式不变。

## 两层原因与失败记录

旧版将最多 32 个片段混批编码。动态 INT8 激活量化范围取决于输入张量，混批也会改变 padding；资料顺序及缓存状态改变同批成员，使同一条资料的向量发生变化。仅固定随机种子或排序键不能解决。[ONNX 动态量化定义](https://onnx.ai/onnx/operators/onnx__DynamicQuantizeLinear.html)。

修改前同机离线诊断：516 条合成资料、16 道干扰题，正序 Hit@1 为 87.50%，倒序 75.00%，随机顺序 81.25%；三种场景 Recall@8 都为 100%。只开启 x64 精度选项仍出现相同波动。

第一阶段逐片段编码消除了同机顺序、ID、缓存与线程变化造成的换位，但未通过跨 CPU 验收。Intel 本机和 AMD Family 26 云端仍有一道题第一名不同，部分后续名次也不同，见 [失败的完整门禁](https://github.com/dulucode/personal-memory-assitant/actions/runs/44976569492)。另一次 AMD Family 25 诊断的优化图向量却与 Intel 一致，说明不能凭一次 CI 通过就宣称任意环境可复现。关闭图优化也没有可靠消除差异。

实际证据支持两层问题：批次依赖，以及动态量化计算路径对 CPU 的敏感性。ORT 确定性开关或 `session.x64quantprecision=1` 本身不能提供跨 CPU 排序保证。[ORT 量化限制](https://onnxruntime.ai/docs/performance/model-optimizations/quantization.html)、[确定性计算接口](https://onnxruntime.ai/docs/api/python/api_summary.html)。失败结果保留，没有通过修改 gold 或放宽排序门槛将其算作通过。

## 最终代码方案

- 策略升级为 `team-local-e5-portable-v3`，保留每片段独立推理、padding、窗口和有界版本缓存。
- 显式准备模型时，将固定源图的 72 个权重投影和 24 个注意力矩阵改为 FP32 运算，移除动态激活量化。量化权重按原零点和缩放系数离线反量化，三个固定嵌入表保留原量化格式；这不等于恢复训练前的完整 FP32 检查点。
- 原始文件和转换产物均有固定 SHA256；转换先校验来源、检查图结构，再核验目标字节，成功后原子替换。检索时只加载已准备的文件，不下载、不转换，不依赖 ONNX 准备工具包。
- ORT 固定 CPU provider、扩展级图优化及确定性计算；相似度用 float64 归约并保留六位。不同内容同分先按内容 SHA256，再按 ID 排序，避免随机数据库 ID 决定谁在前。
- 编码策略进入缓存键。原生产入口仍重新核验当前成员权限、空间和文档版本，缓存不授予访问权限。

运行图从 118,346,824 字节增至 181,722,111 字节；保留原始来源文件后，两份图合计约 300 MB，另有原本的 tokenizer。此方案有磁盘、内存及计算代价；耗时以同机前后报告为准，不宣称所有场景提速。

## 稳定性与正确率分别验收

两个固定集合：原有双语集 1,012 条资料 / 24 题，干扰集 516 条 / 16 题。六种场景分别新建会话并随机分配资料 ID：正序、倒序、打乱、预热三分之一缓存、淘汰缓存、重启后改单线程。每题比较完整前八名，单个环境共 240 次检索；不是只比较平均命中率。

浮点方案本机六种场景的结果：

| 数据集 | 第一名命中率 | Recall@8 | 前八名换位 |
|---|---:|---:|---:|
| 原有双语 24 题 | 100% | 100% | 0 |
| 高相似干扰 16 题 | 81.25% | 100% | 0 |

干扰集仍错在 `challenge-q-10`（交通补助与餐补）、`challenge-q-12`、`challenge-q-13`（复核与初检）。稳定性不等于正确性，不能把旧版偶然出现的 87.5% 当作稳定质量。本轮未重新调用模型评测全文 Faithfulness。

主评测另有已知退步：`s-1`（南方小组值守补贴）从第 1 名降至第 2 名。与上一版本 CI 的逐题对照覆盖四种规模、两种干扰、六个 K；该题 K≥3 的召回不变，但 MRR 从 1 降至 0.5、NDCG 从 1 降至约 0.631。门槛通过不能代替逐题披露，不应称为“所有质量指标无回归”。完整对照保留在 `build/team-rank-stability/full-rag-comparison.json`。

## 自动检查与复现

```powershell
python -m pip install -r backend/requirements-semantic.txt
python scripts/prepare_team_semantic.py
python scripts/evaluate_team_rank_stability.py --output build/team-rank-stability/replay --check
python scripts/evaluate_team_cross_language.py --output build/team-rank-stability/original --check
python scripts/evaluate_team_cross_language.py --challenge --output build/team-rank-stability/challenge --check
python scripts/quality_gate.py
```

准备阶段仅下载并校验既有公开文件，转换在本地进行；随后的评测阻止网络连接，只使用合成资料。排序重放不写用户数据库，生产入口评测使用 `build/` 中的临时独立账号与数据库。已有原始文件时无需重新下载。

`qa/team-rank-stability-baseline.json` 冻结新浮点图的两套逐题前八名指纹；这是计算精度方案变更后的显式新基线，旧 INT8 失败记录仍保留。原有双语质量阈值保持不变，干扰集恢复 Hit@1≥81.25%，Recall@8 和证据要求维持 100%。

完整质量门禁与额外的 Windows 2022、Windows 2025、Ubuntu 24.04 检查使用同一排序基线；后者还输出图优化诊断向量。报告记录 CPU、系统、依赖、模型校验值、编码参数、逐题顺序、分数和窗口。不得遇到 CI 不一致就自动重写预期指纹。

原始诊断、浮点校准及最终门禁分别位于 `build/rank-stability-diagnosis.json`、`build/team-rank-stability/portable-replay/`、`build/quality/`；这些生成产物不随源码提交。验收仅证明实际运行过的环境和固定开发集合，不保证全部硬件的逐位数值等价，也不代表盲测、线上容量或所有资料都能正确排序。
