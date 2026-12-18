# -*- coding: utf-8 -*-
"""生成主界面美术资源。

输出：
    game/assets/menu/menu_background.png  880x880 暗夜圆环斗场背景
    game/assets/menu/menu_emblem.png      256x256 透明底标题徽记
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


def add_glow(surface, center, radius, color, alpha=120, power=1.8, steps=24):
    if radius <= 2:
        return
    layer = pygame.Surface((radius * 2, radius * 2), pygame.SRCALPHA)
    for index in range(steps, 0, -1):
        t = index / float(steps)
        strength = int(alpha * (1.0 - t) ** power)
        if strength <= 0:
            continue
        pygame.draw.circle(layer, (*color[:3], strength), (radius, radius), int(radius * t))
    surface.blit(layer, (int(center[0] - radius), int(center[1] - radius)))


def draw_star(surface, center, radius, color, alpha=220, spikes=4, inner=0.34):
    layer = pygame.Surface((int(radius * 2 + 4), int(radius * 2 + 4)), pygame.SRCALPHA)
    origin = layer.get_width() / 2.0
    points = []
    for index in range(spikes * 2):
        angle = -math.pi / 2 + index * math.pi / spikes
        rr = radius if index % 2 == 0 else radius * inner
        points.append((origin + math.cos(angle) * rr, origin + math.sin(angle) * rr))
    pygame.draw.polygon(layer, (*color, alpha), points)
    surface.blit(layer, (int(center[0] - origin), int(center[1] - origin)))


def draw_background():
    scale = SS
    width, height = W * scale, H * scale
    canvas = pygame.Surface((width, height)).convert()
    # 纵向渐变
    stops = ((0.0, (4, 8, 18)), (0.28, (8, 17, 34)), (0.56, (11, 25, 46)),
             (0.78, (8, 16, 30)), (1.0, (4, 8, 16)))
    for y in range(height):
        t = y / float(height - 1)
        for index in range(len(stops) - 1):
            if stops[index][0] <= t <= stops[index + 1][0]:
                local = (t - stops[index][0]) / (stops[index + 1][0] - stops[index][0])
                color = mix(stops[index][1], stops[index + 1][1], local)
                break
        else:
            color = stops[-1][1]
        pygame.draw.line(canvas, color, (0, y), (width, y))

    def pt(x, y):
        return (int(round(x * scale)), int(round(y * scale)))

    def sw(value):
        return max(1, int(round(value * scale)))

    # 宽幅天光
    add_glow(canvas, (int(410 * scale), int(430 * scale)), int(430 * scale), (40, 90, 160), 85)
    add_glow(canvas, (int(670 * scale), int(420 * scale)), int(330 * scale), (86, 58, 176), 105)
    add_glow(canvas, (int(180 * scale), int(96 * scale)), int(250 * scale), (90, 68, 52), 45)

    # 顶部群星
    rng = random.Random(2026)
    star_layer = pygame.Surface((width, height), pygame.SRCALPHA)
    for _ in range(190):
        x = rng.uniform(0, W)
        y = rng.uniform(0, 640)
        # 越靠下越稀疏
        if y > 360 and rng.random() < (y - 360) / 500.0:
            continue
        rr = rng.choice((0.6, 0.8, 1.0, 1.2, 1.6))
        alpha = rng.randint(60, 195)
        color = rng.choice(((190, 220, 255), (255, 240, 210), (160, 205, 255), (225, 220, 255)))
        pygame.draw.circle(star_layer, (*color, alpha), pt(x, y), sw(rr))
    for _ in range(14):
        x = rng.uniform(30, W - 30)
        y = rng.uniform(20, 300)
        draw_star(star_layer, pt(x, y), sw(rng.uniform(2.0, 4.5)), (210, 232, 255), rng.randint(120, 210))
    canvas.blit(star_layer, (0, 0))

    # 顶部斜向光束
    beams = pygame.Surface((width, height), pygame.SRCALPHA)
    for points, color, alpha in (
        ([(-80, -20), (240, -20), (620, 900), (390, 900)], (80, 160, 255), 15),
        ([(430, -40), (540, -40), (880, 720), (760, 830)], (112, 110, 255), 14),
        ([(690, -40), (830, -40), (1080, 680), (890, 780)], (255, 205, 120), 10),
    ):
        pts = [pt(x, y) for x, y in points]
        pygame.draw.polygon(beams, (*color, alpha), pts)
    canvas.blit(beams, (0, 0))

    # 巨型圆环门（右侧，BOSS 立绘会叠在前面）
    rc = (662, 470)
    ring_glow_center = pt(*rc)
    add_glow(canvas, ring_glow_center, int(310 * scale), (95, 64, 205), 85)
    add_glow(canvas, ring_glow_center, int(245 * scale), (80, 190, 255), 50)
    # 圆环内部深色虚空
    pygame.draw.circle(canvas, (7, 12, 26), ring_glow_center, sw(226))
    pygame.draw.circle(canvas, (10, 17, 34), ring_glow_center, sw(205))
    # 内圈光轮与星盘刻度
    for radius, color, width, start, end in (
        (194, (96, 176, 255), 2, -72, 118),
        (194, (255, 212, 128), 2, 126, 310),
        (208, (255, 214, 130), 2, -38, 44),
        (208, (108, 200, 255), 2, 64, 208),
        (208, (140, 96, 240), 2, 226, 344),
        (222, (72, 120, 190), 2, 188, 410),
    ):
        rect = pygame.Rect(0, 0, sw(radius * 2), sw(radius * 2))
        rect.center = ring_glow_center
        pygame.draw.arc(canvas, color, rect, math.radians(start), math.radians(end), sw(width))
    # 圆环主环体
    pygame.draw.circle(canvas, (12, 26, 44), ring_glow_center, sw(238), sw(26))
    pygame.draw.circle(canvas, (26, 52, 82), ring_glow_center, sw(238), sw(8))
    pygame.draw.circle(canvas, (90, 132, 196), ring_glow_center, sw(251), sw(2))
    pygame.draw.circle(canvas, (40, 98, 148), ring_glow_center, sw(224), sw(2))
    # 环上的分段高光与 8 枚宝石节点
    for angle_deg in range(0, 360, 30):
        a0 = math.radians(angle_deg - 8)
        a1 = math.radians(angle_deg + 8)
        rect = pygame.Rect(0, 0, sw(238 * 2), sw(238 * 2))
        rect.center = ring_glow_center
        pygame.draw.arc(canvas, (120, 206, 255), rect, a0, a1, sw(5))
    for index, angle_deg in enumerate(range(0, 360, 45)):
        angle = math.radians(angle_deg - 90)
        gx = rc[0] + math.cos(angle) * 238
        gy = rc[1] + math.sin(angle) * 238
        color = (255, 214, 130) if index % 2 == 0 else (130, 225, 255)
        add_glow(canvas, pt(gx, gy), sw(26), color, 135, steps=8)
        draw_star(canvas, pt(gx, gy), sw(9), color, 235, spikes=4, inner=0.36)
        pygame.draw.circle(canvas, (8, 14, 26), pt(gx, gy), sw(3))
    # 圆环内的悬浮符文
    for index in range(12):
        angle = math.radians(index * 30 + 14)
        gx = rc[0] + math.cos(angle) * 154
        gy = rc[1] + math.sin(angle) * 154
        color = (118, 196, 255) if index % 2 else (220, 178, 118)
        p1 = pt(gx - 4, gy - 8)
        p2 = pt(gx + 5, gy)
        p3 = pt(gx - 3, gy + 9)
        pygame.draw.lines(canvas, (*color, 130), False, [p1, p2, p3], sw(2))

    # 地面透视圆环
    floor = pygame.Surface((width, height), pygame.SRCALPHA)
    for rx, ry, color, width, alpha in (
        (560, 230, (48, 96, 150), 3, 90), (460, 188, (84, 142, 210), 2, 80),
        (350, 142, (48, 86, 134), 2, 75), (270, 110, (214, 180, 112), 2, 55),
    ):
        rect = pygame.Rect(0, 0, sw(rx * 2), sw(ry * 2))
        rect.center = pt(420, 838)
        pygame.draw.ellipse(floor, (*color, alpha), rect, sw(width))
    canvas.blit(floor, (0, 0))

    # 近景薄雾
    mist = pygame.Surface((width, height), pygame.SRCALPHA)
    for cx, cy, rx, ry, color, alpha in (
        (110, 770, 300, 90, (25, 52, 92), 55), (440, 860, 480, 100, (20, 46, 82), 70),
        (790, 790, 300, 95, (35, 38, 92), 65), (640, 920, 500, 110, (18, 38, 74), 75),
    ):
        rect = pygame.Rect(0, 0, sw(rx * 2), sw(ry * 2))
        rect.center = pt(cx, cy)
        pygame.draw.ellipse(mist, (*color, alpha), rect)
    canvas.blit(mist, (0, 0))

    # 飘散光尘
    dust = pygame.Surface((width, height), pygame.SRCALPHA)
    for index in range(75):
        x = rng.uniform(10, W - 10)
        y = rng.uniform(70, 820)
        rr = rng.uniform(0.8, 2.4)
        color = rng.choice(((150, 214, 255), (255, 214, 140), (170, 160, 255)))
        alpha = rng.randint(80, 210)
        pygame.draw.circle(dust, (*color, alpha), pt(x, y), sw(rr))
    for _ in range(8):
        draw_star(dust, pt(rng.uniform(560, 850), rng.uniform(220, 760)), sw(3.2),
                  rng.choice(((255, 224, 150), (170, 232, 255))), 180)
    canvas.blit(dust, (0, 0))

    # 四周暗角
    vignette = pygame.Surface((width, height), pygame.SRCALPHA)
    for radius, alpha in ((700, 25), (620, 35), (540, 45)):
        rect = pygame.Rect(0, 0, sw(radius * 2), sw(radius * 2 * 0.8))
        rect.center = pt(440, 440)
        pygame.draw.ellipse(vignette, (0, 3, 10, alpha), rect, sw(110))
    canvas.blit(vignette, (0, 0))

    final = pygame.transform.smoothscale(canvas, (W, H))
    path = os.path.join(OUT_DIR, "menu_background.png")
    pygame.image.save(final, path)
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


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    bg_path = draw_background()
    emblem_path = draw_emblem()
    manifest = {
        "asset_set": "main_menu",
        "engine": "pygame",
        "source": "procedural vector illustration",
        "generator": "tools/generate_menu_art.py",
        "license": "project-original",
        "items": {
            "menu_background": {
                "file": "menu_background.png",
                "size": [880, 880],
                "concept": "暗夜圆环斗场：右侧虚空圆环门、地面透视法阵、星光与光束、薄雾光尘",
            },
            "menu_emblem": {
                "file": "menu_emblem.png",
                "size": [256, 256],
                "transparent": True,
                "concept": "金蓝圆环星盘徽记：外金环、节点宝石、内蓝环与八芒星",
            },
        },
    }
    with open(os.path.join(OUT_DIR, "manifest.json"), "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, ensure_ascii=False, indent=2)
    print("saved", os.path.relpath(bg_path, ROOT))
    print("saved", os.path.relpath(emblem_path, ROOT))


if __name__ == "__main__":
    main()
