"""Turn verified tool discoveries into account/task-bound downloadable files."""
from uuid import uuid4

from . import general_tools
from .api.attachments import find_file, download_name
from . import file_resources

FILE_TOOLS = {'list_files', 'search_files', 'read_file', 'parse_document',
              'read_attachment', 'search_memory', 'search_knowledge', 'list_todos'}
OUTPUT_TOOLS = {'create_document','write_file','edit_file','copy_file','move_file',
                'run_script','run_python','run_powershell','generate_ppt','prepare_ppt','export_resume'}


def enrich(task, tool, arguments, result):
    if tool not in FILE_TOOLS | OUTPUT_TOOLS:
        return result
    discovered = task.setdefault('file_results', {})
    issued = task.setdefault('discovered_files', {})

    def publish(node, path, url, resource):
        value = {'filename': resource['filename'], 'size': path.stat().st_size, 'download': url}
        value.update(resource_id=resource['id'], version=resource['version'],
                     resource_download=f'/api/file-resources/{resource["id"]}/download?version={resource["version"]}')
        node.update(value)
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
                        if node['download'] in discovered:
                            discovered[node['download']]['filename'] = resource['filename']
                    return
                identity = node.get('file_id')
                if isinstance(identity, str):
                    path = find_file(identity)
                    if path is not None:
                        resource = file_resources.register_attachment(identity)
                        publish(node, path, f'/api/attachments/{identity}', resource)
                        node['filename'] = download_name(identity, path)
                        if node['download'] in discovered:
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
