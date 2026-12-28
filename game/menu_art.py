# -*- coding: utf-8 -*-
"""主界面美术资源加载与辅助绘制。

背景 / 标题徽记位于 game/assets/menu/，只读加载并缓存；界面排版与交互在 ui.py。
"""
import math
import os
import random

import pygame

from game.paths import PROJECT_ROOT

_MENU_DIR = os.path.join(str(PROJECT_ROOT), "game", "assets", "menu")
_ASSET_FILES = {
    "background": "menu_background.png",
    "emblem": "menu_emblem.png",
    "app_background": "app_background.png",
    "app_icon": "app_icon.png",
}
_ASSET_CACHE = {}
_SCALED_CACHE = {}
_GLOW_CACHE = {}
_PULSE_CACHE = {}
_MOTE_CACHE = {}
_AMBIENT_SEED = 20261220
_AMBIENT_MOTES = None
_AMBIENT_STARS = None
_APP_BACKDROP_CACHE = {}


def _load_asset(name):
    if name in _ASSET_CACHE:
        return _ASSET_CACHE[name]
    path = os.path.join(_MENU_DIR, _ASSET_FILES[name])
    if not os.path.exists(path):
        _ASSET_CACHE[name] = None
        return None
    try:
        image = pygame.image.load(path)
    except pygame.error:
        _ASSET_CACHE[name] = None
        return None
    if pygame.display.get_surface() is not None:
        image = image.convert_alpha() if name in ("emblem", "app_icon") else image.convert()
    _ASSET_CACHE[name] = image
    return image


def has_menu_asset(name):
    return os.path.exists(os.path.join(_MENU_DIR, _ASSET_FILES.get(name, "")))


def get_menu_background():
    return _load_asset("background")


def get_app_background():
    """其他菜单 / 图鉴使用的暗色斗场背景（比主菜单更暗、更柔和）。"""
    return _load_asset("app_background")


def get_menu_emblem(size=None):
    emblem = _load_asset("emblem")
    if emblem is None:
        return None
    if size is None:
        return emblem
    size = max(1, int(round(size)))
    key = ("emblem", size)
    cached = _SCALED_CACHE.get(key)
    if cached is None:
        cached = pygame.transform.smoothscale(emblem, (size, size))
        if pygame.display.get_surface() is not None:
            cached = cached.convert_alpha()
        _SCALED_CACHE[key] = cached
    return cached


def draw_menu_emblem(surface, rect):
    """等比居中把徽记绘制到 rect；返回实际矩形，资源缺失返回 None。"""
    rect = pygame.Rect(rect)
    emblem = get_menu_emblem(min(rect.width, rect.height))
    if emblem is None:
        return None
    dest = emblem.get_rect(center=rect.center)
    surface.blit(emblem, dest)
    return dest


def get_app_icon(size=None):
    """应用 / 窗口图标（优先专用 app_icon，缺失时回退主界面徽记）。"""
    icon = _load_asset("app_icon") or _load_asset("emblem")
    if icon is None:
        return None
    if size is None:
        return icon
    size = max(1, int(round(size)))
    key = ("app_icon", size)
    cached = _SCALED_CACHE.get(key)
    if cached is None:
        cached = pygame.transform.smoothscale(icon, (size, size))
        if pygame.display.get_surface() is not None:
            cached = cached.convert_alpha()
        _SCALED_CACHE[key] = cached
    return cached


def apply_window_icon():
    """把自定义游戏标志应用到当前窗口；资源缺失或显示未初始化时安全返回。"""
    try:
        if pygame.display.get_surface() is None:
            return False
        icon = get_app_icon(64)
        if icon is None:
            return False
        pygame.display.set_icon(icon)
        return True
    except (pygame.error, OSError):
        return False


def draw_soft_glow(surface, center, radius, color, alpha=90, power=1.8, steps=16):
    """缓存式径向柔光，用于徽记 / 展示立绘后方打光。"""
    radius = max(2, int(round(radius)))
    key = (radius, tuple(color[:3]), int(alpha), float(power), int(steps))
    glow = _GLOW_CACHE.get(key)
    if glow is None:
        glow = pygame.Surface((radius * 2, radius * 2), pygame.SRCALPHA)
        for index in range(steps, 0, -1):
            t = index / float(steps)
            strength = int(alpha * (1.0 - t) ** power)
            if strength <= 0:
                continue
            pygame.draw.circle(glow, (*color[:3], strength), (radius, radius), int(radius * t))
        if pygame.display.get_surface() is not None:
            glow = glow.convert_alpha()
        _GLOW_CACHE[key] = glow
    surface.blit(glow, (int(center[0] - radius), int(center[1] - radius)))


def draw_app_backdrop(surface):
    """所有非战斗界面共用的主题背景：暗化的史诗斗场 + 轻量暗角。"""
    background = get_app_background() or get_menu_background()
    if background is None:
        surface.fill((12, 16, 22))
        return
    cache_key = surface.get_size()
    cached = _APP_BACKDROP_CACHE.get(cache_key)
    if cached is None:
        background = get_app_background() or get_menu_background()
        if background.get_size() != cache_key:
            background = pygame.transform.smoothscale(background, cache_key)
        else:
            background = background.copy()
        # 给顶部和底部一点压暗，保证标题与底部提示始终清晰
        overlay = pygame.Surface(cache_key, pygame.SRCALPHA)
        width, height = cache_key
        for y in range(0, min(height, 150)):
            alpha = int(80 * (1.0 - y / 150.0))
            if alpha > 0:
                pygame.draw.line(overlay, (2, 5, 12, alpha), (0, y), (width, y))
        for y in range(max(0, height - 130), height):
            alpha = int(80 * ((y - (height - 130)) / 130.0))
            if alpha > 0:
                pygame.draw.line(overlay, (2, 5, 12, alpha), (0, y), (width, y))
        background.blit(overlay, (0, 0))
        cached = background
        _APP_BACKDROP_CACHE[cache_key] = cached
    surface.blit(cached, (0, 0))


def _get_pulse_glow(radius, color, power, steps):
    key = (int(radius), tuple(color[:3]), float(power), int(steps))
    cached = _PULSE_CACHE.get(key)
    if cached is not None:
        return cached
    glow = pygame.Surface((radius * 2, radius * 2), pygame.SRCALPHA)
    for index in range(steps, 0, -1):
        t = index / float(steps)
        strength = int(255 * (1.0 - t) ** power)
        if strength <= 0:
            continue
        pygame.draw.circle(glow, (*color[:3], strength), (radius, radius), int(radius * t))
    if pygame.display.get_surface() is not None:
        glow = glow.convert_alpha()
    _PULSE_CACHE[key] = glow
    return glow


def draw_pulse_glow(surface, center, radius, color, alpha=80, power=1.8, steps=16):
    """叠加一层可调亮度的缓存柔光；用于主菜单呼吸光、hover 光晕等。"""
    alpha = int(round(alpha))
    if alpha <= 0 or radius <= 0:
        return
    radius = int(round(radius))
    glow = _get_pulse_glow(radius, color, power, steps)
    glow.set_alpha(max(0, min(255, alpha)))
    surface.blit(glow, (int(center[0] - radius), int(center[1] - radius)))


def _get_mote_sprite(color, size):
    key = (tuple(color[:3]), round(float(size), 2))
    sprite = _MOTE_CACHE.get(key)
    if sprite is not None:
        return sprite
    extent = max(4, int(math.ceil(size * 3.0)))
    sprite = pygame.Surface((extent * 2, extent * 2), pygame.SRCALPHA)
    for index in range(8, 0, -1):
        t = index / 8.0
        strength = int(210 * (1.0 - t) ** 1.5)
        if strength <= 0:
            continue
        pygame.draw.circle(sprite, (*color[:3], strength), (extent, extent), max(1, int(extent * t)))
    if pygame.display.get_surface() is not None:
        sprite = sprite.convert_alpha()
    _MOTE_CACHE[key] = sprite
    return sprite


def _get_ambient_star(color):
    key = ("star", tuple(color[:3]))
    sprite = _MOTE_CACHE.get(key)
    if sprite is not None:
        return sprite
    sprite = pygame.Surface((18, 18), pygame.SRCALPHA)
    points = [(9, 0), (11.5, 6.5), (18, 9), (11.5, 11.5), (9, 18), (6.5, 11.5), (0, 9), (6.5, 6.5)]
    pygame.draw.polygon(sprite, (*color, 235), points)
    pygame.draw.circle(sprite, (255, 255, 255, 220), (9, 9), 2)
    if pygame.display.get_surface() is not None:
        sprite = sprite.convert_alpha()
    _MOTE_CACHE[key] = sprite
    return sprite


def _init_ambient():
    global _AMBIENT_MOTES, _AMBIENT_STARS
    if _AMBIENT_MOTES is not None:
        return
    rng = random.Random(_AMBIENT_SEED)
    colors = ((255, 188, 108), (255, 222, 152), (128, 220, 255), (188, 150, 255))
    motes = []
    # 右侧可视区域自由上升的火星
    for _ in range(26):
        motes.append((
            rng.uniform(556, 872), rng.uniform(150, 840),
            rng.uniform(10, 32), rng.uniform(6, 18), rng.uniform(0.6, 1.5),
            rng.uniform(0, math.tau),
            rng.uniform(1.3, 2.8), rng.choice(colors),
            rng.uniform(90, 190), rng.uniform(0.45, 0.9),
        ))
    # 面板下方可见的少量火星
    for _ in range(10):
        motes.append((
            rng.uniform(80, 540), rng.uniform(760, 855),
            rng.uniform(8, 18), rng.uniform(5, 12), rng.uniform(0.5, 1.1),
            rng.uniform(0, math.tau),
            rng.uniform(1.1, 2.0), rng.choice(colors),
            rng.uniform(70, 140), rng.uniform(0.4, 0.8),
        ))
    _AMBIENT_MOTES = motes
    _AMBIENT_STARS = []
    for _ in range(14):
        _AMBIENT_STARS.append((
            rng.uniform(555, 872), rng.uniform(18, 330),
            rng.uniform(0, math.tau), rng.uniform(0.8, 1.9),
            rng.choice(((222, 236, 255), (255, 230, 190), (176, 222, 255))),
            rng.uniform(90, 200),
        ))


def draw_menu_ambient(surface, ticks):
    """主菜单环境动画：黑日呼吸、王门脉动、飞升火星与闪烁星点。"""
    _init_ambient()
    t = ticks / 1000.0
    # 黑日 / 王门 / 斗场法阵的呼吸光
    eclipse = 46 + int(20 * math.sin(t * 0.75))
    draw_pulse_glow(surface, (700, 166), 340, (255, 150, 84), eclipse, power=2.0, steps=22)
    draw_pulse_glow(surface, (700, 620), 250, (255, 178, 92), 16 + int(10 * math.sin(t * 1.1 + 1.0)),
                    power=1.8, steps=20)
    draw_pulse_glow(surface, (540, 860), 190, (110, 214, 255), 10 + int(5 * math.sin(t * 0.9 + 2.0)),
                    power=2.0, steps=16)
    # 闪烁星点
    for (sx, sy, phase, speed, color, base_alpha) in _AMBIENT_STARS:
        alpha = base_alpha * (0.45 + 0.55 * (0.5 + 0.5 * math.sin(t * speed + phase)))
        if alpha <= 8:
            continue
        sprite = _get_ambient_star(color)
        sprite.set_alpha(int(alpha))
        surface.blit(sprite, (int(sx) - 9, int(sy) - 9))
    # 火星 / 光尘
    for (bx, by, speed, sway, sway_speed, phase, size, color, base_alpha, twinkle) in _AMBIENT_MOTES:
        y = 90 + ((by - speed * t - 90) % 790)
        x = bx + math.sin(t * sway_speed + phase) * sway
        alpha = base_alpha * (0.55 + 0.45 * (0.5 + 0.5 * math.sin(t * (0.8 + twinkle) + phase * 2.0)))
        if alpha <= 6:
            continue
        sprite = _get_mote_sprite(color, size)
        sprite.set_alpha(int(alpha))
        surface.blit(sprite, (int(x - sprite.get_width() / 2), int(y - sprite.get_height() / 2)))
