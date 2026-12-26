"""Verify the actual Windows executable resources contain the supplied icon."""
from __future__ import annotations

import hashlib
import json
import struct
import sys
from pathlib import Path

import pefile
from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.version import VERSION


def verify_rounding() -> dict:
    png = Image.open(ROOT / 'packaging/assets/app.png').convert('RGBA')
    ico = Image.open(ROOT / 'packaging/assets/app.ico')
    for picture in [png] + [ico.ico.getimage(size).convert('RGBA') for size in ico.ico.sizes()]:
        width, height = picture.size
        if any(picture.getpixel(point)[3] != 0 for point in
               ((0,0),(width-1,0),(0,height-1),(width-1,height-1))):
            raise ValueError(f'Icon corners must be transparent: {picture.size}')
        if picture.getpixel((width//2,height//2))[3] != 255:
            raise ValueError('The cat artwork interior must stay opaque')
    return {'rounded_alpha_verified':True, 'all_sizes_checked':True}


def verify_executable(executable: Path) -> dict:
    ico = (ROOT / "packaging/assets/app.ico").read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", ico)
    if reserved != 0 or kind != 1 or count != 7:
        raise ValueError("Expected a Windows icon with seven display sizes")
    expected = []
    for index in range(count):
        entry = struct.unpack_from("<BBBBHHII", ico, 6 + 16 * index)
        size, offset = entry[-2:]
        expected.append(ico[offset:offset + size])

    with pefile.PE(str(executable)) as pe:
        actual = {}
        groups = []
        for resource in pe.DIRECTORY_ENTRY_RESOURCE.entries:
            if resource.id not in (3, 14):  # RT_ICON / RT_GROUP_ICON
                continue
            for item in resource.directory.entries:
                for language in item.directory.entries:
                    data = language.data.struct
                    payload = pe.get_data(data.OffsetToData, data.Size)
                    if resource.id == 3:
                        actual[item.id] = payload
                    else:
                        groups.append(payload)
        matched = False
        for group in groups:
            header = struct.unpack_from("<HHH", group)
            if header != (0, 1, count):
                continue
            ids = [struct.unpack_from("<BBBBHHIH", group, 6 + 14 * i)[-1]
                   for i in range(count)]
            if [actual.get(icon_id) for icon_id in ids] == expected:
                matched = True
                break
        if not matched:
            raise ValueError(f"Embedded icon does not match the new artwork: {executable}")
        versions = [entry.StringTable for group in getattr(pe, 'FileInfo', []) for entry in group if hasattr(entry, 'StringTable')]
        version_values = [table.entries.get(key, b'').decode('utf-8').strip() for group in versions for table in group for key in (b'FileVersion', b'ProductVersion')]
        if not any(value in (VERSION, VERSION + '.0') for value in version_values):
            raise ValueError(f'Executable version differs from release {VERSION}: {executable}')
    return {"file": executable.name, "embedded_icon_matches": True,
            "sizes": [16, 24, 32, 48, 64, 128, 256], "release_version_verified": VERSION}


if __name__ == "__main__":
    report = {"ok": True, "version": VERSION,
              **verify_rounding(),
              "source_sha256": hashlib.sha256((ROOT / "packaging/branding/app-source.png").read_bytes()).hexdigest(),
              "executables": [verify_executable(ROOT / "dist/PersonalMemory/PersonalMemory.exe"),
                              verify_executable(ROOT / f"dist/installer/PersonalMemory-Setup-{VERSION}-R24-win64.exe")]}
    (ROOT / f"build/icon-audit-{VERSION}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report))
