# 通知转待办：修复步骤、代码与执行方法

2026-10-24。本文对应本次工作区源码修改；尚未生成、安装或发布新的 Windows 安装包。

## 1. 原因与修复边界

安装版的对应任务在 2026-10-24 13:33—13:36 共调用模型9次，均停在校验阶段。原始输入520字符，未进入待办工具执行。旧记录只保存笼统的 Pydantic 校验提示，未保存具体字段，因此不能确认究竟是决策缺字段、标题超长还是日期格式错误。

当前仓库已支持原生 tools，旧安装版仍使用普通正文 JSON 决策。此次在当前源码上补齐字段反馈、待办草稿恢复和稳定写入标识；没有修改旧程序的安装目录或真实用户数据，也没有自动重放失败任务。

流程现在为：原文与任务记录 → 原生工具参数 → 校验 → 一次模型修正 → 仍无效则编辑草稿 → 用户确认并重新校验 → 原子写入 → 真实待办 ID。

## 2. 明确提取规则

文件：`backend/llm/prompts.py`，同时更新主 Agent 与兼容聊天的提示词。

- title最多180字符，notes最多2000字符，不能把通知原文当标题。
- notes保留活动时间、地点、报名链接、会议号、身份/校区条件与考勤要求。
- 活动开始时间不是报名截止时间。没有报名截止，due_at留空；用户明确要求按活动时间提醒时才使用该时间。
- 未知校区时保留条件，不能假定用户的校区。
- 每学期3次是累计要求，不生成3条同一场讲座，也不设置每周重复。

这是提取指导，不是程序已经验证了模型的语义理解。模型可能遗漏条件，仍需核对草稿。原始通知保存在任务input.text中，可回看/下载执行记录。

本通知的一种合适草稿：

```json
{
  "items": [{
    "title": "参加“智创江苏·数聚未来”AIGC专题讲座",
    "notes": "活动时间：2026-10-27 14:00，北京时间。南京专硕线下：九龙湖校区信息大楼一楼阶梯报告厅，26级限70人，需报名；无锡专硕线上，腾讯会议781-435-895。线上昵称改为学号+姓名，参会不少于活动时长90%。报名：https://docs.qq.com/form/page/DR05XdHpBdHV0T2hm 。课程要求仅适用专硕，每学期3次有效参会。报名截止未提供，校区待核对。",
    "due_at": null,
    "priority": "normal",
    "repeat": "none"
  }]
}
```

## 3. 返回字段级校验错误

新增`backend/tool_validation.py`。从Pydantic错误中提取路径、类型和修正提示，不回显input和异常上下文。

```python
for error in exc.errors(include_input=False, include_url=False):
    field = '.'.join(str(part) for part in error['loc'])
    kind = error['type']
    # 根据kind、字段路径和长度约束生成hint。
    errors.append({'field': field or '$', 'type': kind, 'hint': hint})
```

例如返回：

```json
{
  "code": "TOOL_ARGUMENT_INVALID",
  "tool": "create_todos",
  "errors": [{
    "field": "items.0.due_at",
    "type": "value_error",
    "hint": "使用有效的 YYYY-MM-DD 或 YYYY-MM-DDTHH:MM；没有明确日期则留空"
  }]
}
```

在`backend/conversation_agent.py`中，将反馈同时存入observations及对应tool调用结果；下一轮上下文包含todo_repair的原参数和错误，模型可据此修复。

## 4. 修复失败时保留可编辑草稿

主循环先将`decision`置为None，再解析工具决策。解析到可显示的待办参数时，保留原始字段值；不截断长标题、不猜日期。

```python
issue = validation_feedback(exc, decision.tool if decision else '')
observation(task, 'validation', issue)
close_tool_call(task, issue)
candidate = editable_todo_arguments(decision.tool, decision.arguments) if decision else None
if candidate is not None:
    task['todo_repair'] = {
        'tool': decision.tool, 'arguments': candidate, 'errors': issue['errors']
    }
    if task['consecutive_errors'] >= 2:
        task.update(status='waiting_approval', phase='waiting_approval', pending={
            'tool': decision.tool, 'arguments': candidate,
            'reason': '自动修正未通过，请编辑草稿后确认',
            'validation_errors': issue['errors'], 'requires_edit': True
        })
```

`frontend/components/conversation-agent.js`复用已有编辑表单，展示具体字段错误、原始通知及完整草稿。

`backend/api/conversation_agent.py`对所有待办确认重新校验；即使客户端未传arguments，也不能绕过草稿校验：

```python
pending = deepcopy(task['pending'])
pending['arguments'] = agent.TOOLS.validate(
    pending['tool'],
    payload.arguments if payload.arguments is not None else pending['arguments']
)
```

校验失败返回422，数据库保持原草稿；校验通过才交给既有审批执行流程。无法解析JSON、缺少整个items、超过12条或字段不是可编辑类型时，不会伪造草稿，仍返回明确失败并保留原请求。

## 5. 稳定写入，避免继续任务时重复创建

旧标识使用调用轮次，继续后calls改变，同样内容可能再次写入。现在基于同一任务ID和规范化内容生成键：

```python
def todo_creation_key(task, item):
    payload = json.dumps(item.model_dump(mode='json'), sort_keys=True,
                         ensure_ascii=False, separators=(',', ':'))
    digest = hashlib.sha256(payload.encode('utf-8')).hexdigest()
    return f'conversation-agent:{task["id"]}:todo:{digest}'
```

`backend/todos.py::TodoStore.create_many`增加可选item_source_ids，每项按内容匹配而非数组序号；仍一次原子落盘。批次换序、切换单条/批量工具、进程恢复后，相同任务与相同内容复用原ID，包括已完成记录。

不同任务或不同内容仍可创建新事项。该机制不进行模糊语义去重，也不追溯迁移旧版本按轮次写入的source_id。

创建结果返回真实todo_id/todo_ids与items。前端对单条、批量都展示保存凭据；后续模型总结失败也不会隐藏已落盘结果。

## 6. 区分输出截断与工具能力问题

`backend/llm/client.py`新增ModelOutputError：

```python
if choice.get('finish_reason') == 'length':
    raise ModelOutputError(
        'MODEL_OUTPUT_TRUNCATED',
        '模型输出达到上限而被截断；请缩短说明和参数，保留关键条件并返回完整结果'
    )
```

空choices/正文也有独立错误码。正常响应记录finish_reason与token用量，不在日志中输出模型正文。

`backend/api/settings.py`新增`POST /api/settings/test_tools`；设置页增加“测试工具调用”。请求一个无副作用的validate_todo工具，核对调用ID、函数名、标题与标准日期；只校验返回参数，绝不调用待办执行器。测试使用界面中当前填写的模型配置，会产生少量API用量。

该探针只验证一个简单工具的选择和参数，不保证模型能正确处理所有通知或全部工具。

`backend/todo_chat.py`另补充“存入/存为/保存/记录到待办”及对应否定表达，修复兼容聊天入口漏识别原句的问题。

能力接口升至version7，增加todo_field_errors、todo_repair_draft、todo_idempotency；前端脚本缓存改为todo1。应用发布版本仍为1.0.14，尚未生成新安装包。

## 7. 执行回归测试

在项目根目录运行以下PowerShell。使用临时数据与技能目录，避免测试触及真实账号。

```powershell
Set-Location 'C:\path\to\personal-memory-assitant'
@'
import logging, os, tempfile, unittest
from pathlib import Path
logging.disable(logging.CRITICAL)
with tempfile.TemporaryDirectory(prefix='pm-todo-regression-') as tmp:
    os.environ['PM_DATA_DIR'] = str(Path(tmp) / 'data')
    os.environ['PM_SKILLS_DIR'] = str(Path(tmp) / 'skills')
    names = [
        'backend.tests.test_todo_notice_reliability',
        'backend.tests.test_react_loop',
        'backend.tests.test_chat_tools',
        'backend.tests.test_todos',
        'backend.tests.test_conversation_agent',
        'backend.tests.test_model_transport',
    ]
    suite = unittest.defaultTestLoader.loadTestsFromNames(names)
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    raise SystemExit(not result.wasSuccessful())
'@ | & .\backend\.venv\Scripts\python.exe -
```

全量测试将suite赋值替换为：

```python
suite = unittest.defaultTestLoader.discover('backend/tests', top_level_dir='.')
```

本轮全量结果：436项，434通过、2项跳过。模型响应均为合成数据；新增测试覆盖日期修复、重复错误转草稿、完整原文保留、无效确认不写入、合法编辑后创建、换序/恢复后去重、后续模型失败仍保留凭据、否定意图、输出截断与工具能力探针。前端JS语法与git diff --check通过。

## 8. 源码启动和安装包交付

2026-10-24 更新：本修复已纳入 Windows 1.0.15，与开机自启、单窗口和升级退出交接一并构建；当前包为 `dist/installer/PersonalMemory-Setup-1.0.15.exe`，附 `.sha256`。冻结程序隔离检查与验证结果见[桌面生命周期](DESKTOP_LIFECYCLE.md)。以下保留独立源码调试与重新构建的方法。

使用未占用端口启动源码服务，不替换正在使用的旧安装版进程：

```powershell
Set-Location 'C:\path\to\personal-memory-assitant'
& .\backend\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8790
```

打开`http://127.0.0.1:8790/`，登录源码模式账号，在设置中配置模型，分别测试联通与工具调用，再粘贴原通知。源码账号与安装版账号的数据目录独立；此命令不迁移或共享安装版资料。

验收：看到待办草稿 → 核对校区条件/活动时间/链接 → 确认 → 待办页只有一条对应记录；重复继续不会产生相同内容的新记录。真实模型提取质量需要执行此步骤验收，本轮未调用真实付费模型。

以后重新构建时，在`backend/version.py`设置发布版本，再执行构建脚本：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\packaging\build.ps1
```

构建依赖见`docs/DEVELOPMENT.md`及脚本参数，包括打包Python环境、Node/npm、Inno Setup、LibreOffice与Poppler资源；构建脚本执行资源审计和隔离冻结验证。通过后产物位于`dist/installer/PersonalMemory-Setup-<新版本>.exe`。本机工具参数见桌面生命周期文档。
