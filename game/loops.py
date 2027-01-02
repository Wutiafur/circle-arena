# -*- coding: utf-8 -*-
"""流程控制层：主菜单与各游戏循环 + 入口 main()。"""
import math
import os
import random
import sys

import pygame

from game.data import *
from game.drawing import draw_character_icon
from game.engine import *
from game.ui import *
from game.world import *
from game import runtime
from game import i18n
from game import campaign
from game import boss_art
from game import transitions
from game import menu_art



def main_menu(screen, clock, title_font, subtitle_font, button_font):
    stored_count = GAME_SETTINGS.get("last_player_count", MAX_CHARACTERS)
    try:
        player_count = int(stored_count)
    except (TypeError, ValueError):
        player_count = MAX_CHARACTERS
    player_count = max(MIN_CHARACTERS, min(MAX_CHARACTERS, player_count))
    # 关闭定时武器掉落：从设置持久读取（默认常驻开启），切回写回 settings.json
    disable_timed_weapon_drops = bool(GAME_SETTINGS.get("disable_timed_weapon_drops", True))

    accept_keys = (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE)
    focus_name = "start"
    keyboard_mode = True

    def remember_player_count():
        GAME_SETTINGS["last_player_count"] = player_count
        save_settings(GAME_SETTINGS)

    def activate(name):
        nonlocal player_count, disable_timed_weapon_drops
        if name == "minus":
            if player_count > MIN_CHARACTERS:
                player_count -= 1
                remember_player_count()
        elif name == "plus":
            if player_count < MAX_CHARACTERS:
                player_count += 1
                remember_player_count()
        elif name == "weapon_drops":
            disable_timed_weapon_drops = not disable_timed_weapon_drops
            GAME_SETTINGS["disable_timed_weapon_drops"] = disable_timed_weapon_drops
            save_settings(GAME_SETTINGS)
        elif name == "start":
            return ("battle", player_count, disable_timed_weapon_drops)
        elif name == "campaign":
            return ("campaign", None)
        elif name == "pokedex":
            return ("pokedex", None)
        elif name == "duel":
            return ("duel", None)
        elif name == "random_duel":
            return ("random_duel", None)
        elif name == "ban":
            return ("ban", None)
        elif name == "effects":
            return ("effects", None)
        elif name == "faction":
            return ("faction", None)
        elif name == "win_rate":
            return ("win_rate", None)
        elif name == "language":
            new_language = i18n.toggle_language()
            GAME_SETTINGS["language"] = new_language
            save_settings(GAME_SETTINGS)
        elif name == "settings":
            return ("settings", None)
        return None

    while True:
        button_rects = get_menu_button_rects()
        canvas_rect, device_pixel_ratio = get_window_transform(screen)

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.VIDEORESIZE:
                screen = pygame.display.set_mode((max(1, event.w), max(1, event.h)), WINDOW_FLAGS)
                menu_art.apply_window_icon()
                canvas_rect, device_pixel_ratio = get_window_transform(screen)
                continue

            activated = None
            if event.type == pygame.MOUSEMOTION:
                keyboard_mode = False
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                mapped_pos = map_window_pos_to_canvas(event.pos, canvas_rect, device_pixel_ratio)
                if mapped_pos is None:
                    continue
                keyboard_mode = False
                for name, rect in button_rects.items():
                    if rect.collidepoint(mapped_pos):
                        activated = name
                        focus_name = name
                        break
            elif event.type == pygame.KEYDOWN:
                if event.key in accept_keys:
                    activated = focus_name
                    keyboard_mode = True
                elif event.key == pygame.K_TAB:
                    keyboard_mode = True
                    direction = "shift_tab" if getattr(event, "mod", 0) & pygame.KMOD_SHIFT else "tab"
                    focus_name = menu_move_focus(button_rects, focus_name, direction)
                elif event.key in (pygame.K_LEFT, pygame.K_a, pygame.K_UP, pygame.K_w,
                                   pygame.K_RIGHT, pygame.K_d, pygame.K_DOWN, pygame.K_s):
                    keyboard_mode = True
                    if event.key in (pygame.K_LEFT, pygame.K_a):
                        direction = "left"
                    elif event.key in (pygame.K_RIGHT, pygame.K_d):
                        direction = "right"
                    elif event.key in (pygame.K_UP, pygame.K_w):
                        direction = "up"
                    else:
                        direction = "down"
                    focus_name = menu_move_focus(button_rects, focus_name, direction)

            if activated is not None:
                result = activate(activated)
                if result is not None:
                    return result

        mouse_pos = map_window_pos_to_canvas(pygame.mouse.get_pos(), canvas_rect, device_pixel_ratio)
        hover_name = next(
            (name for name, rect in button_rects.items()
             if mouse_pos is not None and rect.collidepoint(mouse_pos)),
            None,
        )
        if not keyboard_mode and hover_name is not None:
            focus_name = hover_name
        display_focus = focus_name
        if not keyboard_mode and hover_name is not None:
            display_focus = hover_name
        canvas_surface = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT))
        draw_menu(
            canvas_surface, title_font, subtitle_font, button_font, player_count,
            display_focus, disable_timed_weapon_drops,
            disabled_count=len(runtime._DISABLED_ROLE_KEYS),
        )
        present_canvas(screen, canvas_surface, canvas_rect)
        pygame.display.flip()
        clock.tick(FPS)


_POKEDEX_LAST_SELECTED = None

_DISABLED_ROLE_MAX = 3


def pokedex_loop(screen, clock, title_font, subtitle_font, body_font, button_font):
    global _POKEDEX_LAST_SELECTED
    pokedex_sort_mode = "number"  # number = 按编号；job = 按职位
    ordered_names = get_pokedex_ordered_names()
    stats = load_win_rate_stats()
    search_query = ""
    filtered = filter_pokedex_names(ordered_names, search_query)
    first_rows = [value for kind, value in pokedex_layout_entries(filtered, grouped=(pokedex_sort_mode == "job")) if kind == "row"]
    if _POKEDEX_LAST_SELECTED in filtered:
        selected_name = _POKEDEX_LAST_SELECTED
    elif first_rows:
        selected_name = first_rows[0]
    else:
        selected_name = ordered_names[0]
    list_scroll_offset = 0
    detail_scroll_offset = 0
    list_dragging = False
    list_drag_offset = 0.0
    list_track_rect = None
    list_thumb_rect = None
    list_panel = pygame.Rect(36, 182, 240, 528)
    detail_panel = pygame.Rect(300, 104, 464, 668)
    row_h = 44
    header_h = 22
    detail_cache = {}
    pokedex_sort_rect = pygame.Rect(36, 150, 240, 26)

    def build_detail(name):
        item = detail_cache.get(name)
        if item is None:
            item = build_pokedex_detail_surface(detail_panel, get_pokedex_data(name), subtitle_font, body_font, stats=stats)
            detail_cache[name] = item
        return item

    def compute_list_max_scroll(names):
        entries = pokedex_layout_entries(names)
        content_h = sum(header_h if entry_type == "header" else row_h for entry_type, _ in entries)
        return max(0, content_h - (list_panel.height - 24))

    max_scroll = compute_list_max_scroll(filtered)
    _, _, detail_max_scroll = build_detail(selected_name)
    item_rects = {}

    while True:
        canvas_rect, device_pixel_ratio = get_window_transform(screen)

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.VIDEORESIZE:
                screen = pygame.display.set_mode((max(1, event.w), max(1, event.h)), WINDOW_FLAGS)
                menu_art.apply_window_icon()
                canvas_rect, device_pixel_ratio = get_window_transform(screen)
                continue
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                mapped = map_window_pos_to_canvas(event.pos, canvas_rect, device_pixel_ratio)
                if mapped is not None and pokedex_sort_rect and pokedex_sort_rect.collidepoint(mapped):
                    pokedex_sort_mode = "job" if pokedex_sort_mode == "number" else "number"
                    ordered_names = (
                        get_pokedex_job_ordered_names() if pokedex_sort_mode == "job" else get_pokedex_ordered_names()
                    )
                    filtered = filter_pokedex_names(ordered_names, search_query)
                    max_scroll = compute_list_max_scroll(filtered)
                    list_scroll_offset = 0
                    continue
                mapped_pos = map_window_pos_to_canvas(event.pos, canvas_rect, device_pixel_ratio)
                if mapped_pos is None:
                    continue
                if pygame.Rect(36, 722, 220, 40).collidepoint(mapped_pos):
                    return "menu"
                # 列表滑动条交互：拖动滑块 / 点击轨道按比例跳转（与擂台选人同款）
                if list_track_rect is not None and list_track_rect.collidepoint(mapped_pos):
                    if list_thumb_rect is not None and list_thumb_rect.collidepoint(mapped_pos):
                        list_dragging = True
                        list_drag_offset = mapped_pos[1] - list_thumb_rect.top
                    elif max_scroll > 0:
                        ratio = (mapped_pos[1] - list_track_rect.top - list_thumb_rect.height / 2) / max(1, list_track_rect.height - list_thumb_rect.height)
                        list_scroll_offset = int(clamp(round(ratio * max_scroll), 0, max_scroll))
                for name, rect in item_rects.items():
                    if rect.collidepoint(mapped_pos):
                        if selected_name != name:
                            selected_name = name
                            _POKEDEX_LAST_SELECTED = name
                            detail_scroll_offset = 0
                            _, _, detail_max_scroll = build_detail(selected_name)
                        break
            if event.type == pygame.MOUSEMOTION and list_dragging:
                mapped_pos = map_window_pos_to_canvas(event.pos, canvas_rect, device_pixel_ratio)
                if mapped_pos is not None and list_track_rect is not None and max_scroll > 0:
                    ratio = (mapped_pos[1] - list_track_rect.top - list_drag_offset) / max(1, list_track_rect.height - list_thumb_rect.height)
                    list_scroll_offset = int(clamp(round(ratio * max_scroll), 0, max_scroll))
            if event.type == pygame.MOUSEBUTTONUP and event.button == 1:
                list_dragging = False
            if event.type == pygame.MOUSEWHEEL:
                hover_mouse_pos = map_window_pos_to_canvas(pygame.mouse.get_pos(), canvas_rect, device_pixel_ratio)
                if hover_mouse_pos is not None and list_panel.collidepoint(hover_mouse_pos):
                    list_scroll_offset = int(clamp(list_scroll_offset - event.y * 26, 0, max_scroll))
                elif hover_mouse_pos is not None and detail_panel.collidepoint(hover_mouse_pos):
                    detail_scroll_offset = int(clamp(detail_scroll_offset - event.y * 26, 0, detail_max_scroll))
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_UP:
                    list_scroll_offset = int(clamp(list_scroll_offset - 32, 0, max_scroll))
                elif event.key == pygame.K_DOWN:
                    list_scroll_offset = int(clamp(list_scroll_offset + 32, 0, max_scroll))
                elif event.key == pygame.K_ESCAPE:
                    return "menu"
                elif event.key == pygame.K_BACKSPACE:
                    search_query = search_query[:-1]
                    filtered = filter_pokedex_names(ordered_names, search_query)
                    max_scroll = compute_list_max_scroll(filtered)
                    list_scroll_offset = 0
                    if selected_name not in filtered:
                        selected_name = filtered[0] if filtered else ordered_names[0]
                        _POKEDEX_LAST_SELECTED = selected_name
                        detail_scroll_offset = 0
                        _, _, detail_max_scroll = build_pokedex_detail_surface(
                            detail_panel,
                            get_pokedex_data(selected_name),
                            subtitle_font,
                            body_font,
                            stats=stats,
                        )
                elif event.unicode and event.unicode.isprintable() and len(search_query) < 12:
                    search_query += event.unicode
                    filtered = filter_pokedex_names(ordered_names, search_query)
                    max_scroll = compute_list_max_scroll(filtered)
                    list_scroll_offset = 0
                    if selected_name not in filtered:
                        selected_name = filtered[0] if filtered else ordered_names[0]
                        _POKEDEX_LAST_SELECTED = selected_name
                        detail_scroll_offset = 0
                        _, _, detail_max_scroll = build_pokedex_detail_surface(
                            detail_panel,
                            get_pokedex_data(selected_name),
                            subtitle_font,
                            body_font,
                            stats=stats,
                        )

        mouse_pos = map_window_pos_to_canvas(pygame.mouse.get_pos(), canvas_rect, device_pixel_ratio)
        hover_name = None
        if mouse_pos is not None:
            for name, rect in item_rects.items():
                if rect.collidepoint(mouse_pos):
                    hover_name = name
                    break
        if hover_name is None and mouse_pos is not None and pygame.Rect(36, 722, 220, 40).collidepoint(mouse_pos):
            hover_name = "return"
        canvas_surface = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT))
        (
            _return_rect,
            item_rects,
            list_panel,
            detail_panel,
            row_h,
            detail_max_scroll,
            list_track_rect,
            list_thumb_rect,
        ) = draw_pokedex(
            canvas_surface,
            title_font,
            subtitle_font,
            body_font,
            button_font,
            selected_name,
            list_scroll_offset,
            detail_scroll_offset,
            hover_name,
            search_query,
            stats,
            ordered_names,
            build_detail(selected_name),
            list_thumb_dragging=list_dragging,
            sort_mode=pokedex_sort_mode,
        )
        present_canvas(screen, canvas_surface, canvas_rect)
        detail_scroll_offset = int(clamp(detail_scroll_offset, 0, detail_max_scroll))
        pygame.display.flip()
        clock.tick(FPS)


MAX_DISABLED_ROLES = 3


def toggle_disabled_role(job_name):
    if job_name in runtime._DISABLED_ROLE_KEYS:
        runtime._DISABLED_ROLE_KEYS.discard(job_name)
        return True
    if len(runtime._DISABLED_ROLE_KEYS) >= MAX_DISABLED_ROLES:
        return False
    runtime._DISABLED_ROLE_KEYS.add(job_name)
    return True




def ban_loop(screen, clock, title_font, subtitle_font, body_font, button_font):
    ordered_names = get_pokedex_ordered_names()
    grid_left, grid_top = 28, 138
    cols = 6
    cell_w, cell_h = 122, 56
    grid_panel = pygame.Rect(16, 120, SCREEN_WIDTH - 32, 620)
    rows_visible = (grid_panel.height - 20) // cell_h
    scroll_row = 0

    def visible_names():
        start = scroll_row * cols
        return ordered_names[start : start + rows_visible * cols]

    while True:
        canvas_rect, device_pixel_ratio = get_window_transform(screen)
        mouse_pos = map_window_pos_to_canvas(pygame.mouse.get_pos(), canvas_rect, device_pixel_ratio)
        cell_rects = {}
        visible = visible_names()
        for index, name in enumerate(visible):
            col = index % cols
            row = index // cols
            rect = pygame.Rect(grid_left + col * (cell_w + 8), grid_top + row * (cell_h + 8), cell_w, cell_h)
            cell_rects[name] = rect

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.VIDEORESIZE:
                screen = pygame.display.set_mode((max(1, event.w), max(1, event.h)), WINDOW_FLAGS)
                menu_art.apply_window_icon()
                canvas_rect, device_pixel_ratio = get_window_transform(screen)
                continue
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                mapped_pos = map_window_pos_to_canvas(event.pos, canvas_rect, device_pixel_ratio)
                if mapped_pos is None:
                    continue
                if pygame.Rect(244, 754, 312, 36).collidepoint(mapped_pos):
                    return "menu"
                for name, rect in cell_rects.items():
                    if rect.collidepoint(mapped_pos):
                        toggle_disabled_role(name)
                        break
            if event.type == pygame.MOUSEWHEEL:
                hover_pos = map_window_pos_to_canvas(pygame.mouse.get_pos(), canvas_rect, device_pixel_ratio)
                if hover_pos is not None and grid_panel.collidepoint(hover_pos):
                    scroll_row = int(clamp(scroll_row - event.y, 0, max(0, (len(ordered_names) + cols - 1) // cols - rows_visible)))
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                return "menu"

        canvas = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT))
        menu_art.draw_app_backdrop(canvas)
        draw_screen_heading(
            canvas, title_font,
            f"禁用角色（{len(runtime._DISABLED_ROLE_KEYS)}/{MAX_DISABLED_ROLES}）：被禁角色不会出现在自动对战中",
            center_y=66,
        )
        hint = subtitle_font.render("点击切换禁用，最多 3 个 · 滚轮滚动 · Esc 返回", True, (150, 164, 180))
        canvas.blit(hint, hint.get_rect(center=(SCREEN_WIDTH // 2, 96)))
        draw_panel(canvas, grid_panel, (16, 22, 30), radius=14)

        for name, rect in cell_rects.items():
            data = CHARACTER_DATA.get(name, {})
            disabled = name in runtime._DISABLED_ROLE_KEYS
            fill = (52, 30, 34) if disabled else (24, 30, 40)
            border = (232, 96, 96) if disabled else (60, 70, 84)
            draw_panel(canvas, rect, fill, border_color=border, radius=8, shadow_offset=(1, 1))
            draw_character_icon(
                canvas, name, data.get("shape", "circle"), data.get("color", (180, 180, 180)),
                pygame.Rect(rect.left + 2, rect.top + 4, 30, rect.height - 8),
            )
            label = body_font.render(truncate_text(get_pokedex_data(name).get("display_name", name), body_font, rect.width - 40), True, TEXT_COLOR)
            canvas.blit(label, (rect.left + 34, rect.top + 6))
            detail = subtitle_font.render(f"#{get_role_display_number(name)}", True, (150, 164, 180))
            canvas.blit(detail, (rect.left + 34, rect.top + 26))
            if disabled:
                cross = button_font.render("✕", True, (255, 120, 110))
                canvas.blit(cross, cross.get_rect(topright=(rect.right - 10, rect.top + 4)))

        back_rect = pygame.Rect(244, 754, 312, 36)
        draw_panel(canvas, back_rect, MENU_BUTTON_HOVER if mouse_pos is not None and back_rect.collidepoint(mouse_pos) else MENU_BUTTON, radius=10, shadow_offset=(2, 2))
        back_text = subtitle_font.render("返回主菜单", True, TEXT_COLOR)
        canvas.blit(back_text, back_text.get_rect(center=back_rect.center))
        present_canvas(screen, canvas, canvas_rect)
        pygame.display.flip()
        clock.tick(FPS)


def bet_loop(screen, clock, title_font, subtitle_font, body_font, button_font, game_state):
    characters = [c for c in game_state.get("battle_participants", game_state.get("characters", [])) if c.alive]
    if not characters:
        return "skip"
    stats = load_win_rate_stats()
    grid_left, grid_top = 28, 150
    cols = 5
    cell_w, cell_h = 142, 62
    grid_panel = pygame.Rect(16, 132, SCREEN_WIDTH - 32, 590)
    rows_visible = (grid_panel.height - 20) // cell_h
    scroll_row = 0

    def visible_chars():
        start = scroll_row * cols
        return characters[start : start + rows_visible * cols]

    while True:
        canvas_rect, device_pixel_ratio = get_window_transform(screen)
        mouse_pos = map_window_pos_to_canvas(pygame.mouse.get_pos(), canvas_rect, device_pixel_ratio)
        cell_rects = {}
        visible = visible_chars()
        for index, char in enumerate(visible):
            col = index % cols
            row = index // cols
            rect = pygame.Rect(grid_left + col * (cell_w + 10), grid_top + row * (cell_h + 10), cell_w, cell_h)
            cell_rects[id(char)] = rect

        skip_rect = pygame.Rect(180, 744, 200, 36)
        cancel_rect = pygame.Rect(420, 744, 200, 36)
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.VIDEORESIZE:
                screen = pygame.display.set_mode((max(1, event.w), max(1, event.h)), WINDOW_FLAGS)
                menu_art.apply_window_icon()
                canvas_rect, device_pixel_ratio = get_window_transform(screen)
                continue
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                mapped_pos = map_window_pos_to_canvas(event.pos, canvas_rect, device_pixel_ratio)
                if mapped_pos is None:
                    continue
                if skip_rect.collidepoint(mapped_pos):
                    return "skip"
                if cancel_rect.collidepoint(mapped_pos):
                    return "cancel"
                for cid, rect in cell_rects.items():
                    if rect.collidepoint(mapped_pos):
                        return next(c.job_name for c in visible if id(c) == cid)
            if event.type == pygame.MOUSEWHEEL:
                hover_pos = map_window_pos_to_canvas(pygame.mouse.get_pos(), canvas_rect, device_pixel_ratio)
                if hover_pos is not None and grid_panel.collidepoint(hover_pos):
                    scroll_row = int(clamp(scroll_row - event.y, 0, max(0, (len(characters) + cols - 1) // cols - rows_visible)))
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                return "cancel"

        canvas = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT))
        menu_art.draw_app_backdrop(canvas)
        draw_screen_heading(canvas, title_font, "入场押注：猜本局冠军！猜中结算送上冠军称号", center_y=66)
        hint = subtitle_font.render("点击角色头像押注 · 参考下方历史胜率 · 滚轮滚动 · 也可跳过或返回", True, (150, 164, 180))
        canvas.blit(hint, hint.get_rect(center=(SCREEN_WIDTH // 2, 100)))
        draw_panel(canvas, grid_panel, (16, 22, 30), radius=14)

        for char in visible:
            rect = cell_rects[id(char)]
            data = get_pokedex_data(char.job_name)
            draw_panel(canvas, rect, (24, 30, 40), border_color=(60, 70, 84), radius=8, shadow_offset=(1, 1))
            draw_character_icon(
                canvas, char.job_name, data.get("shape", "circle"), data.get("color", (180, 180, 180)),
                pygame.Rect(rect.left + 4, rect.top + 4, 42, rect.height - 8),
            )
            name = body_font.render(truncate_text(data.get("display_name", char.job_name), body_font, rect.width - 56), True, TEXT_COLOR)
            canvas.blit(name, (rect.left + 50, rect.top + 8))
            num = subtitle_font.render(f"#{get_role_display_number(char.job_name)}", True, (150, 164, 180))
            canvas.blit(num, (rect.left + 50, rect.top + 30))
            entry = stats.get(char.job_name, {})
            matches = max(0, int(entry.get("matches", 0)))
            if matches >= 1:
                wr = max(0.0, int(entry.get("wins", 0))) / matches * 100.0
                win_text = f"{wr:.0f}% · {matches}场"
                win_color = (120, 210, 160) if wr >= 50.0 else (220, 120, 110)
            else:
                win_text = "暂无战绩"
                win_color = (110, 124, 142)
            win_surface = subtitle_font.render(win_text, True, win_color)
            canvas.blit(win_surface, (rect.left + 50, rect.top + 44))

        for rect, text in ((skip_rect, "不押注，直接战斗"), (cancel_rect, "返回主菜单")):
            hover = mouse_pos is not None and rect.collidepoint(mouse_pos)
            draw_panel(canvas, rect, MENU_BUTTON_HOVER if hover else MENU_BUTTON, radius=10, shadow_offset=(2, 2))
            label = subtitle_font.render(text, True, TEXT_COLOR)
            canvas.blit(label, label.get_rect(center=rect.center))

        present_canvas(screen, canvas, canvas_rect)
        pygame.display.flip()
        clock.tick(FPS)


def duel_placement_valid(unit, new_pos, units, mid_x):
    if unit["team"] == 1 and new_pos.x > mid_x + 2.0:
        return False
    if unit["team"] == 2 and new_pos.x < mid_x - 2.0:
        return False
    for other in units:
        if other is unit:
            continue
        if (other["pos"] - new_pos).length() < 26.0:
            return False
    return True


def setup_loop(screen, clock, title_font, subtitle_font, body_font, button_font, red_jobs, blue_jobs):
    mid_x = (ARENA_RECT.left + ARENA_RECT.right) / 2.0
    units = []

    def apply_default_positions():
        units.clear()
        for index, job in enumerate(red_jobs):
            pos = pygame.Vector2(ARENA_RECT.left + 110 + index * 54, ARENA_RECT.bottom - 110 - index * 54)
            units.append({"job": job, "team": 1, "pos": pos, "radius": 12})
        for index, job in enumerate(blue_jobs):
            pos = pygame.Vector2(ARENA_RECT.right - 110 - index * 54, ARENA_RECT.top + 110 + index * 54)
            units.append({"job": job, "team": 2, "pos": pos, "radius": 12})

    apply_default_positions()
    dragging = None

    while True:
        canvas_rect, device_pixel_ratio = get_window_transform(screen)
        mouse_pos = map_window_pos_to_canvas(pygame.mouse.get_pos(), canvas_rect, device_pixel_ratio)
        start_rect = pygame.Rect(180, 726, 180, 44)
        reset_rect = pygame.Rect(380, 726, 160, 44)
        back_rect = pygame.Rect(560, 734, 150, 40)

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.VIDEORESIZE:
                screen = pygame.display.set_mode((max(1, event.w), max(1, event.h)), WINDOW_FLAGS)
                menu_art.apply_window_icon()
                canvas_rect, device_pixel_ratio = get_window_transform(screen)
                continue
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                mapped_pos = map_window_pos_to_canvas(event.pos, canvas_rect, device_pixel_ratio)
                if mapped_pos is None:
                    continue
                if start_rect.collidepoint(mapped_pos):
                    return {"red": [u["pos"] for u in units if u["team"] == 1], "blue": [u["pos"] for u in units if u["team"] == 2]}
                if reset_rect.collidepoint(mapped_pos):
                    apply_default_positions()
                    continue
                if back_rect.collidepoint(mapped_pos):
                    return "back"
                if mapped_pos.x < ARENA_RECT.right and mapped_pos.y < ARENA_RECT.bottom:
                    for unit in units:
                        if (unit["pos"] - pygame.Vector2(mapped_pos)).length() < 22:
                            dragging = unit
                            break
            if event.type == pygame.MOUSEMOTION and dragging is not None:
                mapped_pos = map_window_pos_to_canvas(event.pos, canvas_rect, device_pixel_ratio)
                if mapped_pos is not None:
                    dragging["pos"] = pygame.Vector2(mapped_pos)
            if event.type == pygame.MOUSEBUTTONUP and event.button == 1 and dragging is not None:
                if not duel_placement_valid(dragging, dragging["pos"], units, mid_x):
                    for team_jobs, team_id in ((red_jobs, 1), (blue_jobs, 2)):
                        for index, job in enumerate(team_jobs):
                            unit = next((u for u in units if u["job"] == job and u["team"] == team_id), None)
                            if unit is dragging:
                                if team_id == 1:
                                    unit["pos"] = pygame.Vector2(ARENA_RECT.left + 110 + index * 54, ARENA_RECT.bottom - 110 - index * 54)
                                else:
                                    unit["pos"] = pygame.Vector2(ARENA_RECT.right - 110 - index * 54, ARENA_RECT.top + 110 + index * 54)
                dragging = None
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                return "back"

        canvas = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT))
        canvas.fill(BACKGROUND_COLOR)
        draw_grid(canvas)
        # 半场领地底色
        overlay = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT), pygame.SRCALPHA)
        pygame.draw.rect(overlay, (224, 84, 76, 10), pygame.Rect(ARENA_RECT.left, ARENA_RECT.top, round(mid_x - ARENA_RECT.left), ARENA_RECT.height))
        pygame.draw.rect(overlay, (96, 160, 255, 10), pygame.Rect(round(mid_x), ARENA_RECT.top, ARENA_RECT.right - round(mid_x), ARENA_RECT.height))
        canvas.blit(overlay, (0, 0))
        pygame.draw.rect(canvas, BORDER_COLOR, ARENA_RECT, 3)
        pygame.draw.line(canvas, (255, 214, 120), (round(mid_x), ARENA_RECT.top), (round(mid_x), ARENA_RECT.bottom), 2)
        draw_screen_heading(canvas, title_font, "战前布阵：拖拽角色到自己半场任意位置", center_y=40)
        hint = subtitle_font.render("红方只能放左半场 · 蓝方只能放右半场 · 不可重叠 · Esc 返回选人", True, (150, 164, 180))
        canvas.blit(hint, hint.get_rect(center=(SCREEN_WIDTH // 2, 72)))
        red_hint = subtitle_font.render("红方领地（左）", True, (255, 170, 160))
        canvas.blit(red_hint, (ARENA_RECT.left + 14, ARENA_RECT.top + 10))
        blue_hint = subtitle_font.render("蓝方领地（右）", True, (150, 200, 255))
        canvas.blit(blue_hint, blue_hint.get_rect(topright=(ARENA_RECT.right - 14, ARENA_RECT.top + 10)))

        for unit in units:
            data = get_pokedex_data(unit["job"])
            frame_size = int(unit["radius"] * 2) + 8
            frame = pygame.Rect(0, 0, frame_size, frame_size)
            frame.center = (round(unit["pos"].x), round(unit["pos"].y))
            draw_character_icon(
                canvas, unit["job"], data.get("shape", "circle"), data.get("color", (180, 180, 180)),
                frame,
            )
            ring = (224, 84, 76) if unit["team"] == 1 else (96, 160, 255)
            pygame.draw.circle(canvas, ring, (round(unit["pos"].x), round(unit["pos"].y)), unit["radius"] + 4, 2)
            name_s = subtitle_font.render(truncate_text(data.get("display_name", unit["job"]), subtitle_font, 70), True, TEXT_COLOR)
            canvas.blit(name_s, name_s.get_rect(center=(round(unit["pos"].x), round(unit["pos"].y - unit["radius"] - 18))))

        for rect, label in ((start_rect, "开始对战"), (reset_rect, "恢复默认"), (back_rect, "返回选人")):
            hover = mouse_pos is not None and rect.collidepoint(mouse_pos)
            color = MENU_ACCENT if label == "开始对战" and hover else MENU_BUTTON_HOVER if hover else (MENU_BUTTON if label != "开始对战" else MENU_ACCENT)
            draw_panel(canvas, rect, color, radius=10, shadow_offset=(2, 2))
            label_s = subtitle_font.render(label, True, TEXT_COLOR)
            canvas.blit(label_s, label_s.get_rect(center=rect.center))

        present_canvas(screen, canvas, canvas_rect)
        pygame.display.flip()
        clock.tick(FPS)


def random_duel_team(size, exclude=(), respect_ban=True):
    """从可选角色池无重复随机抽取 size 名角色组成一队。"""
    pool = [
        name for name in get_pokedex_ordered_names()
        if name not in exclude
        and (not respect_ban or name not in runtime._DISABLED_ROLE_KEYS)
    ]
    random.shuffle(pool)
    return pool[: max(0, int(size))]


def random_duel_count_center(minus_rect, plus_rect):
    """数量数字的绘制中心：取减号与加号按钮之间的空隙中点，避免压住按钮。"""
    return ((minus_rect.right + plus_rect.left) // 2, minus_rect.centery)


MANUAL_TEAM_PANEL_RECT = pygame.Rect(36, 110, 808, 560)
MANUAL_TEAM_GRID_COLS = 5
MANUAL_TEAM_GRID_ROWS = 8
MANUAL_TEAM_PAGE_SIZE = MANUAL_TEAM_GRID_COLS * MANUAL_TEAM_GRID_ROWS
MANUAL_TEAM_GRID_ORIGIN = (59, 120)
MANUAL_TEAM_CARD_SIZE = (146, 58)
MANUAL_TEAM_GRID_GAP = (8, 6)


def manual_team_page_count(total, page_size=MANUAL_TEAM_PAGE_SIZE):
    """手动选人网格总页数（至少 1 页）。"""
    total = max(0, int(total))
    return max(1, (total + page_size - 1) // page_size)


def manual_team_grid_rects(total, page=0, cols=MANUAL_TEAM_GRID_COLS, rows=MANUAL_TEAM_GRID_ROWS,
                           origin=MANUAL_TEAM_GRID_ORIGIN, card=MANUAL_TEAM_CARD_SIZE,
                           gap=MANUAL_TEAM_GRID_GAP):
    """返回某页 5×8 网格的 40 个卡片矩形；越界槽位为 None。"""
    total = max(0, int(total))
    cols = max(1, int(cols))
    rows = max(1, int(rows))
    page = max(0, int(page))
    start = page * cols * rows
    rects = []
    for slot in range(cols * rows):
        index = start + slot
        if index >= total:
            rects.append(None)
            continue
        col = slot % cols
        row = slot // cols
        rects.append(
            pygame.Rect(
                origin[0] + col * (card[0] + gap[0]),
                origin[1] + row * (card[1] + gap[1]),
                card[0], card[1],
            )
        )
    return rects


def manual_team_toggle(selected, name, exclude=(), team_max=8):
    """切换选择；返回 added / removed / excluded / full。"""
    if name in selected:
        selected.remove(name)
        return "removed"
    if name in exclude:
        return "excluded"
    if len(selected) >= team_max:
        return "full"
    selected.append(name)
    return "added"


def manual_team_pick_loop(screen, clock, title_font, subtitle_font, body_font, button_font, selected, exclude, team_max=8):
    """手动挑选一队角色（随机擂台蓝方补选）：固定 5×8 网格分页，返回列表或 None。"""
    ordered_names = get_pokedex_ordered_names()
    exclude = set(exclude)
    selected = [name for name in selected if name in ordered_names and name not in exclude]
    total = len(ordered_names)
    page = 0
    page_count = manual_team_page_count(total)
    focus_slot = 0
    keyboard_mode = True
    notice = ""
    notice_until = 0
    tiny_font = create_ui_font(12)
    panel = MANUAL_TEAM_PANEL_RECT
    prev_rect = pygame.Rect(224, 636, 120, 28)
    next_rect = pygame.Rect(536, 636, 120, 28)
    confirm_rect = pygame.Rect(244, 736, 312, 44)
    cancel_rect = pygame.Rect(244, 790, 312, 40)

    def set_notice(text):
        nonlocal notice, notice_until
        notice = text
        notice_until = pygame.time.get_ticks() + 1300

    def toggle_name(name):
        result = manual_team_toggle(selected, name, exclude, team_max)
        if result == "excluded":
            set_notice("该角色已被红方占用")
        elif result == "full":
            set_notice("最多选择 %d 名角色" % team_max)
        return result

    while True:
        canvas_rect, device_pixel_ratio = get_window_transform(screen)
        page = max(0, min(page_count - 1, page))
        page_rects = manual_team_grid_rects(total, page)
        mouse_pos = map_window_pos_to_canvas(pygame.mouse.get_pos(), canvas_rect, device_pixel_ratio)

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.VIDEORESIZE:
                screen = pygame.display.set_mode((max(1, event.w), max(1, event.h)), WINDOW_FLAGS)
                menu_art.apply_window_icon()
                canvas_rect, device_pixel_ratio = get_window_transform(screen)
                continue
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    return None
                if event.key == pygame.K_PAGEUP:
                    page = max(0, page - 1)
                    continue
                if event.key == pygame.K_PAGEDOWN:
                    page = min(page_count - 1, page + 1)
                    continue
                if event.key in (pygame.K_LEFT, pygame.K_a, pygame.K_RIGHT, pygame.K_d,
                                 pygame.K_UP, pygame.K_w, pygame.K_DOWN, pygame.K_s):
                    keyboard_mode = True
                    col = focus_slot % MANUAL_TEAM_GRID_COLS
                    row = focus_slot // MANUAL_TEAM_GRID_COLS
                    if event.key in (pygame.K_LEFT, pygame.K_a) and col > 0:
                        focus_slot -= 1
                    elif event.key in (pygame.K_RIGHT, pygame.K_d) and col < MANUAL_TEAM_GRID_COLS - 1:
                        focus_slot += 1
                    elif event.key in (pygame.K_UP, pygame.K_w) and row > 0:
                        focus_slot -= MANUAL_TEAM_GRID_COLS
                    elif event.key in (pygame.K_DOWN, pygame.K_s) and row < MANUAL_TEAM_GRID_ROWS - 1:
                        focus_slot += MANUAL_TEAM_GRID_COLS
                    continue
                if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                    keyboard_mode = True
                    index = page * MANUAL_TEAM_PAGE_SIZE + focus_slot
                    if index < total:
                        toggle_name(ordered_names[index])
                    continue
            if event.type == pygame.MOUSEMOTION:
                keyboard_mode = False
            if event.type == pygame.MOUSEWHEEL:
                if event.y > 0:
                    page = max(0, page - 1)
                elif event.y < 0:
                    page = min(page_count - 1, page + 1)
                continue
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                mapped_pos = map_window_pos_to_canvas(event.pos, canvas_rect, device_pixel_ratio)
                if mapped_pos is None:
                    continue
                if cancel_rect.collidepoint(mapped_pos):
                    return None
                if confirm_rect.collidepoint(mapped_pos):
                    if selected:
                        return selected
                    set_notice("请至少选择 1 名角色")
                    continue
                if prev_rect.collidepoint(mapped_pos):
                    page = max(0, page - 1)
                    focus_slot = 0
                    continue
                if next_rect.collidepoint(mapped_pos):
                    page = min(page_count - 1, page + 1)
                    focus_slot = 0
                    continue
                for slot, rect in enumerate(page_rects):
                    if rect is None or not rect.collidepoint(mapped_pos):
                        continue
                    focus_slot = slot
                    keyboard_mode = False
                    index = page * MANUAL_TEAM_PAGE_SIZE + slot
                    if index < total:
                        toggle_name(ordered_names[index])
                    break

        canvas = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT))
        menu_art.draw_app_backdrop(canvas)
        draw_screen_heading(canvas, title_font, "手动选择蓝方（每队 1~8 人）", center_y=62)
        hint = subtitle_font.render("点击角色加入/移出 · 滚轮翻页 · Esc 取消", True, (150, 164, 180))
        canvas.blit(hint, hint.get_rect(center=(SCREEN_WIDTH // 2, 98)))
        selected_text = subtitle_font.render(
            "已选 %d / %d" % (len(selected), team_max), True, (120, 180, 255),
        )
        canvas.blit(selected_text, selected_text.get_rect(midright=(SCREEN_WIDTH - 38, 98)))
        draw_panel(canvas, panel, (16, 22, 30), radius=12)

        for slot, rect in enumerate(page_rects):
            if rect is None:
                draw_panel(canvas, rect, (14, 18, 25), border_color=(32, 40, 52), radius=8, shadow_offset=(0, 0))
                continue
            name = ordered_names[page * MANUAL_TEAM_PAGE_SIZE + slot]
            data = get_pokedex_data(name)
            is_sel = name in selected
            is_excl = name in exclude
            hovered = mouse_pos is not None and rect.collidepoint(mouse_pos)
            focused = keyboard_mode and slot == focus_slot
            fill = (24, 34, 56) if is_sel else (38, 30, 30) if is_excl else (20, 26, 34)
            border = (96, 160, 255) if is_sel else (120, 80, 80) if is_excl else (56, 66, 80)
            if hovered and not is_sel and not is_excl:
                border = (120, 170, 240)
            if focused:
                border = (150, 200, 255) if is_sel else (255, 214, 120)
            draw_panel(canvas, rect, fill, border_color=border, radius=8, shadow_offset=(1, 1))
            draw_character_icon(
                canvas, name, data.get("shape", "circle"), data.get("color", (180, 180, 180)),
                pygame.Rect(rect.left + 5, rect.centery - 18, 36, 36),
            )
            reserve = 22 if is_sel else 34 if is_excl else 8
            name_width = max(20, rect.width - 46 - reserve)
            label = body_font.render(
                truncate_text(data.get("display_name", name), body_font, name_width),
                True, TEXT_COLOR,
            )
            canvas.blit(label, (rect.left + 46, rect.top + 4))
            num = tiny_font.render(
                "#%s · %s" % (get_role_display_number(name), data.get("display_attack_tag", "")),
                True, (150, 164, 180),
            )
            canvas.blit(num, (rect.left + 46, rect.top + 32))
            if is_sel:
                badge_center = (rect.right - 12, rect.top + 12)
                pygame.draw.circle(canvas, (96, 160, 255), badge_center, 9)
                order = tiny_font.render(str(selected.index(name) + 1), True, (10, 20, 34))
                canvas.blit(order, order.get_rect(center=badge_center))
            elif is_excl:
                tag = tiny_font.render("红方", True, (224, 84, 76))
                canvas.blit(tag, tag.get_rect(topright=(rect.right - 4, rect.top + 5)))

        prev_active = page > 0
        next_active = page < page_count - 1
        for btn_rect, label, active in (
            (prev_rect, "‹ 上一页", prev_active),
            (next_rect, "下一页 ›", next_active),
        ):
            draw_panel(
                canvas, btn_rect,
                MENU_BUTTON if active else MENU_BUTTON_DISABLED,
                radius=8, shadow_offset=(1, 1),
            )
            btn_text = body_font.render(label, True, TEXT_COLOR if active else (112, 124, 140))
            canvas.blit(btn_text, btn_text.get_rect(center=btn_rect.center))
        page_text = body_font.render("第 %d / %d 页" % (page + 1, page_count), True, TEXT_COLOR)
        canvas.blit(page_text, page_text.get_rect(center=(SCREEN_WIDTH // 2, prev_rect.centery)))

        if notice and pygame.time.get_ticks() < notice_until:
            notice_text = subtitle_font.render(notice, True, (255, 150, 130))
            canvas.blit(notice_text, notice_text.get_rect(center=(SCREEN_WIDTH // 2, 702)))

        ready = bool(selected)
        draw_panel(canvas, confirm_rect, (255, 214, 120) if ready else MENU_BUTTON_DISABLED, radius=10, shadow_offset=(2, 2))
        confirm_text = button_font.render("确认（%d 人）" % len(selected), True, TEXT_COLOR) if ready else subtitle_font.render("请至少选择 1 名角色", True, (150, 164, 180))
        canvas.blit(confirm_text, confirm_text.get_rect(center=confirm_rect.center))
        draw_panel(canvas, cancel_rect, MENU_BUTTON, radius=10, shadow_offset=(2, 2))
        back_text = subtitle_font.render("取消", True, TEXT_COLOR)
        canvas.blit(back_text, back_text.get_rect(center=cancel_rect.center))

        present_canvas(screen, canvas, canvas_rect)
        pygame.display.flip()
        clock.tick(FPS)


def random_duel_loop(screen, clock, title_font, subtitle_font, body_font, button_font):
    """随机擂台赛：红方随机组队（1~8 人），蓝方可随机或手动选。"""
    TEAM_MAX = 8
    RED_COLOR = (224, 84, 76)
    BLUE_COLOR = (96, 160, 255)
    overtime_mode = DUEL_OVERTIME_SHRINK
    counts = {"red": 8, "blue": 8}
    teams = {"red": [], "blue": []}
    respect_ban = True
    panels = {"red": pygame.Rect(36, 150, 390, 470), "blue": pygame.Rect(454, 150, 390, 470)}

    def reroll(side):
        other = teams["blue" if side == "red" else "red"]
        teams[side] = random_duel_team(counts[side], exclude=set(other), respect_ban=respect_ban)
        if len(teams[side]) > counts[side]:
            teams[side] = teams[side][: counts[side]]

    reroll("red")
    reroll("blue")

    while True:
        canvas_rect, device_pixel_ratio = get_window_transform(screen)
        mouse_pos = map_window_pos_to_canvas(pygame.mouse.get_pos(), canvas_rect, device_pixel_ratio)
        minus_rects = {"red": pygame.Rect(134, 186, 34, 34), "blue": pygame.Rect(552, 186, 34, 34)}
        plus_rects = {"red": pygame.Rect(238, 186, 34, 34), "blue": pygame.Rect(656, 186, 34, 34)}
        rand_count_rects = {"red": pygame.Rect(284, 186, 130, 34), "blue": pygame.Rect(702, 186, 130, 34)}
        reroll_rects = {"red": pygame.Rect(48, 230, 366, 40), "blue": pygame.Rect(466, 230, 366, 40)}
        manual_blue_rect = pygame.Rect(466, 278, 366, 34)
        respect_ban_rect = pygame.Rect(330, 110, 220, 28)
        start_rect = pygame.Rect(244, 736, 312, 44)
        back_rect = pygame.Rect(244, 790, 312, 40)
        overtime_rects = {}
        for mode_index, (mode_key, _mode_name, _mode_desc) in enumerate(DUEL_OVERTIME_MODES):
            overtime_rects[mode_key] = pygame.Rect(200 + mode_index * 186, 664, 176, 40)
        desc_rect_center = (SCREEN_WIDTH // 2, 722)
        card_rects = {"red": {}, "blue": {}}

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.VIDEORESIZE:
                screen = pygame.display.set_mode((max(1, event.w), max(1, event.h)), WINDOW_FLAGS)
                menu_art.apply_window_icon()
                canvas_rect, device_pixel_ratio = get_window_transform(screen)
                continue
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                return "menu"
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                mapped_pos = map_window_pos_to_canvas(event.pos, canvas_rect, device_pixel_ratio)
                if mapped_pos is None:
                    continue
                if back_rect.collidepoint(mapped_pos):
                    return "menu"
                if respect_ban_rect.collidepoint(mapped_pos):
                    respect_ban = not respect_ban
                    continue
                picked_mode = None
                for mode_key, mode_rect in overtime_rects.items():
                    if mode_rect.collidepoint(mapped_pos):
                        picked_mode = mode_key
                        break
                if picked_mode is not None:
                    overtime_mode = picked_mode
                    continue
                if start_rect.collidepoint(mapped_pos) and teams["red"] and teams["blue"]:
                    prep = setup_loop(
                        screen, clock, title_font, subtitle_font, body_font, button_font,
                        list(teams["red"]), list(teams["blue"]),
                    )
                    if prep == "back":
                        continue
                    return _run_duel(
                        screen, clock, title_font, subtitle_font, body_font, button_font,
                        list(teams["red"]), list(teams["blue"]),
                        prep["red"], prep["blue"], overtime_mode=overtime_mode,
                    )
                for side in ("red", "blue"):
                    if minus_rects[side].collidepoint(mapped_pos):
                        counts[side] = max(1, counts[side] - 1)
                        teams[side] = teams[side][: counts[side]]
                    elif plus_rects[side].collidepoint(mapped_pos):
                        counts[side] = min(TEAM_MAX, counts[side] + 1)
                    elif rand_count_rects[side].collidepoint(mapped_pos):
                        counts[side] = random.randint(1, TEAM_MAX)
                    elif reroll_rects[side].collidepoint(mapped_pos):
                        reroll(side)
                if manual_blue_rect.collidepoint(mapped_pos):
                    picked = manual_team_pick_loop(
                        screen, clock, title_font, subtitle_font, body_font, button_font,
                        list(teams["blue"]), set(teams["red"]), TEAM_MAX,
                    )
                    if picked is not None:
                        teams["blue"] = list(picked)
                    continue
                # 点击预览卡片删除该角色
                for side in ("red", "blue"):
                    for name, rect in card_rects[side].items():
                        if rect.collidepoint(mapped_pos) and name in teams[side]:
                            teams[side].remove(name)
                            break

        canvas = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT))
        menu_art.draw_app_backdrop(canvas)
        draw_screen_heading(canvas, title_font, "随机擂台赛：随机红队 vs 蓝队（每队 1~8 人）", center_y=62)
        hint = subtitle_font.render("设定数量后点「随机队伍」· 点预览卡片可移除 · Esc 返回", True, (150, 164, 180))
        canvas.blit(hint, hint.get_rect(center=(SCREEN_WIDTH // 2, 92)))
        draw_panel(canvas, respect_ban_rect, (20, 40, 56) if respect_ban else (46, 40, 40), border_color=(120, 156, 206) if respect_ban else (120, 80, 80), radius=8, shadow_offset=(1, 1))
        rb_text = subtitle_font.render("尊重禁用角色：开" if respect_ban else "尊重禁用角色：关", True, TEXT_COLOR)
        canvas.blit(rb_text, rb_text.get_rect(center=respect_ban_rect.center))

        for side, panel, team_color in (("red", panels["red"], RED_COLOR), ("blue", panels["blue"], BLUE_COLOR)):
            draw_panel(canvas, panel, (16, 22, 30), radius=12)
            side_title = subtitle_font.render(f"{'红队' if side == 'red' else '蓝队'}（{len(teams[side])}/{counts[side]}）", True, team_color)
            canvas.blit(side_title, side_title.get_rect(center=(panel.centerx, panel.top + 22)))
            draw_panel(canvas, minus_rects[side], MENU_BUTTON, radius=8, shadow_offset=(1, 1))
            canvas.blit(subtitle_font.render("−", True, TEXT_COLOR), subtitle_font.render("−", True, TEXT_COLOR).get_rect(center=minus_rects[side].center))
            count_text = subtitle_font.render(str(counts[side]), True, TEXT_COLOR)
            canvas.blit(
                count_text,
                count_text.get_rect(
                    center=random_duel_count_center(
                        minus_rects[side], plus_rects[side]
                    )
                ),
            )
            draw_panel(canvas, plus_rects[side], MENU_BUTTON, radius=8, shadow_offset=(1, 1))
            canvas.blit(subtitle_font.render("＋", True, TEXT_COLOR), subtitle_font.render("＋", True, TEXT_COLOR).get_rect(center=plus_rects[side].center))
            draw_panel(canvas, rand_count_rects[side], MENU_BUTTON_HOVER if mouse_pos is not None and rand_count_rects[side].collidepoint(mouse_pos) else MENU_BUTTON, radius=8, shadow_offset=(1, 1))
            rc_text = subtitle_font.render("随机数量", True, TEXT_COLOR)
            canvas.blit(rc_text, rc_text.get_rect(center=rand_count_rects[side].center))
            draw_panel(canvas, reroll_rects[side], (255, 214, 120) if mouse_pos is not None and reroll_rects[side].collidepoint(mouse_pos) else (52, 44, 24), radius=10, shadow_offset=(2, 2))
            rr_text = subtitle_font.render("🎲 随机队伍", True, TEXT_COLOR)
            canvas.blit(rr_text, rr_text.get_rect(center=reroll_rects[side].center))
            if side == "blue":
                draw_panel(canvas, manual_blue_rect, MENU_BUTTON_HOVER if mouse_pos is not None and manual_blue_rect.collidepoint(mouse_pos) else MENU_BUTTON, radius=8, shadow_offset=(1, 1))
                mb_text = subtitle_font.render("手动选蓝方 →", True, TEXT_COLOR)
                canvas.blit(mb_text, mb_text.get_rect(center=manual_blue_rect.center))
            # 预览卡片：2 列网格
            preview_top = panel.top + 176
            for index, name in enumerate(teams[side]):
                col = index % 2
                row = index // 2
                rect = pygame.Rect(panel.left + 14 + col * 184, preview_top + row * 52, 172, 46)
                card_rects[side][name] = rect
                data = get_pokedex_data(name)
                fill = (58, 26, 24) if side == "red" else (24, 34, 56)
                draw_panel(canvas, rect, fill, border_color=team_color, radius=8, shadow_offset=(1, 1))
                draw_character_icon(
                    canvas, name, data.get("shape", "circle"), data.get("color", (180, 180, 180)),
                    pygame.Rect(rect.left + 3, rect.top + 3, 32, rect.height - 6),
                )
                label = body_font.render(truncate_text(data.get("display_name", name), body_font, 110), True, TEXT_COLOR)
                canvas.blit(label, (rect.left + 40, rect.top + 6))
                num = subtitle_font.render(f"#{get_role_display_number(name)}", True, (150, 164, 180))
                canvas.blit(num, (rect.left + 40, rect.top + 26))
            if not teams[side]:
                empty = subtitle_font.render("（尚未随机）", True, (110, 124, 140))
                canvas.blit(empty, empty.get_rect(center=(panel.centerx, preview_top + 40)))

        # 超时效果选择器
        mode_label = subtitle_font.render("超时效果", True, (150, 164, 180))
        canvas.blit(mode_label, mode_label.get_rect(midleft=(36, 684)))
        for mode_key, mode_name, mode_desc in DUEL_OVERTIME_MODES:
            mode_rect = overtime_rects[mode_key]
            active = mode_key == overtime_mode
            hovered = mouse_pos is not None and mode_rect.collidepoint(mouse_pos)
            if active:
                fill = MENU_ACCENT
            elif hovered:
                fill = MENU_BUTTON_HOVER
            else:
                fill = MENU_BUTTON
            draw_panel(canvas, mode_rect, fill, radius=10, shadow_offset=(1, 1))
            name_surface = subtitle_font.render(mode_name, True, TEXT_COLOR)
            canvas.blit(name_surface, name_surface.get_rect(center=(mode_rect.centerx, mode_rect.centery)))
        active_desc = next((desc for key, _name, desc in DUEL_OVERTIME_MODES if key == overtime_mode), "")
        desc_surface = body_font.render(active_desc, True, (150, 164, 180))
        canvas.blit(desc_surface, desc_rect_center)

        red_count, blue_count = len(teams["red"]), len(teams["blue"])
        ready = red_count >= 1 and blue_count >= 1
        draw_panel(canvas, start_rect, (255, 214, 120) if ready else MENU_BUTTON_DISABLED, radius=10, shadow_offset=(2, 2))
        if ready:
            start_text = button_font.render(f"开始对战 · {red_count} vs {blue_count}", True, TEXT_COLOR)
        else:
            start_text = subtitle_font.render("请先为双方各生成至少 1 名角色", True, (150, 164, 180))
        canvas.blit(start_text, start_text.get_rect(center=start_rect.center))
        draw_panel(canvas, back_rect, MENU_BUTTON_HOVER if mouse_pos is not None and back_rect.collidepoint(mouse_pos) else MENU_BUTTON, radius=10, shadow_offset=(2, 2))
        back_text = subtitle_font.render("返回主菜单", True, TEXT_COLOR)
        canvas.blit(back_text, back_text.get_rect(center=back_rect.center))

        present_canvas(screen, canvas, canvas_rect)
        pygame.display.flip()
        clock.tick(FPS)


def campaign_select_loop(screen, clock, title_font, subtitle_font, body_font, button_font):
    """闯关模式队伍选择循环，返回已选角色列表或 None。"""
    ordered_names = get_pokedex_ordered_names()
    selected = []
    scroll = 0
    row_h = 44
    panel = pygame.Rect(36, 110, 600, 560)
    visible = panel.height // row_h
    max_scroll = max(0, len(ordered_names) - visible)
    dragging_scrollbar = False

    while True:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                return None
            if event.type == pygame.VIDEORESIZE:
                screen = pygame.display.set_mode((max(1, event.w), max(1, event.h)), WINDOW_FLAGS)
                menu_art.apply_window_icon()
                continue
            if event.type == pygame.MOUSEWHEEL:
                scroll = max(0, min(max_scroll, scroll - event.y))
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                bar_x = panel.right - 10
                track = pygame.Rect(bar_x, panel.top + 6, 8, panel.height - 12)
                thumb_h = max(28, round(track.height * visible / max(1, len(ordered_names))))
                ratio = (scroll / max_scroll) if max_scroll > 0 else 0
                thumb = pygame.Rect(track.left, track.top + round((track.height - thumb_h) * ratio), 8, thumb_h)
                if thumb.collidepoint(event.pos) or track.collidepoint(event.pos):
                    dragging_scrollbar = True
                    offset = event.pos[1] - thumb.top
                    if offset < 0 or offset > thumb_h:
                        offset = thumb_h // 2
                    dragging_scrollbar_offset = offset
                    continue
            if event.type == pygame.MOUSEMOTION and dragging_scrollbar:
                bar_x = panel.right - 10
                track = pygame.Rect(bar_x, panel.top + 6, 8, panel.height - 12)
                thumb_h = max(28, round(track.height * visible / max(1, len(ordered_names))))
                span = max(1, track.height - thumb_h)
                new_top = event.pos[1] - dragging_scrollbar_offset - track.top
                ratio = max(0.0, min(1.0, new_top / span))
                scroll = round(ratio * max_scroll)
                continue
            if event.type == pygame.MOUSEBUTTONUP and event.button == 1:
                dragging_scrollbar = False
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                mapped_pos = event.pos
                if pygame.Rect(244, 790, 312, 40).collidepoint(mapped_pos):
                    return None
                if pygame.Rect(244, 736, 312, 44).collidepoint(mapped_pos) and selected:
                    return selected
                for index in range(visible):
                    item_index = scroll + index
                    if item_index >= len(ordered_names):
                        break
                    row_rect = pygame.Rect(panel.left + 8, panel.top + 8 + index * row_h, panel.width - 16, row_h - 4)
                    if row_rect.collidepoint(mapped_pos):
                        name = ordered_names[item_index]
                        if name in selected:
                            selected.remove(name)
                        elif len(selected) < campaign.CAMPAIGN_TEAM_START:
                            selected.append(name)
                        break

        draw_campaign_select(screen, title_font, subtitle_font, body_font, button_font, ordered_names, selected, scroll, campaign.CAMPAIGN_TEAM_START, dragging_scrollbar)
        pygame.display.flip()
        clock.tick(FPS)


def campaign_buff_loop(screen, clock, title_font, subtitle_font, body_font, button_font, stage_index, choices, buffs):
    """三选一增益：返回选中的 key 或 None。"""
    while True:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                return None
            if event.type == pygame.VIDEORESIZE:
                screen = pygame.display.set_mode((max(1, event.w), max(1, event.h)), WINDOW_FLAGS)
                menu_art.apply_window_icon()
                continue
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                card_w, card_h, gap = 240, 300, 30
                total = len(choices) * card_w + max(0, len(choices) - 1) * gap
                left = (SCREEN_WIDTH - total) // 2
                for index, key in enumerate(choices):
                    rect = pygame.Rect(left + index * (card_w + gap), 160, card_w, card_h)
                    if rect.collidepoint(event.pos):
                        return key

        draw_campaign_buff(screen, title_font, subtitle_font, body_font, button_font, stage_index, choices, buffs)
        pygame.display.flip()
        clock.tick(FPS)


def campaign_setup_loop(screen, clock, title_font, subtitle_font, body_font, button_font, my_jobs, stage_index, initial=None, enemy_jobs=None, party_stats=None):
    """闯关开战前自选我方站位：仅可拖动我方单位，且限制在左半场。返回位置列表或 "back"/None。"""
    mid_x = (ARENA_RECT.left + ARENA_RECT.right) / 2.0
    units = []

    def default_pos(index):
        return pygame.Vector2(ARENA_RECT.left + 110 + index * 54, ARENA_RECT.bottom - 170 - index * 54)

    def reset_units(use_initial=True):
        units.clear()
        for index, job in enumerate(my_jobs):
            pos = default_pos(index)
            if use_initial and initial and index < len(initial):
                pos = pygame.Vector2(initial[index])
            units.append({"job": job, "pos": pos, "radius": 14})

    reset_units(True)
    dragging = None
    info_scroll = 0
    scene = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT))

    while True:
        canvas_rect, device_pixel_ratio = get_window_transform(screen)
        mouse_pos = map_window_pos_to_canvas(pygame.mouse.get_pos(), canvas_rect, device_pixel_ratio)
        start_rect = pygame.Rect(200, 726, 180, 44)
        reset_rect = pygame.Rect(396, 726, 160, 44)
        back_rect = pygame.Rect(572, 734, 140, 40)

        for event in pygame.event.get():
            if event.type == pygame.MOUSEWHEEL:
                info_scroll = max(0, info_scroll - event.y * 40)
                continue
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                return "back"
            if event.type == pygame.VIDEORESIZE:
                screen = pygame.display.set_mode((max(1, event.w), max(1, event.h)), WINDOW_FLAGS)
                menu_art.apply_window_icon()
                canvas_rect, device_pixel_ratio = get_window_transform(screen)
                continue
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                mapped_pos = map_window_pos_to_canvas(event.pos, canvas_rect, device_pixel_ratio)
                if mapped_pos is None:
                    continue
                if start_rect.collidepoint(mapped_pos):
                    return [u["pos"] for u in units]
                if reset_rect.collidepoint(mapped_pos):
                    reset_units(False)
                    dragging = None
                    continue
                if back_rect.collidepoint(mapped_pos):
                    return "back"
                for unit in units:
                    if (unit["pos"] - pygame.Vector2(mapped_pos)).length() < 24:
                        dragging = unit
                        break
            if event.type == pygame.MOUSEMOTION and dragging is not None:
                mapped_pos = map_window_pos_to_canvas(event.pos, canvas_rect, device_pixel_ratio)
                if mapped_pos is not None:
                    dragging["pos"] = pygame.Vector2(mapped_pos)
            if event.type == pygame.MOUSEBUTTONUP and event.button == 1 and dragging is not None:
                # 限制在左半场且位于战场内
                px = min(max(dragging["pos"].x, ARENA_RECT.left + 26), mid_x - 26)
                py = min(max(dragging["pos"].y, ARENA_RECT.top + 26), ARENA_RECT.bottom - 26)
                dragging["pos"] = pygame.Vector2(px, py)
                dragging = None

        draw_grid(scene)
        draw_ui(scene, title_font, body_font, None) if False else None
        pygame.draw.rect(scene, BORDER_COLOR, ARENA_RECT, 3)
        # 左半场高亮（我方可用区域）
        zone = pygame.Rect(ARENA_RECT.left + 4, ARENA_RECT.top + 4, int(mid_x - ARENA_RECT.left - 4), ARENA_RECT.height - 8)
        pygame.draw.rect(scene, (52, 128, 92), zone, 2)
        pygame.draw.line(scene, (90, 110, 130), (mid_x, ARENA_RECT.top), (mid_x, ARENA_RECT.bottom), 1)
        for unit in units:
            data = get_pokedex_data(unit["job"])
            frame_size = int(unit["radius"] * 2) + 4
            frame = pygame.Rect(0, 0, frame_size, frame_size)
            frame.center = (round(unit["pos"].x), round(unit["pos"].y))
            draw_character_icon(
                scene, unit["job"], data.get("shape", "circle"), data.get("color", (180, 180, 180)),
                frame,
            )
            name_surface = subtitle_font.render(data.get("display_name", unit["job"]), True, (220, 232, 240))
            scene.blit(name_surface, name_surface.get_rect(center=(round(unit["pos"].x), round(unit["pos"].y) + 30)))

                # 右侧：当关敌人 + 我方队伍（可滚动，悬浮显示完整信息）
        if enemy_jobs:
            scale = 1.0 + 0.07 * max(0, stage_index - 1)
            card_x = int(mid_x) + 16
            card_w = int(ARENA_RECT.right - card_x - 16)
            info_top = ARENA_RECT.top + 42
            info_bottom = ARENA_RECT.bottom - 6
            info_rect = pygame.Rect(card_x, info_top, card_w, info_bottom - info_top)
            previous_clip = scene.get_clip()
            scene.set_clip(info_rect)
            y = info_top - info_scroll

            head_rect = pygame.Rect(card_x, y, card_w, 30)
            draw_panel(scene, head_rect, (40, 26, 28), accent_color=(224, 96, 96), radius=8, shadow_offset=(1, 1))
            head_text = subtitle_font.render("敌方阵容 · 强化 x%.2f" % scale, True, (255, 168, 168))
            scene.blit(head_text, head_text.get_rect(center=head_rect.center))
            y = head_rect.bottom + 8

            hover_info = None
            for enemy_job in enemy_jobs[:7]:
                data = get_pokedex_data(enemy_job)
                is_boss = str(enemy_job).startswith("CampaignBoss_")
                row_h = 92 if is_boss else 70
                row = pygame.Rect(card_x, y, card_w, row_h)
                border = (232, 120, 96) if is_boss else (84, 92, 104)
                draw_panel(scene, row, (26, 30, 38), border_color=border, radius=8, shadow_offset=(1, 1))
                thumb_rect = pygame.Rect(row.left + 4, row.top + 6, 38, row.height - 12)
                if is_boss and boss_art.has_boss_portrait(enemy_job):
                    boss_art.draw_boss_portrait(scene, enemy_job, thumb_rect)
                else:
                    draw_character_icon(
                        scene, enemy_job, data.get("shape", "circle"), data.get("color", (180, 180, 180)),
                        thumb_rect,
                    )
                name_color = (255, 180, 150) if is_boss else (216, 226, 236)
                name_surface = subtitle_font.render(data.get("display_name", enemy_job), True, name_color)
                scene.blit(name_surface, (row.left + 46, row.top + 5))
                hp_value = data.get("max_hp", 0) * scale
                stats_surface = subtitle_font.render("HP %d" % int(hp_value), True, (150, 210, 170))
                scene.blit(stats_surface, (row.right - stats_surface.get_width() - 10, row.top + 5))
                detail = "攻 %d / 间 %.2fs / %s" % (
                    data.get("attack_damage", 0) * scale,
                    data.get("attack_interval", 1.0),
                    data.get("display_attack_type", ""),
                )
                if data.get("attack_type") == "ranged":
                    detail += " %d" % int(data.get("attack_range", 0))
                detail_surface = subtitle_font.render(detail, True, (160, 172, 186))
                scene.blit(detail_surface, (row.left + 46, row.top + 26))
                if is_boss:
                    badge = pygame.Rect(row.right - 44, row.top + 26, 34, 16)
                    pygame.draw.rect(scene, (232, 96, 84), badge, border_radius=4)
                    badge_text = subtitle_font.render("BOSS", True, (255, 236, 230))
                    scene.blit(badge_text, badge_text.get_rect(center=badge.center))
                    detail_lines = campaign.BOSS_MECHANIC_DETAIL.get(enemy_job, [])
                    if not detail_lines:
                        detail_lines = [data.get("skill_description", "").replace("BOSS：", "")]
                    line_y = row.top + 47
                    for entry in detail_lines[:3]:
                        for line in wrap_text(entry, body_font, card_w - 60)[:1]:
                            line_surface = body_font.render(line, True, (244, 176, 150))
                            scene.blit(line_surface, (row.left + 46, line_y))
                        line_y += 20
                else:
                    tidbit = data.get("skill_description", "").replace("闯关小兵：", "")
                    for line in wrap_text(tidbit, body_font, card_w - 60)[:1]:
                        line_surface = body_font.render(line, True, (156, 176, 196))
                        scene.blit(line_surface, (row.left + 46, row.top + 47))
                if mouse_pos is not None and row.collidepoint(mouse_pos):
                    hover_info = (data, is_boss, scale)
                y += row_h + 6

            # 我方队伍
            if my_jobs:
                team_head = pygame.Rect(card_x, y + 4, card_w, 26)
                draw_panel(scene, team_head, (24, 38, 30), accent_color=(120, 214, 150), radius=8, shadow_offset=(1, 1))
                team_text = subtitle_font.render("我方队伍", True, (176, 236, 190))
                scene.blit(team_text, team_text.get_rect(center=team_head.center))
                y = team_head.bottom + 4
                for my_job in my_jobs[:5]:
                    mine = get_pokedex_data(my_job)
                    mini = pygame.Rect(card_x, y, card_w, 44)
                    draw_panel(scene, mini, (22, 34, 26), border_color=(84, 124, 92), radius=6, shadow_offset=(1, 1))
                    draw_character_icon(
                        scene, my_job, mine.get("shape", "circle"), mine.get("color", (180, 180, 180)),
                        pygame.Rect(mini.left + 2, mini.top + 2, 22, 40),
                    )
                    mine_name = subtitle_font.render(mine.get("display_name", my_job), True, (210, 236, 214))
                    scene.blit(mine_name, (mini.left + 26, mini.top + 3))
                    slot_index = my_jobs.index(my_job)
                    if party_stats and slot_index < len(party_stats):
                        entry = party_stats[slot_index]
                        eff_hp, eff_atk, base_hp0, base_atk0 = entry[0], entry[1], entry[2], entry[3]
                        eff_interval = entry[4] if len(entry) > 4 else 1.0
                        phys = entry[5] if len(entry) > 5 else 1.0
                        spell = entry[6] if len(entry) > 6 else 1.0
                        armor = entry[7] if len(entry) > 7 else 0.0
                        boosted = eff_hp > base_hp0 + 0.5 or eff_atk > base_atk0 + 0.05
                        stat_text = "HP %d  攻 %g" % (int(eff_hp), round(eff_atk, 1))
                        if boosted:
                            stat_text += " ▲"
                        stat_color = (200, 240, 190) if boosted else (170, 200, 176)
                        sub_parts = [
                            "物减 %d%%" % round((1.0 - phys) * 100),
                            "法减 %d%%" % round((1.0 - spell) * 100),
                            "攻速 %.2fs" % eff_interval,
                        ]
                        if armor > 0:
                            sub_parts.append("减伤 %d%%" % round(armor * 100))
                    else:
                        stat_text = "HP %d  攻 %g" % (int(mine.get("max_hp", 0)), mine.get("attack_damage", 0))
                        stat_color = (170, 200, 176)
                        sub_parts = []
                    mine_stat = subtitle_font.render(stat_text, True, stat_color)
                    scene.blit(mine_stat, (mini.right - mine_stat.get_width() - 8, mini.top + 3))
                    if sub_parts:
                        sub_surface = body_font.render(" ".join(sub_parts), True, (140, 168, 150))
                        scene.blit(sub_surface, (mini.left + 26, mini.top + 23))
                    if mouse_pos is not None and mini.collidepoint(mouse_pos):
                        hover_info = (mine, False, 1.0)
                    y += 48
            content_bottom = y + info_scroll

            scene.set_clip(previous_clip)

            # 滚动条
            info_max_scroll = max(0, content_bottom - info_bottom)
            info_scroll = min(info_scroll, info_max_scroll)
            if info_max_scroll > 0:
                bar_x = ARENA_RECT.right - 10
                track = pygame.Rect(bar_x, info_top, 8, info_bottom - info_top)
                pygame.draw.rect(scene, (30, 38, 48), track, border_radius=4)
                thumb_h = max(30, round(track.height * (info_bottom - info_top) / max(1, content_bottom - info_top)))
                ratio = info_scroll / max(1, info_max_scroll)
                thumb = pygame.Rect(track.left, track.top + round((track.height - thumb_h) * ratio), 8, thumb_h)
                pygame.draw.rect(scene, (110, 170, 220), thumb, border_radius=4)

            # 悬浮完整信息
            if hover_info is not None and mouse_pos is not None:
                info_data, info_is_boss, info_scale = hover_info
                tip_w = 300
                tip_x = card_x - tip_w - 12
                if tip_x < ARENA_RECT.left + 8:
                    tip_x = ARENA_RECT.left + 8
                lines = []
                lines.append(info_data.get("display_name", ""))
                lines.append("HP %d  攻 %d  间 %.2fs"
                             % (int(info_data.get("max_hp", 0) * info_scale),
                                info_data.get("attack_damage", 0) * info_scale,
                                info_data.get("attack_interval", 1.0)))
                skill_name = info_data.get("display_skill_name", "")
                if skill_name:
                    lines.append("技能：" + skill_name)
                desc = info_data.get("display_skill_description", "")
                for line in wrap_text(desc, body_font, tip_w - 24)[:6]:
                    lines.append(line)
                passive_name = info_data.get("display_passive_name", "")
                if passive_name:
                    lines.append("被动：" + passive_name)
                    for line in wrap_text(info_data.get("display_passive_description", ""), body_font, tip_w - 24)[:3]:
                        lines.append(line)
                tip_h = 16 + len(lines) * 20
                tip_y = min(max(ARENA_RECT.top + 8, mouse_pos[1] - tip_h // 2), ARENA_RECT.bottom - tip_h - 8)
                tip_rect = pygame.Rect(tip_x, tip_y, tip_w, tip_h)
                draw_panel(scene, tip_rect, (12, 16, 24), border_color=(120, 170, 220), radius=8, shadow_offset=(2, 3))
                line_y = tip_rect.top + 8
                for index, text in enumerate(lines):
                    color = (255, 224, 150) if index == 0 else (206, 216, 230)
                    line_surface = body_font.render(text, True, color)
                    scene.blit(line_surface, (tip_rect.left + 12, line_y))
                    line_y += 20

        title_text = campaign.stage_label(stage_index) + " · 部署站位"
        if campaign.is_layer_boss_stage(stage_index):
            title_text = campaign.stage_label(stage_index) + " · 层 BOSS 关"
        draw_screen_heading(
            scene, title_font, title_text, center_y=54,
            color=(255, 214, 120) if campaign.is_layer_boss_stage(stage_index) else (246, 238, 222),
        )
        hint = subtitle_font.render("拖动我方角色部署到左半场 · 敌方强化 ×%.2f" % (1.0 + 0.07 * max(0, stage_index - 1)), True, (150, 164, 180))
        scene.blit(hint, hint.get_rect(center=(SCREEN_WIDTH // 2, 88)))

        for rect, label, accent in ((start_rect, "开始战斗", MENU_ACCENT), (reset_rect, "重置站位", MENU_BUTTON), (back_rect, "返回", MENU_BUTTON)):
            draw_panel(scene, rect, accent, radius=10, shadow_offset=(2, 2))
            text = subtitle_font.render(label, True, TEXT_COLOR)
            scene.blit(text, text.get_rect(center=rect.center))
        screen.blit(scene, (0, 0))
        pygame.display.flip()
        clock.tick(FPS)


def campaign_mode_loop(screen, clock, title_font, subtitle_font, body_font, button_font):
    """选择普通闯关 / 肉鸽闯关，返回模式 key 或 None。"""
    progress = campaign.load_campaign_progress()
    while True:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                return None
            if event.type == pygame.VIDEORESIZE:
                screen = pygame.display.set_mode((max(1, event.w), max(1, event.h)), WINDOW_FLAGS)
                menu_art.apply_window_icon()
                continue
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                if CAMPAIGN_MODE_BACK.collidepoint(event.pos):
                    return None
                if CAMPAIGN_MODE_BOSSDEX.collidepoint(event.pos):
                    campaign_bossdex_loop(screen, clock, title_font, subtitle_font, body_font, button_font)
                    break
                if pygame.Rect(70, 190, 330, 320).collidepoint(event.pos):
                    return campaign.CAMPAIGN_MODE_NORMAL
                if pygame.Rect(440, 190, 330, 320).collidepoint(event.pos):
                    return campaign.CAMPAIGN_MODE_ROGUELIKE
        draw_campaign_mode(screen, title_font, subtitle_font, body_font, button_font, progress)
        pygame.display.flip()
        clock.tick(FPS)


def campaign_bossdex_loop(screen, clock, title_font, subtitle_font, body_font, button_font):
    """BOSS 图鉴：滚轮/拖动滚动列表，点击卡片切换详情。"""
    entries = campaign.get_bossdex_entries()
    selected = 0
    scroll = 0
    dragging_thumb = False
    drag_offset = 0

    while True:
        layout = campaign_bossdex_layout(len(entries))
        max_scroll = layout["max_scroll"]
        scroll = max(0, min(max_scroll, scroll))

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                return
            if event.type == pygame.VIDEORESIZE:
                screen = pygame.display.set_mode((max(1, event.w), max(1, event.h)), WINDOW_FLAGS)
                menu_art.apply_window_icon()
                continue
            if event.type == pygame.MOUSEWHEEL:
                scroll = max(0, min(max_scroll, scroll - event.y * 46))
                continue
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                pos = event.pos
                if layout["back"].collidepoint(pos):
                    return
                if layout["art"].collidepoint(pos):
                    campaign_boss_portrait_loop(
                        screen, clock, title_font, subtitle_font, body_font, button_font,
                        entries[selected],
                    )
                    continue
                thumb = campaign_bossdex_thumb_rect(layout, scroll)
                if layout["track"].collidepoint(pos):
                    dragging_thumb = True
                    drag_offset = pos[1] - thumb.top if thumb.collidepoint(pos) else thumb.height // 2
                    continue
                if layout["list"].collidepoint(pos):
                    for index in range(len(entries)):
                        card = campaign_bossdex_card_rect(layout, index, scroll)
                        if card.collidepoint(pos):
                            selected = index
                            break
                    continue
            if event.type == pygame.MOUSEMOTION and dragging_thumb:
                track = layout["track"]
                span = max(1, track.height - layout["thumb_h"])
                new_top = event.pos[1] - drag_offset - track.top
                ratio = max(0.0, min(1.0, new_top / span))
                scroll = int(round(ratio * max_scroll))
                continue
            if event.type == pygame.MOUSEBUTTONUP and event.button == 1:
                dragging_thumb = False

        draw_campaign_bossdex(
            screen, title_font, subtitle_font, body_font, button_font,
            entries, selected, scroll,
        )
        pygame.display.flip()
        clock.tick(FPS)


def campaign_boss_portrait_loop(screen, clock, title_font, subtitle_font, body_font, button_font, entry):
    """BOSS 立绘大图：点击任意处或 Esc 返回 BOSS 图鉴。"""
    while True:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return
            if event.type == pygame.KEYDOWN and event.key in (
                    pygame.K_ESCAPE, pygame.K_RETURN, pygame.K_SPACE):
                return
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                return
            if event.type == pygame.VIDEORESIZE:
                screen = pygame.display.set_mode((max(1, event.w), max(1, event.h)), WINDOW_FLAGS)
                menu_art.apply_window_icon()
                continue
        draw_campaign_boss_portrait(
            screen, title_font, subtitle_font, body_font, button_font, entry,
        )
        pygame.display.flip()
        clock.tick(FPS)


def campaign_relic_loop(screen, clock, title_font, subtitle_font, body_font, button_font, stage_index, choices, relics, group_label="", party_jobs=None):
    """藏品取舍：返回选中的 key 或 None（放弃）。"""
    while True:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                return None
            if event.type == pygame.VIDEORESIZE:
                screen = pygame.display.set_mode((max(1, event.w), max(1, event.h)), WINDOW_FLAGS)
                menu_art.apply_window_icon()
                continue
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                if pygame.Rect(SCREEN_WIDTH // 2 - 170, 526, 340, 46).collidepoint(event.pos):
                    return None
                rects, _card_w, _card_h, _gap, _left = campaign_relic_layout(choices)
                for index, entry in enumerate(choices):
                    if rects[index].collidepoint(event.pos):
                        return entry
        draw_campaign_relic(screen, title_font, subtitle_font, body_font, button_font, stage_index, choices, relics, group_label, party_jobs)
        pygame.display.flip()
        clock.tick(FPS)


def campaign_result_loop(screen, clock, title_font, subtitle_font, body_font, button_font, cleared, stage_reached, total_stages, buffs, relics):
    while True:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.KEYDOWN and (event.key == pygame.K_RETURN or event.key == pygame.K_ESCAPE):
                return "menu"
            if event.type == pygame.VIDEORESIZE:
                screen = pygame.display.set_mode((max(1, event.w), max(1, event.h)), WINDOW_FLAGS)
                menu_art.apply_window_icon()
                continue
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                if pygame.Rect(244, 590, 312, 46).collidepoint(event.pos):
                    return "menu"
        draw_campaign_result(screen, title_font, subtitle_font, body_font, button_font, cleared, stage_reached, total_stages, buffs, relics)
        pygame.display.flip()
        clock.tick(FPS)


def campaign_loop(screen, clock, title_font, subtitle_font, body_font, button_font, mode=None):
    """闯关模式主循环：选模式 → 选队 → 逐关战斗 → 增益/藏品 → 通关/失败。"""
    if mode is None:
        mode = campaign_mode_loop(screen, clock, title_font, subtitle_font, body_font, button_font)
        if mode is None:
            return "menu"
    jobs = campaign_select_loop(screen, clock, title_font, subtitle_font, body_font, button_font)
    if not jobs:
        return "menu"

    total_stages = campaign.mode_stages(mode)
    state = campaign.new_campaign_state(list(jobs))
    state["mode"] = mode
    progress = campaign.load_campaign_progress()
    progress["runs"] = int(progress.get("runs", 0)) + 1
    campaign.save_campaign_progress(progress)
    rng = random.Random(state["seed"])

    while state["stage"] <= total_stages:
        enemies = campaign.build_stage_enemies(state["stage"], rng, state.get("boss_plan"))
        alive_slots = [i for i, dead in enumerate(state["dead"]) if not dead]
        my_jobs = [state["jobs"][i] for i in alive_slots]
        # 计算增益 / 藏品 / 绝境成长后的真实数值，供部署界面显示
        party_stats = []
        for probe_job in my_jobs:
            probe = Character(probe_job, 1, (ARENA_RECT.centerx, ARENA_RECT.centery), owner_id=1)
            base_hp0 = float(probe.max_hp)
            base_atk0 = float(probe.base_attack_damage)
            campaign.apply_buffs(probe, state["buffs"], int(state.get("retry_bonus", 0)), state.get("relics"))
            party_stats.append((
                float(probe.max_hp),
                float(probe.base_attack_damage),
                base_hp0,
                base_atk0,
                float(probe.base_attack_interval),
                float(getattr(probe, "physical_resistance", 1.0)),
                float(getattr(probe, "spell_resistance", 1.0)),
                float(getattr(probe, "campaign_armor", 0.0)),
            ))
        positions = campaign_setup_loop(
            screen, clock, title_font, subtitle_font, body_font, button_font,
            my_jobs, state["stage"], initial=state.get("positions"), enemy_jobs=enemies,
            party_stats=party_stats,
        )
        if positions is None or positions == "back":
            return "menu"
        state["positions"] = positions
        outcome, gs = _run_campaign_battle(
            screen, clock, title_font, subtitle_font, body_font, button_font,
            state, state["stage"], enemies, player_positions=positions,
        )
        if outcome is None or outcome == "menu":
            return "menu"

        if outcome == "lose":
            # 8A：重试本关，满血满蓝，保留增益
            campaign.reset_party_for_retry(state)
            continue

        # 胜利：治疗 + 快照 + 记录进度
        my_characters = [c for c in gs["characters"] if c.owner_id == 1]
        campaign.apply_stage_clear(state, my_characters)
        campaign.record_stage_clear(state["stage"] if mode == campaign.CAMPAIGN_MODE_NORMAL else 0)

        if state["stage"] >= total_stages:
            break

        reward_groups = campaign.roll_reward_groups(state, mode, rng)
        for group_label, group_options in reward_groups:
            picked = campaign_relic_loop(
                screen, clock, title_font, subtitle_font, body_font, button_font,
                state["stage"], group_options, state["relics"], group_label,
                list(state["jobs"]),
            )
            if isinstance(picked, tuple) and len(picked) >= 3 and picked[0] == campaign.UPGRADE_OFFER_KEY:
                campaign.apply_upgrade(state, picked[1], picked[2])
            elif isinstance(picked, tuple):
                campaign.add_hero_to_party(state, picked[1])
            elif picked:
                if picked in campaign.RELIC_DEFS:
                    state["relics"].append(picked)
                else:
                    state["buffs"].append(picked)
        state["stage"] += 1

    # 结算
    return campaign_result_loop(
        screen, clock, title_font, subtitle_font, body_font, button_font,
        True, total_stages, total_stages, state["buffs"], state["relics"],
    )


def duel_loop(screen, clock, title_font, subtitle_font, body_font, button_font):
    ordered_names = get_pokedex_ordered_names()
    selection = {"red": set(), "blue": set()}
    scroll = {"red": 0, "blue": 0}
    list_top, list_h, row_h = 158, 496, 56
    overtime_mode = DUEL_OVERTIME_SHRINK
    TEAM_MAX = 8
    RED_COLOR = (224, 84, 76)
    BLUE_COLOR = (96, 160, 255)
    # 滑动条几何：红/蓝列表右侧各一条
    visible_rows = list_h // row_h
    total_rows = len(ordered_names)
    max_scroll = max(0, total_rows - visible_rows)
    bar_left = {"red": 36 + 352, "blue": 424 + 352}
    bar_width = 8
    thumb_h = max(26, round(list_h * visible_rows / max(1, total_rows)))
    dragging_side = None
    dragging_thumb_offset = 0.0

    def visible_names(key):
        start = scroll[key]
        return ordered_names[start : start + list_h // row_h]

    while True:
        canvas_rect, device_pixel_ratio = get_window_transform(screen)
        mouse_pos = map_window_pos_to_canvas(pygame.mouse.get_pos(), canvas_rect, device_pixel_ratio)
        row_rects = {"red": {}, "blue": {}}
        for side, left in (("red", 36), ("blue", 424)):
            for index, name in enumerate(visible_names(side)):
                row_rects[side][name] = pygame.Rect(left, list_top + index * row_h, 340, row_h - 6)
        start_rect = pygame.Rect(244, 736, 312, 44)
        back_rect = pygame.Rect(244, 790, 312, 40)
        overtime_rects = {}
        for mode_index, (mode_key, _mode_name, _mode_desc) in enumerate(DUEL_OVERTIME_MODES):
            overtime_rects[mode_key] = pygame.Rect(200 + mode_index * 186, 664, 176, 40)
        desc_rect_center = (SCREEN_WIDTH // 2, 722)

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.VIDEORESIZE:
                screen = pygame.display.set_mode((max(1, event.w), max(1, event.h)), WINDOW_FLAGS)
                menu_art.apply_window_icon()
                canvas_rect, device_pixel_ratio = get_window_transform(screen)
                continue
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                mapped_pos = map_window_pos_to_canvas(event.pos, canvas_rect, device_pixel_ratio)
                if mapped_pos is None:
                    continue
                if back_rect.collidepoint(mapped_pos):
                    return "menu"
                picked_mode = None
                for mode_key, mode_rect in overtime_rects.items():
                    if mode_rect.collidepoint(mapped_pos):
                        picked_mode = mode_key
                        break
                if picked_mode is not None:
                    overtime_mode = picked_mode
                    continue
                if start_rect.collidepoint(mapped_pos) and selection["red"] and selection["blue"]:
                    prep = setup_loop(
                        screen, clock, title_font, subtitle_font, body_font, button_font,
                        sorted(selection["red"]),
                        sorted(selection["blue"]),
                    )
                    if prep == "back":
                        continue
                    return _run_duel(
                        screen, clock, title_font, subtitle_font, body_font, button_font,
                        sorted(selection["red"]),
                        sorted(selection["blue"]),
                        prep["red"],
                        prep["blue"],
                        overtime_mode=overtime_mode,
                    )
                # 滑动条交互：拖动滑块 / 点击轨道跳转
                if max_scroll > 0:
                    thumb_y_now = {
                        s: list_top + round((scroll[s] / max_scroll) * (list_h - thumb_h))
                        for s in ("red", "blue")
                    }
                    for side in ("red", "blue"):
                        track_rect = pygame.Rect(bar_left[side], list_top, bar_width, list_h)
                        if track_rect.collidepoint(mapped_pos):
                            thumb_rect = pygame.Rect(bar_left[side], thumb_y_now[side], bar_width, thumb_h)
                            if thumb_rect.collidepoint(mapped_pos):
                                dragging_side = side
                                dragging_thumb_offset = mapped_pos[1] - thumb_rect.top
                            else:
                                ratio = (mapped_pos[1] - list_top - thumb_h / 2) / max(1, list_h - thumb_h)
                                scroll[side] = int(clamp(round(ratio * max_scroll), 0, max_scroll))
                            break
                for side in ("red", "blue"):
                    for name, rect in row_rects[side].items():
                        if rect.collidepoint(mapped_pos):
                            if name in selection[side]:
                                selection[side].discard(name)
                            elif len(selection[side]) < TEAM_MAX:
                                selection[side].add(name)
                            break
            if event.type == pygame.MOUSEMOTION and dragging_side is not None:
                mapped_pos = map_window_pos_to_canvas(event.pos, canvas_rect, device_pixel_ratio)
                if mapped_pos is not None and max_scroll > 0:
                    ratio = (mapped_pos[1] - list_top - dragging_thumb_offset) / max(1, list_h - thumb_h)
                    scroll[dragging_side] = int(clamp(round(ratio * max_scroll), 0, max_scroll))
            if event.type == pygame.MOUSEBUTTONUP and event.button == 1:
                dragging_side = None
            if event.type == pygame.MOUSEWHEEL:
                hover_pos = map_window_pos_to_canvas(pygame.mouse.get_pos(), canvas_rect, device_pixel_ratio)
                for side, left in (("red", 36), ("blue", 424)):
                    panel_rect = pygame.Rect(left - 4, list_top - 30, 348, list_h + 34)
                    if hover_pos is not None and panel_rect.collidepoint(hover_pos):
                        scroll[side] = int(clamp(scroll[side] - event.y, 0, max(0, len(ordered_names) - list_h // row_h)))
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                return "menu"

        canvas = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT))
        menu_art.draw_app_backdrop(canvas)
        draw_screen_heading(canvas, title_font, "红蓝擂台赛：红队 vs 蓝队（每队 1~8 人）", center_y=62)
        hint = subtitle_font.render("点击角色加入/移出队伍 · 滚轮或拖动滑动条滚动 · Esc 返回", True, (150, 164, 180))
        canvas.blit(hint, hint.get_rect(center=(SCREEN_WIDTH // 2, 98)))

        for side, left, team_color, side_title in (
            ("red", 36, RED_COLOR, f"红队（{len(selection['red'])}/{TEAM_MAX}）"),
            ("blue", 424, BLUE_COLOR, f"蓝队（{len(selection['blue'])}/{TEAM_MAX}）"),
        ):
            panel_rect = pygame.Rect(left - 4, list_top - 30, 348, list_h + 34)
            draw_panel(canvas, panel_rect, (16, 22, 30), radius=12)
            side_label = subtitle_font.render(side_title, True, team_color)
            canvas.blit(side_label, side_label.get_rect(center=(left + 170, list_top - 16)))
            for name, rect in row_rects[side].items():
                data = get_pokedex_data(name)
                selected = name in selection[side]
                fill = (58, 26, 24) if selected and side == "red" else (24, 34, 56) if selected else (24, 30, 40)
                border = team_color if selected else (60, 70, 84)
                draw_panel(canvas, rect, fill, border_color=border, radius=8, shadow_offset=(1, 1))
                draw_character_icon(
                    canvas, name, data.get("shape", "circle"), data.get("color", (180, 180, 180)),
                    pygame.Rect(rect.left + 4, rect.top + 2, 34, rect.height - 4),
                )
                label = body_font.render(truncate_text(data.get("display_name", name), body_font, rect.width - 130), True, TEXT_COLOR)
                canvas.blit(label, (rect.left + 40, rect.top + 6))
                num = subtitle_font.render(f"#{get_role_display_number(name)} · {data.get('display_attack_tag', '')}", True, (150, 164, 180))
                canvas.blit(num, (rect.left + 40, rect.top + 28))
                # 定位标签（输出 / 辅助 / 坦克）跟在编号信息右侧
                category = data.get("category") or "输出"
                cat_color = POKEDEX_CATEGORY_COLORS.get(category, (196, 208, 224))
                cat_surface = subtitle_font.render(category, True, cat_color)
                canvas.blit(cat_surface, (rect.left + 40 + num.get_width() + 14, rect.top + 28))
                if selected:
                    mark = button_font.render("✔", True, team_color)
                    canvas.blit(mark, mark.get_rect(center=(rect.right - 20, rect.centery)))
            # 滑动条：轨道 + 滑块
            bar_track = pygame.Rect(bar_left[side], list_top, bar_width, list_h)
            pygame.draw.rect(canvas, (30, 38, 48), bar_track, border_radius=4)
            thumb_y = list_top + round((scroll[side] / max_scroll) * (list_h - thumb_h)) if max_scroll > 0 else list_top
            thumb_rect = pygame.Rect(bar_left[side], thumb_y, bar_width, thumb_h)
            thumb_color = team_color if dragging_side == side else (110, 130, 150)
            pygame.draw.rect(canvas, thumb_color, thumb_rect, border_radius=4)

        # 超时效果选择器
        mode_label = subtitle_font.render("超时效果", True, (150, 164, 180))
        canvas.blit(mode_label, mode_label.get_rect(midleft=(36, 684)))
        for mode_key, mode_name, mode_desc in DUEL_OVERTIME_MODES:
            mode_rect = overtime_rects[mode_key]
            active = mode_key == overtime_mode
            hovered = mouse_pos is not None and mode_rect.collidepoint(mouse_pos)
            if active:
                fill = MENU_ACCENT
            elif hovered:
                fill = MENU_BUTTON_HOVER
            else:
                fill = MENU_BUTTON
            draw_panel(canvas, mode_rect, fill, radius=10, shadow_offset=(1, 1))
            name_surface = subtitle_font.render(mode_name, True, TEXT_COLOR)
            canvas.blit(name_surface, name_surface.get_rect(center=(mode_rect.centerx, mode_rect.centery)))
        active_desc = next((desc for key, _name, desc in DUEL_OVERTIME_MODES if key == overtime_mode), "")
        desc_surface = body_font.render(active_desc, True, (150, 164, 180))
        canvas.blit(desc_surface, desc_rect_center)

        red_count, blue_count = len(selection["red"]), len(selection["blue"])
        ready = red_count >= 1 and blue_count >= 1
        draw_panel(canvas, start_rect, (255, 214, 120) if ready else MENU_BUTTON_DISABLED, radius=10, shadow_offset=(2, 2))
        if ready:
            start_text = button_font.render(f"开始对战 · 红队 {red_count} vs 蓝队 {blue_count}", True, TEXT_COLOR)
        else:
            start_text = subtitle_font.render("请先为双方各选至少 1 名角色", True, (150, 164, 180))
        canvas.blit(start_text, start_text.get_rect(center=start_rect.center))
        draw_panel(canvas, back_rect, MENU_BUTTON_HOVER if mouse_pos is not None and back_rect.collidepoint(mouse_pos) else MENU_BUTTON, radius=10, shadow_offset=(2, 2))
        back_text = subtitle_font.render("返回主菜单", True, TEXT_COLOR)
        canvas.blit(back_text, back_text.get_rect(center=back_rect.center))

        present_canvas(screen, canvas, canvas_rect)
        pygame.display.flip()
        clock.tick(FPS)


def _build_campaign_party(state, revived_indices, positions=None):
    """按闯关存档重建我方角色：应用增益、回填血量与 MP。"""
    from game import campaign as campaign_mod

    characters = []
    for slot, index in enumerate([i for i, dead in enumerate(state["dead"]) if not dead]):
        job = state["jobs"][index]
        if positions and slot < len(positions):
            pos = pygame.Vector2(positions[slot])
        else:
            pos = pygame.Vector2(ARENA_RECT.left + 110 + slot * 54, ARENA_RECT.bottom - 110 - slot * 54)
        character = Character(job, slot + 1, pos, owner_id=1)
        character.campaign_slot = index
        campaign.apply_buffs(character, state["buffs"], int(state.get("retry_bonus", 0)), state.get("relics"))
        slot_upgrades = state.get("upgrades") or []
        if index < len(slot_upgrades):
            campaign.apply_upgrades(character, slot_upgrades[index])
        saved_hp = state["hp"][index]
        if index in revived_indices:
            character.hp = character.max_hp * campaign.CAMPAIGN_REVIVE_HP_RATIO
        elif saved_hp is None:
            character.hp = character.max_hp
        else:
            character.hp = max(1.0, min(character.max_hp, float(saved_hp)))
        saved_mp = state["mp"][index] or 0.0
        character.mp = min(character.max_mp, float(saved_mp))
        if "start_mp" in state["buffs"] or getattr(character, "campaign_start_mp_full", False):
            character.mp = character.max_mp
        # 闯关【护盾核心】：开局获得护盾
        shield_ratio = getattr(character, "campaign_start_shield", 0.0)
        if shield_ratio > 0:
            try:
                character.true_shield = max(float(getattr(character, "true_shield", 0.0)), character.max_hp * shield_ratio)
            except (TypeError, ValueError):
                pass
        characters.append(character)
    return characters


def _run_campaign_battle(screen, clock, title_font, subtitle_font, body_font, button_font, state, stage_index, enemy_jobs, player_positions=None):
    """闯关模式单场战斗。返回 ("win"/"lose"/"menu"/None, snapshot 或 None)。"""
    from game import campaign as campaign_mod

    alive_indices, revived_indices = campaign.prepare_party(state)
    if not alive_indices:
        return ("lose", None)

    gs = create_game_state(2, timed_weapon_orb_drops_enabled=False)
    gs["timed_weapon_orb_drops_enabled"] = False
    # 闯关模式不触发任何超时/终局效果（不缩圈、不强化、不蚀血）
    gs["duel_overtime_mode"] = None
    gs["overtime_disable_shrink"] = True
    characters = _build_campaign_party(state, revived_indices, player_positions)
    power_scale = campaign.stage_power_scale(stage_index)
    for index, job in enumerate(enemy_jobs):
        pos = pygame.Vector2(ARENA_RECT.right - 110 - index * 54, ARENA_RECT.top + 110 + index * 54)
        enemy = Character(job, 100 + index + 1, pos, owner_id=2)
        if power_scale != 1.0:
            enemy.max_hp = enemy.max_hp * power_scale
            enemy.hp = enemy.max_hp
            enemy.base_attack_damage = float(enemy.base_attack_damage) * power_scale
        characters.append(enemy)
    gs["characters"] = characters
    gs["battle_participants"] = list(characters)
    for char in characters:
        char.spawn_fx_timer = 0.0
        if char.is_soul_casket():
            char.design_immobile = True
            char.spawn_soul_blade(gs)

    scene_surface = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT))
    battle_font = create_ui_font(22, bold=True)
    my_color = (120, 214, 150)
    foe_color = (224, 96, 96)
    outcome = None
    result_text = ""
    result_color = (255, 214, 120)
    speed_mult = 1.0

    def team_alive(owner_id):
        return [c for c in gs["characters"] if c.alive and c.owner_id == owner_id]

    while True:
        dt = clock.tick(FPS) / 1000.0
        mouse_pos = pygame.mouse.get_pos()
        continue_rect = pygame.Rect(180, 684, 200, 44)
        back_rect = pygame.Rect(420, 684, 200, 44)
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return (None, None)
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                return ("menu", None)
            if result_text and event.type == pygame.KEYDOWN and event.key == pygame.K_RETURN:
                return (outcome, gs)
            if result_text and event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                if continue_rect.collidepoint(event.pos):
                    return (outcome, gs)
                if back_rect.collidepoint(event.pos):
                    return ("menu", None)

        if result_text == "":
            mine = team_alive(1)
            foes = team_alive(2)
            if not mine and not foes:
                outcome = "lose"
                result_text = "同归于尽…… 闯关失败"
                result_color = (200, 208, 220)
            elif not mine:
                outcome = "lose"
                result_text = "我方全灭 —— 闯关失败"
                result_color = foe_color
            elif not foes:
                outcome = "win"
                result_text = "本关通过！"
                result_color = my_color
            else:
                living = len(mine) + len(foes)
                speed_mult = 3.0 if living <= 2 else 1.0
                steps = max(1, int(speed_mult))
                sim_dt = dt * speed_mult / steps
                for _ in range(steps):
                    gs["elapsed_time"] += sim_dt
                    gs["frame_count"] = gs.get("frame_count", 0) + 1
                    for character in gs["characters"]:
                        character.update(sim_dt, gs)
                    for index, character in enumerate(gs["characters"]):
                        for other in gs["characters"][index + 1:]:
                            character.resolve_overlap(other)
                    apply_interrupt_ticks(gs, sim_dt)
                    update_world_lists(gs, sim_dt)
                gs["characters"] = [c for c in gs["characters"] if c.alive]
                runtime._LIVE_SPEED_MULTIPLIER = speed_mult

        draw_grid(scene_surface)
        draw_ui(scene_surface, title_font, body_font, gs)
        pygame.draw.rect(scene_surface, BORDER_COLOR, ARENA_RECT, 3)
        draw_world(scene_surface, gs, body_font)
        for char in gs["characters"]:
            ring = my_color if char.owner_id == 1 else foe_color
            pygame.draw.circle(scene_surface, ring, (round(char.pos.x), round(char.pos.y)), char.radius + 5, 2)

        # 关卡信息 + 双方人数
        stage_rect = pygame.Rect(ARENA_RECT.centerx - 90, 72, 180, 26)
        draw_panel(scene_surface, stage_rect, (26, 34, 30), border_color=my_color, radius=8, shadow_offset=(1, 1))
        stage_label = body_font.render(
            "%s · 敌方 ×%.2f" % (campaign.stage_label(stage_index), campaign.stage_power_scale(stage_index)),
            True,
            (255, 214, 120) if campaign.is_layer_boss_stage(stage_index) else (196, 232, 204),
        )
        scene_surface.blit(stage_label, stage_label.get_rect(center=stage_rect.center))
        # BOSS 关：顶部显示 BOSS 血条与数值
        boss_units = [
            unit for unit in gs["characters"]
            if getattr(unit, "alive", False) and str(getattr(unit, "job_name", "")).startswith("CampaignBoss_")
        ]
        if boss_units:
            campaign_threshold_two = ABYSS_PHASE_TWO_RATIO
            campaign_threshold_three = ABYSS_PHASE_THREE_RATIO
            boss = max(boss_units, key=lambda unit: unit.max_hp)
            bar_w, bar_h = 420, 16
            bar_rect = pygame.Rect(ARENA_RECT.centerx - bar_w // 2, 104, bar_w, bar_h)
            pygame.draw.rect(scene_surface, (28, 22, 26), bar_rect, border_radius=6)
            ratio = max(0.0, min(1.0, boss.hp / max(1.0, boss.max_hp)))
            is_twin = hasattr(boss, "twin_form")
            if is_twin:
                # 两段式：剑士相 7000 / 剑鬼相 5000 按比例分栏
                total_seg = TWIN_FORM1_HP + TWIN_FORM2_HP
                seg1_w = int((bar_w - 2) * TWIN_FORM1_HP / total_seg)
                seg2_w = (bar_w - 2) - seg1_w
                if int(getattr(boss, "twin_form", 1)) == 1:
                    fill1 = int(seg1_w * ratio)
                    fill2 = 0
                else:
                    fill1 = 0
                    fill2 = int(seg2_w * max(0.0, min(1.0, boss.hp / max(1.0, boss.max_hp))))
                if fill1 > 0:
                    pygame.draw.rect(
                        scene_surface, (214, 84, 84),
                        pygame.Rect(bar_rect.left + 1, bar_rect.top + 1, fill1, bar_h - 2),
                    )
                if fill2 > 0:
                    pygame.draw.rect(
                        scene_surface, (176, 116, 236),
                        pygame.Rect(bar_rect.left + 1 + seg1_w, bar_rect.top + 1, fill2, bar_h - 2),
                    )
                pygame.draw.line(
                    scene_surface, (255, 236, 210),
                    (bar_rect.left + 1 + seg1_w, bar_rect.top - 2),
                    (bar_rect.left + 1 + seg1_w, bar_rect.bottom + 1), 2,
                )
            elif ratio > 0:
                pygame.draw.rect(
                    scene_surface,
                    (214, 84, 84),
                    pygame.Rect(bar_rect.left + 1, bar_rect.top + 1, max(1, int((bar_w - 2) * ratio)), bar_h - 2),
                    border_radius=5,
                )
            # 三阶段 BOSS：血条上补阈值刻度
            is_triune = hasattr(boss, "abyss_phase")
            if is_triune:
                for threshold in (campaign_threshold_two, campaign_threshold_three):
                    tick_x = bar_rect.left + int((bar_w - 2) * threshold)
                    pygame.draw.line(
                        scene_surface, (255, 214, 150),
                        (tick_x, bar_rect.top - 2), (tick_x, bar_rect.bottom + 1), 2,
                    )
            pygame.draw.rect(scene_surface, (232, 150, 150), bar_rect, 1, border_radius=6)
            boss_name = get_pokedex_data(boss.job_name).get("display_name", boss.job_name)
            phase_suffix = ""
            if is_triune:
                phase_suffix = "  ·  %s" % boss.abyss_phase_name()
            elif is_twin:
                phase_suffix = "  ·  %s" % boss.twin_form_name()
            if is_twin:
                hp_text = "%d / %d" % (int(boss.hp), int(boss.max_hp))
                if getattr(boss, "twin_reviving", False):
                    hp_text = "复苏 %d%%" % round(
                        100.0 * max(0.0, min(1.0, boss.hp / max(1.0, boss.max_hp))))
                label_text = "%s%s  %s" % (boss_name, phase_suffix, hp_text)
            else:
                label_text = "%s%s  %d / %d  (%d%%)" % (
                    boss_name, phase_suffix, int(boss.hp), int(boss.max_hp), round(ratio * 100))
            label = body_font.render(label_text, True, (255, 232, 232))
            scene_surface.blit(label, label.get_rect(center=bar_rect.center))
            if len(boss_units) > 1:
                extra = body_font.render("+%d BOSS" % (len(boss_units) - 1), True, (255, 180, 180))
                scene_surface.blit(extra, (bar_rect.right + 8, bar_rect.centery - extra.get_height() // 2))

        for owner, color, offset in ((1, my_color, ARENA_RECT.left + 8), (2, foe_color, ARENA_RECT.right - 118)):
            badge = pygame.Rect(offset, 72, 110, 26)
            draw_panel(scene_surface, badge, (24, 32, 28), border_color=color, radius=8, shadow_offset=(1, 1))
            label = body_font.render(
                ("我方 %d" if owner == 1 else "敌方 %d") % len(team_alive(owner)), True, color
            )
            scene_surface.blit(label, label.get_rect(center=badge.center))

        if result_text:
            end_panel = pygame.Rect(110, 150, 580, 520)
            draw_panel(scene_surface, end_panel, MENU_PANEL, accent_color=(255, 214, 120), radius=16, shadow_offset=(3, 4))
            result_surface = battle_font.render(result_text, True, result_color)
            scene_surface.blit(result_surface, result_surface.get_rect(center=(end_panel.centerx, end_panel.top + 26)))
            y = end_panel.top + 60
            for char in gs["characters"]:
                if y >= end_panel.bottom - 70:
                    break
                stat_line = body_font.render(
                    "%s：%d 伤 / %d 承%s"
                    % (
                        get_character_display_name(char),
                        int(char.damageDealt),
                        int(char.damageTaken),
                        "  存活" if char.alive else "  战败",
                    ),
                    True,
                    (196, 208, 224),
                )
                scene_surface.blit(stat_line, (end_panel.left + 40, y))
                y += 22
            continue_hover = continue_rect.collidepoint(mouse_pos)
            back_hover = back_rect.collidepoint(mouse_pos)
            draw_panel(scene_surface, continue_rect, MENU_BUTTON_HOVER if continue_hover else MENU_ACCENT, radius=10, shadow_offset=(2, 2))
            draw_panel(scene_surface, back_rect, MENU_BUTTON_HOVER if back_hover else MENU_BUTTON, radius=10, shadow_offset=(2, 2))
            scene_surface.blit(body_font.render("继续", True, TEXT_COLOR), body_font.render("继续", True, TEXT_COLOR).get_rect(center=continue_rect.center))
            scene_surface.blit(body_font.render("返回", True, TEXT_COLOR), body_font.render("返回", True, TEXT_COLOR).get_rect(center=back_rect.center))

        screen.blit(scene_surface, (0, 0))
        pygame.display.flip()


def _run_duel(screen, clock, title_font, subtitle_font, body_font, button_font, red_jobs, blue_jobs, red_positions=None, blue_positions=None, overtime_mode=None):
    gs = create_game_state(2, timed_weapon_orb_drops_enabled=False)
    gs["timed_weapon_orb_drops_enabled"] = False
    # 擂台超时效果：缩圈 / 强化 / 蚀血（玩家在选人界面选择）
    gs["duel_overtime_mode"] = overtime_mode
    gs["overtime_disable_shrink"] = overtime_mode is not None and overtime_mode != DUEL_OVERTIME_SHRINK
    characters = []
    for index, job in enumerate(red_jobs):
        pos = red_positions[index] if red_positions else pygame.Vector2(ARENA_RECT.left + 110 + index * 54, ARENA_RECT.bottom - 110 - index * 54)
        characters.append(Character(job, index + 1, pos, owner_id=1))
    for index, job in enumerate(blue_jobs):
        pos = blue_positions[index] if blue_positions else pygame.Vector2(ARENA_RECT.right - 110 - index * 54, ARENA_RECT.top + 110 + index * 54)
        characters.append(Character(job, 100 + index + 1, pos, owner_id=2))
    gs["characters"] = characters
    gs["battle_participants"] = list(characters)
    for char in characters:
        char.spawn_fx_timer = 0.0
        if char.is_soul_casket():
            char.design_immobile = True
            char.spawn_soul_blade(gs)
    scene_surface = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT))
    result_text = ""
    result_color = (255, 214, 120)
    battle_font = create_ui_font(22, bold=True)
    RED_COLOR = (224, 84, 76)
    BLUE_COLOR = (96, 160, 255)

    def team_alive(owner_id):
        return [c for c in gs["characters"] if c.alive and c.owner_id == owner_id]

    duel_speed = 1.0
    while True:
        dt = clock.tick(FPS) / 1000.0
        mouse_pos = pygame.mouse.get_pos()
        rematch_rect = pygame.Rect(180, 684, 200, 44)
        back_rect = pygame.Rect(420, 684, 200, 44)
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                return "menu"
            if event.type == pygame.KEYDOWN and event.key == pygame.K_RETURN and result_text:
                return _run_duel(screen, clock, title_font, subtitle_font, body_font, button_font, red_jobs, blue_jobs)
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                if result_text and rematch_rect.collidepoint(event.pos):
                    return _run_duel(screen, clock, title_font, subtitle_font, body_font, button_font, red_jobs, blue_jobs)
                if result_text and back_rect.collidepoint(event.pos):
                    return "menu"

        if not result_text:
            red_alive = team_alive(1)
            blue_alive = team_alive(2)
            if not red_alive and not blue_alive:
                result_text = "红蓝同归于尽！"
                result_color = (200, 208, 220)
            elif not red_alive:
                result_text = f"蓝队获胜！（剩 {len(blue_alive)} 人）"
                result_color = BLUE_COLOR
            elif not blue_alive:
                result_text = f"红队获胜！（剩 {len(red_alive)} 人）"
                result_color = RED_COLOR
            else:
                # 场上只剩两人 → 3 倍速加速决胜
                living_count = len(red_alive) + len(blue_alive)
                duel_speed = 3.0 if living_count <= 2 else 1.0
                steps = max(1, int(duel_speed))
                sim_dt = dt * duel_speed / steps
                for _ in range(steps):
                    gs["elapsed_time"] += sim_dt
                    gs["frame_count"] = gs.get("frame_count", 0) + 1
                    for character in gs["characters"]:
                        character.update(sim_dt, gs)
                    for index, character in enumerate(gs["characters"]):
                        for other in gs["characters"][index + 1 :]:
                            character.resolve_overlap(other)
                    # 遮断阵营结算（与 battle_loop 同款）
                    apply_interrupt_ticks(gs, sim_dt)
                    # 武器拾取（与 battle_loop 同款）：擂台赛也能拾取插地的冷锋枪等实体武器
                    for orb in gs["weapon_orbs"]:
                        if not orb.alive:
                            continue
                        for character in gs["characters"]:
                            if character.alive and character.try_pickup_weapon(orb):
                                break
                    update_world_lists(gs, sim_dt)
                gs["characters"] = [c for c in gs["characters"] if c.alive]
                runtime._LIVE_SPEED_MULTIPLIER = duel_speed

        draw_grid(scene_surface)
        draw_ui(scene_surface, title_font, body_font, gs)
        pygame.draw.rect(scene_surface, BORDER_COLOR, ARENA_RECT, 3)
        draw_world(scene_surface, gs, body_font)

        # 队伍光环（红圈/蓝圈）+ 顶部队牌
        for char in gs["characters"]:
            ring = RED_COLOR if char.owner_id == 1 else BLUE_COLOR
            pygame.draw.circle(scene_surface, ring, (round(char.pos.x), round(char.pos.y)), char.radius + 5, 2)
        red_badge = pygame.Rect(ARENA_RECT.left + 8, 72, 110, 26)
        blue_badge = pygame.Rect(ARENA_RECT.right - 118, 72, 110, 26)
        draw_panel(scene_surface, red_badge, (58, 26, 24), border_color=RED_COLOR, radius=8, shadow_offset=(1, 1))
        draw_panel(scene_surface, blue_badge, (24, 34, 56), border_color=BLUE_COLOR, radius=8, shadow_offset=(1, 1))
        red_label = body_font.render(f"红队 {len(team_alive(1))}", True, (255, 190, 186))
        blue_label = body_font.render(f"蓝队 {len(team_alive(2))}", True, (168, 200, 255))
        scene_surface.blit(red_label, red_label.get_rect(center=red_badge.center))
        scene_surface.blit(blue_label, blue_label.get_rect(center=blue_badge.center))

        if result_text:
            end_panel = pygame.Rect(110, 150, 580, 520)
            draw_panel(scene_surface, end_panel, MENU_PANEL, accent_color=(255, 214, 120), radius=16, shadow_offset=(3, 4))
            result_surface = battle_font.render(result_text, True, result_color)
            scene_surface.blit(result_surface, result_surface.get_rect(center=(end_panel.centerx, end_panel.top + 26)))
            y = end_panel.top + 56
            for owner, team_color, team_label in ((1, RED_COLOR, "红队"), (2, BLUE_COLOR, "蓝队")):
                team_chars = [c for c in characters if c.owner_id == owner]
                head = subtitle_font.render(f"— {team_label} —", True, team_color)
                scene_surface.blit(head, (end_panel.left + 40, y))
                y += 22
                for char in team_chars:
                    if y >= end_panel.bottom - 8:
                        break
                    stat_line = body_font.render(
                        f"{get_character_display_name(char)}：{int(char.damageDealt)} 伤 / {int(char.damageTaken)} 承" + (" 存活" if char.alive else " 战败"),
                        True,
                        (196, 208, 224),
                    )
                    scene_surface.blit(stat_line, (end_panel.left + 56, y))
                    y += 20
            rematch_hover = rematch_rect.collidepoint(mouse_pos)
            back_hover = back_rect.collidepoint(mouse_pos)
            draw_panel(scene_surface, rematch_rect, MENU_BUTTON_HOVER if rematch_hover else MENU_ACCENT, radius=10, shadow_offset=(2, 2))
            draw_panel(scene_surface, back_rect, MENU_BUTTON_HOVER if back_hover else MENU_BUTTON, radius=10, shadow_offset=(2, 2))
            rematch_label = body_font.render("再来一局", True, TEXT_COLOR)
            back_label = body_font.render("返回", True, TEXT_COLOR)
            scene_surface.blit(rematch_label, rematch_label.get_rect(center=rematch_rect.center))
            scene_surface.blit(back_label, back_label.get_rect(center=back_rect.center))
        screen.blit(scene_surface, (0, 0))
        pygame.display.flip()


def effectdex_loop(screen, clock, title_font, subtitle_font, body_font, button_font):
    effect_keys = list(EFFECT_DATA.keys())
    selected_name = effect_keys[0]
    list_scroll_offset = 0
    detail_scroll_offset = 0
    item_height = 52
    list_panel = pygame.Rect(36, 104, 240, 620)
    detail_panel = pygame.Rect(300, 104, 464, 620)
    max_scroll = max(0, len(effect_keys) * item_height - (list_panel.height - 24))
    _, _, detail_max_scroll = build_effect_detail_surface(detail_panel, get_effect_data(selected_name), subtitle_font, body_font)

    while True:
        canvas_rect, device_pixel_ratio = get_window_transform(screen)

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.VIDEORESIZE:
                screen = pygame.display.set_mode((max(1, event.w), max(1, event.h)), WINDOW_FLAGS)
                menu_art.apply_window_icon()
                canvas_rect, device_pixel_ratio = get_window_transform(screen)
                continue
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                mapped_pos = map_window_pos_to_canvas(event.pos, canvas_rect, device_pixel_ratio)
                if mapped_pos is None:
                    continue
                if pygame.Rect(36, 734, 220, 40).collidepoint(mapped_pos):
                    return "menu"
                for key in effect_keys:
                    index = effect_keys.index(key)
                    y = list_panel.top + 18 + index * item_height - list_scroll_offset
                    rect = pygame.Rect(list_panel.left + 12, y, list_panel.width - 24, item_height - 6)
                    if rect.collidepoint(mapped_pos):
                        if selected_name != key:
                            selected_name = key
                            detail_scroll_offset = 0
                            _, _, detail_max_scroll = build_effect_detail_surface(
                                detail_panel,
                                get_effect_data(selected_name),
                                subtitle_font,
                                body_font,
                            )
                        break
            if event.type == pygame.MOUSEWHEEL:
                hover_mouse_pos = map_window_pos_to_canvas(pygame.mouse.get_pos(), canvas_rect, device_pixel_ratio)
                if hover_mouse_pos is not None and list_panel.collidepoint(hover_mouse_pos):
                    list_scroll_offset = int(clamp(list_scroll_offset - event.y * 26, 0, max_scroll))
                elif hover_mouse_pos is not None and detail_panel.collidepoint(hover_mouse_pos):
                    detail_scroll_offset = int(clamp(detail_scroll_offset - event.y * 26, 0, detail_max_scroll))
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_UP:
                    list_scroll_offset = int(clamp(list_scroll_offset - 32, 0, max_scroll))
                elif event.key == pygame.K_DOWN:
                    list_scroll_offset = int(clamp(list_scroll_offset + 32, 0, max_scroll))

        mouse_pos = map_window_pos_to_canvas(pygame.mouse.get_pos(), canvas_rect, device_pixel_ratio)
        hover_name = None
        if mouse_pos is not None:
            for key in effect_keys:
                index = effect_keys.index(key)
                y = list_panel.top + 18 + index * item_height - list_scroll_offset
                rect = pygame.Rect(list_panel.left + 12, y, list_panel.width - 24, item_height - 6)
                if rect.collidepoint(mouse_pos):
                    hover_name = key
                    break
        if hover_name is None and mouse_pos is not None and pygame.Rect(36, 734, 220, 40).collidepoint(mouse_pos):
            hover_name = "return"
        canvas_surface = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT))
        (
            _return_rect,
            _item_rects,
            list_panel,
            detail_panel,
            item_height,
            detail_max_scroll,
        ) = draw_effectdex(
            canvas_surface,
            title_font,
            subtitle_font,
            body_font,
            button_font,
            selected_name,
            list_scroll_offset,
            detail_scroll_offset,
            hover_name,
        )
        present_canvas(screen, canvas_surface, canvas_rect)
        detail_scroll_offset = int(clamp(detail_scroll_offset, 0, detail_max_scroll))
        pygame.display.flip()
        clock.tick(FPS)


def factiondex_loop(screen, clock, title_font, subtitle_font, body_font, button_font):
    factions = get_factiondex_data()
    selected_index = 0
    row_h = 56
    list_panel = pygame.Rect(36, 104, 240, 620)

    while True:
        canvas_rect, device_pixel_ratio = get_window_transform(screen)
        mouse_pos = map_window_pos_to_canvas(pygame.mouse.get_pos(), canvas_rect, device_pixel_ratio)
        hover_index = None
        hover_name = None
        if mouse_pos is not None:
            if pygame.Rect(36, 734, 220, 40).collidepoint(mouse_pos):
                hover_name = "return"
            for index in range(len(factions)):
                row_rect = pygame.Rect(list_panel.left + 10, list_panel.top + 12 + index * row_h, list_panel.width - 20, row_h - 6)
                if row_rect.collidepoint(mouse_pos):
                    hover_index = index
                    break

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.VIDEORESIZE:
                screen = pygame.display.set_mode((max(1, event.w), max(1, event.h)), WINDOW_FLAGS)
                menu_art.apply_window_icon()
                canvas_rect, device_pixel_ratio = get_window_transform(screen)
                continue
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                mapped_pos = map_window_pos_to_canvas(event.pos, canvas_rect, device_pixel_ratio)
                if mapped_pos is None:
                    continue
                if pygame.Rect(36, 734, 220, 40).collidepoint(mapped_pos):
                    return "menu"
                for index in range(len(factions)):
                    row_rect = pygame.Rect(list_panel.left + 10, list_panel.top + 12 + index * row_h, list_panel.width - 20, row_h - 6)
                    if row_rect.collidepoint(mapped_pos):
                        selected_index = index
                        break
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                return "menu"

        draw_factiondex(
            screen,
            title_font,
            subtitle_font,
            body_font,
            button_font,
            factions,
            selected_index,
            hover_index=hover_index,
            hover_name=hover_name,
        )
        pygame.display.flip()
        clock.tick(60)


def win_rate_loop(screen, clock, title_font, subtitle_font, body_font, button_font):
    scroll_offset = 0
    stats = load_win_rate_stats()

    while True:
        canvas_rect, device_pixel_ratio = get_window_transform(screen)
        return_rect = pygame.Rect(36, 734, 220, 40)
        rows = build_win_rate_rows(body_font, stats)
        visible_rows = max(1, (608 - 72) // 40)
        max_scroll = max(0, len(rows) - visible_rows)

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.VIDEORESIZE:
                screen = pygame.display.set_mode((max(1, event.w), max(1, event.h)), WINDOW_FLAGS)
                menu_art.apply_window_icon()
                canvas_rect, device_pixel_ratio = get_window_transform(screen)
                continue
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                mapped_pos = map_window_pos_to_canvas(event.pos, canvas_rect, device_pixel_ratio)
                if mapped_pos is not None and return_rect.collidepoint(mapped_pos):
                    return "menu"
            if event.type == pygame.MOUSEWHEEL:
                scroll_offset = int(clamp(scroll_offset - event.y * 26, 0, max_scroll))

        mouse_pos = map_window_pos_to_canvas(pygame.mouse.get_pos(), canvas_rect, device_pixel_ratio)
        hover_name = "return" if mouse_pos is not None and return_rect.collidepoint(mouse_pos) else None
        canvas_surface = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT))
        _, max_scroll = draw_win_rate_screen(
            canvas_surface,
            title_font,
            subtitle_font,
            body_font,
            button_font,
            hover_name,
            scroll_offset,
            stats,
        )
        scroll_offset = int(clamp(scroll_offset, 0, max_scroll))
        present_canvas(screen, canvas_surface, canvas_rect)
        pygame.display.flip()
        clock.tick(FPS)


def settings_loop(screen, clock, title_font, subtitle_font, body_font, button_font):
    settings = dict(GAME_SETTINGS)

    volume_rect = pygame.Rect(244, 260, 300, 34)
    volume_slider = pygame.Rect(320, 268, 190, 18)
    quality_high_rect = pygame.Rect(290, 330, 110, 40)
    quality_low_rect = pygame.Rect(420, 330, 110, 40)
    entrance_rect = pygame.Rect(244, 400, 312, 40)
    fullscreen_rect = pygame.Rect(244, 460, 312, 40)
    damage_rect = pygame.Rect(244, 520, 312, 40)
    return_rect = pygame.Rect(300, 576, 200, 44)

    dragging_volume = False

    while True:
        canvas_rect, device_pixel_ratio = get_window_transform(screen)

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.VIDEORESIZE:
                screen = pygame.display.set_mode((max(1, event.w), max(1, event.h)), WINDOW_FLAGS)
                menu_art.apply_window_icon()
                canvas_rect, device_pixel_ratio = get_window_transform(screen)
                continue
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                mapped_pos = map_window_pos_to_canvas(event.pos, canvas_rect, device_pixel_ratio)
                if mapped_pos is None:
                    continue
                if return_rect.collidepoint(mapped_pos):
                    GAME_SETTINGS.update(settings)
                    save_settings(GAME_SETTINGS)
                    return "menu"
                if quality_high_rect.collidepoint(mapped_pos):
                    settings["effects_quality"] = "high"
                elif quality_low_rect.collidepoint(mapped_pos):
                    settings["effects_quality"] = "low"
                elif entrance_rect.collidepoint(mapped_pos):
                    settings["skip_entrance"] = not settings.get("skip_entrance", False)
                elif fullscreen_rect.collidepoint(mapped_pos):
                    settings["fullscreen"] = not settings.get("fullscreen", False)
                    flags = pygame.FULLSCREEN if settings["fullscreen"] else pygame.DOUBLEBUF
                    screen = pygame.display.set_mode((WINDOW_DEFAULT_WIDTH, WINDOW_DEFAULT_HEIGHT), flags | pygame.DOUBLEBUF)
                    menu_art.apply_window_icon()
                    canvas_rect, device_pixel_ratio = get_window_transform(screen)
                elif damage_rect.collidepoint(mapped_pos):
                    settings["show_damage_numbers"] = not settings.get("show_damage_numbers", True)
                elif volume_slider.collidepoint(mapped_pos):
                    dragged_x = clamp(mapped_pos.x - volume_slider.left, 0, volume_slider.width)
                    settings["volume"] = int(round(dragged_x / volume_slider.width * 100))
                    dragging_volume = True
            if event.type == pygame.MOUSEBUTTONUP and event.button == 1:
                dragging_volume = False
            if event.type == pygame.MOUSEMOTION and dragging_volume:
                mapped_pos = map_window_pos_to_canvas(event.pos, canvas_rect, device_pixel_ratio)
                if mapped_pos is not None:
                    dragged_x = clamp(mapped_pos.x - volume_slider.left, 0, volume_slider.width)
                    settings["volume"] = int(round(dragged_x / volume_slider.width * 100))
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                GAME_SETTINGS.update(settings)
                save_settings(GAME_SETTINGS)
                return "menu"

        mouse_pos = map_window_pos_to_canvas(pygame.mouse.get_pos(), canvas_rect, device_pixel_ratio)
        hover_name = None
        if mouse_pos is not None:
            for name, rect in (
                ("return", return_rect),
                ("quality_high", quality_high_rect),
                ("quality_low", quality_low_rect),
                ("entrance", entrance_rect),
                ("fullscreen", fullscreen_rect),
                ("damage", damage_rect),
            ):
                if rect.collidepoint(mouse_pos):
                    hover_name = name
                    break

        canvas_surface = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT))
        menu_art.draw_app_backdrop(canvas_surface)

        draw_screen_heading(canvas_surface, title_font, "设置", center_y=70)

        panel = pygame.Rect(174, 150, 452, 480)
        draw_panel(canvas_surface, panel, MENU_PANEL, accent_color=(110, 170, 255), radius=18)

        # 音量
        volume_label = subtitle_font.render(f"音量：{settings['volume']}", True, TEXT_COLOR)
        canvas_surface.blit(volume_label, volume_rect.topleft)
        draw_panel(canvas_surface, volume_slider, (30, 38, 50), border_color=(74, 82, 92), radius=8)
        fill_w = int(volume_slider.width * settings["volume"] / 100)
        if fill_w > 0:
            pygame.draw.rect(canvas_surface, MENU_ACCENT, pygame.Rect(volume_slider.left, volume_slider.top, max(2, fill_w), volume_slider.height), border_radius=8)
        knob_x = volume_slider.left + fill_w
        pygame.draw.circle(canvas_surface, TEXT_COLOR, (knob_x, volume_slider.centery), 7)

        # 特效品质
        quality_label = subtitle_font.render("特效品质", True, TEXT_COLOR)
        canvas_surface.blit(quality_label, (panel.left + 30, quality_high_rect.top - 30))
        for name, rect in (("高", quality_high_rect), ("低", quality_low_rect)):
            active = settings["effects_quality"] == ("high" if name == "高" else "low")
            color = MENU_ACCENT if active else (MENU_BUTTON_HOVER if hover_name == ("quality_high" if name == "高" else "quality_low") else MENU_BUTTON)
            draw_panel(canvas_surface, rect, color, border_color=(74, 82, 92), radius=10, shadow_offset=(1, 1))
            label = body_font.render(name, True, TEXT_COLOR)
            canvas_surface.blit(label, label.get_rect(center=rect.center))

        # 跳过登场演出
        entrance_color = MENU_BUTTON_HOVER if hover_name == "entrance" else MENU_BUTTON
        draw_panel(canvas_surface, entrance_rect, entrance_color, border_color=(74, 82, 92), radius=10, shadow_offset=(1, 1))
        entrance_text = body_font.render("跳过登场演出（开场直接开打）", True, TEXT_COLOR)
        canvas_surface.blit(entrance_text, entrance_text.get_rect(center=(entrance_rect.centerx + 20, entrance_rect.centery)))
        if settings.get("skip_entrance", False):
            pygame.draw.circle(canvas_surface, (142, 226, 188), (entrance_rect.left + 22, entrance_rect.centery), 8)

        # 全屏
        fullscreen_color = MENU_BUTTON_HOVER if hover_name == "fullscreen" else MENU_BUTTON
        draw_panel(canvas_surface, fullscreen_rect, fullscreen_color, border_color=(74, 82, 92), radius=10, shadow_offset=(1, 1))
        fullscreen_text = body_font.render("全屏显示", True, TEXT_COLOR)
        canvas_surface.blit(fullscreen_text, fullscreen_text.get_rect(center=(fullscreen_rect.centerx + 20, fullscreen_rect.centery)))
        if settings.get("fullscreen", False):
            pygame.draw.circle(canvas_surface, (142, 226, 188), (fullscreen_rect.left + 22, fullscreen_rect.centery), 8)

        # 伤害数字显示
        damage_color = MENU_BUTTON_HOVER if hover_name == "damage" else MENU_BUTTON
        draw_panel(canvas_surface, damage_rect, damage_color, border_color=(74, 82, 92), radius=10, shadow_offset=(1, 1))
        damage_text = body_font.render("显示伤害数字（关闭更清爽）", True, TEXT_COLOR)
        canvas_surface.blit(damage_text, damage_text.get_rect(center=(damage_rect.centerx + 20, damage_rect.centery)))
        if settings.get("show_damage_numbers", True):
            pygame.draw.circle(canvas_surface, (142, 226, 188), (damage_rect.left + 22, damage_rect.centery), 8)

        return_color = MENU_BUTTON_HOVER if hover_name == "return" else MENU_BUTTON
        draw_panel(canvas_surface, return_rect, return_color, radius=12, shadow_offset=(2, 2))
        return_text = button_font.render("返回", True, TEXT_COLOR)
        canvas_surface.blit(return_text, return_text.get_rect(center=return_rect.center))

        present_canvas(screen, canvas_surface, canvas_rect)
        pygame.display.flip()
        clock.tick(FPS)


def battle_loop(screen, clock, title_font, small_font, button_font, player_count, timed_weapon_orb_drops_enabled=True, skip_entrance=False, low_effects=False, game_state=None, bet_job=None):
    if game_state is None:
        game_state = create_game_state(player_count, timed_weapon_orb_drops_enabled)
    if bet_job is not None:
        game_state["bet_job"] = bet_job
    scene_surface = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT))
    frame_surface = pygame.Surface((BATTLE_WINDOW_WIDTH, BATTLE_WINDOW_HEIGHT))
    sidebar_surface = pygame.Surface((BATTLE_SIDEBAR_WIDTH, BATTLE_WINDOW_HEIGHT))
    paused = False
    active_tab = "output"
    speed_multiplier = 1.0
    follow_character_id = None
    follow_timer = 0.0
    sidebar_rows = []
    sidebar_scroll = 0
    show_result_summary = False

    if skip_entrance:
        for character in game_state["characters"]:
            character.spawn_fx_timer = 0.0
    elif low_effects:
        for character in game_state["characters"]:
            character.spawn_fx_timer = min(character.spawn_fx_timer, 0.6)

    top_three_jobs = set(get_top_three_jobs())
    for character in game_state["characters"]:
        character.gold_spawn_fx = character.job_name in top_three_jobs

    for character in game_state["characters"]:
        if character.is_soul_casket():
            character.design_immobile = True
            character.spawn_soul_blade(game_state)

        runtime._LIVE_GAME_STATE = game_state
    runtime._LIVE_SPEED_MULTIPLIER = 1.0

    battle_font = create_ui_font(20, bold=True)
    result_title_font = create_ui_font(30, bold=True)

    while True:
        runtime._LIVE_GAME_STATE = game_state
        runtime._LIVE_SPEED_MULTIPLIER = speed_multiplier
        game_state["_pause_flag"] = paused
        dt = clock.tick(FPS) / 1000.0
        mouse_pos = pygame.mouse.get_pos()
        end_button_rect = pygame.Rect(250, 610, 300, 74)
        pause_button_rects = {
            "resume": pygame.Rect(250, 320, 300, 68),
            "menu": pygame.Rect(250, 404, 300, 68),
        }
        sidebar_tab_rects = {
            "output": pygame.Rect(SCREEN_WIDTH + 22, 62, 84, 30),
            "taken": pygame.Rect(SCREEN_WIDTH + 112, 62, 84, 30),
            "kills": pygame.Rect(SCREEN_WIDTH + 202, 62, 84, 30),
        }

        result_summary_rect = pygame.Rect(120, 300, 560, 420)
        result_summary_close_rect = pygame.Rect(310, 664, 180, 40)
        result_summary_toggle_rect = pygame.Rect(580, 640, 180, 36)

        # 左下侧调速栏：1x / 2x / 3x
        speed_bar_rects = {
            "1": pygame.Rect(ARENA_RECT.left + 8, ARENA_RECT.bottom - 40, 44, 28),
            "2": pygame.Rect(ARENA_RECT.left + 58, ARENA_RECT.bottom - 40, 44, 28),
            "3": pygame.Rect(ARENA_RECT.left + 108, ARENA_RECT.bottom - 40, 44, 28),
        }

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE and not game_state["winner_text"]:
                paused = not paused
            if event.type == pygame.KEYDOWN and not game_state["winner_text"]:
                if event.key in (pygame.K_1, pygame.K_KP1):
                    speed_multiplier = 1.0
                elif event.key in (pygame.K_2, pygame.K_KP2):
                    speed_multiplier = 2.0
                elif event.key in (pygame.K_3, pygame.K_KP3):
                    speed_multiplier = 3.0
            if event.type == pygame.MOUSEWHEEL and not game_state["winner_text"]:
                wheel_mouse_x, wheel_mouse_y = pygame.mouse.get_pos()
                if wheel_mouse_x >= SCREEN_WIDTH:
                    participant_count = len(game_state.get("battle_participants", []))
                    max_scroll = max(0, participant_count - SIDEBAR_VISIBLE_ROWS)
                    sidebar_scroll = int(clamp(sidebar_scroll - event.y, 0, max_scroll))
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                speed_clicked = False
                for speed_key, speed_value in (("1", 1.0), ("2", 2.0), ("3", 3.0)):
                    if not game_state["winner_text"] and speed_bar_rects[speed_key].collidepoint(event.pos):
                        speed_multiplier = speed_value
                        speed_clicked = True
                        break
                if not speed_clicked and result_summary_close_rect.collidepoint(event.pos) and game_state["winner_text"] and show_result_summary:
                    show_result_summary = False
                elif not speed_clicked and result_summary_toggle_rect.collidepoint(event.pos) and game_state["winner_text"]:
                    show_result_summary = not show_result_summary
                elif not speed_clicked and sidebar_tab_rects["output"].collidepoint(event.pos):
                    active_tab = "output"
                elif not speed_clicked and sidebar_tab_rects["taken"].collidepoint(event.pos):
                    active_tab = "taken"
                elif not speed_clicked and sidebar_tab_rects["kills"].collidepoint(event.pos):
                    active_tab = "kills"
                elif not speed_clicked and game_state["winner_text"] and end_button_rect.collidepoint(event.pos):
                    return "menu"
                elif not speed_clicked and paused and pause_button_rects["resume"].collidepoint(event.pos):
                    paused = False
                elif not speed_clicked and paused and pause_button_rects["menu"].collidepoint(event.pos):
                    return "menu"
                elif not speed_clicked:
                    for row in sidebar_rows:
                        if row["rect"].collidepoint(event.pos):
                            follow_character_id = row["character"].id
                            follow_timer = 2.5
                            break

        if not paused and not game_state["winner_text"]:
            steps = max(1, int(speed_multiplier))
            sim_dt = dt * speed_multiplier / steps
            for _ in range(steps):
                game_state["elapsed_time"] += sim_dt
                game_state["frame_count"] = game_state.get("frame_count", 0) + 1
                apply_faction_bonuses(game_state)
                apply_interrupt_ticks(game_state, sim_dt)
                update_weapon_orbs(game_state, sim_dt)
                living_characters = get_living_characters(game_state)
                for character in living_characters:
                    character.update(sim_dt, game_state)

                for index, character in enumerate(living_characters):
                    for other in living_characters[index + 1 :]:
                        character.resolve_overlap(other)
                for shield_wall in game_state["shield_walls"]:
                    for character in living_characters:
                        shield_wall.block_character(character)

                for orb in game_state["weapon_orbs"]:
                    if not orb.alive:
                        continue
                    for character in living_characters:
                        if character.try_pickup_weapon(orb):
                            break

                update_world_lists(game_state, sim_dt)
                game_state["characters"] = [character for character in game_state["characters"] if character.alive]
                living_characters = get_living_main_characters(game_state)
                if len(living_characters) == 1:
                    winner = living_characters[0]
                    game_state["winner_text"] = f"Player {winner.id} ({winner.job_name}) Wins!"
                    game_state["winner_character"] = winner
                elif len(living_characters) == 0:
                    game_state["winner_text"] = "No Winner"
                    game_state["winner_character"] = None
                if game_state["winner_text"]:
                    break

        if game_state["winner_text"] and not game_state["result_recorded"]:
            record_win_rate_result(game_state)
            game_state["result_recorded"] = True

        if follow_timer > 0:
            follow_timer = max(0.0, follow_timer - dt)

        draw_grid(scene_surface)
        draw_ui(scene_surface, title_font, small_font, game_state)
        pygame.draw.rect(scene_surface, BORDER_COLOR, ARENA_RECT, 3)
        draw_world(scene_surface, game_state, small_font)
        # 左下侧调速栏：1x / 2x / 3x（当前档高亮）
        if not game_state["winner_text"]:
            for speed_key, speed_value in (("1", 1.0), ("2", 2.0), ("3", 3.0)):
                bar_rect = speed_bar_rects[speed_key]
                active = abs(speed_multiplier - speed_value) < 0.01
                draw_panel(scene_surface, bar_rect, MENU_ACCENT if active else MENU_BUTTON, border_color=BORDER_COLOR, radius=6, shadow_offset=(1, 1))
                label = small_font.render(f"{speed_key}x", True, TEXT_COLOR)
                scene_surface.blit(label, label.get_rect(center=bar_rect.center))
        frame_surface.fill(BACKGROUND_COLOR)
        if not paused and game_state["shake_timer"] > 0:
            shake_strength = game_state["shake_magnitude"] * (game_state["shake_timer"] / SCREEN_SHAKE_DURATION)
            offset = (
                round(random.uniform(-shake_strength, shake_strength)),
                round(random.uniform(-shake_strength, shake_strength)),
            )
        else:
            offset = (0, 0)
        if follow_character_id is not None and follow_timer > 0 and not game_state["winner_text"]:
            follow_target = next((c for c in game_state["characters"] if c.id == follow_character_id and c.alive), None)
            if follow_target is not None:
                arena_center_x = ARENA_RECT.centerx
                arena_center_y = ARENA_RECT.centery
                dx = clamp((follow_target.pos.x - arena_center_x) * 0.55, -90.0, 90.0)
                dy = clamp((follow_target.pos.y - arena_center_y) * 0.55, -70.0, 70.0)
                offset = (offset[0] - round(dx), offset[1] - round(dy))
        frame_surface.blit(scene_surface, offset)
        if game_state["winner_text"]:
            draw_battle_end_button(frame_surface, button_font, end_button_rect.collidepoint(mouse_pos))
            if show_result_summary:
                draw_result_summary(
                    frame_surface,
                    result_title_font,
                    battle_font,
                    game_state,
                    result_summary_rect,
                    result_summary_close_rect,
                )
            summary_hover = result_summary_toggle_rect.collidepoint(mouse_pos)
            toggle_color = MENU_BUTTON_HOVER if summary_hover else MENU_BUTTON
            draw_panel(frame_surface, result_summary_toggle_rect, toggle_color, border_color=(74, 82, 92), radius=10, shadow_offset=(1, 1))
            label = battle_font.render("查看结算" if not show_result_summary else "隐藏结算", True, TEXT_COLOR)
            frame_surface.blit(label, label.get_rect(center=result_summary_toggle_rect.center))
        elif paused:
            pause_hover = next((name for name, rect in pause_button_rects.items() if rect.collidepoint(mouse_pos)), None)
            draw_pause_menu(frame_surface, title_font, small_font, button_font, pause_hover)

        if follow_character_id is not None and follow_timer > 0 and not game_state["winner_text"]:
            follow_target = next((c for c in game_state["characters"] if c.id == follow_character_id and c.alive), None)
            if follow_target is not None:
                draw_follow_panel(frame_surface, battle_font, small_font, follow_target)

        sidebar_surface.fill((10, 14, 20))
        sidebar_rows = draw_battle_sidebar(
            sidebar_surface,
            title_font,
            small_font,
            small_font,
            game_state,
            active_tab,
            next((key for key, rect in sidebar_tab_rects.items() if rect.collidepoint(mouse_pos)), None),
            follow_character_id,
            scroll_offset=sidebar_scroll,
            speed_text=f"{speed_multiplier:g}",
        )
        frame_surface.blit(sidebar_surface, (SCREEN_WIDTH, 0))
        screen.blit(frame_surface, (0, 0))
        pygame.display.flip()


def main():
    pygame.init()
    transitions.install()
    menu_flags = WINDOW_FLAGS | (pygame.FULLSCREEN if GAME_SETTINGS.get("fullscreen") else 0)
    screen = pygame.display.set_mode((WINDOW_DEFAULT_WIDTH, WINDOW_DEFAULT_HEIGHT), menu_flags)
    menu_art.apply_window_icon()
    pygame.display.set_caption("圆环斗场 · Circle Arena")
    clock = pygame.time.Clock()
    title_font = create_ui_font(24, bold=True)
    subtitle_font = create_ui_font(18)
    button_font = create_ui_font(28, bold=True)
    small_font = create_ui_font(16)
    submenu_loops = {
        "campaign": campaign_loop,
        "pokedex": pokedex_loop,
        "effects": effectdex_loop,
        "faction": factiondex_loop,
        "win_rate": win_rate_loop,
        "settings": settings_loop,
        "ban": ban_loop,
        "duel": duel_loop,
        "random_duel": random_duel_loop,
    }

    transitions.begin_fade_in()
    while True:
        menu_result = main_menu(screen, clock, title_font, subtitle_font, button_font)
        if menu_result is None:
            break
        transitions.fade_out(screen, clock)
        action = menu_result[0]
        if action in submenu_loops:
            submenu_loop = submenu_loops[action]
            transitions.begin_fade_in()
            result = submenu_loop(screen, clock, title_font, subtitle_font, small_font, button_font)
            if result is None:
                break
            transitions.fade_out(screen, clock)
            transitions.begin_fade_in()
            continue

        player_count = menu_result[1]
        timed_weapon_orb_drops_enabled = not menu_result[2] if len(menu_result) > 2 else True
        if GAME_SETTINGS.get("skip_entrance"):
            apply_skip_entrance = True
        else:
            apply_skip_entrance = False
        screen = pygame.display.set_mode((BATTLE_WINDOW_WIDTH, BATTLE_WINDOW_HEIGHT), BATTLE_WINDOW_FLAGS)
        menu_art.apply_window_icon()
        prep_state = create_game_state(player_count, timed_weapon_orb_drops_enabled)
        transitions.begin_fade_in()
        bet_job = bet_loop(screen, clock, title_font, subtitle_font, small_font, button_font, prep_state)
        if bet_job is None:
            break
        if bet_job == "cancel":
            transitions.fade_out(screen, clock)
            screen = pygame.display.set_mode((WINDOW_DEFAULT_WIDTH, WINDOW_DEFAULT_HEIGHT), menu_flags)
            menu_art.apply_window_icon()
            transitions.begin_fade_in()
            continue
        if bet_job == "skip":
            bet_job = None
        result = battle_loop(
            screen,
            clock,
            title_font,
            small_font,
            button_font,
            player_count,
            timed_weapon_orb_drops_enabled,
            skip_entrance=apply_skip_entrance,
            low_effects=GAME_SETTINGS.get("effects_quality") == "low",
            game_state=prep_state,
            bet_job=bet_job,
        )
        if result is not None:
            transitions.fade_out(screen, clock)
        screen = pygame.display.set_mode((WINDOW_DEFAULT_WIDTH, WINDOW_DEFAULT_HEIGHT), menu_flags)
        menu_art.apply_window_icon()
        if result is None:
            break
        transitions.begin_fade_in()

    pygame.quit()


if __name__ == "__main__":
    sys.excepthook = handle_unhandled_exception
    try:
        main()
    finally:
        pygame.quit()
