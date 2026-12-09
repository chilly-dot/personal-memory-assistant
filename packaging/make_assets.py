"""从项目内保存的原图生成应用图标与安装向导素材。"""
from __future__ import annotations

from pathlib import Path
import subprocess

from PIL import Image, ImageDraw, ImageFont, ImageOps


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "packaging" / "assets"
SOURCE = ROOT / "packaging" / "branding" / "app-source.png"
ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)


def font(size: int):
    for path in (Path("C:/Windows/Fonts/msyh.ttc"), Path("C:/Windows/Fonts/simhei.ttf")):
        if path.exists():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default()


def make_assets():
    OUT.mkdir(parents=True, exist_ok=True)
    # Rounded alpha is a native Windows icon export rule; keep the source intact.
    rounded = OUT / "app-rounded.png"
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                    "-File", str(ROOT / "packaging/make_rounded_icon.ps1"),
                    "-Source", str(SOURCE), "-Output", str(rounded)], check=True)
    with Image.open(rounded) as source:
        original = ImageOps.exif_transpose(source).convert("RGBA")
        icon = ImageOps.pad(original, (512, 512), method=Image.Resampling.LANCZOS,
                            color=(0, 0, 0, 0))
    icon.save(OUT / "app.png")
    icon.save(OUT / "app.ico", sizes=[(size, size) for size in ICON_SIZES])
    icon.save(ROOT / "frontend" / "assets" / "desktop-icon.png")

    # Installer art uses the same cat, with colours matching the source image.
    large = Image.new("RGB", (328, 628), (255, 248, 233))
    mark = icon.resize((280, 280), Image.Resampling.LANCZOS)
    large.paste(mark, (24, 94), mark)
    draw = ImageDraw.Draw(large)
    draw.text((36, 400), "个人记忆助手", font=font(31), fill=(79, 48, 28))
    draw.text((37, 455), "让每段经历，都有回响", font=font(16), fill=(152, 108, 66))
    draw.rounded_rectangle((36, 548, 196, 552), radius=2, fill=(255, 163, 49))
    large.save(OUT / "wizard-large.bmp")

    small = Image.new("RGB", (110, 110), "white")
    mark = icon.resize(small.size, Image.Resampling.LANCZOS)
    small.paste(mark, (0, 0), mark)
    small.save(OUT / "wizard-small.bmp")


if __name__ == "__main__":
    make_assets()
