# -*- coding: utf-8 -*-
"""生成 8 个闯关 BOSS 的角色立绘（600x800 透明底 PNG）。

纯程序化矢量插画：无外部素材、无外部字体，配色与游戏内 BOSS 主色一致。
运行：
    python tools/generate_boss_portraits.py
输出：
    game/assets/boss_portraits/*.png
"""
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
OUT_DIR = os.path.join(ROOT, "game", "assets", "boss_portraits")
WIDTH, HEIGHT = 600, 800
SUPERSAMPLE = 2


def clamp_channel(value):
    return max(0, min(255, int(round(value))))


def shade(color, factor):
    return tuple(clamp_channel(c * factor) for c in color[:3])


def mix(color_a, color_b, amount):
    amount = max(0.0, min(1.0, float(amount)))
    return tuple(clamp_channel(a * (1.0 - amount) + b * amount) for a, b in zip(color_a, color_b))


def rgba(*args):
    if len(args) == 4 and not isinstance(args[0], (tuple, list)):
        color = (args[0], args[1], args[2])
        alpha = args[3]
    elif len(args) == 2:
        color, alpha = args
    else:
        raise TypeError("rgba expects (color, alpha) or (r, g, b, alpha)")
    return (color[0], color[1], color[2], clamp_channel(alpha))


def bezier(points, steps=24):
    """任意阶贝塞尔折线采样。"""
    result = []
    n = len(points) - 1
    for index in range(steps + 1):
        t = index / float(steps)
        work = [tuple(point) for point in points]
        for level in range(n):
            work = [
                (work[j][0] * (1 - t) + work[j + 1][0] * t,
                 work[j][1] * (1 - t) + work[j + 1][1] * t)
                for j in range(len(work) - 1)
            ]
        result.append(work[0])
    return result


def mirror_points(points, center_x=300.0):
    return [(2 * center_x - x, y) for x, y in reversed(points)]


def draw_skull(painter, center, radius, bone, cave, eye_color, glow=True, cracks=True):
    """简化的骷髅头：用于亡语主教、幽灵头骨与深渊装饰。"""
    cx, cy = center
    painter.ellipse((cx, cy), radius, radius * 0.92, bone, cave, max(1.3, radius * 0.08))
    jaw = [(cx - radius * 0.62, cy + radius * 0.45), (cx + radius * 0.62, cy + radius * 0.45),
           (cx + radius * 0.48, cy + radius * 1.20), (cx - radius * 0.48, cy + radius * 1.20)]
    painter.polygon(jaw, bone, cave, max(1.2, radius * 0.07))
    # 眼窝
    for side in (-1, 1):
        eye = (cx + side * radius * 0.36, cy - radius * 0.12)
        painter.polygon([
            (eye[0] - radius * 0.25, eye[1] - radius * 0.16),
            (eye[0] + radius * 0.22, eye[1] - radius * 0.20),
            (eye[0] + radius * 0.24, eye[1] + radius * 0.20),
            (eye[0] - radius * 0.20, eye[1] + radius * 0.24),
        ], cave, None)
        if glow:
            painter.glow(eye, radius * 0.45, eye_color, 160, steps=9)
            painter.circle(eye, max(1.2, radius * 0.10), eye_color)
        painter.circle(eye, max(1.0, radius * 0.08), (245, 250, 255))
    # 鼻腔
    painter.polygon([
        (cx, cy + radius * 0.10), (cx + radius * 0.15, cy + radius * 0.40),
        (cx, cy + radius * 0.34), (cx - radius * 0.15, cy + radius * 0.40),
    ], cave, None)
    # 牙齿
    for index in range(5):
        tx = cx - radius * 0.38 + index * radius * 0.19
        painter.line([(tx, cy + radius * 0.64), (tx, cy + radius * 1.02)], cave, max(1.0, radius * 0.055))
    painter.line([(cx - radius * 0.45, cy + radius * 0.64),
                  (cx + radius * 0.45, cy + radius * 0.64)], cave, max(1.0, radius * 0.05))
    if cracks:
        painter.line([(cx - radius * 0.45, cy - radius * 0.65), (cx - radius * 0.18, cy - radius * 0.20),
                      (cx - radius * 0.34, cy + radius * 0.10)], cave, max(1.0, radius * 0.045))
        painter.line([(cx + radius * 0.30, cy - radius * 0.78), (cx + radius * 0.12, cy - radius * 0.42)],
                     cave, max(1.0, radius * 0.045))


def blade_polygon(start, tip, width, curve=0.0, steps=12):
    """由刀镡附近起点到刀尖生成一条带弧度的刀身多边形。"""
    dx = tip[0] - start[0]
    dy = tip[1] - start[1]
    length = math.hypot(dx, dy) or 1.0
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    left = []
    right = []
    for index in range(steps + 1):
        t = index / float(steps)
        bulge = curve * math.sin(math.pi * t)
        base_x = start[0] + dx * t + nx * bulge
        base_y = start[1] + dy * t + ny * bulge
        half = width * 0.5 * (1.0 - t ** 2.2)
        left.append((base_x + nx * half, base_y + ny * half))
        right.append((base_x - nx * half, base_y - ny * half))
    return left + list(reversed(right))


class Painter:
    def __init__(self, seed=7):
        self.surf = pygame.Surface((WIDTH * SUPERSAMPLE, HEIGHT * SUPERSAMPLE), pygame.SRCALPHA)
        self.rand = random.Random(seed)

    def _pt(self, point):
        return (int(round(point[0] * SUPERSAMPLE)), int(round(point[1] * SUPERSAMPLE)))

    def _w(self, width):
        return max(1, int(round(width * SUPERSAMPLE)))

    def _color(self, color):
        if len(color) == 4:
            return tuple(clamp_channel(v) for v in color)
        return (clamp_channel(color[0]), clamp_channel(color[1]), clamp_channel(color[2]), 255)

    def polygon(self, points, fill, edge=None, width=2.2):
        scaled = [self._pt(point) for point in points]
        pygame.draw.polygon(self.surf, self._color(fill), scaled)
        if edge is not None:
            pygame.draw.polygon(self.surf, self._color(edge), scaled, self._w(width))

    def line(self, points, color, width=3.0, closed=False):
        if len(points) < 2:
            return
        scaled = [self._pt(point) for point in points]
        pygame.draw.lines(self.surf, self._color(color), closed, scaled, self._w(width))

    def circle(self, center, radius, fill, edge=None, width=2.2, segments=False):
        if segments:
            self.polygon(
                [(center[0] + math.cos(math.tau * i / 24.0) * radius,
                  center[1] + math.sin(math.tau * i / 24.0) * radius) for i in range(24)],
                fill, edge, width,
            )
            return
        pygame.draw.circle(self.surf, self._color(fill), self._pt(center), self._w(radius))
        if edge is not None:
            pygame.draw.circle(self.surf, self._color(edge), self._pt(center), self._w(radius), self._w(width))

    def ellipse(self, center, rx, ry, fill, edge=None, width=2.2):
        rect = pygame.Rect(0, 0, self._w(rx * 2), self._w(ry * 2))
        rect.center = self._pt(center)
        pygame.draw.ellipse(self.surf, self._color(fill), rect)
        if edge is not None:
            pygame.draw.ellipse(self.surf, self._color(edge), rect, self._w(width))

    def arc(self, center, rx, ry, start_deg, end_deg, color, width=3.0, steps=32):
        points = []
        for index in range(steps + 1):
            angle = math.radians(start_deg + (end_deg - start_deg) * index / steps)
            points.append((center[0] + math.cos(angle) * rx, center[1] + math.sin(angle) * ry))
        self.line(points, color, width)

    def glow(self, center, radius, color, alpha=150, steps=18):
        if radius <= 2:
            return
        size = int(radius * 2 * SUPERSAMPLE) + 2
        layer = pygame.Surface((size, size), pygame.SRCALPHA)
        origin = size // 2
        for index in range(steps, 0, -1):
            t = index / float(steps)
            rr = max(1, int(radius * SUPERSAMPLE * t))
            strength = int(alpha * (1.0 - t) ** 1.8)
            if strength <= 0:
                continue
            pygame.draw.circle(layer, (*color[:3], strength), (origin, origin), rr)
        self.surf.blit(layer, (int(center[0] * SUPERSAMPLE) - origin, int(center[1] * SUPERSAMPLE) - origin))

    def soft_line(self, points, color, width, alpha=140):
        """低透明外扩 + 亮芯的多层发光折线。"""
        for factor, global_alpha in ((2.2, alpha * 0.30), (1.4, alpha * 0.55), (1.0, alpha)):
            self.line(points, rgba(color, global_alpha), width * factor)

    def rounded_rect(self, rect, radius, fill, edge=None, width=2.2):
        x, y, w, h = rect
        target = pygame.Rect(
            int(round(x * SUPERSAMPLE)), int(round(y * SUPERSAMPLE)),
            int(round(w * SUPERSAMPLE)), int(round(h * SUPERSAMPLE)),
        )
        pygame.draw.rect(
            self.surf, self._color(fill), target,
            border_radius=self._w(radius),
        )
        if edge is not None:
            pygame.draw.rect(
                self.surf, self._color(edge), target, self._w(width),
                border_radius=self._w(radius),
            )

    def limb(self, points, fill, width, edge=None, edge_extra=5.0):
        """圆头粗线条：用于手臂/腿部，关节处补圆避免折角缺口。"""
        if edge is not None:
            edge_width = width + edge_extra
            self.line(points, edge, edge_width)
            for point in points:
                self.circle(point, edge_width * 0.5, edge)
        self.line(points, fill, width)
        for point in points:
            self.circle(point, width * 0.5, fill)

    def spikes(self, center, radius, count, length, color, edge=None, rotation=0.0, spread=0.9):
        for index in range(count):
            angle = rotation + math.tau * index / count
            p1 = (center[0] + math.cos(angle - spread * 0.5) * radius,
                  center[1] + math.sin(angle - spread * 0.5) * radius)
            tip = (center[0] + math.cos(angle) * (radius + length),
                   center[1] + math.sin(angle) * (radius + length))
            p2 = (center[0] + math.cos(angle + spread * 0.5) * radius,
                  center[1] + math.sin(angle + spread * 0.5) * radius)
            self.polygon([p1, tip, p2], color, edge, 1.8)

    def particles(self, bounds, count, color, radius_range=(1.0, 3.0), alpha_range=(90, 230), glow=True):
        x0, y0, x1, y1 = bounds
        for _ in range(count):
            x = self.rand.uniform(x0, x1)
            y = self.rand.uniform(y0, y1)
            rr = self.rand.uniform(*radius_range)
            aa = self.rand.uniform(*alpha_range)
            if glow:
                self.glow((x, y), rr * 3.4, color, alpha=aa * 0.6, steps=5)
            self.circle((x, y), rr, rgba(color, aa))

    def save(self, filename):
        target = pygame.transform.smoothscale(self.surf, (WIDTH, HEIGHT))
        path = os.path.join(OUT_DIR, filename)
        pygame.image.save(target, path)
        return path


# ---------------------------------------------------------------------------
# BOSS 1（重制版）：血怒角斗士 · 胸像立绘
# ---------------------------------------------------------------------------
def draw_blood_gladiator_bust():
    p = Painter(seed=21)
    red = (214, 72, 72)
    deep = (28, 9, 16)
    dark_red = (96, 21, 31)
    body = (177, 48, 50)
    body_light = (226, 86, 78)
    body_shadow = (118, 28, 36)
    ember = (255, 184, 98)
    iron = (62, 50, 74)
    iron_light = (112, 94, 132)
    steel = (152, 134, 166)
    gold = (226, 172, 88)
    rim = (255, 132, 108)

    # 血雾、圆阵与背光
    p.glow((300, 400), 340, red, 115)
    p.glow((300, 300), 230, (255, 108, 64), 90)
    p.arc((300, 400), 235, 235, -78, 250, rgba(red, 130), 4)
    p.arc((300, 400), 256, 256, 118, 420, rgba(ember, 76), 2)
    for deg in range(25, 360, 42):
        angle = math.radians(deg)
        p.line([((300 + math.cos(angle) * 216), 400 + math.sin(angle) * 216),
                ((300 + math.cos(angle) * 272), 400 + math.sin(angle) * 272)],
               rgba(red, 105), 3)

    # 破碎披风
    cape = [(132, 452), (468, 452), (548, 628), (588, 800), (498, 770), (462, 822),
            (380, 782), (300, 820), (220, 782), (138, 822), (102, 770), (12, 800),
            (52, 628)]
    p.polygon(cape, (68, 13, 23), deep, 4.0)
    p.polygon([(150, 480), (256, 480), (250, 760), (212, 792), (134, 808), (82, 780)],
              (94, 20, 30), None)
    p.polygon([(450, 480), (344, 480), (350, 760), (388, 792), (466, 808), (518, 780)],
              (76, 15, 25), None)
    p.line([(182, 520), (140, 742)], rgba(red, 120), 3)
    p.line([(418, 520), (460, 742)], rgba(red, 100), 2.5)
    p.line([(300, 550), (300, 800)], rgba((42, 8, 16), 210), 3)
    p.line([(252, 610), (228, 810)], rgba(red, 100), 2)

    # 背后的两把巨刃（先于人物，略高于肩）
    left_blade = [(116, 312), (156, 282), (170, 200), (150, 118), (112, 50),
                  (66, 28), (22, 80), (38, 151), (8, 204), (28, 250), (70, 280), (84, 312)]
    for side in (-1, 1):
        blade = left_blade if side < 0 else mirror_points(left_blade, 300)
        edge_points = blade[5:10]
        p.glow((300 + side * 175, 185), 120, (255, 92, 72), 100)
        p.polygon(blade, (92, 32, 44), deep, 3.6)
        p.polygon([(blade[2][0], blade[2][1]), (blade[3][0], blade[3][1]),
                   (blade[4][0], blade[4][1]), (blade[5][0], blade[5][1]),
                   (blade[1][0], blade[1][1])],
                  (134, 58, 68), None)
        p.soft_line(edge_points, (255, 160, 125), 4, 180)
        for index in range(3):
            fx = (blade[3][0] + blade[1][0]) * 0.5 + (index - 1) * 20
            fy = (blade[3][1] + blade[1][1]) * 0.5 + (index - 1) * 34
            p.line([(fx - 9, fy), (fx + 9, fy - 11)], rgba(ember, 220), 3)
            p.line([(fx + 9, fy), (fx - 9, fy - 11)], rgba(ember, 220), 3)
        # 握柄
        grip = [(300 + side * 195, 486), (300 + side * 195, 302)]
        p.line(grip, deep, 22)
        p.line(grip, (92, 76, 102), 12)
        for k in range(4):
            yy = 328 + k * 34
            p.line([(300 + side * 195 - 10, yy), (300 + side * 195 + 10, yy + 5)],
                   rgba(rim, 170), 2.5)

    # 躯干
    torso = [(192, 428), (408, 428), (446, 566), (438, 824), (162, 824), (154, 566)]
    p.polygon(torso, body, deep, 4.0)
    p.polygon([(350, 440), (408, 428), (446, 566), (438, 824), (344, 824), (364, 580)],
              body_shadow, None)
    p.polygon([(192, 428), (238, 432), (214, 580), (202, 800), (162, 824), (154, 566)],
              (198, 60, 58), None)
    # 胸肌
    for side in (-1, 1):
        pec_c = (300 + side * 62, 522)
        p.ellipse(pec_c, 78, 59, body_light if side < 0 else (206, 70, 66), None)
        p.arc(pec_c, 78, 59, 10, 170, rgba(deep, 180), 4)
        p.arc((pec_c[0] - side * 8, pec_c[1] - 12), 58, 34, 196, 334, rgba((255, 186, 156), 150), 3)
    p.line([(300, 492), (300, 600)], rgba((70, 12, 22), 230), 4)
    # 腹肌
    for row, y in enumerate((626, 672, 718, 762)):
        half = 46 - row * 8
        p.arc((300, y), half, 26, 10, 170, rgba((76, 14, 24), 220), 3)
        p.line([(300, y - 12), (300, y + 20)], rgba((76, 14, 24), 180), 3)
    # 胸甲/皮带
    p.polygon([(196, 440), (236, 432), (424, 700), (384, 714)], (42, 28, 36), gold, 3)
    p.polygon([(404, 440), (364, 432), (176, 700), (216, 714)], (58, 34, 38), shade(gold, 0.68), 3)
    for i in range(6):
        t = (i + 1) / 7.0
        x = 222 + (386 - 222) * t
        y = 444 + (698 - 444) * t
        p.circle((x, y), 5, gold, deep, 1.2)
        p.circle((600 - x, y), 5, shade(gold, 0.82), deep, 1.2)
    # 胸前徽章
    p.circle((300, 604), 19, gold, deep, 2.4)
    p.circle((300, 604), 9, (80, 14, 24), None)
    p.line([(285, 584), (315, 584)], rgba(gold, 200), 3)

    # 颈部与护喉
    p.polygon([(246, 354), (354, 354), (396, 446), (204, 446)], (70, 52, 80), deep, 3.4)
    p.polygon([(258, 360), (342, 360), (368, 422), (232, 422)], (106, 84, 124), None)
    p.line([(234, 430), (300, 446), (366, 430)], rgba(gold, 200), 4)
    p.circle((300, 434), 12, gold, deep, 2)

    # 双臂与手（在肩甲前）
    for side in (-1, 1):
        shoulder = (300 + side * 132, 502)
        elbow = (300 + side * 196, 604)
        hand = (300 + side * 196, 420)
        p.limb([shoulder, elbow, hand], body, 54, deep, 7)
        p.line([(shoulder[0] + side * 10, shoulder[1] + 20),
                (elbow[0] - side * 8, elbow[1] - 22)], rgba((246, 112, 88), 160), 8)
        # 护腕
        p.limb([(300 + side * 198, 528), (300 + side * 196, 434)], (74, 58, 88), 62, deep, 6)
        p.line([(300 + side * 198, 524), (300 + side * 196, 438)], rgba(rim, 150), 4)
        p.line([(300 + side * 176, 480), (300 + side * 218, 476)], rgba(gold, 170), 3)
        # 拳头
        center = (300 + side * 196, 416)
        p.circle(center, 31, (194, 58, 56), deep, 3.4)
        for k in (-1, 0, 1):
            p.arc((center[0], center[1] + k * 10), 20, 12, 20, 160, rgba(deep, 160), 2)
        p.line([(center[0] - 18, center[1] - 22), (center[0] + 18, center[1] - 22)],
               rgba(gold, 170), 3)

    # 肩甲
    for side in (-1, 1):
        cx = 300 + side * 160
        cy = 500
        # 尖刺
        for tip_x, tip_y, base_x, base_w in (
            (side * 132, -116, side * 68, 42),
            (side * 94, -90, side * 46, 34),
            (side * 160, -58, side * 94, 32),
        ):
            base = (cx + base_x - 22, cy - 34)
            base2 = (cx + base_x + base_w - 20, cy - 10)
            tip = (cx + tip_x, cy + tip_y)
            p.polygon([base, tip, base2], (72, 58, 86), deep, 3)
            p.line([base, tip], rgba(rim, 140), 3)
        p.circle((cx, cy), 86, (70, 54, 86), deep, 4)
        p.ellipse((cx - side * 10, cy - 24), 62, 38, (104, 84, 126), None)
        p.ellipse((cx - side * 4, cy + 12), 48, 20, (42, 32, 52), None)
        p.arc((cx, cy), 74, 74, 196, 346, rgba(rim, 190), 5)
        p.arc((cx, cy), 54, 54, 190, 352, rgba(steel, 120), 2)
        for k in (-1, 1):
            p.circle((cx + k * 44, cy + 34), 6, gold, deep, 1.6)
        p.circle((cx + side * 20, cy - 4), 16, gold, deep, 2.4)
        p.circle((cx + side * 20, cy - 4), 7, (80, 18, 28), None)

    # 头盔双角
    for side in (-1, 1):
        outer = bezier([
            (300 + side * 66, 182),
            (300 + side * 120, 160),
            (300 + side * 170, 96),
            (300 + side * 152, 22),
        ], 22)
        inner = bezier([
            (300 + side * 108, 34),
            (300 + side * 110, 92),
            (300 + side * 82, 130),
            (300 + side * 38, 164),
        ], 22)
        p.polygon(outer + inner, (54, 42, 58), deep, 3.8)
        p.line([(300 + side * 72, 172), (300 + side * 126, 108), (300 + side * 142, 40)],
               rgba(rim, 160), 4)
        p.line([(300 + side * 112, 60), (300 + side * 128, 34)], rgba(ember, 160), 2)

    # 头盔本体
    head_center = (300, 232)
    p.circle(head_center, 88, (58, 44, 70), deep, 4.4)
    p.ellipse((300, 200), 78, 48, (92, 72, 112), None)
    p.arc(head_center, 76, 76, 196, 346, rgba(rim, 190), 6)
    p.arc((300, 286), 76, 46, 10, 170, rgba(deep, 160), 3)
    # 中央脊冠
    p.polygon([(300, 132), (332, 178), (318, 202), (282, 202), (268, 178)], (128, 102, 146), deep, 3)
    p.line([(300, 142), (300, 194)], rgba(rim, 170), 4)
    # 红色鬃冠
    for index in range(7):
        x = 268 + index * 10
        p.line([(x, 156 - abs(index - 3) * 4), (x - 10 + index * 3, 108 - abs(index - 3) * 8)],
               rgba(red if index % 2 else (170, 44, 46), 200), 7)
    # 面甲
    p.polygon([(236, 212), (364, 212), (352, 288), (300, 306), (248, 288)], (42, 30, 46), deep, 3.4)
    p.polygon([(246, 216), (354, 216), (344, 242), (256, 242)], (26, 20, 32), None)
    for side in (-1, 1):
        eye = (300 + side * 31, 232)
        p.glow(eye, 34, (255, 156, 74), 160)
        p.polygon([(eye[0] - side * 19, 230), (eye[0] + side * 17, 222),
                   (eye[0] + side * 13, 240), (eye[0] - side * 14, 242)], (255, 204, 136), None)
        p.line([(eye[0] - side * 22, 218), (eye[0] + side * 22, 210)], rgba(ember, 180), 3)
    p.line([(300, 242), (300, 300)], rgba((20, 14, 26), 230), 4)
    p.polygon([(300, 246), (315, 278), (300, 298), (285, 278)], (88, 68, 102), rim, 2)
    for i in range(4):
        yy = 268 + i * 8
        p.line([(286, yy), (314, yy)], rgba((16, 10, 20), 210), 2.2)
    # 侧颊护甲
    for side in (-1, 1):
        p.polygon([(300 + side * 82, 208), (300 + side * 96, 244),
                   (300 + side * 76, 296), (300 + side * 58, 280),
                   (300 + side * 64, 230)], (50, 38, 62), deep, 2.6)
        p.line([(300 + side * 83, 214), (300 + side * 64, 282)], rgba(rim, 120), 2.4)
        p.circle((300 + side * 82, 250), 7, gold, deep, 1.8)

    # 前景血焰与火星
    for side in (-1, 1):
        for k in range(3):
            cx = 300 + side * (118 + k * 36)
            cy = 652 + k * 20
            p.soft_line([(cx, cy), (cx + side * 16, cy - 52), (cx - side * 10, cy - 98)],
                        (255, 116, 76), 4, 75)
    p.particles((40, 40, 560, 760), 38, (255, 154, 86), (1.2, 3.0), (100, 230))
    p.particles((180, 100, 420, 720), 12, (255, 230, 170), (0.8, 1.8), (120, 230))
    p.glow((300, 500), 150, (255, 90, 60), 32, steps=10)
    return p.save("blood_gladiator.png")


# ---------------------------------------------------------------------------
# BOSS 2：虚空织网者 Void Weaver
# ---------------------------------------------------------------------------
def draw_void_weaver():
    p = Painter(seed=31)
    violet = (140, 96, 200)
    deep = (18, 10, 38)
    robe_dark = (44, 28, 84)
    robe_mid = (86, 54, 146)
    robe_light = (156, 116, 218)
    glow_lilac = (196, 154, 255)
    cyan = (126, 228, 255)
    white = (240, 246, 255)

    # 虚空背光与巨大蛛网
    p.glow((300, 370), 340, violet, 125)
    p.glow((300, 300), 220, (120, 170, 255), 74)
    web_center = (300, 330)
    for deg in range(0, 360, 30):
        angle = math.radians(deg)
        p.line([web_center, (web_center[0] + math.cos(angle) * 360, web_center[1] + math.sin(angle) * 360)],
               rgba(robe_light, 84), 2)
    for index, ring in enumerate((120, 176, 236, 296)):
        p.arc(web_center, ring, ring, -80 + index * 9, 260 + index * 9,
              rgba(cyan, 80 if index % 2 else 64), 2.2)
    for deg in range(30, 360, 60):
        angle = math.radians(deg)
        p.circle((web_center[0] + math.cos(angle) * 236, web_center[1] + math.sin(angle) * 236),
                 6, rgba(cyan, 180))
    # 漂浮的小星体和丝线
    for ox, oy, rr in ((82, 118, 16), (520, 152, 12), (54, 486, 10), (552, 430, 14), (470, 68, 9)):
        p.glow((ox, oy), rr * 4.0, cyan, 140)
        p.circle((ox, oy), rr, rgba(robe_light, 230), rgba(cyan, 220), 2)
        p.soft_line([(ox, oy), (web_center[0] + (ox - 300) * 0.35, web_center[1] + (oy - 300) * 0.3)],
                    cyan, 1.6, 70)

    # 长袍与下摆裂成丝带
    robe = [(186, 420), (414, 420), (456, 560), (520, 800), (452, 778), (418, 836),
            (360, 792), (300, 830), (240, 792), (182, 836), (148, 778), (80, 800),
            (144, 560)]
    p.polygon(robe, robe_dark, deep, 4.0)
    p.polygon([(204, 464), (280, 486), (264, 764), (232, 800), (164, 790), (148, 742), (150, 572)],
              (62, 40, 108), None)
    p.polygon([(396, 464), (320, 486), (336, 764), (368, 800), (436, 790), (452, 742), (450, 572)],
              (54, 34, 96), None)
    # 长袍丝带
    for side in (-1, 1):
        for k in range(3):
            start_x = 300 + side * (70 + k * 26)
            tail = [(start_x, 650), (start_x + side * (22 + k * 8), 738),
                    (start_x - side * 12, 832)]
            p.soft_line(tail, glow_lilac if k == 1 else cyan, 6, 65)
    # 袍身亮边
    p.line([(190, 438), (158, 560), (166, 748)], rgba(robe_light, 160), 3)
    p.line([(410, 438), (442, 560), (434, 748)], rgba(robe_light, 120), 3)
    for y in (520, 584, 648, 712):
        p.arc((300, y), 88, 32, 15, 165, rgba(robe_light, 80), 2)

    # 多臂：左右各三条，编织丝线
    for side in (-1, 1):
        arm_paths = (
            [(212, 458), (134, 392), (72, 318)],
            [(200, 486), (104, 470), (42, 540)],
            [(220, 512), (142, 606), (96, 694)],
        )
        for index, path in enumerate(arm_paths):
            pts = [(x, y) for x, y in path] if side < 0 else [(600 - x, y) for x, y in path]
            p.limb(pts, robe_mid, 23, deep, 5.5)
            p.line([pts[0], pts[1]], rgba(robe_light, 150), 4)
            hand = pts[-1]
            p.glow(hand, 34, cyan, 130, steps=8)
            p.circle(hand, 16, (220, 192, 255), deep, 2.4)
            p.circle((hand[0] - 4, hand[1] - 4), 5, white, None)
    # 织线：从手掌到胸口核心和网端
    p.soft_line([(72, 318), (168, 436), (300, 552)], cyan, 2.2, 125)
    p.soft_line([(528, 318), (432, 436), (300, 552)], cyan, 2.2, 125)
    p.soft_line([(42, 540), (132, 576), (300, 576)], glow_lilac, 2.0, 105)
    p.soft_line([(558, 540), (468, 576), (300, 576)], glow_lilac, 2.0, 105)
    p.soft_line([(96, 694), (150, 720), (300, 636)], cyan, 1.8, 95)
    p.soft_line([(504, 694), (450, 720), (300, 636)], cyan, 1.8, 95)
    # 斜向蛛丝（跨越背景与袍身）
    for start in ((30, 200), (570, 250), (76, 700), (530, 720)):
        p.soft_line([start, (web_center[0] + (start[0] - 300) * 0.1, 470), (web_center[0], 560)],
                    rgba(cyan, 140), 1.5, 60)

    # 胸口核心：黑暗奇点 + 双环
    core = (300, 568)
    p.glow(core, 120, (160, 100, 255), 150)
    p.circle(core, 54, (14, 10, 30), deep, 4)
    p.circle(core, 37, robe_dark, rgba(glow_lilac, 220), 3)
    for radius, col, width in ((58, glow_lilac, 3.2), (74, cyan, 2.0), (90, violet, 2.0)):
        p.arc(core, radius, radius, 18, 342, rgba(col, 170), width)
    for i in range(6):
        angle = math.radians(i * 60 + 15)
        p.soft_line([(core[0], core[1]),
                     (core[0] + math.cos(angle) * 74, core[1] + math.sin(angle) * 74)],
                    cyan, 1.6, 70)
    p.circle((core[0] - 8, core[1] - 10), 11, (238, 224, 255), None)
    p.circle((core[0] + 10, core[1] + 12), 5, (170, 232, 255), None)

    # 高耸肩领
    for side in (-1, 1):
        collar = [(238, 404), (168, 356), (120, 250), (166, 214), (208, 324), (252, 360)]
        if side > 0:
            collar = [(600 - x, y) for x, y in collar]
        p.polygon(collar, (60, 38, 104), deep, 3.4)
        p.line([(166 if side < 0 else 434, 220), (208 if side < 0 else 392, 364)],
               rgba(robe_light, 150), 3)

    # 兜帽
    hood = [(300, 88), (238, 132), (190, 214), (178, 312), (204, 378), (256, 414),
            (300, 430), (344, 414), (396, 378), (422, 312), (410, 214), (362, 132)]
    p.polygon(hood, (42, 26, 78), deep, 4.2)
    p.polygon([(300, 118), (252, 154), (214, 232), (208, 314), (236, 372), (300, 400),
               (364, 372), (392, 314), (386, 232), (348, 154)], (68, 44, 114), None)
    # 兜帽角状尖顶
    for side in (-1, 1):
        p.polygon([(300 + side * 42, 112), (300 + side * 100, 46), (300 + side * 114, 150),
                   (300 + side * 72, 168)], (58, 36, 98), deep, 3.2)
        p.line([(300 + side * 52, 116), (300 + side * 98, 64)], rgba(robe_light, 150), 3)
    # 面部虚空与多眼
    face_center = (300, 258)
    p.ellipse(face_center, 50, 64, (12, 8, 26), rgba(robe_light, 110), 2.2)
    # 额头竖眼
    p.glow((300, 214), 26, cyan, 170, steps=8)
    p.ellipse((300, 214), 10, 19, (224, 244, 255), None)
    p.ellipse((300, 214), 4, 10, (24, 20, 50), None)
    p.circle((298, 210), 2, white, None)
    # 主眼两对 + 下方一对
    for side in (-1, 1):
        for dx, dy, size in ((20, -10, 9), (30, 28, 6), (14, 48, 4)):
            eye = (300 + side * dx, 252 + dy)
            p.glow(eye, size * 3.6, cyan if dy < 30 else (200, 140, 255), 130, steps=6)
            p.ellipse(eye, size, size * 0.55, (210, 246, 255) if dy < 30 else (228, 186, 255), None)
            p.circle((eye[0] + side * 2, eye[1]), max(1.0, size * 0.38), (20, 16, 44), None)
            p.circle((eye[0] - 2, eye[1] - 1), max(0.8, size * 0.18), white, None)
    # 面纱/蛛丝遮住下半脸
    for i in range(5):
        yy = 298 + i * 8
        p.arc((300, 286), 34 + i * 4, 20 + i * 2, 15, 165, rgba(robe_light, 130), 1.6)
    p.line([(300, 180), (300, 302)], rgba(glow_lilac, 90), 1.5)

    # 前景魔法微粒与紫色光点
    p.particles((40, 60, 560, 760), 60, (176, 146, 255), (1.0, 2.6), (90, 210))
    p.particles((90, 100, 510, 620), 18, (150, 234, 255), (0.8, 1.8), (110, 230))
    p.glow((300, 590), 130, (160, 100, 255), 34, steps=10)
    return p.save("void_weaver.png")


# ---------------------------------------------------------------------------
# BOSS 3：熔岩巨像 Magma Colossus
# ---------------------------------------------------------------------------
def draw_magma_colossus():
    p = Painter(seed=41)
    lava = (232, 120, 60)
    deep = (24, 15, 18)
    rock = (52, 40, 42)
    rock_mid = (94, 70, 58)
    rock_light = (144, 106, 78)
    magma = (255, 132, 58)
    yellow = (255, 214, 110)
    white_hot = (255, 248, 222)

    p.glow((300, 400), 340, lava, 125)
    p.glow((300, 480), 230, magma, 95)
    p.glow((300, 560), 150, yellow, 80)
    # 背后的熔岩裂谷
    for side in (-1, 1):
        for k in range(3):
            x = 300 + side * (160 + k * 48)
            p.polygon([(x, 800), (x - side * 26, 560 + k * 30), (x + side * 8, 470 + k * 42),
                       (x + side * 34, 800)], (54, 30, 30), None)
            p.soft_line([(x, 800), (x - side * 18, 600), (x + side * 4, 520)],
                        rgba(magma, 150), 3, 50)
    # 漂浮石块
    for ox, oy, size, angle in (
        (54, 160, 30, 0.4), (112, 86, 18, 1.1), (520, 190, 26, 2.1), (486, 92, 16, 0.2),
        (44, 350, 22, 0.8), (558, 332, 20, 1.7), (88, 470, 14, 2.6), (520, 480, 16, 0.9),
    ):
        pts = []
        for j in range(5):
            ang = angle + j * math.tau / 5.0
            rr = size * (1.0 if j % 2 == 0 else 0.62)
            pts.append((ox + math.cos(ang) * rr, oy + math.sin(ang) * rr))
        p.polygon(pts, rock_mid, deep, 2.5)
        p.line([pts[0], pts[2]], rgba(magma, 180), 2)
        p.glow((ox, oy), size * 1.8, lava, 55, steps=7)

    # 肩膀：两块堆叠的巨石
    for side in (-1, 1):
        shoulder = [(20 + (0 if side < 0 else 560), 760),
                    (26 if side < 0 else 574, 560),
                    (64 if side < 0 else 536, 416),
                    (140 if side < 0 else 460, 372),
                    (226 if side < 0 else 374, 404),
                    (264 if side < 0 else 336, 500),
                    (258 if side < 0 else 342, 662),
                    (190 if side < 0 else 410, 792)]
        if side > 0:
            shoulder = [(600 - x, y) for x, y in shoulder]
        p.polygon(shoulder, rock_mid, deep, 4.2)
        # 切面与高光
        facet = [(70 if side < 0 else 530, 432), (140 if side < 0 else 460, 392),
                 (210 if side < 0 else 390, 414), (180 if side < 0 else 420, 500),
                 (100 if side < 0 else 500, 512)]
        if side > 0:
            facet = [(600 - x, y) for x, y in facet]
        p.polygon(facet, rock_light, None)
        dark_facet = [(40 if side < 0 else 560, 620), (140 if side < 0 else 460, 590),
                      (200 if side < 0 else 400, 674), (180 if side < 0 else 420, 760)]
        if side > 0:
            dark_facet = [(600 - x, y) for x, y in dark_facet]
        p.polygon(dark_facet, (62, 44, 44), None)
        # 肩部裂纹
        cracks = [[(90 if side < 0 else 510, 460), (150 if side < 0 else 450, 510),
                   (132 if side < 0 else 468, 590)],
                  [(200 if side < 0 else 400, 430), (170 if side < 0 else 430, 520),
                   (210 if side < 0 else 390, 580)]]
        for crack in cracks:
            if side > 0:
                crack = [(600 - x, y) for x, y in crack]
            p.soft_line(crack, magma, 3.5, 160)
            p.line(crack, rgba(yellow, 190), 1.5)

    # 躯干
    torso = [(164, 470), (236, 410), (364, 410), (436, 470), (470, 640), (438, 820),
             (162, 820), (130, 640)]
    p.polygon(torso, rock, deep, 4.2)
    p.polygon([(192, 480), (246, 438), (292, 470), (282, 568), (212, 592)], rock_mid, None)
    p.polygon([(408, 480), (354, 438), (308, 470), (318, 568), (388, 592)],
              (78, 58, 50), None)
    p.polygon([(168, 610), (236, 590), (300, 618), (364, 590), (432, 610), (438, 820),
               (162, 820)], (64, 46, 46), None)

    # 胸口熔核
    core = (300, 592)
    p.glow(core, 160, magma, 170)
    p.glow(core, 84, yellow, 130, steps=12)
    # 不规则岩石环
    ring = []
    for i in range(12):
        angle = i * math.tau / 12.0
        rr = 84 if i % 2 == 0 else 68
        ring.append((core[0] + math.cos(angle) * rr, core[1] + math.sin(angle) * rr))
    p.polygon(ring, (58, 42, 42), deep, 3.4)
    p.circle(core, 50, magma, None)
    p.glow(core, 68, yellow, 160, steps=10)
    p.circle(core, 30, yellow, None)
    p.circle(core, 12, white_hot, None)
    p.arc(core, 54, 54, 30, 330, rgba(lava, 200), 3)
    # 核心裂纹向肩部放射
    for tx, ty in ((198, 500), (408, 508), (220, 720), (376, 726), (180, 620), (426, 640)):
        p.soft_line([core, ((core[0] + tx) * 0.5 + 8, (core[1] + ty) * 0.5 - 8), (tx, ty)],
                    magma, 4, 150)
        p.line([core, ((core[0] + tx) * 0.5 + 8, (core[1] + ty) * 0.5 - 8), (tx, ty)],
               rgba(yellow, 180), 1.6)

    # 头部：粗糙岩石头
    head = [(232, 174), (300, 126), (372, 166), (402, 244), (390, 322), (340, 374),
            (270, 378), (214, 330), (194, 250)]
    p.polygon(head, rock_mid, deep, 4.2)
    p.polygon([(238, 184), (300, 142), (350, 170), (328, 238), (258, 246), (218, 250)],
              rock_light, None)
    # 头顶碎裂岩冠
    for cx, cy, hw, hh in ((240, 162, 26, 54), (284, 140, 30, 66), (336, 152, 26, 58), (370, 190, 22, 46)):
        p.polygon([(cx - hw, cy + 16), (cx - hw * 0.3, cy - hh), (cx + hw * 0.8, cy + 8)],
                  rock_mid, deep, 3)
        p.line([(cx - hw * 0.2, cy - hh + 10), (cx - hw * 0.6, cy)], rgba(lava, 160), 2)
    # 眉骨与眼窝
    for side in (-1, 1):
        socket = [(300 + side * 32, 248), (300 + side * 64, 232), (300 + side * 76, 274),
                  (300 + side * 40, 286)]
        p.polygon(socket, (26, 18, 22), None)
        eye = (300 + side * 54, 256)
        p.glow(eye, 42, yellow, 170)
        p.polygon([(eye[0] - 11, eye[1] + 2), (eye[0] + 10, eye[1] - 3), (eye[0] + 7, eye[1] + 8),
                   (eye[0] - 8, eye[1] + 11)], yellow, None)
        p.circle((eye[0] - 2, eye[1] + 2), 4, white_hot, None)
        p.soft_line([(300 + side * 26, 232), (300 + side * 66, 220), (300 + side * 88, 236)],
                    (255, 198, 112), 2, 130)
    # 鼻梁与鼻孔
    p.polygon([(300, 258), (320, 316), (300, 328), (280, 314)], (108, 78, 64), deep, 2.4)
    p.polygon([(286, 316), (300, 330), (314, 316), (300, 340)], (24, 16, 20), None)
    # 嘴：熔岩裂口
    mouth = [(254, 342), (300, 330), (346, 342), (336, 362), (300, 372), (264, 362)]
    p.polygon(mouth, deep, None)
    p.glow((300, 352), 58, magma, 150, steps=8)
    p.polygon([(262, 346), (300, 340), (338, 346), (326, 356), (300, 359), (274, 356)], yellow, None)
    for i in range(6):
        x = 270 + i * 12
        p.polygon([(x, 340), (x + 6, 356), (x + 11, 340)], rock_light, None)
    # 脸部裂纹
    for crack in ([(268, 200), (286, 232), (270, 252)], [(356, 186), (338, 220), (360, 250)],
                  [(228, 288), (246, 314), (230, 332)]):
        p.soft_line(crack, magma, 3, 160)
        p.line(crack, rgba(yellow, 200), 1.2)

    # 巨大的前臂与拳头（两侧）
    for side in (-1, 1):
        arm = [(46, 742), (86, 632), (170, 614), (212, 690), (192, 802)]
        fist = [(42, 704), (84, 648), (154, 676), (162, 756), (104, 790)]
        if side > 0:
            arm = [(600 - x, y) for x, y in arm]
            fist = [(600 - x, y) for x, y in fist]
        p.polygon(arm, rock_mid, deep, 4.0)
        p.polygon(fist, (88, 64, 56), deep, 4.0)
        # 拳头高光与裂纹
        p.polygon([(86 if side < 0 else 514, 668), (130 if side < 0 else 470, 700),
                   (116 if side < 0 else 484, 754), (70 if side < 0 else 530, 728)],
                  rock_light if side < 0 else (72, 54, 50), None)
        cracks = [[(74 if side < 0 else 526, 684), (98 if side < 0 else 502, 724),
                   (88 if side < 0 else 512, 762)]]
        for crack in cracks:
            p.soft_line(crack, magma, 3.5, 160)
            p.line(crack, rgba(yellow, 190), 1.5)
        p.soft_line([(150 if side < 0 else 450, 720), (190 if side < 0 else 410, 764)],
                    magma, 3, 150)

    # 底部熔岩流与火花
    for i in range(7):
        x = 30 + i * 85
        p.soft_line([(x, 806), (x + 12, 760 + (i % 3) * 10), (x - 6, 730 + (i % 2) * 18)],
                    magma, 5, 65)
    p.particles((30, 80, 570, 760), 56, (255, 168, 80), (1.2, 3.0), (100, 230))
    p.particles((140, 120, 460, 620), 18, (255, 236, 168), (0.8, 1.8), (120, 230))
    p.glow((300, 736), 130, magma, 40, steps=10)
    return p.save("magma_colossus.png")


# ---------------------------------------------------------------------------
# BOSS 4：亡语主教 Death Bishop
# ---------------------------------------------------------------------------
def draw_death_bishop():
    p = Painter(seed=51)
    slate = (156, 176, 216)
    deep = (14, 18, 36)
    robe_dark = (28, 34, 66)
    robe_mid = (48, 58, 102)
    robe_light = (88, 106, 164)
    bone = (232, 226, 206)
    bone_shadow = (166, 160, 150)
    cyan = (128, 224, 255)
    ice = (214, 246, 255)
    gold = (218, 182, 106)
    violet = (112, 84, 176)

    p.glow((300, 360), 330, slate, 115)
    p.glow((300, 300), 220, (120, 160, 235), 80)
    p.glow((300, 220), 140, cyan, 55)
    # 冷色残破光轮
    p.arc((300, 330), 238, 238, -70, 110, rgba(cyan, 120), 4)
    p.arc((300, 330), 238, 238, 150, 260, rgba(cyan, 90), 3)
    p.arc((300, 330), 260, 260, 200, 420, rgba(slate, 90), 2)
    for deg in (210, 240, 270, 300, 330):
        angle = math.radians(deg)
        p.line([((300 + math.cos(angle) * 220), 330 + math.sin(angle) * 220),
                ((300 + math.cos(angle) * 262), 330 + math.sin(angle) * 262)],
               rgba(cyan, 100), 3)

    # 主教高领（头后）
    for side in (-1, 1):
        collar = [(210, 426), (128, 336), (84, 176), (146, 136), (210, 262), (266, 342)]
        if side > 0:
            collar = [(600 - x, y) for x, y in collar]
        p.polygon(collar, (24, 30, 60), deep, 3.6)
        p.line([(128 if side < 0 else 472, 160), (192 if side < 0 else 408, 330)],
               rgba(slate, 160), 4)
        rune_pts = [(154 if side < 0 else 446, 232), (172 if side < 0 else 428, 286),
                    (148 if side < 0 else 452, 330)]
        p.soft_line(rune_pts, cyan, 2.4, 110)
        p.circle((168 if side < 0 else 432, 214), 9, gold, deep, 1.8)

    # 长袍主体
    robe = [(186, 420), (414, 420), (468, 560), (526, 812), (448, 782), (408, 828),
            (300, 802), (192, 828), (152, 782), (74, 812), (132, 560)]
    p.polygon(robe, robe_dark, deep, 4.2)
    p.polygon([(214, 438), (386, 438), (420, 808), (180, 808)], robe_mid, None)
    p.polygon([(246, 438), (354, 438), (372, 808), (228, 808)], robe_light, None)
    # 金色祭披边
    p.line([(214, 438), (180, 808)], rgba(gold, 200), 4)
    p.line([(386, 438), (420, 808)], rgba(gold, 180), 4)
    for y in (540, 610, 680, 750):
        p.arc((300, y), 68, 22, 15, 165, rgba(robe_light, 90), 2)
    p.polygon([(274, 520), (300, 556), (326, 520), (326, 760), (300, 782), (274, 760)],
              (36, 42, 78), rgba(gold, 160), 2.4)

    # 敞开的胸口：肋骨与灵魂核心
    p.ellipse((300, 560), 68, 82, deep, None)
    p.glow((300, 562), 100, cyan, 130)
    p.circle((300, 562), 30, rgba(90, 170, 230, 230), rgba(ice, 220), 3)
    p.circle((300, 562), 15, ice, None)
    # 脊柱与肋骨
    for side in (-1, 1):
        for k in range(4):
            cy = 506 + k * 28
            span_x = 42 + k * 6
            p.arc((300 + side * 12, cy), span_x, 16, 220 if side < 0 else 320,
                  320 if side < 0 else 420, rgba(bone, 220), 5)
    p.line([(300, 492), (300, 634)], rgba(bone, 200), 5)
    for side in (-1, 1):
        p.line([(300 + side * 12, 496), (300 + side * 44, 512)], rgba(bone, 160), 4)
    # 念珠
    for i in range(9):
        t = i / 8.0
        x = 216 + t * 90
        y = 450 + math.sin(t * math.pi) * 78 + t * 28
        p.circle((x, y), 5, gold, deep, 1.2)
    # 胸口十字链条
    p.line([(232, 458), (300, 492), (368, 458)], rgba(gold, 200), 3)
    p.circle((300, 492), 9, gold, deep, 1.8)

    # 牧杖
    staff_x = 106
    p.limb([(staff_x, 812), (staff_x + 6, 480), (staff_x + 10, 270)], (44, 36, 54), 14, deep, 5)
    p.line([(staff_x + 4, 764), (staff_x + 8, 430)], rgba(gold, 160), 3)
    for yy in (320, 392, 690, 752):
        p.line([(staff_x - 2, yy), (staff_x + 14, yy)], rgba(gold, 200), 4)
    # 牧杖卷首
    hook_pts = bezier([(114, 286), (84, 240), (66, 190), (86, 140), (118, 106), (158, 118),
                       (168, 168), (150, 208)], 28)
    p.soft_line(hook_pts, (255, 224, 140), 10, 90)
    p.line(hook_pts, gold, 9)
    p.line(hook_pts, (255, 240, 190), 3)
    magic_center = (126, 172)
    p.glow(magic_center, 70, cyan, 120)
    draw_skull(p, magic_center, 34, (232, 232, 228), (30, 34, 58), cyan, glow=True, cracks=False)
    p.arc(magic_center, 58, 58, 20, 160, rgba(cyan, 140), 2)

    # 右臂（画面右）抬起，引导亡魂
    p.limb([(422, 482), (470, 534), (430, 452)], robe_mid, 72, deep, 7)
    p.limb([(416, 472), (470, 526), (444, 486)], robe_light, 28, None, 0)
    p.line([(430, 462), (466, 522)], rgba(robe_light, 140), 3)
    # 骨手
    for fx, fy, rr in ((438, 442, 15), (458, 452, 21)):
        p.circle((fx, fy), rr, bone, deep, 2.4)
    for k in range(4):
        angle = math.radians(-68 + k * 24)
        start = (450, 450)
        mid = (start[0] + math.cos(angle) * 32, start[1] + math.sin(angle) * 32)
        tip = (mid[0] + math.cos(angle) * 22, mid[1] + math.sin(angle) * 22)
        p.limb([start, mid, tip], bone_shadow, 8, deep, 3)
        p.line([start, mid, tip], bone, 4)
    # 掌中的魂火
    hand_fire = (478, 384)
    p.glow(hand_fire, 110, cyan, 140)
    p.circle(hand_fire, 32, rgba(130, 214, 255, 235), rgba(ice, 220), 3)
    p.circle((hand_fire[0] - 8, hand_fire[1] - 10), 11, ice, None)
    for i in range(5):
        angle = math.radians(-150 + i * 34)
        p.soft_line([(hand_fire[0] + math.cos(angle) * 30, hand_fire[1] + math.sin(angle) * 30),
                     (hand_fire[0] + math.cos(angle) * 88, hand_fire[1] + math.sin(angle) * 88 - 12)],
                    cyan, 4, 70)

    # 左臂（画面左）握持牧杖
    p.limb([(178, 482), (128, 534), (108, 520)], robe_mid, 62, deep, 6)
    p.limb([(178, 492), (138, 528), (112, 518)], robe_light, 22, None, 0)
    p.circle((106, 516), 21, robe_dark, deep, 3)
    p.circle((106, 512), 16, (72, 82, 130), None)
    for k in range(3):
        yy = 500 + k * 10
        p.line([(98, yy), (120, yy + 2)], rgba(gold, 150), 2)
    p.circle((94, 514), 11, bone, deep, 2)
    p.circle((116, 508), 9, bone, deep, 1.8)

    # 飘浮的亡魂骷髅
    for sx, sy, sr, eye_col in ((486, 294, 30, cyan), (534, 446, 24, (176, 148, 255)),
                                (438, 226, 22, cyan)):
        p.glow((sx, sy), sr * 3.2, eye_col, 95)
        draw_skull(p, (sx, sy), sr, (224, 228, 232), (30, 32, 58), eye_col, glow=True, cracks=False)
        p.soft_line([(sx, sy + sr * 1.3), (sx - 8, sy + sr * 2.2), (sx + 4, sy + sr * 2.8)],
                    rgba(eye_col, 130), 2.4, 70)
    # 小鬼火
    for fx, fy, size in ((522, 200, 10), (164, 640, 7), (500, 610, 8)):
        p.glow((fx, fy), size * 4.0, cyan, 130, steps=7)
        p.polygon([(fx, fy - size * 2.3), (fx + size, fy + size), (fx, fy + size * 0.6),
                   (fx - size, fy + size)], (198, 240, 255), None)

    # 兜帽与主教冠
    p.ellipse((300, 230), 96, 116, (26, 30, 58), deep, 3.6)
    mitre = [(204, 208), (206, 142), (240, 82), (300, 28), (360, 82), (394, 142), (396, 208)]
    p.polygon(mitre, (36, 44, 82), deep, 4.2)
    p.polygon([(300, 46), (338, 94), (360, 152), (322, 204), (278, 204), (240, 152), (262, 94)],
              (56, 68, 116), None)
    p.line([(206, 206), (300, 30), (394, 206)], rgba(gold, 210), 4)
    p.line([(252, 206), (300, 54), (348, 206)], rgba(slate, 130), 2)
    # 冠中央的魂眼徽记
    p.glow((300, 126), 44, cyan, 145)
    p.ellipse((300, 126), 28, 18, (200, 240, 255), rgba(gold, 220), 3)
    p.ellipse((300, 126), 10, 13, (24, 28, 56), None)
    p.circle((296, 122), 3, ice, None)
    p.circle((300, 40), 9, gold, deep, 2)
    # 头巾与骷髅脸
    p.ellipse((300, 264), 74, 82, (18, 22, 44), deep, 3)
    draw_skull(p, (300, 262), 58, bone, (26, 28, 48), cyan, glow=True, cracks=True)
    # 面甲两侧的垂布
    for side in (-1, 1):
        veil = [(300 + side * 58, 256), (300 + side * 78, 320), (300 + side * 64, 382),
                (300 + side * 42, 342)]
        p.polygon(veil, (30, 36, 66), deep, 2.4)
        p.line([(300 + side * 62, 270), (300 + side * 66, 358)], rgba(slate, 120), 2.2)

    # 前景冷雾与魂光粒子
    for side in (-1, 1):
        for k in range(2):
            cx = 300 + side * (140 + k * 44)
            cy = 700 + k * 26
            p.soft_line([(cx, cy), (cx - side * 12, cy - 70), (cx + side * 6, cy - 130)],
                        (120, 206, 255), 4, 65)
    p.particles((30, 50, 570, 760), 58, (170, 218, 255), (1.0, 2.6), (90, 210))
    p.particles((100, 100, 500, 650), 14, (240, 248, 255), (0.8, 1.6), (100, 220))
    return p.save("death_bishop.png")


# ---------------------------------------------------------------------------
# BOSS 5：影刃追猎者 Shadow Stalker
# ---------------------------------------------------------------------------
def draw_shadow_stalker():
    p = Painter(seed=61)
    violet = (108, 84, 150)
    deep = (14, 9, 28)
    cloak_dark = (34, 22, 60)
    cloak_mid = (62, 40, 104)
    cloak_light = (112, 78, 176)
    lilac = (186, 144, 255)
    cyan = (140, 236, 255)
    steel = (196, 178, 238)
    black = (14, 10, 24)

    # 背景：紫雾、残月斩痕
    p.glow((310, 360), 340, violet, 118)
    p.glow((250, 310), 230, (150, 96, 220), 80)
    p.arc((300, 380), 248, 248, -118, 26, rgba(lilac, 90), 5)
    p.arc((300, 380), 266, 266, -102, 8, rgba(cyan, 70), 2)
    # 大的紫色斩月弧
    for radius, col, width, alpha in ((214, (188, 120, 255), 10, 55), (232, (136, 226, 255), 4, 45)):
        p.arc((300, 390), radius, radius, -150, -50, rgba(col, alpha), width)
    # 背景暗雾
    for i in range(4):
        pts = [(50 + i * 30, 740 - i * 22), (150, 690 - i * 18), (270, 720 - i * 12),
               (430, 680 - i * 20), (560 - i * 24, 730 - i * 10)]
        p.soft_line(pts, (88, 58, 146), 26, 30)

    # 影子替身：后方偏左的暗影轮廓 + 两点冷光
    shadow_hood = [(236, 162), (170, 204), (142, 286), (158, 360), (122, 470),
                   (64, 470), (54, 640), (112, 818), (248, 818), (290, 626),
                   (310, 472), (310, 344), (278, 244)]
    p.polygon(shadow_hood, (34, 22, 62), rgba(160, 110, 240, 110), 3.4)
    p.ellipse((235, 260), 44, 58, (10, 8, 22), None)
    for side in (-1, 1):
        eye = (235 + side * 19, 260)
        p.glow(eye, 26, cyan, 140, steps=7)
        p.ellipse(eye, 8, 4.5, (206, 248, 255), None)
    p.soft_line([(224, 310), (232, 390), (212, 474)], rgba(lilac, 130), 4, 80)
    p.soft_line([(122, 476), (90, 590), (72, 730)], rgba(violet, 120), 5, 70)

    # 披风 / 大围巾后摆
    back_cloak = [(214, 360), (404, 370), (460, 480), (530, 660), (556, 806),
                  (476, 770), (432, 808), (368, 764), (302, 812), (236, 772),
                  (164, 810), (116, 744), (146, 576)]
    p.polygon(back_cloak, (40, 26, 70), deep, 3.8)
    p.polygon([(236, 404), (300, 420), (284, 700), (236, 794), (164, 776), (170, 582)],
              (56, 36, 94), None)
    p.polygon([(300, 420), (382, 394), (438, 556), (452, 760), (384, 796), (320, 706)],
              (48, 30, 82), None)
    p.soft_line([(368, 420), (430, 580), (496, 756)], rgba(lilac, 140), 5, 75)
    p.soft_line([(232, 430), (186, 590), (164, 744)], rgba(cyan, 120), 4, 70)

    # 躯干：贴身皮甲
    torso = [(214, 386), (398, 386), (426, 508), (386, 648), (300, 694), (216, 648),
             (176, 508)]
    p.polygon(torso, (44, 28, 76), deep, 3.8)
    p.polygon([(224, 400), (284, 412), (270, 588), (222, 626), (190, 508)],
              (68, 44, 108), None)
    p.polygon([(322, 412), (382, 400), (412, 508), (382, 628), (330, 588)],
              (50, 32, 86), None)
    # 交叉带与胸扣
    p.polygon([(206, 410), (236, 398), (402, 594), (372, 608)], (26, 18, 42), lilac, 2.2)
    p.polygon([(394, 410), (364, 398), (198, 594), (228, 610)], (32, 20, 46), rgba(lilac, 170), 2.2)
    p.circle((300, 520), 20, (88, 58, 138), deep, 2.6)
    p.circle((300, 520), 8, cyan, None)
    for yy in (560, 600, 640):
        p.arc((300, yy), 74, 24, 14, 166, rgba(lilac, 85), 2)
    # 腰间紫布
    p.polygon([(206, 620), (394, 620), (430, 700), (342, 672), (300, 712),
               (256, 672), (170, 700)], (62, 40, 104), deep, 3.0)
    p.line([(204, 632), (300, 670), (396, 632)], rgba(lilac, 150), 3)

    # 肩甲：画面右侧尖刺护肩
    for tip_x, tip_y, base_x in ((410, 300, 360), (448, 330, 390), (376, 300, 340)):
        p.polygon([(base_x, 398), (tip_x, tip_y), (base_x + 42, 412)], (64, 42, 104), deep, 2.8)
        p.line([(base_x, 398), (tip_x, tip_y)], rgba(lilac, 150), 3)
    p.circle((388, 448), 78, (58, 38, 96), deep, 3.6)
    p.ellipse((384, 420), 54, 32, (92, 62, 140), None)
    p.arc((388, 448), 64, 64, 190, 350, rgba(cyan, 140), 4)
    p.circle((396, 444), 14, cyan, deep, 2)
    p.circle((396, 444), 5, (238, 250, 255), None)
    # 左侧小肩甲（被围巾遮住）
    p.ellipse((216, 438), 56, 44, (52, 34, 88), deep, 3)
    p.arc((216, 438), 48, 36, 180, 330, rgba(lilac, 150), 3)

    # 左臂上举：反手弯刀
    p.limb([(198, 428), (150, 482), (132, 398)], (56, 36, 94), 30, deep, 6)
    p.limb([(150, 482), (132, 398)], (78, 52, 122), 25, None, 0)
    p.arc((140, 402), 30, 30, 200, 330, rgba(cyan, 130), 3)
    # 左刀
    blade = [(122, 370), (58, 326), (16, 230), (38, 142), (78, 104), (64, 180),
             (84, 250), (126, 314), (146, 350)]
    p.glow((82, 234), 110, (190, 96, 255), 105)
    p.polygon(blade, (52, 34, 84), deep, 3.4)
    p.polygon([(78, 104), (44, 170), (38, 242), (64, 304), (76, 240), (62, 176)],
              steel, None)
    p.soft_line([(78, 104), (38, 142), (16, 230), (58, 326), (122, 370)],
                (222, 164, 255), 3.5, 180)
    p.line([(122, 370), (148, 354)], (40, 26, 60), 12)
    p.line([(122, 370), (148, 354)], (148, 110, 196), 5)
    # 握刀手
    p.circle((132, 388), 21, (86, 58, 118), deep, 2.6)
    for k in range(3):
        p.arc((132, 388), 15, 10, 20 + k * 20, 150, rgba(deep, 150), 2)

    # 右臂斜持：第二把弯刀
    p.limb([(396, 454), (448, 520), (420, 584)], (56, 36, 94), 30, deep, 6)
    p.limb([(448, 520), (420, 584)], (78, 52, 122), 25, None, 0)
    p.arc((426, 570), 30, 30, 210, 330, rgba(lilac, 130), 3)
    blade2 = [(434, 598), (500, 632), (552, 714), (540, 796), (496, 780), (512, 714),
              (486, 658), (424, 626), (408, 602)]
    p.glow((504, 700), 110, (180, 100, 255), 95)
    p.polygon(blade2, (52, 34, 84), deep, 3.4)
    p.polygon([(496, 780), (548, 724), (548, 682), (510, 690), (510, 736), (476, 766)],
              steel, None)
    p.soft_line([(496, 780), (540, 796), (552, 714), (500, 632), (434, 598)],
                (206, 150, 255), 3.5, 170)
    p.line([(418, 590), (438, 606)], (40, 26, 60), 12)
    p.line([(418, 590), (438, 606)], (148, 110, 196), 5)
    p.circle((426, 586), 20, (86, 58, 118), deep, 2.4)

    # 兜帽与围巾
    scarf = [(194, 338), (300, 372), (406, 336), (446, 374), (512, 366), (556, 420),
             (500, 428), (472, 404), (410, 406), (354, 404), (300, 430), (246, 404),
             (188, 404), (128, 436), (74, 392), (146, 352)]
    p.polygon(scarf, (44, 28, 74), deep, 3.2)
    p.polygon([(236, 356), (300, 380), (364, 356), (396, 372), (300, 404), (204, 370)],
              (88, 58, 134), None)
    p.line([(176, 366), (300, 398), (424, 362)], rgba(lilac, 150), 4)
    hood = [(300, 128), (230, 174), (190, 258), (182, 334), (220, 386), (300, 410),
            (380, 386), (418, 334), (410, 258), (370, 174)]
    p.polygon(hood, (40, 26, 68), deep, 4.0)
    # 兜帽尖角
    p.polygon([(258, 152), (212, 84), (232, 172), (268, 204)], (42, 28, 72), deep, 3)
    p.polygon([(342, 152), (392, 80), (370, 170), (334, 202)], (42, 28, 72), deep, 3)
    p.line([(218, 94), (250, 174)], rgba(lilac, 140), 3)
    p.line([(386, 92), (352, 176)], rgba(lilac, 130), 3)
    p.polygon([(300, 160), (252, 194), (216, 262), (216, 326), (252, 368), (300, 386),
               (348, 368), (384, 326), (384, 262), (348, 194)], (60, 40, 96), None)
    # 面部阴影
    p.ellipse((300, 272), 62, 78, (10, 8, 24), None)
    # 尖锐双眼
    for side in (-1, 1):
        eye = (300 + side * 27, 262)
        p.glow(eye, 32, cyan if side > 0 else lilac, 155, steps=8)
        p.polygon([(eye[0] - side * 18, 264), (eye[0] + side * 18, 252),
                   (eye[0] + side * 13, 272), (eye[0] - side * 12, 276)],
                  (214, 250, 255) if side > 0 else (234, 190, 255), None)
        p.circle((eye[0] + side * 3, 263), 4, (20, 12, 34), None)
        p.circle((eye[0] - 2, 260), 1.5, (255, 255, 255), None)
        # 上方眉骨红线
        p.line([(eye[0] - side * 22, 244), (eye[0] + side * 22, 236)], rgba(violet, 190), 3)
    # 面罩：破损的毒牙笑弧
    p.polygon([(254, 306), (300, 320), (346, 306), (336, 344), (300, 358), (264, 344)],
              (34, 24, 52), (112, 82, 166), 2.4)
    for i in range(7):
        x = 268 + i * 10
        p.polygon([(x, 314 + abs(i - 3) * 1.5), (x + 5, 340 - abs(i - 3) * 2),
                   (x + 10, 314 + abs(i - 3) * 1.5)], (198, 186, 232), None)
    # 兜帽边缘点光
    p.arc((300, 266), 82, 98, 196, 344, rgba(lilac, 150), 3)

    # 前景紫雾与冷光微粒
    for i in range(4):
        pts = [(80 + i * 18, 800 - i * 20), (190, 754 - i * 18), (320, 788 - i * 12),
               (470 - i * 20, 752 - i * 14), (572, 790 - i * 10)]
        p.soft_line(pts, (132, 90, 198), 22, 28)
    p.particles((30, 70, 570, 760), 58, (174, 138, 246), (1.0, 2.6), (80, 210))
    p.particles((90, 110, 500, 650), 14, (150, 238, 255), (0.7, 1.7), (90, 220))
    p.glow((300, 620), 130, (120, 80, 200), 28, steps=10)
    return p.save("shadow_stalker.png")


# ---------------------------------------------------------------------------
# BOSS 6：巨型头颅 Giant Head
# ---------------------------------------------------------------------------
def draw_giant_head():
    p = Painter(seed=71)
    bronze = (196, 150, 96)
    deep = (22, 16, 22)
    stone = (72, 58, 48)
    stone_mid = (108, 86, 64)
    stone_light = (158, 124, 84)
    gold = (236, 194, 110)
    cyan = (126, 228, 255)
    white = (242, 252, 255)
    patina = (86, 136, 112)

    p.glow((300, 360), 350, bronze, 140)
    p.glow((300, 390), 250, (255, 190, 100), 80)
    # 转动法阵：环、刻度与旋转激光
    center = (300, 380)
    for rx, ry, color, width, alpha in ((280, 250, cyan, 5, 75), (250, 225, gold, 3, 110),
                                        (220, 195, cyan, 2, 95), (300, 270, bronze, 2, 70)):
        p.arc(center, rx, ry, 15, 345, rgba(color, alpha), width)
        p.arc(center, rx, ry, 195, 525, rgba(color, alpha * 0.55), width * 0.7)
    for index in range(16):
        angle = math.radians(index * 22.5)
        inner = 244 if index % 2 else 228
        p.line([(center[0] + math.cos(angle) * inner, center[1] + math.sin(angle) * inner * 0.9),
                (center[0] + math.cos(angle) * 292, center[1] + math.sin(angle) * 292 * 0.9)],
               rgba(gold, 130), 2)
    # 背后斜向激光
    for angle_deg, alpha in ((-32, 90), (148, 65), (64, 55), (242, 70)):
        angle = math.radians(angle_deg)
        p.soft_line([(center[0] - math.cos(angle) * 320, center[1] - math.sin(angle) * 320),
                     (center[0] + math.cos(angle) * 320, center[1] + math.sin(angle) * 320)],
                    cyan, 7, alpha)

    # 两侧悬浮巨臂
    for side in (-1, 1):
        arm = [(16, 806), (28, 690), (62, 598), (48, 520), (82, 454),
               (150, 436), (202, 486), (208, 584), (254, 696), (272, 806)]
        if side > 0:
            arm = [(600 - x, y) for x, y in arm]
        p.polygon(arm, stone, deep, 4.2)
        # 上臂石块和拳
        fist = [(56, 514), (66, 442), (128, 404), (196, 442), (206, 520),
                (160, 574), (104, 574)]
        if side > 0:
            fist = [(600 - x, y) for x, y in fist]
        p.polygon(fist, stone_mid, deep, 4.0)
        p.polygon([(84, 460), (132, 428), (178, 456), (170, 512), (116, 536)],
                  (140, 108, 74) if side < 0 else stone_mid, None)
        # 青铜腕带和裂纹
        for bx in (128 if side < 0 else 472,):
            p.line([(bx - 46, 560), (bx + 48, 540)], rgba(gold, 200), 8)
            p.line([(bx - 46, 548), (bx + 48, 528)], rgba((255, 230, 160), 170), 2.5)
        cracks = [[(72 if side < 0 else 528, 610), (108 if side < 0 else 492, 660),
                   (88 if side < 0 else 512, 746)],
                  [(156 if side < 0 else 444, 488), (144 if side < 0 else 456, 570),
                   (178 if side < 0 else 422, 624)]]
        for crack in cracks:
            p.soft_line(crack, cyan, 3.5, 150)
            p.line(crack, rgba(white, 190), 1.5)
        # 手臂内侧符文
        for j in range(2):
            rx = 92 if side < 0 else 508
            ry = 686 + j * 36
            p.line([(rx - 8, ry), (rx + 8, ry + 8)], rgba(cyan, 190), 3)
            p.line([(rx + 8, ry), (rx - 8, ry + 8)], rgba(cyan, 190), 3)
    # 锁住巨臂的锁链
    for side in (-1, 1):
        chain_x = 176 if side < 0 else 424
        pts = [(chain_x + side * 36 * math.sin(i * 0.9), 408 + i * 30) for i in range(10)]
        p.line(pts, (60, 50, 44), 8)
        p.line(pts, gold, 3)
        for cx, cy in pts[::2]:
            p.circle((cx, cy), 7, stone_mid, deep, 1.6)

    # 巨型头颅：石质巨像头
    head = [(300, 92), (212, 118), (154, 186), (132, 286), (156, 392), (204, 482),
            (256, 530), (300, 542), (344, 530), (396, 482), (444, 392), (468, 286),
            (446, 186), (388, 118)]
    p.polygon(head, stone_mid, deep, 4.6)
    p.polygon([(300, 112), (226, 136), (176, 198), (158, 290), (180, 376), (222, 458),
               (268, 500), (300, 512), (332, 500), (378, 458), (420, 376), (442, 290),
               (424, 198), (374, 136)], (130, 100, 74), None)
    # 眉骨
    p.polygon([(172, 242), (300, 202), (428, 242), (412, 296), (300, 268), (188, 296)],
              stone_light, deep, 3.6)
    p.line([(190, 258), (300, 226), (410, 258)], rgba((255, 224, 160), 170), 4)
    # 眼窝与激光眼
    for side in (-1, 1):
        socket = [(300 + side * 56, 288), (300 + side * 122, 272), (300 + side * 132, 330),
                  (300 + side * 70, 344)]
        if side > 0:
            socket = sorted(socket, key=lambda q: q[0])
        p.polygon(socket, (22, 18, 22), deep, 3.0)
        eye = (300 + side * 92, 310)
        p.glow(eye, 56, cyan, 180)
        p.polygon([(eye[0] - side * 26, 310), (eye[0] + side * 24, 296),
                   (eye[0] + side * 18, 322), (eye[0] - side * 18, 328)],
                  (180, 244, 255), None)
        p.circle((eye[0] + side * 2, 310), 6, white, None)
        p.line([(eye[0] - side * 34, 282), (eye[0] + side * 34, 262)], rgba(cyan, 160), 3)
    # 额心巨眼 / 核心
    forehead = (300, 192)
    p.glow(forehead, 80, cyan, 150)
    p.ellipse(forehead, 34, 46, (24, 20, 26), rgba(gold, 200), 3.4)
    p.ellipse(forehead, 24, 32, (188, 240, 255), None)
    p.ellipse(forehead, 9, 20, (20, 24, 36), None)
    p.circle((294, 184), 3, white, None)
    p.spikes(forehead, 56, 5, 27, gold, deep, rotation=-1.57, spread=0.72)
    # 鼻梁
    p.polygon([(300, 268), (338, 390), (300, 414), (262, 390)], (86, 68, 54), deep, 3.0)
    p.polygon([(300, 280), (316, 376), (300, 390), (284, 376)], (142, 110, 80), None)
    p.ellipse((300, 408), 22, 10, (22, 18, 22), None)
    # 颧骨与脸颊裂纹
    for side in (-1, 1):
        cheek = [(300 + side * 88, 352), (300 + side * 158, 334),
                 (300 + side * 146, 430), (300 + side * 90, 450)]
        if side > 0:
            cheek = [(600 - x, y) for x, y in cheek]
        p.polygon(cheek, (112, 86, 62), None)
        p.soft_line([(300 + side * 154, 352), (300 + side * 128, 390),
                     (300 + side * 144, 432)], cyan, 3, 140)
    # 嘴：石质獠牙与口中激光
    mouth = [(232, 452), (300, 432), (368, 452), (356, 492), (300, 512), (244, 492)]
    p.polygon(mouth, (20, 16, 20), deep, 3.0)
    p.glow((300, 478), 66, cyan, 170)
    p.polygon([(252, 460), (300, 448), (348, 460), (334, 472), (300, 478), (266, 472)],
              (170, 238, 255), None)
    for i in range(6):
        x = 258 + i * 15
        p.polygon([(x, 448), (x + 7, 476), (x + 14, 448)], stone_light, deep, 1.4)
    # 下巴刻纹
    for i in range(4):
        p.line([(270 + i * 20, 504), (266 + i * 20, 536)], rgba((212, 170, 106), 190), 3)
    # 头顶石冠：悬浮碎块
    for i in range(5):
        cx = 236 + i * 32
        cy = 76 - (i % 2) * 10
        pts = [(cx - 16, cy + 22), (cx - 6, cy - 10), (cx + 14, cy - 22), (cx + 20, cy + 12)]
        p.polygon(pts, gold, deep, 2.8)
        p.glow((cx, cy), 30, gold, 70, steps=6)
    # 额头与脸颊的金色纹饰
    for side in (-1, 1):
        p.line([(300 + side * 34, 206), (300 + side * 78, 188), (300 + side * 118, 206)],
               rgba(gold, 180), 4)
        p.circle((300 + side * 132, 388), 10, gold, deep, 2)
        p.circle((300 + side * 132, 388), 4, cyan, None)
    # 青苔/风化痕迹
    for i in range(8):
        x = 210 + i * 25
        y = 142 + (i % 3) * 12
        p.line([(x, y), (x + 12, y + 24)], rgba(patina, 130), 4)

    # 锁链与底部碎石
    for side in (-1, 1):
        for k in range(3):
            cx = 300 + side * (138 + k * 34)
            cy = 596 + k * 36
            pts = [(cx - 22, cy - 20), (cx, cy + 4), (cx + 22, cy - 16)]
            p.line(pts, (58, 46, 42), 5)
            p.line(pts, bronze, 2)
    p.particles((40, 50, 560, 760), 42, (255, 208, 126), (1.1, 2.8), (90, 210))
    p.particles((120, 90, 480, 560), 14, (170, 238, 255), (0.8, 1.7), (100, 220))
    p.glow((300, 500), 160, cyan, 34, steps=10)
    return p.save("giant_head.png")


# ---------------------------------------------------------------------------
# BOSS 7：深渊之主 Abyss Lord
# ---------------------------------------------------------------------------
def draw_abyss_lord():
    p = Painter(seed=81)
    violet = (128, 96, 208)
    deep = (14, 10, 30)
    robe_dark = (28, 20, 58)
    robe_mid = (56, 38, 104)
    robe_light = (108, 78, 176)
    lilac = (192, 158, 255)
    magenta = (206, 114, 255)
    cyan = (120, 232, 255)
    ember = (255, 122, 72)
    gold = (224, 178, 100)
    bone = (228, 218, 236)

    p.glow((300, 360), 350, violet, 125)
    p.glow((300, 350), 240, (140, 90, 235), 80)
    # 三相法阵：橙（熔核）/紫（虚缚）/青（终焉）
    phase_specs = ((238, ember, -150, 20, 5, 110), (252, magenta, 60, 230, 4, 95),
                   (266, cyan, 160, 330, 3, 90))
    for radius, color, start_deg, end_deg, width, alpha in phase_specs:
        p.arc((300, 370), radius, radius, start_deg, end_deg, rgba(color, alpha), width)
        p.arc((300, 370), radius - 14, radius - 14, start_deg + 12, end_deg - 12,
              rgba(color, alpha * 0.55), max(1.5, width * 0.5))
    for i in range(9):
        angle = math.radians(-160 + i * 42)
        px = 300 + math.cos(angle) * 278
        py = 370 + math.sin(angle) * 278
        col = (ember, magenta, cyan)[i % 3]
        p.glow((px, py), 28, col, 120, steps=7)
        p.circle((px, py), 8, col, deep, 1.8)

    # 背后虚空触手与暗影披风
    for side in (-1, 1):
        for k in range(3):
            base_x = 300 + side * (70 + k * 44)
            pts = [(base_x, 520), (base_x + side * (90 + k * 10), 430 - k * 22),
                   (base_x + side * (150 - k * 12), 260 - k * 34),
                   (base_x + side * (120 - k * 16), 120 - k * 20)]
            if side > 0:
                pts = [(600 - x, y) for x, y in pts]
            p.soft_line(pts, magenta if k == 1 else violet, 18 - k * 3, 38)
            p.line(pts, rgba((42, 26, 78), 240), 11 - k * 2)
            p.line(pts, rgba(lilac, 170), 2.4)
            p.circle(pts[-1], 8, cyan if k == 0 else magenta, deep, 2)
    # 暗影双翼 / 大披风
    for side in (-1, 1):
        wing = [(300 + side * 40, 396), (300 + side * 134, 300), (300 + side * 232, 160),
                (300 + side * 262, 300), (300 + side * 226, 336), (300 + side * 288, 440),
                (300 + side * 206, 414), (300 + side * 250, 566), (300 + side * 170, 504),
                (300 + side * 62, 544)]
        if side > 0:
            wing = [(600 - x, y) for x, y in wing]
        p.polygon(wing, (30, 20, 64), deep, 3.8)
        # 翼骨/流光
        bones = [[(300 + side * 70, 420), (300 + side * 160, 300), (300 + side * 228, 184)],
                 [(300 + side * 90, 460), (300 + side * 190, 380), (300 + side * 262, 318)],
                 [(300 + side * 96, 510), (300 + side * 170, 480), (300 + side * 236, 470)]]
        for rib in bones:
            if side > 0:
                rib = [(600 - x, y) for x, y in rib]
            p.line(rib, rgba(lilac, 150), 3)
            p.soft_line(rib, magenta, 5, 55)
        p.soft_line([(300 + side * 250, 292), (300 + side * 280, 430)],
                    cyan if side > 0 else ember, 4, 90)

    # 高领
    for side in (-1, 1):
        collar = [(226, 418), (152, 350), (106, 194), (158, 150), (228, 282), (282, 346)]
        if side > 0:
            collar = [(600 - x, y) for x, y in collar]
        p.polygon(collar, (34, 24, 70), deep, 3.6)
        p.line([(156 if side < 0 else 444, 162), (206 if side < 0 else 394, 300)],
               rgba(lilac, 150), 4)
        p.line([(128 if side < 0 else 472, 196), (178 if side < 0 else 422, 322)],
               rgba(gold, 160), 3)
        p.circle((150 if side < 0 else 450, 154), 10, gold, deep, 2)

    # 主长袍
    robe = [(184, 416), (416, 416), (464, 540), (532, 816), (452, 786), (414, 838),
            (354, 800), (300, 830), (246, 800), (186, 838), (148, 786), (68, 816),
            (136, 540)]
    p.polygon(robe, robe_dark, deep, 4.2)
    p.polygon([(214, 434), (386, 434), (418, 814), (182, 814)], robe_mid, None)
    p.polygon([(252, 440), (348, 440), (370, 820), (230, 820)], (72, 50, 128), None)
    # 中央祭袍与金色符带
    p.polygon([(270, 468), (300, 510), (330, 468), (350, 820), (300, 802), (250, 820)],
              (42, 30, 86), rgba(gold, 200), 3.2)
    p.line([(300, 516), (300, 792)], rgba(gold, 160), 3)
    for yy in (566, 620, 674, 728):
        p.arc((300, yy), 42, 15, 15, 165, rgba(lilac, 130), 2)
        p.circle((300, yy + 26), 5, gold, deep, 1.2)
    # 外袍金色滚边
    p.line([(192, 442), (152, 768), (180, 815)], rgba(gold, 170), 4)
    p.line([(408, 442), (448, 768), (420, 815)], rgba(gold, 150), 4)
    for side in (-1, 1):
        p.soft_line([(300 + side * 132, 560), (300 + side * 170, 690), (300 + side * 156, 798)],
                    magenta, 4, 70)

    # 胸前三相核心
    core = (300, 566)
    p.glow(core, 150, (160, 96, 255), 150)
    p.circle(core, 54, (14, 10, 28), deep, 4)
    p.glow(core, 62, (220, 150, 255), 130, steps=12)
    # 三个色相环
    for radius, color, start, end in ((58, ember, -150, 20), (66, magenta, 60, 230),
                                      (74, cyan, 160, 330)):
        p.arc(core, radius, radius, start, end, rgba(color, 220), 4)
    # 中央三叶炎
    for index, color in enumerate((ember, magenta, cyan)):
        angle = math.radians(-90 + index * 120)
        tip = (core[0] + math.cos(angle) * 38, core[1] + math.sin(angle) * 38)
        left = (core[0] + math.cos(angle - 0.7) * 20, core[1] + math.sin(angle - 0.7) * 20)
        right = (core[0] + math.cos(angle + 0.7) * 20, core[1] + math.sin(angle + 0.7) * 20)
        p.polygon([left, tip, right], color, None)
    p.circle(core, 17, (246, 228, 255), None)
    p.circle(core, 8, deep, None)
    p.glow(core, 80, cyan, 50, steps=9)

    # 双臂：张开利爪，左手熔火 / 右手虚青
    for side in (-1, 1):
        shoulder = (300 + side * 124, 468)
        elbow = (300 + side * 190, 552)
        hand = (300 + side * 214, 448)
        p.limb([shoulder, elbow, hand], (64, 44, 112), 50, deep, 7)
        p.line([(shoulder[0] + side * 10, shoulder[1] + 16),
                (elbow[0] - side * 4, elbow[1] - 20)], rgba(lilac, 150), 7)
        # 袖口与护腕
        p.limb([(300 + side * 202, 492), (300 + side * 214, 458)], (42, 30, 78), 56, deep, 5)
        p.line([(300 + side * 188, 494), (300 + side * 230, 474)], rgba(gold, 180), 4)
        p.line([(300 + side * 194, 512), (300 + side * 234, 492)], rgba(lilac, 140), 2.4)
        # 手掌与爪
        hand_c = hand
        p.circle(hand_c, 27, (54, 36, 96), deep, 3.0)
        for k in range(4):
            angle = math.radians(-60 + k * 32) if side > 0 else math.radians(240 - k * 32)
            base = (hand_c[0] + math.cos(angle) * 18, hand_c[1] + math.sin(angle) * 18)
            mid = (hand_c[0] + math.cos(angle) * 38, hand_c[1] + math.sin(angle) * 38)
            tip = (hand_c[0] + math.cos(angle + 0.22) * 62, hand_c[1] + math.sin(angle + 0.22) * 62)
            p.limb([base, mid, tip], (80, 58, 128), 12, deep, 4)
            p.line([mid, tip], rgba(lilac, 150), 2.4)
        # 双手能量
        energy = ember if side < 0 else cyan
        other = (255, 206, 120) if side < 0 else (170, 244, 255)
        p.glow(hand_c, 86, energy, 130)
        p.circle(hand_c, 25, rgba(energy, 170), rgba(other, 190), 2.4)
        p.circle((hand_c[0] - 5, hand_c[1] - 8), 8, other, None)
        for k in range(3):
            a = math.radians(k * 120 + (0 if side < 0 else 60))
            p.soft_line([hand_c, (hand_c[0] + math.cos(a) * 70, hand_c[1] + math.sin(a) * 70)],
                        energy, 3, 70)

    # 肩甲
    for side in (-1, 1):
        cx = 300 + side * 142
        cy = 450
        for tx, ty, bx, by in ((side * 92, -96, side * 32, -26),
                               (side * 132, -58, side * 70, -8),
                               (side * 152, -14, side * 86, 22)):
            p.polygon([(cx + bx - 20, cy + by - 8), (cx + tx, cy + ty),
                       (cx + bx + 12, cy + by + 26)], (58, 40, 106), deep, 3)
            p.line([(cx + bx - 16, cy + by - 4), (cx + tx, cy + ty)], rgba(lilac, 140), 3)
        p.circle((cx, cy), 74, (44, 30, 84), deep, 3.8)
        p.ellipse((cx - side * 8, cy - 20), 54, 34, (84, 58, 138), None)
        p.arc((cx, cy), 64, 64, 190, 350, rgba(lilac, 180), 4)
        p.arc((cx, cy), 48, 48, 190, 352, rgba(gold, 160), 2.4)
        p.circle((cx + side * 16, cy - 6), 14, gold, deep, 2.2)
        p.circle((cx + side * 16, cy - 6), 6, (44, 28, 78), None)

    # 头部与三相面甲
    head_center = (300, 244)
    p.circle(head_center, 80, (42, 28, 78), deep, 4.2)
    p.ellipse((300, 212), 70, 46, (78, 54, 124), None)
    p.arc(head_center, 70, 70, 196, 346, rgba(lilac, 180), 5)
    p.polygon([(300, 164), (326, 202), (312, 218), (288, 218), (274, 202)],
              (100, 70, 148), deep, 2.6)
    # 深渊王冠：三根晶角
    horn_data = (
        (-1, 130, 28, ember),
        (0, 54, 40, magenta),
        (1, 130, 28, cyan),
    )
    for side, height, width, color in horn_data:
        if height == 54:
            base = [(264, 186), (300, 130), (336, 186)]
            p.polygon([base[0], (300, 18), base[2]], (54, 38, 98), deep, 3.4)
            p.line([(300, 24), (300, 150)], rgba(color, 210), 4)
            p.polygon([(286, 180), (300, 116), (314, 180)], rgba(color, 120), None)
            p.glow((300, 100), 60, color, 120)
        else:
            pts = bezier([(300 + side * 44, 190), (300 + side * 88, 168),
                          (300 + side * 128, 108), (300 + side * 118, 26)], 22)
            inner = bezier([(300 + side * 74, 44), (300 + side * 82, 108),
                            (300 + side * 70, 152), (300 + side * 32, 178)], 22)
            p.polygon(pts + inner, (48, 32, 86), deep, 3.6)
            p.line(pts[::3], rgba(color, 180), 3.4)
            p.circle(pts[-1], 9, color, deep, 2)
            p.glow(pts[-1], 28, color, 120, steps=7)
    # 面甲与三只眼
    p.polygon([(236, 216), (364, 216), (352, 294), (300, 316), (248, 294)], (26, 18, 48), deep, 3.4)
    p.polygon([(246, 222), (354, 222), (342, 250), (258, 250)], (16, 12, 32), None)
    # 左眼熔火 / 右眼终焉 / 额心虚缚
    for side, color in ((-1, ember), (1, cyan)):
        eye = (300 + side * 31, 238)
        p.glow(eye, 40, color, 170)
        p.polygon([(eye[0] - side * 20, 236), (eye[0] + side * 18, 228),
                   (eye[0] + side * 14, 246), (eye[0] - side * 14, 248)],
                  (255, 224, 180) if side < 0 else (196, 250, 255), None)
        p.circle((eye[0] + side * 3, 238), 4, (30, 18, 44), None)
        p.line([(eye[0] - side * 24, 222), (eye[0] + side * 24, 214)],
               rgba(gold, 190), 3)
    # 额心第三眼（竖眼）
    p.glow((300, 200), 34, magenta, 160)
    p.ellipse((300, 200), 13, 25, (236, 188, 255), rgba(deep, 200), 2)
    p.ellipse((300, 200), 5, 13, (26, 16, 42), None)
    p.circle((298, 194), 2, (255, 240, 255), None)
    # 鼻梁与嘴
    p.line([(300, 244), (300, 300)], rgba((16, 12, 30), 230), 4)
    p.polygon([(278, 282), (322, 282), (330, 310), (300, 324), (270, 310)], (32, 22, 52), None)
    p.arc((300, 286), 26, 28, 20, 160, rgba(gold, 160), 3)
    for i in range(6):
        p.line([(278 + i * 9, 300), (278 + i * 9, 318)], rgba((176, 144, 222), 150), 2)
    # 头部两侧角饰
    for side in (-1, 1):
        p.polygon([(300 + side * 76, 212), (300 + side * 108, 250),
                   (300 + side * 84, 306), (300 + side * 62, 278)], (52, 36, 94), deep, 2.6)
        p.line([(300 + side * 88, 218), (300 + side * 72, 294)], rgba(cyan, 130), 3)
        p.circle((300 + side * 84, 258), 8, gold, deep, 1.8)

    # 悬浮三相碎片
    for cx, cy, color, sz in ((72, 254, ember, 16), (524, 300, cyan, 18),
                              (502, 632, magenta, 14), (98, 640, ember, 12),
                              (138, 120, cyan, 10), (462, 138, magenta, 11)):
        p.glow((cx, cy), sz * 4.0, color, 125, steps=7)
        p.polygon([(cx, cy - sz), (cx + sz, cy), (cx, cy + sz), (cx - sz, cy)],
                  rgba(color, 220), deep, 2)
    # 前景深渊雾与彩色微粒
    for side in (-1, 1):
        for k in range(2):
            cx = 300 + side * (150 + k * 38)
            cy = 710 + k * 24
            p.soft_line([(cx, cy), (cx - side * 14, cy - 80), (cx + side * 8, cy - 142)],
                        cyan if side > 0 else ember, 4, 65)
    p.particles((30, 50, 570, 770), 60, (182, 140, 255), (1.0, 2.6), (90, 210))
    p.particles((80, 100, 520, 680), 16, (255, 156, 112), (0.8, 1.8), (100, 210))
    p.particles((100, 120, 500, 660), 14, (144, 236, 255), (0.8, 1.8), (100, 210))
    p.glow((300, 660), 140, magenta, 28, steps=10)
    return p.save("abyss_lord.png")


# ---------------------------------------------------------------------------
# BOSS 8：双生剑鬼 Twin Sword Wraith
# ---------------------------------------------------------------------------
def draw_twin_sword_wraith():
    p = Painter(seed=91)
    silver = (196, 208, 232)
    deep = (12, 16, 40)
    navy = (22, 28, 64)
    robe_dark = (30, 40, 84)
    robe_mid = (60, 80, 142)
    robe_light = (116, 142, 202)
    pale = (202, 218, 246)
    ice = (222, 248, 255)
    cyan = (128, 226, 255)
    indigo = (42, 50, 104)
    crimson = (196, 52, 74)
    hair = (214, 226, 248)
    gold = (198, 204, 226)

    p.glow((300, 360), 350, (122, 160, 255), 115)
    p.glow((300, 320), 230, cyan, 84)
    # 双生圆月（两个略错开的光轮）
    p.arc((282, 332), 240, 240, -78, 252, rgba(cyan, 105), 4)
    p.arc((318, 332), 254, 254, 102, 430, rgba(silver, 80), 2.6)
    for side in (-1, 1):
        p.soft_line([(300 + side * 140, 420), (300 + side * 250, 250), (300 + side * 292, 120)],
                    cyan, 4, 60)

    # 鬼影真身（后方偏左的淡蓝剑鬼轮廓）
    ghost_hat = [(144, 220), (236, 56), (360, 200), (396, 224), (360, 250), (142, 252)]
    p.polygon(ghost_hat, (48, 78, 132), rgba(160, 224, 255, 120), 3.0)
    ghost_body = [(130, 250), (360, 250), (430, 400), (470, 600), (396, 610), (336, 566),
                  (300, 620), (236, 572), (170, 610), (100, 590), (86, 420)]
    p.polygon(ghost_body, (44, 72, 122), rgba(160, 224, 255, 90), 3)
    p.ellipse((258, 280), 48, 58, (20, 36, 72), None)
    for side in (-1, 1):
        eye = (258 + side * 19, 278)
        p.glow(eye, 24, cyan, 150, steps=7)
        p.ellipse(eye, 8, 4, (210, 248, 255), None)
    p.line([(260, 342), (258, 500), (240, 600)], rgba(120, 186, 255, 110), 3)

    # 四把幽蓝剑影（剑狱轮）
    for start, tip, width, curve, alpha in (
        ((262, 460), (46, 104), 26, 18, 120),
        ((338, 460), (554, 104), 26, -18, 120),
        ((256, 500), (28, 392), 20, 10, 95),
        ((344, 500), (572, 392), 20, -10, 95),
    ):
        poly = blade_polygon(start, tip, width, curve)
        mid = ((start[0] + tip[0]) * 0.5, (start[1] + tip[1]) * 0.5)
        p.glow(mid, 110, cyan, alpha * 0.55)
        p.polygon(poly, (40, 72, 124), rgba(cyan, alpha), 2.8)
        p.soft_line([start, mid, tip], cyan, 2.2, alpha * 0.65)
        # 剑柄
        p.line([start, (start[0] - (tip[0] - start[0]) * 0.12, start[1] - (tip[1] - start[1]) * 0.12)],
               rgba(24, 38, 76, 220), 8)

    # 和服 / 剑士长袍主体
    robe = [(182, 430), (418, 430), (462, 548), (520, 812), (446, 786), (410, 828),
            (362, 792), (300, 822), (238, 792), (190, 828), (154, 786), (80, 812),
            (138, 548)]
    p.polygon(robe, robe_dark, deep, 4.0)
    p.polygon([(214, 442), (386, 442), (420, 812), (180, 812)], robe_mid, None)
    p.polygon([(248, 448), (352, 448), (366, 816), (234, 816)], (72, 96, 158), None)
    # 交领
    p.polygon([(234, 428), (300, 506), (366, 428), (382, 458), (300, 566), (218, 458)],
              pale, deep, 3.4)
    p.polygon([(262, 440), (300, 500), (338, 440), (349, 454), (300, 532), (251, 454)],
              (126, 144, 196), None)
    # 腰带与衣摆纹
    p.polygon([(206, 626), (394, 626), (436, 706), (350, 676), (300, 712), (250, 676),
               (164, 706)], (38, 46, 92), deep, 3.2)
    p.line([(206, 638), (300, 680), (394, 638)], rgba(pale, 150), 3)
    p.circle((300, 660), 16, gold, deep, 2.4)
    p.circle((300, 660), 6, cyan, None)
    for side in (-1, 1):
        p.soft_line([(300 + side * 60, 670), (300 + side * 92, 770), (300 + side * 74, 814)],
                    cyan, 4, 75)
    # 肩甲（银白轻甲）
    for side in (-1, 1):
        cx = 300 + side * 142
        cy = 458
        p.polygon([(cx - side * 48, cy - 42), (cx + side * 56, cy - 54),
                   (cx + side * 88, cy + 2), (cx + side * 42, cy + 58),
                   (cx - side * 34, cy + 42)], (116, 140, 192), deep, 3.4)
        p.polygon([(cx - side * 28, cy - 28), (cx + side * 32, cy - 38),
                   (cx + side * 52, cy - 8), (cx + side * 20, cy + 20),
                   (cx - side * 20, cy + 16)], (180, 200, 234), None)
        p.arc((cx, cy), 58, 58, 192, 350, rgba(cyan, 180), 4)
        p.circle((cx + side * 20, cy + 2), 10, cyan, deep, 2)
        p.circle((cx + side * 20, cy + 2), 4, ice, None)
        # 肩甲流苏
        p.soft_line([(cx - side * 20, cy + 34), (cx - side * 12, cy + 64),
                     (cx - side * 28, cy + 86)], pale, 3, 120)

    # 双臂（半藏在宽袖中）
    for side in (-1, 1):
        shoulder = (300 + side * 124, 474)
        elbow = (300 + side * 184, 590)
        hand = (300 + side * 114, 520)
        p.limb([shoulder, elbow], robe_mid, 58, deep, 6)
        p.limb([elbow, hand], (190, 176, 234), 36, deep, 5)
        p.line([(shoulder[0] + side * 8, shoulder[1] + 20),
                (elbow[0] - side * 4, elbow[1] - 20)], rgba(pale, 130), 4)
        # 袖口
        p.limb([(300 + side * 150, 538), (300 + side * 112, 514)], (204, 218, 244), 46, deep, 5)
        p.line([(300 + side * 150, 540), (300 + side * 114, 520)], rgba(cyan, 150), 3)

    # 主手双刀（向上外张）
    for side, curve in ((-1, 16.0), (1, -16.0)):
        hand = (300 + side * 112, 512)
        tip = (300 + side * 242, 116)
        grip_end = (300 + side * 128, 570)
        poly = blade_polygon(hand, tip, 24, curve=curve)
        p.glow(((hand[0] + tip[0]) * 0.5, (hand[1] + tip[1]) * 0.5), 180, cyan, 90)
        p.polygon(poly, (198, 218, 246), deep, 3.2)
        # 刃口高光
        mid = ((hand[0] + tip[0]) * 0.5, (hand[1] + tip[1]) * 0.5)
        p.soft_line([hand, mid, tip], ice, 2.6, 160)
        # 刀镡
        p.ellipse(hand, 14, 19, gold, deep, 2.2)
        # 刀柄
        p.line([hand, grip_end], (34, 42, 88), 14)
        p.line([hand, grip_end], (102, 118, 176), 6)
        for k in range(3):
            t = (k + 1) / 4.0
            axis_x = hand[0] + (grip_end[0] - hand[0]) * t
            axis_y = hand[1] + (grip_end[1] - hand[1]) * t
            p.line([(axis_x - 8, axis_y + 2), (axis_x + 8, axis_y - 2)], rgba(pale, 190), 2)
        # 握刀的手
        hc = (hand[0] - side * 2, hand[1] + 28)
        p.circle(hc, 22, (152, 170, 214), deep, 2.6)
        for k in (-1, 0, 1):
            p.arc((hc[0], hc[1] + k * 9), 15, 8, 20, 160, rgba(deep, 160), 2)

    # 发丝
    for side in (-1, 1):
        for k in range(4):
            pts = [(300 + side * (40 + k * 8), 224), (300 + side * (72 + k * 10), 300),
                   (300 + side * (64 + k * 14), 386 + k * 12)]
            p.soft_line(pts, hair, 7, 55)
            p.line(pts, rgba(hair, 220), 3.4)
    # 颈部
    p.polygon([(268, 308), (332, 308), (350, 372), (250, 372)], (28, 34, 72), deep, 3)
    p.polygon([(280, 320), (320, 320), (328, 352), (272, 352)], (76, 92, 142), None)

    # 脸：半张白瓷面具 + 半张鬼面
    face_center = (300, 252)
    p.ellipse(face_center, 56, 68, pale, deep, 3.6)
    # 右半张鬼面（画面右）
    p.polygon([(300, 186), (356, 222), (350, 302), (300, 322)], (24, 34, 70), None)
    p.line([(300, 186), (300, 322)], rgba(deep, 230), 4)
    # 面具裂纹
    p.line([(272, 200), (282, 224), (270, 244)], rgba(deep, 120), 2.2)
    p.line([(332, 202), (322, 232), (336, 250)], rgba(ice, 120), 2.2)
    # 双眼
    for side, eye_col, base_col in ((-1, cyan, (22, 28, 54)), (1, crimson, (246, 224, 220))):
        eye = (300 + side * 24, 250)
        p.glow(eye, 34, eye_col, 155, steps=8)
        p.ellipse(eye, 15, 9, base_col, None)
        p.circle((eye[0] + side * 2, 250), 5, eye_col, None)
        p.circle((eye[0] - 2, 247), 1.5, ice, None)
        p.line([(eye[0] - side * 20, 234), (eye[0] + side * 20, 238)], rgba(deep, 210), 3)
    # 鼻梁与嘴
    p.line([(300, 256), (300, 290)], rgba((30, 36, 66), 170), 3)
    p.line([(278, 302), (300, 306), (322, 302)], rgba(deep, 200), 3)
    p.line([(284, 310), (300, 315), (316, 310)], rgba(deep, 100), 2)
    # 半面鬼纹
    for k in range(3):
        p.line([(316 + k * 10, 202), (324 + k * 10, 226)], rgba(crimson, 130), 2)

    # 斗笠（大号锥形）
    brim = [(96, 206), (300, 174), (504, 206), (300, 230)]
    p.polygon(brim, (36, 44, 88), deep, 3.6)
    p.polygon([(104, 202), (300, 32), (496, 202)], (48, 60, 108), deep, 4.0)
    p.polygon([(158, 186), (300, 56), (398, 172), (300, 154)], (84, 104, 158), None)
    p.line([(300, 34), (168, 196)], rgba(silver, 180), 4)
    p.line([(300, 34), (432, 196)], rgba(cyan, 130), 3)
    p.line([(104, 202), (300, 226), (496, 202)], rgba(silver, 210), 4)
    # 笠沿垂饰/流苏
    for side in (-1, 1):
        p.line([(300 + side * 176, 208), (300 + side * 194, 278)], rgba(silver, 180), 3)
        p.polygon([(300 + side * 194, 278), (300 + side * 202, 298), (300 + side * 190, 312)],
                  pale, deep, 1.6)
    # 笠上的双月家纹
    p.arc((300, 122), 28, 28, 200, 340, rgba(cyan, 190), 5)
    p.arc((300, 122), 28, 28, 20, 160, rgba(crimson, 190), 5)
    p.circle((300, 122), 6, gold, deep, 1.8)

    # 下半身鬼火与纸垂
    for side in (-1, 1):
        for k in range(2):
            cx = 300 + side * (142 + k * 34)
            cy = 704 + k * 28
            p.soft_line([(cx, cy), (cx - side * 14, cy - 70), (cx + side * 6, cy - 132)],
                        cyan if side > 0 else (176, 204, 255), 5, 55)
    p.particles((30, 50, 570, 760), 58, (182, 204, 255), (1.0, 2.6), (90, 205))
    p.particles((90, 90, 510, 680), 16, (164, 238, 255), (0.8, 1.8), (100, 220))
    p.glow((300, 660), 150, (130, 180, 255), 30, steps=10)
    return p.save("twin_sword_wraith.png")


# 其余 BOSS 在后续段落补齐
BOSS_DRAWERS = {
    "blood_gladiator": draw_blood_gladiator_bust,
    "void_weaver": draw_void_weaver,
    "magma_colossus": draw_magma_colossus,
    "death_bishop": draw_death_bishop,
    "shadow_stalker": draw_shadow_stalker,
    "giant_head": draw_giant_head,
    "abyss_lord": draw_abyss_lord,
    "twin_sword_wraith": draw_twin_sword_wraith,
}


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    for name, drawer in BOSS_DRAWERS.items():
        path = drawer()
        print("saved", os.path.relpath(path, ROOT))


if __name__ == "__main__":
    main()
