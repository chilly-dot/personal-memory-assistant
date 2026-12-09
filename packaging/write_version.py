"""Write PyInstaller's Windows version resource using the shared release version."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.version import VERSION

version_tuple = tuple(int(value) for value in VERSION.split('.')) + (0,)
resource = f'''VSVersionInfo(
  ffi=FixedFileInfo(filevers={version_tuple!r}, prodvers={version_tuple!r},
    mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('080404b0', [
    StringStruct('CompanyName', 'Personal Memory'),
    StringStruct('FileDescription', '个人记忆助手'),
    StringStruct('FileVersion', '{VERSION}.0'),
    StringStruct('InternalName', 'PersonalMemory'),
    StringStruct('OriginalFilename', 'PersonalMemory.exe'),
    StringStruct('ProductName', '个人记忆助手'),
    StringStruct('ProductVersion', '{VERSION}')
  ])]), VarFileInfo([VarStruct('Translation', [2052, 1200])])]
)
'''
target = ROOT / 'packaging/assets/version-info.txt'
target.parent.mkdir(parents=True, exist_ok=True)
target.write_text(resource, encoding='utf-8')
print('Windows version resource: ' + VERSION)
