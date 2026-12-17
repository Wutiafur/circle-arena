# -*- coding: utf-8 -*-
"""BOSS 角色立绘加载与绘制。

立绘资源位于 game/assets/boss_portraits/，为 600×800 透明底 PNG；
本模块只负责按目标框等比缩放、缓存和绘制，不改变 BOSS 数值或战斗逻辑。
"""
import os

import pygame

from game.paths import PROJECT_ROOT

BOSS_PORTRAIT_FILES = {
    "CampaignBoss_BloodGladiator": "blood_gladiator.png",
    "CampaignBoss_VoidWeaver": "void_weaver.png",
    "CampaignBoss_MagmaColossus": "magma_colossus.png",
    "CampaignBoss_DeathBishop": "death_bishop.png",
    "CampaignBoss_ShadowStalker": "shadow_stalker.png",
    "CampaignBoss_GiantHead": "giant_head.png",
    "CampaignBoss_AbyssLord": "abyss_lord.png",
    "CampaignBoss_TwinSwordWraith": "twin_sword_wraith.png",
}

_PORTRAIT_DIR = os.path.join(str(PROJECT_ROOT), "game", "assets", "boss_portraits")
_PORTRAIT_CACHE = {}
_SCALED_CACHE = {}


def has_boss_portrait(job_key):
    return job_key in BOSS_PORTRAIT_FILES


def get_boss_portrait(job_key):
    """返回原始 600×800 立绘 Surface；资源不存在时返回 None。"""
    if job_key not in BOSS_PORTRAIT_FILES:
        return None
    cached = _PORTRAIT_CACHE.get(job_key)
    if cached is not None:
        return cached
    path = os.path.join(_PORTRAIT_DIR, BOSS_PORTRAIT_FILES[job_key])
    if not os.path.exists(path):
        return None
    try:
        portrait = pygame.image.load(path)
    except pygame.error:
        return None
    if pygame.display.get_surface() is not None:
        portrait = portrait.convert_alpha()
    _PORTRAIT_CACHE[job_key] = portrait
    return portrait


def get_boss_portrait_scaled(job_key, max_width, max_height):
    """返回等比缩放进 max_width × max_height 的缓存立绘。"""
    portrait = get_boss_portrait(job_key)
    if portrait is None:
        return None
    max_width = max(1, int(round(max_width)))
    max_height = max(1, int(round(max_height)))
    cache_key = (job_key, max_width, max_height)
    scaled = _SCALED_CACHE.get(cache_key)
    if scaled is not None:
        return scaled
    source_w, source_h = portrait.get_size()
    scale = min(max_width / float(source_w), max_height / float(source_h))
    target_size = (
        max(1, int(round(source_w * scale))),
        max(1, int(round(source_h * scale))),
    )
    scaled = pygame.transform.smoothscale(portrait, target_size)
    if pygame.display.get_surface() is not None:
        scaled = scaled.convert_alpha()
    _SCALED_CACHE[cache_key] = scaled
    return scaled


def draw_boss_portrait(surface, job_key, rect):
    """把立绘等比居中绘制到 rect 内；返回实际绘制矩形，资源缺失时返回 None。"""
    rect = pygame.Rect(rect)
    if rect.width <= 0 or rect.height <= 0:
        return None
    scaled = get_boss_portrait_scaled(job_key, rect.width, rect.height)
    if scaled is None:
        return None
    dest = scaled.get_rect(center=rect.center)
    surface.blit(scaled, dest)
    return dest
