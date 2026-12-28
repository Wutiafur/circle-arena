# -*- coding: utf-8 -*-
"""生成《圆环斗场》应用图标 / 窗口标志。

输出：
    game/assets/menu/app_icon.png   256x256 透明圆角应用图标
    game/assets/menu/app_icon.ico   多尺寸 Windows 图标（16~256）

画面：深蓝圆角徽章 + 金色圆环赛场 + 双剑交叉 + 中央星芒宝石。
纯程序化绘制，不依赖外部图片或字体。
运行：python tools/generate_app_icon.py
"""
import math
import os
import sys

from PIL import Image, ImageDraw, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "game", "assets", "menu")

S = 1024                 # 母版尺寸，最后缩小 4 倍得到 256 图标
CX = CY = S // 2
GOLD = (236, 190, 104, 255)
GOLD_LIGHT = (255, 232, 170, 255)
GOLD_DARK = (146, 98, 42, 255)
CYAN = (116, 216, 250, 255)
CYAN_SOFT = (172, 234, 255, 255)
NAVY = (10, 18, 33, 255)
NAVY_LIGHT = (24, 48, 82, 255)
INK = (5, 10, 19, 255)


def rgba(color, alpha):
    return (color[0], color[1], color[2], int(alpha))


def polar(angle_deg, radius):
    rad = math.radians(angle_deg)
    return (CX + math.cos(rad) * radius, CY + math.sin(rad) * radius)


def vertical_gradient(size, top, bottom):
    image = Image.new("RGBA", (size, size), top)
    px = image.load()
    for y in range(size):
        t = y / max(1, size - 1)
        color = (
            int(top[0] + (bottom[0] - top[0]) * t),
            int(top[1] + (bottom[1] - top[1]) * t),
            int(top[2] + (bottom[2] - top[2]) * t),
            255,
        )
        for x in range(size):
            px[x, y] = color
    return image


def draw_four_point_star(draw, center, outer, inner, fill, outline=None, outline_width=0):
    cx, cy = center
    points = [
        (cx, cy - outer),
        (cx + inner, cy - inner),
        (cx + outer, cy),
        (cx + inner, cy + inner),
        (cx, cy + outer),
        (cx - inner, cy + inner),
        (cx - outer, cy),
        (cx - inner, cy - inner),
    ]
    draw.polygon(points, fill=fill)
    if outline is not None:
        draw.line(points + [points[0]], fill=outline, width=outline_width, joint="curve")


def point_on_axis(center, axis, t):
    return (center[0] + axis[0] * t, center[1] + axis[1] * t)


def sword_geometry(center, axis, perp, tip_t=314.0, guard_t=-136.0, grip_t=-252.0, shoulder_t=76.0):
    return {
        "guard": point_on_axis(center, axis, guard_t),
        "grip_end": point_on_axis(center, axis, grip_t),
        "shoulder": point_on_axis(center, axis, shoulder_t),
        "tip": point_on_axis(center, axis, tip_t),
        "pommel": point_on_axis(center, axis, grip_t - 14.0),
    }


def blade_outline(geo, perp, guard_half=34.0, shoulder_half=30.0):
    guard = geo["guard"]
    shoulder = geo["shoulder"]
    tip = geo["tip"]
    return [
        (guard[0] + perp[0] * guard_half, guard[1] + perp[1] * guard_half),
        (shoulder[0] + perp[0] * shoulder_half, shoulder[1] + perp[1] * shoulder_half),
        tip,
        (shoulder[0] - perp[0] * shoulder_half, shoulder[1] - perp[1] * shoulder_half),
        (guard[0] - perp[0] * guard_half, guard[1] - perp[1] * guard_half),
    ]


def draw_sword(layer, center, sign, shadow=False):
    """sign=+1 剑尖指向右上，-1 指向左上。"""
    angle = math.radians(40.0)
    ax = math.sin(angle) * sign
    ay = -math.cos(angle)
    axis = (ax, ay)
    perp = (-ay, ax)
    draw = ImageDraw.Draw(layer)
    geo = sword_geometry(center, axis, perp)

    if shadow:
        outline = blade_outline(geo, perp)
        offset = (0, 14)
        shifted = [(x + offset[0], y + offset[1]) for x, y in outline]
        draw.polygon(shifted, fill=(2, 6, 14, 210))
        guard = geo["guard"]
        guard_pts = [
            (guard[0] + perp[0] * 78.0 + offset[0], guard[1] + perp[1] * 78.0 + offset[1]),
            (guard[0] - perp[0] * 78.0 + offset[0], guard[1] - perp[1] * 78.0 + offset[1]),
        ]
        draw.line(guard_pts, fill=(2, 6, 14, 210), width=34)
        grip_pts = [
            (geo["guard"][0] + offset[0], geo["guard"][1] + offset[1]),
            (geo["grip_end"][0] + offset[0], geo["grip_end"][1] + offset[1]),
        ]
        draw.line(grip_pts, fill=(2, 6, 14, 210), width=24)
        pommel = geo["pommel"]
        r = 28
        draw.ellipse(
            [pommel[0] - r + offset[0], pommel[1] - r + offset[1],
             pommel[0] + r + offset[0], pommel[1] + r + offset[1]],
            fill=(2, 6, 14, 210),
        )
        return

    outline = blade_outline(geo, perp)
    draw.polygon(outline, fill=(10, 18, 30, 255))
    draw.line(outline + [outline[0]], fill=INK, width=14, joint="curve")

    guard = geo["guard"]
    shoulder = geo["shoulder"]
    tip = geo["tip"]
    # 剑脊两侧分色，形成金属折面
    ridge = [guard, tip]
    left_half = [
        (guard[0] + perp[0] * 29.0, guard[1] + perp[1] * 29.0),
        (shoulder[0] + perp[0] * 26.0, shoulder[1] + perp[1] * 26.0),
        tip,
        guard,
    ]
    right_half = [
        guard,
        tip,
        (shoulder[0] - perp[0] * 26.0, shoulder[1] - perp[1] * 26.0),
        (guard[0] - perp[0] * 29.0, guard[1] - perp[1] * 29.0),
    ]
    draw.polygon(left_half, fill=(248, 242, 224, 255))
    draw.polygon(right_half, fill=(184, 224, 244, 255))
    draw.line(ridge, fill=(252, 250, 238, 255), width=7)
    draw.line(
        [(shoulder[0] + perp[0] * 18.0, shoulder[1] + perp[1] * 18.0),
         (tip[0] - (tip[0] - shoulder[0]) * 0.16, tip[1] - (tip[1] - shoulder[1]) * 0.16)],
        fill=(255, 255, 250, 235), width=4,
    )
    draw.line(
        [(guard[0] - perp[0] * 27.0, guard[1] - perp[1] * 27.0),
         (shoulder[0] - perp[0] * 23.0, shoulder[1] - perp[1] * 23.0)],
        fill=(116, 208, 244, 235), width=5,
    )

    # 护手
    guard_half = 78.0
    g1 = (guard[0] + perp[0] * guard_half, guard[1] + perp[1] * guard_half)
    g2 = (guard[0] - perp[0] * guard_half, guard[1] - perp[1] * guard_half)
    draw.line([g1, g2], fill=INK, width=36)
    draw.line([g1, g2], fill=GOLD_DARK, width=28)
    draw.line([g1, g2], fill=GOLD, width=20)
    draw.line(
        [(g1[0] * 0.82 + g2[0] * 0.18, g1[1] * 0.82 + g2[1] * 0.18),
         (g1[0] * 0.36 + g2[0] * 0.64, g1[1] * 0.36 + g2[1] * 0.64)],
        fill=GOLD_LIGHT, width=5,
    )
    for endpoint in (g1, g2):
        r = 15
        draw.ellipse([endpoint[0] - r, endpoint[1] - r, endpoint[0] + r, endpoint[1] + r],
                     fill=INK)
        draw.ellipse([endpoint[0] - r + 4, endpoint[1] - r + 4,
                      endpoint[0] + r - 4, endpoint[1] + r - 4], fill=GOLD_LIGHT)

    # 剑柄与剑首
    grip_a = guard
    grip_b = geo["grip_end"]
    draw.line([grip_a, grip_b], fill=INK, width=30)
    draw.line([grip_a, grip_b], fill=(30, 56, 92, 255), width=22)
    for step in range(1, 6):
        t = step / 6.0
        gx = grip_a[0] + (grip_b[0] - grip_a[0]) * t
        gy = grip_a[1] + (grip_b[1] - grip_a[1]) * t
        w1 = (gx + perp[0] * 12.0, gy + perp[1] * 12.0)
        w2 = (gx - perp[0] * 12.0, gy - perp[1] * 12.0)
        draw.line([w1, w2], fill=GOLD, width=6)

    pommel = geo["pommel"]
    r = 27
    draw.ellipse([pommel[0] - r, pommel[1] - r, pommel[0] + r, pommel[1] + r], fill=INK)
    draw.ellipse([pommel[0] - r + 5, pommel[1] - r + 5,
                  pommel[0] + r - 5, pommel[1] + r - 5], fill=GOLD)
    draw.ellipse([pommel[0] - 10, pommel[1] - 10, pommel[0] + 10, pommel[1] + 10],
                 fill=CYAN)
    draw.ellipse([pommel[0] - 6, pommel[1] - 6, pommel[0] + 2, pommel[1] + 2],
                 fill=(238, 252, 255, 255))


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    icon = vertical_gradient(S, (9, 17, 32, 255), (22, 47, 82, 255))

    # 中央柔光
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([CX - 430, CY - 430, CX + 430, CY + 430], fill=(46, 132, 214, 130))
    glow = glow.filter(ImageFilter.GaussianBlur(150))
    icon = Image.alpha_composite(icon, glow)

    # 几何纹饰背景：细斜线与角落星屑
    pattern = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    pd = ImageDraw.Draw(pattern)
    for offset in range(-S, S, 96):
        pd.line([(offset, 0), (offset + S, S)], fill=(118, 178, 235, 18), width=2)
    pd.ellipse([60, 60, 220, 220], outline=(122, 188, 240, 30), width=3)
    pd.ellipse([804, 804, 964, 964], outline=(122, 188, 240, 30), width=3)
    icon = Image.alpha_composite(icon, pattern)

    # 圆角徽章边框
    frame = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    fd = ImageDraw.Draw(frame)
    fd.rounded_rectangle([26, 26, S - 26, S - 26], radius=218, outline=GOLD_DARK, width=22)
    fd.rounded_rectangle([26, 26, S - 26, S - 26], radius=218, outline=GOLD, width=13)
    fd.rounded_rectangle([26, 26, S - 26, S - 26], radius=218, outline=GOLD_LIGHT, width=4)
    fd.rounded_rectangle([58, 58, S - 58, S - 58], radius=192, outline=(98, 178, 226, 90), width=3)
    icon = Image.alpha_composite(icon, frame)

    # 圆环外发光
    ring_glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    rgd = ImageDraw.Draw(ring_glow)
    rgd.ellipse([CX - 352, CY - 352, CX + 352, CY + 352], fill=(54, 172, 238, 130))
    ring_glow = ring_glow.filter(ImageFilter.GaussianBlur(58))
    icon = Image.alpha_composite(icon, ring_glow)

    # 圆环底座
    ring = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    rd = ImageDraw.Draw(ring)
    rd.ellipse([CX - 344, CY - 344, CX + 344, CY + 344], fill=(7, 13, 25, 200))
    rd.ellipse([CX - 340, CY - 340, CX + 340, CY + 340], outline=INK, width=48)
    rd.ellipse([CX - 337, CY - 337, CX + 337, CY + 337], outline=GOLD_DARK, width=40)
    rd.ellipse([CX - 334, CY - 334, CX + 334, CY + 334], outline=GOLD, width=28)
    # 环上的高光弧线
    rd.arc([CX - 334, CY - 334, CX + 334, CY + 334], start=198, end=330,
           fill=GOLD_LIGHT, width=9)
    rd.arc([CX - 334, CY - 334, CX + 334, CY + 334], start=20, end=150,
           fill=GOLD_LIGHT, width=6)
    rd.ellipse([CX - 292, CY - 292, CX + 292, CY + 292], outline=(92, 178, 226, 185), width=9)
    rd.ellipse([CX - 282, CY - 282, CX + 282, CY + 282], outline=(188, 236, 255, 105), width=3)
    # 四向节点宝石
    for index, angle in enumerate((270, 0, 90, 180)):
        x, y = polar(angle, 334)
        r_outer = 34
        rd.ellipse([x - r_outer, y - r_outer, x + r_outer, y + r_outer], fill=INK)
        rd.ellipse([x - 27, y - 27, x + 27, y + 27], fill=GOLD)
        rd.ellipse([x - 22, y - 22, x + 22, y + 22], fill=GOLD_DARK)
        rd.ellipse([x - 15, y - 15, x + 15, y + 15], fill=CYAN)
        rd.ellipse([x - 9, y - 11, x + 2, y], fill=(242, 253, 255, 255))
    # 斜向小菱形刻度
    for angle in (45, 135, 225, 315):
        x, y = polar(angle, 334)
        diamond = [(x, y - 17), (x + 12, y), (x, y + 17), (x - 12, y)]
        rd.polygon(diamond, fill=GOLD_LIGHT, outline=GOLD_DARK)
    icon = Image.alpha_composite(icon, ring)

    # 双剑阴影
    shadow_layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    draw_sword(shadow_layer, (CX, CY), 1, shadow=True)
    draw_sword(shadow_layer, (CX, CY), -1, shadow=True)
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(7))
    icon = Image.alpha_composite(icon, shadow_layer)

    # 双剑本体
    swords = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    draw_sword(swords, (CX, CY), 1)
    draw_sword(swords, (CX, CY), -1)
    icon = Image.alpha_composite(icon, swords)

    # 中央星芒徽章
    medallion = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    md = ImageDraw.Draw(medallion)
    md.ellipse([CX - 106, CY - 106, CX + 106, CY + 106], fill=(4, 9, 18, 210))
    md.ellipse([CX - 98, CY - 98, CX + 98, CY + 98], fill=INK)
    md.ellipse([CX - 92, CY - 92, CX + 92, CY + 92], fill=GOLD_DARK)
    md.ellipse([CX - 86, CY - 86, CX + 86, CY + 86], fill=GOLD)
    md.ellipse([CX - 79, CY - 79, CX + 79, CY + 79], fill=GOLD_LIGHT)
    md.ellipse([CX - 72, CY - 72, CX + 72, CY + 72], fill=(12, 25, 44, 255))
    md.ellipse([CX - 64, CY - 64, CX + 64, CY + 64], outline=(106, 198, 240, 230), width=5)
    md.ellipse([CX - 57, CY - 57, CX + 57, CY + 57], fill=(8, 17, 31, 255))
    draw_four_point_star(md, (CX, CY), 55, 16, (252, 253, 250, 255),
                         outline=(124, 214, 246, 235), outline_width=3)
    draw_four_point_star(md, (CX, CY), 27, 9, GOLD, outline=GOLD_DARK, outline_width=2)
    md.ellipse([CX - 8, CY - 8, CX + 8, CY + 8], fill=(124, 226, 252, 255))
    icon = Image.alpha_composite(icon, medallion)

    # 四角星屑
    sparkles = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sparkles)
    for sx, sy, size, color in (
        (208, 236, 17, GOLD_LIGHT),
        (824, 214, 13, CYAN_SOFT),
        (180, 792, 12, CYAN_SOFT),
        (836, 806, 18, GOLD_LIGHT),
        (718, 140, 8, (255, 255, 255, 220)),
        (300, 858, 8, (255, 255, 255, 220)),
    ):
        draw_four_point_star(sd, (sx, sy), size, max(2, size // 4), color)
    icon = Image.alpha_composite(icon, sparkles)

    # 圆角裁剪，保留透明四角
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([18, 18, S - 18, S - 18], radius=228, fill=255)
    icon.putalpha(Image.composite(icon.getchannel("A"), Image.new("L", (S, S), 0), mask))

    icon_256 = icon.resize((256, 256), Image.Resampling.LANCZOS)
    png_path = os.path.join(OUT_DIR, "app_icon.png")
    icon_256.save(png_path, optimize=True)
    ico_path = os.path.join(OUT_DIR, "app_icon.ico")
    icon.save(ico_path, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("saved", png_path)
    print("saved", ico_path)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
