# -*- coding: utf-8 -*-
"""角色「小人」造型绘制。

- 所有已登记角色按图鉴外观配置（game/figure_styles.py）绘制 Q 版小人。
- 每个角色包含：服装剪影、头部/头饰、披风/翅膀/尾巴等附加件、主手武器与副手物品。
- 武器随 facing_angle 旋转指示朝向；副手 "second" 为左右手各一件，其余副手物品放在左手。
- 以 CHARACTER_RADIUS=15 为基准等比缩放，4x 超采样后缩小，保留扁平配色。
- 基础造型按 (角色, 颜色, 半径, 行走帧) 缓存，武器按 (类型, 颜色, 半径) 缓存并做角度缓存。
- 支持特殊外观形态：双生镜灵的白镜 / 黑镜、雀影附身时的小雀形态。
"""
import math

import pygame

from game.data import (
    CHARACTER_RADIUS, BORDER_COLOR, TWIN_MIRROR_JOB_NAME, SPARROW_JOB_NAME,
    SPARROW_BLOOD_COLOR, QI_CULTIVATOR_JOB_NAME, mix_color, shade_color,
)
from game.figure_styles import FIGURE_STYLES

_SUPERSAMPLE = 4
_BASE_HALF_UNITS = 28.0
_WEAPON_HALF_UNITS = 40.0
_ANGLE_STEP = 15.0
ATTACK_ANIM_DURATION = 0.24
WALK_FRAME_COUNT = 8
_ATTACK_ANGLE_STEP = 7.5

# 基础攻击动作：近战/施法类挥动武器，枪械/弓弩沿瞄准反方向后坐
_SWING_ANGLES = {
    "greatsword": 68.0, "axe": 68.0, "hammer": 70.0, "scythe": 72.0, "shield": 58.0,
    "shovel": 62.0, "flag": 62.0, "umbrella": 52.0,
    "sword": 54.0, "katana": 54.0, "dagger": 44.0, "spear": 54.0, "wrench": 48.0,
    "brush": 46.0, "syringe": 40.0, "baton": 40.0, "telescope": 36.0,
    "staff": 40.0, "fan": 42.0, "book": 38.0, "lute": 42.0, "tuning_fork": 40.0,
    "bell": 42.0, "lantern": 42.0, "mirror": 40.0, "orb": 26.0,
    "fists": 44.0, "claws": 46.0, "shuriken": 48.0, "bomb": 42.0,
    "needle": 42.0, "red_cloth": 40.0,
}
_RECOIL_KICKS = {
    "bow": 2.2, "rifle": 2.8, "pistol": 2.4, "shotgun": 3.4, "cannon": 4.2,
}
_RECOIL_TILTS = {
    "bow": -10.0, "rifle": -12.0, "pistol": -14.0, "shotgun": -16.0, "cannon": -18.0,
}
_NO_ATTACK_TRAIL = frozenset({"fists", "claws", "orb", "bomb"})

_WEAPON_TYPES = frozenset({
    "sword", "greatsword", "katana", "dagger", "axe", "hammer", "spear", "scythe",
    "staff", "bow", "rifle", "pistol", "shotgun", "cannon", "fan", "book", "lute",
    "tuning_fork", "baton", "bell", "lantern", "orb", "fists", "claws", "bomb",
    "syringe", "shovel", "umbrella", "wrench", "flag", "brush", "mirror",
    "telescope", "shuriken", "shield",
    "needle", "red_cloth",
})
_OUTFIT_STYLES = frozenset({"armor", "robe", "coat", "dress", "tunic", "ninja", "mech", "bulk"})
_HEAD_STYLES = frozenset({
    "hair", "bald", "helmet", "hood", "hat", "wizard", "crown", "mask", "mask_dark",
    "skull", "wrapped",
})
_EXTRAS = frozenset({
    "cape", "wings", "tail", "halo", "ground_ring", "plume", "horns", "antlers",
    "ears", "pointed_ears", "headband", "eyepatch", "goggles", "monocle", "beak",
    "antennas", "facepaint", "pale", "cyclops", "tentacles", "spider_legs", "blindfold",
    "spindle",
})

# 归一化后的配置：job -> (weapon, offhand, outfit, head, frozenset(extras))
_NORMALIZED_STYLES = {}
for _job_name, _raw in FIGURE_STYLES.items():
    _weapon, _offhand, _outfit, _head, _extras = _raw
    if isinstance(_extras, str):
        _extras = frozenset(part for part in _extras.split(",") if part)
    else:
        _extras = frozenset(_extras)
    _NORMALIZED_STYLES[_job_name] = (_weapon, _offhand, _outfit, _head, _extras)

_BASE_CACHE = {}
_WEAPON_CACHE = {}
_ROTATED_WEAPON_CACHE = {}
_FITTED_ICON_CACHE = {}
_MAX_ROTATED_CACHE = 512

_BORDER = tuple(BORDER_COLOR[:3])
_GOLD = (238, 198, 102)
_STEEL = (222, 231, 248)
_STEEL_EDGE = (126, 143, 176)
_WOOD = (140, 100, 62)
_WOOD_DARK = (82, 58, 40)
_DARK = (38, 42, 54)

# 双生镜灵的两个战斗形态使用独立的艺术配色，避免黑镜形态只是灰色倒影。
_TWIN_WHITE_OUTFIT = (246, 242, 232)
_TWIN_BLACK_OUTFIT = (66, 56, 94)
_TWIN_WHITE_HAIR = (242, 236, 222)
_TWIN_BLACK_HAIR = (22, 20, 38)
_TWIN_WHITE_HALO = (255, 224, 150)
_TWIN_BLACK_HALO = (154, 112, 238)
_TWIN_WHITE_SHARDS = ((255, 226, 156), (178, 228, 255), (255, 248, 220))
_TWIN_BLACK_SHARDS = ((170, 122, 255), (94, 214, 255), (222, 112, 244))
_QI_WHITE_HAIR = (244, 246, 242)
_QI_BLACK_HAIR = (20, 20, 28)
_QI_WHITE_HALO = (170, 238, 220)
_SKIN = (238, 208, 172)
_SKIN_PALE = (224, 224, 234)


def supports_character_figure(job_name):
    return job_name in _NORMALIZED_STYLES


def _darker(color, amount):
    return shade_color(color, max(0.0, 1.0 - amount))


def _lighter(color, amount):
    return mix_color(color, (255, 255, 255), amount)


def _px(value, scale):
    return max(1, int(round(value * scale)))


# ---------------------------------------------------------------------------
# 基础人物
# ---------------------------------------------------------------------------
def _make_base(job_name, color, radius, style, walk_phase=None, variant=None):
    offhand, outfit_style, head_style, extras = style[1], style[2], style[3], style[4]
    unit = radius / float(CHARACTER_RADIUS)
    scale = unit * _SUPERSAMPLE
    size = int(round(_BASE_HALF_UNITS * 2 * scale))
    surface = pygame.Surface((size, size), pygame.SRCALPHA)
    center = size / 2.0
    walk_steps = None
    if walk_phase is not None:
        theta = (float(walk_phase) % 1.0) * math.tau
        walk_steps = {}
        for side in (-1, 1):
            angle = theta + (0.0 if side < 0 else math.pi)
            walk_steps[side] = (max(0.0, math.sin(angle)), math.cos(angle))

    def pos(x, y):
        return (int(round(center + x * scale)), int(round(center + y * scale)))

    def length(value):
        return _px(value, scale)

    border = _BORDER
    white = (255, 255, 255)
    outfit = tuple(color[:3])
    outfit_light = mix_color(outfit, white, 0.30)
    outfit_soft = mix_color(outfit, white, 0.48)
    outfit_dark = mix_color(shade_color(outfit, 0.62), (16, 20, 28), 0.16)
    pants = mix_color(shade_color(outfit, 0.62), (20, 24, 34), 0.18)
    shoe = (26, 30, 40)
    skin = _SKIN_PALE if "pale" in extras else _SKIN
    hair = (42, 46, 70)
    metal = _STEEL
    gold = _GOLD
    mirror_variant = variant if job_name == TWIN_MIRROR_JOB_NAME and variant in ("white", "black") else None
    halo_color = _GOLD
    if mirror_variant is not None:
        extras = set(extras)
        extras.add("halo")
        extras.add("pale")
        if mirror_variant == "white":
            hair = _TWIN_WHITE_HAIR
            halo_color = _TWIN_WHITE_HALO
        else:
            hair = _TWIN_BLACK_HAIR
            halo_color = _TWIN_BLACK_HALO
    if job_name == QI_CULTIVATOR_JOB_NAME:
        qi_variant = variant if variant in ("white", "black") else "black"
        extras = set(extras)
        if qi_variant == "white":
            # 76 练气士【澄心境】：白发 + 淡青灵光
            hair = _QI_WHITE_HAIR
            halo_color = _QI_WHITE_HALO
            extras.add("halo")
            extras.add("pale")
        else:
            # 常态黑发
            hair = _QI_BLACK_HAIR

    def poly(points, fill, width=0.9):
        pts = [pos(x, y) for x, y in points]
        pygame.draw.polygon(surface, fill, pts)
        if width:
            pygame.draw.polygon(surface, border, pts, length(width))

    # ---- 地面光环 ----
    if "ground_ring" in extras:
        ring_color = mix_color(outfit, white, 0.45)
        rect = pygame.Rect(0, 0, length(34.0), length(11.0))
        rect.center = pos(0, 14.2)
        pygame.draw.ellipse(surface, (*ring_color, 150), rect, length(1.2))

    # ---- 背后附加件 ----
    if "wings" in extras:
        wing_color = mix_color(outfit, white, 0.40)
        feather_shapes = (
            ((4.0, -3.2), (17.5, -9.0), (18.5, -5.0), (7.0, -1.0)),
            ((4.0, -2.0), (17.5, -3.0), (18.5, 1.0), (7.0, 1.0)),
            ((4.0, 0.0), (15.5, 4.0), (14.5, 7.2), (6.0, 3.0)),
        )
        for side in (-1, 1):
            for shape in feather_shapes:
                poly([(side * x, y) for x, y in shape], wing_color, 0.9)

    if "tail" in extras:
        tail_color = mix_color(outfit_light, white, 0.15)
        poly([(4.6, 6.0), (9.6, 7.0), (14.2, 11.0), (15.2, 14.6), (11.2, 13.3), (7.0, 11.5), (4.4, 10.0)],
             tail_color, 0.9)

    if "spindle" in extras:
        # 背后斜背的纺锤：木杆、绕线木盘与垂落的红线
        spindle_wood = (148, 106, 68)
        spindle_dark = (94, 66, 44)
        spindle_light = mix_color(spindle_wood, white, 0.32)
        thread_red = (198, 54, 66)
        thread_light = (240, 110, 112)
        shaft_start = pos(-10.5, 10.0)
        shaft_end = pos(9.0, -16.0)
        pygame.draw.line(surface, border, shaft_start, shaft_end, length(3.0))
        pygame.draw.line(surface, spindle_dark, shaft_start, shaft_end, length(2.0))
        pygame.draw.line(surface, spindle_wood, shaft_start, shaft_end, length(1.0))
        whorl = pygame.Rect(0, 0, length(11.2), length(4.4))
        whorl.center = pos(6.4, -10.4)
        pygame.draw.ellipse(surface, border, whorl.inflate(length(1.6), length(1.6)))
        pygame.draw.ellipse(surface, spindle_wood, whorl)
        pygame.draw.ellipse(surface, spindle_dark, whorl, length(0.8))
        pygame.draw.ellipse(surface, spindle_light, whorl.inflate(-length(2.4), -length(1.8)), length(0.6))
        for wrap in range(3):
            yy = -13.6 + wrap * 1.35
            pygame.draw.line(surface, thread_red, pos(6.0, yy), pos(8.4, yy + 0.8), length(1.5))
            pygame.draw.line(surface, thread_light, pos(6.2, yy + 0.2), pos(8.1, yy + 0.9), length(0.5))
        pygame.draw.lines(
            surface, thread_red, False,
            [pos(9.2, -12.2), pos(11.2, -7.0), pos(10.0, -2.4), pos(12.4, 0.6)],
            length(1.3),
        )
        pygame.draw.circle(surface, thread_light, pos(12.4, 0.6), length(1.0))

    if "tentacles" in extras:
        edge_color = (122, 88, 164)
        fill_color = (62, 40, 92)
        for start_x, tip_x in ((-5.0, -13.0), (0.0, -15.0), (5.0, -13.0)):
            points = [(start_x, 4.0), (start_x * 1.7, 9.0), (start_x * 1.4, 14.0), (tip_x, 18.0)]
            line = [pos(x, y) for x, y in points]
            pygame.draw.lines(surface, edge_color, False, line, length(3.0))
            pygame.draw.lines(surface, fill_color, False, line, length(1.8))

    if "spider_legs" in extras:
        leg_color = mix_color(outfit_dark, (16, 20, 26), 0.3)
        for side in (-1, 1):
            for shape in (
                (5.0, -2.0, 12.0, -7.0, 15.0, -12.0),
                (5.0, 1.0, 13.0, 0.0, 17.0, -3.0),
                (5.0, 4.0, 12.0, 6.0, 15.0, 10.0),
                (4.0, 7.0, 10.0, 10.0, 12.0, 14.0),
            ):
                pts = [pos(side * shape[0], shape[1]), pos(side * shape[2], shape[3]),
                       pos(side * shape[4], shape[5])]
                pygame.draw.lines(surface, border, False, pts, length(2.7))
                pygame.draw.lines(surface, leg_color, False, pts, length(1.5))

    if "cape" in extras:
        cape_color = mix_color(shade_color(outfit, 0.62), (16, 20, 28), 0.20)
        poly([(-7.5, -4.0), (7.5, -4.0), (11.5, 9.0), (5.2, 14.0), (0.0, 12.5), (-5.2, 14.0), (-11.5, 9.0)],
             cape_color, 0.9)
        pygame.draw.line(surface, mix_color(cape_color, white, 0.14), pos(0, 1), pos(0, 11.5), length(0.8))

    # ---- 下装：裙摆 / 外套下摆 / 双腿 ----
    if outfit_style in ("robe", "dress"):
        top_y = 1.2
        bottom_y = 14.0 if outfit_style == "robe" else 13.6
        top_half = 5.2 if outfit_style == "robe" else 4.8
        bottom_half = 11.0 if outfit_style == "robe" else 11.6
        poly([(-top_half, top_y), (top_half, top_y), (bottom_half, bottom_y), (-bottom_half, bottom_y)],
             outfit, 0.9)
        for side in (-1, 1):
            panel = [(side * top_half * 0.55, top_y + 0.2), (side * top_half, top_y + 0.2),
                     (side * bottom_half * 0.92, bottom_y - 0.3),
                     (side * bottom_half * 0.45, bottom_y - 0.3)]
            pygame.draw.polygon(surface, outfit_dark, [pos(x, y) for x, y in panel])
        if mirror_variant is not None:
            # 镜灵长袍保持“一半纯白、一半漆黑”的双色拼合；形态切换时两半互换。
            opposite = _TWIN_BLACK_OUTFIT if mirror_variant == "white" else _TWIN_WHITE_OUTFIT
            poly([(-top_half, top_y + 0.2), (-0.4, top_y + 0.2),
                  (-1.4, bottom_y - 0.3), (-bottom_half * 0.94, bottom_y - 0.3)],
                 opposite, 0.9)
            pygame.draw.line(surface, border, pos(0.0, top_y + 0.6),
                             pos(-0.8, bottom_y - 0.6), length(0.7))
        pygame.draw.line(surface, outfit_light, pos(-bottom_half + 0.8, bottom_y - 1.2),
                         pos(bottom_half - 0.8, bottom_y - 1.2), length(1.2))
        for side in (-1, 1):
            lift, stride = walk_steps[side] if walk_steps is not None else (0.0, 0.0)
            shoe_rect = pygame.Rect(0, 0, length(3.6), length(2.0))
            shoe_rect.midbottom = pos(side * 3.0 + stride * 1.05, bottom_y + 1.4 - lift * 2.0)
            pygame.draw.rect(surface, shoe, shoe_rect, border_radius=length(1.0))
            pygame.draw.rect(surface, border, shoe_rect, length(0.7), border_radius=length(1.0))
    else:
        if outfit_style == "coat":
            for side in (-1, 1):
                poly([(side * 2.0, 2.0), (side * 7.2, 2.0), (side * 9.0, 13.0), (side * 4.6, 15.0)],
                     mix_color(outfit_dark, (18, 22, 30), 0.15), 0.9)
        leg_width = 4.2 if outfit_style in ("bulk", "mech") else 3.9
        for side in (-1, 1):
            if walk_steps is None:
                leg_rect = pygame.Rect(0, 0, length(leg_width), length(9.2))
                leg_rect.midtop = pos(side * 3.1, 3.4)
                pygame.draw.rect(surface, pants, leg_rect, border_radius=length(1.9))
                pygame.draw.rect(surface, border, leg_rect, length(0.9), border_radius=length(1.9))
            else:
                lift, stride = walk_steps[side]
                hip = pos(side * 3.1, 4.0)
                ankle = pos(side * 3.1 + stride * 1.35, 11.3 - lift * 2.1)
                limb_width = length(leg_width)
                pygame.draw.line(surface, border, hip, ankle, limb_width + length(1.6))
                pygame.draw.line(surface, pants, hip, ankle, limb_width)
            shoe_rect = pygame.Rect(0, 0, length(4.9), length(3.0))
            if walk_steps is None:
                shoe_rect.midbottom = pos(side * 3.1, 14.1)
            else:
                lift, stride = walk_steps[side]
                shoe_rect.midbottom = pos(side * 3.1 + stride * 1.45, 14.1 - lift * 2.4)
            pygame.draw.rect(surface, shoe, shoe_rect, border_radius=length(1.5))
            pygame.draw.rect(surface, border, shoe_rect, length(0.8), border_radius=length(1.5))

    # ---- 躯干 ----
    if outfit_style == "mech":
        torso_w, torso_h, torso_cy = 14.2, 11.6, -0.9
    elif outfit_style == "bulk":
        torso_w, torso_h, torso_cy = 15.0, 11.4, -0.9
    elif outfit_style in ("robe", "dress"):
        torso_w, torso_h, torso_cy = 10.8, 10.4, -1.0
    else:
        torso_w, torso_h, torso_cy = 12.2, 11.0, -0.9
    torso_rect = pygame.Rect(0, 0, length(torso_w), length(torso_h))
    torso_rect.center = pos(0, torso_cy)
    torso_radius = length(3.4)
    pygame.draw.rect(surface, outfit, torso_rect, border_radius=torso_radius)

    if outfit_style in ("armor", "mech"):
        highlight_rect = pygame.Rect(0, 0, length(8.8 if outfit_style == "armor" else 10.0), length(4.4))
        highlight_rect.midtop = pos(0, torso_cy - torso_h / 2.0 + 0.5)
        pygame.draw.rect(surface, outfit_light, highlight_rect, border_radius=length(2.0))
    elif outfit_style in ("tunic", "coat"):
        collar_rect = pygame.Rect(0, 0, length(8.0), length(3.2))
        collar_rect.midtop = pos(0, torso_cy - torso_h / 2.0 + 0.7)
        pygame.draw.rect(surface, outfit_light, collar_rect, border_radius=length(1.6))
    elif outfit_style in ("robe", "dress"):
        trim_rect = pygame.Rect(0, 0, length(2.2), length(8.6))
        trim_rect.center = pos(0, torso_cy + 0.4)
        pygame.draw.rect(surface, outfit_light, trim_rect, border_radius=length(1.0))
    elif outfit_style == "ninja":
        for offset in (-2.6, 0, 2.6):
            pygame.draw.line(surface, outfit_light, pos(-5.2, -3.0 + offset),
                             pos(5.2, -1.2 + offset), length(1.0))
    elif outfit_style == "bulk":
        pygame.draw.line(surface, outfit_dark, pos(-5.6, -2.4), pos(5.6, -2.4), length(1.2))
        pygame.draw.line(surface, outfit_dark, pos(0, -5.5), pos(0, 1.6), length(1.0))

    if outfit_style == "mech":
        core = pos(0, 0.6)
        pygame.draw.circle(surface, outfit_light, core, length(2.3))
        pygame.draw.circle(surface, border, core, length(2.3), length(0.8))
        pygame.draw.circle(surface, _GOLD, core, length(1.0))
    elif outfit_style == "coat":
        pygame.draw.line(surface, outfit_light, pos(-2.2, -5.2), pos(0, -0.8), length(1.1))
        pygame.draw.line(surface, outfit_light, pos(2.2, -5.2), pos(0, -0.8), length(1.1))

    belt_rect = pygame.Rect(0, 0, length(max(8.0, torso_w - 1.6)), length(1.8))
    belt_rect.center = pos(0, 1.7)
    pygame.draw.rect(surface, (26, 30, 42), belt_rect, border_radius=length(0.9))
    buckle_rect = pygame.Rect(0, 0, length(2.2), length(1.8))
    buckle_rect.center = pos(0, 1.7)
    pygame.draw.rect(surface, outfit_light, buckle_rect, border_radius=length(0.5))
    pygame.draw.rect(surface, border, torso_rect, length(1.0), border_radius=torso_radius)

    # ---- 肩部 ----
    if outfit_style == "armor":
        for side in (-1, 1):
            shoulder = pos(side * 6.0, -4.3)
            pygame.draw.circle(surface, outfit_light, shoulder, length(2.6))
            pygame.draw.circle(surface, border, shoulder, length(2.6), length(0.9))
    elif outfit_style == "mech":
        for side in (-1, 1):
            shoulder_rect = pygame.Rect(0, 0, length(5.6), length(5.2))
            shoulder_rect.center = pos(side * 6.2, -4.2)
            pygame.draw.rect(surface, outfit_light, shoulder_rect, border_radius=length(1.4))
            pygame.draw.rect(surface, border, shoulder_rect, length(0.9), border_radius=length(1.4))
            rivet = pos(side * 6.2, -4.2)
            pygame.draw.circle(surface, border, rivet, length(0.8))
    elif outfit_style == "bulk":
        for side in (-1, 1):
            shoulder = pos(side * 6.5, -4.0)
            pygame.draw.circle(surface, outfit_light, shoulder, length(3.2))
            pygame.draw.circle(surface, border, shoulder, length(3.2), length(0.9))
    elif outfit_style in ("tunic", "coat", "ninja"):
        for side in (-1, 1):
            shoulder = pos(side * 5.9, -4.2)
            pygame.draw.circle(surface, outfit_light, shoulder, length(2.1))
            pygame.draw.circle(surface, border, shoulder, length(2.1), length(0.8))

    # ---- 左手静态盾 ----
    if offhand == "shield":
        shield_color = mix_color(outfit, (236, 242, 255), 0.68)
        shield_points = [(-4.3, -5.4), (4.3, -5.4), (4.3, 1.0), (0.0, 6.0), (-4.3, 1.0)]
        polygon = [pos(-8.6 + px, 0.4 + py) for px, py in shield_points]
        pygame.draw.polygon(surface, shield_color, polygon)
        inner = [pos(-8.6 + px * 0.66, 0.4 + py * 0.66) for px, py in shield_points]
        pygame.draw.polygon(surface, _darker(shield_color, 0.28), inner)
        pygame.draw.polygon(surface, border, polygon, length(1.0))
        emblem = pygame.Rect(0, 0, length(2.8), length(2.8))
        emblem.center = pos(-8.6, 0.4)
        pygame.draw.rect(surface, outfit, emblem, border_radius=length(0.4))

    # ---- 脖子 ----
    neck_rect = pygame.Rect(0, 0, length(3.2), length(2.4))
    neck_rect.center = pos(0, -6.6)
    neck_color = skin
    if head_style in ("skull",):
        neck_color = (228, 222, 202)
    elif head_style in ("helmet", "mask", "mask_dark", "mech"):
        neck_color = outfit_dark
    pygame.draw.rect(surface, neck_color, neck_rect, border_radius=length(1.0))

    # 光环在头后：先画，再让头发/帽子/脸部盖住中间
    if "halo" in extras:
        halo_rect = pygame.Rect(0, 0, length(18.6), length(9.6))
        halo_rect.center = pos(0, -12.2)
        pygame.draw.ellipse(surface, (*halo_color, 220), halo_rect, length(1.4))

    # ---- 头部 ----
    head_center = pos(0, -11.4)
    head_radius = 5.7
    cyclops = "cyclops" in extras
    mask_color = (236, 238, 244) if head_style != "mask_dark" else (58, 62, 76)

    def draw_eyes(eye_y, dx=1.9, radius=0.9, color=(24, 28, 38)):
        if cyclops:
            eye = pos(0, eye_y + 0.6)
            pygame.draw.circle(surface, (246, 244, 232), eye, length(2.5))
            pygame.draw.circle(surface, (60, 48, 96), eye, length(1.35))
            pygame.draw.circle(surface, white, pos(0.5, eye_y + 0.1), length(0.45))
            pygame.draw.circle(surface, border, eye, length(2.5), length(0.7))
        else:
            for side in (-1, 1):
                pygame.draw.circle(surface, color, pos(side * dx, eye_y), length(radius))

    def draw_hair_cap():
        hair_points = []
        for index in range(13):
            angle = math.radians(180.0 + index * 15.0)
            hair_points.append(pos(math.cos(angle) * head_radius, -11.4 + math.sin(angle) * head_radius))
        pygame.draw.polygon(surface, hair, hair_points)
        pygame.draw.circle(surface, hair, pos(-4.9, -10.7), length(1.3))
        pygame.draw.circle(surface, hair, pos(4.9, -10.7), length(1.3))

    def draw_skin_head(with_hair=True, eyes=True):
        pygame.draw.circle(surface, skin, head_center, length(head_radius))
        if with_hair:
            draw_hair_cap()
        pygame.draw.circle(surface, border, head_center, length(head_radius), length(1.0))
        if eyes:
            draw_eyes(-10.8)

    def draw_hat(headstyle):
        if headstyle == "wizard":
            brim_rect = pygame.Rect(0, 0, length(22.0), length(6.0))
            brim_rect.center = pos(0, -14.2)
            pygame.draw.ellipse(surface, outfit_dark, brim_rect)
            pygame.draw.ellipse(surface, border, brim_rect, length(0.9))
            poly([(-7.6, -14.2), (7.6, -14.2), (0.0, -21.8)], outfit, 0.9)
            pygame.draw.line(surface, outfit_light, pos(-5.6, -16.0), pos(5.6, -16.0), length(1.4))
            pygame.draw.circle(surface, _GOLD, pos(2.4, -19.2), length(1.1))
        else:
            brim_rect = pygame.Rect(0, 0, length(23.0), length(6.4))
            brim_rect.center = pos(0, -14.6)
            pygame.draw.ellipse(surface, outfit_dark, brim_rect)
            pygame.draw.ellipse(surface, border, brim_rect, length(0.9))
            dome_rect = pygame.Rect(0, 0, length(11.5), length(7.6))
            dome_rect.midbottom = pos(0, -14.2)
            pygame.draw.rect(surface, outfit, dome_rect, border_radius=length(6.0))
            pygame.draw.rect(surface, border, dome_rect, length(0.9), border_radius=length(6.0))
            pygame.draw.line(surface, outfit_light, pos(-5.4, -16.4), pos(5.4, -16.4), length(1.2))

    if head_style in ("hair", "hat", "wizard", "crown"):
        draw_skin_head(with_hair=True, eyes=not ("blindfold" in extras))
        if head_style in ("hat", "wizard"):
            draw_hat(head_style)
        elif head_style == "crown":
            crown_rect = pygame.Rect(0, 0, length(8.4), length(2.4))
            crown_rect.center = pos(0, -17.4)
            pygame.draw.rect(surface, _GOLD, crown_rect, border_radius=length(0.6))
            pygame.draw.rect(surface, border, crown_rect, length(0.7), border_radius=length(0.6))
            for side, height in ((-1, 3.2), (0, 4.4), (1, 3.2)):
                poly([(side * 3.0 - 1.3, -17.4), (side * 3.0, -17.4 - height),
                      (side * 3.0 + 1.3, -17.4)], _GOLD, 0.7)
    elif head_style == "bald":
        draw_skin_head(with_hair=False, eyes=not ("blindfold" in extras))
    elif head_style == "wrapped":
        draw_skin_head(with_hair=True, eyes=False)
        mask_rect = pygame.Rect(0, 0, length(10.2), length(5.4))
        mask_rect.center = pos(0, -7.6)
        pygame.draw.rect(surface, outfit_dark, mask_rect, border_radius=length(2.2))
        pygame.draw.rect(surface, border, mask_rect, length(0.8), border_radius=length(2.2))
        for offset in (-1.2, 1.2):
            pygame.draw.line(surface, outfit_light, pos(-4.4, -7.8 + offset), pos(4.4, -8.6 + offset),
                             length(0.7))
        draw_eyes(-10.8)
    elif head_style == "helmet":
        helmet_color = mix_color(outfit, metal, 0.18)
        pygame.draw.circle(surface, helmet_color, head_center, length(head_radius))
        pygame.draw.circle(surface, border, head_center, length(head_radius), length(1.0))
        visor_rect = pygame.Rect(0, 0, length(8.4), length(2.2))
        visor_rect.center = pos(0, -11.0)
        pygame.draw.rect(surface, (18, 22, 30), visor_rect, border_radius=length(0.8))
        pygame.draw.line(surface, outfit_light, pos(-3.6, -14.4), pos(0, -16.2), length(1.2))
        pygame.draw.line(surface, outfit_light, pos(0, -16.2), pos(3.6, -14.4), length(1.2))
    elif head_style == "hood":
        hood_color = mix_color(outfit_dark, outfit, 0.25)
        pygame.draw.circle(surface, hood_color, pos(0, -11.8), length(7.4))
        face_rect = pygame.Rect(0, 0, length(8.6), length(8.0))
        face_rect.center = pos(0, -10.2)
        pygame.draw.ellipse(surface, skin, face_rect)
        draw_eyes(-10.5)
        pygame.draw.circle(surface, border, pos(0, -11.8), length(7.4), length(1.0))
        hood_arc = pygame.Rect(0, 0, length(11.2), length(11.2))
        hood_arc.center = pos(0, -11.8)
        pygame.draw.arc(surface, outfit_light, hood_arc, 0.4, 2.74, length(0.8))
    elif head_style in ("mask", "mask_dark"):
        pygame.draw.circle(surface, mask_color, head_center, length(head_radius))
        pygame.draw.circle(surface, border, head_center, length(head_radius), length(1.0))
        if head_style == "mask_dark":
            eye_color = (208, 238, 255)
        else:
            eye_color = (34, 38, 48)
        for side in (-1, 1):
            eye = pos(side * 1.9, -10.8)
            if head_style == "mask":
                pygame.draw.circle(surface, eye_color, eye, length(1.15))
                pygame.draw.circle(surface, (248, 248, 250), pos(side * 1.45, -11.15), length(0.35))
            else:
                pygame.draw.circle(surface, eye_color, eye, length(0.95))
        pygame.draw.line(surface, _darker(mask_color, 0.30), pos(0, -14.4), pos(0, -9.4), length(0.8))
        pygame.draw.line(surface, _darker(mask_color, 0.30), pos(-4.8, -12.2), pos(4.8, -12.2), length(0.7))
    elif head_style == "skull":
        bone = (232, 226, 206)
        pygame.draw.circle(surface, bone, head_center, length(head_radius))
        pygame.draw.circle(surface, border, head_center, length(head_radius), length(1.0))
        for side in (-1, 1):
            eye = pos(side * 1.9, -10.7)
            pygame.draw.circle(surface, (28, 30, 38), eye, length(1.5))
            pygame.draw.circle(surface, (248, 248, 240), pos(side * 1.5, -11.1), length(0.35))
        poly([(-0.9, -9.5), (0.9, -9.5), (0.0, -8.1)], (40, 42, 50), 0)
        for offset in (-0.8, 0.0, 0.8):
            pygame.draw.line(surface, (100, 94, 82), pos(offset, -7.2), pos(offset, -6.1), length(0.6))

    # ---- 头部附加件 ----
    if "horns" in extras:
        horn_color = mix_color(shade_color(outfit, 0.45), (20, 18, 28), 0.35)
        for side in (-1, 1):
            poly([(side * 4.4, -15.0), (side * 8.0, -20.2), (side * 5.7, -13.6)], horn_color, 0.8)
    if "antlers" in extras:
        antler_color = (138, 102, 66)
        for side in (-1, 1):
            main = [pos(side * 3.0, -15.4), pos(side * 5.0, -18.8), pos(side * 6.6, -21.8)]
            pygame.draw.lines(surface, border, False, main, length(2.2))
            pygame.draw.lines(surface, antler_color, False, main, length(1.1))
            branch = [pos(side * 5.0, -18.8), pos(side * 8.0, -19.6)]
            pygame.draw.lines(surface, border, False, branch, length(1.8))
            pygame.draw.lines(surface, antler_color, False, branch, length(0.9))
    if "ears" in extras:
        ear_color = mix_color(outfit, white, 0.32)
        for side in (-1, 1):
            poly([(side * 3.4, -14.8), (side * 7.0, -21.0), (side * 6.2, -14.4)], ear_color, 0.8)
            poly([(side * 4.2, -15.2), (side * 6.2, -19.0), (side * 5.6, -15.2)],
                 mix_color(outfit, (255, 170, 190), 0.55), 0)
    if "pointed_ears" in extras:
        for side in (-1, 1):
            poly([(side * 5.0, -11.6), (side * 7.1, -10.9), (side * 5.0, -9.9)], skin, 0.7)
    if "headband" in extras:
        band_rect = pygame.Rect(0, 0, length(11.6), length(1.6))
        band_rect.center = pos(0, -12.9)
        band_color = mix_color(outfit_light, _GOLD, 0.20)
        pygame.draw.rect(surface, band_color, band_rect, border_radius=length(0.5))
        pygame.draw.rect(surface, border, band_rect, length(0.7), border_radius=length(0.5))
    if "plume" in extras:
        plume_color = (248, 248, 250)
        poly([(1.2, -16.6), (4.4, -21.8), (6.6, -20.4), (4.4, -15.8)], plume_color, 0.8)
        poly([(2.2, -16.6), (3.6, -20.4), (4.8, -19.2), (3.4, -16.0)], plume_color, 0.6)
    if "goggles" in extras:
        pygame.draw.line(surface, (26, 30, 40), pos(-5.2, -14.0), pos(5.2, -14.0), length(1.1))
        for side in (-1, 1):
            lens = pos(side * 2.2, -14.2)
            pygame.draw.circle(surface, (176, 232, 255), lens, length(1.9))
            pygame.draw.circle(surface, border, lens, length(1.9), length(0.8))
            pygame.draw.circle(surface, white, pos(side * 2.2 - 0.6, -14.8), length(0.45))
    if "monocle" in extras:
        lens = pos(2.3, -10.8)
        pygame.draw.circle(surface, (206, 236, 255), lens, length(2.5))
        pygame.draw.circle(surface, _GOLD, lens, length(2.5), length(0.9))
        pygame.draw.line(surface, _GOLD, pos(4.2, -9.2), pos(6.2, -2.2), length(0.6))
    if "eyepatch" in extras:
        pygame.draw.line(surface, (22, 24, 30), pos(-5.0, -12.0), pos(5.8, -9.4), length(1.1))
        pygame.draw.circle(surface, (22, 24, 30), pos(-1.9, -10.8), length(2.1))
        pygame.draw.circle(surface, border, pos(-1.9, -10.8), length(2.1), length(0.6))
    if "blindfold" in extras:
        blind_color = mix_color(outfit_light, (240, 236, 222), 0.55)
        blind_rect = pygame.Rect(0, 0, length(12.0), length(3.6))
        blind_rect.center = pos(0, -10.9)
        pygame.draw.rect(surface, blind_color, blind_rect, border_radius=length(1.2))
        pygame.draw.rect(surface, border, blind_rect, length(0.8), border_radius=length(1.2))
        pygame.draw.line(surface, _GOLD, pos(-4.6, -10.9), pos(4.6, -10.9), length(0.7))
    if "facepaint" in extras:
        paint_color = mix_color(outfit, (228, 58, 72), 0.42)
        for side in (-1, 1):
            pygame.draw.line(surface, paint_color, pos(side * 3.2, -9.2),
                             pos(side * 4.8, -7.8), length(1.1))
            pygame.draw.line(surface, paint_color, pos(side * 2.7, -8.4),
                             pos(side * 4.0, -7.2), length(0.9))
    if "beak" in extras:
        poly([(-1.7, -11.0), (1.7, -11.0), (0.4, -4.6)], mask_color, 0.9)
        pygame.draw.line(surface, _darker(mask_color, 0.25), pos(0, -9.7), pos(0.2, -6.0), length(0.6))
    if "antennas" in extras:
        for side in (-1, 1):
            points = [pos(side * 1.8, -16.6), pos(side * 2.8, -19.2), pos(side * 4.4, -21.4)]
            pygame.draw.lines(surface, border, False, points, length(2.0))
            pygame.draw.lines(surface, outfit_light, False, points, length(1.0))
            tip = pos(side * 4.8, -21.8)
            pygame.draw.circle(surface, outfit_light, tip, length(1.2))
            pygame.draw.circle(surface, border, tip, length(1.2), length(0.6))

    if mirror_variant is not None:
        shard_colors = _TWIN_WHITE_SHARDS if mirror_variant == "white" else _TWIN_BLACK_SHARDS
        shard_specs = (
            (-15.0, -16.0, 2.0), (14.6, -11.8, 1.8), (-12.2, -5.0, 1.3),
            (13.8, 2.0, 1.5), (4.0, -22.0, 1.7), (-19.0, 2.5, 1.2),
            (18.5, -21.0, 1.2), (-8.0, 19.0, 1.1),
        )
        for index, (sx, sy, size) in enumerate(shard_specs):
            points = [pos(sx, sy - size), pos(sx + size * 0.65, sy),
                      pos(sx, sy + size), pos(sx - size * 0.65, sy)]
            pygame.draw.polygon(surface, shard_colors[index % len(shard_colors)], points)
            pygame.draw.polygon(surface, border, points, length(0.5))
        # 额前形态徽记：白镜为金色菱形，黑镜为紫色月牙。
        gem_y = -17.2
        if mirror_variant == "white":
            gem_color = (255, 226, 150)
            gem = [pos(0, gem_y - 1.8), pos(1.2, gem_y), pos(0, gem_y + 1.8), pos(-1.2, gem_y)]
            pygame.draw.polygon(surface, gem_color, gem)
            pygame.draw.polygon(surface, border, gem, length(0.5))
        else:
            gem_color = (154, 112, 238)
            gem = [pos(-1.8, gem_y - 0.4), pos(0.3, gem_y - 1.8), pos(2.0, gem_y),
                   pos(0.3, gem_y + 1.8), pos(-1.8, gem_y + 0.6)]
            pygame.draw.polygon(surface, gem_color, gem)
            pygame.draw.polygon(surface, border, gem, length(0.5))

    native_size = int(round(_BASE_HALF_UNITS * 2 * unit))
    base = pygame.transform.smoothscale(surface, (native_size, native_size))
    if pygame.display.get_surface() is not None:
        base = base.convert_alpha()
    return base


# ---------------------------------------------------------------------------
# 手部 / 武器
# ---------------------------------------------------------------------------
def _make_weapon(weapon, color, radius, skin):
    unit = radius / float(CHARACTER_RADIUS)
    scale = unit * _SUPERSAMPLE
    size = int(round(_WEAPON_HALF_UNITS * 2 * scale))
    surface = pygame.Surface((size, size), pygame.SRCALPHA)
    center = size / 2.0

    def pos(x, y):
        return (int(round(center + x * scale)), int(round(center + y * scale)))

    def length(value):
        return _px(value, scale)

    border = _BORDER
    white = (255, 255, 255)
    outfit = tuple(color[:3])
    outfit_light = mix_color(outfit, white, 0.35)
    outfit_dark = mix_color(shade_color(outfit, 0.62), (16, 20, 28), 0.16)
    steel = _STEEL
    steel_edge = _STEEL_EDGE
    gold = _GOLD
    wood = _WOOD
    wood_dark = _WOOD_DARK
    dark = _DARK

    def poly(points, fill, width=0.9):
        pts = [pos(x, y) for x, y in points]
        pygame.draw.polygon(surface, fill, pts)
        if width:
            pygame.draw.polygon(surface, border, pts, length(width))

    def draw_arm():
        pygame.draw.line(surface, border, pos(0, 0), pos(7.2, 1.0), length(4.6))
        pygame.draw.line(surface, outfit, pos(0, 0), pos(7.2, 1.0), length(2.8))

    def draw_hand():
        hand = pos(8.0, 1.0)
        pygame.draw.circle(surface, skin, hand, length(2.1))
        pygame.draw.circle(surface, border, hand, length(2.1), length(0.9))

    if weapon == "fists":
        draw_arm()
        hand = pos(7.7, 1.0)
        pygame.draw.circle(surface, skin, hand, length(2.9))
        pygame.draw.circle(surface, border, hand, length(2.9), length(0.9))
        fist_arc = pygame.Rect(0, 0, length(5.0), length(5.0))
        fist_arc.center = hand
        pygame.draw.arc(surface, mix_color(skin, (120, 100, 80), 0.35), fist_arc, 0.3, 2.2, length(0.7))
        # 护手缠带
        pygame.draw.line(surface, outfit_light, pos(5.6, -0.6), pos(6.6, 2.6), length(1.0))
        return _finish(surface, unit)

    draw_arm()

    if weapon in ("sword", "greatsword", "katana", "dagger"):
        if weapon == "dagger":
            blade = [(11.7, 0.2), (18.0, -0.2), (23.0, -0.9), (25.5, 1.0), (22.6, 3.0), (18.0, 2.3), (11.7, 1.9)]
            guard_x = 11.6
        elif weapon == "katana":
            blade = [(12.2, 0.2), (18.0, -0.1), (25.0, -1.2), (33.0, -1.8), (34.6, -0.8),
                     (26.0, 0.9), (18.0, 1.7), (12.2, 1.9)]
            guard_x = 12.0
        elif weapon == "greatsword":
            blade = [(12.2, -1.4), (27.0, -1.7), (34.0, 1.0), (27.0, 3.7), (12.2, 3.4)]
            guard_x = 12.0
        else:
            blade = [(12.2, -0.9), (26.0, -1.1), (29.2, 1.0), (26.0, 3.1), (12.2, 3.0)]
            guard_x = 12.0
        poly(blade, steel, 0.8)
        poly([(12.4, 0.0), (blade[2][0] - 3.0, 0.4), (blade[2][0] - 3.0, 1.6), (12.4, 2.0)], steel_edge, 0)
        pygame.draw.line(surface, (250, 252, 255), pos(13.5, 0.35), pos(blade[2][0] - 3.5, 0.4), length(0.7))
        # 剑柄
        pygame.draw.line(surface, (86, 62, 40), pos(6.5, 1.0), pos(guard_x, 1.0), length(2.2))
        if weapon == "katana":
            for offset in (-2.0, 0.0, 2.0):
                pygame.draw.line(surface, (210, 200, 170), pos(8.0 + offset, -0.2), pos(8.6 + offset, 2.2),
                                 length(0.6))
        pygame.draw.circle(surface, gold, pos(6.1, 1.0), length(1.4))
        pygame.draw.circle(surface, border, pos(6.1, 1.0), length(1.4), length(0.7))
        # 护手
        guard_half = 4.6 if weapon in ("greatsword", "katana") else 3.6
        if weapon == "katana":
            guard_half = 3.0
        pygame.draw.line(surface, border, pos(guard_x, 1.0 - guard_half), pos(guard_x, 1.0 + guard_half), length(3.4))
        pygame.draw.line(surface, gold, pos(guard_x, 1.0 - guard_half), pos(guard_x, 1.0 + guard_half), length(2.2))
    elif weapon == "axe":
        pygame.draw.line(surface, wood, pos(1.0, 1.0), pos(33.0, 1.0), length(2.6))
        pygame.draw.line(surface, border, pos(1.0, 1.0), pos(33.0, 1.0), length(3.8))
        pygame.draw.line(surface, wood, pos(1.0, 1.0), pos(33.0, 1.0), length(2.2))
        poly([(24.0, -1.6), (33.0, -9.0), (36.0, -2.0), (30.5, 1.0)], steel, 0.8)
        poly([(24.0, 3.6), (33.0, 11.0), (36.0, 4.0), (30.5, 1.0)], steel, 0.8)
        pygame.draw.line(surface, steel_edge, pos(27.0, -2.0), pos(33.0, -7.6), length(0.8))
        pygame.draw.line(surface, steel_edge, pos(27.0, 4.0), pos(33.0, 9.6), length(0.8))
    elif weapon == "hammer":
        pygame.draw.line(surface, border, pos(1.0, 1.0), pos(28.0, 1.0), length(3.8))
        pygame.draw.line(surface, wood, pos(1.0, 1.0), pos(28.0, 1.0), length(2.2))
        head_rect = pygame.Rect(0, 0, length(8.0), length(12.0))
        head_rect.center = pos(30.0, 1.0)
        pygame.draw.rect(surface, steel, head_rect, border_radius=length(1.4))
        pygame.draw.rect(surface, border, head_rect, length(0.9), border_radius=length(1.4))
        pygame.draw.line(surface, steel_edge, pos(30.0, -4.4), pos(30.0, 6.4), length(0.8))
        pygame.draw.rect(surface, gold, pygame.Rect(pos(26.4, -1.4), (length(0.9), length(4.8))))
    elif weapon == "staff":
        glow = pos(32.5, 1.0)
        pygame.draw.circle(surface, (*outfit_light, 85), glow, length(7.0))
        pygame.draw.line(surface, border, pos(-3.0, 1.0), pos(29.0, 1.0), length(3.4))
        pygame.draw.line(surface, wood, pos(-3.0, 1.0), pos(29.0, 1.0), length(2.0))
        pygame.draw.line(surface, gold, pos(8.5, 1.0), pos(9.5, 1.0), length(2.4))
        pygame.draw.line(surface, gold, pos(22.0, 1.0), pos(23.0, 1.0), length(2.4))
        pygame.draw.circle(surface, outfit_light, glow, length(4.0))
        pygame.draw.circle(surface, border, glow, length(4.0), length(0.9))
        pygame.draw.circle(surface, white, pos(31.6, 0.0), length(1.1))
    elif weapon == "spear":
        pygame.draw.line(surface, border, pos(-3.0, 1.0), pos(33.0, 1.0), length(3.2))
        pygame.draw.line(surface, wood, pos(-3.0, 1.0), pos(33.0, 1.0), length(1.9))
        poly([(29.5, -1.5), (38.0, 1.0), (29.5, 3.5)], steel, 0.8)
        pygame.draw.line(surface, outfit_light, pos(28.0, -1.2), pos(28.0, 3.2), length(1.4))
    elif weapon == "scythe":
        pygame.draw.line(surface, border, pos(0.0, 1.2), pos(29.0, 1.2), length(3.2))
        pygame.draw.line(surface, wood_dark, pos(0.0, 1.2), pos(29.0, 1.2), length(1.9))
        poly([(28.0, 0.0), (32.0, -5.0), (30.0, -10.0), (23.0, -11.5),
              (28.0, -7.5), (30.0, -3.0), (27.0, 2.2)], steel, 0.8)
        pygame.draw.line(surface, steel_edge, pos(28.5, -1.2), pos(30.5, -5.6), length(0.8))
    elif weapon == "bow":
        arc_points = []
        for index in range(17):
            angle = math.radians(-82.0 + index * 164.0 / 16.0)
            arc_points.append(pos(10.5 + 5.0 * math.cos(angle), 1.0 + 15.0 * math.sin(angle)))
        pygame.draw.lines(surface, border, False, arc_points, length(3.2))
        pygame.draw.lines(surface, wood, False, arc_points, length(1.8))
        string_top = pos(10.5 + 5.0 * math.cos(math.radians(-82)), 1.0 + 15.0 * math.sin(math.radians(-82)))
        string_bottom = pos(10.5 + 5.0 * math.cos(math.radians(82)), 1.0 + 15.0 * math.sin(math.radians(82)))
        pygame.draw.line(surface, (232, 234, 240), string_top, string_bottom, length(0.8))
        pygame.draw.line(surface, border, pos(5.0, 1.0), pos(25.0, 1.0), length(2.4))
        pygame.draw.line(surface, steel, pos(5.0, 1.0), pos(24.0, 1.0), length(1.2))
        poly([(24.0, -1.4), (29.0, 1.0), (24.0, 3.4)], outfit_light, 0.7)
    elif weapon in ("rifle", "shotgun", "pistol", "cannon"):
        stock = [(0.0, 0.4), (8.0, -1.5), (8.6, 3.6), (2.6, 4.2), (-1.0, 2.6)]
        poly(stock, wood_dark, 0.9)
        body_rect = pygame.Rect(0, 0, length(7.0), length(5.2))
        body_rect.center = pos(9.0, 1.0)
        pygame.draw.rect(surface, dark, body_rect, border_radius=length(1.0))
        pygame.draw.rect(surface, border, body_rect, length(0.8), border_radius=length(1.0))
        if weapon == "pistol":
            pygame.draw.line(surface, border, pos(12.4, 0.8), pos(25.0, 0.8), length(2.8))
            pygame.draw.line(surface, steel, pos(12.4, 0.8), pos(24.6, 0.8), length(1.6))
            grip = [(7.6, 3.2), (12.2, 3.2), (13.0, 8.0), (9.2, 8.2), (6.2, 4.4)]
            poly(grip, wood_dark, 0.8)
            pygame.draw.line(surface, gold, pos(13.0, 0.8), pos(14.6, 0.8), length(2.2))
        elif weapon == "shotgun":
            for yy in (-0.6, 2.6):
                pygame.draw.line(surface, border, pos(12.0, yy), pos(36.0, yy), length(2.7))
                pygame.draw.line(surface, steel, pos(12.0, yy), pos(35.6, yy), length(1.5))
            pump_rect = pygame.Rect(0, 0, length(7.0), length(4.2))
            pump_rect.center = pos(20.0, 1.0)
            pygame.draw.rect(surface, wood, pump_rect, border_radius=length(1.2))
            pygame.draw.rect(surface, border, pump_rect, length(0.8), border_radius=length(1.2))
        elif weapon == "cannon":
            barrel = pygame.Rect(0, 0, length(28.0), length(8.0))
            barrel.center = pos(17.0, 1.0)
            pygame.draw.rect(surface, dark, barrel, border_radius=length(2.0))
            pygame.draw.rect(surface, border, barrel, length(1.0), border_radius=length(2.0))
            muzzle = pygame.Rect(0, 0, length(3.6), length(10.0))
            muzzle.center = pos(30.0, 1.0)
            pygame.draw.rect(surface, steel_edge, muzzle, border_radius=length(1.2))
            pygame.draw.rect(surface, border, muzzle, length(0.9), border_radius=length(1.2))
            pygame.draw.circle(surface, (18, 20, 26), pos(30.5, 1.0), length(2.6))
            pygame.draw.line(surface, gold, pos(6.0, -2.0), pos(6.0, 4.0), length(1.0))
        else:
            pygame.draw.line(surface, border, pos(12.0, 0.8), pos(35.0, 0.8), length(2.8))
            pygame.draw.line(surface, steel, pos(12.0, 0.8), pos(34.6, 0.8), length(1.6))
            scope_rect = pygame.Rect(0, 0, length(8.0), length(2.4))
            scope_rect.center = pos(12.0, -2.4)
            pygame.draw.rect(surface, steel_edge, scope_rect, border_radius=length(1.0))
            pygame.draw.rect(surface, border, scope_rect, length(0.7), border_radius=length(1.0))
            fore = pygame.Rect(0, 0, length(6.0), length(3.2))
            fore.center = pos(21.0, 2.8)
            pygame.draw.rect(surface, wood, fore, border_radius=length(1.0))
            pygame.draw.rect(surface, border, fore, length(0.7), border_radius=length(1.0))
    elif weapon == "fan":
        pivot = pos(8.0, 1.0)
        radius_outer = 15.0
        radius_inner = 3.2
        points = []
        for index in range(11):
            angle = math.radians(-62.0 + index * 124.0 / 10.0)
            points.append((8.0 + radius_outer * math.cos(angle), 1.0 + radius_outer * math.sin(angle)))
        inner_points = []
        for index in range(10, -1, -1):
            angle = math.radians(-62.0 + index * 124.0 / 10.0)
            inner_points.append((8.0 + radius_inner * math.cos(angle), 1.0 + radius_inner * math.sin(angle)))
        poly(points + inner_points, outfit_light, 0.9)
        for index in range(11):
            angle = math.radians(-62.0 + index * 124.0 / 10.0)
            end = (8.0 + radius_outer * math.cos(angle), 1.0 + radius_outer * math.sin(angle))
            start = (8.0 + radius_inner * math.cos(angle), 1.0 + radius_inner * math.sin(angle))
            pygame.draw.line(surface, mix_color(outfit_dark, white, 0.25), pos(*start), pos(*end), length(0.7))
        pygame.draw.line(surface, gold, pos(5.2, 1.0), pos(8.4, 1.0), length(2.2))
    elif weapon == "book":
        cover = pygame.Rect(0, 0, length(12.5), length(12.0))
        cover.center = pos(14.0, 1.0)
        pygame.draw.rect(surface, outfit, cover, border_radius=length(1.2))
        pages = cover.inflate(-length(2.4), -length(2.4))
        pygame.draw.rect(surface, (242, 238, 222), pages, border_radius=length(0.8))
        pygame.draw.rect(surface, border, cover, length(0.9), border_radius=length(1.2))
        pygame.draw.line(surface, outfit_light, pos(10.0, -4.4), pos(10.0, 6.4), length(0.8))
        pygame.draw.line(surface, steel_edge, pos(12.0, -2.6), pos(18.0, -2.6), length(0.6))
        pygame.draw.line(surface, steel_edge, pos(12.0, -0.8), pos(18.0, -0.8), length(0.6))
    elif weapon == "lute":
        body_rect = pygame.Rect(0, 0, length(12.0), length(15.0))
        body_rect.center = pos(14.0, 2.0)
        pygame.draw.ellipse(surface, mix_color(outfit, wood, 0.55), body_rect)
        pygame.draw.ellipse(surface, border, body_rect, length(0.9))
        pygame.draw.circle(surface, (42, 30, 24), pos(14.0, 2.4), length(2.8))
        pygame.draw.line(surface, border, pos(18.0, -2.6), pos(31.0, -7.0), length(3.0))
        pygame.draw.line(surface, wood_dark, pos(18.0, -2.6), pos(31.0, -7.0), length(1.6))
        for offset in (-0.8, 0.0, 0.8):
            pygame.draw.line(surface, (230, 224, 200), pos(14.0 + offset, 1.0), pos(30.0 + offset, -5.6),
                             length(0.35))
    elif weapon == "tuning_fork":
        glow = pos(30.0, 1.0)
        pygame.draw.circle(surface, (*outfit_light, 70), glow, length(8.0))
        pygame.draw.line(surface, border, pos(3.0, 1.0), pos(21.0, 1.0), length(3.0))
        pygame.draw.line(surface, wood_dark, pos(3.0, 1.0), pos(21.0, 1.0), length(1.6))
        for yy, end_y in ((-2.6, -2.6), (4.6, 4.6)):
            pts = [pos(20.0, 1.0), pos(21.0, end_y), pos(33.0, end_y)]
            pygame.draw.lines(surface, border, False, pts, length(3.0))
            pygame.draw.lines(surface, steel, False, pts, length(1.6))
        pygame.draw.line(surface, outfit_light, pos(30.0, -2.6), pos(30.0, 4.6), length(1.0))
    elif weapon == "baton":
        pygame.draw.line(surface, border, pos(3.0, 1.0), pos(27.0, 1.0), length(3.2))
        pygame.draw.line(surface, (246, 246, 250), pos(3.0, 1.0), pos(26.6, 1.0), length(1.8))
        pygame.draw.circle(surface, gold, pos(5.0, 1.0), length(1.4))
        pygame.draw.circle(surface, gold, pos(26.6, 1.0), length(1.4))
    elif weapon == "bell":
        handle = [pos(4.0, 1.0), pos(11.0, 1.0)]
        pygame.draw.lines(surface, border, False, handle, length(2.8))
        pygame.draw.lines(surface, gold, False, handle, length(1.6))
        poly([(11.0, -2.0), (16.0, -2.0), (19.0, 5.5), (8.0, 5.5)], gold, 0.9)
        pygame.draw.ellipse(surface, gold, pygame.Rect(pos(8.0, 4.0), (length(11.0), length(3.4))))
        pygame.draw.circle(surface, (60, 50, 36), pos(13.5, 8.4), length(1.2))
        pygame.draw.line(surface, white, pos(11.6, -1.0), pos(13.4, -1.0), length(0.7))
        for radius in (7.2, 9.0):
            bell_arc = pygame.Rect(0, 0, length(radius * 2), length(radius * 2))
            bell_arc.center = pos(13.5, 2.0)
            pygame.draw.arc(surface, (*gold, 140), bell_arc, 0.4, 1.7, length(0.6))
    elif weapon == "lantern":
        glow = pos(16.0, 2.0)
        pygame.draw.circle(surface, (*gold, 80), glow, length(10.0))
        pygame.draw.lines(surface, border, False, [pos(4.0, 1.0), pos(11.0, 1.0), pos(15.0, -3.0)],
                          length(2.8))
        pygame.draw.lines(surface, gold, False, [pos(4.0, 1.0), pos(11.0, 1.0), pos(15.0, -3.0)],
                          length(1.4))
        body_rect = pygame.Rect(0, 0, length(8.5), length(11.5))
        body_rect.center = pos(16.0, 2.0)
        pygame.draw.rect(surface, (255, 224, 150), body_rect, border_radius=length(2.2))
        pygame.draw.rect(surface, gold, body_rect, length(1.1), border_radius=length(2.2))
        pygame.draw.line(surface, gold, pos(12.0, -3.4), pos(20.0, -3.4), length(1.4))
        pygame.draw.line(surface, gold, pos(12.0, 7.4), pos(20.0, 7.4), length(1.4))
        pygame.draw.line(surface, white, pos(16.0, -2.4), pos(16.0, 6.6), length(0.7))
    elif weapon == "orb":
        center_orb = pos(16.0, 1.0)
        orb_color = mix_color(outfit_light, white, 0.15)
        pygame.draw.circle(surface, (*orb_color, 75), center_orb, length(8.0))
        pygame.draw.circle(surface, orb_color, center_orb, length(4.8))
        pygame.draw.circle(surface, border, center_orb, length(4.8), length(0.9))
        pygame.draw.circle(surface, white, pos(14.4, -0.5), length(1.3))
        pygame.draw.circle(surface, white, pos(17.2, 2.4), length(0.6))
    elif weapon == "bomb":
        sphere = pos(14.0, 1.4)
        pygame.draw.circle(surface, (46, 46, 54), sphere, length(5.0))
        pygame.draw.circle(surface, border, sphere, length(5.0), length(0.9))
        pygame.draw.circle(surface, (120, 120, 134), pos(12.2, -0.4), length(1.2))
        fuse = [pos(14.0, -3.6), pos(16.2, -5.4), pos(18.0, -6.2)]
        pygame.draw.lines(surface, (204, 176, 120), False, fuse, length(1.4))
        for angle in (0, 60, 120, 180, 240, 300):
            spark = pos(18.0 + 1.5 * math.cos(math.radians(angle)),
                        -6.2 + 1.5 * math.sin(math.radians(angle)))
            pygame.draw.line(surface, (255, 180, 80), pos(18.0, -6.2), spark, length(1.0))
        pygame.draw.circle(surface, (255, 238, 160), pos(18.0, -6.2), length(1.0))
    elif weapon == "syringe":
        plunger = pygame.Rect(0, 0, length(7.5), length(2.0))
        plunger.center = pos(5.0, 1.0)
        pygame.draw.rect(surface, steel_edge, plunger, border_radius=length(0.8))
        barrel = pygame.Rect(0, 0, length(13.0), length(5.6))
        barrel.center = pos(15.0, 1.0)
        pygame.draw.rect(surface, (230, 240, 248), barrel, border_radius=length(1.2))
        liquid = pygame.Rect(0, 0, length(7.5), length(3.6))
        liquid.center = pos(14.0, 1.0)
        pygame.draw.rect(surface, mix_color(outfit, (120, 255, 170), 0.55), liquid, border_radius=length(0.8))
        pygame.draw.rect(surface, border, barrel, length(0.9), border_radius=length(1.2))
        for offset in (11.5, 14.2, 16.9, 19.6):
            pygame.draw.line(surface, steel_edge, pos(offset, -1.2), pos(offset, 3.2), length(0.4))
        pygame.draw.line(surface, border, pos(21.5, 1.0), pos(31.0, 1.0), length(2.6))
        pygame.draw.line(surface, steel, pos(21.5, 1.0), pos(30.6, 1.0), length(1.1))
    elif weapon == "shovel":
        pygame.draw.line(surface, border, pos(0.0, 1.0), pos(27.0, 1.0), length(3.2))
        pygame.draw.line(surface, wood, pos(0.0, 1.0), pos(27.0, 1.0), length(1.8))
        spade = [(22.0, -4.6), (29.0, -3.0), (35.0, 1.0), (30.0, 5.6), (23.0, 6.0), (20.0, 2.0)]
        poly(spade, steel, 0.9)
        pygame.draw.line(surface, steel_edge, pos(24.0, 0.0), pos(31.0, 1.2), length(0.7))
    elif weapon == "umbrella":
        canopy = [(10.0, 1.0), (14.0, -8.0), (24.0, -13.0), (34.0, -10.0), (38.0, 1.0)]
        poly(canopy, outfit, 0.9)
        for index in range(5):
            x = 14.0 + index * 5.0
            pygame.draw.line(surface, outfit_light, pos(24.0, -13.0), pos(x, 0.0), length(0.7))
        pygame.draw.line(surface, border, pos(0.0, 1.0), pos(29.0, 1.0), length(2.6))
        pygame.draw.line(surface, wood_dark, pos(0.0, 1.0), pos(28.5, 1.0), length(1.4))
        handle_arc = pygame.Rect(0, 0, length(5.0), length(7.0))
        handle_arc.center = pos(3.0, 3.0)
        pygame.draw.arc(surface, gold, handle_arc, 0.0, 3.14, length(1.2))
    elif weapon == "wrench":
        handle = [pos(2.0, 1.0), pos(29.0, 1.0)]
        pygame.draw.lines(surface, border, False, handle, length(4.0))
        pygame.draw.lines(surface, steel, False, handle, length(2.2))
        jaw = [(27.0, -3.6), (33.0, -4.0), (35.0, -1.0), (31.0, -0.6), (31.0, 2.6), (35.0, 3.0),
               (33.0, 6.0), (27.0, 5.6)]
        poly(jaw, steel, 0.9)
        pygame.draw.circle(surface, (36, 40, 50), pos(29.0, 1.0), length(1.2))
    elif weapon == "flag":
        pygame.draw.line(surface, border, pos(0.0, 1.0), pos(36.0, 1.0), length(3.2))
        pygame.draw.line(surface, wood_dark, pos(0.0, 1.0), pos(35.4, 1.0), length(1.7))
        cloth = [(12.0, -10.4), (31.0, -12.0), (35.0, -4.0), (31.0, 5.0), (12.0, 3.4)]
        poly(cloth, outfit_light, 0.9)
        for x in (17.0, 22.0, 27.0):
            pygame.draw.line(surface, outfit, pos(x, -10.2 + (x - 12.0) * 0.08),
                             pos(x, 3.0 + (x - 12.0) * 0.07), length(0.7))
    elif weapon == "brush":
        pygame.draw.line(surface, border, pos(0.0, 1.0), pos(26.0, 1.0), length(3.0))
        pygame.draw.line(surface, wood_dark, pos(0.0, 1.0), pos(26.0, 1.0), length(1.6))
        pygame.draw.line(surface, gold, pos(24.0, 1.0), pos(25.2, 1.0), length(2.2))
        tip = [(26.0, -1.6), (32.0, -3.2), (37.0, 1.0), (32.0, 5.2), (26.0, 3.4)]
        poly(tip, outfit_dark, 0.8)
        pygame.draw.line(surface, outfit_light, pos(28.0, -0.2), pos(35.0, 1.0), length(0.8))
    elif weapon == "mirror":
        disc = pos(18.0, 1.0)
        pygame.draw.circle(surface, outfit, disc, length(9.0))
        # 镜面玻璃跟随形态配色：白镜明亮，黑镜是暗玻璃；双持时一明一暗。
        glass = mix_color(outfit, (226, 236, 250), 0.32)
        pygame.draw.circle(surface, glass, disc, length(7.4))
        pygame.draw.circle(surface, border, disc, length(9.0), length(1.0))
        disc_arc = pygame.Rect(0, 0, length(14.0), length(14.0))
        disc_arc.center = disc
        pygame.draw.arc(surface, white, disc_arc, 1.2, 2.8, length(1.0))
        pygame.draw.circle(surface, white, pos(15.0, -2.6), length(1.0))
    elif weapon == "telescope":
        tube = [(2.0, 0.0), (34.0, -2.4), (34.0, 4.8), (2.0, 2.4)]
        poly(tube, gold, 0.9)
        pygame.draw.ellipse(surface, (176, 230, 255), pygame.Rect(pos(31.0, -2.4), (length(4.2), length(7.2))))
        pygame.draw.ellipse(surface, border, pygame.Rect(pos(31.0, -2.4), (length(4.2), length(7.2))),
                            length(0.8))
        pygame.draw.line(surface, steel_edge, pos(12.0, 0.0), pos(12.0, 2.8), length(1.6))
        pygame.draw.line(surface, steel_edge, pos(23.0, -0.8), pos(23.0, 3.8), length(1.6))
        pygame.draw.circle(surface, white, pos(14.0, -1.0), length(0.7))
    elif weapon == "shuriken":
        center_star = pos(8.0, 1.0)
        points = []
        for index in range(8):
            angle = math.radians(index * 45.0)
            radius_star = 6.6 if index % 2 == 0 else 2.4
            points.append((8.0 + radius_star * math.cos(angle), 1.0 + radius_star * math.sin(angle)))
        poly(points, steel, 0.9)
        pygame.draw.circle(surface, dark, center_star, length(1.4))
        pygame.draw.circle(surface, border, center_star, length(1.4), length(0.5))
    elif weapon == "shield":
        shield_points = [(-6.0, -8.0), (6.0, -8.0), (7.0, 2.0), (0.0, 10.0), (-7.0, 2.0)]
        polygon = [pos(18.0 + px, 1.0 + py) for px, py in shield_points]
        shield_color = mix_color(outfit, (236, 242, 255), 0.62)
        pygame.draw.polygon(surface, shield_color, polygon)
        inner = [pos(18.0 + px * 0.7, 1.0 + py * 0.7) for px, py in shield_points]
        pygame.draw.polygon(surface, _darker(shield_color, 0.25), inner)
        pygame.draw.polygon(surface, border, polygon, length(1.0))
        emblem = pygame.Rect(0, 0, length(3.0), length(3.0))
        emblem.center = pos(18.0, 1.0)
        pygame.draw.rect(surface, outfit, emblem, border_radius=length(0.5))
    elif weapon == "red_cloth":
        # 红布：从右手向身前飘展的布帛，金边与深色褶皱
        cloth_red = (198, 52, 64)
        cloth_light = (238, 96, 104)
        cloth_dark = (132, 28, 42)
        cloth_gold = (228, 186, 96)
        poly([
            (6.8, -1.8), (12.0, -6.0), (18.5, -6.6), (24.0, -3.6), (31.0, -4.8),
            (34.0, -0.6), (29.0, 2.4), (25.0, 5.4), (19.5, 3.8), (15.0, 6.4),
            (10.0, 3.8), (7.2, 1.8),
        ], cloth_red, 0.9)
        poly([
            (10.0, -2.0), (14.0, -4.8), (20.0, -4.8), (24.5, -2.4),
            (20.0, -1.0), (15.0, 0.8), (11.0, 0.2),
        ], cloth_light, 0)
        pygame.draw.line(surface, cloth_dark, pos(9.5, 2.0), pos(17.0, 2.4), length(1.3))
        pygame.draw.line(surface, cloth_dark, pos(18.0, 3.4), pos(25.0, 1.4), length(1.1))
        pygame.draw.line(surface, cloth_dark, pos(23.0, -3.2), pos(30.5, -2.6), length(1.0))
        pygame.draw.lines(
            surface, cloth_gold, False,
            [pos(31.0, -4.8), pos(34.0, -0.6), pos(29.0, 2.4), pos(25.0, 5.4)],
            length(1.0),
        )
        poly([(6.6, -2.2), (10.0, -1.8), (9.6, 3.0), (6.4, 2.6)], cloth_dark, 0.6)
        pygame.draw.line(surface, cloth_gold, pos(7.2, 0.2), pos(9.4, 0.4), length(0.8))
    elif weapon == "needle":
        # 长针：银亮细针、针眼与穿过针眼的红线
        needle_light = (244, 248, 252)
        needle_steel = (176, 194, 214)
        needle_edge = (92, 112, 140)
        pygame.draw.line(surface, needle_edge, pos(6.2, 1.2), pos(35.0, 1.2), length(2.2))
        pygame.draw.line(surface, needle_steel, pos(6.6, 1.0), pos(35.0, 1.0), length(1.4))
        pygame.draw.line(surface, needle_light, pos(8.0, 0.4), pos(32.0, 0.4), length(0.6))
        poly([(34.0, 0.2), (38.6, 1.0), (34.0, 1.8)], needle_light, 0.4)
        pygame.draw.circle(surface, dark, pos(7.4, 1.0), length(1.15))
        pygame.draw.circle(surface, needle_light, pos(7.4, 1.0), length(1.15), length(0.45))
        pygame.draw.lines(
            surface, (198, 54, 66), False,
            [pos(7.2, 1.0), pos(4.0, 3.0), pos(2.0, 7.0)], length(0.8),
        )
    elif weapon == "claws":
        for offset in (-1.6, 1.0, 3.6):
            poly([(8.2, offset), (17.0, offset - 0.4), (14.5, offset + 1.4)], steel, 0.7)

    draw_hand()
    return _finish(surface, unit)


def _finish(surface, unit):
    native_size = int(round(_WEAPON_HALF_UNITS * 2 * unit))
    native = pygame.transform.smoothscale(surface, (native_size, native_size))
    if pygame.display.get_surface() is not None:
        native = native.convert_alpha()
    return native


# ---------------------------------------------------------------------------
# 缓存与入口
# ---------------------------------------------------------------------------
def _get_base(job_name, color, radius, style, walk_frame=None, variant=None):
    key = (job_name, tuple(color[:3]), round(radius, 2), walk_frame, variant)
    base = _BASE_CACHE.get(key)
    if base is None:
        walk_phase = None if walk_frame is None else walk_frame / float(WALK_FRAME_COUNT)
        base = _make_base(job_name, color, radius, style, walk_phase=walk_phase, variant=variant)
        _BASE_CACHE[key] = base
    return base


def _get_weapon(weapon, color, radius, skin):
    key = (weapon, tuple(color[:3]), round(radius, 2), skin)
    sprite = _WEAPON_CACHE.get(key)
    if sprite is None:
        sprite = _make_weapon(weapon, color, radius, skin)
        _WEAPON_CACHE[key] = sprite
    return sprite


def _get_rotated_weapon(weapon, color, radius, skin, angle_bucket):
    if angle_bucket == 0:
        return _get_weapon(weapon, color, radius, skin)
    key = (weapon, tuple(color[:3]), round(radius, 2), skin, angle_bucket)
    rotated = _ROTATED_WEAPON_CACHE.get(key)
    if rotated is None:
        base_weapon = _get_weapon(weapon, color, radius, skin)
        rotated = pygame.transform.rotozoom(base_weapon, -angle_bucket, 1.0)
        if len(_ROTATED_WEAPON_CACHE) >= _MAX_ROTATED_CACHE:
            _ROTATED_WEAPON_CACHE.clear()
        _ROTATED_WEAPON_CACHE[key] = rotated
    return rotated


def _clamp01(value):
    return 0.0 if value <= 0.0 else 1.0 if value >= 1.0 else value


def _ease_out_cubic(t):
    return 1.0 - (1.0 - t) ** 3


def _ease_in_out_cubic(t):
    if t < 0.5:
        return 4.0 * t * t * t
    return 1.0 - ((-2.0 * t + 2.0) ** 3) / 2.0


def _snap_weapon_angle(angle):
    return round(angle / _ATTACK_ANGLE_STEP) * _ATTACK_ANGLE_STEP


def _attack_pose(weapon, progress):
    """返回 (武器角度偏移, 后坐位移单位, 拖尾起始角, 拖尾结束角, 拖尾强度)。"""
    p = _clamp01(progress)
    if weapon in _RECOIL_KICKS:
        if p <= 0.15:
            pulse = _ease_out_cubic(p / 0.15)
        elif p <= 0.75:
            pulse = 1.0 - _ease_in_out_cubic((p - 0.15) / 0.60)
        else:
            pulse = 0.0
        return _RECOIL_TILTS.get(weapon, -12.0) * pulse, _RECOIL_KICKS[weapon] * pulse, 0.0, 0.0, 0.0

    amplitude = _SWING_ANGLES.get(weapon, 50.0)
    start = -0.65 * amplitude
    peak = amplitude
    if p <= 0.42:
        t = p / 0.42
        angle = start + (peak - start) * _ease_out_cubic(t)
        trail_alpha = t * 0.95
        trail_end = angle
    elif p <= 0.58:
        angle = peak
        trail_alpha = 0.95 - 0.25 * ((p - 0.42) / 0.16)
        trail_end = peak
    else:
        t = (p - 0.58) / 0.42
        angle = peak * (1.0 - _ease_in_out_cubic(t))
        trail_alpha = 0.70 * (1.0 - t)
        trail_end = peak
    if weapon in _NO_ATTACK_TRAIL:
        trail_alpha = 0.0
    return angle, 0.0, start, trail_end, trail_alpha


def _draw_attack_trail(surface, cx, cy, radius, facing_bucket, trail_start, trail_end, trail_alpha, color):
    sweep = trail_end - trail_start
    if trail_alpha <= 0.02 or abs(sweep) < 8.0:
        return
    trail_color = mix_color(tuple(color[:3]), (255, 255, 255), 0.68)
    alpha = max(0, min(255, int(165 * trail_alpha)))
    if alpha <= 3:
        return
    trail_radius = radius * (2.0 + 0.22 * min(1.0, abs(sweep) / 90.0))
    width = max(2, int(round(radius * 0.30)))
    ext = int(math.ceil(trail_radius + width + 4))
    overlay = pygame.Surface((ext * 2, ext * 2), pygame.SRCALPHA)
    origin = ext
    steps = 10
    points = []
    inner_points = []
    inner_radius = max(1.0, trail_radius - width * 0.6)
    for index in range(steps + 1):
        relative = trail_start + sweep * (index / steps)
        angle = math.radians(facing_bucket + relative)
        cos_a = math.cos(angle)
        sin_a = math.sin(angle)
        points.append((origin + cos_a * trail_radius, origin + sin_a * trail_radius))
        inner_points.append((origin + cos_a * inner_radius, origin + sin_a * inner_radius))
    # 外层宽淡光 + 内层亮边，形成弧形挥砍拖尾
    pygame.draw.lines(overlay, (*trail_color, max(1, alpha // 2)), False, points, width)
    pygame.draw.lines(overlay, (*trail_color, alpha), False, inner_points, max(1, width // 2))
    surface.blit(overlay, (int(round(cx - ext)), int(round(cy - ext))))


_SPARROW_BIRD_CACHE = {}
_BIRD_HALF_UNITS = 21.0


def _make_sparrow_bird(color, radius, facing):
    """雀影附身时的外观：一只停在宿主头顶、带腐血紫羽的小雀。"""
    unit = radius / float(CHARACTER_RADIUS)
    scale = unit * _SUPERSAMPLE
    size = int(round(_BIRD_HALF_UNITS * 2 * scale))
    surface = pygame.Surface((size, size), pygame.SRCALPHA)
    center = size / 2.0

    def pos(x, y):
        return (int(round(center + x * scale * facing)), int(round(center + y * scale)))

    def length(value):
        return max(1, int(round(value * scale)))

    def poly(points, fill, width=0.8):
        pts = [pos(x, y) for x, y in points]
        pygame.draw.polygon(surface, fill, pts)
        if width:
            pygame.draw.polygon(surface, _BORDER, pts, length(width))

    feather = mix_color(tuple(color[:3]), (255, 236, 208), 0.22)
    feather_light = mix_color(feather, (255, 248, 226), 0.55)
    feather_dark = mix_color(feather, (58, 34, 26), 0.45)
    wing = mix_color(feather, (62, 38, 28), 0.32)
    belly = (249, 230, 190)
    beak = (246, 164, 76)
    feet = (218, 124, 62)
    dark = (30, 28, 40)
    white = (255, 252, 240)

    # 附身邪气光晕
    aura = pygame.Surface((size, size), pygame.SRCALPHA)
    for aurora_radius, alpha in ((17.5, 18), (13.5, 24), (9.5, 28)):
        pygame.draw.circle(
            aura, (*SPARROW_BLOOD_COLOR, alpha), pos(0, 0), length(aurora_radius),
        )
    surface.blit(aura, (0, 0))

    # 尾羽：两根棕羽 + 一根受腐血染紫的尾羽
    poly([(-5.0, 2.2), (-16.2, 1.6), (-15.2, 4.4), (-6.2, 5.0)], feather_dark, 0.8)
    poly([(-5.6, 3.4), (-16.6, 5.8), (-14.2, 8.0), (-5.8, 6.4)], feather, 0.8)
    poly([(-6.0, 1.6), (-17.2, 3.0), (-15.6, 4.0), (-6.4, 3.6)], SPARROW_BLOOD_COLOR, 0.8)

    # 小爪
    for foot_x in (-0.6, 3.2):
        pygame.draw.line(surface, feet, pos(foot_x, 8.8),
                         pos(foot_x - 0.7, 12.2), length(1.1))
        pygame.draw.line(surface, feet, pos(foot_x - 0.7, 12.2),
                         pos(foot_x - 2.2, 12.8), length(0.9))
        pygame.draw.line(surface, feet, pos(foot_x - 0.7, 12.2),
                         pos(foot_x + 0.9, 12.8), length(0.9))
        pygame.draw.line(surface, _BORDER, pos(foot_x, 8.8),
                         pos(foot_x - 0.7, 12.2), length(0.35))

    # 圆滚滚的身体和浅色腹部
    body_rect = pygame.Rect(0, 0, length(17.0), length(13.0))
    body_rect.center = pos(0, 3.4)
    pygame.draw.ellipse(surface, feather, body_rect)
    pygame.draw.ellipse(surface, _BORDER, body_rect, length(0.9))
    belly_rect = pygame.Rect(0, 0, length(10.4), length(8.0))
    belly_rect.center = pos(2.2, 5.2)
    pygame.draw.ellipse(surface, belly, belly_rect)
    pygame.draw.ellipse(surface, (180, 146, 106), belly_rect, length(0.5))

    # 头、脸颊、眼睛
    pygame.draw.circle(surface, feather, pos(5.6, -1.8), length(5.4))
    pygame.draw.circle(surface, _BORDER, pos(5.6, -1.8), length(5.4), length(0.9))
    pygame.draw.ellipse(
        surface, belly,
        pygame.Rect(pos(4.6, -1.8), (length(5.4), length(4.0))),
    )
    eye = pos(7.0, -2.9)
    pygame.draw.circle(surface, dark, eye, length(1.25))
    pygame.draw.circle(surface, white, (eye[0] - max(1, length(0.35)), eye[1] - length(0.45)),
                       max(1, length(0.45)))

    # 喙
    poly([(9.8, -2.6), (14.2, -1.4), (9.9, -0.2)], beak, 0.7)
    pygame.draw.line(surface, mix_color(beak, (90, 46, 22), 0.45),
                     pos(10.2, -1.4), pos(13.2, -1.2), length(0.7))

    # 收起的翅膀
    wing_points = [(-2.4, -0.2), (-8.0, -2.0), (-10.0, 1.6), (-8.6, 5.4), (-3.6, 4.4)]
    poly(wing_points, wing, 0.8)
    for start, end in (
        ((-7.4, -1.4), (-8.8, 2.2)),
        ((-5.8, -0.8), (-6.8, 3.4)),
        ((-4.2, 0.0), (-4.8, 3.8)),
    ):
        pygame.draw.line(surface, feather_dark, pos(*start), pos(*end), length(0.7))
    pygame.draw.line(surface, feather_light, pos(-3.4, -0.4), pos(-6.2, -1.0), length(0.8))

    # 胸前的腐血印记
    mark = pos(4.2, 4.2)
    pygame.draw.circle(surface, SPARROW_BLOOD_COLOR, mark, length(1.1))
    pygame.draw.circle(surface, (240, 220, 255), (mark[0] - max(1, length(0.3)), mark[1] - length(0.4)),
                       max(1, length(0.4)))

    native_size = int(round(_BIRD_HALF_UNITS * 2 * unit))
    bird = pygame.transform.smoothscale(surface, (native_size, native_size))
    if pygame.display.get_surface() is not None:
        bird = bird.convert_alpha()
    return bird


def _get_sparrow_bird(color, radius, facing):
    key = (tuple(color[:3]), round(radius, 2), facing)
    bird = _SPARROW_BIRD_CACHE.get(key)
    if bird is None:
        bird = _make_sparrow_bird(color, radius, facing)
        _SPARROW_BIRD_CACHE[key] = bird
    return bird


def draw_character_figure(surface, job_name, color, center, radius, facing_angle=0.0,
                          attack_progress=None, walk_phase=None, variant=None, hit_flash=False):
    """为已登记角色绘制小人；未登记角色返回 False。

    attack_progress 为 None 时保持待机姿态；0.0~1.0 时播放一次普通攻击的
    挥武器 / 后坐动作（由 Character.update 内的攻击动画计时器驱动）。
    walk_phase 为 None 时站立；0.0~1.0 时播放步行动画：双腿交替抬起、
    迈步并配合身体轻微起伏（由 Character.update 按实际移动速度推进）。
    """
    style = _NORMALIZED_STYLES.get(job_name)
    if style is None:
        return False
    mirror_variant = None
    if job_name == TWIN_MIRROR_JOB_NAME:
        mirror_variant = variant if variant in ("white", "black") else "white"
        variant = mirror_variant
    weapon, offhand, outfit_style, head_style, extras = style
    outfit = tuple(color[:3])
    if variant == "sparrow_bird" and job_name == SPARROW_JOB_NAME:
        facing = 1 if math.cos(math.radians(facing_angle)) >= 0 else -1
        bird = _get_sparrow_bird(outfit, radius, facing)
        surface.blit(bird, bird.get_rect(center=(round(center[0]), round(center[1]))))
        return True
    if mirror_variant is not None and not hit_flash:
        outfit = _TWIN_WHITE_OUTFIT if mirror_variant == "white" else _TWIN_BLACK_OUTFIT
    skin = _SKIN_PALE if ("pale" in extras or mirror_variant is not None) else _SKIN
    unit = radius / float(CHARACTER_RADIUS)
    cx, cy = round(center[0]), round(center[1])
    body_offset_y = 0
    if walk_phase is None:
        base = _get_base(job_name, outfit, radius, style, variant=variant)
    else:
        phase = float(walk_phase) % 1.0
        walk_frame = int(phase * WALK_FRAME_COUNT) % WALK_FRAME_COUNT
        base = _get_base(job_name, outfit, radius, style, walk_frame=walk_frame, variant=variant)
        bob = abs(math.sin(phase * math.tau * 2.0)) * 1.15 * unit
        body_offset_y = -int(round(bob))
    surface.blit(base, base.get_rect(center=(cx, cy + body_offset_y)))

    bucket = int(round(facing_angle / _ANGLE_STEP)) * _ANGLE_STEP % 360
    # 左右手同时持物时略微张开，避免两件武器在正前方向完全重叠
    has_left_item = bool(offhand and offhand != "shield")
    primary_angle = bucket - 8 if has_left_item else bucket
    offhand_angle = bucket + 8 if has_left_item else bucket
    attack_angle = 0.0
    attack_kick = 0.0
    trail = None
    if attack_progress is not None:
        attack_angle, attack_kick, trail_start, trail_end, trail_alpha = _attack_pose(weapon, attack_progress)
        primary_angle += attack_angle
        offhand_angle += attack_angle
        if trail_alpha > 0.0:
            trail = (trail_start, trail_end, trail_alpha)
    if walk_phase is not None:
        # 走步行进时武器随步伐轻摆，和脚步错开半拍
        walk_sway = math.sin((float(walk_phase) % 1.0) * math.tau) * 3.2
        primary_angle += walk_sway
        if offhand and offhand != "shield":
            offhand_angle -= walk_sway * 0.65
    primary_angle = _snap_weapon_angle(primary_angle)
    offhand_angle = _snap_weapon_angle(offhand_angle)
    shoulder_x = cx + int(round(5.0 * unit))
    shoulder_y = cy + body_offset_y + int(round(-0.6 * unit))
    if attack_kick:
        facing_rad = math.radians(bucket)
        kick_px = attack_kick * unit
        shoulder_x -= int(round(math.cos(facing_rad) * kick_px))
        shoulder_y -= int(round(math.sin(facing_rad) * kick_px))
    if trail is not None:
        _draw_attack_trail(surface, cx, cy + body_offset_y, radius, bucket, trail[0], trail[1], trail[2], outfit)
    weapon_sprite = _get_rotated_weapon(weapon, outfit, radius, skin, primary_angle)
    surface.blit(weapon_sprite, weapon_sprite.get_rect(center=(shoulder_x, shoulder_y)))

    if offhand and offhand != "shield":
        offhand_name = weapon if offhand == "second" else offhand
        offhand_outfit = outfit
        if mirror_variant is not None and not hit_flash:
            offhand_outfit = _TWIN_BLACK_OUTFIT if mirror_variant == "white" else _TWIN_WHITE_OUTFIT
        off_sprite = _get_rotated_weapon(offhand_name, offhand_outfit, radius, skin, offhand_angle)
        off_x = cx - int(round(5.0 * unit))
        surface.blit(off_sprite, off_sprite.get_rect(center=(off_x, shoulder_y)))
    return True


def get_fitted_character_icon(job_name, color, width, height, facing_angle=0.0):
    """返回按比例完整缩放进 width x height 的小人图标（含武器），未登记角色返回 None。

    用于图鉴列表、选人卡片等小尺寸位置；直接缓存最终图标，避免每帧重绘。
    """
    style = _NORMALIZED_STYLES.get(job_name)
    if style is None:
        return None
    width = max(4, int(round(width)))
    height = max(4, int(round(height)))
    bucket = int(round(facing_angle / _ANGLE_STEP)) * _ANGLE_STEP % 360
    key = (job_name, tuple(color[:3]), width, height, bucket)
    icon = _FITTED_ICON_CACHE.get(key)
    if icon is not None:
        return icon
    if max(width, height) >= 48:
        reference_radius = 45.0
        canvas_size = 360
    else:
        reference_radius = 15.0
        canvas_size = 160
    source = pygame.Surface((canvas_size, canvas_size), pygame.SRCALPHA)
    draw_character_figure(
        source, job_name, color,
        (canvas_size // 2, canvas_size // 2), reference_radius, bucket,
    )
    bounds = source.get_bounding_rect(min_alpha=1)
    if bounds.width <= 0 or bounds.height <= 0:
        return None
    cropped = source.subsurface(bounds).copy()
    scale = min(width / float(cropped.get_width()), height / float(cropped.get_height()))
    target_size = (
        max(1, int(round(cropped.get_width() * scale))),
        max(1, int(round(cropped.get_height() * scale))),
    )
    icon = pygame.transform.smoothscale(cropped, target_size)
    if pygame.display.get_surface() is not None:
        icon = icon.convert_alpha()
    _FITTED_ICON_CACHE[key] = icon
    return icon
