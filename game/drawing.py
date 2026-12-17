# -*- coding: utf-8 -*-
"""绘制辅助：形状图标 / 图鉴与效果详情面板。"""
import pygame

from game.data import *
from game import i18n
from game.utils import *

def _shape_arc_points(center, radius, start_deg, end_deg, steps=14):
    """圆弧采样点（用折线绘制，避免 pygame.draw.arc 在小半径下出现锯齿缺口）。"""
    points = []
    for index in range(steps + 1):
        angle = math.radians(start_deg + (end_deg - start_deg) * index / steps)
        points.append((center[0] + math.cos(angle) * radius, center[1] + math.sin(angle) * radius))
    return points


def draw_status_glyph(surface, kind, color, center, size=9):
    """状态行图标：9x9 左近的极简字形，保证小尺寸可区分。"""
    c = (round(center[0]), round(center[1]))
    half = max(2, int(size * 0.5))
    dark = shade_color(color, 0.55)
    if kind == "circle":
        pygame.draw.circle(surface, color, c, half)
        pygame.draw.circle(surface, (18, 22, 28), c, max(1, half // 2))
    elif kind == "dot":
        pygame.draw.circle(surface, color, c, max(2, half - 1))
    elif kind == "pinhole":
        pygame.draw.circle(surface, color, c, half, max(1, int(size * 0.14)))
        pygame.draw.circle(surface, color, c, max(1, half // 2))
    elif kind == "hex":
        pts = [
            (c[0] + math.cos(math.pi / 3 * i - math.pi / 2) * half, c[1] + math.sin(math.pi / 3 * i - math.pi / 2) * half)
            for i in range(6)
        ]
        pygame.draw.polygon(surface, color, pts)
        pygame.draw.polygon(surface, dark, pts, 1)
    elif kind == "square":
        rect = pygame.Rect(0, 0, half * 2, half * 2)
        rect.center = c
        pygame.draw.rect(surface, color, rect, max(1, int(size * 0.16)))
    elif kind == "chain":
        # 定身：两个相连的锁环
        link_r = max(2, int(size * 0.26))
        pygame.draw.circle(surface, color, (c[0] - link_r, c[1]), link_r, max(1, int(size * 0.14)))
        pygame.draw.circle(surface, color, (c[0] + link_r, c[1]), link_r, max(1, int(size * 0.14)))
        pygame.draw.line(surface, color, (c[0] - 1, c[1]), (c[0] + 1, c[1]), max(1, int(size * 0.12)))
    elif kind == "cross":
        w = max(1, int(size * 0.18))
        pygame.draw.line(surface, color, (c[0] - half, c[1] - half), (c[0] + half, c[1] + half), w + 1)
        pygame.draw.line(surface, color, (c[0] - half, c[1] + half), (c[0] + half, c[1] - half), w + 1)
    elif kind == "slash":
        pygame.draw.line(surface, color, (c[0] - half, c[1] + half), (c[0] + half, c[1] - half), max(2, int(size * 0.22)))
    elif kind == "triangle":
        pts = [(c[0], c[1] - half), (c[0] + half, c[1] + half), (c[0] - half, c[1] + half)]
        pygame.draw.polygon(surface, color, pts)
    elif kind == "flame":
        pts = [(c[0], c[1] - half), (c[0] + half, c[1] + half), (c[0], c[1] + max(1, half // 2)), (c[0] - half, c[1] + half)]
        pygame.draw.polygon(surface, color, pts)
        pygame.draw.polygon(surface, mix_color(color, (255, 240, 180), 0.55), pts, 1)
    elif kind == "diamond":
        pts = [(c[0], c[1] - half), (c[0] + half, c[1]), (c[0], c[1] + half), (c[0] - half, c[1])]
        pygame.draw.polygon(surface, color, pts)
        pygame.draw.polygon(surface, dark, pts, 1)
    elif kind == "crack":
        pts = [
            (c[0] - half, c[1] - half + 1),
            (c[0], c[1] - 1),
            (c[0] - 2, c[1] + 2),
            (c[0] + half, c[1] + half),
        ]
        pygame.draw.lines(surface, color, False, pts, max(1, int(size * 0.16)))
    elif kind == "snow":
        w = max(1, int(size * 0.14))
        for angle_deg in (0, 60, 120):
            angle = math.radians(angle_deg)
            dx = math.cos(angle) * half
            dy = math.sin(angle) * half
            pygame.draw.line(surface, color, (c[0] - dx, c[1] - dy), (c[0] + dx, c[1] + dy), w)
    elif kind == "ring":
        pygame.draw.circle(surface, color, c, half, max(2, int(size * 0.22)))
    elif kind == "bar":
        rect = pygame.Rect(0, 0, max(2, int(size * 0.32)), half * 2)
        rect.center = c
        pygame.draw.rect(surface, color, rect, border_radius=1)
    else:
        pygame.draw.circle(surface, color, c, half)


def draw_shape_icon(surface, shape, color, center, radius, outline=True):
    radius = max(4, radius)
    if outline:
        shadow_offset = max(1, int(round(radius * 0.14)))
        highlight_offset = max(1, int(round(radius * 0.11)))
        shadow_center = (center[0] + shadow_offset, center[1] + shadow_offset)
        highlight_center = (center[0] - highlight_offset, center[1] - highlight_offset)
        draw_shape_icon(surface, shape, shade_color(color, 0.42), shadow_center, radius, outline=False)
        draw_shape_icon(surface, shape, mix_color(color, (255, 255, 255), 0.28), highlight_center, max(3, int(radius * 0.72)), outline=False)
    if shape == "circle":
        pygame.draw.circle(surface, color, center, round(radius))
    elif shape == "tide_droplet":
        # 潮汐妖灵：圆腹 + 尖顶合成的水滴，内部卷浪，底部涟漪
        base = color if sum(color) >= 300 else mix_color(color, (96, 186, 230), 0.55)
        cx, cy = center
        r = radius
        belly_r = max(3, int(round(r * 0.72)))
        belly_cy = int(round(cy + r * 0.26))
        # 尖顶
        pygame.draw.polygon(surface, base, [
            (int(cx), int(cy - r * 1.02)),
            (int(cx + belly_r * 0.86), belly_cy),
            (int(cx - belly_r * 0.86), belly_cy),
        ])
        # 圆腹
        pygame.draw.circle(surface, base, (int(cx), belly_cy), belly_r)
        # 内部卷浪
        crest = mix_color(base, (234, 250, 255), 0.68)
        thickness = max(1, int(r * 0.14))
        pygame.draw.arc(
            surface, crest,
            pygame.Rect(int(cx - r * 0.52), int(cy - r * 0.10), int(r * 1.04), int(r * 0.62)),
            0.45, 2.7, thickness,
        )
        # 高光
        pygame.draw.circle(
            surface, mix_color(base, (255, 255, 255), 0.85),
            (int(cx - r * 0.24), int(cy - r * 0.20)), max(1, int(r * 0.13)),
        )
        # 底部涟漪
        if r >= 10:
            pygame.draw.arc(
                surface, mix_color(base, (176, 232, 255), 0.5),
                pygame.Rect(int(cx - r * 0.66), int(cy + r * 0.62), int(r * 1.32), int(r * 0.42)),
                0.35, 2.79, max(1, int(r * 0.09)),
            )
    elif shape == "dagger":
        # 刺客图标：下垂匕首（刀尖朝下 + 横向护手 + 短柄 + 柄头），与剑圣的斜置太刀区分
        # 深色角色（如刺客 (20,24,28)）自动提亮为钢银配色，否则在暗背景上几乎不可见
        dark_body = sum(color) < 170
        blade_color = mix_color(color, (238, 244, 252), 0.78) if dark_body else color
        edge_color = mix_color(color, (255, 255, 255), 0.92) if dark_body else mix_color(color, (255, 255, 255), 0.55)
        guard_color = mix_color(color, (196, 206, 220), 0.55) if dark_body else shade_color(color, 0.45)
        hilt_color = mix_color(color, (150, 160, 174), 0.45) if dark_body else shade_color(color, 0.35)

        tip = (center[0], center[1] + radius * 0.88)
        blade_top_y = center[1] - radius * 0.14
        half_w = max(1.4, radius * 0.19)
        pygame.draw.polygon(
            surface,
            blade_color,
            [tip, (center[0] + half_w, blade_top_y), (center[0] - half_w, blade_top_y)],
        )
        # 刃口高光
        if radius >= 6:
            pygame.draw.line(
                surface,
                edge_color,
                (center[0] - half_w * 0.45, blade_top_y + radius * 0.04),
                (center[0] - half_w * 0.12, center[1] + radius * 0.66),
                max(1, int(radius * 0.10)),
            )
        # 横向护手
        guard_half = max(1.6, radius * 0.44)
        pygame.draw.line(
            surface,
            guard_color,
            (center[0] - guard_half, blade_top_y),
            (center[0] + guard_half, blade_top_y),
            max(1, int(radius * 0.16)),
        )
        # 短柄
        hilt_y = blade_top_y - radius * 0.52
        pygame.draw.line(
            surface,
            hilt_color,
            (center[0], blade_top_y),
            (center[0], hilt_y),
            max(1, int(radius * 0.18)),
        )
        # 柄头
        pygame.draw.circle(
            surface,
            hilt_color,
            (round(center[0]), round(hilt_y)),
            max(1, int(radius * 0.13)),
        )
    elif shape == "katana":
        # 剑圣图标：斜置太刀（刀身 + 护手 + 剑柄），整体收在图标圆框内
        dir_x, dir_y = 0.7071, -0.7071
        tip = (center[0] + dir_x * radius * 0.92, center[1] + dir_y * radius * 0.92)
        guard_center = (center[0] - dir_x * radius * 0.18, center[1] - dir_y * radius * 0.18)
        hilt_end = (center[0] - dir_x * radius * 0.80, center[1] - dir_y * radius * 0.80)
        half_w = max(1.3, radius * 0.16)
        nx, ny = -dir_y, dir_x
        # 刀身（锥形）
        pygame.draw.polygon(
            surface,
            color,
            [
                tip,
                (guard_center[0] + nx * half_w, guard_center[1] + ny * half_w),
                (guard_center[0] - nx * half_w, guard_center[1] - ny * half_w),
            ],
        )
        # 刃口高光
        if radius >= 8:
            pygame.draw.line(
                surface,
                mix_color(color, (255, 255, 255), 0.65),
                (guard_center[0] + nx * half_w * 0.45, guard_center[1] + ny * half_w * 0.45),
                (tip[0] * 0.94 + guard_center[0] * 0.06, tip[1] * 0.94 + guard_center[1] * 0.06),
                max(1, int(radius * 0.10)),
            )
        # 护手（垂直于刀身）
        guard_half = max(2.0, radius * 0.42)
        pygame.draw.line(
            surface,
            shade_color(color, 0.50),
            (guard_center[0] + nx * guard_half, guard_center[1] + ny * guard_half),
            (guard_center[0] - nx * guard_half, guard_center[1] - ny * guard_half),
            max(2, int(radius * 0.17)),
        )
        # 剑柄
        pygame.draw.line(
            surface,
            shade_color(color, 0.38),
            guard_center,
            hilt_end,
            max(2, int(radius * 0.20)),
        )
        # 柄头
        pygame.draw.circle(
            surface,
            shade_color(color, 0.30),
            (round(hilt_end[0]), round(hilt_end[1])),
            max(1, int(radius * 0.12)),
        )
    elif shape == "square":
        rect = pygame.Rect(0, 0, radius * 1.8, radius * 1.8)
        rect.center = center
        pygame.draw.rect(surface, color, rect, border_radius=3)
    elif shape == "triangle":
        points = [
            (center[0], center[1] - radius),
            (center[0] - radius, center[1] + radius),
            (center[0] + radius, center[1] + radius),
        ]
        pygame.draw.polygon(surface, color, points)
    elif shape == "diamond":
        points = [
            (center[0], center[1] - radius),
            (center[0] + radius, center[1]),
            (center[0], center[1] + radius),
            (center[0] - radius, center[1]),
        ]
        pygame.draw.polygon(surface, color, points)
    elif shape == "pentagon":
        pygame.draw.polygon(surface, color, regular_polygon_points(center, radius, 5, -math.pi / 2))
    elif shape == "hexagon":
        pygame.draw.polygon(surface, color, regular_polygon_points(center, radius, 6, math.pi / 6))
    elif shape == "cross":
        horizontal = pygame.Rect(0, 0, radius * 1.8, radius * 0.7)
        vertical = pygame.Rect(0, 0, radius * 0.7, radius * 1.8)
        horizontal.center = center
        vertical.center = center
        pygame.draw.rect(surface, color, horizontal, border_radius=2)
        pygame.draw.rect(surface, color, vertical, border_radius=2)
    elif shape == "star5":
        pygame.draw.polygon(surface, color, star_points(center, radius, radius * 0.45, 5))
    elif shape == "star6":
        pygame.draw.polygon(surface, color, star_points(center, radius, radius * 0.52, 6))
    elif shape == "star4":
        # 145 断界剑豪：细长四芒星（刀光棱形）
        pygame.draw.polygon(surface, color, star_points(center, radius, radius * 0.24, 4))
    elif shape == "kite_shield":
        # 146 誓盾守卫：鸢盾（上宽下尖）
        points = [
            (center[0] - radius * 0.88, center[1] - radius * 0.72),
            (center[0] + radius * 0.88, center[1] - radius * 0.72),
            (center[0] + radius * 0.74, center[1] + radius * 0.16),
            (center[0], center[1] + radius * 1.06),
            (center[0] - radius * 0.74, center[1] + radius * 0.16),
        ]
        pygame.draw.polygon(surface, color, points)
    elif shape == "twin_crescent":
        # 148 双相刺影：两片交错的双月刃
        for offset_angle in (-26.0, 26.0):
            rad = math.radians(offset_angle)
            cos_a, sin_a = math.cos(rad), math.sin(rad)
            local_points = [
                (0.0, -radius * 1.08),
                (radius * 0.34, 0.0),
                (0.0, radius * 0.98),
                (-radius * 0.34, 0.0),
            ]
            pygame.draw.polygon(
                surface,
                color,
                [(center[0] + x * cos_a - y * sin_a, center[1] + x * sin_a + y * cos_a) for x, y in local_points],
            )
    elif shape == "hourglass":
        points = [
            (center[0] - radius, center[1] - radius),
            (center[0] + radius, center[1] - radius),
            (center[0] + radius * 0.32, center[1]),
            (center[0] + radius, center[1] + radius),
            (center[0] - radius, center[1] + radius),
            (center[0] - radius * 0.32, center[1]),
        ]
        pygame.draw.polygon(surface, color, points)
    elif shape == "oval":
        rect = pygame.Rect(0, 0, radius * 2.25, radius * 1.5)
        rect.center = center
        pygame.draw.ellipse(surface, color, rect)
    elif shape == "wide":
        rect = pygame.Rect(0, 0, radius * 2.45, radius * 1.3)
        rect.center = center
        pygame.draw.rect(surface, color, rect, border_radius=max(3, int(radius * 0.35)))
    elif shape == "fan":
        blade = [
            (center[0], center[1] - radius),
            (center[0] + radius * 0.96, center[1] - radius * 0.12),
            (center[0] + radius * 0.68, center[1] + radius * 0.82),
            (center[0] + radius * 0.02, center[1] + radius * 0.98),
            (center[0] - radius * 0.68, center[1] + radius * 0.36),
            (center[0] - radius * 0.88, center[1] - radius * 0.22),
        ]
        pygame.draw.polygon(surface, color, blade)
        handle = pygame.Rect(0, 0, radius * 0.38, radius * 1.18)
        handle.center = (center[0] - radius * 0.22, center[1] + radius * 0.82)
        pygame.draw.rect(surface, tuple(max(0, int(channel * 0.72)) for channel in color), handle, border_radius=3)
    elif shape == "truck":
        body = pygame.Rect(0, 0, radius * 2.3, radius * 1.15)
        cab = pygame.Rect(0, 0, radius * 0.95, radius * 0.92)
        body.center = (center[0] - radius * 0.12, center[1])
        cab.center = (center[0] + radius * 0.72, center[1])
        pygame.draw.rect(surface, color, body, border_radius=4)
        pygame.draw.rect(surface, color, cab, border_radius=4)
    elif shape == "heart_down":
        left = pygame.Vector2(center[0] - radius * 0.5, center[1] - radius * 0.15)
        right = pygame.Vector2(center[0] + radius * 0.5, center[1] - radius * 0.15)
        bottom = pygame.Vector2(center[0], center[1] + radius)
        pygame.draw.circle(surface, color, (round(left.x), round(left.y)), round(radius * 0.55))
        pygame.draw.circle(surface, color, (round(right.x), round(right.y)), round(radius * 0.55))
        pygame.draw.polygon(surface, color, [(center[0] - radius, center[1]), (center[0] + radius, center[1]), bottom])
    elif shape == "cross_x":
        points_a = [
            (center[0] - radius, center[1] - radius * 0.45),
            (center[0] - radius * 0.45, center[1] - radius),
            (center[0] + radius, center[1] + radius * 0.45),
            (center[0] + radius * 0.45, center[1] + radius),
        ]
        points_b = [
            (center[0] + radius, center[1] - radius * 0.45),
            (center[0] + radius * 0.45, center[1] - radius),
            (center[0] - radius, center[1] + radius * 0.45),
            (center[0] - radius * 0.45, center[1] + radius),
        ]
        pygame.draw.polygon(surface, color, points_a)
        pygame.draw.polygon(surface, color, points_b)
    elif shape == "slim_diamond":
        points = [
            (center[0], center[1] - radius * 1.2),
            (center[0] + radius * 0.72, center[1]),
            (center[0], center[1] + radius * 1.2),
            (center[0] - radius * 0.72, center[1]),
        ]
        pygame.draw.polygon(surface, color, points)
    elif shape == "shards":
        shard_points = [
            [(center[0] - radius * 0.95, center[1] - radius * 0.25), (center[0] - radius * 0.25, center[1] - radius), (center[0], center[1] - radius * 0.1)],
            [(center[0] + radius * 0.2, center[1] - radius * 0.9), (center[0] + radius, center[1] - radius * 0.25), (center[0] + radius * 0.2, center[1])],
            [(center[0] - radius * 0.15, center[1] + radius * 0.1), (center[0] + radius * 0.85, center[1] + radius * 0.25), (center[0] + radius * 0.15, center[1] + radius)],
            [(center[0] - radius, center[1] + radius * 0.2), (center[0] - radius * 0.1, center[1] + radius * 0.05), (center[0] - radius * 0.45, center[1] + radius)],
        ]
        for shard in shard_points:
            pygame.draw.polygon(surface, color, shard)
    elif shape == "trapezoid":
        points = [
            (center[0] - radius * 0.75, center[1] - radius),
            (center[0] + radius * 0.75, center[1] - radius),
            (center[0] + radius, center[1] + radius),
            (center[0] - radius, center[1] + radius),
        ]
        pygame.draw.polygon(surface, color, points)
    elif shape == "music_note":
        note_head = (round(center[0] - radius * 0.25), round(center[1] + radius * 0.35))
        pygame.draw.circle(surface, color, note_head, round(radius * 0.45))
        stem_start = (round(center[0] + radius * 0.05), round(center[1] + radius * 0.25))
        stem_end = (round(center[0] + radius * 0.05), round(center[1] - radius))
        pygame.draw.line(surface, color, stem_start, stem_end, max(4, int(radius * 0.28)))
        flag = [
            (center[0] + radius * 0.05, center[1] - radius),
            (center[0] + radius * 0.85, center[1] - radius * 0.55),
            (center[0] + radius * 0.2, center[1] - radius * 0.12),
        ]
        pygame.draw.polygon(surface, color, flag)
    elif shape == "half_circle":
        rect = pygame.Rect(0, 0, radius * 2, radius * 2)
        rect.center = center
        pygame.draw.circle(surface, color, center, round(radius))
        pygame.draw.rect(surface, BACKGROUND_COLOR, (rect.left - 2, center[1], rect.width + 4, radius + 4))
        pygame.draw.line(surface, color, (center[0] - radius, center[1]), (center[0] + radius, center[1]), max(3, int(radius * 0.2)))
    elif shape == "butterfly":
        wing_r = max(3, int(radius * 0.42))
        left_wing = (center[0] - int(radius * 0.5), center[1])
        right_wing = (center[0] + int(radius * 0.5), center[1])
        pygame.draw.circle(surface, color, left_wing, wing_r)
        pygame.draw.circle(surface, color, right_wing, wing_r)
        pygame.draw.line(surface, color, (center[0], center[1] - int(radius * 0.6)), (center[0], center[1] + int(radius * 0.6)), max(2, int(radius * 0.3)))
        pygame.draw.circle(surface, BORDER_COLOR, left_wing, wing_r, 1)
        pygame.draw.circle(surface, BORDER_COLOR, right_wing, wing_r, 1)
    elif shape == "crescent":
        pygame.draw.circle(surface, color, center, round(radius))
        cutout_center = (round(center[0] + radius * 0.34), round(center[1] - radius * 0.08))
        cutout_color = BACKGROUND_COLOR
        if isinstance(surface, pygame.Surface) and surface.get_flags() & pygame.SRCALPHA:
            cutout_color = (0, 0, 0, 0)
        pygame.draw.circle(surface, cutout_color, cutout_center, round(radius * 0.82))
    elif shape == "star5_down":
        pygame.draw.polygon(surface, color, star_points(center, radius, radius * 0.45, 5, math.pi / 2))
    elif shape == "gear":
        pygame.draw.circle(surface, color, center, round(radius * 0.78))
        for index in range(8):
            angle = math.tau * index / 8
            tooth_center = (center[0] + math.cos(angle) * radius * 0.95, center[1] + math.sin(angle) * radius * 0.95)
            tooth = pygame.Rect(0, 0, radius * 0.34, radius * 0.42)
            tooth.center = tooth_center
            pygame.draw.rect(surface, color, tooth, border_radius=2)
        pygame.draw.circle(surface, BACKGROUND_COLOR, center, round(radius * 0.28))
    elif shape == "triangle_down":
        points = [
            (center[0], center[1] + radius * 1.15),
            (center[0] - radius * 0.72, center[1] - radius),
            (center[0] + radius * 0.72, center[1] - radius),
        ]
        pygame.draw.polygon(surface, color, points)
    elif shape == "ring":
        pygame.draw.circle(surface, color, center, round(radius))
        pygame.draw.circle(surface, BACKGROUND_COLOR, center, round(radius * 0.56))
    elif shape == "hammer":
        # 钉锤形：圆锤头 + 短柄（随朝向旋转由 draw_shape 处理）
        pygame.draw.circle(surface, color, (center[0] - int(radius * 0.22), center[1]), round(radius * 0.82))
        handle = pygame.Rect(0, 0, radius * 0.34, radius * 1.5)
        handle.center = (center[0] + int(radius * 0.52), center[1])
        pygame.draw.rect(surface, tuple(max(50, int(channel * 0.8)) for channel in color), handle, border_radius=3)
        pygame.draw.line(surface, tuple(min(255, int(channel + 42)) for channel in color), (center[0] - int(radius * 0.6), center[1]), (center[0] + int(radius * 0.15), center[1]), max(2, int(radius * 0.18)))
    elif shape == "slab":
        # 方砖形：菱形砖块 + 十字砖缝
        points = [
            (center[0], center[1] - radius),
            (center[0] + radius, center[1]),
            (center[0], center[1] + radius),
            (center[0] - radius, center[1]),
        ]
        pygame.draw.polygon(surface, color, points)
        mortar = tuple(min(255, int(channel + 50)) for channel in color)
        pygame.draw.line(surface, mortar, (center[0] - int(radius * 0.55), center[1]), (center[0] + int(radius * 0.55), center[1]), max(2, int(radius * 0.2)))
        pygame.draw.line(surface, mortar, (center[0], center[1] - int(radius * 0.55)), (center[0], center[1] + int(radius * 0.55)), max(2, int(radius * 0.2)))
    elif shape == "bulwark":
        # 重盾形：椭圆大盾 + 盾面中线 + 顶部铆钉
        shield_rect = pygame.Rect(0, 0, radius * 1.75, radius * 2.2)
        shield_rect.center = center
        pygame.draw.ellipse(surface, color, shield_rect)
        pygame.draw.line(surface, tuple(min(255, int(channel + 40)) for channel in color), (center[0], shield_rect.top + 4), (center[0], shield_rect.bottom - 6), max(2, int(radius * 0.16)))
        rivet_y = shield_rect.top + int(radius * 0.35)
        pygame.draw.circle(surface, (255, 214, 120), (center[0] - int(radius * 0.4), rivet_y), max(2, int(radius * 0.14)))
        pygame.draw.circle(surface, (255, 214, 120), (center[0] + int(radius * 0.4), rivet_y), max(2, int(radius * 0.14)))
    elif shape == "long_blade":
        # 长剑形：细长剑刃 + 中脊线（随朝向旋转）
        blade = [
            (center[0], center[1] - radius * 1.35),
            (center[0] + radius * 0.5, center[1] + radius * 0.35),
            (center[0] + radius * 0.28, center[1] + radius * 0.7),
            (center[0] - radius * 0.28, center[1] + radius * 0.7),
            (center[0] - radius * 0.5, center[1] + radius * 0.35),
        ]
        pygame.draw.polygon(surface, color, blade)
        pygame.draw.line(surface, tuple(min(255, int(channel + 46)) for channel in color), (center[0], center[1] - radius * 1.15), (center[0], center[1] + radius * 0.5), max(1, int(radius * 0.14)))
    elif shape == "twin_blade":
        # 双刃形：交叉双刃 + 银白刃口高光（随朝向旋转）
        for sign in (-1, 1):
            blade = [
                (center[0] + sign * radius * 0.18, center[1] - radius * 1.22),
                (center[0] + sign * radius * 0.38, center[1] - radius * 0.02),
                (center[0] + sign * radius * 0.22, center[1] + radius * 0.96),
                (center[0] - sign * radius * 0.02, center[1] + radius * 0.96),
                (center[0] - sign * radius * 0.10, center[1] - radius * 0.02),
            ]
            pygame.draw.polygon(surface, color, blade)
            pygame.draw.line(
                surface,
                (246, 240, 246),
                (center[0] + sign * radius * 0.24, center[1] - radius * 1.05),
                (center[0] + sign * radius * 0.10, center[1] + radius * 0.72),
                max(1, int(radius * 0.12)),
            )
        pygame.draw.circle(surface, (246, 240, 246), center, max(2, int(radius * 0.22)))
    elif shape == "squad_flag":
        # 指挥旗形：旗杆 + 上方指挥三角旗 + 底端旗穗
        pole = pygame.Rect(0, 0, radius * 0.18, radius * 2.1)
        pole.center = (center[0], center[1])
        pygame.draw.rect(surface, tuple(min(255, int(channel + 40)) for channel in color), pole, border_radius=2)
        flag = [
            (center[0] + radius * 0.1, center[1] - radius * 0.95),
            (center[0] + radius * 1.05, center[1] - radius * 0.62),
            (center[0] + radius * 0.1, center[1] - radius * 0.28),
        ]
        pygame.draw.polygon(surface, color, flag)
        pygame.draw.line(surface, (255, 230, 160), (center[0], center[1] - radius * 0.95), (center[0], center[1] + radius * 1.05), max(2, int(radius * 0.16)))
    elif shape == "sparrow_feather":
        # 雀羽形：两片斜羽 + 中心羽轴点
        feather_a = [
            (center[0] - radius * 0.1, center[1] - radius),
            (center[0] + radius * 0.95, center[1] - radius * 0.18),
            (center[0] + radius * 0.1, center[1] + radius * 0.62),
        ]
        feather_b = [
            (center[0] + radius * 0.1, center[1] - radius * 0.62),
            (center[0] + radius * 0.98, center[1] + radius * 0.18),
            (center[0] - radius * 0.1, center[1] + radius),
        ]
        pygame.draw.polygon(surface, color, feather_a)
        pygame.draw.polygon(surface, color, feather_b)
        pygame.draw.circle(surface, tuple(min(255, int(channel + 24)) for channel in color), center, max(2, int(radius * 0.22)))
    elif shape == "raikiri_blade":
        # 雷刃形：锯齿闪电刃条 + 亮蓝电芯线
        blade = [
            (center[0], center[1] - radius * 1.2),
            (center[0] + radius * 0.5, center[1] - radius * 0.55),
            (center[0] + radius * 0.12, center[1] - radius * 0.5),
            (center[0] + radius * 0.75, center[1] + radius * 0.15),
            (center[0] + radius * 0.05, center[1] + radius * 0.2),
            (center[0] + radius * 0.6, center[1] + radius * 0.85),
            (center[0] - radius * 0.45, center[1] + radius * 0.1),
            (center[0] - radius * 0.15, center[1] + radius * 0.15),
            (center[0] - radius * 0.6, center[1] - radius * 0.6),
            (center[0] - radius * 0.05, center[1] - radius * 0.55),
        ]
        pygame.draw.polygon(surface, color, blade)
        pygame.draw.line(surface, (235, 250, 255), (center[0], center[1] - radius * 0.9), (center[0] - radius * 0.05, center[1] + radius * 0.5), max(1, int(radius * 0.15)))
    elif shape == "shiro_fox":
        # 狐尾燕尾形：分叉狐尾 + 顶部两片狐耳
        tail = [
            (center[0], center[1] + radius * 0.7),
            (center[0] + radius * 0.85, center[1] + radius * 0.8),
            (center[0] + radius * 0.55, center[1] + radius * 0.1),
            (center[0] + radius * 0.95, center[1] - radius * 0.65),
            (center[0] + radius * 0.2, center[1] - radius * 0.3),
            (center[0], center[1] - radius * 0.95),
            (center[0] - radius * 0.2, center[1] - radius * 0.3),
            (center[0] - radius * 0.95, center[1] - radius * 0.65),
            (center[0] - radius * 0.55, center[1] + radius * 0.1),
            (center[0] - radius * 0.85, center[1] + radius * 0.8),
        ]
        pygame.draw.polygon(surface, color, tail)
        pygame.draw.circle(surface, (150, 168, 210), (center[0] - int(radius * 0.42), center[1] - int(radius * 0.4)), max(1, int(radius * 0.16)))
        pygame.draw.circle(surface, (150, 168, 210), (center[0] + int(radius * 0.42), center[1] - int(radius * 0.4)), max(1, int(radius * 0.16)))
    elif shape == "resonance_core":
        # 149 共鸣咏者：六边核心 + 中心水滴 + 三向波瓣 + 两侧共鸣弧
        deep = tuple(max(30, int(channel * 0.62)) for channel in color)
        core_points = regular_polygon_points(center, radius * 0.80, 6, math.pi / 6)
        pygame.draw.polygon(surface, color, core_points)
        pygame.draw.polygon(surface, deep, core_points, max(1, int(radius * 0.09)))
        # 中心水滴（下圆 + 上尖）
        pygame.draw.circle(surface, (250, 255, 252), center, max(2, int(radius * 0.26)))
        tip = [
            (center[0], center[1] - radius * 0.52),
            (center[0] - radius * 0.20, center[1] - radius * 0.10),
            (center[0] + radius * 0.20, center[1] - radius * 0.10),
        ]
        pygame.draw.polygon(surface, (250, 255, 252), tip)
        # 三向波瓣
        for angle_deg in (270.0, 30.0, 150.0):
            angle = math.radians(angle_deg)
            lobe = (int(center[0] + math.cos(angle) * radius * 0.98), int(center[1] + math.sin(angle) * radius * 0.98))
            pygame.draw.circle(surface, color, lobe, max(2, int(radius * 0.17)))
        # 两侧共鸣弧
        arc_width = max(1, int(radius * 0.11))
        pygame.draw.lines(surface, deep, False, _shape_arc_points(center, radius * 1.16, -52.0, 52.0), arc_width)
        pygame.draw.lines(surface, deep, False, _shape_arc_points(center, radius * 1.16, 128.0, 232.0), arc_width)
    elif shape == "arc_coil":
        # 150 电弧织者：八角尖星 + 中心电极十字 + 断口电能环
        deep = tuple(max(30, int(channel * 0.58)) for channel in color)
        pygame.draw.polygon(surface, color, star_points(center, radius, radius * 0.34, 8))
        pygame.draw.polygon(surface, deep, star_points(center, radius, radius * 0.34, 8), max(1, int(radius * 0.08)))
        bar_thickness = max(2, int(radius * 0.20))
        pygame.draw.line(
            surface,
            (252, 255, 255),
            (center[0] - radius * 0.52, center[1]),
            (center[0] + radius * 0.52, center[1]),
            bar_thickness,
        )
        pygame.draw.line(
            surface,
            (252, 255, 255),
            (center[0], center[1] - radius * 0.52),
            (center[0], center[1] + radius * 0.52),
            bar_thickness,
        )
        ring_width = max(1, int(radius * 0.10))
        pygame.draw.lines(surface, deep, False, _shape_arc_points(center, radius * 1.14, 22.0, 158.0), ring_width)
        pygame.draw.lines(surface, deep, False, _shape_arc_points(center, radius * 1.14, 202.0, 338.0), ring_width)
        for angle_deg in (45.0, 135.0, 225.0, 315.0):
            angle = math.radians(angle_deg)
            spark = (int(center[0] + math.cos(angle) * radius * 1.14), int(center[1] + math.sin(angle) * radius * 1.14))
            pygame.draw.circle(surface, (252, 255, 255), spark, max(1, int(radius * 0.09)))
    elif shape == "star_lance":
        # 151 星痕突骑：五芒星刃（五芒星 + 中心枪尖 + 右下拖尾）
        deep = tuple(max(30, int(channel * 0.58)) for channel in color)
        pygame.draw.polygon(surface, color, star_points(center, radius, radius * 0.44, 5))
        pygame.draw.polygon(surface, deep, star_points(center, radius, radius * 0.44, 5), max(1, int(radius * 0.08)))
        blade_width = max(2, int(radius * 0.20))
        pygame.draw.line(
            surface,
            (250, 252, 255),
            (center[0], center[1] - radius * 0.62),
            (center[0], center[1] + radius * 0.62),
            blade_width,
        )
        pygame.draw.polygon(
            surface,
            (250, 252, 255),
            [
                (center[0], center[1] - radius * 1.02),
                (center[0] - radius * 0.16, center[1] - radius * 0.58),
                (center[0] + radius * 0.16, center[1] - radius * 0.58),
            ],
        )
        trail_width = max(1, int(radius * 0.10))
        for index in range(2):
            offset = radius * (0.86 + index * 0.20)
            pygame.draw.line(
                surface,
                deep,
                (center[0] + offset * 0.42, center[1] + offset * 0.72),
                (center[0] + offset * 0.92, center[1] + offset * 0.42),
                trail_width,
            )
    elif shape == "wall_fist":
        # 152 碎墙力士：断墙铁拳（宽砖块 + 拳套凸起 + 裂纹）
        deep = tuple(max(30, int(channel * 0.58)) for channel in color)
        body = pygame.Rect(0, 0, radius * 1.7, radius * 1.5)
        body.center = center
        pygame.draw.rect(surface, color, body, border_radius=max(2, int(radius * 0.16)))
        pygame.draw.rect(surface, deep, body, max(1, int(radius * 0.09)), border_radius=max(2, int(radius * 0.16)))
        # 拳套凸起（右上）
        fist = pygame.Rect(0, 0, radius * 0.78, radius * 0.62)
        fist.center = (center[0] + int(radius * 0.52), center[1] - int(radius * 0.42))
        pygame.draw.rect(surface, (250, 246, 238), fist, border_radius=max(2, int(radius * 0.12)))
        # 砖缝
        seam = max(1, int(radius * 0.07))
        pygame.draw.line(surface, deep, (center[0] - radius * 0.7, center[1] + radius * 0.18), (center[0] + radius * 0.7, center[1] + radius * 0.18), seam)
        pygame.draw.line(surface, deep, (center[0] - radius * 0.15, center[1] - radius * 0.5), (center[0] - radius * 0.15, center[1] + radius * 0.18), seam)
        # 裂纹（左下）
        crack = [
            (center[0] - radius * 0.72, center[1] + radius * 0.30),
            (center[0] - radius * 0.42, center[1] + radius * 0.52),
            (center[0] - radius * 0.20, center[1] + radius * 0.34),
        ]
        pygame.draw.lines(surface, deep, False, crack, max(1, int(radius * 0.08)))
    elif shape == "holy_fist":
        # 153 圣拳战医：奶白金圣拳（圆拳套 + 十字圣徽 + 治疗血滴）
        deep = tuple(max(30, int(channel * 0.62)) for channel in color)
        fist = pygame.Rect(0, 0, radius * 1.6, radius * 1.5)
        fist.center = center
        pygame.draw.ellipse(surface, color, fist)
        pygame.draw.ellipse(surface, deep, fist, max(1, int(radius * 0.09)))
        # 指节分线
        seam = max(1, int(radius * 0.06))
        for offset in (-0.42, 0.0, 0.42):
            pygame.draw.line(
                surface,
                deep,
                (center[0] + radius * 0.18, center[1] + radius * offset),
                (center[0] + radius * 0.74, center[1] + radius * offset),
                seam,
            )
        # 十字圣徽
        cross = max(2, int(radius * 0.20))
        pygame.draw.line(surface, (206, 96, 76), (center[0] - radius * 0.44, center[1] - radius * 0.12), (center[0] + radius * 0.10, center[1] - radius * 0.12), cross)
        pygame.draw.line(surface, (206, 96, 76), (center[0] - radius * 0.17, center[1] - radius * 0.39), (center[0] - radius * 0.17, center[1] + radius * 0.15), cross)
        # 治疗血滴
        pygame.draw.circle(surface, (150, 224, 196), (int(center[0] - radius * 0.30), int(center[1] + radius * 0.52)), max(2, int(radius * 0.22)))
    elif shape == "snow_orb":
        # 154 雪球术士：霜白雪团（雪球本体 + 顶部霜尖 + 底部冰晶）
        deep = tuple(max(30, int(channel * 0.66)) for channel in color)
        body = pygame.Rect(0, 0, radius * 1.72, radius * 1.62)
        body.center = center
        pygame.draw.ellipse(surface, color, body)
        pygame.draw.ellipse(surface, deep, body, max(1, int(radius * 0.09)))
        # 顶部霜尖
        pygame.draw.polygon(
            surface,
            (255, 255, 255),
            [
                (center[0], center[1] - radius * 1.06),
                (center[0] - radius * 0.26, center[1] - radius * 0.56),
                (center[0] + radius * 0.26, center[1] - radius * 0.56),
            ],
        )
        # 雪花冰晶（中心）
        flake = max(1, int(radius * 0.07))
        for index in range(3):
            angle = math.radians(60 * index)
            dx = math.cos(angle) * radius * 0.46
            dy = math.sin(angle) * radius * 0.46
            pygame.draw.line(surface, deep, (center[0] - dx, center[1] - dy), (center[0] + dx, center[1] + dy), flake)
        # 底部冰晶
        for offset in (-0.34, 0.0, 0.34):
            tip = (center[0] + radius * offset, center[1] + radius * 0.96)
            left_pt = (center[0] + radius * (offset - 0.12), center[1] + radius * 0.64)
            right_pt = (center[0] + radius * (offset + 0.12), center[1] + radius * 0.64)
            pygame.draw.polygon(surface, SNOW_COLOR_DEEP, [tip, left_pt, right_pt])
    elif shape == "frost_coffin_icon":
        # 155 霜棺巫师：六角冰棺（六角冰晶 + 内部裂纹 + 底部霜座）
        deep = tuple(max(30, int(channel * 0.60)) for channel in color)
        hexa = regular_polygon_points(center, radius * 0.94, 6, math.pi / 6)
        pygame.draw.polygon(surface, color, hexa)
        pygame.draw.polygon(surface, deep, hexa, max(1, int(radius * 0.10)))
        inner = regular_polygon_points(center, radius * 0.60, 6, math.pi / 6)
        pygame.draw.polygon(surface, (250, 253, 255), inner, max(1, int(radius * 0.07)))
        # 内部裂纹
        crack = [
            (center[0] - radius * 0.26, center[1] - radius * 0.34),
            (center[0] + radius * 0.04, center[1] - radius * 0.05),
            (center[0] - radius * 0.12, center[1] + radius * 0.20),
            (center[0] + radius * 0.24, center[1] + radius * 0.42),
        ]
        pygame.draw.lines(surface, deep, False, crack, max(1, int(radius * 0.08)))
        # 底部霜座
        base = pygame.Rect(0, 0, radius * 1.5, radius * 0.34)
        base.center = (center[0], center[1] + int(radius * 1.02))
        pygame.draw.ellipse(surface, deep, base)
    elif shape == "crack_cross":
        # 156 破军剑客：裂纹十字（十字本体 + 放射裂纹 + 金色裂心）
        deep = tuple(max(30, int(channel * 0.55)) for channel in color)
        bar_thickness = max(2, int(radius * 0.42))
        pygame.draw.line(surface, color, (center[0], center[1] - radius * 0.92), (center[0], center[1] + radius * 0.92), bar_thickness)
        pygame.draw.line(surface, color, (center[0] - radius * 0.92, center[1]), (center[0] + radius * 0.92, center[1]), bar_thickness)
        # 放射裂纹
        crack_width = max(1, int(radius * 0.10))
        for angle_deg in (35.0, 145.0, 215.0, 325.0):
            angle = math.radians(angle_deg)
            inner = (center[0] + math.cos(angle) * radius * 0.30, center[1] + math.sin(angle) * radius * 0.30)
            mid = (center[0] + math.cos(angle) * radius * 0.72, center[1] + math.sin(angle) * radius * 0.86)
            outer = (center[0] + math.cos(angle + 0.18) * radius * 1.04, center[1] + math.sin(angle + 0.18) * radius * 1.08)
            pygame.draw.lines(surface, deep, False, [inner, mid, outer], crack_width)
        # 金色裂心
        pygame.draw.circle(surface, (255, 232, 176), center, max(2, int(radius * 0.24)))
        pygame.draw.circle(surface, deep, center, max(2, int(radius * 0.24)), max(1, int(radius * 0.07)))
    elif shape == "ammo_clip":
        # 157 弹药中继师：弹匣（匣体 + 5 格弹丸刻度 + 出膛火光）
        deep = tuple(max(30, int(channel * 0.55)) for channel in color)
        body = pygame.Rect(0, 0, radius * 1.36, radius * 1.84)
        body.center = center
        pygame.draw.rect(surface, color, body, border_radius=max(2, int(radius * 0.14)))
        pygame.draw.rect(surface, deep, body, max(1, int(radius * 0.09)), border_radius=max(2, int(radius * 0.14)))
        bullet_h = max(2, int(radius * 0.22))
        for index in range(5):
            y = body.top + int(radius * 0.18) + index * int(radius * 0.32)
            bullet = pygame.Rect(body.left + int(radius * 0.20), y, int(radius * 0.96), bullet_h)
            pygame.draw.rect(surface, (252, 236, 186), bullet, border_radius=max(1, int(radius * 0.08)))
        # 出膛火光
        muzzle = (center[0] + radius * 0.86, center[1] - radius * 0.72)
        pygame.draw.circle(surface, (255, 232, 168), (int(muzzle[0]), int(muzzle[1])), max(2, int(radius * 0.18)))
    elif shape == "wide_muzzle":
        # 158 破片枪手：广口枪管（枪管 + 扇形弹幕 + 弹壳）
        deep = tuple(max(30, int(channel * 0.55)) for channel in color)
        barrel = pygame.Rect(0, 0, radius * 0.86, radius * 1.30)
        barrel.center = (center[0] - int(radius * 0.30), center[1])
        pygame.draw.rect(surface, color, barrel, border_radius=max(2, int(radius * 0.12)))
        pygame.draw.rect(surface, deep, barrel, max(1, int(radius * 0.08)), border_radius=max(2, int(radius * 0.12)))
        # 广口喇叭口
        muzzle = [(center[0] + radius * 0.06, center[1] - radius * 0.30),
                  (center[0] + radius * 0.94, center[1] - radius * 0.62),
                  (center[0] + radius * 0.94, center[1] + radius * 0.62),
                  (center[0] + radius * 0.06, center[1] + radius * 0.30)]
        pygame.draw.polygon(surface, color, muzzle)
        pygame.draw.polygon(surface, deep, muzzle, max(1, int(radius * 0.08)))
        # 扇形弹幕短线
        for index in range(4):
            angle = math.radians(-16 + index * 10.6)
            start = (center[0] + radius * 0.98, center[1])
            end = (center[0] + radius * (0.98 + 0.42 * math.cos(angle)), center[1] + radius * 0.42 * math.sin(angle))
            pygame.draw.line(surface, (246, 246, 250), start, end, max(1, int(radius * 0.06)))
        # 弹壳
        shell = pygame.Rect(0, 0, radius * 0.22, radius * 0.44)
        shell.center = (center[0] - radius * 0.72, center[1] + radius * 0.66)
        pygame.draw.rect(surface, (214, 178, 92), shell, border_radius=1)
    elif shape == "needle_tube":
        # 159 针刺游骑：针管（细长针管 + 针孔点阵 + 青色余光）
        deep = tuple(max(30, int(channel * 0.55)) for channel in color)
        tube = pygame.Rect(0, 0, radius * 0.62, radius * 1.72)
        tube.center = (center[0] - int(radius * 0.24), center[1])
        pygame.draw.rect(surface, color, tube, border_radius=max(1, int(radius * 0.10)))
        pygame.draw.rect(surface, deep, tube, max(1, int(radius * 0.07)), border_radius=max(1, int(radius * 0.10)))
        # 针尖
        pygame.draw.polygon(
            surface,
            (244, 252, 255),
            [
                (center[0] + radius * 0.08, center[1] - radius * 0.16),
                (center[0] + radius * 1.10, center[1]),
                (center[0] + radius * 0.08, center[1] + radius * 0.16),
            ],
        )
        # 针孔点阵
        for row in range(3):
            for col in range(2):
                px = center[0] - radius * 0.40 + col * int(radius * 0.32)
                py = center[1] - radius * 0.52 + row * int(radius * 0.44)
                pygame.draw.circle(surface, NEEDLE_COLOR_DEEP, (int(px), int(py)), max(1, int(radius * 0.07)))
        # 青色余光
        pygame.draw.circle(surface, NEEDLE_COLOR, center, round(radius * 1.06), 1)
    elif shape == "stone_stele":
        # 160 地脉守望：磐岩方碑（方碑 + 环形地裂纹 + 顶部岩晶）
        deep = tuple(max(30, int(channel * 0.55)) for channel in color)
        body = pygame.Rect(0, 0, radius * 1.34, radius * 1.86)
        body.center = center
        pygame.draw.rect(surface, color, body, border_radius=max(2, int(radius * 0.12)))
        pygame.draw.rect(surface, deep, body, max(1, int(radius * 0.09)), border_radius=max(2, int(radius * 0.12)))
        # 环形地裂纹
        pygame.draw.arc(
            surface,
            LEY_COLOR_DEEP,
            pygame.Rect(0, 0, radius * 2.3, radius * 0.9),
            0.15,
            math.pi - 0.15,
            max(1, int(radius * 0.10)),
        )
        # 方碑铭文
        for row in range(3):
            y = center[1] - radius * 0.44 + row * int(radius * 0.40)
            pygame.draw.line(
                surface,
                LEY_COLOR_DEEP,
                (center[0] - radius * 0.34, y),
                (center[0] + radius * 0.34, y),
                max(1, int(radius * 0.07)),
            )
        # 顶部岩晶
        pygame.draw.polygon(
            surface,
            (232, 208, 168),
            [
                (center[0], center[1] - radius * 1.34),
                (center[0] - radius * 0.30, center[1] - radius * 0.86),
                (center[0] + radius * 0.30, center[1] - radius * 0.86),
            ],
        )
    elif shape == "marionette":
        # 161 傀儡祭司：提线木偶（木偶本体 + 十字木架 + 魂丝）
        deep = tuple(max(30, int(channel * 0.58)) for channel in color)
        head = (center[0], center[1] - radius * 0.40)
        pygame.draw.circle(surface, color, (round(head[0]), round(head[1])), max(2, int(radius * 0.30)))
        pygame.draw.circle(surface, deep, (round(head[0]), round(head[1])), max(2, int(radius * 0.30)), 1)
        # 躯干与四肢
        body_top = (center[0], center[1] - radius * 0.06)
        body_bottom = (center[0], center[1] + radius * 0.56)
        pygame.draw.line(surface, color, body_top, body_bottom, max(2, int(radius * 0.30)))
        for side in (-1, 1):
            arm = (center[0] + side * radius * 0.66, center[1] + radius * 0.06)
            pygame.draw.line(surface, deep, (center[0], center[1] + radius * 0.04), arm, max(1, int(radius * 0.14)))
            leg = (center[0] + side * radius * 0.40, center[1] + radius * 0.94)
            pygame.draw.line(surface, deep, (center[0], center[1] + radius * 0.54), leg, max(1, int(radius * 0.16)))
        # 十字木架 + 魂丝
        cross = pygame.Rect(0, 0, radius * 1.6, radius * 0.16)
        cross.center = (center[0], center[1] - radius * 1.18)
        pygame.draw.rect(surface, deep, cross)
        cross2 = pygame.Rect(0, 0, radius * 0.16, radius * 0.9)
        cross2.center = (center[0], center[1] - radius * 1.02)
        pygame.draw.rect(surface, deep, cross2)
        for side in (-1, 1):
            thread_top = (center[0] + side * radius * 0.56, center[1] - radius * 1.16)
            thread_bot = (center[0] + side * radius * 0.30, center[1] - radius * 0.60)
            pygame.draw.line(surface, PUPPET_COLOR_DEEP, thread_top, thread_bot, 1)
    elif shape == "twin_barrel":
        # 162 协同射手：双管枪身（双管 + 弹链 + 砂金枪口）
        deep = tuple(max(30, int(channel * 0.55)) for channel in color)
        for offset in (-0.34, 0.34):
            barrel = pygame.Rect(0, 0, radius * 1.30, radius * 0.44)
            barrel.center = (center[0] + int(radius * offset * 0.5), center[1] - int(radius * 0.18))
            pygame.draw.rect(surface, color, barrel, border_radius=max(1, int(radius * 0.10)))
            pygame.draw.rect(surface, deep, barrel, max(1, int(radius * 0.07)), border_radius=max(1, int(radius * 0.10)))
        # 枪身
        body = pygame.Rect(0, 0, radius * 1.02, radius * 0.94)
        body.center = (center[0] - int(radius * 0.28), center[1] + int(radius * 0.26))
        pygame.draw.rect(surface, color, body, border_radius=max(1, int(radius * 0.12)))
        pygame.draw.rect(surface, deep, body, max(1, int(radius * 0.07)), border_radius=max(1, int(radius * 0.12)))
        # 弹链
        for index in range(4):
            bx = center[0] + radius * 0.10 + index * radius * 0.20
            by = center[1] + radius * 0.62
            pygame.draw.circle(surface, (214, 178, 92), (int(bx), int(by)), max(1, int(radius * 0.10)))
        # 砂金枪口
        for offset in (-0.34, 0.34):
            mx = center[0] + radius * offset * 0.5 + radius * 0.64
            my = center[1] - radius * 0.18
            pygame.draw.circle(surface, (255, 226, 158), (int(mx), int(my)), max(1, int(radius * 0.13)))
    elif shape == "triad_orb":
        # 163 三相咒士：三色分瓣球体 + 旋转色环（毒绿 / 炎红 / 冰蓝）
        triad_colors = (TRIAD_POISON_COLOR, TRIAD_BURN_COLOR, TRIAD_COLD_COLOR)
        sphere_r = radius * 0.78
        for index, tri_color in enumerate(triad_colors):
            start_angle = math.pi / 2 + index * (math.tau / 3)
            pygame.draw.polygon(
                surface,
                tri_color,
                [center]
                + [
                    (
                        center[0] + math.cos(start_angle + step * (math.tau / 3) / 8) * sphere_r,
                        center[1] + math.sin(start_angle + step * (math.tau / 3) / 8) * sphere_r,
                    )
                    for step in range(9)
                ],
            )
        pygame.draw.circle(surface, (24, 28, 34), center, round(sphere_r), max(1, int(radius * 0.08)))
        # 旋转色环
        pygame.draw.arc(
            surface,
            TRIAD_POISON_COLOR,
            pygame.Rect(0, 0, radius * 2.0, radius * 2.0),
            0.0,
            math.pi / 2,
            max(1, int(radius * 0.12)),
        )
        pygame.draw.arc(
            surface,
            TRIAD_BURN_COLOR,
            pygame.Rect(0, 0, radius * 2.0, radius * 2.0),
            math.pi / 2,
            math.pi,
            max(1, int(radius * 0.12)),
        )
        pygame.draw.arc(
            surface,
            TRIAD_COLD_COLOR,
            pygame.Rect(0, 0, radius * 2.0, radius * 2.0),
            math.pi,
            math.pi * 1.5,
            max(1, int(radius * 0.12)),
        )
    elif shape == "chaos_orb":
        # 164 罪业术士：混沌法球（裂开球体 + 罪业核心 + 外溢紫黑雾）
        deep = tuple(max(24, int(channel * 0.48)) for channel in color)
        body = pygame.Rect(0, 0, radius * 1.76, radius * 1.76)
        body.center = center
        pygame.draw.ellipse(surface, color, body)
        pygame.draw.ellipse(surface, deep, body, max(1, int(radius * 0.10)))
        # 裂口（左上到右下的裂纹）
        pygame.draw.lines(
            surface,
            (16, 12, 20),
            False,
            [
                (center[0] - radius * 0.74, center[1] - radius * 0.30),
                (center[0] - radius * 0.18, center[1] - radius * 0.08),
                (center[0] + radius * 0.16, center[1] + radius * 0.22),
                (center[0] + radius * 0.72, center[1] + radius * 0.34),
            ],
            max(1, int(radius * 0.14)),
        )
        # 罪业核心
        pygame.draw.circle(surface, (255, 214, 120), center, max(2, int(radius * 0.26)))
        pygame.draw.circle(surface, (150, 60, 210), center, max(2, int(radius * 0.26)), max(1, int(radius * 0.08)))
        # 外溢紫黑雾（三个偏移小圆）
        for angle_deg in (30, 150, 270):
            angle = math.radians(angle_deg)
            px = center[0] + math.cos(angle) * radius * 0.92
            py = center[1] + math.sin(angle) * radius * 0.92
            pygame.draw.circle(surface, HEX_COLOR_DEEP, (round(px), round(py)), max(1, int(radius * 0.16)))
    elif shape == "zashiki_lantern":        # 灯笼形：圆灯笼壳 + 上下灯帽 + 顶挂绳钮 + 底部流苏点
        shell = pygame.Rect(0, 0, radius * 1.7, radius * 1.7)
        shell.center = center
        pygame.draw.ellipse(surface, color, shell)
        pygame.draw.line(surface, tuple(min(255, int(channel + 45)) for channel in color), (center[0] - int(radius * 0.7), center[1] - int(radius * 0.2)), (center[0] + int(radius * 0.7), center[1] - int(radius * 0.2)), max(1, int(radius * 0.13)))
        pygame.draw.line(surface, tuple(min(255, int(channel + 45)) for channel in color), (center[0] - int(radius * 0.7), center[1] + int(radius * 0.2)), (center[0] + int(radius * 0.7), center[1] + int(radius * 0.2)), max(1, int(radius * 0.13)))
        cap_top = pygame.Rect(0, 0, radius * 0.65, radius * 0.3)
        cap_top.center = (center[0], center[1] - int(radius * 0.92))
        pygame.draw.rect(surface, tuple(max(40, int(channel * 0.72)) for channel in color), cap_top, border_radius=2)
        cap_bot = pygame.Rect(0, 0, radius * 0.55, radius * 0.26)
        cap_bot.center = (center[0], center[1] + int(radius * 0.92))
        pygame.draw.rect(surface, tuple(max(40, int(channel * 0.72)) for channel in color), cap_bot, border_radius=2)
        pygame.draw.circle(surface, (255, 244, 200), (center[0], center[1] - int(radius * 1.08)), max(2, int(radius * 0.16)))
        pygame.draw.circle(surface, (255, 244, 200), (center[0], center[1] + int(radius * 1.08)), max(1, int(radius * 0.1)))
    elif shape == "loyal_shield":
        # 方盾形：圆角方盾 + 中央忠印格 + 顶部双铆钉
        shield = pygame.Rect(0, 0, radius * 1.85, radius * 2.0)
        shield.center = center
        pygame.draw.rect(surface, color, shield, border_radius=max(4, int(radius * 0.4)))
        inner = shield.inflate(-int(radius * 0.75), -int(radius * 0.95))
        pygame.draw.rect(surface, tuple(min(255, int(channel + 38)) for channel in color), inner, border_radius=3, width=max(2, int(radius * 0.14)))
        pygame.draw.line(surface, (255, 214, 120), (inner.left + 3, inner.centery), (inner.right - 3, inner.centery), max(1, int(radius * 0.12)))
        pygame.draw.line(surface, (255, 214, 120), (inner.centerx, inner.top + 3), (inner.centerx, inner.bottom - 3), max(1, int(radius * 0.12)))
        rivet_y = shield.top + int(radius * 0.22)
        pygame.draw.circle(surface, (255, 214, 120), (center[0] - int(radius * 0.5), rivet_y), max(2, int(radius * 0.13)))
        pygame.draw.circle(surface, (255, 214, 120), (center[0] + int(radius * 0.5), rivet_y), max(2, int(radius * 0.13)))
    else:
        pygame.draw.polygon(surface, color, regular_polygon_points(center, radius, 8, math.pi / 8))
    if outline:
        pygame.draw.circle(surface, BORDER_COLOR, center, round(radius + 2), 2)


def _resist_text(coefficient):
    """把承伤系数转成可读文本。系数 0.88 表示只承受 88% 伤害。"""
    percent = round(float(coefficient) * 100)
    if percent > 100:
        return "承受 %d%%（多受 %d%%）" % (percent, percent - 100)
    if percent < 100:
        return "承受 %d%%（减伤 %d%%）" % (percent, 100 - percent)
    return "承受 100%（无增减）"


def _resist_color(coefficient):
    """减伤为绿、中性为白、增伤为红。"""
    value = float(coefficient)
    if value < 0.995:
        return (150, 224, 168)
    if value > 1.005:
        return (238, 150, 150)
    return (196, 208, 224)


def build_pokedex_detail_surface(detail_panel, data, subtitle_font, body_font, stats=None):
    detail_viewport = pygame.Rect(detail_panel.left + 12, detail_panel.top + 12, detail_panel.width - 24, detail_panel.height - 24)
    content_width = detail_viewport.width
    text_x = 16
    value_x = text_x + (170 if i18n.is_english() else 122)
    stat_spacing = 42
    desc_spacing = 28
    desc_width = content_width - 32
    passive_name = data.get("display_passive_name", "")
    passive_desc = data.get("display_passive_description", "")
    passive_lines = wrap_text(passive_desc, body_font, desc_width) if passive_desc else []
    appearance_text = data.get("display_appearance", "")
    appearance_lines = wrap_text(appearance_text, body_font, desc_width) if appearance_text else []
    skill_lines = wrap_text(data["display_skill_description"], body_font, desc_width)

    job_name = data.get("job_name", "")
    form_block = []
    if job_name == DRAGON_JOB_NAME:
        form_block = [
            ("雷形态", "物理近战 · 攻速+30% · 受伤-20% · 每3秒电击最近敌人35真实伤害"),
            ("木形态", "法术中远程 · 射程+50% · 每4秒回复2%最大生命值"),
        ]
    elif job_name == TWIN_MIRROR_JOB_NAME:
        form_block = [("双形态", "白镜(白莲护盾) / 黑镜(黑曜穿透) · 独立血条 · 致命时切换并锁定")]
    form_wrapped = []
    form_lines_total = 0
    if form_block:
        for form_label, form_desc in form_block:
            lines = wrap_text(form_desc, body_font, desc_width - 20)
            form_wrapped.append((form_label, lines))
            form_lines_total += 1 + len(lines)
    stats_start_y = 246 + (28 + form_lines_total * desc_spacing if form_block else 0)

    details = [
        ("Role", data.get("display_category", data.get("category", ""))) if i18n.is_english() else ("定位", data.get("category", "输出")),
        (i18n.t("pokedex.stat.max_hp"), str(data["max_hp"])),
        (i18n.t("pokedex.stat.move_speed"), str(int(data["move_speed"]))),
        (i18n.t("pokedex.stat.attack_type"), data["display_attack_type"]),
        (i18n.t("pokedex.stat.attack_damage"), f"{data['attack_damage']:g}"),
        (i18n.t("pokedex.stat.attack_interval"), f"{data['attack_interval']:.2f} " + i18n.t("unit.sec_per_hit")),
        (i18n.t("pokedex.stat.attack_tag"), data["display_attack_tag"]),
        (i18n.t("pokedex.stat.attack_repeat"), f"x{data['attack_repeat']}" if data["attack_repeat"] > 1 else i18n.t("pokedex.single_hit")),
    ]
    # 普攻伤害明细（通用自动计算）
    damage_rows = get_attack_damage_rows(data)
    for label, value in damage_rows:
        details.append((label, value))
    details += [
        (i18n.t("pokedex.stat.attack_range"), str(int(data["attack_range"]))),
        (i18n.t("pokedex.stat.physical_resistance"), _resist_text(data["physical_resistance"]), _resist_color(data["physical_resistance"])),
        (i18n.t("pokedex.stat.spell_resistance"), _resist_text(data["spell_resistance"]),
         _resist_color(data["spell_resistance"])),
        ("挡伤效率", "物理可挡 %.0f%% / 法术可挡 %.0f%%"
         % (max(0.0, 1.0 - data["physical_resistance"]) * 100,
            max(0.0, 1.0 - data["spell_resistance"]) * 100)),
        (i18n.t("pokedex.stat.hp_regen"), f"{data['hp_regen']:g} " + i18n.t("unit.hp_per_sec")),
        (i18n.t("pokedex.stat.mp_charge"), data["display_mp_charge_style"]),
        (i18n.t("pokedex.skill"), data["display_skill_name"]),
    ]
    # 绝影枪客【追风之触】：普攻伤害 = 基础 + (移速/100 - 1)×60，图鉴标注当前移速下的实际普攻
    if job_name == PHANTOM_LANCER_JOB_NAME:
        speed_ratio = float(data["move_speed"]) / 100.0
        wind_bonus = max(0.0, speed_ratio - 1.0) * 60.0
        details[3] = (
            i18n.t("pokedex.stat.attack_damage"),
            f"{data['attack_damage']:g}（追风+{wind_bonus:.0f}={data['attack_damage'] + wind_bonus:.0f}）",
        )
    skill_damage_rows = get_skill_damage_rows(job_name)
    for label, value in skill_damage_rows:
        details.append((label, value))
    if not skill_damage_rows:
        quality_rows = get_skill_quality_rows(job_name)
        if quality_rows:
            for label, value in quality_rows:
                details.append((label, value))
        else:
            details.append(("技能数值", "详见下方技能描述"))
    if passive_name:
        details.append((i18n.t("pokedex.passive"), passive_name))
    formula_rows = list(DAMAGE_FORMULA_LINES)
    win_rows = []
    if stats is not None:
        entry = stats.get(job_name, {})
        matches = max(0, int(entry.get("matches", 0)))
        wins = max(0, int(entry.get("wins", 0)))
        if matches > 0:
            win_rows = [
                ("出场", f"{matches} 场"),
                ("胜场", f"{wins} 场"),
                ("胜率", f"{wins / matches * 100.0:.1f}%"),
            ]
        else:
            win_rows = [("战绩", "暂无对战记录")]
    section_y = stats_start_y + len(details) * stat_spacing + 14
    section_height = 0
    if passive_lines:
        section_height += 28 + len(passive_lines) * desc_spacing + 10
    section_height += 28 + len(skill_lines) * desc_spacing
    if win_rows:
        section_height += 28 + len(win_rows) * desc_spacing
    if appearance_lines:
        section_height += 28 + len(appearance_lines) * desc_spacing + 10
    helper_surface = subtitle_font.render(POKEDEX_UI_TEXT["helper"], True, (150, 164, 180))
    helper_y = max(section_y + section_height + 12, detail_viewport.height - helper_surface.get_height() - 8)
    content_height = max(detail_viewport.height, helper_y + helper_surface.get_height() + 8)

    content_surface = pygame.Surface((content_width, int(math.ceil(content_height))), pygame.SRCALPHA)
    preview_center = (content_width // 2, 108)
    draw_character_icon(
        content_surface, job_name, data["shape"], data["color"],
        pygame.Rect(preview_center[0] - 82, 18, 164, 164),
    )
    shape_label = subtitle_font.render(data["display_name"], True, TEXT_COLOR)
    content_surface.blit(shape_label, shape_label.get_rect(center=(content_width // 2, 200)))

    if form_block:
        form_title = subtitle_font.render("形态", True, (255, 214, 120))
        content_surface.blit(form_title, (text_x, 220))
        fy = 248
        for form_label, lines in form_wrapped:
            form_label_s = body_font.render(form_label + ":", True, (240, 200, 100))
            content_surface.blit(form_label_s, (text_x, fy))
            fy += desc_spacing
            for line in lines:
                line_surface = body_font.render(line, True, (196, 208, 224))
                content_surface.blit(line_surface, (text_x + 22, fy))
                fy += desc_spacing

    y = stats_start_y
    for row in details:
        label = row[0]
        value = row[1]
        value_color = row[2] if len(row) > 2 else (196, 208, 224)
        label_surface = subtitle_font.render(f"{label}:", True, TEXT_COLOR)
        value_surface = body_font.render(value, True, value_color)
        content_surface.blit(label_surface, (text_x, y))
        content_surface.blit(value_surface, (value_x, y + 2))
        y += stat_spacing

    if passive_lines:
        passive_title = subtitle_font.render(POKEDEX_UI_TEXT["labels"]["passive_desc"], True, TEXT_COLOR)
        content_surface.blit(passive_title, (text_x, y))
        y += 28
        for line in passive_lines:
            line_surface = body_font.render(line, True, (196, 208, 224))
            content_surface.blit(line_surface, (text_x, y))
            y += desc_spacing
        y += 10

    desc_title = subtitle_font.render(POKEDEX_UI_TEXT["labels"]["skill_desc"], True, TEXT_COLOR)
    content_surface.blit(desc_title, (text_x, y))
    y += 28
    for line in skill_lines:
        line_surface = body_font.render(line, True, (196, 208, 224))
        content_surface.blit(line_surface, (text_x, y))
        y += desc_spacing

    if win_rows:
        win_title = subtitle_font.render("战绩", True, (120, 210, 160))
        content_surface.blit(win_title, (text_x, y))
        if stats is not None and job_name in set(get_top_three_jobs(stats, min_matches=3)):
            badge = subtitle_font.render("🏆 当前前三", True, (255, 208, 54))
            content_surface.blit(badge, (text_x + 78, y))
        y += 28
        for label, value in win_rows:
            label_surface = subtitle_font.render(f"{label}:", True, TEXT_COLOR)
            value_surface = body_font.render(value, True, (196, 208, 224))
            content_surface.blit(label_surface, (text_x, y))
            content_surface.blit(value_surface, (value_x, y + 2))
            y += desc_spacing

    if appearance_lines:
        appearance_title = subtitle_font.render("外观", True, (200, 176, 232))
        content_surface.blit(appearance_title, (text_x, y))
        y += 28
        for line in appearance_lines:
            line_surface = body_font.render(line, True, (208, 214, 228))
            content_surface.blit(line_surface, (text_x, y))
            y += desc_spacing

    content_surface.blit(helper_surface, helper_surface.get_rect(midbottom=(content_width // 2, content_height - 8)))
    max_scroll = max(0, int(math.ceil(content_height - detail_viewport.height)))
    return content_surface, detail_viewport, max_scroll


def draw_character_icon(surface, job_name, shape, color, rect, facing_angle=0.0):
    """在 rect 内绘制角色小人图标（完整人物 + 武器）；未登记造型的角色回退为旧形状图标。"""
    rect = pygame.Rect(rect)
    if rect.width <= 0 or rect.height <= 0:
        return
    from game.character_figure import get_fitted_character_icon, supports_character_figure

    if job_name and supports_character_figure(job_name):
        icon = get_fitted_character_icon(job_name, color, rect.width, rect.height, facing_angle)
        if icon is not None:
            surface.blit(icon, icon.get_rect(center=rect.center))
            return
    draw_shape_icon(surface, shape, color, rect.center, max(4, min(rect.width, rect.height) // 2 - 1))


def build_effect_detail_surface(detail_panel, data, subtitle_font, body_font):
    detail_viewport = pygame.Rect(detail_panel.left + 12, detail_panel.top + 12, detail_panel.width - 24, detail_panel.height - 24)
    content_width = detail_viewport.width
    text_x = 16
    section_gap = 18
    line_gap = 28
    content_surface = pygame.Surface((content_width, detail_viewport.height), pygame.SRCALPHA)

    title_surface = subtitle_font.render(data["display_name"], True, TEXT_COLOR)
    title_rect = title_surface.get_rect(center=(content_width // 2, 52))
    content_surface.blit(title_surface, title_rect)

    category_text = body_font.render(data["display_category"], True, TEXT_COLOR)
    pill_width = max(116, category_text.get_width() + 28)
    pill_rect = pygame.Rect((content_width - pill_width) // 2, 88, pill_width, 34)
    pygame.draw.rect(content_surface, data["category_color"], pill_rect, border_radius=16)
    pygame.draw.rect(content_surface, BORDER_COLOR, pill_rect, 1, border_radius=16)
    content_surface.blit(category_text, category_text.get_rect(center=pill_rect.center))

    sections = [
        (EFFECT_UI_TEXT["labels"]["category"], data["display_category"]),
        (EFFECT_UI_TEXT["labels"]["tags"], data["display_tags"]),
        (EFFECT_UI_TEXT["labels"]["sources"], data["display_sources"]),
        (EFFECT_UI_TEXT["labels"]["description"], data["description"]),
    ]

    y = 148
    for label, value in sections:
        label_surface = subtitle_font.render(f"{label}:", True, TEXT_COLOR)
        content_surface.blit(label_surface, (text_x, y))
        y += 32
        for line in wrap_text(value, body_font, content_width - 32):
            line_surface = body_font.render(line, True, (196, 208, 224))
            content_surface.blit(line_surface, (text_x, y))
            y += line_gap
        y += section_gap

    helper_surface = subtitle_font.render(EFFECT_UI_TEXT["helper"], True, (150, 164, 180))
    content_height = max(detail_viewport.height, y + helper_surface.get_height() + 12)
    if content_height > content_surface.get_height():
        expanded_surface = pygame.Surface((content_width, int(math.ceil(content_height))), pygame.SRCALPHA)
        expanded_surface.blit(content_surface, (0, 0))
        content_surface = expanded_surface
    content_surface.blit(helper_surface, helper_surface.get_rect(midbottom=(content_width // 2, content_height - 8)))
    max_scroll = max(0, int(math.ceil(content_height - detail_viewport.height)))
    return content_surface, detail_viewport, max_scroll
