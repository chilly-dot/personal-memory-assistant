# 统一工具接口与通用工具

主对话的 ReAct 模型从每轮原生 `tools` 清单发现能力，按名称、用途描述、参数 JSON Schema 和权限自主选择；工具执行结果或错误作为下一轮观察。已有记忆、待办、附件、资讯、简历、PPT、求职、面试、Skill 与新增通用工具共用 `ToolRegistry`，没有独立的关键词路由或第二套通用工具协议。

`backend/tool_registry.py` 的 `ToolSpec` 包含 `name`、`description`、`parameters`（Pydantic 参数模型，自动生成 JSON Schema）、`permission`、`handler`，以及可选的 `discoverable`。注册表同时负责模型清单、参数校验、权限判定、执行分发与界面目录。权限由程序按注册项判断，模型参数不能修改。

| 权限 | 行为 |
| --- | --- |
| `read` | 查询自动执行；网络请求仅匿名公开 GET |
| `memory` | `remember_fact` 核对真实用户/附件引用后自动写入长期记忆，可在设置关闭 |
| `confirm` | 文件、记忆、待办等修改，生成与导出均逐次确认 |
| `execute` | Python、PowerShell、Skill 脚本，展示内容后逐次确认 |

`commit_resume`、`generate_ppt` 也有统一定义，但 `discoverable=False`，只能通过既有素材取舍/大纲确认触发，防止模型直接跳过内容确认。`finish` 和 `request_input` 是同一清单中的控制工具。

当前共38项可发现工具；新增主动记忆见[动态执行与记忆](MEMORY_EVOLUTION.md)。通用能力：

| 工具 | 用途 |
| --- | --- |
| `web_search` | Bing RSS 免 Key 搜索，返回真实来源、摘要、获取时间；失败明确报告 |
| `read_webpage` | 提取公开 HTTP/HTTPS 文本，逐跳检查公开地址、限制大小、分段读取；不运行网页脚本 |
| `list_files` / `search_files` / `read_file` | 文件名通配符、递归、字面关键词及行号、分段文本读取 |
| `write_file` / `edit_file` | 新建/替换 UTF-8 文本，或精确片段替换；显示内容与差异后批准 |
| `copy_file` / `move_file` / `make_directory` | 单文件复制/移动、新建一级目录；不覆盖现有复制/移动目标 |
| `parse_document` | PDF、DOCX、XLSX/XLSM、PPTX、CSV 和文本；授权路径或当前账号附件 ID |
| `run_python` / `run_powershell` | 计算、数据处理、转换及系统命令；完整代码、命令、目录、单次时限先确认 |
| `date_calculate` | 当前时间、相对日期、月份、区间与工作日；默认 UTC+8 |

主对话点击「工具与目录」可以查看每项描述、权限及完整参数 Schema，并按行添加/移除本机绝对目录。目录授权在当前账号配置 `agent_tools.allowed_directories` 保存；模型没有新增授权的工具。默认当前源码项目目录及当前任务输出目录可用，真实路径通过 `tool_environment` 给模型。文件路径解析检查越界、链接跳转、应用内部数据、凭据及依赖目录；个人记忆/待办/附件仍走已有账号工具。

文件确认保存实际路径与原文件 SHA256、修改时间；批准时文件有变化、目录授权撤回或链接目标改变，会拒绝执行并要求模型重新读取与确认。写入使用临时文件加原子替换。新产物优先写入任务 `workspace`，提供账号隔离下载链接。

代码执行使用当前操作系统用户权限，**工作目录不是沙箱**，文件工具的目录限制不能隔离已批准的程序。只清除环境变量中的常见密钥名，不承诺阻止代码读取本机其他数据。`PSNMORY_WORKSPACE` 提供输出目录，`PSNMORY_INPUT_FILES` 为当前附件名称/路径 JSON。单次默认120秒、最多300秒，输出最多1MB，返回前32000字节；超限停止进程树。非零退出码和部分输出返回模型观察，重试仍需确认。ReAct 由模型自行停止，最大步数和总运行时限可在设置调整，达到上限暂停并保留进度。

公开网页读取支持文本，不能使用账号登录或解析依赖 JavaScript 的动态正文；搜索摘要不表示已读原文，搜索源的日期不等于已核实的发布时间。文档单文件最多20MB，Office 解压最多100MB/3000条目；没有 OCR，旧版 DOC/XLS/PPT 需转换。工作日默认周一到周五，可以传入休息日和补班日，未内置官方法定假期。

接口：`GET /api/conversation-agent/tools` 返回工具目录、权限说明与当前账号目录授权；`POST /api/conversation-agent/tool-directories` 仅由用户界面保存目录；`capabilities.version=5`。前端缓存 `tools1`。新增工具只需注册 `ToolSpec` 和处理函数，模型工具列表、权限和参数校验随注册更新，不再修改 Decision 的工具枚举。

验证覆盖 `backend/tests/test_general_tools.py`：注册/分发一致性、未知工具拒绝、账号目录隔离、越界和链接、确认前不写入、批准后观察、文件冲突、复制移动、文档真实解析、Python/PowerShell 真实子进程、非零退出与超时、来源及重定向检查、日期边界。模型选择使用合成工具调用测试，不消耗真实模型额度；免 Key 搜索另有真实联网冒烟。

开发测试必须先设置独立的绝对 `PM_DATA_DIR`、`PM_SKILLS_DIR` 再导入后端，避免旧 PPT 测试的环境路径与已导入运行路径不一致，也避免操作真实数据。安装包需要另行打包，本次只更新源码。

2026-10-15 验证：完整405项后端回归403通过、2项Windows符号链接权限跳过；最终统一注册扩展与权限分发调整后43项相关检查42通过、1项同类跳过。JS语法及git差异检查通过。隔离Edge浏览器验证注册、37项清单/Schema、目录授权保存、文件确认前不存在/确认后落盘并自动读取、Python确认后执行得到42、桌面及390px工具窗口；截图在忽略目录build/tools-*-qa.png。搜索及网页读取真实联网通过，使用验证IP连接并保留Host/TLS域名，重定向重新检查。测试未使用真实账号资料或付费模型，当前源码8000服务已重载。
