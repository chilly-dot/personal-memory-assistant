"""Password-encrypted, organization-scoped backups and transactional copy restores.

Archives never contain account credentials, sessions, invitations or personal stores.
Restoring creates fresh IDs and grants ownership solely to the importing account.
"""
import hashlib
import io
import json
import re
import time
import zipfile
import zlib
from uuid import uuid4

import pyzipper
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from . import collaboration as teams
from .runtime_paths import DATA_DIR

MAX_TOTAL = 128*1024*1024
MAX_JSON = 32*1024*1024
STAGE_SECONDS = 900
ID = r'^[a-f0-9]{32}$'


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class Space(Strict):
    id: str = Field(pattern=ID)
    name: str = Field(min_length=1,max_length=80)


class Document(Strict):
    id: str = Field(pattern=ID)
    space: str = Field(pattern=ID)
    title: str = Field(min_length=1,max_length=200)
    body: str = Field(min_length=1,max_length=100000)
    author: str = Field(pattern=ID)
    version: int = Field(ge=1,le=2147483647)
    created: str = Field(min_length=10,max_length=60)
    updated: str = Field(min_length=10,max_length=60)


class File(Strict):
    id: str = Field(pattern=ID)
    document: str = Field(pattern=ID)
    name: str = Field(min_length=1,max_length=180)
    size: int = Field(ge=0,le=20*1024*1024)
    sha256: str = Field(pattern=r'^[a-f0-9]{64}$')


class Snapshot(Strict):
    organization_id: str = Field(pattern=ID)
    organization_name: str = Field(min_length=1,max_length=80)
    spaces: list[Space] = Field(min_length=1,max_length=100)
    documents: list[Document] = Field(max_length=5000)
    files: list[File] = Field(max_length=500)
    # History is preserved in the archive for reference, never replayed as live audit.
    audit: list[dict] = Field(max_length=1000)
    audit_total: int = Field(ge=0)


def password(value):
    if not isinstance(value,str) or not 10<=len(value)<=128:
        raise HTTPException(422,'备份密码需为 10～128 个字符，请妥善保管，丢失后无法恢复')
    return value.encode('utf-8')


def checksum(raw):
    return hashlib.sha256(raw).hexdigest()


def dumps(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':')).encode('utf-8')


def export_archive(org, secret, selected=None):
    key = password(secret)
    selected = list(dict.fromkeys(selected or []))
    with teams.transaction() as db:
        teams.member(db,org,'admin')
        organization = db.execute('SELECT * FROM organizations WHERE id=?',(org,)).fetchone()
        spaces = [dict(r) for r in db.execute('SELECT id,name FROM spaces WHERE org=? ORDER BY id',(org,))]
        if selected:
            if not set(selected)<=set(r['id'] for r in spaces):
                raise HTTPException(404,'选择的空间不属于当前团队')
            spaces=[s for s in spaces if s['id'] in selected]
        documents=[]; files=[]; contents={}; total=0
        for space in spaces:
            for row in db.execute('SELECT * FROM documents WHERE space=? ORDER BY id',(space['id'],)):
                document=dict(row); total+=len(dumps(document))
                if len(documents)>=5000 or total>MAX_TOTAL:
                    raise HTTPException(413,'备份范围过大，请按共享空间分别导出')
                documents.append(document)
                for row in db.execute('SELECT id,document,name,size,sha256 FROM files WHERE document=? ORDER BY id',(document['id'],)):
                    file=dict(row); total+=file['size']
                    if len(files)>=500 or total>MAX_TOTAL:
                        raise HTTPException(413,'备份超过 128 MB 或文件数上限，请按空间分别导出')
                    raw=db.execute('SELECT content FROM files WHERE id=?',(file['id'],)).fetchone()[0]
                    if len(raw)!=file['size'] or checksum(raw)!=file['sha256']:
                        raise HTTPException(409,'共享附件校验失败，未生成备份，请先检查资料完整性')
                    files.append(file); contents['files/'+file['id']+'.bin']=raw
        history=[dict(r) for r in db.execute('SELECT seq,actor,action,object,created FROM audit WHERE org=? ORDER BY seq DESC LIMIT 1000',(org,))]
        total_audit=db.execute('SELECT count(*) FROM audit WHERE org=?',(org,)).fetchone()[0]
        snapshot=Snapshot.model_validate({'organization_id':org,'organization_name':organization['name'],
            'spaces':spaces,'documents':documents,'files':files,'audit':history,'audit_total':total_audit})
    raw=dumps(snapshot.model_dump())
    if len(raw)>MAX_JSON or sum(map(len,contents.values()))+len(raw)>MAX_TOTAL:
        raise HTTPException(413,'备份超过大小上限，请按空间分别导出')
    contents['data.json']=raw
    backup_id=uuid4().hex
    manifest={'app':'personal-memory-team-backup','version':1,'backup_id':backup_id,'created_at':teams.now(),
              'scope':'selected_spaces' if selected else 'organization',
              'entries':{name:{'size':len(value),'sha256':checksum(value)} for name,value in contents.items()}}
    output=io.BytesIO()
    with pyzipper.AESZipFile(output,'w',compression=pyzipper.ZIP_DEFLATED,encryption=pyzipper.WZ_AES) as archive:
        archive.setpassword(key); archive.setencryption(pyzipper.WZ_AES,nbits=256)
        archive.writestr('manifest.json',dumps(manifest))
        for name,value in contents.items():
            archive.writestr(name,value)
    # Recheck after potentially slow encryption; a revoked admin gets no download.
    with teams.transaction() as db:
        teams.member(db,org,'admin')
        teams.audit(db,org,'backup.export',backup_id,spaces=len(spaces),documents=len(documents),files=len(files),delivery='prepared')
    return output.getvalue(), manifest


def _read(archive, name, maximum):
    result=bytearray()
    with archive.open(name) as stream:
        while part:=stream.read(65536):
            result.extend(part)
            if len(result)>maximum:
                raise ValueError('expanded entry too large')
    return bytes(result)


def _json(raw):
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result: raise ValueError('duplicate JSON key')
            result[key]=value
        return result
    return json.loads(raw.decode('utf-8'),object_pairs_hook=unique)


def parse_archive(raw, secret):
    key=password(secret)
    if len(raw)>MAX_TOTAL+1024*1024:
        raise HTTPException(413,'备份文件超过大小上限')
    try:
        with pyzipper.AESZipFile(io.BytesIO(raw)) as archive:
            infos=archive.infolist(); names=[v.filename for v in infos]
            if not 2<=len(names)<=502 or len(names)!=len(set(names)) or 'manifest.json' not in names or 'data.json' not in names:
                raise ValueError('invalid entries')
            for info in infos:
                if info.filename not in {'manifest.json','data.json'} and not re.fullmatch(r'files/[a-f0-9]{32}\.bin',info.filename):
                    raise ValueError('invalid path')
                if not info.flag_bits&1 or getattr(info,'wz_aes_strength',None)!=3 or (info.external_attr>>16)&0o170000==0o120000:
                    raise ValueError('entries must use AES256 and cannot be links')
                if info.file_size>(MAX_JSON if info.filename=='data.json' else 20*1024*1024):
                    raise ValueError('entry too large')
            if sum(v.file_size for v in infos)>MAX_TOTAL+1024*1024:
                raise ValueError('archive expanded too large')
            archive.setpassword(key)
            manifest=_json(_read(archive,'manifest.json',256*1024))
            if (set(manifest)!={'app','version','backup_id','created_at','scope','entries'} or
                manifest['app']!='personal-memory-team-backup' or type(manifest['version']) is not int or manifest['version']!=1 or
                not isinstance(manifest['backup_id'],str) or not re.fullmatch(ID,manifest['backup_id']) or
                manifest['scope'] not in {'selected_spaces','organization'} or not isinstance(manifest['created_at'],str) or
                not isinstance(manifest['entries'],dict) or set(names)!=set(manifest['entries'])|{'manifest.json'}):
                raise ValueError('invalid manifest')
            contents={}
            for name, metadata in manifest['entries'].items():
                if not isinstance(metadata,dict) or set(metadata)!={'size','sha256'}:
                    raise ValueError('invalid entry metadata')
                value=_read(archive,name,MAX_JSON if name=='data.json' else 20*1024*1024)
                if type(metadata['size']) is not int or metadata['size']!=len(value) or metadata['sha256']!=checksum(value):
                    raise ValueError('checksum mismatch')
                contents[name]=value
            snapshot=Snapshot.model_validate(_json(contents.pop('data.json')))
            for objects in (snapshot.spaces,snapshot.documents,snapshot.files):
                if len({o.id for o in objects})!=len(objects):
                    raise ValueError('duplicate object IDs')
            spaces={s.id for s in snapshot.spaces}; documents={d.id for d in snapshot.documents}
            if any(d.space not in spaces for d in snapshot.documents) or any(f.document not in documents for f in snapshot.files):
                raise ValueError('invalid references')
            if set(contents)!={'files/'+f.id+'.bin' for f in snapshot.files}:
                raise ValueError('missing or extra file content')
            for file in snapshot.files:
                if ('/' in file.name or '\\' in file.name or any(ord(c)<32 for c in file.name) or
                        len(contents['files/'+file.id+'.bin'])!=file.size or checksum(contents['files/'+file.id+'.bin'])!=file.sha256):
                    raise ValueError('invalid file')
            return snapshot,contents,manifest
    except (ValueError,TypeError,KeyError,RuntimeError,OSError,RecursionError,zipfile.BadZipFile,pyzipper.BadZipFile,NotImplementedError,EOFError,zlib.error,ValidationError):
        raise HTTPException(422,'备份密码错误，或备份格式、完整性校验未通过；未写入团队资料') from None


def _staging():
    root=DATA_DIR/'team-backup-staging'
    root.mkdir(parents=True,exist_ok=True)
    if root.is_symlink() or getattr(root.stat(),'st_file_attributes',0)&0x400:
        raise HTTPException(409,'备份暂存目录不能是文件链接')
    return root


def _folder(token):
    if not re.fullmatch(ID,token):
        raise HTTPException(404,'恢复预览不存在')
    root=_staging(); path=root/token
    if path.is_symlink() or (path.exists() and getattr(path.stat(),'st_file_attributes',0)&0x400):
        raise HTTPException(404,'恢复预览不存在')
    return path


def cleanup(folder):
    # Only known, app-created files inside an exact random staging child are removed.
    root=_staging().resolve()
    if (folder.parent.resolve()!=root or not re.fullmatch(ID,folder.name) or folder.is_symlink() or
            (folder.exists() and getattr(folder.stat(),'st_file_attributes',0)&0x400)):
        return
    for name in ('archive.zip','preview.json'):
        (folder/name).unlink(missing_ok=True)
    try: folder.rmdir()
    except OSError: pass


def preview(raw, secret):
    snapshot,_,manifest=parse_archive(raw,secret)
    root=_staging(); active=0
    for child in root.iterdir():
        if child.is_dir() and re.fullmatch(ID,child.name) and not child.is_symlink():
            if time.time()-child.stat().st_mtime>STAGE_SECONDS:
                cleanup(child)
            else: active+=1
    if active>=3:
        raise HTTPException(409,'最多保留 3 个恢复预览，请取消旧预览或等待 15 分钟后重试')
    token=uuid4().hex; folder=_folder(token); folder.mkdir()
    try:
        with (folder/'archive.zip').open('xb') as target: target.write(raw)
        (folder/'preview.json').write_bytes(dumps({'sha256':checksum(raw),'expires':time.time()+STAGE_SECONDS}))
    except BaseException:
        cleanup(folder); raise
    return {'preview_id':token,'backup_id':manifest['backup_id'],'created_at':manifest['created_at'],
            'organization_name':snapshot.organization_name,'suggested_name':snapshot.organization_name[:72]+'（恢复副本）',
            'spaces':[s.model_dump() for s in snapshot.spaces],
            'counts':{'spaces':len(snapshot.spaces),'documents':len(snapshot.documents),'files':len(snapshot.files),'file_bytes':sum(f.size for f in snapshot.files)},
            'expires_in_seconds':STAGE_SECONDS,'restore_mode':'new_organization_only',
            'members_restored':False,'audit_replayed':False,'original_team_untouched':True}


def restored(token):
    with teams.transaction() as db:
        row=db.execute('SELECT org,backup_id FROM team_restores WHERE account=? AND token=?',(teams.actor(),token)).fetchone()
        if row:
            teams.member(db,row['org'])
            return {'organization_id':row['org'],'backup_id':row['backup_id'],'already_restored':True}


def restore(token, secret, name):
    password(secret)
    if not name.strip() or len(name)>80:
        raise HTTPException(422,'恢复后的团队名称需为 1～80 个字符')
    previous=restored(token)
    if previous: return previous
    folder=_folder(token)
    try:
        metadata=_json((folder/'preview.json').read_bytes())
        if metadata['expires']<time.time():
            cleanup(folder)
            raise HTTPException(410,'恢复预览已过期，请重新上传预览')
        raw=(folder/'archive.zip').read_bytes()
        if checksum(raw)!=metadata['sha256']: raise ValueError('staging changed')
    except (OSError,ValueError,KeyError):
        raise HTTPException(404,'恢复预览不存在或已失效，请重新上传') from None
    snapshot,contents,manifest=parse_archive(raw,secret)
    org=uuid4().hex; mapping={o.id:uuid4().hex for o in [*snapshot.spaces,*snapshot.documents,*snapshot.files]}
    with teams.transaction() as db:
        # Serializes duplicate confirmation requests, including process restarts.
        duplicate=db.execute('SELECT org,backup_id FROM team_restores WHERE account=? AND token=?',(teams.actor(),token)).fetchone()
        if duplicate:
            teams.member(db,duplicate['org'])
            return {'organization_id':duplicate['org'],'backup_id':duplicate['backup_id'],'already_restored':True}
        if db.execute('SELECT count(*) FROM members WHERE account=?',(teams.actor(),)).fetchone()[0]>=100:
            raise HTTPException(409,'每个账号最多加入 100 个团队')
        db.execute('INSERT INTO organizations VALUES (?,?,?)',(org,name.strip(),teams.now()))
        db.execute('INSERT INTO members VALUES (?,?,?)',(org,teams.actor(),'owner'))
        for space in snapshot.spaces:
            db.execute('INSERT INTO spaces VALUES (?,?,?)',(mapping[space.id],org,space.name))
        for doc in snapshot.documents:
            db.execute('INSERT INTO documents VALUES (?,?,?,?,?,?,?,?)',(mapping[doc.id],mapping[doc.space],doc.title,doc.body,teams.actor(),doc.version,doc.created,doc.updated))
            db.execute('INSERT INTO document_search VALUES (?,?,?,?)',(mapping[doc.id],mapping[doc.space],' '.join(teams.tokens(doc.title)),' '.join(teams.tokens(doc.body))))
            from . import team_index
            team_index.index_document(db,mapping[doc.id],mapping[doc.space],doc.title,doc.body,doc.version)
            db.execute('INSERT INTO document_origins VALUES (?,?,?,?,?)',(mapping[doc.id],manifest['backup_id'],doc.id,doc.author,doc.version))
        for file in snapshot.files:
            db.execute('INSERT INTO files VALUES (?,?,?,?,?,?)',(mapping[file.id],mapping[file.document],file.name,file.size,file.sha256,contents['files/'+file.id+'.bin']))
        teams.audit(db,org,'backup.restore',manifest['backup_id'],spaces=len(snapshot.spaces),documents=len(snapshot.documents),files=len(snapshot.files),members_restored=False)
        db.execute('INSERT INTO team_restores VALUES (?,?,?,?,?)',(teams.actor(),token,org,manifest['backup_id'],teams.now()))
    try: cleanup(folder)
    except OSError: pass  # Committed restore remains idempotent even if cleanup is delayed.
    return {'organization_id':org,'backup_id':manifest['backup_id'],'already_restored':False,
            'space_ids':[mapping[s.id] for s in snapshot.spaces],'documents':len(snapshot.documents),'files':len(snapshot.files)}


def discard(token):
    cleanup(_folder(token))
    return {'ok':True}
