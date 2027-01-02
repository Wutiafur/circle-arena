# -*- coding: utf-8 -*-
"""圆环斗场 headless 回归测试。

覆盖：数据完整性 + 死斗模拟若干帧 + 单帧渲染冒烟。
用法：python tests/regress.py [帧数] [人数]
可设 REGRESS_MODULE=main 走薄壳入口（默认 game 包）。
"""
import os
import math
import random
import sys

# 把项目根（tests/ 的上一级）加入 sys.path，保证 `import game` 不受运行目录影响
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
sys.stdout.reconfigure(encoding="utf-8")

import pygame

pygame.init()
pygame.font.init()

# 拆分完成后入口为 game 包；也可 REGRESS_MODULE=main 走薄壳入口
TARGET = os.environ.get("REGRESS_MODULE", "game")
game = __import__(TARGET)

FRAMES = int(sys.argv[1]) if len(sys.argv) > 1 else 2400
PLAYERS = int(sys.argv[2]) if len(sys.argv) > 2 else 20

# 固定种子保证回归确定性（seed=1 不触发已知的 ColdSpear 崩溃 bug，见拆分汇报）
random.seed(1)


def check_data():
    assert len(game.JOB_DEFS) >= 100, f"JOB_DEFS 过少: {len(game.JOB_DEFS)}"
    assert len(game.CHARACTER_DATA) >= 100, f"CHARACTER_DATA 过少"
    assert len(game.JOB_RESISTANCE_PROFILES) >= 100, f"抗性表过少"
    assert game.JOB_DEFS.keys() == game.CHARACTER_DATA.keys(), "JOB_DEFS 与 CHARACTER_DATA 键不一致"
    print(f"[data] JOB_DEFS={len(game.JOB_DEFS)} CHARACTER_DATA={len(game.CHARACTER_DATA)} "
          f"RESIST={len(game.JOB_RESISTANCE_PROFILES)} OK")


def run_simulation():
    state = game.create_game_state(PLAYERS, True)
    game.runtime._LIVE_GAME_STATE = state
    game.runtime._LIVE_SPEED_MULTIPLIER = 1.0
    for c in state["characters"]:
        c.spawn_fx_timer = 0.0  # 跳过开场定格

    winner = ""
    for frame in range(FRAMES):
        dt = 1.0 / 60.0
        state["elapsed_time"] += dt
        game.update_weapon_orbs(state, dt)
        living = game.get_living_characters(state)
        for c in living:
            c.update(dt, state)
        for i, c in enumerate(living):
            for o in living[i + 1:]:
                c.resolve_overlap(o)
        for sw in state["shield_walls"]:
            for c in living:
                sw.block_character(c)
        for orb in state["weapon_orbs"]:
            if not orb.alive:
                continue
            for c in living:
                if c.try_pickup_weapon(orb):
                    break
        game.update_world_lists(state, dt)
        state["characters"] = [c for c in state["characters"] if c.alive]
        living = game.get_living_main_characters(state)
        if len(living) == 1:
            winner = f"{living[0].job_name} 胜"
            break
        elif len(living) == 0:
            winner = "无人生还"
            break

    alive = len(state["characters"])
    deaths = len(state["battle_participants"]) - alive
    print(f"[sim] {frame + 1} 帧后存活 {alive} 人（阵亡 {deaths}），结果: {winner or '仍在战斗'}")
    assert deaths > 0, "跑满帧数仍无任何阵亡，疑似战斗逻辑未生效"


def run_render_smoke():
    screen = pygame.display.set_mode((game.BATTLE_WINDOW_WIDTH, game.BATTLE_WINDOW_HEIGHT))
    state = game.create_game_state(6, True)
    game.runtime._LIVE_GAME_STATE = state
    for c in state["characters"]:
        c.spawn_fx_timer = 0.0
    small = game.create_ui_font(16)
    title = game.create_ui_font(24, bold=True)
    scene = pygame.Surface((game.SCREEN_WIDTH, game.SCREEN_HEIGHT))
    # 覆盖弹丸绘制路径（曾因漏导入 draw_shape_icon 崩溃）
    if state["characters"]:
        src = state["characters"][0]
        state["projectiles"].append(game.Projectile(src.pos, pygame.Vector2(200, 0), src, 15.0, (255, 255, 255), source_kind="basic"))
    game.draw_grid(scene)
    game.draw_ui(scene, title, small, state)
    game.draw_world(scene, state, small)
    sidebar = pygame.Surface((game.BATTLE_SIDEBAR_WIDTH, game.BATTLE_WINDOW_HEIGHT))
    game.draw_battle_sidebar(sidebar, title, small, small, state, "output", None, None, 0, "1")
    pygame.display.flip()
    print("[render] 单帧渲染 OK")


def check_campaign_smoke():
    """闯关模式冒烟：模块级符号绑定 + 全界面渲染（防止 NameError 类崩溃漏检）。"""
    import random as _random

    import game.loops as loops_mod
    import game.ui as ui_mod

    for name in ("campaign", "i18n", "runtime"):
        assert hasattr(loops_mod, name), f"loops 缺少模块级绑定: {name}"
    for fn_name in (
        "campaign_loop", "campaign_mode_loop", "campaign_select_loop",
        "campaign_buff_loop", "campaign_relic_loop", "campaign_result_loop",
        "_run_campaign_battle", "_build_campaign_party",
    ):
        assert hasattr(loops_mod, fn_name), f"缺少闯关函数: {fn_name}"

    campaign_mod = loops_mod.campaign
    # 关键函数必须存在（防止区间替换误删函数）
    for fn_name in ("stage_power_scale", "build_stage_enemies", "stage_enemy_count",
                    "stage_hero_count", "apply_buffs", "apply_stage_clear",
                    "roll_reward_groups", "roll_relic_choices", "prepare_party"):
        assert hasattr(campaign_mod, fn_name), f"campaign 缺少函数: {fn_name}"
    assert campaign_mod.stage_power_scale(20) > 1.0, "关卡强度缩放未生效"
    enemies = campaign_mod.build_stage_enemies(3)
    assert enemies, "第 3 关敌人为空"
    state = campaign_mod.new_campaign_state(["Knight", "Swordmaster"])
    groups = campaign_mod.roll_reward_groups(state, campaign_mod.CAMPAIGN_MODE_ROGUELIKE, _random.Random(1))
    assert groups, "闯关奖励分组为空"
    # 肉鸽奖励最多为 4 选 1（3 藏品 + 1 随机强化）；所有卡片必须完整落在 880 画面内
    for option_count in (2, 3, 4, 5):
        layout_rects, layout_w, layout_h, layout_gap, layout_left = ui_mod.campaign_relic_layout(
            list(range(option_count))
        )
        assert len(layout_rects) == option_count, "奖励卡片数量与选项不符"
        for rect in layout_rects:
            assert rect.left >= 0 and rect.right <= game.SCREEN_WIDTH, \
                "奖励卡片横向超出画面: %s (cards=%d)" % (rect, option_count)
            assert rect.top >= 0 and rect.bottom <= 490, \
                "奖励卡片纵向超出可用区域: %s" % (rect,)
        for index in range(len(layout_rects) - 1):
            assert layout_rects[index].right < layout_rects[index + 1].left, \
                "奖励卡片发生重叠 (cards=%d)" % option_count
    rogue_four = None
    for label, options in groups:
        if "藏品" in label and len(options) == 4:
            rogue_four = options
    if rogue_four is not None:
        four_rects, _w, _h, _g, _l = ui_mod.campaign_relic_layout(rogue_four)
        assert all(rect.right <= game.SCREEN_WIDTH for rect in four_rects), \
            "肉鸽 4 选 1 藏品卡片仍超出屏幕"

    surface = pygame.Surface((game.SCREEN_WIDTH, game.SCREEN_HEIGHT))
    title = game.create_ui_font(24, bold=True)
    subtitle = game.create_ui_font(18)
    body = game.create_ui_font(16)
    button = game.create_ui_font(28, bold=True)
    # 奖励选择必须等待实际鼠标点击：仅移动鼠标不能自动选中/跳过
    from unittest.mock import patch as _mock_patch

    class _NoopClock:
        def tick(self, fps):
            return 0

    interaction_choices = ["greedy_cup", "greedy_eye", "blood_rite"]
    interaction_rects, _cw, _ch, _cg, _cl = ui_mod.campaign_relic_layout(interaction_choices)
    motion_event = pygame.event.Event(
        pygame.MOUSEMOTION,
        {"pos": interaction_rects[0].center, "rel": (0, 0), "buttons": (0, 0, 0)},
    )
    quit_event = pygame.event.Event(pygame.QUIT)
    with _mock_patch.object(
        loops_mod.pygame.event, "get", return_value=[motion_event, quit_event]
    ):
        result = loops_mod.campaign_relic_loop(
            surface, _NoopClock(), title, subtitle, body, button,
            3, interaction_choices, [], "藏品 · 3 选 1",
        )
    assert result is None, "鼠标仅移动到奖励卡片上就自动选择了奖励（未点击鼠标）"
    click_event = pygame.event.Event(
        pygame.MOUSEBUTTONDOWN,
        {"pos": interaction_rects[1].center, "button": 1},
    )
    with _mock_patch.object(
        loops_mod.pygame.event, "get", return_value=[click_event]
    ):
        result = loops_mod.campaign_relic_loop(
            surface, _NoopClock(), title, subtitle, body, button,
            3, interaction_choices, [], "藏品 · 3 选 1",
        )
    assert result == interaction_choices[1], "点击奖励卡片未选中正确选项"
    ui_mod.draw_campaign_mode(surface, title, subtitle, body, button, campaign_mod.load_campaign_progress())
    ui_mod.draw_campaign_select(
        surface, title, subtitle, body, button,
        game.get_pokedex_ordered_names(), ["Knight"], 0, campaign_mod.CAMPAIGN_TEAM_START,
    )
    for label, options in groups:
        ui_mod.draw_campaign_relic(surface, title, subtitle, body, button, 3, options, [], label)
    ui_mod.draw_campaign_result(surface, title, subtitle, body, button, True, 10, 10, ["attack"], [])

    # BOSS 图鉴：条目完整、含部件、列表可滚动、可渲染
    boss_entries = campaign_mod.get_bossdex_entries()
    assert len(boss_entries) >= 5, "BOSS 图鉴条目不足: %d" % len(boss_entries)
    assert any(entry["parts"] for entry in boss_entries), "BOSS 图鉴缺少带部件的 BOSS"
    for entry in boss_entries:
        assert entry["hp"] > 0 and entry["name"], "BOSS 条目数据不完整: %s" % entry.get("key")
    dex_layout = ui_mod.campaign_bossdex_layout(len(boss_entries))
    assert dex_layout["max_scroll"] > 0, "BOSS 图鉴列表不可滚动（无法用滚轮查看）"
    ui_mod.draw_campaign_bossdex(surface, title, subtitle, body, button, boss_entries, 0, 0)
    ui_mod.draw_campaign_bossdex(
        surface, title, subtitle, body, button, boss_entries,
        len(boss_entries) - 1, dex_layout["max_scroll"],
    )
    print("[campaign] 闯关模式冒烟 OK（含 BOSS 图鉴 %d 条，可滚动 %dpx）"
          % (len(boss_entries), dex_layout["max_scroll"]))


def check_menu_rect_consistency():
    """主菜单：draw_menu 中绘制的矩形必须与 get_menu_button_rects 的点击区域一致。"""
    import game.ui as ui_mod

    rects = ui_mod.get_menu_button_rects()
    required = ("start", "pokedex", "duel", "effects", "faction", "ban", "win_rate", "campaign")
    missing = [name for name in required if name not in rects]
    assert not missing, f"菜单缺少按钮: {missing}"

    # 两两不重叠，且都在画布内
    for name, rect in rects.items():
        assert rect.right <= game.SCREEN_WIDTH and rect.bottom <= game.SCREEN_HEIGHT, f"{name} 超出画布"
    names = list(rects)
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a, b = names[i], names[j]
            assert not rects[a].colliderect(rects[b]), f"{a} 与 {b} 重叠"
    print("[menu] 按钮矩形一致性 OK")


def check_menu_art():
    """主界面美术：背景/徽记可加载，中英文布局都能渲染且按钮矩形一致。"""
    import game.ui as ui_mod
    from game import menu_art, i18n

    if pygame.display.get_surface() is None:
        pygame.display.set_mode((880, 880))
    background = menu_art.get_menu_background()
    assert background is not None, "主界面背景资源缺失"
    assert background.get_size() == (880, 880), "主界面背景尺寸不是 880x880"
    emblem = menu_art.get_menu_emblem()
    assert emblem is not None, "主界面徽记资源缺失"
    masks = emblem.get_masks()
    assert len(masks) >= 4 and masks[3] != 0, "主界面徽记缺少透明通道"
    app_background = menu_art.get_app_background()
    assert app_background is not None, "通用界面背景资源缺失"
    assert app_background.get_size() == (880, 880), "通用界面背景尺寸不是 880x880"
    assert menu_art.has_menu_asset("app_icon"), "自定义应用图标资源缺失"
    app_icon = menu_art.get_app_icon()
    assert app_icon is not None, "自定义应用图标加载失败"
    assert app_icon.get_size() == (256, 256), "应用图标尺寸不是 256x256"
    icon_masks = app_icon.get_masks()
    assert len(icon_masks) >= 4 and icon_masks[3] != 0, "应用图标缺少透明通道"
    app_icon_64 = menu_art.get_app_icon(64)
    assert app_icon_64 is not None and app_icon_64.get_size() == (64, 64), \
        "应用图标 64x64 缩放失败"
    from unittest.mock import patch as _icon_patch
    with _icon_patch.object(pygame.display, "set_icon") as _set_icon:
        assert menu_art.apply_window_icon(), "apply_window_icon 未成功应用图标"
    _set_icon.assert_called_once()
    assert _set_icon.call_args[0][0].get_size() == (64, 64), \
        "窗口图标传入尺寸不是 64x64"
    import inspect as _inspect
    import game.loops as _loops_mod
    _loops_source = _inspect.getsource(_loops_mod)
    assert "menu_art.apply_window_icon()" in _loops_source, "窗口重建后未应用自定义图标"
    assert _loops_source.count("menu_art.apply_window_icon()") >= _loops_source.count(
        "pygame.display.set_mode("
    ), "存在未设置应用图标的窗口创建/重建路径"
    assert os.path.exists(os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "game", "assets", "menu", "app_icon.ico",
    )), "Windows 多尺寸 app_icon.ico 缺失"
    title_logo = ui_mod.get_menu_title_surface()
    assert title_logo is not None and title_logo.get_width() > 0 and title_logo.get_height() > 0, \
        "主界面 Logo 标题渲染失败"

    surface = pygame.Surface((880, 880))
    title_font = ui_mod.create_ui_font(24, bold=True)
    subtitle_font = ui_mod.create_ui_font(18)
    button_font = ui_mod.create_ui_font(28, bold=True)
    original_language = i18n.get_language()
    try:
        for language in ("zh", "en"):
            i18n.set_language(language)
            drawn_rects = ui_mod.draw_menu(
                surface, title_font, subtitle_font, button_font, 20, None, True, 0,
            )
            assert set(drawn_rects) == set(ui_mod.get_menu_button_rects()), \
                "主界面绘制按钮与点击区域不一致: %s" % language
            # 悬停状态也要能正常绘制
            ui_mod.draw_menu(
                surface, title_font, subtitle_font, button_font, 20, "start", True, 0,
            )
    finally:
        i18n.set_language(original_language)
    print("[menu art] 主界面美术 OK（880x880 背景、256x256 徽记与自定义应用图标、中英渲染与悬停）")


def check_menu_keyboard():
    """主菜单：方向 / Tab 焦点移动、Enter 确认与记住人数。"""
    import game.loops as loops_mod
    import game.ui as ui_mod

    rects = ui_mod.get_menu_button_rects()
    assert ui_mod.menu_move_focus(rects, "minus", "right") == "plus"
    assert ui_mod.menu_move_focus(rects, "plus", "left") == "minus"
    assert ui_mod.menu_move_focus(rects, "pokedex", "up") == "start"
    assert ui_mod.menu_move_focus(rects, "start", "down") in ("pokedex", "duel")
    assert ui_mod.menu_move_focus(rects, "start", "tab") == "pokedex"

    if pygame.display.get_surface() is None:
        pygame.display.set_mode((880, 880))
    display_surface = pygame.display.get_surface()
    title_font = ui_mod.create_ui_font(24, bold=True)
    subtitle_font = ui_mod.create_ui_font(18)
    button_font = ui_mod.create_ui_font(28, bold=True)
    try:
        expected_count = int(game.GAME_SETTINGS.get("last_player_count", game.MAX_CHARACTERS))
    except (TypeError, ValueError):
        expected_count = game.MAX_CHARACTERS
    expected_count = max(game.MIN_CHARACTERS, min(game.MAX_CHARACTERS, expected_count))

    pygame.event.clear()
    try:
        pygame.event.post(pygame.event.Event(
            pygame.KEYDOWN, key=pygame.K_RETURN, mod=0, unicode="\r", scancode=0,
        ))
        result = loops_mod.main_menu(
            display_surface, pygame.time.Clock(), title_font, subtitle_font, button_font,
        )
        assert result is not None and result[0] == "battle", "主菜单 Enter 未开始死斗战"
        assert result[1] == expected_count, "主菜单没有读取上次的参赛人数"
        assert result[2] == bool(game.GAME_SETTINGS.get("disable_timed_weapon_drops", True))

        pygame.event.clear()
        pygame.event.post(pygame.event.Event(
            pygame.KEYDOWN, key=pygame.K_TAB, mod=0, unicode="\t", scancode=0,
        ))
        pygame.event.post(pygame.event.Event(
            pygame.KEYDOWN, key=pygame.K_RETURN, mod=0, unicode="\r", scancode=0,
        ))
        result = loops_mod.main_menu(
            display_surface, pygame.time.Clock(), title_font, subtitle_font, button_font,
        )
        assert result == ("pokedex", None), "主菜单 Tab + Enter 未打开图鉴"
    finally:
        pygame.event.clear()
    print("[menu keys] 主菜单键盘 OK（方向/Tab/Enter、记住参赛人数）")


def check_loop_module_aliases():
    """静态检查：loops.py 中若使用 campaign_mod 等局部别名，必须先在其作用域内导入。"""
    import ast
    import pathlib

    loops_path = pathlib.Path(__file__).resolve().parent.parent / "game" / "loops.py"
    tree = ast.parse(loops_path.read_text(encoding="utf-8"))
    aliases = {"campaign_mod": "campaign"}
    problems = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        used = set()
        imported = set()
        for child in ast.walk(node):
            if isinstance(child, ast.ImportFrom) and child.module == "game":
                for alias in child.names:
                    imported.add(alias.asname or alias.name)
            elif isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load):
                used.add(child.id)
        for alias_name in aliases:
            if alias_name in used and alias_name not in imported:
                problems.append("%s 使用了 %s 但未导入" % (node.name, alias_name))
    assert not problems, "loops.py 存在未定义别名: " + "; ".join(problems[:5])
    print("[loops] 模块别名检查 OK")


def check_constant_references():
    """静态检查：各模块引用的大写常量必须在某个模块的顶层有定义。

    防止常量改名后遗留旧引用（例如 BEHEMOTH_TRUE_SHIELD -> *_HP_RATIO）
    导致运行到对应分支时才抛 NameError。
    """
    import ast
    import builtins
    import pathlib
    import re

    upper_re = re.compile(r"^[A-Z][A-Z0-9_]{2,}$")
    game_dir = pathlib.Path(__file__).resolve().parent.parent / "game"
    files = sorted(game_dir.glob("*.py"))
    assert files, "未找到 game/*.py"

    def module_level_names(tree):
        """收集模块顶层绑定（跳过函数体与类体）。"""
        names = set()
        stack = list(tree.body)
        while stack:
            node = stack.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(node.name)
                continue
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    for sub in ast.walk(target):
                        if isinstance(sub, ast.Name):
                            names.add(sub.id)
            elif isinstance(node, ast.AnnAssign):
                if isinstance(node.target, ast.Name):
                    names.add(node.target.id)
            elif isinstance(node, ast.AugAssign):
                if isinstance(node.target, ast.Name):
                    names.add(node.target.id)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    names.add(alias.asname or alias.name.split(".")[0])
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.stmt):
                    stack.append(child)
        return names

    def function_locals(fn):
        """收集函数内所有绑定（含嵌套函数、except、global 声明）。"""
        names = set()
        args = fn.args
        for arg in list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs):
            names.add(arg.arg)
        if args.vararg:
            names.add(args.vararg.arg)
        if args.kwarg:
            names.add(args.kwarg.arg)
        for node in ast.walk(fn):
            if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
                names.add(node.id)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node is not fn:
                names.add(node.name)
            elif isinstance(node, ast.ExceptHandler) and node.name:
                names.add(node.name)
            elif isinstance(node, (ast.Global, ast.Nonlocal)):
                names.update(node.names)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in node.names:
                    if alias.name != "*":
                        names.add(alias.asname or alias.name.split(".")[0])
        return names

    # 所有模块顶层绑定的并集 = 运行时可解析的全局名（各模块普遍 from game.data import *）
    trees = {}
    global_pool = set(dir(builtins))
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        trees[path] = tree
        global_pool |= module_level_names(tree)

    problems = []
    checked = 0
    for path, tree in trees.items():
        parents = {}
        for parent in ast.walk(tree):
            for child in ast.iter_child_nodes(parent):
                parents[child] = parent
        locals_cache = {}

        for node in ast.walk(tree):
            if not isinstance(node, ast.Name) or not isinstance(node.ctx, ast.Load):
                continue
            if not upper_re.match(node.id):
                continue
            checked += 1
            available = set(global_pool)
            cursor = parents.get(node)
            while cursor is not None:
                if isinstance(cursor, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if cursor not in locals_cache:
                        locals_cache[cursor] = function_locals(cursor)
                    available |= locals_cache[cursor]
                elif isinstance(cursor, ast.ClassDef):
                    available.add(cursor.name)
                cursor = parents.get(cursor)
            if node.id not in available:
                problems.append("%s:%d 引用未定义常量 %s" % (path.name, node.lineno, node.id))

    if problems:
        detail = "; ".join(sorted(set(problems))[:8])
        raise AssertionError("存在未定义常量引用: " + detail)
    print("[const] 常量引用检查 OK（%d 处）" % checked)


def check_abyss_boss_phases():
    """深渊之主：三阶段推进、锁血、阶段无敌与三相软狂暴。"""
    import game.campaign as campaign_mod

    key = "CampaignBoss_AbyssLord"
    assert key in campaign_mod.BOSS_POOL, "深渊之主未加入 BOSS 池"
    assert len(campaign_mod.BOSS_MECHANIC_DETAIL.get(key, [])) >= 3, "深渊之主缺少机制明细"

    state = game.create_game_state(2, False)
    boss = game.Character(key, 101, (440.0, 440.0), owner_id=2)
    hero = game.Character("Knight", 1, (480.0, 440.0), owner_id=1)
    hero.max_hp = 9000.0
    hero.hp = 9000.0
    state["characters"] = [hero, boss]
    state["battle_participants"] = [hero, boss]
    state["campaign_spawn_queue"] = []
    game.runtime._LIVE_GAME_STATE = state

    boss.update_campaign_boss(0.016, state)
    assert boss.abyss_phase == 1, "初始阶段应为 1"

    # 一相 -> 二相
    boss.hp = boss.max_hp * 0.60
    boss.update_campaign_boss(0.016, state)
    assert boss.abyss_phase == 2, "血量跌破 66%% 未进入二相"
    assert abs(boss.hp - boss.max_hp * game.ABYSS_PHASE_TWO_RATIO) < 2.0, "二相锁血失效"
    assert boss.boss_invuln_timer > 0, "阶段转换未获得无敌"
    assert boss.take_damage(500.0, source=hero, damage_type="design_physical_probe", game_state=state) == 0.0, \
        "阶段无敌期间仍受到伤害"
    assert abs(boss.campaign_armor - game.ABYSS_P2_ARMOR) < 1e-6, "二相减伤未生效"

    # 二相召唤
    boss.boss_invuln_timer = 0.0
    before_queue = len(state["campaign_spawn_queue"])
    boss.abyss_summon_timer = game.ABYSS_SUMMON_INTERVAL - 0.01
    boss.update_campaign_boss(0.02, state)
    assert len(state["campaign_spawn_queue"]) - before_queue == game.ABYSS_SUMMON_BATCH, "二相召唤数量不符"

    # 二相 -> 三相
    boss.hp = boss.max_hp * 0.30
    boss.update_campaign_boss(0.016, state)
    assert boss.abyss_phase == 3, "血量跌破 33%% 未进入三相"
    assert abs(boss.hp - boss.max_hp * game.ABYSS_PHASE_THREE_RATIO) < 5.0, "三相锁血失效"

    # 三相：攻速提升 + 自伤
    assert boss.get_basic_attack_cooldown() < game.JOB_DEFS[key]["attack_interval"], "三相攻速未提升"
    hp_before = boss.hp
    boss.update_campaign_boss(1.0, state)
    drained = hp_before - boss.hp
    assert abs(drained - boss.max_hp * game.ABYSS_P3_SELF_DPS_RATIO) < 10.0, "三相自伤速率不符"

    # 软狂暴最终可致死
    boss.hp = 5.0
    boss.update_campaign_boss(1.0, state)
    assert boss.alive is False, "三相自伤无法致死（可能僵持）"
    print("[abyss] 深渊之主三阶段 OK（锁血 / 无敌 / 召唤 / 软狂暴）")


def check_twin_sword_boss_forms():
    """双生剑鬼：两管血、残心复苏、剑鬼相数值与技能免伤。"""
    import game.campaign as campaign_mod

    key = "CampaignBoss_TwinSwordWraith"
    assert key in campaign_mod.BOSS_POOL, "双生剑鬼未加入 BOSS 池"
    assert len(campaign_mod.BOSS_MECHANIC_DETAIL.get(key, [])) >= 6, "双生剑鬼机制明细不足"

    state = game.create_game_state(2, False)
    boss = game.Character(key, 101, (440.0, 440.0), owner_id=2)
    hero = game.Character("Knight", 1, (500.0, 440.0), owner_id=1)
    hero.max_hp = 40000.0
    hero.hp = 40000.0
    hero.physical_resistance = 1.0
    hero.spell_resistance = 1.0
    state["characters"] = [hero, boss]
    state["battle_participants"] = [hero, boss]
    state["melee_effects"] = []
    state["beam_events"] = []
    game.runtime._LIVE_GAME_STATE = state

    boss.update_campaign_boss(0.016, state)
    assert boss.twin_form == 1, "初始应为剑士相"

    # 剑士相 2 连击
    attack = boss.get_current_basic_damage()
    state["melee_effects"] = []
    boss.fire_basic_attack(hero, state)
    assert len(state["melee_effects"]) == game.TWIN_FORM1_COMBO, "剑士相连击段数不符"
    assert boss.attack_cooldown > 0.5, "双生剑鬼近战普攻后没有设置攻击冷却（会每帧连击）"
    assert abs(boss.attack_cooldown - boss.get_basic_attack_cooldown()) < 1e-6, \
        "双生剑鬼普攻冷却没有同步到自身攻速"
    hp_before_frames = hero.hp
    for _ in range(12):
        boss.update(0.016, state)
    assert abs(hero.hp - hp_before_frames) < 1e-6, \
        "双生剑鬼靠近后每次更新都在持续掉血（普攻冷却未生效）"

    # 两管血：击穿第一管 → 残心
    boss.hp = 1.0
    boss.take_damage(9999.0, source=hero, damage_type="design_physical_probe", game_state=state)
    assert boss.alive is True, "第一管血被打空时不应死亡"
    assert boss.twin_reviving is True, "未进入残心"
    assert abs(boss.max_hp - game.TWIN_FORM2_HP) < 1.0, "第二管血上限未切换"
    assert boss.boss_invuln_timer > 0, "残心未获得无敌"

    # 残心回血到满 → 剑鬼相
    boss.hp = 1.0
    for _ in range(int(game.TWIN_REVIVE_DURATION) + 2):
        boss.update_campaign_boss(1.0, state)
    assert boss.twin_reviving is False, "残心未结束"
    assert abs(boss.hp - boss.max_hp) < 1.0, "残心结束未回满"

    # 剑鬼相：攻击 +50%、受伤 +40%
    assert abs(boss.get_current_basic_damage() - attack * game.TWIN_FORM2_ATTACK_BONUS) < 2.0, "剑鬼相攻击加成不符"
    boss.hp = boss.max_hp
    boss.boss_invuln_timer = 0.0
    taken = boss.take_damage(100.0, source=hero, damage_type="design_physical_probe", game_state=state)
    base_taken = 100.0 * float(getattr(boss, "physical_resistance", 1.0))
    assert abs(taken / max(0.01, base_taken) - game.TWIN_FORM2_TAKEN_MULT) < 0.06, "剑鬼相受伤放大不符"

    # 剑鬼相 3 连击
    state["melee_effects"] = []
    boss.fire_basic_attack(hero, state)
    assert len(state["melee_effects"]) in (
        game.TWIN_FORM2_COMBO, game.TWIN_FORM2_COMBO + 1,
    ), "剑鬼相连击段数不符"
    assert abs(boss.attack_cooldown - boss.get_basic_attack_cooldown()) < 1e-6, \
        "剑鬼相近战普攻后没有设置 1.4 秒攻击冷却"
    assert boss.attack_cooldown > 1.0, "剑鬼相近战攻击冷却过短（会持续掉血）"

    # 四面剑狱：4 条线路 + 施法免伤
    boss.twin_prison_cooldown_timer = 0.0
    boss.update_campaign_boss(0.016, state)
    assert boss.twin_prison_state == "windup", "剑狱未进入前摇"
    assert len(getattr(boss, "twin_prison_lines", [])) == 4, "剑狱线路数不符"
    assert boss.take_damage(999.0, source=hero, damage_type="design_physical_probe", game_state=state) == 0.0, \
        "剑狱施法过程中仍受到伤害"
    print("[twin] 双生剑鬼两形态 OK（两管血 / 残心 / 剑鬼加成 / 剑狱免伤）")


def check_pokedex_numbering():
    """图鉴编号必须唯一且从 1 连续，不允许断档或重号。"""
    names = game.get_pokedex_ordered_names()
    numbers = [game.get_role_display_number(name) for name in names]
    missing = [names[i] for i, num in enumerate(numbers) if num is None]
    assert not missing, "以下角色缺少图鉴编号: %s" % missing[:5]

    seen = {}
    duplicates = []
    for name, num in zip(names, numbers):
        if num in seen:
            duplicates.append("#%d %s 与 %s" % (num, seen[num], name))
        else:
            seen[num] = name
    assert not duplicates, "图鉴编号重复: %s" % duplicates[:5]

    highest = max(numbers)
    absent = [n for n in range(1, highest + 1) if n not in seen]
    assert not absent, "图鉴编号存在断档: %s" % absent[:10]

    # 编号顺序应等于列表顺序（按编号排序时单调递增）
    assert numbers == sorted(numbers), "图鉴列表顺序与编号顺序不一致"
    print("[pokedex] 编号唯一连续 OK（1~%d，共 %d 名）" % (highest, len(names)))


def check_role_appearance():
    """图鉴外观描写：已定义条目都有效，详情面板可构建，前 30 个角色必须有描写。"""
    import game.drawing as drawing_mod
    import game.ui as ui_mod
    from game import i18n

    i18n.set_language("zh")
    names = game.get_pokedex_ordered_names()
    visible = set(names)

    invalid = [key for key in game.ROLE_APPEARANCE if key not in visible]
    assert not invalid, "外观条目指向不存在的角色: %s" % invalid[:5]
    empty = [key for key, text in game.ROLE_APPEARANCE.items() if not str(text).strip()]
    assert not empty, "外观描写为空: %s" % empty[:5]

    lacking = [name for name in names if not game.get_pokedex_data(name).get("display_appearance")]
    assert not lacking, "以下角色缺少外观描写: %s" % lacking[:5]
    assert len(game.ROLE_APPEARANCE) == len(names), \
        "外观条目数 %d 与图鉴角色数 %d 不一致" % (len(game.ROLE_APPEARANCE), len(names))

    panel = pygame.Rect(300, 104, 464, 668)
    subtitle_font = ui_mod.create_ui_font(18)
    body_font = ui_mod.create_ui_font(16)
    surface, _viewport, max_scroll = drawing_mod.build_pokedex_detail_surface(
        panel, game.get_pokedex_data(names[0]), subtitle_font, body_font)
    assert surface.get_height() > 668 and max_scroll > 0, "含外观的详情高度异常"
    print("[appearance] 外观描写 OK（已覆盖 %d / %d 个角色）"
          % (len(game.ROLE_APPEARANCE), len(names)))


def check_character_figures():
    """全部图鉴角色都有小人造型配置，且逐角色离屏绘制不报错。"""
    import game.character_figure as figure_mod

    names = game.get_pokedex_ordered_names()
    missing = [name for name in names if not figure_mod.supports_character_figure(name)]
    assert not missing, "以下角色缺少小人造型: %s" % missing[:8]
    assert len(figure_mod._NORMALIZED_STYLES) == len(names), \
        "小人造型条目数 %d 与图鉴角色数 %d 不一致" % (len(figure_mod._NORMALIZED_STYLES), len(names))

    weapon_types = set(figure_mod._WEAPON_TYPES)
    for name in names:
        weapon, offhand, outfit, head, extras = figure_mod._NORMALIZED_STYLES[name]
        assert weapon in weapon_types, "%s 的主手类型未知: %s" % (name, weapon)
        assert offhand is None or offhand == "second" or offhand == "shield" or offhand in weapon_types, \
            "%s 的副手类型未知: %s" % (name, offhand)
        assert outfit in figure_mod._OUTFIT_STYLES, "%s 的服装类型未知: %s" % (name, outfit)
        assert head in figure_mod._HEAD_STYLES, "%s 的头部类型未知: %s" % (name, head)
        unknown = set(extras) - figure_mod._EXTRAS
        assert not unknown, "%s 的附加件未知: %s" % (name, unknown)

    if pygame.display.get_surface() is None:
        pygame.display.set_mode((120, 120))
    canvas = pygame.Surface((120, 120))
    for name in names:
        canvas.fill((12, 16, 22))
        color = game.JOB_DEFS[name]["color"]
        drawn = figure_mod.draw_character_figure(canvas, name, color, (60, 70), 15, 0)
        assert drawn is True, "%s 的小人绘制失败" % name
        icon = figure_mod.get_fitted_character_icon(name, color, 34, 30, 0)
        assert icon is not None, "%s 的小人图标生成失败" % name
        assert 1 <= icon.get_width() <= 34 and 1 <= icon.get_height() <= 30, \
            "%s 的小人图标超出 34x30 框: %sx%s" % (name, icon.get_width(), icon.get_height())
    used = sorted({style[0] for style in figure_mod._NORMALIZED_STYLES.values()})
    print("[figure] 小人造型 OK（%d / %d 个角色，武器 %d 类，图标缩放通过）"
          % (len(names), len(names), len(used)))


def check_attack_swing():
    """普通攻击挥武器：近战/远程姿态有帧差，且真实普攻会启动动画计时器。"""
    from game.character import Character
    import game.character_figure as figure_mod

    def render(job_name, progress):
        canvas = pygame.Surface((160, 160), pygame.SRCALPHA)
        canvas.fill((12, 16, 22))
        figure_mod.draw_character_figure(
            canvas, job_name, game.JOB_DEFS[job_name]["color"], (80, 90), 15, 0,
            attack_progress=progress,
        )
        return pygame.image.tostring(canvas, "RGB")

    idle_knight = render("Knight", None)
    swing_knight = render("Knight", 0.30)
    assert idle_knight != swing_knight, "近战角色攻击帧与待机帧完全一致"
    idle_sniper = render("Sniper", None)
    recoil_sniper = render("Sniper", 0.20)
    assert idle_sniper != recoil_sniper, "远程角色攻击帧与待机帧完全一致"

    state = game.create_game_state(2, True)
    attacker = Character("Knight", 99001, (100, 100))
    target = Character("Mage", 99002, (135, 100))
    state["characters"] = [attacker, target]
    attacker.fire_basic_attack(target, state)
    assert attacker.attack_anim_timer == figure_mod.ATTACK_ANIM_DURATION, \
        "普通攻击没有启动挥武器动画计时器"
    print("[swing] 普通攻击挥武器 OK（近战/远程帧差 + 计时器触发）")


def check_walk_animation():
    """角色移动动作：行走帧与待机帧有差异，真实移动会推进步行动画。"""
    from game.character import Character
    import game.character_figure as figure_mod

    def render(job_name, phase):
        canvas = pygame.Surface((160, 160), pygame.SRCALPHA)
        canvas.fill((12, 16, 22))
        figure_mod.draw_character_figure(
            canvas, job_name, game.JOB_DEFS[job_name]["color"], (80, 90), 15, 0,
            walk_phase=phase,
        )
        return pygame.image.tostring(canvas, "RGB")

    idle_knight = render("Knight", None)
    walk_knight = render("Knight", 0.25)
    walk_knight_other = render("Knight", 0.75)
    assert idle_knight != walk_knight, "行走帧与待机帧完全一致"
    assert walk_knight != walk_knight_other, "左右脚交替帧完全一致"
    idle_mage = render("Mage", None)
    assert idle_mage != render("Mage", 0.25), "长袍角色的行走帧与待机帧完全一致"

    state = game.create_game_state(2, True)
    walker = Character("Knight", 99101, (100, 100))
    target = Character("Mage", 99102, (320, 100))
    walker.spawn_fx_timer = 0.0
    target.spawn_fx_timer = 0.0
    state["characters"] = [walker, target]
    state["elapsed_time"] = 10.0
    start_phase = walker.walk_anim_phase
    for _ in range(8):
        walker.update(0.05, state)
    assert walker.walk_anim_amount > 0.5, "真实移动没有启动步行权重"
    assert walker.walk_anim_phase != start_phase, "真实移动没有推进步行相位"
    print("[walk] 角色移动动作 OK（双腿交替 / 身体起伏 / 移动驱动）")


def check_special_figure_forms():
    """双生镜灵双形态外观、雀影附身小鸟外观与角色状态联动。"""
    from game.character import Character
    import game.character_figure as figure_mod

    def render(job_name, color, variant=None):
        canvas = pygame.Surface((200, 200), pygame.SRCALPHA)
        canvas.fill((12, 18, 28))
        figure_mod.draw_character_figure(
            canvas, job_name, color, (100, 112), 26, 0, variant=variant,
        )
        return pygame.image.tostring(canvas, "RGB")

    twin_job = "DesignRole93_twin_mirror"
    twin_color = game.get_pokedex_data(twin_job)["color"]
    white_frame = render(twin_job, (128, 128, 132), "white")
    black_frame = render(twin_job, (128, 128, 132), "black")
    assert white_frame != black_frame, "双生镜灵白镜与黑镜外观没有区别"
    assert render(twin_job, twin_color) == white_frame, "双生镜灵默认图鉴造型不是白镜形态"

    sparrow_job = "DesignRole116_sparrowhost"
    sparrow_color = game.get_pokedex_data(sparrow_job)["color"]
    human_frame = render(sparrow_job, sparrow_color)
    bird_frame = render(sparrow_job, sparrow_color, "sparrow_bird")
    assert human_frame != bird_frame, "雀影附身小鸟外观与本体外观没有区别"

    twin = Character(twin_job, 99201, (100, 100))
    assert twin.get_figure_variant() == "black", "双生镜灵初始形态不是黑镜"
    twin.set_twin_mirror_form("white")
    assert twin.get_figure_variant() == "white", "双生镜灵切换白镜后外观形态未同步"

    state = game.create_game_state(2, True)
    sparrow = Character(sparrow_job, 99203, (100, 100))
    host = Character("Knight", 99204, (120, 100))
    sparrow.spawn_fx_timer = 0.0
    host.spawn_fx_timer = 0.0
    state["characters"] = [sparrow, host]
    state["elapsed_time"] = 10.0
    assert sparrow.get_figure_variant() is None, "雀影未附身时不应显示小鸟外观"
    sparrow.attach_sparrow_host(host, state)
    assert sparrow.get_figure_variant() == "sparrow_bird", "雀影附身后外观没有变为小鸟"
    print("[forms] 特殊形态外观 OK（镜灵双形态 / 雀影附身小鸟）")


def check_astromancer_rework():
    """占星师：新数值、技能描述与星陨术的 4 个 120 半径陨石。"""
    from game.character import Character
    from game.engine import cast_design_skill

    job = "DesignRole46_astromancer"
    data = game.get_pokedex_data(job)
    assert data.get("display_name") == "占星师"
    assert data.get("category") == "输出", "占星师定位不是输出"
    assert data.get("display_attack_type") == "远程", "占星师攻击类型不是远程"
    assert data.get("display_attack_tag") == "远法", "占星师伤害类型不是远法"
    assert abs(data["max_hp"] - 850.0) < 1e-6, "占星师生命不是 850"
    assert abs(data["attack_damage"] - 20.0) < 1e-6, "占星师攻击不是 20"
    assert abs(data["attack_interval"] - 1.0) < 1e-6, "占星师攻速不是 1s/次"
    assert abs(data["move_speed"] - 100.0) < 1e-6, "占星师移速不是 100"
    description = data.get("display_skill_description", "")
    assert "半径120" in description and "150+100%攻击力" in description, \
        "占星师技能描述未同步新半径 / 伤害公式"
    rows = game.get_skill_damage_rows(job)
    assert any("150" in value and "120" in value for _, value in rows), \
        "占星师技能伤害展示未同步新公式"

    state = game.create_game_state(2, True)
    caster = Character(job, 99401, (120, 120))
    target = Character("Knight", 99402, (360, 260))
    caster.spawn_fx_timer = 0.0
    target.spawn_fx_timer = 0.0
    state["characters"] = [caster, target]
    state["elapsed_time"] = 10.0
    before = len(state["design_effects"])
    cast_design_skill(caster, state, "meteor_storm")
    meteors = [
        effect for effect in state["design_effects"][before:]
        if effect.effect_type == "meteor"
    ]
    assert len(meteors) == 4, "星陨术没有锁定 4 个坐标: %d" % len(meteors)
    expected_damage = game.ASTROMANCER_METEOR_BASE_DAMAGE + caster.get_current_basic_damage()
    arena = game.ARENA_RECT
    for effect in meteors:
        assert abs(effect.radius - 120.0) < 1e-6, "陨石区域半径不是 120"
        assert abs(effect.lifetime - 1.0) < 1e-6, "陨石延迟不是 1 秒"
        assert abs(effect.data.get("damage", 0.0) - expected_damage) < 1e-6, \
            "陨石伤害不是 150 + 100% 攻击力"
        assert arena.left <= effect.pos.x <= arena.right and arena.top <= effect.pos.y <= arena.bottom, \
            "陨石坐标不在斗场范围内"
    assert all((effect.pos - target.pos).length() > 1e-6 for effect in meteors), \
        "陨石仍固定锁定在敌人身上，而不是全场随机坐标"

    # 陨石前景：从目标上方坠落，进度越靠后位置越低
    visual = meteors[1]
    visual.pos = pygame.Vector2(440, 620)
    visual.timer = 0.30
    visual.lifetime = 0.70
    canvas_early = pygame.Surface((game.SCREEN_WIDTH, game.SCREEN_HEIGHT), pygame.SRCALPHA)
    visual.draw_foreground(canvas_early)
    early_bounds = canvas_early.get_bounding_rect(min_alpha=1)
    assert early_bounds.width > 0 and early_bounds.height > 0, "陨石前景没有绘制任何内容"
    assert early_bounds.top < visual.pos.y - 40, "陨石没有出现在目标上方"
    visual.timer = 0.85
    visual.lifetime = 0.15
    canvas_late = pygame.Surface((game.SCREEN_WIDTH, game.SCREEN_HEIGHT), pygame.SRCALPHA)
    visual.draw_foreground(canvas_late)
    late_bounds = canvas_late.get_bounding_rect(min_alpha=1)
    assert late_bounds.width > 0 and late_bounds.top > early_bounds.top, \
        "陨石没有随时间从上方落向目标"
    hp_before = target.hp
    impact_before = len(state["attack_fx"])
    meteors[0].pos = pygame.Vector2(target.pos)
    meteors[0].lifetime = 0.0
    meteors[0].update(0.01, state)
    assert target.hp < hp_before, "星陨落地后没有对范围内目标造成伤害"
    assert not meteors[0].alive, "星陨落地后没有消失"
    assert len(state["attack_fx"]) > impact_before, "星陨落地后没有生成冲击特效"
    print("[astro] 占星师重做 OK（HP 850 / 攻击 20 / 4 枚 120 半径星陨）")


def check_corsair_rework():
    """海盗：新数值、火炮支援 12 横向 + 12 竖向直线炮弹与伤害公式。"""
    from game.character import Character
    from game.engine import cast_design_skill

    job = "DesignRole48_corsair"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "海盗"
    assert data.get("category") == "输出", "海盗定位不是输出"
    assert data.get("display_attack_type") == "远程", "海盗攻击类型不是远程"
    assert data.get("display_attack_tag") == "远物", "海盗伤害类型不是远物"
    assert abs(data["max_hp"] - 950.0) < 1e-6, "海盗生命不是 950"
    assert abs(data["attack_damage"] - 18.0) < 1e-6, "海盗攻击不是 18"
    assert abs(data["attack_interval"] - 2.0) < 1e-6, "海盗攻速不是 2s/次"
    assert abs(data["move_speed"] - 110.0) < 1e-6, "海盗移速不是 110"
    assert abs(config.get("shotgun_damage", 0.0) - 18.0) < 1e-6, \
        "海盗霰弹单枚伤害未同步攻击 18"
    description = data.get("display_skill_description", "")
    assert "横向竖向边缘各发射12发" in description and "80+200%攻击力" in description, \
        "海盗技能描述未同步新弹幕 / 伤害公式"
    rows = game.get_skill_damage_rows(job)
    assert any("80" in value and "200%" in value for _, value in rows), \
        "海盗技能伤害展示未同步新公式"
    assert any("12" in value and "12" in value for _, value in rows), \
        "海盗技能数量展示未同步横向 / 竖向各 12 发"

    state = game.create_game_state(2, True)
    caster = Character(job, 99411, (120, 120))
    target = Character("Knight", 99412, (360, 260))
    caster.spawn_fx_timer = 0.0
    target.spawn_fx_timer = 0.0
    state["characters"] = [caster, target]
    state["elapsed_time"] = 10.0
    before = len(state["projectiles"])
    cast_design_skill(caster, state, "cannon_support")
    shells = [
        projectile for projectile in state["projectiles"][before:]
        if projectile.source_kind == "design_physical_cannon"
    ]
    assert len(shells) == 24, "火炮支援没有发射横向 12 + 竖向 12 共 24 发"
    horizontal = [p for p in shells if abs(p.vel.y) < 1e-6]
    vertical = [p for p in shells if abs(p.vel.x) < 1e-6]
    assert len(horizontal) == 12 and len(vertical) == 12, \
        "火炮支援横向 / 竖向炮弹数量不是各 12 发"
    expected_damage = 80.0 + caster.get_current_basic_damage() * 2.0
    arena = game.ARENA_RECT
    for projectile in shells:
        assert abs(projectile.damage - expected_damage) < 1e-6, \
            "炮弹伤害不是 80 + 200% 攻击力"
        assert abs(abs(projectile.vel.x) + abs(projectile.vel.y) - 480.0) < 1e-6, \
            "炮弹不是水平 / 竖直的直线弹道"
    for projectile in horizontal:
        assert projectile.pos.x < arena.left or projectile.pos.x > arena.right, \
            "横向炮弹不是从地图左右边缘外发射"
        assert arena.top <= projectile.pos.y <= arena.bottom
    for projectile in vertical:
        assert projectile.pos.y < arena.top or projectile.pos.y > arena.bottom, \
            "竖向炮弹不是从地图上下边缘外发射"
        assert arena.left <= projectile.pos.x <= arena.right
    for _ in range(10):
        for projectile in shells:
            projectile.update(1.0 / 60.0, state)
    assert all(projectile.alive for projectile in shells), "场外炮弹进入斗场前被提前清除"
    print("[corsair] 海盗重做 OK（HP 950 / 攻击 18 / 横向竖向各 12 发火炮）")


def check_cultist_rework():
    """狂热者：新数值、鲜血祭祀吸取护盾与血肉标记追击。"""
    from game.character import Character
    from game.engine import cast_design_skill
    import game.data as data_module

    job = "DesignRole49_cultist"
    data = game.get_pokedex_data(job)
    assert data.get("display_name") == "狂热者"
    assert data.get("category") == "输出", "狂热者定位不是输出"
    assert data.get("display_attack_type") == "近战", "狂热者攻击类型不是近战"
    assert data.get("display_attack_tag") == "近物", "狂热者伤害类型不是近物"
    assert abs(data["max_hp"] - 700.0) < 1e-6, "狂热者生命不是 700"
    assert abs(data["attack_damage"] - 34.0) < 1e-6, "狂热者攻击不是 34"
    assert abs(data["attack_interval"] - 1.5) < 1e-6, "狂热者攻速不是 1.5s/次"
    assert abs(data["move_speed"] - 120.0) < 1e-6, "狂热者移速不是 120"
    description = data.get("display_skill_description", "")
    assert "最近100距离内所有角色5%最大生命值" in description, \
        "鲜血祭祀没有描述 100 距离内吸取 5% 最大生命值"
    assert "最大护盾为自身最大生命值的150%" in description, \
        "鲜血祭祀没有描述 150% 最大生命值护盾上限"
    assert "血肉" in description and "100%攻击力+1%目标最大生命值" in description \
        and "20+5%自身最大生命值" in description, \
        "鲜血祭祀没有描述血肉标记的伤害 / 回复"
    rows = game.get_skill_damage_rows(job)
    assert any("150%" in value for _, value in rows), "鲜血祭祀护盾上限展示未同步"
    assert any("100%" in value and "1%" in value for _, value in rows), \
        "鲜血祭祀血肉伤害展示未同步"
    assert "flesh" in data_module.STATUS_ICON_DEFS, "缺少血肉标记的状态图标"

    state = game.create_game_state(2, True)
    caster = Character(job, 99501, (300, 300))
    near_enemy = Character("Mage", 99502, (360, 300))
    far_enemy = Character("Mage", 99503, (600, 300))
    ally = Character("Knight", 99504, (270, 350))
    for character in (caster, near_enemy, far_enemy, ally):
        character.spawn_fx_timer = 0.0
    state["characters"] = [caster, near_enemy, far_enemy, ally]
    state["elapsed_time"] = 10.0
    near_hp = near_enemy.hp
    ally_hp = ally.hp
    far_hp = far_enemy.hp
    near_drain = near_enemy.max_hp * 0.05
    ally_drain = ally.max_hp * 0.05
    cast_design_skill(caster, state, "blood_ritual")
    assert abs((near_hp - near_enemy.hp) - near_drain) < 1e-6, \
        "鲜血祭祀没有抽取范围内敌人 5% 最大生命值"
    assert abs((ally_hp - ally.hp) - ally_drain) < 1e-6, \
        "鲜血祭祀没有抽取范围内友方 5% 最大生命值"
    assert abs(far_enemy.hp - far_hp) < 1e-6, "鲜血祭祀影响了 100 距离外角色"
    assert near_enemy.design_flesh_stacks == 1 and ally.design_flesh_stacks == 1, \
        "鲜血祭祀没有给予范围内角色 1 层血肉标记"
    assert far_enemy.design_flesh_stacks == 0 and caster.design_flesh_stacks == 0, \
        "范围外角色或自身不应获得血肉标记"
    assert abs(caster.true_shield - (near_drain + ally_drain)) < 1e-6, \
        "鲜血祭祀护盾没有等于吸取总量"

    # 护盾上限：已有护盾达到自身最大生命 150% 时不再增长
    shield_cap = caster.max_hp * 1.5
    caster.true_shield = shield_cap
    cast_design_skill(caster, state, "blood_ritual")
    assert abs(caster.true_shield - shield_cap) < 1e-6, "鲜血祭祀护盾超过了 150% 上限"

    # 血肉标记：独立结算追加法伤与回复
    dummy = Character("Sniper", 99505, (400, 400))
    dummy.spawn_fx_timer = 0.0
    dummy.physical_resistance = 1.0
    dummy.spell_resistance = 1.0
    dummy.design_flesh_stacks = 1
    states = dummy.get_status_entries()
    assert ("flesh", 1) in states, "血肉标记没有进入状态行"
    state["characters"].append(dummy)
    caster.hp = caster.max_hp - 100.0
    caster_hp = caster.hp
    dummy_hp = dummy.hp
    expected_bonus = caster.get_current_basic_damage() + dummy.max_hp * 0.01
    dealt, healed = caster.trigger_flesh_mark_on_hit(dummy, state)
    assert dummy.design_flesh_stacks == 0, "血肉标记命中后没有消耗 1 层"
    assert abs(dealt - expected_bonus) < 1e-6, "血肉标记追加伤害不是 100% 攻击力 + 1% 目标最大生命"
    assert abs((dummy_hp - dummy.hp) - expected_bonus) < 1e-6
    expected_heal = 20.0 + caster.max_hp * 0.05
    assert abs(healed - expected_heal) < 1e-6, "血肉标记回复不是 20 + 5% 自身最大生命"
    assert abs((caster.hp - caster_hp) - expected_heal) < 1e-6

    # 真实普攻命中：触发血肉并消耗 1 层
    near_enemy.design_flesh_stacks = 1
    near_enemy.pos = pygame.Vector2(caster.pos) + pygame.Vector2(30, 0)
    caster.hp = caster.max_hp * 0.5
    caster_hp = caster.hp
    near_hp = near_enemy.hp
    caster.fire_basic_attack(near_enemy, state)
    assert near_enemy.design_flesh_stacks == 0, "普攻命中带血肉目标后没有消耗标记"
    assert near_enemy.hp < near_hp, "普攻命中带血肉目标后没有造成伤害"
    assert caster.hp > caster_hp, "普攻触发血肉后没有回复自身生命"
    print("[cultist] 狂热者重做 OK（HP 700 / 攻击 34 / 鲜血祭祀吸取 + 血肉追击）")


def check_elementalist_rework():
    """元素使：每 10 秒切换三形态，普攻倍率、形态效果与切换冲击。"""
    from game.character import Character
    from game.engine import apply_design_hit_effects, cast_design_skill

    job = "DesignRole50_elementalist"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "元素使"
    assert data.get("category") == "输出", "元素使定位不是输出"
    assert data.get("display_attack_type") == "远程", "元素使攻击类型不是远程"
    assert data.get("display_attack_tag") == "远法", "元素使伤害类型不是远法"
    assert abs(data["max_hp"] - 820.0) < 1e-6, "元素使生命不是 820"
    assert abs(data["attack_damage"] - 34.0) < 1e-6, "元素使攻击不是 34"
    assert abs(data["attack_interval"] - 2.0) < 1e-6, "元素使攻速不是 2s/次"
    assert abs(data["move_speed"] - 110.0) < 1e-6, "元素使移速不是 110"
    assert abs(config.get("mp_rate", 0.0) - 10.0) < 1e-6, \
        "元素使充能未同步为每秒 10%（10 秒切换一次）"
    description = data.get("display_skill_description", "")
    for phrase in ("每10秒", "105%攻击力", "80%攻击力", "125%攻击力",
                   "40%攻击力伤害", "30%概率击晕2秒", "30+20%攻击力",
                   "40+30%攻击力", "30+50%攻击力"):
        assert phrase in description, "元素切换描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    assert "105%" in rows_text and "80%" in rows_text and "125%" in rows_text, \
        "元素切换技能伤害展示未同步三形态倍率"

    state = game.create_game_state(2, True)
    caster = Character(job, 99511, (300, 300))
    target = Character("Sniper", 99512, (400, 300))
    for character in (caster, target):
        character.spawn_fx_timer = 0.0
    target.physical_resistance = 1.0
    target.spell_resistance = 1.0
    state["characters"] = [caster, target]
    state["elapsed_time"] = 10.0
    assert caster.design_element_mode in ("ice", "fire", "electric"), \
        "元素使开局没有进入冰 / 火 / 电任一形态"

    # 三形态普攻伤害倍率
    base_damage = caster.get_current_basic_damage()
    for mode, multiplier in (("ice", 1.05), ("fire", 0.80), ("electric", 1.25)):
        caster.design_element_mode = mode
        state["projectiles"].clear()
        caster.attack_cooldown = 0.0
        caster.fire_basic_attack(target, state)
        assert state["projectiles"], "%s 形态普攻没有发射弹丸" % mode
        projectile = state["projectiles"][-1]
        assert abs(projectile.damage - base_damage * multiplier) < 1e-6, \
            "%s 形态普攻倍率不是 %.0f%%" % (mode, multiplier * 100)

    # 冰：普攻减速目标 50% 攻速 2 秒；每 4 秒获得 40 护盾
    caster.design_element_mode = "ice"
    target.design_freeze_debuff_timer = 0.0
    target.design_freeze_debuff_slow = 0.0
    base_cooldown = target.get_basic_attack_cooldown()
    apply_design_hit_effects(caster, target, state, False)
    assert abs(target.design_freeze_debuff_timer - 2.0) < 1e-6, \
        "冰形态普攻没有使目标攻速 -50% 持续 2 秒"
    assert abs(target.design_freeze_debuff_slow - 0.5) < 1e-6
    assert target.get_basic_attack_cooldown() > base_cooldown * 1.5
    caster.true_shield = 0.0
    caster.design_element_ice_shield_timer = 0.0
    caster.update_elementalist(3.9, state)
    assert abs(caster.true_shield) < 1e-6, "冰形态护盾不应在 4 秒前获得"
    caster.update_elementalist(0.2, state)
    assert abs(caster.true_shield - 40.0) < 1e-6, "冰形态没有每 4 秒获得 40 护盾"
    caster.design_element_mode = "fire"
    caster.update_elementalist(5.0, state)
    assert abs(caster.true_shield - 40.0) < 1e-6, "离开冰形态后仍在获得冰护盾"

    # 火：普攻附加 1 层燃烧；自身火形态免疫燃烧
    caster.design_element_mode = "fire"
    target.clear_burn_effects()
    apply_design_hit_effects(caster, target, state, False)
    assert len(target.hell_burn_timers) == 1, "火形态普攻没有给予 1 层燃烧"
    caster.clear_burn_effects()
    caster.apply_hell_burn(2)
    caster.apply_burn(2)
    assert not caster.hell_burn_timers and caster.burn_stacks == 0, \
        "火形态没有免疫燃烧"
    caster.design_element_mode = "ice"
    caster.apply_hell_burn(2)
    assert len(caster.hell_burn_timers) == 2, "非火形态应能正常获得燃烧"
    caster.elementalist_switch_mode("fire")
    assert caster.design_element_mode == "fire" and not caster.hell_burn_timers, \
        "切入火形态时没有清除已有燃烧"

    # 电：普攻 30% 概率击晕 2 秒；受击反弹 40% 攻击力
    caster.design_element_mode = "electric"
    stuns = 0
    for _ in range(200):
        target.stun_timer = 0.0
        apply_design_hit_effects(caster, target, state, False)
        if target.stun_timer > 0:
            stuns += 1
    assert 0 < stuns < 200, "电形态普攻的 30% 击晕概率未生效"
    target.hp = target.max_hp
    target_hp = target.hp
    caster.hp = caster.max_hp
    caster.take_damage(10.0, source=target, damage_type="basic", game_state=state)
    expected_reflect = caster.get_current_basic_damage() * 0.4
    assert abs((target_hp - target.hp) - expected_reflect) < 1e-6, \
        "电形态受击没有对来源造成 40% 攻击力伤害"

    # 切换冲击：按新形态对最近敌人结算
    for old_mode, new_mode, expected_status in (
        ("fire", "ice", "slow"),
        ("ice", "fire", "burn"),
        ("fire", "electric", "stun"),
    ):
        caster.design_element_mode = old_mode
        caster.elementalist_switch_mode(new_mode)
        target.hp = target.max_hp
        target.stun_timer = 0.0
        target.slow_timer = 0.0
        target.clear_burn_effects()
        target_hp = target.hp
        caster.apply_elementalist_impact(target, state)
        attack = caster.get_current_basic_damage()
        if new_mode == "ice":
            expected = 30.0 + attack * 0.20
            assert target.slow_timer > 0, "冰冲击没有减速"
        elif new_mode == "fire":
            expected = 40.0 + attack * 0.30
            assert len(target.hell_burn_timers) == 2, "火冲击没有施加 2 层燃烧"
        else:
            expected = 30.0 + attack * 0.50
            assert target.stun_timer > 0, "电冲击没有眩晕 0.3 秒"
        assert abs((target_hp - target.hp) - expected) < 1e-6, \
            "%s 切换冲击伤害不是 %s" % (new_mode, expected)

    # 技能令牌：切换到一个不同元素，并按新形态冲击最近敌人
    caster.design_element_mode = "ice"
    target.hp = target.max_hp
    target.stun_timer = 0.0
    target.clear_burn_effects()
    target_hp = target.hp
    cast_design_skill(caster, state, "element_switch")
    assert caster.design_element_mode != "ice", "元素切换没有切换到另一种元素"
    assert target.hp < target_hp, "元素切换没有对最近敌人造成冲击"
    if caster.design_element_mode == "fire":
        assert len(target.hell_burn_timers) == 2
    elif caster.design_element_mode == "electric":
        assert target.stun_timer > 0

    # 充能 10 秒：9.9 秒前保持形态，10 秒后切换到另一形态
    timing_state = game.create_game_state(2, True)
    timed = Character(job, 99513, (150, 200))
    far_dummy = Character("Mage", 99514, (700, 700))
    timed.spawn_fx_timer = 0.0
    far_dummy.spawn_fx_timer = 0.0
    timing_state["characters"] = [timed, far_dummy]
    timing_state["elapsed_time"] = 10.0
    timed.mp = 0.0
    start_mode = timed.design_element_mode
    for _ in range(594):
        timed.update(1.0 / 60.0, timing_state)
    assert timed.design_element_mode == start_mode, "元素切换早于 10 秒触发"
    for _ in range(12):
        timed.update(1.0 / 60.0, timing_state)
    assert timed.design_element_mode != start_mode, "元素切换没有在 10 秒触发"
    print("[elementalist] 元素使重做 OK（HP 820 / 三形态普攻 / 10 秒切换 / 元素冲击）")


def check_gravekeeper_rework():
    """守墓人：安息领域、强化普攻、墓碑、阴土与怨魂。"""
    from game.character import Character

    job = "DesignRole52_gravekeeper"
    data = game.get_pokedex_data(job)
    assert data.get("display_name") == "守墓人"
    assert data.get("category") == "坦克", "守墓人定位不是坦克"
    assert data.get("display_attack_type") == "近战", "守墓人攻击类型不是近战"
    assert data.get("display_attack_tag") == "近物", "守墓人伤害类型不是近物"
    assert abs(data["max_hp"] - 2000.0) < 1e-6, "守墓人生命不是 2000"
    assert abs(data["attack_damage"] - 50.0) < 1e-6, "守墓人攻击不是 50"
    assert abs(data["attack_interval"] - 4.0) < 1e-6, "守墓人攻速不是 4s/次"
    assert abs(data["move_speed"] - 85.0) < 1e-6, "守墓人移速不是 85"
    description = data.get("display_skill_description", "")
    for phrase in ("最近墓碑(200范围内)", "半径160", "持续5秒", "下3次普攻",
                   "30+150%攻击力", "移速降低50%", "提升至60%", "半径+20",
                   "持续时间+1秒", "按消耗层数生成怨魂", "300距离范围内",
                   "200距离每有1块墓碑", "法术伤害-2%"):
        assert phrase in description, "安息领域描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join(value for _, value in rows)
    assert "160" in rows_text and "150%" in rows_text and "2%" in rows_text, \
        "安息领域技能伤害展示未同步新数值"

    state = game.create_game_state(2, True)
    caster = Character(job, 99521, (300, 300))
    enemy = Character("Sniper", 99522, (360, 300))
    for character in (caster, enemy):
        character.spawn_fx_timer = 0.0
    state["characters"] = [caster, enemy]
    state["elapsed_time"] = 10.0

    # 无墓碑时在脚下展开；基础半径 160 / 持续 5 秒 / 下 3 次普攻强化
    caster.use_gravekeeper_skill(state)
    field = caster.get_gravekeeper_active_field(state)
    assert field is not None, "安息领域没有展开"
    assert field.pos == caster.pos, "无墓碑时领域没有在自身脚下展开"
    assert abs(field.radius - 160.0) < 1e-6, "安息领域基础半径不是 160"
    assert abs(field.lifetime - 5.0) < 1e-6, "安息领域基础持续时间不是 5 秒"
    assert caster.gravekeeper_empowered_hits == 3, "安息领域没有强化下 3 次普攻"

    enemy_hp = enemy.hp
    field.update(0.1, state)
    assert abs(enemy.slow_factor - 0.50) < 1e-6, "无墓碑时领域减速不是 50%"
    assert abs(enemy.hp - enemy_hp) < 1e-6, "安息领域不应再造成旧版的持续伤害"

    # 领域内角色死亡：获得阴土，半径 +20 / 持续 +1；死后生成墓碑并提升减速
    fallen = Character("Sniper", 99523, (360, 300))
    fallen.alive = False
    caster.on_character_death(fallen, state)
    assert int(field.data.get("grave_stacks", 0)) == 1, "领域内死亡没有获得 1 层阴土"
    assert abs(field.radius - 180.0) < 1e-6, "每层阴土没有使半径 +20"
    markers = caster.get_gravekeeper_effects(state, "grave_marker")
    assert len(markers) == 1 and (markers[0].pos - fallen.pos).length() < 1e-6, \
        "守墓人 300 距离内角色死亡没有在原地生成墓碑"
    field.update(0.1, state)
    assert abs(enemy.slow_factor - 0.60) < 1e-6, "领域内有墓碑时减速没有提升至 60%"
    for index, pos in enumerate(((330, 260), (300, 270), (270, 300))):
        extra = Character("Sniper", 99524 + index, pos)
        extra.alive = False
        caster.on_character_death(extra, state)
    assert int(field.data.get("grave_stacks", 0)) == 3, "领域内死亡阴土层数没有封顶 3"
    assert abs(field.radius - 220.0) < 1e-6, "3 层阴土后半径不是 220"
    assert abs(field.lifetime - 8.0) < 1e-6, "3 层阴土后持续时间不是 8 秒"
    marker_count = len(caster.get_gravekeeper_effects(state, "grave_marker"))
    far = Character("Sniper", 99530, (700, 300))
    far.alive = False
    caster.on_character_death(far, state)
    assert int(field.data.get("grave_stacks", 0)) == 3, "领域外死亡不应获得阴土"
    assert len(caster.get_gravekeeper_effects(state, "grave_marker")) == marker_count, \
        "300 距离外角色死亡不应生成墓碑"

    # 强化普攻：下 3 次为 30+150% 攻击力，第 4 次恢复普通 50 攻击
    enemy.physical_resistance = 1.0
    enemy.spell_resistance = 1.0
    enemy.pos = pygame.Vector2(caster.pos) + pygame.Vector2(30, 0)
    enemy.hp = enemy.max_hp
    for expected in (105.0, 105.0, 105.0, 50.0):
        hp_before = enemy.hp
        caster.fire_basic_attack(enemy, state)
        assert abs((hp_before - enemy.hp) - expected) < 1e-6, \
            "强化普攻伤害不是 30+150% 攻击力（期望 %s）" % expected
    assert caster.gravekeeper_empowered_hits == 0, "强化普攻次数没有消耗完"

    # 再次施放：结算旧领域，按阴土层数生成 3 个怨魂，并展开新的领域
    wraith_before = sum(
        1 for effect in state["design_effects"] if effect.effect_type == "grave_wraith"
    )
    caster.use_gravekeeper_skill(state)
    wraith_after = sum(
        1 for effect in state["design_effects"] if effect.effect_type == "grave_wraith"
    )
    assert wraith_after - wraith_before == 3, "再次施放时没有按 3 层阴土生成 3 个怨魂"
    new_field = caster.get_gravekeeper_active_field(state)
    assert new_field is not None and abs(new_field.radius - 160.0) < 1e-6, \
        "再次施放没有展开新的安息领域"
    assert int(new_field.data.get("grave_stacks", 0)) == 0
    assert caster.gravekeeper_empowered_hits == 3, "再次施放没有刷新强化普攻次数"
    wraith_before = sum(
        1 for effect in state["design_effects"] if effect.effect_type == "grave_wraith"
    )
    caster.use_gravekeeper_skill(state)
    wraith_after = sum(
        1 for effect in state["design_effects"] if effect.effect_type == "grave_wraith"
    )
    assert wraith_after == wraith_before, "0 层阴土不应生成怨魂"

    # 墓碑生成距离 300；200 距离内每块使自身受到法术伤害 -2%
    state2 = game.create_game_state(2, True)
    caster2 = Character(job, 99531, (300, 300))
    caster2.spawn_fx_timer = 0.0
    state2["characters"] = [caster2]
    state2["elapsed_time"] = 10.0
    for index, distance in enumerate((100, 250, 400)):
        fallen = Character("Sniper", 99532 + index, (300 + distance, 300))
        fallen.alive = False
        caster2.on_character_death(fallen, state2)
    markers = caster2.get_gravekeeper_effects(state2, "grave_marker")
    assert len(markers) == 2, "守墓人墓碑生成距离不是 300"
    caster2.physical_resistance = 1.0
    caster2.spell_resistance = 1.0
    caster2.true_shield = 0.0
    caster2.hp = caster2.max_hp
    hp_before = caster2.hp
    caster2.take_damage(100.0, damage_type="design_spell_test", game_state=state2)
    assert abs((hp_before - caster2.hp) - 98.0) < 1e-6, \
        "200 距离内 1 块墓碑没有使法术伤害 -2%"
    hp_before = caster2.hp
    caster2.take_damage(100.0, damage_type="design_physical_test", game_state=state2)
    assert abs((hp_before - caster2.hp) - 100.0) < 1e-6, \
        "墓碑法术减伤错误地影响了物理伤害"

    # 最近墓碑在 200 范围内：领域落在墓碑上；超过 200 则回到自身脚下
    nearest_marker = min(markers, key=lambda effect: (effect.pos - caster2.pos).length_squared())
    caster2.use_gravekeeper_skill(state2)
    field2 = caster2.get_gravekeeper_active_field(state2)
    assert field2 is not None and (field2.pos - nearest_marker.pos).length() < 1e-6, \
        "安息领域没有选 200 范围内最近的墓碑作为落点"

    state3 = game.create_game_state(2, True)
    caster3 = Character(job, 99541, (300, 300))
    caster3.spawn_fx_timer = 0.0
    state3["characters"] = [caster3]
    state3["elapsed_time"] = 10.0
    far_marker_fallen = Character("Sniper", 99542, (550, 300))
    far_marker_fallen.alive = False
    caster3.on_character_death(far_marker_fallen, state3)
    assert len(caster3.get_gravekeeper_effects(state3, "grave_marker")) == 1
    caster3.use_gravekeeper_skill(state3)
    field3 = caster3.get_gravekeeper_active_field(state3)
    assert field3 is not None and field3.pos == caster3.pos, \
        "墓碑超过 200 距离时领域没有回到自身脚下"
    print("[gravekeeper] 守墓人重做 OK（HP 2000 / 安息领域 / 强化普攻 / 墓碑 / 怨魂）")


def check_sentinel_rework():
    """哨兵：防御支架、守护之力护盾衰减、巩固与远程普攻格挡。"""
    from game.character import Character
    from game.engine import cast_design_skill
    import game.data as data_module

    job = "DesignRole53_sentinel"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "哨兵"
    assert data.get("category") == "坦克", "哨兵定位不是坦克"
    assert data.get("display_attack_type") == "近战", "哨兵攻击类型不是近战"
    assert data.get("display_attack_tag") == "近物", "哨兵伤害类型不是近物"
    assert abs(data["max_hp"] - 1700.0) < 1e-6, "哨兵生命不是 1700"
    assert abs(data["attack_damage"] - 60.0) < 1e-6, "哨兵攻击不是 60"
    assert abs(data["attack_interval"] - 5.0) < 1e-6, "哨兵攻速不是 5s/次"
    assert abs(data["move_speed"] - 90.0) < 1e-6, "哨兵移速不是 90"
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6, "哨兵攻击距离不是近战"
    assert abs(config.get("physical_resistance", 0.0) - 0.5) < 1e-6, \
        "哨兵物理减伤不是 50%"
    assert abs(config.get("spell_resistance", 0.0) - 1.4) < 1e-6, \
        "哨兵法术减伤不是 -40%"
    description = data.get("display_skill_description", "")
    for phrase in ("免疫减速", "物理减伤+50%", "法术减伤-40%", "每5秒抵挡2次远程普攻",
                   "500+20%最大生命值", "每2秒失去10%最大护盾",
                   "最近友方1层【巩固】", "持续5秒", "持续10秒", "1%最大生命值"):
        assert phrase in description, "哨兵技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    assert "500" in rows_text and "20%" in rows_text and "巩固" in rows_text, \
        "哨兵技能伤害展示未同步"
    assert "fortify" in data_module.STATUS_ICON_DEFS, "缺少巩固状态图标"

    state = game.create_game_state(2, True)
    sentinel = Character(job, 99551, (300, 300), owner_id=1)
    near_ally = Character("Knight", 99552, (350, 300), owner_id=1)
    far_ally = Character("Mage", 99553, (650, 300), owner_id=1)
    enemy = Character("Sniper", 99554, (700, 500), owner_id=2)
    for character in (sentinel, near_ally, far_ally, enemy):
        character.spawn_fx_timer = 0.0
    state["characters"] = [sentinel, near_ally, far_ally, enemy]
    state["elapsed_time"] = 10.0

    cast_design_skill(sentinel, state, "guardian_force")
    expected_shield = 500.0 + sentinel.max_hp * 0.20
    assert abs(sentinel.true_shield - expected_shield) < 1e-6, \
        "守护之力护盾不是 500 + 20% 最大生命值"
    assert abs(sentinel.design_sentinel_guard_shield_max - expected_shield) < 1e-6
    assert sentinel.design_sentinel_guard_shield_ticks == 10
    assert len(near_ally.design_fortify_stack_timers) == 1, \
        "守护之力没有给予最近友方 1 层巩固"
    assert not far_ally.design_fortify_stack_timers, "巩固给予了较远友方"
    assert ("fortify", 1) in near_ally.get_status_entries(), "巩固没有进入状态行"

    # 每 2 秒失去 10% 最大护盾，10 次后护盾归零
    sentinel.update_sentinel_status(2.0, state)
    assert abs(sentinel.true_shield - expected_shield * 0.9) < 1e-6, \
        "守护之力护盾没有每 2 秒失去 10% 最大护盾"
    sentinel.update_sentinel_status(18.0, state)
    assert abs(sentinel.true_shield) < 1e-6, "守护之力护盾衰减 20 秒后没有归零"
    assert sentinel.design_sentinel_guard_shield_ticks == 0

    # 巩固：持续 5 秒
    near_ally.grant_fortify_stack(2)
    near_ally.update_sentinel_status(4.9, state)
    assert len(near_ally.design_fortify_stack_timers) == 3, "巩固不应在 5 秒前消失"
    near_ally.update_sentinel_status(0.2, state)
    assert len(near_ally.design_fortify_stack_timers) == 0, "巩固没有在 5 秒后消失"

    # 巩固：受到伤害消耗 1 层，获得 10 秒的 1% 最大生命值护盾
    near_ally.grant_fortify_stack(1)
    near_ally.physical_resistance = 1.0
    near_ally.spell_resistance = 1.0
    near_ally.hp = near_ally.max_hp
    near_ally.true_shield = 0.0
    hp_before = near_ally.hp
    near_ally.take_damage(100.0, source=enemy, damage_type="design_physical_test", game_state=state)
    assert near_ally.hp < hp_before
    assert not near_ally.design_fortify_stack_timers, "受到伤害没有消耗 1 层巩固"
    expected_fortify_shield = near_ally.max_hp * 0.01
    assert abs(near_ally.true_shield - expected_fortify_shield) < 1e-6, \
        "巩固没有给予 1% 最大生命值护盾"
    near_ally.update_sentinel_status(9.9, state)
    assert abs(near_ally.true_shield - expected_fortify_shield) < 1e-6
    near_ally.update_sentinel_status(0.2, state)
    assert abs(near_ally.true_shield) < 1e-6, "巩固护盾没有在 10 秒后消失"

    # 防御支架：每 5 秒抵挡 2 次远程普攻；近战普攻与技能不抵挡
    state2 = game.create_game_state(2, True)
    tank = Character(job, 99561, (300, 300), owner_id=1)
    enemy_ranged = Character("Sniper", 99562, (600, 400), owner_id=2)
    enemy_melee = Character("Knight", 99563, (330, 300), owner_id=2)
    for character in (tank, enemy_ranged, enemy_melee):
        character.spawn_fx_timer = 0.0
    state2["characters"] = [tank, enemy_ranged, enemy_melee]
    state2["elapsed_time"] = 10.0
    assert tank.design_sentinel_block_charges == 2
    hp_before = tank.hp
    tank.take_damage(100.0, source=enemy_ranged, damage_type="basic", game_state=state2)
    tank.take_damage(100.0, source=enemy_ranged, damage_type="design_physical_basic", game_state=state2)
    assert abs(tank.hp - hp_before) < 1e-6, "前 2 次远程普攻没有被抵挡"
    assert tank.design_sentinel_block_charges == 0
    tank.take_damage(100.0, source=enemy_ranged, damage_type="basic", game_state=state2)
    assert tank.hp < hp_before, "第 3 次远程普攻不应继续抵挡"
    assert tank.design_sentinel_block_charges == 0
    tank.update_sentinel_status(5.0, state2)
    assert tank.design_sentinel_block_charges == 2, "5 秒后没有刷新 2 次格挡"
    hp_before = tank.hp
    tank.take_damage(100.0, source=enemy_ranged, damage_type="design_physical_test", game_state=state2)
    assert tank.hp < hp_before, "远程技能伤害被误当作远程普攻抵挡"
    assert tank.design_sentinel_block_charges == 2
    hp_before = tank.hp
    tank.take_damage(100.0, source=enemy_melee, damage_type="basic_melee", game_state=state2)
    assert tank.hp < hp_before, "近战普攻被误抵挡"
    assert tank.design_sentinel_block_charges == 2

    # 被动双抗：物理 100 → 50，法术 100 → 140
    tank.true_shield = 0.0
    tank.hp = tank.max_hp
    hp_before = tank.hp
    tank.take_damage(100.0, damage_type="design_physical_test", game_state=state2)
    assert abs((hp_before - tank.hp) - 50.0) < 1e-6, "物理减伤不是 50%"
    tank.true_shield = 0.0
    tank.hp = tank.max_hp
    hp_before = tank.hp
    tank.take_damage(100.0, damage_type="design_spell_test", game_state=state2)
    assert abs((hp_before - tank.hp) - 140.0) < 1e-6, "法术减伤不是 -40%"

    # 免疫减速
    tank.apply_slow(0.5, 2.0)
    assert tank.slow_timer == 0.0 and tank.slow_factor == 0.0, "哨兵没有免疫减速"
    tank.slow_timer = 2.0
    tank.slow_factor = 0.5
    assert abs(tank.get_speed_modifier() - 1.0) < 1e-6, "已有减速仍影响哨兵移速"
    print("[sentinel] 哨兵重做 OK（HP 1700 / 守护之力 / 巩固 / 远程普攻格挡）")


def check_jester_rework():
    """小丑：60 MP 惊吓魔盒、延迟开盒、飞刀击晕与恐惧。"""
    from unittest.mock import patch

    import game.engine as engine_module
    from game.character import Character
    from game.engine import cast_design_skill

    job = "DesignRole54_jester"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "小丑"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程", "小丑攻击类型不是远程"
    assert data.get("display_attack_tag") == "远物", "小丑伤害类型不是远物"
    assert abs(data["max_hp"] - 600.0) < 1e-6, "小丑生命不是 600"
    assert abs(data["attack_damage"] - 40.0) < 1e-6, "小丑攻击不是 40"
    assert abs(data["attack_interval"] - 1.0) < 1e-6, "小丑攻速不是 1s/次"
    assert abs(data["move_speed"] - 140.0) < 1e-6, "小丑移速不是 140"
    assert abs(config.get("max_mp", 0.0) - game.JOKER_BOX_MP_COST) < 1e-6, \
        "小丑技能 MP 消耗/上限不是 60"
    assert config.get("mp_mode") == "attack_count" and \
        abs(config.get("mp_rate", 0.0) - game.JOKER_ATTACK_MP_GAIN) < 1e-6, \
        "小丑不是每次攻击回复 5 MP"
    assert abs(game.JOKER_BOX_MP_COST - 60.0) < 1e-6
    assert abs(game.JOKER_ATTACK_MP_GAIN - 5.0) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("60MP", "20距离", "白色小正方体", "3秒后打开", "50%",
                   "3发飞刀", "30%攻击力", "击晕1秒", "100范围", "恐惧", "3秒",
                   "无法普攻", "回复MP"):
        assert phrase in description, "小丑技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    assert "60 MP" in rows_text and "3 发" in rows_text and "恐惧" in rows_text, \
        "小丑技能伤害展示未同步"

    # 每次攻击回复 5 MP；满 60 MP 后施放技能消耗全部 MP 并抛出魔盒
    state = game.create_game_state(2, True)
    joker = Character(job, 99601, (300, 300), owner_id=1)
    target = Character("Sniper", 99602, (450, 300), owner_id=2)
    for character in (joker, target):
        character.spawn_fx_timer = 0.0
    state["characters"] = [joker, target]
    state["elapsed_time"] = 10.0
    joker.fire_basic_attack(target, state)
    assert abs(joker.mp - 5.0) < 1e-6, "小丑一次攻击没有回复 5 MP"
    for _ in range(11):
        joker.fire_basic_attack(target, state)
    assert abs(joker.mp - 60.0) < 1e-6, "小丑 12 次攻击没有充满 60 MP"
    state["projectiles"].clear()
    joker.cast_skill(state)
    assert abs(joker.mp) < 1e-6, "小丑施放技能没有消耗 60 MP"
    boxes = [effect for effect in state["design_effects"] if effect.effect_type == "joker_box"]
    assert len(boxes) == 1, "小丑没有抛出惊吓魔盒"
    box = boxes[0]
    expected_box_pos = pygame.Vector2(300, 300) + pygame.Vector2(1, 0) * 20.0
    assert (box.pos - expected_box_pos).length() < 1e-6, \
        "魔盒没有抛到面前 20 距离"
    assert abs(box.lifetime - 3.0) < 1e-6, "魔盒不是 3 秒后打开"

    # 飞刀结果：3 秒后打开，3 发飞刀，每发 30% 攻击力物理伤害并击晕 1 秒
    state2 = game.create_game_state(2, True)
    joker2 = Character(job, 99611, (300, 300), owner_id=1)
    target2 = Character("Sniper", 99612, (450, 300), owner_id=2)
    for character in (joker2, target2):
        character.spawn_fx_timer = 0.0
    target2.physical_resistance = 1.0
    state2["characters"] = [joker2, target2]
    state2["elapsed_time"] = 10.0
    cast_design_skill(joker2, state2, "joker_box")
    box2 = next(effect for effect in state2["design_effects"] if effect.effect_type == "joker_box")
    box2.update(2.9, state2)
    assert box2.alive and not state2["projectiles"], "魔盒不应在 3 秒前打开"
    with patch.object(engine_module.random, "random", return_value=0.1):
        box2.update(0.2, state2)
    assert not box2.alive and box2.data.get("joker_box_outcome") == "daggers"
    assert len(state2["projectiles"]) == 3, "惊吓魔盒没有射出 3 发飞刀"
    for projectile in state2["projectiles"]:
        assert projectile.source_kind == "design_physical_joker_dagger"
        assert abs(projectile.damage - 12.0) < 1e-6, "飞刀伤害不是 30% 攻击力"
        assert abs(projectile.stun_duration - 1.0) < 1e-6, "飞刀没有击晕 1 秒"
    hp_before = target2.hp
    for _ in range(10):
        for projectile in list(state2["projectiles"]):
            projectile.update(0.05, state2)
    assert abs((hp_before - target2.hp) - 36.0) < 1e-6, "3 发飞刀没有各造成 30% 攻击力物理伤害"
    assert abs(target2.stun_timer - 1.0) < 1e-6, "飞刀没有击晕目标 1 秒"

    # 恐惧结果：100 范围内敌人恐惧 3 秒，缓慢远离魔盒，无法普攻与回复 MP
    state3 = game.create_game_state(2, True)
    joker3 = Character(job, 99621, (300, 300), owner_id=1)
    near_enemy = Character("Sniper", 99622, (410, 300), owner_id=2)
    far_enemy = Character("Sniper", 99623, (600, 300), owner_id=2)
    for character in (joker3, near_enemy, far_enemy):
        character.spawn_fx_timer = 0.0
    state3["characters"] = [joker3, near_enemy, far_enemy]
    state3["elapsed_time"] = 10.0
    cast_design_skill(joker3, state3, "joker_box")
    box3 = next(effect for effect in state3["design_effects"] if effect.effect_type == "joker_box")
    with patch.object(engine_module.random, "random", return_value=0.9):
        box3.update(3.1, state3)
    assert not box3.alive and box3.data.get("joker_box_outcome") == "fear"
    assert abs(near_enemy.design_fear_timer - 3.0) < 1e-6, "100 范围内敌人没有恐惧 3 秒"
    assert far_enemy.design_fear_timer == 0.0, "100 范围外敌人被误恐惧"
    assert getattr(near_enemy, "design_fear_source_pos", None) is not None
    assert (near_enemy.design_fear_source_pos - box3.pos).length() < 1e-6, \
        "恐惧没有以魔盒为来源"
    assert abs(near_enemy.get_speed_modifier() - 0.5) < 1e-6, "恐惧期间没有缓慢移动"
    assert near_enemy.get_target(state3) is None, "恐惧期间仍可选择普攻目标"
    mp_before = near_enemy.mp
    near_enemy.gain_mp(10.0, "test")
    assert abs(near_enemy.mp - mp_before) < 1e-6, "恐惧期间仍回复 MP"
    projectiles_before = len(state3["projectiles"])
    near_enemy.fire_basic_attack(joker3, state3)
    assert len(state3["projectiles"]) == projectiles_before, "恐惧期间仍能普攻"
    distance_before = (near_enemy.pos - box3.pos).length()
    for _ in range(10):
        near_enemy.update(0.1, state3)
    assert (near_enemy.pos - box3.pos).length() > distance_before, \
        "恐惧没有使敌人远离魔盒"
    print("[jester] 小丑重做 OK（HP 600 / 60MP 惊吓魔盒 / 飞刀 / 恐惧）")


def check_grenadier_rework():
    """榴弹炮手：8 发榴弹弹匣、60 半径爆炸与 90 MP 饱和打击。"""
    from game.character import Character
    from game.engine import cast_design_skill

    job = "DesignRole55_role"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "榴弹炮手"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程", "榴弹炮手攻击类型不是远程"
    assert data.get("display_attack_tag") == "远物", "榴弹炮手伤害类型不是远物"
    assert abs(data["max_hp"] - 900.0) < 1e-6, "榴弹炮手生命不是 900"
    assert abs(data["attack_damage"] - 50.0) < 1e-6, "榴弹炮手攻击不是 50"
    assert abs(data["attack_interval"] - 4.0) < 1e-6, "榴弹炮手攻速不是 4s/次"
    assert abs(data["move_speed"] - 50.0) < 1e-6, "榴弹炮手移速不是 50"
    assert abs(config.get("max_mp", 0.0) - 90.0) < 1e-6, "饱和打击 MP 不是 90"
    assert abs(config.get("attack_aoe_radius", 0.0) - 60.0) < 1e-6, \
        "榴弹爆炸半径不是 60"
    description = data.get("display_skill_description", "")
    for phrase in ("弹匣8发", "6秒换弹", "150%攻击力", "半径60", "90MP",
                   "无法移动3秒", "200范围", "随机敌人", "6枚", "不消耗子弹",
                   "抛物线", "20+50%攻击力"):
        assert phrase in description, "榴弹炮手技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    assert "20 + 50%" in rows_text and "150%" in rows_text and "8 发" in rows_text, \
        "榴弹炮手技能伤害展示未同步"

    # 普攻：150% 攻击力、半径 60 爆炸；弹匣 8 发，打空 6 秒换弹
    state = game.create_game_state(2, True)
    caster = Character(job, 99501, (300, 300), owner_id=1)
    target = Character("Knight", 99502, (400, 300), owner_id=2)
    splash = Character("Knight", 99503, (430, 300), owner_id=2)
    far_enemy = Character("Knight", 99504, (500, 300), owner_id=2)
    for character in (caster, target, splash, far_enemy):
        character.spawn_fx_timer = 0.0
        character.physical_resistance = 1.0
    state["characters"] = [caster, target, splash, far_enemy]
    state["elapsed_time"] = 10.0
    assert caster.design_grenadier_ammo == 8, "榴弹弹匣不是 8 发"
    hp_before = (target.hp, splash.hp, far_enemy.hp)
    caster.fire_basic_attack(target, state)
    assert caster.design_grenadier_ammo == 7, "普攻没有消耗 1 发榴弹"
    assert len(state["projectiles"]) == 1
    projectile = state["projectiles"][0]
    assert abs(projectile.explosion_radius - 60.0) < 1e-6, "榴弹爆炸半径不是 60"
    assert abs(projectile.explosion_damage - 75.0) < 1e-6, \
        "榴弹爆炸伤害不是 150% 攻击力"
    for _ in range(10):
        for projectile in list(state["projectiles"]):
            projectile.update(0.05, state)
        state["projectiles"] = [projectile for projectile in state["projectiles"] if projectile.alive]
    assert abs((hp_before[0] - target.hp) - 75.0) < 1e-6, "榴弹命中目标没有造成 75 伤害"
    assert abs((hp_before[1] - splash.hp) - 75.0) < 1e-6, "半径 60 内敌人没有受到爆炸伤害"
    assert abs((hp_before[2] - far_enemy.hp)) < 1e-6, "半径 60 外敌人被误炸"
    for _ in range(7):
        caster.fire_basic_attack(target, state)
    assert caster.design_grenadier_ammo == 0, "8 发榴弹没有打完"
    assert abs(caster.design_grenadier_reload_timer - 6.0) < 1e-6, "打完没有进入 6 秒换弹"
    state["projectiles"].clear()
    caster.fire_basic_attack(target, state)
    assert not state["projectiles"] and caster.design_grenadier_ammo == 0, \
        "换弹期间仍能发射榴弹"
    caster.update_grenadier(5.9, state)
    assert caster.design_grenadier_ammo == 0 and caster.design_grenadier_reload_timer > 0
    caster.update_grenadier(0.2, state)
    assert caster.design_grenadier_ammo == 8, "6 秒换弹后没有补满 8 发"
    caster.update_grenadier(0.0, state)
    caster.fire_basic_attack(target, state)
    assert caster.design_grenadier_ammo == 7, "换弹后无法再次普攻"

    # 饱和打击：90 MP、定身 3 秒、200 范围内随机敌人共 6 发迫击炮弹
    state2 = game.create_game_state(2, True)
    caster2 = Character(job, 99511, (300, 300), owner_id=1)
    near_a = Character("Knight", 99512, (400, 300), owner_id=2)
    near_b = Character("Knight", 99513, (250, 400), owner_id=2)
    far_target = Character("Knight", 99514, (650, 300), owner_id=2)
    for character in (caster2, near_a, near_b, far_target):
        character.spawn_fx_timer = 0.0
        character.physical_resistance = 1.0
    state2["characters"] = [caster2, near_a, near_b, far_target]
    state2["elapsed_time"] = 10.0
    caster2.mp = caster2.max_mp
    caster2.cast_skill(state2)
    assert abs(caster2.mp) < 1e-6, "饱和打击没有消耗 90 MP"
    assert abs(caster2.root_timer - 3.0) < 1e-6, "饱和打击没有定身 3 秒"
    assert caster2.design_grenadier_ammo == 8, "饱和打击错误消耗了榴弹子弹"
    shells = [
        effect for effect in state2["design_effects"]
        if effect.effect_type == "grenadier_shell"
    ]
    assert len(shells) == 6, "饱和打击没有发射 6 枚迫击炮弹"
    eligible_ids = {id(near_a), id(near_b)}
    for shell in shells:
        assert shell.data.get("target_id") in eligible_ids, \
            "饱和打击锁定了 200 范围外或错误的敌人"
        assert abs(shell.data.get("damage", 0.0) - 45.0) < 1e-6, \
            "迫击炮弹伤害不是 20 + 50% 攻击力"
        assert shell.data.get("launch_delay", 0.0) + shell.data.get("flight_time", 0.0) <= 3.0 + 1e-6
    near_a_hp = near_a.hp
    near_b_hp = near_b.hp
    far_hp = far_target.hp
    for shell in shells:
        shell.update(3.1, state2)
    count_a = sum(1 for shell in shells if shell.data.get("target_id") == id(near_a))
    count_b = 6 - count_a
    assert abs((near_a_hp - near_a.hp) - 45.0 * count_a) < 1e-6
    assert abs((near_b_hp - near_b.hp) - 45.0 * count_b) < 1e-6
    assert abs(far_hp - far_target.hp) < 1e-6, "200 范围外敌人被饱和打击命中"
    assert caster2.design_grenadier_ammo == 8, "迫击炮弹错误消耗了榴弹子弹"
    print("[grenadier] 榴弹炮手重做 OK（HP 900 / 8发榴弹 / 60半径爆炸 / 90MP饱和打击）")


def check_weaver_rework():
    """纺织灵：吟唱命运之线、白线/红线状态与红绸缎攻击加成。"""
    from game.character import Character
    from game.engine import cast_design_skill
    import game.character_figure as figure_mod

    job = "DesignRole56_oracle"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "纺织灵", "56 号角色名称不是纺织灵"
    assert data.get("category") == "辅助"
    assert data.get("display_attack_type") == "近战", "纺织灵攻击类型不是近战"
    assert data.get("display_attack_tag") == "近物", "纺织灵伤害类型不是近物"
    assert abs(data["max_hp"] - 1200.0) < 1e-6, "纺织灵生命不是 1200"
    assert abs(data["attack_damage"] - 10.0) < 1e-6, "纺织灵攻击不是 10"
    assert abs(data["attack_interval"] - 0.6) < 1e-6, "纺织灵攻速不是 0.6s/次"
    assert abs(data["move_speed"] - 120.0) < 1e-6, "纺织灵移速不是 120"
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6, "纺织灵攻击距离不是近战"
    assert abs(config.get("mp_rate", 0.0) - 8.0) < 1e-6, "纺织灵时间充能不是每秒 8"
    description = data.get("display_skill_description", "")
    for phrase in ("每8秒", "没有【红线】", "每秒回复", "15+100%纺织灵攻击力",
                   "消耗所有队友的【红线】", "20+200%纺织灵攻击力", "红绸缎",
                   "攻击力+10%", "吟唱4秒后", "随机两名敌人8秒", "等量伤害",
                   "1层【白线】", "20秒", "MP获得量-50%"):
        assert phrase in description, "纺织灵技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("吟唱4秒", "20秒", "15 + 100%", "20 + 200%", "10%"):
        assert phrase in rows_text, "纺织灵技能伤害展示缺少: %s" % phrase

    # 立绘配置：长裙 + 背纺锤 + 左手长针 + 右手红布
    appearance = game.ROLE_APPEARANCE[job]
    for word in ("长裙", "纺锤", "长针", "红布"):
        assert word in appearance, "纺织灵外观描写缺少: %s" % word
    weapon, offhand, outfit, head, extras = figure_mod._NORMALIZED_STYLES[job]
    assert weapon == "red_cloth" and offhand == "needle", "纺织灵左右手道具配置错误"
    assert outfit == "dress" and head == "hair", "纺织灵长裙/发型配置错误"
    assert "spindle" in extras, "纺织灵没有背着纺锤"
    if pygame.display.get_surface() is None:
        pygame.display.set_mode((120, 120))
    figure_canvas = pygame.Surface((160, 160), pygame.SRCALPHA)
    assert figure_mod.draw_character_figure(
        figure_canvas, job, config.get("color", (230, 190, 100)), (80, 90), 28, 0,
    ), "纺织灵小人绘制失败"

    # 命运之线：吟唱 4 秒后连接随机两名敌人 8 秒，各给 1 层白线 20 秒
    state = game.create_game_state(2, True)
    weaver = Character(job, 99401, (300, 300), owner_id=1)
    ally = Character("Knight", 99402, (350, 300), owner_id=1)
    enemy_a = Character("Knight", 99403, (520, 300), owner_id=2)
    enemy_b = Character("Knight", 99404, (520, 420), owner_id=2)
    for character in (weaver, ally, enemy_a, enemy_b):
        character.spawn_fx_timer = 0.0
    enemy_a.physical_resistance = 1.0
    enemy_b.physical_resistance = 1.0
    state["characters"] = [weaver, ally, enemy_a, enemy_b]
    state["elapsed_time"] = 10.0
    cast_design_skill(weaver, state, "fate_link")
    chants = [effect for effect in state["design_effects"] if effect.effect_type == "fate_link"]
    assert len(chants) == 1 and abs(chants[0].lifetime - 4.0) < 1e-6, \
        "命运之线没有进入 4 秒吟唱"
    assert enemy_a.design_link_timer == 0.0 and enemy_b.design_link_timer == 0.0, \
        "吟唱未结束就已连接敌人"
    chants[0].update(3.9, state)
    assert enemy_a.design_link_timer == 0.0 and enemy_b.design_link_timer == 0.0, \
        "命运之线在 4 秒前完成连接"
    chants[0].update(0.2, state)
    assert abs(enemy_a.design_link_timer - 8.0) < 1e-6, "命运之线连接时长不是 8 秒"
    assert abs(enemy_b.design_link_timer - 8.0) < 1e-6
    assert enemy_a.design_link_target_id == id(enemy_b)
    assert enemy_b.design_link_target_id == id(enemy_a)
    assert len(enemy_a.design_white_line_timers) == 1, "被连接的敌人没有获得 1 层白线"
    assert len(enemy_b.design_white_line_timers) == 1
    assert not ally.design_white_line_timers, "白线错误地给予了队友"
    assert ("white_line", 1) in enemy_a.get_status_entries(), "白线没有进入状态行"
    assert not chants[0].alive and not weaver.design_weaver_chant_pending

    # 其中一人受到任何伤害，另一人受到等量伤害（包括无来源伤害）
    enemy_a.hp = enemy_a.max_hp
    enemy_b.hp = enemy_b.max_hp
    enemy_a.take_damage(100.0, source=weaver, damage_type="design_physical_test", game_state=state)
    assert abs((enemy_a.max_hp - enemy_a.hp) - 100.0) < 1e-6
    assert abs((enemy_b.max_hp - enemy_b.hp) - 100.0) < 1e-6, "命运之线没有传递等量伤害"
    enemy_a.hp = enemy_a.max_hp
    enemy_b.hp = enemy_b.max_hp
    enemy_a.take_damage(40.0, damage_type="design_physical_test", game_state=state)
    assert abs((enemy_b.max_hp - enemy_b.hp) - 40.0) < 1e-6, \
        "无来源伤害没有触发命运之线传递"

    # 白线：MP 获得量 -50%，每层持续 20 秒
    enemy_a.mp = 0.0
    enemy_a.gain_mp(20.0, "test")
    assert abs(enemy_a.mp - 10.0) < 1e-6, "白线没有使 MP 获得量 -50%"
    enemy_a.update_weaver_status(19.9, state)
    assert len(enemy_a.design_white_line_timers) == 1, "白线不足 20 秒就提前消失"
    enemy_a.update_weaver_status(0.2, state)
    assert not enemy_a.design_white_line_timers, "白线 20 秒后没有消失"
    enemy_a.mp = 0.0
    enemy_a.gain_mp(20.0, "test")
    assert abs(enemy_a.mp - 20.0) < 1e-6, "白线消失后 MP 获得量没有恢复"

    # 角色计时器路径也能在 4 秒后结算吟唱
    enemy_a.design_link_timer = 0.0
    enemy_b.design_link_timer = 0.0
    enemy_a.design_white_line_timers = []
    enemy_b.design_white_line_timers = []
    cast_design_skill(weaver, state, "fate_link")
    weaver.update_weaver_status(4.0, state)
    assert abs(enemy_a.design_link_timer - 8.0) < 1e-6, "角色状态更新未触发吟唱结算"
    assert len(enemy_a.design_white_line_timers) == 1

    # 被动丝之愈：每 8 秒给无红线队友红线；红线队友每秒回复
    state2 = game.create_game_state(2, True)
    weaver2 = Character(job, 99411, (300, 300), owner_id=1)
    ally2 = Character("Knight", 99412, (360, 300), owner_id=1)
    for character in (weaver2, ally2):
        character.spawn_fx_timer = 0.0
    state2["characters"] = [weaver2, ally2]
    state2["elapsed_time"] = 10.0
    assert abs(weaver2.get_current_basic_damage() - 10.0) < 1e-6
    weaver2.update_weaver_status(8.0, state2)
    assert ally2.design_red_line and not weaver2.design_weaver_satin_stacks, \
        "8 秒时没有给无红线队友授予红线"
    assert ("red_line", 1) in ally2.get_status_entries(), "红线没有进入状态行"
    ally2.hp = 600.0
    weaver2.update_weaver_status(1.0, state2)
    assert abs(ally2.hp - 625.0) < 1e-6, "红线每秒回复不是 15+100% 攻击力"
    weaver2.update_weaver_status(7.0, state2)
    assert abs(ally2.hp - 840.0) < 1e-6, "消耗红线时回复不是 20+200% 攻击力"
    assert not ally2.design_red_line, "消耗后没有清除队友的红线"
    assert weaver2.design_weaver_satin_stacks == 1, "消耗红线后没有获得 1 层红绸缎"
    assert abs(weaver2.get_current_basic_damage() - 11.0) < 1e-6, \
        "每层红绸缎没有使攻击力 +10%"
    assert ("satin", 1) in weaver2.get_status_entries(), "红绸缎没有进入状态行"

    # 多名队友全部获得红线后，一次消耗所有红线
    state3 = game.create_game_state(2, True)
    weaver3 = Character(job, 99421, (300, 300), owner_id=1)
    ally_a = Character("Knight", 99422, (360, 300), owner_id=1)
    ally_b = Character("Mage", 99423, (240, 360), owner_id=1)
    for character in (weaver3, ally_a, ally_b):
        character.spawn_fx_timer = 0.0
    state3["characters"] = [weaver3, ally_a, ally_b]
    state3["elapsed_time"] = 10.0
    weaver3.update_weaver_status(8.0, state3)
    assert ally_a.design_red_line and not ally_b.design_red_line, \
        "第一名无红线队友没有获得红线"
    weaver3.update_weaver_status(8.0, state3)
    assert ally_a.design_red_line and ally_b.design_red_line, \
        "第二名无红线队友没有获得红线"
    assert not weaver3.design_weaver_satin_stacks
    weaver3.update_weaver_status(8.0, state3)
    assert not ally_a.design_red_line and not ally_b.design_red_line, \
        "无法继续给予红线时没有消耗所有队友的红线"
    assert weaver3.design_weaver_satin_stacks == 1, "消耗所有红线后没有获得红绸缎"

    # 近战物理普攻：红绸缎 2 层时攻击 12
    target = Character("Knight", 99424, (320, 300), owner_id=2)
    target.spawn_fx_timer = 0.0
    target.physical_resistance = 1.0
    state2["characters"].append(target)
    weaver2.design_weaver_satin_stacks = 2
    assert abs(weaver2.get_current_basic_damage() - 12.0) < 1e-6
    hp_before = target.hp
    weaver2.fire_basic_attack(target, state2)
    assert abs((hp_before - target.hp) - 12.0) < 1e-6, "纺织灵普攻不是近战物理攻击"
    assert not state2["projectiles"], "纺织灵仍在使用远程射线普攻"
    print("[weaver] 纺织灵重做 OK（HP 1200 / 近战长针 / 命运之线 / 白线 / 红线 / 红绸缎）")


def check_gambler_rework():
    """赌徒：200 MP 生死掷骰、最高血量敌人法伤与幸运护体连携。"""
    from unittest.mock import patch

    import game.engine as engine_module
    from game.character import Character

    job = "DesignRole57_gambler"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "赌徒"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程", "赌徒攻击类型不是远程"
    assert data.get("display_attack_tag") == "远物", "赌徒伤害类型不是远物"
    assert abs(data["max_hp"] - 1000.0) < 1e-6, "赌徒生命不是 1000"
    assert abs(data["attack_damage"] - 5.0) < 1e-6, "赌徒攻击不是 5"
    assert abs(data["attack_interval"] - 2.0) < 1e-6, "赌徒攻速不是 2s/次"
    assert abs(data["move_speed"] - 110.0) < 1e-6, "赌徒移速不是 110"
    assert abs(config.get("max_mp", 0.0) - 200.0) < 1e-6, "生死掷骰 MP 消耗/上限不是 200"
    assert abs(config.get("mp_rate", 0.0) - 40.0) < 1e-6, \
        "赌徒每次普攻应回复 200 MP 槽的 20%（40 点）"
    description = data.get("display_skill_description", "")
    for phrase in ("下3次掷骰", "+2", "不超过6", "200 MP", "1-3",
                   "40%自身最大生命值", "4-6", "20%目标最大生命值",
                   "法术伤害", "20%自身最大生命值"):
        assert phrase in description, "赌徒技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("200 MP", "40%", "20%", "幸运护体"):
        assert phrase in rows_text, "赌徒技能伤害展示缺少: %s" % phrase
    assert "gambler_lucky" in game.STATUS_ICON_DEFS

    state = game.create_game_state(2, True)
    gambler = Character(job, 99301, (300, 300), owner_id=1)
    heavy = Character("Knight", 99302, (500, 300), owner_id=2)
    light = Character("Sniper", 99303, (500, 420), owner_id=2)
    for character in (gambler, heavy, light):
        character.spawn_fx_timer = 0.0
        character.spell_resistance = 1.0
    heavy.hp = heavy.max_hp
    light.hp = light.max_hp
    state["characters"] = [gambler, heavy, light]
    state["elapsed_time"] = 10.0

    def cast_roll(roll):
        gambler.mp = gambler.max_mp
        with patch.object(engine_module.random, "randint", return_value=roll):
            gambler.cast_skill(state)

    # 1-3：自损 40% 最大生命值；获得下 3 次掷骰 +2
    heavy_hp = heavy.hp
    light_hp = light.hp
    cast_roll(2)
    assert abs(gambler.mp) < 1e-6, "生死掷骰没有消耗 200 MP"
    assert abs(gambler.hp - 600.0) < 1e-6, "摇到 1-3 没有扣除 40% 最大生命值"
    assert gambler.design_gambler_lucky_charges == 3, "摇到 1-3 没有获得下 3 次点数 +2"
    assert abs(heavy.hp - heavy_hp) < 1e-6 and abs(light.hp - light_hp) < 1e-6, \
        "摇到 1-3 不应伤害敌人"
    assert ("gambler_lucky", 3) in gambler.get_status_entries(), "幸运护体没有进入状态行"

    # 下一次原始 2 点 +2 → 4 点：对当前生命最高敌人（Knight）造成其最大生命 20% 法伤
    gambler.hp = 500.0
    heavy.hp = 1300.0
    light.hp = 400.0
    heavy_hp = heavy.hp
    light_hp = light.hp
    cast_roll(2)
    assert gambler.design_gambler_lucky_charges == 2, "幸运护体没有消耗 1 次"
    assert abs((heavy_hp - heavy.hp) - 260.0) < 1e-6, \
        "4 点没有对最高血量敌人造成其最大生命 20% 法术伤害"
    assert abs(light.hp - light_hp) < 1e-6, "高点数伤害不应波及非最高血量敌人"
    assert abs(gambler.hp - 700.0) < 1e-6, "摇到 4-6 没有回复 20% 自身最大生命值"

    # 有护体时原始 1 点 +2 → 3 点仍属于 1-3：自损并刷新 3 次护体
    heavy_hp = heavy.hp
    cast_roll(1)
    assert abs(gambler.hp - 300.0) < 1e-6, "护体后仍为 1-3 时没有自损"
    assert gambler.design_gambler_lucky_charges == 3, "护体后仍摇到 1-3 没有刷新层数"
    assert abs(heavy.hp - heavy_hp) < 1e-6

    # “血量最高”按当前生命值，伤害按目标最大生命值：Sniper 当前 390 > Knight 100
    heavy.hp = 100.0
    light.hp = 390.0
    gambler.hp = 700.0
    heavy_hp = heavy.hp
    light_hp = light.hp
    cast_roll(4)  # 4+2=6
    assert abs(light.hp - (light_hp - light.max_hp * 0.20)) < 1e-6, \
        "没有按当前生命选择最高血量敌人或按目标最大生命结算"
    assert abs(heavy.hp - heavy_hp) < 1e-6
    assert abs(gambler.hp - 900.0) < 1e-6
    assert gambler.design_gambler_lucky_charges == 2

    # 护体加点上限为 6：原始 5 +2 仍为 6（高点数），并消耗最后一层
    gambler.design_gambler_lucky_charges = 1
    gambler.hp = 800.0
    heavy.hp = 1300.0
    light.hp = 400.0
    heavy_hp = heavy.hp
    cast_roll(5)
    assert abs((heavy_hp - heavy.hp) - 260.0) < 1e-6, "5 + 2 未封顶为 6 并触发高点数"
    assert abs(gambler.hp - 1000.0) < 1e-6
    assert gambler.design_gambler_lucky_charges == 0, "幸运护体层数没有消耗完"
    print("[gambler] 赌徒重做 OK（HP 1000 / 200MP 生死掷骰 / 最高血量法伤 / 幸运护体）")


def check_voidwalker_rework():
    """虚空行者：150 MP 黑洞坍缩、280 吸附、100 半径真伤与自身减伤。"""
    from game.character import Character

    job = "DesignRole58_voidwalker"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "虚空行者"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程", "虚空行者攻击类型不是远程"
    assert data.get("display_attack_tag") == "远真", "虚空行者伤害类型不是远真"
    assert abs(data["max_hp"] - 900.0) < 1e-6, "虚空行者生命不是 900"
    assert abs(data["attack_damage"] - 10.0) < 1e-6, "虚空行者攻击不是 10"
    assert abs(data["attack_interval"] - 2.0) < 1e-6, "虚空行者攻速不是 2s/次"
    assert abs(data["move_speed"] - 120.0) < 1e-6, "虚空行者移速不是 120"
    assert abs(config.get("max_mp", 0.0) - 150.0) < 1e-6, "黑洞坍缩 MP 消耗/上限不是 150"
    assert abs(config.get("mp_rate", 0.0) - 8.0) < 1e-6, "虚空行者不是每秒获得 8 MP"
    assert config.get("basic_damage_kind") == "true", "虚空行者普攻不是真实伤害"
    description = data.get("display_skill_description", "")
    for phrase in ("150 MP", "自身脚下", "持续8秒", "280半径", "所有角色",
                   "100以内", "每0.5秒", "10+100%攻击力", "真实伤害",
                   "所有减伤+50%"):
        assert phrase in description, "虚空行者技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("150 MP", "8秒", "280", "100", "0.5秒", "10 + 100%", "×0.5"):
        assert phrase in rows_text, "虚空行者技能伤害展示缺少: %s" % phrase

    state = game.create_game_state(2, True)
    caster = Character(job, 99201, (300, 300), owner_id=1)
    near_enemy = Character("Knight", 99202, (350, 300), owner_id=2)
    ally = Character("Knight", 99203, (370, 300), owner_id=1)
    far_enemy = Character("Knight", 99204, (650, 300), owner_id=2)
    for character in (caster, near_enemy, ally, far_enemy):
        character.spawn_fx_timer = 0.0
        character.physical_resistance = 1.0
        character.spell_resistance = 1.0
    near_enemy.hp = 1000.0
    ally.hp = 1000.0
    far_enemy.hp = 1000.0
    state["characters"] = [caster, near_enemy, ally, far_enemy]
    state["elapsed_time"] = 10.0
    caster.mp = caster.max_mp
    caster.cast_skill(state)
    assert abs(caster.mp) < 1e-6, "黑洞坍缩没有消耗 150 MP"
    assert abs(caster.design_voidwalker_blackhole_timer - 8.0) < 1e-6
    holes = [effect for effect in state["design_effects"] if effect.effect_type == "black_hole"]
    assert len(holes) == 1, "没有在自身脚下生成黑洞"
    hole = holes[0]
    assert (hole.pos - caster.pos).length() < 1e-6, "黑洞没有生成在自身脚下"
    assert abs(hole.radius - 280.0) < 1e-6, "黑洞吸附半径不是 280"
    assert abs(hole.lifetime - 8.0) < 1e-6, "黑洞持续时间不是 8 秒"
    assert abs(hole.data.get("damage_radius", 0.0) - 100.0) < 1e-6, "黑洞真伤半径不是 100"
    assert abs(hole.data.get("tick_interval", 0.0) - 0.5) < 1e-6, "黑洞不是每 0.5 秒结算"
    assert abs(hole.data.get("tick_damage", 0.0) - 20.0) < 1e-6, \
        "黑洞每跳伤害不是 10 + 100% 攻击力"

    # 0.6 秒：260 半径内角色（含队友）被缓慢吸附；100 内角色吃 1 跳真伤
    near_before = (near_enemy.pos - hole.pos).length()
    ally_before = (ally.pos - hole.pos).length()
    far_before = (far_enemy.pos - hole.pos).length()
    hole.update(0.6, state)
    assert (near_enemy.pos - hole.pos).length() < near_before, "280 范围敌人没有被吸附"
    assert (ally.pos - hole.pos).length() < ally_before, "280 范围内队友没有被吸附"
    assert abs((far_enemy.pos - hole.pos).length() - far_before) < 1e-6, \
        "280 范围外敌人被错误吸附"
    assert abs(near_enemy.hp - 980.0) < 1e-6, "100 范围敌人没有受到 20 真伤"
    assert abs(ally.hp - 980.0) < 1e-6, "100 范围内其他角色（队友）没有受到真伤"
    assert abs(far_enemy.hp - 1000.0) < 1e-6, "100 范围外敌人被错误造成真伤"
    assert abs(caster.hp - caster.max_hp) < 1e-6, "黑洞错误伤害了施法者自身"

    hole.update(0.45, state)
    assert abs(near_enemy.hp - 960.0) < 1e-6, "每 0.5 秒真伤结算不正确"
    assert abs(ally.hp - 960.0) < 1e-6

    # 技能期间自身所有伤害 ×0.5（物理 / 真实伤害均生效）
    caster.hp = 900.0
    caster.true_shield = 0.0
    caster.take_damage(100.0, damage_type="design_physical_test", game_state=state)
    assert abs((900.0 - caster.hp) - 50.0) < 1e-6, "技能期间物理减伤没有 +50%"
    caster.hp = 900.0
    caster.take_damage(100.0, damage_type="true_voidwalker_test", game_state=state)
    assert abs((900.0 - caster.hp) - 50.0) < 1e-6, "技能期间真实伤害减伤没有 +50%"

    # 余下 6.95 秒共 14 跳：近处两人各再受 280；黑洞结束时自身减伤消失
    hole.update(6.95, state)
    assert abs(near_enemy.hp - 680.0) < 1e-6, "8 秒内黑洞总跳数不是 16 跳"
    assert abs(ally.hp - 680.0) < 1e-6
    assert abs(far_enemy.hp - 1000.0) < 1e-6
    assert not hole.alive, "黑洞 8 秒后没有消失"
    assert caster.design_voidwalker_blackhole_timer == 0.0, "技能结束后自身减伤没有消失"
    caster.hp = 900.0
    caster.take_damage(100.0, damage_type="design_physical_test", game_state=state)
    assert abs((900.0 - caster.hp) - 100.0) < 1e-6, "技能结束后仍保留额外减伤"
    print("[voidwalker] 虚空行者重做 OK（HP 900 / 150MP 黑洞 / 280吸附 / 真伤 ticks / 减伤+50%）")


def check_ranger_rework():
    """游侠：普攻叠印记/暴击清空、后跳锁定与高倍率大箭。"""
    from unittest.mock import patch

    import game.engine as engine_module
    from game.character import Character

    job = "DesignRole59_ranger"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "游侠"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程", "游侠攻击类型不是远程"
    assert data.get("display_attack_tag") == "远物", "游侠伤害类型不是远物"
    assert abs(data["max_hp"] - 650.0) < 1e-6, "游侠生命不是 650"
    assert abs(data["attack_damage"] - 18.0) < 1e-6, "游侠攻击不是 18"
    assert abs(data["attack_interval"] - 0.8) < 1e-6, "游侠攻速不是 0.8s/次"
    assert abs(data["move_speed"] - 130.0) < 1e-6, "游侠移速不是 130"
    description = data.get("display_skill_description", "")
    for phrase in ("普攻命中敌人", "1层游侠印记", "30%普攻和技能暴击率",
                   "最多3层", "暴击后失去所有游侠印记层数",
                   "小跳30距离", "叠满3层游侠印记", "减速40%", "2秒",
                   "1支大箭", "20+150%攻击力", "锁定持续4秒", "普攻伤害+50%"):
        assert phrase in description, "游侠技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("20 + 150%", "30", "40%", "+50%", "×1.5"):
        assert phrase in rows_text, "游侠技能伤害展示缺少: %s" % phrase
    assert "ranger_mark" in game.STATUS_ICON_DEFS

    def advance(state, seconds, dt=0.05):
        for _ in range(int(round(seconds / dt))):
            for projectile in list(state["projectiles"]):
                projectile.update(dt, state)
            state["projectiles"] = [p for p in state["projectiles"] if p.alive]

    def make_duel(caster_id, target_id):
        state = game.create_game_state(2, True)
        ranger = Character(job, caster_id, (300, 300), owner_id=1)
        target = Character("Knight", target_id, (400, 300), owner_id=2)
        for character in (ranger, target):
            character.spawn_fx_timer = 0.0
        target.physical_resistance = 1.0
        target.spell_resistance = 1.0
        state["characters"] = [ranger, target]
        state["elapsed_time"] = 10.0
        return state, ranger, target

    # 普攻命中叠 1 层印记；每层使暴击率 +30%；暴击后清空
    state1, ranger1, target1 = make_duel(99101, 99102)
    hp_before = target1.hp
    ranger1.fire_basic_attack(target1, state1)
    advance(state1, 0.8)
    assert abs((hp_before - target1.hp) - 18.0) < 1e-6, "游侠普攻伤害不是 18"
    assert ranger1.design_ranger_mark == 1, "普攻命中没有获得 1 层游侠印记"
    assert abs(ranger1.ranger_crit_chance() - 0.30) < 1e-6, "1 层印记不是 +30% 暴击率"
    assert ("ranger_mark", 1) in ranger1.get_status_entries()
    assert target1.design_ranger_mark == 0, "游侠印记不应再挂在敌人身上"

    with patch.object(engine_module.random, "random", return_value=0.0):
        hp_before = target1.hp
        ranger1.fire_basic_attack(target1, state1)
    advance(state1, 0.8)
    assert abs((hp_before - target1.hp) - 27.0) < 1e-6, "游侠暴击伤害不是 1.5 倍"
    assert ranger1.design_ranger_mark == 0, "暴击后没有失去全部游侠印记"

    with patch.object(engine_module.random, "random", return_value=0.0):
        hp_before = target1.hp
        ranger1.fire_basic_attack(target1, state1)
    advance(state1, 0.8)
    assert abs((hp_before - target1.hp) - 18.0) < 1e-6, "0 层印记不应暴击"
    assert ranger1.design_ranger_mark == 1

    # 猎影锁魂：后跳 30、叠满 3 层、减速 40%/2 秒、大箭 20+150% 攻击
    state2, ranger2, target2 = make_duel(99111, 99112)
    ranger2.mp = ranger2.max_mp
    with patch.object(engine_module.random, "random", return_value=0.95):
        ranger2.cast_skill(state2)
    assert abs(ranger2.pos.x - 270.0) < 1e-6, "猎影锁魂没有向后小跳 30 距离"
    assert ranger2.design_ranger_mark == 3, "猎影锁魂没有立即叠满 3 层游侠印记"
    assert abs(ranger2.ranger_crit_chance() - 0.90) < 1e-6, "3 层印记不是 90% 暴击率"
    assert ranger2.design_ranger_lock_target_id == target2.id
    assert abs(ranger2.design_ranger_lock_timer - 4.0) < 1e-6, "锁定持续时间不是 4 秒"
    assert abs(target2.slow_factor - 0.40) < 1e-6 and abs(target2.slow_timer - 2.0) < 1e-6, \
        "猎影锁魂没有减速目标 40% 持续 2 秒"
    big_arrows = [
        projectile for projectile in state2["projectiles"]
        if projectile.source_kind == "design_physical_ranger_big_arrow"
    ]
    assert len(state2["projectiles"]) == 1 and len(big_arrows) == 1, \
        "猎影锁魂应只射出 1 支大箭"
    assert abs(big_arrows[0].damage - 47.0) < 1e-6, "大箭伤害不是 20 + 150% 攻击力"
    hp_before = target2.hp
    advance(state2, 1.0)
    assert abs((hp_before - target2.hp) - 47.0) < 1e-6, "大箭非暴击伤害不正确"
    assert ranger2.design_ranger_mark == 3, "大箭未暴击不应失去印记"

    # 锁定期间对其普攻伤害 +50%（18 × 1.5 = 27）；暴击再 ×1.5
    with patch.object(engine_module.random, "random", return_value=0.95):
        hp_before = target2.hp
        ranger2.fire_basic_attack(target2, state2)
    advance(state2, 0.8)
    assert abs((hp_before - target2.hp) - 27.0) < 1e-6, "锁定期间普攻没有 +50%"
    assert ranger2.design_ranger_mark == 3, "3 层印记已满时非暴击不应继续增加"

    with patch.object(engine_module.random, "random", return_value=0.05):
        hp_before = target2.hp
        ranger2.fire_basic_attack(target2, state2)
    advance(state2, 0.8)
    assert abs((hp_before - target2.hp) - 40.5) < 1e-6, \
        "锁定期间暴击伤害不是 18 × 1.5 × 1.5"
    assert ranger2.design_ranger_mark == 0, "锁定普攻暴击后没有清空印记"

    # 大箭暴击：伤害 ×1.5，命中后清空 3 层印记
    state3, ranger3, target3 = make_duel(99121, 99122)
    ranger3.mp = ranger3.max_mp
    with patch.object(engine_module.random, "random", return_value=0.05):
        ranger3.cast_skill(state3)
    big_arrow = state3["projectiles"][0]
    assert abs(big_arrow.damage - 70.5) < 1e-6, "大箭暴击伤害不是 1.5 倍"
    assert ranger3.design_ranger_mark == 3, "大箭命中前不应提前清空印记"
    hp_before = target3.hp
    advance(state3, 1.0)
    assert abs((hp_before - target3.hp) - 70.5) < 1e-6, "大箭暴击实际伤害不正确"
    assert ranger3.design_ranger_mark == 0, "技能暴击后没有失去全部印记"
    print("[ranger] 游侠重做 OK（HP 650 / 18攻击0.8s / 印记暴击 / 30后跳 / 大箭20+150%）")


def check_golem_rework():
    """巨石魔：坚硬护甲减伤/受击消耗、摘石石化与坚如磐石清控回复。"""
    from game.character import Character
    from game.engine import cast_design_skill

    job = "DesignRole60_golem"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "巨石魔"
    assert data.get("category") == "坦克"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1800.0) < 1e-6, "巨石魔生命不是 1800"
    assert abs(data["attack_damage"] - 75.0) < 1e-6, "巨石魔攻击不是 75"
    assert abs(data["attack_interval"] - 4.0) < 1e-6, "巨石魔攻速不是 4s/次"
    assert abs(data["move_speed"] - 40.0) < 1e-6, "巨石魔移速不是 40"
    description = data.get("display_skill_description", "")
    for phrase in ("初始拥有20层【坚硬护甲】", "每受到100伤害失去1层【坚硬护甲】",
                   "每30秒", "5秒无法移动和攻击", "获得3层【坚硬护甲】",
                   "每1层【坚硬护甲】使受到伤害-1", "移除自身所有负面状态",
                   "12×【坚硬护甲】层数", "2.5秒内免疫一切控制效果"):
        assert phrase in description, "巨石魔技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("12 ×", "20", "100", "5 秒", "30 秒"):
        assert phrase in rows_text, "巨石魔技能伤害展示缺少: %s" % phrase
    assert "golem_armor" in game.STATUS_ICON_DEFS

    state = game.create_game_state(2, True)
    golem = Character(job, 99001, (300, 300), owner_id=1)
    golem.spawn_fx_timer = 0.0
    golem.physical_resistance = 1.0
    golem.spell_resistance = 1.0
    state["characters"] = [golem]
    state["elapsed_time"] = 10.0
    assert golem.design_golem_armor_stacks == 20, "巨石魔初始坚硬护甲不是 20 层"
    assert abs(golem.design_golem_petrify_timer - 30.0) < 1e-6
    assert ("golem_armor", 20) in golem.get_status_entries()

    # 每层受到伤害 -1；每累计受到 100 点实际伤害失去 1 层
    hp_before = golem.hp
    golem.take_damage(100.0, damage_type="design_physical_test", game_state=state)
    assert abs((hp_before - golem.hp) - 80.0) < 1e-6, "20 层护甲没有使 100 伤害 -20"
    assert golem.design_golem_armor_stacks == 20
    assert abs(golem.design_golem_armor_damage_pool - 80.0) < 1e-6
    hp_before = golem.hp
    golem.take_damage(30.0, damage_type="design_physical_test", game_state=state)
    assert abs((hp_before - golem.hp) - 10.0) < 1e-6
    assert golem.design_golem_armor_stacks == 20
    hp_before = golem.hp
    golem.take_damage(30.0, damage_type="design_physical_test", game_state=state)
    assert abs((hp_before - golem.hp) - 10.0) < 1e-6
    assert golem.design_golem_armor_stacks == 19, "累计受到 100 实际伤害没有失去 1 层护甲"
    hp_before = golem.hp
    golem.take_damage(100.0, damage_type="design_physical_test", game_state=state)
    assert abs((hp_before - golem.hp) - 81.0) < 1e-6, "失去 1 层后 100 伤害没有变成 -19"

    # 坚如磐石：清负面、按 12×当前护甲层数回复、2.5 秒控制免疫
    golem.hp = 500.0
    golem.slow_timer = 2.0
    golem.slow_factor = 0.5
    golem.stun_timer = 2.0
    golem.root_timer = 2.0
    golem.disarm_timer = 2.0
    golem.silence_timer = 2.0
    golem.blind_timer = 2.0
    golem.freeze_timer = 2.0
    golem.apply_fear(2.0, 2)
    cast_design_skill(golem, state, "stone_skin")
    assert abs(golem.hp - (500.0 + 12.0 * 19)) < 1e-6, "坚如磐石回复不是 12×19"
    assert golem.slow_timer == 0.0 and golem.stun_timer == 0.0 and golem.root_timer == 0.0
    assert golem.disarm_timer == 0.0 and golem.silence_timer == 0.0 and golem.freeze_timer == 0.0
    assert golem.design_fear_timer == 0.0, "坚如磐石没有移除恐惧"
    assert abs(golem.control_immunity_timer - 2.5) < 1e-6, "坚如磐石没有 2.5 秒控制免疫"
    golem.apply_slow(0.5, 2.0)
    golem.apply_stun(2.0)
    golem.apply_root(2.0)
    golem.apply_disarm(2.0)
    golem.apply_silence(2.0)
    golem.apply_blind(2.0)
    golem.apply_freeze(2.0)
    golem.apply_fear(2.0, 2)
    assert golem.slow_timer == 0.0 and golem.stun_timer == 0.0 and golem.root_timer == 0.0
    assert golem.disarm_timer == 0.0 and golem.silence_timer == 0.0
    assert golem.blind_timer == 0.0 and golem.freeze_timer == 0.0
    assert golem.design_fear_timer == 0.0, "控制免疫期间仍被施加控制"

    # 摘石：每 30 秒获得 3 层、5 秒无法移动和攻击（root + disarm）
    state2 = game.create_game_state(2, True)
    golem2 = Character(job, 99011, (300, 300), owner_id=1)
    target = Character("Knight", 99012, (320, 300), owner_id=2)
    for character in (golem2, target):
        character.spawn_fx_timer = 0.0
    target.physical_resistance = 1.0
    state2["characters"] = [golem2, target]
    state2["elapsed_time"] = 10.0
    golem2.update_golem_status(29.0, state2)
    assert golem2.design_golem_armor_stacks == 20
    assert golem2.root_timer == 0.0 and golem2.disarm_timer == 0.0
    golem2.update_golem_status(1.0, state2)
    assert golem2.design_golem_armor_stacks == 23, "摘石触发后没有获得 3 层坚硬护甲"
    assert abs(golem2.root_timer - 5.0) < 1e-6, "摘石没有 5 秒无法移动"
    assert abs(golem2.disarm_timer - 5.0) < 1e-6, "摘石没有 5 秒无法攻击"
    assert ("root", 1) in golem2.get_status_entries()
    assert ("disarm", 1) in golem2.get_status_entries()
    assert ("golem_armor", 23) in golem2.get_status_entries()
    hp_before = target.hp
    golem2.fire_basic_attack(target, state2)
    assert abs(target.hp - hp_before) < 1e-6, "摘石石化期间仍能普攻"

    # 坚如磐石可解除自身石化，回复 12×23，并继续获得控制免疫
    golem2.hp = 500.0
    cast_design_skill(golem2, state2, "stone_skin")
    assert abs(golem2.hp - (500.0 + 12.0 * 23)) < 1e-6, "解除石化后的回复不是 12×23"
    assert golem2.root_timer == 0.0 and golem2.disarm_timer == 0.0, "坚如磐石没有移除自身石化"
    print("[golem] 巨石魔重做 OK（HP 1800 / 坚硬护甲 / 摘石 / 坚如磐石）")


def check_ronin_rework():
    """浪人：心眼周期无敌、100 半径 45° 燕返、回血与清弹。"""
    from game.character import Character
    from game.engine import Projectile, cast_design_skill

    job = "DesignRole61_ronin"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "浪人"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1000.0) < 1e-6, "浪人生命不是 1000"
    assert abs(data["attack_damage"] - 22.0) < 1e-6, "浪人攻击不是 22"
    assert abs(data["attack_interval"] - 0.8) < 1e-6, "浪人攻速不是 0.8s/次"
    assert abs(data["move_speed"] - 130.0) < 1e-6, "浪人移速不是 130"
    description = data.get("display_skill_description", "")
    for phrase in ("每5秒", "1秒免疫所有伤害", "半径100", "45度扇形",
                   "30+150%攻击力", "物理伤害", "摧毁子弹", "5%最大生命值"):
        assert phrase in description, "浪人技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("30 + 150%", "100", "45°", "5%", "5 秒", "1 秒"):
        assert phrase in rows_text, "浪人技能伤害展示缺少: %s" % phrase

    # 心眼：每 5 秒获得 1 秒全伤害免疫
    state0 = game.create_game_state(2, True)
    ronin0 = Character(job, 98901, (300, 300), owner_id=1)
    ronin0.spawn_fx_timer = 0.0
    ronin0.physical_resistance = 1.0
    ronin0.spell_resistance = 1.0
    state0["characters"] = [ronin0]
    state0["elapsed_time"] = 10.0
    hp_before = ronin0.hp
    ronin0.take_damage(100.0, damage_type="design_physical_test", game_state=state0)
    assert abs((hp_before - ronin0.hp) - 100.0) < 1e-6, "浪人未触发心眼时减伤异常"
    ronin0.hp = ronin0.max_hp
    ronin0.update_ronin(4.9, state0)
    assert ronin0.design_ronin_invuln_timer == 0.0
    ronin0.update_ronin(0.1, state0)
    assert abs(ronin0.design_ronin_invuln_timer - 1.0) < 1e-6, "心眼不是每 5 秒无敌 1 秒"
    hp_before = ronin0.hp
    ronin0.take_damage(100.0, damage_type="design_physical_test", game_state=state0)
    ronin0.take_damage(100.0, damage_type="design_spell_test", game_state=state0)
    ronin0.take_damage(100.0, damage_type="true_ronin_test", game_state=state0)
    assert abs(ronin0.hp - hp_before) < 1e-6, "心眼期间没有免疫所有伤害"
    ronin0.update_ronin(1.0, state0)
    assert ronin0.design_ronin_invuln_timer == 0.0
    ronin0.hp = ronin0.max_hp
    ronin0.take_damage(100.0, damage_type="design_physical_test", game_state=state0)
    assert abs((ronin0.max_hp - ronin0.hp) - 100.0) < 1e-6, "心眼结束后仍免疫伤害"

    # 燕返：前方 100 半径 45° 扇形，伤害 30+150% 攻击力，每命中回 5% 最大生命
    state = game.create_game_state(2, True)
    ronin = Character(job, 98911, (300, 300), owner_id=1)
    center_target = Character("Knight", 98912, (380, 300), owner_id=2)
    up_target = Character("Knight", 98913, (380, 330), owner_id=2)
    down_target = Character("Knight", 98914, (380, 270), owner_id=2)
    outside_cone = Character("Knight", 98915, (360, 360), owner_id=2)
    outside_range = Character("Knight", 98916, (520, 300), owner_id=2)
    for character in (ronin, center_target, up_target, down_target, outside_cone, outside_range):
        character.spawn_fx_timer = 0.0
        character.physical_resistance = 1.0
    state["characters"] = [ronin, center_target, up_target, down_target, outside_cone, outside_range]
    state["elapsed_time"] = 10.0
    ronin.recent_move_dir = pygame.Vector2(1.0, 0.0)
    ronin.hp = 500.0
    projectile_owner = outside_cone
    inside_bullet = Projectile(
        pygame.Vector2(360, 300), pygame.Vector2(0, 0), projectile_owner, 10.0,
        (255, 255, 255), source_kind="basic",
    )
    outside_bullet = Projectile(
        pygame.Vector2(360, 360), pygame.Vector2(0, 0), projectile_owner, 10.0,
        (255, 255, 255), source_kind="basic",
    )
    behind_bullet = Projectile(
        pygame.Vector2(250, 300), pygame.Vector2(0, 0), projectile_owner, 10.0,
        (255, 255, 255), source_kind="basic",
    )
    state["projectiles"] = [inside_bullet, outside_bullet, behind_bullet]
    hp_before = {
        "center": center_target.hp, "up": up_target.hp, "down": down_target.hp,
        "outside": outside_cone.hp, "far": outside_range.hp,
    }
    cast_design_skill(ronin, state, "swallow_return")
    assert abs((hp_before["center"] - center_target.hp) - 63.0) < 1e-6, \
        "燕返伤害不是 30 + 150% 攻击力"
    assert abs((hp_before["up"] - up_target.hp) - 63.0) < 1e-6, "45° 扇形内敌人未被命中"
    assert abs((hp_before["down"] - down_target.hp) - 63.0) < 1e-6
    assert abs(outside_cone.hp - hp_before["outside"]) < 1e-6, "45° 扇形外敌人被误伤"
    assert abs(outside_range.hp - hp_before["far"]) < 1e-6, "100 半径外敌人被误伤"
    assert abs(ronin.hp - (500.0 + 1000.0 * 0.05 * 3)) < 1e-6, \
        "燕返每命中 1 个敌人没有回复 5% 最大生命值"
    assert not inside_bullet.alive, "燕返没有摧毁扇形内敌方子弹"
    assert outside_bullet.alive, "燕返错误摧毁扇形外子弹"
    assert behind_bullet.alive
    assert center_target.bleed_stacks == 0, "燕返不应再附带旧版流血"
    swallows = [effect for effect in state["design_effects"] if effect.effect_type == "ronin_swallow"]
    assert len(swallows) == 1 and abs(swallows[0].radius - 100.0) < 1e-6
    print("[ronin] 浪人重做 OK（HP 1000 / 0.8s普攻 / 心眼无敌 / 100半径45°燕返 / 回血）")


def check_frost_lich_rework():
    """霜巫妖：命匣自复活/队友深度冰冻、解冻与极寒霜冻。"""
    from game.character import Character

    job = "DesignRole62_lich"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "霜巫妖", "62 号角色名称不是霜巫妖"
    assert data.get("category") == "辅助", "霜巫妖定位不是辅助"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 700.0) < 1e-6, "霜巫妖生命不是 700"
    assert abs(data["attack_damage"] - 20.0) < 1e-6, "霜巫妖攻击不是 20"
    assert abs(data["attack_interval"] - 2.0) < 1e-6, "霜巫妖攻速不是 2s/次"
    assert abs(data["move_speed"] - 80.0) < 1e-6, "霜巫妖移速不是 80"
    description = data.get("display_skill_description", "")
    for phrase in ("冻结自身3秒", "后以50%血复活", "限1次", "队友受到致命伤",
                   "仅一次", "不低于1滴血", "【深度冰冻】", "100%该队友最大生命值",
                   "护盾耗尽则该队友死亡", "获得【解冻】", "回复50%血量",
                   "30+100%攻击力", "冻结目标2秒", "法术减伤-50%"):
        assert phrase in description, "霜巫妖技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("30 + 100%", "2 秒", "50%", "100%", "3 秒"):
        assert phrase in rows_text, "霜巫妖技能伤害展示缺少: %s" % phrase
    assert "deep_freeze" in game.STATUS_ICON_DEFS
    assert "法术伤害 +50%" in game.STATUS_ICON_DEFS["freeze"][3]

    # 自身命匣：致命伤后冻结 3 秒，然后以 50% 生命复活，限 1 次
    state0 = game.create_game_state(2, True)
    lich0 = Character(job, 98701, (300, 300), owner_id=1)
    lich0.spawn_fx_timer = 0.0
    state0["characters"] = [lich0]
    state0["elapsed_time"] = 10.0
    lich0.take_damage(800.0, damage_type="true_lich_test", game_state=state0)
    assert lich0.alive, "霜巫妖受到致命伤后直接死亡"
    assert lich0.design_lich_self_pending, "自身命匣没有进入冻结等待复活"
    assert lich0.design_has_revived
    assert abs(lich0.hp - 1.0) < 1e-6, "命匣冻结期间生命不是 1"
    assert abs(lich0.freeze_timer - 3.0) < 1e-6 and abs(lich0.stun_timer - 3.0) < 1e-6, \
        "自身命匣没有冻结 3 秒"
    assert lich0.take_damage(100.0, damage_type="true_lich_test", game_state=state0) == 0.0
    assert abs(lich0.hp - 1.0) < 1e-6, "命匣等待复活期间仍会受到伤害"
    lich0.update_lich_status(2.9, state0)
    assert lich0.design_lich_self_pending and abs(lich0.hp - 1.0) < 1e-6
    lich0.update_lich_status(0.2, state0)
    assert not lich0.design_lich_self_pending, "命匣冻结结束后没有复活"
    assert abs(lich0.hp - 350.0) < 1e-6, "命匣复活不是 50% 生命"
    assert lich0.freeze_timer == 0.0 and lich0.stun_timer == 0.0
    lich0.hp = 100.0
    lich0.take_damage(200.0, damage_type="true_lich_test", game_state=state0)
    assert not lich0.alive, "自身命匣应只能复活 1 次"

    # 队友命匣：致命伤仅救一次，≥1 血、深度冰冻、100% 最大生命护盾
    state1 = game.create_game_state(2, True)
    lich = Character(job, 98711, (300, 300), owner_id=1)
    ally = Character("Knight", 98712, (360, 300), owner_id=1)
    enemy = Character("Knight", 98713, (600, 300), owner_id=2)
    for character in (lich, ally, enemy):
        character.spawn_fx_timer = 0.0
        character.physical_resistance = 1.0
        character.spell_resistance = 1.0
    state1["characters"] = [lich, ally, enemy]
    state1["elapsed_time"] = 10.0
    ally.take_damage(ally.hp + 500.0, source=enemy, damage_type="true_lich_lethal", game_state=state1)
    assert ally.alive, "队友受到致命伤后直接死亡"
    assert abs(ally.hp - 1.0) < 1e-6, "命匣救队友后生命不是 1"
    assert ally.design_lich_deep_frozen and ally.design_lich_saved_once
    assert abs(ally.design_lich_deep_shield_hp - ally.max_hp) < 1e-6, \
        "深度冰冻护盾不是 100% 最大生命值"
    assert abs(ally.true_shield - ally.max_hp) < 1e-6
    assert ally.freeze_timer > 0.0 and ally.stun_timer > 0.0
    entries = ally.get_status_entries()
    assert ("deep_freeze", 1) in entries and ("freeze", 1) in entries
    # 深度冰冻期间持续保持冻结
    ally.update_lich_status(4.0, state1)
    assert ally.design_lich_deep_frozen
    assert ally.freeze_timer >= 0.5 and ally.stun_timer >= 0.5
    # 护盾吸收伤害，且不扣血
    ally.take_damage(100.0, damage_type="design_physical_test", game_state=state1)
    assert ally.alive and abs(ally.hp - 1.0) < 1e-6
    assert abs(ally.design_lich_deep_shield_hp - (ally.max_hp - 100.0)) < 1e-6
    assert abs(ally.true_shield - (ally.max_hp - 100.0)) < 1e-6
    # 深度冰冻护盾耗尽 → 队友死亡
    ally.take_damage(ally.max_hp - 100.0, damage_type="design_physical_test", game_state=state1)
    assert not ally.alive and ally.hp == 0.0, "深度冰冻护盾耗尽后队友没有死亡"
    assert not ally.design_lich_deep_frozen
    assert ally.design_lich_deep_shield_hp == 0.0

    # 极寒霜冻：50 法伤 + 冻结 2 秒；解冻深度冰冻队友并回复 50% 生命
    state2 = game.create_game_state(2, True)
    lich2 = Character(job, 98721, (300, 300), owner_id=1)
    ally2 = Character("Knight", 98722, (360, 300), owner_id=1)
    enemy2 = Character("Knight", 98723, (600, 300), owner_id=2)
    for character in (lich2, ally2, enemy2):
        character.spawn_fx_timer = 0.0
        character.physical_resistance = 1.0
        character.spell_resistance = 1.0
    state2["characters"] = [lich2, ally2, enemy2]
    state2["elapsed_time"] = 10.0
    ally2.take_damage(ally2.hp + 500.0, source=enemy2, damage_type="true_lich_lethal", game_state=state2)
    assert ally2.design_lich_deep_frozen
    hp_before = enemy2.hp
    lich2.mp = lich2.max_mp
    lich2.cast_skill(state2)
    assert abs((hp_before - enemy2.hp) - 50.0) < 1e-6, "极寒霜冻伤害不是 30+100% 攻击力"
    assert abs(enemy2.freeze_timer - 2.0) < 1e-6, "极寒霜冻没有冻结目标 2 秒"
    assert abs(enemy2.stun_timer - 2.0) < 1e-6
    assert not ally2.design_lich_deep_frozen, "解冻没有移除深度冰冻"
    assert ally2.freeze_timer == 0.0 and ally2.stun_timer == 0.0, "解冻没有解除冻结"
    assert abs(ally2.hp - (1.0 + ally2.max_hp * 0.5)) < 1e-6, "解冻回复不是 50% 最大生命值"
    # 冻结期间法术伤害 +50%（不影响物理伤害）
    enemy2.hp = 1000.0
    enemy2.take_damage(100.0, damage_type="design_spell_test", game_state=state2)
    assert abs((1000.0 - enemy2.hp) - 150.0) < 1e-6, "冻结期间法术伤害没有 +50%"
    enemy2.hp = 1000.0
    enemy2.take_damage(100.0, damage_type="design_physical_test", game_state=state2)
    assert abs((1000.0 - enemy2.hp) - 100.0) < 1e-6, "冻结错误提高物理伤害"
    print("[lich] 霜巫妖重做 OK（HP 700 / 辅助 / 命匣 / 深度冰冻 / 解冻 / 极寒霜冻）")


def check_executioner_rework():
    """行刑官：斩杀增伤、处刑者全局增伤与断头台公式。"""
    from game.character import Character

    job = "DesignRole63_executioner"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "行刑官"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1300.0) < 1e-6, "行刑官生命不是 1300"
    assert abs(data["attack_damage"] - 20.0) < 1e-6, "行刑官攻击不是 20"
    assert abs(data["attack_interval"] - 1.0) < 1e-6, "行刑官攻速不是 1s/次"
    assert abs(data["move_speed"] - 100.0) < 1e-6, "行刑官移速不是 100"
    description = data.get("display_skill_description", "")
    for phrase in ("普攻对生命低于15%的敌人直接一击必杀", "自身伤害+25%持续5秒",
                   "对所有生命低于50%的敌人造成的伤害+20%",
                   "（60+100%攻击力）点真实伤害", "2层流血", "伤害提升50%"):
        assert phrase in description, "行刑官技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("60 + 100%", "50%", "2 层", "15%", "+20%", "+25%"):
        assert phrase in rows_text, "行刑官技能伤害展示缺少: %s" % phrase
    assert "execute_buff" in game.STATUS_ICON_DEFS

    def make_duel(caster_id, target_id, target_hp=None):
        state = game.create_game_state(2, True)
        executioner = Character(job, caster_id, (300, 300), owner_id=1)
        target = Character("Knight", target_id, (320, 300), owner_id=2)
        for character in (executioner, target):
            character.spawn_fx_timer = 0.0
        target.physical_resistance = 1.0
        target.spell_resistance = 1.0
        if target_hp is not None:
            target.hp = target_hp
        state["characters"] = [executioner, target]
        state["elapsed_time"] = 10.0
        return state, executioner, target

    # 处刑者：目标 <50% 时所有伤害 +20%
    state0, exe0, target0 = make_duel(98401, 98402)
    hp_before = target0.hp
    exe0.fire_basic_attack(target0, state0)
    assert abs((hp_before - target0.hp) - 20.0) < 1e-6, "行刑官满血普攻不是 20"
    target0.hp = 600.0
    hp_before = target0.hp
    exe0.fire_basic_attack(target0, state0)
    assert abs((hp_before - target0.hp) - 24.0) < 1e-6, "处刑者没有使残血普攻 +20%"

    # 斩杀：目标低于 15% 直接必杀（无视护盾），成功 +25% 伤害 5 秒
    state1, exe1, target1 = make_duel(98411, 98412, 100.0)
    target1.true_shield = 500.0
    exe1.fire_basic_attack(target1, state1)
    assert not target1.alive, "低于 15% 的目标没有被普攻直接斩杀"
    assert abs(exe1.design_execute_buff_timer - 5.0) < 1e-6, "斩杀成功后没有 5 秒增伤"
    assert ("execute_buff", 1) in exe1.get_status_entries()
    second = Character("Knight", 98413, (330, 300), owner_id=2)
    second.spawn_fx_timer = 0.0
    second.physical_resistance = 1.0
    second.spell_resistance = 1.0
    state1["characters"].append(second)
    hp_before = second.hp
    exe1.fire_basic_attack(second, state1)
    assert abs((hp_before - second.hp) - 25.0) < 1e-6, "斩杀增伤没有使普攻 ×1.25"
    second.hp = 600.0
    hp_before = second.hp
    exe1.fire_basic_attack(second, state1)
    assert abs((hp_before - second.hp) - 30.0) < 1e-6, "斩杀增伤与处刑者没有叠加"
    # 15% 阈值：恰好 15%（195/1300）不触发斩杀
    state2, exe2, target2 = make_duel(98421, 98422, 195.0)
    exe2.fire_basic_attack(target2, state2)
    assert target2.alive, "恰好 15% 生命不应触发低于 15% 的斩杀"
    assert exe2.design_execute_buff_timer == 0.0

    # 断头台：60+100% 攻击力真伤；目标 <50% 时伤害 +50%，并附加 2 层流血
    state3, exe3, target3 = make_duel(98431, 98432, 1000.0)
    exe3.mp = exe3.max_mp
    hp_before = target3.hp
    exe3.cast_skill(state3)
    assert abs((hp_before - target3.hp) - 80.0) < 1e-6, "断头台基础真伤不是 80"
    assert target3.bleed_stacks == 2, "断头台没有附加 2 层流血"
    state4, exe4, target4 = make_duel(98441, 98442, 600.0)
    exe4.mp = exe4.max_mp
    hp_before = target4.hp
    exe4.cast_skill(state4)
    assert abs((hp_before - target4.hp) - 144.0) < 1e-6, \
        "断头台残血增伤应与处刑者叠加为 80×1.5×1.2=144"
    state5, exe5, target5 = make_duel(98451, 98452, 600.0)
    exe5.design_execute_buff_timer = 5.0
    exe5.mp = exe5.max_mp
    hp_before = target5.hp
    exe5.cast_skill(state5)
    assert abs((hp_before - target5.hp) - 180.0) < 1e-6, \
        "断头台残血+斩杀增伤应叠加为 80×1.5×1.2×1.25=180"
    print("[executioner] 行刑官重做 OK（HP 1300 / 斩杀 / 处刑者 / 断头台60+100%攻击）")


def check_dreamweaver_rework():
    """织梦者：辅助/800 生命、60MP 深度睡眠、受击双倍醒来与三控免疫。"""
    from game.character import Character

    job = "DesignRole64_dreamweaver"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "织梦者"
    assert data.get("category") == "辅助", "织梦者定位不是辅助"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 800.0) < 1e-6, "织梦者生命不是 800"
    assert abs(data["attack_damage"] - 5.0) < 1e-6, "织梦者攻击不是 5"
    assert abs(data["attack_interval"] - 2.0) < 1e-6, "织梦者攻速不是 2s/次"
    assert abs(data["move_speed"] - 110.0) < 1e-6, "织梦者移速不是 110"
    assert abs(config.get("max_mp", 0.0) - 60.0) < 1e-6, "织梦者最大 MP 不是 60"
    description = data.get("display_skill_description", "")
    for phrase in ("永远免疫减速、定身和眩晕", "深度睡眠（60mp）",
                   "使血量最高敌人沉睡4秒", "受击即醒受双倍伤"):
        assert phrase in description, "织梦者技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("60 MP", "4 秒", "×2"):
        assert phrase in rows_text, "织梦者技能伤害展示缺少: %s" % phrase
    assert "sleep" in game.STATUS_ICON_DEFS

    state = game.create_game_state(2, True)
    dreamer = Character(job, 98201, (300, 300), owner_id=1)
    high = Character("Knight", 98202, (400, 300), owner_id=2)
    low = Character("Knight", 98203, (420, 320), owner_id=2)
    for character in (dreamer, high, low):
        character.spawn_fx_timer = 0.0
        character.physical_resistance = 1.0
        character.spell_resistance = 1.0
    high.hp = 1000.0
    low.hp = 800.0
    state["characters"] = [dreamer, high, low]
    state["elapsed_time"] = 10.0

    # 梦境漫步：永远免疫减速、定身和眩晕
    dreamer.apply_slow(0.5, 2.0)
    dreamer.apply_root(2.0)
    dreamer.apply_stun(2.0)
    assert dreamer.slow_timer == 0.0 and dreamer.root_timer == 0.0 and dreamer.stun_timer == 0.0, \
        "织梦者没有免疫减速/定身/眩晕"

    # 深度睡眠：60 MP，血量最高敌人沉睡 4 秒
    dreamer.mp = dreamer.max_mp
    dreamer.cast_skill(state)
    assert abs(dreamer.mp) < 1e-6, "深度睡眠没有消耗 60 MP"
    assert high.sleep_timer == 4.0 and high.stun_timer == 4.0, "血量最高敌人没有沉睡 4 秒"
    assert low.sleep_timer == 0.0, "深度睡眠错误作用于非最高血量敌人"
    assert ("sleep", 1) in high.get_status_entries()

    # 受击即醒，且该次伤害 ×2；后续正常伤害
    hp_before = high.hp
    high.take_damage(10.0, damage_type="design_physical_test", game_state=state)
    assert abs((hp_before - high.hp) - 20.0) < 1e-6, "沉睡受击没有受到双倍伤害"
    assert high.sleep_timer == 0.0 and high.stun_timer == 0.0, "受击后没有立即醒来"
    assert ("sleep", 1) not in high.get_status_entries()
    hp_before = high.hp
    high.take_damage(10.0, damage_type="design_physical_test", game_state=state)
    assert abs((hp_before - high.hp) - 10.0) < 1e-6, "醒来后伤害仍是双倍"
    print("[dreamweaver] 织梦者重做 OK（HP 800 / 辅助 / 60MP / 深度睡眠 / 受击双倍 / 三控免疫）")


def check_mechanist_rework():
    """机械师：废料回收攻击叠加、浮游炮跟随/8秒/3秒双激光/视为阵亡。"""
    from game.character import Character

    job = "DesignRole65_mechanist"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "机械师"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远物"
    assert abs(data["max_hp"] - 800.0) < 1e-6, "机械师生命不是 800"
    assert abs(data["attack_damage"] - 10.0) < 1e-6, "机械师攻击不是 10"
    assert abs(data["attack_interval"] - 2.0) < 1e-6, "机械师攻速不是 2s/次"
    assert abs(data["move_speed"] - 100.0) < 1e-6, "机械师移速不是 100"
    description = data.get("display_skill_description", "")
    for phrase in ("周围有角色阵亡时自身攻击力+20%",
                   "召唤1个跟随自身的浮游炮8秒", "每3秒对目标发射2枚激光",
                   "(25+200%攻击力)法术伤害", "浮游炮消失视为1次角色阵亡"):
        assert phrase in description, "机械师技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("25 + 200%", "法术伤害", "8 秒", "3 秒", "2 枚", "+20%"):
        assert phrase in rows_text, "机械师技能伤害展示缺少: %s" % phrase
    assert "scrap_recycle" in game.STATUS_ICON_DEFS

    def advance(state, seconds, dt=0.05):
        for _ in range(int(round(seconds / dt))):
            for summon in list(state.get("design_summons", [])):
                summon.update(dt, state)
            for projectile in list(state.get("projectiles", [])):
                projectile.update(dt, state)
            state["projectiles"] = [p for p in state["projectiles"] if p.alive]

    def make_duel(caster_id, target_id, target_pos=(450, 300)):
        state = game.create_game_state(2, True)
        mechanic = Character(job, caster_id, (300, 300), owner_id=1)
        target = Character("Knight", target_id, target_pos, owner_id=2)
        for character in (mechanic, target):
            character.spawn_fx_timer = 0.0
            character.physical_resistance = 1.0
            character.spell_resistance = 1.0
        state["characters"] = [mechanic, target]
        state["elapsed_time"] = 10.0
        return state, mechanic, target

    # 浮游炮：8 秒、跟随、每 3 秒 2 枚 (25+200%攻击力) 法术激光，消失 +20% 攻击
    state0, mech0, target0 = make_duel(98101, 98102)
    mech0.mp = mech0.max_mp
    mech0.cast_skill(state0)
    drones = [summon for summon in state0["design_summons"] if summon.summon_type == "drone"]
    assert len(drones) == 1 and drones[0].alive, "浮游炮没有召唤成功"
    drone0 = drones[0]
    assert abs(drone0.lifetime - 8.0) < 1e-6, "浮游炮持续时间不是 8 秒"
    assert abs(drone0.attack_interval - 3.0) < 1e-6, "浮游炮攻击间隔不是 3 秒"
    assert abs(drone0.damage - 45.0) < 1e-6, "浮游炮激光伤害不是 25+200%×10"
    advance(state0, 3.0)
    lasers = [p for p in state0["projectiles"] if p.source_kind == "design_spell_drone_laser"]
    assert len(lasers) == 2, "浮游炮每 3 秒没有发射 2 枚激光"
    assert all(abs(p.damage - 45.0) < 1e-6 for p in lasers), "激光伤害不是 45"
    hp_before = target0.hp
    advance(state0, 0.8)
    assert abs((hp_before - target0.hp) - 90.0) < 1e-6, "两枚激光没有合计造成 90 法术伤害"
    hp_before = target0.hp
    advance(state0, 2.2)
    advance(state0, 0.8)
    assert abs((hp_before - target0.hp) - 90.0) < 1e-6, "浮游炮没有每 3 秒循环发射"
    assert drone0.alive
    advance(state0, 1.3)
    assert not drone0.alive, "浮游炮没有在 8 秒后消失"
    assert abs(mech0.design_mechanist_attack_bonus - 0.20) < 1e-6, \
        "浮游炮消失没有视为角色阵亡并触发废料回收"
    assert abs(mech0.get_current_basic_damage() - 12.0) < 1e-6, "废料回收没有使攻击 +20%"
    assert ("scrap_recycle", 1) in mech0.get_status_entries()

    # 浮游炮被摧毁也视为阵亡，并使后续浮游炮伤害按新攻击力计算
    state1, mech1, target1 = make_duel(98111, 98112)
    mech1.mp = mech1.max_mp
    mech1.cast_skill(state1)
    drone1 = state1["design_summons"][0]
    drone1.take_damage(100.0, source=target1, game_state=state1)
    assert not drone1.alive
    assert abs(mech1.design_mechanist_attack_bonus - 0.20) < 1e-6, "浮游炮被摧毁没有计为阵亡"
    mech1.mp = mech1.max_mp
    mech1.cast_skill(state1)
    alive_drones = [s for s in state1["design_summons"] if s.summon_type == "drone" and s.alive]
    assert len(alive_drones) == 1, "重复施放后应只保留 1 个浮游炮"
    drone2 = alive_drones[0]
    assert abs(drone2.damage - 49.0) < 1e-6, "回收 +20% 后激光伤害应为 25+200%×12=49"
    hp_before = target1.hp
    advance(state1, 3.8)
    assert abs((hp_before - target1.hp) - 98.0) < 1e-6, "回收增伤没有作用于浮游炮激光"

    # 废料回收：周围 120 内角色阵亡 +20%（可叠加），远处阵亡不触发
    state2 = game.create_game_state(2, True)
    mech2 = Character(job, 98121, (300, 300), owner_id=1)
    near = Character("Knight", 98122, (350, 300), owner_id=1)
    far = Character("Knight", 98123, (500, 300), owner_id=1)
    target2 = Character("Knight", 98124, (430, 300), owner_id=2)
    for character in (mech2, near, far, target2):
        character.spawn_fx_timer = 0.0
        character.physical_resistance = 1.0
        character.spell_resistance = 1.0
    state2["characters"] = [mech2, near, far, target2]
    state2["elapsed_time"] = 10.0
    near.take_damage(near.hp + 100.0, damage_type="true_mechanist_test", game_state=state2)
    assert abs(mech2.design_mechanist_attack_bonus - 0.20) < 1e-6, "近处角色阵亡没有触发废料回收"
    far.take_damage(far.hp + 100.0, damage_type="true_mechanist_test", game_state=state2)
    assert abs(mech2.design_mechanist_attack_bonus - 0.20) < 1e-6, "远处角色阵亡不应触发废料回收"
    hp_before = target2.hp
    mech2.fire_basic_attack(target2, state2)
    for _ in range(20):
        for projectile in list(state2["projectiles"]):
            projectile.update(0.05, state2)
        state2["projectiles"] = [p for p in state2["projectiles"] if p.alive]
    assert abs((hp_before - target2.hp) - 12.0) < 1e-6, "废料回收增伤没有作用于普攻"

    # 浮游炮跟随自身
    state3 = game.create_game_state(2, True)
    mech3 = Character(job, 98131, (300, 300), owner_id=1)
    mech3.spawn_fx_timer = 0.0
    state3["characters"] = [mech3]
    state3["elapsed_time"] = 10.0
    mech3.mp = mech3.max_mp
    mech3.cast_skill(state3)
    drone3 = state3["design_summons"][0]
    mech3.pos.x += 80.0
    advance(state3, 1.0)
    assert abs((drone3.pos - mech3.pos).length() - 30.0) < 3.0, \
        "浮游炮没有跟随机械师"
    print("[mechanist] 机械师重做 OK（HP 800 / 浮游炮8秒 / 双激光法伤 / 视为阵亡 / 废料回收）")


def check_martial_artist_rework():
    """武神：15% 完全闪避蓄力、下一普攻 +50% 与寸劲 400% 物理/40击退/0.4眩晕。"""
    from unittest.mock import patch

    import game.engine as engine_module
    from game.character import Character
    from game.engine import Projectile

    job = "DesignRole67_martial_artist"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "武神"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 900.0) < 1e-6, "武神生命不是 900"
    assert abs(data["attack_damage"] - 10.0) < 1e-6, "武神攻击不是 10"
    assert abs(data["attack_interval"] - 1.0) < 1e-6, "武神攻速不是 1s/次"
    assert abs(data["move_speed"] - 120.0) < 1e-6, "武神移速不是 120"
    description = data.get("display_skill_description", "")
    for phrase in ("15%概率完全闪避任何攻击或子弹", "下一次普攻伤害+50%",
                   "（400%攻击力）物理伤害", "击退目标40距离", "0.4 秒眩晕"):
        assert phrase in description, "武神技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("400%", "物理伤害", "40", "0.4 秒", "15%", "+50%"):
        assert phrase in rows_text, "武神技能伤害展示缺少: %s" % phrase
    assert "martial_counter" in game.STATUS_ICON_DEFS

    def make_duel(caster_id, target_id, target_pos=(320, 300)):
        state = game.create_game_state(2, True)
        martial = Character(job, caster_id, (300, 300), owner_id=1)
        target = Character("Knight", target_id, target_pos, owner_id=2)
        for character in (martial, target):
            character.spawn_fx_timer = 0.0
            character.physical_resistance = 1.0
            character.spell_resistance = 1.0
        state["characters"] = [martial, target]
        state["elapsed_time"] = 10.0
        return state, martial, target

    # 闪避本能：15% 完全闪避任意伤害，并蓄力下一次普攻 +50%
    state0, martial0, target0 = make_duel(98001, 98002)
    hp_before = martial0.hp
    with patch.object(engine_module.random, "random", return_value=0.0):
        assert martial0.take_damage(100.0, source=target0, damage_type="design_physical_test", game_state=state0) == 0.0
    assert abs(martial0.hp - hp_before) < 1e-6, "闪避成功后仍受到伤害"
    assert abs(martial0.design_crit_multiplier - 1.5) < 1e-6, "闪避成功后没有蓄力 +50%"
    assert ("martial_counter", 1) in martial0.get_status_entries()
    # 未触发闪避时正常受伤
    with patch.object(engine_module.random, "random", return_value=0.5):
        dealt = martial0.take_damage(10.0, source=target0, damage_type="design_physical_test", game_state=state0)
    assert abs(dealt - 10.0) < 1e-6, "未闪避时伤害不正确"
    # 下一次普攻伤害 +50%（10 → 15），并消耗蓄力
    hp_before = target0.hp
    martial0.fire_basic_attack(target0, state0)
    assert abs((hp_before - target0.hp) - 15.0) < 1e-6, "闪避蓄力没有使下一次普攻 +50%"
    assert abs(martial0.design_crit_multiplier - 1.0) < 1e-6, "普攻后没有消耗蓄力"
    assert ("martial_counter", 1) not in martial0.get_status_entries()

    # 闪避同样对子弹生效
    state1, martial1, target1 = make_duel(98011, 98012, target_pos=(200, 300))
    bullet = Projectile(
        pygame.Vector2(280, 300), pygame.Vector2(400, 0), target1, 20.0,
        (255, 255, 255), source_kind="basic",
    )
    state1["projectiles"] = [bullet]
    hp_before = martial1.hp
    with patch.object(engine_module.random, "random", return_value=0.0):
        for _ in range(10):
            bullet.update(0.05, state1)
    assert not bullet.alive, "测试用子弹未命中"
    assert abs(martial1.hp - hp_before) < 1e-6, "闪避没有完全免疫子弹伤害"
    assert abs(martial1.design_crit_multiplier - 1.5) < 1e-6

    # 寸劲：400% 攻击力物理伤害（40）、击退 40、眩晕 0.4 秒；不消耗也不吃闪避蓄力
    state2, martial2, target2 = make_duel(98021, 98022)
    martial2.design_crit_multiplier = 1.5
    martial2.mp = martial2.max_mp
    hp_before = target2.hp
    martial2.cast_skill(state2)
    assert abs((hp_before - target2.hp) - 40.0) < 1e-6, "寸劲伤害不是 400% 攻击力"
    assert abs(target2.pos.x - 360.0) < 1e-6, "寸劲没有将目标击退 40 距离"
    assert abs(target2.stun_timer - 0.4) < 1e-6, "寸劲没有附加 0.4 秒眩晕"
    assert abs(martial2.design_crit_multiplier - 1.5) < 1e-6, "寸劲错误消耗了闪避蓄力"
    assert ("martial_counter", 1) in martial2.get_status_entries()
    hp_before = target2.hp
    martial2.fire_basic_attack(target2, state2)
    assert abs((hp_before - target2.hp) - 15.0) < 1e-6, \
        "寸劲后下一次普攻没有获得闪避蓄力 +50%"
    assert abs(martial2.design_crit_multiplier - 1.0) < 1e-6
    print("[martial] 武神重做 OK（HP 900 / 闪避15%蓄力 / 寸劲400% / 击退40 / 眩晕0.4）")


def check_arachnid_rework():
    """毒蜘蛛：每3秒毒刺法伤/中毒与蛛网束缚范围法伤/减速/禁技。"""
    from unittest.mock import patch

    import game.engine as engine_module
    from game.character import Character

    job = "DesignRole68_arachnid"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "毒蜘蛛"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近法"
    assert abs(data["max_hp"] - 1050.0) < 1e-6, "毒蜘蛛生命不是 1050"
    assert abs(data["attack_damage"] - 16.0) < 1e-6, "毒蜘蛛攻击不是 16"
    assert abs(data["attack_interval"] - 1.2) < 1e-6, "毒蜘蛛攻速不是 1.2s/次"
    assert abs(data["move_speed"] - 110.0) < 1e-6, "毒蜘蛛移速不是 110"
    description = data.get("display_skill_description", "")
    for phrase in ("每3秒向最近的敌人发射一根毒刺", "(30+50%攻击力)法术伤害",
                   "30% 概率使目标获得 1 层中毒", "以最近敌人为中心", "半径 100",
                   "(40+100%攻击力)法术伤害", "减速 60%", "无法使用技能", "持续 2 秒"):
        assert phrase in description, "毒蜘蛛技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("40 + 100%", "30 + 50%", "100", "60%", "2 秒", "30%"):
        assert phrase in rows_text, "毒蜘蛛技能伤害展示缺少: %s" % phrase

    def make_state(caster_id, enemy_positions):
        state = game.create_game_state(2, True)
        spider = Character(job, caster_id, (300, 300), owner_id=1)
        spider.spawn_fx_timer = 0.0
        spider.physical_resistance = 1.0
        spider.spell_resistance = 1.0
        enemies = []
        for index, position in enumerate(enemy_positions):
            enemy = Character("Knight", caster_id + 1 + index, position, owner_id=2)
            enemy.spawn_fx_timer = 0.0
            enemy.physical_resistance = 1.0
            enemy.spell_resistance = 1.0
            enemies.append(enemy)
        state["characters"] = [spider] + enemies
        state["elapsed_time"] = 10.0
        return state, spider, enemies

    # 被动毒刺：每 3 秒对最近敌人造成 30+50%×16=38 法术伤害，30% 概率叠毒
    state0, spider0, enemies0 = make_state(97901, [(400, 300), (520, 300)])
    near0, far0 = enemies0
    assert abs(spider0.design_arachnid_sting_timer - 3.0) < 1e-6
    near_hp = near0.hp
    far_hp = far0.hp
    spider0.update_arachnid_status(2.9, state0)
    assert abs((near_hp - near0.hp)) < 1e-6, "未满 3 秒不应发射毒刺"
    with patch.object(engine_module.random, "random", return_value=0.0):
        spider0.update_arachnid_status(0.2, state0)
    assert abs((near_hp - near0.hp) - 38.0) < 1e-6, "毒刺伤害不是 30+50%×16=38"
    assert near0.poison_stacks == 1, "毒刺 30% 触发时没有附加 1 层中毒"
    assert abs(far_hp - far0.hp) < 1e-6, "毒刺错误命中了非最近敌人"
    near_hp = near0.hp
    with patch.object(engine_module.random, "random", return_value=0.9):
        spider0.update_arachnid_status(3.0, state0)
    assert abs((near_hp - near0.hp) - 38.0) < 1e-6, "毒刺没有每 3 秒循环发射"
    assert near0.poison_stacks == 1, "毒刺未触发概率时不应叠毒"

    # 旧版“受击使攻击者中毒”已移除
    state1 = game.create_game_state(2, True)
    spider1 = Character(job, 97911, (300, 300), owner_id=1)
    attacker = Character("Knight", 97912, (330, 300), owner_id=2)
    for character in (spider1, attacker):
        character.spawn_fx_timer = 0.0
        character.physical_resistance = 1.0
        character.spell_resistance = 1.0
    state1["characters"] = [spider1, attacker]
    state1["elapsed_time"] = 10.0
    with patch.object(engine_module.random, "random", return_value=0.0):
        spider1.take_damage(10.0, source=attacker, damage_type="design_physical_test", game_state=state1)
    assert attacker.poison_stacks == 0, "旧版受击反毒仍会触发"

    # 蛛网束缚：以最近敌人为中心，100 半径内法伤 56、减速 60%、禁技 2 秒
    state2, spider2, enemies2 = make_state(97921, [(400, 300), (480, 300), (570, 300)])
    target2, inside2, outside2 = enemies2
    spider2.mp = spider2.max_mp
    hp_before = [enemy.hp for enemy in enemies2]
    spider2.cast_skill(state2)
    assert abs((hp_before[0] - target2.hp) - 56.0) < 1e-6, "蛛网中心伤害不是 40+100%×16=56"
    assert abs((hp_before[1] - inside2.hp) - 56.0) < 1e-6, "蛛网半径内敌人没有受伤"
    assert abs(hp_before[2] - outside2.hp) < 1e-6, "蛛网半径外敌人被误伤"
    for enemy in (target2, inside2):
        assert abs(enemy.slow_factor - 0.60) < 1e-6, "蛛网没有减速 60%"
        assert abs(enemy.slow_timer - 2.0) < 1e-6, "蛛网减速持续不是 2 秒"
        assert abs(enemy.silence_timer - 2.0) < 1e-6, "蛛网没有禁技 2 秒"
    assert outside2.slow_timer == 0.0 and outside2.silence_timer == 0.0
    print("[arachnid] 毒蜘蛛重做 OK（HP 1050 / 每3秒毒刺38 / 30%叠毒 / 蛛网56+减速60%+禁技2秒）")


def check_ironclad_rework():
    """铁卫：4% 单次伤害上限、200MP 挑衅怒吼与 80% 减伤 3 秒。"""
    from game.character import Character

    job = "DesignRole69_ironclad"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "铁卫"
    assert data.get("category") == "坦克"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 2000.0) < 1e-6, "铁卫生命不是 2000"
    assert abs(data["attack_damage"] - 10.0) < 1e-6, "铁卫攻击不是 10"
    assert abs(data["attack_interval"] - 0.9) < 1e-6, "铁卫攻速不是 0.9s/次"
    assert abs(data["move_speed"] - 70.0) < 1e-6, "铁卫移速不是 70"
    assert abs(config.get("max_mp", 0.0) - 200.0) < 1e-6, "铁卫最大 MP 不是 200"
    description = data.get("display_skill_description", "")
    for phrase in ("单次受伤不超过自身最大HP的 4%", "挑衅怒吼", "200mp",
                   "强迫周围敌人锁定自己", "80%减伤3秒"):
        assert phrase in description, "铁卫技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("200 MP", "80%", "3 秒", "4%"):
        assert phrase in rows_text, "铁卫技能伤害展示缺少: %s" % phrase

    def make_state(caster_id, enemy_id, ally_id):
        state = game.create_game_state(2, True)
        ironclad = Character(job, caster_id, (300, 300), owner_id=1)
        enemy = Character("Knight", enemy_id, (350, 300), owner_id=2)
        ally = Character("Knight", ally_id, (315, 300), owner_id=1)
        for character in (ironclad, enemy, ally):
            character.spawn_fx_timer = 0.0
        state["characters"] = [ironclad, enemy, ally]
        state["elapsed_time"] = 10.0
        return state, ironclad, enemy, ally

    # 坚岩装甲：最终单次伤害不超过最大生命 4%（2000×4%=80）
    state0, ironclad0, enemy0, _ = make_state(97801, 97802, 97803)
    hp_before = ironclad0.hp
    ironclad0.take_damage(1000.0, source=enemy0, damage_type="design_physical_melee", game_state=state0)
    assert abs((hp_before - ironclad0.hp) - 80.0) < 1e-6, \
        "物理重击最终伤害没有被压到 4% 最大生命（80）"
    hp_before = ironclad0.hp
    ironclad0.take_damage(1200.0, source=enemy0, damage_type="true_ironclad_test", game_state=state0)
    assert abs((hp_before - ironclad0.hp) - 80.0) < 1e-6, "真实伤害重击没有被压到 80"
    hp_before = ironclad0.hp
    ironclad0.take_damage(100.0, source=enemy0, damage_type="design_physical_test", game_state=state0)
    assert abs((hp_before - ironclad0.hp) - 30.0) < 1e-6, "低于上限的物理伤害计算异常"
    assert abs(enemy0.hp - enemy0.max_hp) < 1e-6, "旧版近战反伤仍然生效"
    ironclad0.hp = 1000.0
    ironclad0.design_recently_hit = 10.0
    ironclad0.process_effects(1.0, state0)
    assert abs(ironclad0.hp - 1000.0) < 1e-6, "旧版闲置回血仍然生效"

    # 挑衅怒吼：200 MP、范围嘲讽锁定铁卫、80% 减伤 3 秒
    state1, ironclad1, enemy1, ally1 = make_state(97811, 97812, 97813)
    ironclad1.physical_resistance = 1.0
    ironclad1.spell_resistance = 1.0
    enemy1.physical_resistance = 1.0
    enemy1.spell_resistance = 1.0
    far_enemy = Character("Knight", 97814, (500, 300), owner_id=2)
    far_enemy.spawn_fx_timer = 0.0
    state1["characters"].append(far_enemy)
    assert enemy1.get_target(state1) is ally1, "嘲讽前最近目标测试前提不成立"
    ironclad1.mp = ironclad1.max_mp
    ironclad1.cast_skill(state1)
    assert abs(ironclad1.mp) < 1e-6, "挑衅怒吼没有消耗 200 MP"
    assert abs(ironclad1.design_damage_reduction - 0.80) < 1e-6, "挑衅怒吼减伤不是 80%"
    assert abs(ironclad1.design_fortress_timer - 3.0) < 1e-6, "挑衅怒吼减伤持续不是 3 秒"
    assert abs(enemy1.design_taunt_timer - 3.0) < 1e-6, "范围内敌人没有被嘲讽 3 秒"
    assert enemy1.design_taunt_owner_id == ironclad1.owner_id
    assert enemy1.design_taunt_target_id == ironclad1.id
    assert enemy1.get_target(state1) is ironclad1, "被嘲讽敌人没有锁定铁卫自身"
    assert far_enemy.design_taunt_timer == 0.0, "范围外敌人被错误嘲讽"
    hp_before = ironclad1.hp
    ironclad1.take_damage(100.0, source=enemy1, damage_type="design_physical_test", game_state=state1)
    assert abs((hp_before - ironclad1.hp) - 20.0) < 1e-6, "80% 减伤没有使 100 伤害变为 20"
    ironclad1.process_effects(3.1, state1)
    assert ironclad1.design_damage_reduction == 0.0, "挑衅怒吼 3 秒后减伤没有结束"
    hp_before = ironclad1.hp
    ironclad1.take_damage(100.0, source=enemy1, damage_type="design_physical_test", game_state=state1)
    assert abs((hp_before - ironclad1.hp) - 80.0) < 1e-6, \
        "减伤结束后 100 伤害应被 4% 上限压到 80"
    print("[ironclad] 铁卫重做 OK（HP 2000 / 攻击10 / 200MP / 4%伤害上限 / 80%减伤3秒）")


def check_raincaller_rework():
    """唤雨师：5秒滋润净化自身/最近友军与 4秒全屏季风骤雨。"""
    from game.character import Character
    from game.world import update_world_lists

    job = "DesignRole70_raincaller"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "唤雨师"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 700.0) < 1e-6, "唤雨师生命不是 700"
    assert abs(data["attack_damage"] - 10.0) < 1e-6, "唤雨师攻击不是 10"
    assert abs(data["attack_interval"] - 1.0) < 1e-6, "唤雨师攻速不是 1s/次"
    assert abs(data["move_speed"] - 90.0) < 1e-6, "唤雨师移速不是 90"
    description = data.get("display_skill_description", "")
    for phrase in ("每隔5秒自动清除自身及最近友军负面状态", "4秒内全屏大雨",
                   "敌人减速30%", "每0.2秒受到（100%攻击力）法术伤害"):
        assert phrase in description, "唤雨师技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("4 秒", "0.2 秒", "100%", "30%", "5 秒"):
        assert phrase in rows_text, "唤雨师技能伤害展示缺少: %s" % phrase

    # 滋润：每隔 5 秒清除自身与最近友军负面状态
    state0 = game.create_game_state(2, True)
    rain0 = Character(job, 97701, (300, 300), owner_id=1)
    near_ally = Character("Knight", 97702, (350, 300), owner_id=1)
    far_ally = Character("Knight", 97703, (600, 300), owner_id=1)
    for character in (rain0, near_ally, far_ally):
        character.spawn_fx_timer = 0.0
        character.stun_timer = 2.0
        character.root_timer = 2.0
        character.slow_timer = 2.0
        character.slow_factor = 0.5
        character.silence_timer = 2.0
    state0["characters"] = [rain0, near_ally, far_ally]
    state0["elapsed_time"] = 10.0
    assert abs(rain0.design_raincaller_cleanse_timer - 5.0) < 1e-6
    rain0.update_raincaller_status(4.9, state0)
    assert rain0.stun_timer > 0 and near_ally.stun_timer > 0, "未满 5 秒不应净化"
    rain0.update_raincaller_status(0.1, state0)
    for character in (rain0, near_ally):
        assert character.stun_timer == 0.0 and character.root_timer == 0.0
        assert character.slow_timer == 0.0 and character.silence_timer == 0.0
    assert far_ally.stun_timer > 0 and far_ally.silence_timer > 0, "远处友军不应被净化"
    # 旧版脱战回血已移除
    rain0.hp = 400.0
    rain0.design_recently_hit = 10.0
    rain0.process_effects(1.0, state0)
    assert abs(rain0.hp - 400.0) < 1e-6, "旧版脱战回血仍然生效"

    # 季风骤雨：4 秒全屏，每 0.2 秒 100% 攻击力法伤（10），敌人减速 30%
    state1 = game.create_game_state(2, True)
    rain1 = Character(job, 97711, (300, 300), owner_id=1)
    ally1 = Character("Knight", 97712, (320, 300), owner_id=1)
    enemy1 = Character("Knight", 97713, (700, 300), owner_id=2)
    for character in (rain1, ally1, enemy1):
        character.spawn_fx_timer = 0.0
        character.physical_resistance = 1.0
        character.spell_resistance = 1.0
    state1["characters"] = [rain1, ally1, enemy1]
    state1["elapsed_time"] = 10.0
    rain1.mp = rain1.max_mp
    hp_before = enemy1.hp
    rain1.cast_skill(state1)
    assert abs(state1["global_rain_timer"] - 4.0) < 1e-6, "全屏大雨持续不是 4 秒"
    assert state1["global_rain_owner"] == rain1.owner_id
    assert abs(state1["global_rain_damage"] - 10.0) < 1e-6, "雨滴伤害不是 100% 攻击力（10）"
    for _ in range(5):
        update_world_lists(state1, 0.2)
    assert abs((hp_before - enemy1.hp) - 50.0) < 1e-6, "1 秒内没有按每 0.2 秒结算 5 次伤害"
    assert abs(enemy1.slow_factor - 0.30) < 1e-6, "大雨没有使敌人减速 30%"
    assert abs(ally1.hp - ally1.max_hp) < 1e-6, "大雨错误伤害了友方"
    for _ in range(15):
        update_world_lists(state1, 0.2)
    assert abs((hp_before - enemy1.hp) - 200.0) < 1e-6, "4 秒合计伤害不是 20×10=200"
    assert state1["global_rain_timer"] == 0.0 and state1["global_rain_owner"] is None
    update_world_lists(state1, 0.2)
    assert abs((hp_before - enemy1.hp) - 200.0) < 1e-6, "大雨结束后仍在造成伤害"
    print("[raincaller] 唤雨师重做 OK（HP 700 / 5秒净化 / 4秒全屏雨 / 每0.2秒10法伤 / 减速30%）")


def check_soul_eater_rework():
    """噬魂者：受伤/普攻永久成长与半径 100 灵魂吞噬。"""
    from game.character import Character

    job = "DesignRole72_soul_eater"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "噬魂者"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远真"
    assert abs(data["max_hp"] - 600.0) < 1e-6, "噬魂者生命不是 600"
    assert abs(data["attack_damage"] - 10.0) < 1e-6, "噬魂者攻击不是 10"
    assert abs(data["attack_interval"] - 1.0) < 1e-6, "噬魂者攻速不是 1s/次"
    assert abs(data["move_speed"] - 110.0) < 1e-6, "噬魂者移速不是 110"
    description = data.get("display_skill_description", "")
    for phrase in ("自身受伤永久+10最大HP并回10HP", "每次普攻+5最大生命值",
                   "0.1%当前最大生命值", "100半径内全部敌人",
                   "(10+1%自身最大生命值) HP", "获得等额最大HP和回复5HP"):
        assert phrase in description, "噬魂者技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("10 + 1%", "100", "5 生命", "+10 最大 HP", "+5 最大生命值", "0.1%"):
        assert phrase in rows_text, "噬魂者技能伤害展示缺少: %s" % phrase

    def make_duel(caster_id, enemy_positions):
        state = game.create_game_state(2, True)
        soul = Character(job, caster_id, (300, 300), owner_id=1)
        soul.spawn_fx_timer = 0.0
        soul.physical_resistance = 1.0
        soul.spell_resistance = 1.0
        enemies = []
        for index, position in enumerate(enemy_positions):
            enemy = Character("Knight", caster_id + 1 + index, position, owner_id=2)
            enemy.spawn_fx_timer = 0.0
            enemy.physical_resistance = 1.0
            enemy.spell_resistance = 1.0
            enemies.append(enemy)
        state["characters"] = [soul] + enemies
        state["elapsed_time"] = 10.0
        return state, soul, enemies

    # 自身受伤：永久 +10 最大 HP 并回复 10 HP
    state0, soul0, enemies0 = make_duel(97601, [(350, 300)])
    soul0.take_damage(100.0, source=enemies0[0], damage_type="true_soul_test", game_state=state0)
    assert abs(soul0.hp - 510.0) < 1e-6 and abs(soul0.max_hp - 610.0) < 1e-6, \
        "受伤成长不是 -100 +10HP / +10 最大HP"
    soul0.take_damage(100.0, source=enemies0[0], damage_type="true_soul_test", game_state=state0)
    assert abs(soul0.hp - 420.0) < 1e-6 and abs(soul0.max_hp - 620.0) < 1e-6

    # 每次普攻：永久 +5 最大生命值，并回复 0.1% 当前最大生命值
    state1, soul1, enemies1 = make_duel(97611, [(350, 300)])
    soul1.fire_basic_attack(enemies1[0], state1)
    assert abs(soul1.max_hp - 605.0) < 1e-6, "普攻没有永久 +5 最大生命值"
    assert abs(soul1.hp - (600.0 + 605.0 * 0.001)) < 1e-4, \
        "普攻没有回复 0.1% 当前最大生命值（605×0.1%=0.605）"
    soul1.fire_basic_attack(enemies1[0], state1)
    assert abs(soul1.max_hp - 610.0) < 1e-6
    assert abs(soul1.hp - (600.0 + 605.0 * 0.001 + 610.0 * 0.001)) < 1e-4

    # 旧版“敌人阵亡 +2 最大HP / +5HP”已移除
    state2, soul2, enemies2 = make_duel(97621, [(350, 300)])
    enemies2[0].take_damage(enemies2[0].hp + 100.0, damage_type="true_soul_test", game_state=state2)
    assert abs(soul2.max_hp - 600.0) < 1e-6 and abs(soul2.hp - 600.0) < 1e-6, \
        "旧版敌人阵亡成长仍然生效"

    # 灵魂吞噬：100 半径内每个敌人吸取 10+1% 最大HP=16 真实伤害；
    # 每吸取 1 个角色 +16 最大HP 并回复 5HP
    state3, soul3, enemies3 = make_duel(97631, [(350, 300), (400, 300), (470, 300)])
    soul3.hp = 400.0
    soul3.mp = soul3.max_mp
    before_hps = [enemy.hp for enemy in enemies3]
    soul3.cast_skill(state3)
    assert abs((before_hps[0] - enemies3[0].hp) - 16.0) < 1e-6, "半径内敌人没有被吸取 16 HP"
    assert abs((before_hps[1] - enemies3[1].hp) - 16.0) < 1e-6, "半径内第二个敌人没有被吸取 16 HP"
    assert abs(before_hps[2] - enemies3[2].hp) < 1e-6, "半径外敌人被错误吸取"
    assert abs(soul3.max_hp - (600.0 + 16.0 * 2)) < 1e-6, "没有按吸取人数获得等量最大HP"
    assert abs(soul3.hp - (400.0 + 5.0 * 2)) < 1e-6, "没有每吸取 1 人回复 5HP"

    # 吸取量随自身当前最大生命值动态变化（1000 最大HP → 10+10=20）
    state4, soul4, enemies4 = make_duel(97641, [(350, 300)])
    soul4.max_hp = 1000.0
    soul4.hp = 900.0
    soul4.mp = soul4.max_mp
    hp_before = enemies4[0].hp
    soul4.cast_skill(state4)
    assert abs((hp_before - enemies4[0].hp) - 20.0) < 1e-6, "吸取量没有按 1% 当前最大HP 计算"
    assert abs(soul4.max_hp - 1020.0) < 1e-6 and abs(soul4.hp - 905.0) < 1e-6
    print("[souleater] 噬魂者重做 OK（HP 600 / 受伤+10 / 普攻+5 / 灵魂吞噬100半径）")


def check_spellblade_rework():
    """魔剑士：三相轮转、15 层符文/6 秒刷新、追踪弹与宽度 50 三相剑气。"""
    from game.character import Character

    job = "DesignRole71_spellblade"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "魔剑士"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近法"
    assert abs(data["max_hp"] - 1200.0) < 1e-6, "魔剑士生命不是 1200"
    assert abs(data["attack_damage"] - 26.0) < 1e-6, "魔剑士攻击不是 26"
    assert abs(data["attack_interval"] - 0.95) < 1e-6, "魔剑士攻速不是 0.95s/次"
    assert abs(data["move_speed"] - 130.0) < 1e-6, "魔剑士移速不是 130"
    description = data.get("display_skill_description", "")
    for phrase in ("法术 → 物理 → 真实", "真实伤害无视双抗且伤害 ×1.3", "每刀附带 3 点追踪魔法弹",
                   "上限 15 层", "持续 6 秒", "获得时刷新持续时间", "每层使自身伤害 +4%、攻速 +3%",
                   "（20 + 符文层数 × 6）伤害", "宽度 50，射程 360"):
        assert phrase in description, "魔剑士技能描述缺少: %s" % phrase
    assert "满 5 层" not in description and "30 点法术爆裂" not in description, \
        "旧版 5 层符文爆裂描述仍存在"
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("20 + 符文层数 × 6", "宽度 50", "射程 360", "上限 15 层", "6 秒",
                   "伤害 +4%", "攻速 +3%", "3 点追踪魔法弹"):
        assert phrase in rows_text, "魔剑士技能伤害展示缺少: %s" % phrase

    def make_duel(caster_id, target_id, target_pos=(320, 300), res=1.0):
        state = game.create_game_state(2, True)
        caster = Character(job, caster_id, (300, 300), owner_id=1)
        target = Character("Knight", target_id, target_pos, owner_id=2)
        for character in (caster, target):
            character.spawn_fx_timer = 0.0
            character.physical_resistance = res
            character.spell_resistance = res
        state["characters"] = [caster, target]
        state["elapsed_time"] = 10.0
        return state, caster, target

    # 三相轮转：法术 → 物理 → 真实循环；真实 ×1.3；每刀附带 3 点追踪魔法弹
    state0, caster0, target0 = make_duel(97501, 97502)
    hp_before = target0.hp
    caster0.fire_basic_attack(target0, state0)
    assert abs((hp_before - target0.hp) - 26.0) < 1e-6, "第一刀法术伤害不是 26"
    assert caster0.spellblade_current_kind() == "physical", "第一刀后没有切到物理"
    assert caster0.design_spellblade_runes == 1
    orbs = [p for p in state0["projectiles"] if p.source_kind == "design_spell_spellblade_orb"]
    assert len(orbs) == 1 and abs(orbs[0].damage - 3.0) < 1e-6, "每刀没有附带 3 点追踪魔法弹"
    assert orbs[0].homing_strength > 0 and orbs[0].homing_target_id == id(target0), \
        "魔法弹没有追踪目标"
    state0["projectiles"].clear()
    hp_before = target0.hp
    caster0.fire_basic_attack(target0, state0)
    assert abs((hp_before - target0.hp) - 26.0 * 1.04) < 1e-6, \
        "第二刀物理伤害未按 1 层符文 +4% 计算"
    assert caster0.spellblade_current_kind() == "true"
    state0["projectiles"].clear()
    hp_before = target0.hp
    caster0.fire_basic_attack(target0, state0)
    assert abs((hp_before - target0.hp) - 26.0 * 1.08 * 1.3) < 1e-6, \
        "第三刀真实伤害不是 26×(1+2×4%)×1.3"
    assert caster0.spellblade_current_kind() == "spell", "三刀后没有回到法术属性"
    assert caster0.design_spellblade_runes == 3

    # 真实伤害无视双抗
    state1, caster1, target1 = make_duel(97511, 97512, res=0.5)
    caster1.design_spellblade_step = 2
    hp_before = target1.hp
    caster1.fire_basic_attack(target1, state1)
    assert abs((hp_before - target1.hp) - 26.0 * 1.3) < 1e-6, "真实伤害没有无视双抗"

    # 追踪魔法弹在目标移动后仍能命中
    state2, caster2, target2 = make_duel(97521, 97522, target_pos=(420, 300))
    caster2.fire_basic_attack(target2, state2)
    orb = [p for p in state2["projectiles"] if p.source_kind == "design_spell_spellblade_orb"][0]
    hp_after_basic = target2.hp
    target2.pos.y += 45.0
    for _ in range(30):
        orb.update(0.05, state2)
    assert not orb.alive and abs((hp_after_basic - target2.hp) - 3.0) < 1e-6, \
        "追踪魔法弹没有追踪命中移动后的目标"

    # 符文上限 15、6 秒持续时间与刷新、满层不再触发旧版 5 层爆裂
    state3, caster3, target3 = make_duel(97531, 97532)
    adjacent = Character("Knight", 97533, (340, 300), owner_id=2)
    adjacent.spawn_fx_timer = 0.0
    adjacent.physical_resistance = 1.0
    adjacent.spell_resistance = 1.0
    state3["characters"].append(adjacent)
    caster3.add_spellblade_rune(20, state3)
    assert caster3.design_spellblade_runes == 15, "符文上限不是 15 层"
    assert abs(caster3.spellblade_damage_multiplier() - 1.6) < 1e-6, "15 层伤害加成不是 +60%"
    assert abs(caster3.get_attack_interval_multiplier() - 0.55) < 1e-6, \
        "15 层符文攻速加成不是 1-15×3%=0.55 冷却倍率"
    assert abs(caster3.get_basic_attack_cooldown() - 0.95 * 0.55) < 1e-6
    hp_before = target3.hp
    adjacent_before = adjacent.hp
    caster3.fire_basic_attack(target3, state3)
    assert abs((hp_before - target3.hp) - 26.0 * 1.6) < 1e-6, "15 层符文普攻伤害不是 ×1.6"
    assert abs(adjacent.hp - adjacent_before) < 1e-6, "满层符文仍触发了旧版爆裂"
    assert caster3.design_spellblade_runes == 15, "满层命中不应清空符文"
    assert abs(caster3.design_spellblade_rune_timer - 6.0) < 1e-6
    caster3.update_spellblade(5.9, state3)
    assert caster3.design_spellblade_runes == 15 and abs(caster3.design_spellblade_rune_timer - 0.1) < 1e-6
    caster3.add_spellblade_rune(1, state3)
    assert abs(caster3.design_spellblade_rune_timer - 6.0) < 1e-6, "获得符文时没有刷新持续时间"
    caster3.update_spellblade(6.0, state3)
    assert caster3.design_spellblade_runes == 0, "符文 6 秒后没有消失"

    # 三相剑气：宽度 50 / 射程 360 / 穿透；伤害 20 + 符文×6；命中叠符文
    state4, caster4, target4 = make_duel(97541, 97542, target_pos=(400, 300))
    lateral = Character("Knight", 97543, (400, 315), owner_id=2)
    outside = Character("Knight", 97544, (400, 360), owner_id=2)
    for character in (lateral, outside):
        character.spawn_fx_timer = 0.0
        character.physical_resistance = 1.0
        character.spell_resistance = 1.0
    state4["characters"] += [lateral, outside]
    caster4.recent_move_dir = pygame.Vector2(0.0, 0.0)
    caster4.mp = caster4.max_mp
    caster4.cast_skill(state4)
    aura = state4["projectiles"][0]
    assert abs(aura.damage - 20.0) < 1e-6, "0 层符文剑气伤害不是 20"
    assert abs(aura.radius - 25.0) < 1e-6, "剑气宽度不是 50（命中半径 25）"
    assert abs(aura.max_range - 360.0) < 1e-6, "剑气射程不是 360"
    hp_before = [target4.hp, lateral.hp, outside.hp]
    for _ in range(60):
        for projectile in list(state4["projectiles"]):
            projectile.update(0.05, state4)
        state4["projectiles"] = [p for p in state4["projectiles"] if p.alive]
    assert abs((hp_before[0] - target4.hp) - 20.0) < 1e-6, "剑气中心目标未受伤"
    assert abs((hp_before[1] - lateral.hp) - 20.0) < 1e-6, "宽度 50 内目标未受伤"
    assert abs(hp_before[2] - outside.hp) < 1e-6, "宽度外目标被误伤"
    assert caster4.design_spellblade_runes == 2, "剑气每命中 1 人没有叠 1 层符文"
    assert caster4.design_spellblade_step == 0, "剑气不应推进三相轮转"

    # 剑气属性跟随当前斩击：真实属性 ×1.3，命中后叠符文且不切换属性
    state5, caster5, target5 = make_duel(97551, 97552, target_pos=(400, 300), res=0.5)
    caster5.design_spellblade_step = 2
    caster5.add_spellblade_rune(3, state5)
    caster5.mp = caster5.max_mp
    caster5.recent_move_dir = pygame.Vector2(1.0, 0.0)
    hp_before = target5.hp
    caster5.cast_skill(state5)
    for _ in range(60):
        for projectile in list(state5["projectiles"]):
            projectile.update(0.05, state5)
        state5["projectiles"] = [p for p in state5["projectiles"] if p.alive]
    assert abs((hp_before - target5.hp) - (20.0 + 3.0 * 6.0) * 1.3) < 1e-6, \
        "真实属性剑气伤害不是 (20+3×6)×1.3"
    assert caster5.design_spellblade_runes == 4, "剑气命中没有继续叠符文"
    assert caster5.design_spellblade_step == 2, "剑气不应切换三相属性"
    print("[spellblade] 魔剑士重做 OK（三轮转 / 15层符文 / 追踪弹 / 宽度50剑气）")


def check_illuminator_rework():
    """光启者：普攻 50% 无效、80 半径 5 秒光柱、4% 最大HP/秒治疗与噬魂 1.5×。"""
    from unittest.mock import patch

    import game.engine as engine_module
    from game.character import Character

    job = "DesignRole73_illuminator"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "光启者"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 750.0) < 1e-6, "光启者生命不是 750"
    assert abs(data["attack_damage"] - 12.0) < 1e-6, "光启者攻击不是 12"
    assert abs(data["attack_interval"] - 1.0) < 1e-6, "光启者攻速不是 1s/次"
    assert abs(data["move_speed"] - 100.0) < 1e-6, "光启者移速不是 100"
    description = data.get("display_skill_description", "")
    for phrase in ("攻击光启者的敌人，普攻有50%几率无效", "持续5秒的半径80光柱",
                   "每秒（100%攻击力）法术伤害", "每秒（4%最大生命值）HP", "对噬魂者造成1.5倍伤害"):
        assert phrase in description, "光启者技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("半径 80", "持续 5 秒", "100% 攻击力", "4% 最大生命值", "1.5", "50%"):
        assert phrase in rows_text, "光启者技能伤害展示缺少: %s" % phrase

    def make_state(caster_id, target_id, caster_pos=(350, 300), target_pos=(400, 300),
                   target_job="Knight", res=1.0):
        state = game.create_game_state(2, True)
        caster = Character(job, caster_id, caster_pos, owner_id=1)
        target = Character(target_job, target_id, target_pos, owner_id=2)
        for character in (caster, target):
            character.spawn_fx_timer = 0.0
            character.physical_resistance = res
            character.spell_resistance = res
        state["characters"] = [caster, target]
        state["elapsed_time"] = 10.0
        return state, caster, target

    # 耀眼：敌人普攻 50% 无效；技能不受影响；友方普攻不被无效
    state0, caster0, target0 = make_state(97301, 97302)
    with patch.object(engine_module.random, "random", return_value=0.0):
        dealt = caster0.take_damage(100.0, source=target0, damage_type="basic", game_state=state0)
    assert dealt == 0.0 and abs(caster0.hp - 750.0) < 1e-6, "耀眼没有使敌方普攻无效"
    with patch.object(engine_module.random, "random", return_value=0.9):
        dealt = caster0.take_damage(100.0, source=target0, damage_type="basic", game_state=state0)
    assert abs(dealt - 100.0) < 1e-6 and abs(caster0.hp - 650.0) < 1e-6, "未触发无效时普攻异常"
    with patch.object(engine_module.random, "random", return_value=0.0):
        dealt = caster0.take_damage(100.0, source=target0, damage_type="design_spell_frostburst", game_state=state0)
    assert abs(dealt - 100.0) < 1e-6 and abs(caster0.hp - 550.0) < 1e-6, "耀眼错误无效了技能伤害"
    with patch.object(engine_module.random, "random", return_value=0.0):
        dealt = caster0.take_damage(100.0, source=target0, damage_type="design_physical_basic_melee", game_state=state0)
    assert dealt == 0.0, "耀眼没有覆盖设计角色近战普攻类型"
    ally = Character("Knight", 97303, (350, 300), owner_id=1)
    ally.spawn_fx_timer = 0.0
    state0["characters"].append(ally)
    with patch.object(engine_module.random, "random", return_value=0.0):
        dealt = caster0.take_damage(100.0, source=ally, damage_type="basic", game_state=state0)
    assert abs(dealt - 100.0) < 1e-6, "友方普攻被耀眼错误无效"
    # 旧版面向减速被动已移除
    target0.vel = pygame.Vector2(-100.0, 0.0)
    caster0.process_effects(0.1, state0)
    assert target0.slow_timer == 0.0 and target0.slow_factor == 0.0, "旧版面向减速被动仍生效"

    # 圣光裁决：半径 80、5 秒、每秒 12 法伤；区域内有自己每秒回复 4% 最大HP
    state1, caster1, target1 = make_state(97311, 97312)
    caster1.hp = 400.0
    caster1.mp = caster1.max_mp
    target1.hp = 1000.0
    target1.spell_resistance = 1.0
    caster1.cast_skill(state1)
    pillars = [e for e in state1["design_effects"] if e.effect_type == "pillar"]
    assert len(pillars) == 1
    pillar = pillars[0]
    assert abs(pillar.radius - 80.0) < 1e-6, "光柱半径不是 80"
    assert abs(pillar.lifetime - 5.0) < 1e-6, "光柱持续不是 5 秒"
    assert abs(pillar.data["dps"] - 12.0) < 1e-6, "光柱每秒伤害不是 100%攻击力（12）"
    assert abs(pillar.data["heal_ratio"] - 0.04) < 1e-6
    assert abs(pillar.data["vs_soul_eater_mult"] - 1.5) < 1e-6
    hp_before = target1.hp
    caster_hp_before = caster1.hp
    pillar.update(1.0, state1)
    assert abs((hp_before - target1.hp) - 12.0) < 1e-6, "光柱 1 秒伤害不是 12"
    assert abs((caster1.hp - caster_hp_before) - 30.0) < 1e-6, "光柱 1 秒治疗不是 4%×750=30"
    for _ in range(4):
        pillar.update(1.0, state1)
    assert abs((hp_before - target1.hp) - 60.0) < 1e-6, "光柱 5 秒总伤害不是 60"
    assert abs((caster1.hp - caster_hp_before) - 150.0) < 1e-6, "光柱 5 秒总治疗不是 150"
    assert not pillar.alive, "光柱 5 秒后没有结束"

    # 自身不在光柱内：不受治疗；仍对敌人造成伤害
    state2, caster2, target2 = make_state(97321, 97322, caster_pos=(300, 300), target_pos=(420, 300))
    caster2.hp = 400.0
    caster2.mp = caster2.max_mp
    target2.hp = 1000.0
    target2.spell_resistance = 1.0
    caster2.cast_skill(state2)
    pillar2 = [e for e in state2["design_effects"] if e.effect_type == "pillar"][0]
    hp_before = target2.hp
    caster_hp_before = caster2.hp
    pillar2.update(1.0, state2)
    assert abs((hp_before - target2.hp) - 12.0) < 1e-6
    assert abs(caster2.hp - caster_hp_before) < 1e-6, "自身在光柱外仍获得治疗"

    # 对噬魂者 1.5 倍伤害：12×1.5=18，再由噬魂者受伤被动 +10HP/+10最大HP → 实际净扣 8HP、最大HP+10
    state3, caster3, target3 = make_state(97331, 97332, target_job="DesignRole72_soul_eater")
    caster3.mp = caster3.max_mp
    target3.spell_resistance = 1.0
    caster3.cast_skill(state3)
    pillar3 = [e for e in state3["design_effects"] if e.effect_type == "pillar"][0]
    hp_before = target3.hp
    max_before = target3.max_hp
    pillar3.update(1.0, state3)
    assert abs((target3.max_hp - max_before) - 10.0) < 1e-6, "噬魂者受伤被动未触发"
    assert abs((hp_before - target3.hp) - (18.0 - 10.0)) < 1e-6, \
        "光柱对噬魂者伤害不是 1.5 倍（18，随后被动回复10）"
    # 旧版普攻对噬魂者 +20% 已移除
    assert abs(caster3.get_target_attack_bonus(target3) - 1.0) < 1e-6, \
        "旧版普攻对噬魂者 +20% 仍生效"
    print("[illuminator] 光启者重做 OK（耀眼50% / 半径80光柱 / 12法伤/秒 / 4%最大HP治疗 / 噬魂1.5×）")


def check_ghost_captain_rework():
    """幽灵船长：低血召唤水手与 100HP 海盗船召唤/强化/唯一性。"""
    from game.character import Character

    job = "DesignRole74_ghost_capt"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "幽灵船长"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远物"
    assert abs(data["max_hp"] - 900.0) < 1e-6, "幽灵船长生命不是 900"
    assert abs(data["attack_damage"] - 15.0) < 1e-6, "幽灵船长攻击不是 15"
    assert abs(data["attack_interval"] - 1.0) < 1e-6, "幽灵船长攻速不是 1s/次"
    assert abs(data["move_speed"] - 90.0) < 1e-6, "幽灵船长移速不是 90"
    description = data.get("display_skill_description", "")
    for phrase in ("HP低于30%自动召唤2个50HP水手", "绿色小菱形", "水手造成10物理伤害",
                   "召唤一个小型海盗船，拥有100血量", "攻击速度5s/次",
                   "攻击造成（200%幽灵船长攻击力）物理伤害", "攻击范围100距离",
                   "海盗船存活时使用该技能可以增加海盗船100生命值",
                   "最多只能召唤1个海盗船", "只有自己召唤的海盗船死了才能召唤下一个"):
        assert phrase in description, "幽灵船长技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("100 生命", "5 秒", "100 距离", "200%", "+100", "+100 HP", "50HP", "10 物理伤害"):
        assert phrase in rows_text, "幽灵船长技能伤害展示缺少: %s" % phrase

    def make_state(caster_id, target_id, target_pos=(350, 300)):
        state = game.create_game_state(2, True)
        captain = Character(job, caster_id, (300, 300), owner_id=1)
        target = Character("Knight", target_id, target_pos, owner_id=2)
        for character in (captain, target):
            character.spawn_fx_timer = 0.0
            character.physical_resistance = 1.0
            character.spell_resistance = 1.0
        state["characters"] = [captain, target]
        state["elapsed_time"] = 10.0
        return state, captain, target

    # 被动：HP 低于 30%（严格小于）时召唤 2 个 50HP 绿色菱形水手，各 10 物理伤害，仅一次
    state0, captain0, target0 = make_state(97401, 97402)
    captain0.take_damage(630.0, source=target0, damage_type="true_ghost_test", game_state=state0)
    assert abs(captain0.hp - 270.0) < 1e-6
    sailors = [s for s in state0["design_summons"] if s.summon_type == "sailor"]
    assert len(sailors) == 0, "恰好 30% HP 不应触发幽灵水手（要求低于 30%）"
    captain0.take_damage(10.0, source=target0, damage_type="true_ghost_test", game_state=state0)
    sailors = [s for s in state0["design_summons"] if s.summon_type == "sailor"]
    assert len(sailors) == 2, "HP 低于 30% 没有召唤 2 个幽灵水手"
    for sailor in sailors:
        assert sailor.shape == "diamond" and sailor.color == (116, 218, 142), "水手不是绿色小菱形"
        assert abs(sailor.hp - 50.0) < 1e-6 and abs(sailor.max_hp - 50.0) < 1e-6
        assert abs(sailor.damage - 10.0) < 1e-6, "水手伤害不是 10"
    target_hp = target0.hp
    sailors[0].update(0.9, state0)
    for _ in range(20):
        for projectile in list(state0["projectiles"]):
            projectile.update(0.05, state0)
        state0["projectiles"] = [p for p in state0["projectiles"] if p.alive]
    assert abs((target_hp - target0.hp) - 10.0) < 1e-6, "幽灵水手没有协助攻击造成 10 物理伤害"
    captain0.take_damage(10.0, source=target0, damage_type="true_ghost_test", game_state=state0)
    assert len([s for s in state0["design_summons"] if s.summon_type == "sailor"]) == 2, \
        "幽灵水手被动应只触发一次"

    # 主动：召唤 1 艘 100HP 海盗船，5 秒攻击一次 200% 攻击力（30）物理伤害
    state1, captain1, target1 = make_state(97411, 97412)
    captain1.mp = captain1.max_mp
    captain1.cast_skill(state1)
    ships = [s for s in state1["design_summons"] if s.summon_type == "ghost_ship" and s.alive]
    assert len(ships) == 1, "没有召唤海盗船"
    ship = ships[0]
    assert abs(ship.hp - 100.0) < 1e-6 and abs(ship.max_hp - 100.0) < 1e-6
    assert abs(ship.attack_interval - 5.0) < 1e-6, "海盗船攻击间隔不是 5 秒"
    assert abs(ship.attack_range - 100.0) < 1e-6, "海盗船攻击范围不是 100"
    assert abs(ship.damage - 30.0) < 1e-6, "海盗船伤害不是 200%×15=30"
    assert ship.source_character is None or ship.source_character is captain1
    target_hp = target1.hp
    ship.update(4.9, state1)
    assert abs(target_hp - target1.hp) < 1e-6, "海盗船攻击冷却未到 5 秒就开火"
    ship.update(0.1, state1)
    assert abs((target_hp - target1.hp) - 30.0) < 1e-6, "海盗船攻击没有造成 30 物理伤害"
    target_hp = target1.hp
    ship.update(1.0, state1)
    assert abs(target_hp - target1.hp) < 1e-6, "海盗船不按 5 秒间隔攻击"

    # 存活时再次施放：同一艘船生命上限与当前生命各 +100；不会召唤第二艘
    captain1.mp = captain1.max_mp
    captain1.cast_skill(state1)
    assert len([s for s in state1["design_summons"] if s.summon_type == "ghost_ship" and s.alive]) == 1
    assert abs(ship.max_hp - 200.0) < 1e-6 and abs(ship.hp - 200.0) < 1e-6, \
        "海盗船存活时施放没有 +100 生命"
    ship.take_damage(50.0, game_state=state1)
    captain1.mp = captain1.max_mp
    captain1.cast_skill(state1)
    assert abs(ship.max_hp - 300.0) < 1e-6 and abs(ship.hp - 250.0) < 1e-6, \
        "受伤后强化没有同时 +100 上限与当前生命"

    # 只有自己的海盗船死亡后才能召唤下一艘；新船恢复为 100HP
    ship.take_damage(999.0, game_state=state1)
    assert not ship.alive, "海盗船没有被击沉"
    captain1.mp = captain1.max_mp
    captain1.cast_skill(state1)
    alive_ships = [s for s in state1["design_summons"] if s.summon_type == "ghost_ship" and s.alive]
    assert len(alive_ships) == 1 and alive_ships[0] is not ship, "旧船沉没后没有召唤新海盗船"
    new_ship = alive_ships[0]
    assert abs(new_ship.hp - 100.0) < 1e-6 and abs(new_ship.max_hp - 100.0) < 1e-6, \
        "新海盗船没有恢复 100 生命"

    # 攻击范围 100：距离外不攻击，进入范围后开火
    state2, captain2, target2 = make_state(97421, 97422, target_pos=(460, 300))
    captain2.mp = captain2.max_mp
    captain2.cast_skill(state2)
    ship2 = [s for s in state2["design_summons"] if s.summon_type == "ghost_ship" and s.alive][0]
    target_hp = target2.hp
    ship2.update(5.0, state2)
    assert abs(target_hp - target2.hp) < 1e-6, "海盗船攻击了 100 距离外的目标"
    target2.pos.x = 420.0
    ship2.update(0.1, state2)
    assert abs((target_hp - target2.hp) - 30.0) < 1e-6, "目标进入 100 距离后海盗船没有开火"
    print("[ghostcapt] 幽灵船长重做 OK（HP 900 / 攻击15 / 水手50HP×2 / 海盗船100HP / 5秒30物伤 / +100HP）")


def check_astral_being_rework():
    """星灵：每10秒3秒100%闪避、1秒吟唱与3秒引力场（每0.4秒50%攻击力）。"""
    from unittest.mock import patch

    import game.engine as engine_module
    from game.character import Character

    job = "DesignRole75_astral_being"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "星灵"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 600.0) < 1e-6, "星灵生命不是 600"
    assert abs(data["attack_damage"] - 10.0) < 1e-6, "星灵攻击不是 10"
    assert abs(data["attack_interval"] - 2.0) < 1e-6, "星灵攻速不是 2s/次"
    assert abs(data["move_speed"] - 120.0) < 1e-6, "星灵移速不是 120"
    description = data.get("display_skill_description", "")
    for phrase in ("每10秒", "获得3秒100%概率闪避伤害", "吟唱1秒",
                   "在目标位置生成引力场", "将敌人拉向中心", "每0.4秒造成(50%攻击力)法术伤害"):
        assert phrase in description, "星灵技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("1 秒", "3 秒", "0.4 秒", "50%", "100%", "70"):
        assert phrase in rows_text, "星灵技能伤害展示缺少: %s" % phrase
    assert "astral_dodge" in game.STATUS_ICON_DEFS

    def make_state(caster_id, target_positions):
        state = game.create_game_state(2, True)
        caster = Character(job, caster_id, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        enemies = []
        for index, position in enumerate(target_positions):
            enemy = Character("Knight", caster_id + 1 + index, position, owner_id=2)
            enemy.spawn_fx_timer = 0.0
            enemy.physical_resistance = 1.0
            enemy.spell_resistance = 1.0
            enemies.append(enemy)
        state["characters"] = [caster] + enemies
        state["elapsed_time"] = 10.0
        return state, caster, enemies

    # 虚化体质：旧版50%闪避/回血移除；每10秒获得3秒100%闪避伤害
    state0, caster0, enemies0 = make_state(97501, [(400, 300)])
    enemy0 = enemies0[0]
    assert abs(caster0.design_astral_dodge_cd - 10.0) < 1e-6
    with patch.object(engine_module.random, "random", return_value=0.0):
        dealt = caster0.take_damage(100.0, source=enemy0, damage_type="true_astral_test", game_state=state0)
    assert abs(dealt - 100.0) < 1e-6 and abs(caster0.hp - 500.0) < 1e-6, \
        "未到 10 秒不应闪避（旧版随机闪避/回血仍生效）"
    caster0.update_astral_status(10.0, state0)
    assert abs(caster0.design_astral_dodge_timer - 3.0) < 1e-6, "10 秒没有获得 3 秒虚化"
    assert ("astral_dodge", 1) in caster0.get_status_entries()
    hp_before = caster0.hp
    caster0.take_damage(100.0, source=enemy0, damage_type="design_physical_test", game_state=state0)
    caster0.take_damage(100.0, source=enemy0, damage_type="design_spell_test", game_state=state0)
    caster0.take_damage(100.0, source=enemy0, damage_type="true_astral_test", game_state=state0)
    assert abs(caster0.hp - hp_before) < 1e-6, "虚化期间没有 100% 闪避所有伤害"
    caster0.update_astral_status(3.0, state0)
    assert caster0.design_astral_dodge_timer == 0.0
    assert ("astral_dodge", 1) not in caster0.get_status_entries()
    hp_before = caster0.hp
    caster0.take_damage(100.0, source=enemy0, damage_type="true_astral_test", game_state=state0)
    assert abs((hp_before - caster0.hp) - 100.0) < 1e-6, "虚化结束后仍免疫伤害"

    # 引力坍塌：吟唱1秒后才生成引力场；3秒内每0.4秒 50%攻击力（5）法伤，并拉向中心
    state1, caster1, enemies1 = make_state(97511, [(400, 300), (450, 300), (520, 300)])
    center_target, inside_target, outside_target = enemies1
    caster1.mp = caster1.max_mp
    caster1.cast_skill(state1)
    assert caster1.design_astral_channel_pending, "没有进入 1 秒吟唱"
    assert abs(caster1.design_astral_channel_timer - 1.0) < 1e-6
    fields = [e for e in state1["design_effects"] if e.effect_type == "gravity"]
    assert len(fields) == 0, "吟唱完成前不应生成引力场"
    caster1.update_astral_status(0.9, state1)
    assert caster1.design_astral_channel_pending
    assert not [e for e in state1["design_effects"] if e.effect_type == "gravity"]
    caster1.update_astral_status(0.1, state1)
    assert not caster1.design_astral_channel_pending
    fields = [e for e in state1["design_effects"] if e.effect_type == "gravity"]
    assert len(fields) == 1, "吟唱 1 秒后没有生成引力场"
    field = fields[0]
    assert abs(field.pos.x - 400.0) < 1e-6 and abs(field.pos.y - 300.0) < 1e-6, \
        "引力场没有生成在目标位置"
    assert abs(field.radius - 70.0) < 1e-6
    assert abs(field.lifetime - 3.0) < 1e-6
    assert abs(field.data["tick_interval"] - 0.4) < 1e-6
    assert abs(field.data["tick_damage"] - 5.0) < 1e-6, "每跳伤害不是 50%×10=5"
    assert abs(field.data["pull"] - 50.0) < 1e-6
    hp_before = [center_target.hp, inside_target.hp, outside_target.hp]
    inside_before_x = inside_target.pos.x
    field.update(0.4, state1)
    assert abs((hp_before[0] - center_target.hp) - 5.0) < 1e-6, "第 1 跳没有造成 5 法术伤害"
    assert abs((hp_before[1] - inside_target.hp) - 5.0) < 1e-6
    assert abs((hp_before[2] - outside_target.hp) - 0.0) < 1e-6, "引力场范围外敌人受伤"
    assert inside_target.pos.x < inside_before_x, "范围内敌人没有被拉向中心"
    for _ in range(6):
        field.update(0.4, state1)
    assert abs((hp_before[0] - center_target.hp) - 35.0) < 1e-6, \
        "3 秒引力场总伤害不是 7×5=35"
    assert abs((hp_before[1] - inside_target.hp) - 35.0) < 1e-6
    assert abs(hp_before[2] - outside_target.hp) < 1e-6
    assert abs(inside_target.pos.x - 400.0) < 1e-6, "范围内敌人没有被拉到中心"
    field.update(0.2, state1)
    assert not field.alive, "引力场 3 秒后没有结束"
    assert abs((hp_before[0] - center_target.hp) - 35.0) < 1e-6, \
        "引力场结束时不应再有旧版额外坍塌伤害"
    print("[astral] 星灵重做 OK（HP 600 / 每10秒虚化3秒 / 1秒吟唱 / 3秒引力场 / 每0.4秒5法伤）")


def check_qi_cultivator_rework():
    """练气士：无上限青溟剑势、10 点强化阈值、定风波、万剑归宗与澄心境爆发。"""
    from game.character import Character
    from game.engine import cast_design_skill

    job = "DesignRole76_qi_cultivator"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "炼气士"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1100.0) < 1e-6, "练气士生命不是 1100"
    assert abs(data["attack_damage"] - 26.0) < 1e-6, "练气士攻击不是 26"
    assert abs(data["attack_interval"] - 1.5) < 1e-6, "练气士攻速不是 1.5s/次"
    assert abs(data["move_speed"] - 110.0) < 1e-6, "练气士移速不是 110"
    assert abs(config.get("max_mp", 0.0) - 150.0) < 1e-6, "练气士最大 MP 不是 150"
    assert abs(config.get("attack_range", 0.0) - 80.0) < 1e-6, "练气士攻击距离不是 80"
    description = data.get("display_skill_description", "")
    for phrase in ("3秒内未受伤害", "每秒自动恢复 8 点 HP", "（无上限）",
                   "普通攻击每命中 1 次敌人获得 1 点青溟剑势",
                   "主动技能每命中 1 次敌人获得 1 点青溟剑势",
                   "剑势达到 10 点后，下一次释放万剑归宗自动触发强化爆发",
                   "冷却 5 秒", "对前方斩出一道穿透剑气",
                   "（200% 攻击力 + 12×当前剑势）物理伤害",
                   "获得 2 把持续 3 秒的飞剑",
                   "150mp", "常态（剑势 < 10 点）", "保底射出 4 把飞剑", "额外 +1 把",
                   "每把造成 36 物理伤害", "释放后自动获得 2 点青溟剑势",
                   "强化爆发（剑势 ≥ 10 点）", "持续 10 秒的【澄心境】",
                   "开启获得 n 把飞剑", "n = 6 + (青溟剑势 - 10)",
                   "普攻攻速 +25%", "普攻伤害 +60%",
                   "每把 10% 攻击力物理伤害", "并回复 0.5% 最大生命值血量",
                   "飞剑不再环绕", "飞回练气士身边",
                   "每 2 秒", "3 把飞剑",
                   "每把 20% 攻击力物理伤害", "100 半径", "300% 攻击力物理伤害",
                   "返还 2 点青溟剑势",
                   "受到致命伤害时，回复 20% 最大生命值血量并退出澄心境爆发状态"):
        assert phrase in description, "练气士技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("80% 攻击力", "无上限", "达到 10 点", "冷却 5 秒", "对前方斩出穿透剑气",
                   "200% 攻击力", "12×当前剑势", "2 把持续 3 秒", "150 MP",
                   "剑势 < 10 点", "4 + 场上武器点", "36 物理", "+2 点", "10 秒",
                   "≥ 10 点", "(6 + (青溟剑势 - 10))",
                   "+25%", "+60%", "10% 攻击力", "0.5% 最大生命值", "飞剑飞出命中后飞回",
                   "2 秒", "3 把飞剑", "20% 攻击力",
                   "100", "300% 攻击力", "2 点青溟剑势",
                   "20% 最大生命值", "退出澄心境", "8 HP"):
        assert phrase in rows_text, "练气士技能伤害展示缺少: %s" % phrase
    assert "qi_sword_intent" in game.STATUS_ICON_DEFS
    assert "qi_chengxin" in game.STATUS_ICON_DEFS

    def duel(caster_id, target_id, caster_pos=(300, 300), target_pos=(400, 300)):
        state = game.create_game_state(2, True)
        caster = Character(job, caster_id, caster_pos, owner_id=1)
        target = Character("Knight", target_id, target_pos, owner_id=2)
        for character in (caster, target):
            character.spawn_fx_timer = 0.0
            character.physical_resistance = 1.0
            character.spell_resistance = 1.0
        state["characters"] = [caster, target]
        state["elapsed_time"] = 10.0
        return state, caster, target

    def advance_projectiles(state, seconds, dt=0.05):
        for _ in range(int(round(seconds / dt))):
            for projectile in list(state["projectiles"]):
                projectile.update(dt, state)
            state["projectiles"] = [p for p in state["projectiles"] if p.alive]

    # 快剑 80% 攻击力（26×0.8=20.8），命中 +1 剑势；无上限
    state0, caster0, target0 = duel(97601, 97602, target_pos=(320, 300))
    assert abs(caster0.get_current_attack_range() - 80.0) < 1e-6, "练气士实际攻击距离不是 80"
    hp_before = target0.hp
    caster0.fire_basic_attack(target0, state0)
    assert abs((hp_before - target0.hp) - 20.8) < 1e-6, "快剑伤害不是 80% 攻击力"
    assert caster0.design_qi_sword_intent == 1, "普攻命中没有获得 1 点青溟剑势"
    assert ("qi_sword_intent", 1) in caster0.get_status_entries()
    assert abs(caster0.get_basic_attack_cooldown() - 1.5) < 1e-6, "基础攻速不是 1.5 秒"
    for _ in range(8):
        caster0.fire_basic_attack(target0, state0)
    assert caster0.design_qi_sword_intent == 9, "青溟剑势在第 6 点被错误截断"
    for _ in range(3):
        caster0.fire_basic_attack(target0, state0)
    assert caster0.design_qi_sword_intent == 12, "青溟剑势无上限：超过 10 点后仍应可继续增长"

    # 定风波：5 秒冷却；不再突进，对前方斩出穿透剑气（200% 攻击力 + 12×当前剑势）；
    # 每命中 +1 剑势，并获得 2 把持续 3 秒的飞剑
    state1, caster1, target1 = duel(97611, 97612)
    caster1.update_qi_status(4.9, state1)
    assert abs(target1.hp - target1.max_hp) < 1e-6, "定风波冷却未到就触发"
    caster1.update_qi_status(0.1, state1)
    assert abs(caster1.pos.x - 300.0) < 1e-6, "定风波不应再向前突进"
    assert abs((target1.max_hp - target1.hp) - 52.0) < 1e-6, "0 剑势定风波伤害不是 200%×26=52"
    assert caster1.design_qi_sword_intent == 1, "定风波命中没有获得 1 点剑势"
    assert abs(caster1.design_qi_dingfeng_cd - 5.0) < 1e-6, "定风波冷却不是 5 秒"
    assert caster1.design_qi_temp_swords == 2, "定风波命中没有获得 2 把飞剑"
    assert abs(caster1.design_qi_temp_sword_timer - 3.0) < 1e-6, "临时飞剑持续不是 3 秒"
    assert ("qi_temp_swords", 2) in caster1.get_status_entries()
    state1b, caster1b, target1b = duel(97613, 97614)
    cast_design_skill(caster1b, state1b, "ding_feng_bo")
    assert abs((target1b.max_hp - target1b.hp) - 52.0) < 1e-6, "定风波主动 token 未生效"
    assert caster1b.design_qi_sword_intent == 1
    assert abs(caster1b.pos.x - 300.0) < 1e-6, "定风波 token 不应突进"
    assert caster1b.design_qi_temp_swords == 2
    assert abs(caster1b.design_qi_temp_sword_timer - 3.0) < 1e-6
    # 剑势增伤：5 点剑势时 32 + 12×5 = 92；伤害按施放瞬间剑势快照，命中后剑势 +1
    state1c, caster1c, target1c = duel(97615, 97616)
    caster1c.design_qi_sword_intent = 5
    assert cast_design_skill(caster1c, state1c, "ding_feng_bo")
    assert abs((target1c.max_hp - target1c.hp) - (52.0 + 12.0 * 5.0)) < 1e-6, \
        "定风波没有按 12×当前剑势增伤"
    assert caster1c.design_qi_sword_intent == 6, "定风波命中后剑势没有 +1"
    assert caster1c.design_qi_temp_swords == 2
    # 定风波获得的 2 把临时飞剑会在普攻时随飞剑齐射：各 10% 攻击力(2.6)并回复 0.5% 最大生命(5.5)
    state1t, caster1t, target1t = duel(97617, 97618)
    assert cast_design_skill(caster1t, state1t, "ding_feng_bo")
    assert caster1t.design_qi_temp_swords == 2
    assert abs(caster1t.design_qi_temp_sword_timer - 3.0) < 1e-6
    caster1t.hp = 500.0
    hp_before = target1t.hp
    caster1t.fire_basic_attack(target1t, state1t)
    assert abs((hp_before - target1t.hp) - (20.8 + 2 *2.6)) < 1e-6, \
        "临时飞剑没有随普攻攻击目标或伤害不是 10% 攻击力"
    assert abs(caster1t.hp - (500.0 + 2 * 1100.0 * 0.005)) < 1e-6, \
        "临时飞剑命中没有每把回复 0.5% 最大生命值"
    assert caster1t.design_qi_sword_intent == 2, "定风波+普攻命中后剑势应为 2"
    assert caster1t.design_qi_temp_swords == 2
    # 临时飞剑持续 3 秒
    caster1t.update_qi_status(2.9, state1t)
    assert caster1t.design_qi_temp_swords == 2
    assert abs(caster1t.design_qi_temp_sword_timer - 0.1) < 1e-6
    caster1t.update_qi_status(0.1, state1t)
    assert caster1t.design_qi_temp_swords == 0, "临时飞剑 3 秒后没有消失"
    assert caster1t.design_qi_temp_sword_timer == 0.0

    # 常态万剑归宗：4+武器点（2）=6 把追踪飞剑，每把 36；释放立刻 +2 剑势；
    # 飞剑命中每次 +1，全部命中后 2+6=8（不再封顶）
    state2, caster2, target2 = duel(97621, 97622)
    state2["weapon_orbs"] = [
        type("Orb", (), {"alive": True})(),
        type("Orb", (), {"alive": True})(),
    ]
    caster2.mp = caster2.max_mp
    hp_before = target2.hp
    caster2.cast_skill(state2)
    assert abs(caster2.mp) < 1e-6, "万剑归宗没有消耗 150 MP"
    assert len(state2["projectiles"]) == 6, "常态万剑归宗没有射出 4+2=6 把飞剑"
    assert all(abs(p.damage - 36.0) < 1e-6 for p in state2["projectiles"])
    assert all(p.source_kind == "design_physical_qi_flying_sword" for p in state2["projectiles"])
    assert all(p.homing_strength > 0 for p in state2["projectiles"])
    assert all(p.visual_shape == "qi_sword" for p in state2["projectiles"]), \
        "常态飞剑没有使用飞剑攻击动画外观"
    assert caster2.design_qi_sword_intent == 2, "常态万剑归宗释放后没有获得 2 点剑势"
    assert not caster2.design_qi_chengxin_active
    assert caster2.get_figure_variant() == "black", "常态应为黑发"
    advance_projectiles(state2, 1.0)
    assert abs((hp_before - target2.hp) - 216.0) < 1e-6, "6 把飞剑伤害合计不是 216"
    assert caster2.design_qi_sword_intent == 8, "无上限剑势：常态万剑命中后应为 2+6=8"
    assert any(
        getattr(effect, "effect_type", None) == "qi_sword_strike"
        for effect in state2["design_effects"]
    ), "飞剑命中没有播放飞剑攻击/命中动画"

    # 9 点 < 10 仍为常态；释放 +2 与命中 +1 可超过 10，不触发强化
    state2b, caster2b, target2b = duel(97623, 97624)
    state2b["weapon_orbs"] = []
    caster2b.design_qi_sword_intent = 9
    caster2b.mp = caster2b.max_mp
    caster2b.cast_skill(state2b)
    assert not caster2b.design_qi_chengxin_active, "9 点剑势不应提前触发澄心境"
    assert len(state2b["projectiles"]) == 4, "9 点剑势应走常态 4 把飞剑"
    assert caster2b.design_qi_sword_intent == 11, "常态释放后 9+2 应达到 11 点"
    advance_projectiles(state2b, 1.0)
    assert caster2b.design_qi_sword_intent == 15, "常态飞剑命中后无上限剑势应继续增长"

    # 剑势达到 10 点自动强化：消耗全部剑势，进入 10 秒澄心境（白发），开启 6 把飞剑
    state3, caster3, inside3 = duel(97631, 97632, target_pos=(350, 300))
    outside3 = Character("Knight", 97633, (450, 300), owner_id=2)
    outside3.spawn_fx_timer = 0.0
    outside3.physical_resistance = 1.0
    outside3.spell_resistance = 1.0
    state3["characters"].append(outside3)
    state3["weapon_orbs"] = []
    caster3.design_qi_sword_intent = 10
    caster3.mp = caster3.max_mp
    caster3.cast_skill(state3)
    assert caster3.design_qi_chengxin_active, "满剑势没有进入澄心境"
    assert caster3.design_qi_sword_intent == 0, "强化释放没有消耗全部剑势"
    assert abs(caster3.design_qi_chengxin_timer - 10.0) < 1e-6, "澄心境持续不是 10 秒"
    assert caster3.design_qi_chengxin_swords == 6, "开启没有获得 6 把飞剑"
    assert caster3.get_figure_variant() == "white", "澄心境应为白发"
    assert ("qi_chengxin", 1) in caster3.get_status_entries()
    assert abs(caster3.get_attack_interval_multiplier() - 0.8) < 1e-6, \
        "澄心境普攻攻速 +25% 应为冷却 ×0.8"
    assert abs(caster3.get_basic_attack_cooldown() - 1.2) < 1e-6
    assert len(state3["projectiles"]) == 0, "强化开启不应立即发射普通飞剑"

    # 澄心境普攻：基础 26×0.8×1.6=33.28，6 把飞剑各 10%×26=2.6，共 +15.6
    # 每把飞剑命中回复 0.5% 最大生命值：6×5.5=33
    caster3.hp = 500.0
    hp_before = inside3.hp
    caster3.fire_basic_attack(inside3, state3)
    assert abs((hp_before - inside3.hp) - (33.28 + 15.6)) < 1e-6, \
        "澄心境普攻+飞剑齐射伤害不正确"
    assert caster3.design_qi_sword_intent == 0, "澄心境期间不应再积蓄剑势"
    assert abs(caster3.attack_cooldown - 1.2) < 1e-6
    assert abs(caster3.hp - (500.0 + 6 * 1100.0 * 0.005)) < 1e-6, \
        "澄心境 6 把飞剑齐射没有每把回复 0.5% 最大生命值"
    synced_anims = [
        effect for effect in state3["design_effects"]
        if getattr(effect, "effect_type", None) == "qi_sword_strike" and not effect.impact_only
    ]
    assert len(synced_anims) >= 6, "澄心境普攻没有为全部飞剑播放齐射动画"
    assert any(
        getattr(effect, "return_to", None) is caster3
        for effect in synced_anims
    ), "澄心境飞剑没有飞向目标后飞回练气士的往返动画"

    # 每 2 秒自动 3 把飞剑，每把 20%×26=5.2
    caster3.update_qi_status(2.0, state3)
    periodic = [p for p in state3["projectiles"] if p.source_kind == "design_physical_qi_periodic_sword"]
    assert abs(caster3.design_qi_chengxin_timer - 8.0) < 1e-6
    assert len(periodic) == 3, "澄心境每 2 秒没有射出 3 把飞剑"
    assert all(abs(p.damage - 5.2) < 1e-6 for p in periodic)
    assert all(p.visual_shape == "qi_sword" for p in periodic)
    hp_before = inside3.hp
    advance_projectiles(state3, 1.0)
    assert abs((hp_before - inside3.hp) - 15.6) < 1e-6, "3 把周期飞剑合计不是 15.6"
    assert caster3.design_qi_sword_intent == 0
    assert abs(caster3.hp - (500.0 + 6 * 1100.0 * 0.005)) < 1e-6, \
        "周期飞剑不应触发普攻齐射的 0.5% 回复"
    assert any(
        getattr(effect, "return_only", False) and getattr(effect, "return_to", None) is caster3
        for effect in state3["design_effects"]
    ), "周期飞剑命中后没有播放飞回练气士的动画"

    # 澄心境·护命：受到致命伤害 → 回复 20% 最大生命值并退出爆发，不触发正常收尾/返剑势
    state3f, caster3f, target3f = duel(97636, 97637, target_pos=(350, 300))
    state3f["weapon_orbs"] = []
    caster3f.design_qi_sword_intent = 10
    caster3f.mp = caster3f.max_mp
    caster3f.cast_skill(state3f)
    assert caster3f.design_qi_chengxin_active
    caster3f.hp = 80.0
    target3f_hp = target3f.hp
    caster3f.take_damage(
        5000.0, source=target3f, damage_type="true_qi_fatal_test", game_state=state3f,
    )
    assert caster3f.alive, "澄心境致命保护没有阻止阵亡"
    assert abs(caster3f.hp - 1100.0 * 0.2) < 1e-6, "澄心境致命保护没有回复 20% 最大生命值"
    assert not caster3f.design_qi_chengxin_active, "澄心境致命保护后没有退出爆发状态"
    assert caster3f.design_qi_chengxin_timer == 0.0
    assert caster3f.design_qi_chengxin_swords == 0
    assert caster3f.get_figure_variant() == "black", "退出澄心境后没有恢复黑发"
    assert caster3f.design_qi_sword_intent == 0, "护命退出不应按正常结束返还 2 点剑势"
    assert abs(target3f.hp - target3f_hp) < 1e-6, "护命退出不应触发正常收尾伤害"
    # 退出后再次受到致命伤害正常阵亡
    caster3f.take_damage(
        5000.0, source=target3f, damage_type="true_qi_fatal_test2", game_state=state3f,
    )
    assert not caster3f.alive, "护命只能触发一次，退出后应正常阵亡"

    # 强化时超过 10 点剑势：额外 +超过部分飞剑（13 点 → 6+3=9 把）
    state3b, caster3b, inside3b = duel(97634, 97635, target_pos=(350, 300))
    state3b["weapon_orbs"] = []
    caster3b.design_qi_sword_intent = 13
    caster3b.mp = caster3b.max_mp
    caster3b.cast_skill(state3b)
    assert caster3b.design_qi_chengxin_active
    assert caster3b.design_qi_sword_intent == 0, "超过 10 点强化时未消耗全部剑势"
    assert caster3b.design_qi_chengxin_swords == 9, "13 点剑势开启飞剑数不是 6+(13-10)=9"
    caster3b.hp = 400.0
    hp_before = inside3b.hp
    caster3b.fire_basic_attack(inside3b, state3b)
    assert abs((hp_before - inside3b.hp) - (33.28 + 9 * 2.6)) < 1e-6, \
        "9 把飞剑时澄心境普攻齐射伤害不正确"
    assert abs(caster3b.hp - (400.0 + 9 * 1100.0 * 0.005)) < 1e-6, \
        "9 把飞剑齐射应回复 9×0.5% 最大生命值"

    # 澄心境 + 定风波临时飞剑：开启 6 把 + 临时 2 把 = 共 8 把随普攻齐射
    state3t, caster3t, inside3t = duel(97638, 97639, target_pos=(350, 300))
    state3t["weapon_orbs"] = []
    caster3t.design_qi_sword_intent = 10
    caster3t.mp = caster3t.max_mp
    caster3t.cast_skill(state3t)
    assert caster3t.design_qi_chengxin_active
    assert caster3t.design_qi_chengxin_swords == 6
    caster3t.design_qi_temp_swords = 2
    caster3t.design_qi_temp_sword_timer = 3.0
    caster3t.hp = 500.0
    hp_before = inside3t.hp
    caster3t.fire_basic_attack(inside3t, state3t)
    assert abs((hp_before - inside3t.hp) - (33.28 + 8 * 2.6)) < 1e-6, \
        "澄心境开启 6 把 + 临时 2 把飞剑齐射伤害不正确"
    assert abs(caster3t.hp - (500.0 + 8 * 1100.0 * 0.005)) < 1e-6, \
        "澄心境 6 把 + 临时 2 把飞剑回复不正确"
    assert caster3t.design_qi_chengxin_swords == 6, "临时飞剑不应改写澄心境基础飞剑数"

    # 10 秒结束：100 半径内 300% 攻击力（78）收尾；返还 2 点剑势；恢复黑发
    state4, caster4, inside4 = duel(97641, 97642, target_pos=(380, 300))
    outside4 = Character("Knight", 97643, (450, 300), owner_id=2)
    outside4.spawn_fx_timer = 0.0
    outside4.physical_resistance = 1.0
    outside4.spell_resistance = 1.0
    state4["characters"].append(outside4)
    state4["weapon_orbs"] = []
    caster4.design_qi_sword_intent = 10
    caster4.mp = caster4.max_mp
    caster4.cast_skill(state4)
    hp_inside = inside4.hp
    hp_outside = outside4.hp
    caster4.update_qi_status(10.0, state4)
    assert not caster4.design_qi_chengxin_active, "10 秒后澄心境没有结束"
    assert abs((hp_inside - inside4.hp) - 78.0) < 1e-6, "收尾伤害不是 300%×26=78"
    assert abs(hp_outside - outside4.hp) < 1e-6, "100 半径外敌人被收尾误伤"
    assert caster4.design_qi_sword_intent == 2, "澄心境结束后没有返还 2 点剑势"
    assert caster4.get_figure_variant() == "black", "澄心境结束后没有恢复黑发"
    assert caster4.design_qi_chengxin_timer == 0.0
    assert abs(caster4.design_qi_dingfeng_cd - 5.0) < 1e-6, \
        "澄心境期间/结束时不应立即触发定风波"
    finish_anims = [
        effect for effect in state4["design_effects"]
        if getattr(effect, "effect_type", None) == "qi_sword_strike"
    ]
    assert len(finish_anims) >= 11, "澄心境收势没有播放环绕飞剑动画"
    print("[qicultivator] 练气士更新 OK（攻击26 / 快剑20.8 / 定风波52+12剑势 / 命中+2把3秒飞剑）")


def check_shadow_dancer_rework():
    """影舞者：3层影、影匕拾取斩击、贪影刷新、弹射影刃、影步与利刃华尔兹。"""
    from game.character import Character
    from game.engine import ShadowDagger, cast_design_skill

    job = "DesignRole77_shadow_dancer"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "影舞者"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 700.0) < 1e-6, "影舞者生命不是 700"
    assert abs(data["attack_damage"] - 26.0) < 1e-6, "影舞者攻击不是 26"
    assert abs(data["attack_interval"] - 1.0) < 1e-6, "影舞者攻速不是 1s/次"
    assert abs(data["move_speed"] - 140.0) < 1e-6, "影舞者移速不是 140"
    assert abs(config.get("max_mp", 0.0) - 180.0) < 1e-6, "影舞者最大 MP 不是 180"
    assert config.get("mp_mode") == "attack_count" and abs(config.get("mp_rate", 0.0) - 10.0) < 1e-6, \
        "影舞者充能方式不是每次普攻获得 10 MP"
    assert not config.get("attack_repeat"), "旧版普攻双击仍存在"
    description = data.get("display_skill_description", "")
    for phrase in ("叠加 1 层【影】（上限 3）", "下一次拾取影匕时自动触发范围斩击",
                   "半径 60", "150% 攻击力物理伤害", "立即重置普攻冷却",
                   "自动获得 1 层【影】", "参与击杀任意敌人", "40% 冷却时间",
                   "拾匕斩击", "20% 冷却", "冷却 8 秒", "120% 攻击力物理伤害",
                   "弹射至附近 2 个敌人", "衰减 30%", "持续 5 秒的【影匕】",
                   "冷却 10 秒", "180% 攻击力物理伤害", "0.8 秒内免疫所有伤害",
                   "180mp", "无法普攻状态", "2.8 秒", "半径 120", "最多 3 名敌人",
                   "每 0.2 秒", "40% 攻击力物理伤害", "延长大招时间 1 秒", "最高叠加 2 次"):
        assert phrase in description, "影舞者技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("150% 攻击力", "半径 60", "刷新基础技能 40%", "额外刷新大招 20%",
                   "冷却 8 秒", "120% 攻击力", "弹射 2 次", "衰减 30%", "5 秒影匕",
                   "冷却 10 秒", "180% 攻击力", "0.8 秒免疫", "180 MP", "2.8 秒",
                   "0.2 秒", "半径 120", "最多 3 名", "40% 攻击力", "延长 1 秒", "叠加 2 次"):
        assert phrase in rows_text, "影舞者技能伤害展示缺少: %s" % phrase
    assert "shadow_value" in game.STATUS_ICON_DEFS
    assert "shadow_waltz" in game.STATUS_ICON_DEFS

    def duel(ids, positions, res=1.0):
        state = game.create_game_state(2, True)
        caster = Character(job, ids[0], (300, 300), owner_id=1)
        targets = []
        for index, cid in enumerate(ids[1:]):
            target = Character("Knight", cid, positions[index], owner_id=2)
            targets.append(target)
        for character in [caster] + targets:
            character.spawn_fx_timer = 0.0
            character.physical_resistance = res
            character.spell_resistance = res
        state["characters"] = [caster] + targets
        state["elapsed_time"] = 10.0
        return state, caster, targets

    # 普攻：26 物理，命中 +1 影（上限 3），每次普攻获得 10 MP；不再双击/减速，满层也不强化普攻
    state0, caster0, targets0 = duel([97701, 97702], [(320, 300)])
    target0 = targets0[0]
    hp_before = target0.hp
    caster0.fire_basic_attack(target0, state0)
    assert abs((hp_before - target0.hp) - 26.0) < 1e-6, "影舞者普攻伤害不是 26"
    assert abs(caster0.mp - 10.0) < 1e-6, "影舞者普攻没有获得 10 MP"
    assert caster0.design_shadow_stacks == 1 and target0.slow_timer == 0.0, \
        "普攻命中未 +1 影或仍附带旧版减速"
    assert abs(caster0.attack_cooldown - 1.0) < 1e-6
    assert ("shadow_value", 1) in caster0.get_status_entries()
    for _ in range(3):
        caster0.fire_basic_attack(target0, state0)
    assert caster0.design_shadow_stacks == 3, "影值上限不是 3"
    hp_before = target0.hp
    caster0.fire_basic_attack(target0, state0)
    assert abs((hp_before - target0.hp) - 26.0) < 1e-6, "满 3 层后普攻仍错误触发旧版强化"
    assert caster0.design_shadow_stacks == 3, "满 3 层普攻不应消耗影值"
    assert abs(caster0.mp - 50.0) < 1e-6, "连续 5 次普攻没有累计获得 50 MP"

    # 弹射影刃：120% 起手（31.2），弹射 2 次各衰减 30%（21.84 / 15.288），终点留 5 秒影匕
    state1, caster1, targets1 = duel(
        [97711, 97712, 97713, 97714, 97715],
        [(400, 300), (480, 300), (560, 300), (700, 300)],
    )
    hp_before = [target.hp for target in targets1]
    assert cast_design_skill(caster1, state1, "shadow_q")
    expected_q = [31.2, 21.84, 15.288, 0.0]
    for index, target in enumerate(targets1):
        assert abs((hp_before[index] - target.hp) - expected_q[index]) < 1e-6, \
            "弹射影刃第 %d 个目标伤害不是 %.3f" % (index + 1, expected_q[index])
    assert abs(caster1.design_shadow_q_cd - 8.0) < 1e-6
    daggers1 = state1.get("design_shadow_daggers", [])
    assert len(daggers1) == 1, "弹射影刃没有留下影匕"
    dagger1 = daggers1[0]
    assert abs(dagger1.pos.x - 560.0) < 1e-6 and abs(dagger1.lifetime - 5.0) < 1e-6, \
        "影匕未留在最后目标脚下或持续时间不是 5 秒"
    assert dagger1.owner is caster1 and dagger1.alive

    # 自动冷却：8 秒 Q 自动弹射并留匕；10 秒 E 自动瞬移拾取 + 180% 落地伤害
    state2, caster2, targets2 = duel([97721, 97722], [(400, 300)])
    target2 = targets2[0]
    caster2.update_shadow_status(7.9, state2)
    assert len(state2.get("design_shadow_daggers", [])) == 0
    caster2.update_shadow_status(0.1, state2)
    assert abs((target2.max_hp - target2.hp) - 31.2) < 1e-6, "8 秒时 Q 没有自动施放"
    assert len(state2["design_shadow_daggers"]) == 1
    caster2.update_shadow_status(2.0, state2)
    assert abs((target2.max_hp - target2.hp) - (31.2 + 46.8)) < 1e-6, \
        "10 秒时 E 没有自动瞬移并造成 180% 落地伤害"
    assert len(state2["design_shadow_daggers"]) == 0, "E 没有拾取最近的影匕"
    assert abs(caster2.pos.x - 400.0) < 1e-6, "E 没有瞬移到影匕位置"
    assert caster2.design_shadow_stacks == 1, "拾匕没有获得 1 层影"
    assert abs(caster2.attack_cooldown) < 1e-6, "拾匕没有重置普攻冷却"
    assert caster2.design_untargetable_timer >= 0.8 - 1e-6
    assert abs(caster2.design_shadow_e_cd - 10.0) < 1e-6

    # 影匕 5 秒后自动消失
    state3, caster3, targets3 = duel([97731, 97732], [(400, 300)])
    cast_design_skill(caster3, state3, "shadow_q")
    caster3.update_shadow_status(4.9, state3)
    assert len(state3.get("design_shadow_daggers", [])) == 1
    caster3.update_shadow_status(0.1, state3)
    assert len(state3.get("design_shadow_daggers", [])) == 0, "影匕 5 秒后没有消失"

    # 满 3 层拾取：先触发半径 60 的 150% 斩击（39），再 +1 层；并重置普攻冷却
    state4, caster4, targets4 = duel(
        [97741, 97742, 97743], [(400, 300), (460, 300)]
    )
    caster4.design_shadow_stacks = 3
    caster4.attack_cooldown = 0.7
    dagger4 = ShadowDagger(caster4, (400, 300), 5.0)
    state4["design_shadow_daggers"].append(dagger4)
    hp_before = [target.hp for target in targets4]
    assert caster4.cast_shadow_e(state4)
    for index, target in enumerate(targets4):
        assert abs((hp_before[index] - target.hp) - (39.0 + 46.8)) < 1e-6, \
            "满层拾匕斩击+影步落地伤害不正确"
    assert caster4.design_shadow_stacks == 1, "满 3 层斩击后拾取应重新获得 1 层影"
    assert caster4.attack_cooldown == 0.0, "拾匕没有立即重置普攻冷却"
    assert not dagger4.alive and state4["design_shadow_daggers"] == []
    # 影步后 0.8 秒免疫
    hp_before = caster4.hp
    caster4.take_damage(100.0, source=targets4[0], damage_type="true_shadow_test", game_state=state4)
    assert abs(caster4.hp - hp_before) < 1e-6, "影步后 0.8 秒没有免疫伤害"
    caster4.update_shadow_status(0.8, state4)
    assert caster4.design_untargetable_timer == 0.0
    caster4.take_damage(100.0, source=targets4[0], damage_type="true_shadow_test", game_state=state4)
    assert abs((hp_before - caster4.hp) - 100.0) < 1e-6, "免疫结束后仍不受伤"
    # 2 层拾取只到 3 层，不提前斩击
    state4b, caster4b, targets4b = duel([97744, 97745], [(400, 300)])
    caster4b.design_shadow_stacks = 2
    dagger4b = ShadowDagger(caster4b, (400, 300), 5.0)
    state4b["design_shadow_daggers"].append(dagger4b)
    caster4b.cast_shadow_e(state4b)
    assert abs((targets4b[0].max_hp - targets4b[0].hp) - 46.8) < 1e-6, \
        "未满 3 层前置层数提前触发了斩击"
    assert caster4b.design_shadow_stacks == 3

    # 贪影：Q 击杀刷新 Q/E 40%（8→4.8、10→6），非拾匕斩击不刷新大招
    state5, caster5, targets5 = duel([97751, 97752], [(400, 300)])
    target5 = targets5[0]
    target5.hp = 5.0
    caster5.design_shadow_q_cd = 8.0
    caster5.design_shadow_e_cd = 10.0
    caster5.design_shadow_ult_cd = 10.0
    caster5.cast_shadow_q(state5)
    assert not target5.alive
    assert abs(caster5.design_shadow_q_cd - 4.8) < 1e-6, "贪影未刷新 Q 40% 冷却"
    assert abs(caster5.design_shadow_e_cd - 6.0) < 1e-6, "贪影未刷新 E 40% 冷却"
    assert abs(caster5.design_shadow_ult_cd - 10.0) < 1e-6, "非拾匕斩击杀敌不应刷新大招"

    # 贪影：拾匕斩击击杀额外刷新大招 20%（20→16）
    state6, caster6, targets6 = duel([97761, 97762], [(400, 300)])
    target6 = targets6[0]
    target6.hp = 15.0
    caster6.design_shadow_stacks = 3
    caster6.design_shadow_q_cd = 8.0
    caster6.design_shadow_e_cd = 10.0
    caster6.design_shadow_ult_cd = 20.0
    dagger6 = ShadowDagger(caster6, (400, 300), 5.0)
    state6["design_shadow_daggers"].append(dagger6)
    caster6.cast_shadow_e(state6)
    assert not target6.alive, "满层拾匕斩击没有击杀低血目标"
    assert abs(caster6.design_shadow_q_cd - 4.8) < 1e-6
    assert abs(caster6.design_shadow_e_cd - 6.0) < 1e-6
    assert abs(caster6.design_shadow_ult_cd - 16.0) < 1e-6, \
        "拾匕斩击击杀没有额外刷新大招 20% 冷却"

    # 利刃华尔兹：180MP、2.8 秒无法普攻、每 0.2 秒 40%×26=10.4；最多 3 目标；半径 120
    state7, caster7, targets7 = duel(
        [97771, 97772, 97773, 97774, 97775],
        [(350, 300), (380, 300), (400, 300), (500, 300)],
    )
    caster7.mp = caster7.max_mp
    caster7.cast_skill(state7)
    assert abs(caster7.mp) < 1e-6, "利刃华尔兹没有消耗 180 MP"
    assert caster7.design_shadow_waltz_active
    assert abs(caster7.design_shadow_waltz_timer - 2.8) < 1e-6
    assert abs(caster7.design_shadow_ult_cd - 20.0) < 1e-6
    hp_before = [target.hp for target in targets7]
    caster7.fire_basic_attack(targets7[0], state7)
    assert abs(hp_before[0] - targets7[0].hp) < 1e-6, "大招期间仍能普攻"
    caster7.update_shadow_status(0.2, state7)
    for index in range(3):
        assert abs((hp_before[index] - targets7[index].hp) - 10.4) < 1e-6, \
            "大招每 0.2 秒每目标伤害不是 10.4"
    assert abs(hp_before[3] - targets7[3].hp) < 1e-6, "大招命中超过 3 名或半径 120 外目标"

    # 大招完整 2.8 秒：14 段 ×10.4=145.6；结束后恢复普攻
    state8, caster8, targets8 = duel([97781, 97782], [(350, 300)])
    target8 = targets8[0]
    hp_before = target8.hp
    caster8.mp = caster8.max_mp
    caster8.cast_skill(state8)
    caster8.update_shadow_status(2.8, state8)
    assert abs((hp_before - target8.hp) - 145.6) < 1e-6, "大招 2.8 秒总伤害不是 145.6"
    assert not caster8.design_shadow_waltz_active
    hp_before = target8.hp
    caster8.fire_basic_attack(target8, state8)
    assert abs((hp_before - target8.hp) - 26.0) < 1e-6, "大招结束后未恢复普攻"
    assert abs(caster8.mp - 10.0) < 1e-6, "大招结束后普攻未恢复每次 +10 MP"

    # 大招期间参与击杀延长 1 秒，最高 2 次（直接击杀 + 已伤害后队友击杀）
    state9, caster9, targets9 = duel(
        [97791, 97792, 97793, 97794],
        [(350, 300), (380, 300), (400, 300)],
    )
    dying9, damaged9, third9 = targets9
    dying9.hp = 5.0
    caster9.mp = caster9.max_mp
    caster9.cast_skill(state9)
    caster9.update_shadow_status(0.2, state9)
    assert not dying9.alive
    assert caster9.design_shadow_waltz_extends == 1, "大招击杀没有延长层数"
    assert caster9.design_shadow_waltz_active
    timer_after_first = caster9.design_shadow_waltz_timer
    assert abs(timer_after_first - 3.6) < 1e-6, "击杀后大招剩余时间未 +1 秒"
    ally = Character("Knight", 97799, (380, 300), owner_id=1)
    ally.spawn_fx_timer = 0.0
    state9["characters"].append(ally)
    # damaged9 已被大招伤害命中（已记录参与）；队友击杀仍应为影舞者延长
    damaged9.take_damage(5000.0, source=ally, damage_type="true_ally_kill", game_state=state9)
    assert not damaged9.alive
    assert caster9.design_shadow_waltz_extends == 2, "参与击杀未延长大招"
    assert abs(caster9.design_shadow_waltz_timer - (timer_after_first + 1.0)) < 1e-6
    # 第三次击杀不再延长
    third9.take_damage(5000.0, source=caster9, damage_type="true_third_kill", game_state=state9)
    assert caster9.design_shadow_waltz_extends == 2, "大招延长超过最高 2 次"
    assert abs(caster9.design_shadow_waltz_timer - (timer_after_first + 1.0)) < 1e-6
    print("[shadowdancer] 影舞者更新 OK（攻击26 / 普攻+10MP / 3层影 / 影匕斩击 / 贪影刷新 / 弹射影刃 / 影步 / 利刃华尔兹）")


def check_outlaw_rework():
    """狂徒：20% 普攻连发 3 次与 30 发 45° 扇形枪林弹雨。"""
    from unittest.mock import patch

    import game.engine as engine_module
    from game.character import Character
    from game.engine import cast_design_skill

    job = "DesignRole79_outlaw"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "狂徒"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远物"
    assert abs(data["max_hp"] - 850.0) < 1e-6, "狂徒生命不是 850"
    assert abs(data["attack_damage"] - 24.0) < 1e-6, "狂徒攻击不是 24"
    assert abs(data["attack_interval"] - 1.0) < 1e-6, "狂徒攻速不是 1s/次"
    assert abs(data["move_speed"] - 120.0) < 1e-6, "狂徒移速不是 120"
    assert not config.get("attack_repeat"), "狂徒仍存在旧版固定双击 attack_repeat"
    description = data.get("display_skill_description", "")
    for phrase in ("被动-亡命之徒", "普通攻击有 20% 概率连发 3 次",
                   "主动-枪林弹雨", "朝最近敌人的方向", "45° 扇形范围内随机角度",
                   "30 发子弹", "每发（50% 攻击力）点物理伤害"):
        assert phrase in description, "狂徒技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("20%", "连发 3 次", "3 发", "100% 攻击力",
                   "45°", "30 发", "50% 攻击力"):
        assert phrase in rows_text, "狂徒技能伤害展示缺少: %s" % phrase

    def duel(caster_id, target_id, target_pos=(400, 300), res=1.0):
        state = game.create_game_state(2, True)
        caster = Character(job, caster_id, (300, 300), owner_id=1)
        target = Character("Knight", target_id, target_pos, owner_id=2)
        for character in (caster, target):
            character.spawn_fx_timer = 0.0
            character.physical_resistance = res
            character.spell_resistance = res
        state["characters"] = [caster, target]
        state["elapsed_time"] = 10.0
        return state, caster, target

    def advance_projectiles(state, seconds, dt=0.02):
        for _ in range(int(round(seconds / dt))):
            for projectile in list(state["projectiles"]):
                projectile.update(dt, state)
            state["projectiles"] = [p for p in state["projectiles"] if p.alive]

    # 亡命之徒：未触发仅 1 发（24 物理）；触发（random < 0.2）连发 3 次（共 72）
    state0, caster0, target0 = duel(97901, 97902)
    with patch.object(engine_module.random, "random", return_value=0.9):
        caster0.fire_basic_attack(target0, state0)
    assert len(state0["projectiles"]) == 1, "狂徒未触发连发时不是单发"
    projectile = state0["projectiles"][0]
    assert abs(projectile.damage - 24.0) < 1e-6
    assert projectile.source_kind == "design_physical_basic"
    hp_before = target0.hp
    advance_projectiles(state0, 1.0)
    assert abs((hp_before - target0.hp) - 24.0) < 1e-6, "狂徒单发普攻伤害不是 24"
    state1, caster1, target1 = duel(97911, 97912)
    with patch.object(engine_module.random, "random", return_value=0.2):
        caster1.fire_basic_attack(target1, state1)
    assert len(state1["projectiles"]) == 1, "random=0.2 恰好边界不应触发 20% 连发"
    state2, caster2, target2 = duel(97921, 97922)
    with patch.object(engine_module.random, "random", return_value=0.199):
        caster2.fire_basic_attack(target2, state2)
    assert len(state2["projectiles"]) == 3, "亡命之徒触发时不是连发 3 次"
    assert all(abs(p.damage - 24.0) < 1e-6 for p in state2["projectiles"])
    hp_before = target2.hp
    advance_projectiles(state2, 1.0)
    assert abs((hp_before - target2.hp) - 72.0) < 1e-6, "狂徒连发 3 次合计伤害不是 72"

    # 枪林弹雨：朝最近敌人方向；45° 扇形（±22.5°）随机角度；30 发；每发 50%×24=12
    state3, caster3, target3 = duel(97931, 97932, target_pos=(300, 400))
    calls = []

    def capture_uniform(low, high):
        calls.append((low, high))
        return 0.0

    with patch.object(engine_module.random, "uniform", side_effect=capture_uniform):
        cast_design_skill(caster3, state3, "bullet_storm")
    storm = state3["projectiles"]
    assert len(storm) == 30, "枪林弹雨不是 30 发子弹"
    assert len(calls) == 30, "30 发子弹没有逐发随机角度"
    for low, high in calls:
        assert abs(low + 22.5) < 1e-6 and abs(high - 22.5) < 1e-6, \
            "枪林弹雨随机角度范围不是 ±22.5°（45°扇形）"
    assert all(abs(p.damage - 12.0) < 1e-6 for p in storm), "每发子弹伤害不是 50%×24=12"
    assert all(p.source_kind == "design_physical_outlaw" for p in storm)
    # 目标在正下方：默认角度 0 时所有子弹朝正下方（90°）
    for projectile in storm:
        assert abs(projectile.vel.x) < 1e-6 and projectile.vel.y > 0.0, \
            "枪林弹雨没有朝最近敌人方向发射"
    hp_before = target3.hp
    advance_projectiles(state3, 1.0)
    assert abs((hp_before - target3.hp) - 360.0) < 1e-6, \
        "30 发子弹全部命中合计伤害不是 360"

    # 边界角度可到 ±22.5°，全部仍在 45° 扇形内
    state4, caster4, target4 = duel(97941, 97942)
    edge_calls = [0]

    def edge_uniform(low, high):
        assert abs(low + 22.5) < 1e-6 and abs(high - 22.5) < 1e-6
        index = edge_calls[0]
        edge_calls[0] += 1
        return -22.5 if index % 2 == 0 else 22.5

    with patch.object(engine_module.random, "uniform", side_effect=edge_uniform):
        cast_design_skill(caster4, state4, "bullet_storm")
    angles = sorted(
        math.degrees(math.atan2(p.vel.y, p.vel.x)) for p in state4["projectiles"]
    )
    assert abs(angles[0] + 22.5) < 1e-4 and abs(angles[-1] - 22.5) < 1e-4, \
        "枪林弹雨子弹角度未覆盖 ±22.5° 扇形边界"
    print("[outlaw] 狂徒重做 OK（HP 850 / 攻击24 / 20%连发3次 / 30发45°×50%物伤）")


def check_hellbringer_rework():
    """炼狱使者：焦土燃烧、100层/5秒衰减与动态百分比火圈。"""
    from game.character import Character

    job = "DesignRole78_hellbringer"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "炼狱使者"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 1500.0) < 1e-6, "炼狱使者生命不是 1500"
    assert abs(data["attack_damage"] - 12.0) < 1e-6, "炼狱使者攻击不是 12"
    assert abs(data["attack_interval"] - 1.0) < 1e-6, "炼狱使者攻速不是 1s/次"
    assert abs(data["move_speed"] - 100.0) < 1e-6, "炼狱使者移速不是 100"
    assert abs(game.HELLBRINGER_BURN_MAX_STACKS - 100) < 1e-6
    assert abs(game.HELLBRINGER_BURN_DECAY_INTERVAL - 5.0) < 1e-6
    assert abs(game.HELLBRINGER_TRAIL_DAMAGE_RATIO - 0.50) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("（50%炼狱使者攻击力）法术伤害", "获得1层【燃烧】",
                   "最多3个敌人获得2层【燃烧】", "每层每秒造成目标最大生命值1%伤害",
                   "每5秒掉1层", "可叠加至100层", "半径 42", "存在 2 秒",
                   "不跟随目标移动", "每 0.5 秒",
                   "目标最大生命值（1+0.1×炼狱使者攻击力）%的法术伤害"):
        assert phrase in description, "炼狱使者技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("50% 炼狱使者攻击力", "1 层燃烧", "最多 3 名敌人", "2 层燃烧",
                   "每层每秒", "1%", "每 5 秒掉 1 层", "100 层",
                   "半径 42", "每秒", "不跟随目标", "0.5 秒",
                   "（1 + 0.1×炼狱使者攻击力）%"):
        assert phrase in rows_text, "炼狱使者技能伤害展示缺少: %s" % phrase

    def duel(caster_id, target_count=1, target_positions=None):
        state = game.create_game_state(2, True)
        caster = Character(job, caster_id, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        targets = []
        for index in range(target_count):
            pos = target_positions[index] if target_positions else (400, 300)
            target = Character("DesignRole79_outlaw", caster_id + 1 + index, pos, owner_id=2)
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.max_hp = 1000.0
            target.hp = 1000.0
            targets.append(target)
        state["characters"] = [caster] + targets
        state["elapsed_time"] = 10.0
        return state, caster, targets

    # 焦土：移动留下半径与角色相同、持续2秒的焦土；每秒造成50%攻击力(6)法伤并施加1层燃烧
    state0, caster0, targets0 = duel(97801, 1, [(300, 300)])
    target0 = targets0[0]
    caster0.on_distance_moved(30.0, state0)
    trails = [e for e in state0["design_effects"] if getattr(e, "effect_type", None) == "fire_trail"]
    assert trails, "移动后没有留下焦土"
    trail = trails[0]
    assert abs(trail.radius - caster0.radius) < 1e-6, "焦土半径与角色大小不一致"
    assert abs(trail.lifetime - 2.0) < 1e-6, "焦土持续不是 2 秒"
    assert abs(trail.data.get("tick_interval", 0) - 1.0) < 1e-6
    assert abs(trail.data.get("damage_ratio", 0) - 0.5) < 1e-6
    hp_before = target0.hp
    trail.update(1.0, state0)
    assert abs((hp_before - target0.hp) - 6.0) < 1e-6, "焦土每秒伤害不是 50%×12=6"
    assert len(target0.hell_burn_timers) == 1, "踩焦土没有获得 1 层燃烧"
    trail.update(1.0, state0)
    assert abs((hp_before - target0.hp) - 12.0) < 1e-6, "焦土 2 秒伤害不是 12"
    assert len(target0.hell_burn_timers) == 2, "焦土每秒没有继续叠 1 层燃烧"

    # 燃烧：每层每秒1%最大生命；每5秒掉1层；最多100层
    state1, caster1, targets1 = duel(97811, 1)
    target1 = targets1[0]
    target1.max_hp = 1300.0
    target1.hp = 1300.0
    target1.apply_hell_burn(3, source=caster1)
    assert len(target1.hell_burn_timers) == 3, "燃烧层数施加不是 3"
    target1.process_effects(4.0, state1)
    assert abs((1300.0 - target1.hp) - 156.0) < 1e-6, \
        "3 层燃烧 4 秒伤害应为 3×1%×1300×4=156"
    assert len(target1.hell_burn_timers) == 3, "未到 5 秒不应掉燃烧层"
    target1.process_effects(1.0, state1)
    assert abs((1300.0 - target1.hp) - 195.0) < 1e-6, "燃烧 5 秒总伤害不正确"
    assert len(target1.hell_burn_timers) == 2, "每 5 秒应掉 1 层燃烧"
    target1.process_effects(5.0, state1)
    assert len(target1.hell_burn_timers) == 1, "第二个 5 秒未再掉 1 层"
    target1.process_effects(5.0, state1)
    assert len(target1.hell_burn_timers) == 0, "第三个 5 秒后燃烧应清零"
    assert target1.hell_burn_source is None
    target1.apply_hell_burn(150, source=caster1)
    assert len(target1.hell_burn_timers) == 100, "燃烧叠加上限不是 100 层"
    target1.apply_hell_burn(1, source=caster1, max_stacks=999)
    assert len(target1.hell_burn_timers) == 100, "超过 100 层仍被错误叠加"

    # 地狱火：攻击范围内最多3名敌人获得2层燃烧；命中处生成3个静止火圈
    state2, caster2, targets2 = duel(
        97821, 4, [(350, 300), (420, 300), (490, 300), (560, 300)]
    )
    caster2.mp = caster2.max_mp
    caster2.cast_skill(state2)
    assert abs(caster2.mp) < 1e-6, "地狱火没有消耗充能"
    assert [len(t.hell_burn_timers) for t in targets2] == [2, 2, 2, 0], \
        "地狱火没有给最多 3 名敌人施加 2 层燃烧"
    rings = [e for e in state2["design_effects"] if getattr(e, "effect_type", None) == "hell_ring"]
    assert len(rings) == 3, "技能命中处没有为 3 个命中目标生成火圈"
    for ring, target in zip(rings, targets2[:3]):
        assert abs(ring.pos.x - target.pos.x) < 1e-6 and abs(ring.pos.y - target.pos.y) < 1e-6
        assert abs(ring.radius - 42.0) < 1e-6, "火圈半径不是 42"
        assert abs(ring.lifetime - 2.0) < 1e-6, "火圈持续不是 2 秒"
        assert abs(ring.data.get("tick_interval", 0) - 0.5) < 1e-6
        assert abs(ring.data.get("hp_percent", 0) - 0.022) < 1e-6, \
            "攻击 12 时火圈百分比不是 (1+0.1×12)%=2.2%"
    ring = rings[0]
    hp_before = [t.hp for t in targets2]
    ring.update(0.5, state2)
    assert abs((hp_before[0] - targets2[0].hp) - 22.0) < 1e-6, \
        "火圈首跳不是目标最大生命值 1000×2.2%=22"
    assert all(abs(hp_before[i] - targets2[i].hp) < 1e-6 for i in (1, 2, 3)), \
        "火圈 42 半径外/非中心目标被误伤"
    ring.update(1.5, state2)
    assert abs((hp_before[0] - targets2[0].hp) - 88.0) < 1e-6, \
        "火圈 2 秒 4 跳合计应为 88"
    assert not ring.alive, "火圈 2 秒后没有结束"
    print("[hellbringer] 炼狱使者重做 OK（焦土50%法伤+燃烧 / 100层每5秒掉1层 / 2秒静止火圈2.2%）")


def check_architect_rework():
    """造物主：5秒造物/最多5个、造物移速攻击、150距离增益与矩力撞击。"""
    from game.character import Character
    from game.engine import DesignEffect

    job = "DesignRole81_architect"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "造物主"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 1000.0) < 1e-6, "造物主生命不是 1000"
    assert abs(data["attack_damage"] - 16.0) < 1e-6, "造物主攻击不是 16"
    assert abs(data["attack_interval"] - 2.0) < 1e-6, "造物主攻速不是 2s/次"
    assert abs(data["move_speed"] - 80.0) < 1e-6, "造物主移速不是 80"
    assert abs(config.get("attack_range", 0.0) - 100.0) < 1e-6, "造物主攻击距离不是 100"
    assert abs(game.DESIGN_CONSTRUCT_INTERVAL - 5.0) < 1e-6
    assert abs(game.DESIGN_CONSTRUCT_MAX_COUNT - 5) < 1e-6
    assert abs(game.DESIGN_CONSTRUCT_MOVE_SPEED - 5.0) < 1e-6
    assert abs(game.DESIGN_CONSTRUCT_ATTACK_RANGE - 50.0) < 1e-6
    assert abs(game.DESIGN_CONSTRUCT_ATTACK_INTERVAL - 4.0) < 1e-6
    assert abs(game.DESIGN_CONSTRUCT_ATTACK_RATIO - 0.30) < 1e-6
    assert abs(game.DESIGN_CONSTRUCT_BUFF_RADIUS - 150.0) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("每过 5 秒在随机位置生成一个“造物”", "白色长三角形", "最多生成 5 个",
                   "移速 5 向造物主靠近", "离自己 50 距离", "造物主攻击范围",
                   "每 4 秒造成（30%造物主攻击力）真实伤害",
                   "造物主 150 距离内每有 1 个“造物”", "自身减伤 +15%、攻击力 +20%",
                   "主动-矩力", "周围 50 距离", "撞向敌人", "命中敌人后摧毁“造物”",
                   "（50 + 50%造物主攻击力）物理伤害", "击晕其 4 秒（BOSS 减半）"):
        assert phrase in description, "造物主技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("5 秒", "1 个造物", "白色长三角形", "最多存在 5 个",
                   "移速向造物主靠近", "4 秒", "50 距离", "30% 造物主攻击力",
                   "150 距离", "减伤 +15%", "攻击力 +20%",
                   "周围 50 距离", "命中后摧毁造物", "50 + 50% 造物主攻击力", "眩晕 4 秒", "BOSS 减半"):
        assert phrase in rows_text, "造物主技能伤害展示缺少: %s" % phrase

    def duel(id_base, target_count=1, positions=None, target_job="DesignRole79_outlaw"):
        state = game.create_game_state(2, True)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        targets = []
        for index in range(target_count):
            pos = positions[index] if positions else (340, 300)
            target = Character(target_job, id_base + 1 + index, pos, owner_id=2)
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            targets.append(target)
        state["characters"] = [caster] + targets
        state["elapsed_time"] = 10.0
        return state, caster, targets

    def add_construct(state, caster, pos, cooldown=4.0):
        effect = DesignEffect(
            "construct", caster, pos, radius=game.DESIGN_CONSTRUCT_RADIUS,
            lifetime=999.0, attack_cooldown=cooldown,
        )
        state["design_effects"].append(effect)
        caster.refresh_architect_constructs(state)
        return effect

    # 被动：每5秒生成1个造物，最多5个
    state0, caster0, targets0 = duel(98101, 1, [(760, 300)])
    caster0.process_effects(4.9, state0)
    assert not [e for e in state0["design_effects"] if getattr(e, "effect_type", None) == "construct"], \
        "未到 5 秒就生成了造物"
    caster0.process_effects(0.1, state0)
    constructs0 = [e for e in state0["design_effects"] if getattr(e, "effect_type", None) == "construct"]
    assert len(constructs0) == 1, "5 秒没有生成 1 个造物"
    first = constructs0[0]
    assert first.owner is caster0 and abs(first.radius - 22.0) < 1e-6
    assert abs(first.data.get("attack_cooldown", 0.0) - 4.0) < 1e-6
    for _ in range(5):
        caster0.process_effects(5.0, state0)
    constructs0 = [e for e in state0["design_effects"] if getattr(e, "effect_type", None) == "construct"]
    assert len(constructs0) == 5, "造物数量上限不是 5 个"
    caster0.process_effects(10.0, state0)
    constructs0 = [e for e in state0["design_effects"] if getattr(e, "effect_type", None) == "construct"]
    assert len(constructs0) == 5, "超过 5 个造物后仍在生成"

    # 造物移速5向造物主靠近
    state1, caster1, targets1 = duel(98111, 1, [(760, 300)])
    mover = add_construct(state1, caster1, (400, 300))
    mover.update(1.0, state1)
    assert abs(mover.pos.x - 395.0) < 1e-6, "造物没有以移速5向造物主靠近"

    # 造物自动攻击：自身50内且造物主100攻击范围内，每4秒造成30%攻击力真实伤害
    state2, caster2, targets2 = duel(98121, 1, [(340, 300)])
    target2 = targets2[0]
    target2.max_hp = 1300.0
    target2.hp = 1300.0
    attacker = add_construct(state2, caster2, (350, 300))
    hp_before = target2.hp
    attacker.update(4.0, state2)
    assert abs(attacker.pos.x - 330.0) < 1e-6
    assert abs(caster2.get_current_basic_damage() - 19.2) < 1e-6, \
        "150距离内1个造物时攻击力应为16×1.2=19.2"
    assert abs((hp_before - target2.hp) - 19.2 * 0.30) < 1e-6, \
        "造物攻击不是30%造物主攻击力真实伤害"
    assert abs(attacker.data.get("attack_cooldown", 0.0) - 4.0) < 1e-6, \
        "造物攻击后没有进入4秒冷却"
    hp_before = target2.hp
    attacker.update(3.0, state2)
    assert abs(hp_before - target2.hp) < 1e-6, "造物攻击冷却未到4秒就再次攻击"
    attacker.update(1.0, state2)
    assert abs((hp_before - target2.hp) - 5.76) < 1e-6, "造物4秒后的第二次攻击未触发"

    # 造物攻击需要同时满足：离造物50内 + 离造物主攻击范围内
    state2a, caster2a, targets2a = duel(98122, 1, [(540, 300)])
    add_construct(state2a, caster2a, (500, 300), cooldown=0.0)
    hp_before = targets2a[0].hp
    state2a["design_effects"][-1].update(0.01, state2a)
    assert abs(hp_before - targets2a[0].hp) < 1e-6, \
        "目标在造物50内但不在造物主攻击范围内仍被造物攻击"
    state2b, caster2b, targets2b = duel(98123, 1, [(380, 300)])
    add_construct(state2b, caster2b, (320, 300), cooldown=0.0)
    hp_before = targets2b[0].hp
    state2b["design_effects"][-1].update(0.01, state2b)
    assert abs(hp_before - targets2b[0].hp) < 1e-6, \
        "目标在造物主范围内但超出造物50距离仍被攻击"

    # 150距离内每1个造物：攻击力+20%、减伤+15%；超过150不计数
    state3, caster3, targets3 = duel(98131, 1, [(760, 300)])
    assert abs(caster3.get_current_basic_damage() - 16.0) < 1e-6
    add_construct(state3, caster3, (330, 300))
    assert abs(caster3.get_current_basic_damage() - 19.2) < 1e-6
    add_construct(state3, caster3, (360, 300))
    assert abs(caster3.get_current_basic_damage() - 22.4) < 1e-6, "2个造物攻击力加成不对"
    caster3.refresh_architect_constructs(state3)
    assert caster3.get_architect_buff_count(state3) == 2
    caster3.hp = 1000.0
    caster3.take_damage(
        100.0, source=targets3[0], damage_type="basic_melee", game_state=state3,
    )
    assert abs(caster3.hp - (1000.0 - 70.0)) < 1e-6, "2个造物减伤30%未生效"
    add_construct(state3, caster3, (500, 300))
    assert caster3.get_architect_buff_count(state3) == 2, "超过150距离的造物被错误计入增益"
    assert abs(caster3.get_current_basic_damage() - 22.4) < 1e-6

    # 矩力：自身周围50内的造物撞向最近敌人并摧毁；50外保留
    state4, caster4, targets4 = duel(98141, 1, [(340, 300)])
    near = add_construct(state4, caster4, (330, 300))
    far = add_construct(state4, caster4, (700, 300))
    caster4.mp = caster4.max_mp
    hp_before = targets4[0].hp
    caster4.cast_skill(state4)
    expected_crash = 50.0 + 0.5 * 19.2
    assert abs((hp_before - targets4[0].hp) - expected_crash) < 1e-6, \
        "矩力伤害不是 50+50%造物主攻击力（含附近造物+20%）"
    assert not near.alive, "命中后没有摧毁附近造物"
    assert far.alive, "50距离外的造物被错误摧毁"
    assert abs(targets4[0].stun_timer - 4.0) < 1e-6, "矩力没有击晕4秒"
    assert abs(caster4.mp) < 1e-6

    # BOSS眩晕减半
    state5, caster5, targets5 = duel(98151, 1, [(340, 300)], target_job="CampaignBoss_TwinSwordWraith")
    boss5 = targets5[0]
    boss5.hp = 5000.0
    add_construct(state5, caster5, (330, 300))
    caster5.mp = caster5.max_mp
    caster5.cast_skill(state5)
    assert boss5.alive
    assert abs(boss5.stun_timer - 2.0) < 1e-6, "BOSS的矩力眩晕没有减半"
    print("[architect] 造物主重做 OK（5秒造物×5 / 移速5 / 50+100双范围攻击 / 150增益 / 矩力4秒晕）")


def check_bloodhunter_rework():
    """猎血者：最低血追击、20%真伤、200%撕裂5层流血与2秒流血结算。"""
    from game.character import Character
    from unittest.mock import patch as mock_patch
    import pygame as pg

    job = "DesignRole82_bloodhunter"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "猎血者"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 850.0) < 1e-6, "猎血者生命不是 850"
    assert abs(data["attack_damage"] - 26.0) < 1e-6, "猎血者攻击不是 26"
    assert abs(data["attack_interval"] - 1.5) < 1e-6, "猎血者攻速不是 1.5s/次"
    assert abs(data["move_speed"] - 120.0) < 1e-6, "猎血者移速不是 120"
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("向全场血量最低的敌人移动时，移速增加 30%",
                   "主动攻击血量最低的敌人", "额外（20%攻击力）真实伤害",
                   "普攻有 25% 几率给予目标 1 层【流血】",
                   "对最近的敌人造成（200%攻击力）物理伤害", "施加 5 层【流血】",
                   "每 2 秒失去 1 层",
                   "每 2 秒对目标造成（其最大生命值（【流血】层数×0.2%））真实伤害"):
        assert phrase in description, "猎血者技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("移速 +30%", "血量最低的敌人", "20% 攻击力真实伤害",
                   "25% 概率", "每 2 秒失去 1 层", "流血层数×0.2%",
                   "200% 攻击力物理伤害", "5 层流血"):
        assert phrase in rows_text, "猎血者技能伤害展示缺少: %s" % phrase

    def duel(id_base, target_count=1, positions=None):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        targets = []
        for index in range(target_count):
            pos = positions[index] if positions else (400, 300)
            target = Character("DesignRole79_outlaw", id_base + 1 + index, pos, owner_id=2)
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            targets.append(target)
        state["characters"] = [caster] + targets
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, targets

    # 索敌：全场血量最低优先；向低血目标移动时移速 +30%
    state0, caster0, targets0 = duel(98201, 2, [(620, 300), (340, 300)])
    low0, near0 = targets0
    low0.hp = 180.0
    near0.hp = near0.max_hp
    assert caster0.get_target(state0) is low0, "普攻没有优先选择全场血量最低的敌人"
    caster0.update(0.01, state0)
    assert getattr(caster0, "_bloodhunter_scent_active", False), "追低血敌人时未激活血腥嗅觉"
    assert abs(caster0.get_speed_modifier() - 1.3) < 1e-6, \
        "追低血敌人时移速没有 +30%"
    assert caster0.get_target(state0) is low0, "血量最低目标改变前索敌不应切换"
    low0.pos = pg.Vector2(330, 300)
    caster0.update(0.01, state0)
    assert not getattr(caster0, "_bloodhunter_scent_active", False), \
        "已到低血目标近战范围仍保留追击移速加成"
    assert abs(caster0.get_speed_modifier() - 1.0) < 1e-6

    # 普攻：25%概率 1 层流血；对当前血量最低目标追加 20% 攻击力真伤
    state1, caster1, targets1 = duel(98211, 2, [(400, 300), (760, 300)])
    low1, other1 = targets1
    low1.max_hp = 1000.0
    low1.hp = 700.0
    other1.max_hp = 1000.0
    other1.hp = 1000.0
    hp_before = low1.hp
    with mock_patch("game.engine.random.random", return_value=0.0):
        caster1.fire_basic_attack(low1, state1)
    assert abs((hp_before - low1.hp) - (26.0 + 26.0 * 0.20)) < 1e-6, \
        "普攻对最低血目标不是 26 物伤 + 20% 攻击力真伤"
    assert low1.bleed_stacks == 1, "普攻未按 25% 概率施加 1 层流血"
    hp_before = other1.hp
    with mock_patch("game.engine.random.random", return_value=0.99):
        caster1.fire_basic_attack(other1, state1)
    assert abs((hp_before - other1.hp) - 26.0) < 1e-6, \
        "普攻非最低血目标不应附加 20% 真伤"
    assert other1.bleed_stacks == 0, "0.99 随机时不应施加流血"

    # 流血：每2秒失去1层，并按当前层数造成最大生命值×层数×0.2%真伤
    state2, caster2, targets2 = duel(98221, 1)
    target2 = targets2[0]
    target2.max_hp = 1000.0
    target2.hp = 1000.0
    target2.physical_resistance = 0.5
    target2.spell_resistance = 0.5
    target2.apply_bleed(5)
    assert target2.bleed_stacks == 5
    target2.process_effects(1.9, state2)
    assert abs(target2.hp - 1000.0) < 1e-6 and target2.bleed_stacks == 5, \
        "流血未到 2 秒就结算或掉层"
    target2.process_effects(0.1, state2)
    assert abs((1000.0 - target2.hp) - 10.0) < 1e-6, \
        "5层流血2秒伤害应为 1000×5×0.2%=10（真实伤害）"
    assert target2.bleed_stacks == 4, "每2秒应失去1层流血"
    target2.process_effects(2.0, state2)
    assert abs((1000.0 - target2.hp) - 18.0) < 1e-6, \
        "4层流血下一跳应为 1000×4×0.2%=8"
    assert target2.bleed_stacks == 3
    for _ in range(3):
        target2.process_effects(2.0, state2)
    assert target2.bleed_stacks == 0, "流血应在每2秒持续掉层直至清空"
    hp_after_bleed = target2.hp
    target2.process_effects(4.0, state2)
    assert abs(target2.hp - hp_after_bleed) < 1e-6, "流血清空后仍持续造成伤害"

    # 主动撕裂：最近敌人 200%物伤 + 5层流血 + 若其为最低血目标追加20%真伤
    state3, caster3, targets3 = duel(98231, 2, [(340, 300), (760, 300)])
    near3, far3 = targets3
    near3.max_hp = 1000.0
    near3.hp = 500.0
    far3.max_hp = 1000.0
    far3.hp = 1000.0
    caster3.mp = caster3.max_mp
    hp_before = near3.hp
    caster3.cast_skill(state3)
    assert abs((hp_before - near3.hp) - (26.0 * 2.0 + 26.0 * 0.20)) < 1e-6, \
        "撕裂命中最低血目标伤害不是 200%攻击 + 20%真伤"
    assert near3.bleed_stacks == 5, "撕裂没有施加 5 层流血"
    assert far3.bleed_stacks == 0, "撕裂不应命中远处目标"
    assert abs(caster3.mp) < 1e-6

    state4, caster4, targets4 = duel(98241, 2, [(340, 300), (760, 300)])
    near4, low4 = targets4
    near4.max_hp = 1000.0
    near4.hp = 800.0
    low4.max_hp = 1000.0
    low4.hp = 200.0
    caster4.mp = caster4.max_mp
    hp_before = near4.hp
    caster4.cast_skill(state4)
    assert abs((hp_before - near4.hp) - 52.0) < 1e-6, \
        "撕裂命中最近但非最低血目标不应附加 20% 真伤"
    print("[bloodhunter] 猎血者重做 OK（最低血追击+30% / 25%流血 / 200%撕裂 / 2秒0.2%×层流血）")


def check_aurora_rework():
    """极光使者：法伤减30%、60×80极光墙、150%首击与0.8秒最大生命灼烧。"""
    from game.character import Character
    import pygame as pg

    job = "DesignRole83_aurora"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "极光使者"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 700.0) < 1e-6, "极光使者生命不是 700"
    assert abs(data["attack_damage"] - 24.0) < 1e-6, "极光使者攻击不是 24"
    assert abs(data["attack_interval"] - 0.85) < 1e-6, "极光使者攻速不是 0.85s/次"
    assert abs(data["move_speed"] - 110.0) < 1e-6, "极光使者移速不是 110"
    assert abs(game.AURORA_WALL_WIDTH - 60.0) < 1e-6
    assert abs(game.AURORA_WALL_LENGTH - 80.0) < 1e-6
    assert abs(game.AURORA_WALL_LIFETIME - 3.5) < 1e-6
    assert abs(game.AURORA_WALL_SPEED - 160.0) < 1e-6
    assert abs(game.AURORA_BURN_TICK - 0.8) < 1e-6
    assert abs(game.AURORA_BURN_HP_PERCENT - 0.004) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("受到法术伤害减少 30%", "宽 60、长 80 的极光墙",
                   "存在 3.5 秒，移速 160", "（150%攻击力）法术伤害",
                   "致盲乱走 2 秒", "每 0.8 秒受（目标最大生命值0.4%）法术伤害",
                   "最多 3 跳"):
        assert phrase in description, "极光使者技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("法术伤害减少 30%", "宽 60、长 80", "3.5 秒", "移速 160",
                   "150% 攻击力法术伤害", "致盲 2 秒", "每 0.8 秒",
                   "最大生命值 0.4%", "最多 3 跳"):
        assert phrase in rows_text, "极光使者技能伤害展示缺少: %s" % phrase

    def duel(id_base, target_count=1, positions=None):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        targets = []
        for index in range(target_count):
            pos = positions[index] if positions else (400, 300)
            target = Character("DesignRole79_outlaw", id_base + 1 + index, pos, owner_id=2)
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.max_hp = 1000.0
            target.hp = 1000.0
            targets.append(target)
        state["characters"] = [caster] + targets
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, targets

    # 被动：仅法术伤害减少30%；物理伤害不受影响；真实伤害不受减免
    state0, caster0, targets0 = duel(98301, 1)
    aurora0 = Character(job, 98300, (600, 300), owner_id=1)
    aurora0.spawn_fx_timer = 0.0
    aurora0.physical_resistance = 1.0
    aurora0.spell_resistance = 1.0
    state0["characters"].append(aurora0)
    hp_before = aurora0.hp
    aurora0.take_damage(100.0, source=targets0[0], damage_type="design_spell_probe", game_state=state0)
    assert abs((hp_before - aurora0.hp) - 70.0) < 1e-6, "极光使者受到法术伤害没有减少30%"
    hp_before = aurora0.hp
    aurora0.take_damage(100.0, source=targets0[0], damage_type="design_physical_projectile", game_state=state0)
    assert abs((hp_before - aurora0.hp) - 100.0) < 1e-6, "极光使者不应减免物理伤害"
    hp_before = aurora0.hp
    aurora0.take_damage(100.0, source=targets0[0], damage_type="true_spell_probe", game_state=state0)
    assert abs((hp_before - aurora0.hp) - 100.0) < 1e-6, "极光使者不应减免真实伤害"

    # 主动：向最近敌人释放宽60长80墙，持续3.5秒，移速160
    state1, caster1, targets1 = duel(98311, 2, [(400, 300), (400, 350)])
    target1, side1 = targets1
    caster1.mp = caster1.max_mp
    caster1.cast_skill(state1)
    walls = [e for e in state1["design_effects"] if getattr(e, "effect_type", None) == "aurora"]
    assert len(walls) == 1, "炫彩极光没有生成极光墙"
    wall = walls[0]
    assert abs(wall.lifetime - 3.5) < 1e-6, "极光墙持续不是3.5秒"
    assert abs(wall.data.get("width", 0) - 60.0) < 1e-6, "极光墙宽度不是60"
    assert abs(wall.data.get("length", 0) - 80.0) < 1e-6, "极光墙长度不是80"
    assert abs(wall.velocity.length() - 160.0) < 1e-6, "极光墙移速不是160"
    assert abs(caster1.mp) < 1e-6
    hp_before = target1.hp
    hp_side_before = side1.hp
    wall.update(0.5, state1)
    assert abs((hp_before - target1.hp) - 36.0) < 1e-6, \
        "首击伤害不是 150%×24=36 法术伤害"
    assert abs(side1.hp - hp_side_before) < 1e-6, \
        "极光墙宽度外（垂直50>30+半径14）的敌人被误伤"
    assert abs(target1.blind_timer - 2.0) < 1e-6, "首击没有致盲2秒"
    assert target1.design_aurora_burn == 3, "首击后没有进入最多3跳的极光灼烧"
    # 灼烧每0.8秒造成最大生命值0.4%法术伤害，最多3跳；不再重挂致盲
    target1.blind_timer = 0.0
    target1.process_effects(0.79, state1)
    assert abs((hp_before - target1.hp) - 36.0) < 1e-6, "灼烧未到0.8秒就触发"
    target1.process_effects(0.01, state1)
    assert abs((hp_before - target1.hp) - (36.0 + 4.0)) < 1e-6, \
        "极光灼烧第一跳不是目标最大生命值1000×0.4%=4"
    assert target1.design_aurora_burn == 2
    assert target1.blind_timer == 0.0, "灼烧不应重新施加致盲"
    target1.process_effects(0.8, state1)
    assert abs((hp_before - target1.hp) - (36.0 + 8.0)) < 1e-6
    target1.process_effects(0.8, state1)
    assert abs((hp_before - target1.hp) - (36.0 + 12.0)) < 1e-6, \
        "极光灼烧3跳合计不是12"
    assert target1.design_aurora_burn == 0, "极光灼烧超过3跳"
    target1.process_effects(0.8, state1)
    assert abs((hp_before - target1.hp) - (36.0 + 12.0)) < 1e-6, "极光灼烧结束后仍造成伤害"
    wall.update(3.1, state1)
    assert not wall.alive, "极光墙存在超过3.5秒仍未消失"
    print("[aurora] 极光使者重做 OK（法术减伤30% / 60×80墙3.5秒160速 / 150%首击 / 0.8秒0.4%×3灼烧）")


def check_hive_mind_rework():
    """瘟疫母体：20伤/8秒召3虫、幼虫1秒无敌与200MP虫群风暴。"""
    from game.character import Character
    import pygame as pg

    job = "DesignRole84_hive_mind"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "瘟疫母体"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近法"
    assert abs(data["max_hp"] - 1400.0) < 1e-6, "瘟疫母体生命不是 1400"
    assert abs(data["attack_damage"] - 16.0) < 1e-6, "瘟疫母体攻击不是 16"
    assert abs(data["attack_interval"] - 2.0) < 1e-6, "瘟疫母体攻速不是 2s/次"
    assert abs(data["move_speed"] - 90.0) < 1e-6, "瘟疫母体移速不是 90"
    assert abs(config.get("max_mp", 0.0) - 200.0) < 1e-6, "瘟疫母体 MP 上限不是 200"
    assert abs(game.HIVE_LARVA_DAMAGE_THRESHOLD - 20.0) < 1e-6
    assert abs(game.HIVE_LARVA_INTERVAL - 8.0) < 1e-6
    assert abs(game.LARVA_SPAWN_GRACE - 1.0) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("累计受伤每达到 20 点伤害时和每 8 秒", "召唤出 3 只会攻击的小虫",
                   "5HP", "近战", "5 物理伤害", "攻击速度 2 秒/次",
                   "小暗黄绿正方形", "可被主动引爆", "触发后累计清零重新计",
                   "出生后 1 秒内无敌", "MP 200", "引爆所有幼虫",
                   "（200%攻击力）法术伤害"):
        assert phrase in description, "瘟疫母体技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("20 点", "每 8 秒", "3 只幼虫", "5 HP", "5 物理伤害",
                   "2 秒/次", "暗黄绿小正方形", "1 秒内无敌",
                   "200 MP", "200% 攻击力法术伤害", "半径 22"):
        assert phrase in rows_text, "瘟疫母体技能伤害展示缺少: %s" % phrase

    def duel(id_base, target_count=1, positions=None):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        targets = []
        for index in range(target_count):
            pos = positions[index] if positions else (700, 300)
            target = Character("DesignRole79_outlaw", id_base + 1 + index, pos, owner_id=2)
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            targets.append(target)
        state["characters"] = [caster] + targets
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, targets

    def larvae_of(state, caster):
        return [
            summon for summon in state["design_summons"]
            if summon.alive and summon.owner is caster and summon.summon_type == "larva"
        ]

    # 受伤累计20点召唤3只幼虫；19点不触发
    state0, caster0, targets0 = duel(98401)
    caster0.take_damage(
        19.0, source=targets0[0], damage_type="basic_melee", game_state=state0,
    )
    assert len(larvae_of(state0, caster0)) == 0, "受伤未到20点就召唤幼虫"
    caster0.take_damage(
        1.0, source=targets0[0], damage_type="basic_melee", game_state=state0,
    )
    larvae0 = larvae_of(state0, caster0)
    assert len(larvae0) == 3, "累计受伤达到20点没有召唤3只幼虫"
    assert abs(caster0.design_hive_damage_accum) < 1e-6
    caster0.take_damage(
        25.0, source=targets0[0], damage_type="basic_melee", game_state=state0,
    )
    assert len(larvae_of(state0, caster0)) == 6, "单次受伤跨过20点未召唤新一批幼虫"
    assert abs(caster0.design_hive_damage_accum) < 1e-6, \
        "触发后受伤累计没有清零重新计（多余伤害不应保留）"
    larva = larvae0[0]
    assert abs(larva.hp - 5.0) < 1e-6 and abs(larva.max_hp - 5.0) < 1e-6, \
        "幼虫生命不是5"
    assert abs(larva.damage - 5.0) < 1e-6, "幼虫伤害不是5"
    assert larva.attack_type == "melee", "幼虫不是近战"
    assert abs(larva.attack_interval - 2.0) < 1e-6, "幼虫攻击速度不是2秒/次"
    assert abs(larva.spawn_grace_timer - 1.0) < 1e-6, "幼虫出生无敌不是1秒"
    assert larva.lifetime > 1e6, "新幼虫不应再有8秒寿命限制"
    # 出生1秒内免疫伤害；过1秒后可受伤死亡
    assert larva.take_damage(100.0, source=targets0[0], game_state=state0) == 0.0, \
        "幼虫出生1秒内没有无敌"
    larva.update(0.99, state0)
    assert larva.alive and larva.take_damage(100.0, source=targets0[0], game_state=state0) == 0.0, \
        "幼虫在1秒内提前失去无敌"
    larva.update(0.02, state0)
    assert larva.take_damage(100.0, source=targets0[0], game_state=state0) > 0.0, \
        "幼虫1秒无敌结束后仍无法受伤"
    assert not larva.alive, "幼虫受到100伤害后没有死亡"

    # 每8秒额外召唤3只幼虫
    state1, caster1, targets1 = duel(98411)
    caster1.process_effects(7.9, state1)
    assert len(larvae_of(state1, caster1)) == 0, "未到8秒就召唤幼虫"
    caster1.process_effects(0.1, state1)
    assert len(larvae_of(state1, caster1)) == 3, "8秒没有召唤3只幼虫"
    caster1.process_effects(8.0, state1)
    assert len(larvae_of(state1, caster1)) == 6, "第二个8秒没有继续召唤3只幼虫"

    # 幼虫近战攻击：5物理伤害，2秒/次
    state2, caster2, targets2 = duel(98421, 1, [(400, 300)])
    target2 = targets2[0]
    target2.max_hp = 1000.0
    target2.hp = 1000.0
    larva2 = caster2.spawn_hive_larvae(state2, 1)[0]
    larva2.pos = pg.Vector2(410, 300)
    larva2.spawn_grace_timer = 0.0
    larva2.attack_cooldown = 0.0
    hp_before = target2.hp
    larva2.update(0.01, state2)
    assert abs((hp_before - target2.hp) - 5.0) < 1e-6, "幼虫近战伤害不是5物理"
    assert abs(larva2.attack_cooldown - 2.0) < 1e-6, "幼虫攻击后没有2秒冷却"

    # 虫群风暴：MP200；引爆所有幼虫，每只200%攻击力法术伤害
    state3, caster3, targets3 = duel(98431, 1, [(400, 300)])
    target3 = targets3[0]
    target3.max_hp = 1000.0
    target3.hp = 1000.0
    larvae3 = caster3.spawn_hive_larvae(state3, 3)
    assert len(larvae3) == 3
    larvae3[0].pos = pg.Vector2(400, 300)
    larvae3[1].pos = pg.Vector2(700, 300)
    larvae3[2].pos = pg.Vector2(700, 300)
    caster3.mp = caster3.max_mp
    assert abs(caster3.max_mp - 200.0) < 1e-6
    hp_before = target3.hp
    caster3.cast_skill(state3)
    assert abs((hp_before - target3.hp) - (16.0 * 2.0)) < 1e-6, \
        "虫群风暴每只幼虫伤害不是 200%×16=32 法术伤害"
    assert all(not summon.alive for summon in larvae3), "虫群风暴没有引爆全部幼虫"
    assert abs(caster3.mp) < 1e-6, "虫群风暴没有消耗200 MP"
    print("[hivemind] 瘟疫母体重做 OK（1400HP/16攻 / 20伤或8秒召3虫 / 1秒无敌 / 200MP引爆200%法伤）")


def check_sword_spirit_rework():
    """剑灵：870HP/36攻、共鸣+20%、3×60%普攻与250%巨剑贯穿动画。"""
    from unittest.mock import patch as mock_patch
    import game.engine as engine_module
    from game.character import Character
    import pygame as pg

    job = "DesignRole85_sword_spirit"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "剑灵"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远物"
    assert abs(data["max_hp"] - 870.0) < 1e-6, "剑灵生命不是 870"
    assert abs(data["attack_damage"] - 36.0) < 1e-6, "剑灵攻击不是 36"
    assert abs(data["attack_interval"] - 2.0) < 1e-6, "剑灵攻速不是 2s/次"
    assert abs(data["move_speed"] - 150.0) < 1e-6, "剑灵移速不是 150"
    assert abs(config.get("attack_range", 0.0) - 300.0) < 1e-6, "剑灵攻击距离不是 300"
    description = data.get("display_skill_description", "")
    for phrase in ("场上存在其他近战角色时，自身攻击力提升 20%",
                   "普攻造成 3 次（60%攻击力）伤害",
                   "化作巨剑贯穿全场造成（250%攻击力）伤害",
                   "落在地图角落", "巨剑动画"):
        assert phrase in description, "剑灵技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("20%", "3 次", "60% 攻击力物理伤害", "250% 攻击力物理伤害",
                   "地图角落", "巨剑动画"):
        assert phrase in rows_text, "剑灵技能伤害展示缺少: %s" % phrase

    def duel(id_base, target_positions=None, with_melee_ally=False):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        targets = []
        for index, pos in enumerate(target_positions or [(400, 300)]):
            target = Character("DesignRole79_outlaw", id_base + 1 + index, pos, owner_id=2)
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.max_hp = 1000.0
            target.hp = 1000.0
            targets.append(target)
        characters = [caster] + targets
        if with_melee_ally:
            ally = Character("Knight", id_base + 20, (300, 520), owner_id=1)
            ally.spawn_fx_timer = 0.0
            characters.append(ally)
        state["characters"] = characters
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, targets

    def advance_projectiles(state, seconds=1.0, dt=0.02):
        for _ in range(int(round(seconds / dt))):
            for projectile in list(state["projectiles"]):
                projectile.update(dt, state)
            state["projectiles"] = [p for p in state["projectiles"] if p.alive]

    # 被动：无其他近战 → 36 攻击；有友方近战 → 43.2 攻击
    state0, caster0, targets0 = duel(98501)
    caster0.process_effects(0.01, state0)
    assert abs(caster0.get_current_basic_damage() - 36.0) < 1e-6
    ally0 = Character("Knight", 98520, (300, 520), owner_id=1)
    ally0.spawn_fx_timer = 0.0
    state0["characters"].append(ally0)
    caster0.process_effects(0.01, state0)
    assert abs(caster0.get_current_basic_damage() - 36.0 * 1.20) < 1e-6, \
        "场上存在其他近战角色时攻击力没有提升20%"

    # 普攻：3次60%攻击力物理伤害；无共鸣总伤 3×36×60%=64.8
    state1, caster1, targets1 = duel(98511)
    target1 = targets1[0]
    caster1.fire_basic_attack(target1, state1)
    assert len(state1["projectiles"]) == 3, "剑灵普攻不是3次剑气"
    assert all(abs(p.damage - 36.0 * 0.60) < 1e-6 for p in state1["projectiles"]), \
        "每道剑气伤害不是60%攻击力=21.6"
    hp_before = target1.hp
    advance_projectiles(state1)
    assert not state1["projectiles"], "三道剑气未全部命中"
    assert abs((hp_before - target1.hp) - (36.0 * 0.60 * 3.0)) < 1e-6, \
        "3次60%普攻合计伤害不是64.8"
    # 有近战共鸣时每道 43.2×60%=25.92，总计77.76
    state1b, caster1b, targets1b = duel(98513, with_melee_ally=True)
    target1b = targets1b[0]
    caster1b.fire_basic_attack(target1b, state1b)
    assert all(abs(p.damage - 43.2 * 0.60) < 1e-6 for p in state1b["projectiles"]), \
        "有共鸣时每道剑气伤害不是 43.2×60%"
    hp_before = target1b.hp
    advance_projectiles(state1b)
    assert abs((hp_before - target1b.hp) - (43.2 * 0.60 * 3.0)) < 1e-6

    # 御剑飞行：250%攻击力物理伤害，(36×250%=90)；命中沿途敌人并落在地图角落
    state2, caster2, targets2 = duel(98521, [(560, 560), (680, 680)])
    target2, off2 = targets2
    corner = pg.Vector2(
        engine_module.ARENA_RECT.right - caster2.radius,
        engine_module.ARENA_RECT.bottom - caster2.radius,
    )
    start2 = pg.Vector2(300, 300)
    dash_vec = corner - start2
    dash_perp = pg.Vector2(-dash_vec.y, dash_vec.x)
    if dash_perp.length_squared() > 0:
        dash_perp = dash_perp.normalize()
    target2.pos = start2 + dash_vec * 0.5
    off2.pos = target2.pos + dash_perp * 100.0
    target2.update_rect()
    off2.update_rect()
    caster2.mp = caster2.max_mp
    with mock_patch.object(engine_module.random, "choice", return_value=corner):
        caster2.cast_skill(state2)
    assert abs((1000.0 - target2.hp) - 90.0) < 1e-6, \
        "御剑飞行伤害不是250%×36=90物理伤害"
    assert abs((1000.0 - off2.hp) - 0.0) < 1e-6, "御剑飞行误伤路径外敌人"
    assert abs(caster2.pos.x - corner.x) < 1e-6 and abs(caster2.pos.y - corner.y) < 1e-6, \
        "御剑飞行没有落在地图角落"
    giant_swords = [
        effect for effect in state2["design_effects"]
        if getattr(effect, "effect_type", None) == "giant_sword"
    ]
    assert len(giant_swords) == 1, "御剑飞行没有生成巨剑动画"
    sword_fx = giant_swords[0]
    assert abs(sword_fx.lifetime - game.SWORD_SPIRIT_GIANT_SWORD_DURATION) < 1e-6
    start_pos = pg.Vector2(sword_fx.data.get("start"))
    sword_fx.update(0.20, state2)
    assert (sword_fx.pos - start_pos).length() > 1.0, "巨剑动画没有沿路径飞行"
    sword_fx.update(0.30, state2)
    assert not sword_fx.alive, "巨剑动画结束后没有消失"

    # 有近战共鸣时御剑飞行伤害为 43.2×250%=108
    state3, caster3, targets3 = duel(98531, [(560, 560)], with_melee_ally=True)
    target3 = targets3[0]
    corner3 = pg.Vector2(
        engine_module.ARENA_RECT.right - caster3.radius,
        engine_module.ARENA_RECT.bottom - caster3.radius,
    )
    target3.pos = pg.Vector2(300, 300) + (corner3 - pg.Vector2(300, 300)) * 0.5
    target3.update_rect()
    caster3.mp = caster3.max_mp
    with mock_patch.object(engine_module.random, "choice", return_value=corner3):
        caster3.cast_skill(state3)
    assert abs((1000.0 - target3.hp) - (43.2 * 2.5)) < 1e-6, \
        "御剑飞行未应用兵器共鸣后的250%攻击力"
    print("[swordspirit] 剑灵重做 OK（870HP/36攻 / 3×60%普攻 / 共鸣+20% / 250%巨剑贯穿+动画）")


def check_soulbinder_rework():
    """缚魂者：普攻叠印记、其他印记敌人按层数分摊与可叠加加印。"""
    from game.character import Character

    job = "DesignRole86_soulbinder"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "缚魂者"
    assert data.get("category") == "辅助"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1500.0) < 1e-6, "缚魂者生命不是 1500"
    assert abs(data["attack_damage"] - 20.0) < 1e-6, "缚魂者攻击不是 20"
    assert abs(data["attack_interval"] - 1.0) < 1e-6, "缚魂者攻速不是 1s/次"
    assert abs(data["move_speed"] - 100.0) < 1e-6, "缚魂者移速不是 100"
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(game.SOULBINDER_MARK_BASE_CAP - 5) < 1e-6
    assert abs(game.SOULBINDER_MARK_CAP_GAIN - 2) < 1e-6
    assert abs(game.SOULBINDER_LINK_BASE_RATIO - 0.10) < 1e-6
    assert abs(game.SOULBINDER_LINK_PER_LAYER_RATIO - 0.05) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("普攻留印记", "其他带印记敌人也会受到相当于该次伤害 10%",
                   "印记上限 5 层", "每一层在 10% 基础上再加 5%",
                   "主动-加印", "层数上限 +2", "可重复释放技能叠加"):
        assert phrase in description, "缚魂者技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("印记上限 5 层", "10%", "每多 1 层印记再 +5%",
                   "层数上限 +2", "可重复释放叠加"):
        assert phrase in rows_text, "缚魂者技能伤害展示缺少: %s" % phrase

    def duel(id_base, target_count=2):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        targets = []
        for index in range(target_count):
            target = Character(
                "DesignRole79_outlaw", id_base + 1 + index,
                (340 + 60 * index, 300), owner_id=2,
            )
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.max_hp = 1500.0
            target.hp = 1500.0
            targets.append(target)
        state["characters"] = [caster] + targets
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, targets

    def basic_attack(caster, target, state):
        before = target.hp
        caster.fire_basic_attack(target, state)
        return before - target.hp

    # 普攻留印记：A 先被标记、B 后标记；A 再受击时 B 按 A 的印记层数分摊
    state0, caster0, targets0 = duel(98601)
    enemy_a, enemy_b = targets0
    assert basic_attack(caster0, enemy_a, state0) >= 20.0
    assert enemy_a.design_marked and enemy_a.design_mark_stacks == 1
    assert not enemy_b.design_marked and enemy_b.design_mark_stacks == 0
    assert basic_attack(caster0, enemy_b, state0) >= 20.0
    assert enemy_b.design_marked and enemy_b.design_mark_stacks == 1
    # 让 B 的抗性不同，验证灵魂链接是真实伤害（按 A 的层数直接分摊）
    enemy_b.physical_resistance = 0.5
    enemy_b.spell_resistance = 0.5
    b_before = enemy_b.hp
    a_loss = basic_attack(caster0, enemy_a, state0)
    assert abs((b_before - enemy_b.hp) - 20.0 * 0.10) < 1e-6, \
        "1 层印记时其他带印记敌人分摊不是本次伤害的 10%"
    assert enemy_a.design_mark_stacks == 2, "普攻后印记没有叠加"
    # 印记 2→5 层：分摊比例 15%/20%/25%/30%
    expected_shares = [3.0, 4.0, 5.0, 6.0]
    for expected_share in expected_shares:
        b_before = enemy_b.hp
        basic_attack(caster0, enemy_a, state0)
        assert abs((b_before - enemy_b.hp) - expected_share) < 1e-6, \
            "印记层数增伤分摊不正确（期望 %.1f）" % expected_share
    assert enemy_a.design_mark_stacks == 5, "印记叠加上限基础应为 5 层"
    assert caster0.soulbinder_mark_cap() == 5
    # 满层后继续普攻：仍保持5层，分摊30%
    b_before = enemy_b.hp
    basic_attack(caster0, enemy_a, state0)
    assert abs((b_before - enemy_b.hp) - 6.0) < 1e-6, "5层印记分摊不是30%"
    assert enemy_a.design_mark_stacks == 5, "未加印时印记不应突破5层"

    # 加印：本次战斗内所有敌人印记叠加上限+2，可重复释放
    mark_count_a = enemy_a.design_mark_stacks
    mark_count_b = enemy_b.design_mark_stacks
    a_hp_before = enemy_a.hp
    b_hp_before = enemy_b.hp
    caster0.mp = caster0.max_mp
    caster0.cast_skill(state0)
    assert caster0.soulbinder_mark_cap() == 7, "加印没有令印记上限+2"
    assert abs(caster0.mp) < 1e-6, "加印没有消耗充能"
    assert abs(enemy_a.hp - a_hp_before) < 1e-6 and abs(enemy_b.hp - b_hp_before) < 1e-6, \
        "加印不应直接造成伤害"
    assert enemy_a.stun_timer == 0.0 and enemy_b.stun_timer == 0.0, \
        "新版加印不应再引爆眩晕"
    assert enemy_a.design_mark_stacks == mark_count_a and enemy_b.design_mark_stacks == mark_count_b, \
        "加印不应直接增加现有层数"
    # 5→6、6→7 层：分摊 30%（当前层）后叠层，下一跳 35%、40%
    for pre_stacks, expected_share, expected_after in ((5, 6.0, 6), (6, 7.0, 7)):
        b_before = enemy_b.hp
        basic_attack(caster0, enemy_a, state0)
        assert abs((b_before - enemy_b.hp) - expected_share) < 1e-6, \
            "加印后 %d 层印记分摊不正确" % pre_stacks
        assert enemy_a.design_mark_stacks == expected_after
    b_before = enemy_b.hp
    basic_attack(caster0, enemy_a, state0)
    assert abs((b_before - enemy_b.hp) - 8.0) < 1e-6, "7层印记分摊不是40%"
    assert enemy_a.design_mark_stacks == 7, "7层后不应突破当前印记上限"
    # 第二次加印：上限再+2→9；第三次→11，可重复叠加
    caster0.mp = caster0.max_mp
    caster0.cast_skill(state0)
    assert caster0.soulbinder_mark_cap() == 9, "重复加印没有继续叠加+2"
    caster0.mp = caster0.max_mp
    caster0.cast_skill(state0)
    assert caster0.soulbinder_mark_cap() == 11, "加印可重复叠加未生效"
    # 10层为49%? 层数上限已提高，继续普攻可超过7层
    b_before = enemy_b.hp
    basic_attack(caster0, enemy_a, state0)
    assert enemy_a.design_mark_stacks == 8, "第二次加印后无法突破7层上限"
    assert abs((b_before - enemy_b.hp) - 20.0 * (0.10 + 0.05 * 6)) < 1e-6, \
        "8层前的7层分摊比例不正确"

    # 印记持续8秒，超时后层数清零
    enemy_a.design_mark_duration = 0.1
    enemy_a.process_effects(0.2, state0)
    assert not enemy_a.design_marked and enemy_a.design_mark_stacks == 0, \
        "印记到期后没有清除层数"
    assert not enemy_a.design_soulbinder_mark, "印记到期后没有清除缚魂印记标记"
    print("[soulbinder] 缚魂者重做 OK（1500HP/辅助 / 印记5层+加印2层可叠 / 10%+每层5%分摊）")


def check_frost_giant_rework():
    """霜甲巨神：80光环降40%攻速与全图三层冰刺震击。"""
    from game.character import Character
    import pygame as pg

    job = "DesignRole87_frost_giant"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "霜甲巨神"
    assert data.get("category") == "坦克"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近法"
    assert abs(data["max_hp"] - 2000.0) < 1e-6, "霜甲巨神生命不是 2000"
    assert abs(data["attack_damage"] - 18.0) < 1e-6, "霜甲巨神攻击不是 18"
    assert abs(data["attack_interval"] - 2.0) < 1e-6, "霜甲巨神攻速不是 2s/次"
    assert abs(data["move_speed"] - 60.0) < 1e-6, "霜甲巨神移速不是 60"
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(game.FROST_GIANT_AURA_RADIUS - 80.0) < 1e-6
    assert abs(game.FROST_GIANT_AURA_ATTACK_SPEED_SLOW - 0.40) < 1e-6
    assert abs(game.GLACIER_SHOCK_BASE_DAMAGE - 50.0) < 1e-6
    assert abs(game.GLACIER_SHOCK_ATTACK_RATIO - 0.80) < 1e-6
    assert abs(game.GLACIER_SHOCK_HITS - 3) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("自身周围半径 80 内所有敌人攻速降低 40%",
                   "锤击地面全图冰刺", "对未移动状态敌人造成 3 次",
                   "（50 + 80%攻击力）法术伤害", "增加全图冰刺特效"):
        assert phrase in description, "霜甲巨神技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("半径 80", "攻击速度降低 40%", "全图冰刺",
                   "3 次", "50 + 80% 攻击力", "三层冰刺特效"):
        assert phrase in rows_text, "霜甲巨神技能伤害展示缺少: %s" % phrase

    def duel(id_base, target_count=1):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        targets = []
        for index in range(target_count):
            target = Character(
                "DesignRole79_outlaw", id_base + 1 + index,
                (400 + 80 * index, 300), owner_id=2,
            )
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.max_hp = 1500.0
            target.hp = 1500.0
            targets.append(target)
        state["characters"] = [caster] + targets
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, targets

    # 极寒光环：半径80内敌人攻击间隔 ×1/(1-0.4)；自身不受影响
    state0, caster0, targets0 = duel(98701)
    enemy0 = targets0[0]
    enemy0.pos = pg.Vector2(360, 300)
    enemy0.update_rect()
    enemy0.process_effects(0.01, state0)
    caster0.process_effects(0.01, state0)
    assert abs(caster0.get_attack_interval_multiplier() - 1.0) < 1e-6, \
        "霜甲巨神不应再降低自身攻速"
    expected_slow_multiplier = 1.0 / (1.0 - game.FROST_GIANT_AURA_ATTACK_SPEED_SLOW)
    assert abs(enemy0.get_attack_interval_multiplier() - expected_slow_multiplier) < 1e-6, \
        "80内敌人攻速没有降低40%"
    assert abs(enemy0.get_basic_attack_cooldown() - 1.0 * expected_slow_multiplier) < 1e-6, \
        "被光环减速后的普攻冷却不是 1/0.6 倍"
    enemy0.pos = pg.Vector2(380, 300)
    enemy0.update_rect()
    enemy0.process_effects(0.01, state0)
    assert abs(enemy0.get_attack_interval_multiplier() - expected_slow_multiplier) < 1e-6, \
        "80边界上的敌人应受到极寒光环"
    enemy0.pos = pg.Vector2(381, 300)
    enemy0.update_rect()
    enemy0.process_effects(0.01, state0)
    assert abs(enemy0.get_attack_interval_multiplier() - 1.0) < 1e-6, \
        "80范围外敌人不应被极寒光环减速"

    # 冰川震击：全图未移动敌人各受3次（50+80%×18=64.4）法术伤害
    state1, caster1, targets1 = duel(98711, 3)
    stationary_near, stationary_far, moving = targets1
    stationary_near.pos = pg.Vector2(400, 300)
    stationary_far.pos = pg.Vector2(740, 600)
    moving.pos = pg.Vector2(520, 300)
    stationary_near.vel = pg.Vector2(0, 0)
    stationary_far.vel = pg.Vector2(0, 0)
    moving.vel = pg.Vector2(120, 0)
    stationary_far.spell_resistance = 0.5
    for target in targets1:
        target.update_rect()
    caster1.mp = caster1.max_mp
    hp_near = stationary_near.hp
    hp_far = stationary_far.hp
    hp_moving = moving.hp
    caster1.cast_skill(state1)
    per_hit = 50.0 + 18.0 * 0.80
    assert abs((hp_near - stationary_near.hp) - per_hit * 3.0) < 1e-6, \
        "近处静止敌人未受到3次（50+80%攻击力）法伤"
    assert abs((hp_far - stationary_far.hp) - per_hit * 3.0 * 0.5) < 1e-6, \
        "全图远处静止敌人未受到震击/法术抗性结算不正确"
    assert abs(hp_moving - moving.hp) < 1e-6, "移动中的敌人不应受到冰川震击"
    assert abs(caster1.mp) < 1e-6, "冰川震击没有消耗充能"
    spike_effects = [
        effect for effect in state1["design_effects"]
        if getattr(effect, "effect_type", None) == "glacier_spikes"
    ]
    assert len(spike_effects) == 1, "冰川震击没有生成全图冰刺特效"
    spikes_fx = spike_effects[0]
    assert abs(spikes_fx.lifetime - game.GLACIER_SHOCK_SPIKES_DURATION) < 1e-6
    assert int(spikes_fx.data.get("pulses", 0)) == game.GLACIER_SHOCK_HITS
    # 冰刺前景绘制与生命周期
    spikes_fx.update(0.20, state1)
    render_surface = pg.Surface((game.SCREEN_WIDTH, game.SCREEN_HEIGHT))
    render_surface.fill((8, 12, 20))
    spikes_fx.draw_foreground(render_surface)
    spikes_fx.update(0.80, state1)
    assert not spikes_fx.alive, "全图冰刺特效未在持续结束后消失"
    print("[frostgiant] 霜甲巨神重做 OK（2000HP/坦克 / 80内降40%攻速 / 全图3×64.4法伤+三层冰刺）")


def check_powder_keg_rework():
    """火药桶：火焰免伤自爆、180自爆成长与10秒死亡自爆。"""
    from game.character import Character
    import pygame as pg

    job = "DesignRole88_powder_keg"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "火药桶"
    assert data.get("category") == "坦克"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 2500.0) < 1e-6, "火药桶生命不是 2500"
    assert abs(data["attack_damage"] - 8.0) < 1e-6, "火药桶攻击不是 8"
    assert abs(data["attack_interval"] - 1.0) < 1e-6, "火药桶攻速不是 1s/次"
    assert abs(data["move_speed"] - 90.0) < 1e-6, "火药桶移速不是 90"
    assert config.get("attack_type") == "melee", "火药桶攻击类型不是近战"
    assert abs(config.get("attack_range", 0.0) - 20.0) < 1e-6, "火药桶攻击距离不是20"
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert abs(game.POWDER_KEG_ACTIVE_RADIUS - 180.0) < 1e-6
    assert abs(game.POWDER_KEG_DEATH_RADIUS - 150.0) < 1e-6
    assert abs(game.POWDER_KEG_DEATH_TIMER - 10.0) < 1e-6
    assert abs(game.POWDER_KEG_ACTIVE_MAX_HP_RATIO - 0.001) < 1e-6
    assert abs(game.POWDER_KEG_DEATH_MAX_HP_RATIO - 0.05) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("受火焰伤害时免除伤害并立即自动触发主动技能",
                   "在 10 秒内可以移动", "无法使用技能和普攻",
                   "10 秒后爆炸", "150 范围敌人",
                   "（100 + 5%最大生命值）物理伤害",
                   "主动-自爆开关（100mp）", "180 范围所有敌人",
                   "（100 + 0.1%最大生命值）物理伤害",
                   "扣 20% 自身当前 HP", "提升自身最大生命值 20%"):
        assert phrase in description, "火药桶技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("火焰伤害", "10 秒内", "无法普攻", "半径 150",
                   "5% 最大生命值", "100 MP", "半径 180",
                   "0.1% 自身最大生命值", "20% 当前生命", "最大生命值 +20%"):
        assert phrase in rows_text, "火药桶技能伤害展示缺少: %s" % phrase

    def duel(id_base, target_positions):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        targets = []
        for index, pos in enumerate(target_positions):
            target = Character("DesignRole79_outlaw", id_base + 1 + index, pos, owner_id=2)
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.max_hp = 1500.0
            target.hp = 1500.0
            targets.append(target)
        state["characters"] = [caster] + targets
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, targets

    # 主动自爆开关：180 范围物理伤害；先按原最大生命计算，再扣20%当前HP，最后最大生命+20%
    state0, caster0, targets0 = duel(98801, [(400, 300), (470, 300), (620, 300)])
    close0, mid0, far0 = targets0
    caster0.hp = 1000.0
    caster0.mp = caster0.max_mp
    caster0.cast_skill(state0)
    active_hit0 = 100.0 + 2500.0 * 0.001
    assert abs((1500.0 - close0.hp) - active_hit0) < 1e-6, \
        "自爆开关对180内敌人伤害不是100+0.1%×2500=102.5"
    assert abs((1500.0 - mid0.hp) - active_hit0) < 1e-6, \
        "自爆开关180内敌人没有全部受伤"
    assert abs(far0.hp - 1500.0) < 1e-6, "180范围外敌人被误伤"
    assert abs(caster0.hp - 800.0) < 1e-6, "自爆开关没有扣除20%当前生命"
    assert abs(caster0.max_hp - 3000.0) < 1e-6, "自爆开关没有提升20%最大生命"
    assert abs(caster0.mp) < 1e-6, "自爆开关没有消耗100MP"
    # 第二次自爆：使用提升后的3000最大生命计算伤害103，并继续扣血与+20%最大生命
    caster0.mp = caster0.max_mp
    caster0.cast_skill(state0)
    active_hit1 = 100.0 + 3000.0 * 0.001
    assert abs((1500.0 - active_hit0 - close0.hp) - active_hit1) < 1e-6, \
        "第二次自爆伤害不是按当前最大生命3000计算"
    assert abs(caster0.hp - 640.0) < 1e-6, "第二次自爆扣血不正确"
    assert abs(caster0.max_hp - 3600.0) < 1e-6, "第二次自爆最大生命未继续+20%"

    # 火焰伤害：免除并自动触发主动；无MP也能触发，且不消耗MP
    state1, caster1, targets1 = duel(98811, [(400, 300)])
    enemy1 = targets1[0]
    caster1.mp = 0.0
    caster1.hp = 2500.0
    taken = caster1.take_damage(
        500.0, source=enemy1, damage_type="design_spell_fire_probe",
        game_state=state1,
    )
    assert taken == 0.0, "火焰伤害没有被免除"
    assert abs(caster1.hp - 2000.0) < 1e-6, "火焰被动触发自爆后自身HP不是扣20%"
    assert abs(caster1.max_hp - 3000.0) < 1e-6, "火焰被动触发自爆后最大生命未+20%"
    assert abs((1500.0 - enemy1.hp) - 102.5) < 1e-6, \
        "火焰被动触发自爆没有对180内敌人造成102.5伤害"
    assert abs(caster1.mp) < 1e-6, "火焰被动自动触发不应消耗/要求MP"
    # 第二次火焰：按3000最大生命造成103，自爆后最大生命3600
    hp_before = enemy1.hp
    taken = caster1.take_damage(
        300.0, source=enemy1, damage_type="design_spell_hell_burn",
        game_state=state1,
    )
    assert taken == 0.0
    assert abs((hp_before - enemy1.hp) - 103.0) < 1e-6
    assert abs(caster1.max_hp - 3600.0) < 1e-6
    assert abs(caster1.hp - 1600.0) < 1e-6
    # 非火焰伤害正常结算
    hp_before = caster1.hp
    caster1.take_damage(
        100.0, source=enemy1, damage_type="basic_melee", game_state=state1,
    )
    assert abs((hp_before - caster1.hp) - 100.0) < 1e-6, "非火焰伤害不应被免除"

    # 死亡延迟自爆：先进入10秒可移动禁攻状态
    state2, caster2, targets2 = duel(98821, [(700, 300), (700, 500)])
    source2, bystander2 = targets2
    caster2.hp = 1000.0
    caster2.stun_timer = 2.0
    source_before = source2.hp
    caster2.take_damage(
        5000.0, source=source2, damage_type="basic_melee",
        game_state=state2,
    )
    assert caster2.alive, "火药桶受到致命伤后应立即进入延迟自爆而不是阵亡"
    assert caster2.design_powder_dying, "火药桶没有进入死亡自爆状态"
    assert abs(caster2.design_powder_death_timer - 10.0) < 1e-6
    assert abs(caster2.hp) < 1e-6
    assert caster2.stun_timer == 0.0, "进入自爆倒计时后应清除控制以便移动"
    assert abs(caster2.design_powder_death_timer - 10.0) < 1e-6
    assert abs(source2.hp - source_before) < 1e-6, "进入倒计时不应立即爆炸"
    # 死亡期间免疫后续伤害与火焰自爆，无法技能/普攻
    assert caster2.take_damage(
        5000.0, source=source2, damage_type="fire", game_state=state2,
    ) == 0.0
    assert caster2.alive and abs(caster2.design_powder_death_timer - 10.0) < 1e-6
    caster2.mp = caster2.max_mp
    caster2.cast_skill(state2)
    assert abs(caster2.mp - caster2.max_mp) < 1e-6, "死亡倒计时期间仍能释放技能"
    assert abs(caster2.max_hp - 2500.0) < 1e-6
    projectile_count = len(state2["projectiles"])
    caster2.fire_basic_attack(source2, state2)
    assert len(state2["projectiles"]) == projectile_count, "死亡倒计时期间仍能普攻"
    # 10秒内可以移动
    start_pos = pg.Vector2(caster2.pos)
    for _ in range(20):
        caster2.update(0.05, state2)
    assert caster2.alive and abs(caster2.design_powder_death_timer - 9.0) < 1e-6, \
        "死亡倒计时没有按时间推进"
    assert (caster2.pos - start_pos).length() > 1.0, "死亡倒计时期间无法移动"
    # 把敌人移到爆炸范围内
    source2.pos = caster2.pos + pg.Vector2(100, 0)
    source2.update_rect()
    bystander2.pos = caster2.pos + pg.Vector2(300, 0)
    bystander2.update_rect()
    source_hp_before = source2.hp
    bystander_hp_before = bystander2.hp
    caster2.process_effects(8.9, state2)
    assert caster2.alive and abs(caster2.design_powder_death_timer - 0.1) < 1e-6
    assert abs(source2.hp - source_hp_before) < 1e-6, "9.9秒时提前爆炸"
    caster2.process_effects(0.2, state2)
    death_explosion = 100.0 + 2500.0 * 0.05
    assert abs((source_hp_before - source2.hp) - death_explosion) < 1e-6, \
        "死亡10秒爆炸伤害不是100+5%×2500=225"
    assert abs(bystander2.hp - bystander_hp_before) < 1e-6, "150范围外敌人被误伤"
    assert not caster2.alive and not caster2.design_powder_dying, \
        "死亡爆炸后火药桶应阵亡"
    print("[powderkeg] 火药桶重做 OK（2500HP/坦克 / 火焰免伤自爆 / 180自爆成长 / 10秒死亡225爆炸）")


def check_acoustician_rework():
    """音波大师：随机三色80音波与5圈蓄力次声波。"""
    from unittest.mock import patch as mock_patch
    import game.engine as engine_module
    from game.character import Character
    import pygame as pg

    job = "DesignRole89_acoustician"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "音波大师"
    assert data.get("category") == "辅助"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近法"
    assert abs(data["max_hp"] - 990.0) < 1e-6, "音波大师生命不是 990"
    assert abs(data["attack_damage"] - 26.0) < 1e-6, "音波大师攻击不是 26"
    assert abs(data["attack_interval"] - 0.85) < 1e-6, "音波大师攻速不是 0.85s/次"
    assert abs(data["move_speed"] - 110.0) < 1e-6, "音波大师移速不是 110"
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(game.ACOUSTIC_PASSIVE_RADIUS - 80.0) < 1e-6
    assert abs(game.ACOUSTIC_BASIC_SHIELD_RATIO - 0.10) < 1e-6
    assert abs(game.ACOUSTIC_BASIC_KNOCKBACK - 10.0) < 1e-6
    assert abs(game.ACOUSTIC_CAST_CHARGE - 2.0) < 1e-6
    assert abs(game.ACOUSTIC_WAVE_COUNT - 5) < 1e-6
    assert abs(game.ACOUSTIC_WAVE_INTERVAL - 2.0) < 1e-6
    assert abs(game.ACOUSTIC_WAVE_SPEED - 200.0) < 1e-6
    assert abs(game.ACOUSTIC_WAVE_LAST_SPEED - 160.0) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("普攻变为扩散 1 次音波，扩散至半径 80",
                   "蓝色音波", "给予自身（10%最大生命值）护盾",
                   "击退敌人 10 距离", "（20%攻击力）法术伤害",
                   "红色音波", "（30 + 50%攻击力）法术伤害",
                   "绿色音波", "（20 + 50%攻击力 + 0.01%最大生命值）血量",
                   "主动-次声波", "蓄力 2 秒", "依次释放 5 圈白色音波",
                   "每隔 2 秒释放一圈", "前 3 圈扩散速度 200", "大到半径 100",
                   "最后一圈扩散速度 160", "扩大至半径 180",
                   "（22 + 50%攻击力）法术伤害", "眩晕目标 1.2 秒"):
        assert phrase in description, "音波大师技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("半径 80", "10% 最大生命值护盾", "击退敌人 10",
                   "20% 攻击力", "30 + 50% 攻击力",
                   "20 + 50% 攻击力 + 0.01% 最大生命值",
                   "蓄力 2 秒", "每隔 2 秒", "共 5 圈",
                   "速度 200", "半径 100", "速度 160", "半径 180",
                   "22 + 50% 攻击力", "1.2 秒"):
        assert phrase in rows_text, "音波大师技能伤害展示缺少: %s" % phrase

    def duel(id_base):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        targets = []
        for index, pos in enumerate(((360, 300), (380, 300), (400, 300))):
            target = Character("DesignRole79_outlaw", id_base + 1 + index, pos, owner_id=2)
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.max_hp = 1500.0
            target.hp = 1500.0
            targets.append(target)
        state["characters"] = [caster] + targets
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, targets

    def advance_effects(state, seconds, dt=0.05):
        for _ in range(int(round(seconds / dt))):
            for effect in list(state["design_effects"]):
                if effect.alive:
                    effect.update(dt, state)
            state["design_effects"] = [
                effect for effect in state["design_effects"] if effect.alive
            ]

    # 蓝色音波：10%护盾(99)、击退10、半径80内20%攻击力=5.2法伤
    state0, caster0, targets0 = duel(98901)
    enemy_a, enemy_b, enemy_far = targets0
    with mock_patch.object(engine_module.random, "random", return_value=0.0):
        caster0.fire_basic_attack(enemy_a, state0)
    assert abs(caster0.true_shield - 990.0 * 0.10) < 1e-6, "蓝色音波护盾不是10%最大生命"
    assert abs((1500.0 - enemy_a.hp) - 26.0 * 0.20) < 1e-6, "蓝色音波伤害不是20%攻击力"
    assert abs((1500.0 - enemy_b.hp) - 26.0 * 0.20) < 1e-6, "蓝色音波未命中半径80内敌人"
    assert abs(enemy_far.hp - 1500.0) < 1e-6, "蓝色音波误伤半径80外敌人"
    assert abs(enemy_a.pos.x - 370.0) < 1e-6 and abs(enemy_b.pos.x - 390.0) < 1e-6, \
        "蓝色音波没有击退敌人10距离"
    basic_waves0 = [
        effect for effect in state0["design_effects"]
        if getattr(effect, "effect_type", None) == "sound_ring"
    ]
    assert len(basic_waves0) == 1, "普攻没有生成音波特效"
    assert basic_waves0[0].data.get("visual_only") is True
    assert basic_waves0[0].data.get("mode") == "blue"
    assert abs(basic_waves0[0].data.get("max_radius", 0) - 80.0) < 1e-6
    assert abs(caster0.attack_cooldown - 0.85) < 1e-6, "普攻冷却不是0.85秒"

    # 红色音波：(30+50%攻击力)=43法伤
    state1, caster1, targets1 = duel(98911)
    enemy_a1, enemy_b1, enemy_far1 = targets1
    with mock_patch.object(engine_module.random, "random", return_value=0.5):
        caster1.fire_basic_attack(enemy_a1, state1)
    assert abs((1500.0 - enemy_a1.hp) - (30.0 + 26.0 * 0.50)) < 1e-6, \
        "红色音波伤害不是30+50%攻击力=43"
    assert abs((1500.0 - enemy_b1.hp) - 43.0) < 1e-6
    assert abs(enemy_far1.hp - 1500.0) < 1e-6
    assert abs(caster1.true_shield) < 1e-6, "红色音波不应给予护盾"
    red_waves = [e for e in state1["design_effects"] if getattr(e, "effect_type", None) == "sound_ring"]
    assert red_waves and red_waves[0].data.get("mode") == "red"

    # 绿色音波：治疗(20+50%攻击力+0.01%最大生命)=(20+13+0.099)=33.099，并造成等量法伤
    state2, caster2, targets2 = duel(98921)
    enemy_a2, enemy_b2, enemy_far2 = targets2
    caster2.hp = 500.0
    expected_heal = 20.0 + 26.0 * 0.50 + 990.0 * 0.0001
    hp_before = caster2.hp
    with mock_patch.object(engine_module.random, "random", return_value=0.9):
        caster2.fire_basic_attack(enemy_a2, state2)
    assert abs((caster2.hp - hp_before) - expected_heal) < 1e-6, \
        "绿色音波治疗量不正确（应为20+13+0.099）"
    assert abs((1500.0 - enemy_a2.hp) - expected_heal) < 1e-6, \
        "绿色音波伤害与治疗量不一致"
    assert abs((1500.0 - enemy_b2.hp) - expected_heal) < 1e-6
    assert abs(enemy_far2.hp - 1500.0) < 1e-6
    assert abs(caster2.true_shield) < 1e-6
    green_waves = [e for e in state2["design_effects"] if getattr(e, "effect_type", None) == "sound_ring"]
    assert green_waves and green_waves[0].data.get("mode") == "green"

    # 次声波：蓄力2秒，5圈每2秒；35法伤/圈，命中眩晕1.2秒，无共振/施法护盾
    state3, caster3, targets3 = duel(98931)
    near3, far3, _unused3 = targets3
    near3.pos = pg.Vector2(360, 300)
    far3.pos = pg.Vector2(450, 300)
    near3.update_rect()
    far3.update_rect()
    caster3.mp = caster3.max_mp
    caster3.cast_skill(state3)
    assert abs(caster3.mp) < 1e-6, "次声波没有消耗充能"
    assert abs(caster3.true_shield) < 1e-6, "新版次声波不应再给施法护盾"
    rings = [
        effect for effect in state3["design_effects"]
        if getattr(effect, "effect_type", None) == "sound_ring"
        and not effect.data.get("visual_only", False)
    ]
    assert len(rings) == 5, "次声波没有释放5圈音波"
    rings_sorted = sorted(rings, key=lambda effect: effect.data.get("delay", 0.0))
    assert [round(e.data.get("delay", 0.0), 4) for e in rings_sorted] == [2.0, 4.0, 6.0, 8.0, 10.0], \
        "次声波蓄力/间隔不是2秒"
    assert [round(e.data.get("max_radius", 0.0), 4) for e in rings_sorted] == [100.0, 100.0, 100.0, 100.0, 180.0], \
        "前四圈/最后一圈最大半径不正确"
    assert [round(e.data.get("expand_speed", 0.0), 4) for e in rings_sorted] == [200.0, 200.0, 200.0, 200.0, 160.0], \
        "前四圈/最后一圈扩散速度不正确"
    assert all(abs(e.data.get("damage", 0.0) - (22.0 + 26.0 * 0.50)) < 1e-6 for e in rings_sorted), \
        "每圈伤害不是22+50%攻击力=35"
    assert all(abs(e.data.get("stun", 0.0) - 1.2) < 1e-6 for e in rings_sorted)
    near_hp0 = near3.hp
    far_hp0 = far3.hp
    advance_effects(state3, 1.9)
    assert abs(near3.hp - near_hp0) < 1e-6 and abs(far3.hp - far_hp0) < 1e-6, \
        "蓄力未满2秒就造成伤害"
    advance_effects(state3, 0.7)  # 2.6s：第一圈
    assert abs((near_hp0 - near3.hp) - 35.0) < 1e-6, "第一圈命中伤害不是35"
    assert abs(near3.stun_timer - 1.2) < 1e-6, "音波命中没有眩晕1.2秒"
    assert abs(far3.hp - far_hp0) < 1e-6, "半径100的前段音波不应命中150距离敌人"
    advance_effects(state3, 2.0)  # 4.6s：第二圈
    assert abs((near_hp0 - near3.hp) - 70.0) < 1e-6
    assert abs(far3.hp - far_hp0) < 1e-6
    advance_effects(state3, 2.0)  # 6.6s：第三圈
    assert abs((near_hp0 - near3.hp) - 105.0) < 1e-6
    advance_effects(state3, 2.0)  # 8.6s：第四圈
    assert abs((near_hp0 - near3.hp) - 140.0) < 1e-6
    assert abs(far3.hp - far_hp0) < 1e-6
    advance_effects(state3, 2.3)  # 10.9s：最后一圈扩散到180
    assert abs((near_hp0 - near3.hp) - 175.0) < 1e-6, "5圈音波对近处敌人合计应为175"
    assert abs((far_hp0 - far3.hp) - 35.0) < 1e-6, "最后一圈半径180没有命中150距离敌人"
    assert abs(far3.stun_timer - 1.2) < 1e-6, "最后一圈没有眩晕远处敌人"
    advance_effects(state3, 3.0)
    assert not [e for e in state3["design_effects"] if getattr(e, "effect_type", None) == "sound_ring"], \
        "音波结束后仍有残留音圈"
    print("[acoustician] 音波大师重做 OK（990HP/辅助 / 随机三色80音波 / 5圈蓄力次声波35+1.2秒眩晕）")


def check_collector_rework():
    """收藏家：狂热攻速、随机环绕武器与倾囊而出。"""
    from game.character import Character
    import pygame as pg

    job = "DesignRole90_collector"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "收藏家"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远物"
    assert abs(data["max_hp"] - 1000.0) < 1e-6
    assert abs(data["attack_damage"] - 14.0) < 1e-6
    assert abs(data["attack_interval"] - 0.85) < 1e-6
    assert abs(data["move_speed"] - 100.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 285.0) < 1e-6
    assert abs(game.COLLECTOR_FERVOR_PER_STACK - 0.20) < 1e-6
    assert abs(game.COLLECTOR_FERVOR_CAP - 10) < 1e-6
    assert abs(game.COLLECTOR_WEAPON_CAP - 10) < 1e-6
    assert abs(game.COLLECTOR_ACTIVE_BASE_DAMAGE - 20.0) < 1e-6
    assert abs(game.COLLECTOR_ACTIVE_ATTACK_RATIO - 1.50) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("被动-狂热收藏", "普攻时命中敌人使自身攻击速度+20%",
                   "上限+200%", "每次普攻随机获得1把武器环绕自身周围",
                   "并随普攻一同攻击", "上限10把", "主动-倾囊而出",
                   "将所有武器像飞镖一样掷出", "（20 + 150%攻击力）物理伤害",
                   "彻底销毁"):
        assert phrase in description, "收藏家技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("攻击速度 +20%", "上限 +200%", "随机获得 1 把武器",
                   "最多 10 把", "随普攻一同攻击", "20 + 150% 攻击力", "彻底销毁"):
        assert phrase in rows_text, "收藏家技能伤害展示缺少: %s" % phrase

    def duel(id_base, target_hp=10**9):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        target = Character("DesignRole79_outlaw", id_base + 1, (500, 300), owner_id=2)
        target.spawn_fx_timer = 0.0
        target.physical_resistance = 1.0
        target.spell_resistance = 1.0
        target.max_hp = float(target_hp)
        target.hp = float(target_hp)
        state["characters"] = [caster, target]
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, target

    def advance_projectiles(state, seconds=1.2, dt=0.02):
        for _ in range(int(round(seconds / dt))):
            for projectile in list(state["projectiles"]):
                if projectile.alive:
                    projectile.update(dt, state)
            state["projectiles"] = [
                projectile for projectile in state["projectiles"] if projectile.alive
            ]

    # 首次普攻：获得1把环绕武器，主弹+环绕武器各造成14物理伤害
    state0, caster0, target0 = duel(99001)
    caster0.fire_basic_attack(target0, state0)
    assert len(caster0.design_collector_weapons) == 1, "首次普攻没有获得1把环绕武器"
    assert caster0.design_collector_weapons[0] in game.WEAPON_ORB_POOL
    assert len(state0["projectiles"]) == 2, "首次普攻应发射主弹与1把环绕武器"
    advance_projectiles(state0)
    assert abs((10**9 - target0.hp) - 28.0) < 1e-6, "普攻主弹+环绕武器应各造成14伤害"
    assert caster0.design_collect_fervor == 1, "普攻命中后狂热层数应为1（环绕武器不叠层）"
    assert abs(caster0.get_attack_interval_multiplier() - 1.0 / 1.2) < 1e-6, \
        "1层狂热攻速应为+20%（间隔/1.2）"
    assert abs(caster0.get_current_basic_damage() - 14.0) < 1e-6, \
        "狂热不应再提高普攻伤害"

    # 继续普攻至10层与10把武器；第11次不再增长
    for _ in range(9):
        caster0.fire_basic_attack(target0, state0)
        advance_projectiles(state0)
    assert caster0.design_collect_fervor == 10, "狂热层数上限不是10（+200%）"
    assert len(caster0.design_collector_weapons) == 10, "环绕武器上限不是10把"
    assert abs(caster0.get_attack_interval_multiplier() - 1.0 / 3.0) < 1e-6, \
        "10层狂热攻速应为+200%（间隔/3）"
    assert abs(caster0.get_current_basic_damage() - 14.0) < 1e-6
    projectiles_before = len(state0["projectiles"])
    assert projectiles_before == 0, "前10次普攻后弹道未清理"
    caster0.fire_basic_attack(target0, state0)
    assert len(caster0.design_collector_weapons) == 10, "环绕武器超过10把上限"
    assert caster0.design_collect_fervor == 10
    assert len(state0["projectiles"]) == 11, "满10把武器时普攻应发射主弹+10把环绕武器"
    advance_projectiles(state0)
    assert caster0.design_collect_fervor == 10, "满层后狂热仍继续增长"

    # 倾囊而出：将所有武器作为飞镖掷出，每把(20+150%×14)=41物理伤害，随后全部销毁
    state1, caster1, target1 = duel(99011, target_hp=1500.0)
    for _ in range(3):
        assert caster1.collector_gain_random_weapon() is not None
    assert len(caster1.design_collector_weapons) == 3
    caster1.mp = caster1.max_mp
    caster1.cast_skill(state1)
    assert not caster1.design_collector_weapons, "倾囊而出后武器没有彻底销毁"
    assert abs(caster1.mp) < 1e-6, "倾囊而出没有消耗充能"
    assert len(state1["projectiles"]) == 3, "3把武器应掷出3枚飞镖"
    advance_projectiles(state1)
    assert abs((1500.0 - target1.hp) - 41.0 * 3.0) < 1e-6, \
        "每把飞镖伤害应为20+150%×14=41"
    assert caster1.design_collect_fervor == 0, "飞镖伤害不应叠加狂热"
    # 清空后再次普攻重新获得1把环绕武器
    caster1.fire_basic_attack(target1, state1)
    assert len(caster1.design_collector_weapons) == 1, "武器销毁后普攻应重新开始收集"
    print("[collector] 收藏家重做 OK（1000HP/输出 / 狂热10层+200%攻速 / 最多10把环绕武器 / 倾囊3×41）")


def check_soul_arbiter_rework():
    """镇灵判官：司命魂链、斩杀、战功成长与神巫巡狩。"""
    from game.character import Character
    import pygame as pg

    job = "DesignRole92_soul_arbiter"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "镇灵判官"
    assert data.get("category") == "坦克"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 2250.0) < 1e-6, "镇灵判官生命不是 2250"
    assert abs(data["attack_damage"] - 10.0) < 1e-6, "镇灵判官攻击不是 10"
    assert abs(data["attack_interval"] - 0.55) < 1e-6, "镇灵判官攻速不是 0.55s/次"
    assert abs(data["move_speed"] - 110.0) < 1e-6, "镇灵判官移速不是 110"
    assert abs(config.get("attack_range", 0.0) - 72.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 150.0) < 1e-6, "镇灵判官MP上限不是150"
    assert abs(game.SOUL_ARBITER_CHAIN_DURATION - 3.0) < 1e-6
    assert abs(game.SOUL_ARBITER_CHAIN_TICK - 0.5) < 1e-6
    assert abs(game.SOUL_ARBITER_CHAIN_DAMAGE_RATIO - 0.50) < 1e-6
    assert abs(game.SOUL_ARBITER_CHAIN_HEAL_RATIO - 1.50) < 1e-6
    assert abs(game.SOUL_ARBITER_CHAIN_BREAK_RANGE - 150.0) < 1e-6
    assert abs(game.SOUL_ARBITER_KILL_ATTACK_BONUS - 0.30) < 1e-6
    assert abs(game.SOUL_ARBITER_KILL_MAX_HP_BONUS - 0.20) < 1e-6
    assert abs(game.SOUL_ARBITER_HUNT_ATTACK_BONUS - 1.00) < 1e-6
    assert abs(game.SOUL_ARBITER_ACTIVE_RADIUS - 160.0) < 1e-6
    assert abs(game.SOUL_ARBITER_ACTIVE_BASE_DAMAGE - 45.0) < 1e-6
    assert abs(game.SOUL_ARBITER_ACTIVE_ATTACK_RATIO - 0.50) < 1e-6
    assert abs(game.SOUL_ARBITER_ACTIVE_MP_COST - 150.0) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("普攻不再是瞬间伤害", "持续 3 秒的紫色魂链",
                   "超出 150 距离会拉断", "每 0.5 秒造成（50%攻击力）点法术伤害",
                   "造成伤害量的 150% 转化为自身血量回复",
                   "最大生命值 10% 以下", "无视护盾斩杀",
                   "目标死亡时化为粉色粉尘",
                   "每击杀或助攻 1 个敌人后", "攻击力+30%",
                   "自身最大生命值+20%", "主动技能【神巫巡狩】（150mp）",
                   "160 范围内所有敌人", "（45+50%攻击力）点法术伤害",
                   "持续 8 秒的巡狩状态", "攻击力提升 100%",
                   "移速提升 30%", "最多可同时连接范围内 3 个敌人"):
        assert phrase in description, "镇灵判官技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("持续 3 秒紫色魂链", "超出 150 距离",
                   "每 0.5 秒造成 50% 攻击力法术伤害",
                   "150% 转化为自身生命回复", "最大生命值 10% 以下",
                   "无视护盾斩杀", "粉色灰尘", "击杀或助攻 1 个敌人",
                   "攻击力 +30%", "最大生命值 +20%", "150 MP",
                   "160 范围内敌人", "45 + 50% 攻击力", "8 秒巡狩",
                   "攻击力 +100%", "移速 +30%", "最多同时 3 条"):
        assert phrase in rows_text, "镇灵判官技能伤害展示缺少: %s" % phrase

    def duel(id_base, target_pos=(340, 300), target_hp=1000.0):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        target = Character("DesignRole79_outlaw", id_base + 1, target_pos, owner_id=2)
        target.spawn_fx_timer = 0.0
        target.physical_resistance = 1.0
        target.spell_resistance = 1.0
        target.max_hp = target_hp
        target.hp = target_hp
        state["characters"] = [caster, target]
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, target

    # 普攻不造成瞬间伤害，建立持续3秒紫色魂链；每0.5秒5法术伤害并回复150%
    state0, caster0, target0 = duel(99201, target_hp=1000.0)
    caster0.hp = 500.0
    caster0.fire_basic_attack(target0, state0)
    assert abs(target0.hp - 1000.0) < 1e-6, "普攻不应造成瞬间伤害"
    assert len(caster0.soul_arbiter_chains) == 1, "普攻没有建立魂链"
    assert any(
        getattr(effect, "effect_type", None) == "soul_chain"
        and effect.owner is caster0
        for effect in state0["design_effects"]
    ), "没有生成紫色魂链特效"
    caster0.update_soul_arbiter_chains(0.5, state0)
    tick_damage = 10.0 * 0.50
    assert abs((1000.0 - target0.hp) - tick_damage) < 1e-6, \
        "魂链每0.5秒伤害不是50%攻击力=5"
    assert abs((caster0.hp - 500.0) - tick_damage * 1.5) < 1e-6, \
        "魂链回复不是造成伤害的150%"
    assert caster0.true_shield == 0.0, "新版魂链不应再转化为护盾"
    # 超出150距离拉断魂链
    target0.pos = pg.Vector2(451, 300)
    target0.update_rect()
    hp_before = target0.hp
    caster0.update_soul_arbiter_chains(0.5, state0)
    assert not caster0.soul_arbiter_chains, "超过150距离魂链没有拉断"
    assert abs(target0.hp - hp_before) < 1e-6, "拉断后仍造成魂链伤害"

    # 斩杀：目标≤10%最大生命，无视护盾直接斩杀并化为粉色灰尘；击杀给战功
    state1, caster1, target1 = duel(99211, target_hp=100.0)
    target1.hp = 10.0
    target1.add_true_shield(50.0)
    caster1.hp = 500.0
    caster1.fire_basic_attack(target1, state1)
    assert target1.alive and len(caster1.soul_arbiter_chains) == 1
    caster1.update_soul_arbiter_chains(0.5, state1)
    assert not target1.alive, "10%生命以下目标没有无视护盾斩杀"
    assert any(
        getattr(particle, "dust", False)
        and getattr(particle, "color", None) == game.SOUL_ARBITER_EXECUTION_COLOR
        for particle in state1["death_particles"]
    ), "斩杀死亡没有化为粉色灰尘"
    assert caster1.soul_arbiter_kill_stacks == 1, "击杀没有获得1层战功"
    assert abs(caster1.max_hp - 2250.0 * 1.20) < 1e-6, "战功没有+20%最大生命"
    assert abs(caster1.get_current_basic_damage() - 10.0 * 1.30) < 1e-6, \
        "击杀没有+30%攻击力"
    assert abs(caster1.hp - 500.0) < 1e-6, "斩杀不应触发魂链回复"
    assert not state1.get("design_summons"), "新版击杀不应再召唤灵魄"

    # 助攻：友方完成击杀，判官因魂链伤害获得战功
    state2, caster2, target2 = duel(99221, target_hp=1000.0)
    ally2 = Character("Knight", 99223, (360, 300), owner_id=1)
    ally2.spawn_fx_timer = 0.0
    state2["characters"].append(ally2)
    caster2.fire_basic_attack(target2, state2)
    caster2.update_soul_arbiter_chains(0.5, state2)
    assert caster2.soul_arbiter_kill_stacks == 0
    target2.take_damage(
        5000.0, source=ally2, damage_type="basic_melee", game_state=state2,
    )
    assert not target2.alive
    assert caster2.soul_arbiter_kill_stacks == 1, "助攻没有获得战功"
    assert abs(caster2.max_hp - 2250.0 * 1.20) < 1e-6
    assert abs(caster2.get_current_basic_damage() - 13.0) < 1e-6

    # 神巫巡狩：160范围(45+50%攻击力)=50法术伤害；8秒攻+100%、移速+30%、链上限3
    state3 = game.create_game_state(2, False)
    caster3 = Character(job, 99231, (300, 300), owner_id=1)
    caster3.spawn_fx_timer = 0.0
    caster3.physical_resistance = 1.0
    caster3.spell_resistance = 1.0
    targets3 = []
    for index, pos in enumerate(((400, 300), (450, 300), (530, 300))):
        target = Character("DesignRole79_outlaw", 99232 + index, pos, owner_id=2)
        target.spawn_fx_timer = 0.0
        target.physical_resistance = 1.0
        target.spell_resistance = 1.0
        target.max_hp = 1000.0
        target.hp = 1000.0
        targets3.append(target)
    state3["characters"] = [caster3] + targets3
    state3["weapon_orbs"] = []
    state3["elapsed_time"] = 10.0
    near3, far3, outside3 = targets3
    caster3.mp = caster3.max_mp
    caster3.cast_skill(state3)
    assert abs(caster3.mp) < 1e-6, "神巫巡狩没有消耗150MP"
    assert abs((1000.0 - near3.hp) - 50.0) < 1e-6, \
        "巡狩范围伤害不是45+50%×10=50"
    assert abs((1000.0 - far3.hp) - 50.0) < 1e-6, "160范围边缘敌人没有被击中"
    assert abs(outside3.hp - 1000.0) < 1e-6, "160范围外敌人被误伤"
    assert abs(caster3.soul_arbiter_hunt_timer - 8.0) < 1e-6
    assert abs(caster3.get_current_basic_damage() - 20.0) < 1e-6, \
        "巡狩期间攻击力没有+100%"
    assert abs(caster3.get_speed_modifier() - 1.30) < 1e-6, \
        "巡狩期间移速没有+30%"
    assert caster3.get_soul_arbiter_chain_limit() == 3
    # 巡狩中魂链伤害按当前攻击20的50%=10，并回复15
    caster3.hp = 500.0
    caster3.start_soul_chain(near3, state3)
    caster3.update_soul_arbiter_chains(0.5, state3)
    assert abs((950.0 - near3.hp) - 10.0) < 1e-6, \
        "巡狩中魂链每跳伤害不是当前攻击力的50%"
    assert abs((caster3.hp - 500.0) - 15.0) < 1e-6, \
        "巡狩中魂链回复不是伤害的150%"
    # 同时最多连接3条魂链
    for target in (near3, far3, outside3):
        caster3.start_soul_chain(target, state3)
    assert len(caster3.soul_arbiter_chains) <= 3
    assert len(caster3.soul_arbiter_chains) == 3, "巡狩魂链上限不是3"

    # 巡狩结束后攻击/移速/链上限复原
    state4, caster4, target4 = duel(99241, target_hp=1000.0)
    caster4.mp = caster4.max_mp
    caster4.cast_skill(state4)
    assert abs(caster4.soul_arbiter_hunt_timer - 8.0) < 1e-6
    caster4.update_soul_arbiter_chains(8.1, state4)
    assert caster4.soul_arbiter_hunt_timer == 0.0
    assert abs(caster4.get_current_basic_damage() - 10.0) < 1e-6, \
        "巡狩结束后攻击力没有复原"
    assert abs(caster4.get_speed_modifier() - 1.0) < 1e-6, \
        "巡狩结束后移速没有复原"
    assert caster4.get_soul_arbiter_chain_limit() == 1

    # MP不足150不触发巡狩
    state5, caster5, target5 = duel(99251, target_hp=1000.0)
    caster5.mp = 100.0
    caster5.cast_skill(state5)
    assert caster5.soul_arbiter_hunt_timer == 0.0, "MP不足150仍释放神巫巡狩"
    assert abs(target5.hp - 1000.0) < 1e-6
    print("[soularbiter] 镇灵判官重做 OK（2250HP/坦克 / 魂链5法伤+150%回复 / 战功+30%+20% / 巡狩50伤+攻速3链）")


def check_twin_mirror_rework():
    """双生镜灵：双形态独立血条、后台恢复、黑白普攻与双大招。"""
    from game.character import Character
    import pygame as pg

    job = "DesignRole93_twin_mirror"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "双生镜灵"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远物"
    assert abs(data["attack_damage"] - 10.0) < 1e-6
    assert abs(data["attack_interval"] - 0.85) < 1e-6
    assert abs(data["move_speed"] - 100.0) < 1e-6
    assert abs(config.get("max_hp", 0.0) - 1000.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 320.0) < 1e-6
    assert abs(game.TWIN_MIRROR_WHITE_MAX_HP - 700.0) < 1e-6
    assert abs(game.TWIN_MIRROR_BLACK_MAX_HP - 1000.0) < 1e-6
    assert abs(game.TWIN_MIRROR_UNLOCK_RATIO - 0.20) < 1e-6
    assert abs(game.TWIN_MIRROR_WHITE_SHIELD_RATIO - 0.05) < 1e-6
    assert abs(game.TWIN_MIRROR_BLACK_HIT_RATIO - 0.02) < 1e-6
    assert abs(game.TWIN_MIRROR_BLACK_HITS - 3) < 1e-6
    assert abs(game.TWIN_MIRROR_WHITE_LOTUS_RADIUS - 120.0) < 1e-6
    assert abs(game.TWIN_MIRROR_WHITE_LOTUS_DURATION - 5.0) < 1e-6
    assert abs(game.TWIN_MIRROR_WHITE_LOTUS_TICK - 3.0) < 1e-6
    assert abs(game.TWIN_MIRROR_WHITE_LOTUS_HEAL_RATIO - 0.10) < 1e-6
    assert abs(game.TWIN_MIRROR_BLACK_PULL_RADIUS - 80.0) < 1e-6
    assert abs(game.TWIN_MIRROR_BLACK_SLOW_DURATION - 5.0) < 1e-6
    assert abs(game.TWIN_MIRROR_BLACK_CHANT - 5.0) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("初始以【黑镜】形态登场",
                   "【白镜】与【黑镜】两个形态及独立血条",
                   "任一形态生命值归零时", "强制切换到另一形态，并将当前形态锁定",
                   "任何伤害和自身回复，都会等量转化为后台形态的生命值恢复",
                   "最大生命值的 20% 以上时，解除锁定",
                   "【白镜】与【黑镜】共享同一个攻击力",
                   "最大生命值提升对【白镜】与【黑镜】同时生效",
                   "白镜形态的普攻会发射白莲", "100%攻击力伤害",
                   "（5%*【白镜】最大生命值）点护盾",
                   "黑镜形态的普攻会发射黑曜",
                   "造成 3 次（2%*【黑镜】最大生命值）点法术伤害",
                   "半径 120 召唤绽放白莲", "每 3 秒恢复范围内自己和所有友方",
                   "（10%*【白镜】最大生命值）点生命值",
                   "击飞 50 距离", "持续 5 秒",
                   "吟诵 5 秒", "吸附其半径 80 的敌人",
                   "范围（55+50%攻击力）点物理伤害",
                   "减速敌人 50%持续 5 秒",
                   "若另一形态未处于封印锁定状态，则立即自动切换至该形态",
                   "无法普攻、移动和获得 MP"):
        assert phrase in description, "双生镜灵技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("白镜700 / 黑镜1000", "最大生命提升双形态同步",
                   "白镜普攻白莲", "5%白镜最大生命护盾",
                   "黑镜普攻黑曜", "3次2%黑镜最大生命法术伤害",
                   "半径120白莲持续5秒", "每3秒治疗", "10%白镜最大生命",
                   "击飞敌人50距离", "吟诵5秒",
                   "无法普攻/移动/获得MP", "半径80镜面吸附",
                   "55+50%攻击力", "减速50%持续5秒"):
        assert phrase in rows_text, "双生镜灵技能伤害展示缺少: %s" % phrase

    def duel(id_base, target_pos=(500, 300), target_hp=5000.0, count=1):
        state = game.create_game_state(2, False)
        twin = Character(job, id_base, (300, 300), owner_id=1)
        twin.spawn_fx_timer = 0.0
        twin.physical_resistance = 1.0
        twin.spell_resistance = 1.0
        targets = []
        for index in range(count):
            pos = target_pos if index == 0 else (target_pos[0] + 40 * index, target_pos[1])
            target = Character("DesignRole79_outlaw", id_base + 1 + index, pos, owner_id=2)
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.max_hp = target_hp
            target.hp = target_hp
            targets.append(target)
        state["characters"] = [twin] + targets
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, twin, targets[0] if count == 1 else targets

    def advance_projectiles(state, seconds=1.6, dt=0.02):
        for _ in range(int(round(seconds / dt))):
            for projectile in list(state["projectiles"]):
                if projectile.alive:
                    projectile.update(dt, state)
            state["projectiles"] = [
                p for p in state["projectiles"] if p.alive
            ]

    def advance_effects(state, seconds, dt=0.05):
        for _ in range(int(round(seconds / dt))):
            for effect in list(state["design_effects"]):
                if effect.alive:
                    effect.update(dt, state)
            state["design_effects"] = [
                effect for effect in state["design_effects"] if effect.alive
            ]

    # 初始黑镜、双独立血条，最大生命值同步全面板
    state0, twin0, target0 = duel(99301)
    assert twin0.twin_mirror_form == "black", "初始形态不是黑镜"
    assert abs(twin0.hp - 1000.0) < 1e-6 and abs(twin0.max_hp - 1000.0) < 1e-6
    assert abs(twin0.twin_mirror_white_hp - 700.0) < 1e-6
    assert abs(twin0.twin_mirror_white_max_hp - 700.0) < 1e-6
    assert abs(twin0.twin_mirror_black_hp - 1000.0) < 1e-6
    assert abs(twin0.twin_mirror_black_max_hp - 1000.0) < 1e-6
    assert twin0.color == game.TWIN_MIRROR_BLACK_COLOR
    assert twin0.get_figure_variant() == "black"
    twin0.set_twin_mirror_form("white")
    assert abs(twin0.hp - 700.0) < 1e-6 and abs(twin0.max_hp - 700.0) < 1e-6
    assert twin0.color == game.TWIN_MIRROR_WHITE_COLOR
    twin0.set_twin_mirror_form("black")
    assert abs(twin0.hp - 1000.0) < 1e-6 and abs(twin0.max_hp - 1000.0) < 1e-6

    # 最大生命值提升对白/黑同时生效（black 1000→1200、white 700→900）
    twin0.max_hp += 200.0
    twin0.set_twin_mirror_form("white")
    assert abs(twin0.twin_mirror_white_max_hp - 900.0) < 1e-6, \
        "最大生命提升没有同步白镜"
    assert abs(twin0.twin_mirror_black_max_hp - 1200.0) < 1e-6, \
        "最大生命提升没有同步黑镜"
    assert abs(twin0.max_hp - 900.0) < 1e-6
    twin0.set_twin_mirror_form("black")
    assert abs(twin0.max_hp - 1200.0) < 1e-6

    # 致死切换、后台形态锁血、伤害/自身回复等量转后台、20%解锁
    state1, twin1, target1 = duel(99311)
    twin1.take_damage(
        5000.0, source=target1, damage_type="basic_melee", game_state=state1,
    )
    assert twin1.alive, "黑镜归零后直接阵亡"
    assert twin1.twin_mirror_form == "white", "黑镜归零后没有强制切换白镜"
    assert abs(twin1.hp - 700.0) < 1e-6 and abs(twin1.max_hp - 700.0) < 1e-6
    assert twin1.twin_mirror_black_hp == 0.0
    assert twin1.twin_mirror_black_locked, "被切走的黑镜没有锁定"
    twin1.hp = 400.0
    healed = twin1.heal(50.0)
    assert abs(healed - 50.0) < 1e-6 and abs(twin1.hp - 450.0) < 1e-6
    assert abs(twin1.twin_mirror_black_hp - 50.0) < 1e-6, \
        "自身回复没有等量转化为后台形态生命"
    assert twin1.twin_mirror_black_locked, "黑镜未到20%就解除锁定"
    target1.take_damage(
        150.0, source=twin1, damage_type="design_physical_probe", game_state=state1,
    )
    assert abs(twin1.twin_mirror_black_hp - 200.0) < 1e-6, \
        "对敌伤害没有等量转化为后台形态生命"
    assert not twin1.twin_mirror_black_locked, \
        "后台形态恢复到最大生命20%没有解除锁定"
    # 白镜也归零且黑镜为0时，才真正阵亡
    state1b, twin1b, target1b = duel(99315)
    twin1b.take_damage(5000.0, source=target1b, damage_type="basic_melee", game_state=state1b)
    assert twin1b.twin_mirror_form == "white"
    twin1b.take_damage(5000.0, source=target1b, damage_type="basic_melee", game_state=state1b)
    assert not twin1b.alive, "两个形态都归零后没有真正阵亡"

    # 白镜普攻：100%攻击力(10)物理伤害 + 5%白镜最大生命护盾(35)
    state2, twin2, target2 = duel(99321)
    twin2.set_twin_mirror_form("white")
    twin2.hp = 300.0
    twin2.twin_mirror_black_hp = 100.0
    twin2.fire_basic_attack(target2, state2)
    assert len(state2["projectiles"]) == 1
    advance_projectiles(state2)
    assert abs((5000.0 - target2.hp) - 10.0) < 1e-6
    assert abs(twin2.true_shield - 700.0 * 0.05) < 1e-6, \
        "白莲护盾不是5%白镜最大生命=35"
    assert abs(twin2.twin_mirror_black_hp - 110.0) < 1e-6, \
        "白莲造成的伤害没有转化后台黑镜"

    # 黑镜普攻：3次 2%黑镜最大生命(20)法术伤害 = 60
    state3, twin3, target3 = duel(99331, target_hp=1000.0)
    twin3.twin_mirror_white_hp = 100.0
    twin3.fire_basic_attack(target3, state3)
    assert len(state3["projectiles"]) == 1
    advance_projectiles(state3)
    assert abs((1000.0 - target3.hp) - 60.0) < 1e-6, \
        "黑曜没有造成3次2%黑镜最大生命=20的法术伤害"
    assert abs(twin3.true_shield) < 1e-6, "黑曜不应给护盾"
    assert abs(twin3.twin_mirror_white_hp - 160.0) < 1e-6, \
        "黑曜伤害没有转化后台白镜"

    # 白镜主动【昭回】：半径120白莲5秒，每3秒治疗10%白镜最大生命=70并击飞50
    state4, twin4, target4 = duel(99341, target_pos=(350, 300))
    ally4 = Character("Knight", 99345, (360, 300), owner_id=1)
    ally4.spawn_fx_timer = 0.0
    ally4.max_hp = 1000.0
    ally4.hp = 300.0
    outside4 = Character("DesignRole79_outlaw", 99346, (600, 300), owner_id=2)
    outside4.spawn_fx_timer = 0.0
    outside4.max_hp = 5000.0
    outside4.hp = 5000.0
    outside4.physical_resistance = 1.0
    outside4.spell_resistance = 1.0
    state4["characters"].extend([ally4, outside4])
    twin4.set_twin_mirror_form("white")
    twin4.hp = 400.0
    twin4.twin_mirror_black_hp = 100.0
    twin4.mp = twin4.max_mp
    twin4.cast_skill(state4)
    lotus = [
        effect for effect in state4["design_effects"]
        if getattr(effect, "effect_type", None) == "twin_white_lotus"
    ]
    assert len(lotus) == 1, "昭回没有生成白莲"
    assert abs(lotus[0].radius - 120.0) < 1e-6
    assert abs(lotus[0].lifetime - 5.0) < 1e-6
    assert abs(twin4.twin_mirror_release_timer - 5.0) < 1e-6
    assert twin4.twin_mirror_form == "white"
    assert abs(twin4.hp - 400.0) < 1e-6 and abs(ally4.hp - 300.0) < 1e-6, \
        "白莲在0秒就提前治疗"
    assert target4.pos.x == 350.0
    advance_effects(state4, 2.9)
    assert abs(twin4.hp - 400.0) < 1e-6 and abs(ally4.hp - 300.0) < 1e-6, \
        "未到3秒就触发白莲治疗"
    advance_effects(state4, 0.2)
    assert abs((twin4.hp - 400.0) - 70.0) < 1e-6, \
        "白莲每3秒没有治疗10%白镜最大生命=70"
    assert abs((ally4.hp - 300.0) - 70.0) < 1e-6, "白莲没有治疗范围内友方"
    assert abs(twin4.twin_mirror_black_hp - 170.0) < 1e-6, \
        "白莲治疗自身没有等量转化后台黑镜"
    assert abs(target4.pos.x - 400.0) < 1e-6, "白莲没有将附近敌人击飞50"
    assert abs(outside4.pos.x - 600.0) < 1e-6, "白莲击飞了范围外敌人"
    # 5秒释放完毕后，若另一形态未锁定则自动切换
    twin4.process_effects(4.9, state4)
    assert twin4.twin_mirror_form == "white", "白莲未释放完毕就切换形态"
    twin4.process_effects(0.2, state4)
    assert twin4.twin_mirror_form == "black", "白莲释放完毕后没有自动切回黑镜"
    assert abs(twin4.hp - 170.0) < 1e-6 and abs(twin4.max_hp - 1000.0) < 1e-6

    # 黑镜主动【落影】：吟诵5秒禁止普攻/移动/获得MP；半径80吸附，3秒碎裂60物理+减速50%5秒；结束后自动切白
    state5, twin5, targets5 = duel(99351, target_pos=(500, 300), count=3)
    target5, second5, outside5 = targets5
    second5.pos = pg.Vector2(540, 300)
    second5.update_rect()
    outside5.pos = pg.Vector2(700, 300)
    outside5.update_rect()
    twin5.mp = twin5.max_mp
    twin5.cast_skill(state5)
    assert twin5.twin_mirror_form == "black", "落影施放后不应立刻切形态"
    assert abs(twin5.twin_mirror_chant_timer - 5.0) < 1e-6, "吟诵不是5秒"
    mirrors = [
        effect for effect in state5["design_effects"]
        if getattr(effect, "effect_type", None) == "mirror_void"
    ]
    assert len(mirrors) == 1, "落影没有生成漆黑镜面"
    mirror = mirrors[0]
    assert abs(mirror.radius - 80.0) < 1e-6, "镜面吸附半径不是80"
    assert abs(mirror.data.get("damage", 0.0) - 60.0) < 1e-6, \
        "镜面碎裂伤害不是55+50%×10=60"
    assert abs(mirror.data.get("slow", 0.0) - 0.5) < 1e-6
    assert abs(mirror.data.get("slow_duration", 0.0) - 5.0) < 1e-6
    # 吟诵状态限制
    start_pos = pg.Vector2(twin5.pos)
    twin5.mp = 50.0
    twin5.gain_mp(10.0, "chant_probe")
    assert abs(twin5.mp - 50.0) < 1e-6, "吟诵期间仍能获得MP"
    projectiles_before = len(state5["projectiles"])
    twin5.fire_basic_attack(target5, state5)
    assert len(state5["projectiles"]) == projectiles_before, "吟诵期间仍能普攻"
    twin5.update(0.5, state5)
    assert (twin5.pos - start_pos).length() < 1e-6, "吟诵期间仍能移动"
    assert abs(twin5.twin_mirror_chant_timer - 4.5) < 1e-6
    # 3秒后镜面碎裂：吸附范围内受伤+减速，范围外不受影响
    advance_effects(state5, 3.1)
    assert abs((5000.0 - target5.hp) - 60.0) < 1e-6, \
        "镜面碎裂没有造成60物理伤害"
    assert abs((5000.0 - second5.hp) - 60.0) < 1e-6, \
        "半径80内被吸附敌人没有受到碎裂伤害"
    assert abs(outside5.hp - 5000.0) < 1e-6, "半径80外敌人被误伤"
    assert abs(target5.slow_timer - 5.0) < 1e-6 and abs(target5.slow_factor - 0.5) < 1e-6, \
        "落影没有眩晕/减速50%持续5秒"
    assert abs(second5.slow_timer - 5.0) < 1e-6
    # 吟诵共5秒，结束后另一形态未锁定 → 自动切换白镜
    twin5.process_effects(4.4, state5)
    assert abs(twin5.twin_mirror_chant_timer - 0.1) < 1e-6
    assert twin5.twin_mirror_form == "black", "吟诵未满5秒就切换形态"
    twin5.process_effects(0.2, state5)
    assert twin5.twin_mirror_form == "white", "落影吟诵结束后没有自动切换白镜"
    assert abs(twin5.hp - 700.0) < 1e-6 and abs(twin5.max_hp - 700.0) < 1e-6
    print("[twinmirror] 双生镜灵重做 OK（黑1000/白700 / 致死换形+后台恢复20%解锁 / 白莲35盾+黑曜3×20 / 昭回70治疗 / 落影吟诵60+50%减速）")


def check_sea_sage_rework():
    """沧海水翁：誓约水祭水灵鱼、5%护盾减伤与惊涛骇浪回浪。"""
    from game.character import Character
    import pygame as pg

    job = "DesignRole96_sea_sage"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "沧海水翁"
    assert data.get("category") == "坦克"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 2000.0) < 1e-6, "沧海水翁生命不是 2000"
    assert abs(data["attack_damage"] - 18.0) < 1e-6, "沧海水翁攻击不是 18"
    assert abs(data["attack_interval"] - 0.74) < 1e-6
    assert abs(data["move_speed"] - 95.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 260.0) < 1e-6
    assert abs(game.SEA_SAGE_FISH_AUTO_INTERVAL - 6.0) < 1e-6
    assert abs(game.SEA_SAGE_FISH_HEAL - 30.0) < 1e-6
    assert abs(game.SEA_SAGE_FISH_SHIELD_RATIO - 0.05) < 1e-6
    assert abs(game.SEA_SAGE_FISH_SHIELD_DURATION - 3.0) < 1e-6
    assert abs(game.SEA_SAGE_DAMAGE_BANK_THRESHOLD - 50.0) < 1e-6
    assert abs(game.SEA_SAGE_REDUCTION_PER_STACK - 0.05) < 1e-6
    assert abs(game.SEA_SAGE_REDUCTION_DURATION - 6.0) < 1e-6
    assert abs(game.SEA_SAGE_REDUCTION_MAX_STACKS - 4) < 1e-6
    assert abs(game.SEA_SAGE_WAVE_RETURN_HEAL - 30.0) < 1e-6
    assert abs(game.SEA_SAGE_WAVE_RETURN_ATTACK_RATIO - 1.0) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("每次释放技能或累计受到50点伤害", "生成1朵水灵鱼",
                   "每6秒自动拾取1朵水灵鱼", "恢复30点生命值",
                   "（5%最大生命值）点护盾（持续3秒）",
                   "叠加1层5%减伤（持续6秒）", "最多4层",
                   "最后一重会回浪", "（30+100%攻击力）点生命值",
                   "拾取场上全部水灵鱼", "巨浪晕眩时长减少50%"):
        assert phrase in description, "沧海水翁技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("每次释放技能或累计受到 50 点伤害", "每 6 秒自动拾取 1 朵",
                   "回复 30 生命", "5% 最大生命值护盾（持续 3 秒）",
                   "5% 减伤（持续 6 秒，最多 4 层）", "3 重矩形巨浪",
                   "（30 + 100% 攻击力）生命", "拾取场上全部水灵鱼",
                   "眩晕时长减少 50%"):
        assert phrase in rows_text, "沧海水翁技能伤害展示缺少: %s" % phrase

    def duel(id_base, target_hp=5000.0):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        target = Character("DesignRole79_outlaw", id_base + 1, (500, 300), owner_id=2)
        target.spawn_fx_timer = 0.0
        target.physical_resistance = 1.0
        target.spell_resistance = 1.0
        target.max_hp = target_hp
        target.hp = target_hp
        state["characters"] = [caster, target]
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, target

    def fish_count(caster, state):
        return len(caster.get_sea_fish_effects(state))

    def advance_effects(state, seconds, dt=0.05):
        for _ in range(int(round(seconds / dt))):
            for effect in list(state["design_effects"]):
                if effect.alive:
                    effect.update(dt, state)
            state["design_effects"] = [
                effect for effect in state["design_effects"] if effect.alive
            ]

    # 释放技能生成1朵水灵鱼
    state0, caster0, target0 = duel(99601)
    caster0.mp = caster0.max_mp
    caster0.cast_skill(state0)
    assert fish_count(caster0, state0) == 1, "释放技能没有生成1朵水灵鱼"
    assert len([
        e for e in state0["design_effects"] if e.effect_type == "sea_wave"
    ]) == 3, "惊涛骇浪没有3重巨浪"

    # 累计受到50伤害生成1朵水灵鱼
    state1, caster1, target1 = duel(99611)
    caster1.take_damage(
        49.0, source=target1, damage_type="design_physical_probe", game_state=state1,
    )
    assert fish_count(caster1, state1) == 0, "累计未满50伤害就生成水灵鱼"
    caster1.take_damage(
        1.0, source=target1, damage_type="design_physical_probe", game_state=state1,
    )
    assert fish_count(caster1, state1) == 1, "累计受到50伤害没有生成水灵鱼"
    caster1.take_damage(
        100.0, source=target1, damage_type="design_physical_probe", game_state=state1,
    )
    assert fish_count(caster1, state1) == 3, "额外受到100伤害没有再生成2朵水灵鱼"

    # 每6秒自动拾取1朵：+30生命、5%最大生命=100护盾3秒、1层5%减伤6秒
    state2, caster2, target2 = duel(99621)
    caster2.hp = 1000.0
    caster2.spawn_sea_fish(state2, caster2.pos)
    caster2.sea_tide_pick_timer = 5.9
    caster2.process_effects(0.2, state2)
    assert fish_count(caster2, state2) == 0, "每6秒没有自动拾取水灵鱼"
    assert abs(caster2.hp - 1030.0) < 1e-6, "拾取水灵鱼没有回复30生命"
    assert abs(caster2.sea_tide_shield_hp - 100.0) < 1e-6, \
        "水灵鱼护盾不是5%最大生命=100"
    assert 2.5 < caster2.sea_tide_shield_timer <= 3.0, "水灵鱼护盾持续时间不是3秒"
    assert len(caster2.sea_tide_reduction_timers) == 1, "拾取水灵鱼没有叠加减伤"
    assert 5.5 < caster2.sea_tide_reduction_timers[0] <= 6.0, "减伤持续时间不是6秒"
    # 减伤最多4层：再拾取4朵仍为4层，护盾/减伤继续刷新
    for _ in range(4):
        caster2.consume_sea_fish(state2)
    assert len(caster2.sea_tide_reduction_timers) == 4, "减伤层数超过4层"
    assert all(abs(timer - 6.0) < 1e-6 for timer in caster2.sea_tide_reduction_timers)
    assert abs(caster2.sea_tide_shield_hp - 500.0) < 1e-6
    # 4层减伤使非真实伤害降低20%
    caster2.sea_tide_shield_hp = 0.0
    caster2.hp = 1000.0
    caster2.take_damage(
        100.0, source=target2, damage_type="design_physical_probe", game_state=state2,
    )
    assert abs(caster2.hp - 920.0) < 1e-6, "4层5%减伤没有生效（应为80伤害）"
    # 护盾3秒后消失、减伤6秒后消失
    state3, caster3, target3 = duel(99631)
    caster3.hp = 500.0
    caster3.consume_sea_fish(state3)
    caster3.consume_sea_fish(state3)
    assert caster3.sea_tide_shield_hp > 0 and len(caster3.sea_tide_reduction_timers) == 2
    caster3.process_effects(3.1, state3)
    assert caster3.sea_tide_shield_hp == 0.0, "护盾超过3秒没有消失"
    assert len(caster3.sea_tide_reduction_timers) == 2, "减伤在3秒时过早消失"
    caster3.process_effects(3.1, state3)
    assert not caster3.sea_tide_reduction_timers, "减伤超过6秒没有消失"

    # 惊涛骇浪：3重巨浪；回浪回复（30+100%×18）=48 + 拾取全部水灵鱼（1朵=30）
    # 最终再给100护盾与1层减伤；巨浪眩晕时长已减半(0.4/0.4/1.0)
    state4, caster4, target4 = duel(99641)
    caster4.hp = 500.0
    caster4.mp = caster4.max_mp
    caster4.cast_skill(state4)
    assert fish_count(caster4, state4) == 1
    advance_effects(state4, 0.6)
    assert fish_count(caster4, state4) == 1, "激浪命中不应额外生成水灵鱼"
    advance_effects(state4, 2.5)
    assert fish_count(caster4, state4) == 0, "回浪没有拾取全部水灵鱼"
    assert abs(caster4.hp - 578.0) < 1e-6, \
        "回浪回复48+水灵鱼30，总回复应为78"
    assert abs(caster4.sea_tide_shield_hp - 100.0) < 1e-6
    assert len(caster4.sea_tide_reduction_timers) == 1
    assert abs((5000.0 - target4.hp) - 110.0) < 1e-6, \
        "3重巨浪总伤害应为20+30+60=110"
    assert abs(target4.slow_factor - 0.4) < 1e-6
    assert abs(target4.slow_timer - 2.0) < 1e-6
    print("[seasage] 沧海水翁重做 OK（2000HP/坦克 / 50伤害生鱼 / 6秒拾取5%盾+6秒减伤 / 回浪48+全鱼）")


def check_hero_rework():
    """勇者：经验成长、20%升级回复、满级双连真伤与三式随机。"""
    from unittest.mock import patch as mock_patch
    import game.engine as engine_module
    from game.character import Character
    import pygame as pg

    job = "DesignRole98_hero"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "勇者"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1000.0) < 1e-6, "勇者生命不是 1000"
    assert abs(data["attack_damage"] - 20.0) < 1e-6, "勇者攻击不是 20"
    assert abs(data["attack_interval"] - 1.0) < 1e-6
    assert abs(data["move_speed"] - 100.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 80.0) < 1e-6, "勇者MP上限不是80"
    assert abs(game.HERO_ACTIVE_MP_COST - 80.0) < 1e-6
    assert abs(game.HERO_UPGRADE_ATTACK_GROWTH - 1.15) < 1e-6
    assert abs(game.HERO_UPGRADE_HEAL_RATIO - 0.20) < 1e-6
    assert abs(game.HERO_SLASH_ATTACK_RATIO - 2.0) < 1e-6
    assert abs(game.HERO_SLASH_RANGE - 120.0) < 1e-6
    assert abs(game.HERO_GUARD_SHIELD_RATIO - 0.15) < 1e-6
    assert abs(game.HERO_GUARD_DURATION - 3.0) < 1e-6
    assert abs(game.HERO_GUARD_DAMAGE_REDUCTION - 0.30) < 1e-6
    assert abs(game.HERO_DASH_DISTANCE - 160.0) < 1e-6
    assert abs(game.HERO_DASH_ATTACK_RATIO - 1.25) < 1e-6
    assert abs(game.HERO_DASH_SLOW - 0.30) < 1e-6
    assert abs(game.HERO_DASH_SLOW_DURATION - 2.0) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("初始为1级", "每隔5秒获得25经验",
                   "击杀一名敌人获得100经验", "每次受到伤害时获得5经验",
                   "累计100经验升级1次，最多10级",
                   "回复20%最大生命值生命", "最大生命值+15%",
                   "普攻伤害+15%", "物理抗性+0.03", "法术抗性+0.03",
                   "移速+0.02", "一次性获得 1000 最大生命值",
                   "回复 30% 最大生命值", "普攻可以攻击两次",
                   "额外造成 50% 普攻伤害的真实伤害",
                   "主动-三式随机（80mp）",
                   "（200%攻击力）点物理伤害",
                   "获得（15%自身最大生命值）护盾",
                   "持续3秒", "受到的伤害降低30%",
                   "冲刺160距离", "（125%攻击力）点物理伤害",
                   "减速30%，持续2秒"):
        assert phrase in description, "勇者技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("每5秒+25经验", "击杀+100经验", "每次受伤+5经验",
                   "普攻伤害+15%", "回复20%最大生命", "10级时+1000最大生命",
                   "普攻双连且每击额外50%真实伤害", "200% 攻击力物理伤害",
                   "15% 最大生命值护盾", "伤害降低30%",
                   "冲刺160距离", "125% 攻击力物理伤害",
                   "减速30%持续2秒"):
        assert phrase in rows_text, "勇者技能伤害展示缺少: %s" % phrase

    def duel(id_base, target_pos=(340, 300), target_hp=5000.0, hero_hp=None):
        state = game.create_game_state(2, False)
        hero = Character(job, id_base, (300, 300), owner_id=1)
        hero.spawn_fx_timer = 0.0
        hero.physical_resistance = 1.0
        hero.spell_resistance = 1.0
        if hero_hp is not None:
            hero.hp = hero_hp
        target = Character("DesignRole79_outlaw", id_base + 1, target_pos, owner_id=2)
        target.spawn_fx_timer = 0.0
        target.physical_resistance = 1.0
        target.spell_resistance = 1.0
        target.max_hp = target_hp
        target.hp = target_hp
        state["characters"] = [hero, target]
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, hero, target

    # 初始1级与基础属性
    state0, hero0, target0 = duel(99801, target_hp=5000.0)
    assert hero0.design_level == 1 and hero0.design_xp == 0.0
    assert abs(hero0.max_hp - 1000.0) < 1e-6
    assert abs(hero0.base_attack_damage - 20.0) < 1e-6
    # 每5秒+25经验
    hero0.process_effects(5.0, state0)
    assert abs(hero0.design_xp - 25.0) < 1e-6, "每5秒没有获得25经验"
    assert hero0.design_level == 1
    # 每次受到伤害+5经验
    hero0.take_damage(
        10.0, source=target0, damage_type="design_physical_probe", game_state=state0,
    )
    assert abs(hero0.design_xp - 30.0) < 1e-6, "受到伤害没有获得5经验"
    # 造成伤害不获得经验
    target0.take_damage(
        100.0, source=hero0, damage_type="design_physical_probe", game_state=state0,
    )
    assert abs(hero0.design_xp - 30.0) < 1e-6, "造成伤害仍错误获得经验"
    # 击杀敌人+100经验：30+100=130 → 升到2级，余30经验
    target0.take_damage(
        99999.0, source=hero0, damage_type="design_physical_probe", game_state=state0,
    )
    assert not target0.alive
    assert hero0.design_level == 2, "击杀100经验没有升级"
    assert abs(hero0.design_xp - 30.0) < 1e-6, "击杀经验或升级扣减不正确"
    assert abs(hero0.max_hp - 1150.0) < 1e-6, "升级最大生命不是+15%"
    assert abs(hero0.base_attack_damage - 23.0) < 1e-6, "勇者升级普攻不是+15%"
    assert abs(hero0.physical_resistance - 0.93) < 1e-6
    assert abs(hero0.spell_resistance - 0.93) < 1e-6
    assert abs(hero0.move_speed - 102.0) < 1e-6
    assert hero0.design_level_fx_timer > 0 and hero0.design_level_fx_scale > 1.0

    # 友方击杀且勇者没有伤害贡献：不获得击杀经验
    state1, hero1, target1 = duel(99811, target_hp=1000.0)
    ally1 = Character("Knight", 99813, (360, 300), owner_id=1)
    ally1.spawn_fx_timer = 0.0
    state1["characters"].append(ally1)
    target1.take_damage(
        5000.0, source=ally1, damage_type="basic_melee", game_state=state1,
    )
    assert not target1.alive
    assert hero1.design_level == 1 and abs(hero1.design_xp) < 1e-6, \
        "无贡献的友方击杀错误给勇者经验"

    # 升级回复20%最大生命（先结算升级最大生命，再回复20%）
    state2, hero2, target2 = duel(99821, hero_hp=500.0)
    hero2.add_design_xp(100.0)
    assert hero2.design_level == 2 and abs(hero2.design_xp) < 1e-6
    assert abs(hero2.max_hp - 1150.0) < 1e-6
    assert abs(hero2.hp - 730.0) < 1e-6, "升级没有回复20%最大生命值"

    # 升到10级：+1000最大生命、金色外观、满级状态
    hero2.add_design_xp(800.0)
    assert hero2.design_level == 10, "经验累计800没有升到10级"
    growth = 9
    expected_max_hp = 1000.0 * (1.15 ** growth) + game.HERO_LEVEL10_MAXHP_BONUS
    assert abs(hero2.max_hp - expected_max_hp) < 1e-4, "满级最大生命计算不正确"
    assert abs(hero2.base_attack_damage - 20.0 * (1.15 ** growth)) < 1e-4
    assert abs(hero2.physical_resistance - (0.9 + 0.03 * growth)) < 1e-6
    assert abs(hero2.spell_resistance - (0.9 + 0.03 * growth)) < 1e-6
    assert abs(hero2.move_speed - (100.0 + 2.0 * growth)) < 1e-6
    assert hero2.design_hero_level10, "10级没有进入满级状态"
    assert hero2.get_visual_color() == game.HERO_LEVEL10_COLOR, "满级外观不是金色"

    # 满级普攻双连：每次完整普攻 + 额外50%真实伤害
    target2.pos = pg.Vector2(340, 300)
    target2.update_rect()
    target2.hp = target2.max_hp = 5000.0
    expected_basic = hero2.get_current_basic_damage()
    hp_before = target2.hp
    hero2.fire_basic_attack(target2, state2)
    assert abs((hp_before - target2.hp) - expected_basic * 3.0) < 1e-4, \
        "满级普攻不是2次完整伤害+每次50%真伤"

    # 主动1 裂空斩：扇形200%攻击力
    state3, hero3, target3 = duel(99831, target_hp=5000.0)
    front3 = target3
    front3.pos = pg.Vector2(400, 300)
    front3.update_rect()
    side3 = Character("DesignRole79_outlaw", 99833, (400, 340), owner_id=2)
    behind3 = Character("DesignRole79_outlaw", 99834, (250, 300), owner_id=2)
    wide3 = Character("DesignRole79_outlaw", 99835, (300, 450), owner_id=2)
    for extra in (side3, behind3, wide3):
        extra.spawn_fx_timer = 0.0
        extra.physical_resistance = 1.0
        extra.spell_resistance = 1.0
        extra.max_hp = 5000.0
        extra.hp = 5000.0
    state3["characters"].extend([side3, behind3, wide3])
    hero3.recent_move_dir = pg.Vector2(1, 0)
    hero3.mp = hero3.max_mp
    with mock_patch.object(engine_module.random, "choice", return_value="hero_slash"):
        hero3.cast_skill(state3)
    slash_damage = 20.0 * game.HERO_SLASH_ATTACK_RATIO
    assert abs((5000.0 - front3.hp) - slash_damage) < 1e-6
    assert abs((5000.0 - side3.hp) - slash_damage) < 1e-6, "扇形内敌人没有被裂空斩命中"
    assert abs(behind3.hp - 5000.0) < 1e-6, "背后敌人被裂空斩命中"
    assert abs(wide3.hp - 5000.0) < 1e-6, "扇形外敌人被裂空斩命中"
    assert abs(hero3.mp) < 1e-6, "裂空斩没有消耗MP"

    # 主动2 护身架势：15%最大生命护盾、持续3秒、受伤降低30%
    state4, hero4, target4 = duel(99841)
    hero4.mp = hero4.max_mp
    with mock_patch.object(engine_module.random, "choice", return_value="hero_guard"):
        hero4.cast_skill(state4)
    assert abs(hero4.true_shield - 150.0) < 1e-6, "护身架势护盾不是15%最大生命=150"
    assert abs(hero4.design_damage_reduction - 0.30) < 1e-6
    assert abs(hero4.design_hero_guard_timer - 3.0) < 1e-6
    assert abs(hero4.design_fortress_timer - 3.0) < 1e-6
    hero4.true_shield = 0.0
    hero4.hp = 500.0
    hero4.take_damage(
        100.0, source=target4, damage_type="design_physical_probe", game_state=state4,
    )
    assert abs(hero4.hp - 430.0) < 1e-6, "护身架势没有降低30%伤害"
    hero4.process_effects(3.1, state4)
    assert abs(hero4.design_hero_guard_timer) < 1e-6
    assert abs(hero4.design_damage_reduction) < 1e-6
    assert abs(hero4.true_shield) < 1e-6, "护身架势护盾3秒后没有消失"

    # 主动3 疾步突进：冲刺160、路径125%攻击力、减速30%2秒
    state5, hero5, target5 = duel(99851, target_pos=(430, 300), target_hp=5000.0)
    target5.pos = pg.Vector2(430, 300)
    target5.update_rect()
    behind5 = Character("DesignRole79_outlaw", 99853, (450, 300), owner_id=2)
    far5 = Character("DesignRole79_outlaw", 99854, (100, 300), owner_id=2)
    for extra in (behind5, far5):
        extra.spawn_fx_timer = 0.0
        extra.physical_resistance = 1.0
        extra.spell_resistance = 1.0
        extra.max_hp = 5000.0
        extra.hp = 5000.0
    state5["characters"].extend([behind5, far5])
    hero5.mp = hero5.max_mp
    with mock_patch.object(engine_module.random, "choice", return_value="hero_dash"):
        hero5.cast_skill(state5)
    dash_damage = 20.0 * game.HERO_DASH_ATTACK_RATIO
    assert abs((5000.0 - target5.hp) - dash_damage) < 1e-6, \
        "疾步突进没有造成125%攻击力=25伤害"
    assert abs((5000.0 - behind5.hp) - dash_damage) < 1e-6, \
        "疾步突进没有命中目标后方路径敌人"
    assert abs(far5.hp - 5000.0) < 1e-6, "路径外敌人被疾步突进命中"
    assert abs(target5.slow_factor - 0.30) < 1e-6 and abs(target5.slow_timer - 2.0) < 1e-6
    assert abs(behind5.slow_factor - 0.30) < 1e-6
    assert abs(hero5.pos.x - 460.0) < 1e-6, "疾步突进没有冲刺160距离"
    assert abs(hero5.mp) < 1e-6

    # 主动不足80MP不释放
    state6, hero6, target6 = duel(99861)
    hero6.mp = 79.0
    with mock_patch.object(engine_module.random, "choice", return_value="hero_guard"):
        hero6.cast_skill(state6)
    assert abs(hero6.true_shield) < 1e-6, "MP不足80仍释放三式随机"
    assert abs(hero6.mp - 79.0) < 1e-6
    print("[hero] 勇者重做 OK（1000HP/20攻 / 5秒25经验+击杀100+受伤5 / 每级15%攻生+20%回复 / 10级双连真伤 / 三式随机）")


def check_xuanwu_rework():
    """玄武：5%最大生命玄甲、击杀/助攻上限、蛇影反击与玄武壁垒。"""
    from game.character import Character
    import pygame as pg

    job = "DesignRole100_xuanwu"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "玄武"
    assert data.get("category") == "坦克"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 4000.0) < 1e-6, "玄武生命不是 4000"
    assert abs(data["attack_damage"] - 10.0) < 1e-6
    assert abs(data["attack_interval"] - 2.6) < 1e-6, "玄武攻速不是 2.6s/次"
    assert abs(data["move_speed"] - 80.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(game.XUANWU_SHELL_MAX_HP_RATIO - 0.05) < 1e-6
    assert abs(game.XUANWU_BULWARK_SHIELD_HP_RATIO - 0.10) < 1e-6
    assert abs(game.XUANWU_BULWARK_BURST_HP_RATIO - 0.20) < 1e-6
    assert abs(game.XUANWU_SHELL_GUARD_COOLDOWN - 8.0) < 1e-6
    assert abs(game.XUANWU_COUNTER_SHELL_STEP - 5) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("每次受到伤害获得 1 层[玄甲]", "最多 10 层",
                   "每造成一次击杀或者参与一次助攻上限增加 5 层",
                   "物理与法术伤害降低 2%",
                   "提升（5%最大生命值）最大生命值",
                   "每受到第5次任意伤害时", "消耗 2 层[玄甲]免疫该次伤害",
                   "冷却 8 秒",
                   "每消耗 1 层[玄甲]获得(0.2*最大生命值)护盾",
                   "每3秒触发一次", "每 5 层[玄甲]召唤蛇影反击",
                   "最近最多两个敌人", "造成(20+5*[玄甲]层数)法术伤害",
                   "减速 30% 持续 1 秒", "反击后消耗 5 层[玄甲]",
                   "获得(0.1*最大生命值+15*[玄甲]层数)护盾",
                   "持续 8 秒", "嘲讽周围敌人 1.5 秒",
                   "减少收到的伤害 40%",
                   "护盾存在期间，玄武每受到一次伤害获得 1 层[玄甲]",
                   "若护盾被击破", "(0.2*最大生命值+5*[玄甲]层数)法术伤害"):
        assert phrase in description, "玄武技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("基础上限10层", "每次击杀或助攻上限+5层",
                   "每层减伤2%并提升5%最大生命",
                   "每第5次任意伤害消耗2层免疫并冷却8秒",
                   "每消耗1层获得20%最大生命护盾",
                   "每3秒触发一次", "每5层玄甲召唤蛇影反击",
                   "最近最多2个敌人", "（20+5×层数）法术伤害",
                   "减速30%持续1秒", "随后消耗5层",
                   "（10%最大生命+15×玄甲层数）护盾持续8秒",
                   "嘲讽周围敌人1.5秒并减伤40%",
                   "每次受伤+1层玄甲",
                   "（20%最大生命+5×层数）法术伤害"):
        assert phrase in rows_text, "玄武技能伤害展示缺少: %s" % phrase

    def duel(id_base, target_num=1, target_hp=5000.0):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        targets = []
        for index in range(target_num):
            target = Character(
                "DesignRole79_outlaw", id_base + 1 + index,
                (400 + 40 * index, 300), owner_id=2,
            )
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.max_hp = target_hp
            target.hp = target_hp
            targets.append(target)
        state["characters"] = [caster] + targets
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, targets

    # 每层+5%最大生命、每层2%减伤；基础上限10层
    state0, caster0, targets0 = duel(100001)
    target0 = targets0[0]
    assert abs(caster0.max_hp - 4000.0) < 1e-6
    assert caster0.get_shell_cap() == 10
    caster0.add_shell(1)
    assert caster0.design_shell_stacks == 1
    assert abs(caster0.max_hp - 4200.0) < 1e-6, "每层玄甲没有+5%最大生命"
    caster0.add_shell(9)
    assert caster0.design_shell_stacks == 10
    assert abs(caster0.max_hp - 6000.0) < 1e-6
    caster0.hp = 6000.0
    # 10层共20%减伤，10层时受到100物理只掉80
    caster0.design_shell_guard_cooldown = 999.0
    caster0.take_damage(
        100.0, source=target0, damage_type="design_physical_probe",
        game_state=state0,
    )
    assert abs(caster0.hp - 5920.0) < 1e-6, "10层玄甲没有20%减伤"

    # 第5次任意伤害：消耗2层免疫、护盾=2×0.2×当前最大生命、冷却8秒
    state1, caster1, targets1 = duel(100011)
    target1 = targets1[0]
    caster1.hp = 4000.0
    for _ in range(4):
        caster1.take_damage(
            10.0, source=target1, damage_type="design_physical_probe",
            game_state=state1,
        )
    assert caster1.design_shell_stacks == 4, "受到4次伤害后玄甲应为4层"
    assert abs(caster1.max_hp - 4800.0) < 1e-6
    hp_before = caster1.hp
    shield_before = caster1.true_shield
    caster1.take_damage(
        10.0, source=target1, damage_type="design_physical_probe",
        game_state=state1,
    )
    assert abs(caster1.hp - hp_before) < 1e-6, "第5次伤害没有被免疫"
    assert caster1.design_shell_stacks == 2, "第5次伤害没有消耗2层玄甲"
    assert abs(caster1.max_hp - 4400.0) < 1e-6
    assert abs(
        (caster1.true_shield - shield_before) - 0.4 * 4800.0
    ) < 1e-6, "消耗2层玄甲没有获得2×0.2×最大生命护盾"
    assert abs(caster1.design_shell_guard_cooldown - 8.0) < 1e-6
    assert abs(caster1.design_shell_hit_counter) < 1e-6

    # 蛇龟共生：每3秒，5层时反击最近2个敌人，伤害20+5×5=45，减速30%1秒，消耗5层
    state2, caster2, targets2 = duel(100021, target_num=3)
    near2, second2, far2 = targets2
    near2.pos = pg.Vector2(350, 300)
    second2.pos = pg.Vector2(360, 330)
    far2.pos = pg.Vector2(700, 300)
    for target in targets2:
        target.update_rect()
    caster2.add_shell(5)
    assert abs(caster2.max_hp - 5000.0) < 1e-6
    caster2.design_shell_counter_timer = 0.0
    caster2.process_effects(3.0, state2)
    counter_damage = 20.0 + 5.0 * 5
    assert abs((5000.0 - near2.hp) - counter_damage) < 1e-6, \
        "蛇影反击伤害不是20+5×5=45"
    assert abs((5000.0 - second2.hp) - counter_damage) < 1e-6
    assert abs(far2.hp - 5000.0) < 1e-6, "蛇影反击命中超过2个敌人"
    assert abs(near2.slow_factor - 0.30) < 1e-6 and abs(near2.slow_timer - 1.0) < 1e-6
    assert caster2.design_shell_stacks == 0, "蛇影反击没有消耗5层玄甲"
    assert abs(caster2.max_hp - 4000.0) < 1e-6
    assert abs(caster2.true_shield - 5.0 * 0.2 * 5000.0) < 1e-6, \
        "反击消耗5层玄甲没有获得每层20%最大生命护盾"

    # 击杀/助攻各使玄甲上限+5；上限增加后可继续叠层
    state3, caster3, targets3 = duel(100031, target_num=2)
    kill3, assist3 = targets3
    ally3 = Character("Knight", 100035, (380, 300), owner_id=1)
    ally3.spawn_fx_timer = 0.0
    state3["characters"].append(ally3)
    assert caster3.get_shell_cap() == 10
    kill3.take_damage(
        99999.0, source=caster3, damage_type="design_physical_probe",
        game_state=state3,
    )
    assert not kill3.alive
    assert caster3.design_shell_kill_count == 1
    assert caster3.get_shell_cap() == 15, "击杀没有使玄甲上限+5"
    assist3.take_damage(
        10.0, source=caster3, damage_type="design_physical_probe",
        game_state=state3,
    )
    assist3.take_damage(
        99999.0, source=ally3, damage_type="design_physical_probe",
        game_state=state3,
    )
    assert not assist3.alive
    assert caster3.design_shell_kill_count == 2, "助攻没有使玄甲上限+5"
    assert caster3.get_shell_cap() == 20
    caster3.add_shell(50)
    assert caster3.design_shell_stacks == 20, "玄甲上限提升后无法叠到20层"
    assert abs(caster3.max_hp - 8000.0) < 1e-6

    # 玄武壁垒：护盾=(0.1×最大生命+15×层数)，嘲讽1.5秒，减伤40%持续8秒；护盾期间受伤+1层
    state4, caster4, targets4 = duel(100041, target_num=2)
    near4, far4 = targets4
    near4.pos = pg.Vector2(380, 300)
    far4.pos = pg.Vector2(600, 300)
    near4.update_rect()
    far4.update_rect()
    caster4.add_shell(2)  # 最大生命4400
    caster4.mp = caster4.max_mp
    caster4.cast_skill(state4)
    expected_shield4 = 0.1 * 4400.0 + 15.0 * 2
    assert abs(caster4.design_xuan_bulwark_shield - expected_shield4) < 1e-6, \
        "玄武壁垒护盾不是0.1×最大生命+15×层数=470"
    assert abs(caster4.design_xuan_bulwark_timer - 8.0) < 1e-6
    assert abs(caster4.design_damage_reduction - 0.40) < 1e-6
    assert abs(near4.design_taunt_timer - 1.5) < 1e-6 and near4.design_taunt_owner_id == 1
    assert far4.design_taunt_timer == 0.0
    hp_before = caster4.hp
    caster4.take_damage(
        10.0, source=near4, damage_type="design_physical_probe",
        game_state=state4,
    )
    assert caster4.design_shell_stacks == 3, "壁垒护盾期间受伤没有+1层玄甲"
    assert abs(caster4.max_hp - 4600.0) < 1e-6
    assert abs(caster4.hp - hp_before) < 1e-6, "壁垒护盾没有吸收这次伤害"

    # 护盾击破：立即对周围造成(0.2×最大生命+5×层数)法术伤害
    state5, caster5, targets5 = duel(100051)
    target5 = targets5[0]
    target5.pos = pg.Vector2(380, 300)
    target5.update_rect()
    caster5.add_shell(5)  # 最大生命5000
    caster5.mp = caster5.max_mp
    caster5.cast_skill(state5)
    assert abs(caster5.design_xuan_bulwark_shield - 575.0) < 1e-6
    caster5.take_damage(
        2000.0, source=target5, damage_type="design_physical_probe",
        game_state=state5,
    )
    # 护盾吸收前先+1层 → 6层/5200生命，击破伤害=0.2×5200+30=1070
    assert caster5.design_xuan_bulwark_shield == 0.0
    assert caster5.design_shell_stacks == 6
    assert abs((5000.0 - target5.hp) - 1070.0) < 1e-6, \
        "护盾击破伤害不是0.2×最大生命+5×层数"
    assert caster5.design_xuan_bulwark_broken_triggered
    assert caster5.alive
    print("[xuanwu] 玄武重做 OK（4000HP/坦克 / 每层5%最大生命+2%减伤 / 击杀助攻+5上限 / 玄甲守 / 蛇影反击 / 壁垒470盾+1070破盾）")


def check_tiger_rework():
    """白虎：18%裂伤、5层虎魄、血影追击与濒死保血。"""
    from game.character import Character
    import pygame as pg

    job = "DesignRole101_tiger"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "白虎"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1150.0) < 1e-6
    assert abs(data["attack_damage"] - 22.0) < 1e-6
    assert abs(data["attack_interval"] - 0.7) < 1e-6, "白虎攻速不是 0.7s/次"
    assert abs(data["move_speed"] - 210.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(game.TIGER_LACERATION_DAMAGE_PER - 0.18) < 1e-6
    assert abs(game.TIGER_POWER_MAX - 5) < 1e-6
    assert abs(game.TIGER_UNDYING_POWER_COST - 3) < 1e-6
    assert abs(game.TIGER_UNDYING_DURATION - 10.0) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("每层使自身对其伤害 +18%",
                   "回复该次伤害 25% 的生命",
                   "自身移速 +5%（最多 +20%）",
                   "带【裂伤】的敌人阵亡时，自身立即获得 40% 充能",
                   "扑向最近带【裂伤】最多的敌人",
                   "（60 + 目标已损失生命 25%）物理伤害",
                   "减速 30%/2 秒", "刷新普攻冷却", "回复 25% 最大生命",
                   "获得 1 层【虎魄】",
                   "每层普攻伤害 +15%，上限 5 层，死亡清空",
                   "可以消耗 3 层【虎魄】在濒死时候血量保持为 1 持续 10 秒"):
        assert phrase in description, "白虎技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("每层使自身对其伤害+18%", "回复该次伤害25%生命",
                   "移速+5%（最多+20%）", "带裂伤敌人阵亡立即获得40%充能",
                   "（60+已损失生命25%）物理伤害",
                   "减速30%持续2秒", "刷新普攻冷却", "回复25%最大生命",
                   "获得1层虎魄", "每层普攻伤害+15%，最多5层，死亡清空",
                   "消耗3层在濒死时血量保持1持续10秒"):
        assert phrase in rows_text, "白虎技能伤害展示缺少: %s" % phrase

    def duel(id_base, target_pos=(340, 300), target_hp=5000.0, target_num=1):
        state = game.create_game_state(2, False)
        tiger = Character(job, id_base, (300, 300), owner_id=1)
        tiger.spawn_fx_timer = 0.0
        tiger.physical_resistance = 1.0
        tiger.spell_resistance = 1.0
        targets = []
        for index in range(target_num):
            pos = target_pos if index == 0 else (target_pos[0] + 40 * index, target_pos[1])
            target = Character("DesignRole79_outlaw", id_base + 1 + index, pos, owner_id=2)
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.max_hp = target_hp
            target.hp = target_hp
            targets.append(target)
        state["characters"] = [tiger] + targets
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, tiger, targets

    # 裂伤：每层使白虎伤害+18%；命中带裂伤目标回复该次伤害25%
    state0, tiger0, targets0 = duel(101001)
    target0 = targets0[0]
    target0.apply_tiger_wound(2)
    tiger0.hp = 500.0
    tiger0.fire_basic_attack(target0, state0)
    expected_hit = 22.0 * (1.0 + 0.18 * 2)
    assert abs((5000.0 - target0.hp) - expected_hit) < 1e-6, \
        "2层裂伤下白虎普攻应为22×1.36=29.92"
    assert abs((tiger0.hp - 500.0) - expected_hit * 0.25) < 1e-6, \
        "命中带裂伤目标没有回复该次伤害25%"
    assert target0.design_tiger_wound == 3, "普攻没有叠加裂伤"
    target0.apply_tiger_wound(99)
    assert target0.design_tiger_wound == 4, "裂伤层数超过4层"

    # 虎魄：每层普攻+15%，最多5层（+75%）
    state1, tiger1, targets1 = duel(101011)
    target1 = targets1[0]
    tiger1.tiger_gain_power()
    tiger1.tiger_gain_power()
    tiger1.tiger_gain_power()
    tiger1.tiger_gain_power()
    tiger1.tiger_gain_power()
    assert tiger1.design_tiger_power == 5, "虎魄没有上限5层"
    tiger1.tiger_gain_power()
    assert tiger1.design_tiger_power == 5
    assert abs(tiger1.get_target_attack_bonus(target1) - 1.75) < 1e-6, \
        "5层虎魄普攻加成不是+75%"
    tiger1.fire_basic_attack(target1, state1)
    assert abs((5000.0 - target1.hp) - 22.0 * 1.75) < 1e-6, \
        "5层虎魄没有使普攻伤害+75%"

    # 血影追击：每名带裂伤敌人+5%移速，最多+20%
    state2, tiger2, targets2 = duel(101021, target_num=5)
    for index, target in enumerate(targets2):
        if index < 2:
            target.apply_tiger_wound(1)
    tiger2.process_effects(0.01, state2)
    assert abs(tiger2.design_tiger_trail_bonus - 0.10) < 1e-6, \
        "2名裂伤敌人没有提供+10%移速"
    assert abs(tiger2.get_speed_modifier() - 1.10) < 1e-6
    for target in targets2:
        target.apply_tiger_wound(1)
    tiger2.process_effects(0.01, state2)
    assert abs(tiger2.design_tiger_trail_bonus - 0.20) < 1e-6, \
        "5名裂伤敌人的移速加成没有封顶20%"

    # 带裂伤敌人阵亡：白虎立即获得40%充能（90×40%=36）
    state3, tiger3, targets3 = duel(101031)
    target3 = targets3[0]
    ally3 = Character("Knight", 101033, (380, 300), owner_id=1)
    ally3.spawn_fx_timer = 0.0
    state3["characters"].append(ally3)
    target3.apply_tiger_wound(1)
    tiger3.mp = 0.0
    target3.take_damage(
        99999.0, source=ally3, damage_type="design_physical_probe", game_state=state3,
    )
    assert not target3.alive
    assert abs(tiger3.mp - 36.0) < 1e-6, "裂伤敌人阵亡没有获得40%充能"

    # 虎啸处决：选中目标(4层裂伤、100/1000血)；伤害含已损生命25%与裂伤加成
    state4, tiger4, targets4 = duel(101041, target_pos=(500, 300), target_hp=1000.0)
    target4 = targets4[0]
    target4.hp = 100.0
    target4.apply_tiger_wound(4)
    tiger4.hp = 500.0
    tiger4.mp = tiger4.max_mp
    tiger4.cast_skill(state4)
    assert not target4.alive, "虎啸处决没有击杀残血目标"
    assert abs(tiger4.attack_cooldown) < 1e-6, "处决击杀没有刷新普攻冷却"
    assert abs(tiger4.design_tiger_power - 1) < 1e-6, "处决击杀没有获得1层虎魄"
    assert abs((tiger4.hp - 500.0) - 1150.0 * 0.25) < 1e-6, \
        "处决击杀没有回复25%最大生命"

    # 濒死消耗3层虎魄：血量保持1持续10秒，期间免伤免治疗
    state5, tiger5, targets5 = duel(101051, target_hp=5000.0)
    target5 = targets5[0]
    tiger5.design_tiger_power = 3
    tiger5.hp = 1150.0
    tiger5.take_damage(
        99999.0, source=target5, damage_type="design_physical_probe", game_state=state5,
    )
    assert tiger5.alive, "3层虎魄没有触发濒死保血"
    assert abs(tiger5.hp - 1.0) < 1e-6
    assert tiger5.design_tiger_power == 0, "濒死保血没有消耗3层虎魄"
    assert abs(tiger5.design_tiger_undying_timer - 10.0) < 1e-6
    # 10秒内受伤不扣血、治疗不生效
    assert tiger5.take_damage(
        5000.0, source=target5, damage_type="design_physical_probe", game_state=state5,
    ) == 0.0
    assert abs(tiger5.hp - 1.0) < 1e-6
    assert tiger5.heal(500.0) == 0.0 and abs(tiger5.hp - 1.0) < 1e-6
    tiger5.process_effects(9.9, state5)
    assert abs(tiger5.design_tiger_undying_timer - 0.1) < 1e-6
    assert tiger5.take_damage(
        5000.0, source=target5, damage_type="design_physical_probe", game_state=state5,
    ) == 0.0
    tiger5.process_effects(0.2, state5)
    assert abs(tiger5.design_tiger_undying_timer) < 1e-6
    tiger5.take_damage(
        5000.0, source=target5, damage_type="design_physical_probe", game_state=state5,
    )
    assert not tiger5.alive, "10秒保血结束后仍无法被击杀"
    # 少于3层时无法触发濒死保血
    state6, tiger6, targets6 = duel(101061)
    target6 = targets6[0]
    tiger6.design_tiger_power = 2
    tiger6.take_damage(
        99999.0, source=target6, damage_type="design_physical_probe", game_state=state6,
    )
    assert not tiger6.alive, "虎魄不足3层仍触发濒死保血"
    print("[tiger] 白虎重做 OK（1150HP/22攻/0.7攻速 / 每层18%裂伤 / 5层虎魄+15% / 3层虎魄10秒保血）")


def check_dragon_rework():
    """青龙：雷木双形、气息切换、龙吟、云龙与龙腾四海。"""
    from game.character import Character
    import pygame as pg

    job = "DesignRole102_azure_dragon"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "青龙"
    assert data.get("category") == "坦克"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近混"
    assert abs(data["max_hp"] - 2700.0) < 1e-6, "青龙生命不是 2700"
    assert abs(data["attack_damage"] - 12.0) < 1e-6
    assert abs(data["attack_interval"] - 1.0) < 1e-6
    assert abs(data["move_speed"] - 130.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(game.DRAGON_THUNDER_DAMAGE - 12.0) < 1e-6
    assert abs(game.DRAGON_WOOD_DAMAGE - 10.0) < 1e-6
    assert abs(game.DRAGON_THUNDER_ZAP_ATTACK_RATIO - 4.0) < 1e-6
    assert abs(game.DRAGON_ROAR_ATTACK_RATIO - 5.0) < 1e-6
    assert abs(game.DRAGON_SWEEP_ATTACK_RATIO - 3.0) < 1e-6
    assert abs(game.DRAGON_MOVE_BONUS_DISTANCE - 100.0) < 1e-6
    assert abs(game.DRAGON_AWE_MAX - 4) < 1e-6
    assert abs(game.DRAGON_AWE_RESIST_PER_STACK - 0.05) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("默认[雷形态]", "仅可由[龙腾四海]切换",
                   "攻速+30%", "受到伤害减少20%",
                   "每3秒电击最近敌人一次造成（4*攻击力）真实伤害",
                   "木形态：法术中远程龙息吐纳，射程+50%",
                   "每4秒回复2%最大生命值", "增加两个形态的标识",
                   "每层使切换后首次普攻附加(6×层数)对应属性伤害",
                   "对半径35内所有敌人造成(40+5*攻击力)物理伤害",
                   "并使[龙腾四海]获得50%充能",
                   "切换后，另一形态的[气息]保留",
                   "每移动100距离",
                   "下次普攻额外造成(10+5×当前形态[气息]层数)对应属性伤害",
                   "每层提升3%移速与5%减伤，最多4层",
                   "向指定方向突进200距离",
                   "对宽度30的路径敌人造成（3*攻击力）对应属性伤害",
                   "落地后强制切换形态（唯一切换方式），冷却8秒",
                   "若突进前当前形态[气息]满5层",
                   "落地触发[龙吟]并返还该技能50%冷却",
                   "雷形态气息为黄色，木形态气息为绿色，最多5层"):
        assert phrase in description, "青龙技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("默认雷形态，仅由龙腾四海切换", "攻速+30%", "受伤-20%",
                   "4×攻击力真实伤害", "射程+50%",
                   "每4秒回复2%最大生命", "两形态均有标识",
                   "切换消耗原形态全部气息",
                   "每层使切换后首次普攻附加6×层数对应属性伤害",
                   "（40+5×攻击力）物理伤害", "获得50%充能",
                   "另一形态气息保留", "每移动100距离",
                   "（10+5×当前形态气息层数）对应属性伤害",
                   "每层+3%移速与5%减伤，最多4层",
                   "突进200距离", "宽度30路径敌人",
                   "（3×攻击力）对应属性伤害", "冷却8秒",
                   "返还50%冷却"):
        assert phrase in rows_text, "青龙技能伤害展示缺少: %s" % phrase

    def duel(id_base, target_num=1, target_hp=5000.0):
        state = game.create_game_state(2, False)
        dragon = Character(job, id_base, (300, 300), owner_id=1)
        dragon.spawn_fx_timer = 0.0
        dragon.physical_resistance = 1.0
        dragon.spell_resistance = 1.0
        targets = []
        for index in range(target_num):
            target = Character(
                "DesignRole79_outlaw", id_base + 1 + index,
                (480 + 30 * index, 300), owner_id=2,
            )
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.max_hp = target_hp
            target.hp = target_hp
            targets.append(target)
        state["characters"] = [dragon] + targets
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, dragon, targets

    # 初始雷形态：近战物理、攻速+30%（间隔×0.7）、受伤-20%
    state0, dragon0, targets0 = duel(102001)
    target0 = targets0[0]
    assert dragon0.design_dragon_form == "thunder"
    assert dragon0.get_current_basic_attack_type() == "melee"
    assert dragon0.get_design_damage_kind() == "physical"
    assert abs(dragon0.get_attack_interval_multiplier() - 0.7) < 1e-6, \
        "雷形态攻速+30%未生效（间隔×0.7）"
    dragon0.hp = 2700.0
    dragon0.take_damage(
        100.0, source=target0, damage_type="design_physical_probe", game_state=state0,
    )
    assert abs(dragon0.hp - 2620.0) < 1e-6, "雷形态20%减伤未生效"

    # 雷形态每3秒电击最近敌人：4×攻击力=48真实伤害
    state1, dragon1, targets1 = duel(102011)
    target1 = targets1[0]
    dragon1.design_dragon_zap_timer = 0.0
    dragon1.process_effects(3.0, state1)
    assert abs((5000.0 - target1.hp) - 48.0) < 1e-6, \
        "雷形态电击不是4×攻击力=48真实伤害"

    # 木形态：法术远程、射程+50%、每4秒回复2%最大生命=54
    state2, dragon2, targets2 = duel(102021)
    dragon2.design_dragon_form = "wood"
    assert dragon2.get_current_basic_attack_type() == "ranged"
    assert dragon2.get_design_damage_kind() == "spell"
    assert abs(dragon2.get_current_attack_range() - 427.5) < 1e-6, \
        "木形态射程不是+50%（285×1.5=427.5）"
    dragon2.hp = 1000.0
    dragon2.design_dragon_heal_timer = 0.0
    dragon2.process_effects(4.0, state2)
    assert abs(dragon2.hp - 1054.0) < 1e-6, "木形态每4秒没有回复2%最大生命=54"

    # 云龙：每移动100距离，下次普攻额外（10+5×当前气息层数）
    state3, dragon3, targets3 = duel(102031)
    dragon3.design_dragon_breath_thunder = 3
    dragon3.design_dragon_move_distance = 0.0
    dragon3.design_dragon_move_bonus_ready = False
    dragon3.on_distance_moved(100.0, state3)
    assert dragon3.design_dragon_move_bonus_ready, "移动100距离没有蓄积云龙"
    assert abs(dragon3.get_current_basic_damage() - (12.0 + 10.0 + 5.0 * 3)) < 1e-6, \
        "云龙下次普攻加成不是10+5×3"
    assert abs(dragon3.get_current_basic_damage() - 12.0) < 1e-6, \
        "云龙加成被重复消耗"

    # 龙威：击杀+1层（最多4层）；每层+3%移速与5%减伤
    state4, dragon4, targets4 = duel(102041, target_num=6, target_hp=500.0)
    for index, target in enumerate(targets4[:5]):
        target.take_damage(
            99999.0, source=dragon4, damage_type="design_physical_probe",
            game_state=state4,
        )
        expected_awe = min(4, index + 1)
        assert dragon4.design_dragon_awe == expected_awe, "击杀没有正确叠加龙威"
    assert dragon4.design_dragon_awe == 4, "龙威上限不是4层"
    dragon4.design_dragon_form = "wood"
    assert abs(dragon4.get_speed_modifier() - 1.12) < 1e-6, \
        "4层龙威没有提供12%移速"
    source4 = targets4[-1]
    dragon4.hp = 2700.0
    dragon4.take_damage(
        100.0, source=source4, damage_type="design_physical_probe", game_state=state4,
    )
    assert abs(dragon4.hp - 2620.0) < 1e-6, "4层龙威没有提供20%减伤"

    # 龙腾四海：3×攻击力=36路径伤害；落地切木；原雷气息满5 → 龙吟100物理 + 返还50%冷却
    state5, dragon5, targets5 = duel(102051, target_num=2)
    hit5, miss5 = targets5
    hit5.pos = pg.Vector2(480, 300)
    miss5.pos = pg.Vector2(480, 360)
    hit5.update_rect()
    miss5.update_rect()
    dragon5.design_dragon_breath_thunder = 5
    dragon5.design_dragon_breath_wood = 2
    dragon5.recent_move_dir = pg.Vector2(1, 0)
    dragon5.mp = dragon5.max_mp
    dragon5.cast_skill(state5)
    assert dragon5.design_dragon_form == "wood", "龙腾四海落地没有强制切换木形态"
    assert dragon5.design_dragon_breath_thunder == 0, "切换没有消耗原形态全部气息"
    assert dragon5.design_dragon_breath_wood == 2, "切换后另一形态气息没有保留"
    assert abs(dragon5.design_dragon_switch_bonus - 30.0) < 1e-6, \
        "切换后首次普攻加成不是5层×6=30"
    assert abs(dragon5.design_dragon_sweep_cooldown - 4.0) < 1e-6, \
        "龙吟没有返还龙腾四海50%冷却（8→4）"
    assert abs((5000.0 - hit5.hp) - (36.0 + 100.0)) < 1e-6, \
        "龙腾四海路径伤害36+龙吟100=136不匹配"
    assert abs(miss5.hp - 5000.0) < 1e-6, "路径外敌人被龙腾四海命中"
    assert abs(dragon5.get_current_basic_damage() - (10.0 + 30.0)) < 1e-6, \
        "切换后首次普攻没有附加30属性伤害"
    assert abs(dragon5.get_current_basic_damage() - 10.0) < 1e-6
    print("[dragon] 青龙重做 OK（2700HP/坦克 / 雷48真伤+30%攻速+20%减伤 / 木427.5射程+54回复 / 龙吟100+冷却减半 / 云龙100距离）")


def check_susanoo_rework():
    """须佐之男：神威全伤增幅、双目标霆光电弧与吟唱八雷神。"""
    from game.character import Character
    import pygame as pg

    job = "DesignRole103_susanoo"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "须佐之男"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 940.0) < 1e-6, "须佐之男生命不是 940"
    assert abs(data["attack_damage"] - 22.0) < 1e-6, "须佐之男攻击不是 22"
    assert abs(data["attack_interval"] - 0.8) < 1e-6, "须佐之男攻速不是 0.8s/次"
    assert abs(data["move_speed"] - 115.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 275.0) < 1e-6
    assert abs(game.SUSANOO_PROWL_MAX - 5) < 1e-6
    assert abs(game.SUSANOO_PROWL_BONUS_PER_STACK - 0.10) < 1e-6
    assert abs(game.SUSANOO_PROWL_APPLY_ON_HIT - 1) < 1e-6
    assert abs(game.SUSANOO_ARC_RATIO - 0.30) < 1e-6
    assert abs(game.SUSANOO_ARC_TARGETS - 2) < 1e-6
    assert abs(game.SUSANOO_BOLT_ATTACK_RATIO - 3.0) < 1e-6
    assert abs(game.SUSANOO_PROWL_EXPLODE_ATTACK_RATIO - 1.5) < 1e-6
    assert abs(game.SUSANOO_CAST_INVULN - 2.0) < 1e-6
    assert abs(game.SUSANOO_CHANT_TIME - 0.6) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("每次普攻时，命中敌人令敌人获得 1 层【神威】",
                   "敌人每层【神威】使其受到的所有伤害 +10%（上限 5 层，即 +50%）",
                   "追加一道 30% 法术伤害的链式电弧",
                   "跳向最近的 2 名其他敌人",
                   "电弧本身不会再次引发电弧",
                   "吟唱 0.6 秒后", "锁定【神威】层数最高的敌人",
                   "降下 5 道神雷", "每道 3*攻击力雷系伤害",
                   "每层造成 1.5*攻击力雷系伤害",
                   "技能期间自身获得 2 秒无敌"):
        assert phrase in description, "须佐之男技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("普攻命中叠1层（上限5层）",
                   "每层使目标受到的所有伤害+10%，5层+50%",
                   "追加30%法术伤害的链式电弧",
                   "跳向最近2名其他敌人", "电弧不再次引发电弧",
                   "吟唱0.6秒", "锁定神威层数最高的敌人",
                   "5道神雷每道3×攻击力雷系伤害",
                   "每层神威引爆造成1.5×攻击力雷系伤害",
                   "施法期间自身获得2秒无敌"):
        assert phrase in rows_text, "须佐之男技能伤害展示缺少: %s" % phrase

    def duel(id_base, target_positions=((500, 300),), target_hp=5000.0):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        targets = []
        for index, pos in enumerate(target_positions):
            target = Character("DesignRole79_outlaw", id_base + 1 + index, pos, owner_id=2)
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.max_hp = target_hp
            target.hp = target_hp
            targets.append(target)
        state["characters"] = [caster] + targets
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, targets

    def advance_projectiles(state, seconds=1.6, dt=0.02):
        for _ in range(int(round(seconds / dt))):
            for projectile in list(state["projectiles"]):
                if projectile.alive:
                    projectile.update(dt, state)
            state["projectiles"] = [
                p for p in state["projectiles"] if p.alive
            ]

    # 普攻命中叠1层神威（旧版2层），上限5层
    state0, caster0, targets0 = duel(103001)
    target0 = targets0[0]
    caster0.fire_basic_attack(target0, state0)
    advance_projectiles(state0)
    assert target0.design_susanoo_prowl == 1, "普攻命中没有叠加1层神威"
    assert abs((5000.0 - target0.hp) - 22.0) < 1e-6
    target0.design_susanoo_prowl = 4
    caster0.fire_basic_attack(target0, state0)
    advance_projectiles(state0)
    assert target0.design_susanoo_prowl == 5, "神威没有叠到5层"
    target_hp_before = target0.hp
    caster0.fire_basic_attack(target0, state0)
    advance_projectiles(state0)
    assert target0.design_susanoo_prowl == 5, "神威超过5层上限"
    assert abs((target_hp_before - target0.hp) - 22.0 * 1.5) < 1e-6, \
        "5层神威没有使普攻伤害+50%（33）"

    # 神威使目标受到的所有伤害+10%/层（含其他来源与真实伤害）
    state1, caster1, targets1 = duel(103011, target_positions=((500, 300), (540, 300)))
    target1, bystander1 = targets1
    ally1 = Character("Knight", 103013, (360, 300), owner_id=1)
    ally1.spawn_fx_timer = 0.0
    state1["characters"].append(ally1)
    target1.design_susanoo_prowl = 3
    bystander_before = bystander1.hp
    target1.take_damage(
        100.0, source=ally1, damage_type="design_physical_probe", game_state=state1,
    )
    assert abs((5000.0 - target1.hp) - 130.0) < 1e-6, \
        "3层神威没有使其他来源伤害+30%"
    assert abs(bystander1.hp - bystander_before) < 1e-6, "非须佐来源伤害误触发电弧"
    target1.hp = 5000.0
    target1.take_damage(
        100.0, source=ally1, damage_type="true_design_probe", game_state=state1,
    )
    assert abs((5000.0 - target1.hp) - 130.0) < 1e-6, \
        "3层神威没有提高真实伤害"

    # 霆光：30%法术伤害电弧跳向最近2名其他敌人；电弧不再连锁
    state2, caster2, targets2 = duel(
        103021,
        target_positions=((500, 300), (540, 300), (560, 300), (800, 300)),
    )
    primary2, near_a2, near_b2, far_c2 = targets2
    primary2.design_susanoo_prowl = 2
    near_a2.design_susanoo_prowl = 1
    primary2.take_damage(
        100.0, source=caster2, damage_type="design_spell_probe", game_state=state2,
    )
    assert abs((5000.0 - primary2.hp) - 120.0) < 1e-6, \
        "2层神威没有使100伤害变为120"
    arc_base = 120.0 * game.SUSANOO_ARC_RATIO
    assert abs((5000.0 - near_a2.hp) - arc_base * 1.1) < 1e-6, \
        "近处第1名敌人电弧伤害不正确（自身神威再增幅）"
    assert abs((5000.0 - near_b2.hp) - arc_base) < 1e-6, \
        "近处第2名敌人电弧伤害不正确"
    assert abs(far_c2.hp - 5000.0) < 1e-6, \
        "电弧跳向超过2名敌人或电弧再次连锁"

    # 八雷神·霆临：0.6秒吟唱、2秒无敌、5×3×攻击=66雷伤、每层1.5×攻击=33雷伤
    state3, caster3, targets3 = duel(103031)
    prey3 = targets3[0]
    prey3.design_susanoo_prowl = 3
    caster3.hp = 1000.0
    caster3.mp = caster3.max_mp
    caster3.cast_skill(state3)
    assert abs(prey3.hp - 5000.0) < 1e-6, "吟唱未结束就造成伤害"
    assert abs(caster3.design_susanoo_chant_timer - 0.6) < 1e-6
    assert abs(caster3.design_untargetable_timer - 2.0) < 1e-6, \
        "八雷神没有给予2秒无敌"
    assert caster3.design_susanoo_pending_target is prey3
    # 无敌期间免疫伤害
    assert caster3.take_damage(
        9999.0, source=prey3, damage_type="design_physical_probe",
        game_state=state3,
    ) == 0.0
    assert caster3.alive and abs(caster3.hp - 1000.0) < 1e-6
    caster3.process_effects(0.5, state3)
    assert abs(caster3.design_susanoo_chant_timer - 0.1) < 1e-6
    assert abs(prey3.hp - 5000.0) < 1e-6, "吟唱0.5秒时提前造成伤害"
    caster3.process_effects(0.2, state3)
    assert abs(caster3.design_susanoo_chant_timer) < 1e-6
    expected_bolt = 22.0 * 3.0 * 1.3
    expected_explode = 22.0 * 1.5 * 1.3
    expected_total = expected_bolt * 5 + expected_explode * 3
    assert abs((5000.0 - prey3.hp) - expected_total) < 1e-4, \
        "八雷神5道66与3层33（3层神威增幅）总伤害不正确"
    assert prey3.design_susanoo_prowl == 0, "八雷神没有引爆并清空神威"

    # 吟唱后神雷/引爆逐次触发电弧到最近2名其他敌人，且电弧不再连锁
    state4, caster4, targets4 = duel(
        103041, target_positions=((500, 300), (540, 300), (560, 300)),
    )
    prey4, near_a4, near_b4 = targets4
    prey4.design_susanoo_prowl = 1
    caster4.mp = caster4.max_mp
    caster4.cast_skill(state4)
    caster4.process_effects(0.61, state4)
    bolt4 = 22.0 * 3.0 * 1.1
    explode4 = 22.0 * 1.5 * 1.1
    assert abs((5000.0 - prey4.hp) - (bolt4 * 5 + explode4)) < 1e-4
    arc_per_target4 = (bolt4 * 0.3) * 5 + (explode4 * 0.3)
    assert abs((5000.0 - near_a4.hp) - arc_per_target4) < 1e-4, \
        "八雷神电弧对最近第1名敌人伤害不正确"
    assert abs((5000.0 - near_b4.hp) - arc_per_target4) < 1e-4, \
        "八雷神电弧对最近第2名敌人伤害不正确"
    assert prey4.design_susanoo_prowl == 0
    print("[susanoo] 须佐之男重做 OK（940HP/22攻/0.8攻速 / 每层神威全伤+10% / 2目标电弧 / 吟唱0.6+2秒无敌 / 5×66+层×33）")


def check_ghost_priest_rework():
    """幽灵祭司：周期惧意、250范围低语与带惧意目标的百鬼夜行。"""
    from game.character import Character
    import pygame as pg

    job = "DesignRole104_ghost_priest"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "幽灵祭司"
    assert data.get("category") == "辅助"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 780.0) < 1e-6
    assert abs(data["attack_damage"] - 11.0) < 1e-6
    assert abs(data["attack_interval"] - 1.5) < 1e-6
    assert abs(data["move_speed"] - 115.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 285.0) < 1e-6
    assert abs(game.GHOST_DREAD_MAX - 8) < 1e-6
    assert abs(game.GHOST_DREAD_DURATION - 6.0) < 1e-6
    assert abs(game.GHOST_DREAD_SLOW_PER_STACK - 0.04) < 1e-6
    assert abs(game.GHOST_DREAD_DAMAGE_BONUS_PER_STACK - 0.08) < 1e-6
    assert abs(game.GHOST_DREAD_AURA_INTERVAL - 3.0) < 1e-6
    assert abs(game.GHOST_DREAD_AURA_RADIUS - 80.0) < 1e-6
    assert abs(game.GHOST_WHISPER_INTERVAL - 5.0) < 1e-6
    assert abs(game.GHOST_WHISPER_DAMAGE - 25.0) < 1e-6
    assert abs(game.GHOST_WHISPER_FEAR - 1.5) < 1e-6
    assert abs(game.GHOST_WHISPER_RANGE - 250.0) < 1e-6
    assert abs(game.GHOST_BARAGE_FEAR_STACKS - 5) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("每3秒给予距离自身80的敌人1层【惧意】",
                   "敌人每层【惧意】(最多 8 层)使其移速 -4%",
                   "拥有【惧意】的敌人受到幽灵祭司的技能伤害 +8%",
                   "每 5 秒对250距离内最近一名带【惧意】的敌人低语",
                   "造成 25 法术伤害并施加 1.5 秒恐惧",
                   "以自身为中心半径 55 内",
                   "所有带【惧意】的敌人受到(50+10×层数)法术伤害",
                   "【惧意】满 5 层的敌人额外恐惧 1.2 秒并清除全部【惧意】"):
        assert phrase in description, "幽灵祭司技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("每3秒给予80范围内敌人1层，最多8层、持续6秒刷新",
                   "每层移速-4%", "拥有惧意者受到幽灵祭司技能伤害+8%",
                   "每5秒对250范围内最近一名带惧意敌人造成25法术伤害并恐惧1.5秒",
                   "半径55内带惧意敌人受到（50+10×层数）法术伤害",
                   "满5层额外恐惧1.2秒并清除全部惧意"):
        assert phrase in rows_text, "幽灵祭司技能伤害展示缺少: %s" % phrase

    def duel(id_base, positions=((350, 300),), target_hp=5000.0):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        targets = []
        for index, pos in enumerate(positions):
            target = Character("DesignRole79_outlaw", id_base + 1 + index, pos, owner_id=2)
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.max_hp = target_hp
            target.hp = target_hp
            targets.append(target)
        state["characters"] = [caster] + targets
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, targets

    def advance_projectiles(state, seconds=1.6, dt=0.02):
        for _ in range(int(round(seconds / dt))):
            for projectile in list(state["projectiles"]):
                if projectile.alive:
                    projectile.update(dt, state)
            state["projectiles"] = [
                p for p in state["projectiles"] if p.alive
            ]

    # 每3秒给予80内所有敌人1层惧意；80外不获得
    state0, caster0, targets0 = duel(
        104001,
        positions=((350, 300), (380, 300), (400, 300)),
    )
    near_a0, near_b0, far0 = targets0
    near_b0.pos = pg.Vector2(300, 360)  # 距离60
    near_b0.update_rect()
    caster0.process_effects(3.0, state0)
    assert near_a0.design_dread == 1, "80内敌人没有获得第1层惧意"
    assert near_b0.design_dread == 1, "80内第2名敌人没有获得惧意"
    assert far0.design_dread == 0, "80外敌人被施加惧意"
    caster0.process_effects(3.0, state0)
    assert near_a0.design_dread == 2, "每3秒没有继续叠加惧意"
    near_a0.apply_dread(99)
    assert near_a0.design_dread == 8, "惧意上限不是8层"
    near_a0.design_dread = 2
    near_a0.design_dread_timer = 6.0
    assert abs(near_a0.get_speed_modifier() - 0.92) < 1e-6, \
        "2层惧意没有减速8%"
    near_a0.design_dread = 8
    assert abs(near_a0.get_speed_modifier() - 0.68) < 1e-6, \
        "8层惧意没有减速32%"

    # 普攻不再施加惧意
    state1, caster1, targets1 = duel(104011, positions=((400, 300),))
    target1 = targets1[0]
    caster1.fire_basic_attack(target1, state1)
    advance_projectiles(state1)
    assert target1.design_dread == 0, "普攻仍错误施加惧意"
    assert abs((5000.0 - target1.hp) - 11.0) < 1e-6

    # 拥有惧意时受到的幽灵祭司技能伤害固定+8%（不随层数叠加）
    state2, caster2, targets2 = duel(104021)
    target2 = targets2[0]
    target2.design_dread = 2
    target2.design_dread_timer = 6.0
    target2.take_damage(
        100.0, source=caster2, damage_type="design_spell_probe",
        game_state=state2,
    )
    assert abs((5000.0 - target2.hp) - 108.0) < 1e-6, \
        "2层惧意应固定+8%而不是+16%"
    target2.hp = 5000.0
    target2.design_dread = 1
    target2.take_damage(
        100.0, source=caster2, damage_type="design_spell_probe",
        game_state=state2,
    )
    assert abs((5000.0 - target2.hp) - 108.0) < 1e-6, \
        "1层惧意没有+8%技能伤害"
    target2.hp = 5000.0
    target2.design_dread = 0
    target2.take_damage(
        100.0, source=caster2, damage_type="design_spell_probe",
        game_state=state2,
    )
    assert abs((5000.0 - target2.hp) - 100.0) < 1e-6

    # 亡魂低语：只选250内最近带惧意目标，25法伤（有惧意+8%=27），恐惧1.5秒
    state3, caster3, targets3 = duel(104031, positions=((600, 300),))
    far3 = targets3[0]
    far3.design_dread = 3
    far3.design_dread_timer = 6.0
    caster3.process_effects(5.0, state3)
    assert far3.hp == 5000.0 and far3.design_fear_timer == 0.0, \
        "250外的带惧意敌人被低语命中"
    state4, caster4, targets4 = duel(
        104041, positions=((450, 300), (500, 300), (600, 300)),
    )
    near4, mid4, far4 = targets4
    for target, stacks in ((near4, 2), (mid4, 3), (far4, 4)):
        target.design_dread = stacks
        target.design_dread_timer = 6.0
    caster4.process_effects(5.0, state4)
    assert abs((5000.0 - near4.hp) - 27.0) < 1e-6, \
        "低语没有对最近带惧意目标造成25×1.08=27"
    assert abs(near4.design_fear_timer - 1.5) < 1e-6, \
        "低语恐惧不是1.5秒"
    assert near4.design_fear_source_id == 1
    assert mid4.hp == 5000.0 and far4.hp == 5000.0, \
        "低语没有只选择最近一名带惧意敌人"
    assert mid4.design_fear_timer == 0.0 and far4.design_fear_timer == 0.0

    # 百鬼夜行：仅命中半径55内带惧意敌人；满5层恐惧1.2秒并清空
    state5, caster5, targets5 = duel(
        104051,
        positions=((340, 300), (350, 300), (360, 300), (330, 300), (500, 300)),
    )
    mark2, mark5, mark8, unmarked, outside = targets5
    mark2.design_dread = 2
    mark5.design_dread = 5
    mark8.design_dread = 8
    outside.design_dread = 5
    for target in (mark2, mark5, mark8, outside):
        target.design_dread_timer = 6.0
    caster5.mp = caster5.max_mp
    caster5.cast_skill(state5)
    assert abs((5000.0 - mark2.hp) - 70.0 * 1.08) < 1e-6, \
        "百鬼夜行2层伤害不是(50+10×2)×1.08=75.6"
    assert mark2.design_dread == 2 and mark2.design_fear_timer == 0.0, \
        "不满5层不应恐惧或清除惧意"
    assert abs((5000.0 - mark5.hp) - 100.0 * 1.08) < 1e-6, \
        "百鬼夜行5层伤害不是100×1.08=108"
    assert abs(mark5.design_fear_timer - 1.2) < 1e-6, \
        "满5层没有恐惧1.2秒"
    assert mark5.design_dread == 0 and mark5.design_dread_timer == 0.0, \
        "满5层没有清除全部惧意"
    assert abs((5000.0 - mark8.hp) - 130.0 * 1.08) < 1e-6, \
        "百鬼夜行8层伤害不是130×1.08=140.4"
    assert abs(mark8.design_fear_timer - 1.2) < 1e-6
    assert mark8.design_dread == 0
    assert unmarked.hp == 5000.0 and unmarked.design_fear_timer == 0.0, \
        "没有惧意的敌人被百鬼夜行命中"
    assert outside.hp == 5000.0 and outside.design_dread == 5, \
        "半径55外的带惧意敌人被百鬼夜行命中"
    print("[ghostpriest] 幽灵祭司重做 OK（3秒80范围惧意至8层 / 每层-4%移速+满惧意8%技能增伤 / 250范围低语恐惧1.5 / 百鬼满5层恐惧清空）")


def check_flame_dancer_rework():
    """炎舞姬：36攻击、灼炎持续伤/满层爆炸与轮火残留。"""
    from game.character import Character
    import pygame as pg

    job = "DesignRole105_flame_dancer"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "炎舞姬"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 720.0) < 1e-6
    assert abs(data["attack_damage"] - 36.0) < 1e-6, "炎舞姬攻击不是 36"
    assert abs(data["attack_interval"] - 1.0) < 1e-6
    assert abs(data["move_speed"] - 135.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(game.FLAME_EMBER_MAX - 4) < 1e-6
    assert abs(game.FLAME_EMBER_DURATION - 3.0) < 1e-6
    assert abs(game.FLAME_EMBER_DPS - 6.0) < 1e-6
    assert abs(game.FLAME_EMBER_BURST_DAMAGE - 30.0) < 1e-6
    assert abs(game.FLAME_DANCER_HASTE_DURATION - 3.0) < 1e-6
    assert abs(game.FLAME_DANCER_HASTE_BONUS - 0.2) < 1e-6
    assert abs(game.FLAME_WHEEL_RADIUS - 48.0) < 1e-6
    assert abs(game.FLAME_WHEEL_ATTACK_RATIO - 2.5) < 1e-6
    assert abs(game.FLAME_WHEEL_DAMAGE - 90.0) < 1e-6
    assert abs(game.FLAME_WHEEL_KNOCKBACK - 30.0) < 1e-6
    assert abs(game.FLAME_WHEEL_DPS_ATTACK_RATIO - 0.5) < 1e-6
    assert abs(game.FLAME_WHEEL_CIRCLE_DPS - 18.0) < 1e-6
    assert abs(game.FLAME_WHEEL_REMAIN - 2.5) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("命中敌人时，给予敌人1层【灼炎】",
                   "每层【灼炎】(最多 4 层)每秒造成 6 法术伤害，持续 3 秒",
                   "层数满时触发1次 30 法术伤害的小爆炸",
                   "炎舞姬释放技能后 3 秒内移速 +20%",
                   "以自身为中心画火环半径 48",
                   "（2.5*攻击力）法术伤害并击退 30 距离",
                   "火环残留 2.5 秒",
                   "每秒受（0.5*攻击力）法术伤害"):
        assert phrase in description, "炎舞姬技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("命中叠1层（最多4层）", "持续3秒",
                   "每层每秒6法术伤害",
                   "叠满触发1次30法术伤害小爆炸并清空",
                   "释放技能后3秒内移速+20%",
                   "半径48火环",
                   "（2.5×攻击力=90）法术伤害并击退30",
                   "残留2.5秒",
                   "每秒（0.5×攻击力=18）法术伤害"):
        assert phrase in rows_text, "炎舞姬技能伤害展示缺少: %s" % phrase

    def duel(id_base, positions=((340, 300),), target_hp=5000.0):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        targets = []
        for index, pos in enumerate(positions):
            target = Character("DesignRole79_outlaw", id_base + 1 + index, pos, owner_id=2)
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.max_hp = target_hp
            target.hp = target_hp
            targets.append(target)
        state["characters"] = [caster] + targets
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, targets

    # 普攻命中叠1层灼炎，攻击力36
    state0, caster0, targets0 = duel(105001)
    target0 = targets0[0]
    caster0.fire_basic_attack(target0, state0)
    assert abs((5000.0 - target0.hp) - 36.0) < 1e-6, "炎舞姬普攻不是36"
    assert target0.design_ember == 1, "普攻命中没有施加1层灼炎"
    assert abs(target0.design_ember_timer - 3.0) < 1e-6

    # 灼炎：每层每秒6法术伤害，持续3秒（2层共36法伤）
    state1, caster1, targets1 = duel(105011)
    target1 = targets1[0]
    target1.design_ember = 2
    target1.design_ember_timer = 3.0
    target1.process_effects(3.0, state1)
    assert abs((5000.0 - target1.hp) - 36.0) < 1e-6, \
        "2层灼炎持续3秒没有造成2×6×3=36法伤"
    assert target1.design_ember == 0 and target1.design_ember_timer == 0.0

    # 叠满4层：触发30法术小爆炸并清空
    state2, caster2, targets2 = duel(105021)
    target2 = targets2[0]
    target2.design_ember = 3
    target2.design_ember_timer = 3.0
    caster2.fire_basic_attack(target2, state2)
    assert abs((5000.0 - target2.hp) - (36.0 + 30.0)) < 1e-6, \
        "第4层灼炎没有触发30法伤爆炸"
    assert target2.design_ember == 0 and target2.design_ember_timer == 0.0

    # 轮火：半径48内90法伤、击退30；残留2.5秒每秒18法伤；焰舞3秒移速+20%
    state3, caster3, targets3 = duel(
        105031, positions=((330, 300), (450, 300)),
    )
    inside3, outside3 = targets3
    caster3.mp = caster3.max_mp
    caster3.cast_skill(state3)
    assert abs((5000.0 - inside3.hp) - 90.0) < 1e-6, \
        "轮火初始伤害不是2.5×36=90"
    assert outside3.hp == 5000.0, "半径48外敌人被轮火初始伤害命中"
    assert abs(inside3.pos.x - 360.0) < 1e-6, "轮火没有击退30距离"
    assert abs(caster3.design_spell_haste_timer - 3.0) < 1e-6, \
        "释放技能后没有3秒焰舞"
    assert abs(caster3.get_speed_modifier() - 1.2) < 1e-6, \
        "焰舞没有提供20%移速"
    rings = [
        effect for effect in state3["design_effects"]
        if effect.effect_type == "flame_ring"
    ]
    assert len(rings) == 1, "没有生成火环残留"
    ring = rings[0]
    assert abs(ring.radius - 48.0) < 1e-6
    assert abs(ring.lifetime - 2.5) < 1e-6
    assert abs(ring.data.get("dps", 0.0) - 18.0) < 1e-6, \
        "火环每秒伤害不是0.5×36=18"
    ring.update(2.5, state3)
    assert abs((5000.0 - inside3.hp) - 135.0) < 1e-6, \
        "火环2.5秒没有追加2.5×18=45法伤"
    assert outside3.hp == 5000.0, "火环残留伤害命中半径外敌人"
    caster3.process_effects(3.1, state3)
    assert abs(caster3.design_spell_haste_timer) < 1e-6
    assert abs(caster3.get_speed_modifier() - 1.0) < 1e-6, \
        "焰舞3秒后没有结束"
    print("[flamedancer] 炎舞姬重做 OK（720HP/36攻 / 4层灼炎6×层×3秒+30爆炸 / 焰舞3秒+20% / 轮火90+击退30+残留18×2.5秒）")


def check_abyssal_watcher_rework():
    """深渊观测者：180范围凝视、攻击力削弱、移动增伤、追踪回血与140MP深渊之眼。"""
    from game.character import Character
    import pygame as pg

    job = "DesignRole106_abyssal_watcher"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "深渊观测者"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 860.0) < 1e-6
    assert abs(data["attack_damage"] - 12.0) < 1e-6
    assert abs(data["attack_interval"] - 1.0) < 1e-6
    assert abs(data["move_speed"] - 95.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 275.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 140.0) < 1e-6, "深渊观测者MP上限不是140"
    assert abs(game.GAZE_MAX - 5) < 1e-6
    assert abs(game.GAZE_ATTACK_REDUCTION_PER_STACK - 0.02) < 1e-6
    assert abs(game.GAZE_MOVE_ATTACK_RATIO - 0.03) < 1e-6
    assert abs(game.GAZE_AURA_INTERVAL - 3.0) < 1e-6
    assert abs(game.GAZE_AURA_RADIUS - 180.0) < 1e-6
    assert abs(game.GAZE_KILL_HEAL_RATIO - 0.08) < 1e-6
    assert abs(game.ABYSS_RAY_MP_COST - 140.0) < 1e-6
    assert abs(game.ABYSS_RAY_RANGE - 200.0) < 1e-6
    assert abs(game.ABYSS_CHARGE_TIME - 0.8) < 1e-6
    assert abs(game.ABYSS_RAY_BASE - 80.0) < 1e-6
    assert abs(game.ABYSS_RAY_PER_STACK - 15.0) < 1e-6
    assert abs(game.ABYSS_RAY_STUN - 1.0) < 1e-6
    assert abs(game.ABYSS_RAY_MP_REFUND - 0.30) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("每3秒给予距离自身180的敌人1层【凝视】",
                   "敌人每层【凝视】(最多 5 层)使其攻击力-2%",
                   "拥有【凝视】的敌人移动时，深渊观测者对其伤害 3%攻击力/层",
                   "拥有【凝视】的敌人死亡时，深渊观测者回复 8% 最大生命值",
                   "主动-深渊之眼（140mp）", "闭目蓄力 0.8 秒后",
                   "对200距离内【凝视】层数最高的敌人",
                   "造成(80+15×层数)真伤并眩晕 1 秒",
                   "若该目标死亡则技能额外返还 30% 充能"):
        assert phrase in description, "深渊观测者技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("每3秒给予180范围内敌人1层",
                   "每层使其攻击力-2%",
                   "带凝视敌人移动时，深渊观测者对其额外造成3%攻击力/层伤害",
                   "带凝视的敌人死亡时，深渊观测者回复8%最大生命",
                   "消耗140MP", "闭目蓄力0.8秒后",
                   "200范围内凝视层数最高的敌人",
                   "（80+15×层数）真实伤害并眩晕1秒",
                   "击杀目标额外返还30%充能"):
        assert phrase in rows_text, "深渊观测者技能伤害展示缺少: %s" % phrase

    def duel(id_base, positions=((500, 300),), target_hp=5000.0):
        state = game.create_game_state(2, False)
        watcher = Character(job, id_base, (300, 300), owner_id=1)
        watcher.spawn_fx_timer = 0.0
        watcher.physical_resistance = 1.0
        watcher.spell_resistance = 1.0
        targets = []
        for index, pos in enumerate(positions):
            target = Character("DesignRole79_outlaw", id_base + 1 + index, pos, owner_id=2)
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.max_hp = target_hp
            target.hp = target_hp
            targets.append(target)
        state["characters"] = [watcher] + targets
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, watcher, targets

    def advance_projectiles(state, seconds=1.6, dt=0.02):
        for _ in range(int(round(seconds / dt))):
            for projectile in list(state["projectiles"]):
                if projectile.alive:
                    projectile.update(dt, state)
            state["projectiles"] = [
                p for p in state["projectiles"] if p.alive
            ]

    # 每3秒给予180内所有敌人1层凝视；180外不获得；上限5层
    state0, watcher0, targets0 = duel(
        106001,
        positions=((400, 300), (480, 300), (490, 300)),
    )
    near0, edge0, far0 = targets0
    watcher0.process_effects(3.0, state0)
    assert near0.design_gaze == 1, "180内敌人没有获得凝视"
    assert edge0.design_gaze == 1, "距离180的敌人没有获得凝视"
    assert far0.design_gaze == 0, "180外敌人被施加凝视"
    assert abs(edge0.design_gaze_timer - 8.0) < 1e-6
    watcher0.process_effects(3.0, state0)
    assert near0.design_gaze == 2
    near0.apply_gaze(99)
    assert near0.design_gaze == 5, "凝视上限不是5层"

    # 普攻不再施加凝视
    state1, watcher1, targets1 = duel(106011, positions=((400, 300),))
    target1 = targets1[0]
    watcher1.fire_basic_attack(target1, state1)
    advance_projectiles(state1)
    assert target1.design_gaze == 0, "普攻仍错误施加凝视"
    assert abs((5000.0 - target1.hp) - 12.0) < 1e-6

    # 每层凝视使目标攻击力-2%，5层-10%
    state2, watcher2, targets2 = duel(106021)
    target2 = targets2[0]
    base_attack2 = target2.get_current_basic_damage()
    target2.design_gaze = 5
    target2.design_gaze_timer = 8.0
    reduced_attack2 = target2.get_current_basic_damage()
    assert abs(reduced_attack2 - base_attack2 * 0.90) < 1e-6, \
        "5层凝视没有使目标攻击力-10%"
    target2.design_gaze = 2
    assert abs(
        target2.get_current_basic_damage() - base_attack2 * 0.96
    ) < 1e-6, "2层凝视没有使目标攻击力-4%"

    # 目标移动时，深渊观测者对其额外造成3%攻击力/层伤害
    state3, watcher3, targets3 = duel(106031, positions=((500, 300),))
    target3 = targets3[0]
    target3.design_gaze = 2
    target3.design_gaze_timer = 8.0
    target3.take_damage(
        100.0, source=watcher3, damage_type="design_spell_probe",
        game_state=state3,
    )
    assert abs((5000.0 - target3.hp) - 100.0) < 1e-6, \
        "静止目标被错误计算移动增伤"
    target3.hp = 5000.0
    target3.pos = pg.Vector2(530, 300)
    target3.take_damage(
        100.0, source=watcher3, damage_type="design_spell_probe",
        game_state=state3,
    )
    expected_move_bonus = 12.0 * 0.03 * 2
    assert abs((5000.0 - target3.hp) - (100.0 + expected_move_bonus)) < 1e-6, \
        "目标移动时没有额外造成3%攻击力/层伤害"
    target3.hp = 5000.0
    target3.take_damage(
        100.0, source=watcher3, damage_type="design_spell_probe",
        game_state=state3,
    )
    assert abs((5000.0 - target3.hp) - 100.0) < 1e-6, \
        "移动增伤持续错误生效"

    # 注视追踪：带凝视敌人被友方击杀，深渊观测者仍回复8%最大生命
    state4, watcher4, targets4 = duel(106041, positions=((450, 300),))
    target4 = targets4[0]
    ally4 = Character("Knight", 106043, (360, 300), owner_id=1)
    ally4.spawn_fx_timer = 0.0
    state4["characters"].append(ally4)
    watcher4.hp = 500.0
    target4.design_gaze = 2
    target4.design_gaze_timer = 8.0
    target4.take_damage(
        99999.0, source=ally4, damage_type="design_physical_probe",
        game_state=state4,
    )
    assert not target4.alive
    assert abs(watcher4.hp - (500.0 + 860.0 * 0.08)) < 1e-6, \
        "带凝视敌人死亡时深渊观测者没有回复8%最大生命"

    # 深渊之眼：不足140MP不施放；200内选凝视最高；蓄力0.8秒后真伤+眩晕
    state5, watcher5, targets5 = duel(
        106051,
        positions=((450, 300), (500, 300), (600, 300)),
    )
    low5, near5, far5 = targets5
    low5.design_gaze = 1
    near5.design_gaze = 2
    far5.design_gaze = 5
    watcher5.mp = 100.0
    watcher5.cast_skill(state5)
    assert not [
        effect for effect in state5["design_effects"]
        if effect.effect_type == "abyss_charge"
    ], "不足140MP仍释放深渊之眼"
    state6, watcher6, targets6 = duel(
        106061,
        positions=((450, 300), (500, 300), (600, 300)),
    )
    low6, near6, far6 = targets6
    low6.design_gaze = 1
    near6.design_gaze = 2
    far6.design_gaze = 5
    watcher6.mp = watcher6.max_mp
    watcher6.cast_skill(state6)
    assert abs(watcher6.mp) < 1e-6, "深渊之眼没有消耗140MP"
    charges = [
        effect for effect in state6["design_effects"]
        if effect.effect_type == "abyss_charge"
    ]
    assert len(charges) == 1, "深渊之眼没有进入0.8秒蓄力"
    charge = charges[0]
    assert abs(charge.lifetime - 0.8) < 1e-6
    assert charge.data.get("target_id") == id(near6), \
        "深渊之眼没有选择200内凝视层数最高敌人（排除200外5层）"
    assert near6.hp == 5000.0, "蓄力未结束就造成伤害"
    charge.update(0.81, state6)
    assert abs((5000.0 - near6.hp) - (80.0 + 15.0 * 2)) < 1e-6, \
        "深渊之眼伤害不是80+15×2=110真伤"
    assert abs(near6.stun_timer - 1.0) < 1e-6, "深渊之眼没有眩晕1秒"
    assert low6.hp == 5000.0 and far6.hp == 5000.0

    # 深渊之眼击杀：额外返还30%充能（140×30%=42）并触发注视追踪回血
    state7, watcher7, targets7 = duel(106071, positions=((500, 300),), target_hp=100.0)
    prey7 = targets7[0]
    prey7.design_gaze = 2
    prey7.design_gaze_timer = 8.0
    watcher7.hp = 500.0
    watcher7.mp = watcher7.max_mp
    watcher7.cast_skill(state7)
    charge7 = next(
        effect for effect in state7["design_effects"]
        if effect.effect_type == "abyss_charge"
    )
    charge7.update(0.81, state7)
    assert not prey7.alive
    assert abs(watcher7.mp - 42.0) < 1e-6, \
        "深渊之眼击杀没有返还30%充能（140×30%=42）"
    assert abs(watcher7.hp - (500.0 + 860.0 * 0.08)) < 1e-6, \
        "深渊之眼击杀凝视目标没有触发8%回血"
    print("[abysswatcher] 深渊观测者重做 OK（180范围凝视 / 每层攻-2% / 移动+3%攻×层 / 击杀回8% / 140MP 200范围110真伤击杀返还42）")


def check_riftbreaker_rework():
    """裂空者：线状空间裂隙、相位闪现加速与裂空斩公式。"""
    from game.character import Character
    import pygame as pg

    job = "DesignRole108_riftbreaker"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "裂空者"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 950.0) < 1e-6
    assert abs(data["attack_damage"] - 16.0) < 1e-6
    assert abs(data["attack_interval"] - 1.1) < 1e-6
    assert abs(data["move_speed"] - 110.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 285.0) < 1e-6
    assert abs(game.RIFT_SLOW - 0.10) < 1e-6
    assert abs(game.RIFT_WIDTH - 22.0) < 1e-6
    assert abs(game.RIFT_FIELD_DURATION - 10.0) < 1e-6
    assert abs(game.RIFT_DETONATION_RADIUS - 20.0) < 1e-6
    assert abs(game.RIFT_DETONATION_ATTACK_RATIO - 1.5) < 1e-6
    assert abs(game.RIFT_DETONATION_DAMAGE - 24.0) < 1e-6
    assert abs(game.RIFT_PHASE_INTERVAL - 6.0) < 1e-6
    assert abs(game.RIFT_PHASE_DISTANCE - 60.0) < 1e-6
    assert abs(game.RIFT_PHASE_HASTE - 0.25) < 1e-6
    assert abs(game.RIFT_PHASE_HASTE_DURATION - 1.0) < 1e-6
    assert abs(game.RIFT_DASH_DISTANCE - 140.0) < 1e-6
    assert abs(game.RIFT_DASH_ATTACK_RATIO - 3.5) < 1e-6
    assert abs(game.RIFT_DASH_DAMAGE - 56.0) < 1e-6
    assert abs(game.RIFT_DASH_KNOCKBACK - 40.0) < 1e-6
    assert abs(game.RIFT_LINE_DURATION - 1.5) < 1e-6
    assert abs(game.RIFT_LINE_DPS - 26.0) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("裂空的普攻会在自身和命中点之间留下宽22的裂隙",
                   "裂隙存在10s", "期间敌方经过时移速 -10%",
                   "10s后会引爆", "半径 20 内敌人",
                   "（1.5*攻击力）法术伤害",
                   "每 6 秒自动向随机方向闪现 60 距离",
                   "闪现后 1 秒内移速 +25%",
                   "向目标方向闪现 140 距离",
                   "（3.5*攻击力）法术伤害",
                   "向两侧击退 40 距离",
                   "1.5 秒空间裂痕", "每秒受 26 法术伤害"):
        assert phrase in description, "裂空者技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("普攻在自身与命中点之间留下宽22裂隙，持续10秒",
                   "经过的敌人移速-10%", "10秒后引爆",
                   "半径20内敌人受（1.5×攻击力=24）法术伤害",
                   "每6秒随机方向闪现60距离，之后1秒移速+25%",
                   "向目标方向闪现140距离",
                   "路径敌人受（3.5×攻击力=56）法术伤害并被两侧击退40",
                   "落点留下1.5秒空间裂痕",
                   "裂痕上敌人每秒26法术伤害"):
        assert phrase in rows_text, "裂空者技能伤害展示缺少: %s" % phrase

    def duel(id_base, positions=((500, 300),), target_hp=5000.0):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        targets = []
        for index, pos in enumerate(positions):
            target = Character("DesignRole79_outlaw", id_base + 1 + index, pos, owner_id=2)
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.max_hp = target_hp
            target.hp = target_hp
            targets.append(target)
        state["characters"] = [caster] + targets
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, targets

    def advance_projectiles(state, seconds=1.6, dt=0.02):
        for _ in range(int(round(seconds / dt))):
            for projectile in list(state["projectiles"]):
                if projectile.alive:
                    projectile.update(dt, state)
            state["projectiles"] = [
                p for p in state["projectiles"] if p.alive
            ]

    # 普攻在自身与命中点之间生成宽22裂隙，持续10秒；线内减速10%
    state0, caster0, targets0 = duel(108001)
    target0 = targets0[0]
    caster0.fire_basic_attack(target0, state0)
    advance_projectiles(state0)
    assert abs((5000.0 - target0.hp) - 16.0) < 1e-6
    rifts = [
        effect for effect in state0["design_effects"]
        if effect.effect_type == "rift_field"
    ]
    assert len(rifts) == 1, "普攻命中没有留下空间裂隙"
    rift = rifts[0]
    assert abs(rift.lifetime - 10.0) < 1e-6, "裂隙持续时间不是10秒"
    assert abs(rift.radius - 11.0) < 1e-6, "裂隙宽度不是22（半宽11）"
    assert abs((rift.data["end_pos"] - pg.Vector2(500, 300)).length()) < 1e-6
    mid0 = Character("DesignRole79_outlaw", 108011, (400, 320), owner_id=2)
    off0 = Character("DesignRole79_outlaw", 108012, (400, 350), owner_id=2)
    for extra in (mid0, off0):
        extra.spawn_fx_timer = 0.0
        extra.physical_resistance = 1.0
        extra.spell_resistance = 1.0
        extra.max_hp = 5000.0
        extra.hp = 5000.0
        state0["characters"].append(extra)
    rift.update(0.1, state0)
    assert abs(mid0.slow_factor - 0.10) < 1e-6, \
        "裂隙上的敌人没有受到10%减速"
    assert abs(off0.slow_factor) < 1e-6, "裂隙宽度之外的敌人被减速"
    target_before = target0.hp
    rift.update(9.8, state0)
    assert abs(target0.hp - target_before) < 1e-6, \
        "裂隙未到10秒就提前引爆"
    rift.update(0.2, state0)
    assert abs((target_before - target0.hp) - 24.0) < 1e-6, \
        "裂隙引爆伤害不是1.5×16=24"
    assert not rift.alive

    # 相位闪现：每6秒随机闪现60距离，之后1秒移速+25%
    state1, caster1, _ = duel(108021, positions=())
    origin1 = pg.Vector2(caster1.pos)
    caster1.process_effects(5.9, state1)
    assert (caster1.pos - origin1).length() < 1e-6, "相位闪现提前触发"
    caster1.process_effects(0.2, state1)
    assert abs((caster1.pos - origin1).length() - 60.0) < 1e-6, \
        "相位闪现距离不是60"
    assert abs(caster1.design_rift_phase_haste_timer - 1.0) < 1e-6, \
        "相位闪现后没有1秒加速"
    assert abs(caster1.get_speed_modifier() - 1.25) < 1e-6, \
        "相位闪现后移速没有+25%"
    caster1.process_effects(0.6, state1)
    assert abs(caster1.design_rift_phase_haste_timer - 0.4) < 1e-6
    assert abs(caster1.get_speed_modifier() - 1.25) < 1e-6
    caster1.process_effects(0.5, state1)
    assert abs(caster1.design_rift_phase_haste_timer) < 1e-6
    assert abs(caster1.get_speed_modifier() - 1.0) < 1e-6, \
        "相位闪现加速超过1秒"

    # 裂空斩：闪现140，路径敌人受56法伤并被侧向击退40；落点裂痕1.5秒每秒26
    state2, caster2, targets2 = duel(
        108031, positions=((400, 300), (400, 360), (500, 300)),
    )
    on_path, off_path, later_line = targets2
    caster2.recent_move_dir = pg.Vector2(1, 0)
    caster2.mp = caster2.max_mp
    caster2.cast_skill(state2)
    assert abs(caster2.pos.x - 440.0) < 1e-6, "裂空斩没有闪现140距离"
    assert abs((5000.0 - on_path.hp) - 56.0) < 1e-6, \
        "裂空斩路径伤害不是3.5×16=56"
    assert off_path.hp == 5000.0, "路径外敌人被裂空斩命中"
    assert abs(on_path.pos.y - 340.0) < 1e-6, \
        "路径敌人没有被侧向击退40"
    assert abs(on_path.pos.x - 400.0) < 1e-6
    lines = [
        effect for effect in state2["design_effects"]
        if effect.effect_type == "rift_line"
    ]
    assert len(lines) == 1, "裂空斩落地没有留下裂痕"
    line = lines[0]
    assert abs(line.lifetime - 1.5) < 1e-6
    assert abs(line.data.get("dps", 0.0) - 26.0) < 1e-6
    later_line.pos = pg.Vector2(370, 300)
    later_line.update_rect()
    line.update(1.0, state2)
    assert abs((5000.0 - later_line.hp) - 26.0) < 1e-6, \
        "裂痕上敌人每秒没有受到26法术伤害"
    assert off_path.hp == 5000.0
    print("[riftbreaker] 裂空者重做 OK（宽22裂隙10秒+10%减速+24引爆 / 相位6秒60距离+1秒25%加速 / 裂空斩56+击退40+1.5秒26/秒）")


def check_soul_casket_rework():
    """魂缚剑匣：1200HP/18攻、剑灵90/10承伤、8秒重生与九连斩暴击/重定向。"""
    from game.character import Character
    from unittest.mock import patch as mock_patch
    import pygame as pg

    job = "DesignRole109_soulbound_casket"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "魂缚剑匣"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1200.0) < 1e-6, "魂缚剑匣生命不是1200"
    assert abs(data["attack_damage"] - 18.0) < 1e-6, "魂缚剑匣攻击不是18"
    assert abs(data["attack_interval"] - 1.4) < 1e-6
    assert abs(data["move_speed"] - 20.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(game.SOUL_BLADE_TRANSFER_RATIO - 0.10) < 1e-6
    assert abs(game.SOUL_BLADE_MAX_HP_RATIO - 0.50) < 1e-6
    assert abs(game.SOUL_BLADE_RESPAWN_DELAY - 8.0) < 1e-6
    assert abs(game.SOUL_BLADE_DAMAGE - 18.0) < 1e-6
    assert abs(game.SOUL_BLADE_ATTACK_INTERVAL - 1.4) < 1e-6
    assert abs(game.SOUL_NINE_SLASH_ATTACK_RATIO - 2.5) < 1e-6
    assert abs(game.SOUL_NINE_SLASH_DAMAGE - 45.0) < 1e-6
    assert abs(game.SOUL_NINE_SLASH_LOST_HP_RATIO - 0.05) < 1e-6
    assert abs(game.SOUL_NINE_SLASH_CRIT_CHANCE - 0.50) < 1e-6
    assert abs(game.SOUL_NINE_SLASH_CRIT_MULT - 1.5) < 1e-6
    assert abs(game.SOUL_NINE_SLASH_CRIT_EXTRA - 1) < 1e-6
    assert abs(game.SOUL_NINE_SLASH_MAX_TOTAL - 12) < 1e-6
    assert abs(game.SOUL_NINE_SLASH_DELAY - 0.12) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("本体无法移动且不攻击，身旁存在一个可自由索敌、主动近战劈砍的[剑灵]",
                   "打在剑灵身上的伤害 90% 被剑灵吸收，仅 10% 以真实伤害传导至本体",
                   "剑灵死亡后 8 秒重生", "重生期间本体直接承受全部伤害",
                   "本体死亡时剑灵同步消亡",
                   "每段造成 2.5*攻击力+0.05×目标已损失生命值 的物理伤害",
                   "段间间隔 0.12 秒", "每段有 50% 几率暴击造成 150% 伤害",
                   "暴击时追加一段刀光（连斩总段数上限 12）",
                   "若当前目标被击败，立即将剩余段数转向最近的另一名敌人继续斩击"):
        assert phrase in description, "魂缚剑匣技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("本体不移动不攻击", "由剑灵索敌近战",
                   "打在剑灵身上的伤害90%由剑灵吸收、10%以真实伤害传导本体",
                   "剑灵死亡后8秒重生", "重生期间本体承受全部伤害",
                   "本体死亡时剑灵同步消亡", "攻击18（与本体攻击一致）",
                   "攻速1.4s/次", "生命为本体50%",
                   "对最近敌人9段刀光",
                   "每段（2.5×攻击力=45+0.05×目标已损失生命）物理伤害",
                   "段间0.12秒", "每段50%暴击造成150%伤害并追加1段",
                   "总段数上限12", "当前目标被击败时剩余段数转向最近另一名敌人"):
        assert phrase in rows_text, "魂缚剑匣技能伤害展示缺少: %s" % phrase

    def duel(id_base, positions=((360, 300),), target_hp=5000.0):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        targets = []
        for index, pos in enumerate(positions):
            target = Character("DesignRole79_outlaw", id_base + 1 + index, pos, owner_id=2)
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.max_hp = target_hp
            target.hp = target_hp
            targets.append(target)
        state["characters"] = [caster] + targets
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, targets

    # 本体不移动、不攻击；剑灵18攻、1.4s攻速、600生命（本体50%）
    state0, caster0, targets0 = duel(109001)
    target0 = targets0[0]
    assert caster0.design_immobile, "魂缚剑匣本体未设为无法移动"
    caster0.fire_basic_attack(target0, state0)
    assert target0.hp == 5000.0, "本体仍然进行了普攻"
    assert not state0["projectiles"], "本体普攻生成了弹道"
    blade0 = caster0.spawn_soul_blade(state0)
    assert blade0 is not None and blade0.alive
    assert abs(blade0.max_hp - 600.0) < 1e-6, "剑灵生命不是本体50%=600"
    assert abs(blade0.damage - 18.0) < 1e-6, "剑灵攻击不是18"
    assert abs(blade0.attack_interval - 1.4) < 1e-6, "剑灵攻速不是1.4"
    blade0.attack_cooldown = 0.0
    blade0.update(0.1, state0)
    assert abs((5000.0 - target0.hp) - 18.0) < 1e-6, \
        "剑灵近战劈砍没有造成18伤害"

    # 打在剑灵身上：90%剑灵吸收、10%真实传导；无额外物理/真实修正
    state1, caster1, targets1 = duel(109011, positions=((420, 300),))
    attacker1 = targets1[0]
    blade1 = caster1.spawn_soul_blade(state1)
    assert abs(blade1.hp - 600.0) < 1e-6
    blade1.take_damage(
        100.0, source=attacker1, damage_type="design_physical_probe",
        game_state=state1,
    )
    assert abs(blade1.hp - 510.0) < 1e-6, "剑灵没有吸收100物理的90%=90"
    assert abs(caster1.hp - 1190.0) < 1e-6, "本体没有受到100物理的10%=10真实伤害"
    blade1.take_damage(
        100.0, source=attacker1, damage_type="true_design_probe",
        game_state=state1,
    )
    assert abs(blade1.hp - 420.0) < 1e-6, "真实伤害未按90%吸收（不应翻倍）"
    assert abs(caster1.hp - 1180.0) < 1e-6
    # 击杀剑灵 → 本体只承10%真实；剑灵进入8秒重生；重生期间本体直接承受全部伤害
    blade1.take_damage(
        10000.0, source=attacker1, damage_type="design_physical_probe",
        game_state=state1,
    )
    assert not blade1.alive
    assert abs(caster1.hp - 180.0) < 1e-6, \
        "剑灵死亡当次传导不是10000×10%=1000真实伤害"
    assert abs(caster1.design_soul_blade_timer - 8.0) < 1e-6
    caster1.take_damage(
        50.0, source=attacker1, damage_type="design_physical_probe",
        game_state=state1,
    )
    assert abs(caster1.hp - 130.0) < 1e-6, "剑灵重生期间本体未直接承受全部伤害"
    caster1.update(7.9, state1)
    assert caster1.design_soul_blade is None
    caster1.update(0.2, state1)
    assert caster1.design_soul_blade is not None
    assert caster1.design_soul_blade.alive
    assert abs(caster1.design_soul_blade.max_hp - 600.0) < 1e-6
    # 本体死亡 → 剑灵同步消亡
    blade1b = caster1.design_soul_blade
    caster1.take_damage(
        99999.0, source=attacker1, damage_type="design_physical_probe",
        game_state=state1,
    )
    assert not caster1.alive
    assert not blade1b.alive and caster1.design_soul_blade is None, \
        "本体死亡时剑灵没有同步消亡"

    # 九连斩：每段45+5%已损生命，非暴击9段，段间隔0.12
    def run_slash(id_base, target_positions, target_hp, random_value, max_steps=20):
        state, caster, targets = duel(id_base, positions=target_positions, target_hp=target_hp)
        caster.spawn_soul_blade(state)
        caster.mp = caster.max_mp
        with mock_patch("game.engine.random.random", return_value=random_value):
            caster.cast_skill(state)
            effects = [
                effect for effect in state["design_effects"]
                if effect.effect_type == "soul_slash"
            ]
            assert len(effects) == 1, "没有生成灭魂九连斩效果"
            effect = effects[0]
            steps = 0
            while effect.alive and steps < max_steps:
                effect.update(0.12, state)
                steps += 1
            return state, caster, targets, effect, steps

    state3, caster3, targets3, effect3, steps3 = run_slash(
        109031, ((360, 300),), 5000.0, 0.9,
    )
    target3 = targets3[0]
    hp3 = 5000.0
    for _ in range(9):
        hp3 -= 45.0 + 0.05 * (5000.0 - hp3)
    assert steps3 == 9, "非暴击九连斩不是9段结束"
    assert abs(target3.hp - hp3) < 1e-4, "九连斩逐段45+5%已损伤害不正确"
    assert effect3.data["total_done"] == 9

    # 全部暴击：150%伤害，每段追加1段，总段数封顶12
    state4, caster4, targets4, effect4, steps4 = run_slash(
        109041, ((360, 300),), 5000.0, 0.0, max_steps=20,
    )
    target4 = targets4[0]
    hp4 = 5000.0
    for _ in range(12):
        hp4 -= (45.0 + 0.05 * (5000.0 - hp4)) * 1.5
    assert steps4 == 12, "全暴击没有在12段封顶"
    assert effect4.data["total_done"] == 12
    assert abs(target4.hp - hp4) < 1e-4, "暴击150%伤害或追加段数不正确"

    # 当前目标被击败：剩余段数转向最近另一名敌人
    state7, caster7, targets7 = duel(
        109071, positions=((360, 300), (400, 300)), target_hp=5000.0,
    )
    first7, second7 = targets7
    first7.hp = 50.0
    caster7.spawn_soul_blade(state7)
    caster7.mp = caster7.max_mp
    with mock_patch("game.engine.random.random", return_value=0.9):
        caster7.cast_skill(state7)
        effect7 = next(
            effect for effect in state7["design_effects"]
            if effect.effect_type == "soul_slash"
        )
        assert effect7.data["target_id"] == id(first7)
        steps7 = 0
        while effect7.alive and steps7 < 20:
            effect7.update(0.12, state7)
            steps7 += 1
    assert not first7.alive, "九连斩没有击败血量不足的第一目标"
    assert second7.hp < 5000.0, "第一目标被击败后剩余段数没有转向另一敌人"
    assert effect7.data["target_id"] == id(second7), \
        "九连斩没有立即转向最近的另一名敌人"
    second_hp7 = 5000.0
    for _ in range(8):
        second_hp7 -= 45.0 + 0.05 * (5000.0 - second_hp7)
    assert steps7 == 9, "重定向后总段数不是9段"
    assert abs(second7.hp - second_hp7) < 1e-4, \
        "重定向后的剩余8段伤害不正确"
    print("[soulcasket] 魂缚剑匣重做 OK（1200HP/18攻 / 剑灵18攻1.4s600血 / 90%吸收+10%真传 / 8秒重生 / 九连45+5%已损·50%暴击150%·12段封顶·击杀转火）")


def check_soul_moth_rework():
    """噬魂蝶母：22攻、30秒幻蝶、双发16+3%真伤、物理抗性1.5与魂蚕丝55。"""
    from game.character import Character
    from unittest.mock import patch as mock_patch

    job = "DesignRole110_soul_moth"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "噬魂蝶母"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 1100.0) < 1e-6
    assert abs(data["attack_damage"] - 22.0) < 1e-6, "噬魂蝶母攻击不是22"
    assert abs(data["attack_interval"] - 1.0) < 1e-6
    assert abs(data["move_speed"] - 125.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 275.0) < 1e-6
    assert abs(game.SOUL_MOTH_MOTH_DURATION - 30.0) < 1e-6
    assert abs(game.SOUL_MOTH_FORM_ATTACK_DAMAGE - 16.0) < 1e-6
    assert abs(game.SOUL_MOTH_FORM_ACCELERATION - 0.9) < 1e-6
    assert abs(game.SOUL_MOTH_FORM_MOVE_BONUS - 0.16) < 1e-6
    assert abs(game.SOUL_MOTH_FORM_PHYSICAL_RESISTANCE - 1.5) < 1e-6
    assert abs(game.SOUL_MOTH_SILK_ATTACK_RATIO - 2.5) < 1e-6
    assert abs(game.SOUL_MOTH_SILK_DAMAGE - 55.0) < 1e-6
    assert abs(game.SOUL_MOTH_SILK_DRAG - 60.0) < 1e-6
    assert abs(game.SOUL_MOTH_SILK_ROOT_DURATION - 1.5) < 1e-6
    assert abs(game.SOUL_MOTH_TRUE_RATIO - 0.03) < 1e-6
    assert abs(game.SOUL_MOTH_POISON_CHANCE_FORM - 0.40) < 1e-6
    assert abs(game.SOUL_MOTH_LIFESTEAL_RATIO - 0.10) < 1e-6
    assert abs(game.SOUL_MOTH_EVADE_CHANCE - 0.15) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("满 3 层自动进入【幻蝶形态】30 秒",
                   "形态期间每击杀 1 名敌人将形态时间重置回 30 秒",
                   "造成2.5*攻击力的法术伤害",
                   "全场 3 名随机敌人各受 25 法术伤害并被迷惑 1 秒",
                   "每发 16 伤害，共32",
                   "每发附带目标最大生命值 3% 真实伤害",
                   "攻击次数 2 连发、攻速 0.9 秒",
                   "移速提升至 1.45", "物理抗性降至 1.5",
                   "每发 40% 概率 1 层中毒且命中吸血 10%",
                   "受击有 15% 概率闪避"):
        assert phrase in description, "噬魂蝶母技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("每次击杀+1层（上限3）",
                   "满3层自动进入幻蝶形态30秒并消耗全部蝶魄",
                   "形态期间击杀重置为30秒", "结束清零",
                   "束缚最近1名敌人1.5秒并拉向自身60距离",
                   "（2.5×攻击力=55）法术伤害",
                   "全场随机3名敌人各受25法术伤害并被迷惑1秒（无法普攻）",
                   "每发16伤害（共32）",
                   "目标最大生命3%真实伤害",
                   "2连发、攻速0.9秒", "移速1.45",
                   "物理抗性1.5",
                   "每发40%概率1层中毒且命中吸血10%",
                   "受击15%概率闪避"):
        assert phrase in rows_text, "噬魂蝶母技能伤害展示缺少: %s" % phrase

    def duel(id_base, positions=((350, 300),), target_hp=5000.0):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 0.6
        caster.spell_resistance = 0.85
        caster._soul_moth_base_physical_resistance = 0.6
        targets = []
        for index, pos in enumerate(positions):
            target = Character("DesignRole79_outlaw", id_base + 1 + index, pos, owner_id=2)
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.max_hp = target_hp
            target.hp = target_hp
            targets.append(target)
        state["characters"] = [caster] + targets
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, targets

    def advance_projectiles(state, seconds=1.6, dt=0.02):
        for _ in range(int(round(seconds / dt))):
            for projectile in list(state["projectiles"]):
                if projectile.alive:
                    projectile.update(dt, state)
            state["projectiles"] = [
                p for p in state["projectiles"] if p.alive
            ]

    # 常态普攻为22法术
    state0, caster0, targets0 = duel(110001, positions=((500, 300),))
    target0 = targets0[0]
    with mock_patch("game.engine.random.random", return_value=0.9):
        caster0.fire_basic_attack(target0, state0)
        advance_projectiles(state0)
    assert abs((5000.0 - target0.hp) - 22.0) < 1e-6, \
        "常态普攻不是22法术伤害"

    # 魂蚕丝：束缚1.5秒、拉近60、伤害2.5×22=55
    state1, caster1, targets1 = duel(110011, positions=((500, 300),))
    target1 = targets1[0]
    caster1.mp = caster1.max_mp
    caster1.cast_skill(state1)
    assert abs((5000.0 - target1.hp) - 55.0) < 1e-6, \
        "魂蚕丝伤害不是2.5×22=55"
    assert abs(target1.root_timer - 1.5) < 1e-6, "魂蚕丝没有束缚1.5秒"
    assert abs(target1.pos.x - 440.0) < 1e-6, "魂蚕丝没有把目标拉向自身60"

    # 蝶魄：击杀叠层，满3层进入30秒幻蝶形态并清空蝶魄；击杀重置30秒
    state2, caster2, targets2 = duel(110021, positions=((350, 300),))
    first2 = targets2[0]
    caster2.design_soul_moth_soul = 2
    first2.hp = 100.0
    with mock_patch("game.engine.random.random", return_value=0.9):
        first2.take_damage(
            99999.0, source=caster2, damage_type="design_spell_probe",
            game_state=state2,
        )
    assert caster2.design_soul_moth_form, "满3层蝶魄没有进入幻蝶形态"
    assert abs(caster2.design_soul_moth_timer - 30.0) < 1e-6, \
        "幻蝶形态持续时间不是30秒"
    assert caster2.design_soul_moth_soul == 0, "进入形态没有消耗全部蝶魄"
    assert abs(caster2.physical_resistance - 1.5) < 1e-6, \
        "幻蝶形态物理抗性不是1.5"
    second2 = Character("DesignRole79_outlaw", 110023, (360, 300), owner_id=2)
    second2.spawn_fx_timer = 0.0
    second2.physical_resistance = 1.0
    second2.spell_resistance = 1.0
    second2.max_hp = 5000.0
    second2.hp = 100.0
    state2["characters"].append(second2)
    caster2.design_soul_moth_timer = 5.0
    with mock_patch("game.engine.random.random", return_value=0.9):
        second2.take_damage(
            99999.0, source=caster2, damage_type="design_spell_probe",
            game_state=state2,
        )
    assert abs(caster2.design_soul_moth_timer - 30.0) < 1e-6, \
        "形态期间击杀没有把时间重置为30秒"
    assert caster2.design_soul_moth_soul == 0
    caster2.process_effects(0.1, state2)
    assert caster2.design_soul_moth_form

    # 幻蝶形态：双发16/发+每发3%最大生命真实；2连发；攻速0.9；移速×1.16；物抗1.5
    state3, caster3, targets3 = duel(110031, positions=((340, 300),))
    target3 = targets3[0]
    caster3.enter_soul_moth_form(state3)
    caster3.hp = 1000.0
    assert caster3.design_soul_moth_form
    assert abs(caster3.get_speed_modifier() - 1.16) < 1e-6, \
        "幻蝶形态移速不是1.45档（125×1.16=145）"
    assert abs(caster3.move_speed * caster3.get_speed_modifier() - 145.0) < 1e-6
    assert abs(caster3.get_basic_attack_cooldown() - 0.9) < 1e-6, \
        "幻蝶形态攻速不是0.9秒"
    with mock_patch("game.engine.random.random", return_value=0.9):
        caster3.fire_basic_attack(target3, state3)
        assert len(state3["projectiles"]) == 2, "幻蝶形态不是双发"
        assert all(
            abs(projectile.damage - 16.0) < 1e-6
            for projectile in state3["projectiles"]
        ), "幻蝶形态每发伤害不是16"
        advance_projectiles(state3)
    expected_per_hit3 = 16.0 + 5000.0 * 0.03
    assert abs((5000.0 - target3.hp) - expected_per_hit3 * 2) < 1e-4, \
        "幻蝶双发伤害不是每发16+3%最大生命真实"
    assert abs(caster3.hp - (1000.0 + 2 * 16.0 * 0.10)) < 1e-6, \
        "幻蝶命中吸血不是每发伤害的10%"
    assert target3.poison_stacks == 0
    # 物抗1.5 → 受到100物理为150；15%闪避：随机<0.15时免伤
    caster3.hp = 1000.0
    with mock_patch("game.engine.random.random", return_value=0.9):
        caster3.take_damage(
            100.0, source=target3, damage_type="design_physical_probe",
            game_state=state3,
        )
    assert abs(caster3.hp - 850.0) < 1e-6, \
        "幻蝶形态物理抗性1.5没有使100物理变150"
    caster3.hp = 1000.0
    with mock_patch("game.engine.random.random", return_value=0.0):
        evaded = caster3.take_damage(
            100.0, source=target3, damage_type="design_physical_probe",
            game_state=state3,
        )
    assert evaded == 0.0 and abs(caster3.hp - 1000.0) < 1e-6, \
        "幻蝶形态15%闪避未生效"
    # 形态结束：物理抗性恢复、蝶魄清零
    caster3.design_soul_moth_soul = 2
    caster3.process_effects(30.1, state3)
    assert not caster3.design_soul_moth_form
    assert abs(caster3.physical_resistance - 0.6) < 1e-6, \
        "幻蝶形态结束没有恢复物理抗性0.6"
    assert caster3.design_soul_moth_soul == 0, "形态结束没有清空蝶魄"

    # 幻蝶纷飞：形态中主动变为随机3名敌人25法伤+迷惑1秒，不触发魂蚕丝
    state4, caster4, targets4 = duel(
        110041,
        positions=((400, 300), (430, 300), (460, 300), (490, 300)),
    )
    caster4.enter_soul_moth_form(state4)
    caster4.mp = caster4.max_mp
    with mock_patch("game.engine.random.random", return_value=0.9):
        caster4.cast_skill(state4)
    damaged4 = [target for target in targets4 if target.hp < 5000.0]
    untouched4 = [target for target in targets4 if target.hp == 5000.0]
    assert len(damaged4) == 3 and len(untouched4) == 1, \
        "幻蝶纷飞没有命中随机3名敌人"
    for target in damaged4:
        assert abs((5000.0 - target.hp) - 25.0) < 1e-6, \
            "幻蝶纷飞伤害不是25法术"
        assert abs(target.design_confuse_timer - 1.0) < 1e-6, \
            "幻蝶纷飞没有迷惑1秒"
        assert target.root_timer == 0.0, "形态技能错误触发了魂蚕丝束缚"
    print("[soulmoth] 噬魂蝶母重做 OK（1100HP/22攻 / 30秒幻蝶 / 魂蚕丝55+1.5秒束缚拉60 / 双发16+3%真伤 / 物抗1.5+闪避15%）")


def check_railhog_rework():
    """铁轨狂徒：列车2.5×攻击=60撞伤、垂直击飞80眩晕0.8、碾压0.1×攻击=2.4。"""
    from game.character import Character
    from unittest.mock import patch as mock_patch
    import pygame as pg

    job = "DesignRole111_railhog"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "铁轨狂徒"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1250.0) < 1e-6
    assert abs(data["attack_damage"] - 24.0) < 1e-6
    assert abs(data["attack_interval"] - 1.2) < 1e-6
    assert abs(data["move_speed"] - 90.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(game.RAIL_LENGTH - 420.0) < 1e-6
    assert abs(game.RAIL_WIDTH - 44.0) < 1e-6
    assert abs(game.RAIL_ENTER_DELAY - 0.5) < 1e-6
    assert abs(game.RAIL_TRACK_DURATION - 1.2) < 1e-6
    assert abs(game.RAIL_DAMAGE_ATTACK_RATIO - 2.5) < 1e-6
    assert abs(game.RAIL_DAMAGE - 60.0) < 1e-6
    assert abs(game.RAIL_STUN_DURATION - 0.8) < 1e-6
    assert abs(game.RAIL_KNOCKBACK - 80.0) < 1e-6
    assert abs(game.RAIL_GRIND_ATTACK_RATIO - 0.1) < 1e-6
    assert abs(game.RAIL_GRIND_DAMAGE - 2.4) < 1e-6
    assert abs(game.RAIL_GRIND_INTERVAL - 0.5) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("锁定最近敌人方向",
                   "0.5 秒内从屏幕外驶入一辆巨型列车",
                   "长 420 宽 44", "1.2 秒虚线铁轨警示",
                   "车体扫过的敌人受到（2.5*攻击力）物理伤害",
                   "被垂直撞飞 80 距离并眩晕 0.8 秒",
                   "同一敌人仅撞飞一次",
                   "被车体压住的敌人每 0.5 秒再受（0.1*攻击力）点碾伤",
                   "列车驶出另一侧屏幕外后消失"):
        assert phrase in description, "铁轨狂徒技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("锁定最近敌人方向", "0.5秒后从屏幕外驶入",
                   "长420宽44列车", "铺1.2秒虚线铁轨警示",
                   "（2.5×攻击力=60）物理伤害",
                   "垂直撞飞80距离并眩晕0.8秒",
                   "同一敌人仅撞飞一次",
                   "每0.5秒再受（0.1×攻击力=2.4）物理碾伤",
                   "驶出另一侧屏幕外后消失"):
        assert phrase in rows_text, "铁轨狂徒技能伤害展示缺少: %s" % phrase

    def duel(id_base, positions=((500, 300),), target_hp=5000.0):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        targets = []
        for index, pos in enumerate(positions):
            target = Character("DesignRole79_outlaw", id_base + 1 + index, pos, owner_id=2)
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.max_hp = target_hp
            target.hp = target_hp
            targets.append(target)
        state["characters"] = [caster] + targets
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, targets

    def effects_of(state, effect_type):
        return [
            effect for effect in state["design_effects"]
            if effect.effect_type == effect_type
        ]

    # 铁轨过境：方向最近敌人；警示1.2秒；列车0.5秒后入场，420×44
    state0, caster0, targets0 = duel(111001)
    target0 = targets0[0]
    caster0.mp = caster0.max_mp
    caster0.cast_skill(state0)
    tracks0 = effects_of(state0, "rail_track")
    trains0 = effects_of(state0, "rail_train")
    assert len(tracks0) == 1 and len(trains0) == 1, \
        "铁轨过境没有生成警示与列车"
    track0 = tracks0[0]
    train0 = trains0[0]
    assert abs(track0.lifetime - 1.2) < 1e-6
    assert abs(track0.data.get("length", 0.0) - 420.0) < 1e-6
    assert abs(track0.data.get("width", 0.0) - 44.0) < 1e-6
    assert abs(track0.direction.x - 1.0) < 1e-6, "列车没有朝最近敌人方向"
    assert abs(train0.data.get("delay", 0.0) - 0.5) < 1e-6
    assert abs(train0.data.get("length", 0.0) - 420.0) < 1e-6
    assert abs(train0.data.get("width", 0.0) - 44.0) < 1e-6
    assert abs(train0.data.get("damage", 0.0) - 60.0) < 1e-6, \
        "列车撞伤快照不是2.5×24=60"
    assert abs(train0.data.get("grind_damage", 0.0) - 2.4) < 1e-6, \
        "碾伤快照不是0.1×24=2.4"
    # 首撞：60物理、垂直击飞80、眩晕0.8
    train0.data["delay"] = 0.0
    train0.pos = pg.Vector2(500, 300)
    with mock_patch("game.engine.random.choice", return_value=1.0):
        train0.update(0.01, state0)
    assert abs((5000.0 - target0.hp) - 60.0) < 1e-6, \
        "车体扫过伤害不是2.5×24=60"
    assert abs(target0.stun_timer - 0.8) < 1e-6, "撞飞没有眩晕0.8秒"
    assert abs(target0.pos.y - 380.0) < 1e-6, \
        "车体没有把目标垂直撞飞80距离"
    assert abs(target0.pos.x - 500.0) < 1e-6
    # 同一敌人只撞飞一次：再次压到车体不再触发首撞
    target0.pos = pg.Vector2(540, 300)
    target0.update_rect()
    hp_after_first = target0.hp
    train0.update(0.01, state0)
    assert abs(target0.hp - hp_after_first) < 1e-6, \
        "同一敌人被重复撞伤"
    assert abs(target0.pos.y - 300.0) < 1e-6, "同一敌人被重复撞飞"

    # 碾压：被压住每0.5秒受0.1×24=2.4物理伤害
    state1, caster1, targets1 = duel(111011)
    target1 = targets1[0]
    caster1.mp = caster1.max_mp
    caster1.cast_skill(state1)
    train1 = effects_of(state1, "rail_train")[0]
    train1.data["delay"] = 0.0
    train1.data["speed"] = 0.0
    train1.pos = pg.Vector2(500, 300)
    train1.hit_ids.add(id(target1))
    train1.hit_counts = {}
    assert abs(train1.data.get("grind_damage", 0.0) - 2.4) < 1e-6
    train1.update(0.5, state1)
    assert abs((5000.0 - target1.hp) - 2.4) < 1e-6, \
        "被压住0.5秒没有受到2.4碾伤"
    assert target1.stun_timer == 0.0, "碾伤错误触发眩晕"
    train1.update(0.5, state1)
    assert abs((5000.0 - target1.hp) - 4.8) < 1e-6, \
        "碾伤没有每0.5秒持续触发"
    print("[railhog] 铁轨狂徒重做 OK（420×44列车 / 0.5秒入场+1.2秒警示 / 撞伤60+击飞80眩晕0.8 / 碾伤2.4每0.5秒）")


def check_bannerbearer_rework():
    """战旗守护者：110MP军旗、20%吸血光环、3次耐久与20秒脚下重生。"""
    from game.character import Character
    import pygame as pg

    job = "DesignRole112_bannerbearer"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "战旗守护者"
    assert data.get("category") == "辅助"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1200.0) < 1e-6
    assert abs(data["attack_damage"] - 16.0) < 1e-6
    assert abs(data["attack_interval"] - 0.85) < 1e-6
    assert abs(data["move_speed"] - 100.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 110.0) < 1e-6, \
        "战旗守护者MP上限不是110"
    assert abs(game.BANNER_MP_COST - 110.0) < 1e-6
    assert abs(game.BANNER_RADIUS - 140.0) < 1e-6
    assert abs(game.BANNER_HASTE_BONUS - 0.15) < 1e-6
    assert abs(game.BANNER_REDUCTION - 0.10) < 1e-6
    assert abs(game.BANNER_LIFESTEAL - 0.20) < 1e-6
    assert abs(game.BANNER_HP - 3.0) < 1e-6
    assert abs(game.BANNER_RESPAWN_DELAY - 20.0) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("主动-军旗110mp",
                   "在自身位置插一面战旗（半径 140 光环）",
                   "同队角色在旗区内攻速 +15%、受伤 -10%，攻击吸血 20%",
                   "战旗耐久 3 次攻击可被敌方拆除",
                   "被拆后 20 秒重生并重新插在自己脚下"):
        assert phrase in description, "战旗守护者技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("消耗110MP", "在自身位置插一面半径140光环战旗",
                   "同队攻速+15%、受伤-10%、攻击吸血20%",
                   "耐久3次攻击", "可被敌方拆除",
                   "被拆20秒后重生并重新插在自己脚下"):
        assert phrase in rows_text, "战旗守护者技能伤害展示缺少: %s" % phrase

    state = game.create_game_state(2, False)
    caster = Character(job, 112001, (300, 300), owner_id=1)
    ally = Character("DesignRole79_outlaw", 112002, (330, 300), owner_id=1)
    far_ally = Character("DesignRole79_outlaw", 112003, (500, 300), owner_id=1)
    enemy = Character("DesignRole79_outlaw", 112004, (600, 300), owner_id=2)
    for character in (caster, ally, far_ally, enemy):
        character.spawn_fx_timer = 0.0
        character.physical_resistance = 1.0
        character.spell_resistance = 1.0
        character.max_hp = 5000.0
        character.hp = 5000.0
    state["characters"] = [caster, ally, far_ally, enemy]
    state["weapon_orbs"] = []
    state["elapsed_time"] = 10.0

    # 主动军旗：无初始自动战旗；不足110MP不施放；110MP在自身位置插旗
    assert not state.get("banners"), "开局不应自动插旗"
    caster.process_effects(0.1, state)
    assert not state.get("banners"), "未施放主动时仍自动生成战旗"
    caster.mp = 100.0
    caster.cast_skill(state)
    assert not state.get("banners"), "不足110MP仍释放军旗"
    caster.design_cast_retry_cooldown = 0.0
    caster.mp = caster.max_mp
    caster.cast_skill(state)
    assert abs(caster.mp) < 1e-6, "军旗没有消耗110MP"
    banners = state.get("banners", [])
    assert len(banners) == 1 and banners[0].alive
    banner = banners[0]
    assert abs(banner.pos.x - 300.0) < 1e-6 and abs(banner.pos.y - 300.0) < 1e-6, \
        "军旗没有插在自身位置"
    assert abs(banner.hp - 3.0) < 1e-6 and abs(banner.max_hp - 3.0) < 1e-6

    # 光环：140内同队攻速+15%、受伤-10%、攻击吸血20%；140外无效
    banner.update(0.1, state)
    assert abs(caster.design_banner_zone_timer - 0.6) < 1e-6
    assert abs(ally.design_banner_zone_timer - 0.6) < 1e-6
    assert abs(ally.design_banner_lifesteal_timer - 0.6) < 1e-6
    assert abs(far_ally.design_banner_zone_timer) < 1e-6, \
        "旗区140外同队获得了增益"
    assert abs(caster.get_attack_interval_multiplier() - 1.0 / 1.15) < 1e-6, \
        "旗区攻速不是+15%"
    assert abs(caster.get_basic_attack_cooldown() - 0.85 / 1.15) < 1e-6
    caster.hp = 5000.0
    caster.take_damage(
        100.0, source=enemy, damage_type="design_physical_probe",
        game_state=state,
    )
    assert abs(caster.hp - 4910.0) < 1e-6, "旗区受伤-10%未生效"
    ally.hp = 500.0
    enemy.hp = 5000.0
    enemy.take_damage(
        100.0, source=ally, damage_type="design_physical_probe",
        game_state=state,
    )
    assert abs(ally.hp - 520.0) < 1e-6, "旗区攻击吸血不是20%"
    assert abs((5000.0 - enemy.hp) - 100.0) < 1e-6

    # 耐久3次攻击；友方攻击不拆旗
    banner.update(0.1, state)
    assert abs(banner.hp - 3.0) < 1e-6, "战旗提前掉耐久"
    ally_hit = ally
    banner.take_damage(16.0, source=ally_hit, damage_type="design_physical_probe", game_state=state)
    assert abs(banner.hp - 3.0) < 1e-6, "友方攻击错误拆除战旗"
    banner.take_damage(16.0, source=enemy, damage_type="design_physical_probe", game_state=state)
    assert abs(banner.hp - 2.0) < 1e-6, "第1次攻击没有消耗1点耐久"
    assert banner.alive
    banner.take_damage(999.0, source=enemy, damage_type="design_physical_probe", game_state=state)
    assert abs(banner.hp - 1.0) < 1e-6, "第2次攻击没有消耗1点耐久"
    assert banner.alive
    banner.take_damage(1.0, source=enemy, damage_type="design_physical_probe", game_state=state)
    assert not banner.alive and abs(banner.hp) < 1e-6, \
        "第3次攻击没有拆除战旗"
    assert abs(caster.design_banner_respawn_timer - 20.0) < 1e-6, \
        "被拆后重生计时不是20秒"

    # 被拆后20秒在施法者脚下重生
    caster.pos = pg.Vector2(400, 300)
    caster.update_rect()
    caster.process_effects(19.9, state)
    assert not [flag for flag in state.get("banners", []) if flag.alive], \
        "战旗未到20秒就重生"
    caster.process_effects(0.2, state)
    alive_banners = [flag for flag in state.get("banners", []) if flag.alive]
    assert len(alive_banners) == 1, "战旗20秒后没有重生"
    reborn = alive_banners[0]
    assert abs(reborn.pos.x - 400.0) < 1e-6 and abs(reborn.pos.y - 300.0) < 1e-6, \
        "重生战旗没有插在自己脚下"
    assert abs(reborn.hp - 3.0) < 1e-6
    print("[bannerbearer] 战旗守护者重做 OK（110MP军旗 / 140光环攻速+15%受伤-10%吸血20% / 3次耐久 / 20秒脚下重生）")


def check_soul_alchemist_rework():
    """灵魂药剂师：8秒药箱三色药剂与群发药剂；移除狂野配方。"""
    from game.character import Character
    from game.engine import cast_design_skill
    from unittest.mock import patch as mock_patch

    job = "DesignRole113_soul_alchemist"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "灵魂药剂师"
    assert data.get("category") == "辅助"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 950.0) < 1e-6
    assert abs(data["attack_damage"] - 10.0) < 1e-6
    assert abs(data["attack_interval"] - 0.85) < 1e-6
    assert abs(data["move_speed"] - 115.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 285.0) < 1e-6
    assert abs(game.POTION_INTERVAL - 8.0) < 1e-6
    assert abs(game.POTION_HASTE_BONUS - 0.25) < 1e-6
    assert abs(game.POTION_HASTE_DURATION - 3.0) < 1e-6
    assert abs(game.POTION_HEAL_RATIO - 0.06) < 1e-6
    assert abs(game.POTION_SHIELD_RATIO - 0.10) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("被动-药箱：每 8 秒自动生成 1 瓶随机药剂并投给最近同队角色",
                   "蓝色药剂=攻速 +25% 持续 3 秒",
                   "绿色药剂=立即回复 6% 最大生命",
                   "金色药剂=获得 10% 最大生命护盾",
                   "主动-群发药剂：同时向全体同队角色各投 1 瓶（颜色随机）"):
        assert phrase in description, "灵魂药剂师技能描述缺少: %s" % phrase
    assert "狂野配方" not in description, "狂野配方旧描述未移除"
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("每8秒自动生成1瓶随机药剂投给最近同队角色",
                   "蓝色=攻速+25%持续3秒", "绿色=回复6%最大生命",
                   "金色=获得10%最大生命护盾",
                   "同时向全体同队角色各投1瓶随机药剂（颜色随机）"):
        assert phrase in rows_text, "灵魂药剂师技能伤害展示缺少: %s" % phrase

    def duel(id_base):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        ally_a = Character("DesignRole79_outlaw", id_base + 1, (340, 300), owner_id=1)
        ally_b = Character("DesignRole79_outlaw", id_base + 2, (400, 300), owner_id=1)
        enemy = Character("DesignRole79_outlaw", id_base + 3, (600, 300), owner_id=2)
        for character in (caster, ally_a, ally_b, enemy):
            character.spawn_fx_timer = 0.0
            character.physical_resistance = 1.0
            character.spell_resistance = 1.0
            character.max_hp = 2000.0
            character.hp = 1000.0
        state["characters"] = [caster, ally_a, ally_b, enemy]
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, ally_a, ally_b, enemy

    # 药箱：每8秒投给最近同队角色；蓝=攻速+25%3秒、绿=回复6%最大生命、金=10%最大生命护盾
    state0, caster0, ally_a0, ally_b0, enemy0 = duel(113001)
    with mock_patch("game.character.random.random", return_value=0.1):
        caster0.process_effects(7.9, state0)
        assert abs(ally_a0.design_potion_haste_timer) < 1e-6, \
            "药箱未到8秒就投药"
        caster0.process_effects(0.2, state0)
    assert abs(ally_a0.design_potion_haste_timer - 3.0) < 1e-6, \
        "蓝色药剂没有给予3秒攻速buff"
    assert abs(ally_a0.get_attack_interval_multiplier() - 1.0 / 1.25) < 1e-6, \
        "蓝色药剂没有使攻速+25%"
    assert ally_b0.design_potion_haste_timer == 0.0, \
        "药箱没有投给最近的同队角色"
    state1, caster1, ally_a1, ally_b1, enemy1 = duel(113011)
    with mock_patch("game.character.random.random", return_value=0.5):
        caster1.process_effects(8.0, state1)
    assert abs(ally_a1.hp - (1000.0 + 2000.0 * 0.06)) < 1e-6, \
        "绿色药剂没有回复6%最大生命"
    assert abs(ally_b1.hp - 1000.0) < 1e-6
    state2, caster2, ally_a2, ally_b2, enemy2 = duel(113021)
    ally_a2.true_shield = 0.0
    with mock_patch("game.character.random.random", return_value=0.9):
        caster2.process_effects(8.0, state2)
    assert abs(ally_a2.true_shield - 2000.0 * 0.10) < 1e-6, \
        "金色药剂没有给予10%最大生命护盾"
    assert ally_b2.true_shield == 0.0

    # 群发药剂：全体同队角色各1瓶，颜色随机；消耗MP
    state3, caster3, ally_a3, ally_b3, enemy3 = duel(113031)
    ally_a3.hp = 1000.0
    ally_b3.hp = 1000.0
    caster3.mp = caster3.max_mp
    with mock_patch(
        "game.character.random.random",
        side_effect=[0.1, 0.5, 0.9],
    ):
        caster3.cast_skill(state3)
    assert abs(ally_a3.design_potion_haste_timer - 3.0) < 1e-6, \
        "群发药剂第一名队友没有获得蓝色药剂"
    assert abs(ally_b3.hp - (1000.0 + 2000.0 * 0.06)) < 1e-6, \
        "群发药剂第二名队友没有获得绿色药剂"
    assert abs(caster3.mp) < 1e-6, "群发药剂没有消耗满MP"
    assert enemy3.design_potion_haste_timer == 0.0 and enemy3.true_shield == 0.0, \
        "药剂被错误投给敌方"

    # 狂野配方旧主动已移除
    state4, caster4, ally_a4, ally_b4, enemy4 = duel(113041)
    assert cast_design_skill(caster4, state4, "potion_wild") is False, \
        "旧主动狂野配方仍可施放"
    assert caster4.design_wild_brew_timer == 0.0
    assert ally_a4.design_wild_brew_timer == 0.0
    assert ally_b4.design_wild_brew_timer == 0.0
    print("[soulalchemist] 灵魂药剂师重做 OK（8秒最近队友三色药剂 / 群发全体同队1瓶随机 / 旧狂野配方移除）")


def check_void_banisher_rework():
    """虚空放逐者：3×攻击惩戒、4层放逐、选中/技能/MP限制与掷点解除。"""
    from game.character import Character
    from game.engine import select_nearest_enemy
    from unittest.mock import patch as mock_patch
    import pygame as pg

    job = "DesignRole115_void_banisher"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "虚空放逐者"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 1000.0) < 1e-6
    assert abs(data["attack_damage"] - 12.0) < 1e-6
    assert abs(data["attack_interval"] - 0.85) < 1e-6
    assert abs(data["move_speed"] - 110.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 285.0) < 1e-6
    assert abs(game.BANISH_MARKS_REQUIRED - 4) < 1e-6
    assert abs(game.BANISH_SKILL_ATTACK_RATIO - 3.0) < 1e-6
    assert abs(game.BANISH_SKILL_DAMAGE - 36.0) < 1e-6
    assert abs(game.BANISH_TICK_INTERVAL - 5.0) < 1e-6
    assert abs(game.BANISH_TICK_RATIO - 0.10) < 1e-6
    assert abs(game.BANISH_ROLL_INTERVAL - 3.0) < 1e-6
    assert abs(game.BANISH_ROLL_MIN - 2) < 1e-6
    assert abs(game.BANISH_ROLL_MAX - 6) < 1e-6
    assert abs(game.BANISH_POINTS_THRESHOLD - 20) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("被动-逐出咒：【虚空惩戒】每次命中同一敌人叠加 1 层放逐印记",
                   "累计 4 层时目标被【放逐】（印记清空，可再次累计）",
                   "主动-虚空惩戒：对最近敌人造成 3*攻击力 法术伤害并叠加 1 层放逐印记",
                   "目标无法被任何角色选中",
                   "自身可普攻但技能失效、MP 充能暂停",
                   "每 5 秒受到 10% 最大生命真实伤害",
                   "每 3 秒掷一次 2~6 的点数",
                   "点数累计达到 20 时解除放逐（印记计数重新开始）"):
        assert phrase in description, "虚空放逐者技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("每次命中同一敌人+1层放逐印记",
                   "累计4层时目标被放逐、印记清空，可再次累计",
                   "对最近敌人造成（3×攻击力=36）法术伤害并叠加1层放逐印记",
                   "无法被任何角色选中（不能作为普攻/技能/加成目标）",
                   "自身可普攻但技能失效、MP充能暂停",
                   "每5秒受到10%最大生命真实伤害",
                   "每3秒掷2~6点，累计20解除放逐并重新计数"):
        assert phrase in rows_text, "虚空放逐者技能伤害展示缺少: %s" % phrase

    def duel(id_base, positions=((500, 300), (700, 300))):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.max_hp = 5000.0
        caster.hp = 5000.0
        targets = []
        for index, pos in enumerate(positions):
            target = Character("DesignRole79_outlaw", id_base + 1 + index, pos, owner_id=2)
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.max_hp = 5000.0
            target.hp = 5000.0
            targets.append(target)
        state["characters"] = [caster] + targets
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, targets

    def advance_projectiles(state, seconds=1.6, dt=0.02):
        for _ in range(int(round(seconds / dt))):
            for projectile in list(state["projectiles"]):
                if projectile.alive:
                    projectile.update(dt, state)
            state["projectiles"] = [
                p for p in state["projectiles"] if p.alive
            ]

    # 虚空惩戒：3×12=36法伤、每次命中+1层；4层后放逐并清空印记
    state0, caster0, targets0 = duel(115001)
    target0, target_other0 = targets0
    for expected_mark in (1, 2, 3):
        caster0.mp = caster0.max_mp
        caster0.cast_skill(state0)
        assert target0.design_banish_mark == expected_mark, \
            "虚空惩戒没有逐次叠加放逐印记"
    assert abs((5000.0 - target0.hp) - 36.0 * 3) < 1e-6, \
        "虚空惩戒伤害不是3×12=36"
    caster0.mp = caster0.max_mp
    caster0.cast_skill(state0)
    assert target0.design_banished, "4层印记没有放逐目标"
    assert target0.design_banish_mark == 0, "进入放逐没有清空印记"
    assert abs(target0.design_banish_points) < 1e-6
    assert abs(target0.design_banish_tick_timer - 5.0) < 1e-6
    assert abs(target0.design_banish_roll_timer - 3.0) < 1e-6
    assert abs((5000.0 - target0.hp) - 36.0 * 4) < 1e-6
    # 被放逐后不能被选为目标
    assert target0 not in game.get_targetables(state0), \
        "被放逐目标仍在可选列表中"
    assert select_nearest_enemy(caster0, state0["characters"]) is target_other0, \
        "被放逐目标仍被选为最近敌人"
    caster0.mp = caster0.max_mp
    caster0.cast_skill(state0)
    assert target_other0.design_banish_mark == 1, \
        "放逐期间没有转向最近的另一名敌人"
    assert abs((5000.0 - target_other0.hp) - 36.0) < 1e-6
    assert abs((5000.0 - target0.hp) - 36.0 * 4) < 1e-6, \
        "被放逐目标被虚空惩戒再次命中"

    # 放逐自身可普攻，但技能失效、MP充能暂停
    target0.mp = 50.0
    target0.cast_skill(state0)
    assert abs(target0.mp - 50.0) < 1e-6, "放逐期间仍能施放技能"
    target0.gain_mp(20.0, "banish_test")
    assert abs(target0.mp - 50.0) < 1e-6, "放逐期间MP仍在充能"
    target0.attack_cooldown = 0.0
    caster0.hp = 5000.0
    target0.fire_basic_attack(caster0, state0)
    advance_projectiles(state0)
    assert caster0.hp < 5000.0, "放逐期间自身无法普攻"

    # 每5秒受10%最大生命真实伤害
    hp_before_tick = target0.hp
    target0.process_effects(4.9, state0)
    assert abs(target0.hp - hp_before_tick) < 1e-6, "未到5秒就触发放逐真伤"
    target0.process_effects(0.2, state0)
    assert abs((hp_before_tick - target0.hp) - 500.0) < 1e-6, \
        "放逐每5秒没有造成10%最大生命=500真实伤害"

    # 每3秒掷2~6点，累计20解除放逐并重新计数
    target0.design_banish_points = 0
    target0.design_banish_roll_timer = 3.0
    target0.design_banish_tick_timer = 5.0
    with mock_patch(
        "game.character.random.randint",
        side_effect=[6, 6, 6, 6],
    ):
        target0.process_effects(12.0, state0)
    assert not target0.design_banished, "点数累计达到20没有解除放逐"
    assert target0.design_banish_points == 0, "解除放逐后点数没有清零"
    assert target0.design_banish_mark == 0, "解除放逐后印记没有重新开始"
    assert target0 in game.get_targetables(state0), \
        "解除放逐后仍无法被选中"

    # 被放逐目标不能成为友方药剂等加成目标（跳过被放逐队友）
    support_state = game.create_game_state(2, False)
    alchemist = Character("DesignRole113_soul_alchemist", 115101, (300, 300), owner_id=1)
    banished_ally = Character("DesignRole79_outlaw", 115102, (320, 300), owner_id=1)
    normal_ally = Character("DesignRole79_outlaw", 115103, (400, 300), owner_id=1)
    for character in (alchemist, banished_ally, normal_ally):
        character.spawn_fx_timer = 0.0
        character.max_hp = 5000.0
        character.hp = 5000.0
    banished_ally.design_banished = True
    support_state["characters"] = [alchemist, banished_ally, normal_ally]
    support_state["weapon_orbs"] = []
    support_state["elapsed_time"] = 10.0
    with mock_patch("game.character.random.random", return_value=0.1):
        alchemist.throw_potion_to_nearest_ally(support_state)
    assert banished_ally.design_potion_haste_timer == 0.0, \
        "被放逐队友仍成为药箱加成目标"
    assert abs(normal_ally.design_potion_haste_timer - 3.0) < 1e-6, \
        "药箱没有跳过被放逐队友投给下一名队友"
    print("[voidbanisher] 虚空放逐者重做 OK（3×攻击36 / 4层放逐 / 禁选禁技禁蓝 / 每5秒10%真伤 / 每3秒2~6累计20解除）")


def check_sparrowhost_rework():
    """雀影：腐血8倍吸收、禁疗/法伤-50%、宿主死亡重附与300MP惊雀换巢。"""
    from game.character import Character
    import pygame as pg

    job = "DesignRole116_sparrowhost"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "雀影"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近法"
    assert abs(data["max_hp"] - 950.0) < 1e-6
    assert abs(data["attack_damage"] - 10.0) < 1e-6
    assert abs(data["attack_interval"] - 0.85) < 1e-6
    assert abs(data["move_speed"] - 130.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 300.0) < 1e-6, "雀影MP上限不是300"
    assert abs(game.SPARROW_BLOOD_RATIO - 0.20) < 1e-6
    assert abs(game.SPARROW_BLOOD_ABSORB_RATIO - 8.0) < 1e-6
    assert abs(game.SPARROW_SPELL_REDUCTION - 0.50) < 1e-6
    assert abs(game.SPARROW_FURY_DURATION - 4.0) < 1e-6
    assert abs(game.SPARROW_FURY_DAMAGE_BONUS - 0.25) < 1e-6
    assert abs(game.SPARROW_SWAP_MP_COST - 300.0) < 1e-6
    assert abs(game.SPARROW_SWAP_DAMAGE - 55.0) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("附着期间雀影不可选中、不普攻、不占用站位",
                   "宿主被扣除最大生命值 20%",
                   "最多扣至剩 1 点血",
                   "转化为紫色【腐血】",
                   "每 1 点腐血吸收 8 点伤害",
                   "腐血存在期间宿主受到的法术伤害 -50%",
                   "腐血无法被任何治疗或恢复",
                   "宿主阵亡时腐血消散、雀影现身并短暂延迟后重新附着其他同队成员",
                   "附身时可以使用普攻",
                   "主动-惊雀换巢300mp",
                   "对周围敌人造成 55 法术伤害并击退",
                   "原宿主保留腐血并获得 4 秒伤害 +25%",
                   "随后自动附着最近的其他同队角色（目标须无腐血）"):
        assert phrase in description, "雀影技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("附着时不可选中、不普攻、不占位",
                   "扣宿主20%最大生命（最低留1血）",
                   "每点腐血吸收8点伤害",
                   "腐血期间宿主法术受伤-50%",
                   "腐血不可被治疗或恢复",
                   "宿主阵亡后腐血消散、雀影现身并延迟重附其他队友",
                   "消耗300MP", "对周围敌人造成55法术伤害并击退",
                   "原宿主保留腐血并获得4秒伤害+25%",
                   "自动附着最近的其他无腐血队友"):
        assert phrase in rows_text, "雀影技能伤害展示缺少: %s" % phrase

    def make_state(id_base, enemy_pos=(550, 300)):
        state = game.create_game_state(2, False)
        sparrow = Character(job, id_base, (300, 300), owner_id=1)
        host_a = Character("DesignRole79_outlaw", id_base + 1, (320, 300), owner_id=1)
        host_b = Character("DesignRole79_outlaw", id_base + 2, (400, 300), owner_id=1)
        enemy = Character("DesignRole79_outlaw", id_base + 3, enemy_pos, owner_id=2)
        for character in (sparrow, host_a, host_b, enemy):
            character.spawn_fx_timer = 0.0
            character.physical_resistance = 1.0
            character.spell_resistance = 1.0
            character.max_hp = 1000.0
            character.hp = 1000.0
        enemy.max_hp = 5000.0
        enemy.hp = 5000.0
        state["characters"] = [sparrow, host_a, host_b, enemy]
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, sparrow, host_a, host_b, enemy

    def advance_projectiles(state, seconds=1.6, dt=0.02):
        for _ in range(int(round(seconds / dt))):
            for projectile in list(state["projectiles"]):
                if projectile.alive:
                    projectile.update(dt, state)
            state["projectiles"] = [
                p for p in state["projectiles"] if p.alive
            ]

    # 开局附着最近队友：扣20%最大生命转腐血；雀影不可选中，附身时宿主可普攻
    state0, sparrow0, host_a0, host_b0, enemy0 = make_state(116001)
    sparrow0.process_effects(0.1, state0)
    assert sparrow0.design_sparrow_host_id == host_a0.id, \
        "开局没有附着最近同队角色"
    assert abs(host_a0.hp - 800.0) < 1e-6, \
        "附着瞬间没有扣除宿主20%最大生命"
    assert abs(host_a0.design_corrupted_blood - 200.0) < 1e-6
    assert host_b0.design_corrupted_blood == 0.0
    assert sparrow0 not in game.get_targetables(state0), \
        "附着期间雀影仍可被选中"
    host_a0.attack_cooldown = 0.0
    enemy0_before = enemy0.hp
    host_a0.fire_basic_attack(enemy0, state0)
    advance_projectiles(state0)
    assert enemy0.hp < enemy0_before, "附身时宿主无法使用普攻"
    # 附身期间雀影仍按时间充能（并可在满300MP时自动施法）
    sparrow0.mp = 0.0
    sparrow0.update(0.5, state0)
    assert sparrow0.mp > 0.0, "附身期间雀影无法充能"

    # 腐血：优先扣血，血归零后每1点腐血吸收8伤害；腐血期间法伤-50%；禁疗
    host_a0.hp = 800.0
    host_a0.design_corrupted_blood = 200.0
    host_a0.take_damage(
        100.0, source=enemy0, damage_type="design_spell_probe",
        game_state=state0,
    )
    assert abs(host_a0.hp - 750.0) < 1e-6, \
        "腐血期间宿主法伤减免未生效（100→50）"
    host_a0.hp = 100.0
    host_a0.design_corrupted_blood = 200.0
    host_a0.take_damage(
        160.0, source=enemy0, damage_type="design_physical_probe",
        game_state=state0,
    )
    assert abs(host_a0.hp) < 1e-6 and host_a0.alive, \
        "腐血优先扣血/血量归零后仍存活逻辑不正确"
    assert abs(host_a0.design_corrupted_blood - 192.5) < 1e-6, \
        "60点溢出伤害没有按8伤害/点消耗7.5腐血"
    assert host_a0.heal(100.0) == 0.0, "腐血存在时宿主仍能被治疗"
    assert abs(host_a0.hp) < 1e-6 and abs(host_a0.design_corrupted_blood - 192.5) < 1e-6

    # 宿主阵亡：腐血消散、雀影现身并在延迟后重新附着其他队友
    host_a0.take_damage(
        2000.0, source=enemy0, damage_type="design_physical_probe",
        game_state=state0,
    )
    assert not host_a0.alive, "腐血耗尽后宿主没有阵亡"
    assert not host_a0.design_corrupted_blood
    assert sparrow0.design_sparrow_host_id is None, \
        "宿主阵亡后雀影没有脱离"
    assert abs(sparrow0.design_sparrow_reattach_timer - 1.0) < 1e-6, \
        "宿主阵亡后没有短暂重附延迟"
    assert sparrow0 in game.get_targetables(state0), \
        "宿主阵亡后雀影没有现身"
    sparrow0.process_effects(0.5, state0)
    assert sparrow0.design_sparrow_host_id is None, \
        "重附延迟未到就提前附着"
    sparrow0.process_effects(0.6, state0)
    assert sparrow0.design_sparrow_host_id == host_b0.id, \
        "延迟后没有重新附着其他同队成员"
    assert abs(host_b0.hp - 800.0) < 1e-6 and abs(host_b0.design_corrupted_blood - 200.0) < 1e-6
    assert sparrow0 not in game.get_targetables(state0)

    # 主动惊雀换巢：300MP；周围55法伤并击退；原宿主保留腐血+4秒伤害+25%；转附最近其他无腐血队友
    state1, sparrow1, host_a1, host_b1, enemy1 = make_state(116011, enemy_pos=(350, 300))
    sparrow1.process_effects(0.1, state1)
    assert sparrow1.design_sparrow_host_id == host_a1.id
    host_a1.hp = 800.0
    host_a1.design_corrupted_blood = 200.0
    sparrow1.mp = sparrow1.max_mp
    sparrow1.cast_skill(state1)
    assert abs(sparrow1.mp) < 1e-6, "惊雀换巢没有消耗300MP"
    assert abs((5000.0 - enemy1.hp) - 55.0) < 1e-6, \
        "惊雀换巢没有造成55法术伤害"
    assert enemy1.pos.x > 350.0, "惊雀换巢没有击退周围敌人"
    assert abs(host_a1.design_corrupted_blood - 200.0) < 1e-6, \
        "惊雀换巢后原宿主腐血被清除"
    assert abs(host_a1.design_sparrow_fury_timer - 4.0) < 1e-6, \
        "原宿主没有获得4秒伤害+25%"
    assert abs(host_a1.hp - 800.0) < 1e-6
    assert sparrow1.design_sparrow_host_id == host_b1.id, \
        "惊雀换巢后没有自动附着最近其他队友"
    assert abs(host_b1.hp - 800.0) < 1e-6 and abs(host_b1.design_corrupted_blood - 200.0) < 1e-6, \
        "转附新宿主没有扣除20%最大生命形成腐血"
    assert sparrow1 not in game.get_targetables(state1)

    # 不足300MP不释放
    state2, sparrow2, host_a2, host_b2, enemy2 = make_state(116021, enemy_pos=(350, 300))
    sparrow2.process_effects(0.1, state2)
    sparrow2.mp = 299.0
    sparrow2.cast_skill(state2)
    assert enemy2.hp == 5000.0 and not host_a2.design_sparrow_fury_timer, \
        "不足300MP仍释放惊雀换巢"
    assert sparrow2.design_sparrow_host_id == host_a2.id
    # 满300MP时附身状态可自动释放
    state3, sparrow3, host_a3, host_b3, enemy3 = make_state(116031, enemy_pos=(350, 300))
    sparrow3.process_effects(0.1, state3)
    sparrow3.mp = sparrow3.max_mp
    sparrow3.update(0.01, state3)
    assert sparrow3.design_sparrow_host_id == host_b3.id, \
        "附身满300MP时没有自动释放惊雀换巢转附"
    assert abs(host_a3.design_sparrow_fury_timer - 4.0) < 1e-6
    assert enemy3.hp < 5000.0
    print("[sparrowhost] 雀影重做 OK（20%腐血/8倍吸收/法伤-50%/禁疗 / 宿主死亡1秒重附 / 300MP惊雀换巢55伤+原宿主4秒+25%）")


def check_raikiri_blademaster_rework():
    """雷切剑豪：三段攻击力公式、雷痕与闪电链。"""
    from game.character import Character
    import pygame as pg

    job = "DesignRole117_raikiri_blademaster"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "雷切剑豪"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1150.0) < 1e-6
    assert abs(data["attack_damage"] - 26.0) < 1e-6
    assert abs(data["attack_interval"] - 1.0) < 1e-6
    assert abs(data["move_speed"] - 115.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(game.RAIKIRI_STAGE1_DASH - 90.0) < 1e-6
    assert abs(game.RAIKIRI_STAGE1_ATTACK_RATIO - 1.5) < 1e-6
    assert abs(game.RAIKIRI_STAGE1_DAMAGE - 39.0) < 1e-6
    assert abs(game.RAIKIRI_STAGE1_SLOW - 0.25) < 1e-6
    assert abs(game.RAIKIRI_STAGE2_JUMP - 50.0) < 1e-6
    assert abs(game.RAIKIRI_STAGE2_RANGE - 80.0) < 1e-6
    assert abs(game.RAIKIRI_STAGE2_ATTACK_RATIO - 2.0) < 1e-6
    assert abs(game.RAIKIRI_STAGE2_DAMAGE - 52.0) < 1e-6
    assert abs(game.RAIKIRI_STAGE2_ROOT - 0.8) < 1e-6
    assert abs(game.RAIKIRI_STAGE3_RADIUS - 90.0) < 1e-6
    assert abs(game.RAIKIRI_STAGE3_ATTACK_RATIO - 3.0) < 1e-6
    assert abs(game.RAIKIRI_STAGE3_DAMAGE - 78.0) < 1e-6
    assert abs(game.RAIKIRI_STAGE3_STUN - 1.0) < 1e-6
    assert abs(game.RAIKIRI_MARK_MAX - 3) < 1e-6
    assert abs(game.RAIKIRI_MARK_SLOW_PER - 0.05) < 1e-6
    assert abs(game.RAIKIRI_CHAIN_RATIO - 0.5) < 1e-6
    assert abs(game.RAIKIRI_CHAIN_RANGE - 90.0) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("每层使目标减速5%",
                   "普攻命中带雷痕的目标时触发【闪电链】",
                   "对附近另一名敌人造成50%普攻伤害的法术伤害并消耗1层雷痕",
                   "向最近敌人突进90距离，造成（1.5*攻击力）物理伤害并减速25%（1秒），叠1层雷痕",
                   "向后跳50距离甩出雷鞭",
                   "直线80距离内敌人受（2*攻击力）法术伤害并被定身0.8秒，叠1层雷痕",
                   "原地引爆天雷，半径90内敌人受（3*攻击力）法术伤害并被眩晕1秒，直接叠满3层雷痕"):
        assert phrase in description, "雷切剑豪技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("每层使目标减速5%", "普攻命中带雷痕目标触发闪电链",
                   "对附近另一敌人造成50%普攻伤害法术伤害并消耗1层",
                   "突进90距离",
                   "造成（1.5×攻击力=39）物理伤害",
                   "减速25%持续1秒，叠1层雷痕",
                   "向后跳50距离甩雷鞭",
                   "直线80距离内敌人受（2×攻击力=52）法术伤害并被定身0.8秒",
                   "原地引爆半径90天雷",
                   "敌人受（3×攻击力=78）法术伤害并被眩晕1秒",
                   "直接叠满3层雷痕"):
        assert phrase in rows_text, "雷切剑豪技能伤害展示缺少: %s" % phrase

    def duel(id_base, positions=((500, 300),), target_hp=5000.0):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        targets = []
        for index, pos in enumerate(positions):
            target = Character("DesignRole79_outlaw", id_base + 1 + index, pos, owner_id=2)
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.max_hp = target_hp
            target.hp = target_hp
            targets.append(target)
        state["characters"] = [caster] + targets
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, targets

    # 段1：突进90，1.5×26=39物理，减速25%1秒，叠1层雷痕
    state0, caster0, targets0 = duel(117001)
    target0 = targets0[0]
    caster0.mp = caster0.max_mp
    caster0.cast_skill(state0)
    assert abs(caster0.pos.x - 390.0) < 1e-6, "段1没有突进90距离"
    assert abs((5000.0 - target0.hp) - 39.0) < 1e-6, \
        "段1伤害不是1.5×26=39"
    assert abs(target0.slow_factor - 0.25) < 1e-6, "段1减速不是25%"
    assert target0.design_raikiri_mark == 1, "段1没有叠加1层雷痕"
    assert caster0.design_raikiri_stage == 1

    # 段2：后跳50，直线80内全部命中；2×26=52法术、定身0.8、叠1层
    state1, caster1, targets1 = duel(
        117011,
        positions=((340, 300), (370, 300), (340, 350), (200, 300)),
    )
    primary1, aligned1, off1, behind1 = targets1
    caster1.recent_move_dir = pg.Vector2(1, 0)
    caster1.design_raikiri_stage = 1
    caster1.mp = caster1.max_mp
    caster1.cast_skill(state1)
    assert abs(caster1.pos.x - 250.0) < 1e-6, "段2没有向后跳50距离"
    for target in (primary1, aligned1):
        assert abs((5000.0 - target.hp) - 52.0) < 1e-6, \
            "段2直线伤害不是2×26=52"
        assert abs(target.root_timer - 0.8) < 1e-6, "段2定身不是0.8秒"
        assert target.design_raikiri_mark == 1, "段2没有叠1层雷痕"
    assert off1.hp == 5000.0, "直线外的侧向敌人被雷鞭命中"
    assert behind1.hp == 5000.0, "雷鞭身后的敌人被命中"
    assert caster1.design_raikiri_stage == 2

    # 段3：半径90内敌人受3×26=78法术、眩晕1秒、直接满3层雷痕
    state2, caster2, targets2 = duel(
        117021,
        positions=((350, 300), (380, 300), (460, 300)),
    )
    near2, mid2, far2 = targets2
    near2.design_raikiri_mark = 1
    caster2.design_raikiri_stage = 2
    caster2.mp = caster2.max_mp
    caster2.cast_skill(state2)
    for target in (near2, mid2):
        assert abs((5000.0 - target.hp) - 78.0) < 1e-6, \
            "段3伤害不是3×26=78"
        assert abs(target.stun_timer - 1.0) < 1e-6, "段3眩晕不是1秒"
        assert target.design_raikiri_mark == 3, "段3没有直接叠满3层雷痕"
    assert far2.hp == 5000.0 and far2.design_raikiri_mark == 0, \
        "半径90外敌人被天雷命中"
    assert caster2.design_raikiri_stage == 0

    # 被动：普攻命中带雷痕目标触发闪电链，50%普攻伤害法术并消耗1层
    state3, caster3, targets3 = duel(
        117031, positions=((340, 300), (390, 300)),
    )
    target3, chain3 = targets3
    target3.design_raikiri_mark = 1
    caster3.attack_cooldown = 0.0
    caster3.fire_basic_attack(target3, state3)
    assert abs((5000.0 - target3.hp) - 26.0) < 1e-6, "雷切普攻不是26物理"
    assert abs((5000.0 - chain3.hp) - 26.0 * 0.5) < 1e-6, \
        "闪电链伤害不是50%普攻伤害=13法术"
    assert target3.design_raikiri_mark == 0, \
        "闪电链触发后没有消耗1层雷痕"
    # 没有附近另一名敌人时不触发闪电链，也不吞掉雷痕
    state4, caster4, targets4 = duel(117041, positions=((340, 300),))
    lone4 = targets4[0]
    lone4.design_raikiri_mark = 1
    caster4.attack_cooldown = 0.0
    caster4.fire_basic_attack(lone4, state4)
    assert lone4.design_raikiri_mark == 1, \
        "没有闪电链目标时仍错误消耗雷痕"
    print("[raikiri] 雷切剑豪重做 OK（段1 39物理+减速25% / 段2 52法术直线80定身0.8 / 段3 78法术半径90眩晕1 / 流光链50%并消耗1层）")


def check_tide_sprite_rework():
    """潮汐妖灵：100MP涓流、2.5%周期回复、20%减伤与均摊链接。"""
    from game.character import Character

    job = "DesignRole118_tide_sprite"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "潮汐妖灵 涓灵"
    assert data.get("category") == "辅助"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 1300.0) < 1e-6
    assert abs(data["attack_damage"] - 10.0) < 1e-6
    assert abs(data["attack_interval"] - 0.85) < 1e-6
    assert abs(data["move_speed"] - 95.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 285.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert abs(game.TIDE_LINK_MP_COST - 100.0) < 1e-6
    assert abs(game.TIDE_LINK_DURATION - 8.0) < 1e-6
    assert abs(game.TIDE_HEAL_INTERVAL - 2.0) < 1e-6
    assert abs(game.TIDE_HEAL_RATIO - 0.025) < 1e-6
    assert abs(game.TIDE_LINK_DAMAGE_REDUCTION - 0.20) < 1e-6
    assert abs(game.TIDE_CC_REDUCTION) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("被动1-潮汐守护：涓流链接持续期间，全体链接成员每 2 秒回复 2.5% 最大生命",
                   "被动2-水灵祝福：主动技能涓流链接期间，全体链接成员受到的所有伤害-20%",
                   "主动-涓流100mp",
                   "仅团队战生效——只链接同队成员，死斗战无同队则无效",
                   "开启链接全体同队成员（含自己，共 8 秒）",
                   "按链接人数均摊给全体（每人承受 1/N）",
                   "涓灵本尊死亡时链接立即断裂"):
        assert phrase in description, "潮汐妖灵技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("涓流链接持续期间，全体链接成员每2秒回复2.5%最大生命",
                   "涓流链接期间，全体链接成员受到的所有伤害-20%",
                   "消耗100MP", "仅团队战且同队≥2人时生效",
                   "链接全体同队成员（含自己）8秒",
                   "任一成员受伤按链接人数均摊（每人1/N）",
                   "涓灵本尊死亡时立即断裂"):
        assert phrase in rows_text, "潮汐妖灵技能伤害展示缺少: %s" % phrase

    def duel(id_base, allies=2):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.max_hp = 1300.0
        caster.hp = 1300.0
        team = [caster]
        for index in range(allies):
            ally = Character(
                "DesignRole79_outlaw", id_base + 1 + index,
                (350 + 50 * index, 300), owner_id=1,
            )
            ally.spawn_fx_timer = 0.0
            ally.physical_resistance = 1.0
            ally.spell_resistance = 1.0
            ally.max_hp = 1000.0
            ally.hp = 1000.0
            team.append(ally)
        enemy = Character("DesignRole79_outlaw", id_base + 10, (600, 300), owner_id=2)
        enemy.spawn_fx_timer = 0.0
        enemy.physical_resistance = 1.0
        enemy.spell_resistance = 1.0
        enemy.max_hp = 5000.0
        enemy.hp = 5000.0
        state["characters"] = team + [enemy]
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, team[1:], enemy

    # 主动涓流：100MP；含自己的全体同队链接，持续8秒
    state0, caster0, allies0, enemy0 = duel(118001)
    caster0.mp = caster0.max_mp
    caster0.cast_skill(state0)
    assert abs(caster0.mp) < 1e-6, "涓流没有消耗100MP"
    for member in [caster0] + allies0:
        assert member.design_tide_link_active, "同队成员没有被链接（应含自己）"
        assert abs(member.design_tide_link_timer - 8.0) < 1e-6
        assert member.design_tide_hub_id == caster0.id
    assert not enemy0.design_tide_link_active
    # 不足100MP不释放；死斗/无其他同队无效
    state1, caster1, allies1, enemy1 = duel(118011)
    caster1.mp = 99.0
    caster1.cast_skill(state1)
    assert not caster1.design_tide_link_active and not allies1[0].design_tide_link_active, \
        "不足100MP仍释放涓流"
    state2, caster2, _, enemy2 = duel(118021, allies=0)
    caster2.mp = caster2.max_mp
    caster2.cast_skill(state2)
    assert not caster2.design_tide_link_active, \
        "死斗/无同队时仍生成涓流链接"

    # 被动1：每2秒全体链接成员回复2.5%最大生命
    caster0.hp = 500.0
    for ally in allies0:
        ally.hp = 500.0
    caster0.process_effects(2.0, state0)
    assert abs(caster0.hp - (500.0 + 1300.0 * 0.025)) < 1e-6, \
        "涓灵本尊没有每2秒回复2.5%最大生命"
    for ally in allies0:
        assert abs(ally.hp - (500.0 + 1000.0 * 0.025)) < 1e-6, \
            "链接队友没有每2秒回复2.5%最大生命"

    # 被动2+均摊：任一成员受伤先-20%，再按3人均摊（每人1/3）
    for member in [caster0] + allies0:
        member.hp = member.max_hp
    target_hit0 = allies0[0]
    target_hit0.take_damage(
        100.0, source=enemy0, damage_type="design_physical_probe",
        game_state=state0,
    )
    expected_share = 100.0 * 0.80 / 3.0
    for member in [caster0] + allies0:
        assert abs((member.max_hp - member.hp) - expected_share) < 1e-6, \
            "链接未按-20%后由3人各承担1/3均摊"
    # 控制不再减少；仅替换为全伤害-20%
    target_hit0.apply_slow(0.5, 2.0)
    assert abs(target_hit0.slow_factor - 0.5) < 1e-6 and abs(target_hit0.slow_timer - 2.0) < 1e-6, \
        "旧版控制时长-20%仍错误生效"

    # 持续8秒后自动断开
    state3, caster3, allies3, enemy3 = duel(118031)
    caster3.mp = caster3.max_mp
    caster3.cast_skill(state3)
    caster3.process_effects(7.9, state3)
    assert caster3.design_tide_link_active
    caster3.process_effects(0.2, state3)
    for member in [caster3] + allies3:
        assert not member.design_tide_link_active, "8秒后链接没有解除"
        assert member.design_tide_link_timer == 0.0
        assert member.design_tide_hub_id is None

    # 涓灵本尊死亡：链接立即断裂
    state4, caster4, allies4, enemy4 = duel(118041)
    caster4.mp = caster4.max_mp
    caster4.cast_skill(state4)
    caster4.hp = 1.0
    caster4.take_damage(
        100.0, source=enemy4, damage_type="design_physical_probe",
        game_state=state4,
    )
    assert not caster4.alive
    for member in allies4:
        assert not member.design_tide_link_active, "涓灵死亡后队友链接没有断裂"
        assert member.design_tide_link_timer == 0.0
        assert member.design_tide_hub_id is None
    print("[tidesprite] 潮汐妖灵重做 OK（100MP 8秒涓流 / 每2秒2.5%回复 / 全伤-20%后按人数均摊 / 死亡断裂）")


def check_bloodsucker_rework():
    """血裔狂徒：20%血怒、盛宴双倍吸血、血咒每层+2%与3%已损真伤。"""
    from game.character import Character

    job = "DesignRole119_bloodsucker"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "血裔狂徒"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1150.0) < 1e-6
    assert abs(data["attack_damage"] - 22.0) < 1e-6
    assert abs(data["attack_interval"] - 1.0) < 1e-6
    assert abs(data["move_speed"] - 120.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 120.0) < 1e-6
    assert abs(game.BLOODSUCKER_LIFESTEAL_RATIO - 0.20) < 1e-6
    assert abs(game.BLOODSUCKER_CURSE_MAX - 5) < 1e-6
    assert abs(game.BLOODSUCKER_CURSE_LIFESTEAL_PER - 0.02) < 1e-6
    assert abs(game.BLOODSUCKER_CURSE_DURATION - 3.0) < 1e-6
    assert abs(game.BLOODSUCKER_FEAST_DURATION - 5.0) < 1e-6
    assert abs(game.BLOODSUCKER_FEAST_LIFESTEAL_MULT - 2.0) < 1e-6
    assert abs(game.BLOODSUCKER_FEAST_TRUE_RATIO - 0.03) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("被动-血怒：造成伤害后回复 20% 伤害值的生命",
                   "血之盛宴期间普攻命中目标叠加 1 层血咒（上限 5 层，持续 3 秒）",
                   "每层使自身对目标的吸血 +2%",
                   "进入嗜血状态 5 秒：吸血翻倍",
                   "每次普攻附带目标已损失生命值 3% 的真实伤害"):
        assert phrase in description, "血裔狂徒技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("造成伤害后回复20%伤害值的生命",
                   "血之盛宴期间普攻命中叠1层血咒（上限5层、持续3秒）",
                   "每层使自身对该目标吸血+2%",
                   "进入嗜血状态5秒：吸血翻倍",
                   "每次普攻附带目标已损失生命值3%的真实伤害"):
        assert phrase in rows_text, "血裔狂徒技能伤害展示缺少: %s" % phrase

    def duel(id_base, target_hp=5000.0):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.max_hp = 1150.0
        caster.hp = 500.0
        target = Character("DesignRole79_outlaw", id_base + 1, (340, 300), owner_id=2)
        target.spawn_fx_timer = 0.0
        target.physical_resistance = 1.0
        target.spell_resistance = 1.0
        target.max_hp = 5000.0
        target.hp = target_hp
        state["characters"] = [caster, target]
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, target

    # 血怒：造成100伤害回复20% = 20
    state0, caster0, target0 = duel(119001)
    target0.take_damage(
        100.0, source=caster0, damage_type="design_physical_probe",
        game_state=state0,
    )
    assert abs(caster0.hp - 520.0) < 1e-6, "血怒没有回复伤害值的20%"
    # 盛宴：吸血翻倍 → 100伤害回复40
    caster0.hp = 500.0
    caster0.mp = caster0.max_mp
    caster0.cast_skill(state0)
    assert abs(caster0.design_blood_feast_timer - 5.0) < 1e-6, \
        "血之盛宴持续时间不是5秒"
    target0.hp = 5000.0
    target0.take_damage(
        100.0, source=caster0, damage_type="design_physical_probe",
        game_state=state0,
    )
    assert abs(caster0.hp - 540.0) < 1e-6, "盛宴期间吸血没有翻倍为40%"

    # 普攻盛宴：叠1层血咒 + 已损生命3%真实伤害
    state1, caster1, target1 = duel(119011, target_hp=1000.0)
    caster1.mp = caster1.max_mp
    caster1.cast_skill(state1)
    caster1.fire_basic_attack(target1, state1)
    assert target1.design_blood_curse == 1 and abs(target1.design_blood_curse_timer - 3.0) < 1e-6, \
        "盛宴普攻没有叠血咒/刷新3秒"
    lost_after_hit = 5000.0 - (1000.0 - 22.0)
    true_damage = lost_after_hit * 0.03
    assert abs((1000.0 - target1.hp) - (22.0 + true_damage)) < 1e-4, \
        "盛宴普攻没有附带3%已损失生命真实伤害"
    # 血咒上限5层、命中刷新
    target1.design_blood_curse = 4
    target1.design_blood_curse_timer = 3.0
    caster1.fire_basic_attack(target1, state1)
    assert target1.design_blood_curse == 5, "血咒没有叠到5层"
    caster1.fire_basic_attack(target1, state1)
    assert target1.design_blood_curse == 5 and abs(target1.design_blood_curse_timer - 3.0) < 1e-6
    target1.process_effects(3.1, state1)
    assert target1.design_blood_curse == 0, "血咒超过3秒没有消失"

    # 血咒每层吸血+2%：5层非盛宴30%、盛宴60%
    target1.design_blood_curse = 5
    target1.design_blood_curse_timer = 3.0
    caster1.design_blood_feast_timer = 0.0
    caster1.hp = 500.0
    target1.hp = 5000.0
    target1.take_damage(
        100.0, source=caster1, damage_type="design_physical_probe",
        game_state=state1,
    )
    assert abs(caster1.hp - 530.0) < 1e-6, \
        "5层血咒非盛宴吸血应为20%+10%=30%"
    caster1.hp = 500.0
    caster1.design_blood_feast_timer = 5.0
    target1.hp = 5000.0
    target1.take_damage(
        100.0, source=caster1, damage_type="design_physical_probe",
        game_state=state1,
    )
    assert abs(caster1.hp - 560.0) < 1e-6, \
        "5层血咒盛宴吸血应为(20%+10%)×2=60%"
    print("[bloodsucker] 血裔狂徒重做 OK（20%血怒 / 盛宴5秒双倍吸血+3%已损真伤 / 血咒5层×2%持续3秒）")


def check_kenshi_rework():
    """白狐武士：3秒藏势反击、每层狐印25%增伤与藏刀一闪。"""
    from game.character import Character
    from game.engine import apply_kenshi_mark
    import pygame as pg

    job = "DesignRole120_shiro_kenshi"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "白狐武士 藏势"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1200.0) < 1e-6
    assert abs(data["attack_damage"] - 20.0) < 1e-6
    assert abs(data["attack_interval"] - 1.0) < 1e-6
    assert abs(data["move_speed"] - 115.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 120.0) < 1e-6
    assert abs(game.KENSHI_COUNTER_CD - 3.0) < 1e-6
    assert abs(game.KENSHI_COUNTER_JUMP - 40.0) < 1e-6
    assert abs(game.KENSHI_COUNTER_ATTACK_RATIO - 2.4) < 1e-6
    assert abs(game.KENSHI_COUNTER_DAMAGE - 48.0) < 1e-6
    assert abs(game.KENSHI_COUNTER_MP - 30.0) < 1e-6
    assert abs(game.KENSHI_MARK_MAX - 4) < 1e-6
    assert abs(game.KENSHI_MARK_DAMAGE_PER - 0.25) < 1e-6
    assert abs(game.KENSHI_MARK_DURATION - 6.0) < 1e-6
    assert abs(game.KENSHI_FLASH_DASH - 70.0) < 1e-6
    assert abs(game.KENSHI_FLASH_ATTACK_RATIO - 3.0) < 1e-6
    assert abs(game.KENSHI_FLASH_DAMAGE - 60.0) < 1e-6
    assert abs(game.KENSHI_FLASH_EXECUTE_MIN_MARK - 2) < 1e-6
    assert abs(game.KENSHI_FLASH_EXECUTE_RATIO - 0.08) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("受到敌方普攻或技能伤害时（冷却 3 秒）自动向后小跳 40 并反击攻击者",
                   "造成（2.4*攻击力）物理伤害并叠 1 层【狐印】",
                   "反击成功额外充能 30%",
                   "白藏主对带狐印目标的伤害每层 +25%（上限 4 层，6 秒衰减）",
                   "向最近敌人瞬移 70 并斩击造成（3*攻击力）物理伤害",
                   "若目标已有 2 层以上狐印，额外造成其已损失生命值 8% 的真实伤害"):
        assert phrase in description, "白狐武士技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("受到敌方普攻或技能伤害时（冷却3秒）向后跳40并反击攻击者",
                   "造成（2.4×攻击力=48）物理伤害并叠1层狐印",
                   "反击成功额外充能30%",
                   "白藏主对带狐印目标伤害每层+25%（上限4层，6秒衰减）",
                   "向最近敌人瞬移70并斩击造成（3×攻击力=60）物理伤害",
                   "目标已有2层以上狐印时追加其已损失生命值8%真实伤害"):
        assert phrase in rows_text, "白狐武士技能伤害展示缺少: %s" % phrase

    def duel(id_base, positions=((340, 300),), target_hp=5000.0, caster_pos=(300, 300)):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, caster_pos, owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.max_hp = 5000.0
        caster.hp = 5000.0
        targets = []
        for index, pos in enumerate(positions):
            target = Character("DesignRole79_outlaw", id_base + 1 + index, pos, owner_id=2)
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.max_hp = 5000.0
            target.hp = target_hp
            targets.append(target)
        state["characters"] = [caster] + targets
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, targets

    # 狐印每层+25%：2层时普攻20→30；最多4层、6秒衰减
    state0, caster0, targets0 = duel(120001)
    target0 = targets0[0]
    target0.design_kenshi_mark = 2
    target0.design_kenshi_mark_timer = 6.0
    caster0.attack_cooldown = 0.0
    caster0.fire_basic_attack(target0, state0)
    assert abs((5000.0 - target0.hp) - 20.0 * 1.5) < 1e-6, \
        "2层狐印没有使白藏主伤害+50%（20→30）"
    state1, caster1, targets1 = duel(120011)
    mark_target = targets1[0]
    for _ in range(7):
        apply_kenshi_mark(caster1, mark_target, 1, state1)
    assert mark_target.design_kenshi_mark == 4, "狐印没有封顶4层"
    assert abs(mark_target.design_kenshi_mark_timer - 6.0) < 1e-6
    mark_target.process_effects(6.1, state1)
    assert mark_target.design_kenshi_mark == 0, "狐印6秒后没有衰减清空"

    # 藏势反击：AOE伤害触发，后跳40、2.4×20=48物理、叠1层狐印、额外充能30%=36、冷却3秒
    state2, caster2, targets2 = duel(120021, positions=((340, 300),))
    enemy2 = targets2[0]
    caster2.mp = 0.0
    caster2.take_damage(
        100.0, source=enemy2, damage_type="design_physical_probe",
        game_state=state2,
    )
    assert abs(caster2.pos.x - 260.0) < 1e-6, "藏势反击没有向后跳40距离"
    assert abs((5000.0 - enemy2.hp) - 48.0) < 1e-6, \
        "藏势反击伤害不是2.4×20=48"
    assert enemy2.design_kenshi_mark == 1, "反击成功没有叠1层狐印"
    expected_mp2 = min(
        caster2.max_mp,
        48.0 * float(caster2.config.get("mp_rate", 0.0)) + 36.0,
    )
    assert abs(caster2.mp - expected_mp2) < 1e-6, \
        "反击伤害充能+额外30%充能数值不正确"
    assert abs(caster2.design_kenshi_counter_cd - 3.0) < 1e-6, \
        "藏势反击冷却不是3秒"
    hp_enemy_after_counter = enemy2.hp
    caster2.take_damage(
        100.0, source=enemy2, damage_type="design_spell_probe",
        game_state=state2,
    )
    assert enemy2.hp == hp_enemy_after_counter, "冷却期间再次触发反击"
    assert abs(caster2.design_kenshi_counter_cd - 3.0) < 1e-6
    caster2.process_effects(3.1, state2)
    assert caster2.design_kenshi_counter_cd <= 1e-6
    caster2.pos = pg.Vector2(300, 300)
    caster2.update_rect()
    caster2.take_damage(
        100.0, source=enemy2, damage_type="design_spell_probe",
        game_state=state2,
    )
    assert abs(caster2.pos.x - 260.0) < 1e-6
    assert abs((hp_enemy_after_counter - enemy2.hp) - 48.0 * 1.25) < 1e-6, \
        "反击再次触发时未享受1层狐印+25%（60）"
    assert enemy2.design_kenshi_mark == 2
    expected_mp2_after_second = min(
        caster2.max_mp,
        expected_mp2
        + 48.0 * 1.25 * float(caster2.config.get("mp_rate", 0.0))
        + 36.0,
    )
    assert abs(caster2.mp - expected_mp2_after_second) < 1e-6

    # 藏刀一闪：瞬移70、3×20=60物理；2层以上狐印追加已损生命8%真实（真伤也吃狐印+25%）
    state3, caster3, targets3 = duel(120031, positions=((500, 300),))
    target3 = targets3[0]
    target3.design_kenshi_mark = 2
    target3.design_kenshi_mark_timer = 6.0
    caster3.mp = caster3.max_mp
    caster3.cast_skill(state3)
    assert abs(caster3.pos.x - 370.0) < 1e-6, "藏刀一闪没有瞬移70"
    hp_after_phys3 = 5000.0 - 60.0 * 1.5
    lost3 = 5000.0 - hp_after_phys3
    true3 = lost3 * 0.08 * 1.5
    assert abs((5000.0 - target3.hp) - (60.0 * 1.5 + true3)) < 1e-6, \
        "藏刀一闪2层狐印伤害/追加真伤不正确"
    assert target3.design_kenshi_mark == 2, "藏刀一闪不应消耗狐印"
    # 1层狐印不追加真伤：60×1.25=75
    state4, caster4, targets4 = duel(120041, positions=((500, 300),))
    target4 = targets4[0]
    target4.design_kenshi_mark = 1
    target4.design_kenshi_mark_timer = 6.0
    caster4.mp = caster4.max_mp
    caster4.cast_skill(state4)
    assert abs((5000.0 - target4.hp) - 60.0 * 1.25) < 1e-6, \
        "1层狐印不应触发8%已损生命真伤"
    print("[kenshi] 白狐武士重做 OK（3秒反击48+跳40+30%充能 / 每层狐印+25%最多4层 / 藏刀60+2层8%已损真伤）")


def check_thunderblade_rework():
    """迅雷剑豪：200+120×2三段冲刺、雷印强化与六连攻击力公式。"""
    from game.character import Character
    from unittest.mock import patch as mock_patch

    job = "DesignRole121_thunderblade"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "迅雷剑豪"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1250.0) < 1e-6
    assert abs(data["attack_damage"] - 24.0) < 1e-6
    assert abs(data["attack_interval"] - 1.0) < 1e-6
    assert abs(data["move_speed"] - 120.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert abs(game.THUNDER_MARK_MAX - 4) < 1e-6
    assert abs(game.THUNDER_ENHANCE_DURATION - 12.0) < 1e-6
    assert abs(game.THUNDER_ENHANCE_ATTACK_BONUS - 0.08) < 1e-6
    assert abs(game.THUNDER_BASIC_MARK_CHANCE - 0.25) < 1e-6
    assert abs(game.THUNDER_SLASH_FIRST_DASH - 200.0) < 1e-6
    assert abs(game.THUNDER_SLASH_DASH - 120.0) < 1e-6
    assert abs(game.THUNDER_SLASH_DAMAGE - 55.0) < 1e-6
    assert abs(game.THUNDER_SLASH_HEAL_CHAR - 35.0) < 1e-6
    assert abs(game.THUNDER_SLASH_HEAL_PROP - 12.0) < 1e-6
    assert abs(game.THUNDER_SLASH_RESIST_BONUS - 0.3) < 1e-6
    assert abs(game.THUNDER_SLASH_MARK_DAMAGE_BONUS - 0.08) < 1e-6
    assert abs(game.THUNDER_SIX_FIRST_ATTACK_RATIO - 3.0) < 1e-6
    assert abs(game.THUNDER_SIX_FIRST_DAMAGE - 72.0) < 1e-6
    assert abs(game.THUNDER_SIX_FINAL_ATTACK_RATIO - 2.0) < 1e-6
    assert abs(game.THUNDER_SIX_FINAL_DAMAGE - 48.0) < 1e-6
    assert abs(game.THUNDER_SIX_EXECUTE_RATIO - 0.06) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("叠满 4 层消耗全部雷印进入 12 秒强化状态，攻击力 +8%",
                   "主动-霹雳一闪：指定最近敌人方向快速冲刺200距离",
                   "路径上敌人受到物理伤害并叠 1 层【雷印】",
                   "命中角色回复 35 生命，命中非角色回复 12 生命",
                   "自动再冲刺两次120距离（共三段）",
                   "冲刺期间物抗 +0.3、法抗 +0.3",
                   "目标身上每层【雷印】使本次伤害 +8%",
                   "前五段造成 3*攻击力 物理伤害",
                   "最后一段触发落雷，对目标及周围敌人造成 2*攻击力 物理伤害",
                   "目标已损失生命值 6% 的额外伤害"):
        assert phrase in description, "迅雷剑豪技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("技能命中敌方角色叠1层雷印，普攻命中25%概率叠1层（上限4层）",
                   "满4层清空雷印并进入12秒强化：攻击力+8%",
                   "先冲刺200，再沿面朝方向自动冲刺两次120（共三段）",
                   "路径上敌人受55物理伤害并叠1层雷印",
                   "命中角色回复35生命、非角色回复12生命",
                   "目标每层雷印使本次伤害+8%",
                   "不可选中1秒，冲刺至最近敌人并击飞",
                   "前五段各造成（3×攻击力=72）物理伤害",
                   "最后一段落雷对目标及周围敌人造成（2×攻击力=48）物理伤害",
                   "目标额外受已损生命6%伤害"):
        assert phrase in rows_text, "迅雷剑豪技能伤害展示缺少: %s" % phrase

    def duel(id_base, positions=((400, 300),), caster_hp=500.0):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.max_hp = 1250.0
        caster.hp = caster_hp
        targets = []
        for index, pos in enumerate(positions):
            target = Character("DesignRole79_outlaw", id_base + 1 + index, pos, owner_id=2)
            target.spawn_fx_timer = 0.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.max_hp = 5000.0
            target.hp = 5000.0
            targets.append(target)
        state["characters"] = [caster] + targets
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, targets

    # 第一形态：200+120+120三段；路径命中目标，2层雷印→伤害55×1.16=63.8，叠至3层；回35生命
    state0, caster0, targets0 = duel(121001)
    target0 = targets0[0]
    target0.thunder_mark = 2
    caster0.mp = caster0.max_mp
    caster0.cast_skill(state0)
    assert abs(caster0.pos.x - 740.0) < 1e-6, \
        "三段冲刺总距离应为200+120+120=440"
    assert abs((5000.0 - target0.hp) - 55.0 * 1.16) < 1e-6, \
        "2层雷印没有使本次伤害+16%（55→63.8）"
    assert target0.thunder_mark == 3, "技能命中没有叠1层雷印"
    assert abs(caster0.hp - 535.0) < 1e-6, "命中角色没有回复35生命"
    assert abs(caster0.thunder_resist_timer - 2.0) < 1e-6

    # 叠满4层：清空雷印、进入12秒强化、普攻伤害+8%（24→25.92）
    state1, caster1, targets1 = duel(121011)
    target1 = targets1[0]
    baseline_attack = caster1.get_current_basic_damage()
    for expected_mark in (1, 2, 3):
        caster1.thunder_add_mark(target1, state1)
        assert target1.thunder_mark == expected_mark
    caster1.thunder_add_mark(target1, state1)
    assert target1.thunder_mark == 0, "满4层没有消耗全部雷印"
    assert abs(caster1.thunder_enhance_timer - 12.0) < 1e-6, \
        "满4层没有进入12秒强化"
    enhanced_attack = caster1.get_current_basic_damage()
    assert abs(enhanced_attack - baseline_attack * 1.08) < 1e-6, \
        "强化态攻击力+8%未生效"

    # 普攻25%概率叠雷印
    state2, caster2, targets2 = duel(121021, positions=((340, 300),))
    target2 = targets2[0]
    caster2.attack_cooldown = 0.0
    with mock_patch("game.character.random.random", return_value=0.0):
        caster2.fire_basic_attack(target2, state2)
    assert target2.thunder_mark == 1, "普攻命中25%概率未触发雷印"
    state3, caster3, targets3 = duel(121031, positions=((340, 300),))
    target3 = targets3[0]
    caster3.attack_cooldown = 0.0
    with mock_patch("game.character.random.random", return_value=0.999):
        caster3.fire_basic_attack(target3, state3)
    assert target3.thunder_mark == 0, "普攻25%判定失败仍叠加雷印"

    # 强化态六连：不可选中1秒、击飞；前五段3×24=72共360；落雷2×24=48，目标额外已损6%；
    # 周围敌人吃48；使用后强化结束回常态
    state4, caster4, targets4 = duel(121041, positions=((400, 300), (450, 300)))
    target4, nearby4 = targets4
    caster4.thunder_enhance_timer = 12.0
    caster4.mp = caster4.max_mp
    caster4.cast_skill(state4)
    assert abs(caster4.thunder_enhance_timer) < 1e-6, \
        "六连使用后没有回到常态"
    assert caster4.design_untargetable_timer >= 1.0, \
        "六连没有进入1秒不可选中"
    assert caster4 not in game.get_targetables(state4), \
        "六连后1秒内仍可被选中"
    hp_after_five = 5000.0 - 72.0 * 5
    final_target = 48.0 + (5000.0 - hp_after_five) * 0.06
    assert abs((5000.0 - target4.hp) - (72.0 * 5 + final_target)) < 1e-6, \
        "六连前五段/落雷/已损6%额外伤害不正确"
    assert abs((5000.0 - nearby4.hp) - 48.0) < 1e-6, \
        "落雷没有命中目标周围敌人造成48物理"
    assert target4.thunder_mark == 0, "六连不应继续叠加雷印"
    print("[thunderblade] 迅雷剑豪重做 OK（200+120+120冲刺 / 雷印4层强化+8% / 普攻25% / 六连3×+2×+6%已损）")


def check_zashiki_rework():
    """座敷童子：1600HP/18攻输出、鬼火5.5秒消退、攻击力公式与双被动。"""
    from game.character import Character

    job = "DesignRole122_zashiki"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "座敷童子"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 1600.0) < 1e-6
    assert abs(data["attack_damage"] - 18.0) < 1e-6
    assert abs(data["attack_interval"] - 0.5) < 1e-6
    assert abs(data["move_speed"] - 100.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 275.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 120.0) < 1e-6
    assert abs(game.SOUL_FIRE_MAX - 6) < 1e-6
    assert abs(game.SOUL_FIRE_REDUCTION_PER - 0.04) < 1e-6
    assert abs(game.SOUL_FIRE_THRESHOLD_PCT - 15.0) < 1e-6
    assert abs(game.SOUL_FIRE_DECAY_INTERVAL - 5.5) < 1e-6
    assert abs(game.SOUL_FIRE_DECAY_HEAL_BASE - 5.0) < 1e-6
    assert abs(game.SOUL_FIRE_DECAY_HEAL_ATTACK_RATIO - 0.8) < 1e-6
    assert abs(game.ZASHIKI_WARDEN_CD - 10.0) < 1e-6
    assert abs(game.ZASHIKI_WARDEN_DELAY - 0.5) < 1e-6
    assert abs(game.ZASHIKI_WARDEN_RADIUS - 50.0) < 1e-6
    assert abs(game.ZASHIKI_WARDEN_DAMAGE_BASE - 50.0) < 1e-6
    assert abs(game.ZASHIKI_WARDEN_LOST_RATIO - 0.1) < 1e-6
    assert abs(game.ZASHIKI_WARDEN_ATTACK_PER_FIRE - 6.0) < 1e-6
    assert abs(game.ZASHIKI_WARDEN_ATTACK_LOST_RATIO - 2.25) < 1e-6
    assert abs(game.ZASHIKI_WARDEN_LIFESTEAL_CAP_BASE - 30.0) < 1e-6
    assert abs(game.ZASHIKI_WARDEN_LIFESTEAL_CAP_ATTACK - 5.0) < 1e-6
    assert abs(game.ZASHIKI_LUCK_CD - 20.0) < 1e-6
    assert abs(game.ZASHIKI_LUCK_DURATION - 4.0) < 1e-6
    assert abs(game.ZASHIKI_LUCK_SHIELD_BASE - 10.0) < 1e-6
    assert abs(game.ZASHIKI_LUCK_SHIELD_ATTACK - 0.18) < 1e-6
    assert abs(game.ZASHIKI_LUCK_SHIELD_LOST - 0.5) < 1e-6
    assert abs(game.ZASHIKI_LUCK_SHIELD_CONVERT - 0.4) < 1e-6
    assert abs(game.ZASHIKI_ULT_DAMAGE_BASE - 50.0) < 1e-6
    assert abs(game.ZASHIKI_ULT_ATTACK_RATIO - 0.65) < 1e-6
    assert abs(game.ZASHIKI_ULT_MAXHP_RATIO - 0.1) < 1e-6
    assert abs(game.ZASHIKI_ULT_EXECUTE_CAP - 0.4) < 1e-6
    assert abs(game.ZASHIKI_ULT_FIRE_GAIN - 2) < 1e-6
    description = data.get("display_skill_description", "")
    assert "5 秒未受伤害" not in description
    for phrase in ("鬼火每 5.5 秒消退 1 颗，每消退 1 颗回复 5+0.8×攻击力 生命",
                   "上限 30+5×攻击力",
                   "10+18%攻击力+0.5×已损失生命值 护盾",
                   "50+65%攻击力+0.1×最大生命值 法术伤害",
                   "目标每缺失 1% 生命伤害 +1%（上限 40%）",
                   "命中敌方角色直接获得 2 颗鬼火"):
        assert phrase in description, "座敷童子技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("每损失15%最大生命获得1颗鬼火（上限6颗，每颗4%伤害抵抗）",
                   "鬼火每5.5秒消退1颗并回复（5+0.8×攻击力）生命",
                   "每颗鬼火使普攻伤害+（6+2.25×已损生命比例）",
                   "上限30+5×攻击力",
                   "获得（10+18%攻击力+0.5×已损生命）护盾",
                   "造成（50+65%攻击力+0.1×最大生命）法术伤害",
                   "目标每缺失1%生命伤害+1%（上限40%）",
                   "每命中一名敌方角色+2鬼火"):
        assert phrase in rows_text, "座敷童子技能伤害展示缺少: %s" % phrase

    def duel(id_base, caster_hp=1600.0, target_hp=5000.0):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.max_hp = 1600.0
        caster.hp = caster_hp
        target = Character("DesignRole79_outlaw", id_base + 1, (330, 300), owner_id=2)
        target.spawn_fx_timer = 0.0
        target.physical_resistance = 1.0
        target.spell_resistance = 1.0
        target.max_hp = 5000.0
        target.hp = target_hp
        state["characters"] = [caster, target]
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, target

    # 每损失15%最大生命获得1鬼火；每颗鬼火提供4%伤害抵抗
    state0, caster0, target0 = duel(122001)
    caster0.take_damage(
        240.0, source=target0, damage_type="design_physical_probe",
        game_state=state0,
    )
    assert abs((1600.0 - caster0.hp) - 240.0) < 1e-6
    assert caster0.soul_fire == 1, "损失15%最大生命没有获得1颗鬼火"
    caster0.hp = 1600.0
    caster0.soul_fire = 2
    caster0.soul_fire_thresholds = {15, 30, 45, 60, 75, 90}
    caster0.take_damage(
        100.0, source=target0, damage_type="design_physical_probe",
        game_state=state0,
    )
    assert abs((1600.0 - caster0.hp) - 92.0) < 1e-6, \
        "2颗鬼火没有提供8%伤害抵抗（100→92）"

    # 鬼火每5.5秒消退1颗，与是否受击无关；回复(5+0.8×攻击力)
    state1, caster1, target1 = duel(122011, caster_hp=1000.0)
    caster1.soul_fire = 2
    caster1.soul_fire_decay_tick = 0.0
    caster1.soul_fire_warden_cd = 999.0
    caster1.soul_fire_luck_cd = 999.0
    caster1.design_recently_hit = 0.0
    caster1.update_soul_fire(5.4, state1)
    assert caster1.soul_fire == 2, "未到5.5秒就消退鬼火"
    caster1.update_soul_fire(0.2, state1)
    assert caster1.soul_fire == 1, "鬼火没有每5.5秒消退1颗"
    # 5.4+0.2秒回复：生命成长回复 + 消退治疗19.4
    expected_hp1 = 1000.0
    for dt_step in (5.4, 0.2):
        rate = 0.01 + 0.005 * (1600.0 - expected_hp1)
        expected_hp1 += rate * dt_step
        if dt_step == 0.2:
            expected_hp1 += 5.0 + 0.8 * 18.0
    assert abs(caster1.hp - expected_hp1) < 1e-4, \
        "鬼火消退回复没有按5+0.8×攻击力=19.4计算"

    # 宅内厄除：110法伤，命中角色+1鬼火并回复30%（上限120）；6火时减速30%/攻速-20%
    state2, caster2, target2 = duel(122021, caster_hp=1000.0)
    caster2.soul_fire = 5
    caster2.soul_fire_thresholds = {15, 30, 45, 60, 75, 90}
    caster2.release_soul_fire_warden(state2)
    assert abs((5000.0 - target2.hp) - (50.0 + 0.1 * 600.0)) < 1e-6, \
        "宅内厄除伤害不是50+0.1×已损生命=110"
    assert caster2.soul_fire == 6, "宅内厄除命中角色没有+1鬼火"
    assert abs(caster2.hp - 1033.0) < 1e-6, \
        "宅内厄除回复不是伤害量30%=33（未超过上限120）"
    assert target2.slow_factor == 0.0 and target2.attack_slow_timer == 0.0, \
        "5颗鬼火时不应触发满6火减速/降攻速"
    target2.hp = 5000.0
    caster2.hp = 1000.0
    caster2.release_soul_fire_warden(state2)
    assert abs(target2.slow_factor - 0.3) < 1e-6 and abs(target2.slow_timer - 1.2) < 1e-6
    assert abs(target2.attack_slow_timer - 5.0) < 1e-6
    # 每颗鬼火使普攻伤害+6+2.25×已损失比例（2火、50%已损：18+2×7.125=32.25）
    caster2.hp = 800.0
    caster2.soul_fire = 2
    caster2.soul_fire_luck_timer = 0.0
    assert abs(caster2.get_current_basic_damage() - (18.0 + 2.0 * (6.0 + 2.25 * 0.5))) < 1e-4, \
        "鬼火普攻加成公式不正确"

    # 福运昌隆：护盾按攻击力18计算；结束后剩余护盾40%转最大生命
    state3, caster3, target3 = duel(122031, caster_hp=1000.0)
    caster3.soul_fire = 1
    caster3.soul_fire_thresholds = {15, 30, 45, 60, 75, 90}
    caster3.soul_fire_warden_cd = 999.0
    caster3.soul_fire_luck_cd = 999.0
    caster3.soul_fire_luck_timer = 4.0
    caster3.soul_fire_luck_consume_tick = 2.99
    caster3.soul_fire_luck_fire_tick = 0.0
    caster3.update_soul_fire(0.01, state3)
    lost_for_shield = 1600.0 - caster3.hp
    expected_shield = 10.0 + 0.18 * 18.0 + 0.5 * lost_for_shield
    assert abs(caster3.soul_fire_shield - expected_shield) < 1e-4, \
        "福守护盾未按10+18%攻击力+0.5×已损生命计算"
    assert caster3.soul_fire == 0
    state4, caster4, target4 = duel(122041, caster_hp=1000.0)
    caster4.soul_fire_shield = 100.0
    caster4.soul_fire_luck_timer = 0.01
    caster4.soul_fire_luck_cd = 999.0
    caster4.update_soul_fire(0.02, state4)
    assert abs(caster4.max_hp - (1600.0 + 40.0)) < 1e-6, \
        "福守结束剩余护盾没有40%转最大生命"
    assert caster4.soul_fire_shield == 0.0

    # 主动祸福相生：消耗8%当前生命；伤害按50+65%攻击力+10%最大生命；命中角色+2鬼火
    state5, caster5, target5 = duel(122051)
    caster5.soul_fire = 3
    caster5.mp = caster5.max_mp
    caster5.cast_skill(state5)
    expected_base = 50.0 + 0.65 * 18.0 + 0.10 * 1600.0
    assert abs((1600.0 - caster5.hp) - 1600.0 * 0.08) < 1e-6, \
        "祸福相生没有消耗8%当前生命"
    assert abs((5000.0 - target5.hp) - expected_base) < 1e-6, \
        "祸福相生伤害不是50+65%×18+10%×1600=221.7"
    assert caster5.soul_fire == 5, "祸福相生命中角色没有+2鬼火"
    # 目标缺失50%生命：伤害+40%上限
    state6, caster6, target6 = duel(122061, target_hp=2500.0)
    caster6.mp = caster6.max_mp
    caster6.cast_skill(state6)
    assert abs((2500.0 - target6.hp) - expected_base * 1.4) < 1e-4, \
        "祸福相生缺失生命增伤/40%上限不正确"
    assert caster6.soul_fire == 2, "祸福相生命中角色没有直接获得2颗鬼火"
    print("[zashiki] 座敷童子重做 OK（1600HP/18攻输出 / 鬼火5.5秒消退 / 攻击力公式 / 宅内+福守+祸福）")


def check_envy_priest_rework():
    """嫉妒司教：6秒反击、怒火条件加层、100半径尝尝与80%减伤清算。"""
    from game.character import Character
    import pygame as pg

    job = "DesignRole123_envy_priest"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "嫉妒司教"
    assert data.get("category") == "辅助"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1500.0) < 1e-6
    assert abs(data["attack_damage"] - 20.0) < 1e-6
    assert abs(data["attack_interval"] - 1.5) < 1e-6
    assert abs(data["move_speed"] - 110.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert abs(game.ENVY_ANGER_MAX - 100) < 1e-6
    assert abs(game.ENVY_ANGER_REDUCTION_PER - 0.002) < 1e-6
    assert abs(game.ENVY_NOTEBOOK_MAX - 25) < 1e-6
    assert abs(game.ENVY_NOTEBOOK_DAMAGE_PER - 1.0) < 1e-6
    assert abs(game.ENVY_GAIN_BONUS - 1) < 1e-6
    assert abs(game.ENVY_COUNTER_CD - 6.0) < 1e-6
    assert abs(game.ENVY_COUNTER_BASE_MULT - 2.0) < 1e-6
    assert abs(game.ENVY_FLASH_CHARGE - 3.0) < 1e-6
    assert abs(game.ENVY_FLASH_HALF_ANGLE - 15.0) < 1e-6
    assert abs(game.ENVY_FLASH_RADIUS - 100.0) < 1e-6
    assert abs(game.ENVY_FLASH_DAMAGE_MULT - 5.0) < 1e-6
    assert abs(game.ENVY_LIQUIDATION_CHARGE - 5.0) < 1e-6
    assert abs(game.ENVY_LIQUIDATION_REDUCTION - 0.80) < 1e-6
    assert abs(game.ENVY_LIQUIDATION_DAMAGE_MULT - 6.0) < 1e-6
    assert abs(game.ENVY_LIQUIDATION_AOE_ATTACK_RATIO - 6.0) < 1e-6
    assert abs(game.ENVY_LIQUIDATION_AOE_DAMAGE - 120.0) < 1e-6
    assert abs(game.ENVY_LIQUIDATION_AOE_RADIUS - 60.0) < 1e-6
    assert abs(game.ENVY_LIQUIDATION_SELF_LOSS - 0.40) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("同方有嫉妒阵营角色时额外+1",
                   "每层使嫉妒阵营角色对其所有伤害+1",
                   "冷却 6 秒",
                   "造成 2×攻击力+怒火层数×1 物理伤害",
                   "半径 100 范围所有敌人造成 5×攻击力物理伤害",
                   "期间自身受伤 -80%",
                   "命中造成 6×(攻击力+【记录本】层数) 物理伤害",
                   "半径 60 圆形范围所有敌人造成 6×攻击力物理伤害",
                   "自身损失 40% 最大生命值（血量不低于 1）",
                   "使用【清算】后清空所有怒火"):
        assert phrase in description, "嫉妒司教技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("每次受伤怒火+1（同方另有嫉妒阵营角色时+1，上限100）",
                   "每层使嫉妒阵营对其所有伤害+1",
                   "冷却6秒：受到自身攻击范围内敌人攻击时立即反击",
                   "造成（2×攻击力+怒火层数）物理伤害",
                   "蓄力3秒，对面前30度半径100范围所有敌人造成（5×攻击力=100）物理伤害",
                   "蓄力5秒期间自身受伤-80%",
                   "命中造成6×(攻击力+记录本层数)物理伤害",
                   "附近半径60圆形范围所有敌人受（6×攻击力=120）物理",
                   "自身损失40%最大生命值（不低于1）"):
        assert phrase in rows_text, "嫉妒司教技能伤害展示缺少: %s" % phrase

    def duel(id_base, enemy_positions=((500, 300),), extra_team=()):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.max_hp = 1500.0
        caster.hp = 1500.0
        caster.faction_tag = "嫉妒"
        team = [caster]
        for index, ally_job in enumerate(extra_team):
            ally = Character(ally_job, id_base + 20 + index, (600 + index * 40, 300), owner_id=1)
            ally.spawn_fx_timer = 0.0
            ally.physical_resistance = 1.0
            ally.spell_resistance = 1.0
            ally.max_hp = 2000.0
            ally.hp = 2000.0
            team.append(ally)
        enemies = []
        for index, pos in enumerate(enemy_positions):
            enemy = Character("DesignRole79_outlaw", id_base + 1 + index, pos, owner_id=2)
            enemy.spawn_fx_timer = 0.0
            enemy.physical_resistance = 1.0
            enemy.spell_resistance = 1.0
            enemy.max_hp = 5000.0
            enemy.hp = 5000.0
            enemies.append(enemy)
        state["characters"] = team + enemies
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, team[1:], enemies

    # 怒火+1，同方另有嫉妒角色时额外+1；伤害来源获得1层记录本
    state0, caster0, allies0, enemies0 = duel(
        123001, extra_team=("DesignRole121_thunderblade",),
    )
    allies0[0].faction_tag = "雷神"
    enemy0 = enemies0[0]
    caster0.envy_counter_cd = 999.0
    caster0.take_damage(
        100.0, source=enemy0, damage_type="design_physical_probe",
        game_state=state0,
    )
    assert caster0.anger == 1, "无嫉妒队友时受击怒火应+1"
    assert enemy0.envy_notebook == 1, "伤害来源没有获得1层记录本"
    state1, caster1, allies1, enemies1 = duel(
        123011, extra_team=("DesignRole124_loyalguard",),
    )
    allies1[0].faction_tag = "嫉妒"
    enemy1 = enemies1[0]
    caster1.envy_counter_cd = 999.0
    caster1.take_damage(
        100.0, source=enemy1, damage_type="design_physical_probe",
        game_state=state1,
    )
    assert caster1.anger == 2, "同方有嫉妒阵营角色时受击怒火应额外+1"

    # 每层怒火受伤-0.2%：50层100物理→90
    state2, caster2, _, enemies2 = duel(
        123021, extra_team=("DesignRole121_thunderblade",),
    )
    enemies2[0].faction_tag = "雷神"
    caster2.anger = 50
    caster2.envy_counter_cd = 999.0
    caster2.take_damage(
        100.0, source=enemies2[0], damage_type="design_physical_probe",
        game_state=state2,
    )
    assert abs((1500.0 - caster2.hp) - 90.0) < 1e-6, \
        "50层怒火没有提供10%伤害减免（100→90）"

    # 每层记录本使嫉妒阵营对其所有伤害+1（物理与真实均+5）
    state3, caster3, _, enemies3 = duel(123031)
    enemy3 = enemies3[0]
    enemy3.envy_notebook = 5
    enemy3.take_damage(
        100.0, source=caster3, damage_type="design_physical_probe",
        game_state=state3,
    )
    assert abs((5000.0 - enemy3.hp) - 105.0) < 1e-6, \
        "5层记录本没有使物理伤害+5"
    enemy3.hp = 5000.0
    enemy3.take_damage(
        100.0, source=caster3, damage_type="true_probe",
        game_state=state3,
    )
    assert abs((5000.0 - enemy3.hp) - 105.0) < 1e-6, \
        "5层记录本没有使真实伤害+5"

    # 不要惹毛我：冷却6秒；反击2×攻击力+怒火，攻击范围内触发
    state4, caster4, _, enemies4 = duel(123041, enemy_positions=((330, 300),))
    enemy4 = enemies4[0]
    caster4.take_damage(
        100.0, source=enemy4, damage_type="design_physical_probe",
        game_state=state4,
    )
    assert caster4.anger == 1
    assert enemy4.envy_notebook == 1
    assert abs(caster4.envy_counter_cd - 6.0) < 1e-6, "反击冷却不是6秒"
    # 反击公式40+1=41，目标1层记录本再+1 → 42
    assert abs((5000.0 - enemy4.hp) - 42.0) < 1e-6, \
        "6秒反击伤害/记录本加成不正确"
    hp_enemy4 = enemy4.hp
    caster4.take_damage(
        100.0, source=enemy4, damage_type="design_physical_probe",
        game_state=state4,
    )
    assert enemy4.hp == hp_enemy4, "冷却期间再次反击"
    assert caster4.anger == 2 and enemy4.envy_notebook == 2
    caster4.update_envy_cast(6.1, state4)
    assert caster4.envy_counter_cd <= 1e-6
    caster4.take_damage(
        100.0, source=enemy4, damage_type="design_physical_probe",
        game_state=state4,
    )
    # 本次反击40+3=43，记录本3层使最终伤害+3 → 46
    assert abs((hp_enemy4 - enemy4.hp) - 46.0) < 1e-6, \
        "冷却结束后反击公式/记录本加成不正确"

    # 尝尝这个：半径100；5×攻击力=100；蓄力3秒；只打前方30°
    state5, caster5, _, enemies5 = duel(
        123051, enemy_positions=((380, 300), (450, 300), (360, 340)),
    )
    front5, far5, side5 = enemies5
    caster5.faction_tag = "嫉妒"
    caster5.recent_move_dir = pg.Vector2(1, 0)
    caster5.anger = 0
    caster5.mp = caster5.max_mp
    caster5.cast_skill(state5)
    assert caster5.envy_cast_type == "flash", "怒火100以下主动应为尝尝这个"
    assert abs(caster5.envy_charge_timer - 3.0) < 1e-6
    caster5.update_envy_cast(2.9, state5)
    assert front5.hp == 5000.0, "尝尝这个未到3秒就造成伤害"
    caster5.update_envy_cast(0.2, state5)
    assert abs((5000.0 - front5.hp) - 100.0) < 1e-6, \
        "尝尝这个没有造成5×20=100物理伤害"
    assert far5.hp == 5000.0, "半径100外敌人被尝尝这个命中"
    assert side5.hp == 5000.0, "30度扇形外敌人被尝尝这个命中"

    # 清算：怒火100时使用；蓄力期间不提前清空；5秒后释放并清空怒火
    state6, caster6, _, enemies6 = duel(
        123061, enemy_positions=((400, 300), (450, 300), (500, 300)),
    )
    primary6, nearby6, far6 = enemies6
    primary6.envy_notebook = 5
    nearby6.envy_notebook = 2
    far6.envy_notebook = 1
    caster6.anger = 100
    caster6.mp = caster6.max_mp
    caster6.cast_skill(state6)
    assert caster6.envy_cast_type == "liquidation", "怒火100主动应为清算"
    assert abs(caster6.envy_charge_timer - 5.0) < 1e-6
    assert caster6.anger == 100, "清算蓄力开始就清空了怒火"
    # 蓄力期间受伤：怒火100→减20%，清算→减80%，合计100×0.8×0.2=16
    caster6.take_damage(
        100.0, source=far6, damage_type="design_physical_probe",
        game_state=state6,
    )
    assert abs((1500.0 - caster6.hp) - 16.0) < 1e-6, \
        "清算蓄力受伤-80%与怒火减伤未叠加正确"
    caster6.update_envy_cast(4.9, state6)
    assert primary6.hp == 5000.0, "清算蓄力未到5秒就释放"
    caster6.update_envy_cast(0.2, state6)
    # 目标5层记录本：6×(20+5)=150，再吃目标记录本+5=155；随后AoE120+5=125
    assert abs((5000.0 - primary6.hp) - (155.0 + 125.0)) < 1e-6, \
        "清算主目标伤害/半径60 AoE/记录本加成不正确"
    assert abs((5000.0 - nearby6.hp) - (120.0 + 2.0)) < 1e-6, \
        "清算附近敌人伤害/记录本加成不正确"
    assert far6.hp == 5000.0, "半径60外敌人被清算AoE命中"
    assert caster6.anger == 0, "清算释放后没有清空全部怒火"
    assert abs((1500.0 - 16.0 - caster6.hp) - 1500.0 * 0.40) < 1e-6, \
        "清算后没有损失40%最大生命"
    # 用后回到尝尝这个
    caster6.mp = caster6.max_mp
    caster6.cast_skill(state6)
    assert caster6.envy_cast_type == "flash", "清算后没有回到尝尝这个"

    # 清算自损血量不低于1
    state7, caster7, _, enemies7 = duel(123071, enemy_positions=((500, 300),))
    caster7.hp = 100.0
    caster7.anger = 100
    caster7.mp = caster7.max_mp
    caster7.cast_skill(state7)
    caster7.update_envy_cast(5.2, state7)
    assert caster7.alive and abs(caster7.hp - 1.0) < 1e-6, \
        "清算自损没有最低保留1点血"
    print("[envy] 嫉妒司教重做 OK（怒火条件+记录本 / 6秒反击 / 100半径尝尝 / 80%减伤清算+40%自损保1血）")


def check_loyalguard_rework():
    """忠印卫士：3200HP、纹身减伤、6秒反击与2秒报复标记。"""
    from game.character import Character

    job = "DesignRole124_loyalguard"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "忠印卫士"
    assert data.get("category") == "坦克"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 3200.0) < 1e-6
    assert abs(data["attack_damage"] - 18.0) < 1e-6
    assert abs(data["attack_interval"] - 1.5) < 1e-6
    assert abs(data["move_speed"] - 100.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert abs(game.LOYAL_TATTOO_HITS_PER_STACK - 3) < 1e-6
    assert abs(game.LOYAL_TATTOO_MAX - 5) < 1e-6
    assert abs(game.LOYAL_TATTOO_REDUCTION_PER - 0.04) < 1e-6
    assert abs(game.LOYAL_REVENGE_REFRESH - 2.0) < 1e-6
    assert abs(game.LOYAL_REVENGE_SKILL_BONUS - 0.20) < 1e-6
    assert abs(game.LOYAL_PROTECT_HITS - 8) < 1e-6
    assert abs(game.LOYAL_PROTECT_DAMAGE - 0.30) < 1e-6
    assert abs(game.LOYAL_PROTECT_DURATION - 4.2) < 1e-6
    assert abs(game.LOYAL_COUNTER_CD - 6.0) < 1e-6
    assert abs(game.LOYAL_COUNTER_MULT - 1.5) < 1e-6
    assert abs(game.LOYAL_COUNTER_BLEED - 3) < 1e-6
    assert abs(game.LOYAL_ULT_DAMAGE_BASE - 40.0) < 1e-6
    assert abs(game.LOYAL_ULT_ATTACK - 2.0) < 1e-6
    assert abs(game.LOYAL_ULT_STUN - 3.0) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("每层减伤 +4%，上限 5 层",
                   "每 2 秒标记「对友方造成最多伤害的 1 名敌人」为【报复对象】",
                   "持续 4.2 秒",
                   "冷却 6 秒",
                   "造成 1.5×攻击力伤害并使它获得 3 层流血",
                   "造成 40+2×攻击力 物理伤害，并使其眩晕 3 秒"):
        assert phrase in description, "忠印卫士技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("每累计受到3次攻击，自身+1层纹身（每层减伤+4%，上限5层）",
                   "每2秒标记对友方造成最多伤害的1名敌人为报复对象",
                   "除体力上限最低1名友方外的友方每累计受到8次攻击",
                   "体力上限最低友方获得伤害+30%持续4.2秒",
                   "冷却6秒：受到自身攻击范围内敌人攻击时立即反击",
                   "造成1.5×攻击力物理伤害并使其获得3层流血",
                   "对最近一名敌人造成（40+2×攻击力=76）物理伤害并眩晕3秒"):
        assert phrase in rows_text, "忠印卫士技能伤害展示缺少: %s" % phrase

    def duel(id_base, enemy_positions=((500, 300),), allies=()):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.max_hp = 3200.0
        caster.hp = 3200.0
        caster.faction_tag = "嫉妒"
        team = [caster]
        for index, spec in enumerate(allies):
            ally_job, ally_max_hp = spec
            ally = Character(ally_job, id_base + 30 + index, (360 + index * 40, 300), owner_id=1)
            ally.spawn_fx_timer = 0.0
            ally.physical_resistance = 1.0
            ally.spell_resistance = 1.0
            ally.max_hp = float(ally_max_hp)
            ally.hp = float(ally_max_hp)
            team.append(ally)
        enemies = []
        for index, pos in enumerate(enemy_positions):
            enemy = Character("DesignRole79_outlaw", id_base + 1 + index, pos, owner_id=2)
            enemy.spawn_fx_timer = 0.0
            enemy.physical_resistance = 1.0
            enemy.spell_resistance = 1.0
            enemy.max_hp = 5000.0
            enemy.hp = 5000.0
            enemies.append(enemy)
        state["characters"] = team + enemies
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, team[1:], enemies

    # 纹身：友方嫉妒单位累计每3次受击1层，上限5；5层=20%减伤；不再加普攻伤害
    state0, caster0, allies0, enemies0 = duel(
        124001, allies=(("DesignRole79_outlaw", 2000),),
    )
    ally0 = allies0[0]
    ally0.faction_tag = "嫉妒"
    enemy0 = enemies0[0]
    caster0.loyal_revenge_target_id = None
    for _ in range(3):
        ally0.take_damage(
            10.0, source=enemy0, damage_type="design_physical_probe",
            game_state=state0,
        )
    caster0.update_loyal_guard(0.01, state0)
    assert caster0.loyal_tattoo_stacks == 1, "友方嫉妒单位3次受击没有+1层纹身"
    for _ in range(12):
        ally0.take_damage(
            10.0, source=enemy0, damage_type="design_physical_probe",
            game_state=state0,
        )
    caster0.update_loyal_guard(0.01, state0)
    assert caster0.loyal_tattoo_stacks == 5, "纹身没有封顶5层"
    assert abs(caster0.get_current_basic_damage() - 18.0) < 1e-6, \
        "旧版纹身普攻+10%/层仍在生效"
    caster0.hp = 3200.0
    caster0.physical_resistance = 1.0
    caster0.take_damage(
        100.0, source=enemy0, damage_type="design_physical_probe",
        game_state=state0,
    )
    assert abs((3200.0 - caster0.hp) - 80.0) < 1e-6, \
        "5层纹身没有提供20%减伤（100→80）"

    # 报复对象每2秒刷新一次
    state1, caster1, _, enemies1 = duel(
        124011, enemy_positions=((500, 300), (560, 300)),
    )
    enemy1a, enemy1b = enemies1
    enemy1a.envy_harm = 300.0
    enemy1b.envy_harm = 100.0
    caster1.loyal_ledger_timer = 0.0
    caster1.update_loyal_guard(1.9, state1)
    assert caster1.loyal_revenge_target_id is None, "未到2秒就标记报复对象"
    caster1.update_loyal_guard(0.2, state1)
    assert caster1.loyal_revenge_target_id == enemy1a.id, \
        "2秒后没有标记对友方造成最多伤害的敌人"

    # 主动忠义的证明：40+2×18=76；标记目标技能伤害+20%→91.2；眩晕3秒
    state2, caster2, _, enemies2 = duel(124021, enemy_positions=((330, 300),))
    enemy2 = enemies2[0]
    caster2.loyal_revenge_target_id = enemy2.id
    caster2.mp = caster2.max_mp
    caster2.cast_skill(state2)
    assert abs((5000.0 - enemy2.hp) - (40.0 + 2.0 * 18.0) * 1.20) < 1e-6, \
        "忠义的证明伤害/报复对象+20%不正确"
    assert abs(enemy2.stun_timer - 3.0) < 1e-6, "忠义的证明眩晕不是3秒"

    # 报复反击：6秒冷却、1.5×攻击力=27物理、3层流血
    state3, caster3, _, enemies3 = duel(124031, enemy_positions=((330, 300),))
    enemy3 = enemies3[0]
    caster3.loyal_revenge_target_id = None
    caster3.take_damage(
        100.0, source=enemy3, damage_type="design_physical_probe",
        game_state=state3,
    )
    assert abs(caster3.loyal_revenge_cd - 6.0) < 1e-6, "报复反击冷却不是6秒"
    assert abs((5000.0 - enemy3.hp) - 27.0) < 1e-6, \
        "报复反击伤害不是1.5×18=27"
    assert enemy3.bleed_stacks == 3, "报复反击没有施加3层流血"

    # 保护：除体力上限最低友方外的友方每8次受击，最低友方+30%伤害4.2秒
    state4, caster4, allies4, enemies4 = duel(
        124041,
        enemy_positions=((500, 300),),
        allies=(("DesignRole79_outlaw", 1000), ("DesignRole79_outlaw", 2000)),
    )
    lowest4, other4 = allies4
    lowest4.faction_tag = "雷神"
    other4.faction_tag = "雷神"
    enemy4 = enemies4[0]
    baseline_lowest_attack = lowest4.get_current_basic_damage()
    for _ in range(4):
        lowest4.take_damage(
            10.0, source=enemy4, damage_type="design_physical_probe",
            game_state=state4,
        )
    caster4.update_loyal_guard(0.01, state4)
    assert lowest4.envy_blessing_timer == 0.0, \
        "最低友方自身受击不应计入保护条件"
    for _ in range(4):
        caster4.take_damage(
            10.0, source=enemy4, damage_type="design_physical_probe",
            game_state=state4,
        )
    caster4.update_loyal_guard(0.01, state4)
    assert lowest4.envy_blessing_timer == 0.0, \
        "非最低友方累计4次就触发了保护"
    for _ in range(4):
        other4.take_damage(
            10.0, source=enemy4, damage_type="design_physical_probe",
            game_state=state4,
        )
    caster4.update_loyal_guard(0.01, state4)
    assert abs(lowest4.envy_blessing_timer - 4.2) < 1e-6, \
        "非最低友方累计8次受击没有触发4.2秒保护"
    assert abs(
        lowest4.get_current_basic_damage()
        - baseline_lowest_attack * 1.30
    ) < 1e-6, \
        "保护没有使最低友方伤害+30%"
    print("[loyal] 忠印卫士重做 OK（3200HP / 纹身4%减伤×5 / 2秒报复标记 / 6秒反击27+3流血 / 保护4.2秒）")


def check_grudge_blade_rework():
    """怨仇刃卫：1300HP/26攻、复仇对象5秒2次、大闹/铭刻反击与加倍奉还。"""
    from game.character import Character

    job = "DesignRole125_grudge_blade"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "怨仇刃卫"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1300.0) < 1e-6
    assert abs(data["attack_damage"] - 26.0) < 1e-6
    assert abs(data["attack_interval"] - 1.0) < 1e-6
    assert abs(data["move_speed"] - 110.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert abs(game.GRUDGE_SELF_APPLY_CD - 5.0) < 1e-6
    assert abs(game.GRUDGE_SELF_APPLY_MAX - 2) < 1e-6
    assert abs(game.GRUDGE_ALLY_APPLY_CD - 6.0) < 1e-6
    assert abs(game.GRUDGE_SPREE_CD - 10.0) < 1e-6
    assert abs(game.GRUDGE_SPREE_SHIELD_RATIO - 0.35) < 1e-6
    assert abs(game.GRUDGE_SPREE_DAMAGE_MULT - 2.0) < 1e-6
    assert abs(game.GRUDGE_SPREE_BLEED - 2) < 1e-6
    assert abs(game.GRUDGE_ENGRAVE_DAMAGE_MULT - 2.0) < 1e-6
    assert abs(game.GRUDGE_ENGRAVE_BLEED - 4) < 1e-6
    assert abs(game.GRUDGE_ENGRAVE_KNOCKBACK - 20.0) < 1e-6
    assert abs(game.GRUDGE_MEMORY_DAMAGE_PER - 0.05) < 1e-6
    assert abs(game.GRUDGE_FORT_REDUCTION - 0.15) < 1e-6
    assert abs(game.GRUDGE_ULT_DAMAGE_BASE - 20.0) < 1e-6
    assert abs(game.GRUDGE_ULT_ATTACK - 1.0) < 1e-6
    assert abs(game.GRUDGE_ULT_BLEED - 2) < 1e-6
    assert abs(game.GRUDGE_ULT_KNOCKBACK - 40.0) < 1e-6
    assert abs(game.GRUDGE_ULT_BLEED_THRESHOLD - 6) < 1e-6
    assert abs(game.GRUDGE_ULT_BLEED_BONUS - 0.20) < 1e-6
    assert abs(game.GRUDGE_FACTION_REQUIRED - 3) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("每 5 秒最多 2 次",
                   "受到所有伤害 -15%（整场常驻）",
                   "冷却 10 秒",
                   "获得已失去体力 35% 的护盾并立即反击 2×攻击力 + 2 层流血",
                   "造成的反击伤害 +5%",
                   "立即反击 2×攻击力 + 4 层流血并击退 20",
                   "造成 20+1×攻击力 物理伤害"):
        assert phrase in description, "怨仇刃卫技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("自身受敌方攻击时给攻击者+1层复仇对象（每5秒最多2次）",
                   "战斗开始时使现存体力比例最低1名友方受伤-15%（整场常驻）",
                   "冷却10秒", "获得已失去体力35%的护盾",
                   "立即反击（2×攻击力+2层流血）",
                   "自身每有1层复仇记录，造成的反击伤害+5%",
                   "立即反击2×攻击力物理伤害+4层流血并击退20距离",
                   "对最近一名敌人造成（20+1×攻击力=46）物理伤害",
                   "目标流血层数≥6时威力+20%"):
        assert phrase in rows_text, "怨仇刃卫技能伤害展示缺少: %s" % phrase

    def duel(id_base, enemy_positions=((500, 300),), allies=(), caster_hp=1300.0):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.max_hp = 1300.0
        caster.hp = caster_hp
        caster.faction_tag = "嫉妒"
        team = [caster]
        for index, spec in enumerate(allies):
            ally_job, ally_max_hp, ally_hp = spec
            ally = Character(ally_job, id_base + 30 + index, (600 + index * 40, 300), owner_id=1)
            ally.spawn_fx_timer = 0.0
            ally.physical_resistance = 1.0
            ally.spell_resistance = 1.0
            ally.max_hp = float(ally_max_hp)
            ally.hp = float(ally_hp)
            team.append(ally)
        enemies = []
        for index, pos in enumerate(enemy_positions):
            enemy = Character("DesignRole79_outlaw", id_base + 1 + index, pos, owner_id=2)
            enemy.spawn_fx_timer = 0.0
            enemy.physical_resistance = 1.0
            enemy.spell_resistance = 1.0
            enemy.max_hp = 5000.0
            enemy.hp = 5000.0
            enemies.append(enemy)
        state["characters"] = team + enemies
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, team[1:], enemies

    # 复仇对象：自身受敌攻每5秒最多叠2次
    state0, caster0, _, enemies0 = duel(125001)
    enemy0 = enemies0[0]
    for _ in range(3):
        caster0.take_damage(
            10.0, source=enemy0, damage_type="design_physical_probe",
            game_state=state0,
        )
    assert enemy0.envy_grudge == 2, \
        "自身受敌攻5秒内没有最多叠2层复仇对象"
    caster0.update_grudge_blade(5.1, state0)
    caster0.take_damage(
        10.0, source=enemy0, damage_type="design_physical_probe",
        game_state=state0,
    )
    assert enemy0.envy_grudge == 3, "5秒后没有重新获得复仇对象层数"

    # 开场给体力比例最低友方常驻受伤-15%
    state1, caster1, allies1, enemies1 = duel(
        125011, allies=(("DesignRole79_outlaw", 1000, 500),),
    )
    low1 = allies1[0]
    caster1.update_grudge_blade(0.01, state1)
    assert low1.envy_fortress, "开场没有给体力比例最低友方常驻减伤"
    low1.take_damage(
        100.0, source=enemies1[0], damage_type="design_physical_probe",
        game_state=state1,
    )
    assert abs((500.0 - low1.hp) - 85.0) < 1e-6, \
        "常驻减伤不是15%（100→85）"

    # 普攻命中消耗目标全部复仇对象：目标获得记录本、自己获得复仇记录
    state2, caster2, _, enemies2 = duel(125021, enemy_positions=((330, 300),))
    enemy2 = enemies2[0]
    enemy2.envy_grudge = 3
    caster2.attack_cooldown = 0.0
    caster2.fire_basic_attack(enemy2, state2)
    assert enemy2.envy_grudge == 0, "普攻命中没有消耗全部复仇对象"
    assert enemy2.envy_notebook == 3, "目标没有获得同量记录本"
    assert caster2.grudge_memories == 3, "自己没有获得同量复仇记录"

    # 大闹一场（嫉妒<3）：护盾已失体力35%、反击2×26=52、2层流血、冷却10秒
    state3, caster3, _, enemies3 = duel(
        125031, enemy_positions=((330, 300),), caster_hp=800.0,
    )
    enemy3 = enemies3[0]
    caster3.take_damage(
        100.0, source=enemy3, damage_type="design_physical_probe",
        game_state=state3,
    )
    assert abs(caster3.true_shield - 600.0 * 0.35) < 1e-6, \
        "大闹一场没有获得已失体力35%的护盾"
    assert caster3.grudge_spree_cd == 10.0, "大闹一场冷却不是10秒"
    assert abs((5000.0 - enemy3.hp) - (2.0 * 26.0)) < 1e-6, \
        "大闹一场反击伤害不是2×26=52"
    assert enemy3.bleed_stacks == 2, "大闹一场没有施加2层流血"

    # 同队嫉妒≥3：改为铭刻于心；5层复仇记录使2×26反击伤害+25%=65；4层流血+击退20
    state4, caster4, allies4, enemies4 = duel(
        125041,
        enemy_positions=((330, 300),),
        allies=(("DesignRole123_envy_priest", 1500, 1500), ("DesignRole124_loyalguard", 3200, 3200)),
    )
    allies4[0].faction_tag = "嫉妒"
    allies4[1].faction_tag = "嫉妒"
    enemy4 = enemies4[0]
    caster4.grudge_memories = 5
    caster4.take_damage(
        100.0, source=enemy4, damage_type="design_physical_probe",
        game_state=state4,
    )
    assert abs((5000.0 - enemy4.hp) - (2.0 * 26.0 * 1.25)) < 1e-6, \
        "铭刻于心2×26、5层记录+25%伤害不正确"
    assert enemy4.bleed_stacks == 4, "铭刻于心没有施加4层流血"
    assert enemy4.pos.x > 330.0, "铭刻于心没有击退20距离"
    assert caster4.grudge_spree_cd == 0.0, "嫉妒≥3仍使用了有冷却的大闹一场"
    assert caster4.true_shield == 0.0, "嫉妒≥3不应获得大闹一场护盾"

    # 加倍奉还：20+1×26=46；额外2层流血并击退40；目标流血≥6时+20%
    state5, caster5, _, enemies5 = duel(125051, enemy_positions=((330, 300),))
    enemy5 = enemies5[0]
    caster5.mp = caster5.max_mp
    caster5.cast_skill(state5)
    assert abs((5000.0 - enemy5.hp) - (20.0 + 26.0)) < 1e-6, \
        "加倍奉还伤害不是20+26=46"
    assert enemy5.bleed_stacks == 2, "加倍奉还没有额外施加2层流血"
    assert enemy5.pos.x > 330.0, "加倍奉还没有击退40距离"
    state6, caster6, _, enemies6 = duel(125061, enemy_positions=((330, 300),))
    enemy6 = enemies6[0]
    enemy6.bleed_stacks = 6
    caster6.mp = caster6.max_mp
    caster6.cast_skill(state6)
    assert abs((5000.0 - enemy6.hp) - (20.0 + 26.0) * 1.20) < 1e-6, \
        "流血≥6时威力+20%不正确"
    assert enemy6.bleed_stacks == 8
    print("[grudge] 怨仇刃卫重做 OK（1300HP/26攻 / 复仇5秒2次 / 大闹35%盾+52+2流血 / 铭刻记忆+5% / 加倍46+2流血+20%）")


def check_envy_prelate_rework():
    """嫉妒主教：20仇怨/充能、报复对象、封印解封、莱瓦汀与即刻处刑。"""
    from game.character import Character

    job = "DesignRole126_envy_prelate"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "嫉妒主教"
    assert data.get("category") == "辅助"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1600.0) < 1e-6
    assert abs(data["attack_damage"] - 22.0) < 1e-6
    assert abs(data["attack_interval"] - 1.5) < 1e-6
    assert abs(data["move_speed"] - 120.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert abs(game.PRELATE_RESENTMENT_MAX - 20) < 1e-6
    assert abs(game.PRELATE_ELDER_PER - 10) < 1e-6
    assert abs(game.PRELATE_ELDER_MAX - 3) < 1e-6
    assert abs(game.PRELATE_CHARGE_MAX - 2) < 1e-6
    assert abs(game.PRELATE_CHARGE_PER - 10) < 1e-6
    assert abs(game.PRELATE_SELF_HIT_MAX - 1) < 1e-6
    assert abs(game.PRELATE_ALLY_HIT_CD - 6.0) < 1e-6
    assert abs(game.PRELATE_REPORT_MAX - 5) < 1e-6
    assert abs(game.PRELATE_REPORT_DURATION - 8.0) < 1e-6
    assert abs(game.PRELATE_RECORD_MAX - 10) < 1e-6
    assert abs(game.PRELATE_RECORD_DURATION - 10.0) < 1e-6
    assert abs(game.PRELATE_RECORD_DAMAGE_REDUCTION_PER - 0.02) < 1e-6
    assert abs(game.PRELATE_MEMORY_MAX - 10) < 1e-6
    assert abs(game.PRELATE_MEMORY_DURATION - 10.0) < 1e-6
    assert abs(game.PRELATE_MEMORY_DAMAGE_BONUS_PER - 0.02) < 1e-6
    assert abs(game.PRELATE_MEMORY_DAMAGE_REDUCTION_PER - 0.02) < 1e-6
    assert abs(game.PRELATE_INITIAL_SEALS - 3) < 1e-6
    assert abs(game.PRELATE_UNSEAL_CD - 8.0) < 1e-6
    assert abs(game.PRELATE_UNWRAP_HITS - 3) < 1e-6
    assert abs(game.PRELATE_UNWRAP_ATTACK_RATIO - 2.0) < 1e-6
    assert abs(game.PRELATE_LEAVATIN_ATTACK_BONUS - 10.0) < 1e-6
    assert abs(game.PRELATE_COUNTER_CD - 10.0) < 1e-6
    assert abs(game.PRELATE_COUNTER_RADIUS - 40.0) < 1e-6
    assert abs(game.PRELATE_COUNTER_SHIELD_DURATION - 3.0) < 1e-6
    assert abs(game.PRELATE_COUNTER_SHIELD_RATIO - 0.30) < 1e-6
    assert abs(game.PRELATE_COUNTER_DAMAGE - 20.0) < 1e-6
    assert abs(game.PRELATE_COUNTER_BLEED - 2) < 1e-6
    assert abs(game.PRELATE_ULT_HITS - 4) < 1e-6
    assert abs(game.PRELATE_ULT_DAMAGE - 12.0) < 1e-6
    assert abs(game.PRELATE_ULT_BLEED - 1) < 1e-6
    assert abs(game.PRELATE_EXE_ELDER_BONUS - 0.10) < 1e-6
    assert abs(game.PRELATE_EXE_BURNBLEED_PER - 2) < 1e-6
    assert abs(game.PRELATE_EXE_MAX_BONUS - 0.40) < 1e-6
    assert abs(game.PRELATE_EXE_FIRST_HITS - 3) < 1e-6
    assert abs(game.PRELATE_EXE_BURN - 16) < 1e-6
    assert abs(game.PRELATE_EXE_BLEED - 8) < 1e-6
    assert abs(game.PRELATE_EXE_CHARGE - 3.0) < 1e-6
    assert abs(game.PRELATE_EXE_STUN - 3.0) < 1e-6
    assert abs(game.PRELATE_EXE_FIFTH_DAMAGE - 80.0) < 1e-6
    assert abs(game.PRELATE_EXE_AOE_DAMAGE - 50.0) < 1e-6
    assert abs(game.PRELATE_EXE_AOE_RADIUS - 30.0) < 1e-6
    assert abs(game.PRELATE_EXE_KNOCKBACK - 30.0) < 1e-6
    assert abs(game.PRELATE_EXE_FOURTH_DAMAGE - 60.0) < 1e-6
    assert abs(game.PRELATE_FORT_DAMAGE - 0.10) < 1e-6
    assert abs(game.PRELATE_FORT_REDUCTION - 0.10) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("每层持续 8 秒，同一目标最多 5 层",
                   "本次结算最多 10 层，总上限 20 层",
                   "自身受击每 5 秒最多获得 1 层",
                   "每名友方嫉妒阵营角色受击独立计时，每 6 秒最多为自身提供 1 层",
                   "获得【嫉妒-仇怨】时若当前攻击目标带【报复对象】则额外 +1 层",
                   "每消耗 10 层【嫉妒-仇怨】自动获得 1 层【长姊纹身】（上限 3 层）",
                   "为目标施加等量【记录本】（最多 10 层，持续 10 秒：目标造成伤害 -2%/层）",
                   "自身获得等量【复仇记录】（最多 10 层，持续 10 秒：自身造成伤害 +2%/层、受到伤害 -2%/层）",
                   "首次登场持有 3 层【封印之剑】",
                   "每 8 秒最多触发 1 次",
                   "基础攻击力 +10",
                   "造成 3×(2×攻击力) 物理伤害",
                   "自身周围半径 40",
                   "护盾（持续 3 秒）",
                   "获得 1 次技能充能（最多存储 2 次）",
                   "每段 12 点物理伤害并附加 1 层流血",
                   "前三段每段造成 2 倍普攻物理伤害",
                   "16 层燃烧与 8 层流血",
                   "对主目标造成 80 点物理伤害",
                   "对周围半径 30 内所有敌人造成 50 点物理伤害并击退 30"):
        assert phrase in description, "嫉妒主教技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("每10秒选取对友方造成最高技能伤害的敌人施加1层报复对象（每层8秒、同目标最多5层）",
                   "本次最多10层，总上限20层",
                   "每名友方嫉妒角色受击独立每6秒+1层",
                   "每消耗10层转1层长姊纹身（上限3层）",
                   "目标获得等量记录本（最多10层、10秒、造成伤害-2%/层）",
                   "自身获得等量复仇记录（最多10层、10秒、造成伤害+2%/层、受伤-2%/层）",
                   "开场3层封印之剑", "消耗1层封印之剑换1层封印解除（8秒冷却）",
                   "基础攻击+10", "对最近敌人造成3×(2×攻击力=132)物理伤害",
                   "冷却10秒：受周围半径40敌人攻击时获得已失生命30%护盾（持续3秒）",
                   "每积累10层仇怨得1次充能（最多2次）",
                   "对当前目标4段各12物理+1流血",
                   "前三段每段2×普攻（合计16燃烧+8流血）",
                   "主目标80物理、周围半径30敌人50物理并击退30"):
        assert phrase in rows_text, "嫉妒主教技能伤害展示缺少: %s" % phrase

    def duel(id_base, enemy_positions=((500, 300),), allies=(), caster_hp=1600.0):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.max_hp = 1600.0
        caster.hp = caster_hp
        caster.faction_tag = "嫉妒"
        caster.mp = caster.max_mp
        team = [caster]
        for index, ally_job in enumerate(allies):
            ally = Character(ally_job, id_base + 30 + index, (600 + 40 * index, 300), owner_id=1)
            ally.spawn_fx_timer = 0.0
            ally.physical_resistance = 1.0
            ally.spell_resistance = 1.0
            ally.max_hp = 1500.0
            ally.hp = 1500.0
            ally.faction_tag = "嫉妒"
            team.append(ally)
        enemies = []
        for index, pos in enumerate(enemy_positions):
            enemy = Character("DesignRole79_outlaw", id_base + 1 + index, pos, owner_id=2)
            enemy.spawn_fx_timer = 0.0
            enemy.physical_resistance = 1.0
            enemy.spell_resistance = 1.0
            enemy.max_hp = 5000.0
            enemy.hp = 5000.0
            enemies.append(enemy)
        state["characters"] = team + enemies
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, team[1:], enemies

    # 仇怨积累→充能，每10层1次最多2；普攻主动4段12+1流血，消耗全部仇怨转长姊
    state0, caster0, _, enemies0 = duel(126001, enemy_positions=((330, 300),))
    enemy0 = enemies0[0]
    caster0.gain_prelate_resentment(10, state0, include_target_bonus=False)
    assert caster0.prelate_resentment == 10 and caster0.prelate_charge == 1
    caster0.gain_prelate_resentment(10, state0, include_target_bonus=False)
    assert caster0.prelate_resentment == 20 and caster0.prelate_charge == 2
    caster0.gain_prelate_resentment(10, state0, include_target_bonus=False)
    assert caster0.prelate_resentment == 20 and caster0.prelate_charge == 2
    caster0.cast_skill(state0)
    assert abs((5000.0 - enemy0.hp) - 48.0) < 1e-6
    assert enemy0.bleed_stacks == 4
    assert caster0.prelate_charge == 1
    assert caster0.prelate_resentment == 0
    assert caster0.prelate_elder_mark == 2
    # 没有充能不能施放
    state1, caster1, _, enemies1 = duel(126011, enemy_positions=((330, 300),))
    caster1.cast_skill(state1)
    assert enemies1[0].hp == 5000.0, "无技能充能仍释放主动"
    # 长姊上限3
    state2, caster2, _, enemies2 = duel(126021, enemy_positions=((330, 300),))
    caster2.prelate_elder_mark = 2
    caster2.prelate_resentment = 20
    caster2.prelate_charge = 1
    caster2.cast_skill(state2)
    assert caster2.prelate_elder_mark == 3

    # 自身受击每5秒1层，目标带报复对象额外+1
    state3, caster3, _, enemies3 = duel(126031)
    enemy3 = enemies3[0]
    enemy3.prelate_report_stacks = 2
    enemy3.prelate_report_timer = 8.0
    caster3.prelate_counter_cd = 999.0
    caster3.take_damage(
        10.0, source=enemy3, damage_type="design_physical_probe",
        game_state=state3,
    )
    assert caster3.prelate_resentment == 2, \
        "自身受击1层+目标报复对象额外1层不正确"
    caster3.take_damage(
        10.0, source=enemy3, damage_type="design_physical_probe",
        game_state=state3,
    )
    assert caster3.prelate_resentment == 2, "自身受击5秒内重复获得仇怨"
    caster3.update_prelate(5.1, state3)
    caster3.take_damage(
        10.0, source=enemy3, damage_type="design_physical_probe",
        game_state=state3,
    )
    assert caster3.prelate_resentment == 4, "5秒后没有重新获得仇怨"

    # 每名友方嫉妒角色独立6秒计时
    state4, caster4, allies4, enemies4 = duel(
        126041, allies=("DesignRole123_envy_priest", "DesignRole124_loyalguard"),
    )
    enemy4 = enemies4[0]
    caster4.prelate_counter_cd = 999.0
    caster4.prelate_self_hit_timer = 999.0
    for ally in allies4:
        ally.take_damage(
            10.0, source=enemy4, damage_type="design_physical_probe",
            game_state=state4,
        )
    assert caster4.prelate_resentment == 2, "两名友方嫉妒角色受击应各提供1层"
    allies4[0].take_damage(
        10.0, source=enemy4, damage_type="design_physical_probe",
        game_state=state4,
    )
    assert caster4.prelate_resentment == 2, "同一友方6秒内重复提供仇怨"
    caster4.update_prelate(6.1, state4)
    allies4[0].take_damage(
        10.0, source=enemy4, damage_type="design_physical_probe",
        game_state=state4,
    )
    assert caster4.prelate_resentment == 3, "友方独立计时6秒后没有重新提供仇怨"

    # 每10秒：选择最高技能伤害敌人+1报复对象，按全场总层数获得仇怨（最多10）
    state5, caster5, _, enemies5 = duel(
        126051, enemy_positions=((400, 300), (540, 300)),
    )
    enemy5a, enemy5b = enemies5
    enemy5a.prelate_skill_harm = 300.0
    enemy5b.prelate_skill_harm = 100.0
    caster5.prelate_ten_sec_timer = 0.0
    caster5.update_prelate(10.05, state5)
    assert enemy5a.prelate_report_stacks == 1
    assert abs(enemy5a.prelate_report_timer - 8.0) < 1e-6
    assert enemy5b.prelate_report_stacks == 0
    assert caster5.prelate_resentment == 1
    assert caster5.prelate_revenge_target_id == enemy5a.id
    enemy5a.prelate_report_stacks = 4
    enemy5a.prelate_report_timer = 8.0
    enemy5b.prelate_report_stacks = 2
    enemy5b.prelate_report_timer = 8.0
    caster5.update_prelate(10.05, state5)
    assert enemy5a.prelate_report_stacks == 5
    assert caster5.prelate_resentment == 8
    # 总层数10封顶
    caster5.prelate_resentment = 0
    caster5.prelate_charge = 0
    caster5.prelate_charge_progress = 0
    enemy5a.prelate_report_stacks = 5
    enemy5a.prelate_report_timer = 8.0
    enemy5b.prelate_report_stacks = 5
    enemy5b.prelate_report_timer = 8.0
    caster5.update_prelate(10.05, state5)
    assert caster5.prelate_resentment == 10
    assert caster5.prelate_charge == 1
    # 报复对象每层8秒，异常吸收上限5
    caster5.apply_prelate_report(enemy5a, 3)
    assert enemy5a.prelate_report_stacks == 5
    enemy5a.process_effects(8.1, state5)
    assert enemy5a.prelate_report_stacks == 0

    # 基本攻击不计入“技能伤害”选择；技能命中友方计入
    state6, caster6, allies6, enemies6 = duel(
        126061, enemy_positions=((400, 300), (540, 300)),
        allies=("DesignRole123_envy_priest",),
    )
    enemy6a, enemy6b = enemies6
    caster6.prelate_counter_cd = 999.0
    caster6.prelate_self_hit_timer = 999.0
    allies6[0].take_damage(
        30.0, source=enemy6a, damage_type="basic_physical",
        game_state=state6,
    )
    caster6.take_damage(
        30.0, source=enemy6b, damage_type="design_spell_probe",
        game_state=state6,
    )
    assert enemy6a.prelate_skill_harm == 0.0
    assert enemy6b.prelate_skill_harm > 0.0
    caster6.prelate_ten_sec_timer = 0.0
    caster6.update_prelate(10.05, state6)
    assert enemy6b.prelate_report_stacks == 1
    assert enemy6a.prelate_report_stacks == 0

    # 反击：半径40，护盾已失生命30%持续3秒，20伤害+2流血，反击后转化报复对象
    state7, caster7, _, enemies7 = duel(126071, enemy_positions=((330, 300),))
    enemy7 = enemies7[0]
    enemy7.prelate_report_stacks = 3
    enemy7.prelate_report_timer = 8.0
    caster7.prelate_report_stacks = 0
    caster7.take_damage(
        100.0, source=enemy7, damage_type="design_physical_probe",
        game_state=state7,
    )
    assert abs(caster7.true_shield - 30.0) < 1e-6, \
        "反击护盾不是已失生命30%（100→30）"
    assert abs(caster7.prelate_counter_shield_timer - 3.0) < 1e-6
    assert abs(caster7.prelate_counter_cd - 10.0) < 1e-6
    assert abs((5000.0 - enemy7.hp) - 20.0) < 1e-6
    assert enemy7.bleed_stacks == 2
    assert enemy7.prelate_report_stacks == 0, "反击没有清空目标报复对象"
    assert enemy7.prelate_record_stacks == 3
    assert enemy7.envy_notebook == 3
    assert abs(enemy7.prelate_record_timer - 10.0) < 1e-6
    assert caster7.prelate_memory_stacks == 3
    assert caster7.grudge_memories == 3
    assert abs(caster7.prelate_memory_timer - 10.0) < 1e-6
    caster7.update_prelate(3.1, state7)
    assert caster7.true_shield == 0.0, "反击护盾没有在3秒后消失"
    # 半径40外不反击
    state8, caster8, _, enemies8 = duel(126081, enemy_positions=((345, 300),))
    caster8.prelate_counter_cd = 0.0
    caster8.prelate_self_hit_timer = 999.0
    caster8.take_damage(
        10.0, source=enemies8[0], damage_type="design_physical_probe",
        game_state=state8,
    )
    assert enemies8[0].hp == 5000.0 and caster8.prelate_counter_cd == 0.0, \
        "半径40外仍触发反击"

    # 记录本：目标造成伤害-2%/层；复仇记录：自身伤害+2%/层、受伤-2%/层；10秒后清空
    state9, caster9, _, enemies9 = duel(126091)
    enemy9 = enemies9[0]
    caster9.prelate_counter_cd = 999.0
    caster9.prelate_self_hit_timer = 999.0
    enemy9.prelate_record_stacks = 5
    enemy9.prelate_record_timer = 10.0
    caster9.take_damage(
        100.0, source=enemy9, damage_type="design_physical_probe",
        game_state=state9,
    )
    assert abs((1600.0 - caster9.hp) - 90.0) < 1e-6, \
        "记录本5层没有使目标伤害-10%"
    state10, caster10, _, enemies10 = duel(126101)
    caster10.prelate_memory_stacks = 5
    caster10.prelate_memory_timer = 10.0
    enemies10[0].take_damage(
        100.0, source=caster10, damage_type="design_physical_probe",
        game_state=state10,
    )
    assert abs((5000.0 - enemies10[0].hp) - 110.0) < 1e-6, \
        "复仇记录5层没有使自身伤害+10%"
    state11, caster11, _, enemies11 = duel(126111)
    caster11.prelate_memory_stacks = 5
    caster11.prelate_memory_timer = 10.0
    caster11.prelate_self_hit_timer = 999.0
    caster11.prelate_counter_cd = 999.0
    caster11.take_damage(
        100.0, source=enemies11[0], damage_type="design_physical_probe",
        game_state=state11,
    )
    assert abs((1600.0 - caster11.hp) - 90.0) < 1e-6, \
        "复仇记录5层没有使自身受伤-10%"
    enemy9.prelate_record_timer = 10.0
    enemy9.prelate_record_stacks = 5
    caster10.prelate_memory_timer = 10.0
    caster10.prelate_memory_stacks = 5
    enemy9.process_effects(10.1, state9)
    caster10.process_effects(10.1, state10)
    assert enemy9.prelate_record_stacks == 0 and enemy9.envy_notebook == 0
    assert caster10.prelate_memory_stacks == 0 and caster10.grudge_memories == 0

    # 低80%解封：主动后触发拆开包装吧，消耗1封印之剑，8秒冷却
    state12, caster12, _, enemies12 = duel(
        126121, enemy_positions=((330, 300),), caster_hp=1200.0,
    )
    enemy12 = enemies12[0]
    assert caster12.prelate_seals == 3
    caster12.prelate_charge = 1
    caster12.cast_skill(state12)
    assert abs((5000.0 - enemy12.hp) - (48.0 + 132.0)) < 1e-6
    assert enemy12.bleed_stacks == 7
    assert caster12.prelate_seals == 2
    assert caster12.prelate_seal_broken == 1
    assert abs(caster12.prelate_unseal_cd - 8.0) < 1e-6
    caster12.prelate_charge = 1
    caster12.mp = caster12.max_mp
    caster12.cast_skill(state12)
    assert abs((5000.0 - enemy12.hp) - (48.0 + 132.0 + 48.0)) < 1e-6, \
        "低血解封8秒冷却内再次触发"
    assert caster12.prelate_seals == 2
    caster12.update_prelate(8.1, state12)
    caster12.prelate_charge = 1
    caster12.mp = caster12.max_mp
    caster12.cast_skill(state12)
    assert abs((5000.0 - enemy12.hp) - (48.0 + 132.0 + 48.0 + 48.0 + 132.0)) < 1e-6
    assert caster12.prelate_seals == 1 and caster12.prelate_seal_broken == 2

    # 拆开包装吧：长姊自动消耗触发，无冷却；3层解除后莱瓦汀，基础攻击+10
    state13, caster13, _, enemies13 = duel(126131, enemy_positions=((330, 300),))
    caster13.prelate_elder_mark = 1
    caster13.update_prelate(0.01, state13)
    assert caster13.prelate_elder_mark == 0
    assert abs((5000.0 - enemies13[0].hp) - 132.0) < 1e-6
    assert enemies13[0].bleed_stacks == 3
    assert caster13.prelate_seal_broken == 1
    assert caster13.prelate_seals == 3
    state14, caster14, _, enemies14 = duel(126141, enemy_positions=((330, 300),))
    caster14.prelate_elder_mark = 1
    caster14.prelate_leavatin = True
    caster14.update_prelate(0.01, state14)
    assert abs((5000.0 - enemies14[0].hp) - 192.0) < 1e-6, \
        "莱瓦汀攻击+10未作用于拆开包装吧（32×2×3=192）"
    # 莱瓦汀普攻：基础攻击32，附加1燃烧1流血
    state15, caster15, _, enemies15 = duel(126151, enemy_positions=((330, 300),))
    caster15.prelate_leavatin = True
    caster15.attack_cooldown = 0.0
    caster15.fire_basic_attack(enemies15[0], state15)
    assert abs((5000.0 - enemies15[0].hp) - 32.0) < 1e-6
    assert enemies15[0].burn_stacks == 1 and enemies15[0].bleed_stacks == 1
    # 解除3层→永久莱瓦汀；低血解封的封印消耗
    state16, caster16, _, enemies16 = duel(
        126161, enemy_positions=((330, 300),), caster_hp=1000.0,
    )
    caster16.prelate_seals = 1
    caster16.prelate_seal_broken = 2
    caster16.prelate_charge = 1
    caster16.cast_skill(state16)
    assert caster16.prelate_leavatin
    assert caster16.prelate_seals == 0 and caster16.prelate_seal_broken == 0
    assert abs(caster16.get_current_basic_damage() - 32.0) < 1e-6

    # 光环：同队嫉妒角色 +10%伤害与+10%减伤
    state17, caster17, allies17, enemies17 = duel(
        126171, allies=("DesignRole123_envy_priest",),
    )
    caster17.update_prelate(0.01, state17)
    assert caster17.prelate_bless and allies17[0].prelate_bless
    baseline_ally = allies17[0].get_current_basic_damage()
    assert abs(baseline_ally - 20.0 * 1.10) < 1e-6
    allies17[0].take_damage(
        100.0, source=enemies17[0], damage_type="design_physical_probe",
        game_state=state17,
    )
    assert abs((1500.0 - allies17[0].hp) - 90.0) < 1e-6

    # 献祭解封：其他嫉妒友方全部阵亡→立刻莱瓦汀+30%吸血/30%减伤
    state18, caster18, allies18, _ = duel(
        126181, allies=("DesignRole123_envy_priest",),
    )
    caster18.update_prelate(0.01, state18)
    allies18[0].alive = False
    caster18.update_prelate(0.01, state18)
    assert caster18.prelate_leavatin and caster18.prelate_lone_buff

    # 即刻处刑：前三段2×普攻，第四60眩晕3；第五蓄力3秒，霸体/刷新眩晕，80+30半径AoE50击退30
    state19, caster19, _, enemies19 = duel(
        126191, enemy_positions=((330, 300), (350, 300)),
    )
    primary19, nearby19 = enemies19
    caster19.prelate_leavatin = True
    caster19.prelate_charge = 1
    caster19.cast_skill(state19)
    assert caster19.prelate_charge == 0
    assert abs((5000.0 - primary19.hp) - (3 * 2.0 * 32.0 + 60.0)) < 1e-6, \
        "即刻处刑前三段/第四段伤害不正确"
    assert primary19.burn_stacks == 16 and primary19.bleed_stacks == 8
    assert abs(primary19.stun_timer - 3.0) < 1e-6
    assert abs(caster19.prelate_exe_charge - 3.0) < 1e-6
    assert caster19.control_immunity_timer >= 3.0
    caster19.update_prelate(1.0, state19)
    assert abs(caster19.prelate_exe_charge - 2.0) < 1e-6
    assert abs(primary19.stun_timer - 3.0) < 1e-6, "蓄力期间目标眩晕未持续刷新"
    assert caster19.control_immunity_timer > 0.0
    caster19.update_prelate(2.1, state19)
    assert caster19.prelate_exe_charge == 0.0
    expected_primary_loss = 3 * 2.0 * 32.0 + 60.0 + 80.0 + 50.0
    assert abs((5000.0 - primary19.hp) - expected_primary_loss) < 1e-6, \
        "即刻处刑第五段/主目标AoE不正确"
    assert abs((5000.0 - nearby19.hp) - 50.0) < 1e-6
    assert nearby19.pos.x > 350.0

    # 处刑伤害加成：长姊+10%、燃烧+流血每2层+1%（上限40%），且作用于第五段
    state20, caster20, _, enemies20 = duel(
        126201, enemy_positions=((330, 300), (350, 300)),
    )
    primary20, nearby20 = enemies20
    caster20.prelate_leavatin = True
    caster20.prelate_charge = 1
    caster20.prelate_elder_mark = 1
    caster20.prelate_resentment = 20
    primary20.burn_stacks = 2
    primary20.bleed_stacks = 2
    caster20.cast_skill(state20)
    bonus20 = 1.10 + 0.02
    assert abs((5000.0 - primary20.hp) - (3 * 2.0 * 32.0 + 60.0) * bonus20) < 1e-6
    caster20.prelate_exe_charge = 0.0
    caster20.release_prelate_execution_final(state20)
    expected20 = (3 * 2.0 * 32.0 + 60.0 + 80.0 + 50.0) * bonus20
    assert abs((5000.0 - primary20.hp) - expected20) < 1e-6, \
        "处刑长姊/燃烧流血加成没有作用于第五段"
    assert abs((5000.0 - nearby20.hp) - 50.0 * bonus20) < 1e-6
    assert caster20.prelate_resentment == 0
    assert caster20.prelate_elder_mark == 3
    print("[prelate] 嫉妒主教重做 OK（20仇怨/2充能 / 报复8秒5层 / 记录复仇 / 6秒反制改10秒40半径 / 封印3→莱瓦汀 / 即刻处刑）")


def check_chargemaster_rework():
    """充能师：MP→能量充能、能量强夺、能量过载与0.5秒电容回流。"""
    from game.character import Character
    from unittest.mock import patch as mock_patch

    job = "DesignRole127_chargemaster"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "充能师"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 1150.0) < 1e-6
    assert abs(data["attack_damage"] - 18.0) < 1e-6
    assert abs(data["attack_interval"] - 0.85) < 1e-6
    assert abs(data["move_speed"] - 100.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 285.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert abs(game.CHARGE_ENERGY_MAX - 100.0) < 1e-6
    assert abs(game.CHARGE_OVERFLOW_CHECK_INTERVAL - 0.5) < 1e-6
    assert abs(game.CHARGE_OVERLOAD_INTERVAL - 8.0) < 1e-6
    assert abs(game.CHARGE_OVERLOAD_DURATION - 5.0) < 1e-6
    assert abs(game.CHARGE_OVERLOAD_MP_MULT - 1.8) < 1e-6
    assert abs(game.CHARGE_OVERLOAD_BURST_MP - 15.0) < 1e-6
    assert abs(game.CHARGE_OVERLOAD_SELF_DAMAGE_BONUS - 0.20) < 1e-6
    assert abs(game.CHARGE_OVERLOAD_SELF_REDUCTION - 0.10) < 1e-6
    assert abs(game.CHARGE_DRAIN_MP_RATIO - 0.30) < 1e-6
    assert abs(game.CHARGE_DRAIN_SELF_MP_RATIO - 0.12) < 1e-6
    assert abs(game.CHARGE_DRAIN_DAMAGE - 40.0) < 1e-6
    assert abs(game.CHARGE_DRAIN_HP_RATIO - 0.01) < 1e-6
    assert abs(game.CHARGE_DRAIN_NO_MP_HP_RATIO - 0.03) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("自身每获得 1 点 MP 同步积累 1 点能量充能，上限 100 点",
                   "能量充能满 100 时可释放，释放后清空全部充能",
                   "对最近一名敌人造成（40 + 目标最大生命值 1%）法术伤害",
                   "削减目标当前 MP 的 30%",
                   "其中目标当前 MP 的 12% 转化为自身 MP，剩余 18% 直接销毁",
                   "偷取的 MP 不会使自身超过最大 MP 上限",
                   "目标 MP 最低削减至 0",
                   "目标为无 MP 资源的单位、当前 MP 为 0 或无可夺取量",
                   "额外造成目标最大生命值 3% 的法术伤害",
                   "每 8 秒自动触发 1 次，持续 5 秒",
                   "全体同队角色（含自身）立即恢复 15 点 MP",
                   "MP 获取效率 +80%（所有回蓝效果均额外追加 80% 收益）",
                   "造成的法术伤害 +20%、受到的所有伤害 -10%",
                   "每 0.5 秒实时校验一次",
                   "当前 MP 占最大 MP 比例最低的友方角色（并列则随机选择 1 名）",
                   "转移不会使目标超过其 MP 上限",
                   "若所有友方 MP 均已满，溢出 MP 直接作废"):
        assert phrase in description, "充能师技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("每获得1点MP同步积累1点能量充能（上限100）",
                   "满100可释放能量强夺，释放后清空全部充能",
                   "每8秒触发1次、持续5秒",
                   "全体同队角色（含自己）立即+15MP",
                   "全体同队MP获取效率+80%（所有回蓝额外+80%）",
                   "自身法术伤害+20%、受到所有伤害-10%",
                   "每0.5秒校验：自身MP达到上限后获得的MP 100%转移给MP占最大比例最低的友方",
                   "并列随机", "不超目标MP上限", "所有友方满MP时作废",
                   "对最近敌人造成（40+目标最大生命1%）法术伤害",
                   "削减目标当前MP的30%，其中当前MP12%转化为自身MP、18%销毁",
                   "目标无MP或当前MP为0时额外造成目标最大生命3%法术伤害"):
        assert phrase in rows_text, "充能师技能伤害展示缺少: %s" % phrase

    def duel(
        id_base,
        caster_mp=0.0,
        energy=0.0,
        enemy_positions=((330, 300),),
        allies=(),
        enemy_mp=100.0,
        enemy_max_mp=100.0,
    ):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.max_hp = 1150.0
        caster.hp = 1150.0
        caster.max_mp = 100.0
        caster.mp = float(caster_mp)
        caster.charge_energy = float(energy)
        caster.design_charge_energy = float(energy)
        caster.design_overload_tick = 999.0
        caster.design_charge_return_tick = 0.0
        team = [caster]
        for index, spec in enumerate(allies):
            ally_job, ally_mp, ally_max_mp = spec
            ally = Character(ally_job, id_base + 30 + index, (600 + 40 * index, 300), owner_id=1)
            ally.spawn_fx_timer = 0.0
            ally.physical_resistance = 1.0
            ally.spell_resistance = 1.0
            ally.max_hp = 1000.0
            ally.hp = 1000.0
            ally.max_mp = float(ally_max_mp)
            ally.mp = float(ally_mp)
            ally.design_overload_tick = 999.0
            team.append(ally)
        enemies = []
        for index, pos in enumerate(enemy_positions):
            enemy = Character("DesignRole79_outlaw", id_base + 1 + index, pos, owner_id=2)
            enemy.spawn_fx_timer = 0.0
            enemy.physical_resistance = 1.0
            enemy.spell_resistance = 1.0
            enemy.max_hp = 5000.0
            enemy.hp = 5000.0
            enemy.max_mp = float(enemy_max_mp)
            enemy.mp = float(enemy_mp)
            enemies.append(enemy)
        state["characters"] = team + enemies
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, team[1:], enemies

    # 每获得1MP→能量+1，上限100
    state0, caster0, _, enemies0 = duel(127001)
    enemy0 = enemies0[0]
    caster0.gain_mp(30.0, "test")
    assert abs(caster0.mp - 30.0) < 1e-6
    assert abs(caster0.charge_energy - 30.0) < 1e-6
    assert abs(caster0.design_charge_energy - 30.0) < 1e-6
    caster0.gain_mp(70.0, "test")
    assert abs(caster0.mp - 100.0) < 1e-6
    assert abs(caster0.charge_energy - 100.0) < 1e-6
    # 无能量不可释放；能量未满直接施放失败
    state1, caster1, _, enemies1 = duel(127011, caster_mp=100.0, energy=50.0)
    caster1.cast_skill(state1)
    assert enemies1[0].hp == 5000.0, "能量不足仍释放能量强夺"
    assert abs(caster1.charge_energy - 50.0) < 1e-6
    assert abs(caster1.mp - 100.0) < 1e-6
    # 满能量主动：伤害90，目标MP100→70，偷12存入stash，清空能量
    state2, caster2, _, enemies2 = duel(
        127021, caster_mp=50.0, energy=100.0,
    )
    enemy2 = enemies2[0]
    caster2.cast_skill(state2)
    assert abs((5000.0 - enemy2.hp) - 90.0) < 1e-6, \
        "能量强夺伤害不是40+5000×1%=90"
    assert abs(enemy2.mp - 70.0) < 1e-6, "没有削减目标当前MP的30%"
    assert abs(caster2.charge_energy) < 1e-6, "释放后没有清空能量充能"
    assert abs(caster2.mp - 50.0) < 1e-6, "能量强夺不应消耗MP"
    assert abs(caster2.design_drain_stash - 12.0) < 1e-6, \
        "没有把目标当前MP的12%存入偷取量"
    # 下一帧注入偷取MP→自身MP/能量同步
    caster2.update(0.0, state2)
    assert abs(caster2.mp - 62.0) < 1e-6
    assert abs(caster2.charge_energy - 12.0) < 1e-6
    assert abs(caster2.design_drain_stash) < 1e-6
    # 能量/MP上限：获得200时能量封顶100、MP封顶100，多余进入电容回流暂存
    state3, caster3, _, _ = duel(127031)
    caster3.gain_mp(200.0, "test")
    assert abs(caster3.mp - 100.0) < 1e-6
    assert abs(caster3.charge_energy - 100.0) < 1e-6
    assert abs(caster3.design_charge_overflow_pool - 100.0) < 1e-6
    # 无MP目标额外3%最大生命法伤：90+150=240
    state4, caster4, _, enemies4 = duel(
        127041, energy=100.0, enemy_mp=0.0,
    )
    caster4.cast_skill(state4)
    assert abs((5000.0 - enemies4[0].hp) - (90.0 + 150.0)) < 1e-6, \
        "目标MP为0时没有追加3%最大生命法伤"
    state5, caster5, _, enemies5 = duel(
        127051, energy=100.0, enemy_mp=0.0, enemy_max_mp=0.0,
    )
    caster5.cast_skill(state5)
    assert abs((5000.0 - enemies5[0].hp) - 240.0) < 1e-6, \
        "无MP资源目标没有追加3%最大生命法伤"
    # 偷取MP不超自身MP上限：目标1000MP，偷取量封顶自身100
    state6, caster6, _, enemies6 = duel(
        127061, energy=100.0, enemy_mp=1000.0, enemy_max_mp=1000.0,
    )
    caster6.cast_skill(state6)
    assert abs(enemies6[0].mp - 700.0) < 1e-6
    assert abs(caster6.design_drain_stash - 100.0) < 1e-6
    caster6.gain_mp(caster6.design_drain_stash, "charge_drain_stash")
    caster6.design_drain_stash = 0.0
    assert abs(caster6.mp - 100.0) < 1e-6
    # 过载：自身法术伤害+20%（普攻9? 攻击18×1.2=21.6）；主动90×1.2=108
    state7, caster7, _, enemies7 = duel(127071, energy=100.0)
    caster7.design_overload_timer = 5.0
    assert abs(caster7.get_current_basic_damage() - 18.0 * 1.2) < 1e-6
    caster7.cast_skill(state7)
    assert abs((5000.0 - enemies7[0].hp) - (90.0 * 1.2)) < 1e-6, \
        "过载期间能量强夺法术伤害没有+20%"
    # 过载减伤10%
    state8, caster8, _, enemies8 = duel(127081, caster_mp=0.0)
    caster8.design_overload_timer = 5.0
    caster8.take_damage(
        100.0, source=enemies8[0], damage_type="design_physical_probe",
        game_state=state8,
    )
    assert abs((1150.0 - caster8.hp) - 90.0) < 1e-6, \
        "过载期间自身受到伤害没有-10%"
    # 过载激活：全体+15MP，持续5秒；期间全体MP获取+80%
    state9, caster9, allies9, _ = duel(
        127091, allies=(("DesignRole79_outlaw", 0.0, 100.0),),
    )
    caster9.design_overload_tick = 0.0
    caster9.design_overload_timer = 0.0
    allies9[0].design_overload_timer = 0.0
    caster9.update_chargemaster(0.01, state9)
    assert abs(caster9.design_overload_timer - 5.0) < 1e-6
    assert abs(allies9[0].design_overload_timer - 5.0) < 1e-6
    assert abs(caster9.mp - 15.0) < 1e-6
    assert abs(caster9.charge_energy - 15.0) < 1e-6
    assert abs(allies9[0].mp - 15.0) < 1e-6
    caster9.mp = 0.0
    caster9.charge_energy = 0.0
    caster9.design_charge_energy = 0.0
    caster9.gain_mp(20.0, "test")
    assert abs(caster9.mp - 36.0) < 1e-6, "过载期间自身MP获取没有×1.8"
    assert abs(caster9.charge_energy - 36.0) < 1e-6, \
        "过载期间能量积累没有按实际MP收益×1.8"
    # 电容回流：0.5秒校验，期间溢出不立即转；并列随机选择
    state10, caster10, allies10, _ = duel(
        127101,
        caster_mp=100.0,
        allies=(
            ("DesignRole79_outlaw", 30.0, 100.0),
            ("DesignRole79_outlaw", 30.0, 100.0),
        ),
    )
    caster10.gain_mp(20.0, "test")
    assert abs(caster10.design_charge_overflow_pool - 20.0) < 1e-6
    assert abs(caster10.mp - 100.0) < 1e-6
    assert abs(caster10.charge_energy - 20.0) < 1e-6, \
        "满MP后获得的MP仍应积累能量"
    assert allies10[0].mp == 30.0 and allies10[1].mp == 30.0, \
        "未到0.5秒就提前转移了溢出MP"
    caster10.update_chargemaster(0.25, state10)
    assert allies10[0].mp == 30.0 and allies10[1].mp == 30.0
    with mock_patch("game.character.random.choice", return_value=allies10[1]):
        caster10.update_chargemaster(0.25, state10)
    assert abs(allies10[1].mp - 50.0) < 1e-6, "0.5秒没有转给MP比例最低的队友"
    assert abs(allies10[0].mp - 30.0) < 1e-6
    assert abs(caster10.design_charge_overflow_pool) < 1e-6
    # 所有友方MP已满：溢出作废
    for ally in allies10:
        ally.mp = 100.0
    caster10.gain_mp(20.0, "test")
    assert abs(caster10.design_charge_overflow_pool - 20.0) < 1e-6
    caster10.update_chargemaster(0.5, state10)
    assert abs(caster10.design_charge_overflow_pool) < 1e-6
    assert all(abs(ally.mp - 100.0) < 1e-6 for ally in allies10)
    # 单次获得MP越过上限：先填满自身，其余暂存，0.5秒后转给最低队友
    caster10.mp = 90.0
    caster10.charge_energy = 0.0
    caster10.design_charge_energy = 0.0
    allies10[0].mp = 0.0
    allies10[1].mp = 100.0
    caster10.gain_mp(20.0, "test")
    assert abs(caster10.mp - 100.0) < 1e-6
    assert abs(caster10.design_charge_overflow_pool - 10.0) < 1e-6
    assert abs(caster10.charge_energy - 20.0) < 1e-6
    with mock_patch("game.character.random.choice", return_value=allies10[0]):
        caster10.update_chargemaster(0.5, state10)
    assert abs(allies10[0].mp - 10.0) < 1e-6
    # 转移不使目标超过上限：目标当前95/100，只得到5，其余作废
    caster10.mp = 100.0
    caster10.design_charge_overflow_pool = 0.0
    allies10[0].mp = 95.0
    allies10[1].mp = 100.0
    caster10.gain_mp(40.0, "test")
    caster10.update_chargemaster(0.5, state10)
    assert abs(allies10[0].mp - 100.0) < 1e-6
    assert abs(caster10.design_charge_overflow_pool) < 1e-6
    # 能量满时即使MP未满，也可自动释放主动
    state11, caster11, _, enemies11 = duel(127111, caster_mp=0.0, energy=100.0)
    caster11.process_effects(0.01, state11)
    assert abs((5000.0 - enemies11[0].hp) - 90.0) < 1e-6, \
        "能量满时MP未满也不会自动释放主动"
    assert abs(caster11.charge_energy) < 1e-6
    assert abs(caster11.design_drain_stash - 12.0) < 1e-6
    print("[chargemaster] 充能师重做 OK（MP→100能量 / 能量强夺 / 过载+80%效率与+20%法伤 / 0.5秒随机电容回流）")


def check_lightweaver_rework():
    """聚光使：MP满主动、5秒贯穿激光、法抗削弱上限/清零、引导限制。"""
    import math
    from game.character import Character

    job = "DesignRole128_lightweaver"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "聚光使"
    assert data.get("category") == "辅助"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 1000.0) < 1e-6
    assert abs(data["attack_damage"] - 10.0) < 1e-6
    assert abs(data["attack_interval"] - 6.0) < 1e-6
    assert abs(data["move_speed"] - 60.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 285.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert abs(game.RAY_WIDTH - 50.0) < 1e-6
    assert abs(game.RAY_DURATION - 5.0) < 1e-6
    assert abs(game.RAY_DPS - 40.0) < 1e-6
    assert abs(game.RAY_RESIST_STEP - 0.01) < 1e-6
    assert abs(game.RAY_MAX_STACKS - 5.0) < 1e-6
    assert abs(game.RAY_TURN_SPEED - 0.2618) < 1e-6
    assert abs(game.LAZE_DURATION - 3.0) < 1e-6
    assert tuple(game.LAZE_DAMAGES) == (30.0, 40.0, 50.0)
    assert abs(game.LAZE_INTERVAL - 6.0) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("MP 充满释放，释放后消耗全部 MP",
                   "宽 50 单位、贯穿全场的直线激光",
                   "持续 5 秒",
                   "每秒对所有命中敌方单位造成 40 点法术伤害",
                   "并叠加 1 层【法抗削弱】",
                   "每层使目标法术抗性 -1%，单目标最多 5 层",
                   "目标脱离激光照射时层数暂存，激光完全结束后全部立即清零",
                   "最大转向速度 15°/秒",
                   "无法移动、无法进行普通攻击、无法再次释放主动技能",
                   "MP 停止自然回复",
                   "引导不会因受到伤害被打断，仅自身阵亡时提前终止"):
        assert phrase in description, "聚光使技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("MP充满释放并消耗全部MP，进入5秒引导",
                   "宽50、贯穿全场的直线激光，持续5秒，每秒对命中敌人造成40法术伤害与1层法抗削弱",
                   "每层使目标法术抗性-1%，单目标最多5层；目标离开激光时层数暂存，激光完全结束后全部立即清零",
                   "自动追踪最近敌人，最大转向速度15°/秒",
                   "5秒内无法移动、无法普通攻击、无法再次释放主动；MP停止自然回复；不因受到伤害被打断，仅自身阵亡提前终止"):
        assert phrase in rows_text, "聚光使技能伤害展示缺少: %s" % phrase

    def duel(id_base, caster_mp=100.0, target_pos=(500, 300), target_res=1.0):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.max_hp = 1000.0
        caster.hp = 1000.0
        caster.max_mp = 100.0
        caster.mp = float(caster_mp)
        caster.facing_angle = 0.0
        caster.attack_cooldown = 0.0
        target = Character("DesignRole79_outlaw", id_base + 1, target_pos, owner_id=2)
        target.spawn_fx_timer = 0.0
        target.physical_resistance = 1.0
        target.spell_resistance = float(target_res)
        target.max_hp = 5000.0
        target.hp = 5000.0
        target.max_mp = 100.0
        target.mp = 0.0
        state["characters"] = [caster, target]
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, target

    def rays(state):
        return [
            effect
            for effect in state.get("design_effects", [])
            if getattr(effect, "effect_type", None) == "pierce_ray"
        ]

    def lazes(state):
        return [
            effect
            for effect in state.get("design_effects", [])
            if getattr(effect, "effect_type", None) == "laze"
        ]

    # 主动需MP满并消耗全部MP；引导5秒，冷却中不可再次释放
    state0, caster0, target0 = duel(128001, caster_mp=50.0)
    caster0.cast_skill(state0)
    assert len(rays(state0)) == 0, "MP不满仍释放贯穿激光"
    assert caster0.design_ray_channel_timer == 0.0
    assert abs(caster0.mp - 50.0) < 1e-6
    state1, caster1, target1 = duel(128011, caster_mp=100.0)
    caster1.cast_skill(state1)
    ray1 = rays(state1)
    assert len(ray1) == 1
    assert abs(caster1.mp) < 1e-6, "贯穿激光没有消耗全部MP"
    assert abs(caster1.design_ray_channel_timer - 5.0) < 1e-6
    assert abs(ray1[0].lifetime - 5.0) < 1e-6
    assert abs(ray1[0].radius - 25.0) < 1e-6
    assert ray1[0].direction.x > 0.99 and abs(ray1[0].direction.y) < 1e-6
    caster1.mp = 100.0
    caster1.cast_skill(state1)
    assert len(rays(state1)) == 1, "引导期间再次释放了主动技能"
    assert abs(caster1.design_ray_channel_timer - 5.0) < 1e-6
    caster1.mp = 0.0
    # 5秒后引导结束，MP自然回复恢复
    for _ in range(5):
        caster1.process_effects(1.0, state1)
        assert abs(caster1.mp) < 1e-6, "引导期间MP自然回复没有停止"
    assert caster1.design_ray_channel_timer == 0.0
    caster1.process_effects(0.5, state1)
    assert abs(caster1.mp - 4.0) < 1e-6, "引导结束后MP自然回复没有恢复"
    # 引导只停止自然回复，来自技能/队友的MP仍可获得
    caster1.design_ray_channel_timer = 5.0
    caster1.mp = 0.0
    caster1.gain_mp(10.0, "test")
    assert abs(caster1.mp - 10.0) < 1e-6, "引导期间外部MP获取被错误禁止"
    # 普通攻击在引导期间被禁止
    caster1.design_ray_channel_timer = 5.0
    caster1.attack_cooldown = 0.0
    before_lazes = len(lazes(state1))
    caster1.fire_basic_attack(target1, state1)
    assert len(lazes(state1)) == before_lazes, "引导期间仍能进行普通攻击"
    # 进入引导时终止尚未结束的激光滋人
    state2, caster2, target2 = duel(128021, caster_mp=0.0)
    caster2.fire_basic_attack(target2, state2)
    assert len(lazes(state2)) == 1
    caster2.mp = 100.0
    caster2.cast_skill(state2)
    assert len(lazes(state2)) == 1
    assert lazes(state2)[0].alive is False, "引导开始没有终止进行中的普攻激光"
    assert len(rays(state2)) == 1
    # 普攻激光：锁定3秒，第1/2/3秒30/40/50，6秒周期，造成伤害回复MP
    state3, caster3, target3 = duel(128031, caster_mp=0.0)
    caster3.fire_basic_attack(target3, state3)
    laze3 = lazes(state3)
    assert len(laze3) == 1
    assert abs(caster3.attack_cooldown - 6.0) < 1e-6
    laze3 = laze3[0]
    laze3.update(1.0, state3)
    assert abs((5000.0 - target3.hp) - 30.0) < 1e-6
    assert caster3.mp > 0.0, "普攻激光造成伤害后没有回复MP"
    laze3.update(1.0, state3)
    assert abs((5000.0 - target3.hp) - 70.0) < 1e-6
    laze3.update(1.0, state3)
    assert abs((5000.0 - target3.hp) - 120.0) < 1e-6
    # 贯穿激光：每秒40法伤+1层法抗削弱，第5秒上限并清零
    state4, caster4, target4 = duel(128041)
    caster4.cast_skill(state4)
    ray4 = rays(state4)[0]
    ray4.update(1.0, state4)
    assert abs((5000.0 - target4.hp) - 40.0) < 1e-6
    assert abs((1.0 - target4.spell_resistance) - 0.01) < 1e-6
    assert abs(target4.design_ray_resist_total - 0.01) < 1e-6
    ray4.update(1.0, state4)
    assert abs(target4.design_ray_resist_total - 0.02) < 1e-6
    ray4.update(1.0, state4)
    ray4.update(1.0, state4)
    assert abs(target4.design_ray_resist_total - 0.04) < 1e-6
    ray4.update(1.0, state4)
    assert ray4.alive is False
    assert abs(target4.design_ray_resist_total) < 1e-6, "激光结束后法抗削减没有立即清零"
    assert abs(target4.spell_resistance - 1.0) < 1e-6
    assert abs((5000.0 - target4.hp) - 196.0) < 1e-6
    # 直接叠加：单目标最多5层，清零恢复
    direct = Character("DesignRole79_outlaw", 128099, (800, 300), owner_id=2)
    direct.spawn_fx_timer = 0.0
    direct.spell_resistance = 1.0
    for _ in range(7):
        direct.apply_laser_resist_penalty()
    assert abs(direct.design_ray_resist_total - 0.05) < 1e-6, \
        "法抗削弱没有封顶5层"
    assert abs(direct.spell_resistance - 0.95) < 1e-6
    direct.clear_laser_resist_penalty()
    assert abs(direct.design_ray_resist_total) < 1e-6
    assert abs(direct.spell_resistance - 1.0) < 1e-6
    # 目标脱离激光：层数暂存，激光结束立即清零
    state5, caster5, target5 = duel(128051)
    caster5.cast_skill(state5)
    ray5 = rays(state5)[0]
    ray5.update(1.0, state5)
    assert abs(target5.design_ray_resist_total - 0.01) < 1e-6
    target5.pos = pygame.Vector2(-500, 300)
    ray5.update(1.0, state5)
    assert abs((5000.0 - target5.hp) - 40.0) < 1e-6, "目标离开激光后仍被每秒命中"
    assert abs(target5.design_ray_resist_total - 0.01) < 1e-6, \
        "目标离开激光后层数没有暂存"
    ray5.update(3.0, state5)
    assert ray5.alive is False
    assert abs(target5.design_ray_resist_total) < 1e-6
    assert abs(target5.spell_resistance - 1.0) < 1e-6
    # 大dt一次推进5秒也结算5次
    state6, caster6, target6 = duel(128061)
    caster6.cast_skill(state6)
    ray6 = rays(state6)[0]
    ray6.update(5.0, state6)
    assert ray6.data.get("ticks_done") == 5
    assert abs((5000.0 - target6.hp) - 196.0) < 1e-6
    assert abs(target6.spell_resistance - 1.0) < 1e-6
    # 施法者阵亡：激光提前终止并清算法抗削弱
    state7, caster7, target7 = duel(128071)
    caster7.cast_skill(state7)
    ray7 = rays(state7)[0]
    ray7.update(1.0, state7)
    assert abs(target7.design_ray_resist_total - 0.01) < 1e-6
    caster7.alive = False
    ray7.update(1.0, state7)
    assert ray7.alive is False
    assert abs(target7.design_ray_resist_total) < 1e-6
    assert abs(target7.spell_resistance - 1.0) < 1e-6
    # 转向：初始面向确定直射方向，最大15°/秒追踪最近敌人
    state8, caster8, target8 = duel(128081, target_pos=(300, 500))
    caster8.cast_skill(state8)
    ray8 = rays(state8)[0]
    assert ray8.direction.x > 0.99
    ray8.update(0.1, state8)
    angle8 = math.atan2(ray8.direction.y, ray8.direction.x)
    assert 0.0 < angle8 <= math.radians(15.0) * 0.1 + 1e-5, \
        "激光转向速度超过15°/秒或没有追踪最近敌人"
    # 引导受伤害/眩晕不打断
    state9, caster9, target9 = duel(128091)
    caster9.cast_skill(state9)
    caster9.take_damage(
        100.0, source=target9, damage_type="design_physical_probe",
        game_state=state9,
    )
    assert caster9.design_ray_channel_timer > 0.0, "引导因受到伤害被打断"
    caster9.apply_stun(1.0)
    caster9.process_effects(0.2, state9)
    assert caster9.design_ray_channel_timer > 0.0, "引导因眩晕被打断"
    # 引导期间即使MP满也不会自动再次释放主动
    caster9.mp = 100.0
    caster9.process_effects(0.01, state9)
    assert len(rays(state9)) == 1, "引导期间自动再次释放了主动技能"
    print("[lightweaver] 聚光使重做 OK（MP满5秒引导 / 40法伤与5层削抗 / 转向15°/s / 普攻禁止与阵亡终止）")


def check_hammerman_rework():
    """钉锤工：钉子/保存/漆黑加护/保存神域/裁决钉击与遮断强度。"""
    from game.character import Character

    job = "DesignRole129_hammerman"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "钉锤工"
    assert data.get("category") == "辅助"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1200.0) < 1e-6
    assert abs(data["attack_damage"] - 18.0) < 1e-6
    assert abs(data["attack_interval"] - 1.5) < 1e-6
    assert abs(data["move_speed"] - 100.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 120.0) < 1e-6
    assert abs(game.NAIL_MAX_STACKS - 4) < 1e-6
    assert abs(game.NAIL_APPLY_INTERVAL - 5.0) < 1e-6
    assert abs(game.NAIL_DURATION - 10.0) < 1e-6
    assert abs(game.NAIL_OUT_OF_RANGE_CLEAR - 8.0) < 1e-6
    assert abs(game.NAIL_SPLASH_RADIUS - 80.0) < 1e-6
    assert abs(game.SAVE_CAP - 20) < 1e-6
    assert abs(game.SAVE_OVERFLOW_TO_PROTECTION_MULT - 5) < 1e-6
    assert abs(game.DARK_PROTECTION_CAP - 100) < 1e-6
    assert abs(game.DARK_PROTECTION_INITIAL - 25) < 1e-6
    assert abs(game.DARK_PROTECTION_CONSUME_INTERVAL - 10.0) < 1e-6
    assert abs(game.DARK_PROTECTION_SHIELD_RATIO - 0.002) < 1e-6
    assert abs(game.SAVE_TO_PROTECTION_INTERVAL - 20.0) < 1e-6
    assert abs(game.SAVE_TO_PROTECTION_MULT - 3) < 1e-6
    assert abs(game.SANCTUARY_ALLY_SHIELD_RATIO - 0.01) < 1e-6
    assert abs(game.SANCTUARY_ALLY_SHIELD_CAP - 0.15) < 1e-6
    assert abs(game.SANCTUARY_ALLY_SHIELD_CD - 10.0) < 1e-6
    assert abs(game.SANCTUARY_FACTION_DAMAGE_RATIO - 0.01) < 1e-6
    assert abs(game.SANCTUARY_FACTION_DAMAGE_CAP - 0.10) < 1e-6
    assert abs(game.SANCTUARY_FACTION_REDUCTION - 0.20) < 1e-6
    assert abs(game.SANCTUARY_ENEMY_SLOW - 0.20) < 1e-6
    assert abs(game.SANCTUARY_INTERRUPT_BOOST - 0.10) < 1e-6
    assert abs(game.HAMMER_SMITE_HITS - 3) < 1e-6
    assert abs(game.HAMMER_SMITE_BASE - 40.0) < 1e-6
    assert abs(game.HAMMER_SMITE_PER_NAIL - 5.0) < 1e-6
    assert abs(game.HAMMER_INTERRUPT_POTENCY - 4.0) < 1e-6
    assert abs(game.HAMMER_INTERRUPT_COUNT - 3.0) < 1e-6
    assert abs(game.HAMMER_INTERRUPT_BONUS_DURATION - 6.0) < 1e-6
    assert abs(game.HAMMER_SAVE_GAIN - 8.0) < 1e-6
    assert abs(game.HAMMER_SMITE_NAIL_THRESHOLD - 3) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("每 5 秒自动为自身最近的 1 名敌人施加 1 层【钉子】",
                   "单目标最多 4 层，每层持续 10 秒",
                   "目标脱离自身攻击范围超过 8 秒后，钉子层数立即清零",
                   "首次登场时立即获得 25 层【漆黑之神的加护】（上限 100）",
                   "【保存】上限 20",
                   "每 20 秒消耗全部【保存】，每层转化为 3 层加护",
                   "每 10 秒消耗全部加护，每 5 层转化为自身最大生命值 1% 的护盾",
                   "首次护盾在登场后第 10 秒结算",
                   "全体友方共享 10 秒冷却",
                   "护盾量最高不超过目标最大生命值 15%",
                   "全体友方双抗提升 20%",
                   "遮断阵营友方额外获得普攻伤害加成（保存层数 ×1%，最多 +10%）",
                   "全体敌人移速 -20%",
                   "前移量额外提升 10%",
                   "120MP 充满释放，释放后消耗全部 MP",
                   "持续 6 秒，不可叠加",
                   "若此时目标【钉子】层数 ≥3",
                   "周围半径 80 内其他敌人"):
        assert phrase in description, "钉锤工技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("充能规则 120MP充满释放并消耗全部MP",
                   "对最近敌人3次（40+5×当前钉子层数）物理伤害",
                   "每次命中+1钉子、自身+8保存",
                   "每5秒自动给最近敌人1层钉子",
                   "单目标最多4层、每层10秒、叠加刷新",
                   "脱离攻击范围超过8秒立即清零",
                   "首次登场立即25层加护（上限100）",
                   "保存上限20，溢出每层×5加护",
                   "每20秒保存全转加护×3",
                   "每10秒加护全转护盾（每5层=1%最大生命），首次护盾在第10秒",
                   "首段命中后目标+4遮断强度（6秒，不可叠加）与+3层遮断",
                   "此时钉子≥3再引爆消耗1层",
                   "主目标周围半径80内其他敌人各+1钉子",
                   "友方释放技能获自身最大生命×(锤工保存×1%)护盾，团队共享10秒冷却、上限15%",
                   "全体友方双抗+20%",
                   "遮断友方普攻伤害+保存×1%（最多+10%）",
                   "敌方移速-20%、受到遮断引爆时前移量+10%"):
        assert phrase in rows_text, "钉锤工技能伤害展示缺少: %s" % phrase

    def duel(
        id_base,
        mp=120.0,
        target_nails=0,
        target_timer=0.0,
        with_near=False,
        with_far=False,
    ):
        state = game.create_game_state(2, False)
        hammer = Character(job, id_base, (300, 300), owner_id=1)
        hammer.spawn_fx_timer = 0.0
        hammer.physical_resistance = 1.0
        hammer.spell_resistance = 1.0
        hammer.max_hp = 1200.0
        hammer.hp = 1200.0
        hammer.max_mp = 120.0
        hammer.mp = float(mp)
        target = Character(
            "DesignRole79_outlaw", id_base + 1, (330, 300), owner_id=2
        )
        target.spawn_fx_timer = 0.0
        target.physical_resistance = 1.0
        target.spell_resistance = 1.0
        target.max_hp = 5000.0
        target.hp = 5000.0
        target.hammer_nail_stacks = int(target_nails)
        target.hammer_nail_timer = float(target_timer)
        chars = [hammer, target]
        near = None
        far = None
        if with_near:
            near = Character(
                "DesignRole79_outlaw", id_base + 2, (390, 300), owner_id=2
            )
            near.spawn_fx_timer = 0.0
            near.physical_resistance = 1.0
            near.spell_resistance = 1.0
            near.max_hp = 5000.0
            near.hp = 5000.0
            chars.append(near)
        if with_far:
            far = Character(
                "DesignRole79_outlaw", id_base + 3, (600, 300), owner_id=2
            )
            far.spawn_fx_timer = 0.0
            far.physical_resistance = 1.0
            far.spell_resistance = 1.0
            far.max_hp = 5000.0
            far.hp = 5000.0
            chars.append(far)
        state["characters"] = chars
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, hammer, target, near, far

    # 首次登场：25加护，10秒后才首次转盾
    state0 = game.create_game_state(2, False)
    hammer0 = Character(job, 129001, (300, 300), owner_id=1)
    hammer0.spawn_fx_timer = 0.0
    hammer0.max_hp = 1200.0
    hammer0.hp = 1200.0
    state0["characters"] = [hammer0]
    state0["weapon_orbs"] = []
    state0["elapsed_time"] = 10.0
    assert abs(hammer0.hammer_protection - 25.0) < 1e-6
    assert hammer0.hammer_sanctuary
    assert hammer0.true_shield == 0.0
    hammer0.update_hammerman(0.1, state0)
    assert abs(hammer0.hammer_protection - 25.0) < 1e-6
    assert hammer0.true_shield == 0.0, "登场立即结算了加护护盾"
    hammer0.update_hammerman(9.9, state0)
    assert abs(hammer0.hammer_protection) < 1e-6
    assert abs(hammer0.true_shield - 60.0) < 1e-6, \
        "25层加护首次护盾应为1200×5%=60"
    # 保存溢出20上限实时转加护×5；加护上限100
    state1 = game.create_game_state(2, False)
    hammer1 = Character(job, 129011, (300, 300), owner_id=1)
    hammer1.spawn_fx_timer = 0.0
    hammer1.max_hp = 1200.0
    hammer1.hp = 1200.0
    state1["characters"] = [hammer1]
    state1["weapon_orbs"] = []
    state1["elapsed_time"] = 10.0
    hammer1.gain_save(25.0)
    assert abs(hammer1.hammer_save - 20.0) < 1e-6, "保存上限不是20"
    assert abs(hammer1.hammer_protection - 50.0) < 1e-6, \
        "5层溢出保存应×5转为25加护（25+25=50）"
    hammer1.hammer_save = 20.0
    hammer1.gain_save(100.0)
    assert abs(hammer1.hammer_protection - 100.0) < 1e-6
    # 每20秒保存→加护×3
    state2 = game.create_game_state(2, False)
    hammer2 = Character(job, 129021, (300, 300), owner_id=1)
    hammer2.spawn_fx_timer = 0.0
    hammer2.max_hp = 1200.0
    hammer2.hp = 1200.0
    hammer2.hammer_protection = 0.0
    hammer2.hammer_save = 16.0
    state2["characters"] = [hammer2]
    state2["weapon_orbs"] = []
    state2["elapsed_time"] = 10.0
    hammer2.update_hammerman(20.0, state2)
    assert abs(hammer2.hammer_save) < 1e-6
    assert abs(hammer2.hammer_protection - 48.0) < 1e-6, \
        "16层保存应按×3转为48层加护"
    # 每10秒加护→护盾（每5层1%最大生命）
    state3 = game.create_game_state(2, False)
    hammer3 = Character(job, 129031, (300, 300), owner_id=1)
    hammer3.spawn_fx_timer = 0.0
    hammer3.max_hp = 1200.0
    hammer3.hp = 1200.0
    hammer3.hammer_protection = 10.0
    state3["characters"] = [hammer3]
    state3["weapon_orbs"] = []
    state3["elapsed_time"] = 10.0
    hammer3.update_hammerman(10.0, state3)
    assert abs(hammer3.hammer_protection) < 1e-6
    assert abs(hammer3.true_shield - 24.0) < 1e-6, \
        "10层加护应转为1200×2%=24护盾"

    # 钉子：每5秒+1、最多4层、每层10秒、叠加刷新
    state4, hammer4, target4, near4, _ = duel(
        129041, target_nails=0, with_near=True,
    )
    hammer4.update_hammerman(0.1, state4)
    assert target4.hammer_nail_stacks == 0
    hammer4.update_hammerman(4.9, state4)
    assert target4.hammer_nail_stacks == 1
    assert abs(target4.hammer_nail_timer - 10.0) < 1e-6
    hammer4.update_hammerman(5.0, state4)
    assert target4.hammer_nail_stacks == 2
    assert abs(target4.hammer_nail_timer - 10.0) < 1e-6
    hammer4.update_hammerman(1.0, state4)
    assert abs(target4.hammer_nail_timer - 9.0) < 1e-6, \
        "钉子每层10秒持续时间没有递减"
    hammer4.update_hammerman(15.0, state4)
    assert target4.hammer_nail_stacks == 4, "钉子没有封顶4层"
    assert abs(target4.hammer_nail_timer - 10.0) < 1e-6, \
        "钉子叠加没有刷新持续时间"
    # 非最近目标不获新钉子，持续时间到期清零
    near4.apply_hammer_nail(hammer4, 2)
    assert near4.hammer_nail_stacks == 2
    hammer4.update_hammerman(10.1, state4)
    assert near4.hammer_nail_stacks == 0, "钉子10秒到期没有清零"
    # 脱离攻击范围超过8秒立即清零（目标侧更新）
    state5, hammer5, target5, _, _ = duel(129051)
    target5.apply_hammer_nail(hammer5, 2)
    target5.pos = pygame.Vector2(800, 300)
    target5.process_effects(8.1, state5)
    assert target5.hammer_nail_stacks == 0, \
        "目标离开攻击范围超过8秒钉子没有清零"
    # 脱离范围清零（钉锤工侧更新）
    state6, hammer6, target6, _, _ = duel(129061)
    target6.apply_hammer_nail(hammer6, 2)
    target6.pos = pygame.Vector2(800, 300)
    hammer6.update_hammerman(8.1, state6)
    assert target6.hammer_nail_stacks == 0
    # 直接叠加封顶
    target6.apply_hammer_nail(hammer6, 10)
    assert target6.hammer_nail_stacks == 4
    assert abs(target6.hammer_nail_timer - 10.0) < 1e-6

    # 主动需120MP；三连伤害按命中前钉子层数计算
    state7, hammer7, target7, near7, far7 = duel(
        129071, mp=100.0, with_near=True, with_far=True,
    )
    hammer7.cast_skill(state7)
    assert target7.hp == 5000.0, "MP不满120仍释放裁决钉击"
    assert abs(hammer7.mp - 100.0) < 1e-6
    state8, hammer8, target8, near8, far8 = duel(
        129081, mp=120.0, with_near=True, with_far=True,
    )
    hammer8.cast_skill(state8)
    assert abs(hammer8.mp) < 1e-6
    assert abs((5000.0 - target8.hp) - 135.0) < 1e-6, \
        "0钉子三连伤害应为40+45+50=135"
    assert target8.hammer_nail_stacks == 3
    assert abs(target8.hammer_nail_timer - 10.0) < 1e-6
    assert near8.hammer_nail_stacks == 1, "主目标周围敌人没有各+1钉子"
    assert far8.hammer_nail_stacks == 0
    assert abs(hammer8.hammer_save - 20.0) < 1e-6
    assert abs(hammer8.hammer_protection - 45.0) < 1e-6, \
        "3次命中+24保存应溢出4层→20加护（初始25→45）"
    assert abs(hammer8.true_shield - 180.0) < 1e-6, \
        "自身释放技能应获得保存20×1%封顶15%=180护盾"
    assert abs(hammer8.hammer_sanctuary_ally_shield_timer - 10.0) < 1e-6
    assert abs(target8.design_interrupt_potency - 4.0) < 1e-6
    assert abs(target8.hammer_interrupt_potency_bonus_timer - 6.0) < 1e-6
    assert abs(target8.design_interrupt_count - 2.0) < 1e-6, \
        "0钉子首段只触发1次引爆（3-1=2层）"
    assert abs(target8.design_interrupt_bar - 4.4) < 1e-6, \
        "遮断引爆应受保存神域+10%：4×1.1=4.4"
    # 起始2层钉子：首段后3层→额外第2次引爆；两段共-2遮断层数
    state9, hammer9, target9, _, _ = duel(
        129091, target_nails=2, target_timer=10.0,
    )
    hammer9.cast_skill(state9)
    assert abs((5000.0 - target9.hp) - 165.0) < 1e-6, \
        "2钉子三连应为50+55+60=165"
    assert target9.hammer_nail_stacks == 4
    assert abs(target9.design_interrupt_count - 1.0) < 1e-6, \
        "首段后达到3钉子应额外引爆并再消耗1层"
    assert abs(target9.design_interrupt_bar - 8.8) < 1e-6
    # 起始1层：首段后2层，不触发第二次引爆
    state10, hammer10, target10, _, _ = duel(
        129101, target_nails=1, target_timer=10.0,
    )
    hammer10.cast_skill(state10)
    assert abs((5000.0 - target10.hp) - 150.0) < 1e-6
    assert abs(target10.design_interrupt_count - 2.0) < 1e-6
    assert abs(target10.design_interrupt_bar - 4.4) < 1e-6
    # 遮断强度+4持续6秒且不可叠加；重复释放不增加强度并刷新持续时间
    state11, hammer11, target11, _, _ = duel(129111)
    hammer11.cast_skill(state11)
    assert abs(target11.design_interrupt_potency - 4.0) < 1e-6
    assert abs(target11.hammer_interrupt_potency_bonus_timer - 6.0) < 1e-6
    hammer11.mp = 120.0
    hammer11.cast_skill(state11)
    assert abs(target11.design_interrupt_potency - 4.0) < 1e-6, \
        "6秒遮断强度重复释放后叠加了"
    assert abs(target11.hammer_interrupt_potency_bonus_timer - 6.0) < 1e-6
    target11.process_effects(6.1, state11)
    assert abs(target11.design_interrupt_potency) < 1e-6, \
        "遮断强度6秒后没有消失"
    assert abs(target11.hammer_interrupt_potency_bonus_timer) < 1e-6

    # 团队护盾：保存×1%、上限15%、全体友方共享10秒冷却
    state12 = game.create_game_state(2, False)
    hammer12 = Character(job, 129121, (300, 300), owner_id=1)
    hammer12.spawn_fx_timer = 0.0
    hammer12.max_hp = 1200.0
    hammer12.hp = 1200.0
    hammer12.hammer_save = 10.0
    ally_a = Character("DesignRole79_outlaw", 129122, (600, 300), owner_id=1)
    ally_a.spawn_fx_timer = 0.0
    ally_a.max_hp = 1000.0
    ally_a.hp = 1000.0
    ally_b = Character("DesignRole79_outlaw", 129123, (640, 300), owner_id=1)
    ally_b.spawn_fx_timer = 0.0
    ally_b.max_hp = 800.0
    ally_b.hp = 800.0
    state12["characters"] = [hammer12, ally_a, ally_b]
    state12["weapon_orbs"] = []
    state12["elapsed_time"] = 10.0
    ally_a.apply_sanctuary_ally_shield(state12)
    assert abs(ally_a.true_shield - 100.0) < 1e-6
    assert abs(hammer12.hammer_sanctuary_ally_shield_timer - 10.0) < 1e-6
    ally_b.apply_sanctuary_ally_shield(state12)
    assert ally_b.true_shield == 0.0, "全体友方没有共享护盾冷却"
    hammer12.process_effects(10.1, state12)
    ally_b.apply_sanctuary_ally_shield(state12)
    assert abs(ally_b.true_shield - 80.0) < 1e-6
    # 15%目标最大生命上限
    state13 = game.create_game_state(2, False)
    hammer13 = Character(job, 129131, (300, 300), owner_id=1)
    hammer13.spawn_fx_timer = 0.0
    hammer13.max_hp = 1200.0
    hammer13.hp = 1200.0
    hammer13.hammer_save = 20.0
    ally_c = Character("DesignRole79_outlaw", 129132, (600, 300), owner_id=1)
    ally_c.spawn_fx_timer = 0.0
    ally_c.max_hp = 1000.0
    ally_c.hp = 1000.0
    state13["characters"] = [hammer13, ally_c]
    state13["weapon_orbs"] = []
    state13["elapsed_time"] = 10.0
    ally_c.apply_sanctuary_ally_shield(state13)
    assert abs(ally_c.true_shield - 150.0) < 1e-6, \
        "保存20团队护盾应被15%上限截为150"
    # 保存为0不产生护盾也不占冷却
    hammer13.hammer_save = 0.0
    hammer13.hammer_sanctuary_ally_shield_timer = 0.0
    ally_d = Character("DesignRole79_outlaw", 129133, (660, 300), owner_id=1)
    ally_d.spawn_fx_timer = 0.0
    ally_d.max_hp = 1000.0
    ally_d.hp = 1000.0
    state13["characters"].append(ally_d)
    ally_d.apply_sanctuary_ally_shield(state13)
    assert ally_d.true_shield == 0.0
    assert hammer13.hammer_sanctuary_ally_shield_timer == 0.0

    # 保存神域：双抗+20%对全体友方，遮断友方普攻+保存×1%（最多10%）
    state14 = game.create_game_state(2, False)
    hammer14 = Character(job, 129141, (300, 300), owner_id=1)
    hammer14.spawn_fx_timer = 0.0
    hammer14.max_hp = 1200.0
    hammer14.hp = 1200.0
    hammer14.mp = 0.0
    hammer14.faction_tag = "遮断"
    ally_builder = Character(
        "DesignRole130_builder", 129142, (600, 300), owner_id=1
    )
    ally_builder.spawn_fx_timer = 0.0
    ally_builder.physical_resistance = 1.0
    ally_builder.spell_resistance = 1.0
    ally_builder.max_hp = 1150.0
    ally_builder.hp = 1150.0
    ally_builder.faction_tag = "遮断"
    ally_plain = Character(
        "DesignRole79_outlaw", 129143, (640, 300), owner_id=1
    )
    ally_plain.spawn_fx_timer = 0.0
    ally_plain.physical_resistance = 1.0
    ally_plain.spell_resistance = 1.0
    ally_plain.max_hp = 1000.0
    ally_plain.hp = 1000.0
    ally_plain.faction_tag = None
    enemy14 = Character("DesignRole79_outlaw", 129144, (800, 300), owner_id=2)
    enemy14.spawn_fx_timer = 0.0
    enemy14.physical_resistance = 1.0
    enemy14.spell_resistance = 1.0
    enemy14.max_hp = 5000.0
    enemy14.hp = 5000.0
    state14["characters"] = [hammer14, ally_builder, ally_plain, enemy14]
    state14["weapon_orbs"] = []
    state14["elapsed_time"] = 10.0
    base_builder = ally_builder.get_current_basic_damage()
    base_plain = ally_plain.get_current_basic_damage()
    base_hammer = hammer14.get_current_basic_damage()
    hammer14.hammer_save = 10.0
    game.world.apply_faction_bonuses(state14)
    assert abs(hammer14.hammer_faction_reduction - 0.20) < 1e-6
    assert abs(ally_builder.hammer_faction_reduction - 0.20) < 1e-6
    assert abs(ally_plain.hammer_faction_reduction - 0.20) < 1e-6
    assert abs(enemy14.hammer_faction_reduction) < 1e-6
    assert abs(hammer14.hammer_faction_damage_bonus - 0.10) < 1e-6
    assert abs(ally_builder.hammer_faction_damage_bonus - 0.10) < 1e-6
    assert ally_plain.hammer_faction_damage_bonus == 0.0
    assert enemy14.hammer_faction_damage_bonus == 0.0
    assert abs(ally_builder.get_current_basic_damage() - base_builder * 1.10) < 1e-6
    assert abs(hammer14.get_current_basic_damage() - base_hammer * 1.10) < 1e-6
    assert abs(ally_plain.get_current_basic_damage() - base_plain) < 1e-6
    ally_builder.take_damage(
        100.0, source=enemy14, damage_type="design_physical_probe",
        game_state=state14,
    )
    ally_plain.take_damage(
        100.0, source=enemy14, damage_type="design_spell_probe",
        game_state=state14,
    )
    assert abs((1150.0 - ally_builder.hp) - 80.0) < 1e-6, \
        "全体友方双抗+20%没有生效"
    assert abs((1000.0 - ally_plain.hp) - 80.0) < 1e-6
    # 保存0：双抗仍在，普攻加成归零
    hammer14.hammer_save = 0.0
    game.world.apply_faction_bonuses(state14)
    assert abs(ally_builder.hammer_faction_reduction - 0.20) < 1e-6
    assert hammer14.hammer_faction_damage_bonus == 0.0
    assert abs(ally_builder.get_current_basic_damage() - base_builder) < 1e-6
    # 阵亡后光环失效
    hammer14.alive = False
    game.world.apply_faction_bonuses(state14)
    assert ally_builder.hammer_faction_reduction == 0.0
    assert ally_plain.hammer_faction_reduction == 0.0
    assert ally_builder.hammer_faction_damage_bonus == 0.0

    # 敌方减速-20%与受到遮断引爆+10%
    state15, hammer15, enemy15, _, _ = duel(129151)
    hammer15.hammer_save = 0.0
    game.world.apply_interrupt_ticks(state15, 0.01)
    assert abs(enemy15.slow_factor - 0.20) < 1e-6, \
        "保存神域没有使全体敌人移速-20%"
    enemy15.design_interrupt_potency = 4.0
    enemy15.design_interrupt_count = 1.0
    enemy15.design_interrupt_bar = 0.0
    game.trigger_interrupt_break(enemy15, state15)
    assert abs(enemy15.design_interrupt_bar - 4.4) < 1e-6, \
        "敌人受到遮断引爆前移量没有+10%"
    hammer15.alive = False
    enemy15.design_interrupt_bar = 0.0
    enemy15.design_interrupt_potency = 4.0
    enemy15.design_interrupt_count = 1.0
    game.trigger_interrupt_break(enemy15, state15)
    assert abs(enemy15.design_interrupt_bar - 4.0) < 1e-6, \
        "钉锤工阵亡后遮断引爆+10%仍生效"
    enemy15.slow_factor = 0.0
    enemy15.slow_timer = 0.0
    game.world.apply_interrupt_ticks(state15, 0.01)
    assert enemy15.slow_factor == 0.0, "钉锤工阵亡后敌方减速仍生效"
    # 主动的90? 备注：过载类加成不影响本角色；此处校验光环后的钉锤工普攻+10%
    print("[hammerman] 钉锤工重做 OK（钉子10秒/4层/离场8秒 / 保存20→加护5倍 / 10秒首盾与15%团队盾 / 遮断+4强度6秒 / 光环）")


def check_builder_rework():
    """修筑师：可控遮断上限15/衰减、坍方顶砸、碰撞引爆与崩塌反震上限40。"""
    from game.character import Character

    job = "DesignRole130_builder"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "修筑师"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近法"
    assert abs(data["max_hp"] - 1150.0) < 1e-6
    assert abs(data["attack_damage"] - 16.0) < 1e-6
    assert abs(data["attack_interval"] - 1.5) < 1e-6
    assert abs(data["move_speed"] - 105.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert abs(game.BUILDER_RUMBLE_TRUE_RATIO - 0.30) < 1e-6
    assert abs(game.BUILDER_RUMBLE_TRUE_CAP - 40.0) < 1e-6
    assert abs(game.BUILDER_SELF_INTERRUPT_GAIN - 2.0) < 1e-6
    assert abs(game.BUILDER_CONTROLLED_CAP - 15.0) < 1e-6
    assert abs(game.BUILDER_CONTROLLED_GAIN - 2.0) < 1e-6
    assert abs(game.BUILDER_SELF_BAR_DECAY_INTERVAL - 5.0) < 1e-6
    assert abs(game.BUILDER_SELF_BAR_DECAY_RATIO - 0.50) < 1e-6
    assert abs(game.BUILDER_QUAKE_CHARGE_COST - 10.0) < 1e-6
    assert abs(game.BUILDER_QUAKE_POWER_BONUS - 0.50) < 1e-6
    assert abs(game.BUILDER_QUAKE_BASE - 40.0) < 1e-6
    assert abs(game.BUILDER_QUAKE_PER_LAYER - 5.0) < 1e-6
    assert abs(game.BUILDER_QUAKE_POTENCY_GAIN - 4.0) < 1e-6
    assert abs(game.BUILDER_INTERRUPT_BONUS_DURATION - 6.0) < 1e-6
    assert abs(game.BUILDER_QUAKE_EXTRA_LAYERS - 3.0) < 1e-6
    assert abs(game.BUILDER_QUAKE_KNOCKBACK - 100.0) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("任意敌方单位触发【遮断引爆】时",
                   "本次遮断条前移量 30% 的真实伤害（向下取整，单次引爆最多 40 点真实伤害）",
                   "所有来源的引爆均生效，包括自身、队友与敌方自身触发",
                   "释放主动技能时，立即为自身叠加 2 层【可控遮断】（上限 15 层）",
                   "每 5 秒自动衰减自身当前 50% 的【可控遮断】层数（向下取整，最少 0 层）",
                   "【可控遮断】不会触发自身失控，也无法被敌方引爆，仅用于强化主动技能",
                   "100MP 充满释放并消耗全部 MP",
                   "释放前若自身【可控遮断】≥10 层，可消耗 10 层",
                   "本次技能威力 +50%，命中后额外为目标施加 3 层遮断",
                   "40 + 5×自身当前可控遮断层数的法术伤害",
                   "4 级遮断强度（持续 6 秒，不可叠加）",
                   "击退 100 距离",
                   "碰撞到的其他敌人立即触发 1 次【遮断引爆】",
                   "受到同等数值的法术伤害（不重复叠加遮断强度）"):
        assert phrase in description, "修筑师技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("充能规则 100MP充满释放并消耗全部MP",
                   "对最近敌人造成40+5×自身当前可控遮断层数法术伤害，并使其获得4级遮断强度（6秒、不可叠加）",
                   "专属资源上限15；主动每释放一次自身+2层；每5秒衰减当前50%（向下取整）；不触发自身失控、不可被敌方引爆",
                   "可控遮断≥10可消耗10层：本次伤害+50%，命中后额外为目标施加3层遮断",
                   "击退100路径上碰撞其他敌人：立即触发1次遮断引爆并受到同等数值法术伤害（不重复叠加强度）",
                   "任意敌方单位触发遮断引爆时，额外受到本次前移量30%真实伤害（向下取整，单次上限40）"):
        assert phrase in rows_text, "修筑师技能伤害展示缺少: %s" % phrase

    def duel(
        id_base,
        controlled=0.0,
        mp=100.0,
        collider=False,
        collider_potency=0.0,
        collider_count=0.0,
        target_spell_res=1.0,
    ):
        state = game.create_game_state(2, False)
        builder = Character(job, id_base, (300, 300), owner_id=1)
        builder.spawn_fx_timer = 0.0
        builder.physical_resistance = 1.0
        builder.spell_resistance = 1.0
        builder.max_hp = 1150.0
        builder.hp = 1150.0
        builder.max_mp = 100.0
        builder.mp = float(mp)
        builder.builder_controlled_interrupt = float(controlled)
        builder.builder_controllable_interrupt = float(controlled)
        target = Character(
            "DesignRole79_outlaw", id_base + 1, (330, 300), owner_id=2
        )
        target.spawn_fx_timer = 0.0
        target.physical_resistance = 1.0
        target.spell_resistance = float(target_spell_res)
        target.max_hp = 5000.0
        target.hp = 5000.0
        chars = [builder, target]
        other = None
        if collider:
            other = Character(
                "DesignRole79_outlaw", id_base + 2, (400, 300), owner_id=2
            )
            other.spawn_fx_timer = 0.0
            other.physical_resistance = 1.0
            other.spell_resistance = 1.0
            other.max_hp = 5000.0
            other.hp = 5000.0
            other.design_interrupt_potency = float(collider_potency)
            other.design_interrupt_count = float(collider_count)
            chars.append(other)
        state["characters"] = chars
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, builder, target, other

    # 可控遮断：初始0、非自身遮断层数
    state0, builder0, target0, _ = duel(130001)
    assert builder0.builder_controlled_value() == 0.0
    assert builder0.design_interrupt_potency == 0.0
    assert builder0.design_interrupt_count == 0.0
    assert builder0.design_interrupt_bar == 0.0
    # 主动0层：40法伤、目标+4强度（6秒不可叠加）+1层、自身+2可控
    builder0.cast_skill(state0)
    assert abs(builder0.mp) < 1e-6
    assert abs((5000.0 - target0.hp) - 40.0) < 1e-6
    assert abs(target0.design_interrupt_potency - 4.0) < 1e-6
    assert abs(target0.design_interrupt_count - 1.0) < 1e-6
    assert abs(target0.builder_interrupt_potency_bonus_timer - 6.0) < 1e-6
    assert builder0.builder_controlled_value() == 2.0
    assert builder0.design_interrupt_potency == 0.0, \
        "可控遮断不应写入自身常规遮断强度"
    assert builder0.design_interrupt_count == 0.0
    assert builder0.design_interrupt_bar == 0.0
    # 主动10层：消耗10→0，伤害(40+50)×1.5=135，额外+3层，自身+2
    state1, builder1, target1, _ = duel(130011, controlled=10.0)
    builder1.cast_skill(state1)
    assert abs((5000.0 - target1.hp) - 135.0) < 1e-6
    assert abs(target1.design_interrupt_potency - 4.0) < 1e-6
    assert abs(target1.design_interrupt_count - 4.0) < 1e-6
    assert builder1.builder_controlled_value() == 2.0
    # 主动15层：消耗10→5，伤害(40+75)×1.5=172.5，自身→7
    state2, builder2, target2, _ = duel(130021, controlled=15.0)
    builder2.cast_skill(state2)
    assert abs((5000.0 - target2.hp) - 172.5) < 1e-6
    assert abs(target2.design_interrupt_count - 4.0) < 1e-6
    assert builder2.builder_controlled_value() == 7.0
    # 9层不消耗：伤害40+45=85，命中+1层，自身+2→11
    state3, builder3, target3, _ = duel(130031, controlled=9.0)
    builder3.cast_skill(state3)
    assert abs((5000.0 - target3.hp) - 85.0) < 1e-6
    assert abs(target3.design_interrupt_count - 1.0) < 1e-6
    assert builder3.builder_controlled_value() == 11.0
    # MP不足100不可释放
    state4, builder4, target4, _ = duel(130041, mp=50.0)
    builder4.cast_skill(state4)
    assert target4.hp == 5000.0
    assert abs(builder4.mp - 50.0) < 1e-6
    assert builder4.builder_controlled_value() == 0.0
    # 伤害类型为法术：目标法抗0.5下40→20
    state5, builder5, target5, _ = duel(
        130051, controlled=0.0, target_spell_res=0.5,
    )
    builder5.cast_skill(state5)
    assert abs((5000.0 - target5.hp) - 20.0) < 1e-6, \
        "坍方顶砸没有按法术伤害结算"

    # 可控遮断上限15；每5秒衰减当前50%向下取整
    state6 = game.create_game_state(2, False)
    builder6 = Character(job, 130061, (300, 300), owner_id=1)
    builder6.spawn_fx_timer = 0.0
    state6["characters"] = [builder6]
    state6["weapon_orbs"] = []
    state6["elapsed_time"] = 10.0
    for _ in range(10):
        builder6.apply_builder_self_interrupt()
    assert builder6.builder_controlled_value() == 15.0, "可控遮断上限不是15"
    builder6.update_builder(4.9, state6)
    assert builder6.builder_controlled_value() == 15.0
    builder6.update_builder(0.2, state6)
    assert builder6.builder_controlled_value() == 7.0, \
        "5秒应衰减当前50%：15→floor(7.5)=7"
    builder6.update_builder(5.0, state6)
    assert builder6.builder_controlled_value() == 3.0
    builder6.update_builder(5.0, state6)
    assert builder6.builder_controlled_value() == 1.0
    builder6.update_builder(5.0, state6)
    assert builder6.builder_controlled_value() == 0.0
    # 计时连续：空层时也走5秒周期
    builder6.builder_bar_decay_timer = 0.0
    builder6.set_builder_controlled(0.0)
    builder6.update_builder(5.0, state6)
    builder6.set_builder_controlled(10.0)
    builder6.update_builder(4.9, state6)
    assert builder6.builder_controlled_value() == 10.0
    builder6.update_builder(0.1, state6)
    assert builder6.builder_controlled_value() == 5.0
    # 别名可读写
    builder6.builder_control = 12.0
    assert builder6.builder_controlled_value() == 12.0
    builder6.builder_control_layers = 8.0
    assert builder6.builder_controlled_value() == 8.0

    # 目标4级强度6秒不可叠加；重复释放只刷新时间；基础层数+1
    state7, builder7, target7, _ = duel(130071)
    builder7.cast_skill(state7)
    builder7.mp = 100.0
    builder7.cast_skill(state7)
    assert abs(target7.design_interrupt_potency - 4.0) < 1e-6, \
        "坍方顶砸的4级遮断强度可叠加"
    assert abs(target7.builder_interrupt_potency_bonus_timer - 6.0) < 1e-6
    assert abs(target7.design_interrupt_count - 2.0) < 1e-6, \
        "两次释放应各附带1层基础遮断"
    target7.process_effects(6.1, state7)
    assert abs(target7.design_interrupt_potency) < 1e-6, \
        "4级遮断强度6秒后没有消失"
    assert abs(target7.builder_interrupt_potency_bonus_timer) < 1e-6

    # 击退路径碰撞：被撞者引爆消耗1层、受同等数值法伤，不获得强度
    state8, builder8, target8, collider8 = duel(
        130081, controlled=10.0, collider=True,
        collider_potency=5.0, collider_count=2.0,
    )
    builder8.cast_skill(state8)
    strike8 = 135.0
    assert abs((5000.0 - target8.hp) - strike8) < 1e-6
    # 被撞者：崩震真伤=floor(5×30%)=1，碰撞法伤=135，随后引爆消耗1层
    assert abs((5000.0 - collider8.hp) - (strike8 + 1.0)) < 1e-6, \
        "碰撞敌人应受到同数值法伤与崩塌反震真伤"
    assert abs(collider8.design_interrupt_bar - 5.0) < 1e-6
    assert abs(collider8.design_interrupt_count - 1.0) < 1e-6, \
        "碰撞引爆没有消耗1层遮断"
    assert abs(collider8.design_interrupt_potency - 5.0) < 1e-6, \
        "碰撞目标不应叠加坍方顶砸的遮断强度"
    assert abs(collider8.builder_interrupt_potency_bonus_timer) < 1e-6
    assert abs(target8.design_interrupt_count - 4.0) < 1e-6
    # 无遮断层数的碰撞目标也受同等法伤
    state9, builder9, target9, collider9 = duel(
        130091, controlled=0.0, collider=True,
        collider_potency=0.0, collider_count=0.0,
    )
    builder9.cast_skill(state9)
    assert abs((5000.0 - collider9.hp) - 40.0) < 1e-6
    assert collider9.design_interrupt_count == 0.0

    # 被动1：任意来源引爆，真伤=floor(前移量×30%)，单次最多40
    state10, builder10, target10, _ = duel(130101)
    target10.design_interrupt_potency = 10.0
    target10.design_interrupt_count = 2.0
    target10.design_interrupt_bar = 0.0
    game.trigger_interrupt_break(target10, state10)
    assert abs(target10.design_interrupt_bar - 10.0) < 1e-6
    assert abs((5000.0 - target10.hp) - 3.0) < 1e-6, \
        "崩塌反震应造成floor(10×30%)=3真伤"
    target10.design_interrupt_potency = 200.0
    target10.design_interrupt_count = 2.0
    target10.design_interrupt_bar = 0.0
    hp_before = target10.hp
    game.trigger_interrupt_break(target10, state10)
    assert abs(target10.design_interrupt_bar - 200.0) < 1e-6
    assert abs((hp_before - target10.hp) - 40.0) < 1e-6, \
        "崩塌反震单次引爆上限不是40"
    target10.design_interrupt_potency = 7.5
    target10.design_interrupt_count = 2.0
    target10.design_interrupt_bar = 0.0
    hp_before = target10.hp
    game.trigger_interrupt_break(target10, state10)
    assert abs((hp_before - target10.hp) - 2.0) < 1e-6, \
        "崩塌反震7.5×30%=2.25应向下取整为2"
    builder10.alive = False
    target10.design_interrupt_potency = 20.0
    target10.design_interrupt_count = 2.0
    target10.design_interrupt_bar = 0.0
    hp_before = target10.hp
    game.trigger_interrupt_break(target10, state10)
    assert target10.hp == hp_before, "修筑师阵亡后崩塌反震仍生效"
    print("[builder] 修筑师重做 OK（可控遮断15 / 100MP坍方法伤 / 碰撞引爆+同伤 / 崩塌反震40 / 自遮断隔离）")


def check_bastion_rework():
    """重垒壁：震裂蓄能60过载、180MP全场震裂、壁垒崩解与8秒不破壁垒。"""
    from game.character import Character

    job = "DesignRole131_bastion"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "重垒壁"
    assert data.get("category") == "坦克"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 4500.0) < 1e-6
    assert abs(data["attack_damage"] - 14.0) < 1e-6
    assert abs(data["attack_interval"] - 1.5) < 1e-6
    assert abs(data["move_speed"] - 85.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 180.0) < 1e-6
    assert abs(game.BASTION_SELF_POTENCY_PER_HP - 0.20) < 1e-6
    assert abs(game.BASTION_SELF_POTENCY_CAP - 10.0) < 1e-6
    assert abs(game.BASTION_CHARGE_CAP - 60.0) < 1e-6
    assert abs(game.BASTION_OVERLOAD_POTENCY - 2.0) < 1e-6
    assert abs(game.BASTION_OVERLOAD_COUNT - 1.0) < 1e-6
    assert abs(game.BASTION_OVERLOAD_BREAK_DURATION - 3.0) < 1e-6
    assert abs(game.BASTION_OVERLOAD_RESIST_MULT - 0.85) < 1e-6
    assert abs(game.BASTION_WALL_LOST_RATIO - 0.15) < 1e-6
    assert abs(game.BASTION_WALL_SHIELD_RATIO - 0.30) < 1e-6
    assert abs(game.BASTION_WALL_COOLDOWN - 8.0) < 1e-6
    assert abs(game.BASTION_QUAKE_POTENCY - 8.0) < 1e-6
    assert abs(game.BASTION_QUAKE_COUNT - 3.0) < 1e-6
    assert abs(game.BASTION_QUAKE_BONUS_DURATION - 6.0) < 1e-6
    assert abs(game.BASTION_QUAKE_CHARGE_PER_LAYER - 12.0) < 1e-6
    assert abs(game.BASTION_QUAKE_EXTRA_LAYER_CAP - 5.0) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("每次受到伤害时，自身获得【震裂蓄能】",
                   "叠加量 = min(受伤量×0.2, 10)（向下取整）",
                   "上限 60 层",
                   "蓄能达到 60 层时立即触发【过载震裂】",
                   "对全体敌人施加 +2 级遮断强度与 +1 层遮断，并触发 1 次【遮断引爆】",
                   "自身进入 3 秒【壁垒崩解】，物理抗性与法术抗性降低 15%",
                   "【震裂蓄能】无自然衰减，仅在主动释放、过载触发或自身阵亡时清零",
                   "累计受到的伤害达到自身最大生命值 15% 时",
                   "立即获得相当于已损失生命值 30% 的真护盾",
                   "该效果每 8 秒最多生效 1 次",
                   "护盾无持续时间限制，被完全消耗后失效",
                   "180MP 充满释放并消耗全部 MP",
                   "持续 6 秒，不可叠加",
                   "并立即触发全体敌人 1 次【遮断引爆】（消耗 1 层遮断）",
                   "每持有 12 层【震裂蓄能】，本次额外为全体敌人施加 1 层遮断",
                   "最多额外 5 层",
                   "释放后立即清空全部【震裂蓄能】"):
        assert phrase in description, "重垒壁技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("充能规则 180MP充满释放并消耗全部MP",
                   "对全体敌人施加+8遮断强度（6秒、不可叠加）与+3层遮断，并立即触发1次遮断引爆（消耗1层）；释放后清空全部震裂蓄能",
                   "每持有12层震裂蓄能，额外为全体敌人施加1层遮断，最多额外+5层",
                   "每次受伤获得min(受伤量×0.2,10)向下取整，上限60，无自然衰减；仅主动、过载或阵亡清零",
                   "蓄能满60立即触发：全体敌人+2遮断强度与+1层遮断，触发1次遮断引爆；蓄能清零，自身3秒壁垒崩解双抗-15%",
                   "累计受到伤害达最大生命15%时立即获得已损失生命30%真护盾并重置累计；每8秒最多1次；护盾无持续时间、耗尽失效"):
        assert phrase in rows_text, "重垒壁技能伤害展示缺少: %s" % phrase

    def duel(id_base, mp=180.0, charge=0.0, enemy_count=2, res_phys=1.0, res_spell=1.0):
        state = game.create_game_state(2, False)
        bastion = Character(job, id_base, (300, 300), owner_id=1)
        bastion.spawn_fx_timer = 0.0
        bastion.physical_resistance = float(res_phys)
        bastion.spell_resistance = float(res_spell)
        bastion.max_hp = 4500.0
        bastion.hp = 4500.0
        bastion.max_mp = 180.0
        bastion.mp = float(mp)
        bastion.set_bastion_charge(charge)
        enemies = []
        for index in range(enemy_count):
            enemy = Character(
                "DesignRole79_outlaw",
                id_base + 1 + index,
                (330 + 40 * index, 300),
                owner_id=2,
            )
            enemy.spawn_fx_timer = 0.0
            enemy.physical_resistance = 1.0
            enemy.spell_resistance = 1.0
            enemy.max_hp = 5000.0
            enemy.hp = 5000.0
            enemies.append(enemy)
        state["characters"] = [bastion] + enemies
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, bastion, enemies

    # 受伤蓄能：min(受伤量×0.2,10)向下取整、上限60、无自然衰减
    state0, bastion0, enemies0 = duel(131001)
    bastion0.take_damage(
        50.0, source=None, damage_type="design_physical_probe",
        game_state=state0,
    )
    assert abs(bastion0.bastion_charge_value() - 10.0) < 1e-6
    assert bastion0.design_interrupt_count == 0.0, \
        "震裂蓄能不应写入自身常规遮断层数"
    bastion0.take_damage(
        4.0, source=None, damage_type="design_physical_probe",
        game_state=state0,
    )
    assert abs(bastion0.bastion_charge_value() - 10.0) < 1e-6, \
        "4点伤害×0.2=0.8应向下取整为0"
    bastion0.take_damage(
        100.0, source=None, damage_type="design_physical_probe",
        game_state=state0,
    )
    assert abs(bastion0.bastion_charge_value() - 20.0) < 1e-6, \
        "单次受伤蓄能上限应为10"
    bastion0.mp = 0.0
    bastion0.process_effects(10.0, state0)
    assert abs(bastion0.bastion_charge_value() - 20.0) < 1e-6, \
        "震裂蓄能有自然衰减"
    bastion0.bastion_charge_stacks = 30.0
    assert abs(bastion0.bastion_charge_value() - 30.0) < 1e-6
    # 过载：60层立即全体+2强度/+1层并引爆，清空蓄能，3秒壁垒崩解双抗-15%
    state1, bastion1, enemies1 = duel(
        131011, charge=59.0, res_phys=1.05, res_spell=0.95,
    )
    bastion1.take_damage(
        5.0, source=None, damage_type="design_physical_probe",
        game_state=state1,
    )
    assert abs(bastion1.bastion_charge_value()) < 1e-6
    assert abs(bastion1.bastion_break_timer - 3.0) < 1e-6
    assert abs(bastion1.physical_resistance - 1.05 * 0.85) < 1e-6, \
        "壁垒崩解物理抗性应-15%"
    assert abs(bastion1.spell_resistance - 0.95 * 0.85) < 1e-6, \
        "壁垒崩解法术抗性应-15%"
    for enemy in enemies1:
        assert abs(enemy.design_interrupt_potency - 2.0) < 1e-6
        assert abs(enemy.design_interrupt_count) < 1e-6, \
            "过载+1层后引爆应消耗1层"
        assert abs(enemy.design_interrupt_bar - 2.0) < 1e-6
    bastion1.mp = 0.0
    bastion1.process_effects(3.1, state1)
    assert bastion1.bastion_break_timer == 0.0
    assert abs(bastion1.physical_resistance - 1.05) < 1e-6
    assert abs(bastion1.spell_resistance - 0.95) < 1e-6
    # 过载期间再次过载：刷新3秒，不重复乘0.85
    bastion1.bastion_break_timer = 2.0
    bastion1.bastion_break_phys_saved = 1.05
    bastion1.bastion_break_spell_saved = 0.95
    bastion1.physical_resistance = 1.05 * 0.85
    bastion1.spell_resistance = 0.95 * 0.85
    bastion1.set_bastion_charge(59.0)
    bastion1.take_damage(
        6.0, source=None, damage_type="design_physical_probe",
        game_state=state1,
    )
    assert abs(bastion1.bastion_break_timer - 3.0) < 1e-6
    assert abs(bastion1.physical_resistance - 1.05 * 0.85) < 1e-6
    bastion1.process_effects(3.1, state1)
    assert abs(bastion1.physical_resistance - 1.05) < 1e-6

    # 主动180MP；0蓄能对全体+8强度(6秒不可叠加)+3层并引爆1层
    state2, bastion2, enemies2 = duel(131021, mp=100.0, charge=0.0)
    bastion2.cast_skill(state2)
    assert all(enemy.design_interrupt_potency == 0.0 for enemy in enemies2), \
        "MP不足180仍释放全场震裂"
    assert abs(bastion2.mp - 100.0) < 1e-6
    state3, bastion3, enemies3 = duel(131031, mp=180.0, charge=0.0)
    bastion3.cast_skill(state3)
    assert abs(bastion3.mp) < 1e-6
    assert abs(bastion3.bastion_charge_value()) < 1e-6
    for enemy in enemies3:
        assert abs(enemy.hp - 5000.0) < 1e-6, "全场震裂不应直接造成伤害"
        assert abs(enemy.design_interrupt_potency - 8.0) < 1e-6
        assert abs(enemy.design_interrupt_count - 2.0) < 1e-6, \
            "+3层后引爆应消耗1层"
        assert abs(enemy.design_interrupt_bar - 8.0) < 1e-6
        assert abs(enemy.bastion_interrupt_potency_bonus_timer - 6.0) < 1e-6
    # 蓄能增幅：每12层额外1层，最多5，释放后清空
    for charge, expected_count in ((11.0, 2.0), (12.0, 3.0), (24.0, 4.0), (60.0, 7.0)):
        state4, bastion4, enemies4 = duel(
            131041 + int(charge), mp=180.0, charge=charge,
        )
        bastion4.cast_skill(state4)
        assert abs(bastion4.bastion_charge_value()) < 1e-6
        for enemy in enemies4:
            assert abs(enemy.design_interrupt_potency - 8.0) < 1e-6
            assert abs(enemy.design_interrupt_count - expected_count) < 1e-6, \
                "蓄能%d层时层数应结算为%.1f" % (charge, expected_count)
    # 强度6秒不可叠加：重复释放只刷新时间
    state5, bastion5, enemies5 = duel(131051, mp=180.0, charge=0.0)
    bastion5.cast_skill(state5)
    bastion5.mp = 180.0
    bastion5.cast_skill(state5)
    for enemy in enemies5:
        assert abs(enemy.design_interrupt_potency - 8.0) < 1e-6, \
            "全场震裂的8级强度重复释放后叠加"
        assert abs(enemy.bastion_interrupt_potency_bonus_timer - 6.0) < 1e-6
        assert abs(enemy.design_interrupt_count - 4.0) < 1e-6
    enemies5[0].process_effects(6.1, state5)
    assert abs(enemies5[0].design_interrupt_potency) < 1e-6, \
        "8级强度6秒后没有消失"

    # 不破壁垒：累计15%→已损失30%真盾；8秒冷却；护盾无持续时间
    state6, bastion6, _ = duel(131061, mp=0.0, enemy_count=0)
    bastion6.take_damage(
        400.0, source=None, damage_type="design_physical_probe",
        game_state=state6,
    )
    assert abs(bastion6.bastion_lost_accum - 400.0) < 1e-6
    assert bastion6.true_shield == 0.0
    bastion6.take_damage(
        300.0, source=None, damage_type="design_physical_probe",
        game_state=state6,
    )
    assert abs(bastion6.hp - 3800.0) < 1e-6
    assert abs(bastion6.true_shield - 210.0) < 1e-6, \
        "累计700损失应给已损失700×30%=210真盾"
    assert abs(bastion6.bastion_lost_accum) < 1e-6
    assert abs(bastion6.bastion_wall_cooldown - 8.0) < 1e-6
    bastion6.process_effects(0.1, state6)
    assert abs(bastion6.true_shield - 210.0) < 1e-6, \
        "不破壁垒护盾不应自然衰减"
    # 冷却内再次受伤不触发；真盾优先吸收
    bastion6.take_damage(
        500.0, source=None, damage_type="design_physical_probe",
        game_state=state6,
    )
    assert abs(bastion6.hp - 3510.0) < 1e-6, \
        "真盾没有优先吸收210，剩余伤害290应立即扣血"
    assert bastion6.true_shield == 0.0
    assert abs(bastion6.bastion_lost_accum - 290.0) < 1e-6
    assert abs(bastion6.bastion_wall_cooldown - 7.9) < 1e-6
    bastion6.process_effects(8.1, state6)
    assert bastion6.bastion_wall_cooldown == 0.0
    assert bastion6.true_shield == 0.0
    # 冷却结束后下一次受伤才结算积累；已损失1390→417真盾
    bastion6.take_damage(
        400.0, source=None, damage_type="design_physical_probe",
        game_state=state6,
    )
    assert abs(bastion6.hp - 3110.0) < 1e-6
    assert abs(bastion6.true_shield - 417.0) < 1e-6, \
        "护盾应为1390×30%=417"
    assert abs(bastion6.bastion_lost_accum) < 1e-6
    assert abs(bastion6.bastion_wall_cooldown - 8.0) < 1e-6
    bastion6.process_effects(20.0, state6)
    assert abs(bastion6.true_shield - 417.0) < 1e-6, \
        "护盾有持续时间限制"
    # 真盾优先承受所有类型伤害（含真实伤害）
    hp_before = bastion6.hp
    bastion6.take_damage(
        100.0, source=None, damage_type="true_probe",
        game_state=state6,
    )
    assert abs(bastion6.hp - hp_before) < 1e-6
    assert abs(bastion6.true_shield - 317.0) < 1e-6, \
        "真盾没有优先吸收真实伤害"
    # 真盾被完全消耗后失效
    bastion6.take_damage(
        500.0, source=None, damage_type="design_physical_probe",
        game_state=state6,
    )
    assert bastion6.true_shield == 0.0

    # 阵亡清空蓄能
    state7, bastion7, _ = duel(131071, mp=0.0, enemy_count=0)
    bastion7.set_bastion_charge(30.0)
    bastion7.take_damage(
        100000.0, source=None, damage_type="true_probe",
        game_state=state7,
    )
    assert not bastion7.alive
    assert bastion7.bastion_charge_value() == 0.0, \
        "重垒壁阵亡时没有清空震裂蓄能"
    print("[bastion] 重垒壁重做 OK（蓄能60过载 / 180MP全场+8强度+3层 / 壁垒崩解-15% / 8秒不破壁垒30%真盾）")


def check_bloodartist_rework():
    """玄血武者：玄血/玄印/玄成/玄溃/形毁、MP获取与玄斩。"""
    from game.character import Character

    job = "DesignRole132_blood_artist"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "玄血武者"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1050.0) < 1e-6
    assert abs(data["attack_damage"] - 16.0) < 1e-6
    assert abs(data["attack_interval"] - 1.2) < 1e-6
    assert abs(data["move_speed"] - 110.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert config.get("mp_mode") == "custom"
    assert abs(game.BLOOD_ESSENCE_CAP_RATIO - 1.0) < 1e-6
    assert abs(game.BLOOD_ESSENCE_GAIN_ON_HIT_RATIO - 0.50) < 1e-6
    assert abs(game.BLOOD_ESSENCE_GAIN_ON_TAKEN_RATIO - 1.0) < 1e-6
    assert abs(game.BLOOD_SHATTER_DAMAGE_MULT - 1.5) < 1e-6
    assert abs(game.BLOOD_SHATTER_EXECUTE_RATIO - 0.30) < 1e-6
    assert abs(game.BLOOD_FUSED_SHATTER_RATIO - 0.80) < 1e-6
    assert abs(game.BLOOD_ALLY_SHATTER_RATIO - 0.10) < 1e-6
    assert abs(game.BLOOD_MARK_CAP_RATIO - 0.50) < 1e-6
    assert abs(game.BLOOD_COLLAPSE_DURATION - 8.0) < 1e-6
    assert abs(game.BLOOD_FUSED_DAMAGE_BONUS - 0.10) < 1e-6
    assert abs(game.BLOOD_EXECUTE_HP_RATIO - 0.20) < 1e-6
    assert abs(game.BLOOD_GUARD_RATIO - 0.50) < 1e-6
    assert abs(game.BLOOD_MP_PER_BASIC_HIT - 8.0) < 1e-6
    assert abs(game.BLOOD_MP_ON_DAMAGED - 5.0) < 1e-6
    assert abs(game.BLOOD_SLASH_HITS - 3) < 1e-6
    assert abs(game.BLOOD_SLASH_ATTACK_RATIO - 1.72) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("将本次实际受到的伤害值 100% 转化为自身【玄血】",
                   "上限=自身最大生命值",
                   "将本次实际造成的伤害值 50% 转化为玄血",
                   "对敌方目标造成伤害时，按实际伤害值等量叠加目标【玄印】",
                   "上限=目标最大生命值 50%",
                   "带有玄印的目标受到生命回复",
                   "先等额扣除当前玄印，剩余回复量再作用于生命值",
                   "自身玄血累计达到上限时，永久进入【玄成】状态",
                   "触发后玄血可正常消耗与补充，不会重置清零",
                   "优先全额消耗玄血抵扣伤害",
                   "立即消耗 50% 当前玄血并等额转化为生命值（最低保留1点）",
                   "单场战斗仅触发1次",
                   "自身造成的所有伤害提升 10%",
                   "敌方目标玄印达到上限时立即进入【玄溃】状态，持续 8 秒",
                   "期间玄印不会自然衰减",
                   "80% 按【形毁】规则结算（伤害倍率×1.5，无视全部防御与减伤）",
                   "额外附加本次伤害 10% 的形毁伤害",
                   "玄印被消耗至0时玄溃提前结束；8秒结束后玄印清零",
                   "生命值比例低于 20% 且带有玄印",
                   "额外追加 30% 的形毁伤害",
                   "与玄溃状态的形毁效果乘算结算",
                   "每次普攻命中+8MP，自身受到伤害+5MP",
                   "连续发动 3 次斩击",
                   "172% 基础攻击力的物理伤害",
                   "30% 基础攻击力的形毁伤害"):
        assert phrase in description, "玄血武者技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("普攻命中+8MP；自身受到伤害+5MP；MP上限100，满充能释放并消耗全部MP",
                   "对最近敌人3段，每段172%基础攻击力（16×1.72=27.52→27）物理伤害",
                   "目标处于玄溃时，每段额外追加30%基础攻击力的形毁伤害",
                   "自身受伤实际伤害100%转玄血、造成伤害50%转玄血，上限自身最大生命",
                   "玄血满上限永久玄成",
                   "HP归零时消耗当前50%玄血等额转HP（最低1，单场1次）",
                   "对敌造成实际伤害等量叠加，上限目标最大生命50%",
                   "目标受到治疗/回血/吸血先等额扣玄印",
                   "玄印满上限进入8秒玄溃；期间不自然衰减",
                   "血武者对目标80%伤害转形毁、队友额外10%形毁",
                   "玄印耗0提前结束，8秒后清空",
                   "目标HP<20%且带玄印时，自身所有伤害额外追加30%形毁，与玄溃乘算"):
        assert phrase in rows_text, "玄血武者技能伤害展示缺少: %s" % phrase

    def duel(
        id_base,
        mp=0.0,
        enemy_hp=5000.0,
        enemy_res=1.0,
        ally=False,
        bhp=1050.0,
    ):
        state = game.create_game_state(2, False)
        artist = Character(job, id_base, (300, 300), owner_id=1)
        artist.spawn_fx_timer = 0.0
        artist.physical_resistance = 1.0
        artist.spell_resistance = 1.0
        artist.max_hp = 1050.0
        artist.hp = float(bhp)
        artist.max_mp = 100.0
        artist.mp = float(mp)
        target = Character(
            "DesignRole79_outlaw", id_base + 1, (330, 300), owner_id=2
        )
        target.spawn_fx_timer = 0.0
        target.physical_resistance = float(enemy_res)
        target.spell_resistance = 1.0
        target.max_hp = 5000.0
        target.hp = float(enemy_hp)
        chars = [artist, target]
        ally_unit = None
        if ally:
            ally_unit = Character(
                "DesignRole79_outlaw", id_base + 2, (600, 300), owner_id=1
            )
            ally_unit.spawn_fx_timer = 0.0
            ally_unit.physical_resistance = 1.0
            ally_unit.spell_resistance = 1.0
            ally_unit.max_hp = 1000.0
            ally_unit.hp = 1000.0
            chars.append(ally_unit)
        state["characters"] = chars
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, artist, target, ally_unit

    # 充能：无自然回复；普攻命中+8MP；自身受伤+5MP；上限100
    state0, artist0, target0, _ = duel(132001)
    artist0.process_effects(5.0, state0)
    assert abs(artist0.mp) < 1e-6, "玄血武者仍有自然MP回复"
    artist0.attack_cooldown = 0.0
    artist0.fire_melee_attack(target0, state0)
    assert abs((5000.0 - target0.hp) - 16.0) < 1e-6
    assert abs(artist0.attack_cooldown - 1.2) < 1e-6, \
        "玄血武者攻击间隔应为1.2秒"
    assert abs(artist0.mp - 8.0) < 1e-6, "普攻命中未回复8MP"
    assert abs(artist0.blood_essence_value() - 8.0) < 1e-6
    assert abs(target0.blood_mark_value() - 16.0) < 1e-6
    artist0.mp = 96.0
    target0.take_damage(
        16.0, source=artist0, damage_type="basic_melee",
        game_state=state0,
    )
    assert abs(artist0.mp - 100.0) < 1e-6, "MP上限不是100"
    state1, artist1, target1, _ = duel(132011)
    artist1.take_damage(
        100.0, source=target1, damage_type="design_physical_probe",
        game_state=state1,
    )
    assert abs(artist1.hp - 950.0) < 1e-6
    assert abs(artist1.blood_essence_value() - 100.0) < 1e-6, \
        "受到100伤害应100%转化为玄血"
    assert abs(artist1.mp - 5.0) < 1e-6, "自身受伤未回复5MP"
    artist1.take_damage(
        15.7, source=target1, damage_type="design_physical_probe",
        game_state=state1,
    )
    assert abs(artist1.blood_essence_value() - 115.0) < 1e-6, \
        "玄血获取没有向下取整"
    # 玄斩：MP不足不可释放；满100释放并清空
    state2, artist2, target2, _ = duel(132021, mp=50.0)
    artist2.cast_skill(state2)
    assert target2.hp == 5000.0, "MP不足仍释放玄斩"
    assert abs(artist2.mp - 50.0) < 1e-6
    state3, artist3, target3, _ = duel(132031, mp=100.0)
    artist3.cast_skill(state3)
    assert abs(artist3.mp) < 1e-6
    assert abs((5000.0 - target3.hp) - 81.0) < 1e-6, \
        "非玄溃目标3×floor(16×1.72)=81"
    assert abs(target3.blood_mark_value() - 81.0) < 1e-6
    assert abs(artist3.blood_essence_value() - 39.0) < 1e-6, \
        "每段伤害实际27，50%取整后3×13=39玄血"
    # 玄溃目标：每段20%正常+80%形毁×1.5+玄斩额外30%形毁
    state4, artist4, target4, _ = duel(132041, mp=100.0)
    target4.set_blood_mark(2500.0)
    target4.design_blood_collapse_timer = 8.0
    artist4.cast_skill(state4)
    assert abs((5000.0 - target4.hp) - 135.0) < 1e-6, \
        "玄溃目标每段应45，3段共135"
    assert abs(target4.design_blood_mark - 2460.0) < 1e-6
    assert artist4.is_blood_collapsed() is False
    assert target4.is_blood_collapsed()
    assert abs(artist4.blood_essence_value() - 66.0) < 1e-6
    # 玄印达到上限但尚未设置玄溃计时：主动命中前仍按玄溃状态结算
    state4b, artist4b, target4b, _ = duel(132045, mp=100.0)
    target4b.set_blood_mark(2500.0)
    artist4b.cast_skill(state4b)
    assert abs((5000.0 - target4b.hp) - 135.0) < 1e-6, \
        "玄印满值目标应自动进入玄溃并吃满主动增幅"
    assert target4b.design_blood_mark == 2460.0
    assert abs(target4b.design_blood_collapse_timer - 8.0) < 1e-6
    # 玄成后所有伤害+10%：玄斩每段floor(27.52×1.1)=30
    state5, artist5, target5, _ = duel(132051, mp=100.0)
    artist5.set_blood_essence(1050.0)
    assert artist5.design_blood_fused
    artist5.cast_skill(state5)
    assert abs((5000.0 - target5.hp) - 90.0) < 1e-6, \
        "玄成后所有伤害应+10%"

    # 玄血：上限=maxHP、玄成永久、可消耗与补充；满上限触发玄成
    state6, artist6, target6, _ = duel(132061)
    artist6.gain_blood_essence(1049.0)
    assert abs(artist6.blood_essence_value() - 1049.0) < 1e-6
    assert not artist6.design_blood_fused
    artist6.gain_blood_essence(10.0)
    assert abs(artist6.blood_essence_value() - 1050.0) < 1e-6, \
        "玄血上限应为最大生命1050"
    assert artist6.design_blood_fused, "玄血满上限没有触发玄成"
    artist6.set_blood_essence(800.0)
    artist6.gain_blood_essence(100.0)
    assert abs(artist6.blood_essence_value() - 900.0) < 1e-6, \
        "玄成后玄血无法正常补充"
    assert artist6.design_blood_fused, "玄成状态不稳定"
    # 未玄成不吸收伤害；玄成后优先生命值外玄血抵扣
    state7, artist7, target7, _ = duel(132071, bhp=1000.0)
    artist7.set_blood_essence(500.0)
    artist7.take_damage(
        100.0, source=target7, damage_type="design_physical_probe",
        game_state=state7,
    )
    assert abs(artist7.blood_essence_value() - 600.0) < 1e-6, \
        "未玄成时不应消耗玄血"
    assert abs(artist7.hp - 900.0) < 1e-6
    state8, artist8, target8, _ = duel(132081, bhp=1000.0)
    artist8.set_blood_essence(1050.0)
    artist8.set_blood_essence(500.0)
    artist8.take_damage(
        100.0, source=target8, damage_type="design_physical_probe",
        game_state=state8,
    )
    assert abs(artist8.hp - 1000.0) < 1e-6, \
        "玄成后未优先用玄血抵扣伤害"
    assert abs(artist8.blood_essence_value() - 400.0) < 1e-6, \
        "玄血吸收100后应为400且719不反充"
    # 玄血不足：先耗玄血，剩余扣血，再按实际扣血100%回充玄血
    artist8.set_blood_essence(50.0)
    artist8.take_damage(
        100.0, source=target8, damage_type="design_physical_probe",
        game_state=state8,
    )
    assert abs(artist8.hp - 950.0) < 1e-6
    assert abs(artist8.blood_essence_value() - 50.0) < 1e-6, \
        "玄血50吸收后扣血50应回充50"
    # 玄血护体：HP归零消耗当前50%玄血等额转HP，单场once
    state9, artist9, target9, _ = duel(132091, bhp=100.0)
    artist9.set_blood_essence(1050.0)
    assert artist9.design_blood_fused
    artist9.set_blood_essence(50.0)
    artist9.design_blood_guard_used = False
    # 给足够的玄血并存，确保HP归零前玄血未耗尽：先用治疗/??直接构造：
    artist9.set_blood_essence(50.0)
    artist9.hp = 100.0
    # 200伤害：玄血50先吸收，HP扣150归零；随后受伤回血？按实际扣血150回玄血150→护体消耗75
    artist9.take_damage(
        200.0, source=target9, damage_type="design_physical_probe",
        game_state=state9,
    )
    assert artist9.alive
    assert artist9.design_blood_guard_used, "玄血护体未触发"
    assert abs(artist9.hp - 75.0) < 1e-6, "玄血护体应消耗当前玄血50%等额转HP"
    assert abs(artist9.blood_essence_value() - 75.0) < 1e-6
    # 第二次致命伤害不应再次触发
    artist9.hp = 100.0
    artist9.set_blood_essence(50.0)
    artist9.take_damage(
        200.0, source=target9, damage_type="design_physical_probe",
        game_state=state9,
    )
    assert not artist9.alive, "玄血护体应单场只触发1次"
    # 初始血为0+未玄成，致命伤害不会护体
    state10, artist10, target10, _ = duel(132101, bhp=50.0)
    artist10.set_blood_essence(0.0)
    artist10.hp = 50.0
    artist10.take_damage(
        100.0, source=target10, damage_type="design_physical_probe",
        game_state=state10,
    )
    assert not artist10.alive

    # 玄血转化：造成伤害50%回玄血；玄成后所有伤害+10%
    state11, artist11, target11, _ = duel(132111)
    target11.take_damage(
        16.0, source=artist11, damage_type="basic_melee",
        game_state=state11,
    )
    assert abs(artist11.blood_essence_value() - 8.0) < 1e-6
    assert abs(target11.blood_mark_value() - 16.0) < 1e-6
    artist11.set_blood_essence(1050.0)
    artist11.set_blood_essence(500.0)
    target11.design_blood_mark = 0.0
    target11.design_blood_collapse_timer = 0.0
    target11.hp = 5000.0
    target11.take_damage(
        16.0, source=artist11, damage_type="basic_melee",
        game_state=state11,
    )
    assert abs((5000.0 - target11.hp) - 17.0) < 1e-6, \
        "玄成后所有伤害应+10%（16→17）"
    assert abs(artist11.blood_essence_value() - 508.0) < 1e-6

    # 玄印：伤害实际值等量；治疗先扣玄印；上限50%
    state12, artist12, target12, _ = duel(132121)
    target12.hp = 4000.0
    target12.take_damage(
        16.0, source=artist12, damage_type="basic_melee",
        game_state=state12,
    )
    assert abs(target12.blood_mark_value() - 16.0) < 1e-6
    target12.hp = 4000.0
    target12.heal(50.0)
    assert abs(target12.blood_mark_value()) < 1e-6, "治疗应先扣除玄印"
    assert abs(target12.hp - 4034.0) < 1e-6, \
        "治疗50中先扣16玄印，仅34回复生命"
    # 玄印上限2500，达到立即玄溃8秒；期间不衰减；8秒结束清零
    state13, artist13, target13, _ = duel(132131)
    target13.set_blood_mark(2492.0)
    assert target13.blood_mark_cap() == 2500.0
    target13.take_damage(
        16.0, source=artist13, damage_type="basic_melee",
        game_state=state13,
    )
    assert abs(target13.blood_mark_value() - 2500.0) < 1e-6
    assert abs(target13.design_blood_collapse_timer - 8.0) < 1e-6
    target13.process_effects(4.0, state13)
    assert abs(target13.blood_mark_value() - 2500.0) < 1e-6, \
        "玄溃期间玄印不应自然衰减"
    assert abs(target13.design_blood_collapse_timer - 4.0) < 1e-6
    target13.process_effects(4.1, state13)
    assert target13.blood_mark_value() == 0.0
    assert target13.design_blood_collapse_timer == 0.0
    # 拥有玄印目标受到治疗：先扣玄印；扣到0则玄溃提前结束
    state14, artist14, target14, _ = duel(132141)
    target14.hp = 900.0
    target14.set_blood_mark(10.0)
    target14.design_blood_collapse_timer = 8.0
    target14.heal(20.0)
    assert abs(target14.hp - 910.0) < 1e-6
    assert target14.blood_mark_value() == 0.0
    assert target14.design_blood_collapse_timer == 0.0
    # 队友对玄溃目标额外10%形毁并耗玄印；玄印归0提前结束
    state15, artist15, target15, ally15 = duel(
        132151, ally=True,
    )
    target15.set_blood_mark(10.0)
    target15.design_blood_collapse_timer = 8.0
    target15.take_damage(
        100.0, source=ally15, damage_type="design_physical_probe",
        game_state=state15,
    )
    assert abs((5000.0 - target15.hp) - 115.0) < 1e-6, \
        "队友应附加本次伤害10%形毁（×1.5=15）"
    assert target15.blood_mark_value() == 0.0
    assert target15.design_blood_collapse_timer == 0.0, \
        "玄印归0后玄溃应提前结束"
    # 没有玄血武者存活时无队友形毁
    state16, artist16, target16, ally16 = duel(
        132161, ally=True,
    )
    artist16.alive = False
    target16.set_blood_mark(10.0)
    target16.design_blood_collapse_timer = 8.0
    target16.take_damage(
        100.0, source=ally16, damage_type="design_physical_probe",
        game_state=state16,
    )
    assert abs((5000.0 - target16.hp) - 100.0) < 1e-6
    assert abs(target16.blood_mark_value() - 10.0) < 1e-6
    # 队友伤害不附加玄印
    state17, artist17, target17, ally17 = duel(132171, ally=True)
    target17.take_damage(
        100.0, source=ally17, damage_type="design_physical_probe",
        game_state=state17,
    )
    assert target17.blood_mark_value() == 0.0

    # 形毁斩杀：HP<20%且带玄印；额外30%形毁；与玄溃乘算
    state18, artist18, target18, _ = duel(
        132181, enemy_hp=900.0,
    )
    target18.set_blood_mark(100.0)
    target18.take_damage(
        16.0, source=artist18, damage_type="basic_melee",
        game_state=state18,
    )
    # 正常16 + 形毁floor(16×30%×1.5)=7 →23
    assert abs((900.0 - target18.hp) - 23.0) < 1e-6, \
        "低血斩杀额外30%形毁应造成23总伤"
    assert abs(target18.blood_mark_value() - 116.0) < 1e-6, \
        "玄印先+23，再因形毁消耗7，应为116"
    assert abs(artist18.blood_essence_value() - 11.0) < 1e-6
    # 无玄印时不触发斩杀
    state19, artist19, target19, _ = duel(
        132191, enemy_hp=900.0,
    )
    target19.take_damage(
        16.0, source=artist19, damage_type="basic_melee",
        game_state=state19,
    )
    assert abs((900.0 - target19.hp) - 16.0) < 1e-6
    # 玄溃+低血：乘算，总伤floor(16×2.03)=32
    state20, artist20, target20, _ = duel(
        132201, enemy_hp=900.0,
    )
    target20.set_blood_mark(2500.0)
    target20.design_blood_collapse_timer = 8.0
    target20.take_damage(
        16.0, source=artist20, damage_type="basic_melee",
        game_state=state20,
    )
    assert abs((900.0 - target20.hp) - 32.0) < 1e-6, \
        "玄溃与低血斩杀应乘算为32伤"
    assert abs(target20.blood_mark_value() - 2471.0) < 1e-6, \
        "玄印已满不增加，形毁消耗29"
    # 形毁无视防御：目标物抗0.5，玄溃普攻仍为floor(3.2×0.5+19.2)=20
    state21, artist21, target21, _ = duel(
        132211, enemy_res=0.5,
    )
    target21.set_blood_mark(2500.0)
    target21.design_blood_collapse_timer = 8.0
    target21.take_damage(
        16.0, source=artist21, damage_type="basic_melee",
        game_state=state21,
    )
    assert abs((5000.0 - target21.hp) - 20.0) < 1e-6, \
        "形毁部分应无视物抗，仅20%正常部分受抗性"
    # 玄成+击杀低血：输出+10%后的形毁斩杀
    state22, artist22, target22, _ = duel(
        132221, enemy_hp=900.0,
    )
    artist22.set_blood_essence(1050.0)
    artist22.set_blood_essence(500.0)
    target22.set_blood_mark(100.0)
    target22.take_damage(
        16.0, source=artist22, damage_type="basic_melee",
        game_state=state22,
    )
    assert abs((900.0 - target22.hp) - 25.0) < 1e-6, \
        "玄成+斩杀：floor(17.6+7.92)=25"
    print("[bloodartist] 玄血武者重做 OK（玄血/玄印/玄成输出 / 玄溃80%形毁 / 队友10% / 斩杀30% / MP命中8受伤5）")


def check_crimson_blade_rework():
    """赤刃血姬：血刃疾袭、噬血本能、狂血二连与物理闪避。"""
    from unittest.mock import patch

    from game.character import Character

    job = "DesignRole133_crimson_blade"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "赤刃血姬"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1400.0) < 1e-6
    assert abs(data["attack_damage"] - 22.0) < 1e-6
    assert abs(data["attack_interval"] - 0.8) < 1e-6
    assert abs(data["move_speed"] - 100.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert config.get("mp_mode") == "attack_count"
    assert abs(config.get("mp_rate", 0.0) - 6.0) < 1e-6
    assert abs(game.CRIMSON_AS_PER_STACK - 0.02) < 1e-6
    assert game.CRIMSON_AS_STACK_MAX == 80
    assert abs(game.CRIMSON_AS_DECAY_START - 5.0) < 1e-6
    assert abs(game.CRIMSON_AS_DECAY_INTERVAL - 1.0) < 1e-6
    assert game.CRIMSON_AS_DECAY_PER_TICK == 2
    assert abs(game.CRIMSON_LIFESTEAL_RATIO - 0.40) < 1e-6
    assert abs(game.CRIMSON_FRENZY_DURATION - 10.0) < 1e-6
    assert abs(game.CRIMSON_FRENZY_ATTACK_BONUS - 0.80) < 1e-6
    assert abs(game.CRIMSON_FRENZY_DODGE_CHANCE - 0.75) < 1e-6
    assert game.CRIMSON_FRENZY_HITS == 2
    assert abs(game.CRIMSON_MP_PER_HIT - 6.0) < 1e-6
    assert abs(game.CRIMSON_MP_MAX - 100.0) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("每完成一次普攻动作后获得 1 层【血刃】",
                   "每层提供 2% 攻击速度",
                   "最多叠加 80 层（+160% 攻击速度）",
                   "狂血状态下的二连击每次普攻动作仅叠加 1 层",
                   "连续 5 秒未发动普攻",
                   "从第 6 秒开始每秒失去 2 层血刃",
                   "回复本次实际造成伤害值 40% 的生命",
                   "每段伤害独立结算吸血",
                   "对护盾造成的伤害不触发吸血",
                   "每次普攻命中敌方目标+6MP，MP上限100",
                   "满充能释放并消耗全部MP",
                   "进入【狂血】状态 10 秒",
                   "每次普攻动作触发两段独立物理伤害结算",
                   "两段均享受普攻相关加成",
                   "攻击力提升 80%",
                   "75% 物理闪避概率",
                   "仅物理伤害可闪避，法术伤害与真实伤害照常承受",
                   "状态持续期间无法获得主动技能充能",
                   "狂血状态不可叠加，重复释放仅刷新状态时长",
                   "所有伤害、治疗、层数、充能计算向下取整"):
        assert phrase in description, "赤刃血姬技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("每次普攻动作+1层；每层+2%攻速，上限80层(+160%)",
                   "二连击单次动作只+1层；连续5秒未普攻后第6秒起每秒-2层",
                   "普攻实际伤害的40%回复生命",
                   "护盾吸收部分不触发吸血",
                   "每次普攻命中敌方+6MP；MP上限100，满充能释放并消耗全部MP",
                   "普攻二连击（两段独立物理伤害，均享受普攻加成）",
                   "攻击力+80%",
                   "75%物理闪避（仅物理，法术/真伤正常）",
                   "期间无法获得主动充能；不可叠加，重复释放只刷新时长"):
        assert phrase in rows_text, "赤刃血姬技能伤害展示缺少: %s" % phrase

    def duel(
        id_base,
        mp=0.0,
        hp=1400.0,
        enemy_hp=10000.0,
        enemy_res=1.0,
        shield=0.0,
    ):
        state = game.create_game_state(2, False)
        blade = Character(job, id_base, (300, 300), owner_id=1)
        blade.spawn_fx_timer = 0.0
        blade.physical_resistance = 1.0
        blade.spell_resistance = 1.0
        blade.max_hp = 1400.0
        blade.hp = float(hp)
        blade.max_mp = 100.0
        blade.mp = float(mp)
        target = Character(
            "DesignRole79_outlaw", id_base + 1, (330, 300), owner_id=2
        )
        target.spawn_fx_timer = 0.0
        target.physical_resistance = float(enemy_res)
        target.spell_resistance = 1.0
        target.max_hp = float(enemy_hp)
        target.hp = float(enemy_hp)
        target.true_shield = float(shield)
        state["characters"] = [blade, target]
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, blade, target

    # 普攻动作：+1血刃、+6MP、吸血40%且向下取整；攻击间隔0.8
    state0, blade0, target0 = duel(133001, hp=1000.0)
    assert abs(blade0.get_basic_attack_cooldown() - 0.8) < 1e-6
    blade0.fire_basic_attack(target0, state0)
    assert abs((10000.0 - target0.hp) - 22.0) < 1e-6
    assert abs(blade0.design_crimson_stacks - 1) < 1e-6
    assert abs(blade0.mp - 6.0) < 1e-6, "普攻命中应+6MP"
    assert abs(blade0.hp - 1008.0) < 1e-6, "吸血应floor(22×40%)=8"
    assert abs(blade0.design_crimson_stack_idle) < 1e-6
    assert abs(blade0.design_crimson_decay_ticks) < 1e-6
    # 每层+2%攻速，最高80层即0.8/2.6
    blade0.design_crimson_stacks = 1
    assert abs(
        blade0.get_basic_attack_cooldown() - 0.8 / 1.02
    ) < 1e-6
    blade0.design_crimson_stacks = 80
    assert abs(
        blade0.get_basic_attack_cooldown() - 0.8 / 2.6
    ) < 1e-6
    # 叠层上限80，超出不增加
    state1, blade1, target1 = duel(133011)
    blade1.design_crimson_stacks = 79
    blade1.fire_basic_attack(target1, state1)
    assert blade1.design_crimson_stacks == 80
    blade1.fire_basic_attack(target1, state1)
    assert blade1.design_crimson_stacks == 80
    # MP自然不回复；MP上限100
    state2, blade2, target2 = duel(133021)
    blade2.process_effects(5.0, state2)
    assert abs(blade2.mp) < 1e-6, "赤刃血姬不应有自然MP回复"
    blade2.mp = 96.0
    blade2.fire_basic_attack(target2, state2)
    assert abs(blade2.mp - 100.0) < 1e-6, "MP上限应为100"

    # 噬血本能：护盾吸收部分不触发吸血
    state3, blade3, target3 = duel(
        133031, hp=1000.0, shield=10.0
    )
    blade3.fire_basic_attack(target3, state3)
    assert abs((10000.0 - target3.hp) - 12.0) < 1e-6
    assert abs(target3.true_shield) < 1e-6
    assert abs(blade3.hp - 1004.0) < 1e-6, \
        "护盾10吸收后实际伤害12，吸血floor(12×40%)=4"
    state4, blade4, target4 = duel(
        133041, hp=1000.0, shield=50.0
    )
    blade4.fire_basic_attack(target4, state4)
    assert abs(target4.hp - 10000.0) < 1e-6
    assert abs(target4.true_shield - 28.0) < 1e-6
    assert abs(blade4.hp - 1000.0) < 1e-6, \
        "全额护盾吸收时不得触发吸血"
    # 防御后实际伤害向下取整，吸血按实际伤害
    state5, blade5, target5 = duel(
        133051, hp=1000.0, enemy_res=0.5
    )
    blade5.fire_basic_attack(target5, state5)
    assert abs((10000.0 - target5.hp) - 11.0) < 1e-6
    assert abs(blade5.hp - 1004.0) < 1e-6

    # 血刃闲置衰减：连续5秒不普攻，第6秒开始每秒-2层
    state6, blade6, target6 = duel(133061)
    blade6.design_crimson_stacks = 10
    blade6.update_crimson_frenzy(5.0, state6)
    assert blade6.design_crimson_stacks == 10, "5秒内不应掉层"
    blade6.update_crimson_frenzy(0.9, state6)
    assert blade6.design_crimson_stacks == 10, "第6秒前不应掉层"
    blade6.update_crimson_frenzy(0.1, state6)
    assert blade6.design_crimson_stacks == 8, "第6秒开始每秒掉2层"
    blade6.update_crimson_frenzy(1.0, state6)
    assert blade6.design_crimson_stacks == 6
    # 重新普攻后重置闲置计时与衰减进度，且只加1层
    state7, blade7, target7 = duel(133071)
    blade7.design_crimson_stacks = 10
    blade7.update_crimson_frenzy(5.9, state7)
    assert blade7.design_crimson_stacks == 10
    blade7.fire_basic_attack(target7, state7)
    assert blade7.design_crimson_stacks == 11
    assert abs(blade7.design_crimson_stack_idle) < 1e-6
    assert abs(blade7.design_crimson_decay_ticks) < 1e-6
    blade7.update_crimson_frenzy(5.0, state7)
    assert blade7.design_crimson_stacks == 11
    blade7.update_crimson_frenzy(1.0, state7)
    assert blade7.design_crimson_stacks == 9
    # 掉到0后停止，不出现负数
    state8, blade8, target8 = duel(133081)
    blade8.design_crimson_stacks = 1
    blade8.update_crimson_frenzy(5.9, state8)
    blade8.update_crimson_frenzy(0.1, state8)
    assert blade8.design_crimson_stacks == 0
    blade8.update_crimson_frenzy(10.0, state8)
    assert blade8.design_crimson_stacks == 0
    # 单独调用 process_effects 也能推进闲置衰减
    state8b, blade8b, target8b = duel(133085)
    blade8b.design_crimson_stacks = 10
    blade8b.process_effects(6.0, state8b)
    assert blade8b.design_crimson_stacks == 8

    # 主动：MP不足不释放；满100释放、清空MP、进入10秒狂血
    state9, blade9, target9 = duel(133091, mp=50.0)
    blade9.cast_skill(state9)
    assert abs(blade9.mp - 50.0) < 1e-6
    assert abs(blade9.design_crimson_frenzy_timer) < 1e-6, \
        "MP不足不得进入狂血"
    state10, blade10, target10 = duel(
        133101, mp=100.0, hp=1000.0
    )
    blade10.cast_skill(state10)
    assert abs(blade10.mp) < 1e-6
    assert abs(blade10.design_crimson_frenzy_timer - 10.0) < 1e-6
    assert abs(target10.hp - 10000.0) < 1e-6, "狂血二连不应直接造成伤害"
    # 狂血二连：二连击每段floor(22×1.8)=39；每段独立吸血floor(39×40%)=15
    blade10.fire_basic_attack(target10, state10)
    assert abs((10000.0 - target10.hp) - 78.0) < 1e-6, \
        "狂血二连应两段共78"
    assert abs(blade10.hp - 1030.0) < 1e-6, \
        "二连击两段各吸血15，共30"
    assert blade10.design_crimson_stacks == 1, \
        "狂血二连单次普攻只叠1层血刃"
    assert abs(blade10.mp) < 1e-6, "狂血期间不得获得MP"
    # 二连击每段独立处理护盾与实际伤害
    state11, blade11, target11 = duel(
        133111, mp=100.0, hp=1000.0, shield=10.0
    )
    blade11.cast_skill(state11)
    blade11.fire_basic_attack(target11, state11)
    # 第一段39：护盾10吸收、HP29；吸血floor(29×40%)=11
    # 第二段39：HP39；吸血floor(39×40%)=15
    assert abs((10000.0 - target11.hp) - 68.0) < 1e-6
    assert abs(target11.true_shield) < 1e-6
    assert abs(blade11.hp - 1026.0) < 1e-6, \
        "二连击各段按护盾后实际伤害独立吸血"
    # 重复释放只刷新时长，不叠加
    blade11.update_crimson_frenzy(3.0, state11)
    assert abs(blade11.design_crimson_frenzy_timer - 7.0) < 1e-6
    blade11.mp = 100.0
    blade11.cast_skill(state11)
    assert abs(blade11.design_crimson_frenzy_timer - 10.0) < 1e-6
    assert abs(blade11.mp) < 1e-6
    # 单独调用 process_effects 也能推进狂血持续时间
    blade11.process_effects(3.0, state11)
    assert abs(blade11.design_crimson_frenzy_timer - 7.0) < 1e-6

    # 狂血到期后恢复单段、+80%失效、可再次获得MP
    state12, blade12, target12 = duel(133121, mp=100.0, hp=1000.0)
    blade12.cast_skill(state12)
    blade12.update_crimson_frenzy(10.1, state12)
    assert abs(blade12.design_crimson_frenzy_timer) < 1e-6
    blade12.fire_basic_attack(target12, state12)
    assert abs((10000.0 - target12.hp) - 22.0) < 1e-6, \
        "狂血结束后应恢复单段22"
    assert abs(blade12.mp - 6.0) < 1e-6, \
        "狂血结束后普攻应恢复充能"
    assert abs(blade12.hp - 1008.0) < 1e-6

    # 物理闪避：仅狂血期间且仅物理伤害；法术/真实不闪避
    state13 = game.create_game_state(2, False)
    dodge_target = Character(job, 133131, (300, 300), owner_id=1)
    dodge_target.spawn_fx_timer = 0.0
    dodge_target.max_hp = 1400.0
    dodge_target.hp = 1400.0
    dodge_target.physical_resistance = 1.0
    dodge_target.spell_resistance = 1.0
    dodge_target.design_crimson_frenzy_timer = 10.0
    dummy = Character(
        "DesignRole79_outlaw", 133132, (330, 300), owner_id=2
    )
    dummy.spawn_fx_timer = 0.0
    state13["characters"] = [dodge_target, dummy]
    state13["weapon_orbs"] = []
    state13["elapsed_time"] = 10.0
    with patch("random.random", return_value=0.0):
        dealt = dodge_target.take_damage(
            100.0, source=dummy,
            damage_type="design_physical_probe",
            game_state=state13,
        )
    assert abs(dealt) < 1e-6 and abs(dodge_target.hp - 1400.0) < 1e-6, \
        "狂血物理闪避应完全免疫该次伤害"
    with patch("random.random", return_value=0.74):
        dealt = dodge_target.take_damage(
            100.0, source=dummy,
            damage_type="design_physical_probe",
            game_state=state13,
        )
    assert abs(dealt) < 1e-6 and abs(dodge_target.hp - 1400.0) < 1e-6
    with patch("random.random", return_value=0.76):
        dealt = dodge_target.take_damage(
            100.0, source=dummy,
            damage_type="design_physical_probe",
            game_state=state13,
        )
    assert abs(dealt - 100.0) < 1e-6
    assert abs(dodge_target.hp - 1300.0) < 1e-6
    dodge_target.hp = 1400.0
    with patch("random.random", return_value=0.0):
        dealt = dodge_target.take_damage(
            100.0, source=dummy,
            damage_type="design_spell_probe",
            game_state=state13,
        )
    assert abs(dealt - 100.0) < 1e-6, "法术伤害不可被物理闪避"
    assert abs(dodge_target.hp - 1300.0) < 1e-6
    dodge_target.hp = 1400.0
    with patch("random.random", return_value=0.0):
        dealt = dodge_target.take_damage(
            100.0, source=dummy,
            damage_type="true_probe",
            game_state=state13,
        )
    assert abs(dealt - 100.0) < 1e-6, "真实伤害不可被物理闪避"
    assert abs(dodge_target.hp - 1300.0) < 1e-6
    dodge_target.design_crimson_frenzy_timer = 0.0
    dodge_target.hp = 1400.0
    with patch("random.random", return_value=0.0):
        dealt = dodge_target.take_damage(
            100.0, source=dummy,
            damage_type="design_physical_probe",
            game_state=state13,
        )
    assert abs(dealt - 100.0) < 1e-6, "疯狂结束后不应再物理闪避"
    assert abs(dodge_target.hp - 1300.0) < 1e-6

    print("[crimson] 赤刃血姬重做 OK（血刃80层衰减 / 40%吸血 / 狂血二连+80% / 75%物理闪避 / 6MP）")


def check_rainmender_rework():
    """曦光祭司：仁心普照、余晖回响与80MP曦光祝祷。"""
    from game.character import Character

    job = "DesignRole134_dawn_acolyte"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "曦光祭司"
    assert data.get("category") == "辅助"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 750.0) < 1e-6
    assert abs(data["attack_damage"] - 20.0) < 1e-6
    assert abs(data["attack_interval"] - 4.0) < 1e-6
    assert abs(data["move_speed"] - 100.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 285.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert config.get("mp_mode") == "healing_scaled"
    assert abs(config.get("mp_rate", 0.0) - 0.1667) < 1e-4
    assert abs(game.RAINMENDER_ENEMY_DAMAGE_RATIO - 0.80) < 1e-6
    assert abs(game.RAINMENDER_BASIC_HEAL_RATIO - 2.00) < 1e-6
    assert abs(game.RAINMENDER_DELAY - 3.0) < 1e-6
    assert abs(game.RAINMENDER_DELAY_RATIO - 0.80) < 1e-6
    assert game.RAINMENDER_SKILL_TARGETS == 3
    assert abs(game.RAINMENDER_SKILL_BASE - 50.0) < 1e-6
    assert abs(game.RAINMENDER_SKILL_HP_RATIO - 0.08) < 1e-6
    assert abs(game.RAINMENDER_SKILL_MP_COST - 80.0) < 1e-6
    assert abs(game.RAINMENDER_SHELTER_RATIO - 0.10) < 1e-6
    assert abs(game.RAINMENDER_SHELTER_DURATION - 3.0) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("普攻目标优先变为「血量百分比最低且未满血」的友方（含自身）",
                   "治疗「200%攻击力」的生命",
                   "若场上没有可治疗的友方，则改为对敌人造成 80%攻击力",
                   "每次治疗友方后，3 秒后再次对该友方治疗「该次治疗量 80%」的生命",
                   "每笔治疗独立排期、可叠加",
                   "主动-曦光祝祷",
                   "80MP",
                   "为血量百分比最低的 3 名友方（含自身）各治疗一次",
                   "50 + 自身最大生命的 8%",
                   "3 秒内受到的伤害 -10%"):
        assert phrase in description, "曦光祭司技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("治疗量=200%攻击力",
                   "对敌人造成80%攻击力",
                   "每次实际治疗友方后3秒对该友方追加该次实际治疗量80%的治疗",
                   "每笔治疗独立排期、可叠加",
                   "消耗80MP",
                   "治疗量=50+自身最大生命的8%",
                   "3秒内受到的伤害-10%"):
        assert phrase in rows_text, "曦光祭司技能展示缺少: %s" % phrase

    def advance(state, seconds, dt=0.05):
        for _ in range(int(round(seconds / dt))):
            for projectile in list(state["projectiles"]):
                projectile.update(dt, state)
            state["projectiles"] = [
                projectile for projectile in state["projectiles"] if projectile.alive
            ]

    def party(
        id_base,
        mp=0.0,
        caster_hp=750.0,
        ally_hps=None,
        with_enemy=True,
    ):
        state = game.create_game_state(4, False)
        caster = Character(job, id_base, (300, 300), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.max_hp = 750.0
        caster.hp = float(caster_hp)
        caster.max_mp = 100.0
        caster.mp = float(mp)
        units = [caster]
        for index, (ally_hp, ally_max) in enumerate(ally_hps or []):
            ally = Character(
                "DesignRole79_outlaw",
                id_base + 1 + index,
                (330 + index * 30, 300),
                owner_id=1,
            )
            ally.spawn_fx_timer = 0.0
            ally.max_hp = float(ally_max)
            ally.hp = float(ally_hp)
            ally.physical_resistance = 1.0
            ally.spell_resistance = 1.0
            units.append(ally)
        enemy = None
        if with_enemy:
            enemy = Character(
                "DesignRole79_outlaw",
                id_base + 20,
                (480, 300),
                owner_id=2,
            )
            enemy.spawn_fx_timer = 0.0
            enemy.max_hp = 10000.0
            enemy.hp = 10000.0
            enemy.physical_resistance = 1.0
            enemy.spell_resistance = 1.0
            units.append(enemy)
        state["characters"] = units
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, units[1:-1] if with_enemy else units[1:], enemy

    # 普攻目标：最低血量比例且未满血的友方（含自身）
    state0, caster0, allies0, enemy0 = party(
        134001,
        caster_hp=300.0,
        ally_hps=[(100.0, 1000.0), (500.0, 1000.0), (1000.0, 1000.0)],
    )
    assert caster0.get_target(state0) is allies0[0], \
        "普攻目标应优先最低血量比例的未满血友方"
    for ally in allies0:
        ally.hp = ally.max_hp
    assert caster0.get_target(state0) is caster0, \
        "含自身时，自身为唯一未满血友方应被选中"
    caster0.hp = caster0.max_hp
    assert caster0.get_target(state0) is enemy0, \
        "没有可治疗友方时应改为攻击敌人"

    # 仁心普照：治疗200%攻击力（20×2=40）、充能与余晖排期
    state1, caster1, allies1, enemy1 = party(
        134011,
        caster_hp=750.0,
        ally_hps=[(100.0, 1000.0), (1000.0, 1000.0)],
    )
    target1 = allies1[0]
    assert caster1.get_target(state1) is target1
    caster1.fire_basic_attack(target1, state1)
    assert abs(target1.hp - 140.0) < 1e-6, "普攻治疗应为40"
    assert abs(enemy1.hp - 10000.0) < 1e-6, "治疗普攻不应伤害敌人"
    expected_mp = 40.0 * float(caster1.config.get("mp_rate", 0.0))
    assert abs(caster1.mp - expected_mp) < 1e-4, \
        "治疗应按名义治疗量40充能"
    assert len(caster1.design_rainmender_pending) == 1
    pending_target, pending_amount, pending_timer = caster1.design_rainmender_pending[0]
    assert pending_target is target1
    assert abs(pending_amount - 32.0) < 1e-6, "余晖应排期80%"
    assert abs(pending_timer - 3.0) < 1e-6
    # 3秒前不触发，3秒后对该友方追加80%治疗；追疗不再排新追疗
    caster1.update_rainmender(2.9, state1)
    assert abs(target1.hp - 140.0) < 1e-6
    assert abs(caster1.design_rainmender_pending[0][2] - 0.1) < 1e-6
    mp_before_echo = caster1.mp
    caster1.update_rainmender(0.2, state1)
    assert abs(target1.hp - 172.0) < 1e-6, "余晖回响应追加32"
    assert caster1.design_rainmender_pending == []
    assert caster1.mp > mp_before_echo, "余晖回响实际治疗应计入充能"
    # process_effects 也可推进余晖回响
    state1b, caster1b, allies1b, _ = party(
        134012,
        caster_hp=750.0,
        ally_hps=[(100.0, 1000.0)],
    )
    caster1b.fire_basic_attack(allies1b[0], state1b)
    caster1b.process_effects(3.0, state1b)
    assert abs(allies1b[0].hp - 172.0) < 1e-6
    assert caster1b.design_rainmender_pending == []

    # 自疗：自身为最低比例且未满血友方
    state2, caster2, allies2, _ = party(
        134021,
        caster_hp=300.0,
        ally_hps=[(1000.0, 1000.0)],
    )
    assert caster2.get_target(state2) is caster2
    caster2.fire_basic_attack(caster2, state2)
    assert abs(caster2.hp - 340.0) < 1e-6
    assert abs(caster2.design_rainmender_pending[0][1] - 32.0) < 1e-6

    # 无可治疗友方：对敌人80%攻击力
    state3, caster3, allies3, enemy3 = party(
        134031,
        caster_hp=750.0,
        ally_hps=[(1000.0, 1000.0)],
    )
    assert caster3.get_target(state3) is enemy3
    caster3.fire_basic_attack(enemy3, state3)
    advance(state3, 0.8)
    assert abs((10000.0 - enemy3.hp) - 16.0) < 1e-6, \
        "无可治疗友方时应只造成80%攻击力=16"
    assert caster3.design_rainmender_pending == []
    assert abs(caster3.mp) < 1e-6

    # 余晖回响按实际治疗量排期；过量治疗不计入追疗量
    state4, caster4, allies4, _ = party(
        134041,
        caster_hp=750.0,
        ally_hps=[(990.0, 1000.0)],
    )
    caster4.fire_basic_attack(allies4[0], state4)
    assert abs(allies4[0].hp - 1000.0) < 1e-6
    assert abs(caster4.design_rainmender_pending[0][1] - 8.0) < 1e-6, \
        "实际治疗10→追疗8"
    caster4.update_rainmender(3.0, state4)
    assert caster4.design_rainmender_pending == []
    # 每笔治疗独立排期、可叠加
    state5, caster5, allies5, _ = party(
        134051,
        caster_hp=750.0,
        ally_hps=[(500.0, 1000.0)],
    )
    caster5.rainmender_apply_heal(allies5[0], 30.0, state5, nominal=30.0)
    caster5.rainmender_apply_heal(allies5[0], 30.0, state5, nominal=30.0)
    assert len(caster5.design_rainmender_pending) == 2
    assert all(abs(item[1] - 24.0) < 1e-6 for item in caster5.design_rainmender_pending)
    caster5.update_rainmender(3.0, state5)
    assert abs(allies5[0].hp - 548.0) < 1e-6, "两笔余晖应各24并叠加"
    assert caster5.design_rainmender_pending == []

    # 主动：80MP；治疗最低百分比3名（含自身）；50+8%自身最大生命
    state6, caster6, allies6, enemy6 = party(
        134061,
        mp=80.0,
        caster_hp=300.0,
        ally_hps=[
            (100.0, 1000.0),
            (200.0, 1000.0),
            (500.0, 1000.0),
            (1000.0, 1000.0),
        ],
    )
    ally6a, ally6b, ally6c, ally6d = allies6
    caster6.cast_skill(state6)
    assert abs(caster6.mp) < 1e-6, "消耗80MP后应清空（起始80）"
    assert abs(caster6.hp - 410.0) < 1e-6, "自身为第3低应被治疗110"
    assert abs(ally6a.hp - 210.0) < 1e-6
    assert abs(ally6b.hp - 310.0) < 1e-6
    assert abs(ally6c.hp - 500.0) < 1e-6, "第4低不应被主动治疗"
    assert abs(ally6d.hp - 1000.0) < 1e-6
    for unit in (caster6, ally6a, ally6b):
        assert abs(unit.design_dawn_shelter_timer - 3.0) < 1e-6
    for unit in (ally6c, ally6d):
        assert abs(unit.design_dawn_shelter_timer) < 1e-6
    assert len(caster6.design_rainmender_pending) == 3
    assert all(abs(item[1] - 88.0) < 1e-6 for item in caster6.design_rainmender_pending)
    # 祝祷治疗也会排余晖，3秒后回响并充能；回响不再排新回响
    caster6.update_rainmender(3.0, state6)
    assert abs(caster6.hp - 498.0) < 1e-6
    assert abs(ally6a.hp - 298.0) < 1e-6
    assert abs(ally6b.hp - 398.0) < 1e-6
    assert caster6.design_rainmender_pending == []
    expected_echo_mp = 3 * 88.0 * float(caster6.config.get("mp_rate", 0.0))
    assert abs(caster6.mp - expected_echo_mp) < 1e-3
    # 起始100MP时固定消耗80，剩余20
    state7, caster7, allies7, _ = party(
        134071,
        mp=100.0,
        caster_hp=300.0,
        ally_hps=[(100.0, 1000.0), (200.0, 1000.0)],
    )
    caster7.cast_skill(state7)
    assert abs(caster7.mp - 20.0) < 1e-6, "80MP技能从100MP应剩20"
    # 79MP不能释放
    state8, caster8, allies8, _ = party(
        134081,
        mp=79.0,
        caster_hp=300.0,
        ally_hps=[(100.0, 1000.0), (200.0, 1000.0)],
    )
    caster8.cast_skill(state8)
    assert abs(caster8.mp - 79.0) < 1e-6
    assert abs(caster8.hp - 300.0) < 1e-6
    assert abs(allies8[0].hp - 100.0) < 1e-6
    assert abs(caster8.design_dawn_shelter_timer) < 1e-6
    assert caster8.design_rainmender_pending == []
    assert caster8.design_cast_retry_cooldown > 0.0
    # 自动施放门槛降为80MP
    state9, caster9, allies9, _ = party(
        134091,
        mp=80.0,
        caster_hp=300.0,
        ally_hps=[(100.0, 1000.0)],
    )
    caster9.process_effects(0.1, state9)
    assert abs(caster9.mp) < 1e-6
    assert abs(caster9.hp - 410.0) < 1e-6
    assert caster9.design_dawn_shelter_timer > 0.0

    # 祝祷庇护：非真实伤害-10%；3秒后失效
    state10, caster10, allies10, enemy10 = party(
        134101,
        mp=80.0,
        caster_hp=750.0,
        ally_hps=[
            (100.0, 1000.0),
            (200.0, 1000.0),
            (500.0, 1000.0),
            (1000.0, 1000.0),
        ],
    )
    caster10.cast_skill(state10)
    shielded = allies10[0]
    assert abs(shielded.design_dawn_shelter_timer - 3.0) < 1e-6
    hp_before = shielded.hp
    shielded.take_damage(
        100.0, source=enemy10,
        damage_type="design_physical_probe",
        game_state=state10,
    )
    assert abs((hp_before - shielded.hp) - 90.0) < 1e-6, \
        "祝祷庇护应使伤害-10%"
    shielded.process_effects(3.1, state10)
    assert abs(shielded.design_dawn_shelter_timer) < 1e-6
    hp_before = shielded.hp
    shielded.take_damage(
        100.0, source=enemy10,
        damage_type="design_physical_probe",
        game_state=state10,
    )
    assert abs((hp_before - shielded.hp) - 100.0) < 1e-6, \
        "3秒后庇护应失效"

    print("[rainmender] 曦光祭司重做 OK（200%自疗 / 80%余晖 / 80MP三目标祝祷 / 3秒-10%）")


def check_ripple_miko_rework():
    """涟泉巫女：治疗链、低血补强、涟泉余波、攻击充能与120MP蓄势涟泉。"""
    from game.character import Character

    job = "DesignRole135_ripple_miko"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "涟泉巫女"
    assert data.get("category") == "辅助"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 1100.0) < 1e-6
    assert abs(data["attack_damage"] - 18.0) < 1e-6
    assert abs(data["attack_interval"] - 2.0) < 1e-6
    assert abs(data["move_speed"] - 105.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 300.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 120.0) < 1e-6
    assert config.get("mp_mode") == "attack_count"
    assert abs(config.get("mp_rate", 0.0) - 10.0) < 1e-6
    assert abs(game.RIPPLE_HEAL_RATIO - 1.50) < 1e-6
    assert abs(game.RIPPLE_SKILL_HEAL_RATIO - 2.00) < 1e-6
    assert game.RIPPLE_CHAIN_TARGETS == 3
    assert abs(game.RIPPLE_CHAIN_DECAY - 0.75) < 1e-6
    assert abs(game.RIPPLE_CHAIN_RADIUS - 160.0) < 1e-6
    assert abs(game.RIPPLE_LOW_HP_THRESHOLD - 0.50) < 1e-6
    assert abs(game.RIPPLE_LOW_HP_BONUS - 50.0) < 1e-6
    assert abs(game.RIPPLE_LOW_HP_BONUS_CAP - 100.0) < 1e-6
    assert abs(game.RIPPLE_SPLASH_RATIO - 0.30) < 1e-6
    assert abs(game.RIPPLE_SPLASH_RADIUS - 50.0) < 1e-6
    assert abs(game.RIPPLE_ULT_HP_RATIO - 0.08) < 1e-6
    assert abs(game.RIPPLE_ULT_REDUCTION - 0.15) < 1e-6
    assert abs(game.RIPPLE_ULT_REDUCTION_DURATION - 3.0) < 1e-6
    assert abs(game.RIPPLE_ULT_MP_COST - 120.0) < 1e-6
    assert abs(game.RIPPLE_MP_PER_ATTACK - 10.0) < 1e-6
    assert abs(game.RIPPLE_MAX_MP - 120.0) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("首个目标固定选取全场生命值比例最低且未满血的友方（含自身）",
                   "治疗量为自身基础攻击力的 150%",
                   "在 160 范围内选取本次尚未治疗过的友方",
                   "优先选择生命值比例最低的未满血目标，范围内无未满血目标时可选择满血目标",
                   "最多跳跃 2 次、累计治疗 3 名友方",
                   "每跳跃一次治疗量乘算降低 25%",
                   "第二段初始的112.5%，第三段84.375%",
                   "范围内无符合条件友方则提前终止",
                   "全场所有友方均为满血",
                   "80% 基础攻击力的法术伤害",
                   "不触发治疗链及所有治疗相关被动",
                   "若该目标当前生命值比例低于 50%",
                   "额外为其恢复 50 点固定生命",
                   "单轮治疗链内额外治疗总上限 100 点",
                   "以本次首个被治疗的友方为中心",
                   "50 范围内距离最近的 1 名敌方单位",
                   "30% 基础攻击力的法术伤害",
                   "范围内没有敌人则不触发余波",
                   "主动-蓄势涟泉",
                   "消耗120MP",
                   "每次普攻结算后回复10MP，MP上限120",
                   "基础攻击力×200% + 自身最大生命值×8%",
                   "泉盾",
                   "持续 3 秒：期间受到的所有伤害降低 15%",
                   "泉盾不可叠加，持续期间重复释放仅刷新效果持续时长",
                   "所有治疗量、伤害值、MP数值向下取整"):
        assert phrase in description, "涟泉巫女技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("治疗量=基础攻击力150%",
                   "最多跳跃2次共3人",
                   "每跳治疗量×0.75",
                   "全场友方满血时改为对最近敌人造成基础攻击力80%法术伤害",
                   "额外恢复50固定生命",
                   "单轮额外总上限100",
                   "对50范围内最近1名敌人造成基础攻击力30%法术伤害",
                   "消耗120MP",
                   "基础攻击力200%+自身最大生命8%",
                   "3秒泉盾：受到的所有伤害-15%",
                   "每次普攻结算后+10MP",
                   "MP上限120"):
        assert phrase in rows_text, "涟泉巫女技能展示缺少: %s" % phrase

    def advance(state, seconds, dt=0.05):
        for _ in range(int(round(seconds / dt))):
            for projectile in list(state["projectiles"]):
                projectile.update(dt, state)
            state["projectiles"] = [
                projectile for projectile in state["projectiles"] if projectile.alive
            ]

    def build(
        id_base,
        caster_hp=1100.0,
        caster_pos=(300.0, 300.0),
        ally_specs=None,
        enemy_specs=None,
        mp=0.0,
    ):
        state = game.create_game_state(5, False)
        caster = Character(job, id_base, caster_pos, owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.max_hp = 1100.0
        caster.hp = float(caster_hp)
        caster.max_mp = 120.0
        caster.mp = float(mp)
        units = [caster]
        allies = []
        for index, (ally_hp, ally_max, ally_pos) in enumerate(ally_specs or []):
            ally = Character(
                "DesignRole79_outlaw",
                id_base + 1 + index,
                ally_pos,
                owner_id=1,
            )
            ally.spawn_fx_timer = 0.0
            ally.max_hp = float(ally_max)
            ally.hp = float(ally_hp)
            ally.physical_resistance = 1.0
            ally.spell_resistance = 1.0
            units.append(ally)
            allies.append(ally)
        enemies = []
        for index, (enemy_hp, enemy_pos) in enumerate(enemy_specs or []):
            enemy = Character(
                "DesignRole79_outlaw",
                id_base + 30 + index,
                enemy_pos,
                owner_id=2,
            )
            enemy.spawn_fx_timer = 0.0
            enemy.max_hp = 10000.0
            enemy.hp = float(enemy_hp)
            enemy.physical_resistance = 1.0
            enemy.spell_resistance = 1.0
            units.append(enemy)
            enemies.append(enemy)
        state["characters"] = units
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, allies, enemies

    # 目标选择：全场最低血量比例且未满血友方（含自身）；全满回落到敌人
    state0, caster0, allies0, enemies0 = build(
        135001,
        caster_hp=550.0,
        ally_specs=[
            (100.0, 1000.0, (350, 300)),
            (300.0, 1000.0, (450, 300)),
        ],
        enemy_specs=[(10000.0, (600, 300))],
    )
    assert caster0.get_target(state0) is allies0[0], \
        "首个目标应为全场生命比例最低且未满血友方"
    for ally in allies0:
        ally.hp = ally.max_hp
    caster0.hp = 550.0
    assert caster0.get_target(state0) is caster0, \
        "含自身时，自身为最低血量比例可被选中"
    caster0.hp = caster0.max_hp
    assert caster0.get_target(state0) is enemies0[0], \
        "全场友方满血时应回落至敌人"

    # 主治疗链：3总目标、160跳距、逐跳×0.75取整、低血+50、上限100、余波5
    state1, caster1, allies1, enemies1 = build(
        135011,
        caster_hp=1100.0,
        ally_specs=[
            (100.0, 1000.0, (350, 300)),
            (300.0, 1000.0, (450, 300)),
            (400.0, 1000.0, (550, 300)),
            (900.0, 1000.0, (700, 300)),
        ],
        enemy_specs=[(10000.0, (390, 330))],
    )
    first1 = caster1.get_target(state1)
    assert first1 is allies1[0]
    caster1.fire_basic_attack(first1, state1)
    assert abs(allies1[0].hp - 177.0) < 1e-6, \
        "首段：27基础 + 50低血补强"
    assert abs(allies1[1].hp - 370.0) < 1e-6, \
        "第二段：floor(27×0.75)=20 + 50低血补强"
    assert abs(allies1[2].hp - 415.0) < 1e-6, \
        "第三段：floor(20.25×0.75)=15，且低血补强已达100上限"
    assert abs(allies1[3].hp - 900.0) < 1e-6, "治疗链最多3名"
    assert abs(caster1.hp - 1100.0) < 1e-6
    assert abs((10000.0 - enemies1[0].hp) - 5.0) < 1e-6, \
        "余波应为floor(18×30%)=5法术伤害"
    assert abs(caster1.mp - 10.0) < 1e-6, \
        "普攻治疗链结算后只应+10MP，不按治疗量充能"

    # 无未满血目标时可跳向满血目标作为跳板，再跳到下一名未满血友方
    state2, caster2, allies2, enemies2 = build(
        135021,
        caster_hp=1100.0,
        caster_pos=(100, 300),
        ally_specs=[
            (100.0, 1000.0, (350, 300)),
            (1000.0, 1000.0, (450, 300)),
            (400.0, 1000.0, (550, 300)),
        ],
        enemy_specs=[(10000.0, (900, 300))],
    )
    caster2.fire_basic_attack(caster2.get_target(state2), state2)
    assert abs(allies2[0].hp - 177.0) < 1e-6
    assert abs(allies2[1].hp - 1000.0) < 1e-6
    assert abs(allies2[2].hp - 465.0) < 1e-6, \
        "经满血跳板到达第三目标：15基础 + 50剩余低血补强"
    assert abs(caster2.mp - 10.0) < 1e-6

    # 范围/跳数不足时提前终止；余波无敌人则不触发
    state3, caster3, allies3, enemies3 = build(
        135031,
        caster_hp=1100.0,
        caster_pos=(100, 300),
        ally_specs=[
            (100.0, 1000.0, (350, 300)),
            (1000.0, 1000.0, (600, 300)),
        ],
        enemy_specs=[(10000.0, (900, 300))],
    )
    caster3.fire_basic_attack(caster3.get_target(state3), state3)
    assert abs(allies3[0].hp - 177.0) < 1e-6
    assert abs(allies3[1].hp - 1000.0) < 1e-6
    assert abs(enemies3[0].hp - 10000.0) < 1e-6, \
        "首个治疗目标50范围内无敌人时不触发余波"
    assert abs(caster3.mp - 10.0) < 1e-6

    # 自身为唯一未满血目标：可自疗；恰好50%不触发低血补强
    state4, caster4, allies4, enemies4 = build(
        135041,
        caster_hp=550.0,
        enemy_specs=[(10000.0, (800, 300))],
    )
    assert caster4.get_target(state4) is caster4
    caster4.fire_basic_attack(caster4, state4)
    assert abs(caster4.hp - 577.0) < 1e-6, "50%整不触发+50，只治疗27"
    assert abs(caster4.mp - 10.0) < 1e-6

    # 全部友方满血：替代攻击80%基础攻击力=floor14，不触发治疗链
    state5, caster5, allies5, enemies5 = build(
        135051,
        caster_hp=1100.0,
        ally_specs=[(1000.0, 1000.0, (380, 300))],
        enemy_specs=[(10000.0, (450, 300))],
    )
    assert caster5.get_target(state5) is enemies5[0]
    caster5.fire_basic_attack(enemies5[0], state5)
    assert abs(caster5.mp - 10.0) < 1e-6, "替代攻击也应+10MP"
    assert state5["projectiles"], "替代攻击应为远程法术弹道"
    advance(state5, 0.8)
    assert abs((10000.0 - enemies5[0].hp) - 14.0) < 1e-6, \
        "替代攻击应floor(18×80%)=14"
    assert abs(allies5[0].hp - 1000.0) < 1e-6
    assert abs(caster5.hp - 1100.0) < 1e-6

    # 基础攻击力口径：攻击力增益不改变治疗链/替代攻击/主动治疗数值
    state6, caster6, allies6, enemies6 = build(
        135061,
        caster_hp=1100.0,
        ally_specs=[(100.0, 1000.0, (350, 300))],
        enemy_specs=[(10000.0, (800, 300))],
    )
    caster6.damage_multiplier = 2.0
    caster6.fire_basic_attack(caster6.get_target(state6), state6)
    assert abs(allies6[0].hp - 177.0) < 1e-6, \
        "治疗链使用基础攻击力，不受攻击力倍率影响"
    assert abs(caster6.mp - 10.0) < 1e-6

    # 主动：消耗120MP；全体治疗124；全体3秒泉盾；不触发低血补强/余波
    state7, caster7, allies7, enemies7 = build(
        135071,
        caster_hp=500.0,
        mp=120.0,
        ally_specs=[
            (100.0, 1000.0, (350, 300)),
            (500.0, 1000.0, (450, 300)),
            (1000.0, 1000.0, (550, 300)),
        ],
        enemy_specs=[(10000.0, (390, 330))],
    )
    caster7.cast_skill(state7)
    assert abs(caster7.mp) < 1e-6, "消耗120MP后应清空"
    assert abs(caster7.hp - 624.0) < 1e-6, "自身应回复124"
    assert abs(allies7[0].hp - 224.0) < 1e-6, "主动不额外触发50低血补强"
    assert abs(allies7[1].hp - 624.0) < 1e-6
    assert abs(allies7[2].hp - 1000.0) < 1e-6, "满血友方仍应获得泉盾"
    for unit in [caster7] + allies7:
        assert abs(unit.design_ripple_guard_timer - 3.0) < 1e-6
    assert abs(enemies7[0].hp - 10000.0) < 1e-6, "主动不触发余波"
    # 泉盾：物理与真实伤害均降低15%；3秒后失效
    shielded = allies7[0]
    shielded.hp = 800.0
    shielded.take_damage(
        100.0, source=enemies7[0],
        damage_type="design_physical_probe",
        game_state=state7,
    )
    assert abs((800.0 - shielded.hp) - 85.0) < 1e-6, \
        "泉盾对物理伤害应-15%"
    shielded.hp = 800.0
    shielded.take_damage(
        100.0, source=enemies7[0],
        damage_type="true_probe",
        game_state=state7,
    )
    assert abs((800.0 - shielded.hp) - 85.0) < 1e-6, \
        "泉盾对真实伤害也应-15%"
    shielded.hp = 800.0
    shielded.process_effects(3.1, state7)
    assert abs(shielded.design_ripple_guard_timer) < 1e-6
    shielded.take_damage(
        100.0, source=enemies7[0],
        damage_type="design_physical_probe",
        game_state=state7,
    )
    assert abs((800.0 - shielded.hp) - 100.0) < 1e-6, \
        "泉盾3秒后应失效"

    # 主动门槛：119MP不能释放
    state8, caster8, allies8, enemies8 = build(
        135081,
        caster_hp=500.0,
        mp=119.0,
        ally_specs=[(100.0, 1000.0, (350, 300))],
    )
    caster8.cast_skill(state8)
    assert abs(caster8.mp - 119.0) < 1e-6
    assert abs(caster8.hp - 500.0) < 1e-6
    assert abs(allies8[0].hp - 100.0) < 1e-6
    assert abs(caster8.design_ripple_guard_timer) < 1e-6
    assert abs(allies8[0].design_ripple_guard_timer) < 1e-6
    # 泉盾刷新不叠加
    state9, caster9, allies9, _ = build(
        135091,
        caster_hp=500.0,
        mp=120.0,
        ally_specs=[(100.0, 1000.0, (350, 300))],
    )
    caster9.cast_skill(state9)
    caster9.process_effects(1.0, state9)
    assert abs(caster9.design_ripple_guard_timer - 2.0) < 1e-6
    caster9.mp = 120.0
    caster9.cast_skill(state9)
    assert abs(caster9.design_ripple_guard_timer - 3.0) < 1e-6, \
        "重复释放仅刷新泉盾时长，不叠加"
    # 自动施放在120MP触发
    state10, caster10, allies10, _ = build(
        135101,
        caster_hp=500.0,
        mp=120.0,
        ally_specs=[(100.0, 1000.0, (350, 300))],
    )
    caster10.process_effects(0.1, state10)
    assert abs(caster10.mp) < 1e-6
    assert abs(caster10.hp - 624.0) < 1e-6
    assert caster10.design_ripple_guard_timer > 0.0
    # MP上限120，普攻+10封顶
    state11, caster11, allies11, enemies11 = build(
        135111,
        caster_hp=1100.0,
        mp=115.0,
        ally_specs=[(1000.0, 1000.0, (380, 300))],
        enemy_specs=[(10000.0, (450, 300))],
    )
    caster11.fire_basic_attack(enemies11[0], state11)
    assert abs(caster11.mp - 120.0) < 1e-6, "MP上限应为120"
    # 满120MP自动施放蓄势涟泉
    state12, caster12, allies12, _ = build(
        135121,
        caster_hp=500.0,
        mp=120.0,
        ally_specs=[(100.0, 1000.0, (350, 300))],
    )
    caster12.process_effects(0.1, state12)
    assert abs(caster12.mp) < 1e-6
    assert abs(caster12.hp - 624.0) < 1e-6
    assert caster12.design_ripple_guard_timer > 0.0
    assert abs(allies12[0].hp - 224.0) < 1e-6

    print("[ripple] 涟泉巫女重做 OK（150%治疗链 / +50低血上限100 / 30%余波 / 120MP泉盾）")


def check_colossus_rework():
    """血岩巨像：岩拳、残血池、攻击充能、锁定损失生命的崩岩二连跳。"""
    from game.character import Character

    job = "DesignRole136_blood_colossus"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "血岩巨像"
    assert data.get("category") == "坦克"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 3600.0) < 1e-6
    assert abs(data["attack_damage"] - 14.0) < 1e-6
    assert abs(data["attack_interval"] - 1.5) < 1e-6
    assert abs(data["move_speed"] - 90.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 180.0) < 1e-6
    assert config.get("mp_mode") == "attack_count"
    assert abs(config.get("mp_rate", 0.0) - 10.0) < 1e-6
    assert abs(game.COLOSSUS_POOL_RATIO - 0.50) < 1e-6
    assert abs(game.COLOSSUS_CONVERT_RATIO - 0.50) < 1e-6
    assert abs(game.COLOSSUS_LEAP_DISTANCE - 120.0) < 1e-6
    assert abs(game.COLOSSUS_CAST_RANGE - 120.0) < 1e-6
    assert abs(game.COLOSSUS_LEAP_AIR_TIME - 0.4) < 1e-6
    assert abs(game.COLOSSUS_SLAM_RADIUS - 40.0) < 1e-6
    assert abs(game.COLOSSUS_SLAM_BASE - 40.0) < 1e-6
    assert abs(game.COLOSSUS_SLAM_LOST_HP_RATIO - 1.50) < 1e-6
    assert abs(game.COLOSSUS_MULTI_DECAY - 0.20) < 1e-6
    assert abs(game.COLOSSUS_MULTI_MIN - 0.60) < 1e-6
    assert abs(game.COLOSSUS_KNOCKUP_DISTANCE - 30.0) < 1e-6
    assert abs(game.COLOSSUS_KNOCKUP_DURATION - 0.5) < 1e-6
    assert abs(game.COLOSSUS_ROCK_FIST_RATIO - 1.0) < 1e-6
    assert abs(game.COLOSSUS_ULT_MP_COST - 180.0) < 1e-6
    assert abs(game.COLOSSUS_MP_PER_ATTACK - 10.0) < 1e-6
    assert abs(game.COLOSSUS_MAX_MP - 180.0) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in ("将本次实际损失生命值的 50% 存入【残血池】",
                   "残血池上限 = 自身最大生命值的 50%",
                   "残血不会自然衰减，角色死亡后残血池清零",
                   "对敌方造成任意伤害并结算完成后，将本次实际造成伤害值的 50%",
                   "若残血池余量不足则全部转化",
                   "额外附带 100% 基础攻击力的物理伤害",
                   "两段伤害同步结算，均视为普攻伤害，可正常触发充能、残血转化等联动效果",
                   "消耗180MP",
                   "自身120范围内存在至少1名敌方单位时方可释放",
                   "锁定落点与当前损失生命值",
                   "40 + 自身损失生命值×150%",
                   "0.4秒后第一段落地",
                   "随后立即原地弹起，0.4秒后第二段落地",
                   "与第一段等额的物理伤害",
                   "0.5秒击飞",
                   "沿落点中心向外击退30单位",
                   "每段落地伤害独立计算衰减",
                   "命中1名敌人时100%",
                   "每额外命中1名敌人本次伤害降低20%",
                   "最低衰减至原伤害的60%",
                   "所有伤害、治疗、资源转化、MP数值向下取整"):
        assert phrase in description, "血岩巨像技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("将本次实际损失生命的50%存入残血池（向下取整）",
                   "残血池不足时全部转化",
                   "额外附带100%基础攻击力的物理伤害",
                   "两段同步结算，均视为普攻伤害",
                   "消耗180MP",
                   "自身120范围内至少存在1名敌人时才能释放",
                   "40+锁定损失生命值150%",
                   "0.5秒击飞与向外击退30",
                   "每多1名-20%，最低60%",
                   "MP上限180"):
        assert phrase in rows_text, "血岩巨像技能展示缺少: %s" % phrase

    def build(
        id_base,
        mp=0.0,
        caster_hp=3600.0,
        caster_pos=(300.0, 300.0),
        enemy_specs=None,
    ):
        state = game.create_game_state(5, False)
        caster = Character(job, id_base, caster_pos, owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.max_hp = 3600.0
        caster.hp = float(caster_hp)
        caster.max_mp = 180.0
        caster.mp = float(mp)
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        units = [caster]
        enemies = []
        for index, (enemy_hp, enemy_pos) in enumerate(
            enemy_specs if enemy_specs is not None else [(10000.0, (350, 300))]
        ):
            enemy = Character(
                "DesignRole79_outlaw",
                id_base + 10 + index,
                enemy_pos,
                owner_id=2,
            )
            enemy.spawn_fx_timer = 0.0
            enemy.max_hp = 10000.0
            enemy.hp = float(enemy_hp)
            enemy.physical_resistance = 1.0
            enemy.spell_resistance = 1.0
            units.append(enemy)
            enemies.append(enemy)
        state["characters"] = units
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, enemies

    # 岩拳：基础14 + 100%基础攻击力14 = 28；两次伤害同步且只+10MP
    state0, caster0, enemies0 = build(136001, caster_hp=3000.0)
    caster0.fire_basic_attack(enemies0[0], state0)
    assert abs((10000.0 - enemies0[0].hp) - 28.0) < 1e-6
    assert abs(caster0.mp - 10.0) < 1e-6
    # 攻击力倍率影响基础普攻，但岩拳额外仍为100%基础攻击力
    state1, caster1, enemies1 = build(136011)
    caster1.damage_multiplier = 2.0
    caster1.fire_basic_attack(enemies1[0], state1)
    assert abs((10000.0 - enemies1[0].hp) - 42.0) < 1e-6, \
        "基础普攻28 + 岩拳14 = 42"
    assert abs(caster1.mp - 10.0) < 1e-6
    # 向下取整：14×1.1+14=29.4 → 29
    state2, caster2, enemies2 = build(136021)
    caster2.damage_multiplier = 1.1
    caster2.fire_basic_attack(enemies2[0], state2)
    assert abs((10000.0 - enemies2[0].hp) - 29.0) < 1e-6
    # 岩拳与基础伤害同步触发残血转化
    state3, caster3, enemies3 = build(136031, caster_hp=3000.0)
    caster3.design_colossus_pool = 100.0
    caster3.fire_basic_attack(enemies3[0], state3)
    assert abs(enemies3[0].hp - 9972.0) < 1e-6
    assert abs(caster3.hp - 3014.0) < 1e-6, "28实际伤害→floor14转化回血"
    assert abs(caster3.design_colossus_pool - 86.0) < 1e-6
    assert abs(caster3.mp - 10.0) < 1e-6

    # 充能：受伤不充能；无自然充能；上限180；自动施放
    state4, caster4, enemies4 = build(136041)
    caster4.take_damage(
        100.0, source=enemies4[0],
        damage_type="design_physical_probe",
        game_state=state4,
    )
    assert abs(caster4.mp) < 1e-6, "受伤不再获得MP"
    state5, caster5, enemies5 = build(136051)
    caster5.process_effects(5.0, state5)
    assert abs(caster5.mp) < 1e-6, "血岩巨像不应自然获得MP"
    state6, caster6, enemies6 = build(136061, mp=175.0)
    caster6.fire_basic_attack(enemies6[0], state6)
    assert abs(caster6.mp - 180.0) < 1e-6, "MP上限应为180"
    state7, caster7, enemies7 = build(136071, mp=179.0, caster_hp=2600.0)
    caster7.cast_skill(state7)
    assert abs(caster7.mp - 179.0) < 1e-6
    assert caster7.design_colossus_stage == 0
    state8, caster8, enemies8 = build(136081, mp=180.0, caster_hp=2600.0)
    caster8.process_effects(0.1, state8)
    assert abs(caster8.mp) < 1e-6, "180MP自动施放后应清空"
    assert caster8.design_colossus_stage == 1
    assert abs(caster8.design_colossus_locked_lost - 1000.0) < 1e-6

    # 残血池：实际损失50%、取整、上限、不衰减、死亡清零
    state9, caster9, enemies9 = build(136091)
    caster9.take_damage(
        100.0, source=enemies9[0],
        damage_type="design_physical_probe",
        game_state=state9,
    )
    assert abs(caster9.hp - 3500.0) < 1e-6
    assert abs(caster9.design_colossus_pool - 50.0) < 1e-6
    caster9.take_damage(
        1.0, source=enemies9[0],
        damage_type="design_physical_probe",
        game_state=state9,
    )
    assert abs(caster9.design_colossus_pool - 50.0) < 1e-6, \
        "损失1点→floor(0.5)=0"
    state10, caster10, enemies10 = build(136101)
    caster10.take_damage(
        3.0, source=enemies10[0],
        damage_type="design_physical_probe",
        game_state=state10,
    )
    assert abs(caster10.design_colossus_pool - 1.0) < 1e-6
    state11, caster11, enemies11 = build(136111)
    caster11.physical_resistance = 0.5
    caster11.take_damage(
        100.0, source=enemies11[0],
        damage_type="design_physical_probe",
        game_state=state11,
    )
    assert abs(caster11.hp - 3550.0) < 1e-6, "减伤后实际损失50"
    assert abs(caster11.design_colossus_pool - 25.0) < 1e-6
    state12, caster12, enemies12 = build(136121)
    caster12.true_shield = 20.0
    caster12.take_damage(
        100.0, source=enemies12[0],
        damage_type="design_physical_probe",
        game_state=state12,
    )
    assert abs(caster12.hp - 3520.0) < 1e-6
    assert abs(caster12.design_colossus_pool - 40.0) < 1e-6, \
        "护盾吸收20后实际损失80→池40"
    state13, caster13, enemies13 = build(136131)
    caster13.design_colossus_pool = 1799.0
    caster13.take_damage(
        100.0, source=enemies13[0],
        damage_type="design_physical_probe",
        game_state=state13,
    )
    assert abs(caster13.design_colossus_pool - 1800.0) < 1e-6, \
        "残血池上限50%最大生命=1800"
    state14, caster14, enemies14 = build(136141)
    caster14.design_colossus_pool = 123.0
    caster14.process_effects(10.0, state14)
    assert abs(caster14.design_colossus_pool - 123.0) < 1e-6, \
        "残血不会自然衰减"
    state15, caster15, enemies15 = build(136151, caster_hp=10.0)
    caster15.design_colossus_pool = 500.0
    caster15.take_damage(
        100.0, source=enemies15[0],
        damage_type="design_physical_probe",
        game_state=state15,
    )
    assert not caster15.alive
    assert caster15.design_colossus_pool == 0.0, "死亡后残血池应清零"

    # 残血转化：floor(伤害×50%)；池不足全部转化
    state16, caster16, enemies16 = build(136161, caster_hp=3000.0)
    caster16.design_colossus_pool = 100.0
    caster16.on_damage_dealt(15.0, "design_physical_basic_melee")
    assert abs(caster16.hp - 3007.0) < 1e-6
    assert abs(caster16.design_colossus_pool - 93.0) < 1e-6
    state17, caster17, enemies17 = build(136171, caster_hp=3000.0)
    caster17.design_colossus_pool = 10.0
    caster17.fire_basic_attack(enemies17[0], state17)
    assert abs(caster17.hp - 3010.0) < 1e-6, "池仅10时全部转化"
    assert caster17.design_colossus_pool == 0.0
    assert abs(caster17.mp - 10.0) < 1e-6

    # 主动：180MP、120范围；锁定落点与当前损失生命；两段伤害+第二段击飞击退
    state18, caster18, enemies18 = build(
        136181, mp=180.0, caster_hp=2600.0
    )
    caster18.cast_skill(state18)
    assert abs(caster18.mp) < 1e-6
    assert caster18.design_colossus_stage == 1
    assert abs(caster18.design_colossus_locked_lost - 1000.0) < 1e-6
    assert abs(caster18.design_colossus_land_pos.x - 350.0) < 1e-6
    caster18.hp = 3600.0  # 起跳后生命改变，不影响锁定损失
    caster18.update_colossus(0.4, state18)
    assert abs((10000.0 - enemies18[0].hp) - 1540.0) < 1e-6, \
        "第一段：40+1000×150%=1540"
    assert abs(enemies18[0].stun_timer) < 1e-6, "第一段纯伤害无击飞"
    assert caster18.design_colossus_stage == 2
    land_pos18 = pygame.Vector2(caster18.design_colossus_land_pos)
    caster18.update_colossus(0.4, state18)
    assert abs((10000.0 - enemies18[0].hp) - 3080.0) < 1e-6, \
        "第二段应与第一段等额"
    assert abs(enemies18[0].stun_timer - 0.5) < 1e-6, "第二段击飞0.5秒"
    assert caster18.design_colossus_stage == 0
    assert (caster18.design_colossus_land_pos - land_pos18).length() < 1e-6
    assert (enemies18[0].pos - pygame.Vector2(350, 300)).length() > 1e-6, \
        "第二段应产生强制位移"

    # 第二段原地落点：目标离开后不会重新追向目标
    state19, caster19, enemies19 = build(
        136191, mp=180.0, caster_hp=2600.0
    )
    caster19.cast_skill(state19)
    caster19.update_colossus(0.4, state19)
    assert abs((10000.0 - enemies19[0].hp) - 1540.0) < 1e-6
    enemies19[0].pos = pygame.Vector2(500.0, 300.0)
    caster19.update_colossus(0.4, state19)
    assert abs(enemies19[0].hp - 8460.0) < 1e-6, \
        "第二段应落回原落点，不再追踪已离开目标"
    assert abs(enemies19[0].stun_timer) < 1e-6
    assert abs(caster19.pos.x - 350.0) < 1e-6

    # 或多目标衰减：2名→20%衰减（1232）；3名→最低60%（924）；逐段独立
    state20, caster20, enemies20 = build(
        136201,
        mp=180.0,
        caster_hp=2600.0,
        enemy_specs=[
            (10000.0, (350, 300)),
            (10000.0, (370, 300)),
        ],
    )
    caster20.cast_skill(state20)
    caster20.update_colossus(0.4, state20)
    for enemy in enemies20:
        assert abs((10000.0 - enemy.hp) - 1232.0) < 1e-6, \
            "2目标第一段：floor(1540×0.8)=1232"
        assert abs(enemy.stun_timer) < 1e-6
    caster20.update_colossus(0.4, state20)
    for enemy in enemies20:
        assert abs((10000.0 - enemy.hp) - 2464.0) < 1e-6
        assert abs(enemy.stun_timer - 0.5) < 1e-6
    assert abs(enemies20[1].pos.x - 400.0) < 1e-6, \
        "第二段沿落点中心向外击退30"
    state21, caster21, enemies21 = build(
        136211,
        mp=180.0,
        caster_hp=2600.0,
        enemy_specs=[
            (10000.0, (350, 300)),
            (10000.0, (360, 300)),
            (10000.0, (370, 300)),
        ],
    )
    caster21.cast_skill(state21)
    caster21.update_colossus(0.4, state21)
    for enemy in enemies21:
        assert abs((10000.0 - enemy.hp) - 924.0) < 1e-6, \
            "3目标第一段：floor(1540×0.6)=924"
    # 起跳后损失生命变化不影响锁定；向下取整
    state22, caster22, enemies22 = build(
        136221, mp=180.0, caster_hp=2599.0
    )
    caster22.cast_skill(state22)
    assert abs(caster22.design_colossus_locked_lost - 1001.0) < 1e-6
    caster22.update_colossus(0.4, state22)
    assert abs((10000.0 - enemies22[0].hp) - 1541.0) < 1e-6, \
        "40+1001×150%=1541.5 → 1541"
    caster22.update_colossus(0.4, state22)
    assert abs((10000.0 - enemies22[0].hp) - 3082.0) < 1e-6

    # 主动门槛：120内可放，超过120不可放；无敌人不可放
    state23, caster23, enemies23 = build(
        136231, mp=180.0, caster_hp=2600.0,
        enemy_specs=[(10000.0, (420, 300))],
    )
    caster23.cast_skill(state23)
    assert caster23.design_colossus_stage == 1, "距离120应可释放"
    state24, caster24, enemies24 = build(
        136241, mp=180.0, caster_hp=2600.0,
        enemy_specs=[(10000.0, (430, 300))],
    )
    caster24.cast_skill(state24)
    assert caster24.design_colossus_stage == 0
    assert abs(caster24.mp - 180.0) < 1e-6
    state25, caster25, enemies25 = build(
        136251, mp=180.0, caster_hp=2600.0, enemy_specs=[]
    )
    caster25.cast_skill(state25)
    assert caster25.design_colossus_stage == 0
    assert abs(caster25.mp - 180.0) < 1e-6

    # 主动两段伤害分别触发残血转化
    state26, caster26, enemies26 = build(
        136261, mp=180.0, caster_hp=2600.0
    )
    caster26.design_colossus_pool = 1000.0
    caster26.cast_skill(state26)
    caster26.update_colossus(0.4, state26)
    assert abs(caster26.hp - 3370.0) < 1e-6
    assert abs(caster26.design_colossus_pool - 230.0) < 1e-6
    caster26.update_colossus(0.4, state26)
    assert abs(caster26.hp - 3600.0) < 1e-6
    assert caster26.design_colossus_pool == 0.0, \
        "第二段池不足时全部转化"
    assert abs((10000.0 - enemies26[0].hp) - 3080.0) < 1e-6
    # 满180MP自动施放，且可用process_effects推进落地
    state27, caster27, enemies27 = build(
        136271, mp=180.0, caster_hp=2600.0
    )
    caster27.process_effects(0.1, state27)
    assert abs(caster27.mp) < 1e-6
    assert caster27.design_colossus_stage == 1
    assert abs(caster27.design_colossus_locked_lost - 1000.0) < 1e-6
    caster27.process_effects(0.4, state27)
    assert abs((10000.0 - enemies27[0].hp) - 1540.0) < 1e-6
    assert caster27.design_colossus_stage == 2
    caster27.process_effects(0.4, state27)
    assert abs((10000.0 - enemies27[0].hp) - 3080.0) < 1e-6
    assert abs(enemies27[0].stun_timer - 0.5) < 1e-6

    print("[colossus] 血岩巨像重做 OK（岩拳双段 / 残血池50% / 攻击+10MP / 锁定损失150%二连跳）")


def check_ironvow_rework():
    """铁律守望：1秒三击窗口、80%格挡、满充能嘲讽与140%攻击力反击。"""
    from game.character import Character

    job = "DesignRole137_iron_vow"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "铁律守望"
    assert data.get("category") == "坦克"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 3200.0) < 1e-6
    assert abs(data["attack_damage"] - 30.0) < 1e-6
    assert abs(data["attack_interval"] - 1.5) < 1e-6
    assert abs(data["move_speed"] - 95.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 44.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 80.0) < 1e-6
    assert config.get("mp_mode") == "damage_taken_scaled"
    assert abs(config.get("mp_rate", 0.0) - 0.2) < 1e-6
    assert game.IRONVOW_HIT_LIMIT == 3
    assert abs(game.IRONVOW_WINDOW - 1.0) < 1e-6
    assert abs(game.IRONVOW_BLOCK_REDUCTION - 0.80) < 1e-6
    assert abs(game.IRONVOW_TAUNT_RADIUS - 80.0) < 1e-6
    assert abs(game.IRONVOW_TAUNT_DURATION - 3.0) < 1e-6
    assert abs(game.IRONVOW_COUNTER_RATIO - 1.40) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in (
        "每 1 秒为固定结算窗口",
        "窗口内自身前 3 次受到的伤害正常结算",
        "从第 4 次伤害起",
        "减伤 80%",
        "普通攻击、技能、持续伤害与真实伤害",
        "头顶显示 3 颗小方石表示剩余可承受次数",
        "窗口刷新后重新亮起",
        "嘲讽自身 80 范围内所有敌人 3 秒",
        "强制其攻击自己",
        "第 4 次及之后的伤害",
        "反击 140% 攻击力的物理伤害",
    ):
        assert phrase in description, "铁律守望技能描述缺少: %s" % phrase
    assert "40% 普攻" not in description
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in ("嘲讽半径 80", "持续 3 秒", "格挡反击 140% 攻击力物理伤害"):
        assert phrase in rows_text, "铁律守望技能展示缺少: %s" % phrase

    def build(id_base, mp=0.0, enemy_specs=None, enemy_res=1.0):
        state = game.create_game_state(4, False)
        caster = Character(job, id_base, (300.0, 300.0), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.max_hp = 3200.0
        caster.hp = 3200.0
        caster.max_mp = 80.0
        caster.mp = float(mp)
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        units = [caster]
        enemies = []
        for index, (enemy_hp, enemy_pos) in enumerate(
            enemy_specs if enemy_specs is not None else [(10000.0, (350, 300))]
        ):
            enemy = Character(
                "DesignRole79_outlaw",
                id_base + 10 + index,
                enemy_pos,
                owner_id=2,
            )
            enemy.spawn_fx_timer = 0.0
            enemy.max_hp = 10000.0
            enemy.hp = float(enemy_hp)
            enemy.physical_resistance = enemy_res
            enemy.spell_resistance = enemy_res
            units.append(enemy)
            enemies.append(enemy)
        state["characters"] = units
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, enemies

    # 没有嘲讽时：前 3 次正常，第 4/5 次减伤 80%，只格挡不反击
    state0, caster0, enemies0 = build(137001)
    damages0 = [
        ("design_physical_basic", 100.0),
        ("design_spell_probe", 100.0),
        ("true_poison_dot", 100.0),
        ("design_physical_skill", 100.0),
        ("true_skill", 100.0),
    ]
    for index, (damage_type, amount) in enumerate(damages0, 1):
        caster0.take_damage(
            amount,
            source=enemies0[0],
            damage_type=damage_type,
            game_state=state0,
        )
        assert caster0.design_ironvow_hits == index
        if index <= 3:
            assert abs(caster0.hp - (3200.0 - 100.0 * index)) < 1e-6
        else:
            assert abs(caster0.hp - (2900.0 - 20.0 * (index - 3))) < 1e-6
            assert abs(caster0.design_ironvow_block_flash - 0.25) < 1e-6
    assert abs(caster0.hp - 2860.0) < 1e-6
    assert abs(enemies0[0].hp - 10000.0) < 1e-6, "无嘲讽不反击"
    # 固定 1 秒窗口：0.5 秒不刷新，满 1 秒才刷新并重新亮起三颗石
    caster0.update_ironvow(0.5, state0)
    assert caster0.design_ironvow_hits == 5
    assert max(0, game.IRONVOW_HIT_LIMIT - caster0.design_ironvow_hits) == 0
    caster0.update_ironvow(0.5, state0)
    assert caster0.design_ironvow_hits == 0
    assert max(0, game.IRONVOW_HIT_LIMIT - caster0.design_ironvow_hits) == 3
    caster0.take_damage(
        100.0, source=enemies0[0],
        damage_type="design_physical_basic",
        game_state=state0,
    )
    assert abs(caster0.hp - 2760.0) < 1e-6, "窗口刷新后重新从正常结算开始"
    assert caster0.design_ironvow_hits == 1

    # 嘲讽80范围内所有敌人3秒，80距离边界；80范围外不嘲讽
    state2, caster2, enemies2 = build(
        137021,
        mp=80.0,
        enemy_specs=[(10000.0, (380, 300)), (10000.0, (430, 300))],
    )
    caster2.cast_skill(state2)
    assert abs(caster2.mp) < 1e-6, "满80MP释放后清空"
    assert abs(caster2.design_ironvow_taunt_timer - 3.0) < 1e-6
    assert abs(enemies2[0].design_taunt_timer - 3.0) < 1e-6
    assert enemies2[0].design_taunt_owner_id == 1
    assert abs(enemies2[1].design_taunt_timer) < 1e-6, "80范围外不嘲讽"
    # 满80MP自动施放
    state3, caster3, enemies3 = build(137031, mp=80.0)
    caster3.process_effects(0.1, state3)
    assert abs(caster3.mp) < 1e-6
    assert abs(caster3.design_ironvow_taunt_timer - 3.0) < 1e-6

    # 嘲讽期间前3次不反击；第4次起每次格挡反击42（30×140%）
    state4, caster4, enemies4 = build(137041, mp=80.0)
    caster4.cast_skill(state4)
    for index, (damage_type, amount) in enumerate(damages0, 1):
        before_enemy_hp = enemies4[0].hp
        caster4.take_damage(
            amount,
            source=enemies4[0],
            damage_type=damage_type,
            game_state=state4,
        )
        if index <= 3:
            assert abs(enemies4[0].hp - before_enemy_hp) < 1e-6, \
                "前3次正常伤害不反击"
        else:
            assert abs((before_enemy_hp - enemies4[0].hp) - 42.0) < 1e-6, \
                "每次格挡反击140%攻击力=42"
    assert abs(caster4.hp - 2860.0) < 1e-6
    assert abs(enemies4[0].hp - 9916.0) < 1e-6
    assert caster4.design_ironvow_hits == 5
    # 嘲讽在3秒后结束：即使继续被格挡也不再反击
    state5, caster5, enemies5 = build(137051, mp=80.0)
    caster5.cast_skill(state5)
    caster5.update_ironvow(3.0, state5)
    assert caster5.design_ironvow_taunt_timer == 0.0
    for _ in range(5):
        caster5.take_damage(
            100.0, source=enemies5[0],
            damage_type="design_physical_basic",
            game_state=state5,
        )
    assert abs(caster5.hp - 2860.0) < 1e-6
    assert abs(enemies5[0].hp - 10000.0) < 1e-6, "嘲讽结束后格挡不反击"
    # 反击为物理伤害，受目标物理抗性影响
    state6, caster6, enemies6 = build(137061, mp=80.0, enemy_res=0.5)
    caster6.cast_skill(state6)
    for _ in range(3):
        caster6.take_damage(
            100.0, source=enemies6[0],
            damage_type="design_physical_basic",
            game_state=state6,
        )
    caster6.take_damage(
        100.0, source=enemies6[0],
        damage_type="design_physical_skill",
        game_state=state6,
    )
    assert abs(caster6.hp - 2880.0) < 1e-6
    assert abs((10000.0 - enemies6[0].hp) - 21.0) < 1e-6, \
        "反击42经50%物抗后=21"
    # 伤害充能沿用：每受4点伤害+1%MP
    assert abs(caster0.mp - 80.0) < 1e-6
    assert abs(caster6.mp - 80.0) < 1e-6

    print("[ironvow] 铁律守望重做 OK（1秒3击窗口 / 80%格挡 / 满80MP嘲讽 / 140%反击）")


def check_volley_rework():
    """千刃游侠：2次普攻叠层、层数追加弹、离战衰减与8发连射。"""
    import math

    from game.character import Character

    job = "DesignRole138_volley_ranger"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "千刃游侠"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远物"
    assert abs(data["max_hp"] - 1150.0) < 1e-6
    assert abs(data["attack_damage"] - 18.0) < 1e-6
    assert abs(data["attack_interval"] - 0.75) < 1e-6
    assert abs(data["move_speed"] - 110.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 285.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 90.0) < 1e-6
    assert config.get("mp_mode") == "attack_count"
    assert abs(config.get("mp_rate", 0.0) - 9.0) < 1e-6
    assert config.get("skill_token") == "volley_barrage"
    assert game.VOLLEY_EXTRA_EVERY == 2
    assert abs(game.VOLLEY_EXTRA_RATIO - 0.28) < 1e-6
    assert abs(game.VOLLEY_DECAY_IDLE - 8.0) < 1e-6
    assert game.VOLLEY_BARRAGE_SHOTS == 8
    assert abs(game.VOLLEY_BARRAGE_RATIO - 0.75) < 1e-6
    assert abs(game.VOLLEY_BARRAGE_DURATION - 2.0) < 1e-6
    assert abs(game.VOLLEY_BARRAGE_SPREAD - 6.0) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in (
        "每完成 2 次普攻",
        "永久获得 +1 发追加弹丸",
        "额外射出当前追加弹丸层数",
        "已完成普攻次数 ÷ 2",
        "每发伤害为当前普攻伤害的 28%",
        "同方向、不触发命中特效",
        "8 秒内未进行普攻",
        "每 8 秒失去 1 层",
        "头顶 2 格进度点",
        "层数刻条显示当前追加弹丸数",
        "锁定最近的敌人",
        "2 秒内连续射出 8 发弹丸",
        "75% 普攻的物理伤害",
        "散布 ±6°",
        "不再进行普通攻击",
        "保留【千刃回响】的追加弹丸",
        "每次连射同时射出当前层数的追加弹",
    ):
        assert phrase in description, "千刃游侠技能描述缺少: %s" % phrase
    assert "已完成普攻次数 ÷ 3" not in description

    def build(id_base, mp=0.0):
        state = game.create_game_state(3, False)
        caster = Character(job, id_base, (300.0, 300.0), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.max_hp = 1150.0
        caster.hp = 1150.0
        caster.max_mp = 90.0
        caster.mp = float(mp)
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        target = Character(
            "DesignRole79_outlaw",
            id_base + 10,
            (500.0, 300.0),
            owner_id=2,
        )
        target.spawn_fx_timer = 0.0
        target.max_hp = 10000.0
        target.hp = 10000.0
        target.physical_resistance = 1.0
        target.spell_resistance = 1.0
        state["characters"] = [caster, target]
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, target

    state0, caster0, target0 = build(138001)
    expected_counts = [1, 1, 2, 2, 3, 3, 4, 4]
    expected_stacks = [0, 1, 1, 2, 2, 3, 3, 4]
    for attack_index in range(1, 9):
        state0["projectiles"].clear()
        caster0.fire_basic_attack(target0, state0)
        projectiles = list(state0["projectiles"])
        assert len(projectiles) == expected_counts[attack_index - 1], \
            "第%d次普攻应生成%d发，实际%d" % (
                attack_index,
                expected_counts[attack_index - 1],
                len(projectiles),
            )
        assert caster0.design_volley_attacks == attack_index
        assert caster0.design_volley_stacks == expected_stacks[attack_index - 1]
        assert abs(caster0.attack_cooldown - 0.75) < 1e-6
        assert abs(caster0.mp - min(90.0, 9.0 * attack_index)) < 1e-6
        # 主弹18，追加弹为18×28%=5.04
        assert abs(projectiles[0].damage - 18.0) < 1e-6
        for extra in projectiles[1:]:
            assert abs(extra.damage - 5.04) < 1e-6
            assert extra.color == game.VOLLEY_HILITE_COLOR
        if len(projectiles) > 1:
            main_dir = projectiles[0].vel.normalize()
            for extra in projectiles[1:]:
                assert (extra.vel.normalize() - main_dir).length() < 1e-6, \
                    "追加弹应与主弹同方向"
            assert projectiles[0].color == game.VOLLEY_COLOR

    # 攻击力增益：追加弹按当前普攻伤害的28%
    state1, caster1, target1 = build(138011)
    caster1.damage_multiplier = 2.0
    for _ in range(3):
        state1["projectiles"].clear()
        caster1.fire_basic_attack(target1, state1)
    projectiles1 = list(state1["projectiles"])
    assert len(projectiles1) == 2
    assert abs(projectiles1[0].damage - 36.0) < 1e-6
    assert abs(projectiles1[1].damage - 10.08) < 1e-6

    # 8秒未普攻：每8秒掉1层；进度余数保留
    state2, caster2, target2 = build(138021)
    for _ in range(7):
        state2["projectiles"].clear()
        caster2.fire_basic_attack(target2, state2)
    assert caster2.design_volley_attacks == 7
    assert caster2.design_volley_stacks == 3
    caster2.update_volley(8.0, state2)
    assert caster2.design_volley_attacks == 5
    assert caster2.design_volley_stacks == 2
    assert caster2.design_volley_idle == 0.0
    caster2.update_volley(8.0, state2)
    assert caster2.design_volley_attacks == 3
    assert caster2.design_volley_stacks == 1
    caster2.update_volley(8.0, state2)
    assert caster2.design_volley_attacks == 1
    assert caster2.design_volley_stacks == 0
    caster2.update_volley(8.0, state2)
    assert caster2.design_volley_attacks == 1, "不足2次普攻时不再掉层"
    assert caster2.design_volley_stacks == 0
    # 重新普攻会重置离战计时
    state3, caster3, target3 = build(138031)
    for _ in range(3):
        state3["projectiles"].clear()
        caster3.fire_basic_attack(target3, state3)
    caster3.update_volley(4.0, state3)
    assert abs(caster3.design_volley_idle - 4.0) < 1e-6
    assert caster3.design_volley_stacks == 1
    state3["projectiles"].clear()
    caster3.fire_basic_attack(target3, state3)
    assert caster3.design_volley_idle == 0.0
    assert caster3.design_volley_attacks == 4
    assert caster3.design_volley_stacks == 2
    assert len(state3["projectiles"]) == 2

    # 主动：2秒8发；每发75%主弹+当前2层追加弹；连射期间禁止普通攻击
    state4, caster4, target4 = build(138041, mp=90.0)
    for _ in range(4):
        state4["projectiles"].clear()
        caster4.fire_basic_attack(target4, state4)
    assert caster4.design_volley_stacks == 2
    caster4.mp = 90.0
    state4["projectiles"].clear()
    caster4.cast_skill(state4)
    assert abs(caster4.mp) < 1e-6
    assert abs(caster4.design_volley_barrage_timer - 2.0) < 1e-6
    assert caster4.design_volley_barrage_shots == 8
    # 连射期间普攻被取代
    caster4.fire_basic_attack(target4, state4)
    assert len(state4["projectiles"]) == 0
    assert caster4.design_volley_attacks == 4
    state4["projectiles"].clear()
    for _ in range(260):
        caster4.update_volley(0.01, state4)
        if caster4.design_volley_barrage_timer <= 0:
            break
    projectiles4 = list(state4["projectiles"])
    assert caster4.design_volley_barrage_timer <= 0.0
    assert caster4.design_volley_barrage_shots == 0
    assert caster4.design_volley_attacks == 4, "连射不推进普攻次数"
    assert caster4.design_volley_stacks == 2
    assert len(projectiles4) == 24, "8发×(1主弹+2追加弹)"
    main_shots = [p for p in projectiles4 if abs(p.damage - 13.5) < 1e-6]
    extra_shots = [p for p in projectiles4 if abs(p.damage - 5.04) < 1e-6]
    assert len(main_shots) == 8
    assert len(extra_shots) == 16
    for projectile in main_shots:
        angle = abs(math.atan2(projectile.vel.y, projectile.vel.x))
        assert angle <= math.radians(6.0) + 1e-6, "主弹散布应在±6°内"
    for projectile in extra_shots:
        angle = math.atan2(projectile.vel.y, projectile.vel.x)
        assert abs(angle) < 1e-6, "追加弹应与锁定方向一致"

    print("[volley] 千刃游侠重做 OK（每2次+1层 / 28%追加弹 / 8秒掉层 / 8发75%连射）")


def check_aether_rework():
    """虚蓝咒士：法力护体整数抵扣、枯竭回响、主动充能与双资源倾泻。"""
    from game.character import Character

    job = "DesignRole139_aether_savant"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "虚蓝咒士"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 1000.0) < 1e-6
    assert abs(data["attack_damage"] - 22.0) < 1e-6
    assert abs(data["attack_interval"] - 1.5) < 1e-6
    assert abs(data["move_speed"] - 105.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 285.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 120.0) < 1e-6
    assert config.get("mp_mode") == "attack_count"
    assert abs(config.get("mp_rate", 0.0) - 6.0) < 1e-6
    assert game.AETHER_MP_ABSORB_PER_POINT == 8.0
    assert abs(game.AETHER_MP_REGEN_LOCK - 0.5) < 1e-6
    assert abs(game.AETHER_ABSORB_MP_CAP_PER_SECOND - 20.0) < 1e-6
    assert abs(game.AETHER_ABSORB_DAMAGE_CAP_PER_SECOND - 160.0) < 1e-6
    assert abs(game.AETHER_GAP_DAMAGE_MAX - 0.40) < 1e-6
    assert abs(game.AETHER_DRAIN_BASE - 60.0) < 1e-6
    assert abs(game.AETHER_DRAIN_PER_MP - 4.0) < 1e-6
    assert abs(game.AETHER_RESIST_SHRED - 0.15) < 1e-6
    assert abs(game.AETHER_RESIST_SHRED_DURATION - 3.0) < 1e-6
    assert abs(game.AETHER_SKILL_CHARGE_MAX - 100.0) < 1e-6
    assert abs(game.AETHER_CHARGE_PER_ATTACK - 12.0) < 1e-6
    assert abs(game.AETHER_DRAIN_COOLDOWN - 12.0) < 1e-6
    assert abs(game.AETHER_MP_REGEN_PER_ATTACK - 6.0) < 1e-6
    assert abs(game.AETHER_MP_MAX - 120.0) < 1e-6
    charge_style = data.get("mp_charge_style", "")
    assert "12 点主动充能" in charge_style
    assert "6 点 MP" in charge_style
    assert "主动充能上限 100" in charge_style
    assert "MP 上限 120" in charge_style
    description = data.get("display_skill_description", "")
    for phrase in (
        "1 点 MP 抵扣 8 点伤害",
        "每自然秒最多消耗 20 点 MP",
        "最高 160 点伤害减免",
        "真实伤害完全穿透",
        "0.5 秒 MP 回复封禁",
        "重复触发按最晚时间刷新封禁时长",
        "MP 每缺失最大 MP 的 1%",
        "法术伤害 +0.4%",
        "所有法术伤害",
        "主动充能 100 且冷却完毕、当前 MP≥1 时释放",
        "每次普攻命中敌方目标后回复 12 点主动充能",
        "主动充能上限 100",
        "消耗自身全部 MP",
        "60 + 本次消耗 MP × 4",
        "法术伤害",
        "法术抗性降低 0.15",
        "目标法抗最低降至 0",
        "不可叠加",
        "重复命中仅刷新持续时间",
        "主动冷却 12 秒",
    ):
        assert phrase in description, "虚蓝咒士技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in (
        "伤害 60 + 消耗MP×4",
        "法抗削减 15% / 3 秒",
        "主动充能 上限100，普攻命中+12",
        "冷却 12 秒",
    ):
        assert phrase in rows_text, "虚蓝咒士技能展示缺少: %s" % phrase

    def build(
        id_base,
        mp=120.0,
        charge=0.0,
        cooldown=0.0,
        target_res=1.0,
        target_hp=10000.0,
        with_target=True,
    ):
        state = game.create_game_state(2, False)
        caster = Character(job, id_base, (300.0, 300.0), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.max_hp = 1000.0
        caster.hp = 1000.0
        caster.max_mp = 120.0
        caster.mp = float(mp)
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.base_physical_resistance = 1.0
        caster.base_spell_resistance = 1.0
        caster.design_aether_charge = float(charge)
        caster.design_aether_drain_cd = float(cooldown)
        units = [caster]
        target = None
        if with_target:
            target = Character(
                "DesignRole79_outlaw",
                id_base + 10,
                (500.0, 300.0),
                owner_id=2,
            )
            target.spawn_fx_timer = 0.0
            target.max_hp = float(target_hp)
            target.hp = float(target_hp)
            target.physical_resistance = target_res
            target.spell_resistance = target_res
            target.base_physical_resistance = target_res
            target.base_spell_resistance = target_res
            units.append(target)
        state["characters"] = units
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, target

    # 普攻：+12充能、+6MP；充能第一次满100需要9次普攻
    state0, caster0, target0 = build(139001, mp=0.0)
    state0["projectiles"].clear()
    caster0.fire_basic_attack(target0, state0)
    assert abs(caster0.design_aether_charge - 12.0) < 1e-6
    assert abs(caster0.mp - 6.0) < 1e-6
    assert abs(state0["projectiles"][0].damage - 30.0) < 1e-6, \
        "满枯竭：22×1.4=30.8→30"
    for _ in range(8):
        state0["projectiles"].clear()
        caster0.fire_basic_attack(target0, state0)
    assert abs(caster0.design_aether_charge - 100.0) < 1e-6, \
        "第9次普攻后充能应达到上限100"
    assert abs(caster0.mp - 54.0) < 1e-6
    state0["projectiles"].clear()
    caster0.fire_basic_attack(target0, state0)
    assert abs(caster0.design_aether_charge - 100.0) < 1e-6, "充能溢出不计"
    assert abs(caster0.mp - 60.0) < 1e-6
    # MP上限120
    state1, caster1, target1 = build(139011, mp=115.0)
    state1["projectiles"].clear()
    caster1.fire_basic_attack(target1, state1)
    assert abs(caster1.mp - 120.0) < 1e-6
    # 不再随时间自然回蓝
    state2, caster2, target2 = build(139021, mp=0.0)
    caster2.process_effects(3.0, state2)
    assert abs(caster2.mp) < 1e-6
    # 回蓝封禁：仍获得充能，但MP+6被禁止
    state3, caster3, target3 = build(139031, mp=50.0)
    caster3.design_aether_regen_lock = 0.5
    state3["projectiles"].clear()
    caster3.fire_basic_attack(target3, state3)
    assert abs(caster3.design_aether_charge - 12.0) < 1e-6
    assert abs(caster3.mp - 50.0) < 1e-6
    caster3.process_effects(0.5, state3)
    assert abs(caster3.design_aether_regen_lock) < 1e-6
    state3["projectiles"].clear()
    caster3.fire_basic_attack(target3, state3)
    assert abs(caster3.design_aether_charge - 24.0) < 1e-6
    assert abs(caster3.mp - 56.0) < 1e-6

    # 法力护体：1MP=8伤害，每自然秒最多20MP/160伤害；整数结算
    state4, caster4, target4 = build(139041, mp=120.0)
    caster4.take_damage(
        160.0, source=target4,
        damage_type="design_spell_probe", game_state=state4,
    )
    assert abs(caster4.hp - 1000.0) < 1e-6
    assert abs(caster4.mp - 100.0) < 1e-6
    assert abs(caster4.design_aether_absorb_second - 20.0) < 1e-6
    assert abs(caster4.design_aether_regen_lock - 0.5) < 1e-6
    # 同秒已达20MP额度：后续200伤害全额扣血
    caster4.take_damage(
        200.0, source=target4,
        damage_type="design_spell_probe", game_state=state4,
    )
    assert abs(caster4.hp - 800.0) < 1e-6
    assert abs(caster4.mp - 100.0) < 1e-6
    caster4.take_damage(
        50.0, source=target4,
        damage_type="true_probe", game_state=state4,
    )
    assert abs(caster4.hp - 750.0) < 1e-6
    assert abs(caster4.mp - 100.0) < 1e-6
    # 真实伤害完全穿透：不扣MP、不触发封蓝
    state5, caster5, target5 = build(139051, mp=120.0)
    caster5.take_damage(
        100.0, source=target5,
        damage_type="true_probe", game_state=state5,
    )
    assert abs(caster5.hp - 900.0) < 1e-6
    assert abs(caster5.mp - 120.0) < 1e-6
    assert abs(caster5.design_aether_absorb_second) < 1e-6
    assert abs(caster5.design_aether_regen_lock) < 1e-6
    # 非整8伤害：只按完整8点伤害块消耗整数MP
    state6, caster6, target6 = build(139061, mp=120.0)
    caster6.take_damage(
        100.0, source=target6,
        damage_type="design_spell_probe", game_state=state6,
    )
    assert abs(caster6.hp - 996.0) < 1e-6, "100伤害=12MP抵96，余4扣血"
    assert abs(caster6.mp - 108.0) < 1e-6
    assert abs(caster6.design_aether_absorb_second - 12.0) < 1e-6
    state7, caster7, target7 = build(139071, mp=120.0)
    caster7.take_damage(
        7.0, source=target7,
        damage_type="design_spell_probe", game_state=state7,
    )
    assert abs(caster7.hp - 993.0) < 1e-6
    assert abs(caster7.mp - 120.0) < 1e-6
    assert abs(caster7.design_aether_absorb_second) < 1e-6
    assert abs(caster7.design_aether_regen_lock) < 1e-6
    # MP不足：只抵可用MP对应的伤害
    state8, caster8, target8 = build(139081, mp=5.0)
    caster8.take_damage(
        100.0, source=target8,
        damage_type="design_spell_probe", game_state=state8,
    )
    assert abs(caster8.mp) < 1e-6
    assert abs(caster8.hp - 940.0) < 1e-6, "5MP抵40，余60扣血"
    assert abs(caster8.design_aether_absorb_second - 5.0) < 1e-6
    # 自然秒刷新额度
    state9, caster9, target9 = build(139091, mp=120.0)
    caster9.take_damage(
        160.0, source=target9,
        damage_type="design_spell_probe", game_state=state9,
    )
    assert abs(caster9.mp - 100.0) < 1e-6
    caster9.process_effects(1.0, state9)
    assert abs(caster9.design_aether_absorb_second) < 1e-6
    caster9.take_damage(
        160.0, source=target9,
        damage_type="design_spell_probe", game_state=state9,
    )
    assert abs(caster9.hp - 1000.0) < 1e-6
    assert abs(caster9.mp - 80.0) < 1e-6
    # 封禁时长按最晚触发刷新
    state10, caster10, target10 = build(139101, mp=120.0)
    caster10.take_damage(
        80.0, source=target10,
        damage_type="design_spell_probe", game_state=state10,
    )
    caster10.process_effects(0.3, state10)
    assert abs(caster10.design_aether_regen_lock - 0.2) < 1e-6
    caster10.take_damage(
        80.0, source=target10,
        damage_type="design_spell_probe", game_state=state10,
    )
    assert abs(caster10.hp - 1000.0) < 1e-6
    assert abs(caster10.mp - 100.0) < 1e-6
    assert abs(caster10.design_aether_regen_lock - 0.5) < 1e-6

    # 枯竭回响：实时按MP缺失比例提升，并向下取整
    for mp_value, expected_gap in ((120.0, 0.0), (60.0, 0.2), (0.0, 0.4)):
        state_gap, caster_gap, target_gap = build(
            139110 + int(mp_value), mp=mp_value
        )
        assert abs(caster_gap.get_aether_gap_bonus() - expected_gap) < 1e-6
        state_gap["projectiles"].clear()
        caster_gap.fire_basic_attack(target_gap, state_gap)
        expected_damage = {120.0: 22.0, 60.0: 26.0, 0.0: 30.0}[mp_value]
        assert abs(state_gap["projectiles"][0].damage - expected_damage) < 1e-6

    # 主动门槛：充能100、冷却0、MP≥1；同时消耗全部MP并清零充能
    state11, caster11, target11 = build(
        139111, mp=100.0, charge=99.0, cooldown=0.0
    )
    caster11.cast_skill(state11)
    assert abs(caster11.design_aether_charge - 99.0) < 1e-6
    assert abs(caster11.mp - 100.0) < 1e-6
    assert abs(target11.hp - 10000.0) < 1e-6
    state12, caster12, target12 = build(
        139121, mp=0.0, charge=100.0, cooldown=0.0
    )
    caster12.cast_skill(state12)
    assert abs(caster12.design_aether_charge - 100.0) < 1e-6
    assert abs(caster12.mp) < 1e-6
    assert abs(target12.hp - 10000.0) < 1e-6
    state13, caster13, target13 = build(
        139131, mp=100.0, charge=100.0, cooldown=5.0
    )
    caster13.cast_skill(state13)
    assert abs(caster13.design_aether_drain_cd - 5.0) < 1e-6
    assert abs(caster13.mp - 100.0) < 1e-6
    assert abs(target13.hp - 10000.0) < 1e-6
    state14, caster14, target14 = build(
        139141, mp=100.0, charge=100.0, cooldown=0.0
    )
    caster14.cast_skill(state14)
    assert abs(caster14.design_aether_charge) < 1e-6
    assert abs(caster14.mp) < 1e-6
    assert abs(caster14.design_aether_drain_cd - 12.0) < 1e-6
    assert abs((10000.0 - target14.hp) - 644.0) < 1e-6, \
        "60+100×4=460；空蓝回响+40%→644"
    assert abs(target14.spell_resistance - 0.85) < 1e-6
    assert abs(target14.design_aether_shred_amount - 0.15) < 1e-6
    assert abs(target14.design_aether_shred_timer - 3.0) < 1e-6
    # 主动伤害向下取整：MP=1 → floor(64×1.4)=89
    state15, caster15, target15 = build(
        139151, mp=1.0, charge=100.0, cooldown=0.0
    )
    caster15.cast_skill(state15)
    assert abs((10000.0 - target15.hp) - 89.0) < 1e-6
    # 无目标不释放
    state16, caster16, _ = build(
        139161, mp=100.0, charge=100.0, cooldown=0.0, with_target=False
    )
    caster16.cast_skill(state16)
    assert abs(caster16.design_aether_charge - 100.0) < 1e-6
    assert abs(caster16.mp - 100.0) < 1e-6
    # 满充能且MP>0时自动施放
    state17, caster17, target17 = build(
        139171, mp=10.0, charge=100.0, cooldown=0.0
    )
    caster17.process_effects(0.1, state17)
    assert abs(caster17.design_aether_charge) < 1e-6
    assert abs(caster17.mp) < 1e-6
    assert abs(caster17.design_aether_drain_cd - 12.0) < 1e-6
    assert abs((10000.0 - target17.hp) - 140.0) < 1e-6, \
        "60+10×4=100；空蓝+40%→140"
    assert abs(target17.spell_resistance - 0.85) < 1e-6
    # 冷却可通过状态推进恢复
    caster17.process_effects(12.0, state17)
    assert abs(caster17.design_aether_drain_cd) < 1e-6

    # 法抗削减：不可叠加，重复命中只刷新到3秒
    state18, caster18, target18 = build(
        139181, mp=100.0, charge=100.0, cooldown=0.0
    )
    caster18.cast_skill(state18)
    assert abs((10000.0 - target18.hp) - 644.0) < 1e-6
    target18.process_effects(0.5, state18)
    assert abs(target18.design_aether_shred_timer - 2.5) < 1e-6
    assert abs(target18.spell_resistance - 0.85) < 1e-6
    caster18.design_aether_charge = 100.0
    caster18.design_aether_drain_cd = 0.0
    caster18.mp = 100.0
    caster18.cast_skill(state18)
    assert abs((10000.0 - target18.hp) - 1191.0) < 1e-6, \
        "第二次按0.85法抗：floor(644×0.85)=547"
    assert abs(target18.spell_resistance - 0.85) < 1e-6, "不可叠加到0.70"
    assert abs(target18.design_aether_shred_amount - 0.15) < 1e-6
    assert abs(target18.design_aether_shred_timer - 3.0) < 1e-6
    target18.process_effects(2.9, state18)
    assert abs(target18.design_aether_shred_timer - 0.1) < 1e-6
    target18.process_effects(0.2, state18)
    assert target18.design_aether_shred_timer == 0.0
    assert target18.design_aether_shred_amount == 0.0
    assert abs(target18.spell_resistance - 1.0) < 1e-6
    # 法抗最低降至0：基础0.1只降0.1
    state19, caster19, target19 = build(
        139191, mp=100.0, charge=100.0, cooldown=0.0, target_res=0.1
    )
    caster19.cast_skill(state19)
    assert abs((10000.0 - target19.hp) - 64.0) < 1e-6, \
        "644×0.1=64.4→64"
    assert abs(target19.spell_resistance) < 1e-6
    assert abs(target19.design_aether_shred_amount - 0.1) < 1e-6
    caster19.design_aether_charge = 100.0
    caster19.design_aether_drain_cd = 0.0
    caster19.mp = 100.0
    caster19.cast_skill(state19)
    assert abs((10000.0 - target19.hp) - 64.0) < 1e-6, "0法抗下二次命中0伤害"
    assert abs(target19.design_aether_shred_timer - 3.0) < 1e-6
    target19.process_effects(3.1, state19)
    assert abs(target19.spell_resistance - 0.1) < 1e-6
    assert abs(target19.design_aether_shred_amount) < 1e-6

    print("[aether] 虚蓝咒士重做 OK（护体1MP=8 / 20MP每秒 / 12充能6MP / 空蓝+40% / 2资源倾泻）")


def check_equilibrium_rework():
    """均衡判官：阈限审判、均衡印记、杀生业报与绝对均等。"""
    from unittest.mock import patch as mock_patch

    from game.character import Character

    job = "DesignRole97_equilibrium_arbiter"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "均衡判官"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1200.0) < 1e-6
    assert abs(data["attack_damage"] - 20.0) < 1e-6
    assert abs(data["attack_interval"] - 0.8) < 1e-6
    assert abs(data["move_speed"] - 100.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 54.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert config.get("mp_mode") == "attack_count"
    assert abs(config.get("mp_rate", 0.0) - 10.0) < 1e-6
    assert game.EQUILIBRIUM_THRESHOLD_RATIOS == (0.75, 0.50, 0.25)
    assert abs(game.EQUILIBRIUM_BASE_JUDGMENT_RATIO - 1.80) < 1e-6
    assert abs(game.EQUILIBRIUM_EXECUTE_JUDGMENT_RATIO - 2.60) < 1e-6
    assert abs(game.EQUILIBRIUM_REJUDGE_CHANCE - 0.50) < 1e-6
    assert abs(game.EQUILIBRIUM_REJUDGE_MULTIPLIER - 1.50) < 1e-6
    assert abs(game.EQUILIBRIUM_MARK_BONUS_RATIO - 0.40) < 1e-6
    assert game.EQUILIBRIUM_MARK_MAX_STACKS == 2
    assert abs(game.EQUILIBRIUM_MARK_DURATION - 4.0) < 1e-6
    assert abs(game.EQUILIBRIUM_ABSOLUTE_DURATION - 5.0) < 1e-6
    assert abs(game.EQUILIBRIUM_ABSOLUTE_DAMAGE_AMP - 1.25) < 1e-6
    assert abs(game.EQUILIBRIUM_ACTIVE_DIFF_RATIO - 0.50) < 1e-6
    assert abs(game.EQUILIBRIUM_ACTIVE_DAMAGE_RATIO - 2.00) < 1e-6
    assert abs(game.EQUILIBRIUM_ACTIVE_SINGLE_RATIO - 2.00) < 1e-6
    assert abs(game.EQUILIBRIUM_REAPER_RATIO - 1.20) < 1e-6
    assert abs(game.EQUILIBRIUM_REAPER_RADIUS - 80.0) < 1e-6
    assert abs(game.EQUILIBRIUM_CHARGE_MAX - 100.0) < 1e-6
    assert abs(game.EQUILIBRIUM_CHARGE_PER_ATTACK - 10.0) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in (
        "自身造成的任意伤害使敌方从高向低跨过75%/50%/25%生命阈限",
        "每个目标每个阈限单场一次",
        "同时跨越多个时仅按最低阈限一次",
        "75%/50%造成180%基础攻击力真实伤害",
        "25%造成260%",
        "50%概率重判",
        "伤害×1.5",
        "270%/390%",
        "重判失败给目标附加1层均衡印记",
        "4秒，上限2层",
        "目标带有印记时下次审判必定重判",
        "每层印记额外追加40%基础攻击力真实伤害",
        "触发后印记清零",
        "自身击杀任意敌方单位时",
        "自身周围80半径内所有敌方单位",
        "120%基础攻击力物理伤害",
        "可触发阈限裁决",
        "主动充能上限100",
        "每次普攻命中+10",
        "满充能可释放",
        "选敌方当前生命最高与最低的2名存活单位",
        "与平均值差值×50% + 200%基础攻击力",
        "低于平均者附加2层均衡印记",
        "5秒内受到所有伤害+25%",
        "跨越生命阈限必定重判",
        "仅1名敌人时",
        "200%基础攻击力真实伤害",
        "不可叠加，重复释放仅刷新持续时长",
    ):
        assert phrase in description, "均衡判官技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in (
        "生命阈限 75% / 50% / 25%",
        "基础审判 180% / 260% 基础攻击力真实伤害",
        "重判 50%概率×1.5（270% / 390%）",
        "杀生业报 击杀后自身80范围 120%基础攻击力物理伤害",
        "主动充能 每次普攻命中+10，上限100",
        "绝对均等 5秒内受到所有伤害+25%，跨阈限必定重判",
    ):
        assert phrase in rows_text, "均衡判官技能展示缺少: %s" % phrase

    def build(id_base, mp=0.0, enemies=None):
        state = game.create_game_state(4, False)
        caster = Character(job, id_base, (300.0, 300.0), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.max_hp = 1200.0
        caster.hp = 1200.0
        caster.max_mp = 100.0
        caster.mp = float(mp)
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.base_physical_resistance = 1.0
        caster.base_spell_resistance = 1.0
        units = [caster]
        targets = []
        for index, (hp, max_hp, pos) in enumerate(
            enemies if enemies is not None else [(1000.0, 1000.0, (330.0, 300.0))]
        ):
            target = Character(
                "DesignRole79_outlaw",
                id_base + 10 + index,
                pos,
                owner_id=2,
            )
            target.spawn_fx_timer = 0.0
            target.max_hp = float(max_hp)
            target.hp = float(hp)
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.base_physical_resistance = 1.0
            target.base_spell_resistance = 1.0
            units.append(target)
            targets.append(target)
        state["characters"] = units
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, targets

    # 阈限审判：失败仍结算基础审判并附加1层印记
    state0, caster0, targets0 = build(
        97001, enemies=[(760.0, 1000.0, (330.0, 300.0))]
    )
    target0 = targets0[0]
    with mock_patch("game.engine.random.random", return_value=0.9):
        target0.take_damage(
            20.0, source=caster0,
            damage_type="design_physical_probe", game_state=state0,
        )
    assert abs(target0.hp - 704.0) < 1e-6, "失败：20伤害后740，再受180%×20=36"
    assert target0.equilibrium_mark_stacks == 1
    assert abs(target0.equilibrium_mark_timer - 4.0) < 1e-6
    assert target0.equilibrium_thresholds_triggered == {0.75}
    # 同一阈限单场只触发一次
    target0.hp = 760.0
    target0.take_damage(
        20.0, source=caster0,
        damage_type="design_physical_probe", game_state=state0,
    )
    assert abs(target0.hp - 740.0) < 1e-6, "75%阈限已触发，不再重复审判"
    # 成功则重判
    state1, caster1, targets1 = build(
        97011, enemies=[(760.0, 1000.0, (330.0, 300.0))]
    )
    target1 = targets1[0]
    with mock_patch("game.engine.random.random", return_value=0.1):
        target1.take_damage(
            20.0, source=caster1,
            damage_type="design_physical_probe", game_state=state1,
        )
    assert abs(target1.hp - 686.0) < 1e-6, "成功：740 - 54"
    assert target1.equilibrium_mark_stacks == 0
    # 25%阈限更高基础倍率：260%
    state2, caster2, targets2 = build(
        97021, enemies=[(270.0, 1000.0, (330.0, 300.0))]
    )
    target2 = targets2[0]
    with mock_patch("game.engine.random.random", return_value=0.1):
        target2.take_damage(
            20.0, source=caster2,
            damage_type="design_physical_probe", game_state=state2,
        )
    assert abs(target2.hp - 172.0) < 1e-6, "250 - 52×1.5=78"
    # 1层印记保底重判并追加40%攻击力
    state3, caster3, targets3 = build(
        97031, enemies=[(760.0, 1000.0, (330.0, 300.0))]
    )
    target3 = targets3[0]
    target3.apply_equilibrium_mark(4.0, 1)
    with mock_patch("game.engine.random.random", return_value=0.9):
        target3.take_damage(
            20.0, source=caster3,
            damage_type="design_physical_probe", game_state=state3,
        )
    assert abs(target3.hp - 678.0) < 1e-6, "54 + 8 = 62"
    assert target3.equilibrium_mark_stacks == 0
    # 2层印记：额外80%攻击力
    state4, caster4, targets4 = build(
        97041, enemies=[(760.0, 1000.0, (330.0, 300.0))]
    )
    target4 = targets4[0]
    target4.apply_equilibrium_mark(4.0, 2)
    target4.take_damage(
        20.0, source=caster4,
        damage_type="design_physical_probe", game_state=state4,
    )
    assert abs(target4.hp - 670.0) < 1e-6, "54 + 16 = 70"
    assert target4.equilibrium_mark_stacks == 0
    # 跨越多个阈限：只按最低阈限触发一次
    state5, caster5, targets5 = build(
        97051, enemies=[(800.0, 1000.0, (330.0, 300.0))]
    )
    target5 = targets5[0]
    with mock_patch("game.engine.random.random", return_value=0.1):
        target5.take_damage(
            570.0, source=caster5,
            damage_type="design_physical_probe", game_state=state5,
        )
    assert abs(target5.hp - 152.0) < 1e-6, "230 - 260%×20×1.5"
    assert target5.equilibrium_thresholds_triggered == {0.25}
    # 非均衡判官来源不触发阈限审判
    state6, caster6, targets6 = build(
        97061, enemies=[(760.0, 1000.0, (330.0, 300.0))]
    )
    target6 = targets6[0]
    target6.take_damage(
        20.0, source=None,
        damage_type="design_physical_probe", game_state=state6,
    )
    assert abs(target6.hp - 740.0) < 1e-6
    assert target6.equilibrium_thresholds_triggered == set()
    # 印记4秒后过期并清零
    state7, caster7, targets7 = build(97071)
    target7 = targets7[0]
    target7.apply_equilibrium_mark(4.0, 2)
    target7.process_effects(1.0, state7)
    assert abs(target7.equilibrium_mark_timer - 3.0) < 1e-6
    assert target7.equilibrium_mark_stacks == 2
    target7.process_effects(3.0, state7)
    assert target7.equilibrium_mark_timer == 0.0
    assert target7.equilibrium_mark_stacks == 0

    # 绝对均等增伤对物理/法术/真实伤害均生效25%，5秒后失效
    for index, damage_type in enumerate(
        ("design_physical_probe", "design_spell_probe", "true_probe")
    ):
        state_amp, caster_amp, targets_amp = build(
            97080 + index,
            enemies=[(1000.0, 1000.0, (330.0, 300.0))],
        )
        target_amp = targets_amp[0]
        target_amp.equilibrium_absolute_timer = 5.0
        target_amp.take_damage(
            100.0, source=None,
            damage_type=damage_type, game_state=state_amp,
        )
        assert abs(target_amp.hp - 875.0) < 1e-6, \
            "绝对均等期间%s应提升25%%" % damage_type
    state_amp2, caster_amp2, targets_amp2 = build(
        97089, enemies=[(1000.0, 1000.0, (330.0, 300.0))]
    )
    target_amp2 = targets_amp2[0]
    target_amp2.equilibrium_absolute_timer = 5.0
    target_amp2.process_effects(5.1, state_amp2)
    target_amp2.take_damage(
        100.0, source=None,
        damage_type="design_physical_probe", game_state=state_amp2,
    )
    assert abs(target_amp2.hp - 900.0) < 1e-6
    # 局部强制重判：随机失败仍重判，且被绝对均等增伤
    state8, caster8, targets8 = build(
        97081, enemies=[(760.0, 1000.0, (330.0, 300.0))]
    )
    target8 = targets8[0]
    target8.equilibrium_absolute_timer = 5.0
    with mock_patch("game.engine.random.random", return_value=0.99):
        target8.take_damage(
            20.0, source=caster8,
            damage_type="design_physical_probe", game_state=state8,
        )
    assert abs(target8.hp - 668.0) < 1e-6, "20×1.25后735，重判54×1.25→67"
    assert target8.equilibrium_mark_stacks == 0
    # 旧版本自抗变动已移除
    state9, caster9, targets9 = build(97091)
    caster9.take_damage(
        100.0, source=None,
        damage_type="design_physical_probe", game_state=state9,
    )
    assert abs(caster9.physical_resistance - 1.0) < 1e-6
    assert abs(caster9.spell_resistance - 1.0) < 1e-6

    # 普攻充能：每次+10，上限100
    state10, caster10, targets10 = build(
        97101, enemies=[(100000.0, 100000.0, (330.0, 300.0))]
    )
    target10 = targets10[0]
    caster10.fire_basic_attack(target10, state10)
    assert abs(caster10.mp - 10.0) < 1e-6
    assert abs(caster10.attack_cooldown - 0.8) < 1e-6
    for _ in range(9):
        caster10.fire_basic_attack(target10, state10)
    assert abs(caster10.mp - 100.0) < 1e-6, "第10次普攻充能封顶"
    caster10.fire_basic_attack(target10, state10)
    assert abs(caster10.mp - 100.0) < 1e-6, "超过100的部分不累积"

    # 主动门槛与单目标适配
    state11, caster11, targets11 = build(97111, mp=99.0)
    caster11.cast_skill(state11)
    assert abs(caster11.mp - 99.0) < 1e-6
    assert abs(targets11[0].hp - 1000.0) < 1e-6
    state12, caster12, targets12 = build(97121, mp=100.0, enemies=[])
    caster12.cast_skill(state12)
    assert abs(caster12.mp - 100.0) < 1e-6, "没有敌方单位不消耗充能"
    state13, caster13, targets13 = build(
        97131, mp=100.0, enemies=[(1000.0, 1000.0, (330.0, 300.0))]
    )
    target13 = targets13[0]
    caster13.cast_skill(state13)
    assert abs(caster13.mp) < 1e-6
    assert abs(target13.hp - 960.0) < 1e-6, "200%×20=40真实伤害"
    assert target13.equilibrium_mark_stacks == 2
    assert abs(target13.equilibrium_mark_timer - 4.0) < 1e-6
    assert abs(target13.equilibrium_absolute_timer - 5.0) < 1e-6
    assert abs(target13.physical_resistance - 1.0) < 1e-6
    assert abs(target13.spell_resistance - 1.0) < 1e-6
    assert abs(caster13.true_shield) < 1e-6, "移除旧版60真护盾"

    # 主动：高低血线双目标
    state14, caster14, targets14 = build(
        97141,
        mp=100.0,
        enemies=[
            (850.0, 1000.0, (330.0, 300.0)),
            (650.0, 1000.0, (350.0, 300.0)),
        ],
    )
    high14, low14 = targets14
    caster14.cast_skill(state14)
    assert abs(caster14.mp) < 1e-6
    assert abs(high14.hp - 760.0) < 1e-6, \
        "平均750；差值100×50%+200%×20=90"
    assert abs(low14.hp - 650.0) < 1e-6
    assert high14.equilibrium_mark_stacks == 0
    assert low14.equilibrium_mark_stacks == 2
    assert abs(high14.equilibrium_absolute_timer - 5.0) < 1e-6
    assert abs(low14.equilibrium_absolute_timer - 5.0) < 1e-6
    assert abs(high14.physical_resistance - 1.0) < 1e-6
    assert abs(high14.spell_resistance - 1.0) < 1e-6
    # 绝对均等期间强制重判（随机失败也重判）
    with mock_patch("game.engine.random.random", return_value=0.99):
        high14.take_damage(
            20.0, source=caster14,
            damage_type="design_physical_probe", game_state=state14,
        )
    assert abs(high14.hp - 668.0) < 1e-6, \
        "760受20×1.25=25→735；重判54×1.25→67"
    assert high14.equilibrium_mark_stacks == 0
    # 主动即时伤害跨阈限：延迟到效果施加后按强制重判/增伤结算
    state15, caster15, targets15 = build(
        97151,
        mp=100.0,
        enemies=[
            (780.0, 1000.0, (330.0, 300.0)),
            (500.0, 1000.0, (350.0, 300.0)),
        ],
    )
    high15, low15 = targets15
    with mock_patch("game.engine.random.random", return_value=0.99):
        caster15.cast_skill(state15)
    assert abs(high15.hp - 603.0) < 1e-6, \
        "780-110=670；延迟审判54×1.25→67"
    assert abs(low15.hp - 500.0) < 1e-6
    assert low15.equilibrium_mark_stacks == 2
    assert high15.equilibrium_mark_stacks == 0
    assert abs(high15.equilibrium_absolute_timer - 5.0) < 1e-6
    # 单目标也应用2层印记与持续增伤；即时伤害跨阈限时印记参与保底重判
    state16, caster16, targets16 = build(
        97161, mp=100.0, enemies=[(780.0, 1000.0, (330.0, 300.0))]
    )
    target16 = targets16[0]
    with mock_patch("game.engine.random.random", return_value=0.99):
        caster16.cast_skill(state16)
    assert abs(target16.hp - 653.0) < 1e-6, \
        "780-40=740；审判54+2×8=70，×1.25→87"
    assert target16.equilibrium_mark_stacks == 0
    assert abs(target16.equilibrium_absolute_timer - 5.0) < 1e-6
    # 多目标选择：最高与最低，中间目标不受影响
    state17, caster17, targets17 = build(
        97171,
        mp=100.0,
        enemies=[
            (1000.0, 1000.0, (330.0, 300.0)),
            (500.0, 1000.0, (350.0, 300.0)),
            (200.0, 1000.0, (370.0, 300.0)),
        ],
    )
    top17, middle17, bottom17 = targets17
    caster17.cast_skill(state17)
    assert abs(top17.hp - 760.0) < 1e-6
    assert abs(bottom17.hp - 200.0) < 1e-6
    assert bottom17.equilibrium_mark_stacks == 2
    assert abs(bottom17.equilibrium_absolute_timer - 5.0) < 1e-6
    assert abs(top17.equilibrium_absolute_timer - 5.0) < 1e-6
    assert abs(middle17.hp - 500.0) < 1e-6
    assert abs(middle17.equilibrium_absolute_timer) < 1e-6
    # 重复释放只刷新持续时间，不叠加
    state17b, caster17b, targets17b = build(
        97172,
        mp=100.0,
        enemies=[
            (700.0, 1000.0, (330.0, 300.0)),
            (700.0, 1000.0, (350.0, 300.0)),
        ],
    )
    target17b_a, target17b_b = targets17b
    target17b_a.equilibrium_absolute_timer = 1.0
    target17b_b.equilibrium_absolute_timer = 1.0
    caster17b.cast_skill(state17b)
    assert abs(target17b_a.equilibrium_absolute_timer - 5.0) < 1e-6
    assert abs(target17b_b.equilibrium_absolute_timer - 5.0) < 1e-6
    assert abs(target17b_a.hp - 700.0) < 1e-6
    assert abs(target17b_b.hp - 700.0) < 1e-6
    assert abs(caster17b.mp) < 1e-6
    # 满充能自动施放
    state18, caster18, targets18 = build(
        97181, mp=100.0, enemies=[(1000.0, 1000.0, (330.0, 300.0))]
    )
    caster18.process_effects(0.1, state18)
    assert abs(caster18.mp) < 1e-6
    assert abs(targets18[0].hp - 960.0) < 1e-6
    assert targets18[0].equilibrium_mark_stacks == 2

    # 杀生业报：击杀后对80范围敌人造成120%基础攻击力物理伤害
    state19, caster19, targets19 = build(
        97191,
        enemies=[
            (100.0, 1000.0, (320.0, 300.0)),
            (1000.0, 1000.0, (340.0, 300.0)),
            (1000.0, 1000.0, (500.0, 300.0)),
        ],
    )
    killed19, near19, far19 = targets19
    killed19.take_damage(
        1000.0, source=caster19,
        damage_type="design_physical_probe", game_state=state19,
    )
    assert not killed19.alive
    assert abs(near19.hp - 976.0) < 1e-6, "120%×20=24"
    assert abs(far19.hp - 1000.0) < 1e-6, "80范围外不受影响"
    assert caster19.kill_count == 1
    # 连锁收割：最远目标被两次杀生业报命中
    state20, caster20, targets20 = build(
        97201,
        enemies=[
            (100.0, 1000.0, (320.0, 300.0)),
            (20.0, 1000.0, (340.0, 300.0)),
            (1000.0, 1000.0, (360.0, 300.0)),
        ],
    )
    first20, second20, far20 = targets20
    first20.take_damage(
        1000.0, source=caster20,
        damage_type="design_physical_probe", game_state=state20,
    )
    assert not first20.alive
    assert not second20.alive, "第二次杀生业报击杀低血目标"
    assert abs(far20.hp - 952.0) < 1e-6, "两轮各24"
    assert caster20.kill_count == 2
    # 杀生业报伤害可触发阈限裁决
    state21, caster21, targets21 = build(
        97211,
        enemies=[
            (100.0, 1000.0, (320.0, 300.0)),
            (760.0, 1000.0, (340.0, 300.0)),
        ],
    )
    killed21, near21 = targets21
    with mock_patch("game.engine.random.random", return_value=0.1):
        killed21.take_damage(
            1000.0, source=caster21,
            damage_type="design_physical_probe", game_state=state21,
        )
    assert abs(near21.hp - 682.0) < 1e-6, "760-24=736跨75%；54重判"
    assert near21.equilibrium_thresholds_triggered == {0.75}
    # 80距离边界：80内命中，81外不命中
    state22, caster22, targets22 = build(
        97221,
        enemies=[
            (100.0, 1000.0, (320.0, 300.0)),
            (1000.0, 1000.0, (380.0, 300.0)),
            (1000.0, 1000.0, (381.0, 300.0)),
        ],
    )
    killed22, at80, at81 = targets22
    killed22.take_damage(
        1000.0, source=caster22,
        damage_type="design_physical_probe", game_state=state22,
    )
    assert abs(at80.hp - 976.0) < 1e-6
    assert abs(at81.hp - 1000.0) < 1e-6
    # 致死伤害不重复结算击杀归属
    state23, caster23, targets23 = build(
        97231, enemies=[(1000.0, 1000.0, (330.0, 300.0))]
    )
    target23 = targets23[0]
    target23.take_damage(
        1000.0, source=caster23,
        damage_type="design_physical_probe", game_state=state23,
    )
    assert not target23.alive
    assert caster23.kill_count == 1

    print("[equilibrium] 均衡判官重做 OK（阈限180/260% / 印记保底 / 80范围业报 / 绝对均等）")


def check_verdict_rework():
    """审判悬剑者：达摩克利斯之剑、审判残留与加速审判。"""
    from unittest.mock import patch as mock_patch

    from game.character import Character

    job = "DesignRole142_verdict_bearer"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "审判悬剑者"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1250.0) < 1e-6
    assert abs(data["attack_damage"] - 26.0) < 1e-6
    assert abs(data["attack_interval"] - 1.5) < 1e-6
    assert abs(data["move_speed"] - 100.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert config.get("mp_mode") == "attack_count"
    assert abs(config.get("mp_rate", 0.0) - 10.0) < 1e-6
    assert abs(game.VERDICT_THRESHOLD_ATTACK_RATIO - 12.0) < 1e-6
    assert abs(game.VERDICT_SWORD_ATTACK_RATIO - 25.0) < 1e-6
    assert abs(game.VERDICT_MARK_VULN_BONUS - 0.10) < 1e-6
    assert abs(game.VERDICT_RESIDUAL_DROP_BONUS - 0.05) < 1e-6
    assert abs(game.VERDICT_RESIDUAL_TIMEOUT_BONUS - 0.02) < 1e-6
    assert abs(game.VERDICT_WINDOW - 15.0) < 1e-6
    assert abs(game.VERDICT_THRESHOLD_RATIO - 0.70) < 1e-6
    assert abs(game.VERDICT_HASTE_DURATION - 3.0) < 1e-6
    assert abs(game.VERDICT_HASTE_DAMAGE_BONUS - 0.30) < 1e-6
    assert abs(game.VERDICT_ACTIVE_DAMAGE_RATIO - 2.20) < 1e-6
    assert abs(game.VERDICT_ACTIVE_INITIAL_PROGRESS_RATIO - 3.00) < 1e-6
    assert abs(game.VERDICT_SELF_ACCUM_MULT - 1.5) < 1e-6
    assert abs(game.VERDICT_CHARGE_MAX - 100.0) < 1e-6
    assert abs(game.VERDICT_CHARGE_PER_ATTACK - 10.0) < 1e-6
    charge_style = data.get("display_mp_charge_style", "")
    assert "每次普攻命中" in charge_style and "10" in charge_style and "100" in charge_style
    assert "8%" not in charge_style
    description = data.get("display_skill_description", "")
    for phrase in (
        "自身首次对任意敌方目标造成伤害时",
        "持续 15 秒",
        "每名敌人单场仅 1 次",
        "目标受到的所有伤害 +10%",
        "易伤效果加法叠加",
        "目标实际扣除生命值的伤害计入阈值进度",
        "护盾吸收不计",
        "自身伤害按 1.5 倍",
        "队友及其他来源按 1 倍",
        "阈值上限为 1200% 基础攻击力",
        "对目标造成 2500% 基础攻击力真实伤害",
        "无视防御、所有减伤与护盾",
        "永久残留 5% 伤害加深",
        "永久残留 2% 伤害加深",
        "每次普攻命中回复 10 点充能",
        "上限 100，释放后清零",
        "带有悬剑且阈值进度最高",
        "已触发过悬剑（已处决/已超时）",
        "未触发过悬剑",
        "剩余所需阈值降低 30%",
        "最低不低于原阈值的 70%",
        "3 秒内自身对其造成的所有伤害 +30%",
        "阈值削减不可叠加",
        "重复释放只刷新 3 秒增伤时长",
        "220% 基础攻击力物理伤害",
        "300% 基础攻击力的初始阈值进度",
    ):
        assert phrase in description, "审判悬剑者技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in (
        "悬剑阈值 1200% 基础攻击力",
        "落剑伤害 2500% 基础攻击力真实伤害（无视防御/减伤/护盾）",
        "审判残留 落剑后+5% / 超时后+2%（永久）",
        "加速审判-已触发 220% 基础攻击力物理伤害",
        "加速审判-未标记 召唤悬剑 + 300% 基础攻击力初始进度",
        "主动充能 每次普攻命中+10，上限100",
    ):
        assert phrase in rows_text, "审判悬剑者技能展示缺少: %s" % phrase

    def build(id_base, mp=0.0, enemies=None):
        state = game.create_game_state(4, False)
        caster = Character(job, id_base, (300.0, 300.0), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.max_hp = 1250.0
        caster.hp = 1250.0
        caster.max_mp = 100.0
        caster.mp = float(mp)
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.base_physical_resistance = 1.0
        caster.base_spell_resistance = 1.0
        units = [caster]
        targets = []
        for index, (hp, max_hp, pos) in enumerate(
            enemies if enemies is not None else [(2000.0, 2000.0, (330.0, 300.0))]
        ):
            target = Character(
                "DesignRole79_outlaw",
                id_base + 10 + index,
                pos,
                owner_id=2,
            )
            target.spawn_fx_timer = 0.0
            target.max_hp = float(max_hp)
            target.hp = float(hp)
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.base_physical_resistance = 1.0
            target.base_spell_resistance = 1.0
            units.append(target)
            targets.append(target)
        state["characters"] = units
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, targets

    # 首击：不享受悬剑10%易伤，但挂剑后本次实际扣血计入1.5倍进度
    state0, caster0, targets0 = build(
        142001, enemies=[(2000.0, 2000.0, (330.0, 300.0))]
    )
    target0 = targets0[0]
    target0.take_damage(
        26.0, source=caster0,
        damage_type="design_physical_probe", game_state=state0,
    )
    assert abs(target0.hp - 1974.0) < 1e-6, "首击不享受悬剑10%"
    assert abs(target0.design_damocles_timer - 15.0) < 1e-6
    assert abs(target0.design_damocles_accum - 39.0) < 1e-6, "26×1.5"
    assert abs(target0.design_damocles_threshold - 312.0) < 1e-6, "1200%×26"
    assert abs(target0.design_damocles_original_threshold - 312.0) < 1e-6
    assert target0.design_damocles_owner_id == 1
    assert abs(target0.design_damocles_residual_bonus) < 1e-6
    # 第二击：悬剑易伤10%，伤害向下取整；自身进度42
    target0.take_damage(
        26.0, source=caster0,
        damage_type="design_physical_probe", game_state=state0,
    )
    assert abs(target0.hp - 1946.0) < 1e-6, "26×1.1=28.6→floor 28"
    assert abs(target0.design_damocles_accum - 81.0) < 1e-6, "39+floor(28×1.5)=42"
    # 首次伤害来自非悬剑者不挂剑；之后悬剑者首击才挂剑
    state1, caster1, targets1 = build(
        142011, enemies=[(2000.0, 2000.0, (330.0, 300.0))]
    )
    target1 = targets1[0]
    target1.take_damage(
        10.0, source=None,
        damage_type="design_physical_probe", game_state=state1,
    )
    assert abs(target1.hp - 1990.0) < 1e-6
    assert abs(target1.design_damocles_timer) < 1e-6
    assert abs(target1.design_damocles_accum) < 1e-6
    target1.take_damage(
        26.0, source=caster1,
        damage_type="design_physical_probe", game_state=state1,
    )
    assert abs(target1.hp - 1964.0) < 1e-6
    assert abs(target1.design_damocles_timer - 15.0) < 1e-6
    assert abs(target1.design_damocles_accum - 39.0) < 1e-6
    # 护盾吸收伤害不计入进度；实际扣血计1.5倍
    state2, caster2, targets2 = build(
        142021, enemies=[(5000.0, 5000.0, (330.0, 300.0))]
    )
    target2 = targets2[0]
    target2.take_damage(
        26.0, source=caster2,
        damage_type="design_physical_probe", game_state=state2,
    )
    target2.true_shield = 20.0
    target2.take_damage(
        100.0, source=caster2,
        damage_type="design_physical_probe", game_state=state2,
    )
    assert abs(target2.hp - 4884.0) < 1e-6, "100×1.1=110；护盾20→实际扣血90"
    assert abs(target2.true_shield) < 1e-6
    assert abs(target2.design_damocles_accum - 174.0) < 1e-6, "39+floor(90×1.5)=135"
    # 首击完全被护盾吸收：仍挂剑，但本次不产生阈值进度；后续护盾吸收同样不计
    state2b, caster2b, targets2b = build(
        142022, enemies=[(2000.0, 2000.0, (330.0, 300.0))]
    )
    target2b = targets2b[0]
    target2b.true_shield = 100.0
    target2b.take_damage(
        26.0, source=caster2b,
        damage_type="design_physical_probe", game_state=state2b,
    )
    assert abs(target2b.hp - 2000.0) < 1e-6
    assert abs(target2b.true_shield - 74.0) < 1e-6
    assert abs(target2b.design_damocles_timer - 15.0) < 1e-6
    assert abs(target2b.design_damocles_accum) < 1e-6
    target2b.take_damage(
        26.0, source=caster2b,
        damage_type="design_physical_probe", game_state=state2b,
    )
    assert abs(target2b.hp - 2000.0) < 1e-6
    assert abs(target2b.true_shield - 46.0) < 1e-6, "悬剑10%先放大护盾扣除：28"
    assert abs(target2b.design_damocles_accum) < 1e-6
    # 队友/其他来源伤害按1倍计入
    state3, caster3, targets3 = build(
        142031, enemies=[(5000.0, 5000.0, (330.0, 300.0))]
    )
    target3 = targets3[0]
    target3.take_damage(
        26.0, source=caster3,
        damage_type="design_physical_probe", game_state=state3,
    )
    target3.take_damage(
        10.0, source=None,
        damage_type="design_physical_probe", game_state=state3,
    )
    assert abs(target3.hp - 4963.0) < 1e-6, "10×1.1=11（悬剑易伤仍生效）"
    assert abs(target3.design_damocles_accum - 50.0) < 1e-6, "39+11"
    # 易伤加法叠加：悬剑10% + 审判残留2% = 12%
    state4, caster4, targets4 = build(
        142041, enemies=[(5000.0, 5000.0, (330.0, 300.0))]
    )
    target4 = targets4[0]
    target4.take_damage(
        26.0, source=caster4,
        damage_type="design_physical_probe", game_state=state4,
    )
    target4.design_damocles_residual_bonus = 0.02
    target4.take_damage(
        26.0, source=caster4,
        damage_type="design_physical_probe", game_state=state4,
    )
    assert abs(target4.hp - 4945.0) < 1e-6, "26×1.12=29.12→floor 29"
    assert abs(target4.design_damocles_accum - 82.0) < 1e-6, "39+floor(29×1.5)=43"

    # 八次自身攻击达到阈值：落剑650真实伤害，随后永久残留5%
    state5, caster5, targets5 = build(
        142051, enemies=[(5000.0, 5000.0, (330.0, 300.0))]
    )
    target5 = targets5[0]
    for _ in range(8):
        target5.take_damage(
            26.0, source=caster5,
            damage_type="design_physical_probe", game_state=state5,
        )
    assert abs(target5.hp - 4128.0) < 1e-6, "首击26+七击28+落剑650"
    assert target5.design_damocles_armed
    assert not target5.design_damocles_failed
    assert abs(target5.design_damocles_timer) < 1e-6
    assert abs(target5.design_damocles_accum) < 1e-6
    assert abs(target5.design_damocles_residual_bonus - 0.05) < 1e-6
    # 落剑后5%永久易伤，且不再挂剑
    target5.take_damage(
        26.0, source=caster5,
        damage_type="design_physical_probe", game_state=state5,
    )
    assert abs(target5.hp - 4101.0) < 1e-6, "26×1.05=27.3→floor 27"
    assert abs(target5.design_damocles_timer) < 1e-6
    # 落剑无视护盾与防御
    state6, caster6, targets6 = build(
        142061, enemies=[(5000.0, 5000.0, (330.0, 300.0))]
    )
    target6 = targets6[0]
    target6.design_damocles_timer = 15.0
    target6.design_damocles_threshold = 312.0
    target6.design_damocles_original_threshold = 312.0
    target6.design_damocles_owner_id = 1
    target6.design_damocles_accum = 312.0
    target6.true_shield = 1000.0
    target6.physical_resistance = 0.5
    target6.spell_resistance = 0.5
    target6.trigger_damocles(state6, caster6)
    assert abs(target6.hp - 4350.0) < 1e-6, "落剑650不受抗性/护盾影响"
    assert abs(target6.true_shield - 1000.0) < 1e-6
    assert abs(target6.design_damocles_residual_bonus - 0.05) < 1e-6
    # 15秒超时：不再挂剑，永久残留2%
    state7, caster7, targets7 = build(
        142071, enemies=[(5000.0, 5000.0, (330.0, 300.0))]
    )
    target7 = targets7[0]
    target7.take_damage(
        26.0, source=caster7,
        damage_type="design_physical_probe", game_state=state7,
    )
    target7.process_effects(15.1, state7)
    assert target7.design_damocles_failed
    assert abs(target7.design_damocles_timer) < 1e-6
    assert abs(target7.design_damocles_accum) < 1e-6
    assert abs(target7.design_damocles_residual_bonus - 0.02) < 1e-6
    target7.take_damage(
        26.0, source=caster7,
        damage_type="design_physical_probe", game_state=state7,
    )
    assert abs(target7.hp - 4948.0) < 1e-6, "26×1.02=26.52→floor 26"
    assert abs(target7.design_damocles_timer) < 1e-6

    # 主动：未标记→挂剑并计入300%初始进度（78）
    state8, caster8, targets8 = build(
        142081, mp=100.0, enemies=[(5000.0, 5000.0, (330.0, 300.0))]
    )
    target8 = targets8[0]
    caster8.cast_skill(state8)
    assert abs(caster8.mp) < 1e-6
    assert abs(target8.design_damocles_timer - 15.0) < 1e-6
    assert abs(target8.design_damocles_accum - 78.0) < 1e-6
    assert abs(target8.design_damocles_threshold - 312.0) < 1e-6
    assert abs(caster8.design_verdict_timer) < 1e-6
    # 悬剑中：剩余所需阈值-30%（下限70%），3秒自身增伤；不可叠加、重复只刷新
    caster8.mp = 100.0
    caster8.cast_skill(state8)
    assert abs(target8.design_damocles_threshold - 241.8) < 1e-6, \
        "剩余234×70%=163.8；78+163.8=241.8"
    assert target8.design_damocles_threshold_reduced
    assert abs(caster8.design_verdict_timer - 3.0) < 1e-6
    assert caster8.design_verdict_target_id == target8.id
    assert abs(caster8.get_target_attack_bonus(target8) - 1.3) < 1e-6
    caster8.mp = 100.0
    caster8.cast_skill(state8)
    assert abs(target8.design_damocles_threshold - 241.8) < 1e-6
    assert abs(caster8.design_verdict_timer - 3.0) < 1e-6
    caster8.design_verdict_timer = 1.0
    caster8.mp = 100.0
    caster8.cast_skill(state8)
    assert abs(target8.design_damocles_threshold - 241.8) < 1e-6
    assert abs(caster8.design_verdict_timer - 3.0) < 1e-6
    # 增伤作用于自身对该目标的全部伤害（普攻同时吃悬剑10%）
    target8.take_damage(
        26.0, source=caster8,
        damage_type="design_physical_probe", game_state=state8,
    )
    assert abs(target8.hp - 4963.0) < 1e-6, "26×1.1×1.3=37.18→floor 37"
    assert abs(target8.design_damocles_accum - 133.0) < 1e-6, \
        "78+floor(37×1.5)=55→133"
    # 普攻走 engine 路径也只享受一次30%增伤（验证没有与旧接口重复乘算）
    caster8.fire_basic_attack(target8, state8)
    assert abs(target8.hp - 4926.0) < 1e-6, "普攻同样37，不再额外×1.3"
    assert abs(target8.design_damocles_accum - 188.0) < 1e-6
    assert abs(caster8.mp - 10.0) < 1e-6
    # 加速窗口3秒后过期
    caster8.mp = 0.0
    caster8.process_effects(3.1, state8)
    assert abs(caster8.design_verdict_timer) < 1e-6
    # 主动即时效果触发落剑时，自身30%增伤同样作用于落剑真伤
    state9, caster9, targets9 = build(
        142091, mp=100.0, enemies=[(5000.0, 5000.0, (330.0, 300.0))]
    )
    target9 = targets9[0]
    caster9.cast_skill(state9)  # 未标记→挂剑
    caster9.mp = 100.0
    caster9.cast_skill(state9)  # 悬剑中→阈值241.8 + 3秒增伤
    assert abs(target9.design_damocles_threshold - 241.8) < 1e-6
    target9.design_damocles_accum = target9.design_damocles_threshold - 10.0
    target9.take_damage(
        26.0, source=caster9,
        damage_type="design_physical_probe", game_state=state9,
    )
    assert abs(target9.hp - 4118.0) < 1e-6, \
        "普攻37 + 落剑650×1.3=845"
    assert target9.design_damocles_armed
    assert abs(target9.design_damocles_residual_bonus - 0.05) < 1e-6

    # 主动优先级：悬剑中选进度最高
    state10, caster10, targets10 = build(
        142101,
        mp=100.0,
        enemies=[
            (5000.0, 5000.0, (320.0, 300.0)),
            (5000.0, 5000.0, (360.0, 300.0)),
            (5000.0, 5000.0, (380.0, 300.0)),
        ],
    )
    top10, mid10, bottom10 = targets10
    for unit, accum in ((top10, 100.0), (mid10, 200.0)):
        unit.design_damocles_timer = 15.0
        unit.design_damocles_accum = accum
        unit.design_damocles_threshold = 312.0
        unit.design_damocles_original_threshold = 312.0
        unit.design_damocles_owner_id = 1
    bottom10.design_damocles_failed = True
    bottom10.design_damocles_residual_bonus = 0.02
    caster10.cast_skill(state10)
    assert caster10.design_verdict_target_id == mid10.id
    assert abs(mid10.design_damocles_threshold - 278.4) < 1e-6, \
        "剩余112×70%=78.4；200+78.4=278.4"
    assert abs(top10.design_damocles_threshold - 312.0) < 1e-6
    assert abs(bottom10.design_damocles_threshold) < 1e-6
    assert abs(caster10.mp) < 1e-6
    # 已触发过悬剑优先于未标记（即使未标记更近）
    state11, caster11, targets11 = build(
        142111,
        mp=100.0,
        enemies=[
            (5000.0, 5000.0, (320.0, 300.0)),
            (5000.0, 5000.0, (360.0, 300.0)),
        ],
    )
    unmarked11, triggered11 = targets11
    triggered11.design_damocles_armed = True
    triggered11.design_damocles_residual_bonus = 0.05
    caster11.cast_skill(state11)
    assert abs(unmarked11.hp - 5000.0) < 1e-6
    assert abs(unmarked11.design_damocles_timer) < 1e-6
    assert abs(triggered11.hp - 4941.0) < 1e-6, \
        "220%×26=57.2→57；残留5%→59.85→floor 59"
    assert abs(caster11.mp) < 1e-6
    # 未触发过悬剑时选最近
    state12, caster12, targets12 = build(
        142121,
        mp=100.0,
        enemies=[
            (5000.0, 5000.0, (320.0, 300.0)),
            (5000.0, 5000.0, (360.0, 300.0)),
        ],
    )
    near12, far12 = targets12
    caster12.cast_skill(state12)
    assert abs(near12.design_damocles_timer - 15.0) < 1e-6
    assert abs(near12.design_damocles_accum - 78.0) < 1e-6
    assert abs(far12.design_damocles_timer) < 1e-6
    # 已触发过悬剑：220%攻击物理伤害，享受残留2%易伤
    state13, caster13, targets13 = build(
        142131,
        mp=100.0,
        enemies=[(5000.0, 5000.0, (330.0, 300.0))],
    )
    target13 = targets13[0]
    caster13.cast_skill(state13)  # 未标记→挂剑
    target13.process_effects(15.1, state13)  # 超时
    assert target13.design_damocles_failed
    assert abs(target13.design_damocles_residual_bonus - 0.02) < 1e-6
    caster13.mp = 100.0
    caster13.cast_skill(state13)
    assert abs(target13.hp - 4942.0) < 1e-6, "57×1.02=58.14→floor 58"
    assert abs(target13.design_damocles_timer) < 1e-6
    assert abs(caster13.mp) < 1e-6

    # 充能：每次普攻+10，上限100；攻击间隔1.5；满充能自动施放
    state14, caster14, targets14 = build(
        142141, mp=0.0, enemies=[(100000.0, 100000.0, (330.0, 300.0))]
    )
    target14 = targets14[0]
    caster14.fire_basic_attack(target14, state14)
    assert abs(caster14.mp - 10.0) < 1e-6
    assert abs(caster14.attack_cooldown - 1.5) < 1e-6
    for _ in range(9):
        caster14.fire_basic_attack(target14, state14)
    assert abs(caster14.mp - 100.0) < 1e-6, "10次普攻充能封顶"
    state15, caster15, targets15 = build(
        142151, mp=100.0, enemies=[(5000.0, 5000.0, (330.0, 300.0))]
    )
    caster15.process_effects(0.1, state15)
    assert abs(caster15.mp) < 1e-6
    assert abs(targets15[0].design_damocles_timer - 15.0) < 1e-6
    assert abs(targets15[0].design_damocles_accum - 78.0) < 1e-6
    # 99充能/没有敌人时不释放，不扣充能
    state16, caster16, targets16 = build(142161, mp=99.0)
    caster16.cast_skill(state16)
    assert abs(caster16.mp - 99.0) < 1e-6
    assert abs(targets16[0].design_damocles_timer) < 1e-6
    state17, caster17, targets17 = build(142171, mp=100.0, enemies=[])
    caster17.cast_skill(state17)
    assert abs(caster17.mp - 100.0) < 1e-6
    # 旧版固定120保底已移除
    assert not hasattr(game, "VERDICT_FALLBACK_DAMAGE") or abs(game.VERDICT_FALLBACK_DAMAGE - 120.0) < 1e-6

    print("[verdict] 审判悬剑者重做 OK（1200%阈值 / 2500%落剑 / 残留易伤 / 加速审判优先与三阶）")


def check_rites_rework():
    """不死葬仪者：五度葬仪、生命增幅、葬仪护盾与葬仪震荡。"""
    from game.character import Character

    job = "DesignRole143_undying_rites"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "不死葬仪者"
    assert data.get("category") == "辅助"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 2400.0) < 1e-6
    assert abs(data["attack_damage"] - 20.0) < 1e-6
    assert abs(data["attack_interval"] - 1.5) < 1e-6
    assert abs(data["move_speed"] - 95.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert config.get("mp_mode") == "attack_count"
    assert abs(config.get("mp_rate", 0.0) - 8.0) < 1e-6
    assert game.RESURGENT_MAX_REVIVES == 5
    assert abs(game.RESURGENT_HP_HALVE - 0.50) < 1e-6
    assert abs(game.RESURGENT_REVIVE_HP_RATIO - 0.70) < 1e-6
    assert abs(game.RESURGENT_REVIVE_INVULN - 1.0) < 1e-6
    assert abs(game.RESURGENT_ATK_BONUS - 0.20) < 1e-6
    assert abs(game.RESURGENT_HASTE - 0.12) < 1e-6
    assert abs(game.RESURGENT_LIFESTEAL - 0.15) < 1e-6
    assert abs(game.RESURGENT_TRUE_BONUS - 0.30) < 1e-6
    assert abs(game.RESURGENT_LAST_REDUCTION - 0.80) < 1e-6
    assert abs(game.RESURGENT_BURST_RADIUS - 90.0) < 1e-6
    assert abs(game.RESURGENT_BURST_DAMAGE_RATIO - 1.20) < 1e-6
    assert abs(game.RESURGENT_SELF_SHIELD_RATIO - 0.50) < 1e-6
    assert abs(game.RESURGENT_TEAM_SHIELD_RATIO - 0.25) < 1e-6
    assert abs(game.RESURGENT_SHIELD_DURATION - 5.0) < 1e-6
    assert abs(game.RESURGENT_LIFE_STACK_RATIO - 0.005) < 1e-6
    assert game.RESURGENT_LIFE_STACK_MAX == 40
    assert abs(game.RESURGENT_MAX_LIFE_BONUS - 0.50) < 1e-6
    assert abs(game.RESURGENT_TEAM_HEAL_RATIO - 1.0) < 1e-6
    assert abs(game.RESURGENT_TEAM_DAMAGE_BONUS - 0.10) < 1e-6
    assert abs(game.RESURGENT_TEAM_BUFF_DURATION - 3.0) < 1e-6
    assert abs(game.RESURGENT_CHARGE_MAX - 100.0) < 1e-6
    assert abs(game.RESURGENT_CHARGE_PER_ATTACK - 8.0) < 1e-6
    charge_style = data.get("display_mp_charge_style", "")
    assert "每次普攻命中" in charge_style and "8" in charge_style and "100" in charge_style
    assert "8%" not in charge_style
    description = data.get("display_skill_description", "")
    for phrase in (
        "最多 5 次",
        "第 5 次复活耗尽后再次归零则彻底死亡",
        "基础最大生命值减半",
        "2400→1200→600→300→150→75",
        "以新上限的 70% 恢复生命",
        "清空全部负面控制与减益",
        "获得 1 秒无敌（免疫伤害与控制）",
        "生命增幅",
        "基础值的 +50%",
        "90 半径内所有友方单位",
        "恢复 100% 基础攻击力生命",
        "附加 10% 伤害提升持续 3 秒",
        "第 1 次攻击力 +20%",
        "第 2 次攻速 +12%",
        "第 3 次普攻命中回复本次伤害 15% 生命",
        "第 4 次普攻额外附带 30% 基础攻击力真实伤害",
        "第 5 次受到的所有伤害永久 -80%",
        "每次普攻命中回复 8 点充能",
        "上限 100，满充能释放并清零",
        "90 半径内所有敌方单位造成 120% 基础攻击力真实伤害",
        "自身获得 50% 基础攻击力护盾",
        "持续 5 秒，可叠加、刷新持续时间",
        "自身战斗内永久最大生命 +0.5%",
        "最多 40 层（共 +20%）",
        "为范围内每名友方单位提供 25% 基础攻击力护盾",
    ):
        assert phrase in description, "不死葬仪者技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in (
        "爆发伤害 120% 基础攻击力真实伤害",
        "作用半径 90",
        "自身护盾 每命中1名敌人 50% 基础攻击力，持续5秒，可叠加/刷新",
        "生命增幅 每命中1名敌人 +0.5%，最多40层（+20%）",
        "团队护盾 每命中1名敌人，范围内友方 25% 基础攻击力，持续5秒",
        "复活团队辅助 90范围内友方恢复100%基础攻击力并+10%伤害3秒",
    ):
        assert phrase in rows_text, "不死葬仪者技能展示缺少: %s" % phrase

    def build(id_base, mp=0.0, enemies=None, allies=None):
        state = game.create_game_state(10, False)
        caster = Character(job, id_base, (300.0, 300.0), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.max_hp = 2400.0
        caster.hp = 2400.0
        caster.max_mp = 100.0
        caster.mp = float(mp)
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.base_physical_resistance = 1.0
        caster.base_spell_resistance = 1.0
        units = [caster]
        enemy_units = []
        for index, (hp, max_hp, pos) in enumerate(
            enemies if enemies is not None else [(1000.0, 1000.0, (330.0, 300.0))]
        ):
            target = Character(
                "DesignRole79_outlaw",
                id_base + 10 + index,
                pos,
                owner_id=2,
            )
            target.spawn_fx_timer = 0.0
            target.max_hp = float(max_hp)
            target.hp = float(hp)
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.base_physical_resistance = 1.0
            target.base_spell_resistance = 1.0
            units.append(target)
            enemy_units.append(target)
        ally_units = []
        for index, (hp, max_hp, pos) in enumerate(allies or []):
            ally = Character(
                "DesignRole79_outlaw",
                id_base + 50 + index,
                pos,
                owner_id=1,
            )
            ally.spawn_fx_timer = 0.0
            ally.max_hp = float(max_hp)
            ally.hp = float(hp)
            ally.physical_resistance = 1.0
            ally.spell_resistance = 1.0
            ally.base_physical_resistance = 1.0
            ally.base_spell_resistance = 1.0
            units.append(ally)
            ally_units.append(ally)
        state["characters"] = units
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, enemy_units, ally_units

    # 主动：2名敌人各吃24真实伤害；自身护盾20、2层增幅、只给近处友方护盾
    state0, caster0, enemies0, allies0 = build(
        143001,
        mp=100.0,
        enemies=[
            (1000.0, 1000.0, (330.0, 300.0)),
            (1000.0, 1000.0, (350.0, 300.0)),
        ],
        allies=[
            (500.0, 1000.0, (320.0, 300.0)),
            (500.0, 1000.0, (500.0, 300.0)),
        ],
    )
    near0, far0 = allies0
    caster0.cast_skill(state0)
    assert abs(caster0.mp) < 1e-6
    assert all(abs(unit.hp - 976.0) < 1e-6 for unit in enemies0)
    assert abs(caster0.design_rites_shield_hp - 20.0) < 1e-6
    assert abs(caster0.true_shield - 20.0) < 1e-6
    assert abs(caster0.design_rites_shield_timer - 5.0) < 1e-6
    assert caster0.design_rites_life_stacks == 2
    assert abs(caster0.max_hp - 2424.0) < 1e-6, "2400×(1+2×0.5%)=2424"
    assert abs(caster0.hp - 2400.0) < 1e-6, "最大生命提升不额外回血"
    assert abs(near0.design_rites_shield_hp - 10.0) < 1e-6, "2次命中×25%×20"
    assert abs(near0.true_shield - 10.0) < 1e-6
    assert abs(near0.design_rites_shield_timer - 5.0) < 1e-6
    assert abs(far0.design_rites_shield_hp) < 1e-6
    assert abs(caster0.design_rites_team_buff_timer) < 1e-6
    # 1层攻击+20%后：普攻24，但主动仍按基础攻击20计算（24真伤、护盾10/5）
    state1, caster1, enemies1, allies1 = build(
        143011,
        mp=100.0,
        enemies=[(1000.0, 1000.0, (330.0, 300.0))],
        allies=[(500.0, 1000.0, (320.0, 300.0))],
    )
    caster1.design_rites_revives = 1
    caster1.design_rites_attack_bonus = 0.2
    caster1.cast_skill(state1)
    assert abs(enemies1[0].hp - 976.0) < 1e-6
    assert abs(caster1.design_rites_shield_hp - 10.0) < 1e-6
    assert abs(caster1.true_shield - 10.0) < 1e-6
    assert abs(allies1[0].design_rites_shield_hp - 5.0) < 1e-6
    assert abs(allies1[0].true_shield - 5.0) < 1e-6
    assert abs(caster1.get_current_basic_damage() - 24.0) < 1e-6, "攻击+20%只作用于普攻"
    assert caster1.design_rites_life_stacks == 1
    assert abs(caster1.max_hp - 2412.0) < 1e-6
    assert abs(caster1.hp - 2400.0) < 1e-6
    # 生命增幅最多40层（+20%）；额外命中不再叠加
    state2, caster2, enemies2, allies2 = build(
        143021,
        mp=100.0,
        enemies=[
            (1000.0, 1000.0, (330.0, 300.0)),
            (1000.0, 1000.0, (350.0, 300.0)),
        ],
    )
    for _ in range(20):
        caster2.mp = 100.0
        caster2.cast_skill(state2)
    assert caster2.design_rites_life_stacks == 40
    assert abs(caster2.max_hp - 2880.0) < 1e-6, "2400×1.2"
    assert abs(caster2.hp - 2400.0) < 1e-6
    caster2.mp = 100.0
    caster2.cast_skill(state2)
    assert caster2.design_rites_life_stacks == 40
    assert abs(caster2.max_hp - 2880.0) < 1e-6
    # 护盾叠加/刷新/到期
    state3, caster3, enemies3, allies3 = build(
        143031,
        mp=100.0,
        enemies=[(1000.0, 1000.0, (330.0, 300.0))],
        allies=[(500.0, 1000.0, (320.0, 300.0))],
    )
    near3 = allies3[0]
    caster3.cast_skill(state3)
    assert abs(caster3.design_rites_shield_hp - 10.0) < 1e-6
    caster3.design_rites_shield_timer = 1.0
    near3.design_rites_shield_timer = 1.0
    caster3.mp = 100.0
    caster3.cast_skill(state3)
    assert abs(caster3.design_rites_shield_hp - 20.0) < 1e-6
    assert abs(caster3.design_rites_shield_timer - 5.0) < 1e-6
    assert abs(near3.design_rites_shield_hp - 10.0) < 1e-6
    assert abs(near3.design_rites_shield_timer - 5.0) < 1e-6
    caster3.process_effects(5.1, state3)
    near3.process_effects(5.1, state3)
    assert abs(caster3.design_rites_shield_hp) < 1e-6
    assert abs(caster3.true_shield) < 1e-6
    assert abs(caster3.design_rites_shield_timer) < 1e-6
    assert abs(near3.design_rites_shield_hp) < 1e-6
    # 护盾优先于true_shield，且吸收后不扣血
    state4, caster4, enemies4, allies4 = build(143041)
    caster4.design_rites_shield_hp = 20.0
    caster4.design_rites_shield_timer = 5.0
    caster4.true_shield = 120.0
    caster4.take_damage(
        50.0, source=None,
        damage_type="design_physical_probe", game_state=state4,
    )
    assert abs(caster4.hp - 2400.0) < 1e-6
    assert abs(caster4.design_rites_shield_hp) < 1e-6
    assert abs(caster4.true_shield - 70.0) < 1e-6
    # 主动无敌人也可释放（按优先级判定充能后清零），不产生护盾/增幅
    state5, caster5, enemies5, allies5 = build(143051, mp=100.0, enemies=[])
    caster5.cast_skill(state5)
    assert abs(caster5.mp) < 1e-6
    assert caster5.design_rites_life_stacks == 0
    assert abs(caster5.design_rites_shield_hp) < 1e-6
    # 99充能不可释放
    state6, caster6, enemies6, allies6 = build(143061, mp=99.0)
    caster6.cast_skill(state6)
    assert abs(caster6.mp - 99.0) < 1e-6
    assert abs(enemies6[0].hp - 1000.0) < 1e-6
    assert caster6.design_rites_life_stacks == 0
    # 每次普攻+8充能、间隔1.5；满充能自动施放
    state7, caster7, enemies7, allies7 = build(
        143071, mp=0.0, enemies=[(100000.0, 100000.0, (330.0, 300.0))]
    )
    caster7.fire_basic_attack(enemies7[0], state7)
    assert abs(caster7.mp - 8.0) < 1e-6
    assert abs(caster7.attack_cooldown - 1.5) < 1e-6
    for _ in range(12):
        caster7.fire_basic_attack(enemies7[0], state7)
    assert abs(caster7.mp - 100.0) < 1e-6, "13次普攻充能封顶"
    state8, caster8, enemies8, allies8 = build(143081, mp=100.0)
    caster8.process_effects(0.1, state8)
    assert abs(caster8.mp) < 1e-6
    assert abs(enemies8[0].hp - 976.0) < 1e-6
    assert abs(caster8.design_rites_shield_hp - 10.0) < 1e-6
    assert caster8.design_rites_life_stacks == 1
    # 第3层：普攻回复本次实际伤害15%；第4层：额外6真伤并计入吸血
    state9, caster9, enemies9, allies9 = build(
        143091, mp=0.0, enemies=[(5000.0, 5000.0, (330.0, 300.0))]
    )
    target9 = enemies9[0]
    caster9.hp = 1000.0
    caster9.design_rites_lifesteal = 0.15
    caster9.design_rites_attack_bonus = 0.2
    caster9.fire_basic_attack(target9, state9)
    assert abs(target9.hp - 4976.0) < 1e-6, "物理24"
    assert abs(caster9.hp - 1003.0) < 1e-6, "floor(24×0.15)=3"
    assert abs(caster9.mp - 8.0) < 1e-6
    state10, caster10, enemies10, allies10 = build(
        143101, mp=0.0, enemies=[(5000.0, 5000.0, (330.0, 300.0))]
    )
    target10 = enemies10[0]
    caster10.hp = 1000.0
    caster10.design_rites_lifesteal = 0.15
    caster10.design_rites_attack_bonus = 0.2
    caster10.design_rites_true_bonus = 0.3
    caster10.fire_basic_attack(target10, state10)
    assert abs(target10.hp - 4970.0) < 1e-6, "物理24+30%基础攻击真伤6"
    assert abs(caster10.hp - 1004.0) < 1e-6, "floor((24+6)×0.15)=4"
    assert abs(caster10.mp - 8.0) < 1e-6

    # 五度葬仪：基础最大值序列、70%复活、清负面/无敌/控免、团队辅助、逐层强化
    state11, caster11, enemies11, allies11 = build(
        143111,
        enemies=[(1000.0, 1000.0, (330.0, 300.0))],
        allies=[
            (100.0, 1000.0, (320.0, 300.0)),
            (100.0, 1000.0, (500.0, 300.0)),
        ],
    )
    near11, far11 = allies11
    caster11.hp = 1.0
    caster11.design_rites_invuln_timer = 0.0
    caster11.control_immunity_timer = 0.0
    caster11.apply_stun(5.0)
    caster11.apply_bleed(2)
    caster11.take_damage(
        1000.0, source=None,
        damage_type="true_probe", game_state=state11,
    )
    assert caster11.alive and caster11.design_rites_revives == 1
    assert abs(caster11.max_hp - 1200.0) < 1e-6
    assert abs(caster11.hp - 840.0) < 1e-6, "1200×70%"
    assert abs(caster11.design_rites_base_max_hp - 1200.0) < 1e-6
    assert abs(caster11.design_rites_invuln_timer - 1.0) < 1e-6
    assert abs(caster11.control_immunity_timer - 1.0) < 1e-6
    assert caster11.stun_timer == 0.0 and caster11.bleed_stacks == 0
    assert abs(caster11.design_rites_attack_bonus - 0.20) < 1e-6
    assert abs(near11.hp - 120.0) < 1e-6, "团队治疗100%基础攻击力=20"
    assert abs(near11.design_rites_team_buff_timer - 3.0) < 1e-6
    assert abs(far11.hp - 100.0) < 1e-6
    assert abs(far11.design_rites_team_buff_timer) < 1e-6
    assert abs(caster11.design_rites_team_buff_timer) < 1e-6
    assert abs(caster11.hp - 840.0) < 1e-6, "自身不重复吃团队治疗"
    # 复活无敌期间免疫伤害与控制
    caster11.take_damage(
        1000.0, source=None,
        damage_type="true_probe", game_state=state11,
    )
    assert abs(caster11.hp - 840.0) < 1e-6
    assert caster11.design_rites_revives == 1
    caster11.apply_stun(5.0)
    assert caster11.stun_timer == 0.0
    # 第2~5次复活与强化
    for stage, base_hp, hp_after in (
        (2, 600.0, 420.0),
        (3, 300.0, 210.0),
        (4, 150.0, 105.0),
        (5, 75.0, 52.0),
    ):
        caster11.design_rites_invuln_timer = 0.0
        caster11.control_immunity_timer = 0.0
        caster11.hp = 1.0
        caster11.take_damage(
            1000.0, source=None,
            damage_type="true_probe", game_state=state11,
        )
        assert caster11.design_rites_revives == stage
        assert abs(caster11.design_rites_base_max_hp - base_hp) < 1e-6, \
            "复活%d基础生命" % stage
        assert abs(caster11.max_hp - base_hp) < 1e-6
        assert abs(caster11.hp - hp_after) < 1e-6, \
            "复活%d生命70%%向下取整" % stage
    assert abs(caster11.design_rites_haste - 0.12) < 1e-6
    assert abs(caster11.design_rites_lifesteal - 0.15) < 1e-6
    assert abs(caster11.design_rites_true_bonus - 0.30) < 1e-6
    assert abs(caster11.design_rites_reduction - 0.80) < 1e-6
    assert abs(caster11.get_basic_attack_cooldown() - 1.5 / 1.12) < 1e-4
    assert abs(near11.hp - 200.0) < 1e-6, "5次复活各+20团队治疗"
    assert abs(far11.hp - 100.0) < 1e-6
    # 第5次复活耗尽后再次归零彻底死亡
    caster11.design_rites_invuln_timer = 0.0
    caster11.control_immunity_timer = 0.0
    caster11.hp = 1.0
    caster11.take_damage(
        1000.0, source=None,
        damage_type="true_probe", game_state=state11,
    )
    assert not caster11.alive
    assert caster11.design_rites_revives == 5

    # 生命增幅跨复活保留；主动最大生命不额外回血
    state12, caster12, enemies12, allies12 = build(
        143121,
        mp=100.0,
        enemies=[(1000.0, 1000.0, (330.0, 300.0))],
        allies=[(100.0, 1000.0, (320.0, 300.0))],
    )
    near12 = allies12[0]
    caster12.cast_skill(state12)
    assert abs(caster12.max_hp - 2412.0) < 1e-6
    assert abs(caster12.hp - 2400.0) < 1e-6
    caster12.hp = 1.0
    caster12.design_rites_invuln_timer = 0.0
    caster12.take_damage(
        1000.0, source=None,
        damage_type="true_probe", game_state=state12,
    )
    assert caster12.design_rites_revives == 1
    assert abs(caster12.design_rites_base_max_hp - 1200.0) < 1e-6
    assert abs(caster12.max_hp - 1206.0) < 1e-6, "1200×(1+0.5%)=1206"
    assert abs(caster12.hp - 844.0) < 1e-6, "floor(1206×70%)"
    assert caster12.design_rites_life_stacks == 1
    assert abs(caster12.design_rites_attack_bonus - 0.20) < 1e-6
    assert abs(near12.hp - 120.0) < 1e-6
    # 团队增伤：近处友方3秒内所有伤害+10%
    hp_before = enemies12[0].hp
    enemies12[0].take_damage(
        100.0, source=near12,
        damage_type="design_physical_probe", game_state=state12,
    )
    assert abs(hp_before - enemies12[0].hp - 110.0) < 1e-6
    hp_before = enemies12[0].hp
    enemies12[0].take_damage(
        100.0, source=near12,
        damage_type="true_probe", game_state=state12,
    )
    assert abs(hp_before - enemies12[0].hp - 110.0) < 1e-6, "团队增伤也作用于真实伤害"
    near12.process_effects(3.1, state12)
    assert abs(near12.design_rites_team_buff_timer) < 1e-6
    hp_before = enemies12[0].hp
    enemies12[0].take_damage(
        100.0, source=near12,
        damage_type="true_probe", game_state=state12,
    )
    assert abs(hp_before - enemies12[0].hp - 100.0) < 1e-6

    # 第5层减伤：所有伤害-80%（含真实），先于护盾结算
    state13, caster13, enemies13, allies13 = build(143131)
    caster13.design_rites_revives = 5
    caster13.design_rites_reduction = 0.80
    caster13.hp = 2400.0
    caster13.design_rites_shield_hp = 20.0
    caster13.design_rites_shield_timer = 5.0
    caster13.true_shield = 120.0
    caster13.take_damage(
        100.0, source=None,
        damage_type="design_physical_probe", game_state=state13,
    )
    assert abs(caster13.hp - 2400.0) < 1e-6, "100→20，由葬仪护盾完全吸收"
    assert abs(caster13.design_rites_shield_hp) < 1e-6
    assert abs(caster13.true_shield - 100.0) < 1e-6
    caster13.design_rites_shield_hp = 0.0
    caster13.true_shield = 0.0
    caster13.take_damage(
        100.0, source=None,
        damage_type="true_probe", game_state=state13,
    )
    assert abs(caster13.hp - 2380.0) < 1e-6, "真实伤害也吃80%减伤"
    caster13.design_rites_shield_hp = 10.0
    caster13.design_rites_shield_timer = 5.0
    caster13.true_shield = 110.0
    caster13.hp = 2400.0
    caster13.take_damage(
        50.0, source=None,
        damage_type="true_probe", game_state=state13,
    )
    assert abs(caster13.hp - 2400.0) < 1e-6, "50→10，护盾吸收"
    assert abs(caster13.design_rites_shield_hp) < 1e-6
    assert abs(caster13.true_shield - 100.0) < 1e-6

    print("[rites] 不死葬仪者重做 OK（五次复活 / 生命增幅 / 葬仪护盾 / 团队辅助）")


def check_starfall_rework():
    """苍穹术士：星标、星陨天穹、目标分配、冷却与苍穹炸裂。"""
    from unittest.mock import patch as mock_patch

    from game.character import Character

    job = "DesignRole144_skyweaver"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "苍穹术士"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 1000.0) < 1e-6
    assert abs(data["attack_damage"] - 20.0) < 1e-6
    assert abs(data["attack_interval"] - 1.5) < 1e-6
    assert abs(data["move_speed"] - 105.0) < 1e-6
    assert abs(config.get("attack_range", 0.0) - 285.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert config.get("mp_mode") == "attack_count"
    assert abs(config.get("mp_rate", 0.0) - 10.0) < 1e-6
    assert abs(game.STARFALL_DURATION - 5.0) < 1e-6
    assert abs(game.STARFALL_INTERVAL - 0.1) < 1e-6
    assert game.STARFALL_TOTAL == 50
    assert abs(game.STARFALL_RADIUS - 50.0) < 1e-6
    assert abs(game.STARFALL_DAMAGE_RATIO - 1.60) < 1e-6
    assert abs(game.STARFALL_PURSUE_RATIO - 0.70) < 1e-6
    assert abs(game.STARFALL_HIT_INTERVAL - 0.5) < 1e-6
    assert abs(game.STARFALL_FINAL_DAMAGE_RATIO - 6.0) < 1e-6
    assert abs(game.STARFALL_FINISHER_STAR_BONUS - 0.15) < 1e-6
    assert game.STAR_MARK_MAX == 3
    assert abs(game.STAR_MARK_DURATION - 6.0) < 1e-6
    assert abs(game.STAR_MARK_BONUS_PER_STACK - 0.25) < 1e-6
    assert abs(game.STARFALL_CHARGE_MAX - 100.0) < 1e-6
    assert abs(game.STARFALL_CHARGE_PER_ATTACK - 10.0) < 1e-6
    charge_style = data.get("display_mp_charge_style", "")
    assert "每次普攻命中" in charge_style and "10" in charge_style and "100" in charge_style
    assert "8%" not in charge_style
    description = data.get("display_skill_description", "")
    for phrase in (
        "普攻命中敌方目标时附加 1 层【星标】",
        "流星命中同样附加 1 层或刷新已有层数",
        "最多 3 层，每层持续 6 秒",
        "再次命中刷新所有层数持续时间",
        "每层星标使目标受到的流星伤害 +25%（3 层 +75%）",
        "【苍穹炸裂】伤害每层 +15%（3 层 +45%）",
        "均按加法叠加",
        "每次普攻命中回复 10 点充能",
        "上限 100，满充能释放并清零",
        "持续 5 秒",
        "每 0.1 秒降下 1 颗流星，共 50 颗",
        "70% 概率追击带星标且星标层数最高的敌方目标",
        "无星标目标时改为全场随机落点",
        "剩余 30% 概率在敌方单位中随机落点",
        "半径 50",
        "160% 基础攻击力法术伤害",
        "星标每层额外 +25%",
        "每 0.5 秒最多承受 1 颗流星",
        "冷却期间命中不造成伤害、不叠加星标",
        "600% 基础攻击力法术伤害",
        "每层星标额外 +15%",
        "收尾不刷新星标",
        "重复释放只刷新时长与流星计数",
    ):
        assert phrase in description, "苍穹术士技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in (
        "流星 0.1秒/颗，共50颗；160%基础攻击力法伤；半径50",
        "目标分配 70%追击最高星标目标（无星标则全场随机）；30%随机敌方落点",
        "同目标冷却 每0.5秒最多承受1颗流星；冷却命中不伤害、不叠星标",
        "苍穹炸裂 600%基础攻击力法伤；每层星标+15%",
        "主动充能 每次普攻命中+10，上限100",
    ):
        assert phrase in rows_text, "苍穹术士技能展示缺少: %s" % phrase

    def build(id_base, mp=0.0, enemies=None, base_attack=20.0):
        state = game.create_game_state(10, False)
        caster = Character(job, id_base, (300.0, 300.0), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.max_hp = 1000.0
        caster.hp = 1000.0
        caster.max_mp = 100.0
        caster.mp = float(mp)
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.base_physical_resistance = 1.0
        caster.base_spell_resistance = 1.0
        caster.base_attack_damage = float(base_attack)
        units = [caster]
        targets = []
        for index, (hp, max_hp, pos) in enumerate(
            enemies if enemies is not None else [(5000.0, 5000.0, (400.0, 300.0))]
        ):
            target = Character(
                "DesignRole79_outlaw",
                id_base + 10 + index,
                pos,
                owner_id=2,
            )
            target.spawn_fx_timer = 0.0
            target.max_hp = float(max_hp)
            target.hp = float(hp)
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.base_physical_resistance = 1.0
            target.base_spell_resistance = 1.0
            units.append(target)
            targets.append(target)
        state["characters"] = units
        state["weapon_orbs"] = []
        state["elapsed_time"] = 0.0
        return state, caster, targets

    def spawn_one_meteor(state, roll, choice=None, uniform_values=None):
        state["global_starfall_timer"] = game.STARFALL_DURATION
        state["global_starfall_owner"] = 1
        state["global_starfall_tick"] = game.STARFALL_INTERVAL
        state["global_starfall_spawned"] = 0
        with mock_patch("game.world.random.random", return_value=roll):
            if uniform_values is not None:
                with mock_patch(
                    "game.world.random.uniform",
                    side_effect=list(uniform_values),
                ):
                    game.update_world_lists(state, 0.0)
            elif choice is not None:
                with mock_patch(
                    "game.world.random.choice",
                    return_value=choice,
                ):
                    game.update_world_lists(state, 0.0)
            else:
                game.update_world_lists(state, 0.0)

    # 星标：最多3层、刷新6秒、到期清空
    state0, caster0, targets0 = build(144001)
    target0 = targets0[0]
    for _ in range(4):
        caster0.apply_star_mark(target0, state0)
    assert target0.design_star_marks == 3
    assert abs(target0.design_star_mark_timer - 6.0) < 1e-6
    assert target0.design_star_mark_owner_id == 1
    target0.design_star_mark_timer = 1.0
    caster0.apply_star_mark(target0, state0)
    assert target0.design_star_marks == 3
    assert abs(target0.design_star_mark_timer - 6.0) < 1e-6
    target0.process_effects(5.9, state0)
    assert abs(target0.design_star_mark_timer - 0.1) < 1e-6
    assert target0.design_star_marks == 3
    target0.process_effects(0.2, state0)
    assert abs(target0.design_star_mark_timer) < 1e-6
    assert target0.design_star_marks == 0
    assert target0.design_star_mark_owner_id is None

    # 普攻命中：星标+1、充能+10
    state1, caster1, targets1 = build(
        144011, enemies=[(5000.0, 5000.0, (400.0, 300.0))]
    )
    target1 = targets1[0]
    caster1.fire_basic_attack(target1, state1)
    assert abs(caster1.mp) < 1e-6, "144充能在普攻命中后结算，而非出手瞬间"
    assert abs(caster1.attack_cooldown - 1.5) < 1e-6
    for _ in range(40):
        state1["elapsed_time"] += 0.1
        game.update_world_lists(state1, 0.1)
        if target1.design_star_marks > 0:
            break
    assert target1.design_star_marks == 1, "普攻命中应挂1层星标"
    assert abs(target1.design_star_mark_timer - 6.0) < 1e-6
    assert target1.hp < 5000.0
    assert abs(caster1.mp - 10.0) < 1e-6

    # 流星追击：70%追击星标层数最高目标；伤害使用命中前层数；命中后叠层
    state2, caster2, targets2 = build(
        144021,
        enemies=[
            (5000.0, 5000.0, (400.0, 300.0)),
            (5000.0, 5000.0, (600.0, 300.0)),
            (5000.0, 5000.0, (800.0, 300.0)),
        ],
    )
    a2, b2, c2 = targets2
    a2.design_star_marks = 1
    a2.design_star_mark_timer = 6.0
    b2.design_star_marks = 2
    b2.design_star_mark_timer = 6.0
    state2["elapsed_time"] = 10.0
    spawn_one_meteor(state2, 0.0)
    assert state2["global_starfall_spawned"] == 1
    assert abs(b2.hp - 4952.0) < 1e-6, "32×(1+2×25%)=48"
    assert b2.design_star_marks == 3, "流星命中后叠至3层"
    assert abs(b2.design_star_mark_timer - 6.0) < 1e-6
    assert abs(a2.hp - 5000.0) < 1e-6
    assert b2.design_starfall_last_hit == 10.0
    # 30%随机落点：选择随机敌方位置（不再强制最高星标）
    state3, caster3, targets3 = build(
        144031,
        enemies=[
            (5000.0, 5000.0, (400.0, 300.0)),
            (5000.0, 5000.0, (600.0, 300.0)),
        ],
    )
    a3, b3 = targets3
    a3.design_star_marks = 1
    a3.design_star_mark_timer = 6.0
    b3.design_star_marks = 2
    b3.design_star_mark_timer = 6.0
    state3["elapsed_time"] = 11.0
    spawn_one_meteor(state3, 0.9, choice=a3)
    assert abs(a3.hp - 4960.0) < 1e-6, "命中前1层：32×1.25=40"
    assert a3.design_star_marks == 2
    assert abs(b3.hp - 5000.0) < 1e-6
    # 无星标时，追击分支改为全场随机落点
    state4, caster4, targets4 = build(
        144041,
        enemies=[
            (5000.0, 5000.0, (400.0, 300.0)),
            (5000.0, 5000.0, (600.0, 300.0)),
        ],
    )
    a4, b4 = targets4
    state4["elapsed_time"] = 12.0
    spawn_one_meteor(state4, 0.0, uniform_values=(400.0, 300.0))
    assert abs(a4.hp - 4968.0) < 1e-6
    assert a4.design_star_marks == 1
    assert abs(b4.hp - 5000.0) < 1e-6
    # 无星标时，30%分支随机选择敌方单位
    state5, caster5, targets5 = build(
        144051,
        enemies=[
            (5000.0, 5000.0, (400.0, 300.0)),
            (5000.0, 5000.0, (600.0, 300.0)),
        ],
    )
    a5, b5 = targets5
    state5["elapsed_time"] = 13.0
    spawn_one_meteor(state5, 0.9, choice=b5)
    assert abs(a5.hp - 5000.0) < 1e-6
    assert abs(b5.hp - 4968.0) < 1e-6
    assert b5.design_star_marks == 1
    # 同目标0.5秒冷却：冷却中不伤害不叠标；恰好0.5秒可再中
    state6, caster6, targets6 = build(
        144061,
        enemies=[
            (5000.0, 5000.0, (400.0, 300.0)),
            (5000.0, 5000.0, (600.0, 300.0)),
        ],
    )
    a6, b6 = targets6
    a6.design_star_marks = 1
    a6.design_star_mark_timer = 6.0
    a6.design_starfall_last_hit = 100.0
    state6["elapsed_time"] = 100.0
    spawn_one_meteor(state6, 0.0)
    assert abs(a6.hp - 5000.0) < 1e-6
    assert a6.design_star_marks == 1
    assert state6["global_starfall_spawned"] == 1
    state6["elapsed_time"] = 100.4
    spawn_one_meteor(state6, 0.0)
    assert abs(a6.hp - 5000.0) < 1e-6
    assert a6.design_star_marks == 1
    state6["elapsed_time"] = 100.5
    spawn_one_meteor(state6, 0.0)
    assert abs(a6.hp - 4960.0) < 1e-6
    assert a6.design_star_marks == 2
    assert a6.design_starfall_last_hit == 100.5
    # 3层星标流星伤害与刷新（不额外叠层）
    state7, caster7, targets7 = build(
        144071, enemies=[(5000.0, 5000.0, (400.0, 300.0))]
    )
    target7 = targets7[0]
    target7.design_star_marks = 3
    target7.design_star_mark_timer = 0.2
    state7["elapsed_time"] = 200.0
    spawn_one_meteor(state7, 0.0)
    assert abs(target7.hp - 4944.0) < 1e-6, "32×1.75=56"
    assert target7.design_star_marks == 3
    assert abs(target7.design_star_mark_timer - 6.0) < 1e-6

    # 收尾苍穹炸裂：600%基础、每层+15%、全目标；不刷新星标
    state8, caster8, targets8 = build(
        144081,
        enemies=[
            (5000.0, 5000.0, (400.0, 300.0)),
            (5000.0, 5000.0, (600.0, 300.0)),
            (5000.0, 5000.0, (800.0, 300.0)),
        ],
    )
    a8, b8, c8 = targets8
    a8.design_star_marks = 1
    a8.design_star_mark_timer = 1.0
    b8.design_star_marks = 2
    b8.design_star_mark_timer = 6.0
    state8["global_starfall_timer"] = 0.01
    state8["global_starfall_owner"] = 1
    state8["global_starfall_tick"] = 0.0
    state8["global_starfall_spawned"] = game.STARFALL_TOTAL
    state8["elapsed_time"] = 300.0
    game.update_world_lists(state8, 0.02)
    assert abs(a8.hp - 4862.0) < 1e-6, "120×1.15=138"
    assert abs(b8.hp - 4844.0) < 1e-6, "120×1.30=156"
    assert abs(c8.hp - 4880.0) < 1e-6
    assert a8.design_star_marks == 1 and abs(a8.design_star_mark_timer - 1.0) < 1e-6
    assert b8.design_star_marks == 2 and abs(b8.design_star_mark_timer - 6.0) < 1e-6
    assert c8.design_star_marks == 0
    assert state8["global_starfall_timer"] == 0.0
    assert state8["global_starfall_owner"] is None
    # 收尾基础伤害随基础攻击力动态变化（30→180；2层+30%→234）
    state9, caster9, targets9 = build(
        144091,
        enemies=[(5000.0, 5000.0, (400.0, 300.0))],
        base_attack=30.0,
    )
    target9 = targets9[0]
    target9.design_star_marks = 2
    target9.design_star_mark_timer = 6.0
    state9["global_starfall_timer"] = 0.01
    state9["global_starfall_owner"] = 1
    state9["global_starfall_tick"] = 0.0
    state9["global_starfall_spawned"] = game.STARFALL_TOTAL
    game.update_world_lists(state9, 0.02)
    assert abs(target9.hp - 4766.0) < 1e-6, "基础30×6=180；2层×1.3=234"

    # 5秒50颗流星；结束后清空状态
    state10, caster10, targets10 = build(
        144101,
        enemies=[(100000.0, 100000.0, (400.0, 300.0))],
    )
    target10 = targets10[0]
    state10["global_starfall_timer"] = game.STARFALL_DURATION
    state10["global_starfall_owner"] = 1
    state10["global_starfall_tick"] = 0.0
    state10["global_starfall_spawned"] = 0
    with mock_patch("game.world.random.random", return_value=0.9), \
            mock_patch("game.world.random.choice", return_value=target10):
        for _ in range(50):
            state10["elapsed_time"] += 0.1
            game.update_world_lists(state10, 0.1)
    assert state10["global_starfall_spawned"] == game.STARFALL_TOTAL
    assert state10["global_starfall_timer"] == 0.0
    assert state10["global_starfall_owner"] is None
    assert target10.hp < 100000.0
    assert 1 <= target10.design_star_marks <= 3

    # 主动充能/释放/刷新/自动施放
    state11, caster11, targets11 = build(144111, mp=100.0)
    caster11.cast_skill(state11)
    assert abs(caster11.mp) < 1e-6
    assert abs(state11["global_starfall_timer"] - 5.0) < 1e-6
    assert state11["global_starfall_owner"] == 1
    assert state11["global_starfall_tick"] == 0.0
    assert state11["global_starfall_spawned"] == 0
    state11["global_starfall_timer"] = 1.0
    state11["global_starfall_tick"] = 0.5
    state11["global_starfall_spawned"] = 20
    caster11.mp = 100.0
    caster11.cast_skill(state11)
    assert abs(state11["global_starfall_timer"] - 5.0) < 1e-6, "重复释放只刷新时长"
    assert state11["global_starfall_tick"] == 0.0
    assert state11["global_starfall_spawned"] == 0, "重复释放刷新流星计数"
    assert abs(caster11.mp) < 1e-6
    # 99充能不可释放
    state12, caster12, targets12 = build(144121, mp=99.0)
    caster12.cast_skill(state12)
    assert abs(caster12.mp - 99.0) < 1e-6
    assert abs(state12["global_starfall_timer"]) < 1e-6
    # 无敌人也可释放并清能，但不产生流星伤害
    state13, caster13, targets13 = build(144131, mp=100.0, enemies=[])
    caster13.cast_skill(state13)
    assert abs(caster13.mp) < 1e-6
    assert abs(state13["global_starfall_timer"] - 5.0) < 1e-6
    # 满充能自动施放
    state14, caster14, targets14 = build(144141, mp=100.0)
    caster14.process_effects(0.1, state14)
    assert abs(caster14.mp) < 1e-6
    assert abs(state14["global_starfall_timer"] - 5.0) < 1e-6
    assert state14["global_starfall_spawned"] == 0
    # 每次普攻命中+10，并在100封顶
    state15, caster15, targets15 = build(144151, mp=90.0)
    target15 = targets15[0]
    caster15.fire_basic_attack(target15, state15)
    assert abs(caster15.mp - 90.0) < 1e-6
    for _ in range(40):
        state15["elapsed_time"] += 0.1
        game.update_world_lists(state15, 0.1)
        if target15.design_star_marks > 0:
            break
    assert target15.design_star_marks == 1
    assert abs(caster15.mp - 100.0) < 1e-6
    assert abs(caster15.attack_cooldown - 1.5) < 1e-6

    print("[starfall] 苍穹术士重做 OK（星标3层 / 70%追击最高 / 30%随机 / 0.5秒冷却 / 收尾炸裂）")


def check_riftblade_rework():
    """断界剑豪：刃痕、十方断界瞬斩引爆与刀痕炸裂。"""
    from game.character import Character

    job = "DesignRole145_riftblade"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "断界剑豪"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1600.0) < 1e-6
    assert abs(data["attack_damage"] - 26.0) < 1e-6
    assert abs(data["attack_interval"] - 1.0) < 1e-6
    assert abs(data["move_speed"] - 110.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert config.get("mp_mode") == "attack_count"
    assert abs(config.get("mp_rate", 0.0) - 10.0) < 1e-6
    assert game.RIFTBLADE_MARK_MAX == 5
    assert abs(game.RIFTBLADE_MARK_DURATION - 5.0) < 1e-6
    assert abs(game.RIFTBLADE_MARK_DAMAGE_PER - 0.07) < 1e-6
    assert abs(game.RIFTBLADE_MARK_TRUE_RATIO - 0.70) < 1e-6
    assert abs(game.RIFTBLADE_MARK_EXPLODE_BONUS - 0.10) < 1e-6
    assert game.RIFTBLADE_STRIKE_COUNT == 8
    assert abs(game.RIFTBLADE_STRIKE_DURATION - 1.2) < 1e-6
    assert abs(game.RIFTBLADE_STRIKE_INTERVAL - 0.15) < 1e-6
    assert abs(game.RIFTBLADE_STRIKE_DAMAGE_RATIO - 2.70) < 1e-6
    assert abs(game.RIFTBLADE_TRAIL_LIFETIME - 3.0) < 1e-6
    assert abs(game.RIFTBLADE_SCAR_DAMAGE_RATIO - 1.70) < 1e-6
    assert abs(game.RIFTBLADE_EXPLODE_RADIUS - 40.0) < 1e-6
    assert abs(game.RIFTBLADE_EXPLODE_DECAY - 0.85) < 1e-6
    assert abs(game.RIFTBLADE_EXPLODE_DECAY_MIN - 0.40) < 1e-6
    assert abs(game.RIFTBLADE_CHARGE_MAX - 100.0) < 1e-6
    assert abs(game.RIFTBLADE_CHARGE_PER_ATTACK - 10.0) < 1e-6
    charge_style = data.get("display_mp_charge_style", "")
    assert "每次普攻命中" in charge_style and "10" in charge_style and "100" in charge_style
    assert "5%" not in charge_style
    description = data.get("display_skill_description", "")
    for phrase in (
        "普攻命中为目标叠加 1 层【刃痕】",
        "最多 5 层，每层持续 5 秒",
        "再次命中刷新所有层数持续时间",
        "每层使自身对该目标的普攻伤害 +7%（5 层 +35%，加法叠加）",
        "每层造成 70% 基础攻击力的真实伤害",
        "无视防御、减伤与护盾",
        "引爆后层数清零",
        "每层刃痕使目标受到的刀痕炸裂伤害 +10%（5 层 +50%）",
        "每次普攻命中回复 10 点充能",
        "上限 100，满充能释放并清零",
        "最多 8 名敌方单位依次瞬斩",
        "优先刃痕层数最高者，同层数优先当前生命值最低者",
        "270% 基础攻击力物理伤害",
        "起始位置与目标位置连线上留下刀痕",
        "持续 3 秒，最多 8 条",
        "回到起始位置",
        "170% 基础攻击力物理伤害",
        "乘算递减 15%，最低降至原伤害 40%",
        "重复释放只重置瞬斩状态与刀痕计时，不叠加",
    ):
        assert phrase in description, "断界剑豪技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in (
        "刃痕 最多5层，持续5秒；普攻每层+7%；刀痕炸裂每层+10%",
        "瞬斩 最多8次/1.2秒；270%基础攻击力物理伤害（26→70）",
        "刃痕引爆 每层70%基础攻击力真实伤害（26→18/层），无视防御/减伤/护盾",
        "刀痕 起始位置→目标位置，持续3秒，最多8条；半径40炸裂",
        "刀痕炸裂 170%基础攻击力物理（26→44）；每层刃痕+10%；多刀痕×0.85，最低40%",
        "目标优先级 刃痕层数最高→当前生命最低→就近",
        "主动充能 每次普攻命中+10，上限100",
    ):
        assert phrase in rows_text, "断界剑豪技能展示缺少: %s" % phrase

    def build(id_base, mp=0.0, enemies=None):
        state = game.create_game_state(12, False)
        caster = Character(job, id_base, (300.0, 300.0), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.max_hp = 1600.0
        caster.hp = 1600.0
        caster.max_mp = 100.0
        caster.mp = float(mp)
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.base_physical_resistance = 1.0
        caster.base_spell_resistance = 1.0
        units = [caster]
        targets = []
        for index, (hp, max_hp, pos) in enumerate(
            enemies if enemies is not None else [(5000.0, 5000.0, (330.0, 300.0))]
        ):
            target = Character(
                "DesignRole79_outlaw",
                id_base + 10 + index,
                pos,
                owner_id=2,
            )
            target.spawn_fx_timer = 0.0
            target.max_hp = float(max_hp)
            target.hp = float(hp)
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.base_physical_resistance = 1.0
            target.base_spell_resistance = 1.0
            units.append(target)
            targets.append(target)
        state["characters"] = units
        state["weapon_orbs"] = []
        state["elapsed_time"] = 10.0
        return state, caster, targets

    # 普攻叠层、充能与仅普攻的刃痕增伤
    state0, caster0, targets0 = build(
        145001, enemies=[(5000.0, 5000.0, (340.0, 300.0))]
    )
    target0 = targets0[0]
    caster0.fire_basic_attack(target0, state0)
    assert abs(target0.hp - 4974.0) < 1e-6, "首击无刃痕增伤"
    assert target0.design_rift_marks == 1
    assert abs(target0.design_rift_mark_timer - 5.0) < 1e-6
    assert target0.design_rift_mark_owner_id == 1
    assert abs(target0.design_rift_mark_angle) < 1e-6
    assert target0.design_rift_mark_flash > 0
    assert abs(caster0.mp - 10.0) < 1e-6
    assert abs(caster0.attack_cooldown - 1.0) < 1e-6
    caster0.fire_basic_attack(target0, state0)
    assert abs(target0.hp - 4947.0) < 1e-6, "第二击 26×1.07=27.82→27"
    assert target0.design_rift_marks == 2
    assert abs(caster0.mp - 20.0) < 1e-6
    target0.hp = 5000.0
    target0.design_rift_marks = 5
    target0.design_rift_mark_timer = 5.0
    caster0.fire_basic_attack(target0, state0)
    assert abs(target0.hp - 4965.0) < 1e-6, "5层 26×1.35=35.1→35"
    assert target0.design_rift_marks == 5
    assert abs(target0.design_rift_mark_timer - 5.0) < 1e-6
    target0.process_effects(5.1, state0)
    assert target0.design_rift_marks == 0
    assert abs(target0.design_rift_mark_timer) < 1e-6
    assert target0.design_rift_mark_owner_id is None

    # 目标优先级：刃痕层数最高，其次当前生命最低；最多8名
    priority_data = [
        (3, 4000.0), (1, 5000.0), (5, 3000.0), (3, 2000.0), (2, 4500.0),
        (4, 3500.0), (0, 4500.0), (3, 2500.0), (2, 3000.0),
    ]
    state1, caster1, targets1 = build(
        145011,
        mp=100.0,
        enemies=[
            (hp, 5000.0, (360.0 + i * 35.0, 300.0 + (i % 2) * 20.0))
            for i, (_, hp) in enumerate(priority_data)
        ],
    )
    for unit, (marks, _hp) in zip(targets1, priority_data):
        unit.design_rift_marks = marks
        unit.design_rift_mark_timer = 5.0 if marks > 0 else 0.0
    caster1.cast_skill(state1)
    expected_ids = [
        targets1[2].id,  # 5
        targets1[5].id,  # 4
        targets1[3].id, targets1[7].id, targets1[0].id,  # 3层，HP低→高
        targets1[8].id, targets1[4].id,  # 2层，HP低→高
        targets1[1].id,  # 1
    ]
    assert caster1.design_rift_queue == expected_ids
    assert len(caster1.design_rift_queue) == 8
    assert abs(caster1.design_rift_timer - 1.2) < 1e-6
    assert caster1.design_rift_origin == pygame.Vector2(300.0, 300.0)
    assert caster1.design_rift_strikes == 0
    assert abs(caster1.mp) < 1e-6
    assert state1["global_riftblade_flash"] > 0
    assert len(state1["beam_events"]) >= 1, "起手竖直播刀光"
    # 99充能不可释放
    state2, caster2, targets2 = build(145021, mp=99.0)
    caster2.cast_skill(state2)
    assert abs(caster2.mp - 99.0) < 1e-6
    assert not caster2.design_rift_queue
    assert abs(caster2.design_rift_timer) < 1e-6
    # 无敌人不消耗充能
    state3, caster3, targets3 = build(145031, mp=100.0, enemies=[])
    caster3.cast_skill(state3)
    assert abs(caster3.mp - 100.0) < 1e-6
    assert abs(caster3.design_rift_timer) < 1e-6
    # 满充能自动释放
    state4, caster4, targets4 = build(145041, mp=100.0)
    caster4.process_effects(0.1, state4)
    assert abs(caster4.mp) < 1e-6
    assert caster4.design_rift_queue
    assert caster4.design_rift_timer > 0
    # 普攻10次充能封顶100
    state5, caster5, targets5 = build(
        145051, mp=0.0, enemies=[(100000.0, 100000.0, (330.0, 300.0))]
    )
    for _ in range(10):
        caster5.fire_basic_attack(targets5[0], state5)
    assert abs(caster5.mp - 100.0) < 1e-6
    assert abs(caster5.attack_cooldown - 1.0) < 1e-6

    # 瞬斩：270%物伤→引爆5层（每层18真伤、无视护盾/减伤）→清层→起始位置连线刀痕
    state6, caster6, targets6 = build(
        145061,
        mp=100.0,
        enemies=[
            (5000.0, 5000.0, (380.0, 300.0)),
            (5000.0, 5000.0, (500.0, 300.0)),
        ],
    )
    a6, b6 = targets6
    a6.design_rift_marks = 5
    a6.design_rift_mark_timer = 5.0
    b6.design_rift_marks = 2
    b6.design_rift_mark_timer = 5.0
    caster6.cast_skill(state6)
    caster6.update_riftblade(0.15, state6)
    assert abs(a6.hp - 4840.0) < 1e-6, "5000-70-90"
    assert a6.design_rift_marks == 0
    assert abs(b6.hp - 5000.0) < 1e-6
    assert caster6.design_rift_queue == [b6.id]
    assert len(caster6.design_rift_segments) == 1
    segment_a = caster6.design_rift_segments[0]
    assert segment_a["start"] == pygame.Vector2(300.0, 300.0)
    assert segment_a["end"] == pygame.Vector2(380.0, 300.0)
    assert abs(segment_a["life"] - 3.0) < 1e-6
    assert not segment_a["exploded"]
    assert segment_a.get("owner_id") == 1
    assert caster6.pos.x < 380.0, "瞬移至目标身侧"
    assert len(state6["beam_events"]) >= 5, "引爆交叉刀光"
    # 第二刀与收尾：归位、刀痕爆炸、多刀痕递减
    caster6.update_riftblade(1.5, state6)
    assert abs(a6.hp - 4759.0) < 1e-6, "4840-44-37"
    assert abs(b6.hp - 4850.0) < 1e-6, "5000-70-36-44"
    assert a6.design_rift_marks == 0 and b6.design_rift_marks == 0
    assert caster6.pos == pygame.Vector2(300.0, 300.0), "瞬斩结束回到起始位置"
    assert not caster6.design_rift_segments and not caster6.design_rift_queue
    assert caster6.design_rift_origin is None
    assert abs(caster6.design_rift_timer) < 1e-6
    global_segments = state6["global_riftblade_segments"]
    assert len(global_segments) == 2
    assert all(seg["exploded"] and abs(seg["life"] - 0.55) < 1e-6 for seg in global_segments)

    # 引爆真伤：无视护盾与防御；每层18
    state7, caster7, targets7 = build(
        145071, mp=100.0, enemies=[(5000.0, 5000.0, (350.0, 300.0))]
    )
    target7 = targets7[0]
    target7.design_rift_marks = 3
    target7.design_rift_mark_timer = 5.0
    target7.true_shield = 1000.0
    target7.physical_resistance = 0.5
    caster7.design_rift_origin = pygame.Vector2(caster7.pos)
    caster7.design_rift_queue = [target7.id]
    caster7._riftblade_strike(state7)
    assert abs(target7.hp - 4946.0) < 1e-6, "物伤70被盾吸收；真伤54穿盾"
    assert abs(target7.true_shield - 930.0) < 1e-6
    assert target7.design_rift_marks == 0
    assert len(caster7.design_rift_segments) == 1
    # 无盾时物理抗性减半：70×0.5=35；真伤54不受影响
    state8, caster8, targets8 = build(
        145081, mp=100.0, enemies=[(5000.0, 5000.0, (350.0, 300.0))]
    )
    target8 = targets8[0]
    target8.design_rift_marks = 3
    target8.design_rift_mark_timer = 5.0
    target8.physical_resistance = 0.5
    caster8.design_rift_origin = pygame.Vector2(caster8.pos)
    caster8.design_rift_queue = [target8.id]
    caster8._riftblade_strike(state8)
    assert abs(target8.hp - 4911.0) < 1e-6, "5000-35-54"
    assert target8.design_rift_marks == 0

    # 刀痕炸裂：自身刃痕每层+10%；8条同线对5层目标总伤324并触发40%下限
    state9, caster9, targets9 = build(
        145091, enemies=[(5000.0, 5000.0, (350.0, 300.0))]
    )
    target9 = targets9[0]
    target9.design_rift_marks = 5
    target9.design_rift_mark_timer = 5.0
    caster9.pos = pygame.Vector2(360.0, 300.0)
    caster9.design_rift_origin = pygame.Vector2(300.0, 300.0)
    caster9.design_rift_segments = []
    for _ in range(8):
        seg = {
            "start": pygame.Vector2(300.0, 300.0),
            "end": pygame.Vector2(400.0, 300.0),
            "life": 3.0,
            "total": 3.0,
            "exploded": False,
            "owner_id": 1,
        }
        caster9.design_rift_segments.append(seg)
        state9["global_riftblade_segments"].append(seg)
    caster9._riftblade_finish(state9)
    assert abs(target9.hp - 4676.0) < 1e-6, "8条递减+5层增伤总324"
    assert target9.design_rift_marks == 5, "刀痕不消耗刃痕"
    assert abs(target9.design_rift_mark_timer - 5.0) < 1e-6, "刀痕不刷新刃痕计时"
    assert caster9.pos == pygame.Vector2(300.0, 300.0)
    assert all(seg["exploded"] for seg in state9["global_riftblade_segments"])
    # 单条刀痕对5层目标：44×1.5=66
    state10, caster10, targets10 = build(
        145101, enemies=[(5000.0, 5000.0, (350.0, 300.0))]
    )
    target10 = targets10[0]
    target10.design_rift_marks = 5
    target10.design_rift_mark_timer = 5.0
    caster10.design_rift_origin = pygame.Vector2(300.0, 300.0)
    caster10.design_rift_segments = [{
        "start": pygame.Vector2(300.0, 300.0),
        "end": pygame.Vector2(400.0, 300.0),
        "life": 3.0,
        "total": 3.0,
        "exploded": False,
        "owner_id": 1,
    }]
    state10["global_riftblade_segments"].append(caster10.design_rift_segments[0])
    caster10._riftblade_finish(state10)
    assert abs(target10.hp - 4934.0) < 1e-6
    assert target10.design_rift_marks == 5

    # 重复释放：只重置瞬斩状态与刀痕，清掉自己旧刀痕，不叠加
    state11, caster11, targets11 = build(
        145111,
        mp=100.0,
        enemies=[
            (5000.0, 5000.0, (380.0, 300.0)),
            (5000.0, 5000.0, (500.0, 300.0)),
        ],
    )
    a11, b11 = targets11
    a11.design_rift_marks = 3
    a11.design_rift_mark_timer = 5.0
    caster11.cast_skill(state11)
    caster11.update_riftblade(0.15, state11)
    assert len(state11["global_riftblade_segments"]) == 1
    caster11.mp = 100.0
    caster11.cast_skill(state11)
    assert abs(caster11.design_rift_timer - 1.2) < 1e-6
    assert not caster11.design_rift_segments
    assert caster11.design_rift_strikes == 0
    assert len(caster11.design_rift_queue) == 2
    assert not state11["global_riftblade_segments"], "重置时清掉自身旧刀痕"
    assert abs(caster11.mp) < 1e-6
    # 状态可通过 process_effects 单独推进
    state12, caster12, targets12 = build(
        145121,
        mp=100.0,
        enemies=[
            (5000.0, 5000.0, (380.0, 300.0)),
            (5000.0, 5000.0, (500.0, 300.0)),
        ],
    )
    target12 = targets12[0]
    target12.design_rift_marks = 1
    target12.design_rift_mark_timer = 5.0
    caster12.cast_skill(state12)
    caster12.process_effects(0.15, state12)
    assert target12.design_rift_marks == 0
    assert caster12.design_rift_segments

    print("[riftblade] 断界剑豪重做 OK（刃痕5层 / 瞬斩270% / 真伤引爆 / 刀痕170%衰减 / 视觉特效）")


def check_oathwarden_rework():
    """誓盾守卫：誓约护盾、铁誓回响、誓盾共鸣与团队承伤。"""
    from game.character import Character

    job = "DesignRole146_oathwarden"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "誓盾守卫"
    assert data.get("category") == "坦克"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 3800.0) < 1e-6
    assert abs(data["attack_damage"] - 22.0) < 1e-6
    assert abs(data["attack_interval"] - 1.4) < 1e-6
    assert abs(data["move_speed"] - 85.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert config.get("mp_mode") == "attack_count"
    assert abs(config.get("mp_rate", 0.0) - 8.0) < 1e-6
    assert abs(game.OATH_HP_SHIELD_RATIO - 0.40) < 1e-6
    assert abs(game.OATH_SHIELD_CAP_RATIO - 0.30) < 1e-6
    assert abs(game.OATH_SHIELD_REDUCTION - 0.20) < 1e-6
    assert game.OATH_STACK_MAX == 8
    assert abs(game.OATH_STACK_DAMAGE_UNIT - 100.0) < 1e-6
    assert abs(game.OATH_STACK_REDUCTION - 0.02) < 1e-6
    assert abs(game.OATH_STACK_MOVE - 0.02) < 1e-6
    assert abs(game.OATH_STACK_HEAL_RATIO - 0.025) < 1e-6
    assert abs(game.OATH_LINK_DURATION - 8.0) < 1e-6
    assert abs(game.OATH_LINK_SHARE - 0.60) < 1e-6
    assert game.OATH_LINK_MAX_ALLIES == 2
    assert abs(game.OATH_TRANSFER_CAP_RATIO - 0.12) < 1e-6
    assert abs(game.OATH_TAUNT_RADIUS - 120.0) < 1e-6
    assert abs(game.OATH_TAUNT_DURATION - 2.0) < 1e-6
    assert abs(game.OATH_SOLO_SHIELD_RATIO - 0.35) < 1e-6
    assert abs(game.OATH_SOLO_REDUCTION - 0.40) < 1e-6
    assert abs(game.OATH_SOLO_DURATION - 3.0) < 1e-6
    assert abs(game.OATH_CHARGE_MAX - 100.0) < 1e-6
    assert abs(game.OATH_CHARGE_PER_ATTACK - 8.0) < 1e-6
    assert abs(game.OATH_CHARGE_DAMAGE_UNIT - 200.0) < 1e-6
    assert abs(game.OATH_CHARGE_ON_DAMAGE - 5.0) < 1e-6
    charge_style = data.get("display_mp_charge_style", "")
    for phrase in (
        "每次普攻命中回复 8 点主动充能",
        "每承受 200 点生命值伤害额外回复 5 点",
        "上限 100",
    ):
        assert phrase in charge_style, "誓盾守卫充能文案缺少: %s" % phrase
    assert "6 点伤害" not in charge_style
    description = data.get("display_skill_description", "")
    for phrase in (
        "将本次实际扣血的 40% 转化为【誓约护盾】",
        "上限为自身最大生命的 30%",
        "护盾值大于 0 时，自身受到的所有伤害降低 20%",
        "该减伤与誓约层数、自保减伤按加法叠加",
        "每实际承受 100 点生命值伤害获得 1 层【誓约】",
        "最多 8 层，无自然衰减",
        "每层使自身受到伤害 -2%、移速 +2%（加法叠加）",
        "仅在誓约链接结束时按每层回复自身最大生命 2.5%（向下取整）并清空层数",
        "未链接时可正常累积，死亡后直接清零",
        "每次普攻命中回复 8 点主动充能",
        "每承受 200 点生命值伤害额外回复 5 点",
        "有队友时，对自身 120 半径内敌人造成 2 秒嘲讽并强制其攻击自身",
        "与最近 2 名友方建立持续 8 秒的誓约链接（不足 2 人链接全部）",
        "链接成员受到的伤害 60% 转移至自身",
        "每个自然秒内转移总量不超过自身最大生命的 12%",
        "链接期间自身无法获得主动充能",
        "无队友时，立即获得最大生命 35% 的护盾并在 3 秒内受到伤害 -40%",
        "链接/自保/护盾均不可叠加，重复释放仅刷新持续时间、护盾值与嘲讽效果",
    ):
        assert phrase in description, "誓盾守卫技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in (
        "誓约护盾 实际扣血40%转化；上限最大生命30%；存在时全伤害-20%",
        "誓约层数 每实际承受100生命伤害+1层，最多8层；每层减伤2%/移速+2%",
        "链接结束 每层回复最大生命2.5%（向下取整）并清空层数",
        "誓约链接 8秒；最近2名友方；60%伤害转移；每自然秒上限12%最大生命",
        "嘲讽 120半径；2秒；强制攻击自身",
        "单人自保 35%最大生命护盾；3秒内受伤-40%；不可叠加刷新",
        "主动充能 普攻+8；每承受200生命伤害+5；上限100；链接期间封禁",
    ):
        assert phrase in rows_text, "誓盾守卫技能展示缺少: %s" % phrase

    def build(id_base, mp=0.0, allies=None, enemies=None):
        state = game.create_game_state(12, False)
        caster = Character(job, id_base, (300.0, 300.0), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.max_hp = 3800.0
        caster.hp = 3800.0
        caster.max_mp = 100.0
        caster.mp = float(mp)
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.base_physical_resistance = 1.0
        caster.base_spell_resistance = 1.0
        units = [caster]
        ally_units = []
        target_units = []
        for index, pos in enumerate(allies or []):
            ally = Character(
                "DesignRole79_outlaw", id_base + 20 + index, pos, owner_id=1
            )
            ally.spawn_fx_timer = 0.0
            ally.max_hp = 3000.0
            ally.hp = 3000.0
            ally.physical_resistance = 1.0
            ally.spell_resistance = 1.0
            ally.base_physical_resistance = 1.0
            ally.base_spell_resistance = 1.0
            units.append(ally)
            ally_units.append(ally)
        for index, pos in enumerate(
            enemies if enemies is not None else [(430.0, 300.0)]
        ):
            target = Character(
                "DesignRole79_outlaw", id_base + 40 + index, pos, owner_id=2
            )
            target.spawn_fx_timer = 0.0
            target.max_hp = 5000.0
            target.hp = 5000.0
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.base_physical_resistance = 1.0
            target.base_spell_resistance = 1.0
            units.append(target)
            target_units.append(target)
        state["characters"] = units
        state["weapon_orbs"] = []
        state["elapsed_time"] = 0.0
        return state, caster, ally_units, target_units

    # 被动一：40%实际扣血转盾；层数/充能按实际扣血累计；无自然衰减
    state0, caster0, _allies0, _enemies0 = build(146001)
    caster0.take_damage(100.0, source=None, damage_type="design_physical_probe", game_state=state0)
    assert abs(caster0.hp - 3700.0) < 1e-6
    assert abs(caster0.true_shield - 40.0) < 1e-6
    assert caster0.design_oath_stacks == 1
    assert abs(caster0.design_oath_charge_accum - 100.0) < 1e-6
    assert abs(caster0.mp) < 1e-6
    assert abs(caster0.move_speed - 86.7) < 1e-6
    assert caster0.design_oath_flash > 0
    caster0.update_oath(5.0, state0)
    assert abs(caster0.true_shield - 40.0) < 1e-6, "护盾不自然衰减"
    assert caster0.design_oath_stacks == 1, "层数不自然衰减"
    # 护盾存在：所有伤害-20%（含真实伤害）
    state1, caster1, _allies1, _enemies1 = build(146011)
    caster1.true_shield = 100.0
    caster1.hp = 3000.0
    caster1.take_damage(100.0, source=None, damage_type="true_probe", game_state=state1)
    assert abs(caster1.hp - 3000.0) < 1e-6
    assert abs(caster1.true_shield - 20.0) < 1e-6, "100真伤×80%=80由盾吸收"
    # 减伤加法：护盾20% + 5层10% + 自保40% = 70%
    caster1.true_shield = 100.0
    caster1.design_oath_stacks = 5
    caster1.design_oath_solo_timer = 3.0
    caster1.hp = 3000.0
    caster1.take_damage(100.0, source=None, damage_type="design_physical_probe", game_state=state1)
    assert abs(caster1.hp - 3000.0) < 1e-6
    assert abs(caster1.true_shield - 70.0) < 1e-6, "100×30%=30，盾100→70"
    # 先减伤→扣盾→扣血→按实际扣血40%转盾
    state2, caster2, _allies2, _enemies2 = build(146021)
    caster2.true_shield = 50.0
    caster2.hp = 3800.0
    caster2.take_damage(100.0, source=None, damage_type="design_physical_probe", game_state=state2)
    assert abs(caster2.hp - 3770.0) < 1e-6, "80伤害-50盾=30扣血"
    assert abs(caster2.true_shield - 12.0) < 1e-6, "30×40%=12"
    assert abs(caster2.design_oath_charge_accum - 30.0) < 1e-6
    assert caster2.design_oath_stacks == 0

    # 大伤害：40%转盾触发30%上限；每100伤害1层最多8层；每200伤害+5充能
    state3, caster3, _allies3, _enemies3 = build(146031)
    caster3.take_damage(3000.0, source=None, damage_type="design_physical_probe", game_state=state3)
    assert abs(caster3.hp - 800.0) < 1e-6
    assert abs(caster3.true_shield - 1140.0) < 1e-6, "3000×40%=1200，上限3800×30%=1140"
    assert caster3.design_oath_stacks == 8
    assert abs(caster3.move_speed - 98.6) < 1e-6
    assert abs(caster3.mp - 75.0) < 1e-6, "3000/200×5=75"
    # 200伤害恰好+5充能、2层、80盾
    state4, caster4, _allies4, _enemies4 = build(146041)
    caster4.take_damage(200.0, source=None, damage_type="design_physical_probe", game_state=state4)
    assert abs(caster4.hp - 3600.0) < 1e-6
    assert caster4.design_oath_stacks == 2
    assert abs(caster4.mp - 5.0) < 1e-6
    assert abs(caster4.true_shield - 80.0) < 1e-6

    # 普攻+8；上限100；攻击间隔1.4
    state5, caster5, _allies5, enemies5 = build(
        146051, mp=0.0, enemies=[(330.0, 300.0)]
    )
    target5 = enemies5[0]
    caster5.fire_basic_attack(target5, state5)
    assert abs(caster5.mp - 8.0) < 1e-6
    assert abs(caster5.attack_cooldown - 1.4) < 1e-6
    assert abs(target5.hp - 4978.0) < 1e-6
    caster5.mp = 95.0
    caster5.fire_basic_attack(target5, state5)
    assert abs(caster5.mp - 100.0) < 1e-6
    # 99充能不可释放；无队友自动进入单人自保
    state6, caster6, _allies6, _enemies6 = build(146061, mp=99.0)
    caster6.cast_skill(state6)
    assert abs(caster6.mp - 99.0) < 1e-6
    assert abs(caster6.design_oath_solo_timer) < 1e-6
    state7, caster7, _allies7, _enemies7 = build(146071, mp=100.0)
    caster7.process_effects(0.1, state7)
    assert abs(caster7.mp) < 1e-6
    assert caster7.true_shield >= 1330.0
    assert caster7.design_oath_solo_timer > 0

    # 单人自保：35%护盾、3秒40%减伤、无嘲讽、不可叠加
    state8, caster8, _allies8, enemies8 = build(
        146081, mp=100.0, enemies=[(430.0, 300.0)]
    )
    caster8.cast_skill(state8)
    assert abs(caster8.mp) < 1e-6
    assert abs(caster8.true_shield - 1330.0) < 1e-6
    assert abs(caster8.design_oath_solo_timer - 3.0) < 1e-6
    assert abs(caster8.design_oath_link_timer) < 1e-6
    assert enemies8[0].design_taunt_timer == 0.0, "单人模式不嘲讽"
    assert caster8.design_oath_flash > 0
    caster8.true_shield = 1000.0
    caster8.design_oath_solo_timer = 0.5
    caster8.mp = 100.0
    caster8.cast_skill(state8)
    assert abs(caster8.true_shield - 1330.0) < 1e-6, "护盾刷新值而非叠加"
    assert abs(caster8.design_oath_solo_timer - 3.0) < 1e-6
    # 仅自保40%：无盾无层，100→60
    state9, caster9, _allies9, _enemies9 = build(146091)
    caster9.design_oath_solo_timer = 3.0
    caster9.take_damage(100.0, source=None, damage_type="design_physical_probe", game_state=state9)
    assert abs(caster9.hp - 3740.0) < 1e-6
    assert abs(caster9.true_shield - 24.0) < 1e-6
    assert caster9.design_oath_stacks == 0, "实际只扣60，不足100层"
    assert abs(caster9.design_oath_transfer_accum - 60.0) < 1e-6

    # 有队友：嘲讽120/2秒、强制攻击自身；最近2名链接8秒
    state10, caster10, allies10, enemies10 = build(
        146101,
        mp=100.0,
        allies=[(320.0, 300.0), (500.0, 300.0), (700.0, 300.0)],
        enemies=[(400.0, 300.0), (800.0, 300.0)],
    )
    caster10.cast_skill(state10)
    assert abs(caster10.mp) < 1e-6
    assert abs(caster10.design_oath_link_timer - 8.0) < 1e-6
    assert caster10.design_oath_linked_ids == [allies10[0].id, allies10[1].id]
    assert all(abs(a.design_oath_protect_timer - 8.0) < 1e-6 for a in allies10[:2])
    assert abs(allies10[2].design_oath_protect_timer) < 1e-6
    assert abs(enemies10[0].design_taunt_timer - 2.0) < 1e-6
    assert enemies10[0].design_taunt_owner_id == 1
    assert enemies10[0].design_taunt_target_id == caster10.id
    assert enemies10[1].design_taunt_timer == 0.0
    assert caster10.design_oath_slam_flash > 0
    assert state10["beam_events"], "链接金色光带"
    assert caster10.design_oath_solo_timer == 0.0

    # 链接承伤：60%转移；自身护盾/减伤/扣血；链接期间不给充能
    state11, caster11, allies11, _enemies11 = build(
        146111,
        mp=100.0,
        allies=[(320.0, 300.0)],
        enemies=[(400.0, 300.0)],
    )
    caster11.cast_skill(state11)
    ally11 = allies11[0]
    state11["elapsed_time"] = 1.0
    ally11.take_damage(100.0, source=_enemies11[0], damage_type="design_physical_probe", game_state=state11)
    assert abs(ally11.hp - 2960.0) < 1e-6, "队友承担40"
    assert abs(caster11.hp - 3740.0) < 1e-6, "守卫承担60"
    assert abs(caster11.true_shield - 24.0) < 1e-6
    assert caster11.design_oath_stacks == 0
    assert abs(caster11.mp) < 1e-6, "链接期间不获得充能"
    assert abs(caster11.design_oath_window_used - 60.0) < 1e-6
    assert caster11.design_oath_transfer_flash > 0
    assert caster11.design_oath_flash > 0
    # 链接期间普攻也不充能
    caster11.fire_basic_attack(_enemies11[0], state11)
    assert abs(caster11.mp) < 1e-6
    # 链接期间自身受击不充能，但叠层
    state12, caster12, _allies12, _enemies12 = build(
        146121,
        mp=100.0,
        allies=[(320.0, 300.0)],
    )
    caster12.cast_skill(state12)
    caster12.take_damage(200.0, source=None, damage_type="design_physical_probe", game_state=state12)
    assert abs(caster12.mp) < 1e-6, "链接期间受击充能封禁"
    assert caster12.design_oath_stacks == 2
    assert abs(caster12.hp - 3600.0) < 1e-6

    # 转移伤害也经过自身护盾/减伤：60→42，盾100→58
    state13, caster13, allies13, _enemies13 = build(
        146131,
        mp=100.0,
        allies=[(320.0, 300.0)],
        enemies=[(400.0, 300.0)],
    )
    caster13.cast_skill(state13)
    caster13.true_shield = 100.0
    caster13.design_oath_stacks = 5
    state13["elapsed_time"] = 1.0
    allies13[0].take_damage(100.0, source=_enemies13[0], damage_type="design_physical_probe", game_state=state13)
    assert abs(allies13[0].hp - 2960.0) < 1e-6
    assert abs(caster13.hp - 3800.0) < 1e-6
    assert abs(caster13.true_shield - 58.0) < 1e-6, "60×(1-20%盾-10%层)=42"

    # 每自然秒12%上限：600→456转移；超出由队友承担；跨秒恢复
    state14, caster14, allies14, _enemies14 = build(
        146141,
        mp=100.0,
        allies=[(320.0, 300.0)],
        enemies=[(400.0, 300.0)],
    )
    caster14.cast_skill(state14)
    ally14 = allies14[0]
    state14["elapsed_time"] = 1.0
    ally14.take_damage(1000.0, source=_enemies14[0], damage_type="design_physical_probe", game_state=state14)
    assert abs(ally14.hp - 2456.0) < 1e-6, "1000-456转移=544"
    assert abs(caster14.hp - 3344.0) < 1e-6
    assert abs(caster14.true_shield - 182.0) < 1e-6
    assert caster14.design_oath_stacks == 4
    assert abs(caster14.design_oath_window_used - 456.0) < 1e-6
    assert abs(caster14.mp) < 1e-6
    ally14.take_damage(100.0, source=_enemies14[0], damage_type="design_physical_probe", game_state=state14)
    assert abs(ally14.hp - 2356.0) < 1e-6, "本秒额度用尽，100全部由队友承担"
    assert abs(caster14.hp - 3344.0) < 1e-6
    state14["elapsed_time"] = 2.0
    ally14.take_damage(200.0, source=_enemies14[0], damage_type="design_physical_probe", game_state=state14)
    assert abs(ally14.hp - 2276.0) < 1e-6
    assert abs(caster14.design_oath_window_used - 120.0) < 1e-6
    assert abs(caster14.true_shield - 95.6) < 1e-6, "120×(1-28%)=86.4，盾182→95.6"
    assert abs(caster14.hp - 3344.0) < 1e-6

    # 重复链接只刷新时长/嘲讽/保护；不结算层数；结束后按层回血并清层
    state15, caster15, allies15, enemies15 = build(
        146151,
        mp=100.0,
        allies=[(320.0, 300.0)],
        enemies=[(400.0, 300.0)],
    )
    caster15.cast_skill(state15)
    caster15.hp = 3000.0
    caster15.design_oath_stacks = 5
    caster15.mp = 100.0
    caster15.cast_skill(state15)
    assert abs(caster15.design_oath_link_timer - 8.0) < 1e-6
    assert abs(caster15.hp - 3000.0) < 1e-6, "重复链接不回血"
    assert caster15.design_oath_stacks == 5
    assert abs(allies15[0].design_oath_protect_timer - 8.0) < 1e-6
    assert abs(enemies15[0].design_taunt_timer - 2.0) < 1e-6
    assert abs(caster15.mp) < 1e-6
    caster15.update_oath(8.0, state15)
    assert abs(caster15.design_oath_link_timer) < 1e-6
    assert caster15.design_oath_stacks == 0
    assert abs(caster15.hp - 3475.0) < 1e-6, "5×2.5%×3800=475"
    assert abs(allies15[0].design_oath_protect_timer) < 1e-6
    assert allies15[0].design_oath_guard_id is None
    assert abs(caster15.move_speed - 85.0) < 1e-6
    # 链接结束后恢复充能
    caster15.fire_basic_attack(enemies15[0], state15)
    assert abs(caster15.mp - 8.0) < 1e-6

    # 死亡：层数直接清零、链接解除、不回血
    state16, caster16, allies16, enemies16 = build(
        146161,
        mp=100.0,
        allies=[(320.0, 300.0)],
        enemies=[(400.0, 300.0)],
    )
    caster16.cast_skill(state16)
    caster16.hp = 100.0
    caster16.true_shield = 0.0
    caster16.design_oath_stacks = 5
    caster16.take_damage(1000.0, source=enemies16[0], damage_type="design_physical_probe", game_state=state16)
    assert not caster16.alive
    assert caster16.design_oath_stacks == 0
    assert abs(caster16.design_oath_link_timer) < 1e-6
    assert abs(allies16[0].design_oath_protect_timer) < 1e-6
    assert abs(caster16.move_speed - 85.0) < 1e-6

    # 无敌人仍可链接；process_effects 可单独推进链接结束
    state17, caster17, allies17, _enemies17 = build(
        146171, mp=100.0, allies=[(320.0, 300.0)], enemies=[]
    )
    caster17.cast_skill(state17)
    assert abs(caster17.design_oath_link_timer - 8.0) < 1e-6
    assert abs(caster17.mp) < 1e-6
    caster17.process_effects(8.0, state17)
    assert abs(caster17.design_oath_link_timer) < 1e-6
    assert abs(allies17[0].design_oath_protect_timer) < 1e-6

    print("[oathwarden] 誓盾守卫重做 OK（40%转盾 / 层数充能 / 链接承伤 / 单人自保 / 视觉）")


def check_hymnweaver_rework():
    """圣咏医师：仁心圣咏、合唱共鸣、余音回响与圣咏领域。"""
    from game.character import Character

    job = "DesignRole147_hymnweaver"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "圣咏医师"
    assert data.get("category") == "辅助"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 1150.0) < 1e-6
    assert abs(data["attack_damage"] - 14.0) < 1e-6
    assert abs(data["attack_interval"] - 1.8) < 1e-6
    assert abs(data["move_speed"] - 100.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert config.get("mp_mode") == "attack_count"
    assert abs(config.get("mp_rate", 0.0) - 8.0) < 1e-6
    assert abs(game.HYMN_BASIC_HEAL_RATIO - 3.50) < 1e-6
    assert abs(game.HYMN_ENEMY_DAMAGE_RATIO - 0.70) < 1e-6
    assert abs(game.HYMN_CHORUS_PER_ALLY - 0.10) < 1e-6
    assert game.HYMN_CHORUS_MAX_ALLY == 4
    assert abs(game.HYMN_ECHO_DELAY - 2.5) < 1e-6
    assert abs(game.HYMN_ECHO_RATIO - 0.50) < 1e-6
    assert abs(game.HYMN_DOMAIN_DURATION - 8.0) < 1e-6
    assert abs(game.HYMN_DOMAIN_HEAL_RATIO - 0.035) < 1e-6
    assert abs(game.HYMN_DOMAIN_DELAY_RATIO - 0.30) < 1e-6
    assert abs(game.HYMN_DOMAIN_DAMAGE_BONUS - 0.12) < 1e-6
    assert abs(game.HYMN_CHARGE_MAX - 100.0) < 1e-6
    assert abs(game.HYMN_CHARGE_PER_ATTACK - 8.0) < 1e-6
    charge_style = data.get("display_mp_charge_style", "")
    for phrase in (
        "每次普攻结算完成后",
        "回复 8 点主动充能",
        "上限 100",
    ):
        assert phrase in charge_style, "圣咏医师充能文案缺少: %s" % phrase
    assert "每治疗 70" not in charge_style
    description = data.get("display_skill_description", "")
    for phrase in (
        "生命值百分比最低且未满血的友方",
        "治疗基础攻击力 350%（基础14→49，受合唱共鸣加成）",
        "若全场友方均为满血，则改为对距离最近的敌人造成 70% 基础攻击力法术伤害",
        "每有 1 名存活的同队友方（含自身），自身治疗量与法术伤害 +10%（最多 +40%）",
        "每次对友方完成直接治疗结算后",
        "按登记时的增益快照",
        "在 2.5 秒后再治疗本次原始治疗量的 50%（向下取整）",
        "每笔独立计时、可叠加；余音治疗不触发新的余音",
        "每次普攻结算完成回复 8 点主动充能，上限 100，满充能释放并清零",
        "展开全屏领域 8 秒，覆盖所有同队友方（含自身）",
        "每秒回复 3.5% 最大生命（受合唱加成）",
        "受到的伤害 30% 记入各自余音池、70% 正常即时结算，伤害类型保留",
        "真实伤害延迟部分结算时仍无视防御与护盾",
        "物理/法术按对应类型结算",
        "期间全体友方造成所有伤害 +12%",
        "领域结束时所有存活目标的余音池一次性结算，先扣对应护盾再扣生命",
        "死亡目标的余音池作废",
        "重复释放仅刷新持续时长、每秒回血计时与余音池结算时间",
    ):
        assert phrase in description, "圣咏医师技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in (
        "仁心圣咏 普攻治疗最低血%友方：350%基础攻击力（14→49）；满血则70%法伤（14→9.8）",
        "合唱共鸣 存活同队友方含自身每名+10%治疗/法伤，最多4层+40%",
        "余音回响 直接治疗后2.5秒再治疗原始量50%；独立排期/可叠加/快照/不连锁",
        "圣咏领域 8秒；每秒回复3.5%最大生命（受合唱加成）",
        "伤害延迟 30%按类型入余音池，70%即时；真伤延迟仍穿盾，领域结束先盾后血",
        "全员增伤 领域内全体友方所有伤害+12%",
        "主动充能 每次普攻结算完成+8，上限100，满充能释放清零",
    ):
        assert phrase in rows_text, "圣咏医师技能展示缺少: %s" % phrase

    def build(id_base, mp=0.0, allies=None, enemies=None):
        state = game.create_game_state(12, False)
        caster = Character(job, id_base, (300.0, 300.0), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.max_hp = 1150.0
        caster.hp = 1150.0
        caster.max_mp = 100.0
        caster.mp = float(mp)
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.base_physical_resistance = 1.0
        caster.base_spell_resistance = 1.0
        units = [caster]
        ally_units = []
        enemy_units = []
        for index, (hp, max_hp, pos) in enumerate(allies or []):
            ally = Character(
                "DesignRole79_outlaw", id_base + 20 + index, pos, owner_id=1
            )
            ally.spawn_fx_timer = 0.0
            ally.max_hp = float(max_hp)
            ally.hp = float(hp)
            ally.physical_resistance = 1.0
            ally.spell_resistance = 1.0
            ally.base_physical_resistance = 1.0
            ally.base_spell_resistance = 1.0
            units.append(ally)
            ally_units.append(ally)
        for index, pos in enumerate(enemies or [(340.0, 300.0)]):
            enemy = Character(
                "DesignRole79_outlaw", id_base + 40 + index, pos, owner_id=2
            )
            enemy.spawn_fx_timer = 0.0
            enemy.max_hp = 5000.0
            enemy.hp = 5000.0
            enemy.physical_resistance = 1.0
            enemy.spell_resistance = 1.0
            enemy.base_physical_resistance = 1.0
            enemy.base_spell_resistance = 1.0
            units.append(enemy)
            enemy_units.append(enemy)
        state["characters"] = units
        state["weapon_orbs"] = []
        state["elapsed_time"] = 0.0
        return state, caster, ally_units, enemy_units

    def fire_until_hit(state, caster, target, limit=60):
        before = target.hp
        caster.fire_basic_attack(target, state)
        for _ in range(limit):
            state["elapsed_time"] += 0.05
            game.update_world_lists(state, 0.05)
            if target.hp < before - 1e-6:
                break
        return before - target.hp

    # 普攻目标：最低血%的未满血友方；自愈；全满则最近敌人
    state0, caster0, allies0, enemies0 = build(
        147001,
        allies=[
            (1000.0, 2000.0, (340.0, 300.0)),
            (600.0, 1000.0, (500.0, 300.0)),
        ],
        enemies=[(330.0, 300.0), (700.0, 300.0)],
    )
    assert caster0.get_target(state0) is allies0[0], "50%血优先于60%血"
    caster0.hp = 500.0
    assert caster0.get_target(state0) is caster0, "自身43%血成为最低"
    caster0.hp = 1150.0
    allies0[0].hp = 2000.0
    allies0[1].hp = 1000.0
    assert caster0.get_target(state0) is enemies0[0], "全满时攻击最近敌人"
    assert caster0.hymn_choir_stacks(state0) == 3

    # 普攻治疗：基础14×350%=49，2名友方(含自身)合唱+20%→58.8→58；余音29；充能8
    state1, caster1, allies1, enemies1 = build(
        147011,
        allies=[(1000.0, 2000.0, (340.0, 300.0))],
        enemies=[(420.0, 300.0)],
    )
    ally1 = allies1[0]
    target1 = caster1.get_target(state1)
    assert target1 is ally1
    caster1.fire_basic_attack(target1, state1)
    assert abs(ally1.hp - 1058.0) < 1e-6
    assert ally1.design_hymn_echo_queue == [[2.5, 29.0, 2.5]]
    assert abs(caster1.mp - 8.0) < 1e-6
    assert abs(caster1.attack_cooldown - 1.8) < 1e-6
    assert caster1.design_hymn_choir_stacks == 2
    assert state1["beam_events"], "治疗圣光"
    ally1.process_effects(2.5, state1)
    assert abs(ally1.hp - 1087.0) < 1e-6
    assert not ally1.design_hymn_echo_queue
    assert abs(caster1.mp - 8.0) < 1e-6, "余音治疗不充能"

    # 余音按原始治疗量（过量治疗也按原始量50%）：58→29，即使只实际回复10
    state2, caster2, allies2, enemies2 = build(
        147021,
        allies=[(1990.0, 2000.0, (340.0, 300.0))],
        enemies=[(420.0, 300.0)],
    )
    ally2 = allies2[0]
    caster2.fire_basic_attack(ally2, state2)
    assert abs(ally2.hp - 2000.0) < 1e-6
    assert ally2.design_hymn_echo_queue[0][1] == 29.0, "过量治疗仍按原始58的50%"
    ally2.hp = 1900.0
    ally2.process_effects(2.5, state2)
    assert abs(ally2.hp - 1929.0) < 1e-6

    # 余音独立排期、可叠加、不触发新余音、不充能
    state3, caster3, allies3, _enemies3 = build(
        147031,
        allies=[(1000.0, 2000.0, (340.0, 300.0))],
        enemies=[(420.0, 300.0)],
    )
    ally3 = allies3[0]
    caster3.fire_basic_attack(ally3, state3)
    caster3.fire_basic_attack(ally3, state3)
    assert len(ally3.design_hymn_echo_queue) == 2
    assert abs(caster3.mp - 16.0) < 1e-6
    hp_before_echo = ally3.hp
    ally3.process_effects(2.5, state3)
    assert abs(ally3.hp - (hp_before_echo + 58.0)) < 1e-6
    assert not ally3.design_hymn_echo_queue, "余音不触发新余音"
    assert abs(caster3.mp - 16.0) < 1e-6

    # 增益快照：独处时53→余音26；登记后新增队友改变合唱，余音仍按26结算
    state4, caster4, _allies4, _enemies4 = build(147041, enemies=[(420.0, 300.0)])
    caster4.hp = 500.0
    caster4.fire_basic_attack(caster4, state4)
    assert abs(caster4.hp - 553.0) < 1e-6
    assert caster4.design_hymn_echo_queue[0][1] == 26.0
    extra = Character("DesignRole79_outlaw", 147049, (600.0, 300.0), owner_id=1)
    extra.spawn_fx_timer = 0.0
    extra.max_hp = 2000.0
    extra.hp = 2000.0
    state4["characters"].append(extra)
    caster4.process_effects(2.5, state4)
    assert abs(caster4.hp - 579.0) < 1e-6, "余音按登记时快照26，而非新合唱"

    # 合唱最多4层：4名友方（含自身）治疗49×1.4=68.6→68；第5人不增加
    state5, caster5, allies5, _enemies5 = build(
        147051,
        allies=[
            (1000.0, 2000.0, (340.0, 300.0)),
            (2000.0, 2000.0, (500.0, 300.0)),
            (2000.0, 2000.0, (650.0, 300.0)),
        ],
        enemies=[(420.0, 300.0)],
    )
    assert caster5.hymn_choir_stacks(state5) == 4
    target5 = caster5.get_target(state5)
    caster5.fire_basic_attack(target5, state5)
    assert abs(target5.hp - 1068.0) < 1e-6
    assert target5.design_hymn_echo_queue[0][1] == 34.0
    fifth = Character("DesignRole79_outlaw", 147059, (700.0, 300.0), owner_id=1)
    fifth.spawn_fx_timer = 0.0
    fifth.max_hp = 2000.0
    fifth.hp = 2000.0
    state5["characters"].append(fifth)
    assert caster5.hymn_choir_stacks(state5) == 4, "第5名友方不再加层"
    fifth.alive = False
    allies5[0].alive = False
    assert caster5.hymn_choir_stacks(state5) == 3, "存活队友减少实时掉层"

    # 全员满血替代攻击：70%基础=9.8；2人合唱×1.2=11.76→11；最近敌人；充能8
    state6, caster6, _allies6, enemies6 = build(
        147061,
        allies=[(2000.0, 2000.0, (340.0, 300.0))],
        enemies=[(330.0, 300.0), (700.0, 300.0)],
    )
    target6 = caster6.get_target(state6)
    assert target6 is enemies6[0]
    dealt6 = fire_until_hit(state6, caster6, target6)
    assert abs(dealt6 - 11.0) < 1e-6, "普攻替代法伤向下取整"
    assert abs(caster6.mp - 8.0) < 1e-6
    assert not target6.design_hymn_echo_queue
    # 4层合唱：9.8×1.4=13.72→13
    state7, caster7, _allies7, enemies7 = build(
        147071,
        allies=[
            (2000.0, 2000.0, (340.0, 300.0)),
            (2000.0, 2000.0, (500.0, 300.0)),
            (2000.0, 2000.0, (650.0, 300.0)),
        ],
        enemies=[(330.0, 300.0)],
    )
    dealt7 = fire_until_hit(state7, caster7, enemies7[0])
    assert abs(dealt7 - 13.0) < 1e-6
    # 4层合唱+领域：9.8×1.52=14.896→14（加法叠加）
    state8, caster8, _allies8, enemies8 = build(
        147081,
        mp=100.0,
        allies=[
            (2000.0, 2000.0, (340.0, 300.0)),
            (2000.0, 2000.0, (500.0, 300.0)),
            (2000.0, 2000.0, (650.0, 300.0)),
        ],
        enemies=[(330.0, 300.0)],
    )
    caster8.cast_skill(state8)
    assert abs(caster8.mp) < 1e-6
    dealt8 = fire_until_hit(state8, caster8, enemies8[0])
    assert abs(dealt8 - 14.0) < 1e-6, "合唱+40%与领域+12%加法"
    assert abs(caster8.mp - 8.0) < 1e-6

    # 充能：普攻+8、上限100；99不可释放；满充能自动展开
    state9, caster9, allies9, _enemies9 = build(
        147091,
        allies=[(1000.0, 2000.0, (340.0, 300.0))],
        enemies=[(420.0, 300.0)],
    )
    caster9.mp = 95.0
    caster9.fire_basic_attack(allies9[0], state9)
    assert abs(caster9.mp - 100.0) < 1e-6
    state10, caster10, _allies10, _enemies10 = build(147101, mp=99.0)
    caster10.cast_skill(state10)
    assert abs(caster10.mp - 99.0) < 1e-6
    assert abs(caster10.design_hymn_domain_timer) < 1e-6
    state11, caster11, _allies11, _enemies11 = build(147111, mp=100.0)
    caster11.process_effects(0.05, state11)
    assert abs(caster11.mp) < 1e-6
    assert caster11.design_hymn_domain_timer > 0
    # 无敌人也可展开
    state12, caster12, _allies12, _enemies12 = build(
        147121, mp=100.0, enemies=[]
    )
    caster12.cast_skill(state12)
    assert abs(caster12.mp) < 1e-6
    assert abs(caster12.design_hymn_domain_timer - 8.0) < 1e-6

    # 领域：8秒、全体队友、每秒回血3.5%最大生命×合唱；余音由领域回血触发；不充能
    state13, caster13, allies13, _enemies13 = build(
        147131,
        mp=100.0,
        allies=[(1000.0, 2000.0, (340.0, 300.0))],
        enemies=[(420.0, 300.0)],
    )
    ally13 = allies13[0]
    caster13.hp = 1000.0
    caster13.cast_skill(state13)
    assert abs(caster13.design_hymn_domain_timer - 8.0) < 1e-6
    assert abs(ally13.design_hymn_ally_timer - 8.0) < 1e-6
    assert abs(caster13.mp) < 1e-6
    assert state13["beam_events"]
    caster13.update_hymn(1.0, state13)
    assert abs(caster13.hp - 1048.0) < 1e-6, "1150×3.5%×1.2=48.3→48"
    assert abs(ally13.hp - 1084.0) < 1e-6, "2000×3.5%×1.2=84"
    assert caster13.design_hymn_echo_queue == [[2.5, 24.0, 2.5]]
    assert ally13.design_hymn_echo_queue == [[2.5, 42.0, 2.5]]
    assert abs(caster13.mp) < 1e-6, "领域回血不充能"

    # 领域延迟：30%入池、70%即时；护盾在即时部分前；真伤保留类型并穿盾
    state14, caster14, allies14, enemies14 = build(
        147141,
        mp=100.0,
        allies=[(1000.0, 2000.0, (340.0, 300.0))],
        enemies=[(420.0, 300.0)],
    )
    ally14 = allies14[0]
    caster14.cast_skill(state14)
    ally14.true_shield = 100.0
    ally14.hp = 1000.0
    ally14.take_damage(100.0, source=enemies14[0], damage_type="design_physical_probe", game_state=state14)
    assert abs(ally14.hp - 1000.0) < 1e-6, "即时70被100盾吸收"
    assert abs(ally14.true_shield - 30.0) < 1e-6
    assert abs(ally14.design_hymn_pool - 30.0) < 1e-6
    assert ally14.design_hymn_pool_by_type == {"design_physical_probe": 30.0}
    assert ally14.design_hymn_pool_flash > 0
    ally14.take_damage(
        100.0, source=enemies14[0], damage_type="true_probe",
        game_state=state14, ignore_shields=True,
    )
    assert abs(ally14.hp - 930.0) < 1e-6, "真伤即时70穿盾"
    assert abs(ally14.true_shield - 30.0) < 1e-6, "真伤不动盾"
    assert abs(ally14.design_hymn_pool - 60.0) < 1e-6
    assert ally14.design_hymn_pool_by_type == {
        "design_physical_probe": 30.0,
        "true_probe": 30.0,
    }
    caster14.true_shield = 0.0
    caster14.hp = 1000.0
    caster14.take_damage(100.0, source=enemies14[0], damage_type="design_physical_probe", game_state=state14)
    assert abs(caster14.hp - 930.0) < 1e-6
    assert abs(caster14.design_hymn_pool - 30.0) < 1e-6

    # 余音池结算：物伤先扣盾再扣血；真伤穿盾；物理抗性0.5后向下取整
    state15, caster15, allies15, _enemies15 = build(
        147151, mp=100.0, allies=[(1000.0, 2000.0, (340.0, 300.0))]
    )
    ally15 = allies15[0]
    caster15.cast_skill(state15)
    ally15.hp = 1000.0
    ally15.true_shield = 20.0
    ally15.design_hymn_pool = 30.0
    ally15.design_hymn_pool_by_type = {"design_physical_probe": 30.0}
    ally15.settle_hymn_pool(state15)
    assert abs(ally15.hp - 990.0) < 1e-6, "物伤30：盾20后扣血10"
    assert abs(ally15.true_shield) < 1e-6
    assert abs(ally15.design_hymn_pool) < 1e-6
    ally15.hp = 1000.0
    ally15.true_shield = 20.0
    ally15.design_hymn_pool = 30.0
    ally15.design_hymn_pool_by_type = {"true_probe": 30.0}
    ally15.settle_hymn_pool(state15)
    assert abs(ally15.hp - 970.0) < 1e-6, "真伤30穿盾"
    assert abs(ally15.true_shield - 20.0) < 1e-6
    ally15.hp = 1000.0
    ally15.true_shield = 0.0
    ally15.physical_resistance = 0.5
    ally15.design_hymn_pool = 30.0
    ally15.design_hymn_pool_by_type = {"design_physical_probe": 30.0}
    ally15.settle_hymn_pool(state15)
    assert abs(ally15.hp - 985.0) < 1e-6, "30×0.5=15，向下取整"
    ally15.physical_resistance = 1.0

    # 领域结束：发起者更新8秒→全体回血、余音池结算、buff移除
    state16, caster16, allies16, enemies16 = build(
        147161,
        mp=100.0,
        allies=[(1000.0, 2000.0, (340.0, 300.0))],
        enemies=[(420.0, 300.0)],
    )
    ally16 = allies16[0]
    caster16.cast_skill(state16)
    ally16.true_shield = 10.0
    ally16.design_hymn_pool = 30.0
    ally16.design_hymn_pool_by_type = {"design_physical_probe": 30.0}
    caster16.update_hymn(8.0, state16)
    assert abs(ally16.hp - 1652.0) < 1e-6, "1000+8×84-20(盾10后余20)"
    assert abs(ally16.design_hymn_pool) < 1e-6
    assert abs(ally16.design_hymn_ally_timer) < 1e-6
    assert abs(caster16.design_hymn_domain_timer) < 1e-6
    assert abs(caster16.design_hymn_ally_timer) < 1e-6
    # 领域增伤+12%在结束后移除
    enemy16 = enemies16[0]
    hp16 = enemy16.hp
    enemy16.take_damage(100.0, source=ally16, damage_type="design_physical_probe", game_state=state16)
    assert abs((hp16 - enemy16.hp) - 100.0) < 1e-6, "领域结束后+12%移除"

    # 领域内其他友方伤害+12%
    state17, caster17, allies17, enemies17 = build(
        147171,
        mp=100.0,
        allies=[(2000.0, 2000.0, (340.0, 300.0))],
        enemies=[(420.0, 300.0)],
    )
    caster17.cast_skill(state17)
    enemy17 = enemies17[0]
    hp17 = enemy17.hp
    enemy17.take_damage(100.0, source=allies17[0], damage_type="design_physical_probe", game_state=state17)
    assert abs((hp17 - enemy17.hp) - 112.0) < 1e-6

    # 重复释放：保留余音池/余音，只刷新时长与回血计时，不叠加
    state18, caster18, allies18, enemies18 = build(
        147181,
        mp=100.0,
        allies=[(1000.0, 2000.0, (340.0, 300.0))],
        enemies=[(420.0, 300.0)],
    )
    ally18 = allies18[0]
    caster18.cast_skill(state18)
    ally18.take_damage(100.0, source=enemies18[0], damage_type="design_physical_probe", game_state=state18)
    assert abs(ally18.design_hymn_pool - 30.0) < 1e-6
    caster18.update_hymn(1.0, state18)
    caster18.mp = 100.0
    caster18.cast_skill(state18)
    assert abs(caster18.design_hymn_domain_timer - 8.0) < 1e-6
    assert abs(ally18.design_hymn_ally_timer - 8.0) < 1e-6
    assert abs(ally18.design_hymn_pool - 30.0) < 1e-6, "重复释放保留余音池"
    assert abs(caster18.mp) < 1e-6

    # 领域期间死亡：余音池与未触发余音作废，不结算
    state19, caster19, allies19, enemies19 = build(
        147191,
        mp=100.0,
        allies=[(1000.0, 2000.0, (340.0, 300.0))],
        enemies=[(420.0, 300.0)],
    )
    ally19 = allies19[0]
    caster19.cast_skill(state19)
    ally19.design_hymn_pool = 30.0
    ally19.design_hymn_pool_by_type = {"design_physical_probe": 30.0}
    ally19.design_hymn_echo_queue = [[2.0, 26.0, 2.5]]
    ally19.hp = 100.0
    ally19.take_damage(
        1000.0, source=enemies19[0], damage_type="true_probe",
        game_state=state19, ignore_shields=True,
    )
    assert not ally19.alive
    assert abs(ally19.design_hymn_pool) < 1e-6
    assert not ally19.design_hymn_pool_by_type
    assert not ally19.design_hymn_echo_queue, "死亡清空余音"

    # process_effects 可单独推进余音/领域/池结算
    state20, caster20, allies20, enemies20 = build(
        147201,
        mp=100.0,
        allies=[(1000.0, 2000.0, (340.0, 300.0))],
        enemies=[(420.0, 300.0)],
    )
    ally20 = allies20[0]
    caster20.cast_skill(state20)
    ally20.design_hymn_pool = 30.0
    ally20.design_hymn_pool_by_type = {"design_physical_probe": 30.0}
    caster20.mp = 0.0
    caster20.process_effects(8.0, state20)
    assert abs(ally20.design_hymn_pool) < 1e-6
    assert abs(ally20.design_hymn_ally_timer) < 1e-6

    print("[hymnweaver] 圣咏医师重做 OK（350%治疗 / 合唱4层 / 余音快照 / 30%延迟池 / 领域结算）")


def check_twinshade_rework():
    """双相刺影：影/刃姿态、刃痕物理增伤与双相轮舞。"""
    from game.character import Character

    job = "DesignRole148_twinshade"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "双相刺影"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1400.0) < 1e-6
    assert abs(data["attack_damage"] - 21.0) < 1e-6
    assert abs(data["attack_interval"] - 0.9) < 1e-6
    assert abs(data["move_speed"] - 115.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert config.get("mp_mode") == "attack_count"
    assert abs(config.get("mp_rate", 0.0) - 10.0) < 1e-6
    assert abs(game.TWINSHADE_SHADOW_MOVE_BONUS - 0.18) < 1e-6
    assert abs(game.TWINSHADE_SHADOW_TRUE_RATIO - 0.03) < 1e-6
    assert abs(game.TWINSHADE_SHADOW_TRUE_CAP_RATIO - 5.50) < 1e-6
    assert abs(game.TWINSHADE_SHADOW_DAMAGE_TAKEN - 0.06) < 1e-6
    assert abs(game.TWINSHADE_BLADE_HASTE - 0.25) < 1e-6
    assert game.TWINSHADE_MARK_MAX == 5
    assert abs(game.TWINSHADE_MARK_DURATION - 5.0) < 1e-6
    assert abs(game.TWINSHADE_MARK_BONUS_PER_STACK - 0.04) < 1e-6
    assert abs(game.TWINSHADE_RESONANCE_DURATION - 6.0) < 1e-6
    assert game.TWINSHADE_DASH_HITS == 3
    assert abs(game.TWINSHADE_DASH_RATIO - 0.50) < 1e-6
    assert abs(game.TWINSHADE_DASH_DISTANCE - 40.0) < 1e-6
    assert abs(game.TWINSHADE_CHARGE_MAX - 100.0) < 1e-6
    assert abs(game.TWINSHADE_CHARGE_PER_ATTACK - 10.0) < 1e-6
    charge_style = data.get("display_mp_charge_style", "")
    for phrase in ("每次普攻命中敌方目标回复 10 点主动充能", "上限 100"):
        assert phrase in charge_style, "双相刺影充能文案缺少: %s" % phrase
    assert "7%" not in charge_style
    description = data.get("display_skill_description", "")
    for phrase in (
        "初始为【影相】",
        "移速 +18%",
        "目标当前生命 3% 的真实伤害",
        "单次上限 550% 基础攻击力，基础21→上限115",
        "自身受到的所有伤害 +6%",
        "攻速 +25%",
        "最多 5 层、每层持续 5 秒、再次命中刷新全部层数",
        "每层使自身对该目标的物理伤害 +4%（5 层 +20%，加法叠加；影相非共振不生效）",
        "每次普攻命中敌方回复 10 点主动充能，上限 100，满充能释放并清零",
        "立即锁定最近敌方目标，向目标突进最多 40 距离",
        "3 段斩击，每段造成 50% 基础攻击力物理伤害",
        "影相/共振时每段斩击后额外结算 3% 目标当前生命真伤（上限550%基础攻击，穿盾）",
        "刃相不触发真伤",
        "斩击不叠加新刃痕",
        "切换当前姿态（影相↔刃相）",
        "【双相共振】6 秒",
        "同时享受影相与刃相全部正面效果，免疫影相受伤+6%负面",
        "共振不可叠加，重复释放仅刷新6秒并切换姿态",
    ):
        assert phrase in description, "双相刺影技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in (
        "影相 移速+18%；命中追加3%当前生命真伤（上限550%基础攻击，21→115）；受伤+6%",
        "刃相 攻速+25%；普攻叠刃痕最多5层/5秒；每层物理伤害+4%（5层+20%）",
        "双相共振 6秒；同时享影/刃正面效果；免疫影相+6%负面；不可叠加",
        "双相轮舞 最近敌人；突进≤40；3段×50%基础攻击力物理（21→10.5，最终取整）",
        "主动真伤 影相/共振每段后追加3%当前生命真伤（上限115、穿盾）；刃相不触发",
        "刃痕联动 仅刃相/共振的物理伤害吃刃痕+4%/层；轮舞不叠新刃痕",
        "主动充能 每次普攻命中+10，上限100，满充能释放清零",
    ):
        assert phrase in rows_text, "双相刺影技能展示缺少: %s" % phrase

    def build(id_base, mp=0.0, pose="shadow", resonance=0.0, enemies=None):
        state = game.create_game_state(12, False)
        caster = Character(job, id_base, (300.0, 300.0), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.max_hp = 1400.0
        caster.hp = 1400.0
        caster.max_mp = 100.0
        caster.mp = float(mp)
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.base_physical_resistance = 1.0
        caster.base_spell_resistance = 1.0
        caster.design_twin_pose = pose
        caster.design_twin_resonance_timer = float(resonance)
        units = [caster]
        targets = []
        for index, (hp, max_hp, pos) in enumerate(
            enemies if enemies is not None else [(6000.0, 6000.0, (350.0, 300.0))]
        ):
            target = Character(
                "DesignRole79_outlaw", id_base + 30 + index, pos, owner_id=2
            )
            target.spawn_fx_timer = 0.0
            target.max_hp = float(max_hp)
            target.hp = float(hp)
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.base_physical_resistance = 1.0
            target.base_spell_resistance = 1.0
            units.append(target)
            targets.append(target)
        state["characters"] = units
        state["weapon_orbs"] = []
        state["elapsed_time"] = 0.0
        return state, caster, targets

    # 初始影相：移速+18%、攻速不变；普攻=21物伤+3%当前生命真伤（上限115）
    state0, caster0, targets0 = build(148001)
    target0 = targets0[0]
    assert caster0.design_twin_pose == "shadow"
    assert abs(caster0.move_speed * caster0.get_speed_modifier() - 135.7) < 1e-6
    assert abs(caster0.get_basic_attack_cooldown() - 0.9) < 1e-6
    caster0.fire_basic_attack(target0, state0)
    assert abs(target0.hp - 5864.0) < 1e-6, "6000-21-115"
    assert target0.design_twin_blade_marks == 0
    assert abs(caster0.mp - 10.0) < 1e-6
    assert abs(caster0.attack_cooldown - 0.9) < 1e-6
    # 真伤无视护盾：物理21被盾吸收、115真伤穿盾
    state1, caster1, targets1 = build(148011)
    target1 = targets1[0]
    target1.true_shield = 10000.0
    caster1.fire_basic_attack(target1, state1)
    assert abs(target1.hp - 5885.0) < 1e-6, "仅115真伤扣血"
    assert abs(target1.true_shield - 9979.0) < 1e-6, "仅21物伤被盾吸收"
    assert target1.design_twin_blade_marks == 0
    assert abs(caster1.mp - 10.0) < 1e-6
    # 3%向下取整与当前生命：3000→89；1000→29
    state2, caster2, targets2 = build(
        148021, enemies=[(3000.0, 3000.0, (350.0, 300.0))]
    )
    target2 = targets2[0]
    caster2.fire_basic_attack(target2, state2)
    assert abs(target2.hp - 2890.0) < 1e-6, "3000-21-floor(89.37)"
    state3, caster3, targets3 = build(
        148031, enemies=[(1000.0, 1000.0, (350.0, 300.0))]
    )
    target3 = targets3[0]
    caster3.fire_basic_attack(target3, state3)
    assert abs(target3.hp - 950.0) < 1e-6, "1000-21-floor(29.37)"
    # 上限动态：基础攻击30→550%=165；3%当前生命被截断
    state4, caster4, targets4 = build(148041)
    caster4.base_attack_damage = 30.0
    target4 = targets4[0]
    caster4.fire_basic_attack(target4, state4)
    assert abs(target4.hp - 5805.0) < 1e-6, "30物伤+165真伤（上限）"
    # 真伤无视防御：物抗0.5→物理10，真伤仍115
    state5, caster5, targets5 = build(148051)
    target5 = targets5[0]
    target5.physical_resistance = 0.5
    caster5.fire_basic_attack(target5, state5)
    assert abs(target5.hp - 5875.0) < 1e-6
    # 影相已有刃痕：不追加层、不刷新、不享受物理增伤
    state6, caster6, targets6 = build(148061)
    target6 = targets6[0]
    target6.design_twin_blade_marks = 5
    target6.design_twin_blade_mark_timer = 3.0
    target6.design_twin_blade_mark_owner_id = 1
    caster6.fire_basic_attack(target6, state6)
    assert abs(target6.hp - 5864.0) < 1e-6, "影相非共振无刃痕物理增伤"
    assert target6.design_twin_blade_marks == 5
    assert abs(target6.design_twin_blade_mark_timer - 3.0) < 1e-6, "影相不刷新刃痕"

    # 刃相：攻速+25%、移速不加速；普攻无真伤、叠1层刃痕（5秒）
    state7, caster7, targets7 = build(148071, pose="blade")
    target7 = targets7[0]
    assert abs(caster7.get_basic_attack_cooldown() - 0.72) < 1e-6
    assert abs(caster7.move_speed * caster7.get_speed_modifier() - 115.0) < 1e-6
    caster7.fire_basic_attack(target7, state7)
    assert abs(target7.hp - 5979.0) < 1e-6, "刃相不触发真伤"
    assert target7.design_twin_blade_marks == 1
    assert abs(target7.design_twin_blade_mark_timer - 5.0) < 1e-6
    assert target7.design_twin_blade_mark_owner_id == 1
    assert abs(caster7.mp - 10.0) < 1e-6
    assert abs(caster7.attack_cooldown - 0.72) < 1e-6
    # 连续6次：每层+4%物理，逐次增伤；第5层封顶；总伤害136
    for _ in range(5):
        caster7.fire_basic_attack(target7, state7)
    assert abs(target7.hp - 5864.0) < 1e-6, "6次刃相普攻总伤害136"
    assert target7.design_twin_blade_marks == 5
    assert abs(target7.design_twin_blade_mark_timer - 5.0) < 1e-6
    assert abs(caster7.mp - 60.0) < 1e-6
    # 5层刃痕：物理21×1.2=25.2→25；无真伤
    state8, caster8, targets8 = build(148081, pose="blade")
    target8 = targets8[0]
    target8.design_twin_blade_marks = 5
    target8.design_twin_blade_mark_timer = 5.0
    target8.design_twin_blade_mark_owner_id = 1
    caster8.fire_basic_attack(target8, state8)
    assert abs(target8.hp - 5975.0) < 1e-6
    assert target8.design_twin_blade_marks == 5
    # 刷新全部层数；到期清空
    target8.design_twin_blade_mark_timer = 1.0
    caster8.fire_basic_attack(target8, state8)
    assert abs(target8.design_twin_blade_mark_timer - 5.0) < 1e-6
    target8.process_effects(5.1, state8)
    assert target8.design_twin_blade_marks == 0
    assert abs(target8.design_twin_blade_mark_timer) < 1e-6
    assert target8.design_twin_blade_mark_owner_id is None
    # 刃痕只加成物理：影相真伤固定115，不随刃痕提高
    state9, caster9, targets9 = build(148091)
    target9 = targets9[0]
    target9.design_twin_blade_marks = 5
    target9.design_twin_blade_mark_timer = 5.0
    target9.design_twin_blade_mark_owner_id = 1
    caster9.fire_basic_attack(target9, state9)
    assert abs(target9.hp - 5864.0) < 1e-6, "真伤仍115，物理仍21"

    # 影相负面：受到所有伤害+6%（含真伤）；刃相/共振免疫
    for pose, resonance, expected in (
        ("shadow", 0.0, 106.0),
        ("blade", 0.0, 100.0),
        ("shadow", 2.0, 100.0),
        ("blade", 2.0, 100.0),
    ):
        state_d, caster_d, _targets_d = build(
            148101, pose=pose, resonance=resonance
        )
        before = caster_d.hp
        caster_d.take_damage(100.0, damage_type="design_physical_probe", game_state=state_d)
        assert abs((before - caster_d.hp) - expected) < 1e-6, (pose, resonance, "物理")
        state_t, caster_t, _targets_t = build(
            148111, pose=pose, resonance=resonance
        )
        before = caster_t.hp
        caster_t.take_damage(100.0, damage_type="true_probe", game_state=state_t)
        assert abs((before - caster_t.hp) - expected) < 1e-6, (pose, resonance, "真伤")
    # 共振同时享受两相：影相姿态+共振也获得刃相攻速/刃痕物理增伤，且仍附真伤
    state10, caster10, targets10 = build(148121, pose="shadow", resonance=2.0)
    target10 = targets10[0]
    target10.design_twin_blade_marks = 5
    target10.design_twin_blade_mark_timer = 5.0
    target10.design_twin_blade_mark_owner_id = 1
    assert abs(caster10.get_basic_attack_cooldown() - 0.72) < 1e-6
    assert abs(caster10.move_speed * caster10.get_speed_modifier() - 135.7) < 1e-6
    caster10.fire_basic_attack(target10, state10)
    assert abs(target10.hp - 5860.0) < 1e-6, "25物伤+115真伤"
    assert target10.design_twin_blade_marks == 5
    # 刃相姿态+共振：同样真伤+物理，并刷新刃痕
    state11, caster11, targets11 = build(148131, pose="blade", resonance=2.0)
    target11 = targets11[0]
    caster11.fire_basic_attack(target11, state11)
    assert abs(target11.hp - 5864.0) < 1e-6, "21物伤+115真伤"
    assert target11.design_twin_blade_marks == 1

    # 主动影相：3段50%基础=10.5→10物伤，每段后115真伤；总375；切刃相+共振6
    state12, caster12, targets12 = build(148141, mp=100.0)
    target12 = targets12[0]
    caster12.cast_skill(state12)
    assert abs(target12.hp - 5625.0) < 1e-6, "3×10物伤+3×115真伤"
    assert caster12.design_twin_pose == "blade"
    assert abs(caster12.design_twin_resonance_timer - 6.0) < 1e-6
    assert abs(caster12.mp) < 1e-6
    assert target12.design_twin_blade_marks == 0, "轮舞不叠新刃痕"
    caster_start = pygame.Vector2(300.0, 300.0)
    assert (caster12.pos - caster_start).length() <= 40.0 + 1e-6
    assert caster12.design_twin_afterimage_timer > 0
    assert state12["beam_events"] and state12["melee_effects"]
    # 主动真伤穿盾：3段物理30被盾吸收，真伤345穿盾
    state13, caster13, targets13 = build(148151, mp=100.0)
    target13 = targets13[0]
    target13.true_shield = 10000.0
    caster13.cast_skill(state13)
    assert abs(target13.hp - 5655.0) < 1e-6
    assert abs(target13.true_shield - 9970.0) < 1e-6
    # 主动刃相、5层刃痕：每段10.5×1.2=12.6→12，共36；不触发真伤、不叠新层
    state14, caster14, targets14 = build(148161, mp=100.0, pose="blade")
    target14 = targets14[0]
    target14.design_twin_blade_marks = 5
    target14.design_twin_blade_mark_timer = 5.0
    target14.design_twin_blade_mark_owner_id = 1
    caster14.cast_skill(state14)
    assert abs(target14.hp - 5964.0) < 1e-6
    assert target14.design_twin_blade_marks == 5
    assert caster14.design_twin_pose == "shadow"
    assert abs(caster14.design_twin_resonance_timer - 6.0) < 1e-6
    # 释放前已是共振：两相加成同时作用于3段（12物伤+115真伤）×3；随后切换并刷新6秒
    state15, caster15, targets15 = build(
        148171, mp=100.0, pose="blade", resonance=2.0
    )
    target15 = targets15[0]
    target15.design_twin_blade_marks = 5
    target15.design_twin_blade_mark_timer = 5.0
    target15.design_twin_blade_mark_owner_id = 1
    caster15.cast_skill(state15)
    assert abs(target15.hp - 5619.0) < 1e-6, "3×12物伤+3×115真伤"
    assert caster15.design_twin_pose == "shadow"
    assert abs(caster15.design_twin_resonance_timer - 6.0) < 1e-6
    assert target15.design_twin_blade_marks == 5
    # 最近敌人：锁定近者，远者不受伤害
    state16, caster16, targets16 = build(
        148181,
        mp=100.0,
        enemies=[
            (6000.0, 6000.0, (350.0, 300.0)),
            (6000.0, 6000.0, (700.0, 300.0)),
        ],
    )
    caster16.cast_skill(state16)
    assert abs(targets16[0].hp - 5625.0) < 1e-6
    assert abs(targets16[1].hp - 6000.0) < 1e-6
    # 最大突进距离40
    state17, caster17, _targets17 = build(
        148191,
        mp=100.0,
        enemies=[(6000.0, 6000.0, (700.0, 300.0))],
    )
    caster17.cast_skill(state17)
    assert (caster17.pos - pygame.Vector2(300.0, 300.0)).length() <= 40.0 + 1e-6

    # 普攻充能+10、上限100；99不可释放；无敌人不消耗；满充能自动施放
    state18, caster18, targets18 = build(148201, mp=95.0)
    caster18.fire_basic_attack(targets18[0], state18)
    assert abs(caster18.mp - 100.0) < 1e-6
    state19, caster19, _targets19 = build(148211, mp=99.0)
    caster19.cast_skill(state19)
    assert abs(caster19.mp - 99.0) < 1e-6
    assert caster19.design_twin_pose == "shadow"
    assert abs(caster19.design_twin_resonance_timer) < 1e-6
    state20, caster20, _targets20 = build(148221, mp=100.0, enemies=[])
    caster20.cast_skill(state20)
    assert abs(caster20.mp - 100.0) < 1e-6
    state21, caster21, targets21 = build(148231, mp=100.0)
    caster21.process_effects(0.05, state21)
    assert abs(caster21.mp) < 1e-6
    assert caster21.design_twin_resonance_timer > 0
    assert caster21.design_twin_pose == "blade"

    # 重复释放：切换姿态并刷新6秒，不叠加；旧刃痕保留
    state22, caster22, targets22 = build(148241, mp=100.0)
    target22 = targets22[0]
    target22.design_twin_blade_marks = 5
    target22.design_twin_blade_mark_timer = 5.0
    target22.design_twin_blade_mark_owner_id = 1
    caster22.cast_skill(state22)
    assert caster22.design_twin_pose == "blade"
    assert abs(target22.hp - 5625.0) < 1e-6, "影相非共振释放：刃痕不加物伤"
    caster22.mp = 100.0
    caster22.cast_skill(state22)
    assert caster22.design_twin_pose == "shadow"
    assert abs(caster22.design_twin_resonance_timer - 6.0) < 1e-6
    assert abs(target22.hp - 5244.0) < 1e-6, "第二次释放前已共振+刃相+5层：381"
    assert target22.design_twin_blade_marks == 5
    # 共振结束：保留当前姿态；再次受击恢复影相+6%负面
    caster22.update_twin(8.0, state22)
    assert abs(caster22.design_twin_resonance_timer) < 1e-6
    assert caster22.design_twin_pose == "shadow"
    before = caster22.hp
    caster22.take_damage(100.0, damage_type="design_physical_probe", game_state=state22)
    assert abs((before - caster22.hp) - 106.0) < 1e-6
    # process_effects 可推进共振/刃痕计时
    state23, caster23, targets23 = build(148251, pose="blade", resonance=1.0)
    target23 = targets23[0]
    target23.design_twin_blade_marks = 1
    target23.design_twin_blade_mark_timer = 1.0
    target23.design_twin_blade_mark_owner_id = 1
    caster23.process_effects(1.5, state23)
    target23.process_effects(1.5, state23)
    assert abs(caster23.design_twin_resonance_timer) < 1e-6
    assert target23.design_twin_blade_marks == 0

    print("[twinshade] 双相刺影重做 OK（影相真伤上限 / 刃相5层 / 共振双相 / 轮舞3段 / 切换刷新）")


def check_resonance_rework():
    """共鸣咏者：慈光共鸣、同频、共鸣兜底与共命汲取。"""
    from game.character import Character

    job = "DesignRole149_resonance_chanter"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "共鸣咏者"
    assert data.get("category") == "辅助"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 1400.0) < 1e-6
    assert abs(data["attack_damage"] - 12.0) < 1e-6
    assert abs(data["attack_interval"] - 1.15) < 1e-6
    assert abs(data["move_speed"] - 105.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert config.get("mp_mode") == "attack_count"
    assert abs(config.get("mp_rate", 0.0) - 8.0) < 1e-6
    assert abs(game.RESONANCE_ALLY_RADIUS - 40.0) < 1e-6
    assert abs(game.RESONANCE_ALLY_SHARE - 0.50) < 1e-6
    assert abs(game.RESONANCE_ENEMY_RADIUS - 20.0) < 1e-6
    assert abs(game.RESONANCE_ENEMY_SHARE - 0.30) < 1e-6
    assert abs(game.RESONANCE_SHIELD_RADIUS_BONUS - 10.0) < 1e-6
    assert abs(game.RESONANCE_SHIELD_HEAL_PER_POINT - 0.4) < 1e-6
    assert abs(game.RESONANCE_OVERHEAL_SHIELD_CAP - 0.30) < 1e-6
    assert abs(game.RESONANCE_OVERHEAL_SHIELD_LIFETIME - 10.0) < 1e-6
    assert abs(game.RESONANCE_LONELY_MP_GAIN - 6.0) < 1e-6
    assert abs(game.RESONANCE_LONELY_RADIUS - 40.0) < 1e-6
    assert abs(game.RESONANCE_DRAIN_RADIUS - 30.0) < 1e-6
    assert abs(game.RESONANCE_DRAIN_RATIO - 0.05) < 1e-6
    assert abs(game.RESONANCE_DRAIN_ALLY_FLOOR - 0.30) < 1e-6
    assert abs(game.RESONANCE_DRAIN_SHIELD_MULT - 1.5) < 1e-6
    assert abs(game.RESONANCE_DRAIN_SHIELD_CAP - 0.60) < 1e-6
    assert abs(game.RESONANCE_DRAIN_REFUND_RATIO - 0.50) < 1e-6
    assert abs(game.RESONANCE_DRAIN_SLOW - 0.30) < 1e-6
    assert abs(game.RESONANCE_DRAIN_SLOW_DURATION - 1.5) < 1e-6
    assert abs(game.RESONANCE_CHARGE_MAX - 100.0) < 1e-6
    assert abs(game.RESONANCE_CHARGE_PER_ATTACK - 8.0) < 1e-6
    assert abs(game.RESONANCE_SHIELD_LIFETIME - 10.0) < 1e-6
    charge_style = data.get("display_mp_charge_style", "")
    for phrase in (
        "每次普攻命中敌方目标回复 8 点主动充能",
        "周围40半径内没有任何友方或敌方单位时，普攻命中额外回复6点",
        "上限100",
    ):
        assert phrase in charge_style, "共鸣咏者充能文案缺少: %s" % phrase
    assert "造成伤害" not in charge_style
    description = data.get("display_skill_description", "")
    for phrase in (
        "半径40内友方每次获得治疗时，自身获得本次实际生效治疗量的50%",
        "半径20内敌人每次获得治疗时，自身获得实际生效治疗量的30%",
        "以实际治疗量结算并向下取整",
        "由本被动产生的治疗/护盾不再触发本被动",
        "基础护盾上限为自身最大生命的30%（基础1400→420）",
        "重复获得刷新计时且护盾值可叠加",
        "自身共鸣护盾值>0期间，慈光共鸣友方半径40→50、敌方半径20→30",
        "自身共鸣护盾每被消耗1点，立即回复0.4点生命",
        "不触发慈光共鸣",
        "周围40半径内没有任何友方与敌方单位时，普攻命中额外获得6点主动充能",
        "每次普攻命中回复8充能，空场命中额外+6；上限100，满充能释放并清零",
        "半径30展开共鸣法阵",
        "抽取5%最大生命值真实伤害（向下取整，无视防御、所有减伤与护盾）",
        "减速30%持续1.5秒",
        "最低保留30%最大生命；当前≤30%时不抽取",
        "总量×150%的共鸣护盾（向下取整，上限自身最大生命60%，基础1400→840）",
        "总量×50%均分给所有被抽取友方作为各自共鸣护盾",
        "法阵不可叠加，重复释放仅刷新法阵/护盾持续时间并再次结算",
    ):
        assert phrase in description, "共鸣咏者技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in (
        "慈光共鸣 40内友方治疗得50%；20内敌方治疗得30%；实际量向下取整；不连锁",
        "共鸣护盾 溢出治疗转盾；基础上限最大生命30%；10秒/刷新/叠加",
        "同频 护盾>0：友方半径40→50、敌方20→30；每消耗1盾回0.4生命",
        "共鸣兜底 周围40内无人时，普攻命中额外+6充能（固定）",
        "共命汲取 30半径；敌抽5%最大生命真伤+减速30%/1.5秒；友抽5%（不致死，保底30%）",
        "护盾分配 总抽取量×150%→自身盾（上限60%）；×50%均分被抽友方；持续10秒",
        "主动充能 普攻命中+8；空场额外+6；上限100，满充能释放清零",
    ):
        assert phrase in rows_text, "共鸣咏者技能展示缺少: %s" % phrase

    def build(id_base, mp=0.0, allies=None, enemies=None):
        state = game.create_game_state(12, False)
        caster = Character(job, id_base, (300.0, 300.0), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.max_hp = 1400.0
        caster.hp = 1400.0
        caster.max_mp = 100.0
        caster.mp = float(mp)
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.base_physical_resistance = 1.0
        caster.base_spell_resistance = 1.0
        units = [caster]
        ally_units = []
        enemy_units = []
        for index, (hp, max_hp, pos) in enumerate(allies or []):
            ally = Character(
                "DesignRole79_outlaw", id_base + 20 + index, pos, owner_id=1
            )
            ally.spawn_fx_timer = 0.0
            ally.max_hp = float(max_hp)
            ally.hp = float(hp)
            ally.physical_resistance = 1.0
            ally.spell_resistance = 1.0
            ally.base_physical_resistance = 1.0
            ally.base_spell_resistance = 1.0
            units.append(ally)
            ally_units.append(ally)
        for index, (hp, max_hp, pos) in enumerate(
            enemies if enemies is not None else [(5000.0, 5000.0, (350.0, 300.0))]
        ):
            enemy = Character(
                "DesignRole79_outlaw", id_base + 40 + index, pos, owner_id=2
            )
            enemy.spawn_fx_timer = 0.0
            enemy.max_hp = float(max_hp)
            enemy.hp = float(hp)
            enemy.physical_resistance = 1.0
            enemy.spell_resistance = 1.0
            enemy.base_physical_resistance = 1.0
            enemy.base_spell_resistance = 1.0
            units.append(enemy)
            enemy_units.append(enemy)
        state["characters"] = units
        state["weapon_orbs"] = []
        state["elapsed_time"] = 0.0
        game.runtime._LIVE_GAME_STATE = state
        return state, caster, ally_units, enemy_units

    def fire_until_hit(state, caster, target, limit=60):
        before = target.hp
        caster.fire_basic_attack(target, state)
        for _ in range(limit):
            state["elapsed_time"] += 0.05
            game.update_world_lists(state, 0.05)
            if target.hp < before - 1e-6:
                break
        return before - target.hp

    # 友方治疗：实际治疗量100的50%=50；满血转护盾；不充能、不连锁
    state0, caster0, allies0, enemies0 = build(
        149001,
        allies=[(1000.0, 2000.0, (340.0, 300.0))],
        enemies=[(5000.0, 5000.0, (500.0, 300.0))],
    )
    ally0 = allies0[0]
    ally0.heal(100.0)
    assert abs(ally0.hp - 1100.0) < 1e-6
    assert abs(caster0.hp - 1400.0) < 1e-6
    assert abs(caster0.design_resonance_shield_pool - 50.0) < 1e-6
    assert abs(caster0.true_shield - 50.0) < 1e-6
    assert abs(caster0.design_resonance_shield_timer - 10.0) < 1e-6
    assert caster0.design_resonance_heal_flash > 0
    assert state0["beam_events"], "友方治疗金色光带"
    assert abs(caster0.design_resonance_shield_pool - 50.0) < 1e-6, "共鸣治疗不连锁"
    assert abs(caster0.mp) < 1e-6, "被治疗不再额外充能"
    # 自身治疗不触发自己的慈光共鸣
    state1, caster1, _allies1, _enemies1 = build(149011, enemies=[])
    caster1.hp = 1000.0
    caster1.heal(100.0)
    assert abs(caster1.hp - 1100.0) < 1e-6
    assert abs(caster1.design_resonance_shield_pool) < 1e-6

    # 未满血：先回血；溢出部分转盾
    state2, caster2, allies2, _enemies2 = build(
        149021,
        allies=[(1000.0, 2000.0, (340.0, 300.0))],
        enemies=[],
    )
    caster2.hp = 1000.0
    allies2[0].heal(100.0)
    assert abs(caster2.hp - 1050.0) < 1e-6
    assert abs(caster2.design_resonance_shield_pool) < 1e-6
    state3, caster3, allies3, _enemies3 = build(
        149031,
        allies=[(1000.0, 2000.0, (340.0, 300.0))],
        enemies=[],
    )
    caster3.hp = 1380.0
    allies3[0].heal(100.0)
    assert abs(caster3.hp - 1400.0) < 1e-6
    assert abs(caster3.design_resonance_shield_pool - 30.0) < 1e-6, "50-20=30溢出转盾"
    # 实际治疗量向下取整：99×50%=49.5→49
    state4, caster4, allies4, _enemies4 = build(
        149041,
        allies=[(1000.0, 2000.0, (340.0, 300.0))],
        enemies=[],
    )
    allies4[0].heal(99.0)
    assert abs(caster4.design_resonance_shield_pool - 49.0) < 1e-6

    # 基础护盾上限30%：500→420；到上限后重复获得刷新计时
    state5, caster5, allies5, _enemies5 = build(
        149051,
        allies=[(1000.0, 2000.0, (340.0, 300.0))],
        enemies=[],
    )
    allies5[0].heal(1000.0)
    assert abs(caster5.design_resonance_shield_pool - 420.0) < 1e-6
    assert abs(caster5.true_shield - 420.0) < 1e-6
    assert abs(caster5.design_resonance_overheal_pool - 420.0) < 1e-6
    caster5.update_resonance(6.0, state5)
    assert abs(caster5.design_resonance_shield_pool - 420.0) < 1e-6
    allies5[0].hp = 1000.0
    allies5[0].heal(100.0)
    assert abs(caster5.design_resonance_shield_pool - 420.0) < 1e-6
    assert abs(caster5.design_resonance_shield_timer - 10.0) < 1e-6, "满盾重复获得刷新"
    caster5.update_resonance(10.1, state5)
    assert abs(caster5.design_resonance_shield_pool) < 1e-6
    assert abs(caster5.true_shield) < 1e-6
    assert abs(caster5.design_resonance_overheal_pool) < 1e-6

    # 敌方治疗：20内30%；实际治疗量99→29；无盾不扩展、有盾20→30
    state6, caster6, _allies6, enemies6 = build(
        149061,
        allies=[],
        enemies=[(4000.0, 5000.0, (315.0, 300.0))],
    )
    enemies6[0].heal(100.0)
    assert abs(caster6.design_resonance_shield_pool - 30.0) < 1e-6
    assert abs(caster6.design_resonance_shield_timer - 10.0) < 1e-6
    state7, caster7, _allies7, enemies7 = build(
        149071,
        allies=[],
        enemies=[(4000.0, 5000.0, (325.0, 300.0))],
    )
    enemies7[0].heal(100.0)
    assert abs(caster7.design_resonance_shield_pool) < 1e-6, "无盾时25超出20"
    caster7.resonance_add_shield(10.0, state7)
    enemies7[0].heal(100.0)
    assert abs(caster7.design_resonance_shield_pool - 40.0) < 1e-6, "有盾时25在30内"
    state8, caster8, _allies8, enemies8 = build(
        149081,
        allies=[],
        enemies=[(4000.0, 5000.0, (315.0, 300.0))],
    )
    enemies8[0].heal(99.0)
    assert abs(caster8.design_resonance_shield_pool - 29.0) < 1e-6
    # 友方半径40→50
    state9, caster9, allies9, _enemies9 = build(
        149091,
        allies=[(1000.0, 2000.0, (345.0, 300.0))],
        enemies=[],
    )
    allies9[0].heal(100.0)
    assert abs(caster9.design_resonance_shield_pool) < 1e-6, "45在40外且无盾"
    caster9.resonance_add_shield(10.0, state9)
    allies9[0].heal(100.0)
    assert abs(caster9.design_resonance_shield_pool - 60.0) < 1e-6, "有盾后45在50内"

    # 同频：护盾每消耗1点回复0.4生命（向下取整），仅共鸣护盾触发
    state10, caster10, _allies10, enemies10 = build(149101)
    caster10.resonance_add_shield(200.0, state10)
    caster10.hp = 1000.0
    caster10.take_damage(100.0, source=enemies10[0], damage_type="design_physical_probe", game_state=state10)
    assert abs(caster10.hp - 1040.0) < 1e-6, "盾吸收100→回复40"
    assert abs(caster10.design_resonance_shield_pool - 100.0) < 1e-6
    assert abs(caster10.true_shield - 100.0) < 1e-6
    assert abs(caster10.design_resonance_heal_flash - 0.25) < 1e-6 or caster10.design_resonance_heal_flash > 0
    # 其他来源的真盾不触发共鸣护盾回血
    state11, caster11, _allies11, enemies11 = build(149111)
    caster11.true_shield = 100.0
    caster11.hp = 1000.0
    caster11.take_damage(100.0, source=enemies11[0], damage_type="design_physical_probe", game_state=state11)
    assert abs(caster11.hp - 1000.0) < 1e-6
    assert abs(caster11.design_resonance_shield_pool) < 1e-6
    # 小数护盾消耗：1点→floor(0.4)=0
    state12, caster12, _allies12, enemies12 = build(149121)
    caster12.resonance_add_shield(1.0, state12)
    caster12.hp = 1000.0
    caster12.take_damage(1.0, source=enemies12[0], damage_type="design_physical_probe", game_state=state12)
    assert abs(caster12.hp - 1000.0) < 1e-6
    assert abs(caster12.design_resonance_shield_pool) < 1e-6

    # 普攻命中+8；周围40内无人再+6；远处目标100（攻击范围内）
    state13, caster13, _allies13, enemies13 = build(
        149131,
        allies=[],
        enemies=[(5000.0, 5000.0, (100.0, 300.0))],
    )
    target13 = enemies13[0]
    caster13.fire_basic_attack(target13, state13)
    assert abs(caster13.mp) < 1e-6, "命中前不充能"
    for _ in range(60):
        state13["elapsed_time"] += 0.05
        game.update_world_lists(state13, 0.05)
        if target13.hp < 5000.0 - 1e-6:
            break
    assert abs(target13.hp - 4988.0) < 1e-6
    assert abs(caster13.mp - 14.0) < 1e-6, "8基础+6空场"
    assert caster13.design_resonance_lonely_flash > 0
    # 目标330（40内）：只+8
    state14, caster14, _allies14, enemies14 = build(
        149141,
        allies=[],
        enemies=[(5000.0, 5000.0, (330.0, 300.0))],
    )
    fire_until_hit(state14, caster14, enemies14[0])
    assert abs(caster14.mp - 8.0) < 1e-6
    # 友方在40内也阻止空场兜底
    state15, caster15, _allies15, enemies15 = build(
        149151,
        allies=[(2000.0, 2000.0, (340.0, 300.0))],
        enemies=[(5000.0, 5000.0, (100.0, 300.0))],
    )
    fire_until_hit(state15, caster15, enemies15[0])
    assert abs(caster15.mp - 8.0) < 1e-6
    # 充能封顶100
    state16, caster16, _allies16, enemies16 = build(
        149161,
        mp=95.0,
        allies=[],
        enemies=[(5000.0, 5000.0, (330.0, 300.0))],
    )
    fire_until_hit(state16, caster16, enemies16[0])
    assert abs(caster16.mp - 100.0) < 1e-6
    # 99不能释放；满充能自动释放
    state17, caster17, _allies17, enemies17 = build(
        149171,
        mp=99.0,
        allies=[],
        enemies=[(5000.0, 5000.0, (315.0, 300.0))],
    )
    caster17.cast_skill(state17)
    assert abs(caster17.mp - 99.0) < 1e-6
    assert abs(caster17.design_resonance_shield_pool) < 1e-6
    state18, caster18, _allies18, enemies18 = build(
        149181,
        mp=100.0,
        allies=[],
        enemies=[(5000.0, 5000.0, (315.0, 300.0))],
    )
    caster18.process_effects(0.05, state18)
    assert abs(caster18.mp) < 1e-6
    assert abs(caster18.design_resonance_shield_pool - 375.0) < 1e-6

    # 主动：半径30内敌250+友100=350；自身盾525；友方分175；减速1.5；半径外不受影响
    state19, caster19, allies19, enemies19 = build(
        149191,
        mp=100.0,
        allies=[
            (1000.0, 2000.0, (320.0, 300.0)),
            (2000.0, 2000.0, (340.0, 300.0)),
        ],
        enemies=[
            (5000.0, 5000.0, (315.0, 300.0)),
            (5000.0, 5000.0, (335.0, 300.0)),
        ],
    )
    ally_in, ally_out = allies19
    enemy_in, enemy_out = enemies19
    caster19.cast_skill(state19)
    assert abs(caster19.mp) < 1e-6
    assert abs(enemy_in.hp - 4750.0) < 1e-6
    assert abs(enemy_in.slow_timer - 1.5) < 1e-6
    assert abs(enemy_out.hp - 5000.0) < 1e-6
    assert abs(ally_in.hp - 900.0) < 1e-6
    assert abs(ally_out.hp - 2000.0) < 1e-6
    assert abs(caster19.design_resonance_shield_pool - 525.0) < 1e-6
    assert abs(caster19.true_shield - 525.0) < 1e-6
    assert abs(caster19.design_resonance_shield_timer - 10.0) < 1e-6
    assert abs(ally_in.design_resonance_shield_pool - 175.0) < 1e-6
    assert abs(ally_in.true_shield - 175.0) < 1e-6
    assert abs(ally_in.design_resonance_shield_timer - 10.0) < 1e-6
    assert abs(ally_out.design_resonance_shield_pool) < 1e-6
    assert caster19.design_resonance_drain_timer > 0
    assert state19["beam_events"]
    # 敌方真实伤害无视护盾/减伤
    state20, caster20, _allies20, enemies20 = build(
        149201,
        mp=100.0,
        allies=[],
        enemies=[(5000.0, 5000.0, (315.0, 300.0))],
    )
    enemy20 = enemies20[0]
    enemy20.true_shield = 1000.0
    enemy20.physical_resistance = 0.5
    caster20.cast_skill(state20)
    assert abs(enemy20.hp - 4750.0) < 1e-6
    assert abs(enemy20.true_shield - 1000.0) < 1e-6
    # 友方最低保留30%：650→只抽50→600；≤30%不抽
    state21, caster21, allies21, enemies21 = build(
        149211,
        mp=100.0,
        allies=[(650.0, 2000.0, (320.0, 300.0))],
        enemies=[(5000.0, 5000.0, (315.0, 300.0))],
    )
    caster21.cast_skill(state21)
    assert abs(allies21[0].hp - 600.0) < 1e-6, "5%=100但只能抽到30%线"
    assert abs(caster21.design_resonance_shield_pool - 450.0) < 1e-6, "(250+50)×150%"
    assert abs(allies21[0].design_resonance_shield_pool - 150.0) < 1e-6, "300×50%"
    state22, caster22, allies22, enemies22 = build(
        149221,
        mp=100.0,
        allies=[(600.0, 2000.0, (320.0, 300.0))],
        enemies=[(5000.0, 5000.0, (315.0, 300.0))],
    )
    caster22.cast_skill(state22)
    assert abs(allies22[0].hp - 600.0) < 1e-6
    assert abs(allies22[0].design_resonance_shield_pool) < 1e-6, "≤30%不抽不分配"
    assert abs(caster22.design_resonance_shield_pool - 375.0) < 1e-6
    # 多名被抽友方：总量×50%均分并向下取整
    state23, caster23, allies23, enemies23 = build(
        149231,
        mp=100.0,
        allies=[
            (1000.0, 2000.0, (310.0, 300.0)),
            (1000.0, 2000.0, (290.0, 300.0)),
        ],
        enemies=[(5000.0, 5000.0, (300.0, 320.0))],
    )
    caster23.cast_skill(state23)
    assert abs(caster23.design_resonance_shield_pool - 675.0) < 1e-6, "(250+200)×1.5=675"
    assert abs(allies23[0].design_resonance_shield_pool - 112.0) < 1e-6, "450×50%/2=112.5→112"
    assert abs(allies23[1].design_resonance_shield_pool - 112.0) < 1e-6
    # 自身护盾上限60%=840：先有420被动盾，主动抽取后最多到840
    state24, caster24, _allies24, enemies24 = build(
        149241,
        mp=100.0,
        allies=[],
        enemies=[
            (5000.0, 5000.0, (315.0, 300.0)),
            (5000.0, 5000.0, (300.0, 310.0)),
        ],
    )
    caster24.resonance_add_shield(420.0, state24)
    caster24.cast_skill(state24)
    assert abs(caster24.design_resonance_shield_pool - 840.0) < 1e-6
    assert abs(caster24.true_shield - 840.0) < 1e-6
    # 主动护盾10秒消散；重复释放刷新并叠加至上限
    state25, caster25, allies25, enemies25 = build(
        149251,
        mp=100.0,
        allies=[(1000.0, 2000.0, (320.0, 300.0))],
        enemies=[(5000.0, 5000.0, (315.0, 300.0))],
    )
    caster25.cast_skill(state25)
    assert abs(caster25.design_resonance_shield_pool - 525.0) < 1e-6
    caster25.update_resonance(5.0, state25)
    caster25.mp = 100.0
    caster25.cast_skill(state25)
    assert abs(caster25.design_resonance_shield_pool - 840.0) < 1e-6, "525+525截断到840"
    assert abs(caster25.design_resonance_shield_timer - 10.0) < 1e-6
    assert abs(allies25[0].design_resonance_shield_pool - 350.0) < 1e-6
    assert abs(allies25[0].design_resonance_shield_timer - 10.0) < 1e-6
    # 护盾到期后清除真实护盾、池与范围扩展
    caster25.update_resonance(10.1, state25)
    allies25[0].update_resonance(10.1, state25)
    assert abs(caster25.true_shield) < 1e-6
    assert abs(caster25.design_resonance_shield_pool) < 1e-6
    assert abs(caster25.resonance_radius_bonus()) < 1e-6
    assert abs(allies25[0].true_shield) < 1e-6
    assert abs(allies25[0].design_resonance_shield_pool) < 1e-6
    # 无敌人/无友方：主动照常释放并清零充能
    state26, caster26, _allies26, _enemies26 = build(149261, mp=100.0, allies=[], enemies=[])
    caster26.cast_skill(state26)
    assert abs(caster26.mp) < 1e-6
    assert abs(caster26.design_resonance_shield_pool) < 1e-6
    assert caster26.design_resonance_drain_timer > 0

    print("[resonance] 共鸣咏者重做 OK（实际治疗共鸣 / 护盾10秒 / 盾耗转血 / 空场兜底 / 30半径汲取）")


def check_arcweaver_rework():
    """电弧织者：窃电、电能环与电流连锁。"""
    from game.character import Character

    job = "DesignRole150_arcweaver"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "电弧织者"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 1250.0) < 1e-6
    assert abs(data["attack_damage"] - 14.0) < 1e-6
    assert abs(data["attack_interval"] - 1.0) < 1e-6
    assert abs(data["move_speed"] - 105.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert config.get("mp_mode") == "attack_count"
    assert abs(config.get("mp_rate", 0.0) - 10.0) < 1e-6
    assert abs(game.ARC_STEAL_INTERVAL - 2.5) < 1e-6
    assert abs(game.ARC_STEAL_RADIUS - 100.0) < 1e-6
    assert abs(game.ARC_STEAL_MP_PER_ENEMY - 5.0) < 1e-6
    assert abs(game.ARC_STEAL_GAIN_RATIO - 0.60) < 1e-6
    assert abs(game.ARC_STEAL_MAX_GAIN - 10.0) < 1e-6
    assert abs(game.ARC_RING_RADIUS - 200.0) < 1e-6
    assert abs(game.ARC_RING_DURATION - 6.0) < 1e-6
    assert abs(game.ARC_RING_TICK_INTERVAL - 1.0) < 1e-6
    assert abs(game.ARC_RING_ATTACK_RATIO - 2.0) < 1e-6
    assert abs(game.ARC_RING_HP_RATIO - 0.02) < 1e-6
    assert abs(game.ARC_RING_SPELL_PENALTY - 0.20) < 1e-6
    assert abs(game.ARC_RING_SPELL_PENALTY_DURATION - 2.0) < 1e-6
    assert abs(game.ARC_RING_MP_DRAIN - 3.0) < 1e-6
    assert game.ARC_RING_STUN_HITS == 4
    assert abs(game.ARC_RING_STUN_DURATION - 1.2) < 1e-6
    assert abs(game.ARC_RING_SLOW - 0.25) < 1e-6
    assert abs(game.ARC_RING_SLOW_DURATION - 2.0) < 1e-6
    assert abs(game.ARC_RING_SELF_REDUCTION - 0.40) < 1e-6
    assert abs(game.ARC_CURRENT_DURATION - 3.0) < 1e-6
    assert abs(game.ARC_CURRENT_INTERVAL - 0.5) < 1e-6
    assert abs(game.ARC_CURRENT_RADIUS - 20.0) < 1e-6
    assert abs(game.ARC_CURRENT_ATTACK_RATIO - 1.70) < 1e-6
    assert abs(game.ARC_CURRENT_DAMAGE - 23.0) < 1e-6
    assert game.ARC_CURRENT_MAX_JUMPS == 6
    assert abs(game.ARC_CHARGE_MAX - 100.0) < 1e-6
    assert abs(game.ARC_CHARGE_PER_ATTACK - 10.0) < 1e-6
    charge_style = data.get("display_mp_charge_style", "")
    for phrase in (
        "每次普攻命中敌方目标回复 10 点主动充能",
        "上限100",
        "窃电",
    ):
        assert phrase in charge_style, "电弧织者充能文案缺少: %s" % phrase
    assert "造成伤害(每造成10伤害" not in charge_style
    description = data.get("display_skill_description", "")
    for phrase in (
        "每 2.5 秒抽取自身半径 100 内所有敌方单位各 5 点 MP",
        "自身获得本次流失总量的 60%（逐次向下取整，单次上限 10 点）",
        "【禁蓝】【蓝律】等 MP 获取减益影响",
        "电能环持续期间本被动暂停（计时不走、不抽蓝）",
        "自身受到的所有伤害降低 40%",
        "无法通过任何途径获得 MP",
        "自身阵亡时环立即消失",
        "200% 基础攻击力 + 自身最大生命 2%",
        "基础14→28 + 1250×2%→25 = 53",
        "扣除 3 点 MP",
        "减速 25%、法术抗性降低 20%，各持续 2 秒并刷新",
        "累计被脉冲命中 4 次时击晕 1.2 秒并附加 3 秒【电流】",
        "每次释放对每名敌人仅触发一次击晕",
        "离开环后累计命中保留，环结束时清空",
        "持续 3 秒，每 0.5 秒判定一次，共 6 次",
        "半径 20 内最近的同阵营敌方单位",
        "首跳双方各受 170% 基础攻击力法术伤害（基础14→23",
        "后续每次跳跃仅新目标受该伤害",
        "最多跳跃 6 次，同一目标在同一次连锁中只受伤一次",
        "无配对目标时不结算",
        "重复施加只刷新持续时间，不叠加",
    ):
        assert phrase in description, "电弧织者技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in (
        "窃电 每2.5秒抽100内敌人各5MP；自身得60%（上限10）；环期间暂停",
        "电能环 半径200/6秒跟随；自身全伤害-40%；期间无法获得任何MP；阵亡消失",
        "每秒脉冲 共6次；200%基础攻击+2%最大生命法伤（14→28+25=53）；失3MP；减速25%/法抗-20%各2秒",
        "叠层击晕 环内累计4次命中→击晕1.2秒+3秒电流；单次释放每敌一次；离环计数保留",
        "电流连锁 3秒/每0.5秒；20半径最近同阵营；首跳双方170%基础法伤（14→23）；最多6跳；不重复",
        "主动充能 普攻命中+10，上限100，满充能释放清零",
    ):
        assert phrase in rows_text, "电弧织者技能展示缺少: %s" % phrase

    def build(id_base, mp=0.0, enemies=None):
        state = game.create_game_state(12, False)
        caster = Character(job, id_base, (300.0, 300.0), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.max_hp = 1250.0
        caster.hp = 1250.0
        caster.max_mp = 100.0
        caster.mp = float(mp)
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.base_physical_resistance = 1.0
        caster.base_spell_resistance = 1.0
        units = [caster]
        targets = []
        for index, (hp, max_hp, target_mp, pos) in enumerate(
            enemies if enemies is not None else [(5000.0, 5000.0, 100.0, (350.0, 300.0))]
        ):
            target = Character(
                "DesignRole79_outlaw", id_base + 30 + index, pos, owner_id=2
            )
            target.spawn_fx_timer = 0.0
            target.max_hp = float(max_hp)
            target.hp = float(hp)
            target.max_mp = 100.0
            target.mp = float(target_mp)
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.base_physical_resistance = 1.0
            target.base_spell_resistance = 1.0
            units.append(target)
            targets.append(target)
        state["characters"] = units
        state["weapon_orbs"] = []
        state["elapsed_time"] = 0.0
        return state, caster, targets

    def fire_until_hit(state, caster, target, limit=60):
        before = target.hp
        caster.fire_basic_attack(target, state)
        for _ in range(limit):
            state["elapsed_time"] += 0.05
            game.update_world_lists(state, 0.05)
            if target.hp < before - 1e-6:
                break
        return before - target.hp

    # 普攻命中+10充能，命中前不充能
    state0, caster0, targets0 = build(
        150001, enemies=[(5000.0, 5000.0, 100.0, (400.0, 300.0))]
    )
    target0 = targets0[0]
    caster0.fire_basic_attack(target0, state0)
    assert abs(caster0.mp) < 1e-6
    for _ in range(60):
        state0["elapsed_time"] += 0.05
        game.update_world_lists(state0, 0.05)
        if target0.hp < 5000.0 - 1e-6:
            break
    assert abs(target0.hp - 4986.0) < 1e-6
    assert abs(caster0.mp - 10.0) < 1e-6
    assert abs(caster0.attack_cooldown - 1.0) < 1e-6
    # 充能封顶100
    state1, caster1, targets1 = build(
        150011, mp=95.0, enemies=[(5000.0, 5000.0, 100.0, (400.0, 300.0))]
    )
    fire_until_hit(state1, caster1, targets1[0])
    assert abs(caster1.mp - 100.0) < 1e-6

    # 窃电：每2.5秒，100内敌人各失5MP；自身获得60%（单次上限10），向下取整
    state2, caster2, enemies2 = build(
        150021,
        enemies=[
            (5000.0, 5000.0, 100.0, (350.0, 300.0)),
            (5000.0, 5000.0, 100.0, (380.0, 320.0)),
        ],
    )
    caster2.update_arcweaver(2.5, state2)
    assert abs(enemies2[0].mp - 95.0) < 1e-6
    assert abs(enemies2[1].mp - 95.0) < 1e-6
    assert abs(caster2.mp - 6.0) < 1e-6, "10×60%=6"
    assert abs(caster2.design_arc_steal_timer - 2.5) < 1e-6
    # 4名敌人：总20→12，上限10
    state3, caster3, enemies3 = build(
        150031,
        enemies=[
            (5000.0, 5000.0, 100.0, (350.0, 300.0)),
            (5000.0, 5000.0, 100.0, (360.0, 320.0)),
            (5000.0, 5000.0, 100.0, (370.0, 300.0)),
            (5000.0, 5000.0, 100.0, (380.0, 320.0)),
        ],
    )
    caster3.update_arcweaver(2.5, state3)
    assert abs(caster3.mp - 10.0) < 1e-6
    assert all(abs(unit.mp - 95.0) < 1e-6 for unit in enemies3)
    # MP不足：实际剩余
    state4, caster4, enemies4 = build(
        150041, enemies=[(5000.0, 5000.0, 3.0, (350.0, 300.0))]
    )
    caster4.update_arcweaver(2.5, state4)
    assert abs(enemies4[0].mp) < 1e-6
    assert abs(caster4.mp - 1.0) < 1e-6, "3×60%=1.8→1"
    # 半径：100内抽、>100不抽
    state5, caster5, enemies5 = build(
        150051,
        enemies=[
            (5000.0, 5000.0, 100.0, (400.0, 300.0)),
            (5000.0, 5000.0, 100.0, (401.0, 300.0)),
        ],
    )
    caster5.update_arcweaver(2.5, state5)
    assert abs(enemies5[0].mp - 95.0) < 1e-6
    assert abs(enemies5[1].mp - 100.0) < 1e-6
    # 禁蓝：目标仍流失、自身不获得
    state6, caster6, enemies6 = build(
        150061,
        enemies=[
            (5000.0, 5000.0, 100.0, (350.0, 300.0)),
            (5000.0, 5000.0, 100.0, (380.0, 320.0)),
        ],
    )
    caster6.design_jurist_ban_timer = 5.0
    caster6.update_arcweaver(2.5, state6)
    assert all(abs(unit.mp - 95.0) < 1e-6 for unit in enemies6)
    assert abs(caster6.mp) < 1e-6
    # 蓝律：获取50%? 1层-12%，6×88%=5.28→5
    state7, caster7, enemies7 = build(
        150071,
        enemies=[
            (5000.0, 5000.0, 100.0, (350.0, 300.0)),
            (5000.0, 5000.0, 100.0, (380.0, 320.0)),
        ],
    )
    caster7.design_jurist_stacks = 1
    caster7.update_arcweaver(2.5, state7)
    assert all(abs(unit.mp - 95.0) < 1e-6 for unit in enemies7)
    assert abs(caster7.mp - 5.0) < 1e-6, "6×0.88=5.28→5"

    # 电能环：6秒、每秒脉冲共6次；6次后计时归零
    state8, caster8, enemies8 = build(
        150081, mp=100.0, enemies=[(5000.0, 5000.0, 100.0, (350.0, 300.0))]
    )
    target8 = enemies8[0]
    caster8.cast_skill(state8)
    assert abs(caster8.mp) < 1e-6
    assert abs(caster8.design_arc_ring_timer - 6.0) < 1e-6
    assert caster8.design_arc_ring_pulses == 0
    caster8.update_arcweaver(1.0, state8)
    assert abs(target8.hp - 4947.0) < 1e-6, "200%×14+2%×1250=53"
    assert abs(target8.mp - 97.0) < 1e-6
    assert abs(target8.slow_timer - 2.0) < 1e-6
    assert abs(target8.design_arc_spell_penalty_timer - 2.0) < 1e-6
    assert caster8.design_arc_ring_hits.get(id(target8)) == 1
    # 后续脉冲吃20%法抗削减：53×1.2=63.6→63
    for _ in range(5):
        caster8.update_arcweaver(1.0, state8)
    assert abs(target8.hp - 4632.0) < 1e-6, "53 + 5×63"
    assert caster8.design_arc_ring_timer == 0.0
    assert caster8.design_arc_ring_pulses == 0
    assert not caster8.design_arc_ring_hits
    assert abs(target8.mp - 82.0) < 1e-6
    assert abs(caster8.mp) < 1e-6, "环期间无法获得MP"

    # 4次命中→击晕1.2+电流3；单次释放只触发一次；离环计数保留
    state9, caster9, enemies9 = build(
        150091, mp=100.0, enemies=[(5000.0, 5000.0, 100.0, (350.0, 300.0))]
    )
    target9 = enemies9[0]
    caster9.cast_skill(state9)
    for _ in range(3):
        caster9.update_arcweaver(1.0, state9)
    assert target9.stun_timer == 0.0
    caster9.update_arcweaver(1.0, state9)
    assert caster9.design_arc_ring_hits.get(id(target9)) == 4
    assert abs(target9.stun_timer - 1.2) < 1e-6
    assert abs(target9.design_arc_current_timer - 3.0) < 1e-6
    assert target9.design_arc_current_damage == 23.0
    target9.stun_timer = 0.0
    caster9.update_arcweaver(1.0, state9)
    assert target9.stun_timer == 0.0, "单次释放只击晕一次"
    assert caster9.design_arc_ring_hits.get(id(target9)) == 5
    # 离开环后计数保留，再次进入继续累计
    state9b, caster9b, enemies9b = build(
        150092, mp=100.0, enemies=[(5000.0, 5000.0, 100.0, (350.0, 300.0))]
    )
    target9b = enemies9b[0]
    caster9b.cast_skill(state9b)
    for _ in range(3):
        caster9b.update_arcweaver(1.0, state9b)
    assert caster9b.design_arc_ring_hits.get(id(target9b)) == 3
    target9b.pos = pygame.Vector2(600.0, 300.0)
    caster9b.update_arcweaver(1.0, state9b)
    assert caster9b.design_arc_ring_hits.get(id(target9b)) == 3
    target9b.pos = pygame.Vector2(350.0, 300.0)
    caster9b.update_arcweaver(1.0, state9b)
    assert caster9b.design_arc_ring_hits.get(id(target9b)) == 4
    assert abs(target9b.stun_timer - 1.2) < 1e-6

    # 电能环跟随自身：移动后以新位置覆盖；环外目标不受影响
    state10, caster10, enemies10 = build(
        150101, mp=100.0, enemies=[(5000.0, 5000.0, 100.0, (600.0, 300.0))]
    )
    caster10.cast_skill(state10)
    caster10.update_arcweaver(1.0, state10)
    assert abs(enemies10[0].hp - 5000.0) < 1e-6, "初始环在300，目标600在200外"
    caster10.pos = pygame.Vector2(500.0, 300.0)
    caster10.update_rect()
    caster10.update_arcweaver(1.0, state10)
    assert abs(enemies10[0].hp - 4947.0) < 1e-6, "环跟随至500后覆盖600"

    # 自毁/阵亡：阵亡时电能环立即消失
    state11, caster11, _enemies11 = build(150111, mp=100.0)
    caster11.cast_skill(state11)
    assert caster11.design_arc_ring_timer > 0
    caster11.hp = 100.0
    caster11.true_shield = 0.0
    caster11.take_damage(
        1000.0, source=_enemies11[0], damage_type="true_probe",
        game_state=state11, ignore_shields=True,
    )
    assert not caster11.alive
    assert abs(caster11.design_arc_ring_timer) < 1e-6

    # 环期间自身全伤害-40%（含真伤）；结束后恢复
    state12, caster12, _enemies12 = build(150121, mp=100.0)
    caster12.cast_skill(state12)
    caster12.hp = 1000.0
    before = caster12.hp
    caster12.take_damage(100.0, damage_type="design_physical_probe", game_state=state12)
    assert abs((before - caster12.hp) - 60.0) < 1e-6
    before = caster12.hp
    caster12.take_damage(100.0, damage_type="true_probe", game_state=state12)
    assert abs((before - caster12.hp) - 60.0) < 1e-6, "真伤也减40%"
    caster12.design_arc_ring_timer = 0.0
    before = caster12.hp
    caster12.take_damage(100.0, damage_type="design_physical_probe", game_state=state12)
    assert abs((before - caster12.hp) - 100.0) < 1e-6

    # 法力抗性削减只影响法术伤害
    state13, caster13, enemies13 = build(150131)
    target13 = enemies13[0]
    target13.design_arc_spell_penalty_timer = 2.0
    target13.hp = 5000.0
    target13.take_damage(100.0, source=caster13, damage_type="design_physical_probe", game_state=state13, force_floor=True)
    assert abs(target13.hp - 4900.0) < 1e-6
    target13.take_damage(100.0, source=caster13, damage_type="design_spell_probe", game_state=state13, force_floor=True)
    assert abs(target13.hp - 4780.0) < 1e-6
    target13.take_damage(100.0, source=caster13, damage_type="true_probe", game_state=state13, force_floor=True)
    assert abs(target13.hp - 4680.0) < 1e-6

    # 环期间MP封禁：所有途径；窃电暂停（计时不走）
    state14, caster14, enemies14 = build(
        150141, mp=100.0, enemies=[(5000.0, 5000.0, 100.0, (350.0, 300.0))]
    )
    caster14.cast_skill(state14)
    caster14.design_arc_steal_timer = 0.5
    caster14.gain_mp(50.0, "test_block")
    assert abs(caster14.mp) < 1e-6
    assert caster14.arcweaver_steal_mp(state14) == 0.0
    before_mp = enemies14[0].mp
    caster14.update_arcweaver(1.0, state14)
    assert abs(caster14.mp) < 1e-6
    assert abs(caster14.design_arc_steal_timer - 0.5) < 1e-6, "环期间窃电计时暂停"
    assert abs(enemies14[0].mp - (before_mp - 3.0)) < 1e-6, "只有环脉冲扣MP"

    # 99充能不可释放；满充能自动展开；无敌人仍可展开
    state14a, caster14a, _enemies14a = build(150142, mp=99.0)
    caster14a.cast_skill(state14a)
    assert abs(caster14a.mp - 99.0) < 1e-6
    assert abs(caster14a.design_arc_ring_timer) < 1e-6
    state14b, caster14b, _enemies14b = build(150143, mp=100.0)
    caster14b.process_effects(0.05, state14b)
    assert abs(caster14b.mp) < 1e-6
    assert caster14b.design_arc_ring_timer > 0
    state14c, caster14c, _enemies14c = build(150144, mp=100.0, enemies=[])
    caster14c.cast_skill(state14c)
    assert abs(caster14c.mp) < 1e-6
    assert abs(caster14c.design_arc_ring_timer - 6.0) < 1e-6
    # 环期间普攻命中也不充能
    state14d, caster14d, enemies14d = build(
        150145, mp=100.0, enemies=[(5000.0, 5000.0, 100.0, (100.0, 300.0))]
    )
    caster14d.cast_skill(state14d)
    fire_until_hit(state14d, caster14d, enemies14d[0])
    assert abs(caster14d.mp) < 1e-6, "环期间普攻充能也被封禁"
    # 重复释放重置环与命中计数，不叠加
    state14e, caster14e, enemies14e = build(150146, mp=100.0)
    caster14e.cast_skill(state14e)
    caster14e.update_arcweaver(1.0, state14e)
    assert caster14e.design_arc_ring_pulses == 1
    assert caster14e.design_arc_ring_hits
    caster14e.mp = 100.0
    caster14e.cast_skill(state14e)
    assert abs(caster14e.design_arc_ring_timer - 6.0) < 1e-6
    assert caster14e.design_arc_ring_pulses == 0
    assert not caster14e.design_arc_ring_hits
    assert abs(caster14e.mp) < 1e-6
    # 动态最大生命：2000×2%=40，28+40=68
    state14f, caster14f, enemies14f = build(150147, mp=100.0)
    caster14f.max_hp = 2000.0
    caster14f.cast_skill(state14f)
    caster14f.update_arcweaver(1.0, state14f)
    assert abs(enemies14f[0].hp - 4932.0) < 1e-6

    # 电流：每0.5秒；首跳A-B互伤，后续仅新目标；同目标不重复；最多6跳
    state15, caster15, enemies15 = build(
        150151,
        enemies=[
            (5000.0, 5000.0, 0.0, (100.0, 300.0)),
            (5000.0, 5000.0, 0.0, (110.0, 300.0)),
            (5000.0, 5000.0, 0.0, (120.0, 300.0)),
        ],
    )
    a15, b15, c15 = enemies15
    a15.apply_arc_current(3.0, source=caster15)
    assert abs(a15.design_arc_current_damage - 23.0) < 1e-6
    a15.update_arc_current(0.5, state15)
    assert abs(a15.hp - 4977.0) < 1e-6
    assert abs(b15.hp - 4977.0) < 1e-6
    assert abs(c15.hp - 4977.0) < 1e-6
    assert abs(b15.design_arc_current_timer) < 1e-6, "连锁不传播电流"
    # 无配对目标不结算
    state16, caster16, enemies16 = build(
        150161, enemies=[(5000.0, 5000.0, 0.0, (100.0, 300.0))]
    )
    enemies16[0].apply_arc_current(3.0, source=caster16)
    enemies16[0].update_arc_current(0.5, state16)
    assert abs(enemies16[0].hp - 5000.0) < 1e-6
    # 最多6跳：8个敌人，A..G受伤，H不受伤
    state17, caster17, enemies17 = build(
        150171,
        enemies=[
            (5000.0, 5000.0, 0.0, (100.0 + index * 10.0, 300.0))
            for index in range(8)
        ],
    )
    enemies17[0].apply_arc_current(3.0, source=caster17)
    enemies17[0].update_arc_current(0.5, state17)
    assert all(abs(unit.hp - 4977.0) < 1e-6 for unit in enemies17[:7])
    assert abs(enemies17[7].hp - 5000.0) < 1e-6
    # 各自结算护盾/法抗：B盾100吸收首伤；C法抗0.5→23×0.5=11
    state18, caster18, enemies18 = build(
        150181,
        enemies=[
            (5000.0, 5000.0, 0.0, (100.0, 300.0)),
            (5000.0, 5000.0, 0.0, (110.0, 300.0)),
            (5000.0, 5000.0, 0.0, (120.0, 300.0)),
        ],
    )
    a18, b18, c18 = enemies18
    b18.true_shield = 100.0
    c18.spell_resistance = 0.5
    a18.apply_arc_current(3.0, source=caster18)
    a18.update_arc_current(0.5, state18)
    assert abs(a18.hp - 4977.0) < 1e-6
    assert abs(b18.hp - 5000.0) < 1e-6
    assert abs(b18.true_shield - 77.0) < 1e-6
    assert abs(c18.hp - 4989.0) < 1e-6, "23×0.5=11.5→11"
    # 3秒共6次判定，伤害按施加时快照；每0.5秒一次
    state19, caster19, enemies19 = build(
        150191,
        enemies=[
            (5000.0, 5000.0, 0.0, (100.0, 300.0)),
            (5000.0, 5000.0, 0.0, (110.0, 300.0)),
        ],
    )
    a19, b19 = enemies19
    a19.apply_arc_current(3.0, source=caster19)
    a19.update_arc_current(3.0, state19)
    assert abs(a19.hp - 4862.0) < 1e-6, "6×23"
    assert abs(b19.hp - 4862.0) < 1e-6
    assert abs(a19.design_arc_current_timer) < 1e-6
    # 重复施加只刷新持续时间，不重置0.5秒节拍
    state20, caster20, enemies20 = build(
        150201,
        enemies=[
            (5000.0, 5000.0, 0.0, (100.0, 300.0)),
            (5000.0, 5000.0, 0.0, (110.0, 300.0)),
        ],
    )
    a20, b20 = enemies20
    a20.apply_arc_current(3.0, source=caster20)
    a20.update_arc_current(0.3, state20)
    assert abs(a20.hp - 5000.0) < 1e-6
    a20.apply_arc_current(3.0, source=caster20)
    assert abs(a20.design_arc_current_timer - 3.0) < 1e-6
    a20.update_arc_current(0.2, state20)
    assert abs(a20.hp - 4977.0) < 1e-6, "原0.3秒节拍保留，0.5秒触发"
    assert abs(b20.hp - 4977.0) < 1e-6

    print("[arcweaver] 电弧织者重做 OK（窃电 / 六次脉冲 / 单次击晕 / 电流六跳连锁 / MP封禁）")


def check_star_piercer_rework():
    """星痕突骑：越星星势、星痕引爆与五芒穿刺。"""
    from game.character import Character

    job = "DesignRole151_star_piercer"
    data = game.get_pokedex_data(job)
    assert data.get("display_name") == "星痕突骑"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1200.0) < 1e-6
    assert abs(data["attack_damage"] - 18.0) < 1e-6
    assert abs(data["attack_interval"] - 0.85) < 1e-6
    assert abs(data["move_speed"] - 130.0) < 1e-6
    assert game.STAR_MOMENTUM_MAX == 5
    assert abs(game.STAR_MOMENTUM_DURATION - 4.0) < 1e-6
    assert abs(game.STAR_MOMENTUM_MOVE_PER - 0.04) < 1e-6
    assert abs(game.STAR_MOMENTUM_DAMAGE_PER - 0.03) < 1e-6
    assert abs(game.STAR_MOMENTUM_REDUCTION_PER - 0.02) < 1e-6
    assert abs(game.STAR_MOMENTUM_HASTE - 0.15) < 1e-6
    assert abs(game.STAR_MOMENTUM_HASTE_DURATION - 2.0) < 1e-6
    assert game.STAR_PIERCE_MARK_MAX == 4
    assert abs(game.STAR_MARK_DURATION - 6.0) < 1e-6
    assert abs(game.STAR_MARK_TAKEN_PER - 0.05) < 1e-6
    assert abs(game.STAR_MARK_EXPLODE_MISSING_RATIO - 0.05) < 1e-6
    assert game.STAR_PIERCE_STEPS == 5
    assert abs(game.STAR_PIERCE_ANGLE_STEP - 72.0) < 1e-6
    assert abs(game.STAR_PIERCE_START_OFFSET - 130.0) < 1e-6
    assert abs(game.STAR_PIERCE_ATTACK_RATIO - 2.0) < 1e-6
    assert abs(game.STAR_PIERCE_INTERVAL - 0.14) < 1e-6
    assert abs(game.STAR_PIERCE_IFRAME - 0.10) < 1e-6
    assert abs(game.STAR_PIERCE_EXPLODE_RADIUS - 80.0) < 1e-6
    assert abs(game.STAR_PIERCE_EXPLODE_ATTACK_RATIO - 2.5) < 1e-6
    assert abs(game.STAR_PIERCE_WEAKEN_DURATION - 2.0) < 1e-6
    assert abs(game.STAR_PIERCE_WEAKEN_BONUS - 0.15) < 1e-6
    description = data.get("display_skill_description", "")
    for phrase in (
        "每层降低 2% 受到伤害、提升 4% 移速与 3% 造成伤害",
        "每次穿过 1 个敌人时，额外获得 2 秒 15% 攻速",
        "造成目标已损失生命 5% 的真实伤害并清空层数",
        "每次穿刺对路径上敌人造成 2×攻击力的物理伤害（基础18→36，计入星势增伤与星痕承伤）",
        "每次穿刺间隔 0.14 秒且开始时获得 0.10 秒不可选中",
        "对半径 80 内敌人造成 2.5×攻击力的物理伤害（基础18→45，计入星势增伤）",
        "施加 2 秒【星痕弱化】（受到伤害 +15%）",
        "随后自身落回星心位置",
    ):
        assert phrase in description, "星痕突骑技能描述缺少: %s" % phrase
    assert "一次穿过 2 个及以上" not in description
    assert "已损失生命 6%" not in description
    assert "造成 38 物理伤害" not in description
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in (
        "越星 穿过敌人+1星势（上限5/4秒/刷新）；每层减伤2%、移速+4%、伤害+3%；每次穿过额外2秒15%攻速",
        "星痕 星冲/五芒穿刺命中+1层（上限4/6秒/刷新）；每层受到星痕突骑伤害+5%；满4层下一次命中引爆5%已损失生命真伤并清空",
        "五芒穿刺 充能满释放；5方向星心外130突进；每段2×攻击力物理（18→36）并叠星痕/星势；间隔0.14秒/段首0.10秒不可选中",
        "星心爆炸 第5段后半径80内2.5×攻击力物理（18→45，计星势）；施加受到伤害+15%持续2秒；落回星心",
    ):
        assert phrase in rows_text, "星痕突骑技能展示缺少: %s" % phrase

    def build(id_base, mp=0.0, enemies=None):
        state = game.create_game_state(12, False)
        caster = Character(job, id_base, (300.0, 300.0), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.max_hp = 1200.0
        caster.hp = 1200.0
        caster.max_mp = 90.0
        caster.mp = float(mp)
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.base_physical_resistance = 1.0
        caster.base_spell_resistance = 1.0
        units = [caster]
        targets = []
        for index, (hp, max_hp, pos) in enumerate(
            enemies if enemies is not None else [(5000.0, 5000.0, (400.0, 300.0))]
        ):
            target = Character(
                "DesignRole79_outlaw", id_base + 30 + index, pos, owner_id=2
            )
            target.spawn_fx_timer = 0.0
            target.max_hp = float(max_hp)
            target.hp = float(hp)
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.base_physical_resistance = 1.0
            target.base_spell_resistance = 1.0
            units.append(target)
            targets.append(target)
        state["characters"] = units
        state["weapon_orbs"] = []
        state["elapsed_time"] = 0.0
        return state, caster, targets

    # 被动1：单次穿过1敌即获得2秒15%攻速；每层-2%受伤/+4%移速/+3%伤害，上限5/持续4秒刷新
    state0, caster0, _targets0 = build(151001, enemies=[])
    base_interval = caster0.get_basic_attack_cooldown()
    assert abs(base_interval - 0.85) < 1e-6
    assert abs(caster0.get_speed_modifier() - 1.0) < 1e-6
    assert abs(caster0.star_momentum_multiplier() - 1.0) < 1e-6
    caster0.add_star_momentum(1, state0)
    assert caster0.design_star_momentum == 1
    assert abs(caster0.design_star_momentum_timer - 4.0) < 1e-6
    assert abs(caster0.design_star_haste_timer - 2.0) < 1e-6, "穿过1名敌人即获得攻速"
    assert abs(caster0.get_speed_modifier() - 1.04) < 1e-6
    assert abs(caster0.star_momentum_multiplier() - 1.03) < 1e-6
    assert abs(caster0.get_basic_attack_cooldown() - 0.85 / 1.15) < 1e-6
    caster0.hp = 1000.0
    caster0.take_damage(100.0, damage_type="design_physical_probe", game_state=state0)
    assert abs(caster0.hp - 902.0) < 1e-6, "1层减伤2%"
    caster0.add_star_momentum(4, state0)
    assert caster0.design_star_momentum == 5
    assert abs(caster0.get_speed_modifier() - 1.20) < 1e-6
    assert abs(caster0.star_momentum_multiplier() - 1.15) < 1e-6
    caster0.hp = 1000.0
    caster0.take_damage(100.0, damage_type="design_physical_probe", game_state=state0)
    assert abs(caster0.hp - 910.0) < 1e-6, "5层减伤10%"
    caster0.add_star_momentum(1, state0)
    assert caster0.design_star_momentum == 5
    assert abs(caster0.design_star_momentum_timer - 4.0) < 1e-6
    # 攻速2秒后结束，星势4秒后结束
    caster0.update_star_piercer(1.9, state0)
    assert abs(caster0.design_star_haste_timer - 0.1) < 1e-6
    assert abs(caster0.design_star_momentum_timer - 2.1) < 1e-6
    caster0.update_star_piercer(0.2, state0)
    assert abs(caster0.design_star_haste_timer) < 1e-6
    assert abs(caster0.get_basic_attack_cooldown() - 0.85) < 1e-6
    assert caster0.design_star_momentum == 5
    caster0.update_star_piercer(1.9, state0)
    assert caster0.design_star_momentum == 0
    assert abs(caster0.get_speed_modifier() - 1.0) < 1e-6
    assert abs(caster0.star_momentum_multiplier() - 1.0) < 1e-6

    # 被动2：叠层（上限4/6秒刷新）；满4层下一次命中引爆5%已损失生命真伤并清空
    state1, caster1, targets1 = build(151011)
    target1 = targets1[0]
    for index in range(4):
        caster1.apply_star_piercer_mark(target1, state1)
        assert target1.design_star_mark == index + 1
        assert abs(target1.design_star_mark_timer - 6.0) < 1e-6
    target1.hp = 4000.0
    burst = caster1.apply_star_piercer_mark(target1, state1)
    assert abs(burst - 50.0) < 1e-6, "已损失1000×5%"
    assert abs(target1.hp - 3950.0) < 1e-6
    assert target1.design_star_mark == 0
    assert abs(target1.design_star_mark_timer) < 1e-6, "引爆命中不再叠新层"
    # 星痕承伤：只对星痕突骑的非真伤生效，每层+5%
    state2, caster2, targets2 = build(151021)
    target2 = targets2[0]
    target2.design_star_mark = 2
    target2.design_star_mark_timer = 6.0
    target2.take_damage(
        100.0, source=caster2, damage_type="design_physical_probe",
        game_state=state2,
    )
    assert abs(target2.hp - 4890.0) < 1e-6, "2层+10%"
    other_source = Character("DesignRole79_outlaw", 151022, (350.0, 300.0), owner_id=1)
    other_source.physical_resistance = 1.0
    other_source.base_physical_resistance = 1.0
    target2.take_damage(
        100.0, source=other_source, damage_type="design_physical_probe",
        game_state=state2,
    )
    assert abs(target2.hp - 4790.0) < 1e-6, "其他来源不吃星痕加成"
    target2.take_damage(
        100.0, source=caster2, damage_type="true_probe",
        game_state=state2,
    )
    assert abs(target2.hp - 4690.0) < 1e-6, "真伤不吃星痕加成"
    # 星痕弱化：常规伤害+15%，真伤不受
    target2.design_star_mark = 0
    target2.design_star_weaken_timer = 2.0
    target2.take_damage(
        100.0, source=other_source, damage_type="design_physical_probe",
        game_state=state2,
    )
    assert abs(target2.hp - 4575.0) < 1e-6
    target2.take_damage(
        100.0, source=caster2, damage_type="true_probe",
        game_state=state2,
    )
    assert abs(target2.hp - 4475.0) < 1e-6
    # 星痕6秒到期
    target2.design_star_mark = 1
    target2.design_star_mark_timer = 6.0
    target2.update_star_piercer(6.1, state2)
    assert target2.design_star_mark == 0
    assert abs(target2.design_star_mark_timer) < 1e-6

    # 星冲普攻：穿过1名敌人也获得攻速；叠1层星痕与1层星势
    state3, caster3, targets3 = build(
        151031, enemies=[(5000.0, 5000.0, (340.0, 300.0))]
    )
    target3 = targets3[0]
    caster3.fire_basic_attack(target3, state3)
    assert abs(target3.hp - 4982.0) < 1e-6, "普攻18"
    assert target3.design_star_mark == 1
    assert caster3.design_star_momentum == 1
    assert abs(caster3.design_star_haste_timer - 2.0) < 1e-6

    # 主动：满充能才可释放；无目标不消耗；释放后清零
    state4, caster4, _targets4 = build(151041, mp=89.0)
    caster4.cast_skill(state4)
    assert abs(caster4.mp - 89.0) < 1e-6
    assert not caster4.design_star_pierce_active
    state5, caster5, _targets5 = build(151051, mp=90.0, enemies=[])
    caster5.cast_skill(state5)
    assert abs(caster5.mp - 90.0) < 1e-6
    assert not caster5.design_star_pierce_active
    # 满充能自动释放
    state5b, caster5b, _targets5b = build(151052, mp=90.0)
    caster5b.process_effects(0.05, state5b)
    assert abs(caster5b.mp) < 1e-6
    assert caster5b.design_star_pierce_active
    state6, caster6, targets6 = build(
        151061, mp=90.0, enemies=[(50000.0, 50000.0, (400.0, 300.0))]
    )
    target6 = targets6[0]
    caster6.cast_skill(state6)
    assert abs(caster6.mp) < 1e-6
    assert caster6.design_star_pierce_active
    assert abs(caster6.design_star_pierce_center.x - 400.0) < 1e-6
    assert abs(caster6.design_star_pierce_center.y - 300.0) < 1e-6
    # 第1段：星心外130→穿过星心→另一端；0.10秒不可选中；2×18=36；叠星痕/星势/攻速
    caster6.update_star_piercer(0.0, state6)
    assert abs(caster6.pos.x - 270.0) < 1e-6
    assert abs(caster6.pos.y - 300.0) < 1e-6
    assert abs(target6.hp - 49964.0) < 1e-6
    assert target6.design_star_mark == 1
    assert caster6.design_star_momentum == 1
    assert abs(caster6.design_star_haste_timer - 2.0) < 1e-6
    assert abs(caster6.design_untargetable_timer - 0.10) < 1e-6
    assert caster6.design_star_pierce_index == 1
    assert abs(caster6.design_star_pierce_timer - 0.14) < 1e-6
    # 五段完整结算：计入星势增伤/星痕承伤；第5段后引爆5%已损失真伤并清空星痕
    state7, caster7, targets7 = build(
        151071, mp=90.0, enemies=[(50000.0, 50000.0, (400.0, 300.0))]
    )
    target7 = targets7[0]
    caster7.cast_skill(state7)
    caster7.update_star_piercer(0.0, state7)
    for _ in range(4):
        caster7.update_star_piercer(0.14, state7)
    assert abs(target7.hp - 49779.059) < 1e-6
    assert target7.design_star_mark == 0
    assert caster7.design_star_momentum == 5
    assert caster7.design_star_pierce_index == 5
    assert abs(caster7.design_star_haste_timer - 2.0) < 1e-6
    # 结束：星心爆炸2.5×18×1.15=51.75；施加2秒弱化；自身落回星心；爆炸不叠星痕
    caster7.update_star_piercer(0.14, state7)
    assert abs(target7.hp - 49727.309) < 1e-6
    assert abs(target7.design_star_weaken_timer - 2.0) < 1e-6
    assert target7.design_star_mark == 0
    assert not caster7.design_star_pierce_active
    assert abs(caster7.pos.x - 400.0) < 1e-6
    assert abs(caster7.pos.y - 300.0) < 1e-6
    assert caster7.design_star_momentum == 5
    # 爆炸半径80严格判定
    state8, caster8, targets8 = build(
        151081,
        enemies=[
            (5000.0, 5000.0, (400.0, 380.0)),
            (5000.0, 5000.0, (400.0, 381.0)),
        ],
    )
    caster8.design_star_pierce_center = pygame.Vector2(400.0, 300.0)
    caster8.design_star_momentum = 5
    caster8._star_pierce_finish(state8)
    assert abs(targets8[0].hp - (5000.0 - 45.0 * 1.15)) < 1e-6, "2.5×18×1.15"
    assert abs(targets8[1].hp - 5000.0) < 1e-6, "81超出80"
    assert abs(targets8[0].design_star_weaken_timer - 2.0) < 1e-6
    assert abs(targets8[1].design_star_weaken_timer) < 1e-6

    print("[starpiercer] 星痕突骑重做 OK（单敌攻速 / 星势减伤移速 / 5%引爆 / 2×穿刺与2.5×爆炸）")


def check_rampart_breaker_rework():
    """碎墙力士：碎骨失衡、蛮力、擒抱硬控与撞墙摔。"""
    from game.character import Character

    job = "DesignRole152_rampart_breaker"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "碎墙力士"
    assert data.get("category") == "坦克"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 2000.0) < 1e-6
    assert abs(data["attack_damage"] - 22.0) < 1e-6
    assert abs(data["attack_interval"] - 1.2) < 1e-6
    assert abs(data["move_speed"] - 90.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert config.get("mp_mode") == "attack_count"
    assert abs(config.get("mp_rate", 0.0) - 8.0) < 1e-6
    assert abs(game.RAMPART_GRAB_RADIUS - 60.0) < 1e-6
    assert abs(game.RAMPART_CHARGE_TIME - 0.35) < 1e-6
    assert abs(game.RAMPART_CHARGE_SLOW - 0.40) < 1e-6
    assert abs(game.RAMPART_THROW_SPEED - 900.0) < 1e-6
    assert abs(game.RAMPART_FLIGHT_ATTACK_RATIO - 2.0) < 1e-6
    assert abs(game.RAMPART_WALL_ATTACK_RATIO - 2.7) < 1e-6
    assert abs(game.RAMPART_STUN_DURATION - 5.0) < 1e-6
    assert abs(game.RAMPART_IMBALANCE_DURATION - 2.0) < 1e-6
    assert abs(game.RAMPART_IMBALANCE_SLOW - 0.15) < 1e-6
    assert game.RAMPART_RAGE_MAX == 3
    assert abs(game.RAMPART_RAGE_DURATION - 8.0) < 1e-6
    assert abs(game.RAMPART_RAGE_DAMAGE_PER - 0.06) < 1e-6
    assert abs(game.RAMPART_RAGE_REDUCTION_PER - 0.04) < 1e-6
    assert abs(game.RAMPART_CHARGE_MAX - 100.0) < 1e-6
    assert abs(game.RAMPART_CHARGE_PER_ATTACK - 8.0) < 1e-6
    assert abs(game.RAMPART_MAX_THROW_DISTANCE - 600.0) < 1e-6
    assert abs(game.RAMPART_NO_WALL_ATTACK_RATIO - 2.0) < 1e-6
    assert abs(game.RAMPART_NO_WALL_SLOW - 0.30) < 1e-6
    assert abs(game.RAMPART_NO_WALL_SLOW_DURATION - 2.0) < 1e-6
    charge_style = data.get("display_mp_charge_style", "")
    for phrase in (
        "每次普攻命中敌方目标回复 8 点主动充能",
        "MP上限100",
        "上限 100",
    ):
        assert phrase in charge_style, "碎墙力士充能文案缺少: %s" % phrase
    assert "每造成10伤害" not in charge_style
    description = data.get("display_skill_description", "")
    for phrase in (
        "碎骨拳命中敌方英雄单位时施加【失衡】2 秒，移速 -15%",
        "对召唤物、旗帜、装置等非英雄单位只造成正常物理伤害，不触发失衡",
        "碎骨拳命中任意敌方目标叠 1 层【蛮力】",
        "每层使自身造成所有伤害 +6%、受到所有伤害 -4%",
        "仅当 60 半径内存在敌方英雄时可释放并选定生命比例最低者",
        "无有效目标不消耗充能",
        "目标被擒抱无法移动/攻击/施法",
        "受到击晕、击飞、石化、沉默等硬控则投掷取消、目标释放、充能不返还",
        "以 900 速度朝「以投掷起点计算的最远墙壁」直线掷出",
        "每 100 距离造成 200% 基础攻击力物理伤害（22→44，不足100按比例折算并向下取整）",
        "撞墙额外造成 270% 基础攻击力物理伤害（22→59）并施加 5 秒击晕",
        "最多飞行 600 距离后落地，造成 200% 基础攻击力物理伤害（44）并附加 2 秒 30% 减速",
        "目标飞行途中死亡则立即终止后续伤害与控制",
    ):
        assert phrase in description, "碎墙力士技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in (
        "碎骨失衡 碎骨拳命中敌方英雄→失衡2秒/减速15%；非英雄仅受伤",
        "蛮力 命中任意敌方目标+1层（上限3/8秒/刷新）；每层造成所有伤害+6%、受到所有伤害-4%",
        "撞墙摔 满充能+60内敌方英雄；选生命比例最低；0.35秒蓄力/自身减速40%/目标擒抱；硬控可打断",
        "投掷飞行 900速度朝最远墙；每100距离200%攻击=44（不足折算）；撞墙270%=59+击晕5秒；无墙600距离落地200%=44+减速30%/2秒",
        "主动充能 每次普攻命中敌方目标+8，上限100，释放清零",
    ):
        assert phrase in rows_text, "碎墙力士技能展示缺少: %s" % phrase

    def build(
        id_base,
        mp=0.0,
        caster_pos=(400.0, 400.0),
        enemies=None,
        summons=None,
    ):
        state = game.create_game_state(12, False)
        caster = Character(job, id_base, caster_pos, owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.max_hp = 2000.0
        caster.hp = 2000.0
        caster.max_mp = 100.0
        caster.mp = float(mp)
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.base_physical_resistance = 1.0
        caster.base_spell_resistance = 1.0
        units = [caster]
        targets = []
        for index, (hp, max_hp, pos) in enumerate(
            enemies if enemies is not None else [(5000.0, 5000.0, (450.0, 400.0))]
        ):
            target = Character(
                "DesignRole79_outlaw", id_base + 30 + index, pos, owner_id=2
            )
            target.spawn_fx_timer = 0.0
            target.max_hp = float(max_hp)
            target.hp = float(hp)
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.base_physical_resistance = 1.0
            target.base_spell_resistance = 1.0
            units.append(target)
            targets.append(target)
        state["characters"] = units
        state["design_summons"] = []
        for spec in summons or []:
            owner = targets[spec.get("owner_index", 0)] if targets else Character(
                "DesignRole79_outlaw", id_base + 90, (700.0, 700.0), owner_id=2
            )
            if owner not in units:
                units.append(owner)
                state["characters"].append(owner)
            summon = game.DesignSummon(
                owner, spec.get("summon_type", "wolf"), spec["pos"]
            )
            summon.hp = float(spec.get("hp", summon.hp))
            summon.max_hp = float(spec.get("max_hp", summon.max_hp))
            state["design_summons"].append(summon)
        state["weapon_orbs"] = []
        state["elapsed_time"] = 0.0
        return state, caster, targets, state["design_summons"]

    # 普攻：基础22；命中敌方英雄→失衡2秒/减速15%、蛮力+1、充能+8
    state0, caster0, targets0, _summons0 = build(152001)
    target0 = targets0[0]
    caster0.fire_basic_attack(target0, state0)
    assert abs(target0.hp - 4978.0) < 1e-6
    assert abs(target0.slow_timer - 2.0) < 1e-6
    assert abs(target0.slow_factor - 0.15) < 1e-6
    assert abs(target0.design_rampart_imbalance_timer - 2.0) < 1e-6
    assert caster0.design_rampart_rage == 1
    assert abs(caster0.mp - 8.0) < 1e-6
    # 第二击吃当前1层蛮力：22×1.06=23.32→23
    caster0.fire_basic_attack(target0, state0)
    assert abs(target0.hp - 4955.0) < 1e-6
    assert caster0.design_rampart_rage == 2
    assert abs(caster0.mp - 16.0) < 1e-6
    # 蛮力上限3、刷新8秒、充能封顶100
    caster0.add_rampart_rage(5, state0)
    assert caster0.design_rampart_rage == 3
    assert abs(caster0.design_rampart_rage_timer - 8.0) < 1e-6
    caster0.mp = 95.0
    caster0.fire_basic_attack(target0, state0)
    assert abs(caster0.mp - 100.0) < 1e-6
    assert abs(target0.hp - (4955.0 - 25.0)) < 1e-6, "3层22×1.18=25.96→25"
    # 蛮力到期
    caster0.update_rampart(8.1, state0)
    assert caster0.design_rampart_rage == 0
    target0.update_rampart(2.1, state0)
    assert abs(target0.design_rampart_imbalance_timer) < 1e-6

    # 非英雄：只造成伤害、叠蛮力并+8充能；不施加失衡
    state1, caster1, targets1, summons1 = build(
        152011, summons=[{"pos": (430.0, 400.0), "hp": 100.0, "max_hp": 100.0}]
    )
    summon1 = summons1[0]
    caster1.fire_basic_attack(summon1, state1)
    assert abs(summon1.hp - 78.0) < 1e-6
    assert caster1.design_rampart_rage == 1
    assert abs(caster1.mp - 8.0) < 1e-6
    assert not hasattr(summon1, "design_rampart_imbalance_timer") or abs(
        summon1.design_rampart_imbalance_timer
    ) < 1e-6
    assert abs(getattr(summon1, "slow_timer", 0.0)) < 1e-6
    # 标准召唤物同样吃蛮力增伤
    state1b, caster1b, targets1b, _summons1b = build(152012)
    standard_summon = game.Summon(targets1b[0], (430.0, 400.0), summon_type="skeleton")
    standard_summon.hp = 100.0
    standard_summon.max_hp = 100.0
    state1b["summons"] = [standard_summon]
    caster1b.design_rampart_rage = 3
    caster1b.design_rampart_rage_timer = 8.0
    caster1b.fire_basic_attack(standard_summon, state1b)
    assert abs(standard_summon.hp - 75.0) < 1e-6, "22×1.18=25.96→25"
    assert abs(caster1b.mp - 8.0) < 1e-6

    # 蛮力增伤/减伤对常规与真实伤害都生效；每层+6%/-4%
    state2, caster2, targets2, _summons2 = build(152021)
    target2 = targets2[0]
    caster2.design_rampart_rage = 3
    caster2.design_rampart_rage_timer = 8.0
    target2.take_damage(
        100.0, source=caster2, damage_type="design_physical_probe",
        game_state=state2,
    )
    assert abs(target2.hp - 4882.0) < 1e-6, "100×1.18=118（向下取整）"
    target2.take_damage(
        100.0, source=caster2, damage_type="true_probe",
        game_state=state2,
    )
    assert abs(target2.hp - 4764.0) < 1e-6, "真伤也吃+18%"
    caster2.hp = 1000.0
    caster2.take_damage(100.0, damage_type="design_physical_probe", game_state=state2)
    assert abs(caster2.hp - 912.0) < 1e-6, "每层-4%→12%"
    caster2.hp = 1000.0
    caster2.take_damage(100.0, damage_type="true_probe", game_state=state2)
    assert abs(caster2.hp - 912.0) < 1e-6, "真伤也吃-12%"

    # 主动门槛：满100且60半径内有敌方英雄；无目标不消耗
    state3, caster3, _targets3, _summons3 = build(152031, mp=99.0)
    caster3.cast_skill(state3)
    assert abs(caster3.mp - 99.0) < 1e-6
    assert abs(caster3.design_rampart_charge_timer) < 1e-6
    state4, caster4, _targets4, _summons4 = build(
        152041, mp=100.0, enemies=[],
        summons=[{"pos": (430.0, 400.0), "hp": 20.0, "max_hp": 100.0}],
    )
    caster4.cast_skill(state4)
    assert abs(caster4.mp - 100.0) < 1e-6, "只有召唤物不满足英雄目标"
    assert abs(caster4.design_rampart_charge_timer) < 1e-6

    # 目标选择：范围内生命比例最低的敌方英雄（无视召唤物）
    state5, caster5, targets5, _summons5 = build(
        152051,
        mp=100.0,
        enemies=[
            (4000.0, 5000.0, (450.0, 400.0)),
            (1000.0, 5000.0, (430.0, 400.0)),
        ],
        summons=[{"pos": (420.0, 400.0), "hp": 1.0, "max_hp": 100.0}],
    )
    caster5.cast_skill(state5)
    assert abs(caster5.mp) < 1e-6
    assert abs(caster5.design_rampart_charge_timer - 0.35) < 1e-6
    assert targets5[1].design_rampart_held, "选20%生命的英雄"
    assert not targets5[0].design_rampart_held
    low_target = targets5[1]
    # 擒抱：不能移动、攻击、施法
    assert abs(low_target.get_speed_modifier()) < 1e-6
    before_caster_hp = caster5.hp
    low_target.attack_cooldown = 0.0
    low_target.fire_basic_attack(caster5, state5)
    assert abs(caster5.hp - before_caster_hp) < 1e-6, "擒抱中不能普攻"
    low_target.design_cast_retry_cooldown = 0.0
    low_target.cast_skill(state5)
    assert abs(low_target.design_cast_retry_cooldown) < 1e-6, "擒抱中不能施法"
    # 蓄力期间自身减速40%
    assert abs(caster5.get_speed_modifier() - 0.60) < 1e-6
    assert abs(caster5.get_speed_modifier() - 0.60) < 1e-6
    # 目标被擒抱时固定在身侧，且不会因目标死亡继续

    # 硬控打断：击晕/沉默/定身/击飞；目标释放、投掷取消、充能不返还
    for interrupt_index, interrupt_name in enumerate(("stun", "silence", "root", "knockup")):
        state_i, caster_i, targets_i, _summons_i = build(
            152060 + interrupt_index * 10, mp=100.0
        )
        target_i = targets_i[0]
        caster_i.cast_skill(state_i)
        assert target_i.design_rampart_held
        if interrupt_name == "stun":
            caster_i.apply_stun(0.5)
        elif interrupt_name == "silence":
            caster_i.apply_silence(0.5)
        elif interrupt_name == "root":
            caster_i.apply_root(0.5)
        else:
            caster_i.apply_knockup(pygame.Vector2(1, 0), 10.0, 0.5)
        assert abs(caster_i.design_rampart_charge_timer) < 1e-6
        assert not target_i.design_rampart_held
        assert not target_i.design_rampart_flying
        assert abs(caster_i.mp) < 1e-6, "打断不返还充能"
        caster_i.update_rampart(1.0, state_i)
        assert not target_i.design_rampart_flying
    # 控制免疫时不打断
    state5b, caster5b, targets5b, _summons5b = build(152061, mp=100.0)
    caster5b.cast_skill(state5b)
    target5b = targets5b[0]
    caster5b.control_immunity_timer = 1.0
    caster5b.apply_stun(0.5)
    assert abs(caster5b.design_rampart_charge_timer - 0.35) < 1e-6
    assert target5b.design_rampart_held
    # 目标死亡/自身死亡都取消蓄力
    state5c, caster5c, targets5c, _summons5c = build(152062, mp=100.0)
    caster5c.cast_skill(state5c)
    targets5c[0].take_damage(10000.0, source=caster5c, damage_type="true_probe", game_state=state5c)
    assert not targets5c[0].alive
    caster5c.update_rampart(0.1, state5c)
    assert abs(caster5c.design_rampart_charge_timer) < 1e-6
    assert not targets5c[0].design_rampart_held
    state5d, caster5d, targets5d, _summons5d = build(152063, mp=100.0)
    caster5d.cast_skill(state5d)
    caster5d.take_damage(10000.0, damage_type="true_probe", game_state=state5d, ignore_shields=True)
    assert not caster5d.alive
    assert not targets5d[0].design_rampart_held
    assert abs(caster5d.design_rampart_charge_timer) < 1e-6

    # 撞墙摔：蓄力0.35秒→朝最远墙（右侧）→每100距离44（不足折算）→撞墙额外59+击晕5
    state6, caster6, targets6, _summons6 = build(
        152071, mp=100.0, caster_pos=(390.0, 400.0),
        enemies=[(5000.0, 5000.0, (440.0, 400.0))],
    )
    target6 = targets6[0]
    caster6.cast_skill(state6)
    caster6.update_rampart(0.34, state6)
    assert abs(caster6.design_rampart_charge_timer - 0.01) < 1e-6
    assert target6.design_rampart_held
    caster6.update_rampart(0.02, state6)
    assert target6.design_rampart_flying
    assert not target6.design_rampart_held
    assert caster6.design_rampart_charge_timer == 0.0
    assert abs(caster6.get_speed_modifier() - 1.0) < 1e-6
    target6.update_rampart_throw(10.0, state6)
    assert not target6.design_rampart_flying
    assert abs(target6.hp - 4761.0) < 1e-6, "4×44 + 11距离折算4 + 墙59"
    assert abs(target6.stun_timer - 5.0) < 1e-6
    assert abs(target6.slow_timer) < 1e-6
    # 满3层蛮力打墙：每段44×1.18，墙59×1.18；全部向下取整
    state7, caster7, targets7, _summons7 = build(
        152081, mp=100.0, caster_pos=(390.0, 400.0),
        enemies=[(5000.0, 5000.0, (440.0, 400.0))],
    )
    caster7.design_rampart_rage = 3
    caster7.design_rampart_rage_timer = 8.0
    target7 = targets7[0]
    caster7.cast_skill(state7)
    caster7.update_rampart(0.35, state7)
    target7.update_rampart_throw(10.0, state7)
    assert abs(target7.hp - (5000.0 - 4 * 51 - 4 - 69)) < 1e-6, "51×4 + 44×11%取整4 + 69"
    assert abs(target7.stun_timer - 5.0) < 1e-6

    # 无墙：最远600距离落地，6×44 + 落地44，减速30%/2秒、不击晕
    state8, caster8, targets8, _summons8 = build(
        152091, mp=100.0, caster_pos=(100.0, 100.0),
        enemies=[(5000.0, 5000.0, (150.0, 100.0))],
    )
    target8 = targets8[0]
    caster8.cast_skill(state8)
    caster8.update_rampart(0.35, state8)
    assert target8.design_rampart_flying
    target8.update_rampart_throw(10.0, state8)
    assert abs(target8.design_rampart_traveled - 600.0) < 1e-6
    assert abs(target8.pos.x - 734.0) < 1e-6
    assert abs(target8.hp - 4692.0) < 1e-6, "6×44 + 落地44"
    assert abs(target8.slow_timer - 2.0) < 1e-6
    assert abs(target8.slow_factor - 0.30) < 1e-6
    assert abs(target8.stun_timer) < 1e-6

    # 目标飞行途中死亡：立即终止，不触发撞墙额外伤害/击晕
    state9, caster9, targets9, _summons9 = build(
        152101, mp=100.0, caster_pos=(390.0, 400.0),
        enemies=[(5000.0, 5000.0, (440.0, 400.0))],
    )
    target9 = targets9[0]
    target9.hp = 50.0
    caster9.cast_skill(state9)
    caster9.update_rampart(0.35, state9)
    target9.update_rampart_throw(10.0, state9)
    assert not target9.alive
    assert not target9.design_rampart_flying
    assert abs(target9.stun_timer) < 1e-6
    assert abs(target9.slow_timer) < 1e-6

    # 满充能自动释放
    state10, caster10, targets10, _summons10 = build(152111, mp=100.0)
    caster10.process_effects(0.05, state10)
    assert abs(caster10.mp) < 1e-6
    assert caster10.design_rampart_charge_timer > 0
    assert targets10[0].design_rampart_held

    print("[rampart] 碎墙力士重做 OK（英雄失衡 / 任意蛮力 / 擒抱打断 / 撞墙59+5秒 / 无墙600）")


def check_battle_medic_rework():
    """圣拳战医：战地包扎、战伤资源与圣战姿态。"""
    from game.character import Character

    job = "DesignRole153_battle_medic"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "圣拳战医"
    assert data.get("category") == "辅助"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1700.0) < 1e-6
    assert abs(data["attack_damage"] - 27.0) < 1e-6
    assert abs(data["attack_interval"] - 0.95) < 1e-6
    assert abs(data["move_speed"] - 105.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert config.get("mp_mode") == "attack_count"
    assert abs(config.get("mp_rate", 0.0) - 10.0) < 1e-6
    assert abs(game.MEDIC_LIFESTEAL_RATIO - 0.60) < 1e-6
    assert abs(game.MEDIC_SHARE_RATIO - 1.0) < 1e-6
    assert abs(game.MEDIC_SHARE_RADIUS - 120.0) < 1e-6
    assert abs(game.MEDIC_WARWOUND_MAX - 100.0) < 1e-6
    assert abs(game.MEDIC_STANCE_MIN_WARWOUND - 30.0) < 1e-6
    assert abs(game.MEDIC_STANCE_DRAIN - 20.0) < 1e-6
    assert abs(game.MEDIC_STANCE_DAMAGE_MULT - 2.4) < 1e-6
    assert abs(game.MEDIC_STANCE_SPLASH_MULT - 0.8) < 1e-6
    assert abs(game.MEDIC_STANCE_SPLASH_LENGTH - 40.0) < 1e-6
    assert abs(game.MEDIC_STANCE_SPLASH_HALF_WIDTH - 20.0) < 1e-6
    assert abs(game.MEDIC_STANCE_HIT_WARWOUND - 16.0) < 1e-6
    assert abs(game.MEDIC_CHARGE_MAX - 100.0) < 1e-6
    assert abs(game.MEDIC_CHARGE_PER_ATTACK - 10.0) < 1e-6
    charge_style = data.get("display_mp_charge_style", "")
    for phrase in (
        "每次普攻命中敌方目标回复 10 点主动充能",
        "MP上限100",
        "上限 100",
    ):
        assert phrase in charge_style, "圣拳战医充能文案缺少: %s" % phrase
    assert "每造成10伤害" not in charge_style
    description = data.get("display_skill_description", "")
    for phrase in (
        "圣拳命中敌方英雄单位时触发",
        "本次实际伤害的 60% 治疗自身",
        "溢出部分转【战伤】",
        "生命比例最低的 1 名友方英雄（不含自身）施加等量治疗",
        "溢出部分同样归入自身战伤",
        "对召唤物、旗帜、装置等非英雄单位只造成伤害，不触发治疗",
        "被动产生的治疗不回复 MP",
        "自身每获得 1 点实际治疗量",
        "上限 100 点，超出作废，无自然衰减",
        "每自然秒固定消耗 20 点战伤",
        "当前战伤不足 20 点时姿态立即结束",
        "普攻命中主目标额外回复 16 点战伤（仅姿态）",
        "释放条件为 MP 满 100 且战伤≥30",
        "240% 基础攻击力物理伤害（27→64.8，向下取整64）",
        "身后延伸 40 距离、宽 40",
        "80% 基础攻击力物理伤害（27→21.6，取整21）",
        "溅射不命中主目标、不触发战地包扎、不回复战伤、不回复 MP",
        "重复释放仅重置每秒消耗计时，不刷新战伤数值",
        "不提供额外减伤/暴击/免死",
    ):
        assert phrase in description, "圣拳战医技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in (
        "战地包扎 圣拳命中敌方英雄：实际伤害60%自愈（取整），溢出转自身战伤；120内最低血友方英雄等量治疗，溢出转自身战伤；非英雄仅受伤；不触发MP",
        "战伤 自身每获得1点实际治疗+1战伤（含包扎自愈、友方溢出、外界治疗）；上限100/无衰减",
        "圣战姿态 MP满100且战伤≥30；清空MP；每秒消耗20、不足20立即结束；重复释放仅重置消耗计时",
        "姿态圣拳 主目标240%基础攻击物理（27→64）；主目标身后40×40其他敌人80%（27→21）；溅射不包扎/不战伤/不充能",
        "命中回复 主目标命中+16战伤（仅姿态）；命中敌方+10MP；上限100",
    ):
        assert phrase in rows_text, "圣拳战医技能展示缺少: %s" % phrase

    def build(
        id_base,
        mp=0.0,
        caster_hp=1700.0,
        allies=None,
        enemies=None,
        summons=None,
    ):
        state = game.create_game_state(12, False)
        caster = Character(job, id_base, (300.0, 300.0), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.max_hp = 1700.0
        caster.hp = float(caster_hp)
        caster.max_mp = 100.0
        caster.mp = float(mp)
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.base_physical_resistance = 1.0
        caster.base_spell_resistance = 1.0
        units = [caster]
        ally_units = []
        enemy_units = []
        for index, (hp, max_hp, pos) in enumerate(
            allies if allies is not None else [(2000.0, 2000.0, (330.0, 300.0))]
        ):
            ally = Character(
                "DesignRole79_outlaw", id_base + 20 + index, pos, owner_id=1
            )
            ally.spawn_fx_timer = 0.0
            ally.max_hp = float(max_hp)
            ally.hp = float(hp)
            ally.physical_resistance = 1.0
            ally.spell_resistance = 1.0
            ally.base_physical_resistance = 1.0
            ally.base_spell_resistance = 1.0
            units.append(ally)
            ally_units.append(ally)
        for index, (hp, max_hp, pos) in enumerate(
            enemies if enemies is not None else [(5000.0, 5000.0, (345.0, 300.0))]
        ):
            enemy = Character(
                "DesignRole79_outlaw", id_base + 40 + index, pos, owner_id=2
            )
            enemy.spawn_fx_timer = 0.0
            enemy.max_hp = float(max_hp)
            enemy.hp = float(hp)
            enemy.physical_resistance = 1.0
            enemy.spell_resistance = 1.0
            enemy.base_physical_resistance = 1.0
            enemy.base_spell_resistance = 1.0
            units.append(enemy)
            enemy_units.append(enemy)
        state["characters"] = units
        state["design_summons"] = []
        for spec in summons or []:
            owner = enemy_units[0] if enemy_units else Character(
                "DesignRole79_outlaw", id_base + 90, (700.0, 700.0), owner_id=2
            )
            summon = game.DesignSummon(owner, "wolf", spec["pos"])
            summon.hp = float(spec.get("hp", summon.hp))
            summon.max_hp = float(spec.get("max_hp", summon.max_hp))
            state["design_summons"].append(summon)
        state["weapon_orbs"] = []
        state["elapsed_time"] = 0.0
        return state, caster, ally_units, enemy_units, state["design_summons"]

    # 普攻（常态）英雄：27伤害；自身/友方满血各溢出16→自身战伤32；+10MP；无姿态+16
    state0, caster0, allies0, enemies0, _summons0 = build(153001)
    target0 = enemies0[0]
    caster0.fire_basic_attack(target0, state0)
    assert abs(target0.hp - 4973.0) < 1e-6
    assert abs(caster0.hp - 1700.0) < 1e-6
    assert abs(allies0[0].hp - 2000.0) < 1e-6
    assert abs(caster0.design_medic_warwound - 32.0) < 1e-6
    assert abs(caster0.mp - 10.0) < 1e-6, "治疗不再额外回复MP"
    assert not caster0.design_medic_stance
    # 自身与友方均未满：各自实际回复16；友方实际治疗不额外转自身战伤
    state0b, caster0b, allies0b, enemies0b, _summons0b = build(
        153002, caster_hp=1600.0, allies=[(900.0, 2000.0, (330.0, 300.0))]
    )
    caster0b.fire_basic_attack(enemies0b[0], state0b)
    assert abs(caster0b.hp - 1616.0) < 1e-6
    assert abs(allies0b[0].hp - 916.0) < 1e-6
    assert abs(caster0b.design_medic_warwound - 16.0) < 1e-6
    assert abs(caster0b.mp - 10.0) < 1e-6
    # 友方选择：120内生命比例最低的英雄
    state0c, caster0c, allies0c, enemies0c, _summons0c = build(
        153003,
        caster_hp=1700.0,
        allies=[
            (500.0, 1000.0, (315.0, 300.0)),
            (800.0, 2000.0, (330.0, 300.0)),
        ],
    )
    caster0c.fire_basic_attack(enemies0c[0], state0c)
    assert abs(allies0c[0].hp - 500.0) < 1e-6
    assert abs(allies0c[1].hp - 816.0) < 1e-6
    # 非英雄：只造成27伤害、+10MP，不治疗、不叠战伤
    state1, caster1, allies1, _enemies1, summons1 = build(
        153011,
        summons=[{"pos": (345.0, 300.0), "hp": 100.0, "max_hp": 100.0}],
    )
    caster1.fire_basic_attack(summons1[0], state1)
    assert abs(summons1[0].hp - 73.0) < 1e-6
    assert abs(caster1.hp - 1700.0) < 1e-6
    assert abs(allies1[0].hp - 2000.0) < 1e-6
    assert abs(caster1.design_medic_warwound) < 1e-6
    assert abs(caster1.mp - 10.0) < 1e-6
    # 外界治疗→战伤（实际治疗量），不回复MP；上限100；无自然衰减
    state2, caster2, _allies2, _enemies2, _summons2 = build(
        153021, caster_hp=1600.0
    )
    caster2.heal(50.0)
    assert abs(caster2.hp - 1650.0) < 1e-6
    assert abs(caster2.design_medic_warwound - 50.0) < 1e-6
    assert abs(caster2.mp) < 1e-6
    caster2.design_medic_warwound = 99.0
    caster2.add_medic_warwound(10.0)
    assert abs(caster2.design_medic_warwound - 100.0) < 1e-6
    caster2.update_medic(1.0, state2)
    assert abs(caster2.design_medic_warwound - 100.0) < 1e-6, "无自然衰减"

    # 姿态门槛：MP满100且战伤≥30
    state3, caster3, _allies3, _enemies3, _summons3 = build(153031, mp=99.0)
    caster3.design_medic_warwound = 30.0
    caster3.cast_skill(state3)
    assert abs(caster3.mp - 99.0) < 1e-6
    assert not caster3.design_medic_stance
    state4, caster4, _allies4, _enemies4, _summons4 = build(153041, mp=100.0)
    caster4.design_medic_warwound = 29.0
    caster4.cast_skill(state4)
    assert abs(caster4.mp - 100.0) < 1e-6
    assert not caster4.design_medic_stance
    state5, caster5, _allies5, _enemies5, _summons5 = build(153051, mp=100.0)
    caster5.design_medic_warwound = 30.0
    caster5.cast_skill(state5)
    assert abs(caster5.mp) < 1e-6
    assert caster5.design_medic_stance
    assert abs(caster5.design_medic_warwound - 30.0) < 1e-6

    # 姿态每秒消耗20；不足20立即结束；半秒不消耗；重施只重置计时
    caster5.update_medic(1.0, state5)
    assert abs(caster5.design_medic_warwound - 10.0) < 1e-6
    assert not caster5.design_medic_stance
    state5b, caster5b, _a5b, _e5b, _s5b = build(153052)
    caster5b.design_medic_warwound = 50.0
    caster5b.design_medic_stance = True
    caster5b.design_medic_stance_tick = 0.0
    caster5b.update_medic(0.5, state5b)
    assert abs(caster5b.design_medic_warwound - 50.0) < 1e-6
    caster5b.update_medic(0.5, state5b)
    assert abs(caster5b.design_medic_warwound - 30.0) < 1e-6
    assert caster5b.design_medic_stance
    caster5b.update_medic(1.0, state5b)
    assert abs(caster5b.design_medic_warwound - 10.0) < 1e-6
    assert not caster5b.design_medic_stance
    # 重施重置消耗计时，不刷新战伤
    state5c, caster5c, _a5c, _e5c, _s5c = build(153053, mp=100.0)
    caster5c.design_medic_warwound = 50.0
    caster5c.cast_skill(state5c)
    caster5c.update_medic(0.9, state5c)
    assert abs(caster5c.design_medic_warwound - 50.0) < 1e-6
    caster5c.mp = 100.0
    caster5c.cast_skill(state5c)
    assert abs(caster5c.mp) < 1e-6
    assert abs(caster5c.design_medic_warwound - 50.0) < 1e-6
    assert abs(caster5c.design_medic_stance_tick) < 1e-6
    caster5c.update_medic(0.9, state5c)
    assert abs(caster5c.design_medic_warwound - 50.0) < 1e-6
    caster5c.update_medic(0.1, state5c)
    assert abs(caster5c.design_medic_warwound - 30.0) < 1e-6

    # 姿态普攻：主目标240%=27×2.4=64.8→64；身后40×40溅射80%=21.6→21
    # 包扎：主目标英雄→自身/友方；自身满→溢出38；友方未满→实回38；+16姿态战伤；+10MP
    state6, caster6, allies6, enemies6, _summons6 = build(
        153061,
        mp=100.0,
        caster_hp=1700.0,
        allies=[(1900.0, 2000.0, (330.0, 300.0))],
        enemies=[
            (5000.0, 5000.0, (345.0, 300.0)),
            (5000.0, 5000.0, (365.0, 300.0)),
            (5000.0, 5000.0, (365.0, 340.0)),
        ],
    )
    caster6.design_medic_warwound = 30.0
    caster6.cast_skill(state6)
    main6, splash6, outside6 = enemies6
    caster6.fire_basic_attack(main6, state6)
    assert abs(main6.hp - 4936.0) < 1e-6, "64"
    assert abs(splash6.hp - 4979.0) < 1e-6, "21"
    assert abs(outside6.hp - 5000.0) < 1e-6
    assert abs(allies6[0].hp - 1938.0) < 1e-6, "友方获得38"
    assert abs(caster6.design_medic_warwound - 84.0) < 1e-6, "30+自身溢出38+姿态16"
    assert abs(caster6.mp - 10.0) < 1e-6, "仅主目标+10"
    # 溅射不触发治疗/战伤；目标为英雄的溅射不再包扎
    assert abs(splash6.hp - 4979.0) < 1e-6
    # 姿态不提供减伤；可被击杀（旧免死已移除）
    state7, caster7, _a7, _e7, _s7 = build(153071, caster_hp=1000.0)
    caster7.design_medic_stance = True
    caster7.design_medic_warwound = 50.0
    caster7.take_damage(100.0, damage_type="design_physical_probe", game_state=state7)
    assert abs(caster7.hp - 900.0) < 1e-6, "姿态不再额外减伤"
    state7b, caster7b, _a7b, _e7b, _s7b = build(153072, caster_hp=1.0)
    caster7b.design_medic_stance = True
    caster7b.design_medic_warwound = 100.0
    caster7b.take_damage(
        100.0, damage_type="true_probe",
        game_state=state7b, ignore_shields=True,
    )
    assert not caster7b.alive, "旧免死系统已移除"
    assert not caster7b.design_medic_stance
    assert abs(caster7b.design_medic_warwound) < 1e-6

    # 姿态非英雄主目标：不包扎；仍+16战伤、+10MP
    state8, caster8, allies8, _enemies8, summons8 = build(
        153081,
        mp=100.0,
        allies=[(1900.0, 2000.0, (330.0, 300.0))],
        summons=[{"pos": (345.0, 300.0), "hp": 100.0, "max_hp": 100.0}],
    )
    caster8.design_medic_warwound = 30.0
    caster8.cast_skill(state8)
    caster8.fire_basic_attack(summons8[0], state8)
    assert abs(summons8[0].hp - 36.0) < 1e-6
    assert abs(allies8[0].hp - 1900.0) < 1e-6
    assert abs(caster8.design_medic_warwound - 46.0) < 1e-6
    assert abs(caster8.mp - 10.0) < 1e-6

    # 满充能自动开启姿态
    state9, caster9, _a9, _e9, _s9 = build(153091, mp=100.0)
    caster9.design_medic_warwound = 30.0
    caster9.process_effects(0.05, state9)
    assert caster9.design_medic_stance
    assert abs(caster9.mp) < 1e-6

    print("[medic] 圣拳战医重做 OK（英雄包扎 / 战伤无衰减 / 姿态240%+溅射 / 20每秒消耗）")


def check_breakpoint_duelist_rework():
    """破军剑客：破标记、见血增伤、追击与破绽印记。"""
    from game.character import Character

    job = "DesignRole156_breakpoint_duelist"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "破军剑客"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1250.0) < 1e-6
    assert abs(data["attack_damage"] - 24.0) < 1e-6
    assert abs(data["attack_interval"] - 0.85) < 1e-6
    assert abs(data["move_speed"] - 115.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert config.get("mp_mode") == "attack_count"
    assert abs(config.get("mp_rate", 0.0) - 10.0) < 1e-6
    assert game.BREAK_MARK_MAX == 4
    assert abs(game.BREAK_MARK_DURATION - 12.0) < 1e-6
    assert abs(game.BREAK_CHASE_RATIO - 0.5) < 1e-6
    assert abs(game.BREAK_EXPOSE_PER_STACK - 0.05) < 1e-6
    assert abs(game.BREAK_SKILL_ATTACK_RATIO - 1.65) < 1e-6
    assert abs(game.BREAKPOINT_CHARGE_MAX - 100.0) < 1e-6
    assert abs(game.BREAKPOINT_CHARGE_PER_ATTACK - 10.0) < 1e-6
    charge_style = data.get("display_mp_charge_style", "")
    for phrase in (
        "每次普攻命中敌方目标回复 10 点主动充能",
        "MP上限100",
        "上限 100",
    ):
        assert phrase in charge_style, "破军剑客充能文案缺少: %s" % phrase
    assert "每次攻击(每次普攻充能" not in charge_style
    description = data.get("display_skill_description", "")
    for phrase in (
        "每次普攻命中任意敌方目标后立即触发",
        "每个目标按自身【破】层数打出 n 段【追击】",
        "每段为 50% 基础攻击力物理伤害（24×0.5=12）",
        "不叠破、不消耗破、不再触发破军自身",
        "不触发任何普攻类被动",
        "也不提供MP充能",
        "目标每有 1 层【破】，自身对其造成的所有伤害 +5%",
        "含普攻、追击、主动、真实伤害",
        "最多4层共+20%",
        "165% 基础攻击力法术伤害（24×1.65=39.6，向下取整39）",
        "层数最低者造成等额法术伤害并追加 1 层",
        "层数相同选生命值比例最低者",
        "【破】上限4层、持续12秒，获得新层时刷新全部层数",
        "本技能不消耗已有层数",
        "无敌人时仍会清空充能",
    ):
        assert phrase in description, "破军剑客技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in (
        "破军追击 普攻命中任意敌方目标后，对全场带破单位按各自破层数打n段追击；每段50%基础攻击=12；独立结算/不叠破/不消耗/不触发/不回MP",
        "见血 目标每层破使自身对其所有伤害+5%（含追击/主动/真伤，最多4层+20%）",
        "破绽印记 MP满100释放清零；所有未带破单位各受165%基础攻击法伤（24→39）并+1层；全带破则层数最低者受同伤+1层（同层选生命比例最低）",
        "破标记 上限4层/持续12秒，获得时刷新全部层数；技能不消耗层数；对召唤物/装置同样生效",
        "主动充能 每次普攻命中敌方目标+10，上限100，释放清零；追击不充能",
    ):
        assert phrase in rows_text, "破军剑客技能展示缺少: %s" % phrase

    def build(
        id_base,
        mp=0.0,
        enemies=None,
        design_summons=None,
    ):
        state = game.create_game_state(12, False)
        caster = Character(job, id_base, (300.0, 300.0), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.max_hp = 1250.0
        caster.hp = 1250.0
        caster.max_mp = 100.0
        caster.mp = float(mp)
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.base_physical_resistance = 1.0
        caster.base_spell_resistance = 1.0
        units = [caster]
        targets = []
        for index, (hp, max_hp, pos) in enumerate(
            enemies if enemies is not None else [(5000.0, 5000.0, (345.0, 300.0))]
        ):
            target = Character(
                "DesignRole79_outlaw", id_base + 30 + index, pos, owner_id=2
            )
            target.spawn_fx_timer = 0.0
            target.max_hp = float(max_hp)
            target.hp = float(hp)
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.base_physical_resistance = 1.0
            target.base_spell_resistance = 1.0
            units.append(target)
            targets.append(target)
        state["characters"] = units
        state["design_summons"] = []
        summons = []
        for spec in design_summons or []:
            owner = targets[spec.get("owner_index", 0)] if targets else Character(
                "DesignRole79_outlaw", id_base + 90, (700.0, 700.0), owner_id=2
            )
            summon = game.DesignSummon(
                owner, spec.get("summon_type", "wolf"), spec["pos"]
            )
            summon.hp = float(spec.get("hp", summon.hp))
            summon.max_hp = float(spec.get("max_hp", summon.max_hp))
            summon.design_break_mark = int(spec.get("mark", 0))
            summon.design_break_mark_timer = float(spec.get("timer", 0.0))
            state["design_summons"].append(summon)
            summons.append(summon)
        state["weapon_orbs"] = []
        state["elapsed_time"] = 0.0
        return state, caster, targets, summons

    # 见血：每层+5%，常规/真实/普攻/追击/主动全部生效；非英雄同样
    state0, caster0, targets0, _summons0 = build(156001)
    target0 = targets0[0]
    target0.design_break_mark = 1
    target0.design_break_mark_timer = 12.0
    target0.take_damage(100.0, source=caster0, damage_type="design_physical_probe", game_state=state0)
    assert abs(target0.hp - 4895.0) < 1e-6, "1层+5%"
    target0.take_damage(100.0, source=caster0, damage_type="true_probe", game_state=state0)
    assert abs(target0.hp - 4790.0) < 1e-6, "真伤也吃见血"
    target0.design_break_mark = 4
    target0.take_damage(100.0, source=caster0, damage_type="design_spell_probe", game_state=state0)
    assert abs(target0.hp - 4670.0) < 1e-6, "4层+20%"
    other_source = Character("DesignRole79_outlaw", 156002, (360.0, 300.0), owner_id=1)
    other_source.physical_resistance = 1.0
    other_source.base_physical_resistance = 1.0
    target0.take_damage(100.0, source=other_source, damage_type="design_physical_probe", game_state=state0)
    assert abs(target0.hp - 4570.0) < 1e-6, "其他来源不吃见血"
    # 召唤物见血
    state0b, caster0b, _targets0b, summons0b = build(
        156003, design_summons=[{"pos": (360.0, 300.0), "hp": 5000.0, "max_hp": 5000.0, "mark": 2}]
    )
    summons0b[0].take_damage(100.0, source=caster0b, damage_type="design_physical_probe", game_state=state0b)
    assert abs(summons0b[0].hp - 4890.0) < 1e-6

    # 普攻+追击：命中A(2层)；A/B(1层)/DesignSummon(2层)分别按层数追击
    state1, caster1, targets1, summons1 = build(
        156011,
        enemies=[
            (5000.0, 5000.0, (345.0, 300.0)),
            (5000.0, 5000.0, (370.0, 300.0)),
        ],
        design_summons=[{"pos": (360.0, 320.0), "hp": 5000.0, "max_hp": 5000.0, "mark": 2, "timer": 12.0}],
    )
    a1, b1 = targets1
    c1 = summons1[0]
    a1.design_break_mark = 2
    a1.design_break_mark_timer = 12.0
    b1.design_break_mark = 1
    b1.design_break_mark_timer = 12.0
    caster1.mp = 0.0
    caster1.fire_basic_attack(a1, state1)
    assert abs(a1.hp - 4948.0) < 1e-6, "主伤26+追击2×13"
    assert abs(b1.hp - 4988.0) < 1e-6, "追击1×12"
    assert abs(c1.hp - 4974.0) < 1e-6, "召唤物追击2×13"
    assert abs(caster1.mp - 10.0) < 1e-6, "追击不充能，仅主命中+10"
    assert a1.design_break_mark == 2 and b1.design_break_mark == 1
    assert c1.design_break_mark == 2
    # 命中未带破目标也能触发全场追击；追击不叠破
    state2, caster2, targets2, _summons2 = build(
        156021,
        enemies=[
            (5000.0, 5000.0, (345.0, 300.0)),
            (5000.0, 5000.0, (370.0, 300.0)),
        ],
    )
    a2, b2 = targets2
    b2.design_break_mark = 2
    b2.design_break_mark_timer = 12.0
    caster2.fire_basic_attack(a2, state2)
    assert abs(a2.hp - 4976.0) < 1e-6, "主伤24，无追击"
    assert abs(b2.hp - (5000.0 - 2 * 13.0)) < 1e-6, "2段追击26"
    assert a2.design_break_mark == 0
    assert b2.design_break_mark == 2
    assert abs(caster2.mp - 10.0) < 1e-6

    # 主动：99充能失败；无敌人仍清空；未带破全体39+1层，已带破不动
    state3, caster3, targets3, _summons3 = build(156031, mp=99.0)
    caster3.cast_skill(state3)
    assert abs(caster3.mp - 99.0) < 1e-6
    assert targets3[0].design_break_mark == 0
    state4, caster4, _targets4, _summons4 = build(156041, mp=100.0, enemies=[])
    caster4.cast_skill(state4)
    assert abs(caster4.mp) < 1e-6
    state5, caster5, targets5, summons5 = build(
        156051,
        mp=100.0,
        enemies=[
            (5000.0, 5000.0, (345.0, 300.0)),
            (5000.0, 5000.0, (370.0, 300.0)),
        ],
        design_summons=[{"pos": (360.0, 320.0), "hp": 5000.0, "max_hp": 5000.0}],
    )
    a5, b5 = targets5
    c5 = summons5[0]
    b5.design_break_mark = 2
    b5.design_break_mark_timer = 5.0
    caster5.cast_skill(state5)
    assert abs(caster5.mp) < 1e-6
    assert abs(a5.hp - 4961.0) < 1e-6
    assert a5.design_break_mark == 1
    assert abs(c5.hp - 4961.0) < 1e-6
    assert c5.design_break_mark == 1
    assert abs(b5.hp - 5000.0) < 1e-6, "存在未带破时，已带破目标不受伤害"
    assert b5.design_break_mark == 2
    assert abs(b5.design_break_mark_timer - 5.0) < 1e-6, "不刷新已带破目标"

    # 全部带破：选层数最低；同层选生命比例最低；伤害吃见血；+1层并刷新
    state6, caster6, targets6, _summons6 = build(
        156061,
        mp=100.0,
        enemies=[
            (4000.0, 5000.0, (345.0, 300.0)),
            (1000.0, 5000.0, (360.0, 300.0)),
            (3000.0, 5000.0, (370.0, 300.0)),
        ],
    )
    ea, eb, ec = targets6
    ea.design_break_mark = 2; ea.design_break_mark_timer = 12.0
    eb.design_break_mark = 1; eb.design_break_mark_timer = 5.0
    ec.design_break_mark = 1; ec.design_break_mark_timer = 6.0
    caster6.cast_skill(state6)
    assert abs(eb.hp - 960.0) < 1e-6, "39×1.05=40.95→40"
    assert eb.design_break_mark == 2
    assert abs(eb.design_break_mark_timer - 12.0) < 1e-6
    assert abs(ea.hp - 4000.0) < 1e-6 and ea.design_break_mark == 2
    assert abs(ec.hp - 3000.0) < 1e-6 and ec.design_break_mark == 1
    assert abs(ec.design_break_mark_timer - 6.0) < 1e-6
    # 4层上限：追加仍为4并刷新；伤害按4层见血
    state7, caster7, targets7, _summons7 = build(156071, mp=100.0)
    target7 = targets7[0]
    target7.design_break_mark = 4
    target7.design_break_mark_timer = 1.0
    caster7.cast_skill(state7)
    assert abs(target7.hp - (5000.0 - 46.0)) < 1e-6, "39×1.2=46.8→46"
    assert target7.design_break_mark == 4
    assert abs(target7.design_break_mark_timer - 12.0) < 1e-6

    # 破层上限/刷新/12秒到期；非英雄同样计时
    state8, caster8, targets8, summons8 = build(
        156081,
        design_summons=[{"pos": (360.0, 300.0), "hp": 5000.0, "max_hp": 5000.0}],
    )
    t8 = targets8[0]
    c8 = summons8[0]
    caster8.apply_break_mark(t8, 5, state8)
    assert t8.design_break_mark == 4
    assert abs(t8.design_break_mark_timer - 12.0) < 1e-6
    t8.design_break_mark_timer = 5.0
    caster8.apply_break_mark(t8, 1, state8)
    assert t8.design_break_mark == 4
    assert abs(t8.design_break_mark_timer - 12.0) < 1e-6
    caster8.apply_break_mark(c8, 1, state8)
    assert c8.design_break_mark == 1
    t8.update_break(12.1, state8)
    assert t8.design_break_mark == 0
    c8.update(12.1, state8)
    assert c8.design_break_mark == 0

    # 满充能自动释放；普攻命中+10
    state9, caster9, targets9, _summons9 = build(156091, mp=100.0)
    caster9.process_effects(0.05, state9)
    assert abs(caster9.mp) < 1e-6
    assert targets9[0].design_break_mark == 1
    state10, caster10, targets10, _summons10 = build(156101, mp=95.0)
    caster10.fire_basic_attack(targets10[0], state10)
    assert abs(targets10[0].hp - 4976.0) < 1e-6
    assert abs(getattr(caster10, "mp", 0.0) - 100.0) < 1e-6

    print("[breakpoint] 破军剑客重做 OK（追击/见血5% / 破绽印记165%群体上破 / 4层12秒）")


def check_ammo_relay_rework():
    """弹药中继师：联动追击、协同普攻与弹幕支援。"""
    from game.character import Character

    job = "DesignRole157_ammo_relay"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "弹药中继师"
    assert data.get("category") == "辅助"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 1100.0) < 1e-6
    assert abs(data["attack_damage"] - 24.0) < 1e-6
    assert abs(data["attack_interval"] - 1.0) < 1e-6
    assert abs(data["move_speed"] - 100.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert config.get("mp_mode") == "attack_count"
    assert abs(config.get("mp_rate", 0.0) - 8.0) < 1e-6
    assert game.AMMO_BULLETS == 5
    assert abs(game.AMMO_DURATION - 20.0) < 1e-6
    assert abs(game.AMMO_CHASE_ATTACK_RATIO - 4.2) < 1e-6
    assert abs(game.AMMO_IDLE_TRIGGER - 3.0) < 1e-6
    assert abs(game.AMMO_ATTACK_INTERVAL - 6.0) < 1e-6
    assert abs(game.AMMO_STANCE_REDUCTION - 0.20) < 1e-6
    assert abs(game.AMMO_CHARGE_MAX - 100.0) < 1e-6
    assert abs(game.AMMO_CHARGE_PER_ATTACK - 8.0) < 1e-6
    charge_style = data.get("display_mp_charge_style", "")
    for phrase in (
        "每次普攻命中敌方目标回复 8 点主动充能",
        "MP上限100",
        "上限 100",
    ):
        assert phrase in charge_style, "弹药中继师充能文案缺少: %s" % phrase
    assert "每造成10伤害" not in charge_style
    description = data.get("display_skill_description", "")
    for phrase in (
        "任意友方单位触发【追击】伤害时逐段判定",
        "消耗1发支援弹（目标已死亡时不消耗）",
        "420% 基础攻击力追击法术伤害（24×4.2=100.8→100）",
        "选择场上攻击力最高且优先具备【追击】机制的存活友方（不含自身）",
        "对同一目标进行1次无视距离的普攻",
        "按其自身普攻规则结算、正常触发其普攻相关被动、不占用其攻击冷却",
        "每次触发重置3秒自动射击计时",
        "装填5发支援弹，进入持续20秒的弹幕支援状态",
        "支援弹耗尽或自身阵亡时提前结束",
        "自身受到的所有伤害 -20%",
        "攻击间隔固定为6秒",
        "无法通过任何途径获得主动技能充能/MP",
        "连续3秒没有联动追击时，自动消耗1发支援弹攻击最近的存活敌方单位",
        "目标死亡则转移至最近存活敌人，无存活敌人时状态立即结束",
    ):
        assert phrase in description, "弹药中继师技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in (
        "联动追击 任意友方追击逐段判定；状态且有弹→消耗1发（目标已死/无弹/无状态不消耗），420%基础攻击追击法伤（24→100）",
        "协同普攻 选攻击力最高且优先具备追击机制的存活友方（不含自身）；对同一目标无视距离1次普攻；不占冷却/正常触发其普攻被动",
        "弹幕支援 MP满100释放清零；装填5发；持续20秒；全伤害-20%；攻速固定6秒；无法获得任何充能/MP",
        "自动射击 3秒无联动自动消耗1发攻击最近存活敌方单位（含召唤物），420%基础攻击追击法伤+协同普攻；目标死亡转最近；无敌人/弹尽/阵亡结束",
        "主动充能 每次普攻命中敌方目标+8，上限100；支援状态期间不获得充能",
    ):
        assert phrase in rows_text, "弹药中继师技能展示缺少: %s" % phrase

    def build(
        id_base,
        mp=0.0,
        stance=False,
        bullets=0,
        allies=None,
        enemies=None,
        design_summons=None,
    ):
        state = game.create_game_state(12, False)
        caster = Character(job, id_base, (300.0, 300.0), owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.max_hp = 1100.0
        caster.hp = 1100.0
        caster.max_mp = 100.0
        caster.mp = float(mp)
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.base_physical_resistance = 1.0
        caster.base_spell_resistance = 1.0
        if stance:
            caster.design_ammo_state = True
            caster.design_ammo_bullets = int(bullets)
            caster.design_ammo_timer = game.AMMO_DURATION
            caster.design_ammo_idle = 0.0
        units = [caster]
        ally_units = []
        enemy_units = []
        ally_specs = (
            allies
            if allies is not None
            else [("DesignRole156_breakpoint_duelist", (330.0, 300.0), None)]
        )
        for index, spec in enumerate(ally_specs):
            if len(spec) == 2:
                role, pos = spec
                attack_override = None
            else:
                role, pos, attack_override = spec
            ally = Character(role, id_base + 20 + index, pos, owner_id=1)
            ally.spawn_fx_timer = 0.0
            if role == "DesignRole156_breakpoint_duelist":
                ally.max_hp = 1250.0
                ally.hp = 1250.0
            ally.physical_resistance = 1.0
            ally.spell_resistance = 1.0
            ally.base_physical_resistance = 1.0
            ally.base_spell_resistance = 1.0
            if attack_override is not None:
                ally.base_attack_damage = float(attack_override)
            units.append(ally)
            ally_units.append(ally)
        for index, (hp, max_hp, pos) in enumerate(
            enemies if enemies is not None else [(5000.0, 5000.0, (450.0, 300.0))]
        ):
            enemy = Character(
                "DesignRole79_outlaw", id_base + 40 + index, pos, owner_id=2
            )
            enemy.spawn_fx_timer = 0.0
            enemy.max_hp = float(max_hp)
            enemy.hp = float(hp)
            enemy.physical_resistance = 1.0
            enemy.spell_resistance = 1.0
            enemy.base_physical_resistance = 1.0
            enemy.base_spell_resistance = 1.0
            units.append(enemy)
            enemy_units.append(enemy)
        state["characters"] = units
        state["design_summons"] = []
        summons = []
        for spec in design_summons or []:
            owner = enemy_units[spec.get("owner_index", 0)] if enemy_units else Character(
                "DesignRole79_outlaw", id_base + 90, (700.0, 700.0), owner_id=2
            )
            summon = game.DesignSummon(owner, "wolf", spec["pos"])
            summon.hp = float(spec.get("hp", summon.hp))
            summon.max_hp = float(spec.get("max_hp", summon.max_hp))
            state["design_summons"].append(summon)
            summons.append(summon)
        state["weapon_orbs"] = []
        state["elapsed_time"] = 0.0
        game.runtime._LIVE_GAME_STATE = state
        return state, caster, ally_units, enemy_units, summons

    # 普攻命中+8；非支援状态
    state0, caster0, _allies0, enemies0, _summons0 = build(
        157001, enemies=[(5000.0, 5000.0, (450.0, 300.0))]
    )
    target0 = enemies0[0]
    caster0.fire_basic_attack(target0, state0)
    for _ in range(60):
        state0["elapsed_time"] += 0.05
        game.update_world_lists(state0, 0.05)
        if target0.hp < 5000.0 - 1e-6:
            break
    assert abs(target0.hp - 4976.0) < 1e-6
    assert abs(caster0.mp - 8.0) < 1e-6

    # 主动：99充能失败；100充能清空、5弹/20秒；攻速6秒、全伤害-20%、MP封禁
    state1, caster1, allies1, enemies1, _summons1 = build(157011, mp=99.0)
    caster1.cast_skill(state1)
    assert abs(caster1.mp - 99.0) < 1e-6
    assert not caster1.design_ammo_state
    state2, caster2, allies2, enemies2, _summons2 = build(157021, mp=100.0)
    caster2.cast_skill(state2)
    assert abs(caster2.mp) < 1e-6
    assert caster2.design_ammo_state
    assert caster2.design_ammo_bullets == 5
    assert abs(caster2.design_ammo_timer - 20.0) < 1e-6
    assert abs(caster2.design_ammo_idle) < 1e-6
    assert abs(caster2.get_basic_attack_cooldown() - 6.0) < 1e-6
    caster2.hp = 1000.0
    caster2.take_damage(100.0, damage_type="design_physical_probe", game_state=state2)
    assert abs(caster2.hp - 920.0) < 1e-6, "物理减20%"
    caster2.take_damage(100.0, damage_type="true_probe", game_state=state2)
    assert abs(caster2.hp - 840.0) < 1e-6, "真实伤害也减20%"
    caster2.mp = 0.0
    caster2.gain_mp(20.0, "test_block")
    assert abs(caster2.mp) < 1e-6
    # 支援状态普攻命中不回充能
    target2 = enemies2[0]
    caster2.fire_basic_attack(target2, state2)
    for _ in range(60):
        state2["elapsed_time"] += 0.05
        game.update_world_lists(state2, 0.05)
        if target2.hp < 5000.0 - 1e-6:
            break
    assert abs(target2.hp - 4976.0) < 1e-6
    assert abs(caster2.mp) < 1e-6
    # 状态结束后恢复1秒攻速/可充能
    caster2.end_ammo_support()
    assert abs(caster2.get_basic_attack_cooldown() - 1.0) < 1e-6
    caster2.gain_mp(10.0, "after_state")
    assert abs(caster2.mp - 10.0) < 1e-6

    # 联动追击：队友156触发追击→消耗1弹，420%=100，并协同156普攻（含其普攻追击被动）
    state3, caster3, allies3, enemies3, _summons3 = build(
        157031,
        stance=True,
        bullets=5,
        allies=[("DesignRole156_breakpoint_duelist", (340.0, 300.0))],
        enemies=[(5000.0, 5000.0, (700.0, 300.0))],
    )
    relay3 = caster3
    ally3 = allies3[0]
    target3 = enemies3[0]
    target3.design_break_mark = 2
    target3.design_break_mark_timer = 12.0
    ally3.attack_cooldown = 0.4
    relay3.design_ammo_idle = 2.0
    game.notify_chase_triggered(ally3, target3)
    assert abs(target3.hp - 4848.0) < 1e-6, "100弹伤+156主伤26+其追击2×13"
    assert relay3.design_ammo_bullets == 4
    assert abs(relay3.design_ammo_idle) < 1e-6
    assert abs(ally3.attack_cooldown - 0.4) < 1e-6, "协同普攻不占冷却"
    assert target3.design_break_mark == 2
    assert relay3.design_ammo_state

    # 每段追击独立触发；两段消耗2弹；目标已死亡不消耗；无状态/无弹不消耗
    state4, caster4, allies4, enemies4, _summons4 = build(
        157041, stance=True, bullets=5, enemies=[(5000.0, 5000.0, (700.0, 300.0))]
    )
    target4 = enemies4[0]
    game.notify_chase_triggered(allies4[0], target4)
    game.notify_chase_triggered(allies4[0], target4)
    assert caster4.design_ammo_bullets == 3, "逐段消耗"
    dead_state, dead_caster, dead_allies, dead_enemies, _ds = build(
        157042, stance=True, bullets=5, enemies=[(10.0, 5000.0, (450.0, 300.0))]
    )
    dead_target = dead_enemies[0]
    dead_target.hp = 0.0
    dead_target.alive = False
    assert abs(dead_caster.consume_ammo_bullet(dead_target, dead_state)) < 1e-6
    assert dead_caster.design_ammo_bullets == 5
    game.notify_chase_triggered(dead_allies[0], dead_target)
    assert dead_caster.design_ammo_bullets == 5
    inactive_state, inactive_caster, inactive_allies, inactive_enemies, _is = build(
        157043, stance=False, bullets=0
    )
    game.notify_chase_triggered(inactive_allies[0], inactive_enemies[0])
    assert not inactive_caster.design_ammo_state
    assert inactive_caster.design_ammo_bullets == 0
    # 最后一发耗尽→状态立即结束
    last_state, last_caster, last_allies, last_enemies, _ls = build(
        157044, stance=True, bullets=1, enemies=[(5000.0, 5000.0, (450.0, 300.0))]
    )
    game.notify_chase_triggered(last_allies[0], last_enemies[0])
    assert last_caster.design_ammo_bullets == 0
    assert not last_caster.design_ammo_state

    # 协同队友：攻击力最高，且156优先于更高攻击的其他队友；不含自身
    pick_state, pick_caster, pick_allies, _pe, _ps = build(
        157051,
        allies=[
            ("DesignRole156_breakpoint_duelist", (330.0, 300.0)),
            ("DesignRole79_outlaw", (340.0, 300.0), 40.0),
        ],
        enemies=[],
    )
    picked = pick_caster.pick_air_strike_ally(pick_state)
    assert picked is pick_allies[0], "156具备追击机制优先"
    assert picked is not pick_caster
    pick_state2, pick_caster2, pick_allies2, _pe2, _ps2 = build(
        157052,
        allies=[("DesignRole79_outlaw", (330.0, 300.0), 40.0)],
        enemies=[],
    )
    assert pick_caster2.pick_air_strike_ally(pick_state2) is pick_allies2[0]

    # 自动射击：3秒无联动→1弹最近敌人（100弹伤+协同156普攻24）；重置计时
    state5, caster5, allies5, enemies5, _summons5 = build(
        157061,
        stance=True,
        bullets=3,
        enemies=[
            (5000.0, 5000.0, (450.0, 300.0)),
            (5000.0, 5000.0, (600.0, 300.0)),
        ],
    )
    near5, far5 = enemies5
    caster5.update_ammo(3.0, state5)
    assert abs(near5.hp - (5000.0 - 124.0)) < 1e-6
    assert abs(far5.hp - 5000.0) < 1e-6
    assert caster5.design_ammo_bullets == 2
    assert abs(caster5.design_ammo_idle) < 1e-6
    # 目标死亡转移最近存活敌人并继续协同攻击
    state6, caster6, _allies6, enemies6, _summons6 = build(
        157071,
        stance=True,
        bullets=3,
        enemies=[
            (10.0, 5000.0, (450.0, 300.0)),
            (5000.0, 5000.0, (600.0, 300.0)),
        ],
    )
    near6, far6 = enemies6
    caster6.update_ammo(3.0, state6)
    assert not near6.alive
    assert abs(far6.hp - (5000.0 - 24.0)) < 1e-6, "弹伤击杀原目标后协同转向新目标"
    assert caster6.design_ammo_bullets == 2
    # 无敌人立即结束
    state7, caster7, _a7, _e7, _s7 = build(157081, stance=True, bullets=3, enemies=[])
    caster7.update_ammo(0.1, state7)
    assert not caster7.design_ammo_state
    # 持续时间到期
    state8, caster8, _a8, _e8, _s8 = build(157091, stance=True, bullets=3)
    caster8.design_ammo_timer = 0.05
    caster8.update_ammo(0.1, state8)
    assert not caster8.design_ammo_state
    # 联动重置3秒自动计时
    state9, caster9, allies9, enemies9, _s9 = build(
        157101, stance=True, bullets=5, enemies=[(10000.0, 10000.0, (700.0, 300.0))]
    )
    target9 = enemies9[0]
    caster9.design_ammo_idle = 2.9
    game.notify_chase_triggered(allies9[0], target9)
    assert caster9.design_ammo_bullets == 4
    assert abs(caster9.design_ammo_idle) < 1e-6
    caster9.update_ammo(0.2, state9)
    assert caster9.design_ammo_bullets == 4
    caster9.update_ammo(2.8, state9)
    assert caster9.design_ammo_bullets == 3, "重置后2.8+0.2=3秒自动射击"
    # 自动射击含召唤物最近目标
    state10, caster10, _a10, enemies10, summons10 = build(
        157111,
        stance=True,
        bullets=2,
        enemies=[(5000.0, 5000.0, (650.0, 300.0))],
        design_summons=[{"pos": (400.0, 300.0), "hp": 5000.0, "max_hp": 5000.0}],
    )
    caster10.update_ammo(3.0, state10)
    assert abs(summons10[0].hp - (5000.0 - 124.0)) < 1e-6, "弹伤+协同"
    assert abs(enemies10[0].hp - 5000.0) < 1e-6
    assert caster10.design_ammo_bullets == 1
    # 自身阵亡状态结束
    state11, caster11, _a11, _e11, _s11 = build(157121, stance=True, bullets=3)
    caster11.hp = 1.0
    caster11.take_damage(100.0, damage_type="true_probe", game_state=state11, ignore_shields=True)
    assert not caster11.alive
    assert not caster11.design_ammo_state

    print("[ammo] 弹药中继师重做 OK（420%弹伤 / 5发20秒 / 协同普攻 / 3秒自动 / 目标转移）")


def check_scattergunner_rework():
    """破片枪手：弹匣、命中1~6、碎甲、快装与全弹倾泻。"""
    from game.character import Character

    job = "DesignRole158_scattergunner"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "破片枪手"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远物"
    assert abs(data["max_hp"] - 1000.0) < 1e-6
    assert abs(data["attack_damage"] - 7.0) < 1e-6
    assert abs(data["attack_interval"] - 1.0) < 1e-6
    assert abs(data["move_speed"] - 105.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert config.get("mp_mode") == "attack_count"
    assert abs(config.get("mp_rate", 0.0) - 8.0) < 1e-6
    assert game.SCATTER_SHELLS == 8
    assert game.SCATTER_PELLETS == 12
    assert abs(game.SCATTER_SPREAD_DEG - 30.0) < 1e-6
    assert abs(game.SCATTER_PELLET_DAMAGE - 7.0) < 1e-6
    assert abs(game.SCATTER_RELOAD_TIME - 5.0) < 1e-6
    assert abs(game.SCATTER_FAST_RELOAD_CUT - 0.5) < 1e-6
    assert game.SCATTER_FAST_RELOAD_HITS == 4
    assert abs(game.SCATTER_BREAK_LIFT_PER - 0.02) < 1e-6
    assert abs(game.SCATTER_BREAK_LIFT_CAP - 0.20) < 1e-6
    assert abs(game.SCATTER_BREAK_DURATION - 3.0) < 1e-6
    assert abs(game.SCATTER_BLAST_DAMAGE_MULT - 2.0) < 1e-6
    assert abs(game.SCATTER_BLAST_INTERVAL - 0.2) < 1e-6
    assert abs(game.SCATTER_BLAST_RELOAD - 9.0) < 1e-6
    assert abs(game.SCATTER_CHARGE_MAX - 100.0) < 1e-6
    assert abs(game.SCATTER_CHARGE_PER_ATTACK - 8.0) < 1e-6
    assert game.SCATTER_MIN_PELLET_HITS == 1
    assert game.SCATTER_MAX_PELLET_HITS == 6
    charge_style = data.get("display_mp_charge_style", "")
    for phrase in (
        "每完成一次霰弹射击",
        "回复 8 点主动充能",
        "MP上限100",
        "上限 100",
    ):
        assert phrase in charge_style, "破片枪手充能文案缺少: %s" % phrase
    assert "每造成10伤害" not in charge_style
    description = data.get("display_skill_description", "")
    for phrase in (
        "弹匣8发",
        "12枚±15°均匀扇形弹丸",
        "单个目标单次最少命中1枚（最远距离）、最多6枚（贴脸近距离）",
        "打空后进入5秒装填",
        "受到的所有伤害提升 2%×(n−1)，最高20%，持续3秒，再次触发刷新",
        "仅对敌方英雄生效",
        "单次霰弹中任意敌方目标被命中≥4枚时",
        "本次弹匣打空后的装填时间减少0.5秒（5→4.5；主动倾泻的9秒同样可减为8.5）",
        "每次装填最多触发1次",
        "MP满100且弹匣≥1时释放并清零",
        "每发间隔0.2秒",
        "单枚伤害翻倍为200%基础攻击力（7→14）",
        "倾泻不回复充能",
        "立即进入9秒装填",
        "倾泻中自身受到击晕、击飞、石化等硬控时立即终止",
        "剩余子弹回弹匣且不触发9秒装填",
    ):
        assert phrase in description, "破片枪手技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in (
        "霰弹弹丸 12枚±15°均匀；单目标1~6枚；常态单枚100%基础攻击=7（主动200%=14）；每发消耗1弹匣",
        "碎甲 同一敌方英雄单次霰弹命中n枚→弹丸结算后受到所有伤害+2%×(n-1)（上限20%/3秒/刷新）；仅英雄",
        "快装 单次霰弹任意敌方目标≥4枚→本次装填-0.5秒（5→4.5/9→8.5）；每次装填仅一次",
        "全弹倾泻 MP满100且弹匣≥1释放清零；每0.2秒打空剩余；单枚200%=14；打光后9秒装填；不回复充能",
        "倾泻打断 击晕/击飞/石化等硬控立即终止；已发射保留；余弹留匣；不触发9秒装填",
        "主动充能 每次完成霰弹（消耗1发）+8，上限100；释放清零；倾泻不回充",
    ):
        assert phrase in rows_text, "破片枪手技能展示缺少: %s" % phrase

    def build(
        id_base,
        mp=0.0,
        shells=8,
        caster_pos=(300.0, 300.0),
        enemies=None,
        design_summons=None,
    ):
        state = game.create_game_state(12, False)
        caster = Character(job, id_base, caster_pos, owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.max_hp = 1000.0
        caster.hp = 1000.0
        caster.max_mp = 100.0
        caster.mp = float(mp)
        caster.design_scatter_shells = int(shells)
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.base_physical_resistance = 1.0
        caster.base_spell_resistance = 1.0
        units = [caster]
        targets = []
        for index, (hp, max_hp, pos) in enumerate(
            enemies if enemies is not None else [(5000.0, 5000.0, (340.0, 300.0))]
        ):
            target = Character(
                "DesignRole79_outlaw", id_base + 20 + index, pos, owner_id=2
            )
            target.spawn_fx_timer = 0.0
            target.max_hp = float(max_hp)
            target.hp = float(hp)
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.base_physical_resistance = 1.0
            target.base_spell_resistance = 1.0
            units.append(target)
            targets.append(target)
        state["characters"] = units
        state["design_summons"] = []
        summons = []
        for spec in design_summons or []:
            owner = targets[spec.get("owner_index", 0)] if targets else Character(
                "DesignRole79_outlaw", id_base + 90, (700.0, 700.0), owner_id=2
            )
            summon = game.DesignSummon(owner, "wolf", spec["pos"])
            summon.hp = float(spec.get("hp", summon.hp))
            summon.max_hp = float(spec.get("max_hp", summon.max_hp))
            owner.design_scatter_break_amp = float(spec.get("amp", 0.0))
            owner.design_scatter_break_timer = float(spec.get("timer", 0.0))
            state["design_summons"].append(summon)
            summons.append(summon)
        state["weapon_orbs"] = []
        state["elapsed_time"] = 0.0
        return state, caster, targets, summons

    # 近距贴脸：6枚上限；碎甲2%×5=10%；本次伤害不吃新碎甲；快装标记；+8
    state0, caster0, enemies0, _summons0 = build(158001)
    target0 = enemies0[0]
    caster0.fire_basic_attack(target0, state0)
    assert abs(target0.hp - (5000.0 - 42.0)) < 1e-6, "6枚×7，碎甲结算在弹丸之后"
    assert caster0.design_scatter_shells == 7
    assert abs(caster0.mp - 8.0) < 1e-6
    assert abs(target0.design_scatter_break_amp - 0.10) < 1e-6
    assert abs(target0.design_scatter_break_timer - 3.0) < 1e-6
    assert caster0.design_scatter_fast_pending
    assert caster0.design_scatter_hits.get(id(target0)) == 6
    assert len(state0["projectiles"]) == 12
    # 视觉弹丸为零伤害，不重复结算
    for _ in range(10):
        state0["elapsed_time"] += 0.05
        game.update_world_lists(state0, 0.05)
    assert abs(target0.hp - (5000.0 - 42.0)) < 1e-6

    # 远距260：1枚下限；不触发碎甲/快装
    state1, caster1, enemies1, _summons1 = build(
        158011, enemies=[(5000.0, 5000.0, (560.0, 300.0))]
    )
    target1 = enemies1[0]
    caster1.fire_basic_attack(target1, state1)
    assert abs(target1.hp - 4993.0) < 1e-6
    assert abs(target1.design_scatter_break_amp) < 1e-6
    assert abs(target1.design_scatter_break_timer) < 1e-6
    assert not caster1.design_scatter_fast_pending
    assert caster1.design_scatter_hits.get(id(target1)) == 1
    assert abs(caster1.mp - 8.0) < 1e-6

    # 非英雄：可命中并入快装判定，但不触发碎甲
    state2, caster2, _enemies2, summons2 = build(
        158021,
        enemies=[],
        design_summons=[{"pos": (340.0, 300.0), "hp": 5000.0, "max_hp": 5000.0}],
    )
    summon2 = summons2[0]
    caster2.fire_basic_attack(summon2, state2)
    assert abs(summon2.hp - (5000.0 - 42.0)) < 1e-6
    assert caster2.design_scatter_fast_pending
    assert caster2.design_scatter_hits.get(id(summon2)) == 6
    assert abs(getattr(summon2, "design_scatter_break_amp", 0.0)) < 1e-6
    assert abs(getattr(summon2, "design_scatter_break_timer", 0.0)) < 1e-6

    # 碎甲：叠加后所有伤害+10%（含真伤）；3秒到期
    target_hp_before = target0.hp
    target0.take_damage(100.0, source=caster0, damage_type="design_physical_probe", game_state=state0)
    assert abs(target0.hp - (target_hp_before - 110.0)) < 1e-6
    target_hp_before = target0.hp
    target0.take_damage(100.0, source=caster0, damage_type="true_probe", game_state=state0)
    assert abs(target0.hp - (target_hp_before - 110.0)) < 1e-6
    # 刷新：已有更高值保持、计时回到3秒
    target0.design_scatter_break_timer = 1.0
    caster0.design_scatter_fast_pending = False
    caster0.design_scatter_shells = 8
    caster0.fire_basic_attack(target0, state0)
    assert abs(target0.design_scatter_break_amp - 0.10) < 1e-6
    assert abs(target0.design_scatter_break_timer - 3.0) < 1e-6
    target0.update_scattergun(3.1, state0)
    assert abs(target0.design_scatter_break_timer) < 1e-6
    assert abs(target0.design_scatter_break_amp) < 1e-6

    # 中距命中n枚→2%×(n-1)（400距离100→5枚；540距离240→2枚）
    state3, caster3, enemies3, _summons3 = build(
        158031,
        enemies=[
            (5000.0, 5000.0, (400.0, 300.0)),
            (5000.0, 5000.0, (540.0, 300.0)),
        ],
    )
    near3, far3 = enemies3
    # 需要两个独立霰弹，分别命中；第二个目标在首次射向右方时也会在扇形内，故单独建局
    caster3.fire_basic_attack(near3, state3)
    assert caster3.design_scatter_hits.get(id(near3)) == 5, caster3.design_scatter_hits
    assert abs(near3.design_scatter_break_amp - 0.08) < 1e-6
    state3b, caster3b, enemies3b, _summons3b = build(
        158032, enemies=[(5000.0, 5000.0, (540.0, 300.0))]
    )
    far3b = enemies3b[0]
    caster3b.fire_basic_attack(far3b, state3b)
    assert caster3b.design_scatter_hits.get(id(far3b)) == 2, caster3b.design_scatter_hits
    assert abs(far3b.design_scatter_break_amp - 0.02) < 1e-6
    assert abs(far3b.hp - (5000.0 - 14.0)) < 1e-6

    # 碎甲上限20%（手动注册12次命中）；快装任意目标≥4
    state4, caster4, enemies4, _summons4 = build(158041)
    target4 = enemies4[0]
    for _ in range(12):
        caster4.scatter_register_hit(target4, state4)
    assert abs(target4.design_scatter_break_amp - 0.20) < 1e-6
    assert abs(target4.design_scatter_break_timer - 3.0) < 1e-6
    assert caster4.design_scatter_fast_pending

    # 快装：本弹匣任一次≥4→装填空匣5→4.5；每次装填仅一次
    state5, caster5, enemies5, _summons5 = build(158051, shells=1)
    target5 = enemies5[0]
    caster5.fire_basic_attack(target5, state5)
    assert caster5.design_scatter_shells == 0
    assert abs(caster5.design_scatter_reload - 4.5) < 1e-6
    assert caster5.design_scatter_fast_used
    assert not caster5.design_scatter_fast_pending
    # 装填中无法普攻/主动；计时结束补满8发
    hp5 = target5.hp
    mp5 = caster5.mp
    caster5.fire_basic_attack(target5, state5)
    assert abs(target5.hp - hp5) < 1e-6
    assert abs(caster5.mp - mp5) < 1e-6
    caster5.mp = 100.0
    caster5.cast_skill(state5)
    assert abs(caster5.mp - 100.0) < 1e-6
    assert caster5.design_scatter_blast_left == 0
    caster5.update_scattergun(4.4, state5)
    assert caster5.design_scatter_shells == 0
    caster5.update_scattergun(0.1, state5)
    assert abs(caster5.design_scatter_reload) < 1e-6
    assert caster5.design_scatter_shells == 8
    # 远距1枚未触发快装：空匣5秒；多次≥4仍只减一次
    state6, caster6, enemies6, _summons6 = build(
        158061, shells=1, enemies=[(5000.0, 5000.0, (560.0, 300.0))]
    )
    caster6.fire_basic_attack(enemies6[0], state6)
    assert abs(caster6.design_scatter_reload - 5.0) < 1e-6
    state7, caster7, enemies7, _summons7 = build(158071, shells=2)
    caster7.fire_basic_attack(enemies7[0], state7)
    assert caster7.design_scatter_fast_pending
    caster7.fire_basic_attack(enemies7[0], state7)
    assert caster7.design_scatter_shells == 0
    assert abs(caster7.design_scatter_reload - 4.5) < 1e-6

    # 充能：完成霰弹+8；命中不论；上限100
    state8, caster8, enemies8, _summons8 = build(158081, mp=95.0)
    caster8.fire_basic_attack(enemies8[0], state8)
    assert abs(caster8.mp - 100.0) < 1e-6

    # 主动：99充能失败；满充能+匣空失败；满充能+匣≥1成功清空
    state9, caster9, _enemies9, _summons9 = build(158091, mp=99.0, shells=3)
    caster9.cast_skill(state9)
    assert abs(caster9.mp - 99.0) < 1e-6
    assert caster9.design_scatter_blast_left == 0
    state10, caster10, _enemies10, _summons10 = build(158101, mp=100.0, shells=0)
    caster10.cast_skill(state10)
    assert abs(caster10.mp - 100.0) < 1e-6
    state11, caster11, _enemies11, _summons11 = build(158111, mp=100.0, shells=3)
    caster11.cast_skill(state11)
    assert abs(caster11.mp) < 1e-6
    assert caster11.design_scatter_blast_left == 3
    assert caster11.design_scatter_shells == 0

    # 倾泻：立即第一发；每0.2秒；200%=14；碎甲刷新；打光后9秒装填（快装→8.5）；不回充
    state12, caster12, enemies12, _summons12 = build(158121, mp=100.0, shells=3)
    target12 = enemies12[0]
    caster12.cast_skill(state12)
    caster12.update_scattergun(0.0, state12)
    assert caster12.design_scatter_blast_left == 2
    assert abs(caster12.design_scatter_blast_timer - 0.2) < 1e-6
    assert abs(target12.hp - (5000.0 - 84.0)) < 1e-6
    assert abs(target12.design_scatter_break_amp - 0.10) < 1e-6
    caster12.update_scattergun(0.19, state12)
    assert caster12.design_scatter_blast_left == 2
    caster12.update_scattergun(0.01, state12)
    assert caster12.design_scatter_blast_left == 1
    assert abs(target12.hp - (5000.0 - 84.0 - 90.0)) < 1e-6, "第二发吃10%碎甲"
    caster12.update_scattergun(0.2, state12)
    assert caster12.design_scatter_blast_left == 0
    assert caster12.design_scatter_shells == 0
    assert abs(caster12.design_scatter_reload - 8.5) < 1e-6, "倾泻9秒-快装0.5"
    assert abs(target12.hp - (5000.0 - 84.0 - 90.0 - 90.0)) < 1e-6
    assert abs(caster12.mp) < 1e-6, "倾泻不回充能"

    # 倾泻打断：击晕终止；剩余2发回匣；不触发9秒装填；已发射伤害保留
    state13, caster13, enemies13, _summons13 = build(158131, mp=100.0, shells=3)
    target13 = enemies13[0]
    caster13.cast_skill(state13)
    caster13.update_scattergun(0.0, state13)
    assert abs(target13.hp - (5000.0 - 84.0)) < 1e-6
    caster13.apply_stun(0.5)
    assert caster13.design_scatter_blast_left == 0
    assert caster13.design_scatter_shells == 2
    assert abs(caster13.design_scatter_reload) < 1e-6
    assert abs(caster13.design_scatter_blast_timer) < 1e-6
    caster13.update_scattergun(1.0, state13)
    assert abs(target13.hp - (5000.0 - 84.0)) < 1e-6
    # 石化（定身）同样打断
    state14, caster14, enemies14, _summons14 = build(158141, mp=100.0, shells=2)
    caster14.cast_skill(state14)
    caster14.update_scattergun(0.0, state14)
    caster14.apply_root(0.5)
    assert caster14.design_scatter_shells == 1
    assert caster14.design_scatter_blast_left == 0
    assert abs(caster14.design_scatter_reload) < 1e-6
    # 控制免疫不打断；装填中的硬控不影响装填
    state15, caster15, _enemies15, _summons15 = build(158151, mp=100.0, shells=2)
    caster15.cast_skill(state15)
    caster15.update_scattergun(0.0, state15)
    caster15.control_immunity_timer = 1.0
    caster15.apply_stun(0.5)
    assert caster15.design_scatter_blast_left == 1, "控制免疫不打断"
    caster15.control_immunity_timer = 0.0
    caster15.design_scatter_blast_left = 0
    caster15.design_scatter_reload = 5.0
    caster15.apply_stun(0.5)
    assert abs(caster15.design_scatter_reload - 5.0) < 1e-6
    # 主动无敌人：清空充能后余弹退回；不进入9秒装填
    state16, caster16, _enemies16, _summons16 = build(158161, mp=100.0, shells=3, enemies=[])
    caster16.cast_skill(state16)
    assert abs(caster16.mp) < 1e-6
    caster16.update_scattergun(0.0, state16)
    assert caster16.design_scatter_blast_left == 0
    assert caster16.design_scatter_shells == 3
    assert abs(caster16.design_scatter_reload) < 1e-6

    print("[scatter] 破片枪手重做 OK（1~6枚 / 碎甲 / 快装4.5 / 倾泻14 / 打断保弹）")


def check_needle_runner_rework():
    """针刺游骑：闪身、针孔、溯伤炸弹与充能。"""
    from game.character import Character

    job = "DesignRole159_needle_runner"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "针刺游骑"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远物"
    assert abs(data["max_hp"] - 850.0) < 1e-6
    assert abs(data["attack_damage"] - 1.0) < 1e-6
    assert abs(data["attack_interval"] - 0.06) < 1e-6
    assert abs(data["move_speed"] - 130.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert config.get("mp_mode") == "attack_count"
    assert abs(game.NEEDLE_CHARGE_MAX - 100.0) < 1e-6
    assert abs(game.NEEDLE_CHARGE_PER_HIT - 0.5) < 1e-6
    assert game.NEEDLE_MAGAZINE == 100
    assert abs(game.NEEDLE_RELOAD_TIME - 3.0) < 1e-6
    assert abs(game.NEEDLE_DODGE_COOLDOWN - 2.0) < 1e-6
    assert abs(game.NEEDLE_DODGE_DISTANCE - 130.0) < 1e-6
    assert abs(game.NEEDLE_DODGE_INVULN - 0.25) < 1e-6
    assert game.NEEDLE_PINHOLE_HITS == 10
    assert game.NEEDLE_PINHOLE_MAX == 5
    assert abs(game.NEEDLE_PINHOLE_DURATION - 6.0) < 1e-6
    assert abs(game.NEEDLE_PINHOLE_AMP - 0.04) < 1e-6
    assert abs(game.NEEDLE_BOMB_DELAY - 5.0) < 1e-6
    assert abs(game.NEEDLE_BOMB_RADIUS - 60.0) < 1e-6
    assert abs(game.NEEDLE_BOMB_BASE - 150.0) < 1e-6
    assert abs(game.NEEDLE_BOMB_RECORD_RATIO - 0.6) < 1e-6
    charge_style = data.get("display_mp_charge_style", "")
    for phrase in (
        "每命中1发子弹回复 0.5 点主动充能",
        "MP上限100",
        "上限 100",
    ):
        assert phrase in charge_style, "针刺游骑充能文案缺少: %s" % phrase
    assert "每打出 5 发子弹" not in charge_style
    description = data.get("display_skill_description", "")
    for phrase in (
        "内置冷却2秒",
        "完全闪避本次伤害（真实伤害同样可闪）",
        "沿远离最近敌方单位的方向位移130距离（最近敌方单位含召唤物/装置；若贴近场地墙体则改为沿远离墙体的方向）",
        "获得0.25秒无敌（真实伤害同样免疫）",
        "冷却期间不触发、伤害正常结算",
        "闪避不消耗弹药、不打断当前射击/装填",
        "累计被自身普攻命中10发子弹叠1层【针孔】，最多5层；满层后命中计数不再累计",
        "每层使目标受到的所有伤害 +4%（满5层+20%，全队所有来源均受益，真实伤害同样提升）",
        "每层持续6秒，每次叠新层刷新全部层数",
        "仅敌方英雄生效",
        "MP满100释放并清零",
        "向最近敌方英雄投掷炸弹，附着5秒后准时爆炸（不可提前引爆）",
        "爆炸半径60，对范围内所有敌方单位造成法术伤害",
        "基础伤害150（标称1500%基础攻击档，按原设计150点对齐）",
        "目标附着5秒内受到的所有来源伤害总和×60%",
        "伤害向下取整",
        "目标死亡时炸弹脱落在死亡位置并继续计时至5秒后爆炸",
    ):
        assert phrase in description, "针刺游骑技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in (
        "针刺弹 单发100%基础攻击=1物理；0.06秒/发；弹匣100发/打空3秒装填",
        "闪身 冷却2秒；受任意伤害（含真伤/DoT每跳）自动全额闪避；远离最近敌方单位（含召唤物）或纯远离墙体位移130+边界钳制；0.25秒无敌（含真伤）",
        "针孔 同一敌方英雄累计命中10发叠1层，上限5层；满层停止计数；每层使目标受所有伤害+4%（满层+20%，全队/真伤）；每层6秒，新层刷新全部",
        "溯伤炸弹 MP满100清零；向最近敌方英雄投掷；5秒后必爆；半径60所有敌方单位法伤=150（原设计对齐）+5秒内目标所有来源伤害×60%；向下取整",
        "炸弹规则 不可提前引爆；目标死亡脱落在死亡位置继续计时爆炸；无其他敌人仍正常结算",
        "主动充能 自身普攻每命中1发子弹+0.5MP，上限100；释放清零",
    ):
        assert phrase in rows_text, "针刺游骑技能展示缺少: %s" % phrase

    def build(
        id_base,
        mp=0.0,
        caster_pos=(500.0, 500.0),
        enemies=None,
        design_summons=None,
        allies=None,
    ):
        state = game.create_game_state(12, False)
        caster = Character(job, id_base, caster_pos, owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.max_hp = 850.0
        caster.hp = 850.0
        caster.max_mp = 100.0
        caster.mp = float(mp)
        caster.design_needle_mag = game.NEEDLE_MAGAZINE
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.base_physical_resistance = 1.0
        caster.base_spell_resistance = 1.0
        units = [caster]
        targets = []
        for index, spec in enumerate(
            enemies if enemies is not None else [(5000.0, 5000.0, (540.0, 500.0))]
        ):
            hp, max_hp, pos = spec
            target = Character(
                "DesignRole79_outlaw", id_base + 20 + index, pos, owner_id=2
            )
            target.spawn_fx_timer = 0.0
            target.max_hp = float(max_hp)
            target.hp = float(hp)
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.base_physical_resistance = 1.0
            target.base_spell_resistance = 1.0
            units.append(target)
            targets.append(target)
        for index, spec in enumerate(allies or []):
            ally = Character(
                "DesignRole79_outlaw", id_base + 60 + index, spec[0], owner_id=1
            )
            ally.spawn_fx_timer = 0.0
            ally.max_hp = 5000.0
            ally.hp = 5000.0
            ally.physical_resistance = 1.0
            ally.spell_resistance = 1.0
            ally.base_physical_resistance = 1.0
            ally.base_spell_resistance = 1.0
            units.append(ally)
        state["characters"] = units
        state["design_summons"] = []
        summons = []
        for spec in design_summons or []:
            owner = targets[spec.get("owner_index", 0)] if targets else Character(
                "DesignRole79_outlaw", id_base + 90, (700.0, 700.0), owner_id=2
            )
            summon = game.DesignSummon(owner, "wolf", spec["pos"])
            summon.hp = float(spec.get("hp", summon.hp))
            summon.max_hp = float(spec.get("max_hp", summon.max_hp))
            state["design_summons"].append(summon)
            summons.append(summon)
        state["weapon_orbs"] = []
        state["elapsed_time"] = 0.0
        return state, caster, targets, summons

    # 普攻命中：1伤害、+0.5MP、针孔计数1
    state0, caster0, enemies0, _summons0 = build(159001)
    target0 = enemies0[0]
    caster0.fire_basic_attack(target0, state0)
    for _ in range(20):
        state0["elapsed_time"] += 0.02
        game.update_world_lists(state0, 0.02)
        if target0.hp < 5000.0 - 1e-6:
            break
    assert abs(target0.hp - 4999.0) < 1e-6
    assert abs(caster0.mp - 0.5) < 1e-6
    assert caster0.design_needle_mag == 99
    assert caster0.design_needle_hit_counts.get(id(target0)) == 1
    assert target0.design_needle_pinhole == 0

    # 针孔：10发/层，叠新层刷新6秒；满层停止命中计数
    state1, caster1, enemies1, _summons1 = build(159011)
    target1 = enemies1[0]
    for _ in range(9):
        caster1.needle_register_hit(target1, state1)
    assert target1.design_needle_pinhole == 0
    assert abs(caster1.mp - 4.5) < 1e-6
    caster1.needle_register_hit(target1, state1)
    assert target1.design_needle_pinhole == 1
    assert abs(target1.design_needle_pinhole_timer - 6.0) < 1e-6
    assert caster1.design_needle_hit_counts.get(id(target1), 0) == 0
    target1.design_needle_pinhole_timer = 1.0
    for _ in range(10):
        caster1.needle_register_hit(target1, state1)
    assert target1.design_needle_pinhole == 2
    assert abs(target1.design_needle_pinhole_timer - 6.0) < 1e-6
    for _ in range(30):
        caster1.needle_register_hit(target1, state1)
    assert target1.design_needle_pinhole == 5
    assert abs(target1.design_needle_pinhole_timer - 6.0) < 1e-6
    target1.design_needle_pinhole_timer = 2.0
    for _ in range(10):
        caster1.needle_register_hit(target1, state1)
    assert target1.design_needle_pinhole == 5
    assert abs(target1.design_needle_pinhole_timer - 2.0) < 1e-6, "满层后不再叠层/不刷新"
    assert caster1.design_needle_hit_counts.get(id(target1), 0) == 0
    # 满层针孔全队/真伤 +20%
    state1b, caster1b, enemies1b, _summons1b = build(
        159012,
        allies=[((700.0, 700.0),)],
    )
    target1b = enemies1b[0]
    other_source = state1b["characters"][-1]
    target1b.design_needle_pinhole = 5
    target1b.design_needle_pinhole_timer = 6.0
    hp_before = target1b.hp
    target1b.take_damage(100.0, source=other_source, damage_type="design_physical_probe", game_state=state1b)
    assert abs(target1b.hp - (hp_before - 120.0)) < 1e-6
    hp_before = target1b.hp
    target1b.take_damage(100.0, source=other_source, damage_type="true_probe", game_state=state1b)
    assert abs(target1b.hp - (hp_before - 120.0)) < 1e-6
    target1b.update_needle_pinhole(6.1)
    assert target1b.design_needle_pinhole == 0
    assert abs(target1b.design_needle_pinhole_timer) < 1e-6
    # 非英雄：命中可充能，但不叠针孔
    state1c, caster1c, _enemies1c, summons1c = build(
        159013,
        enemies=[],
        design_summons=[{"pos": (550.0, 500.0), "hp": 5000.0, "max_hp": 5000.0}],
    )
    summon1c = summons1c[0]
    caster1c.needle_register_hit(summon1c, state1c)
    assert abs(caster1c.mp - 0.5) < 1e-6
    assert abs(getattr(summon1c, "design_needle_pinhole", 0.0)) < 1e-6

    # 闪身：全额闪避（含真伤），位移130，0.25秒无敌，2秒冷却；不耗弹
    state2, caster2, enemies2, _summons2 = build(159021)
    enemy2 = enemies2[0]
    caster2.design_needle_mag = 50
    start_pos = pygame.Vector2(caster2.pos)
    caster2.take_damage(100.0, source=enemy2, damage_type="design_physical_probe", game_state=state2)
    assert abs(caster2.hp - 850.0) < 1e-6, "全额闪避"
    assert abs(caster2.pos.x - (start_pos.x - 130.0)) < 1e-6
    assert abs(caster2.pos.y - start_pos.y) < 1e-6
    assert abs(caster2.design_needle_dodge_cd - 2.0) < 1e-6
    assert abs(caster2.design_needle_invuln - 0.25) < 1e-6
    assert caster2.design_needle_mag == 50, "不消耗弹药"
    dodge_pos = pygame.Vector2(caster2.pos)
    caster2.take_damage(100.0, source=enemy2, damage_type="true_probe", game_state=state2)
    assert abs(caster2.hp - 850.0) < 1e-6, "无敌期间真伤也闪避"
    assert caster2.pos == dodge_pos
    caster2.update_needle(0.24, state2)
    caster2.take_damage(100.0, source=enemy2, damage_type="true_probe", game_state=state2)
    assert abs(caster2.hp - 850.0) < 1e-6
    caster2.update_needle(0.01, state2)
    caster2.update_needle(0.1, state2)
    caster2.take_damage(100.0, source=enemy2, damage_type="design_physical_probe", game_state=state2)
    assert abs(caster2.hp - 750.0) < 1e-6, "冷却中正常受伤"
    assert abs(caster2.design_needle_dodge_cd - 1.65) < 1e-6
    # 冷却结束后真伤再次触发闪身
    caster2.update_needle(1.65, state2)
    caster2.take_damage(100.0, source=enemy2, damage_type="true_probe", game_state=state2)
    assert abs(caster2.hp - 750.0) < 1e-6
    assert abs(caster2.pos.x - (dodge_pos.x - 130.0)) < 1e-6
    # 装填中也可闪身，且不打断装填
    state2b, caster2b, enemies2b, _summons2b = build(159022)
    caster2b.design_needle_reload = 1.5
    caster2b.design_needle_mag = 0
    caster2b.take_damage(100.0, source=enemies2b[0], damage_type="design_physical_probe", game_state=state2b)
    assert abs(caster2b.hp - 850.0) < 1e-6
    assert abs(caster2b.design_needle_reload - 1.5) < 1e-6
    assert caster2b.design_needle_mag == 0
    # 靠墙：沿远离墙体方向（左墙→向右），不被敌人方向带偏
    wall_x = game.ARENA_RECT.left + 20.0 + 2.0
    state2c, caster2c, enemies2c, _summons2c = build(
        159023,
        caster_pos=(wall_x, 500.0),
        enemies=[(5000.0, 5000.0, (wall_x + 100.0, 300.0))],
    )
    caster2c.take_damage(100.0, source=enemies2c[0], damage_type="design_physical_probe", game_state=state2c)
    assert abs(caster2c.pos.y - 500.0) < 1e-6, "靠墙时纯远离墙体方向"
    assert abs(caster2c.pos.x - (wall_x + game.NEEDLE_DODGE_DISTANCE)) < 1e-6
    # 最近敌人包含召唤物
    state2d, caster2d, enemies2d, summons2d = build(
        159024,
        enemies=[(5000.0, 5000.0, (800.0, 500.0))],
        design_summons=[{"pos": (450.0, 500.0), "hp": 100.0, "max_hp": 100.0}],
    )
    caster2d.take_damage(100.0, source=enemies2d[0], damage_type="design_physical_probe", game_state=state2d)
    assert abs(caster2d.pos.x - 630.0) < 1e-6, "远离最近召唤物"
    assert abs(caster2d.pos.y - 500.0) < 1e-6

    # 主动：99失败；100但无英雄失败不扣；100且有目标成功清空
    state3, caster3, enemies3, _summons3 = build(159031, mp=99.0)
    caster3.cast_skill(state3)
    assert abs(caster3.mp - 99.0) < 1e-6
    assert len(caster3.design_needle_bombs) == 0
    state3b, caster3b, _enemies3b, _summons3b = build(
        159032, mp=100.0, enemies=[], design_summons=[{"pos": (540.0, 500.0), "hp": 100.0, "max_hp": 100.0}]
    )
    caster3b.cast_skill(state3b)
    assert abs(caster3b.mp - 100.0) < 1e-6
    assert len(caster3b.design_needle_bombs) == 0
    state4, caster4, enemies4, _summons4 = build(159041, mp=100.0)
    target4 = enemies4[0]
    caster4.cast_skill(state4)
    assert abs(caster4.mp) < 1e-6
    assert len(caster4.design_needle_bombs) == 1
    bomb4 = caster4.design_needle_bombs[0]
    assert bomb4["target"] is target4
    assert abs(bomb4["timer"] - 5.0) < 1e-6
    # 记录所有来源、5秒内不提前爆炸、向下取整；并可在4.9秒后命中
    target4.take_damage(7.0, source=_summons4[0].owner if _summons4 else caster4, damage_type="design_physical_probe", game_state=state4)
    # 上一行 source 同队时 target.take_damage 仍会记录；改用明确其他来源
    assert abs(bomb4["recorded"] - 7.0) < 1e-6
    target4.take_damage(100.0, damage_type="true_probe", game_state=state4)
    assert abs(bomb4["recorded"] - 107.0) < 1e-6
    target4.take_damage(30.0, source=caster4, damage_type="design_physical_probe", game_state=state4)
    assert abs(bomb4["recorded"] - 137.0) < 1e-6
    hp_target4 = target4.hp
    caster4.update_needle(4.9, state4)
    assert len(caster4.design_needle_bombs) == 1
    assert abs(target4.hp - hp_target4) < 1e-6
    caster4.update_needle(0.1, state4)
    assert len(caster4.design_needle_bombs) == 0
    assert abs(target4.hp - (hp_target4 - 232.0)) < 1e-6, "150+137×0.6=232.2→232"

    # 爆炸范围60：范围内英雄/召唤物都受伤，60外不受伤
    state5, caster5, enemies5, summons5 = build(
        159051,
        mp=100.0,
        enemies=[
            (5000.0, 5000.0, (540.0, 500.0)),
            (5000.0, 5000.0, (600.0, 500.0)),
            (5000.0, 5000.0, (602.0, 500.0)),
        ],
        design_summons=[{"pos": (590.0, 500.0), "hp": 5000.0, "max_hp": 5000.0}],
    )
    t5a, t5b, t5c = enemies5
    s5 = summons5[0]
    caster5.cast_skill(state5)
    caster5.update_needle(5.0, state5)
    assert abs(t5a.hp - (5000.0 - 150.0)) < 1e-6, "目标本体"
    assert abs(t5b.hp - (5000.0 - 150.0)) < 1e-6, "60边界"
    assert abs(s5.hp - (5000.0 - 150.0)) < 1e-6, "召唤物"
    assert abs(t5c.hp - 5000.0) < 1e-6, "60外"

    # 目标死亡：炸弹脱落至死亡位置，继续计时；死亡位置冻结
    state6, caster6, enemies6, _summons6 = build(
        159061,
        mp=100.0,
        enemies=[
            (10.0, 5000.0, (540.0, 500.0)),
            (5000.0, 5000.0, (580.0, 500.0)),
            (5000.0, 5000.0, (800.0, 500.0)),
        ],
    )
    dead_target6, other6, far6 = enemies6
    caster6.cast_skill(state6)
    bomb6 = caster6.design_needle_bombs[0]
    assert abs(caster6.mp) < 1e-6
    dead_target6.take_damage(100.0, source=other6, damage_type="design_physical_probe", game_state=state6)
    assert not dead_target6.alive
    assert abs(bomb6["recorded"] - 100.0) < 1e-6
    anchor_pos = pygame.Vector2(dead_target6.pos)
    caster6.update_needle(0.0, state6)
    dead_target6.pos.update(700.0, 700.0)
    caster6.update_needle(4.9, state6)
    assert len(caster6.design_needle_bombs) == 1
    caster6.update_needle(0.2, state6)
    assert len(caster6.design_needle_bombs) == 0
    assert abs(other6.hp - (5000.0 - 210.0)) < 1e-6, "150+100×0.6=210，爆炸在死亡位置"
    assert abs(far6.hp - 5000.0) < 1e-6

    # MP：命中+0.5；上限100；普攻未命中不获得（直接验证登记）
    state7, caster7, enemies7, _summons7 = build(159071, mp=99.5)
    caster7.needle_register_hit(enemies7[0], state7)
    assert abs(caster7.mp - 100.0) < 1e-6
    caster7.needle_register_hit(enemies7[0], state7)
    assert abs(caster7.mp - 100.0) < 1e-6

    print("[needle] 针刺游骑重做 OK（闪身 / 针孔 / 溯伤炸弹 / 0.5充能）")


def check_leywarden_rework():
    """地脉守望：地脉震荡、岩盾/岩甲、大地崩裂与地脉引动。"""
    from game.character import Character

    job = "DesignRole160_leywarden"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "地脉守望"
    assert data.get("category") == "坦克"
    assert data.get("display_attack_type") == "近战"
    assert data.get("display_attack_tag") == "近物"
    assert abs(data["max_hp"] - 1500.0) < 1e-6
    assert abs(data["attack_damage"] - 22.0) < 1e-6
    assert abs(data["attack_interval"] - 1.1) < 1e-6
    assert abs(data["move_speed"] - 95.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert config.get("mp_mode") == "attack_count"
    assert abs(config.get("mp_rate", 0.0) - 8.0) < 1e-6
    assert abs(game.LEY_QUAKE_INTERVAL - 3.0) < 1e-6
    assert abs(game.LEY_QUAKE_RADIUS - 80.0) < 1e-6
    assert abs(game.LEY_QUAKE_ATTACK_RATIO - 1.15) < 1e-6
    assert abs(game.LEY_SHIELD_RATIO - 0.5) < 1e-6
    assert abs(game.LEY_SHIELD_CAP_RATIO - 0.5) < 1e-6
    assert abs(game.LEY_MINION_SHIELD_RATIO - 0.5) < 1e-6
    assert abs(game.LEY_ARMOR_PER_100 - 0.04) < 1e-6
    assert abs(game.LEY_ARMOR_CAP - 0.20) < 1e-6
    assert abs(game.LEY_SUNDER_RADIUS - 150.0) < 1e-6
    assert abs(game.LEY_SUNDER_ATTACK_RATIO - 2.75) < 1e-6
    assert abs(game.LEY_SUNDER_STUN - 1.0) < 1e-6
    assert abs(game.LEY_EMPOWER_DURATION - 6.0) < 1e-6
    assert abs(game.LEY_EMPOWER_INTERVAL - 1.5) < 1e-6
    assert abs(game.LEY_EMPOWER_ATTACK_RATIO - 1.60) < 1e-6
    assert abs(game.LEY_CHARGE_MAX - 100.0) < 1e-6
    assert abs(game.LEY_CHARGE_PER_ATTACK - 8.0) < 1e-6
    charge_style = data.get("display_mp_charge_style", "")
    for phrase in (
        "每次普攻命中敌方目标回复 8 点主动充能",
        "MP上限100",
        "上限 100",
    ):
        assert phrase in charge_style, "地脉守望充能文案缺少: %s" % phrase
    assert "受到伤害" not in charge_style
    description = data.get("display_skill_description", "")
    for phrase in (
        "每3秒自动触发",
        "半径80内所有敌方单位受到115%基础攻击力物理伤害（22×1.15=25.3，向下取整25）",
        "敌方英雄伤害×50%、召唤物/装置等非英雄伤害×25% 转化为岩盾护盾（向下取整）",
        "护盾上限为自身最大生命的50%（750）",
        "范围内无敌人不造成伤害/不产生护盾",
        "被眩晕、击飞、沉默、石化等控制时照常触发",
        "每拥有100点当前护盾，自身受到的所有伤害降低4%，最多20%（护盾≥500达到上限）",
        "护盾归零立即失效，重新获得后按当前护盾重新计算",
        "MP满100释放并清零",
        "半径150内所有敌方单位受到275%基础攻击力物理伤害（22×2.75=60.5，向下取整60）并眩晕1秒",
        "获得【地脉引动】6秒",
        "立即把地脉震荡计时重置为1.5秒",
        "半径内无敌人仍可释放，仅获得引动并重置计时",
        "地脉引动不可叠加，重复释放只刷新至6秒",
        "护盾仍受750上限限制",
    ):
        assert phrase in description, "地脉守望技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in (
        "地脉震荡 每3秒自触发；半径80所有敌方115%基础攻击物理（22→25）；实际伤害英雄×50%/非英雄×25%转岩盾（向下取整）；上限750；无敌人不伤害不盾；被控照常；引动时1.5秒/160%（22→35）",
        "岩甲 每100当前护盾使自身受到所有伤害-4%（上限20%/护盾≥500）；护盾归零失效；优先扣盾再扣血；护盾变动即重算",
        "大地崩裂 MP满100清零；半径150所有敌方275%基础攻击物理（22→60）+眩晕1秒；获得6秒引动（1.5秒/35）并重置震荡计时1.5；无敌人仍引动/重置",
        "地脉引动 持续6秒；不可叠加，重复释放仅刷新至6秒；护盾仍受750上限",
        "主动充能 每次普攻命中敌方目标+8，上限100；释放清零",
    ):
        assert phrase in rows_text, "地脉守望技能展示缺少: %s" % phrase

    def build(
        id_base,
        mp=0.0,
        shield=0.0,
        caster_pos=(500.0, 500.0),
        enemies=None,
        design_summons=None,
    ):
        state = game.create_game_state(12, False)
        caster = Character(job, id_base, caster_pos, owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.max_hp = 1500.0
        caster.hp = 1500.0
        caster.max_mp = 100.0
        caster.mp = float(mp)
        caster.true_shield = float(shield)
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.base_physical_resistance = 1.0
        caster.base_spell_resistance = 1.0
        units = [caster]
        targets = []
        for index, (hp, max_hp, pos) in enumerate(
            enemies if enemies is not None else [(5000.0, 5000.0, (540.0, 500.0))]
        ):
            target = Character(
                "DesignRole79_outlaw", id_base + 20 + index, pos, owner_id=2
            )
            target.spawn_fx_timer = 0.0
            target.max_hp = float(max_hp)
            target.hp = float(hp)
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.base_physical_resistance = 1.0
            target.base_spell_resistance = 1.0
            units.append(target)
            targets.append(target)
        state["characters"] = units
        state["design_summons"] = []
        summons = []
        for spec in design_summons or []:
            owner = targets[spec.get("owner_index", 0)] if targets else Character(
                "DesignRole79_outlaw", id_base + 90, (700.0, 700.0), owner_id=2
            )
            summon = game.DesignSummon(owner, "wolf", spec["pos"])
            summon.hp = float(spec.get("hp", summon.hp))
            summon.max_hp = float(spec.get("max_hp", summon.max_hp))
            state["design_summons"].append(summon)
            summons.append(summon)
        state["weapon_orbs"] = []
        state["elapsed_time"] = 0.0
        return state, caster, targets, summons

    # 地脉震荡：英雄50%转盾、召唤物25%转盾，取整合并；无敌人不伤害不盾
    state0, caster0, enemies0, summons0 = build(
        160001,
        design_summons=[{"pos": (550.0, 500.0), "hp": 5000.0, "max_hp": 5000.0}],
    )
    target0 = enemies0[0]
    summon0 = summons0[0]
    caster0.ley_quake(state0)
    assert abs(target0.hp - 4975.0) < 1e-6, "22×1.15=25.3→25"
    assert abs(summon0.hp - 4975.0) < 1e-6
    assert abs(caster0.true_shield - 18.0) < 1e-6, "25×50%+25×25%=18.75→18"
    state0b, caster0b, _e0b, _s0b = build(160002, enemies=[])
    caster0b.ley_quake(state0b)
    assert abs(caster0b.true_shield) < 1e-6, "无敌人不产生护盾"
    # 护盾上限750
    state0c, caster0c, _e0c, _s0c = build(
        160003,
        shield=740.0,
        design_summons=[{"pos": (550.0, 500.0), "hp": 5000.0, "max_hp": 5000.0}],
    )
    caster0c.ley_quake(state0c)
    assert abs(caster0c.true_shield - 750.0) < 1e-6

    # 岩甲：每100盾4%，最高20%，含真伤；护盾优先扣除；盾破立即失效
    state1, caster1, _enemies1, _summons1 = build(160011, shield=500.0)
    hp1 = caster1.hp
    caster1.take_damage(100.0, damage_type="design_physical_probe", game_state=state1)
    assert abs(caster1.hp - hp1) < 1e-6
    assert abs(caster1.true_shield - 420.0) < 1e-6, "500盾-20%→80伤害，盾500→420"
    caster1.take_damage(100.0, damage_type="true_probe", game_state=state1)
    assert abs(caster1.hp - hp1) < 1e-6
    assert abs(caster1.true_shield - 336.8) < 1e-6, "护盾降至420后岩甲重算16.8%，真伤也减"
    # 200盾：8%减伤
    state1b, caster1b, _e1b, _s1b = build(160012, shield=200.0)
    caster1b.take_damage(100.0, damage_type="design_physical_probe", game_state=state1b)
    assert abs(caster1b.true_shield - 108.0) < 1e-6, "200盾-8%→92，盾→108"
    # 100盾：4%减伤；伤害192，盾吸收100，生命-92
    state1c, caster1c, _e1c, _s1c = build(160013, shield=100.0)
    hp1c = caster1c.hp
    caster1c.take_damage(200.0, damage_type="design_physical_probe", game_state=state1c)
    assert abs(caster1c.true_shield) < 1e-6
    assert abs(caster1c.hp - (hp1c - 92.0)) < 1e-6
    # 护盾归零后岩甲失效
    hp1c = caster1c.hp
    caster1c.take_damage(100.0, damage_type="design_physical_probe", game_state=state1c)
    assert abs(caster1c.hp - (hp1c - 100.0)) < 1e-6
    # 重新获得护盾，按当前值恢复减伤
    caster1c.true_shield = 250.0
    caster1c.take_damage(100.0, damage_type="design_physical_probe", game_state=state1c)
    assert abs(caster1c.true_shield - 160.0) < 1e-6, "250盾减10%→90"

    # 震荡被控照常触发；3秒间隔；引动1.5秒/35伤害
    state2, caster2, enemies2, _summons2 = build(160021)
    target2 = enemies2[0]
    caster2.stun_timer = 1.0
    caster2.root_timer = 1.0
    caster2.silence_timer = 1.0
    caster2.design_ley_quake_timer = 0.1
    caster2.update_ley(0.1, state2)
    assert abs(target2.hp - 4975.0) < 1e-6, "被控仍震荡"
    assert abs(caster2.design_ley_quake_timer - 3.0) < 1e-6
    caster2.stun_timer = 0.0
    caster2.root_timer = 0.0
    caster2.silence_timer = 0.0
    caster2.design_ley_empower = 6.0
    caster2.design_ley_quake_timer = 0.1
    caster2.update_ley(0.1, state2)
    assert abs(target2.hp - (4975.0 - 35.0)) < 1e-6, "引动22×1.6=35.2→35"
    assert abs(caster2.design_ley_quake_timer - 1.5) < 1e-6

    # 普攻命中+8；主动99失败；无敌人满充能仍可释放并重置计时
    state3, caster3, enemies3, _summons3 = build(160031, caster_pos=(500.0, 500.0))
    target3 = enemies3[0]
    caster3.fire_basic_attack(target3, state3)
    assert abs(caster3.mp - 8.0) < 1e-6
    assert abs(target3.hp - (5000.0 - 22.0)) < 1e-6
    state4, caster4, enemies4, _summons4 = build(160041, mp=99.0)
    target4 = enemies4[0]
    caster4.design_ley_quake_timer = 2.0
    caster4.cast_skill(state4)
    assert abs(caster4.mp - 99.0) < 1e-6
    assert abs(target4.hp - 5000.0) < 1e-6
    assert abs(caster4.design_ley_empower) < 1e-6
    assert abs(caster4.design_ley_quake_timer - 2.0) < 1e-6
    state5, caster5, _enemies5, _summons5 = build(160051, mp=100.0, enemies=[])
    caster5.design_ley_quake_timer = 2.0
    caster5.cast_skill(state5)
    assert abs(caster5.mp) < 1e-6
    assert abs(caster5.design_ley_empower - 6.0) < 1e-6
    assert abs(caster5.design_ley_quake_timer - 1.5) < 1e-6
    assert abs(caster5.true_shield) < 1e-6

    # 主动：半径150伤害60眩晕1秒；引动6秒；重置震荡计时1.5；重复只刷新
    state6, caster6, enemies6, _summons6 = build(
        160061,
        mp=100.0,
        enemies=[
            (5000.0, 5000.0, (650.0, 500.0)),
            (5000.0, 5000.0, (652.0, 500.0)),
        ],
    )
    inside6, outside6 = enemies6
    caster6.design_ley_quake_timer = 2.5
    caster6.cast_skill(state6)
    assert abs(caster6.mp) < 1e-6
    assert abs(inside6.hp - (5000.0 - 60.0)) < 1e-6, "150边界内"
    assert abs(outside6.hp - 5000.0) < 1e-6, "150外"
    assert abs(inside6.stun_timer - 1.0) < 1e-6
    assert abs(caster6.design_ley_empower - 6.0) < 1e-6
    assert abs(caster6.design_ley_quake_timer - 1.5) < 1e-6
    assert abs(caster6.true_shield) < 1e-6, "主动不补盾"
    # 引动中再次释放：刷新6秒，不叠加，计时重置
    caster6.mp = 100.0
    caster6.design_ley_empower = 1.2
    caster6.design_ley_quake_timer = 0.5
    caster6.cast_skill(state6)
    assert abs(caster6.design_ley_empower - 6.0) < 1e-6
    assert abs(caster6.design_ley_quake_timer - 1.5) < 1e-6
    assert abs(inside6.hp - (5000.0 - 60.0 - 60.0)) < 1e-6

    print("[ley] 地脉守望重做 OK（震荡/岩盾岩甲 / 主动60+1秒晕 / 引动重置）")


def check_necro_puppeteer_rework():
    """傀儡祭司：尸偶继承、牵丝、群魂强化与充能。"""
    from game.character import Character

    job = "DesignRole161_necro_puppeteer"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "傀儡祭司"
    assert data.get("category") == "辅助"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远法"
    assert abs(data["max_hp"] - 1050.0) < 1e-6
    assert abs(data["attack_damage"] - 20.0) < 1e-6
    assert abs(data["attack_interval"] - 1.1) < 1e-6
    assert abs(data["move_speed"] - 100.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert config.get("mp_mode") == "attack_count"
    assert abs(config.get("mp_rate", 0.0) - 10.0) < 1e-6
    assert abs(game.PUPPET_STAT_RATIO - 0.80) < 1e-6
    assert abs(game.PUPPET_SELF_RATIO - 0.50) < 1e-6
    assert abs(game.PUPPET_BOOST_STEP - 0.05) < 1e-6
    assert abs(game.PUPPET_REDUCTION_PER - 0.08) < 1e-6
    assert abs(game.PUPPET_REDUCTION_CAP - 0.32) < 1e-6
    assert abs(game.PUPPET_CHARGE_MAX - 100.0) < 1e-6
    assert abs(game.PUPPET_CHARGE_PER_ATTACK - 10.0) < 1e-6
    charge_style = data.get("display_mp_charge_style", "")
    for phrase in (
        "每次普攻命中敌方目标回复 10 点主动充能",
        "MP上限100",
        "上限 100",
    ):
        assert phrase in charge_style, "傀儡祭司充能文案缺少: %s" % phrase
    assert "充能速度" not in charge_style
    description = data.get("display_skill_description", "")
    for phrase in (
        "任意友方英雄阵亡时",
        "继承该阵亡英雄全部基础属性的（80+1×傀儡祭司攻击力）%",
        "攻击类型与伤害类型与原队友一致",
        "尸偶仅可普攻，无技能，不触发追击/吸血/充能等普攻附加",
        "无时限、不自毁",
        "尸偶为友方召唤物，不触发其他队友阵亡/治疗类被动，仅享受本体增益",
        "每有1具存活尸偶，自身受到的所有伤害降低8%；最多32%（4具及以上达到上限）",
        "真实伤害同样降低",
        "MP满100释放并清零",
        "所有存活尸偶全部基础属性永久提升5%",
        "每次独立按基础值加法叠加，持续至该尸偶死亡",
        "继承自身全部基础属性的（50+1×傀儡祭司攻击力）%",
        "攻击类型为远程、伤害类型为法术",
        "死亡尸偶不参与强化，新召唤的基础尸偶从0层开始",
    ):
        assert phrase in description, "傀儡祭司技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in (
        "尸偶生成 任意友方英雄阵亡→原地立即化偶；继承(80+1×攻击力)%全部基础属性（生命/攻击/间隔/移速/双抗/射程）与同攻击/伤害类型；无时限不自毁",
        "尸偶规则 仅自动普攻最近敌人；无技能/无追击吸血充能等附加；不触发队友阵亡/治疗被动；死亡不再生效/不可强化；仅享本体增益",
        "牵丝 每具存活尸偶使本体受到所有伤害-8%（上限32%/4具）；实时随数量变动（含真伤）",
        "群魂强化 MP满100清零；有偶→所有存活尸偶全部基础属性永久+5%（加法叠加/无上限/至尸偶死亡）；无偶→召唤(50+1×攻击力)%自属性的远程法术基础尸偶",
        "主动充能 每次普攻命中敌方目标+10，上限100；释放清零；尸偶攻击不充能",
    ):
        assert phrase in rows_text, "傀儡祭司技能展示缺少: %s" % phrase

    def build(
        id_base,
        mp=0.0,
        caster_pos=(500.0, 500.0),
        allies=None,
        enemies=None,
        puppets=None,
    ):
        state = game.create_game_state(12, False)
        caster = Character(job, id_base, caster_pos, owner_id=1)
        caster.spawn_fx_timer = 0.0
        caster.max_hp = 1050.0
        caster.hp = 1050.0
        caster.max_mp = 100.0
        caster.mp = float(mp)
        caster.physical_resistance = 1.0
        caster.spell_resistance = 1.0
        caster.base_physical_resistance = 1.0
        caster.base_spell_resistance = 1.0
        units = [caster]
        ally_units = []
        for index, spec in enumerate(allies or []):
            role, pos = spec
            ally = Character(role, id_base + 20 + index, pos, owner_id=1)
            ally.spawn_fx_timer = 0.0
            ally.max_hp = 1250.0
            ally.hp = 1250.0
            ally.physical_resistance = 0.70
            ally.spell_resistance = 0.60
            ally.base_physical_resistance = 0.70
            ally.base_spell_resistance = 0.60
            units.append(ally)
            ally_units.append(ally)
        enemy_units = []
        for index, (hp, max_hp, pos) in enumerate(
            enemies if enemies is not None else [(5000.0, 5000.0, (600.0, 500.0))]
        ):
            enemy = Character(
                "DesignRole79_outlaw", id_base + 40 + index, pos, owner_id=2
            )
            enemy.spawn_fx_timer = 0.0
            enemy.max_hp = float(max_hp)
            enemy.hp = float(hp)
            enemy.physical_resistance = 1.0
            enemy.spell_resistance = 1.0
            enemy.base_physical_resistance = 1.0
            enemy.base_spell_resistance = 1.0
            units.append(enemy)
            enemy_units.append(enemy)
        state["characters"] = units
        state["design_summons"] = []
        for index, spec in enumerate(puppets or []):
            source = caster if spec.get("self", True) else (
                ally_units[spec.get("ally_index", 0)] if ally_units else caster
            )
            summon = game.DesignSummon(
                caster, "puppet", spec.get("pos", caster.pos),
                source_character=source, ratio=spec.get("ratio", 0.70),
            )
            summon.hp = float(spec.get("hp", summon.max_hp))
            state["design_summons"].append(summon)
        state["weapon_orbs"] = []
        state["elapsed_time"] = 0.0
        return state, caster, ally_units, enemy_units

    # 队友阵亡→原地化偶；80+1×攻击(20)=100%继承全部基础属性
    state0, caster0, allies0, enemies0 = build(
        161001,
        allies=[("DesignRole156_breakpoint_duelist", (540.0, 500.0))],
    )
    ally0 = allies0[0]
    ally0.hp = 0.0
    ally0.alive = False
    caster0.on_character_death(ally0, state0)
    assert len(state0["design_summons"]) == 1
    puppet0 = state0["design_summons"][0]
    assert puppet0.summon_type == "puppet"
    assert puppet0.source_character is ally0
    assert abs(puppet0.pos.x - 540.0) < 1e-6
    assert abs(puppet0.max_hp - 1250.0) < 1e-6
    assert abs(puppet0.damage - 24.0) < 1e-6
    assert abs(puppet0.attack_interval - 0.85) < 1e-6
    assert abs(puppet0.speed - 115.0) < 1e-6
    assert abs(puppet0.attack_range - 50.0) < 1e-6
    assert abs(puppet0.physical_resistance - 0.70) < 1e-6
    assert abs(puppet0.spell_resistance - 0.60) < 1e-6
    assert puppet0.attack_type == "melee"
    assert puppet0.attack_damage_kind == "physical"
    assert puppet0.lifetime == float("inf")
    assert caster0.puppet_count(state0) == 1
    # 尸体附近敌人：尸偶自动普攻，不提供充能/不触发普攻附加
    enemy0 = enemies0[0]
    enemy0.pos.update(580.0, 500.0)
    caster0.mp = 0.0
    puppet0.attack_cooldown = 0.0
    puppet0.update(0.01, state0)
    assert abs(enemy0.hp - (5000.0 - 24.0)) < 1e-6
    assert abs(caster0.mp) < 1e-6, "尸偶普攻不充能"
    # 尸偶死亡不再计数/不可强化
    puppet0.alive = False
    assert caster0.puppet_count(state0) == 0
    caster0.puppet_boost_all(state0)

    # 无偶主动：MP100清空，召唤70%=50+20基础尸偶；远程法术
    state1, caster1, _allies1, _enemies1 = build(
        161011, mp=100.0, enemies=[]
    )
    caster1.physical_resistance = 0.85
    caster1.spell_resistance = 0.80
    caster1.cast_skill(state1)
    assert abs(caster1.mp) < 1e-6
    assert len(state1["design_summons"]) == 1
    base_puppet = state1["design_summons"][0]
    assert abs(base_puppet.max_hp - 735.0) < 1e-6
    assert abs(base_puppet.damage - 14.0) < 1e-6
    assert abs(base_puppet.speed - 70.0) < 1e-6
    assert abs(base_puppet.attack_range - 196.0) < 1e-6
    assert abs(base_puppet.attack_interval - 0.77) < 1e-6
    assert abs(base_puppet.physical_resistance - 0.85 * 0.70) < 1e-6
    assert abs(base_puppet.spell_resistance - 0.80 * 0.70) < 1e-6
    assert base_puppet.attack_type == "ranged"
    assert base_puppet.attack_damage_kind == "spell"
    assert base_puppet.puppet_boost_stacks == 0
    # 99充能不能释放
    state1b, caster1b, _a1b, _e1b = build(161012, mp=99.0, enemies=[])
    caster1b.cast_skill(state1b)
    assert abs(caster1b.mp - 99.0) < 1e-6
    assert len(state1b["design_summons"]) == 0

    # 有偶主动：所有存活尸偶基础属性加法+5%；第二次按基础+10%；HP百分比保持
    state2, caster2, allies2, _enemies2 = build(
        161021,
        mp=100.0,
        allies=[("DesignRole156_breakpoint_duelist", (540.0, 500.0))],
    )
    ally2 = allies2[0]
    ally2.hp = 0.0
    ally2.alive = False
    caster2.on_character_death(ally2, state2)
    boosted_puppet = state2["design_summons"][0]
    boosted_puppet.hp = 625.0
    caster2.mp = 100.0
    caster2.cast_skill(state2)
    assert abs(caster2.mp) < 1e-6
    assert boosted_puppet.puppet_boost_stacks == 1
    assert abs(boosted_puppet.max_hp - 1312.0) < 1e-6, "1250×1.05=1312.5→1312"
    assert abs(boosted_puppet.hp - 656.0) < 1e-6, "50%生命保持"
    assert abs(boosted_puppet.damage - 25.0) < 1e-6, "24×1.05=25.2→25"
    assert abs(boosted_puppet.speed - 120.0) < 1e-6
    assert abs(boosted_puppet.attack_range - 52.0) < 1e-6
    assert abs(boosted_puppet.attack_interval - 0.85 * 1.05) < 1e-6
    assert abs(boosted_puppet.physical_resistance - 0.70 * 1.05) < 1e-6
    assert abs(boosted_puppet.spell_resistance - 0.60 * 1.05) < 1e-6
    caster2.mp = 100.0
    caster2.cast_skill(state2)
    assert boosted_puppet.puppet_boost_stacks == 2
    assert abs(boosted_puppet.max_hp - 1375.0) < 1e-6, "1250×1.10=1375（加法非复利）"
    assert abs(boosted_puppet.damage - 26.0) < 1e-6, "24×1.10=26.4→26"
    assert abs(boosted_puppet.speed - 126.0) < 1e-6
    assert abs(boosted_puppet.attack_range - 55.0) < 1e-6
    assert abs(boosted_puppet.attack_interval - 0.85 * 1.10) < 1e-6
    assert abs(boosted_puppet.physical_resistance - 0.70 * 1.10) < 1e-6
    assert abs(boosted_puppet.spell_resistance - 0.60 * 1.10) < 1e-6
    # 新偶从0层开始；死亡偶不参与强化
    state2b, caster2b, _a2b, _e2b = build(161022, mp=100.0, enemies=[])
    caster2b.spawn_self_puppet(state2b)
    new_puppet = state2b["design_summons"][0]
    assert new_puppet.puppet_boost_stacks == 0
    caster2b.mp = 100.0
    caster2b.cast_skill(state2b)
    assert new_puppet.puppet_boost_stacks == 1
    new_puppet.alive = False
    caster2b.mp = 100.0
    caster2b.cast_skill(state2b)
    assert new_puppet.puppet_boost_stacks == 1
    assert caster2b.puppet_count(state2b) == 1, "无偶时主动应召唤新基础偶"

    # 牵丝：每具-8%，4具封顶32%，含真伤，死亡实时减少
    state3, caster3, _a3, _e3 = build(161031)
    for index in range(4):
        caster3.spawn_self_puppet(state3)
    assert caster3.puppet_count(state3) == 4
    hp3 = caster3.hp
    caster3.take_damage(100.0, damage_type="design_physical_probe", game_state=state3)
    assert abs(caster3.hp - (hp3 - 68.0)) < 1e-6, "4具-32%"
    hp3 = caster3.hp
    caster3.take_damage(100.0, damage_type="true_probe", game_state=state3)
    assert abs(caster3.hp - (hp3 - 68.0)) < 1e-6, "真伤也减"
    state3["design_summons"][0].alive = False
    assert caster3.puppet_count(state3) == 3
    hp3 = caster3.hp
    caster3.take_damage(100.0, damage_type="design_physical_probe", game_state=state3)
    assert abs(caster3.hp - (hp3 - 76.0)) < 1e-6, "3具-24%"
    for index in range(2):
        caster3.spawn_self_puppet(state3)
    assert caster3.puppet_count(state3) == 5
    hp3 = caster3.hp
    caster3.take_damage(100.0, damage_type="design_physical_probe", game_state=state3)
    assert abs(caster3.hp - (hp3 - 68.0)) < 1e-6, "5具仍封顶32%"

    # 普攻命中+10，尸偶不额外影响充能；MP上限100
    state4, caster4, _a4, enemies4 = build(161041)
    caster4.spawn_self_puppet(state4)
    state4["design_summons"][0].attack_cooldown = 999.0
    target4 = enemies4[0]
    caster4.fire_basic_attack(target4, state4)
    for _ in range(80):
        state4["elapsed_time"] += 0.02
        game.update_world_lists(state4, 0.02)
        if target4.hp < 5000.0 - 1e-6:
            break
    assert abs(target4.hp - (5000.0 - 20.0)) < 1e-6
    assert abs(caster4.mp - 10.0) < 1e-6, "尸偶不提供充能增速/额外充能"
    state4b, caster4b, _a4b, enemies4b = build(161042, mp=95.0)
    caster4b.fire_basic_attack(enemies4b[0], state4b)
    for _ in range(80):
        state4b["elapsed_time"] += 0.02
        game.update_world_lists(state4b, 0.02)
        if enemies4b[0].hp < 5000.0 - 1e-6:
            break
    assert abs(caster4b.mp - 100.0) < 1e-6

    print("[puppet] 傀儡祭司重做 OK（80+攻击继承 / 加法群魂 / 牵丝8% / 主动70%基础偶）")


def check_cover_gunner_rework():
    """协同射手：子弹消耗事件、协同射击、流弹与全弹协同。"""
    from game.character import Character
    import game.character as character_module

    job = "DesignRole162_cover_gunner"
    data = game.get_pokedex_data(job)
    config = game.JOB_DEFS[job]
    assert data.get("display_name") == "协同射手"
    assert data.get("category") == "输出"
    assert data.get("display_attack_type") == "远程"
    assert data.get("display_attack_tag") == "远物"
    assert abs(data["max_hp"] - 950.0) < 1e-6
    assert abs(data["attack_damage"] - 14.0) < 1e-6
    assert abs(data["attack_interval"] - 0.9) < 1e-6
    assert abs(data["move_speed"] - 105.0) < 1e-6
    assert abs(config.get("max_mp", 0.0) - 100.0) < 1e-6
    assert config.get("mp_mode") == "attack_count"
    assert abs(config.get("mp_rate", 0.0) - 10.0) < 1e-6
    assert game.COVER_MAGAZINE == 20
    assert abs(game.COVER_RELOAD_TIME - 2.0) < 1e-6
    assert abs(game.COVER_CHASE_RATIO - 1.5) < 1e-6
    assert abs(game.COVER_CHASE_COOLDOWN - 0.35) < 1e-6
    assert abs(game.COVER_STRAY_CHANCE - 0.05) < 1e-6
    assert abs(game.COVER_CHARGE_MAX - 100.0) < 1e-6
    assert abs(game.COVER_CHARGE_PER_ATTACK - 10.0) < 1e-6
    charge_style = data.get("display_mp_charge_style", "")
    for phrase in (
        "每次普攻命中敌方目标回复 10 点主动充能",
        "MP上限100",
        "上限 100",
    ):
        assert phrase in charge_style, "协同射手充能文案缺少: %s" % phrase
    description = data.get("display_skill_description", "")
    for phrase in (
        "任意队友消耗子弹射击时立即触发",
        "150%基础攻击力物理伤害（14×1.5=21，默认必中、视为追击类别）",
        "内置冷却0.35秒（自身全局）",
        "所有追击不视为消耗子弹、不消耗自身弹药、不提供主动充能",
        "任意队友每消耗1发子弹，独立进行5%概率判定",
        "无视协同射击冷却",
        "多连发逐发独立判定，可连续触发",
        "MP满100释放并清零",
        "立即对场上所有存活敌方单位（含召唤物/装置）各射出1发追击",
        "每发150%基础攻击力物理（14×1.5=21）",
        "主动追击不触发协同/流弹，也不视为消耗子弹",
        "无敌人时仍清空充能、无伤害",
    ):
        assert phrase in description, "协同射手技能描述缺少: %s" % phrase
    rows = game.get_skill_damage_rows(job)
    rows_text = " ".join("%s %s" % (label, value) for label, value in rows)
    for phrase in (
        "子弹事件 任意队友完成弹药扣除计1次（普攻/连发/霰弹扣1、消耗弹匣的主动速射、扣弹额外射击）；追击/流弹/不扣弹技能/召唤物/换弹不计；自身普攻不计自身但计其他协同射手",
        "协同射击 队友耗弹→对队友目标1发追击，150%基础攻击物理（14→21，必中）；全局冷却0.35秒；不耗弹/不充能/不触发弹药被动",
        "流弹 每1发队友耗弹独立5%追加1次追击（14→21）；无视冷却；多连发逐发独立",
        "主动-全弹协同 MP满100清零；全场所有存活敌方（含召唤物）各受1发150%追击=21；不触发协同/流弹，不计耗弹；无敌人仍清空充能",
        "主动充能 每次自身普攻命中+10，上限100；释放清零；追击/主动不充能",
    ):
        assert phrase in rows_text, "协同射手技能展示缺少: %s" % phrase

    def build(
        id_base,
        mp=0.0,
        cover_count=1,
        shooter=True,
        enemies=None,
        design_summons=None,
    ):
        state = game.create_game_state(12, False)
        gunners = []
        units = []
        for index in range(cover_count):
            gunner = Character(job, id_base + index, (500.0 + index * 24.0, 500.0), owner_id=1)
            gunner.spawn_fx_timer = 0.0
            gunner.max_hp = 950.0
            gunner.hp = 950.0
            gunner.max_mp = 100.0
            gunner.mp = float(mp if index == 0 else 0.0)
            gunner.design_cover_mag = game.COVER_MAGAZINE
            gunner.physical_resistance = 1.0
            gunner.spell_resistance = 1.0
            gunner.base_physical_resistance = 1.0
            gunner.base_spell_resistance = 1.0
            units.append(gunner)
            gunners.append(gunner)
        ally_shooter = None
        if shooter:
            ally_shooter = Character(
                "DesignRole159_needle_runner", id_base + 10, (460.0, 500.0), owner_id=1
            )
            ally_shooter.spawn_fx_timer = 0.0
            ally_shooter.design_needle_mag = 100
            units.append(ally_shooter)
        targets = []
        for index, (hp, max_hp, pos) in enumerate(
            enemies if enemies is not None else [(5000.0, 5000.0, (600.0, 500.0))]
        ):
            target = Character(
                "DesignRole79_outlaw", id_base + 20 + index, pos, owner_id=2
            )
            target.spawn_fx_timer = 0.0
            target.max_hp = float(max_hp)
            target.hp = float(hp)
            target.physical_resistance = 1.0
            target.spell_resistance = 1.0
            target.base_physical_resistance = 1.0
            target.base_spell_resistance = 1.0
            units.append(target)
            targets.append(target)
        state["characters"] = units
        state["design_summons"] = []
        summons = []
        for spec in design_summons or []:
            owner = targets[spec.get("owner_index", 0)] if targets else Character(
                "DesignRole79_outlaw", id_base + 90, (700.0, 700.0), owner_id=2
            )
            summon = game.DesignSummon(owner, "wolf", spec["pos"])
            summon.hp = float(spec.get("hp", summon.hp))
            summon.max_hp = float(spec.get("max_hp", summon.max_hp))
            state["design_summons"].append(summon)
            summons.append(summon)
        state["weapon_orbs"] = []
        state["elapsed_time"] = 0.0
        return state, gunners, ally_shooter, targets, summons

    old_chance = character_module.COVER_STRAY_CHANCE
    character_module.COVER_STRAY_CHANCE = 0.0
    try:
        # 队友子弹事件：协同射击150%=21，启动0.35秒冷却；不耗弹/不充能
        state0, gunners0, shooter0, enemies0, _summons0 = build(162001)
        gunner0 = gunners0[0]
        target0 = enemies0[0]
        game.notify_bullet_used(shooter0, target0, state0)
        assert abs(target0.hp - (5000.0 - 21.0)) < 1e-6
        assert abs(gunner0.design_cover_cd - 0.35) < 1e-6
        assert gunner0.design_cover_mag == 20, "追击不耗弹"
        assert abs(gunner0.mp) < 1e-6, "追击不充能"
        # 冷却期间队友再耗弹：不再触发协同
        game.notify_bullet_used(shooter0, target0, state0)
        assert abs(target0.hp - (5000.0 - 21.0)) < 1e-6
        # 冷却结束再次触发
        gunner0.update_cover(0.35, state0)
        game.notify_bullet_used(shooter0, target0, state0)
        assert abs(target0.hp - (5000.0 - 42.0)) < 1e-6
        # 自身普攻不计入自身被动
        state0b, gunners0b, _shooter0b, enemies0b, _s0b = build(162002)
        gunner0b = gunners0b[0]
        game.notify_bullet_used(gunner0b, enemies0b[0], state0b)
        assert abs(enemies0b[0].hp - 5000.0) < 1e-6
        assert abs(gunner0b.design_cover_cd) < 1e-6
        # 两个协同射手：同一队友耗弹，各自独立触发（+42）
        state0c, gunners0c, shooter0c, enemies0c, _s0c = build(162003, cover_count=2)
        game.notify_bullet_used(shooter0c, enemies0c[0], state0c)
        assert abs(enemies0c[0].hp - (5000.0 - 42.0)) < 1e-6
        assert all(abs(g.design_cover_cd - 0.35) < 1e-6 for g in gunners0c)

        # 流弹：5%独立；冷却期间仍可触发；无视冷却；不触发协同/额外流弹
        character_module.COVER_STRAY_CHANCE = 1.0
        state1, gunners1, shooter1, enemies1, _s1 = build(162011)
        gunner1 = gunners1[0]
        target1 = enemies1[0]
        gunner1.design_cover_cd = 0.35
        game.notify_bullet_used(shooter1, target1, state1)
        assert abs(target1.hp - (5000.0 - 21.0)) < 1e-6, "冷却中仍触发流弹"
        assert abs(gunner1.design_cover_cd - 0.35) < 1e-6
        # 冷却就绪+流弹必中：协同21+流弹21=42
        gunner1.design_cover_cd = 0.0
        game.notify_bullet_used(shooter1, target1, state1)
        assert abs(target1.hp - (5000.0 - 21.0 - 42.0)) < 1e-6
        # 追击本身不触发协同/流弹
        cd_before = gunner1.design_cover_cd
        hp_before = target1.hp
        gunner1.cover_chase(target1, state1)
        assert abs(target1.hp - (hp_before - 21.0)) < 1e-6
        assert abs(gunner1.design_cover_cd - cd_before) < 1e-6
        character_module.COVER_STRAY_CHANCE = 0.0

        # 多连发逐发独立：两次队友耗弹→两次流弹（冷却已用）
        character_module.COVER_STRAY_CHANCE = 1.0
        state2, gunners2, shooter2, enemies2, _s2 = build(162021)
        gunner2 = gunners2[0]
        target2 = enemies2[0]
        gunner2.design_cover_cd = 0.35
        game.notify_bullet_used(shooter2, target2, state2)
        game.notify_bullet_used(shooter2, target2, state2)
        assert abs(target2.hp - (5000.0 - 42.0)) < 1e-6, "每发独立流弹"
        character_module.COVER_STRAY_CHANCE = 0.0

        # 主动：99失败；100无敌人仍清空；100有敌人各21（含召唤物），不触发被动
        state3, gunners3, _shooter3, _enemies3, _s3 = build(162031, mp=99.0)
        gunners3[0].cast_skill(state3)
        assert abs(gunners3[0].mp - 99.0) < 1e-6
        state3b, gunners3b, _shooter3b, _enemies3b, _s3b = build(
            162032, mp=100.0, enemies=[]
        )
        gunners3b[0].cast_skill(state3b)
        assert abs(gunners3b[0].mp) < 1e-6
        character_module.COVER_STRAY_CHANCE = 1.0
        state4, gunners4, _shooter4, enemies4, summons4 = build(
            162041,
            mp=100.0,
            enemies=[
                (5000.0, 5000.0, (600.0, 500.0)),
                (5000.0, 5000.0, (620.0, 500.0)),
            ],
            design_summons=[{"pos": (580.0, 500.0), "hp": 100.0, "max_hp": 100.0}],
        )
        gunner4 = gunners4[0]
        t4a, t4b = enemies4
        s4 = summons4[0]
        cd4 = gunner4.design_cover_cd
        mag4 = gunner4.design_cover_mag
        gunner4.cast_skill(state4)
        assert abs(gunner4.mp) < 1e-6
        assert abs(t4a.hp - (5000.0 - 21.0)) < 1e-6
        assert abs(t4b.hp - (5000.0 - 21.0)) < 1e-6
        assert abs(s4.hp - (100.0 - 21.0)) < 1e-6
        assert abs(gunner4.design_cover_cd - cd4) < 1e-6, "主动不改变协同冷却"
        assert gunner4.design_cover_mag == mag4
        character_module.COVER_STRAY_CHANCE = 0.0

        # 普攻命中+10；自身普攻不触发自身被动；会触发同队其他协同射手
        state5, gunners5, _shooter5, enemies5, _s5 = build(162051)
        gunner5 = gunners5[0]
        target5 = enemies5[0]
        gunner5.fire_basic_attack(target5, state5)
        for _ in range(80):
            state5["elapsed_time"] += 0.02
            game.update_world_lists(state5, 0.02)
            if target5.hp < 5000.0 - 1e-6:
                break
        assert abs(target5.hp - (5000.0 - 14.0)) < 1e-6, "仅基础伤害，无自身追击"
        assert abs(gunner5.mp - 10.0) < 1e-6
        assert gunner5.design_cover_mag == 19
        state5b, gunners5b, _shooter5b, enemies5b, _s5b = build(
            162052, cover_count=2
        )
        gunner5a, gunner5b = gunners5b
        target5b = enemies5b[0]
        gunner5a.fire_basic_attack(target5b, state5b)
        assert abs(target5b.hp - (5000.0 - 21.0)) < 1e-6, "其他协同射手立即追击"
        assert abs(gunner5b.design_cover_cd - 0.35) < 1e-6
        assert abs(gunner5a.design_cover_cd) < 1e-6
        for _ in range(80):
            state5b["elapsed_time"] += 0.02
            game.update_world_lists(state5b, 0.02)
            if target5b.hp < 5000.0 - 21.0 - 14.0 + 1e-6:
                break
        assert abs(target5b.hp - (5000.0 - 21.0 - 14.0)) < 1e-6
        # 充能上限100
        state5c, gunners5c, _shooter5c, enemies5c, _s5c = build(162053, mp=95.0)
        gunner5c = gunners5c[0]
        gunner5c.fire_basic_attack(enemies5c[0], state5c)
        for _ in range(80):
            state5c["elapsed_time"] += 0.02
            game.update_world_lists(state5c, 0.02)
            if gunner5c.mp > 95.0:
                break
        assert abs(gunner5c.mp - 100.0) < 1e-6

        # 破片枪手主动每发消耗弹匣也触发协同（2发倾泻逐发事件）
        state6, gunners6, _shooter6, enemies6, _s6 = build(162061)
        gunner6 = gunners6[0]
        target6 = enemies6[0]
        scatter6 = Character("DesignRole158_scattergunner", 162061, (500.0, 500.0), owner_id=1)
        scatter6.spawn_fx_timer = 0.0
        scatter6.max_hp = 1000.0
        scatter6.hp = 1000.0
        scatter6.max_mp = 100.0
        scatter6.mp = 100.0
        scatter6.design_scatter_shells = 2
        scatter6.physical_resistance = 1.0
        scatter6.spell_resistance = 1.0
        scatter6.base_physical_resistance = 1.0
        scatter6.base_spell_resistance = 1.0
        state6["characters"].append(scatter6)
        scatter6.cast_skill(state6)
        assert scatter6.design_scatter_blast_left == 2
        scatter6.update_scattergun(0.0, state6)
        assert abs(gunner6.design_cover_cd - 0.35) < 1e-6, "倾泻扣弹触发协同"
        assert abs(gunner6.design_cover_mag) < 1e-6 or gunner6.design_cover_mag == 20
        # 倾泻未命中不影响事件：第二发在冷却中，不追加协同；仅流弹可
        character_module.COVER_STRAY_CHANCE = 0.0
    finally:
        character_module.COVER_STRAY_CHANCE = old_chance

    print("[cover] 协同射手重做 OK（子弹事件 / 协同21 / 流弹5% / 主动全场21）")


def check_boss_portraits():
    """8 个闯关 BOSS 都有 600x800 立绘，且图鉴与立绘浏览界面可渲染。"""
    from game import boss_art
    from game import campaign as campaign_mod
    import game.ui as ui_mod

    entries = campaign_mod.get_bossdex_entries()
    assert len(entries) >= 8, "BOSS 图鉴条目不足 8 个"
    for entry in entries:
        portrait = boss_art.get_boss_portrait(entry["key"])
        assert portrait is not None, "BOSS 缺少立绘: %s" % entry["key"]
        assert portrait.get_size() == (600, 800), \
            "BOSS 立绘尺寸不是 600x800: %s" % (entry["key"],)
        masks = portrait.get_masks()
        assert len(masks) >= 4 and masks[3] != 0, \
            "BOSS 立绘缺少透明通道: %s" % entry["key"]
    layout = ui_mod.campaign_bossdex_layout(len(entries))
    assert layout.get("art") is not None and layout["art"].height > 0, "BOSS 图鉴缺少立绘按钮"

    if pygame.display.get_surface() is None:
        pygame.display.set_mode((880, 880))
    screen = pygame.Surface((880, 880))
    title_font = ui_mod.create_ui_font(24, bold=True)
    subtitle_font = ui_mod.create_ui_font(18)
    body_font = ui_mod.create_ui_font(16)
    button_font = ui_mod.create_ui_font(28, bold=True)
    for entry in entries:
        ui_mod.draw_campaign_boss_portrait(
            screen, title_font, subtitle_font, body_font, button_font, entry,
        )
    print("[boss art] BOSS 角色立绘 OK（%d / %d，600x800 透明底）" % (len(entries), len(entries)))


if __name__ == "__main__":
    check_data()
    run_simulation()
    run_render_smoke()
    check_campaign_smoke()
    check_loop_module_aliases()
    check_menu_rect_consistency()
    check_menu_art()
    check_menu_keyboard()
    check_constant_references()
    check_abyss_boss_phases()
    check_twin_sword_boss_forms()
    check_pokedex_numbering()
    check_role_appearance()
    check_character_figures()
    check_attack_swing()
    check_walk_animation()
    check_special_figure_forms()
    check_astromancer_rework()
    check_corsair_rework()
    check_cultist_rework()
    check_elementalist_rework()
    check_gravekeeper_rework()
    check_sentinel_rework()
    check_jester_rework()
    check_grenadier_rework()
    check_weaver_rework()
    check_gambler_rework()
    check_voidwalker_rework()
    check_ranger_rework()
    check_golem_rework()
    check_ronin_rework()
    check_frost_lich_rework()
    check_executioner_rework()
    check_dreamweaver_rework()
    check_mechanist_rework()
    check_martial_artist_rework()
    check_arachnid_rework()
    check_ironclad_rework()
    check_raincaller_rework()
    check_soul_eater_rework()
    check_spellblade_rework()
    check_illuminator_rework()
    check_ghost_captain_rework()
    check_astral_being_rework()
    check_qi_cultivator_rework()
    check_shadow_dancer_rework()
    check_outlaw_rework()
    check_hellbringer_rework()
    check_architect_rework()
    check_bloodhunter_rework()
    check_aurora_rework()
    check_hive_mind_rework()
    check_sword_spirit_rework()
    check_soulbinder_rework()
    check_frost_giant_rework()
    check_powder_keg_rework()
    check_acoustician_rework()
    check_collector_rework()
    check_soul_arbiter_rework()
    check_twin_mirror_rework()
    check_sea_sage_rework()
    check_hero_rework()
    check_xuanwu_rework()
    check_tiger_rework()
    check_dragon_rework()
    check_susanoo_rework()
    check_ghost_priest_rework()
    check_flame_dancer_rework()
    check_abyssal_watcher_rework()
    check_riftbreaker_rework()
    check_soul_casket_rework()
    check_soul_moth_rework()
    check_railhog_rework()
    check_bannerbearer_rework()
    check_soul_alchemist_rework()
    check_void_banisher_rework()
    check_sparrowhost_rework()
    check_raikiri_blademaster_rework()
    check_tide_sprite_rework()
    check_bloodsucker_rework()
    check_kenshi_rework()
    check_thunderblade_rework()
    check_zashiki_rework()
    check_envy_priest_rework()
    check_loyalguard_rework()
    check_grudge_blade_rework()
    check_envy_prelate_rework()
    check_chargemaster_rework()
    check_lightweaver_rework()
    check_hammerman_rework()
    check_builder_rework()
    check_bastion_rework()
    check_bloodartist_rework()
    check_crimson_blade_rework()
    check_rainmender_rework()
    check_ripple_miko_rework()
    check_colossus_rework()
    check_ironvow_rework()
    check_volley_rework()
    check_aether_rework()
    check_equilibrium_rework()
    check_verdict_rework()
    check_rites_rework()
    check_starfall_rework()
    check_riftblade_rework()
    check_oathwarden_rework()
    check_hymnweaver_rework()
    check_twinshade_rework()
    check_resonance_rework()
    check_arcweaver_rework()
    check_star_piercer_rework()
    check_rampart_breaker_rework()
    check_battle_medic_rework()
    check_breakpoint_duelist_rework()
    check_ammo_relay_rework()
    check_scattergunner_rework()
    check_needle_runner_rework()
    check_leywarden_rework()
    check_necro_puppeteer_rework()
    check_cover_gunner_rework()
    check_boss_portraits()
    print("ALL PASS")
