# -*- coding: utf-8 -*-
"""主界面美术资源加载与辅助绘制。

背景 / 标题徽记位于 game/assets/menu/，只读加载并缓存；界面排版与交互在 ui.py。
"""
import os

import pygame

from game.paths import PROJECT_ROOT

_MENU_DIR = os.path.join(str(PROJECT_ROOT), "game", "assets", "menu")
_ASSET_FILES = {
    "background": "menu_background.png",
    "emblem": "menu_emblem.png",
}
_ASSET_CACHE = {}
_SCALED_CACHE = {}
_GLOW_CACHE = {}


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
        image = image.convert_alpha() if name == "emblem" else image.convert()
    _ASSET_CACHE[name] = image
    return image


def has_menu_asset(name):
    return os.path.exists(os.path.join(_MENU_DIR, _ASSET_FILES.get(name, "")))


def get_menu_background():
    return _load_asset("background")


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
