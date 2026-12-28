# -*- coding: utf-8 -*-
"""生成主界面美术资源。

输出：
    game/assets/menu/menu_background.png  880x880 史诗圆环斗场背景
    game/assets/menu/menu_emblem.png      256x256 透明底标题徽记
    game/assets/menu/app_icon.png         由 tools/generate_app_icon.py 生成的应用图标
    game/assets/menu/manifest.json

纯程序化矢量绘制，不依赖外部图片或字体。
运行：python tools/generate_menu_art.py
"""
import json
import math
import os
import random
import sys

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
sys.stdout.reconfigure(encoding="utf-8")

import pygame

pygame.init()
pygame.display.set_mode((1, 1))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "game", "assets", "menu")
W, H = 880, 880
SS = 2


def clampc(value):
    return max(0, min(255, int(round(value))))


def mix(a, b, t):
    t = max(0.0, min(1.0, t))
    return tuple(clampc(a[i] * (1 - t) + b[i] * t) for i in range(3))


def mix4(a, b, t):
    """RGBA 颜色混合。a、b 为 (r,g,b,a)。"""
    t = max(0.0, min(1.0, t))
    return tuple(clampc(a[i] * (1 - t) + b[i] * t) for i in range(4))


class Scene:
    """以 880×880 设计坐标作画，内部 2 倍超采样。"""

    def __init__(self):
        self.surface = pygame.Surface((W * SS, H * SS)).convert()

    def pt(self, point):
        return (int(round(point[0] * SS)), int(round(point[1] * SS)))

    def sw(self, value):
        return max(1, int(round(value * SS)))

    def _surf(self, surface):
        return self.surface if surface is None else surface

    def polygon(self, points, color, surface=None, close=False):
        pygame.draw.polygon(self._surf(surface), color, [self.pt(p) for p in points])

    def line(self, points, color, width=1.0, surface=None, closed=False):
        if len(points) < 2:
            return
        pygame.draw.lines(
            self._surf(surface), color, closed, [self.pt(p) for p in points], self.sw(width),
        )

    def circle(self, center, radius, color, width=0.0, surface=None):
        pygame.draw.circle(
            self._surf(surface), color, self.pt(center), self.sw(radius),
            0 if width <= 0 else self.sw(width),
        )

    def ellipse(self, center, rx, ry, color, width=0.0, surface=None):
        rect = pygame.Rect(0, 0, self.sw(rx * 2), self.sw(ry * 2))
        rect.center = self.pt(center)
        pygame.draw.ellipse(
            self._surf(surface), color, rect, 0 if width <= 0 else self.sw(width),
        )

    def arc(self, center, rx, ry, start_deg, end_deg, color, width=1.0, surface=None, steps=56):
        points = []
        for index in range(steps + 1):
            angle = math.radians(start_deg + (end_deg - start_deg) * index / float(steps))
            points.append((center[0] + math.cos(angle) * rx, center[1] + math.sin(angle) * ry))
        self.line(points, color, width, surface)

    def layer(self):
        return pygame.Surface((W * SS, H * SS), pygame.SRCALPHA)

    def blit(self, surface, position=(0, 0)):
        self.surface.blit(surface, position)

    def vertical_gradient(self, stops, top=0.0, bottom=880.0):
        """在 top..bottom 的最终坐标范围内绘制垂直渐变。top/bottom 以 880 设计坐标计。"""
        for y in range(self.sw(top), self.sw(bottom)):
            t = (y - self.sw(top)) / float(max(1, self.sw(bottom) - self.sw(top) - 1))
            y_design = top + (bottom - top) * t
            tt = (y_design - 0.0) / float(H)
            for index in range(len(stops) - 1):
                if stops[index][0] <= tt <= stops[index + 1][0]:
                    local = (tt - stops[index][0]) / float(stops[index + 1][0] - stops[index][0])
                    color = mix(stops[index][1], stops[index + 1][1], local)
                    break
            else:
                color = stops[-1][1] if tt > stops[-1][0] else stops[0][1]
            pygame.draw.line(self.surface, color, (0, y), (self.surface.get_width(), y))

    def glow(self, center, radius, color, alpha=120, power=1.8, steps=28, additive=False):
        if radius <= 2:
            return
        size = int(radius * 2 * SS) + 2
        layer = pygame.Surface((size, size), pygame.SRCALPHA)
        origin = size // 2
        for index in range(steps, 0, -1):
            t = index / float(steps)
            strength = int(alpha * (1.0 - t) ** power)
            if strength <= 0:
                continue
            pygame.draw.circle(
                layer, (*color[:3], strength), (origin, origin), max(1, int(radius * SS * t)),
            )
        flags = pygame.BLEND_RGB_ADD if additive else 0
        self.surface.blit(
            layer, (int(center[0] * SS - origin), int(center[1] * SS - origin)), special_flags=flags,
        )

    def save(self, filename):
        final = pygame.transform.smoothscale(self.surface, (W, H))
        path = os.path.join(OUT_DIR, filename)
        pygame.image.save(final, path)
        return path


def draw_star(scene, surface, center, radius, color, alpha=220, spikes=4, inner=0.34):
    points = []
    for index in range(spikes * 2):
        angle = -math.pi / 2 + index * math.pi / spikes
        rr = radius if index % 2 == 0 else radius * inner
        points.append((center[0] + math.cos(angle) * rr, center[1] + math.sin(angle) * rr))
    scene.polygon(points, (*color, alpha), surface=surface)


def draw_bird(scene, surface, x, y, size, color):
    scene.line([(x - size, y - size * 0.35), (x - size * 0.42, y - size * 0.55),
               (x, y), (x + size * 0.42, y - size * 0.55), (x + size, y - size * 0.35)],
              color, 1.15, surface=surface)


def draw_cloud(scene, cx, cy, width, height, color, alpha=170,
               rim_color=(255, 194, 120), rim_alpha=80, seed=1):
    rng = random.Random(seed)
    body = scene.layer()
    rim = scene.layer()
    lumps = []
    for index in range(7):
        ox = (index - 3) * width * 0.115 + rng.uniform(-0.025, 0.025) * width
        rx = width * rng.uniform(0.13, 0.22)
        ry = height * rng.uniform(0.35, 0.62)
        oy = cy - height * 0.22 * (1 - abs(index - 3) / 4.0) + rng.uniform(-0.08, 0.08) * height
        lumps.append((cx + ox, oy, rx, ry))
        scene.ellipse((cx + ox, oy), rx, ry, (*color, alpha), surface=body)
    scene.ellipse((cx, cy + height * 0.18), width * 0.5, height * 0.28, (*color, alpha), surface=body)
    for (px, py, rx, ry) in lumps:
        scene.arc((px, py), rx * 0.88, ry * 0.86, 202, 338, (*rim_color, rim_alpha), 2.0,
                  surface=rim, steps=24)
    scene.blit(body, (0, 0))
    scene.blit(rim, (0, 0))


# ---------------------------------------------------------------------------
# 8 个 BOSS 与主界面共用一份背景比例；主界面采用「史诗圆环斗场」主题
# ---------------------------------------------------------------------------
def draw_background():
    scene = Scene()
    # 1) 史诗天空：从深夜蓝到暮色紫，再到金红地平线
    scene.vertical_gradient([
        (0.0, (3, 5, 16)), (0.24, (10, 10, 34)), (0.46, (34, 20, 58)),
        (0.64, (86, 38, 52)), (0.72, (112, 54, 46)), (0.8, (34, 22, 40)),
        (1.0, (4, 5, 12)),
    ])
    # 大气光晕
    scene.glow((700, 166), 430, (255, 128, 62), 92, power=2.3, steps=32)
    scene.glow((700, 166), 270, (255, 190, 112), 96, power=1.8, steps=28)
    scene.glow((700, 620), 340, (255, 136, 76), 52, power=2.0, steps=24)
    scene.glow((190, 300), 360, (60, 46, 140), 58, power=2.2, steps=24)
    scene.glow((520, 560), 420, (120, 40, 90), 38, power=2.1, steps=20)

    # 2) 星空
    stars = scene.layer()
    rng = random.Random(20261218)
    for _ in range(300):
        x = rng.uniform(0, W)
        y = rng.uniform(0, 520)
        if y > 330 and rng.random() < (y - 330) / 300.0:
            continue
        rr = rng.choice((0.55, 0.7, 0.9, 1.1, 1.5, 1.9))
        alpha = rng.randint(50, 220)
        color = rng.choice(((210, 226, 255), (255, 238, 206), (166, 198, 255),
                            (228, 216, 255), (182, 236, 255)))
        scene.circle((x, y), rr, (*color, alpha), surface=stars)
    for _ in range(12):
        x = rng.uniform(40, W - 40)
        y = rng.uniform(30, 320)
        draw_star(scene, stars, (x, y), rng.uniform(2.2, 4.8),
                  (228, 238, 255), rng.randint(130, 220))
    # 斜向流星
    for sx, sy, length in ((90, 110, 70), (430, 70, 50), (820, 120, 62)):
        scene.line([(sx, sy), (sx - length * 0.7, sy + length)], (230, 236, 255, 60), 1.3, surface=stars)
        scene.line([(sx, sy), (sx - length * 0.25, sy + length * 0.36)], (245, 248, 255, 122), 1.4, surface=stars)
    scene.blit(stars, (0, 0))

    # 3) 日蚀 / 黑日王冠：天空中的主光源
    eclipse_c = (700, 166)
    rays = scene.layer()
    for index in range(48):
        angle = index * math.tau / 48.0 + 0.03
        length = 108 + (index * 17 % 13) * 8 + (index * 7 % 5) * 5
        half_width = 0.018 + (index % 3) * 0.006
        color = (255, 214, 150, 40 + (index * 11 % 5) * 18)
        p0 = (eclipse_c[0] + math.cos(angle - half_width) * 106,
              eclipse_c[1] + math.sin(angle - half_width) * 106)
        p1 = (eclipse_c[0] + math.cos(angle) * length, eclipse_c[1] + math.sin(angle) * length)
        p2 = (eclipse_c[0] + math.cos(angle + half_width) * 106,
              eclipse_c[1] + math.sin(angle + half_width) * 106)
        scene.polygon([p0, p1, p2], color, surface=rays)
    for index in range(12):
        angle = index * math.tau / 12.0 + 0.13
        length = 205 + (index % 3) * 22
        p0 = (eclipse_c[0] + math.cos(angle - 0.018) * 112, eclipse_c[1] + math.sin(angle - 0.018) * 112)
        p1 = (eclipse_c[0] + math.cos(angle) * length, eclipse_c[1] + math.sin(angle) * length)
        p2 = (eclipse_c[0] + math.cos(angle + 0.018) * 112, eclipse_c[1] + math.sin(angle + 0.018) * 112)
        scene.polygon([p0, p1, p2], (255, 232, 186, 58 + (index % 2) * 20), surface=rays)
    scene.blit(rays, (0, 0))
    # 月冕外圈
    halo = scene.layer()
    for radius, color, width, alpha in (
        (136, (255, 206, 128), 2.0, 85), (152, (255, 178, 96), 1.4, 55),
        (176, (255, 216, 160), 1.0, 38),
    ):
        scene.circle(eclipse_c, radius, (*color, alpha), width, surface=halo)
    # 倾斜的环形轨道
    scene.arc(eclipse_c, 188, 58, -160, -20, (255, 208, 134, 96), 1.5, surface=halo)
    scene.arc(eclipse_c, 188, 58, 18, 162, (255, 208, 134, 54), 1.5, surface=halo)
    scene.arc(eclipse_c, 214, 72, -128, -42, (124, 196, 255, 54), 1.1, surface=halo)
    scene.blit(halo, (0, 0))
    # 黑日本体
    scene.circle(eclipse_c, 101, (5, 5, 14))
    scene.circle(eclipse_c, 101, (6, 6, 17), 0)
    scene.glow(eclipse_c, 118, (255, 224, 160), 95, power=2.6, steps=18)
    scene.circle(eclipse_c, 104, (255, 214, 148), 2.2)
    scene.circle(eclipse_c, 92, (9, 8, 24), 0)
    scene.circle(eclipse_c, 90, (4, 4, 12), 0)
    # 暗面上的细微纹理
    texture = scene.layer()
    for index in range(8):
        angle0 = -2.7 + index * 0.55
        len_a = 16 + index * 3
        cx = eclipse_c[0] + math.cos(angle0) * (30 + index * 3)
        cy = eclipse_c[1] + math.sin(angle0) * (24 + index * 2)
        scene.arc((cx, cy), len_a, len_a * 0.52, 0, 360, (28, 18, 46, 90), 1.6, surface=texture)
    scene.blit(texture, (0, 0))

    # 3.5) 环绕黑日的远古星环与日冕边缘高光
    astral = scene.layer()
    for rx, ry, rot, color, alpha, width, a0, a1 in (
        (300, 72, -0.28, (255, 214, 150), 54, 1.6, -172, -12),
        (300, 72, -0.28, (146, 206, 255), 42, 1.2, 8, 164),
        (338, 96, -0.28, (255, 198, 126), 35, 1.1, -138, -44),
        (264, 56, -0.28, (130, 204, 255), 40, 1.2, -30, 122),
        (356, 112, -0.28, (196, 156, 255), 30, 1.0, 118, 206),
    ):
        points = []
        for index in range(61):
            theta = math.radians(a0 + (a1 - a0) * index / 60.0)
            ex = math.cos(theta) * rx
            ey = math.sin(theta) * ry
            points.append((eclipse_c[0] + ex * math.cos(rot) - ey * math.sin(rot),
                           eclipse_c[1] + ex * math.sin(rot) + ey * math.cos(rot)))
        scene.line(points, (*color, alpha), width, surface=astral)
    scene.arc(eclipse_c, 102, 102, 18, 154, (255, 232, 180, 150), 3.0, surface=astral)
    scene.arc(eclipse_c, 109, 109, 200, 340, (255, 188, 112, 95), 2.2, surface=astral)
    scene.blit(astral, (0, 0))

    # 4) 云层（贴近月亮和地平线的暗云，上缘被月色照成金边）
    draw_cloud(scene, 350, 198, 420, 66, (12, 12, 36), 150, (255, 186, 110), 42, seed=2)
    draw_cloud(scene, 612, 300, 270, 46, (17, 15, 45), 145, (255, 190, 110), 62, seed=5)
    draw_cloud(scene, 798, 238, 230, 42, (14, 14, 42), 150, (255, 200, 122), 55, seed=7)
    draw_cloud(scene, 560, 84, 250, 40, (7, 8, 28), 160, (150, 170, 255), 35, seed=8)
    draw_cloud(scene, 250, 330, 360, 48, (10, 12, 38), 160, (148, 132, 255), 30, seed=9)
    draw_cloud(scene, 830, 322, 220, 40, (15, 12, 42), 150, (255, 174, 108), 50, seed=12)

    # 5) 远处尖塔与浮空卫城剪影
    far = scene.layer()
    for cx, top, width, peak in ((196, 372, 32, 40), (318, 404, 26, 28), (452, 350, 36, 46),
                                 (596, 330, 28, 36), (902, 354, 38, 52), (100, 420, 30, 34)):
        scene.polygon([(cx - width, 470), (cx - width * 0.65, top), (cx, top - peak),
                       (cx + width * 0.65, top), (cx + width, 470)],
                      (18, 15, 42, 210), surface=far)
        scene.line([(cx - width * 0.2, top * 0.96), (cx, top - peak)], (120, 86, 146, 110), 1.2,
                   surface=far)
        scene.circle((cx, top - peak - 1), 2.2, (255, 204, 134, 190), surface=far)
    scene.blit(far, (0, 0))

    # 6) 斗兽场：巨大的弧形内壁与三层拱廊
    base_y = 722

    def wall_top(x):
        return 408 + 0.00016 * (x - 700) ** 2

    wall_pts = [(x, wall_top(x)) for x in range(-40, 940, 16)]
    wall_pts += [(940, base_y + 2), (-40, base_y + 2)]
    scene.polygon(wall_pts, (16, 15, 38))

    # 三层拱廊（从右向左延展；左侧被 UI 遮挡）
    tiers = [
        (430, 502, 42, 28, 444, 496, (28, 25, 54)),
        (512, 606, 60, 37, 530, 598, (33, 28, 58)),
        (616, 722, 80, 52, 638, 714, (24, 21, 46)),
    ]

    def draw_arch(cx, top_y, bottom_y, width, fill, outline=None, outline_width=1.2,
                  surface=None):
        half = width / 2.0
        cy = top_y + half
        points = [(cx - half, bottom_y), (cx - half, cy)]
        for index in range(0, 25):
            angle = math.pi + math.pi * index / 24.0
            points.append((cx + math.cos(angle) * half, cy + math.sin(angle) * half))
        points.append((cx + half, bottom_y))
        scene.polygon(points, fill, surface=surface)
        if outline is not None:
            scene.line(points, outline, outline_width, surface=surface)
        return points

    for tier_index, (band_top, band_bottom, spacing, arch_w, arch_top, arch_bottom, band_color) in enumerate(tiers):
        scene.polygon([(354, band_top - 4), (908, band_top - 4), (908, band_bottom), (354, band_bottom)],
                      band_color)
        # 上檐与下檐
        scene.line([(354, band_top - 4), (908, band_top - 4)], (146, 106, 102), 2.0)
        scene.line([(354, band_top + 2), (908, band_top + 2)], (62, 46, 80), 1.2)
        scene.line([(354, band_bottom), (908, band_bottom)], (72, 54, 84), 1.6)
        start_x = 354 + spacing * 0.5
        arch_count = 0
        while start_x < 904:
            cx = start_x
            # 拱洞
            arch_fill = (6, 6, 16)
            draw_arch(cx, arch_top, arch_bottom, arch_w, arch_fill, (48, 36, 62), 1.2)
            # 拱内灯与暖窗（少量，形成层次）
            if (tier_index * 7 + arch_count * 5) % 11 in (0, 3, 6) and cx > 430:
                lit = (tier_index + arch_count) % 3
                window_color = (255, 186, 104) if lit != 1 else (130, 212, 255)
                wy = arch_bottom - 18 - (arch_count % 2) * 4
                scene.glow((cx, wy), 22, window_color, 85, steps=8)
                scene.polygon([(cx - 3, wy + 7), (cx, wy - 6), (cx + 3, wy + 7)], window_color)
            # 柱间小壁灯
            if tier_index == 1 and arch_count % 4 == 2:
                lx = cx + spacing * 0.5
                scene.glow((lx, band_top + 10), 16, (255, 154, 82), 90, steps=7)
                scene.circle((lx, band_top + 9), 2.2, (255, 226, 164))
            start_x += spacing
            arch_count += 1
        # 石材裂纹与横向砌缝
        stone_rng = random.Random(100 + tier_index)
        for _ in range(34):
            x0 = stone_rng.uniform(364, 900)
            y0 = stone_rng.uniform(band_top + 4, band_bottom - 4)
            length = stone_rng.uniform(4, 18)
            slope = stone_rng.uniform(-3, 3)
            scene.line([(x0, y0), (x0 + length, y0 + slope)], (36, 28, 56), 0.9)
            if stone_rng.random() < 0.2:
                scene.line([(x0, y0), (x0 + 5, y0 - 6)], (20, 16, 36), 1.0)

    # 顶檐与女儿墙
    scene.line([(340, 416), (912, 416)], (224, 164, 104), 2.4)
    scene.line([(340, 424), (912, 424)], (164, 120, 106), 1.3)
    for x in range(356, 904, 22):
        top = wall_top(x)
        scene.polygon([(x - 6, 424), (x - 6, 412), (x + 6, 412), (x + 6, 424)], (36, 29, 60))
        scene.line([(x - 6, 412), (x + 6, 412)], (226, 174, 112), 1.2)

    # 7) 观众剪影（顶层回廊）
    crowd = scene.layer()
    crowd_rng = random.Random(52)
    for _ in range(92):
        x = crowd_rng.uniform(372, 900)
        if 588 < x < 610 or 788 < x < 868:
            continue
        base = 412
        h = crowd_rng.uniform(7, 12)
        color = (6, 6, 15, 230)
        scene.circle((x, base - h * 0.72), h * 0.24, color, surface=crowd)
        scene.polygon([(x - h * 0.34, base), (x - h * 0.24, base - h * 0.62),
                       (x + h * 0.24, base - h * 0.62), (x + h * 0.34, base)], color, surface=crowd)
        if crowd_rng.random() < 0.35:
            scene.line([(x - h * 0.2, base - h * 0.5), (x - h * 0.2, base - h * 1.02)],
                       (222, 174, 120, 90), 0.8, surface=crowd)
    scene.blit(crowd, (0, 0))

    # 8) 旗帜（三角小旗）
    for index, x in enumerate(range(366, 894, 44)):
        color = ((176, 46, 68) if index % 3 == 0 else ((228, 182, 108) if index % 3 == 1 else (36, 132, 154)))
        scene.line([(x, 412), (x, 400)], (38, 30, 52), 1.2)
        scene.polygon([(x, 400), (x + 18, 407), (x, 414)], color)
        scene.line([(x, 400), (x + 18, 407)], (255, 228, 180), 0.8)

    # 9) 两座塔楼
    def draw_tower(cx, width, body_top, spire_peak, banner_colors, seed=1):
        rng_t = random.Random(seed)
        # 塔身
        scene.polygon([(cx - width / 2, base_y), (cx - width / 2, body_top),
                       (cx + width / 2, body_top), (cx + width / 2, base_y)], (25, 21, 49))
        # 侧向受光与阴影
        scene.polygon([(cx + width * 0.12, base_y), (cx + width * 0.12, body_top),
                       (cx + width / 2, body_top), (cx + width / 2, base_y)], (36, 28, 62))
        scene.line([(cx + width / 2, base_y), (cx + width / 2, body_top)], (230, 170, 112), 2.0)
        scene.line([(cx - width / 2, base_y), (cx - width / 2, body_top)], (16, 13, 34), 2.0)
        # 石缝与竖向壁柱
        for offset in (-width * 0.3, width * 0.06, width * 0.33):
            scene.line([(cx + offset, body_top + 12), (cx + offset, base_y - 6)], (16, 14, 34), 1.4)
        for ty in range(int(body_top) + 28, base_y - 20, 34):
            scene.line([(cx - width / 2, ty), (cx + width / 2, ty)], (44, 32, 68), 1.1)
        # 顶部城垛
        scene.polygon([(cx - width / 2 - 5, body_top), (cx - width / 2 - 5, body_top - 10),
                       (cx + width / 2 + 5, body_top - 10), (cx + width / 2 + 5, body_top)],
                      (38, 29, 62))
        for offset in range(int(-width / 2 - 2), int(width / 2 + 2), 15):
            scene.polygon([(cx + offset, body_top - 10), (cx + offset, body_top - 23),
                           (cx + offset + 8, body_top - 23), (cx + offset + 8, body_top - 10)],
                          (34, 26, 58))
            scene.line([(cx + offset, body_top - 23), (cx + offset + 8, body_top - 23)],
                       (222, 166, 110), 1.0)
        # 尖顶
        scene.polygon([(cx - width / 2 - 8, body_top - 23), (cx, spire_peak),
                       (cx + width / 2 + 8, body_top - 23)], (13, 13, 32))
        scene.line([(cx - width / 2 - 8, body_top - 23), (cx, spire_peak)], (150, 114, 124), 1.6)
        scene.line([(cx, spire_peak), (cx + width / 2 + 8, body_top - 23)], (66, 46, 80), 1.6)
        for k in range(4):
            t = (k + 1) / 5.0
            lx = cx - (width / 2 + 8) * (1 - t)
            rx = cx + (width / 2 + 8) * (1 - t)
            ly = (body_top - 23) + (spire_peak - (body_top - 23)) * t
            scene.line([(lx, ly), (rx, ly)], (38, 28, 58), 1.0)
        # 尖顶灯
        scene.glow((cx, spire_peak), 40, (255, 168, 84), 100, steps=12)
        scene.circle((cx, spire_peak - 1), 4.2, (255, 232, 176))
        scene.polygon([(cx - 3, spire_peak - 4), (cx, spire_peak - 18), (cx + 3, spire_peak - 4)],
                      (255, 214, 128))
        # 窗洞与暖灯
        for k, wy in enumerate((body_top + 54, body_top + 124, body_top + 200)):
            sw_ = max(9, width * 0.26)
            draw_arch(cx - width * 0.12, wy, wy + 44, sw_, (7, 7, 17), (62, 42, 68), 1.0)
            if k == 1:
                scene.glow((cx - width * 0.12, wy + 30), 24, (255, 164, 86), 90, steps=7)
                scene.polygon([(cx - width * 0.12 - 3, wy + 36), (cx - width * 0.12, wy + 20),
                               (cx - width * 0.12 + 3, wy + 36)], (255, 208, 130))
        # 旗
        bc = banner_colors
        banner_top = body_top + 26
        banner_bottom = body_top + width * 2.55
        bw = width * 0.52
        bx = cx
        scene.polygon([(bx - bw / 2, banner_top), (bx + bw / 2, banner_top),
                       (bx + bw / 2, banner_bottom - 18), (bx + bw * 0.2, banner_bottom),
                       (bx, banner_bottom - 16), (bx - bw * 0.2, banner_bottom),
                       (bx - bw / 2, banner_bottom - 18)], bc[0])
        scene.line([(bx - bw / 2, banner_top + 2), (bx - bw / 2, banner_bottom - 18)],
                   bc[1], 1.6)
        scene.line([(bx + bw / 2, banner_top + 2), (bx + bw / 2, banner_bottom - 18)],
                   bc[1], 1.6)
        scene.line([(bx - bw / 2, banner_top), (bx + bw / 2, banner_top)], bc[1], 2.2)
        scene.line([(bx - bw * 0.15, banner_top + 12), (bx - bw * 0.15, banner_bottom - 34)],
                   bc[2], 1.2)
        scene.line([(bx + bw * 0.15, banner_top + 12), (bx + bw * 0.15, banner_bottom - 34)],
                   bc[2], 1.2)
        # 旗上金色环徽
        ey = banner_top + (banner_bottom - banner_top) * 0.42
        scene.glow((bx, ey), 30, (255, 194, 102), 100, steps=8)
        scene.circle((bx, ey), 10, bc[1], 2.2)
        scene.polygon([(bx, ey - 9), (bx + 3, ey - 3), (bx + 9, ey), (bx + 3, ey + 3),
                       (bx, ey + 9), (bx - 3, ey + 3), (bx - 9, ey), (bx - 3, ey - 3)], bc[1])
        scene.circle((bx, ey), 3.6, (20, 14, 32))

    draw_tower(570, 62, 286, 226, ((120, 24, 46), (240, 196, 112), (80, 14, 30)), seed=3)
    draw_tower(830, 74, 246, 166, ((138, 28, 52), (255, 214, 138), (78, 14, 30)), seed=4)

    # 10) 顶檐两尊翼卫神像（黑金剪影，背光）
    def draw_guardian(cx, ground_y, height, rim=(255, 198, 124), color=(8, 8, 21)):
        # 基座
        scene.polygon([(cx - height * 0.24, ground_y + 16), (cx - height * 0.18, ground_y),
                       (cx + height * 0.18, ground_y), (cx + height * 0.24, ground_y + 16)],
                      (26, 21, 46))
        scene.line([(cx - height * 0.18, ground_y), (cx + height * 0.18, ground_y)], rim, 1.4)
        # 双翼（在躯干后）
        for side in (-1, 1):
            root = (cx + side * height * 0.10, ground_y - height * 0.62)
            mid1 = (cx + side * height * 0.34, ground_y - height * 0.86)
            tip1 = (cx + side * height * 0.55, ground_y - height * 1.22)
            mid2 = (cx + side * height * 0.44, ground_y - height * 0.64)
            tip2 = (cx + side * height * 0.74, ground_y - height * 0.86)
            mid3 = (cx + side * height * 0.38, ground_y - height * 0.42)
            tip3 = (cx + side * height * 0.64, ground_y - height * 0.5)
            scene.polygon([root, mid1, tip1, (cx + side * height * 0.45, ground_y - height * 1.06), mid2],
                          color)
            scene.polygon([root, mid2, tip2, (cx + side * height * 0.5, ground_y - height * 0.74), mid3],
                          color)
            scene.polygon([root, mid3, tip3, (cx + side * height * 0.48, ground_y - height * 0.58)],
                          color)
            scene.line([tip1, (cx + side * height * 0.45, ground_y - height * 1.06), mid2, tip2],
                       rim, 1.2)
            scene.line([mid3, tip3], rim, 1.0)
            for k in range(3):
                scene.line([(cx + side * height * (0.28 + 0.06 * k), ground_y - height * (0.76 - 0.05 * k)),
                            (cx + side * height * (0.46 + 0.04 * k), ground_y - height * (0.98 - 0.04 * k))],
                           (54, 38, 66), 1.0)
        shoulder_y = ground_y - height * 0.66
        hip_y = ground_y - height * 0.28
        head_y = ground_y - height * 0.8
        # 长袍/躯干
        scene.polygon([(cx - height * 0.18, shoulder_y), (cx + height * 0.18, shoulder_y),
                       (cx + height * 0.28, ground_y), (cx - height * 0.28, ground_y)], color)
        scene.polygon([(cx - height * 0.12, hip_y), (cx + height * 0.12, hip_y),
                       (cx + height * 0.2, ground_y), (cx - height * 0.2, ground_y)], (14, 12, 30))
        # 手臂
        scene.line([(cx + height * 0.15, shoulder_y + height * 0.05),
                    (cx + height * 0.28, shoulder_y + height * 0.26)], color, height * 0.065)
        scene.line([(cx - height * 0.15, shoulder_y + height * 0.05),
                    (cx - height * 0.28, shoulder_y + height * 0.22)], color, height * 0.065)
        # 右手举剑
        scene.line([(cx + height * 0.28, shoulder_y + height * 0.08),
                    (cx + height * 0.34, ground_y - height * 1.32)], (20, 17, 36), height * 0.033)
        scene.polygon([(cx + height * 0.34, ground_y - height * 1.5),
                       (cx + height * 0.28, ground_y - height * 1.3),
                       (cx + height * 0.4, ground_y - height * 1.3)], rim)
        # 左手长矛
        scene.line([(cx - height * 0.29, ground_y - height * 0.02),
                    (cx - height * 0.34, ground_y - height * 1.28)], (18, 15, 32), height * 0.03)
        scene.polygon([(cx - height * 0.34, ground_y - height * 1.48),
                       (cx - height * 0.4, ground_y - height * 1.26),
                       (cx - height * 0.28, ground_y - height * 1.26)], rim)
        # 头盔与头
        scene.circle((cx, head_y), height * 0.085, color)
        scene.polygon([(cx - height * 0.08, head_y - height * 0.02),
                       (cx, head_y - height * 0.16),
                       (cx + height * 0.08, head_y - height * 0.02)], color)
        scene.line([(cx, head_y - height * 0.15), (cx, head_y - height * 0.25)], rim, 1.2)
        # 轮廓受光
        scene.line([(cx + height * 0.17, shoulder_y + height * 0.01),
                    (cx + height * 0.27, ground_y - height * 0.02)], rim, 1.4)
        scene.line([(cx, head_y - height * 0.1), (cx + height * 0.06, head_y + height * 0.03)], rim, 1.2)
        # 胸口圣火
        scene.glow((cx, shoulder_y + height * 0.16), height * 0.24, (255, 200, 128), 80, steps=8)
        scene.circle((cx, shoulder_y + height * 0.16), height * 0.035, (255, 232, 178))

    draw_guardian(644, 416, 86)
    draw_guardian(756, 416, 86)

    # 11) 中央王门：巨大尖拱门，内部涌出金色光潮
    # 外框
    outer_points = draw_arch(700, 474, 724, 204, (27, 23, 50), (182, 136, 104), 2.6)
    draw_arch(700, 492, 724, 176, (18, 16, 38), (94, 68, 86), 1.4)
    # 门内暖光
    draw_arch(700, 506, 722, 154, (80, 46, 32), None)
    draw_arch(700, 520, 722, 138, (190, 120, 60), None)
    draw_arch(700, 535, 722, 120, (242, 174, 92), None)
    draw_arch(700, 550, 722, 98, (255, 218, 148), None)
    draw_arch(700, 566, 722, 72, (255, 242, 208), None)
    scene.glow((700, 614), 155, (255, 178, 96), 120, power=1.7, steps=20)
    scene.glow((700, 650), 230, (255, 148, 80), 74, power=1.9, steps=22)
    # 门内光纹：竖直的符文柱与旋涡
    door_fx = scene.layer()
    for ox in (-54, -28, 0, 28, 54):
        scene.line([(700 + ox, 640), (700 + ox * 0.9, 716)], (255, 232, 184, 85), 1.4, surface=door_fx)
    for rr in (34, 48, 64):
        scene.arc((700, 606), rr, rr * 1.35, 0, 360, (255, 240, 200, 72), 1.2, surface=door_fx)
    scene.blit(door_fx, (0, 0))
    # 敞开的深色门扇
    for side in (-1, 1):
        x0 = 700 + side * 73
        x1 = 700 + side * 55
        scene.polygon([(x0, 590), (x1, 576), (x1, 718), (x0, 708)], (36, 22, 30))
        scene.line([(x0, 590), (x1, 576)], (248, 194, 120), 2.2)
        scene.line([(x0, 590), (x0, 708)], (186, 130, 94), 1.4)
        for py in (620, 654, 688):
            scene.line([(x1, py), (x0, py + 4)], (80, 46, 46), 2.0)
            scene.circle((x1 + side * 2, py + 12), 2.4, (255, 206, 128))
    # 门拱顶饰：金环 + 星
    scene.glow((700, 472), 38, (255, 192, 104), 110, steps=9)
    scene.circle((700, 472), 15, (28, 20, 36))
    scene.circle((700, 472), 15, (255, 206, 130), 3.0)
    scene.polygon([(700, 461), (704, 469), (713, 472), (704, 475), (700, 484),
                   (696, 475), (687, 472), (696, 469)], (255, 222, 158))
    # 拱门两侧的火盆
    for bx, by in ((584, 538), (816, 510)):
        scene.line([(bx, by + 34), (bx, by)], (28, 20, 42), 3.0)
        scene.polygon([(bx - 18, by), (bx + 18, by), (bx + 10, by + 12), (bx - 10, by + 12)],
                      (58, 34, 38))
        scene.glow((bx, by - 12), 48, (255, 146, 72), 100, steps=10)
        for k in (-1, 0, 1):
            scene.polygon([(bx + k * 9 - 4, by - 2), (bx + k * 7, by - 28 - abs(k) * 7),
                           (bx + k * 9 + 4, by - 2)], (255, 178, 84))
            scene.polygon([(bx + k * 9 - 2, by - 2), (bx + k * 7, by - 17 - abs(k) * 5),
                           (bx + k * 9 + 2, by - 2)], (255, 232, 168))

    # 12) 拱廊上方的守卫像与旗帜之间的小灯火
    for lx, ly in ((470, 436), (520, 436), (688, 436), (712, 436)):
        scene.glow((lx, ly), 20, (255, 166, 90), 90, steps=7)
        scene.circle((lx, ly), 2.2, (255, 230, 170))

    # 13) 斗技场地面：暗色沙石与巨型法阵
    scene.vertical_gradient([(0.82, (28, 22, 38)), (0.9, (16, 14, 26)), (1.0, (4, 5, 12))],
                            top=722, bottom=880)
    floor_fx = scene.layer()
    # 透视石缝
    for tx in range(380, 1000, 36):
        scene.line([(700, 722), (tx, 880)], (4, 4, 10, 80), 1.2, surface=floor_fx)
    for ty, rx in ((748, 330), (782, 430), (826, 560), (872, 720)):
        scene.arc((540, 930), rx, 200, 180, 360, (4, 4, 9, 90), 1.0, surface=floor_fx)
    scene.blit(floor_fx, (0, 0))
    # 入口光潮
    spill = scene.layer()
    scene.polygon([(640, 722), (760, 722), (980, 880), (300, 880)], (255, 170, 90, 24), surface=spill)
    scene.polygon([(662, 722), (738, 722), (880, 880), (450, 880)], (255, 196, 116, 28), surface=spill)
    scene.blit(spill, (0, 0))
    # 地面金/青双环法阵
    magic = scene.layer()
    for rx, ry, color, width, alpha in (
        (498, 180, (250, 202, 120), 2.2, 105), (440, 154, (104, 210, 255), 1.5, 72),
        (372, 128, (250, 202, 120), 1.2, 72), (286, 96, (112, 214, 255), 1.1, 58),
    ):
        scene.ellipse((520, 912), rx, ry, (*color, alpha), width, surface=magic)
    for index in range(40):
        angle = math.radians(index * 9)
        x = 520 + math.cos(angle) * 498
        y = 912 + math.sin(angle) * 180
        if y > 878:
            continue
        scene.line([(x, y), (520 + math.cos(angle) * 470, 912 + math.sin(angle) * 168)],
                   (255, 224, 158, 110), 1.2, surface=magic)
    # 中央小法阵
    for rx, ry, color, alpha in ((90, 38, (255, 214, 140), 90), (60, 25, (120, 222, 255), 80),
                                  (30, 12, (255, 240, 200), 90)):
        scene.ellipse((540, 856), rx, ry, (*color, alpha), 1.4, surface=magic)
    scene.blit(magic, (0, 0))
    # 门前台阶
    for index in range(4):
        ty = 707 + index * 12
        half = 82 + index * 14
        scene.polygon([(700 - half, ty), (700 + half, ty),
                       (700 + half + 14, ty + 13), (700 - half - 14, ty + 13)],
                      (36 + index * 4, 28 + index * 2, 46 + index * 2))
        scene.line([(700 - half, ty), (700 + half, ty)], (236, 184, 112), 1.8)
        scene.line([(700 - half - 14, ty + 13), (700 + half + 14, ty + 13)], (14, 12, 26), 1.2)

    # 14) 地面上的斗士剪影与战旗
    def draw_fighter(x, ground, height, body_color, rim_color, weapon="spear", cape=False, flag=None):
        hip_y = ground - height * 0.42
        shoulder_y = ground - height * 0.78
        head_y = ground - height * 0.9
        head_r = max(2.0, height * 0.085)
        if cape:
            scene.polygon([(x - height * 0.12, shoulder_y + height * 0.02),
                           (x - height * 0.34, ground - height * 0.08),
                           (x - height * 0.02, ground - height * 0.16)], body_color)
        # 腿
        scene.line([(x - height * 0.08, hip_y), (x - height * 0.14, ground)], body_color, height * 0.105)
        scene.line([(x + height * 0.08, hip_y), (x + height * 0.13, ground)], body_color, height * 0.105)
        # 躯干
        scene.polygon([(x - height * 0.22, shoulder_y), (x + height * 0.22, shoulder_y),
                       (x + height * 0.13, hip_y), (x - height * 0.13, hip_y)], body_color)
        # 手臂
        scene.line([(x - height * 0.2, shoulder_y + height * 0.06), (x - height * 0.28, hip_y + height * 0.06)],
                   body_color, height * 0.075)
        scene.line([(x + height * 0.2, shoulder_y + height * 0.06), (x + height * 0.29, shoulder_y + height * 0.26)],
                   body_color, height * 0.075)
        scene.circle((x, head_y), head_r, body_color)
        scene.polygon([(x - head_r, head_y - head_r * 0.25), (x, head_y - head_r * 1.7),
                       (x + head_r, head_y - head_r * 0.25)], body_color)
        rim_w = max(1.0, height * 0.035)
        scene.line([(x + height * 0.21, shoulder_y + height * 0.02),
                    (x + height * 0.12, hip_y - 1)], rim_color, rim_w)
        scene.line([(x + head_r * 0.3, head_y - head_r), (x + head_r * 0.6, head_y - head_r * 0.2)],
                   rim_color, rim_w)
        wx = x + height * 0.3
        if weapon == "spear":
            scene.line([(wx - height * 0.02, ground - height * 0.02), (wx, ground - height * 1.34)],
                       body_color, height * 0.035)
            scene.polygon([(wx, ground - height * 1.52), (wx - height * 0.06, ground - height * 1.3),
                           (wx + height * 0.06, ground - height * 1.3)], rim_color)
        elif weapon == "sword":
            scene.line([(wx - height * 0.03, ground - height * 0.22), (wx + height * 0.16, ground - height * 1.02)],
                       rim_color, height * 0.045)
            scene.line([(wx - height * 0.12, ground - height * 0.26), (wx + height * 0.08, ground - height * 0.32)],
                       body_color, height * 0.045)
        elif weapon == "staff":
            scene.line([(wx, ground), (wx - height * 0.02, ground - height * 1.28)],
                       body_color, height * 0.04)
            scene.glow((wx - height * 0.02, ground - height * 1.38), height * 0.4, rim_color, 120, steps=7)
            scene.circle((wx - height * 0.02, ground - height * 1.38), height * 0.08, rim_color)
        if flag:
            scene.line([(x - height * 0.32, ground - height * 0.1), (x - height * 0.34, shoulder_y - height * 0.85)],
                       body_color, height * 0.04)
            scene.polygon([(x - height * 0.34, shoulder_y - height * 0.82),
                           (x - height * 0.05, shoulder_y - height * 0.68),
                           (x - height * 0.34, shoulder_y - height * 0.44)], flag)
            scene.line([(x - height * 0.34, shoulder_y - height * 0.82),
                        (x - height * 0.05, shoulder_y - height * 0.68)], (255, 214, 140), height * 0.028)

    warriors = (
        (598, 790, 33, (12, 10, 26), (255, 192, 118), "sword", True, None),
        (628, 802, 26, (10, 10, 24), (122, 218, 255), "staff", False, None),
        (664, 790, 29, (14, 12, 30), (255, 206, 134), "spear", True, None),
        (704, 812, 23, (10, 9, 22), (128, 220, 255), "sword", False, None),
        (746, 798, 28, (13, 11, 28), (255, 194, 122), "spear", True, None),
        (776, 820, 24, (10, 10, 24), (196, 158, 255), "staff", False, None),
        (812, 786, 31, (15, 12, 28), (255, 190, 118), "sword", True, None),
        (842, 822, 27, (11, 10, 24), (240, 204, 132), "spear", True, (132, 28, 48)),
        (590, 848, 27, (9, 9, 22), (137, 216, 255), "staff", True, None),
        (662, 850, 24, (12, 10, 26), (255, 200, 128), "sword", False, None),
        (792, 852, 25, (10, 9, 22), (255, 192, 118), "spear", True, None),
    )
    for x, gy, h, body, rim, weapon, cape, flag in warriors:
        scene.glow((x, gy - h * 0.45), h * 0.8, rim, 35, steps=6)
        draw_fighter(x, gy, h, body, rim, weapon, cape, flag)

    # 16) 飞鸟与龙影
    birds = scene.layer()
    for bx, by, size in ((520, 246, 7), (544, 232, 5), (480, 210, 5), (600, 190, 6),
                         (780, 330, 8), (820, 300, 5), (868, 260, 6), (450, 178, 4),
                         (900, 174, 7), (360, 280, 5)):
        draw_bird(scene, birds, bx, by, size, (5, 5, 14, 210))
    scene.blit(birds, (0, 0))

    # 17) 空气光束（从黑日洒向斗场）
    lite = scene.layer()
    for points, color, alpha in (
        ([(650, 180), (760, 180), (1040, 880), (600, 880)], (255, 204, 130), 13),
        ([(690, 180), (715, 180), (860, 880), (700, 880)], (255, 222, 170), 11),
        ([(590, 200), (626, 200), (760, 880), (360, 880)], (170, 170, 255), 9),
    ):
        scene.polygon(points, (*color, alpha), surface=lite)
    scene.blit(lite, (0, 0))

    # 18) 火星、灰烬与金色微尘
    particles = scene.layer()
    prng = random.Random(741)
    for _ in range(110):
        x = prng.uniform(20, W - 20)
        y = prng.uniform(170, 850)
        rr = prng.uniform(0.7, 2.3)
        color = prng.choice(((255, 190, 110), (255, 144, 80), (255, 226, 170),
                             (168, 150, 255), (140, 218, 255)))
        alpha = prng.randint(90, 220)
        scene.circle((x, y), rr, (*color, alpha), surface=particles)
        if rr > 1.6 and prng.random() < 0.5:
            scene.line([(x, y), (x + prng.uniform(-6, 6), y - prng.uniform(8, 22))],
                       (*color, max(20, alpha - 90)), 1.0, surface=particles)
    for _ in range(10):
        x = prng.uniform(560, 860)
        y = prng.uniform(440, 740)
        scene.glow((x, y), prng.uniform(14, 26), (255, 170, 90), 90, steps=7)
    scene.blit(particles, (0, 0))

    # 19) 薄雾与暗角：把四周压暗，让中间的光更像史诗场景
    fog = scene.layer()
    for cx, cy, rx, ry, color, alpha in (
        (120, 760, 380, 120, (14, 20, 54), 70), (460, 830, 540, 120, (20, 26, 60), 80),
        (820, 760, 280, 110, (52, 30, 58), 65), (650, 880, 520, 110, (16, 18, 46), 85),
    ):
        scene.ellipse((cx, cy), rx, ry, (*color, alpha), surface=fog)
    scene.blit(fog, (0, 0))
    # 左侧压暗，给 UI 面板与标题留出阅读区
    shade = scene.layer()
    for x in range(0, 620, 6):
        t = max(0.0, 1.0 - x / 620.0)
        alpha = int(150 * (t ** 1.6))
        pygame.draw.line(
            shade, (2, 3, 10, alpha),
            (int(x * SS), 0), (int(x * SS), int(H * SS)),
            int(6 * SS),
        )
    scene.blit(shade, (0, 0))
    # 暗角
    vignette = scene.layer()
    for radius, alpha in ((680, 16), (610, 26), (540, 38)):
        rect = pygame.Rect(0, 0, int(radius * 2 * SS), int(radius * 2 * 0.82 * SS))
        rect.center = scene.pt((440, 430))
        pygame.draw.ellipse(vignette, (0, 2, 8, alpha), rect, int(120 * SS))
    scene.blit(vignette, (0, 0))

    path = scene.save("menu_background.png")
    return path


def draw_emblem():
    scale = 3
    size = 256
    canvas = pygame.Surface((size * scale, size * scale), pygame.SRCALPHA)
    c = size * scale // 2

    def pt(x, y):
        return (int(round(c + x * scale)), int(round(c + y * scale)))

    def sw(value):
        return max(1, int(round(value * scale)))

    # 外发光与底板
    for radius, color, alpha in ((124, (90, 180, 255), 80), (112, (255, 212, 130), 80)):
        layer = pygame.Surface((size * scale, size * scale), pygame.SRCALPHA)
        for index in range(18, 0, -1):
            t = index / 18.0
            rr = int(radius * scale * t)
            a = int(alpha * (1 - t) ** 1.7)
            if a > 0:
                pygame.draw.circle(layer, (*color, a), (c, c), rr)
        canvas.blit(layer, (0, 0))
    pygame.draw.circle(canvas, (7, 13, 28, 255), pt(0, 0), sw(102))
    for radius, color in ((98, (22, 40, 68)), (86, (10, 20, 40)), (64, (8, 15, 32))):
        pygame.draw.circle(canvas, (*color, 255), pt(0, 0), sw(radius))
    # 外金环
    pygame.draw.circle(canvas, (238, 198, 110), pt(0, 0), sw(108), sw(8))
    pygame.draw.circle(canvas, (255, 236, 176), pt(0, 0), sw(108), sw(2))
    pygame.draw.circle(canvas, (120, 158, 214), pt(0, 0), sw(116), sw(2))
    # 内蓝环
    pygame.draw.circle(canvas, (108, 194, 255), pt(0, 0), sw(88), sw(3))
    pygame.draw.circle(canvas, (24, 60, 98), pt(0, 0), sw(82), sw(2))
    # 环上节点
    for index in range(8):
        angle = index * math.tau / 8.0 - math.pi / 2
        gx = math.cos(angle) * 108
        gy = math.sin(angle) * 108
        color = (255, 214, 130) if index % 2 == 0 else (130, 225, 255)
        pygame.draw.circle(canvas, (8, 14, 28), pt(gx, gy), sw(6))
        pygame.draw.circle(canvas, color, pt(gx, gy), sw(4))
        pygame.draw.circle(canvas, (255, 255, 255), pt(gx - 1, gy - 1), sw(1.2))
    # 轨道椭圆
    orbit = pygame.Rect(0, 0, sw(160), sw(58))
    orbit.center = pt(0, 4)
    pygame.draw.ellipse(canvas, (255, 206, 120), orbit, sw(2))
    # 星芒（外圈四角）
    for angle_deg in (0, 90, 180, 270):
        angle = math.radians(angle_deg)
        tip = pt(math.cos(angle) * 64, math.sin(angle) * 64)
        side_a = pt(math.cos(angle + math.pi / 2) * 10, math.sin(angle + math.pi / 2) * 10)
        side_b = pt(math.cos(angle - math.pi / 2) * 10, math.sin(angle - math.pi / 2) * 10)
        pygame.draw.polygon(canvas, (124, 196, 255), [side_a, tip, side_b])
        pygame.draw.polygon(canvas, (198, 232, 255), [side_a, tip, side_b], sw(1))
    # 中心星盘
    star_points = []
    for index in range(16):
        angle = -math.pi / 2 + index * math.pi / 8.0
        rr = 48 if index % 4 == 0 else (24 if index % 2 == 0 else 17)
        star_points.append(pt(math.cos(angle) * rr, math.sin(angle) * rr))
    pygame.draw.polygon(canvas, (224, 244, 255), star_points)
    pygame.draw.polygon(canvas, (96, 156, 220), star_points, sw(2))
    for index in range(16):
        angle = -math.pi / 2 + index * math.pi / 8.0
        rr = 44 if index % 4 == 0 else (21 if index % 2 == 0 else 15)
        if index % 4 == 0:
            pygame.draw.line(canvas, (255, 255, 255), pt(0, 0),
                             pt(math.cos(angle) * rr, math.sin(angle) * rr), sw(2))
    pygame.draw.circle(canvas, (238, 198, 110), pt(0, 0), sw(14))
    pygame.draw.circle(canvas, (255, 244, 194), pt(0, 0), sw(10))
    pygame.draw.circle(canvas, (14, 24, 44), pt(0, 0), sw(5))

    final = pygame.transform.smoothscale(canvas, (size, size))
    path = os.path.join(OUT_DIR, "menu_emblem.png")
    pygame.image.save(final, path)
    return path


def make_app_background():
    """由主视觉派生的通用界面底图：柔化并压暗，供图鉴 / 闯关 / 设置等界面共用。"""
    source_path = os.path.join(OUT_DIR, "menu_background.png")
    source = pygame.image.load(source_path).convert()
    soft = pygame.transform.smoothscale(
        pygame.transform.smoothscale(source, (220, 220)), (W, H),
    )
    result = soft.copy()
    tint = pygame.Surface((W, H), pygame.SRCALPHA)
    tint.fill((4, 9, 20, 188))
    result.blit(tint, (0, 0))
    # 上下再压暗，保证各界面标题与底部提示清晰
    shade = pygame.Surface((W, H), pygame.SRCALPHA)
    for y in range(H):
        distance = min(y, H - 1 - y) / float(H // 2)
        alpha = int(72 * max(0.0, 1.0 - distance) ** 1.6)
        if alpha > 0:
            pygame.draw.line(shade, (1, 3, 10, alpha), (0, y), (W, y))
    result.blit(shade, (0, 0))
    path = os.path.join(OUT_DIR, "app_background.png")
    pygame.image.save(result, path)
    return path


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    bg_path = draw_background()
    emblem_path = draw_emblem()
    app_bg_path = make_app_background()
    manifest = {
        "asset_set": "main_menu",
        "engine": "pygame",
        "source": "procedural vector illustration",
        "generator": "tools/generate_menu_art.py",
        "app_icon_generator": "tools/generate_app_icon.py",
        "license": "project-original",
        "items": {
            "menu_background": {
                "file": "menu_background.png",
                "size": [880, 880],
                "concept": "史诗圆环斗场：黑日食与星环、巨型三层拱廊斗兽场、双塔与翼卫神像、王门光潮、近景斗士剪影与地面法阵",
            },
            "menu_emblem": {
                "file": "menu_emblem.png",
                "size": [256, 256],
                "transparent": True,
                "concept": "金蓝圆环星盘徽记：外金环、节点宝石、内蓝环与八芒星",
            },
            "app_background": {
                "file": "app_background.png",
                "size": [880, 880],
                "concept": "主视觉派生的通用界面底图：柔化压暗的史诗斗场，用于图鉴、闯关、设置等界面",
            },
            "app_icon": {
                "file": "app_icon.png",
                "ico": "app_icon.ico",
                "size": [256, 256],
                "transparent": True,
                "concept": "深蓝圆角徽章：金色圆环赛场、双剑交叉与中央星芒宝石",
            },
        },
    }
    with open(os.path.join(OUT_DIR, "manifest.json"), "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, ensure_ascii=False, indent=2)
    print("saved", os.path.relpath(bg_path, ROOT))
    print("saved", os.path.relpath(emblem_path, ROOT))
    print("saved", os.path.relpath(app_bg_path, ROOT))


if __name__ == "__main__":
    main()
