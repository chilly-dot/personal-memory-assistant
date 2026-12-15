"""OpenAI SSE assembly. Partial output is display-only, never a tool decision."""
import json

def message_prefix(arguments):
    # Decode only a top-level message string; tolerate a final split escape/code point.
    depth=0;start=None;escaped=False;i=0
    while i<len(arguments):
        c=arguments[i]
        if c=='"':
            begin=i;i+=1;escaped=False
            while i<len(arguments):
                if arguments[i]=='"' and not escaped:break
                if arguments[i]=='\\' and not escaped:escaped=True
                else:escaped=False
                i+=1
            if i>=len(arguments):return ''
            token=arguments[begin:i+1];j=i+1
            while j<len(arguments) and arguments[j].isspace():j+=1
            if depth==1 and token=='"message"' and j<len(arguments) and arguments[j]==':':
                j+=1
                while j<len(arguments) and arguments[j].isspace():j+=1
                if j>=len(arguments) or arguments[j]!='"':return ''
                end=j+1;escape=False
                while end<len(arguments):
                    if arguments[end]=='"' and not escape:break
                    if arguments[end]=='\\' and not escape:escape=True
                    else:escape=False
                    end+=1
                raw=arguments[j+1:end]
                for trim in range(min(7,len(raw)+1)):
                    try:
                        value=json.loads('"'+(raw[:-trim] if trim else raw)+'"')
                        return value[:-1] if value and 0xD800<=ord(value[-1])<=0xDFFF else value
                    except ValueError:pass
                return ''
        elif c in '{[':depth+=1
        elif c in '}]':depth-=1
        i+=1
    return ''

class Assembly:
    def __init__(self):
        self.content='';self.reasoning='';self.calls={};self.finish=None;self.usage=None
    def add(self,chunk):
        if chunk.get('usage'):self.usage=chunk['usage']
        for choice in chunk.get('choices',[]):
            if choice.get('index',0)!=0:continue
            delta=choice.get('delta') or {}
            self.content+=delta.get('content') or '';self.reasoning+=delta.get('reasoning_content') or ''
            if choice.get('finish_reason'):self.finish=choice['finish_reason']
            for part in delta.get('tool_calls') or []:
                call=self.calls.setdefault(part['index'],{'id':'','type':'function','function':{'name':'','arguments':''}})
                call['id']+=part.get('id') or ''
                for key in ('name','arguments'):call['function'][key]+=(part.get('function') or {}).get(key) or ''
    def preview(self):
        call=self.calls.get(0,{}).get('function',{})
        return message_prefix(call.get('arguments','')) if len(self.calls)==1 and call.get('name') in ('finish','request_input') else ''
    def result(self):
        if not self.finish:raise RuntimeError('模型流在完整结束标记前断开，未执行本轮工具')
        return {'choices':[{'finish_reason':self.finish,'message':{'content':self.content,'reasoning_content':self.reasoning,'tool_calls':list(self.calls.values())}}],'usage':self.usage or {}}
