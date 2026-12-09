"""Validated single-page colors and local raster portraits for both exporters."""
import base64
import io
import re


def accent_color(value):
    if not isinstance(value, str) or not re.fullmatch(r'#[\da-fA-F]{6}', value):
        return '#1F4E79'
    rgb = [int(value[i:i + 2], 16) for i in (1, 3, 5)]
    def luminance():
        channels = [v / 255 for v in rgb]
        return sum((v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4) * w for v, w in zip(channels, (.2126, .7152, .0722)))
    while 1.05 / (luminance() + .05) < 4.5:
        rgb = [int(v * .9) for v in rgb]
    return '#' + ''.join(f'{v:02X}' for v in rgb)


def avatar_bytes(data):
    settings = data.get('resumeSetting') or {}
    if ((data.get('career') or {}).get('pageMode') != 'single' and settings.get('currentTemplate') != 'pro-reference') or settings.get('singleShowAvatar') is False:
        return None
    value = (data.get('personalInfo') or {}).get('avatar', '')
    if not isinstance(value, str) or len(value) > 2800000 or not re.fullmatch(r'data:image/(png|jpeg);base64,[A-Za-z0-9+/=]+', value):
        return None
    try:
        from PIL import Image, ImageOps
        payload = base64.b64decode(value.split(',', 1)[1], validate=True)
        with Image.open(io.BytesIO(payload)) as image:
            if image.format not in ('PNG', 'JPEG') or image.width * image.height > 20000000:
                return None
            portrait = ImageOps.fit(ImageOps.exif_transpose(image).convert('RGB'), (300, 400))
            result = io.BytesIO(); portrait.save(result, format='PNG')
            return result.getvalue()
    except (ValueError, OSError, Image.DecompressionBombError):
        return None
