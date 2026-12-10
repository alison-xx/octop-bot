"""Draw the 390x260 market cover from the Bot icon (macOS: needs the PingFang font asset).

uv run --no-project --with pillow python make_cover.py ICON_256.PNG cover-390x260.png
"""

import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 390, 260
S = 3  # supersample
img = Image.new("RGB", (W * S, H * S))
d = ImageDraw.Draw(img)
top = (255, 244, 238)
bot = (255, 224, 214)
for y in range(H * S):
    t = y / (H * S - 1)
    d.line([(0, y), (W * S, y)], fill=tuple(int(top[i] * (1 - t) + bot[i] * t) for i in range(3)))
icon = Image.open(sys.argv[1]).convert("RGBA").resize((150 * S, 150 * S), Image.LANCZOS)
sh = Image.new("RGBA", icon.size, (0, 0, 0, 0))
sh.putalpha(icon.split()[3].point(lambda a: int(a * 0.18)))
sh = sh.filter(ImageFilter.GaussianBlur(8 * S))
img.paste((120, 60, 50), (22 * S, 60 * S), sh)
img.paste(icon, (18 * S, 52 * S), icon)
pf = "/System/Library/AssetsV2/com_apple_MobileAsset_Font8/86ba2c91f017a3749571a82f2c6d890ac7ffb2fb.asset/AssetData/PingFang.ttc"


def font(size, idx):
    try:
        return ImageFont.truetype(pf, size * S, index=idx)
    except Exception:
        return ImageFont.truetype(pf, size * S)


x = 182 * S
d.text((x, 70 * S), "Octop Bot", font=font(36, 11), fill=(40, 32, 30))
d.text((x, 122 * S), "一句话，组建你的", font=font(18, 7), fill=(60, 50, 48))
d.text((x, 148 * S), "AI 团队", font=font(18, 7), fill=(60, 50, 48))
pill_font = font(12, 7)
label = "云服务器一键部署"
tw = d.textlength(label, font=pill_font)
d.rounded_rectangle([x, 186 * S, x + tw + 24 * S, 212 * S], radius=13 * S, fill=(242, 92, 84))
d.text((x + 12 * S, 191 * S), label, font=pill_font, fill=(255, 255, 255))
img = img.resize((W, H), Image.LANCZOS)
img.save(sys.argv[2], dpi=(72, 72), optimize=True)
