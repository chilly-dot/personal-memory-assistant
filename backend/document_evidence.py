"""Located extraction and verifiable citations. Never invent Word page numbers."""
import hashlib
import io
import json
import re
import posixpath
import zipfile
from xml.etree import ElementTree as ET

from . import file_resources


class EvidenceError(ValueError):
    """Static, actionable feedback; never echoes a user value or filesystem path."""
    code='EVIDENCE_INVALID'
    def __init__(self,field,hint):
        self.field=field;self.hint=hint
        super().__init__(hint)


def source_error(task, field, hint, *, citation_index=None, invalid_indexes=None):
    """Repair metadata contains IDs already returned to this task, never raw bad input."""
    error=EvidenceError(field,hint)
    identities=list(dict.fromkeys([*task.get('sources',{}), *task.get('memory_sources',{}),
                                  *task.get('evidence_sources',{}), *task.get('web_sources',{})]))
    error.available_source_ids=identities[:100]
    error.available_sources_truncated=len(identities)>100
    if citation_index is not None:error.citation_index=citation_index
    if invalid_indexes is not None:error.invalid_source_indexes=invalid_indexes
    return error


def extract(path):
    from .general_tools import read_bytes,decode_text,extract_document,TEXT_EXTENSIONS
    raw=read_bytes(path);suffix=path.suffix.lower();parts=[]
    def add(text,kind,label,**position):
        if text.strip(): parts.append((text,{'type':kind,'label':label,**position}))
    if suffix in ('.docx','.pptx','.xlsx','.xlsm'):
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if len(archive.infolist())>3000 or sum(m.file_size for m in archive.infolist())>100*1024*1024:
                raise ValueError('文档解压内容过大')
    if suffix=='.pdf':
        from pypdf import PdfReader
        reader=PdfReader(io.BytesIO(raw))
        for index,page in enumerate(reader.pages,1):
            add((page.extract_text() or '').strip(),'pdf_page',f'PDF第{index}页',page=index)
    elif suffix=='.docx':
        from docx import Document
        from docx.text.paragraph import Paragraph
        from docx.table import Table
        document=Document(io.BytesIO(raw));paragraph=table=0
        for child in document.element.body:
            if child.tag.endswith('}p'):
                paragraph+=1
                add(Paragraph(child,document).text,'paragraph',f'Word第{paragraph}段',paragraph=paragraph)
            elif child.tag.endswith('}tbl'):
                table+=1
                for row_index,row in enumerate(Table(child,document).rows,1):
                    add(' | '.join(c.text for c in row.cells),'table_row',f'Word表格{table}第{row_index}行',table=table,row=row_index)
    elif suffix=='.pptx':
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            members=archive.infolist()
            if len(members)>3000 or sum(m.file_size for m in members)>100*1024*1024:
                raise ValueError('文档解压内容过大')
            names=sorted((n for n in archive.namelist() if re.fullmatch(r'ppt/slides/slide\d+\.xml',n)),key=lambda n:int(re.search(r'slide(\d+)',n)[1]))
            # PowerPoint can reorder slides without renaming slideN.xml.
            if 'ppt/presentation.xml' in archive.namelist():
                def xml(name):
                    data=archive.read(name)
                    if b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper():raise ValueError('不支持的XML结构')
                    return ET.fromstring(data)
                rels={r.attrib['Id']:posixpath.normpath(r.attrib['Target'].lstrip('/') if r.attrib['Target'].startswith('/') else posixpath.join('ppt',r.attrib['Target'])) for r in xml('ppt/_rels/presentation.xml.rels') if r.attrib.get('TargetMode')!='External'}
                names=[rels[node.attrib['{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id']] for node in xml('ppt/presentation.xml').iter() if node.tag.endswith('}sldId')]
                if any(name not in archive.namelist() or not re.fullmatch(r'ppt/slides/slide\d+\.xml',name) for name in names):raise ValueError('幻灯片顺序关系无效')
            for number,name in enumerate(names,1):
                data=archive.read(name)
                if b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper():raise ValueError('不支持的XML结构')
                add('\n'.join(node.text or '' for node in ET.fromstring(data).iter() if node.tag.endswith('}t')),
                    'slide',f'PPT第{number}张',slide=number)
    elif suffix in TEXT_EXTENSIONS:
        text=decode_text(raw);segments=[];cursor=0
        for index,line in enumerate(text.splitlines(keepends=True),1):
            content=line.rstrip('\r\n')
            if content.strip():segments.append({'start':cursor,'end':cursor+len(content),'locator':{'type':'line','label':f'第{index}行','line':index}})
            cursor+=len(line)
        return {'text':text,'segments':segments,'sha256':hashlib.sha256(raw).hexdigest()}
    else:
        add(extract_document(path),'text','文档文字片段')
    segments=[];texts=[];cursor=0
    for text,locator in parts:
        if texts:cursor+=1
        segments.append({'start':cursor,'end':cursor+len(text),'locator':locator})
        texts.append(text);cursor+=len(text)
    return {'text':'\n'.join(texts),'segments':segments,'sha256':hashlib.sha256(raw).hexdigest()}


def window(document,offset,limit=8000):
    text=document['text'];end=min(len(text),offset+limit)
    overlaps=[s for s in document['segments'] if s['end']>offset and s['start']<end]
    if len(overlaps)>16 and all(s['locator']['type']=='line' for s in overlaps):
        size=(len(overlaps)+15)//16;groups=[]
        for start in range(0,len(overlaps),size):
            group=overlaps[start:start+size];first,last=group[0],group[-1]
            groups.append({'start':first['start'],'end':last['end'],'locator':{'type':'line_range','line':first['locator']['line'],
                           'end_line':last['locator']['line'],'label':f'第{first["locator"]["line"]}–{last["locator"]["line"]}行'}})
        overlaps=groups
    elif len(overlaps)>16:end=min(end,overlaps[15]['end']);overlaps=overlaps[:16]
    return {'text':text[offset:end],'offset':offset,'total_chars':len(text),
            'next_offset':end if end<len(text) else None,
            'locations':[{'start':max(s['start'],offset)-offset,'end':min(s['end'],end)-offset,'locator':s['locator']} for s in overlaps],
            'content_sha256':document['sha256'],'extraction_note':'位置来自文件结构；扫描件无OCR，Word不提供推测页码'}


def attach(task,resource,result):
    """Persist only text actually returned to the planner, in bounded segments."""
    from .memory.knowledge import add_source
    sources=task.setdefault('evidence_sources',{});evidence=[]
    for segment in result.get('locations',[]):
        start,end=segment['start'],segment['end'];text=result['text'][start:end]
        if not text.strip():continue
        absolute=result.get('offset',0)+start
        sid=f'doc:{resource["id"]}:{resource["version"]}:{result["content_sha256"][:12]}:{absolute}:{absolute+len(text)}'
        if sid not in sources and (len(sources)>=200 or sum(len(s['text']) for s in sources.values())+len(text)>1024*1024):
            result['evidence_budget_exhausted']=True;continue
        source={'source_id':sid,'resource_id':resource['id'],'version':resource['version'],'filename':resource['filename'],
                'content_sha256':result['content_sha256'],'text':text,'locator':segment['locator'],
                'kind':'attachment' if resource['kind']=='attachment' else 'file'}
        sources[sid]=source
        add_source(task,sid,text,**{k:v for k,v in source.items() if k not in ('text','source_id')})
        evidence.append({'source_id':sid,**segment})
    result['evidence']=evidence
    result.pop('locations',None)


def source(task,identity):
    return task.get('evidence_sources',{}).get(identity) or task.get('memory_sources',{}).get(identity) or task.get('sources',{}).get(identity)


def current_file(value):
    row=file_resources.get(value['resource_id'])
    if row['version']!=value['version'] or file_resources.status(row)!='available':
        raise EvidenceError('citations.source_id','引用文件已变化或不可访问，请重新读取')
    path=file_resources.resolve(row)
    from .general_tools import read_bytes
    if hashlib.sha256(read_bytes(path)).hexdigest()!=value['content_sha256']:
        raise EvidenceError('citations.source_id','引用文件内容已变化，请重新读取')
    return row,path


def build(task,items,message):
    validated=[];checked=set()
    clean=lambda text:re.sub(r'[\s*_`#]','',text)
    for position,item in enumerate(items):
        values=item.model_dump() if hasattr(item,'model_dump') else item
        identity=values['source_id'];quote=values['quote'].strip();claim=values.get('claim','').strip()
        original=source(task,identity)
        if not original:
            raise source_error(task,'citations','该引文来源尚未在本任务中读取；请重新检索，或移除没有已读来源支持的事实。引用必须使用当前任务已读来源ID。',citation_index=position)
        if not quote or quote not in original.get('text',''):
            raise source_error(task,'citations','引用原文未逐字匹配实际读取的来源，请使用真实source_id和原文片段',citation_index=position)
        if claim and clean(claim) not in clean(message):raise EvidenceError('citations.claim','引用关联的结论没有出现在回答中，请复制message中的对应语句')
        from .grounded_facts import contradiction
        consistency=contradiction(quote,claim,original.get('filename','')) if claim else {'status':'needs_review','issues':[],'review':['claim_not_provided']}
        if consistency['status']=='blocked':raise source_error(task,'citations.claim','回答中的直接数字、日期、单位或明确否定与引文不一致；请核对原文并修正回答，推算结果需明确标注计算依据',citation_index=position)
        # Upgrade a legacy whole-window source only when a unique located
        # segment proves its quote. Repeated quotes require an explicit ID.
        if not original.get('locator'):
            located=[s for s in task.get('evidence_sources',{}).values() if
                     (s.get('resource_id')==original.get('resource_id') or original.get('file_id') and
                      file_resources.get(s['resource_id']).get('locator')==original['file_id'])]
            matches=[s for s in located if quote in s['text']]
            if len(matches)==1:original=matches[0];identity=original['source_id']
            elif len(matches)>1:raise EvidenceError('citations.source_id','原文片段在多个位置出现，请使用evidence中具体位置的source_id')
            elif located:raise EvidenceError('citations.quote','引文跨越多个定位片段或没有可核验位置，请拆分引文并逐条引用evidence中的source_id')
        if original.get('resource_id') and original.get('content_sha256'):
            key=(original['resource_id'],original['version'])
            if key not in checked:current_file(original);checked.add(key)
        locator=original.get('locator') or {'type':'memory','label':'记忆原文' if identity in task.get('sources',{}) else '已读取的来源片段'}
        if locator.get('type')=='line_range':
            at=original['text'].find(quote);first=locator['line']+original['text'][:at].count('\n');last=first+quote.count('\n')
            locator={'type':'line' if first==last else 'line_range','line':first,'label':f'第{first}行' if first==last else f'第{first}–{last}行',**({'end_line':last} if first!=last else {})}
        cid=hashlib.sha256(json.dumps([identity,quote,claim],ensure_ascii=False).encode()).hexdigest()[:24]
        value={'id':cid,'source_id':identity,'quote':quote,'claim':claim,'filename':original.get('filename') or original.get('title') or '资料来源',
               'locator':locator,'resource_id':original.get('resource_id'),'version':original.get('version'),
               'verification':'file_version_and_quote' if original.get('content_sha256') else 'snapshot_quote','consistency':consistency}
        if not any(c['id']==cid for c in validated):validated.append(value)
    return validated


def detail(task,cid):
    citation=next((c for c in task.get('citations',[]) if c['id']==cid),None)
    if citation is None:raise ValueError('引用不存在或不属于当前对话')
    original=source(task,citation['source_id'])
    if not original:raise ValueError('原文记录不可用，请重新检索')
    status='recorded_snapshot';url=None
    if original.get('history_message_id'):
        from .conversation_history import read,HistoryRead
        try:
            current=read(HistoryRead(message_id=original['history_message_id'],offset=original.get('history_offset',0),limit=8000))
            status='history_current' if current['message_sha256']==original.get('message_sha256') else 'stale'
        except (KeyError,ValueError):status='stale'
    if citation.get('resource_id') and original.get('content_sha256'):
        try:
            row,path=current_file(original);status='current'
            if path.suffix.lower()=='.pdf' and citation['locator'].get('page'):
                url=f'/api/file-resources/{row["id"]}/preview?version={row["version"]}&sha256={original["content_sha256"]}#page={citation["locator"]["page"]}'
        except (ValueError,OSError):status='stale'
    text=original['text'];index=text.find(citation['quote'])
    return {**citation,'status':status,'before':text[max(0,index-350):index],
            'after':text[index+len(citation['quote']):index+len(citation['quote'])+350],
            'preview_url':url,'history_message_id':original.get('history_message_id'),'history_task_id':original.get('history_task_id'),
            'note':'历史对话按发言角色和记录时间定位；旧说法不代表当前事实，摘要不作为原话证据。' if original.get('history_message_id') else '逐字匹配原文不代表已经验证结论语义；Word定位按段落/表格而非页码'}
