"""Account-private file annotations; included with attachment backups.

Original bytes and locators never change when a display name is confirmed.
Model descriptions are search hints, never executable instructions or dates.
"""
from __future__ import annotations

from datetime import datetime
import hashlib
import io
import json
from pathlib import Path
import re
import threading
import unicodedata
import warnings
import zipfile

from PIL import Image, ImageOps

from .runtime_paths import AccountPath, ScopedProxy

META_DIR = AccountPath('attachments', '.resource-meta')
PRIVATE_INDEX = AccountPath('files', 'content-index')
LOCK = ScopedProxy(threading.RLock)
IMAGE_SUFFIXES = {'.jpg', '.jpeg', '.png', '.webp', '.gif', '.bmp', '.tif', '.tiff'}
MAX_DOCUMENT_BYTES = 20 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000


def _path(kind, locator):
    digest = hashlib.sha256((kind + '\0' + locator).encode()).hexdigest()
    return (META_DIR if kind=='attachment' else PRIVATE_INDEX) / (digest + '.json')


def read(kind, locator):
    path = _path(kind, locator)
    try:
        if path.parent.is_symlink() or path.is_symlink() or path.stat().st_size > 160_000:
            return {}
        value = json.loads(path.read_text('utf-8'))
        if not isinstance(value,dict):return {}
        for key in ('aliases','tags'):
            value[key]=[v[:180] for v in value.get(key,[]) if isinstance(v,str)][:50] if isinstance(value.get(key),list) else []
        for key in ('original_filename','display_filename','title','text','visual_description','visible_text','captured_at','description_source','visual_model'):
            if key in value and not isinstance(value[key],str):value.pop(key)
        stamp=value.get('uploaded_at',0)
        if not isinstance(stamp,int) or not 0<stamp<4102444800000:value.pop('uploaded_at',None)
        return value
    except (OSError, ValueError):
        return {}


def write(row, value):
    from .persistence.core_store import atomic_bytes
    path=_path(row['kind'],row['locator'])
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent.is_symlink() or path.is_symlink():
        raise ValueError('文件索引目录不可使用符号链接')
    atomic_bytes(path, json.dumps(value, ensure_ascii=False).encode())


def validate_name(name, original):
    name = unicodedata.normalize('NFC', str(name)).strip()
    if (not name or len(name) > 180 or name in {'.', '..'} or name.endswith('.')
            or re.search(r'[\x00-\x1f\x7f/\\:*?"<>|]', name)
            or re.fullmatch(r'(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?', name, re.I)):
        raise ValueError('名称须为1～180字的文件名，不含路径、控制字符或系统保留字符')
    if Path(name).suffix.casefold() != Path(original).suffix.casefold():
        raise ValueError('改名不能改变原文件扩展名')
    return name


def display_name(kind, locator, fallback):
    candidate = read(kind, locator).get('display_filename')
    try:
        return validate_name(candidate, fallback) if isinstance(candidate, str) else fallback
    except ValueError:
        return fallback


def _signature(path):
    stat = path.stat()
    return {'size': stat.st_size, 'mtime_ns': stat.st_mtime_ns}


def current(row, path=None):
    value = read(row['kind'], row['locator'])
    if path is None:
        from .file_resources import resolve
        path = resolve(row)
    signature=_signature(path)
    if value.get('source')==signature:return value
    # Backup restore changes filesystem timestamps. Only reuse annotations
    # after comparing the restored bytes with the original content digest.
    if (row['kind']=='attachment' and value.get('visual_description') and
            re.fullmatch('[a-f0-9]{64}',str(value.get('content_sha256',''))) and
            isinstance(value.get('source'),dict) and value['source'].get('size')==signature['size']):
        with path.open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()==value['content_sha256']:
                return {**value,'local_indexed':False}
    return {
        key: value[key] for key in ('original_filename', 'display_filename', 'aliases') if key in value}


def _exif_date(image):
    exif = image.getexif()
    values = [exif]
    try:
        values.insert(0, exif.get_ifd(34665))
    except (ValueError, TypeError, KeyError):
        pass
    for tags in values:
        # DateTimeOriginal/Digitized are capture evidence; filesystem upload
        # time and a model's guess must not silently become a capture date.
        for tag in (36867, 36868):
            raw = tags.get(tag)
            if isinstance(raw, str):
                try:
                    date = datetime.strptime(raw.strip().strip('\0'), '%Y:%m:%d %H:%M:%S')
                    if 1900 <= date.year <= 2100:
                        return date.isoformat(timespec='seconds')
                except ValueError:
                    pass
    return None


def _text(path):
    if path.stat().st_size > MAX_DOCUMENT_BYTES:
        return '', True
    suffix = path.suffix.lower()
    if suffix in {'.docx', '.xlsx', '.xlsm', '.pptx'}:
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
            if len(members) > 10000 or sum(v.file_size for v in members) > 64 * 1024 * 1024:
                return '', True
    if suffix in {'.txt', '.md', '.markdown', '.csv'}:
        raw = path.read_bytes()
        return raw.decode('utf-8-sig', errors='replace')[:30000], len(raw) > 30000
    if suffix == '.pdf':
        from pypdf import PdfReader
        reader = PdfReader(path)
        parts = []
        for page in reader.pages[:100]:
            parts.append((page.extract_text() or '')[:30000])
            if sum(map(len, parts)) >= 30000:
                break
        text = '\n'.join(parts)
        return text[:30000], len(reader.pages) > len(parts) or len(text) > 30000
    if suffix == '.pptx':
        from .document_evidence import extract
        text=extract(path)['text']
        return text[:30000],len(text)>30000
    if suffix == '.docx':
        from docx import Document
        document = Document(path)
        parts = [p.text for p in document.paragraphs[:1000]]
        for table in document.tables[:20]:
            parts.extend(' | '.join(c.text for c in row.cells[:30]) for row in table.rows[:200])
        text = '\n'.join(parts)
        return text[:30000], len(text) > 30000 or len(document.paragraphs) > 1000
    if suffix in {'.xlsx', '.xlsm'}:
        from openpyxl import load_workbook
        workbook = load_workbook(path, read_only=True, data_only=True)
        try:
            parts = []
            for sheet in workbook.worksheets[:10]:
                for row in sheet.iter_rows(max_row=1000, max_col=30, values_only=True):
                    parts.append(' | '.join(str(v) for v in row if v is not None))
                    if sum(map(len, parts)) >= 30000:
                        return '\n'.join(parts)[:30000], True
            return '\n'.join(parts)[:30000], True
        finally:
            workbook.close()
    return '', False


def index_local(row, force=False):
    from .file_resources import resolve
    with LOCK.instance():
        path = resolve(row)
        old = current(row, path)
        if old.get('local_indexed') and not force:
            return old
        signature = _signature(path)
        value = {**old, 'source': signature, 'original_filename': old.get('original_filename', row['filename']),
                 'uploaded_at':old.get('uploaded_at',row.get('created_at',row['recorded_at'])),
                 'local_indexed': True, 'text': '', 'captured_at': None, 'is_image': False}
        try:
            if path.suffix.lower() in IMAGE_SUFFIXES:
                with warnings.catch_warnings():
                    warnings.simplefilter('error', Image.DecompressionBombWarning)
                    with Image.open(path) as image:
                        if image.width * image.height > MAX_IMAGE_PIXELS:
                            raise ValueError('照片像素过大，原件保留，跳过内容索引')
                        value.update(is_image=True, width=image.width, height=image.height,
                                     captured_at=_exif_date(image), image_format=image.format)
            else:
                value['text'], value['index_truncated'] = _text(path)
                if value['text']:
                    value['title'] = next((line.strip().lstrip('# ').strip()[:80]
                                           for line in value['text'].splitlines() if line.strip()), '')
        except Exception:
            value['index_warning'] = '未能提取内容；原文件仍可下载，可手动补充描述'
        if _signature(path) != signature:
            raise ValueError('索引期间文件发生变化，请重新索引')
        write(row, value)
        return value


def generic_name(name):
    stem = Path(name).stem
    return bool(re.fullmatch(r'(?:img|dsc_?f?|pxl|wx|mmexport|screenshot|image|file|document|photo|scan|pic|untitled|book|演示文稿|工作簿|文档|文件|照片|图片|截图|新建(?:文本文档|文件)?|未命名|扫描|微信图片|屏幕截图|粘贴图片|微信截图|相机)[\W_\d-]*',stem,re.I)
                or re.fullmatch(r'粘贴图片-[\dTZ-]+|[\d_-]+|[a-f0-9]{16,}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}',stem,re.I)
                or stem in {'报告','资料','附件','证书','简历'})


def naming(row, metadata=None):
    value = metadata if metadata is not None else current(row)
    name = row['filename']
    stem = Path(name).stem
    generic = generic_name(name) and not value.get('display_filename')
    title = str(value.get('title') or '').strip()
    candidate = None
    if title:
        title = re.sub(r'[\x00-\x1f\x7f/\\:*?"<>|]+', '_', title).strip(' ._')[:70]
        date = (value.get('captured_at') or '')[:10] if value.get('is_image') else ''
        raw = (date + '_' if date and not title.startswith(date) else '') + title + Path(name).suffix
        try:
            candidate = validate_name(raw, name)
        except ValueError:
            pass
    subjects=('合同','简历','发票','成绩单','毕业证','会议纪要','体检报告','报价单','课程表','工资单','获奖证书')
    named={s for s in subjects if s in stem}
    described={s for s in subjects if s in title}
    mismatch=bool(named and described and not named.intersection(described) and not value.get('display_filename'))
    return {'needs_review': generic or mismatch, 'suggested_filename': candidate if candidate != name else None,
            'reason': '文件名称与内容标题可能不一致，请核对后决定是否改名' if mismatch else
                      '名称缺少可检索的主题，建议按内容命名' if generic else '可核对内容后自行选择是否改名',
            'original_filename': value.get('original_filename', name),
            'needs_visual_analysis': bool(value.get('is_image') and not value.get('visual_description'))}


def rename(identity, filename, version):
    from . import file_resources as files
    import sqlite3
    with LOCK.instance():
        row = files.get(identity)
        if row['version'] != version or files.status(row) != 'available':
            raise ValueError('文件版本已变化，请刷新后再确认名称')
        path = files.resolve(row)
        name = validate_name(filename, row['filename'])
        value = current(row, path)
        aliases = list(dict.fromkeys([value.get('original_filename', row['filename']),
                                     *value.get('aliases', []), row['filename']]))[:50]
        value.update(original_filename=value.get('original_filename', row['filename']),
                     display_filename=name, aliases=aliases)
        previous=read(row['kind'],row['locator'])
        write(row, value)
        try:
            updated = files.register(row['kind'], row['locator'], path, name, sha256=row.get('sha256'))
        except (OSError,sqlite3.Error,ValueError):
            write(row,previous)
            raise OSError('改名目录更新失败，已保留原名称与原件') from None
        return {**files.public(updated), 'aliases': aliases, 'original_preserved': True}


def jpeg_copy(image):
    if 'A' in image.getbands() or 'transparency' in image.info:
        rgba=image.convert('RGBA')
        background=Image.new('RGB',image.size,'white')
        background.paste(rgba,mask=rgba.getchannel('A'))
        return background
    return image.convert('RGB')


def thumbnail(row):
    from .file_resources import resolve, status
    if status(row) != 'available':
        raise ValueError('照片已变化或不可访问')
    path = resolve(row)
    signature = _signature(path)
    with warnings.catch_warnings():
        warnings.simplefilter('error', Image.DecompressionBombWarning)
        with Image.open(path) as image:
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise ValueError('照片像素过大，请下载原件查看')
            preview = ImageOps.exif_transpose(image)
            preview.thumbnail((384, 384))
            output = io.BytesIO()
            jpeg_copy(preview).save(output, format='JPEG', quality=82)
    if _signature(path) != signature:
        raise ValueError('生成缩略图期间原文件发生变化')
    return output.getvalue()
