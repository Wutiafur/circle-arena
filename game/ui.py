# -*- coding: utf-8 -*-
"""界面绘制层：主菜单 / 图鉴 / 效果 / 胜率 / 结算 / 侧边栏等纯绘制函数。"""
import math
import os
import random

import pygame

from game.data import *
from game.utils import *
from game.drawing import *
from game.engine import *
from game import i18n
from game import runtime
from game import boss_art
from game import menu_art

_MENU_LABEL_FONT = None
_MENU_COUNT_FONT = None
_MENU_LOGO_FONT = None
_MENU_PANEL_CACHE = {}
_MENU_PANEL_SHADOW_CACHE = {}
_MENU_TITLE_CACHE = {}
_MENU_LOGO_FONT_FILES = {
    "zh": (
        "C:/Windows/Fonts/STXINGKA.TTF",
        "C:/Windows/Fonts/STKAITI.TTF",
        "C:/Windows/Fonts/STZHONGS.TTF",
    ),
    "en": (
        "C:/Windows/Fonts/georgiab.ttf",
        "C:/Windows/Fonts/constanb.ttf",
        "C:/Windows/Fonts/palab.ttf",
    ),
}


def get_menu_label_font():
    """主菜单所有按钮统一使用 20px 加粗字体。"""
    global _MENU_LABEL_FONT
    if _MENU_LABEL_FONT is None:
        _MENU_LABEL_FONT = create_ui_font(20, bold=True)
    return _MENU_LABEL_FONT


def get_menu_count_font():
    """参赛人数使用 30px 加粗字体。"""
    global _MENU_COUNT_FONT
    if _MENU_COUNT_FONT is None:
        _MENU_COUNT_FONT = create_ui_font(30, bold=True)
    return _MENU_COUNT_FONT


def get_menu_logo_font():
    """主菜单位于左上角的大标题字体。"""
    global _MENU_LOGO_FONT
    if _MENU_LOGO_FONT is None:
        _MENU_LOGO_FONT = create_ui_font(46, bold=True)
    return _MENU_LOGO_FONT


def _get_menu_title_font(language, size):
    cache_key = ("title-font", language, size)
    cached = _MENU_TITLE_CACHE.get(cache_key)
    if cached is not None:
        return cached
    font = None
    for candidate in _MENU_LOGO_FONT_FILES.get(language, ()):
        if not os.path.exists(candidate):
            continue
        try:
            font = pygame.font.Font(candidate, size)
            break
        except Exception:  # noqa: BLE001 - 字体文件异常时继续找备用字体
            continue
    if font is None:
        font = get_menu_logo_font()
    _MENU_TITLE_CACHE[cache_key] = font
    return font


def _mix_rgb(color_a, color_b, amount):
    amount = max(0.0, min(1.0, amount))
    return tuple(int(round(a * (1.0 - amount) + b * amount)) for a, b in zip(color_a, color_b))


def draw_screen_heading(screen, title_font, text, center_y=54, color=(246, 238, 222),
                        ornament_color=(190, 152, 96), shadow=True):
    """非战斗界面的统一标题：暖白字 + 金线菱形饰。"""
    if shadow:
        shadow_surface = title_font.render(text, True, (3, 5, 11))
        screen.blit(shadow_surface, shadow_surface.get_rect(center=(SCREEN_WIDTH // 2 + 2, center_y + 2)))
    title = title_font.render(text, True, color)
    title_rect = title.get_rect(center=(SCREEN_WIDTH // 2, center_y))
    screen.blit(title, title_rect)
    half_width = title_rect.width // 2
    gap = 22
    line_length = 96
    for side in (-1, 1):
        start_x = SCREEN_WIDTH // 2 + side * (half_width + gap)
        end_x = start_x + side * line_length
        end_x = max(22, min(SCREEN_WIDTH - 22, end_x))
        length = abs(end_x - start_x)
        if length < 22:
            continue
        pygame.draw.line(screen, ornament_color, (start_x, center_y), (end_x, center_y), 1)
        pygame.draw.polygon(
            screen, (232, 198, 132),
            [(end_x, center_y - 4), (end_x + 4, center_y), (end_x, center_y + 4), (end_x - 4, center_y)],
        )
    return title_rect


def get_menu_title_surface():
    """主菜单 Logo 标题：书法 / 衬线展示字体 + 金箔渐变 + 深色描边与投影。"""
    language = "en" if i18n.is_english() else "zh"
    text = i18n.t("menu.title")
    cache_key = ("title", language, text)
    cached = _MENU_TITLE_CACHE.get(cache_key)
    if cached is not None:
        return cached
    size = 64 if language == "zh" else 46
    font = _get_menu_title_font(language, size)
    mask = font.render(text, True, (255, 255, 255))
    width, height = mask.get_size()
    pad_x, pad_y = 14, 12
    surface = pygame.Surface((width + pad_x * 2, height + pad_y * 2), pygame.SRCALPHA)
    # 深色投影
    shadow = font.render(text, True, (0, 0, 0))
    shadow_copy = shadow.copy()
    shadow_copy.set_alpha(135)
    surface.blit(shadow_copy, (pad_x + 5, pad_y + 6))
    # 深棕描边
    outline = font.render(text, True, (25, 14, 8))
    for radius in (1.6, 2.6):
        for index in range(16):
            angle = index * math.tau / 16.0
            dx = int(round(math.cos(angle) * radius))
            dy = int(round(math.sin(angle) * radius))
            surface.blit(outline, (pad_x + dx, pad_y + dy))
    # 金箔竖向渐变：象牙白 -> 琥珀金
    gradient = pygame.Surface((width, height), pygame.SRCALPHA)
    stops = (
        (0.0, (255, 250, 231)),
        (0.34, (255, 232, 180)),
        (0.64, (242, 200, 124)),
        (0.84, (223, 164, 86)),
        (1.0, (188, 128, 64)),
    )
    for y in range(height):
        t = y / float(max(1, height - 1))
        color = stops[-1][1]
        for index in range(len(stops) - 1):
            if stops[index][0] <= t <= stops[index + 1][0]:
                local = (t - stops[index][0]) / float(stops[index + 1][0] - stops[index][0])
                color = _mix_rgb(stops[index][1], stops[index + 1][1], local)
                break
        pygame.draw.line(gradient, (*color, 255), (0, y), (width, y))
    colored = mask.copy()
    colored.blit(gradient, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    surface.blit(colored, (pad_x, pad_y))
    _MENU_TITLE_CACHE[cache_key] = surface
    return surface


def _get_menu_panel_surface(width, height, radius=20, fill=(10, 18, 32), alpha=218,
                            border=(76, 112, 154), accent=(232, 192, 112)):
    key = (width, height, radius, tuple(fill), int(alpha), tuple(border), tuple(accent))
    cached = _MENU_PANEL_CACHE.get(key)
    if cached is not None:
        return cached
    surface = pygame.Surface((width, height), pygame.SRCALPHA)
    pygame.draw.rect(surface, (*fill, alpha), (0, 0, width, height), border_radius=radius)
    pygame.draw.rect(surface, (*border, 255), (0, 0, width, height), 1, border_radius=radius)
    # 顶部内高光
    highlight = (156, 204, 255, 80)
    pygame.draw.line(surface, highlight, (radius, 1), (width - radius, 1), 1)
    # 顶部中央金色短饰线
    center_x = width // 2
    pygame.draw.line(surface, (*accent, 210), (center_x - 44, 1), (center_x + 44, 1), 2)
    # 四角切角点
    corner_color = (*accent, 150)
    for cx, cy in ((10, 10), (width - 11, 10), (10, height - 11), (width - 11, height - 11)):
        pygame.draw.circle(surface, corner_color, (cx, cy), 2)
    _MENU_PANEL_CACHE[key] = surface
    return surface


def _draw_menu_panel(screen, rect, **kwargs):
    width, height = rect.width, rect.height
    key = (width, height)
    shadow = _MENU_PANEL_SHADOW_CACHE.get(key)
    if shadow is None:
        pad = 30
        shadow = pygame.Surface((width + pad * 2, height + pad * 2), pygame.SRCALPHA)
        for offset, alpha in ((11, 80), (7, 70), (3, 55)):
            pygame.draw.rect(
                shadow, (0, 3, 10, alpha),
                (pad + offset, pad + offset + 2, width, height), border_radius=20,
            )
        _MENU_PANEL_SHADOW_CACHE[key] = shadow
    screen.blit(shadow, (rect.left - 30, rect.top - 30))
    screen.blit(_get_menu_panel_surface(width, height, **kwargs), rect.topleft)


def _draw_menu_icon(surface, kind, center, color, scale=1.0):
    """主菜单按钮的小型矢量图标。"""
    cx, cy = center
    width = max(2, int(round(2 * scale)))

    def point(x, y):
        return (int(round(cx + x * scale)), int(round(cy + y * scale)))

    if kind == "pokedex":
        left = [point(-10, -7), point(-1, -5), point(-1, 8), point(-10, 6)]
        right = [point(10, -7), point(1, -5), point(1, 8), point(10, 6)]
        pygame.draw.lines(surface, color, True, left, width)
        pygame.draw.lines(surface, color, True, right, width)
        pygame.draw.line(surface, color, point(0, -4), point(0, 8), width)
        pygame.draw.line(surface, color, point(-7, -2), point(-3, -1), max(1, width - 1))
        pygame.draw.line(surface, color, point(3, -1), point(7, -2), max(1, width - 1))
    elif kind == "duel":
        for sign in (-1, 1):
            pygame.draw.line(surface, color, point(-9 * sign, -8), point(7 * sign, 8), width)
            pygame.draw.line(surface, color, point(3 * sign, 9), point(9 * sign, 5), width)
            pygame.draw.line(surface, color, point(-9 * sign, -8), point(-6 * sign, -5), max(1, width - 1))
    elif kind == "effects":
        points = [point(0, -10), point(3, -3), point(10, 0), point(3, 3),
                  point(0, 10), point(-3, 3), point(-10, 0), point(-3, -3)]
        pygame.draw.polygon(surface, color, points, width)
        pygame.draw.line(surface, color, point(6, -8), point(8, -6), max(1, width - 1))
    elif kind == "ban":
        pygame.draw.circle(surface, color, point(0, 0), int(round(9 * scale)), width)
        pygame.draw.line(surface, color, point(-6, -6), point(6, 6), width)
    elif kind == "faction":
        shield = [point(-8, -8), point(0, -10), point(8, -8), point(8, 1),
                  point(0, 9), point(-8, 1)]
        pygame.draw.lines(surface, color, True, shield, width)
        pygame.draw.line(surface, color, point(0, -7), point(0, 6), max(1, width - 1))
    elif kind == "win_rate":
        cup = [point(-7, -9), point(7, -9), point(6, -1), point(0, 3), point(-6, -1)]
        pygame.draw.lines(surface, color, True, cup, width)
        pygame.draw.line(surface, color, point(0, 3), point(0, 7), width)
        pygame.draw.line(surface, color, point(-5, 9), point(5, 9), width)
        pygame.draw.line(surface, color, point(-10, -7), point(-7, -2), max(1, width - 1))
        pygame.draw.line(surface, color, point(10, -7), point(7, -2), max(1, width - 1))
    elif kind == "campaign":
        pygame.draw.line(surface, color, point(-8, -9), point(-8, 9), width)
        flag = [point(-8, -8), point(8, -4), point(-8, 2)]
        pygame.draw.polygon(surface, color, flag, width)
    elif kind == "random_duel":
        # 骰子图标 + 右上角重掷箭头
        die = [point(-8, -8), point(8, -8), point(8, 8), point(-8, 8)]
        pygame.draw.lines(surface, color, True, die, width)
        pygame.draw.circle(surface, color, point(-4, -4), max(1, width - 1))
        pygame.draw.circle(surface, color, point(4, 4), max(1, width - 1))
        pygame.draw.circle(surface, color, point(0, 0), max(1, width - 1))
    elif kind == "settings":
        pygame.draw.circle(surface, color, point(0, 0), int(round(6 * scale)), width)
        pygame.draw.circle(surface, color, point(0, 0), int(round(2 * scale)), max(1, width - 1))
        for index in range(8):
            angle = index * math.tau / 8.0
            pygame.draw.line(
                surface, color,
                point(math.cos(angle) * 7.5, math.sin(angle) * 7.5),
                point(math.cos(angle) * 10.5, math.sin(angle) * 10.5),
                width,
            )


def _draw_menu_mode_button(screen, rect, label, icon_kind, accent, hovered, special=False, icon_scale=1.0):
    if special:
        fill = (46, 40, 40) if hovered else (26, 28, 42)
        border = accent if hovered else (92, 82, 74)
        text_color = (255, 238, 190) if hovered else accent
    else:
        fill = (32, 52, 82) if hovered else (16, 27, 44)
        border = accent if hovered else (64, 88, 122)
        text_color = (255, 255, 255) if hovered else (224, 234, 246)
    if hovered:
        pulse = 42 + int(16 * math.sin(pygame.time.get_ticks() * 0.006))
        menu_art.draw_pulse_glow(
            screen, rect.center, int(rect.width * 0.60) + 20, accent, pulse, power=2.1, steps=14,
        )
    draw_panel(screen, rect, fill, border_color=border, radius=11, shadow_offset=(1, 2))
    icon_color = accent if not hovered else mix_color(accent, (255, 255, 255), 0.22)
    _draw_menu_icon(screen, icon_kind, (rect.left + 26, rect.centery), icon_color, icon_scale)
    label_surface = get_menu_label_font().render(label, True, text_color)
    screen.blit(label_surface, label_surface.get_rect(center=(rect.centerx + 8, rect.centery)))


def _draw_menu_small_button(screen, rect, label, icon_kind, hovered, active=False, icon_scale=0.88,
                            glow_color=(110, 170, 255)):
    fill = (28, 46, 72) if hovered else (14, 24, 40)
    border = (120, 156, 206) if hovered else (62, 84, 116)
    if active:
        fill = (24, 42, 68)
        border = (128, 176, 238)
    if hovered:
        pulse = 36 + int(14 * math.sin(pygame.time.get_ticks() * 0.006))
        menu_art.draw_pulse_glow(screen, rect.center, 150, glow_color, pulse, power=2.0, steps=12)
    draw_panel(screen, rect, fill, border_color=border, radius=8, shadow_offset=(1, 2))
    _draw_menu_icon(
        screen, icon_kind, (rect.left + 23, rect.centery),
        (158, 200, 248) if not hovered else (206, 228, 255), icon_scale,
    )
    label_surface = get_menu_label_font().render(label, True, TEXT_COLOR)
    screen.blit(label_surface, (rect.left + 38, rect.centery - label_surface.get_height() // 2))


def draw_menu(screen, title_font, subtitle_font, button_font, player_count, hover_name, disable_timed_weapon_drops, disabled_count=0):
    """史诗圆环斗场主界面：玻璃控制面板、徽记标题与动态斗场背景。"""
    rects = get_menu_button_rects()
    minus_rect = rects["minus"]
    plus_rect = rects["plus"]
    start_rect = rects["start"]
    pokedex_rect = rects["pokedex"]
    duel_rect = rects["duel"]
    random_duel_rect = rects["random_duel"]
    effects_rect = rects["effects"]
    ban_rect = rects["ban"]
    faction_rect = rects["faction"]
    win_rate_rect = rects["win_rate"]
    campaign_rect = rects["campaign"]
    settings_rect = rects["settings"]
    language_rect = rects["language"]
    weapon_drops_rect = rects["weapon_drops"]

    screen.fill(BACKGROUND_COLOR)
    background = menu_art.get_menu_background()
    if background is not None:
        if background.get_size() != (SCREEN_WIDTH, SCREEN_HEIGHT):
            background = pygame.transform.smoothscale(background, (SCREEN_WIDTH, SCREEN_HEIGHT))
        screen.blit(background, (0, 0))
    else:
        for gx in range(0, SCREEN_WIDTH, 40):
            pygame.draw.line(screen, (22, 28, 36), (gx, 0), (gx, SCREEN_HEIGHT), 1)
        for gy in range(0, SCREEN_HEIGHT, 40):
            pygame.draw.line(screen, (22, 28, 36), (0, gy), (SCREEN_WIDTH, gy), 1)
    ticks = pygame.time.get_ticks()
    menu_art.draw_menu_ambient(screen, ticks)

    # 左侧玻璃面板
    panel_rect = pygame.Rect(40, 150, 504, 586)
    _draw_menu_panel(screen, panel_rect)
    center_x = panel_rect.centerx
    count_surface = get_menu_count_font().render(
        i18n.t("menu.player_count", player_count), True, (246, 249, 255),
    )
    screen.blit(count_surface, count_surface.get_rect(center=(center_x, 186)))

    # 人数减 / 加
    for name, rect, is_plus in (("minus", minus_rect, False), ("plus", plus_rect, True)):
        disabled = (player_count <= MIN_CHARACTERS) if name == "minus" else (player_count >= MAX_CHARACTERS)
        hovered = hover_name == name and not disabled
        fill = (34, 54, 82) if hovered else ((22, 30, 42) if not disabled else (17, 23, 33))
        border = (120, 170, 230) if hovered else ((68, 92, 124) if not disabled else (42, 52, 66))
        if hovered:
            pulse = 30 + int(12 * math.sin(ticks * 0.006))
            menu_art.draw_pulse_glow(screen, rect.center, 72, (120, 170, 230), pulse, power=2.0, steps=12)
        draw_panel(screen, rect, fill, border_color=border, radius=12, shadow_offset=(2, 2))
        glyph_color = (150, 166, 186) if disabled else ((255, 255, 255) if hovered else (222, 232, 244))
        pygame.draw.line(screen, glyph_color, (rect.centerx - 9, rect.centery),
                         (rect.centerx + 9, rect.centery), 3)
        if is_plus:
            pygame.draw.line(screen, glyph_color, (rect.centerx, rect.centery - 9),
                             (rect.centerx, rect.centery + 9), 3)

    # 关闭定时武器掉落
    row_hover = hover_name == "weapon_drops"
    if row_hover:
        draw_panel(screen, weapon_drops_rect, (24, 38, 58), border_color=(84, 116, 156),
                   radius=8, shadow_offset=(0, 0))
    checkbox_rect = pygame.Rect(weapon_drops_rect.left + 10, weapon_drops_rect.centery - 10, 20, 20)
    if disable_timed_weapon_drops:
        checkbox_fill = (238, 198, 112) if row_hover else MENU_ACCENT
    else:
        checkbox_fill = (28, 42, 62) if row_hover else (12, 22, 36)
    pygame.draw.rect(screen, checkbox_fill, checkbox_rect, border_radius=5)
    pygame.draw.rect(screen, (150, 176, 208) if row_hover else (92, 116, 148), checkbox_rect, 2, border_radius=5)
    if disable_timed_weapon_drops:
        check_color = (20, 30, 48) if row_hover else (248, 250, 255)
        pygame.draw.line(screen, check_color,
                         (checkbox_rect.left + 4, checkbox_rect.centery),
                         (checkbox_rect.centerx - 1, checkbox_rect.bottom - 5), 2)
        pygame.draw.line(screen, check_color,
                         (checkbox_rect.centerx - 1, checkbox_rect.bottom - 5),
                         (checkbox_rect.right - 4, checkbox_rect.top + 4), 2)
    row_color = (255, 255, 255) if row_hover else (206, 220, 236)
    row_text = subtitle_font.render(i18n.t("menu.weapon_drops"), True, row_color)
    screen.blit(row_text, (checkbox_rect.right + 10, checkbox_rect.centery - row_text.get_height() // 2))

    _draw_menu_small_button(
        screen, settings_rect, i18n.t("menu.settings"), "settings", hover_name == "settings",
        active=bool(GAME_SETTINGS.get("fullscreen")), icon_scale=0.82,
    )

    hint = subtitle_font.render(i18n.t("menu.player_range"), True, (152, 172, 196))
    screen.blit(hint, hint.get_rect(center=(center_x, 344)))

    # 开始按钮：金色主按钮
    start_hover = hover_name == "start"
    start_fill = (255, 224, 144) if start_hover else (234, 194, 110)
    start_border = (255, 246, 212) if start_hover else (238, 212, 152)
    if start_hover:
        pulse = 46 + int(18 * math.sin(ticks * 0.007))
        menu_art.draw_pulse_glow(screen, start_rect.center, 240, (255, 190, 104), pulse, power=2.0, steps=16)
    draw_panel(screen, start_rect, start_fill, border_color=start_border, radius=14,
               shadow_offset=(3, 5), accent_color=(255, 246, 212) if start_hover else (255, 238, 196))
    tri = [(start_rect.left + 40, start_rect.centery - 10),
           (start_rect.left + 40, start_rect.centery + 10),
           (start_rect.left + 55, start_rect.centery)]
    pygame.draw.polygon(screen, (24, 32, 48), tri)
    start_text = button_font.render(i18n.t("menu.start"), True, (20, 28, 44))
    screen.blit(start_text, start_text.get_rect(center=(start_rect.centerx + 14, start_rect.centery)))

    # 功能按钮
    _draw_menu_mode_button(screen, pokedex_rect, i18n.t("menu.pokedex"), "pokedex", (110, 170, 255), hover_name == "pokedex")
    _draw_menu_mode_button(screen, duel_rect, i18n.t("menu.duel"), "duel", (255, 158, 96), hover_name == "duel")
    _draw_menu_mode_button(screen, effects_rect, i18n.t("menu.effects"), "effects", (142, 226, 188), hover_name == "effects")
    _draw_menu_mode_button(screen, ban_rect, i18n.t("menu.ban_count", disabled_count), "ban", (232, 96, 96), hover_name == "ban")
    _draw_menu_mode_button(screen, faction_rect, i18n.t("menu.faction"), "faction", (176, 150, 240), hover_name == "faction")
    _draw_menu_mode_button(screen, win_rate_rect, i18n.t("menu.win_rate"), "win_rate", (255, 214, 120), hover_name == "win_rate")
    _draw_menu_mode_button(screen, random_duel_rect, i18n.t("menu.random_duel"), "random_duel", (120, 210, 220), hover_name == "random_duel")
    _draw_menu_mode_button(screen, campaign_rect, i18n.t("menu.campaign"), "campaign", (255, 214, 120),
                           hover_name == "campaign", special=True)

    # 面板底部：键盘操作提示
    key_hint = subtitle_font.render(i18n.t("menu.keyboard_hint"), True, (146, 164, 188))
    screen.blit(key_hint, key_hint.get_rect(center=(center_x, 708)))

    # 品牌区：徽记 + 大标题 + 副标题
    emblem_pulse = 48 + int(16 * math.sin(ticks * 0.0012))
    menu_art.draw_pulse_glow(screen, (92, 70), 100, (88, 150, 255), emblem_pulse, power=1.8, steps=16)
    menu_art.draw_pulse_glow(screen, (300, 70), 220, (255, 196, 112), 14 + int(6 * math.sin(ticks * 0.0013 + 1.0)),
                             power=2.0, steps=14)
    emblem_rect = pygame.Rect(44, 24, 96, 96)
    if menu_art.draw_menu_emblem(screen, emblem_rect) is None:
        pygame.draw.circle(screen, (238, 198, 110), emblem_rect.center, 40, 4)
        pygame.draw.circle(screen, (108, 194, 255), emblem_rect.center, 30, 2)
    title_surface = get_menu_title_surface()
    screen.blit(title_surface, (136, 14))
    subtitle_surface = subtitle_font.render(i18n.t("menu.subtitle"), True, (224, 216, 200))
    screen.blit(subtitle_surface, (156, 102))
    pygame.draw.line(screen, (210, 176, 104), (156, 140), (156 + min(300, subtitle_surface.get_width()), 140), 1)

    # 右上角语言切换
    language_hover = hover_name == "language"
    if language_hover:
        pulse = 32 + int(12 * math.sin(ticks * 0.006))
        menu_art.draw_pulse_glow(screen, language_rect.center, 90, (255, 206, 120), pulse, power=2.0, steps=12)
    draw_panel(
        screen, language_rect, (28, 46, 72) if language_hover else (14, 24, 40),
        border_color=(238, 206, 132) if language_hover else (112, 100, 84),
        radius=10, shadow_offset=(2, 2),
    )
    language_text = subtitle_font.render(i18n.t("menu.language"), True, (255, 214, 120))
    screen.blit(language_text, language_text.get_rect(center=language_rect.center))

    # 底部版本信息
    footer_text = i18n.t("menu.footer", len(JOB_DEFS))
    footer_shadow = subtitle_font.render(footer_text, True, (2, 5, 12))
    footer = subtitle_font.render(footer_text, True, (158, 176, 196))
    footer_rect = footer.get_rect(midbottom=(SCREEN_WIDTH // 2, SCREEN_HEIGHT - 10))
    screen.blit(footer_shadow, footer_rect.move(1, 1))
    screen.blit(footer, footer_rect)

    return rects


def get_menu_button_rects():
    return {
        "minus": pygame.Rect(190, 212, 56, 56),
        "plus": pygame.Rect(338, 212, 56, 56),
        "start": pygame.Rect(96, 364, 392, 64),
        "pokedex": pygame.Rect(96, 446, 190, 50),
        "duel": pygame.Rect(298, 446, 190, 50),
        "effects": pygame.Rect(96, 504, 190, 50),
        "ban": pygame.Rect(298, 504, 190, 50),
        "faction": pygame.Rect(96, 562, 190, 50),
        "win_rate": pygame.Rect(298, 562, 190, 50),
        "random_duel": pygame.Rect(96, 620, 190, 50),
        "campaign": pygame.Rect(298, 620, 190, 50),
        "language": pygame.Rect(SCREEN_WIDTH - 116, 24, 96, 34),
        "settings": pygame.Rect(388, 290, 124, 36),
        "weapon_drops": pygame.Rect(72, 288, 308, 40),
    }


MENU_FOCUS_ORDER = (
    "start", "pokedex", "duel", "effects", "ban", "faction", "win_rate",
    "random_duel", "campaign", "weapon_drops", "settings", "minus", "plus", "language",
)


def menu_move_focus(rects, current, direction):
    """按方向 / Tab 在主菜单按钮间移动键盘焦点，返回新的按钮名。

    direction: left / right / up / down / tab / shift_tab。
    方向键使用边缘间距 + 轴线重合度评分；找不到候选时保持当前焦点。
    """
    if current not in rects:
        current = "start" if "start" in rects else next(iter(rects), None)
    if current is None:
        return None
    if direction in ("tab", "shift_tab"):
        order = [name for name in MENU_FOCUS_ORDER if name in rects]
        order += [name for name in rects if name not in order]
        if not order:
            return current
        index = order.index(current)
        step = 1 if direction == "tab" else -1
        return order[(index + step) % len(order)]
    vectors = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
    if direction not in vectors:
        return current
    dx, dy = vectors[direction]
    current_rect = rects[current]
    best_name = None
    best_score = None
    for name, rect in rects.items():
        if name == current:
            continue
        if dx < 0:
            if rect.right > current_rect.left + 4:
                continue
            gap = current_rect.left - rect.right
            overlap = min(current_rect.bottom, rect.bottom) - max(current_rect.top, rect.top)
            secondary = abs(rect.centery - current_rect.centery)
        elif dx > 0:
            if rect.left < current_rect.right - 4:
                continue
            gap = rect.left - current_rect.right
            overlap = min(current_rect.bottom, rect.bottom) - max(current_rect.top, rect.top)
            secondary = abs(rect.centery - current_rect.centery)
        elif dy < 0:
            if rect.bottom > current_rect.top + 4:
                continue
            gap = current_rect.top - rect.bottom
            overlap = min(current_rect.right, rect.right) - max(current_rect.left, rect.left)
            secondary = abs(rect.centerx - current_rect.centerx)
        else:
            if rect.top < current_rect.bottom - 4:
                continue
            gap = rect.top - current_rect.bottom
            overlap = min(current_rect.right, rect.right) - max(current_rect.left, rect.left)
            secondary = abs(rect.centerx - current_rect.centerx)
        score = max(0, gap) + secondary * 0.6
        if overlap <= 0:
            score += 100
        if best_score is None or score < best_score:
            best_score = score
            best_name = name
    return best_name if best_name is not None else current


def draw_battle_end_button(surface, button_font, hover_active):
    button_rect = pygame.Rect(250, 610, 300, 74)
    button_color = MENU_BUTTON_HOVER if hover_active else MENU_BUTTON
    draw_panel(surface, button_rect, button_color, radius=14, shadow_offset=(3, 4))
    button_text = button_font.render("Back To Menu", True, TEXT_COLOR)
    surface.blit(button_text, button_text.get_rect(center=button_rect.center))
    return button_rect


def draw_result_summary(surface, title_font, body_font, game_state, panel_rect, close_rect):
    overlay = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
    overlay.fill((6, 10, 16, 150))
    surface.blit(overlay, (0, 0))

    draw_panel(surface, panel_rect, MENU_PANEL, accent_color=(255, 214, 120), radius=18, shadow_offset=(4, 6))

    winner = game_state.get("winner_character")
    title = title_font.render("本局结算", True, TEXT_COLOR)
    surface.blit(title, title.get_rect(center=(panel_rect.centerx, panel_rect.top + 28)))

    participants = list(game_state.get("battle_participants", game_state.get("characters", [])))
    alive_winner = winner if winner is not None and winner.alive else (next((c for c in participants if c.alive), None))

    # 冠军卡
    if alive_winner is not None:
        champ_rect = pygame.Rect(panel_rect.left + 24, panel_rect.top + 52, panel_rect.width - 48, 58)
        draw_panel(surface, champ_rect, (30, 38, 50), accent_color=(255, 214, 120), radius=10, shadow_offset=(2, 2))
        draw_character_icon(
            surface, alive_winner.job_name, alive_winner.shape, alive_winner.color,
            pygame.Rect(champ_rect.left + 4, champ_rect.top + 4, 60, champ_rect.height - 8),
        )
        name = body_font.render(f"冠军：{get_character_display_name(alive_winner)}", True, TEXT_COLOR)
        surface.blit(name, (champ_rect.left + 66, champ_rect.top + 6))
        stats_line = body_font.render(
            f"伤害 {int(alive_winner.damageDealt)}    承伤 {int(alive_winner.damageTaken)}    击杀 {int(getattr(alive_winner, 'kill_count', 0))}",
            True,
            (150, 214, 170),
        )
        surface.blit(stats_line, (champ_rect.left + 66, champ_rect.top + 32))

    # Top 3 排行
    cols = [
        ("伤害榜", "damageDealt", (220, 72, 72)),
        ("承伤榜", "damageTaken", (84, 150, 255)),
        ("击杀榜", "kill_count", (255, 214, 120)),
    ]
    for col_index, (label, attr, color) in enumerate(cols):
        col_rect = pygame.Rect(panel_rect.left + 18 + col_index * 178, panel_rect.top + 122, 166, 158)
        draw_panel(surface, col_rect, (24, 30, 40), border_color=(60, 70, 84), radius=10, shadow_offset=(1, 2))
        header = body_font.render(label, True, color)
        surface.blit(header, header.get_rect(center=(col_rect.centerx, col_rect.top + 18)))
        ranked = sorted(participants, key=lambda character: -float(getattr(character, attr, 0.0) or 0.0))
        for rank, character in enumerate(ranked[:3]):
            if character is None:
                continue
            item_y = col_rect.top + 42 + rank * 38
            rank_color = (255, 214, 120) if rank == 0 else (200, 208, 220)
            rank_text = body_font.render(f"{rank + 1}.", True, rank_color)
            surface.blit(rank_text, (col_rect.left + 6, item_y))
            name_text = body_font.render(truncate_text(get_character_display_name(character), body_font, 58), True, TEXT_COLOR)
            surface.blit(name_text, (col_rect.left + 48, item_y))
            value_text = body_font.render(str(int(round(float(getattr(character, attr, 0.0))))), True, color)
            surface.blit(value_text, value_text.get_rect(right=col_rect.right - 10, centery=item_y + 10))
            draw_character_icon(
                surface, character.job_name, character.shape, character.color,
                pygame.Rect(col_rect.left + 22, item_y - 1, 24, 26),
            )

    # MVP
    best = max(participants, key=lambda character: float(getattr(character, "damageDealt", 0.0) or 0.0), default=None)
    if best is not None:
        mvp_rect = pygame.Rect(panel_rect.left + 24, panel_rect.top + 292, panel_rect.width - 48, 40)
        draw_panel(surface, mvp_rect, (30, 36, 44), border_color=(74, 82, 92), radius=8, shadow_offset=(1, 1))
        mvp_text = body_font.render(f"MVP：{get_character_display_name(best)}（最高输出 {int(best.damageDealt)}）", True, (150, 214, 170))
        surface.blit(mvp_text, mvp_text.get_rect(center=mvp_rect.center))

    # 押注结果
    bet_job = game_state.get("bet_job")
    if bet_job:
        bet_rect = pygame.Rect(panel_rect.left + 24, panel_rect.top + 340, panel_rect.width - 48, 38)
        bet_winner = alive_winner is not None and alive_winner.job_name == bet_job
        fill = (36, 52, 44) if bet_winner else (46, 40, 34)
        border = (120, 210, 160) if bet_winner else (190, 150, 90)
        draw_panel(surface, bet_rect, fill, border_color=border, radius=8, shadow_offset=(1, 1))
        if bet_winner:
            bet_text = body_font.render(f"🏆 押注命中！{get_character_display_name(alive_winner)} 如你所料", True, (255, 214, 120))
        else:
            bet_name = get_pokedex_data(bet_job).get("display_name", bet_job)
            bet_text = body_font.render(f"押注落空：你押的是 {bet_name}", True, (200, 208, 220))
        surface.blit(bet_text, bet_text.get_rect(center=bet_rect.center))

    draw_panel(surface, close_rect, MENU_BUTTON_HOVER, radius=10, shadow_offset=(2, 2))
    close_text = body_font.render("关闭", True, TEXT_COLOR)
    surface.blit(close_text, close_text.get_rect(center=close_rect.center))


def draw_pause_menu(surface, title_font, subtitle_font, button_font, hover_name):
    overlay = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT), pygame.SRCALPHA)
    overlay.fill((6, 10, 16, 180))
    surface.blit(overlay, (0, 0))

    panel_rect = pygame.Rect(200, 220, 400, 280)
    resume_rect = pygame.Rect(250, 320, 300, 68)
    menu_rect = pygame.Rect(250, 404, 300, 68)
    draw_panel(surface, panel_rect, MENU_PANEL, accent_color=(100, 130, 178), radius=18)

    title = title_font.render("Game Paused", True, TEXT_COLOR)
    subtitle = subtitle_font.render("Press Esc to resume or choose an option", True, (180, 192, 208))
    surface.blit(title, title.get_rect(center=(SCREEN_WIDTH // 2, 266)))
    surface.blit(subtitle, subtitle.get_rect(center=(SCREEN_WIDTH // 2, 294)))

    resume_color = MENU_BUTTON_HOVER if hover_name == "resume" else MENU_ACCENT
    menu_color = MENU_BUTTON_HOVER if hover_name == "menu" else MENU_BUTTON
    draw_panel(surface, resume_rect, resume_color, radius=14, shadow_offset=(2, 3))
    draw_panel(surface, menu_rect, menu_color, radius=14, shadow_offset=(2, 3))

    resume_text = button_font.render("Resume Game", True, TEXT_COLOR)
    menu_text = button_font.render("Back To Menu", True, TEXT_COLOR)
    surface.blit(resume_text, resume_text.get_rect(center=resume_rect.center))
    surface.blit(menu_text, menu_text.get_rect(center=menu_rect.center))
    return {"resume": resume_rect, "menu": menu_rect}




def draw_pokedex(screen, title_font, subtitle_font, body_font, button_font, selected_name, list_scroll_offset, detail_scroll_offset, hover_name, search_query="", stats=None, ordered_names=None, cached_detail=None, list_thumb_dragging=False, sort_mode="number"):
    menu_art.draw_app_backdrop(screen)

    draw_screen_heading(screen, title_font, i18n.t("pokedex.title"), center_y=48)

    progress_text = subtitle_font.render(i18n.t("pokedex.collected", len(CHARACTER_DATA), len(JOB_DEFS)), True, (150, 164, 180))
    screen.blit(progress_text, progress_text.get_rect(midtop=(SCREEN_WIDTH // 2, 86)))

    ordered = ordered_names if ordered_names is not None else get_pokedex_ordered_names()
    filtered = filter_pokedex_names(ordered, search_query)
    entries = pokedex_layout_entries(filtered, grouped=(sort_mode == "job"))

    search_rect = pygame.Rect(36, 112, 240, 34)
    sort_rect = pygame.Rect(36, 150, 240, 26)
    list_panel = pygame.Rect(36, 182, 240, 528)
    detail_panel = pygame.Rect(300, 104, 464, 668)
    return_rect = pygame.Rect(36, 722, 220, 40)
    draw_panel(screen, search_rect, MENU_PANEL, border_color=(74, 82, 92), radius=10, shadow_offset=(1, 1))
    # 排序切换按钮（按编号 / 按职位）
    draw_panel(screen, sort_rect, (26, 34, 44), border_color=(96, 132, 168), radius=8, shadow_offset=(1, 1))
    sort_label = "排序：按编号（点击切换）" if sort_mode == "number" else "排序：按职位（点击切换）"
    sort_text = subtitle_font.render(sort_label, True, (208, 224, 240))
    screen.blit(sort_text, sort_text.get_rect(center=sort_rect.center))
    draw_panel(screen, list_panel, MENU_PANEL, radius=16)
    draw_panel(screen, detail_panel, (18, 24, 32), accent_color=(84, 128, 184), radius=16)
    draw_panel(screen, return_rect, MENU_BUTTON_HOVER if hover_name == "return" else MENU_BUTTON, radius=12, shadow_offset=(2, 2))

    search_text = search_query if search_query else i18n.t("pokedex.search")
    search_color = TEXT_COLOR if search_query else (110, 124, 140)
    search_surface = body_font.render(search_text, True, search_color)
    screen.blit(search_surface, (search_rect.left + 12, search_rect.centery - search_surface.get_height() // 2))

    return_text = body_font.render(i18n.t("common.return"), True, TEXT_COLOR)
    screen.blit(return_text, return_text.get_rect(center=return_rect.center))

    row_h = 44
    header_h = 22
    list_top = list_panel.top + 12
    item_rects = {}
    previous_clip = screen.get_clip()
    screen.set_clip(list_panel)
    y = list_top - list_scroll_offset
    for entry_type, value in entries:
        if entry_type == "header":
            if y < list_panel.top - 10 or y + header_h > list_panel.bottom - 8:
                y += header_h
                continue
            header_surface = body_font.render(value, True, (130, 142, 158))
            screen.blit(header_surface, (list_panel.left + 14, y))
            y += header_h
            continue
        name = value
        item_rect = pygame.Rect(list_panel.left + 10, y, list_panel.width - 20, row_h - 6)
        if item_rect.bottom < list_panel.top + 6 or item_rect.top > list_panel.bottom - 6:
            y += row_h
            continue
        item_rects[name] = item_rect
        if name == selected_name:
            color = MENU_ACCENT
        elif hover_name == name:
            color = MENU_BUTTON_HOVER
        else:
            color = MENU_BUTTON
        draw_panel(screen, item_rect, color, border_color=(74, 82, 92), radius=10, shadow_offset=(1, 1))
        localized = get_pokedex_data(name)
        num = get_role_display_number(name)
        draw_character_icon(
            screen, name, localized["shape"], localized["color"],
            pygame.Rect(item_rect.left + 6, item_rect.top + 2, 38, item_rect.height - 4),
        )
        if num is not None:
            num_surface = body_font.render(f"#{num:02d}", True, (140, 152, 168))
            screen.blit(num_surface, (item_rect.left + 46, item_rect.centery - num_surface.get_height() // 2 + 1))
        # 定位标签固定最右
        category = localized.get("display_category_short") or localized.get("category") or i18n.t("category.damage.short")
        cat_color = POKEDEX_CATEGORY_COLORS.get(category, (196, 208, 224))
        cat_surface = subtitle_font.render(category, True, cat_color)
        cat_rect = cat_surface.get_rect(right=item_rect.right - 10, centery=item_rect.centery)
        screen.blit(cat_surface, cat_rect)
        # 名字：在「编号之后 ~ 定位标签之前」的宽度内自动截断（超长以省略号收尾）
        name_left = item_rect.left + (92 if num is not None else 56)
        name_limit = cat_rect.left - 6
        avail = max(24, name_limit - name_left)
        display_name = localized["display_name"]
        if body_font.size(display_name)[0] > avail:
            display_name = display_name + "…"
            while len(display_name) > 1 and body_font.size(display_name)[0] > avail:
                display_name = display_name[:-2] + "…"
        name_text = body_font.render(display_name, True, TEXT_COLOR)
        screen.blit(name_text, (name_left, item_rect.centery - name_text.get_height() // 2))
        y += row_h

    screen.set_clip(previous_clip)
    content_h = sum(header_h if t == "header" else row_h for t, _ in entries)
    visible_h = list_panel.height - 24
    list_max_scroll = max(0, content_h - visible_h)
    # 列表右侧滑动条：轨道 + 滑块（与擂台选人同款交互，几何返回给循环层做拖动/点轨道跳转）
    track_rect = None
    thumb_rect = None
    if list_max_scroll > 0:
        bar_left = list_panel.right - 14
        bar_width = 8
        track_rect = pygame.Rect(bar_left, list_panel.top + 8, bar_width, list_panel.height - 16)
        thumb_h = max(18, int(visible_h * visible_h / content_h))
        thumb_y = track_rect.top + int((track_rect.height - thumb_h) * list_scroll_offset / list_max_scroll)
        thumb_rect = pygame.Rect(bar_left, thumb_y, bar_width, thumb_h)
        pygame.draw.rect(screen, (44, 56, 72), track_rect, border_radius=4)
        thumb_color = (176, 205, 240) if list_thumb_dragging else (128, 148, 172)
        pygame.draw.rect(screen, thumb_color, thumb_rect, border_radius=4)

    if cached_detail is not None:
        detail_surface, detail_viewport, detail_max_scroll = cached_detail
    else:
        data = get_pokedex_data(selected_name)
        detail_surface, detail_viewport, detail_max_scroll = build_pokedex_detail_surface(detail_panel, data, subtitle_font, body_font, stats=stats)
    clamped_detail_scroll = int(clamp(detail_scroll_offset, 0, detail_max_scroll))
    screen.blit(
        detail_surface,
        detail_viewport,
        area=pygame.Rect(0, clamped_detail_scroll, detail_viewport.width, detail_viewport.height),
    )
    if detail_max_scroll > 0:
        track = pygame.Rect(detail_panel.right - 8, detail_panel.top + 8, 4, detail_panel.height - 16)
        thumb_h = max(16, int(detail_viewport.height * detail_viewport.height / (detail_viewport.height + detail_max_scroll)))
        thumb_y = track.top + int((track.height - thumb_h) * clamped_detail_scroll / max(1, detail_max_scroll))
        pygame.draw.rect(screen, (60, 72, 88), track, border_radius=2)
        pygame.draw.rect(screen, (130, 148, 172), pygame.Rect(track.left, thumb_y, 4, thumb_h), border_radius=2)

    if search_query:
        count_text = body_font.render(f"{len(filtered)} 条结果", True, (140, 152, 168))
        screen.blit(count_text, count_text.get_rect(bottomright=(list_panel.right - 28, list_panel.bottom - 10)))

    return return_rect, item_rects, list_panel, detail_panel, row_h, detail_max_scroll, track_rect, thumb_rect


def draw_effectdex(screen, title_font, subtitle_font, body_font, button_font, selected_name, list_scroll_offset, detail_scroll_offset, hover_name):
    menu_art.draw_app_backdrop(screen)

    draw_screen_heading(screen, title_font, EFFECT_UI_TEXT["title"], center_y=54)

    list_panel = pygame.Rect(36, 104, 240, 620)
    detail_panel = pygame.Rect(300, 104, 464, 620)
    return_rect = pygame.Rect(36, 734, 220, 40)
    draw_panel(screen, list_panel, MENU_PANEL, radius=16)
    draw_panel(screen, detail_panel, (18, 24, 32), accent_color=(84, 128, 184), radius=16)
    draw_panel(screen, return_rect, MENU_BUTTON_HOVER if hover_name == "return" else MENU_BUTTON, radius=12, shadow_offset=(2, 2))

    return_text = body_font.render(i18n.t("common.return"), True, TEXT_COLOR)
    screen.blit(return_text, return_text.get_rect(center=return_rect.center))

    item_height = 52
    list_top = list_panel.top + 18
    visible_width = list_panel.width - 24
    item_rects = {}
    keys = list(EFFECT_DATA.keys())
    for index, key in enumerate(keys):
        y = list_top + index * item_height - list_scroll_offset
        item_rect = pygame.Rect(list_panel.left + 12, y, visible_width, item_height - 6)
        item_rects[key] = item_rect
        if item_rect.bottom < list_panel.top + 10 or item_rect.top > list_panel.bottom - 10:
            continue
        effect = get_effect_data(key)
        if key == selected_name:
            color = MENU_ACCENT
        elif hover_name == key:
            color = MENU_BUTTON_HOVER
        else:
            color = MENU_BUTTON
        draw_panel(screen, item_rect, color, border_color=(74, 82, 92), radius=10, shadow_offset=(1, 1))
        dot_center = (item_rect.left + 16, item_rect.centery)
        pygame.draw.circle(screen, effect["category_color"], dot_center, 6)
        pygame.draw.circle(screen, BORDER_COLOR, dot_center, 6, 1)
        name_text = body_font.render(effect["display_name"], True, TEXT_COLOR)
        screen.blit(name_text, (item_rect.left + 30, item_rect.centery - name_text.get_height() // 2))

    data = get_effect_data(selected_name)
    detail_surface, detail_viewport, detail_max_scroll = build_effect_detail_surface(detail_panel, data, subtitle_font, body_font)
    clamped_detail_scroll = int(clamp(detail_scroll_offset, 0, detail_max_scroll))
    screen.blit(
        detail_surface,
        detail_viewport,
        area=pygame.Rect(0, clamped_detail_scroll, detail_viewport.width, detail_viewport.height),
    )

    return return_rect, item_rects, list_panel, detail_panel, item_height, detail_max_scroll


def draw_win_rate_screen(screen, title_font, subtitle_font, body_font, button_font, hover_name, scroll_offset, stats):
    menu_art.draw_app_backdrop(screen)

    draw_screen_heading(screen, title_font, "胜率", center_y=52)
    subtitle = subtitle_font.render("统计每个角色的场次、获胜次数与胜率", True, (180, 192, 208))
    screen.blit(subtitle, subtitle.get_rect(center=(SCREEN_WIDTH // 2, 84)))

    top_three_jobs = set(get_top_three_jobs(stats, min_matches=3))

    panel_rect = pygame.Rect(36, 116, 728, 608)
    return_rect = pygame.Rect(36, 734, 220, 40)
    draw_panel(screen, panel_rect, MENU_PANEL, accent_color=(84, 128, 184), radius=16)
    draw_panel(screen, return_rect, MENU_BUTTON_HOVER if hover_name == "return" else MENU_BUTTON, radius=12, shadow_offset=(2, 2))

    return_text = body_font.render("返回开始界面", True, TEXT_COLOR)
    screen.blit(return_text, return_text.get_rect(center=return_rect.center))

    header_y = panel_rect.top + 18
    columns = {
        "name": panel_rect.left + 26,
        "matches": panel_rect.left + 390,
        "wins": panel_rect.left + 505,
        "rate": panel_rect.left + 620,
    }
    header_color = (168, 184, 206)
    screen.blit(subtitle_font.render("角色", True, header_color), (columns["name"], header_y))
    screen.blit(subtitle_font.render("场次", True, header_color), (columns["matches"], header_y))
    screen.blit(subtitle_font.render("获胜", True, header_color), (columns["wins"], header_y))
    screen.blit(subtitle_font.render("胜率", True, header_color), (columns["rate"], header_y))
    pygame.draw.line(screen, BORDER_COLOR, (panel_rect.left + 16, header_y + 28), (panel_rect.right - 16, header_y + 28), 1)

    row_height = 40
    list_top = header_y + 40
    visible_rows = max(1, (panel_rect.height - 72) // row_height)
    rows = build_win_rate_rows(body_font, stats)
    max_scroll = max(0, len(rows) - visible_rows)
    scroll_offset = int(clamp(scroll_offset, 0, max_scroll))

    for index, row in enumerate(rows[scroll_offset : scroll_offset + visible_rows]):
        row_y = list_top + index * row_height
        row_rect = pygame.Rect(panel_rect.left + 14, row_y, panel_rect.width - 28, row_height - 4)
        fill = (26, 32, 42) if index % 2 == 0 else (22, 28, 36)
        draw_panel(screen, row_rect, fill, border_color=(46, 52, 64), radius=10, shadow_offset=(1, 1))

        is_top_three = row["job_name"] in top_three_jobs
        draw_character_icon(
            screen, row["job_name"], row["shape"], row["color"],
            pygame.Rect(row_rect.left + 20, row_rect.top + 2, 28, row_rect.height - 4),
        )
        if is_top_three:
            crown_points = [
                (row_rect.left + 6, row_rect.top + 8),
                (row_rect.left + 9, row_rect.top + 15),
                (row_rect.left + 12, row_rect.top + 9),
                (row_rect.left + 15, row_rect.top + 16),
                (row_rect.left + 18, row_rect.top + 9),
                (row_rect.left + 20, row_rect.top + 14),
            ]
            pygame.draw.polygon(screen, (255, 208, 54), crown_points)
        name_text = truncate_text(row["display_name"], body_font, 290)
        name_color = (255, 214, 120) if is_top_three else TEXT_COLOR
        screen.blit(body_font.render(name_text, True, name_color), (row_rect.left + 52, row_rect.top + 8))
        screen.blit(body_font.render(str(row["matches"]), True, TEXT_COLOR), (columns["matches"], row_rect.top + 8))
        screen.blit(body_font.render(str(row["wins"]), True, TEXT_COLOR), (columns["wins"], row_rect.top + 8))
        rate_text = f"{row['win_rate']:.1f}%"
        rate_color = (255, 208, 54) if is_top_three else (MENU_ACCENT if row["matches"] > 0 else (132, 144, 160))
        screen.blit(body_font.render(rate_text, True, rate_color), (columns["rate"], row_rect.top + 8))

    return return_rect, max_scroll


# ===== 闯关模式选择界面按钮 =====
CAMPAIGN_MODE_BACK = pygame.Rect(180, 610, 240, 40)
CAMPAIGN_MODE_BOSSDEX = pygame.Rect(460, 610, 240, 40)


def draw_campaign_mode(screen, title_font, subtitle_font, body_font, button_font, progress):
    """闯关模式选择：普通 / 肉鸽。"""
    from game import campaign as campaign_mod

    menu_art.draw_app_backdrop(screen)
    draw_screen_heading(screen, title_font, "闯关模式", center_y=90)

    cards = [
        (campaign_mod.CAMPAIGN_MODE_NORMAL, pygame.Rect(70, 190, 330, 320)),
        (campaign_mod.CAMPAIGN_MODE_ROGUELIKE, pygame.Rect(440, 190, 330, 320)),
    ]
    for mode, rect in cards:
        name, stages, desc = campaign_mod.CAMPAIGN_MODES[mode]
        accent = (150, 214, 170) if mode == campaign_mod.CAMPAIGN_MODE_NORMAL else (200, 150, 240)
        draw_panel(screen, rect, MENU_BUTTON, accent_color=accent, radius=16, shadow_offset=(3, 4))
        name_surface = button_font.render(name, True, accent)
        screen.blit(name_surface, name_surface.get_rect(center=(rect.centerx, rect.top + 46)))
        stage_surface = subtitle_font.render("共 %d 关" % stages, True, (240, 226, 180))
        screen.blit(stage_surface, stage_surface.get_rect(center=(rect.centerx, rect.top + 86)))
        y = rect.top + 126
        for line in wrap_text(desc, body_font, rect.width - 44):
            line_surface = body_font.render(line, True, TEXT_COLOR)
            screen.blit(line_surface, line_surface.get_rect(center=(rect.centerx, y)))
            y += 26

    info = subtitle_font.render(
        "历史最高：第 %d 关   通关次数：%d   挑战次数：%d"
        % (int(progress.get("best_stage", 0)), int(progress.get("clears", 0)), int(progress.get("runs", 0))),
        True,
        (150, 164, 180),
    )
    screen.blit(info, info.get_rect(center=(SCREEN_WIDTH // 2, 556)))

    draw_panel(screen, CAMPAIGN_MODE_BOSSDEX, MENU_BUTTON, accent_color=(208, 116, 96), radius=10, shadow_offset=(2, 2))
    bossdex_text = subtitle_font.render("BOSS 图鉴", True, (246, 196, 168))
    screen.blit(bossdex_text, bossdex_text.get_rect(center=CAMPAIGN_MODE_BOSSDEX.center))

    back_rect = CAMPAIGN_MODE_BACK
    draw_panel(screen, back_rect, MENU_BUTTON, radius=10, shadow_offset=(2, 2))
    back_text = subtitle_font.render("返回主菜单", True, TEXT_COLOR)
    screen.blit(back_text, back_text.get_rect(center=back_rect.center))


def campaign_relic_layout(choices):
    """计算藏品/奖励卡片布局：4 选 1 等宽卡片自动收缩，保证全部位于 880 画面内。"""
    count = max(0, len(choices))
    card_h = 300
    if count <= 0:
        return [], 0, card_h, 0, SCREEN_WIDTH // 2
    margin = 32
    gap = 26
    card_w = 250
    available = SCREEN_WIDTH - margin * 2
    if count * card_w + (count - 1) * gap > available:
        gap = 14 if count >= 4 else 18
        card_w = max(120, (available - (count - 1) * gap) // count)
    total = count * card_w + (count - 1) * gap
    left = (SCREEN_WIDTH - total) // 2
    rects = [
        pygame.Rect(left + index * (card_w + gap), 150, card_w, card_h)
        for index in range(count)
    ]
    return rects, card_w, card_h, gap, left


def draw_campaign_relic(screen, title_font, subtitle_font, body_font, button_font, stage_index, choices, relics, group_label="", party_jobs=None):
    """关卡奖励选择：藏品卡片（增益+减益双栏）、增益卡片（纯正面）、随机英雄卡片。"""
    from game import campaign as campaign_mod

    menu_art.draw_app_backdrop(screen)
    layer_label = campaign_mod.stage_label(stage_index) if hasattr(campaign_mod, "stage_label") else ("第 %d 关" % stage_index)
    draw_screen_heading(
        screen, title_font, "%s 通过 · %s" % (layer_label, group_label or "选择奖励"),
        center_y=68, color=(222, 198, 250),
    )

    rects, card_w, card_h, gap, left = campaign_relic_layout(choices)
    for index, entry in enumerate(choices):
        bullet_title = None
        bullet_text = None
        bullet_color = None
        gain = ""
        cost = ""
        if isinstance(entry, tuple) and len(entry) >= 3 and entry[0] == campaign_mod.UPGRADE_OFFER_KEY:
            upgrade_slot, upgrade_stat = entry[1], entry[2]
            stat_name, stat_amount = campaign_mod.UPGRADE_STATS[upgrade_stat]
            slot_job = None
            if party_jobs and upgrade_slot < len(party_jobs):
                slot_job = party_jobs[upgrade_slot]
            slot_name = get_pokedex_data(slot_job).get("display_name", slot_job) if slot_job else "随机角色"
            headline = "随机强化"
            accent = (255, 196, 120)
            bullet_title = "强化对象"
            bullet_text = "%s · %s +%d%%" % (slot_name, stat_name, round(stat_amount * 100))
            bullet_color = (255, 226, 160)
        elif isinstance(entry, tuple):
            hero_job = entry[1]
            hero_data = get_pokedex_data(hero_job)
            headline = "随机英雄"
            accent = (150, 214, 200)
            bullet_title = "获得英雄"
            bullet_text = hero_data.get("display_name", hero_job)
            bullet_color = (170, 232, 200)
        elif entry in campaign_mod.RELIC_DEFS:
            key = entry
            headline, gain, cost, _effects = campaign_mod.RELIC_DEFS[key]
            accent = (255, 214, 120)
            bullet_title = None
            bullet_text = None
            bullet_color = None
        else:
            key = entry
            buff_name, buff_desc, _kind = campaign_mod.BUFF_DEFS[key]
            headline = buff_name
            accent = (255, 214, 120)
            gain = buff_desc
            cost = ""
        rect = rects[index]
        draw_panel(screen, rect, MENU_BUTTON, accent_color=(200, 150, 240), radius=16, shadow_offset=(3, 4))
        name_surface = button_font.render(headline, True, accent)
        screen.blit(name_surface, name_surface.get_rect(center=(rect.centerx, rect.top + 46)))

        y = rect.top + 96
        if bullet_title is not None:
            # 英雄卡：单段说明，居中
            head_surface = subtitle_font.render(bullet_title, True, (150, 214, 200))
            screen.blit(head_surface, head_surface.get_rect(center=(rect.centerx, y)))
            y += 34
            for line in wrap_text(bullet_text, button_font, card_w - 40):
                line_surface = button_font.render(line, True, (255, 214, 120))
                screen.blit(line_surface, line_surface.get_rect(center=(rect.centerx, y + 12)))
                y += 38
        else:
            # 增益说明（绿色）
            gain_surface = subtitle_font.render("效果", True, (150, 230, 170))
            screen.blit(gain_surface, gain_surface.get_rect(center=(rect.centerx, y)))
            y += 30
            for line in wrap_text(gain, body_font, card_w - 40):
                line_surface = body_font.render(line, True, (170, 232, 190))
                screen.blit(line_surface, line_surface.get_rect(center=(rect.centerx, y)))
                y += 26
            if cost:
                # 只有藏品才有减益栏
                y += 16
                cost_surface = subtitle_font.render("代价", True, (230, 140, 140))
                screen.blit(cost_surface, cost_surface.get_rect(center=(rect.centerx, y)))
                y += 30
                for line in wrap_text(cost, body_font, card_w - 40):
                    line_surface = body_font.render(line, True, (232, 160, 160))
                    screen.blit(line_surface, line_surface.get_rect(center=(rect.centerx, y)))
                    y += 26

    owned = subtitle_font.render(
        "已持有藏品：%s" % ("、".join(campaign_mod.RELIC_DEFS[k][0] for k in relics) if relics else "无"),
        True,
        (150, 164, 180),
    )
    screen.blit(owned, owned.get_rect(center=(SCREEN_WIDTH // 2, 494)))

    skip_rect = pygame.Rect(SCREEN_WIDTH // 2 - 170, 526, 340, 46)
    hovered = skip_rect.collidepoint(pygame.mouse.get_pos())
    draw_panel(screen, skip_rect, MENU_BUTTON_HOVER if hovered else MENU_BUTTON, radius=10, shadow_offset=(2, 2))
    skip_text = subtitle_font.render("放弃选择（直接前往下一关）", True, TEXT_COLOR)
    screen.blit(skip_text, skip_text.get_rect(center=skip_rect.center))


def draw_campaign_result(screen, title_font, subtitle_font, body_font, button_font, cleared, stage_reached, total_stages, buffs, relics):
    """通关结算面板。"""
    from game import campaign as campaign_mod

    menu_art.draw_app_backdrop(screen)
    accent = (255, 214, 120) if cleared else (224, 120, 120)
    draw_screen_heading(
        screen, title_font, "恭喜通关！" if cleared else "闯关失败",
        center_y=110, color=accent,
    )

    panel = pygame.Rect(140, 170, 600, 380)
    draw_panel(screen, panel, MENU_PANEL, accent_color=accent, radius=16, shadow_offset=(3, 4))
    lines = [
        "到达关卡：第 %d / %d 关" % (stage_reached, total_stages),
        "已选增益：%s" % ("、".join(campaign_mod.BUFF_DEFS[k][0] for k in buffs) if buffs else "无"),
        "持有藏品：%s" % ("、".join(campaign_mod.RELIC_DEFS[k][0] for k in relics) if relics else "无"),
    ]
    y = panel.top + 44
    for line in lines:
        for wrapped in wrap_text(line, subtitle_font, panel.width - 60):
            surface = subtitle_font.render(wrapped, True, (206, 216, 230))
            screen.blit(surface, (panel.left + 30, y))
            y += 32

    back_rect = pygame.Rect(244, 590, 312, 46)
    draw_panel(screen, back_rect, MENU_ACCENT, radius=12, shadow_offset=(2, 3))
    back_text = subtitle_font.render("返回主菜单", True, TEXT_COLOR)
    screen.blit(back_text, back_text.get_rect(center=back_rect.center))


# ===== BOSS 图鉴 =====
CAMPAIGN_BOSSDEX_LIST = pygame.Rect(48, 116, 320, 540)
CAMPAIGN_BOSSDEX_DETAIL = pygame.Rect(388, 116, 444, 540)
CAMPAIGN_BOSSDEX_BACK = pygame.Rect(244, 676, 312, 40)
CAMPAIGN_BOSSDEX_ART = pygame.Rect(244, 724, 312, 40)
CAMPAIGN_BOSSDEX_CARD_H = 100
CAMPAIGN_BOSSDEX_CARD_GAP = 10
CAMPAIGN_BOSSDEX_PAD = 12


def campaign_bossdex_layout(entry_count):
    """统一计算 BOSS 图鉴的卡片矩形、滚动范围与滚动条，绘制与点击共用。"""
    list_panel = CAMPAIGN_BOSSDEX_LIST
    view_h = list_panel.height - CAMPAIGN_BOSSDEX_PAD * 2
    total_h = entry_count * CAMPAIGN_BOSSDEX_CARD_H + max(0, entry_count - 1) * CAMPAIGN_BOSSDEX_CARD_GAP
    max_scroll = max(0, total_h - view_h)
    track = pygame.Rect(list_panel.right - 12, list_panel.top + 8, 8, list_panel.height - 16)
    thumb_h = max(30, int(round(track.height * min(1.0, view_h / max(1, total_h)))))
    return {
        "list": list_panel,
        "detail": CAMPAIGN_BOSSDEX_DETAIL,
        "back": CAMPAIGN_BOSSDEX_BACK,
        "art": CAMPAIGN_BOSSDEX_ART,
        "view_h": view_h,
        "total_h": total_h,
        "max_scroll": max_scroll,
        "track": track,
        "thumb_h": thumb_h,
        "card_h": CAMPAIGN_BOSSDEX_CARD_H,
        "card_gap": CAMPAIGN_BOSSDEX_CARD_GAP,
        "pad": CAMPAIGN_BOSSDEX_PAD,
    }


def campaign_bossdex_card_rect(layout, index, scroll):
    """第 index 张卡片的屏幕矩形（可为负，调用方需自行裁剪判断）。"""
    top = layout["list"].top + layout["pad"] + index * (layout["card_h"] + layout["card_gap"]) - scroll
    return pygame.Rect(layout["list"].left + layout["pad"], top, layout["list"].width - layout["pad"] * 2 - 10, layout["card_h"])


def campaign_bossdex_thumb_rect(layout, scroll):
    track = layout["track"]
    if layout["max_scroll"] <= 0:
        return pygame.Rect(track.left, track.top, track.width, track.height)
    ratio = max(0.0, min(1.0, scroll / layout["max_scroll"]))
    top = track.top + int(round((track.height - layout["thumb_h"]) * ratio))
    return pygame.Rect(track.left, top, track.width, layout["thumb_h"])


def draw_campaign_bossdex(screen, title_font, subtitle_font, body_font, button_font, entries, selected_index, scroll):
    """BOSS 图鉴：左侧可滚动列表，右侧详细数值与机制。"""
    menu_art.draw_app_backdrop(screen)
    draw_screen_heading(screen, title_font, "BOSS 图鉴", center_y=62)
    hint = subtitle_font.render("滚轮或拖动滚动条查看 · 点击左侧卡片切换详情", True, (150, 164, 180))
    screen.blit(hint, hint.get_rect(center=(SCREEN_WIDTH // 2, 94)))

    layout = campaign_bossdex_layout(len(entries))
    list_panel = layout["list"]
    detail_panel = layout["detail"]

    draw_panel(screen, list_panel, MENU_PANEL, radius=14)
    draw_panel(screen, detail_panel, (18, 24, 32), accent_color=(208, 116, 96), radius=14, shadow_offset=(2, 3))

    # 左侧卡片
    previous_clip = screen.get_clip()
    screen.set_clip(list_panel)
    for index, entry in enumerate(entries):
        card = campaign_bossdex_card_rect(layout, index, scroll)
        selected = index == selected_index
        accent = (236, 152, 112) if selected else (150, 96, 84)
        fill = (46, 34, 32) if selected else MENU_BUTTON
        draw_panel(screen, card, fill, accent_color=accent, radius=10, shadow_offset=(1, 1))
        thumb = pygame.Rect(card.left + 10, card.top + 9, 62, 82)
        pygame.draw.rect(screen, (24, 20, 26), thumb.inflate(4, 4), border_radius=5)
        portrait_drawn = boss_art.draw_boss_portrait(screen, entry["key"], thumb)
        pygame.draw.rect(screen, accent if selected else (96, 76, 70), thumb.inflate(4, 4), 1, border_radius=5)
        text_x = card.left + (82 if portrait_drawn is not None else 14)
        name_surface = subtitle_font.render(entry["name"], True, (255, 214, 180) if selected else (232, 208, 190))
        screen.blit(name_surface, (text_x, card.top + 10))
        badge = pygame.Rect(card.right - 58, card.top + 10, 46, 18)
        pygame.draw.rect(screen, (198, 84, 72), badge, border_radius=4)
        badge_text = body_font.render("BOSS", True, (255, 236, 230))
        screen.blit(badge_text, badge_text.get_rect(center=badge.center))
        stat_text = "生命 %d   攻击 %d" % (int(entry["hp"]), int(entry["attack"]))
        stat_surface = body_font.render(stat_text, True, (196, 214, 200))
        screen.blit(stat_surface, (text_x, card.top + 38))
        detail_line = "攻速 %.2fs   移速 %d" % (entry["interval"], int(entry["speed"]))
        detail_surface = body_font.render(detail_line, True, (150, 172, 186))
        screen.blit(detail_surface, (text_x, card.top + 60))
        if entry["parts"]:
            parts_text = body_font.render("含 %d 个部件" % len(entry["parts"]), True, (196, 168, 236))
            screen.blit(parts_text, (text_x, card.top + 80))
    screen.set_clip(previous_clip)

    # 滚动条
    if layout["max_scroll"] > 0:
        pygame.draw.rect(screen, (30, 38, 48), layout["track"], border_radius=4)
        thumb = campaign_bossdex_thumb_rect(layout, scroll)
        pygame.draw.rect(screen, (110, 170, 220), thumb, border_radius=4)

    # 右侧详情
    if entries:
        entry = entries[max(0, min(selected_index, len(entries) - 1))]
        cursor_x = detail_panel.left + 22
        cursor_y = detail_panel.top + 18
        name_surface = button_font.render(entry["name"], True, (255, 220, 190))
        screen.blit(name_surface, (cursor_x, cursor_y))
        cursor_y += name_surface.get_height() + 6
        sub = body_font.render("BOSS ｜ 体型 ×%.1f ｜ %s" % (
            entry["radius_scale"], "近战" if entry["attack_type"] == "melee" else "远程"), True, (176, 150, 140))
        screen.blit(sub, (cursor_x, cursor_y))
        cursor_y += 30

        rows = [
            ("生命", "%d" % int(entry["hp"])),
            ("攻击力", "%d" % int(entry["attack"])),
            ("攻速", "%.2f 秒/次" % entry["interval"]),
            ("移速", "%d" % int(entry["speed"]) if entry["speed"] > 0 else "0（不可移动）"),
            ("攻击距离", "%d" % int(entry["attack_range"])),
            ("物理承伤", "%d%%（减伤 %d%%）" % (
                round(entry["phys"] * 100), round((1.0 - entry["phys"]) * 100))),
            ("法术承伤", "%d%%（减伤 %d%%）" % (
                round(entry["spell"] * 100), round((1.0 - entry["spell"]) * 100))),
        ]
        for label, value in rows:
            label_surface = body_font.render(label + "：", True, (150, 166, 182))
            screen.blit(label_surface, (cursor_x, cursor_y))
            value_surface = body_font.render(value, True, (216, 228, 240))
            screen.blit(value_surface, (cursor_x + 96, cursor_y))
            cursor_y += 24

        cursor_y += 8
        mech_title = body_font.render("机制", True, (240, 186, 140))
        screen.blit(mech_title, (cursor_x, cursor_y))
        cursor_y += 24
        for line in entry["mechanics"]:
            chunks = wrap_text(line, body_font, detail_panel.width - 55)
            for order, wrapped in enumerate(chunks):
                prefix = "· " if order == 0 else "   "
                if cursor_y + 20 > detail_panel.bottom - 12:
                    break
                line_surface = body_font.render(prefix + wrapped, True, (204, 214, 226))
                screen.blit(line_surface, (cursor_x, cursor_y))
                cursor_y += 19
            cursor_y += 2
        if cursor_y + 20 <= detail_panel.bottom - 12:
            note = body_font.render("出现：每轮随机抽取 4 个，分布在 4 层 BOSS 关", True, (150, 166, 182))
            screen.blit(note, (cursor_x, cursor_y + 4))
        cursor_y += 24

        if entry["parts"]:
            cursor_y += 6
            part_title = body_font.render("部件", True, (200, 168, 240))
            screen.blit(part_title, (cursor_x, cursor_y))
            cursor_y += 24
            for part in entry["parts"]:
                text = "%s — 生命 %d ｜ 攻击 %d ｜ 攻速 %.2fs ｜ 移速 %d" % (
                    part["name"], int(part["hp"]), int(part["attack"]), part["interval"], int(part["speed"]))
                for wrapped in wrap_text(text, body_font, detail_panel.width - 48):
                    line_surface = body_font.render(wrapped, True, (214, 200, 236))
                    screen.blit(line_surface, (cursor_x, cursor_y))
                    cursor_y += 22
                cursor_y += 2

    # 查看完整立绘按钮
    draw_panel(screen, CAMPAIGN_BOSSDEX_ART, MENU_BUTTON, accent_color=(208, 116, 96), radius=10, shadow_offset=(2, 2))
    art_surface = subtitle_font.render("查看立绘", True, (246, 196, 168))
    screen.blit(art_surface, art_surface.get_rect(center=CAMPAIGN_BOSSDEX_ART.center))

    back_rect = layout["back"]
    draw_panel(screen, back_rect, MENU_BUTTON, radius=10, shadow_offset=(2, 2))
    back_text = subtitle_font.render("返回", True, TEXT_COLOR)
    screen.blit(back_text, back_text.get_rect(center=back_rect.center))


def draw_campaign_boss_portrait(screen, title_font, subtitle_font, body_font, button_font, entry):
    """BOSS 立绘大图查看：左侧信息栏，右侧完整插画。"""
    menu_art.draw_app_backdrop(screen)
    for gx in range(0, SCREEN_WIDTH, 40):
        pygame.draw.line(screen, (20, 26, 34), (gx, 0), (gx, SCREEN_HEIGHT), 1)
    for gy in range(0, SCREEN_HEIGHT, 40):
        pygame.draw.line(screen, (20, 26, 34), (0, gy), (SCREEN_WIDTH, gy), 1)

    color = JOB_DEFS.get(entry["key"], {}).get("color", (208, 116, 96))
    glow = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT), pygame.SRCALPHA)
    for index in range(18, 0, -1):
        t = index / 18.0
        alpha = int(24 * (1.0 - t) ** 1.5)
        if alpha <= 0:
            continue
        pygame.draw.circle(glow, (*color, alpha), (582, 434), int(305 * t))
    screen.blit(glow, (0, 0))
    faint = mix_color(color, BACKGROUND_COLOR, 0.68)
    pygame.draw.circle(screen, faint, (582, 434), 322, 1)
    pygame.draw.circle(screen, faint, (582, 434), 340, 1)

    info_panel = pygame.Rect(28, 48, 272, 784)
    draw_panel(screen, info_panel, (18, 24, 32), accent_color=color, radius=16, shadow_offset=(3, 4))
    art_panel = pygame.Rect(304, 34, 552, 812)
    draw_panel(
        screen, art_panel, (14, 18, 26),
        accent_color=mix_color(color, BORDER_COLOR, 0.18), radius=18, shadow_offset=(3, 4),
    )
    art_rect = art_panel.inflate(-26, -26)
    drawn = boss_art.draw_boss_portrait(screen, entry["key"], art_rect)
    if drawn is None:
        missing = body_font.render("立绘资源缺失", True, (170, 176, 188))
        screen.blit(missing, missing.get_rect(center=art_rect.center))

    x = info_panel.left + 18
    y = info_panel.top + 24
    header = subtitle_font.render("BOSS 角色立绘", True, mix_color(color, (255, 255, 255), 0.35))
    screen.blit(header, (x, y))
    y += 38
    name_surface = button_font.render(entry["name"], True, (255, 220, 192))
    screen.blit(name_surface, (x, y))
    y += name_surface.get_height() + 10
    pygame.draw.line(screen, mix_color(color, BACKGROUND_COLOR, 0.35), (x, y), (info_panel.right - 18, y), 1)
    y += 16
    sub = body_font.render(
        "体型 ×%.1f ｜ %s" % (entry["radius_scale"], "近战" if entry["attack_type"] == "melee" else "远程"),
        True, (182, 164, 168),
    )
    screen.blit(sub, (x, y))
    y += 32
    stats_line = body_font.render("生命 %d   攻击 %d" % (int(entry["hp"]), int(entry["attack"])), True, (206, 224, 208))
    screen.blit(stats_line, (x, y))
    y += 26
    speed_line = body_font.render(
        "攻速 %.2fs   移速 %d" % (entry["interval"], int(entry["speed"])), True, (150, 172, 186),
    )
    screen.blit(speed_line, (x, y))
    y += 38
    mech_title = body_font.render("机制", True, (244, 184, 136))
    screen.blit(mech_title, (x, y))
    y += 26
    wrap_width = info_panel.width - 36
    for line in entry.get("mechanics", []):
        for line_index, wrapped in enumerate(wrap_text(line, body_font, wrap_width - 12)):
            if y + 20 > info_panel.bottom - 54:
                break
            prefix = "· " if line_index == 0 else "   "
            surface_line = body_font.render(prefix + wrapped, True, (198, 208, 222))
            screen.blit(surface_line, (x, y))
            y += 22
        y += 4

    hint = subtitle_font.render("点击任意处或 Esc 返回", True, (150, 164, 180))
    screen.blit(hint, hint.get_rect(center=(info_panel.centerx, info_panel.bottom - 30)))


def draw_campaign_select(screen, title_font, subtitle_font, body_font, button_font, ordered_names, selected, scroll, team_limit=2, scroll_dragging=False):
    """闯关模式队伍选择：单列可滚动列表，点击切换，最多 3 人。"""
    from game import campaign as campaign_mod

    menu_art.draw_app_backdrop(screen)
    draw_screen_heading(screen, title_font, "闯关模式 · 选择队伍", center_y=54)

    hint = subtitle_font.render(
        "点击角色加入或移出队伍（最多 %d 人） · 已选 %d 人" % (team_limit, len(selected)),
        True,
        (150, 164, 180),
    )
    screen.blit(hint, hint.get_rect(center=(SCREEN_WIDTH // 2, 84)))

    panel = pygame.Rect(36, 110, 600, 560)
    draw_panel(screen, panel, MENU_PANEL, radius=16)
    row_h = 44
    visible = panel.height // row_h
    previous_clip = screen.get_clip()
    screen.set_clip(panel)
    for index in range(visible):
        item_index = scroll + index
        if item_index >= len(ordered_names):
            break
        name = ordered_names[item_index]
        row_rect = pygame.Rect(panel.left + 8, panel.top + 8 + index * row_h, panel.width - 16, row_h - 4)
        chosen = name in selected
        draw_panel(screen, row_rect, (54, 84, 66) if chosen else MENU_BUTTON, border_color=(94, 128, 100), radius=8, shadow_offset=(1, 1))
        data = get_pokedex_data(name)
        draw_character_icon(
            screen, name, data.get("shape", "circle"), data.get("color", (180, 180, 180)),
            pygame.Rect(row_rect.left + 4, row_rect.top + 2, 34, row_rect.height - 4),
        )
        label = body_font.render(data.get("display_name", name), True, TEXT_COLOR)
        screen.blit(label, (row_rect.left + 40, row_rect.centery - label.get_height() // 2))
        if chosen:
            mark = body_font.render("已选", True, (150, 230, 170))
            screen.blit(mark, (row_rect.right - 52, row_rect.centery - mark.get_height() // 2))
    screen.set_clip(previous_clip)

    # 滚动条：轨道 + 滑块
    total_rows = len(ordered_names)
    visible_rows = panel.height // row_h
    max_scroll = max(0, total_rows - visible_rows)
    if max_scroll > 0:
        bar_x = panel.right - 10
        track = pygame.Rect(bar_x, panel.top + 6, 8, panel.height - 12)
        pygame.draw.rect(screen, (30, 38, 48), track, border_radius=4)
        thumb_h = max(28, round(track.height * visible_rows / max(1, total_rows)))
        ratio = scroll / max_scroll
        thumb = pygame.Rect(track.left, track.top + round((track.height - thumb_h) * ratio), 8, thumb_h)
        thumb_color = (110, 170, 220) if scroll_dragging else (96, 132, 168)
        pygame.draw.rect(screen, thumb_color, thumb, border_radius=4)

    # 已选队伍
    team_panel = pygame.Rect(652, 110, 192, 340)
    draw_panel(screen, team_panel, (18, 24, 32), accent_color=(120, 214, 150), radius=14)
    team_title = body_font.render("我方队伍", True, (150, 230, 170))
    screen.blit(team_title, (team_panel.left + 14, team_panel.top + 12))
    y = team_panel.top + 44
    for name in list(selected):
        data = get_pokedex_data(name)
        draw_character_icon(
            screen, name, data.get("shape", "circle"), data.get("color", (180, 180, 180)),
            pygame.Rect(team_panel.left + 6, y - 2, 32, 24),
        )
        line = subtitle_font.render(data.get("display_name", name), True, TEXT_COLOR)
        screen.blit(line, (team_panel.left + 40, y))
        y += 26
    if not selected:
        empty = subtitle_font.render("（尚未选择）", True, (140, 150, 164))
        screen.blit(empty, (team_panel.left + 14, y))

    progress = campaign_mod.load_campaign_progress()
    info = subtitle_font.render(
        "历史最高：第 %d 关   通关次数：%d" % (int(progress.get("best_stage", 0)), int(progress.get("clears", 0))),
        True,
        (150, 164, 180),
    )
    screen.blit(info, info.get_rect(center=(SCREEN_WIDTH // 2, 690)))

    start_rect = pygame.Rect(244, 736, 312, 44)
    back_rect = pygame.Rect(244, 790, 312, 40)
    ready = len(selected) > 0
    draw_panel(screen, start_rect, (255, 214, 120) if ready else MENU_BUTTON_DISABLED, radius=10, shadow_offset=(2, 2))
    start_text = button_font.render("开始闯关", True, TEXT_COLOR) if ready else subtitle_font.render("请先选择至少 1 名角色", True, (150, 164, 180))
    screen.blit(start_text, start_text.get_rect(center=start_rect.center))
    draw_panel(screen, back_rect, MENU_BUTTON, radius=10, shadow_offset=(2, 2))
    back_text = subtitle_font.render("返回主菜单", True, TEXT_COLOR)
    screen.blit(back_text, back_text.get_rect(center=back_rect.center))


def draw_campaign_buff(screen, title_font, subtitle_font, body_font, button_font, stage_index, choices, buffs):
    """通关后三选一增益卡片。"""
    from game import campaign as campaign_mod

    menu_art.draw_app_backdrop(screen)
    draw_screen_heading(
        screen, title_font, "第 %d 关通过！选择一项增益" % stage_index,
        center_y=72, color=(255, 214, 120),
    )

    card_w, card_h = 240, 300
    gap = 30
    total = len(choices) * card_w + max(0, len(choices) - 1) * gap
    left = (SCREEN_WIDTH - total) // 2
    for index, key in enumerate(choices):
        name, desc, _kind = campaign_mod.BUFF_DEFS[key]
        rect = pygame.Rect(left + index * (card_w + gap), 160, card_w, card_h)
        draw_panel(screen, rect, MENU_BUTTON, accent_color=(150, 214, 170), radius=16, shadow_offset=(3, 4))
        name_surface = button_font.render(name, True, (255, 214, 120))
        screen.blit(name_surface, name_surface.get_rect(center=(rect.centerx, rect.top + 48)))
        y = rect.top + 100
        for line in wrap_text(desc, body_font, card_w - 40):
            line_surface = body_font.render(line, True, TEXT_COLOR)
            screen.blit(line_surface, line_surface.get_rect(center=(rect.centerx, y)))
            y += 26
        # 叠加次数
        count = sum(1 for item in buffs if item == key)
        if count:
            owned = subtitle_font.render("已持有 %d 层" % count, True, (150, 214, 170))
            screen.blit(owned, owned.get_rect(center=(rect.centerx, rect.bottom - 34)))

    owned_line = subtitle_font.render(
        "当前增益：%s" % ("、".join(campaign_mod.BUFF_DEFS[k][0] for k in buffs) if buffs else "无"),
        True,
        (150, 164, 180),
    )
    screen.blit(owned_line, owned_line.get_rect(center=(SCREEN_WIDTH // 2, 520)))
    tip = subtitle_font.render("同类增益最多叠加 3 次", True, (130, 142, 158))
    screen.blit(tip, tip.get_rect(center=(SCREEN_WIDTH // 2, 552)))


def draw_factiondex(screen, title_font, subtitle_font, body_font, button_font, factions, selected_index, hover_index=None, hover_name=None):
    """阵营图鉴：左侧阵营列表，右侧羁绊与成员详情。"""
    menu_art.draw_app_backdrop(screen)

    draw_screen_heading(screen, title_font, "阵营图鉴", center_y=54)

    list_panel = pygame.Rect(36, 104, 240, 620)
    detail_panel = pygame.Rect(300, 104, 464, 620)
    return_rect = pygame.Rect(36, 734, 220, 40)
    draw_panel(screen, list_panel, MENU_PANEL, radius=16)
    draw_panel(screen, detail_panel, (18, 24, 32), accent_color=(84, 128, 184), radius=16)
    draw_panel(screen, return_rect, MENU_BUTTON_HOVER if hover_name == "return" else MENU_BUTTON, radius=12, shadow_offset=(2, 2))

    return_text = body_font.render("返回主菜单", True, TEXT_COLOR)
    screen.blit(return_text, return_text.get_rect(center=return_rect.center))

    row_h = 56
    previous_clip = screen.get_clip()
    screen.set_clip(list_panel)
    for index, item in enumerate(factions):
        row_rect = pygame.Rect(list_panel.left + 10, list_panel.top + 12 + index * row_h, list_panel.width - 20, row_h - 6)
        selected = index == selected_index
        if selected:
            fill = MENU_ACCENT
        elif hover_index == index:
            fill = MENU_BUTTON_HOVER
        else:
            fill = MENU_BUTTON
        draw_panel(screen, row_rect, fill, border_color=(74, 82, 92), radius=10, shadow_offset=(1, 1))
        name_surface = body_font.render(item["faction"], True, TEXT_COLOR)
        screen.blit(name_surface, (row_rect.left + 14, row_rect.top + 8))
        count_surface = subtitle_font.render("%d 名成员" % len(item["members"]), True, (150, 164, 180))
        screen.blit(count_surface, (row_rect.left + 14, row_rect.top + 27))
        # 阵营标识色点
        pygame.draw.circle(screen, (110, 170, 255), (row_rect.right - 18, row_rect.centery), 7, 2)
    screen.set_clip(previous_clip)

    # 右侧详情
    item = factions[selected_index]
    x = detail_panel.left + 24
    y = detail_panel.top + 24
    faction_title = subtitle_font.render(item["faction"], True, (255, 214, 120))
    screen.blit(faction_title, (x, y))
    y += 40

    condition = "羁绊条件：同队同阵营 ≥2 人激活一阶，≥3 人激活二阶"
    for line in wrap_text(condition, subtitle_font, detail_panel.width - 48):
        cond_surface = subtitle_font.render(line, True, (150, 164, 180))
        screen.blit(cond_surface, (x, y))
        y += 24
    y += 10

    for label, key, color in (("一阶（2 人）", "tier1", (150, 220, 180)), ("二阶（3 人）", "tier2", (255, 200, 130))):
        label_surface = body_font.render(label, True, color)
        screen.blit(label_surface, (x, y))
        y += 26
        for line in wrap_text(item[key], body_font, detail_panel.width - 48):
            line_surface = body_font.render(line, True, TEXT_COLOR)
            screen.blit(line_surface, (x + 12, y))
            y += 24
        y += 8

    if item.get("special"):
        special_label = body_font.render("特殊机制", True, (255, 150, 220))
        screen.blit(special_label, (x, y))
        y += 26
        for line in wrap_text(item["special"], body_font, detail_panel.width - 48):
            line_surface = body_font.render(line, True, TEXT_COLOR)
            screen.blit(line_surface, (x + 12, y))
            y += 24
        y += 8

    members_label = body_font.render("成员（%d）" % len(item["members"]), True, (150, 220, 255))
    screen.blit(members_label, (x, y))
    y += 26
    member_text = "、".join(item["member_names"]) if item["member_names"] else "（暂无成员）"
    for line in wrap_text(member_text, body_font, detail_panel.width - 48):
        line_surface = body_font.render(line, True, TEXT_COLOR)
        screen.blit(line_surface, (x + 12, y))
        y += 24


def get_character_display_name(character):
    return get_pokedex_data(character.job_name)["display_name"]


def truncate_text(text, font, max_width):
    if font.size(text)[0] <= max_width:
        return text
    ellipsis = "..."
    while text and font.size(text + ellipsis)[0] > max_width:
        text = text[:-1]
    return text + ellipsis if text else ellipsis


def describe_design_state(character):
    parts = []
    if getattr(character, "design_banished", False):
        parts.append(f"放逐{character.design_banish_points}/{BANISH_POINTS_THRESHOLD}")
    meta = getattr(character, "design_meta", None) or {}
    role_num = meta.get("role_num")
    if character.is_phoenix():
        parts.append(f"凤羽{character.design_phoenix_feather}")
        if character.design_phoenix_fall:
            parts.append(f"凤陨{character.design_phoenix_fall}")
        if character.design_phoenix_egg_timer > 0:
            parts.append("不灭蛋")
    elif character.is_xuanwu():
        parts.append(f"玄甲{character.design_shell_stacks}")
        if character.design_xuan_bulwark_timer > 0:
            parts.append("壁垒")
    elif character.is_tiger():
        if character.design_tiger_power > 0:
            parts.append(f"虎魄{character.design_tiger_power}")
        if character.design_tiger_wound > 0:
            parts.append(f"裂伤{character.design_tiger_wound}")
    elif character.is_dragon():
        parts.append("雷" if character.design_dragon_form == "thunder" else "木")
        breath = character.get_dragon_breath()
        if breath:
            parts.append(f"息{breath}")
        if character.design_dragon_awe:
            parts.append(f"龙威{character.design_dragon_awe}")
        if character.design_dragon_sweep_cooldown > 0:
            parts.append("冷却")
    elif role_num == 98:
        parts.append(f"Lv.{character.design_level}")
    elif character.is_twin_mirror():
        parts.append("白" if character.twin_mirror_form == "white" else "黑")
    elif character.job_name == SOUL_ARBITER_JOB_NAME:
        if character.soul_arbiter_hunt_timer > 0:
            parts.append("巡狩")
        if character.soul_arbiter_chains:
            parts.append(f"链{len(character.soul_arbiter_chains)}")
    elif character.is_sunfire_blademaster():
        parts.append(f"连击{character.sunfire_combo_step}")
        if character.sunfire_fire_timer > 0:
            parts.append("炎")
    elif character.is_windstorm_fox():
        if character.windstorm_qi_stacks:
            parts.append(f"气{character.windstorm_qi_stacks}")
    elif character.job_name == SEA_SAGE_JOB_NAME:
        if character.sea_tide_shield_hp > 0:
            parts.append("水盾")
    elif character.job_name == "DesignRole77_shadow_dancer":
        if character.design_shadow_idle >= 5.0:
            parts.append("影·蓄势")
    elif character.design_meta.get("role_num") == 59:
        if character.design_ranger_lock_timer > 0:
            parts.append(f"猎魂{character.design_ranger_lock_timer:.0f}s")
    elif character.design_meta.get("role_num") == 117:
        if character.design_raikiri_mark:
            parts.append(f"雷痕{character.design_raikiri_mark}")
        parts.append(f"段{character.design_raikiri_stage + 1}")
    elif character.design_meta.get("role_num") == 119:
        if character.design_blood_feast_timer > 0:
            parts.append("盛宴")
        if character.design_blood_curse:
            parts.append(f"血咒{character.design_blood_curse}")
    elif character.design_meta.get("role_num") == 120:
        if character.design_kenshi_mark:
            parts.append(f"狐印{character.design_kenshi_mark}")
    elif character.job_name == "DesignRole90_collector":
        if character.design_collect_fervor:
            parts.append(f"狂热{character.design_collect_fervor}")
    elif character.job_name == "DesignRole53_sentinel":
        if character.design_sentinel_lock:
            parts.append("瞄准")
    return " ".join(parts)


SIDEBAR_VISIBLE_ROWS = max(1, (BATTLE_WINDOW_HEIGHT - 16 - 8 - 102) // 58)


def draw_follow_panel(surface, title_font, body_font, character):
    panel = pygame.Rect(SCREEN_WIDTH - 288, 64, 274, 144)
    draw_panel(surface, panel, (20, 26, 36), accent_color=(150, 214, 170), radius=12, shadow_offset=(2, 2))
    name = title_font.render(f"跟随 · {get_character_display_name(character)}", True, (150, 214, 170))
    surface.blit(name, (panel.left + 12, panel.top + 8))
    hp_ratio = clamp(character.hp / max(1.0, character.max_hp), 0.0, 1.0)
    bar = pygame.Rect(panel.left + 12, panel.top + 34, panel.width - 24, 10)
    pygame.draw.rect(surface, (34, 40, 52), bar, border_radius=5)
    pygame.draw.rect(surface, (110, 190, 140), pygame.Rect(bar.left + 1, bar.top + 1, max(1, int((bar.width - 2) * hp_ratio)), bar.height - 2), border_radius=4)
    hp_text = body_font.render(f"{int(character.hp)}/{int(character.max_hp)}", True, (196, 208, 224))
    surface.blit(hp_text, (panel.right - hp_text.get_width() - 14, panel.top + 28))
    # MP 具体数值（当前/上限）
    max_mp = float(getattr(character, "max_mp", 100.0))
    mp_ratio = clamp(character.mp / max(1.0, max_mp), 0.0, 1.0)
    mp_bar = pygame.Rect(panel.left + 12, panel.top + 48, panel.width - 24, 8)
    pygame.draw.rect(surface, (32, 44, 62), mp_bar, border_radius=4)
    if mp_ratio > 0:
        pygame.draw.rect(
            surface,
            MANA_COLOR,
            pygame.Rect(mp_bar.left + 1, mp_bar.top + 1, max(1, int((mp_bar.width - 2) * mp_ratio)), mp_bar.height - 2),
            border_radius=3,
        )
    mp_text = body_font.render(f"MP {int(round(character.mp))}/{int(round(max_mp))}", True, (150, 190, 240))
    surface.blit(mp_text, (panel.right - mp_text.get_width() - 14, panel.top + 42))
    y = panel.top + 62
    lines = [
        f"伤害 {int(character.damageDealt)} · 承伤 {int(character.damageTaken)}",
        f"击杀 {int(getattr(character, 'kill_count', 0))} · 连杀 {getattr(character, 'kill_streak', 0)}",
    ]
    if getattr(character, "killstreak_buff_level", 0) > 0:
        lines.append(f"连杀增益 Lv.{character.killstreak_buff_level} ({character.killstreak_buff_timer:.1f}s)")
    state = describe_design_state(character)
    if state:
        lines.append(state)
    for line in lines:
        line_surface = body_font.render(truncate_text(line, body_font, panel.width - 24), True, (196, 208, 224))
        surface.blit(line_surface, (panel.left + 12, y))
        y += 20


def draw_battle_sidebar(surface, title_font, subtitle_font, body_font, game_state, active_tab, hover_tab, follow_character_id=None, scroll_offset=0, speed_text=""):
    sidebar_rect = pygame.Rect(0, 0, BATTLE_SIDEBAR_WIDTH, BATTLE_WINDOW_HEIGHT)
    panel_rect = sidebar_rect.inflate(-16, -16)
    menu_art.draw_app_backdrop(surface)
    draw_panel(surface, panel_rect, (18, 24, 32), accent_color=(84, 128, 184), radius=14)
    pygame.draw.line(surface, BORDER_COLOR, (sidebar_rect.left, 0), (sidebar_rect.left, BATTLE_WINDOW_HEIGHT), 2)

    header = title_font.render("本局数据", True, TEXT_COLOR)
    surface.blit(header, header.get_rect(center=(sidebar_rect.width // 2, 20)))

    # 顶部信息条：存活 / 武器球 / 倍速（C1+C2 统一收纳）
    alive = len(get_living_main_characters(game_state))
    total = len(game_state.get("battle_participants", []))
    orbs = len(game_state["weapon_orbs"])
    speed_part = f" · 速度 x{speed_text}" if speed_text else ""
    info_line = f"存活 {alive}/{total} · 球 {orbs}{speed_part}"
    info_surface = subtitle_font.render(info_line, True, (150, 214, 170))
    surface.blit(info_surface, info_surface.get_rect(center=(sidebar_rect.width // 2, 46)))

    tab_y = 62
    tab_w = 84
    tab_h = 30
    tab_gap = 6
    tab_rects = {}
    tab_labels = {"output": "输出", "taken": "承伤", "kills": "击杀"}
    for index, key in enumerate(tab_labels):
        tab_rects[key] = pygame.Rect(panel_rect.left + 6 + index * (tab_w + tab_gap), tab_y, tab_w, tab_h)
    for key, rect in tab_rects.items():
        is_active = active_tab == key
        is_hover = hover_tab == key
        color = MENU_ACCENT if is_active else (MENU_BUTTON_HOVER if is_hover else MENU_BUTTON)
        draw_panel(surface, rect, color, border_color=(74, 82, 92), radius=10, shadow_offset=(1, 1))
        label = subtitle_font.render(tab_labels[key], True, TEXT_COLOR)
        surface.blit(label, label.get_rect(center=rect.center))

    participants = list(game_state.get("battle_participants", game_state.get("characters", [])))
    metric = {"output": "damageDealt", "taken": "damageTaken", "kills": "kill_count"}[active_tab]
    accent = {"output": (220, 72, 72), "taken": (84, 150, 255), "kills": (255, 214, 120)}[active_tab]
    bar_bg = (34, 40, 52)
    bar_inner = (72, 78, 92)
    rows = sorted(participants, key=lambda character: (-float(getattr(character, metric, 0.0) or 0.0), character.id))
    max_value = max((float(getattr(character, metric, 0.0) or 0.0) for character in rows), default=0.0)

    row_top = 102
    row_height = 58
    bar_width = 150
    visible_rows = max(1, (panel_rect.bottom - 8 - row_top) // row_height)
    visible = rows[scroll_offset : scroll_offset + visible_rows]
    clickable_rows = []
    for index, character in enumerate(visible):
        row_y = row_top + index * row_height
        row_rect = pygame.Rect(panel_rect.left + 6, row_y, panel_rect.width - 12, row_height - 10)
        clickable_rows.append({"character": character, "rect": row_rect})
        row_bg = (26, 30, 38) if character.alive else (22, 24, 30)
        is_follow = follow_character_id is not None and character.id == follow_character_id
        if is_follow:
            row_bg = (42, 52, 66)
        pygame.draw.rect(surface, row_bg, row_rect, border_radius=10)
        pygame.draw.rect(surface, (46, 52, 64), row_rect, 1, border_radius=10)

        icon_color = character.color if character.alive else tuple(max(0, int(channel * 0.55)) for channel in character.color)
        draw_character_icon(
            surface, character.job_name, character.shape, icon_color,
            pygame.Rect(row_rect.left + 4, row_rect.top + 2, 28, row_rect.height - 4),
        )

        name_color = TEXT_COLOR if character.alive else (160, 168, 176)
        if is_follow:
            name_color = (150, 214, 170)
        name = truncate_text(get_character_display_name(character), body_font, 100)
        name_surface = body_font.render(name, True, name_color)
        surface.blit(name_surface, (row_rect.left + 34, row_rect.top + 5))
        cursor_x = row_rect.left + 34 + name_surface.get_width() + 4
        kills = int(getattr(character, "kill_count", 0))
        kill_surface = subtitle_font.render(f"×{kills}", True, (255, 214, 120))
        surface.blit(kill_surface, (cursor_x, row_rect.top + 7))
        cursor_x += kill_surface.get_width() + 4
        faction_tag = getattr(character, "faction_tag", None)
        faction_tier = getattr(character, "faction_bonus_tier", 0)
        if faction_tag and faction_tier > 0 and character.alive:
            tier_mark = "Ⅰ" if faction_tier == 1 else "Ⅱ"
            faction_surface = subtitle_font.render(f"{faction_tag}{tier_mark}", True, (255, 200, 90))
            surface.blit(faction_surface, (cursor_x, row_rect.top + 7))

        value = float(getattr(character, metric, 0.0) or 0.0)
        value_surface = subtitle_font.render(str(int(round(value))), True, accent)
        surface.blit(value_surface, (row_rect.right - value_surface.get_width() - 8, row_rect.top + 5))

        state_text = describe_design_state(character)
        if state_text and character.alive:
            if is_follow:
                state_surface = body_font.render(truncate_text(state_text, body_font, 220), True, (150, 180, 205))
                surface.blit(state_surface, (row_rect.left + 34, row_rect.top + 26))
            else:
                state_surface = subtitle_font.render(truncate_text(state_text, subtitle_font, 200), True, (150, 180, 205))
                surface.blit(state_surface, (row_rect.left + 34, row_rect.top + 27))

        fill_width = int(bar_width * (value / max_value)) if max_value > 0 else 0
        bar_rect = pygame.Rect(row_rect.left + 34, row_rect.bottom - 14, bar_width, 8)
        pygame.draw.rect(surface, bar_bg, bar_rect, border_radius=4)
        if fill_width > 0:
            pygame.draw.rect(surface, bar_inner, bar_rect.inflate(-2, -2), border_radius=4)
            pygame.draw.rect(surface, accent, pygame.Rect(bar_rect.left + 1, bar_rect.top + 1, max(1, fill_width - 2), bar_rect.height - 2), border_radius=4)

    if scroll_offset > 0 or scroll_offset + visible_rows < len(rows):
        scroll_hint = subtitle_font.render(f"滚轮滚动 {scroll_offset + 1}-{min(len(rows), scroll_offset + visible_rows)}/{len(rows)}", True, (120, 140, 160))
        surface.blit(scroll_hint, scroll_hint.get_rect(center=(sidebar_rect.width // 2, BATTLE_WINDOW_HEIGHT - 18)))
    return clickable_rows


# 中文字体解析：优先直接加载系统字体文件。
# 部分 Windows 环境下 pygame.font.SysFont 会因注册表字体项类型异常而抛
# TypeError: expected str, bytes or os.PathLike object, not int，这里做多级兜底。
_UI_FONT_FILES = {
    "normal": (
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "C:/Windows/Fonts/simsun.ttc",
    ),
    "bold": (
        "C:/Windows/Fonts/msyhbd.ttc",
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
    ),
}
_UI_FONT_PATH_CACHE = {}
_UI_FONT_PATH_RESOLVED = set()


def _resolve_ui_font_path(bold):
    key = "bold" if bold else "normal"
    if key in _UI_FONT_PATH_RESOLVED:
        return _UI_FONT_PATH_CACHE.get(key)
    _UI_FONT_PATH_RESOLVED.add(key)
    for candidate in _UI_FONT_FILES[key]:
        if os.path.exists(candidate):
            _UI_FONT_PATH_CACHE[key] = candidate
            break
    return _UI_FONT_PATH_CACHE.get(key)


def create_ui_font(size, bold=False):
    path = _resolve_ui_font_path(bold)
    if path:
        try:
            return pygame.font.Font(path, size)
        except Exception:  # noqa: BLE001 - 字体文件异常时继续兜底
            pass
    preferred_fonts = [
        "Microsoft YaHei UI",
        "Microsoft YaHei",
        "SimHei",
        "Noto Sans CJK SC",
        "Arial Unicode MS",
    ]
    try:
        return pygame.font.SysFont(preferred_fonts, size, bold=bold)
    except Exception:  # noqa: BLE001 - SysFont 在部分环境会崩，退回默认字体
        return pygame.font.Font(None, size)
