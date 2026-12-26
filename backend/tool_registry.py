"""One contract for discovery, validation, permission checks and dispatch."""
from dataclasses import dataclass
from typing import Awaitable, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field


class EmptyInput(BaseModel):
    model_config = ConfigDict(extra='forbid')


class CitationInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    source_id: str = Field(min_length=1,max_length=300,description='真实读取结果evidence中的source_id，不能猜测或编造')
    quote: str = Field(min_length=1,max_length=1600,description='从该source_id对应原文逐字摘录，保留原文措辞，不改写')
    claim: str = Field(min_length=1,max_length=1000,description='从message逐字复制这条引文支持的回答语句；程序核对直接数字和日期，完整支持关系仍需审阅')


class ReplyInput(BaseModel):
    message: str = Field(min_length=1, max_length=5000)
    outcome: Literal['answered','delivered','not_found','blocked','partial'] = Field(default='answered',
        description='实际业务结果；delivered须有真实可验收的文件或保存凭证，未交付时如实选择其他状态')
    source_ids: list[str] = Field(default_factory=list, max_length=50,
        description='答复引用的完整source_id或已获取URL；文件ID、resource_id、文件名都不是source_id；citations已填时可留空')
    citations: list[CitationInput] = Field(default_factory=list,max_length=20,description='回答文件中的事实时附上结论与逐字引文，优先使用解析结果evidence中的定位来源ID')
    file_ids: list[str] = Field(default_factory=list,max_length=20,description='本次最终交付的真实resource_id；只能选择实际检索结果，不能用文件名或编造ID，系统会补上受权限保护的下载链接')


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: type[BaseModel]
    permission: Literal['read', 'confirm', 'execute', 'memory']
    handler: Callable[[dict, dict], Awaitable[object]]
    discoverable: bool = True

    def manifest(self):
        return {'name': self.name, 'description': self.description,
                'parameters': self.parameters.model_json_schema(), 'permission': self.permission,
                'discoverable': self.discoverable}


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec):
        if spec.name in self._tools:
            raise ValueError('工具名称重复：' + spec.name)
        if spec.permission not in ('read', 'confirm', 'execute', 'memory') or not spec.description.strip():
            raise ValueError('工具定义缺少描述或权限等级')
        self._tools[spec.name] = spec

    def get(self, name):
        if name not in self._tools:
            raise ValueError('未注册的工具：' + name)
        return self._tools[name]

    def catalog(self, *, internal=False):
        return [s.manifest() for s in self._tools.values() if internal or s.discoverable]

    def validate(self, name, arguments):
        return self.get(name).parameters.model_validate(arguments).model_dump(mode='json')

    def needs_approval(self, name):
        return self.get(name).permission in ('confirm', 'execute')

    def native_tools(self):
        result = []
        for spec in self._tools.values():
            if not spec.discoverable:
                continue
            schema = spec.parameters.model_json_schema()
            schema.setdefault('properties', {})['action_summary'] = {
                'type': 'string', 'description': '向用户说明本次行动的一句话，不包含内部思维过程'}
            schema['required'] = [*schema.get('required', []), 'action_summary']
            permission = {'read': '只读，自动执行', 'confirm': '修改或生成，逐次确认',
                          'execute': '本机代码执行，逐次确认', 'memory':'有来源的长期记忆，自动保存'}[spec.permission]
            result.append({'type': 'function', 'function': {'name': spec.name,
                'description': spec.description + '【权限：' + permission + '】', 'parameters': schema}})
        return result

    async def dispatch(self, task, name, arguments):
        # Approval is enforced by the runner before reaching this method.
        from . import server_mode
        server_mode.tool_allowed(task, name)
        if server_mode.enabled() and self.get(name).permission == 'execute':
            server_mode.local_only()
        return await self.get(name).handler(task, arguments)
