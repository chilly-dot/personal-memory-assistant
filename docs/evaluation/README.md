# 本地评测产物

本目录用于保存本机生成的评测看板、逐题 CSV、嵌入缓存、截图和执行记录；生成产物不随源码提交，以避免上传本机路径、用户资料、外部服务响应或超大文件。

仓库保留可复现的评测程序、合成数据生成器、固定小规模回归集和文字报告：

- 程序：`backend/evaluation/`。
- 小规模回归：`scripts/evaluate_ai_controls.py`，对应 `qa/ai-quality-baseline.json`。
- 完整检查：`scripts/quality_gate.py`，所有运行数据使用独立临时目录。
- Agent可靠性：`scripts/evaluate_agent_reliability.py --check`，实际工具/存储与脚本决策，免费离线，不等于真实模型自主规划评测；说明见 `docs/AGENT_RELIABILITY_ROUND3.md`。
- 智能闹钟：`scripts/evaluate_todo_alarms.py --output build/alarm-new-run --check`，220条规则优先级、24个日期场景和1,000条调度数据；真实模型与免费评测分开统计，见 `docs/TODO_ALARM_EVALUATION.md`。
- 主动建议：`scripts/evaluate_proactive.py --output build/proactive-new-run --check`，120个免费场景；真实流程与模型调用分开统计，见 `docs/PROACTIVE_SUGGESTIONS_EVALUATION.md`。
- 排序与规模评测口径：`docs/RAG_RANKING_EVALUATION_V2_2026-10-25.md`。
- 优化实验与已知取舍：`docs/RAG_OPTIMIZATION_2026-10-26.md`。

历史报告里的 `docs/evaluation/...` 链接指向本地生成文件，不代表这些大文件已经上传到仓库。任何真实模型评测均应使用独立测试数据，并提前设置调用预算；固定合成基准成绩不等于线上业务成功率。
