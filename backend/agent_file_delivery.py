"""Turn verified tool discoveries into account/task-bound downloadable files."""
from uuid import uuid4

from . import general_tools
from .api.attachments import find_file, download_name
from . import file_resources

FILE_TOOLS = {'list_files', 'search_files', 'read_file', 'parse_document',
              'read_attachment', 'read_image', 'search_memory', 'search_knowledge', 'list_todos','search_saved_files'}
OUTPUT_TOOLS = {'create_document','write_file','edit_file','copy_file','move_file',
                'run_script','run_python','run_powershell','generate_ppt','prepare_ppt','export_resume'}


def enrich(task, tool, arguments, result):
    if tool not in FILE_TOOLS | OUTPUT_TOOLS:
        return result
    discovered = task.setdefault('file_results', {})
    issued = task.setdefault('discovered_files', {})

    def publish(node, path, url, resource):
        generated=tool in OUTPUT_TOOLS
        proof={}
        if not generated and (tool=='search_saved_files' or file_lookup_requested(task)):
            if tool=='search_saved_files' and node.get('match_verified'):
                proof={key:node[key] for key in ('match_verified','match_reasons','thumbnail','captured_at','description') if key in node}
            else:
                from .file_search import criteria,match
                matched=match(resource,criteria({},task.get('input',{}).get('text','')))
                if matched is None:
                    node['file_match']='excluded'
                    return
                proof={key:matched[key] for key in ('match_verified','match_reasons','thumbnail','captured_at','description') if key in matched}
        value = {'filename': resource['filename'], 'size': path.stat().st_size, 'download': url}
        value.update(proof,generated_output=generated)
        value.update(resource_id=resource['id'], version=resource['version'],
                     resource_download=f'/api/file-resources/{resource["id"]}/download?version={resource["version"]}')
        node.update(value)
        if node.get('analysis_status') and not file_lookup_requested(task):
            value['image_read_only'] = True
        if len(discovered) < 500 or url in discovered:
            discovered[url] = value

    def visit(node):
        if isinstance(node, list):
            for value in node:
                visit(value)
        elif isinstance(node, dict):
            # Recurse only through known file-bearing structures, never arbitrary
            # text/URLs supplied by web pages or documents.
            for key in ('items', 'attachments', 'outputs'):
                visit(node.get(key))
            try:
                resource_id = node.get('resource_id')
                if resource_id and not node.get('file_id'):
                    resource = file_resources.get(resource_id)
                    if node.get('version') and node['version'] != resource['version']:
                        return
                    if file_resources.status(resource) == 'available':
                        path = file_resources.resolve(resource)
                        publish(node,path,file_resources.public(resource)['download'],resource)
                        node['filename'] = resource['filename']
                        if node.get('download') in discovered:
                            discovered[node['download']]['filename'] = resource['filename']
                    return
                identity = node.get('file_id')
                if isinstance(identity, str):
                    path = find_file(identity)
                    if path is not None:
                        resource = file_resources.register_attachment(identity)
                        publish(node, path, f'/api/attachments/{identity}', resource)
                        node['filename'] = download_name(identity, path)
                        if node.get('download') in discovered:
                            discovered[node['download']]['filename'] = node['filename']
                    return
                raw = node.get('path')
                if tool in OUTPUT_TOOLS and isinstance(node.get('name'),str) and node.get('download'):
                    raw = str(general_tools.workspace(task)/node['name'])
                if tool not in {'list_files', 'search_files', 'read_file', 'parse_document'} | OUTPUT_TOOLS or not isinstance(raw, str):
                    return
                path = general_tools.safe_path(raw, task)
                if not path.is_file():
                    return
                state = {'path': str(path), 'size': path.stat().st_size, 'mtime_ns': path.stat().st_mtime_ns}
                token = next((key for key, value in issued.items() if value == state), None)
                if token is None:
                    if len(issued) >= 500:
                        return
                    token = uuid4().hex
                    issued[token] = state
                resource = file_resources.register_path(task,path)
                publish(node, path, f'/api/conversation-agent/tasks/{task["id"]}/discovered-files/{token}',resource)
            except (OSError, ValueError):
                # Missing, revoked or inaccessible files must not become links.
                return

    if tool == 'parse_document' and isinstance(result, dict):
        if arguments.get('file_id'):
            result['file_id'] = arguments['file_id']
        elif arguments.get('path'):
            result['path'] = arguments['path']
    visit(result)
    if isinstance(result,dict) and not result.get('error'):
        if tool in ('generate_ppt','prepare_ppt') and result.get('ppt_id'):
            from .api import ppt
            path = ppt._pres_dir(result['ppt_id'])/'deck.pptx'
            if path.is_file():
                title=ppt._read_json(path.parent/'meta.json').get('title') or (task.get('draft') or {}).get('outline',{}).get('title')
                resource=file_resources.register('ppt',result['ppt_id'],path,ppt._ppt_download_name(title))
                publish(result,path,result['download'],resource)
        elif tool == 'export_resume' and result.get('download'):
            from .conversation_agent import artifact_dir
            name = 'resume.'+arguments['format']
            path = artifact_dir(task)/name
            if path.is_file():
                publish(result,path,result['download'],file_resources.register('resume',task['id']+'/'+name,path))
    return result


def file_lookup_requested(task):
    import re
    request=task.get('input',{}).get('text','')
    return bool(re.search(r'找|检索|搜索|下载|发给我|发我|调出|我想看|我要|给我.*(?:照片|文件)',request) and
                re.search(r'文件|照片|图片|截图|合照|毕业照|文档|资料|附件|简历|证书|pdf|docx|xlsx|ppt',request,re.I))


def finalize_reply(task,message,outcome='answered',selected=None):
    """Only actual, current, authorized originals become answer-body links."""
    import re
    requested=set(selected or [])
    values={}
    for value in task.get('file_results',{}).values():
        identity=value.get('resource_id')
        if not identity or requested and identity not in requested:
            continue
        if value.get('image_read_only') and not requested:
            continue
        if file_lookup_requested(task) and not value.get('generated_output') and not value.get('match_verified'):
            continue
        try:
            row=file_resources.get(identity)
            if row['version']!=value.get('version') or file_resources.status(row)!='available':continue
            values[identity]={**value,**file_resources.public(row)}
        except (ValueError,OSError):continue
    if requested-set(values):
        from .document_evidence import EvidenceError
        raise EvidenceError('file_ids','最终选择包含未找到、不匹配或已失效的文件。交付原件请重新检索并使用真实resource_id；仅看图或保存记忆请留空file_ids，不重复写入。')
    if outcome in ('not_found','blocked'):values={}
    if requested or file_lookup_requested(task) or task.get('last_file_search'):
        task['file_results']={url:item for url,item in task.get('file_results',{}).items()
                              if item.get('resource_id') in values or item.get('generated_output')}
    allowed={value['download'] for value in values.values()}
    allowed.update(value['thumbnail'] for value in values.values() if value.get('thumbnail'))
    # Model prose cannot invent account-local download/thumbnail addresses.
    message=re.sub(r'/api/(?:file-resources|attachments|conversation-agent)/[^\s)<>]+',
                   lambda m:m[0] if m[0] in allowed else '（文件链接未核实，请重新检索）',message)
    if not values:return message
    def label(text):
        return re.sub(r'[\[\]<>`\\]', '_',str(text)).replace('\n',' ').replace('\r',' ')
    lines=[]
    for value in list(values.values())[:20]:
        url=value['download']
        name=label(value['filename'])
        lines.append(f'- [{name}（下载原文件）]({url})')
        if value.get('match_reasons'):
            lines.append('  匹配依据：'+label('；'.join(value['match_reasons']))[:500])
        if value.get('thumbnail'):
            lines.append(f'  ![{name}缩略图]({value["thumbnail"]})')
    return message.rstrip()+'\n\n找到的原文件：\n\n'+'\n'.join(lines)
