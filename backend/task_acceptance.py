"""Deterministic delivery checks, distinct from model answer quality.

Checks do not retry a mutation and never upgrade a failed side effect to success.
They verify stored fields/file structure, not factual or aesthetic quality.
"""
import re
import posixpath
import time
import zipfile
from xml.etree import ElementTree as ET

from . import file_resources

OUTPUT_TOOLS = {'create_document','export_resume','generate_ppt','prepare_ppt',
                'write_file','edit_file','copy_file','move_file','run_script','run_python','run_powershell'}
TODO_TOOLS = {'create_todo','create_todos','update_todo','complete_todo','delete_todo'}


def requested(task):
    """Conservative checks for common explicit requests, not a language judge."""
    request=task.get('input',{}).get('text','')
    later=[m.get('content','') for m in task.get('messages',[])[1:] if m.get('role')=='user']
    if later and re.search(r'只(?:要|需要|做)',later[-1]): request=later[-1]
    if re.search(r'^\s*(?:请|帮我|能否|可以|给我|你能)?\s*(?:如何|怎么|解释|介绍|示例|说明如何|告诉我如何)',request): return set()
    request=re.sub(r'(?:不要|不需要|无需|不必|不用)[^，。；\n]*','',request)
    create=r'(?:生成|制作|导出|创建|新建|写成|整理成|保存|存入|存到|转成|设为).{0,24}'
    expected=set()
    for kind,word in [('docx',r'Word|docx'),('pptx',r'PPT|pptx|演示文稿'),('todo',r'待办|提醒')]:
        if re.search(create+'(?:'+word+')',request,re.I): expected.add(kind)
    if re.search(r'(?:查找|寻找|帮我找|给我找|搜索).{0,30}(?:文件|教材|PDF|docx)',request,re.I):
        expected.add('source_file')
    for message in later:
        for kind,word in [('docx',r'Word|docx'),('pptx',r'PPT|pptx|演示文稿'),('todo',r'待办|提醒'),('source_file',r'查找文件')]:
            if re.search(r'(?:取消|不要|不需要|不用).{0,12}(?:'+word+')',message,re.I): expected.discard(kind)
    return expected


def capture(task, tool, args, result):
    requirements = task.setdefault('delivery_requirements',{})
    errors = task.setdefault('delivery_errors',{})
    if isinstance(result,dict) and (result.get('error') or result.get('exit_code',0) != 0):
        if tool in OUTPUT_TOOLS | TODO_TOOLS:
            errors[tool] = '本次操作未成功，需核对实际结果'
        return
    errors.pop(tool,None)
    if tool == 'generate_ppt':
        errors.pop('prepare_ppt',None)
    if tool in TODO_TOOLS:
        from .todos import TodoInput,TodoItem,TodoStore
        def normalized(data):
            value=TodoInput.model_validate(data)
            predicted=TodoItem(**value.model_dump())
            TodoStore._enrich_new(predicted,value,ai=True)
            return {key:predicted.model_dump(mode='json')[key] for key in TodoInput.model_fields if key!='attachments'}
        if tool in ('create_todo','create_todos'):
            ids = result.get('todo_ids') or [result.get('todo_id')]
            inputs = args['items'] if tool == 'create_todos' else [args]
            if len(ids) != len(inputs) or any(not identity for identity in ids):
                errors[tool] = '缺少待办保存凭证'
            else:
                for identity, data in zip(ids,inputs):
                    expected = normalized(data)
                    if args.get('attach_current_files'):
                        expected['attachment_ids'] = sorted(a['file_id'] for a in task['input']['attachments'])
                    requirements['todo:'+identity] = {'kind':'todo','id':identity,'expected':expected,'action':'create'}
        else:
            identity = args['item_id']
            old = requirements.get('todo:'+identity,{}).get('expected',{})
            expected = ({**old,**{k:v for k,v in args.items() if k in {'title','notes','due_at','priority','repeat','priority_reason','time_points','alarm_enabled'} and (v is not None or k=='due_at')}}
                        if tool == 'update_todo' else {**old,'status':'completed'} if tool == 'complete_todo' else {})
            if tool=='update_todo' and expected.get('title'):
                if expected.get('priority_mode','auto')=='auto':expected['priority_reason']=args.get('priority_reason') or ''
                expected={**expected,**normalized(expected)}
            requirements['todo:'+identity] = {'kind':'deleted_todo' if tool == 'delete_todo' else 'todo','id':identity,'expected':expected,
                                              'action':requirements.get('todo:'+identity,{}).get('action','modify')}
    current = {}
    def visit(value):
        if isinstance(value,list):
            for item in value: visit(item)
        elif isinstance(value,dict):
            if value.get('resource_id') and value.get('file_match')!='excluded':
                current[value['resource_id']]=value.get('version')
            for key in ('outputs','items','attachments'): visit(value.get(key))
    visit(result)
    for identity in current:
        row = file_resources.get(identity)
        previous = requirements.get('file:'+identity,{})
        requirement = {'kind':'file','id':identity,'version':current[identity] or row['version'],
                       'generated':tool in OUTPUT_TOOLS or previous.get('generated',False),'filename':row['filename'],
                       'lookup':tool not in OUTPUT_TOOLS or previous.get('lookup',False)}
        if previous.get('title'): requirement['title'] = previous['title']
        if tool == 'create_document' and row['filename'] == result.get('name'):
            requirement['title'] = args['title']
        if row['kind']=='ppt':
            slides=(task.get('draft') or {}).get('outline',{}).get('slides',[])
            if slides: requirement['pages']=len(slides)
        requirements['file:'+identity] = requirement
    if tool in {'create_document','export_resume','generate_ppt'} and not current:
        errors[tool] = '没有找到可交付的原文件'
    if tool in ('list_files','search_files','search_saved_files'):
        task['file_search_performed'] = True


def file_structure(path, title='', pages=None):
    size = path.stat().st_size
    if size == 0:
        raise ValueError('生成文件为空')
    suffix = path.suffix.lower()
    if suffix in ('.docx','.pptx'):
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
            if len(members)>10000 or sum(m.file_size for m in members)>256*1024*1024:
                raise ValueError('文档结构超出验收限额，需人工检查')
            if '[Content_Types].xml' not in archive.namelist():
                raise ValueError('缺少文档类型信息')
            if archive.testzip() is not None:
                raise ValueError('文档中有损坏的文件内容')
            def xml(name):
                raw=archive.read(name)
                if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
                    raise ValueError('文档包含不支持的XML结构')
                return ET.fromstring(raw)
            main='word/document.xml' if suffix=='.docx' else 'ppt/presentation.xml'
            types=xml('[Content_Types].xml')
            if not any(node.get('PartName')=='/'+main for node in types):
                raise ValueError('文档缺少正文类型声明')
            relations=xml('_rels/.rels')
            if not any((node.get('Type') or '').endswith('/officeDocument') and node.get('Target','').lstrip('/')==main
                       and node.get('TargetMode')!='External' for node in relations):
                raise ValueError('文档缺少有效正文入口')
            for entry in archive.namelist():
                if not entry.endswith('.rels'): continue
                base=posixpath.dirname(posixpath.dirname(entry)) if entry!='_rels/.rels' else ''
                for relation in xml(entry):
                    if relation.get('TargetMode')=='External': continue
                    target=relation.get('Target','')
                    resolved=posixpath.normpath(target.lstrip('/') if target.startswith('/') else posixpath.join(base,target))
                    if resolved.startswith('../') or resolved not in archive.namelist():
                        raise ValueError('文档引用的内部内容缺失')
            names = ['word/document.xml'] if suffix == '.docx' else [n for n in archive.namelist() if re.fullmatch(r'ppt/slides/slide\d+\.xml',n)]
            if not names or (suffix == '.pptx' and 'ppt/presentation.xml' not in archive.namelist()):
                raise ValueError('文档没有有效正文或页面')
            if suffix=='.pptx' and pages is not None and len(names)!=pages:
                raise ValueError('PPT页面数量与确认的大纲不一致')
            texts = []
            for name in names:
                raw = archive.read(name)
                if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
                    raise ValueError('文档包含不支持的XML结构')
                root = ET.fromstring(raw)
                texts.extend(node.text or '' for node in root.iter() if node.tag.endswith('}t'))
            if suffix == '.docx' and (not ''.join(texts).strip() or title and title not in ''.join(texts)):
                raise ValueError('Word正文为空或缺少要求的标题')
        return '文档结构与正文检查通过'
    if suffix == '.pdf':
        import fitz
        with fitz.open(path) as document:
            if document.needs_pass or document.page_count < 1:
                raise ValueError('PDF无法打开或没有页面')
        return 'PDF可打开且包含页面'
    return '文件存在且非空'


def evaluate(task, *, answering=False):
    from .todos import todo_store
    checks = []
    for requirement in task.get('delivery_requirements',{}).values():
        check = {'kind':requirement['kind'],'id':requirement['id'],'passed':False}
        try:
            if requirement['kind'] in ('todo','deleted_todo'):
                item = todo_store.get(requirement['id'])
                check['label'] = item.title if item else '待办保存结果'
                if requirement['kind'] == 'deleted_todo':
                    if item is not None: raise ValueError('待办仍然存在')
                else:
                    if item is None: raise ValueError('未找到已保存的待办')
                    for key, value in requirement['expected'].items():
                        actual = sorted(a.file_id for a in item.attachments) if key == 'attachment_ids' else getattr(item,key)
                        if key=='time_points':actual=[p.model_dump(mode='json') for p in actual]
                        # Pre-alarm receipts used the default normal level, before automatic enrichment.
                        if key=='priority' and value=='normal' and 'priority_mode' not in requirement['expected'] and item.priority_mode=='auto':continue
                        if actual != value: raise ValueError('待办字段与执行要求不一致，请核对 '+key)
                check['message'] = '已核对实际保存状态和字段'
            else:
                row = file_resources.get(requirement['id'])
                check['label'] = row['filename']
                state = file_resources.status(row)
                if state != 'available' or row['version'] != requirement['version']:
                    raise ValueError('文件已变化、移动、删除或不可访问，请重新查找')
                path = file_resources.resolve(row)
                check['message'] = file_structure(path,requirement.get('title',''),requirement.get('pages')) if requirement['generated'] else '已核对原文件与当前下载版本'
            check['passed'] = True
        except (ValueError,OSError,zipfile.BadZipFile,KeyError,ET.ParseError,RuntimeError) as exc:
            check['message'] = str(exc)[:250]
        checks.append(check)
    checks.extend({'kind':'operation','label':tool,'passed':False,'message':message}
                  for tool,message in task.get('delivery_errors',{}).items())
    required=requested(task)
    existing=list(task.get('delivery_requirements',{}).values())
    for kind in required:
        from .task_plan import explicit_count,user_texts,QUANTITY
        texts=user_texts(task);text='\n'.join(texts)
        word={'todo':r'(?:待办|提醒)','docx':r'(?:Word|docx)','pptx':r'(?:PPT|pptx)','source_file':r'(?:原件|文件|教材|PDF)'}[kind]
        if len(texts)>1 and re.search(r'改为|改成|只要|只需|只需要',texts[-1]) and re.search(word,texts[-1],re.I):text=texts[-1]
        counts=[explicit_count(m.group()) for m in re.finditer(QUANTITY+word,text,re.I)]
        minimum=max(counts,default=1)
        matches=[r for r in existing if r['kind']=='todo' and r.get('action','create')=='create'] if kind=='todo' else [
            r for r in existing if r['kind']=='file' and (r.get('lookup') if kind=='source_file' else r.get('generated') and r['filename'].lower().endswith('.'+kind))]
        if len(matches)<minimum:
            checks.append({'kind':'requested','label':{'todo':'待办','docx':'Word文档','pptx':'PPT文件','source_file':'查找原文件'}[kind],
                           'passed':False,'message':f'要求至少{minimum}项，仅登记{len(matches)}项实际交付凭证'})
    from . import task_plan
    progress=task_plan.evaluate(task,checks,answering=answering)
    checks.extend({'kind':'plan','id':r['id'],'label':r['user_quote'],'passed':False,'message':'任务清单尚未取得足够的实际完成凭据'}
                  for r in progress['items'] if r['status']=='pending' and (r['kind']!='answer' or answering))
    failed = sum(not c['passed'] for c in checks)
    return {'version':1,'status':'needs_attention' if failed else 'passed' if checks else 'not_applicable',
            'checked_at':int(time.time()*1000),'passed':len(checks)-failed,'failed':failed,'checks':checks,'requested':sorted(required),
            'plan':progress,'scope':'任务清单、保存结果、下载版本与文档结构；不代表完整语义、排版或用户已下载的验收'}


def finish(task, message, outcome='answered'):
    result = evaluate(task,answering=True)
    task['acceptance'] = result
    # A failed operation may end with an honest explanation. It cannot be
    # presented as a successfully delivered artifact.
    claims_success = outcome == 'delivered' or outcome == 'answered' and bool(re.search(r'已(?:经)?(?:完成|创建|生成|保存|导出)',message))
    if result['failed'] and (claims_success or outcome=='answered' and (result['requested'] or task.get('task_plan'))):
        from .task_plan import WorkflowError
        raise WorkflowError('交付验收未通过，任务清单缺少结果或实际结果已失效；请完成剩余项，无法完成时用partial/blocked/not_found说明原因')
    request = task.get('input',{}).get('text','')
    explicit_delivery = bool(re.search(r'生成|制作|导出|创建|新建|保存|存入|存到|查找|寻找|帮我找|给我找',request) and
                             re.search(r'文件|文档|word|docx|ppt|待办|教材',request,re.I) and
                             not re.search(r'如何|怎么|解释|介绍|示例',request))
    if claims_success and explicit_delivery and result['status'] == 'not_applicable':
        task['acceptance']={**result,'status':'needs_attention','failed':1,
                            'checks':[{'passed':False,'message':'缺少可核对的交付记录，请先执行实际操作'}]}
        raise ValueError('缺少可核对的交付记录，请先执行实际操作')
    if outcome=='delivered' and result['status']=='not_applicable':
        result['status']='not_evaluated'
        result['scope']='当前工具尚未纳入自动交付验收，请核对实际结果'
    result['outcome'] = outcome
    return result
