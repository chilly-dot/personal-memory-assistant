import io
import zipfile

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .. import skills

router = APIRouter(prefix='/skills')


class SkillInput(BaseModel):
    instructions: str = Field(min_length=1, max_length=30000)
    enabled: bool = True


class FileInput(BaseModel):
    path: str = Field(min_length=1, max_length=300)
    content: str = Field(max_length=1000000)


def checked(function, *args, **kwargs):
    try:
        return function(*args, **kwargs)
    except (ValueError, OSError, zipfile.BadZipFile, UnicodeError):
        raise HTTPException(422, '技能包、路径或内容无效；请检查名称、UTF-8 SKILL.md 和文件大小') from None


@router.get('')
async def list_skills():
    from ..server_mode import enabled
    return {'skills': checked(skills.list_skills), 'directory': '' if enabled() else str(skills.root()), 'shared': not enabled()}


@router.get('/{name}')
async def detail(name: str):
    return checked(skills.get, name)


@router.put('/{name}')
async def save(name: str, payload: SkillInput):
    target = checked(skills.directory, name)
    files = checked(skills.files_at, target) if target.exists() else {}
    files['SKILL.md'] = payload.instructions.encode('utf-8')
    if payload.enabled:
        files.pop('.disabled', None)
    else:
        files['.disabled'] = b''
    return checked(skills.install, name, files, replace=True)


@router.delete('/{name}')
async def remove(name: str):
    checked(skills.delete, name)
    return {'deleted': True}


@router.get('/{name}/file')
async def read_file(name: str, path: str):
    folder = checked(skills.directory, name)
    files = checked(skills.files_at, folder)
    if path not in files:
        raise HTTPException(404, '技能文件不存在')
    return {'path': path, 'content': checked(bytes.decode, files[path], 'utf-8-sig')}


@router.put('/{name}/file')
async def write_file(name: str, payload: FileInput):
    folder = checked(skills.directory, name)
    files = checked(skills.files_at, folder)
    checked(skills.safe_path, folder, payload.path)
    files[payload.path] = payload.content.encode('utf-8')
    return checked(skills.install, name, files, replace=True)


@router.post('/import')
async def import_package(name: str = Form(...), file: UploadFile = File(...)):
    raw = await file.read(skills.MAX_PACKAGE + 1)
    if len(raw) > skills.MAX_PACKAGE:
        raise HTTPException(413, '技能包不得超过20MB')
    files = checked(skills.unzip, raw)
    return checked(skills.install, name, files)


@router.post('/import-folder')
async def import_folder(name: str = Form(...), files: list[UploadFile] = File(...)):
    if len(files) > 200:
        raise HTTPException(413, '技能文件不得超过200个')
    result = {}
    for file in files:
        relative = (file.filename or '').replace('\\', '/')
        if '/' not in relative:
            raise HTTPException(422, '请选择完整技能文件夹')
        relative = relative.split('/', 1)[1]
        if relative in result:
            raise HTTPException(422, '技能文件重复')
        raw = await file.read(skills.MAX_FILE + 1)
        if len(raw) > skills.MAX_FILE:
            raise HTTPException(413, '单个技能文件不得超过1MB')
        result[relative] = raw
        if sum(map(len, result.values())) > skills.MAX_PACKAGE:
            raise HTTPException(413, '技能包不得超过20MB')
    return checked(skills.install, name, result)


@router.get('/{name}/download')
async def download(name: str):
    files = checked(skills.files_at, checked(skills.directory, name))
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as archive:
        for relative, data in files.items():
            archive.writestr(f'{name}/{relative}', data)
    return Response(stream.getvalue(), media_type='application/zip',
                    headers={'Content-Disposition': f'attachment; filename="{name}.zip"'})
