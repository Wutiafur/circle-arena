# -*- coding: utf-8 -*-
"""世界层：刷怪 / 场景绘制 / 游戏状态创建 / 世界列表更新（顶层消费者）。"""
import random
import math

import pygame

from game.data import *
from game.utils import *
from game.engine import *
from game.character import *
from game import menu_art


_THEME_GRID_SURFACE = None

def spawn_characters(count, arena_rect):
    characters = []
    job_names = get_battle_job_names()
    attempts = 0
    while len(characters) < count and attempts < 600:
        attempts += 1
        pos = random_spawn_point(arena_rect, CHARACTER_RADIUS + 14)
        if all((other.pos - pos).length() > CHARACTER_SIZE * 1.9 for other in characters):
            job_name = random.choice(job_names)
            characters.append(Character(job_name, len(characters) + 1, pos))
    while len(characters) < count:
        characters.append(
            Character(random.choice(job_names), len(characters) + 1, random_spawn_point(arena_rect, CHARACTER_RADIUS + 4))
        )
    return characters


def draw_grid(surface):
    """战斗 / 布阵网格：使用压暗的史诗斗场背景，保持网格可读性。"""
    global _THEME_GRID_SURFACE
    if _THEME_GRID_SURFACE is None:
        base = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT))
        menu_art.draw_app_backdrop(base)
        for x in range(0, SCREEN_WIDTH, 40):
            pygame.draw.line(base, (24, 34, 48), (x, 0), (x, SCREEN_HEIGHT), 1)
        for y in range(0, SCREEN_HEIGHT, 40):
            pygame.draw.line(base, (24, 34, 48), (0, y), (SCREEN_WIDTH, y), 1)
        for x in range(0, SCREEN_WIDTH, 160):
            pygame.draw.line(base, (44, 62, 84), (x, 0), (x, SCREEN_HEIGHT), 1)
        for y in range(0, SCREEN_HEIGHT, 160):
            pygame.draw.line(base, (44, 62, 84), (0, y), (SCREEN_WIDTH, y), 1)
        _THEME_GRID_SURFACE = base
    if surface.get_size() == _THEME_GRID_SURFACE.get_size():
        surface.blit(_THEME_GRID_SURFACE, (0, 0))
    else:
        surface.blit(pygame.transform.smoothscale(_THEME_GRID_SURFACE, surface.get_size()), (0, 0))


def draw_ui(surface, title_font, small_font, game_state):
    header_rect = pygame.Rect(ARENA_RECT.left, 10, ARENA_RECT.width, 46)
    draw_panel(surface, header_rect, (16, 22, 30), accent_color=MENU_ACCENT, radius=12, shadow_offset=(2, 3))

    title = title_font.render("圆环斗场 · 自动对战", True, TEXT_COLOR)
    surface.blit(title, (header_rect.left + 14, header_rect.top + 8))
    alive_characters = get_living_main_characters(game_state)
    elapsed = small_font.render(f"时间 {int(game_state.get('elapsed_time', 0.0)) // 60:02d}:{int(game_state.get('elapsed_time', 0.0)) % 60:02d}", True, (150, 164, 180))
    surface.blit(elapsed, (header_rect.left + 320, header_rect.top + 13))
    alive_label = small_font.render(f"存活 {len(alive_characters)}/{len(game_state.get('battle_participants', []))}", True, (110, 190, 140))
    surface.blit(alive_label, alive_label.get_rect(topright=(header_rect.right - 16, header_rect.top + 13)))

    # 终局坍缩提示：开战后 60 秒起安全圈收缩
    safe_radius = game_state.get("arena_safe_radius")
    if safe_radius is not None and safe_radius < SHRINK_INITIAL_RADIUS - 0.5:
        shrink_label = small_font.render("终局坍缩 · 撤入安全圈", True, SHRINK_HILITE_COLOR)
        surface.blit(shrink_label, (header_rect.left + 470, header_rect.top + 13))

    if game_state["winner_text"]:
        banner = title_font.render(game_state["winner_text"], True, BORDER_COLOR)
        banner_rect = banner.get_rect(center=(SCREEN_WIDTH // 2, 64))
        background = banner_rect.inflate(28, 12)
        draw_panel(surface, background, (20, 26, 36), accent_color=(198, 212, 236), radius=10, shadow_offset=(2, 2))
        surface.blit(banner, banner_rect)


def get_shrink_start_time(game_state):
    """终局坍缩的开战秒数：基准 75 秒，每多 1 名参战角色提前 1 秒（20 人死斗 → 61 秒）。"""
    participants = game_state.get("battle_participants") or game_state.get("characters") or []
    extra_players = max(0, len(participants) - SHRINK_BASE_PLAYERS)
    return max(SHRINK_MIN_START_TIME, SHRINK_START_TIME - extra_players * SHRINK_PER_PLAYER)


def create_game_state(player_count, timed_weapon_orb_drops_enabled=True):
    # 每场开局重置玄血条登场记忆
    Character._blood_visual_seen = False
    Character._blood_visual_enabled = False
    characters = spawn_characters(player_count, ARENA_RECT)
    initial_orb = spawn_weapon_orb(ARENA_RECT, characters, []) if timed_weapon_orb_drops_enabled else None
    weapon_orbs = [initial_orb] if initial_orb is not None else []
    return {
        "characters": characters,
        "battle_participants": list(characters),
        "projectiles": [],
        "melee_effects": [],
        "melee_sparks": [],
        "blade_waves": [],
        "summons": [],
        "mines": [],
        "decoys": [],
        "beam_events": [],
        "attack_fx": [],
        "spell_trail_particles": [],
        "poison_fields": [],
        "frost_comets": [],
        "shield_walls": [],
        "totems": [],
        "banners": [],
        "design_summons": [],
        "design_effects": [],
        "design_death_positions": [],
        "global_time_stop_timer": 0.0,
        "global_time_stop_owner": None,
    "global_rain_timer": 0.0,
    "global_rain_owner": None,
    "global_rain_tick": 0.0,
    "global_rain_damage": 0.0,
        # 144 苍穹术士【星陨天穹】全屏流星雨
        "global_starfall_timer": 0.0,
        "global_starfall_owner": None,
        "global_starfall_tick": 0.0,
        "global_starfall_spawned": 0,
        # 145 断界剑豪【十方断界】刀痕光带 + 起手全屏冷光
        "global_riftblade_segments": [],
        "global_riftblade_flash": 0.0,
        # 终局坍缩：安全圈半径 / 圈外伤害结算计时
        "arena_safe_radius": SHRINK_INITIAL_RADIUS,
        "shrink_tick": 0.0,
        "shrink_overtime": 0.0,
        "rain_splashes": [],
        "last_design_skill_token": None,
        "weapon_orbs": weapon_orbs,
        "design_shadow_daggers": [],
        "weapon_orb_target": WEAPON_ORB_TARGET if timed_weapon_orb_drops_enabled else 0,
        "weapon_orb_timer": WEAPON_ORB_RESPAWN_DELAY if timed_weapon_orb_drops_enabled else 0.0,
        "timed_weapon_orb_drops_enabled": timed_weapon_orb_drops_enabled,
        "damage_texts": [],
        "death_particles": [],
        "kill_banners": [],
        "shake_timer": 0.0,
        "shake_magnitude": 0.0,
        "winner_text": "",
        "winner_character": None,
        "result_recorded": False,
        "elapsed_time": 0.0,
    }


def update_weapon_orbs(game_state, dt):
    for orb in game_state["weapon_orbs"]:
        if orb.alive and orb.lifetime is not None:
            orb.lifetime -= dt
            if orb.lifetime <= 0:
                orb.alive = False
    game_state["weapon_orbs"] = [orb for orb in game_state["weapon_orbs"] if orb.alive]
    game_state["design_shadow_daggers"] = [
        dagger for dagger in game_state.get("design_shadow_daggers", []) if dagger.alive
    ]
    if not game_state.get("timed_weapon_orb_drops_enabled", True):
        return
    if len(game_state["weapon_orbs"]) >= game_state["weapon_orb_target"]:
        game_state["weapon_orb_timer"] = WEAPON_ORB_RESPAWN_DELAY
        return
    game_state["weapon_orb_timer"] -= dt
    if game_state["weapon_orb_timer"] <= 0:
        orb = spawn_weapon_orb(ARENA_RECT, game_state["characters"], game_state["weapon_orbs"])
        game_state["weapon_orbs"].append(orb)
        game_state["weapon_orb_timer"] = WEAPON_ORB_RESPAWN_DELAY


def update_world_lists(game_state, dt):
    if game_state["global_time_stop_timer"] > 0:
        game_state["global_time_stop_timer"] = max(0.0, game_state["global_time_stop_timer"] - dt)
        if game_state["global_time_stop_timer"] == 0:
            game_state["global_time_stop_owner"] = None
    if game_state["global_rain_timer"] > 0:
        game_state["global_rain_timer"] = max(0.0, game_state["global_rain_timer"] - dt)
        game_state["global_rain_tick"] += dt
        while game_state["global_rain_tick"] >= DESIGN_RAIN_INTERVAL:
            game_state["global_rain_tick"] -= DESIGN_RAIN_INTERVAL
            rain_damage = max(
                0.0, float(game_state.get("global_rain_damage", DESIGN_RAIN_DAMAGE))
            )
            rain_owner = next(
                (c for c in game_state["characters"] if c.owner_id == game_state["global_rain_owner"]),
                None,
            )
            for target in get_targetables(game_state):
                if target.alive and target.owner_id != game_state["global_rain_owner"]:
                    if isinstance(target, Character):
                        target.apply_slow(DESIGN_RAIN_SLOW, DESIGN_RAIN_SLOW_REFRESH)
                    target.take_damage(rain_damage, source=rain_owner, damage_type="design_spell_rain", game_state=game_state)
        # 雨特效：斜雨丝（时间相位推进）+ 随机溅水花
        rain_elapsed = DESIGN_RAIN_DURATION - game_state["global_rain_timer"]
        game_state["rain_elapsed"] = rain_elapsed
        splashes = game_state.get("rain_splashes", [])
        for splash in splashes:
            splash["t"] += dt
        if len(splashes) < RAIN_SPLASH_COUNT and random.random() < 0.75:
            splashes.append({
                "x": random.uniform(ARENA_RECT.left + 8.0, ARENA_RECT.right - 8.0),
                "y": random.uniform(ARENA_RECT.top + 6.0, ARENA_RECT.bottom - 6.0),
                "t": 0.0,
            })
        game_state["rain_splashes"] = [s for s in splashes if s["t"] < RAIN_SPLASH_LIFETIME]
        if game_state["global_rain_timer"] == 0:
            game_state["global_rain_owner"] = None
            game_state["rain_splashes"] = []

    # 144 苍穹术士【星陨天穹】：5秒50颗流星；70%追击最高星标，30%随机敌方落点；结束全场炸裂
    if game_state.get("global_starfall_timer", 0.0) > 0:
        game_state["global_starfall_timer"] = max(0.0, game_state["global_starfall_timer"] - dt)
        if game_state["global_starfall_timer"] < 1e-9:
            game_state["global_starfall_timer"] = 0.0
        game_state["global_starfall_tick"] += dt
        owner_id = game_state.get("global_starfall_owner")
        while (
            game_state.get("global_starfall_spawned", 0) < STARFALL_TOTAL
            and (
                game_state["global_starfall_tick"] >= STARFALL_INTERVAL - 1e-9
                or game_state["global_starfall_timer"] <= 0
            )
        ):
            game_state["global_starfall_tick"] = max(
                0.0, game_state["global_starfall_tick"] - STARFALL_INTERVAL
            )
            game_state["global_starfall_spawned"] = game_state.get("global_starfall_spawned", 0) + 1
            caster = next((c for c in game_state["characters"] if c.alive and c.owner_id == owner_id), None)
            enemies = [u for u in get_targetables(game_state) if u.alive and u.owner_id != owner_id]
            if not enemies:
                continue
            marked = [u for u in enemies if getattr(u, "design_star_marks", 0) > 0]
            pursue_roll = random.random()
            if marked and pursue_roll < STARFALL_PURSUE_RATIO:
                # 70%追击：优先星标层数最高的目标，直接以其位置为落点
                anchor = max(
                    marked,
                    key=lambda unit: int(getattr(unit, "design_star_marks", 0)),
                )
                landing = pygame.Vector2(anchor.pos)
            elif not marked and pursue_roll < STARFALL_PURSUE_RATIO:
                # 场上无星标目标：追击分支改为全场随机落点
                landing = pygame.Vector2(
                    random.uniform(ARENA_RECT.left + 8, ARENA_RECT.right - 8),
                    random.uniform(ARENA_RECT.top + 8, ARENA_RECT.bottom - 8),
                )
            else:
                # 剩余30%：在全场敌方单位中随机选择一个敌方位置作为落点
                anchor = random.choice(enemies)
                landing = pygame.Vector2(anchor.pos)
            landing.x = clamp(landing.x, ARENA_RECT.left + 6, ARENA_RECT.right - 6)
            landing.y = clamp(landing.y, ARENA_RECT.top + 6, ARENA_RECT.bottom - 6)
            game_state["beam_events"].append(
                BeamEvent(landing + pygame.Vector2(-46, -230), landing, STARFALL_HILITE_COLOR)
            )
            spawn_attack_impact(game_state, landing, STARFALL_COLOR, radius=STARFALL_RADIUS * 0.55, thickness=3, burst_count=12)
            now = float(game_state.get("elapsed_time", 0.0))
            meteor_base = float(
                math.floor(
                    (float(caster.base_attack_damage) if caster is not None else STARFALL_DAMAGE / STARFALL_DAMAGE_RATIO)
                    * STARFALL_DAMAGE_RATIO
                    + 1e-9
                )
            )
            for victim in get_targetables(game_state):
                if not victim.alive or victim.owner_id == owner_id:
                    continue
                if (victim.pos - landing).length() > STARFALL_RADIUS + getattr(victim, "radius", 0.0):
                    continue
                # 同一目标每 0.5 秒最多承受 1 颗流星；冷却期间不造成伤害、不附加星标
                last_hit = float(getattr(victim, "design_starfall_last_hit", -999.0))
                if now - last_hit < STARFALL_HIT_INTERVAL:
                    continue
                victim.design_starfall_last_hit = now
                marks = int(getattr(victim, "design_star_marks", 0))
                meteor_damage = float(
                    math.floor(
                        meteor_base * (1.0 + marks * STAR_MARK_BONUS_PER_STACK)
                        + 1e-9
                    )
                )
                victim.take_damage(
                    meteor_damage,
                    source=caster,
                    damage_type="design_spell_starfall",
                    game_state=game_state,
                )
                if caster is not None:
                    caster.apply_starfall_mark(victim, game_state)
        if game_state["global_starfall_timer"] == 0:
            caster = next((c for c in game_state["characters"] if c.alive and c.owner_id == owner_id), None)
            final_base = float(
                math.floor(
                    (float(caster.base_attack_damage) if caster is not None else STARFALL_FINAL_DAMAGE / STARFALL_FINAL_DAMAGE_RATIO)
                    * STARFALL_FINAL_DAMAGE_RATIO
                    + 1e-9
                )
            )
            for victim in get_targetables(game_state):
                if victim.alive and victim.owner_id != owner_id:
                    marks = int(getattr(victim, "design_star_marks", 0))
                    final_damage = float(
                        math.floor(
                            final_base
                            * (1.0 + marks * STARFALL_FINISHER_STAR_BONUS)
                            + 1e-9
                        )
                    )
                    victim.take_damage(
                        final_damage,
                        source=caster,
                        damage_type="design_spell_starfall_final",
                        game_state=game_state,
                    )
            game_state["global_starfall_owner"] = None
            game_state["global_starfall_tick"] = 0.0

    # 145 断界剑豪【十方断界】：刀痕光带存活计时（炸裂后 0.55 秒淡出）
    segments = game_state.get("global_riftblade_segments")
    if segments:
        for segment in segments:
            segment["life"] -= dt
        game_state["global_riftblade_segments"] = [segment for segment in segments if segment["life"] > 0]
    if game_state.get("global_riftblade_flash", 0.0) > 0:
        game_state["global_riftblade_flash"] = max(0.0, game_state["global_riftblade_flash"] - dt)

    # 终局坍缩：开战（按人数提前的）秒数后安全圈收缩，圈外角色持续受到递增的真实伤害
    battle_elapsed = float(game_state.get("elapsed_time", 0.0))
    shrink_start = get_shrink_start_time(game_state)
    if not game_state.get("overtime_disable_shrink", False) and battle_elapsed >= shrink_start:
        safe_radius = float(game_state.get("arena_safe_radius", SHRINK_INITIAL_RADIUS))
        safe_radius = max(SHRINK_MIN_RADIUS, safe_radius - SHRINK_SPEED * dt)
        game_state["arena_safe_radius"] = safe_radius
        overtime = battle_elapsed - shrink_start
        game_state["shrink_overtime"] = overtime
        game_state["shrink_tick"] = game_state.get("shrink_tick", 0.0) + dt
        center = pygame.Vector2(ARENA_RECT.center)
        while game_state["shrink_tick"] >= SHRINK_TICK:
            game_state["shrink_tick"] -= SHRINK_TICK
            tick_damage = (SHRINK_DAMAGE_BASE + SHRINK_DAMAGE_RAMP * overtime) * SHRINK_TICK
            for unit in game_state.get("characters", []):
                if not unit.alive:
                    continue
                if (unit.pos - center).length() <= safe_radius + getattr(unit, "radius", 0.0):
                    continue
                unit.take_damage(tick_damage, source=None, damage_type="true_shrink_collapse", game_state=game_state)

    # 擂台超时效果：强化（伤害提升 + 治疗削减）与蚀血（全体持续流失生命）
    overtime_mode = game_state.get("duel_overtime_mode")
    if overtime_mode and battle_elapsed >= DUEL_OVERTIME_START:
        overtime_elapsed = battle_elapsed - DUEL_OVERTIME_START
        if overtime_mode == DUEL_OVERTIME_RAGE:
            amp = min(DUEL_RAGE_DAMAGE_CAP, DUEL_RAGE_DAMAGE_PER_SEC * overtime_elapsed)
            heal_mult = max(DUEL_RAGE_HEAL_MIN, 1.0 - DUEL_RAGE_HEAL_PER_SEC * overtime_elapsed)
            for unit in game_state.get("characters", []):
                if not getattr(unit, "alive", False):
                    continue
                unit.overtime_damage_amp = amp
                unit.overtime_heal_mult = heal_mult
        elif overtime_mode == DUEL_OVERTIME_BLEED:
            game_state["overtime_bleed_tick"] = game_state.get("overtime_bleed_tick", DUEL_BLEED_TICK) + dt
            steps = int(overtime_elapsed // DUEL_BLEED_TICK)
            bleed_damage = DUEL_BLEED_BASE + DUEL_BLEED_STEP * steps
            while game_state["overtime_bleed_tick"] >= DUEL_BLEED_TICK:
                game_state["overtime_bleed_tick"] -= DUEL_BLEED_TICK
                for unit in game_state.get("characters", []):
                    if not getattr(unit, "alive", False):
                        continue
                    unit.take_damage(bleed_damage, source=None, damage_type="true_overtime_bleed", game_state=game_state)

    # 冰霜法师【降雪】场地：150 半径内每 1 秒造成法术伤害
    snow_fields = game_state.get("frost_snow_fields")
    if snow_fields:
        remaining = []
        for field in snow_fields:
            field["lifetime"] -= dt
            if field["lifetime"] <= 0:
                continue
            field["tick"] += dt
            while field["tick"] >= FROST_SNOW_TICK:
                field["tick"] -= FROST_SNOW_TICK
                center = field["pos"]
                for unit in game_state.get("characters", []):
                    if not getattr(unit, "alive", False) or unit.owner_id == field["owner_id"]:
                        continue
                    if (unit.pos - center).length() <= field["radius"] + getattr(unit, "radius", 0):
                        unit.take_damage(
                            field["damage"], source=field["owner"],
                            damage_type="design_spell_frost_snow", game_state=game_state,
                        )
            remaining.append(field)
        game_state["frost_snow_fields"] = remaining

    # 闯关 BOSS 召唤队列（避免在角色遍历过程中修改列表）
    spawn_queue = game_state.get("campaign_spawn_queue")
    if spawn_queue:
        game_state["campaign_spawn_queue"] = []
        next_id = 900 + len(game_state.get("characters", []))
        for job, pos, owner_id in spawn_queue:
            try:
                summon = Character(job, next_id, pos, owner_id=owner_id)
            except Exception:
                continue
            summon.spawn_fx_timer = 0.0
            summon.campaign_is_summon = True
            game_state["characters"].append(summon)
            next_id += 1

    for damage_text in game_state["damage_texts"]:
        damage_text.update(dt)
    for banner in game_state.get("kill_banners", []):
        banner.update(dt)
    for particle in game_state["death_particles"]:
        particle.update(dt)
    for particle in game_state["spell_trail_particles"]:
        particle.update(dt)
    for melee_effect in game_state["melee_effects"]:
        melee_effect.update(dt)
    for spark in game_state.get("melee_sparks", []):
        spark.update(dt)
    for blade_wave in game_state.get("blade_waves", []):
        blade_wave.update(dt, game_state)
    for projectile in game_state["projectiles"]:
        projectile.update(dt, game_state)
    for summon in game_state["summons"]:
        summon.update(dt, game_state)
    for mine in game_state["mines"]:
        mine.update(dt, game_state)
    for decoy in game_state["decoys"]:
        decoy.update(dt, game_state)
    for beam_event in game_state["beam_events"]:
        beam_event.update(dt, game_state)
    for attack_fx in game_state["attack_fx"]:
        attack_fx.update(dt)
    for poison_field in game_state["poison_fields"]:
        poison_field.update(dt, game_state)
    for frost_comet in game_state["frost_comets"]:
        frost_comet.update(dt, game_state)
    for shield_wall in game_state["shield_walls"]:
        shield_wall.update(dt, game_state)
    for totem in game_state["totems"]:
        totem.update(dt, game_state)
    for banner in game_state.get("banners", []):
        banner.update(dt, game_state)
    for summon in game_state["design_summons"]:
        summon.update(dt, game_state)
    for effect in game_state["design_effects"]:
        effect.update(dt, game_state)

    game_state["projectiles"] = [projectile for projectile in game_state["projectiles"] if projectile.alive]
    game_state["summons"] = [summon for summon in game_state["summons"] if summon.alive]
    game_state["design_summons"] = [summon for summon in game_state["design_summons"] if summon.alive]
    game_state["mines"] = [mine for mine in game_state["mines"] if mine.alive]
    game_state["decoys"] = [decoy for decoy in game_state["decoys"] if decoy.alive]
    game_state["beam_events"] = [beam for beam in game_state["beam_events"] if beam.alive]
    game_state["attack_fx"] = [attack_fx for attack_fx in game_state["attack_fx"] if attack_fx.alive]
    game_state["poison_fields"] = [field for field in game_state["poison_fields"] if field.alive]
    game_state["frost_comets"] = [comet for comet in game_state["frost_comets"] if comet.alive]
    game_state["shield_walls"] = [shield_wall for shield_wall in game_state["shield_walls"] if shield_wall.alive]
    game_state["totems"] = [totem for totem in game_state["totems"] if totem.alive]
    game_state["banners"] = [banner for banner in game_state.get("banners", []) if banner.alive]
    game_state["design_effects"] = [effect for effect in game_state["design_effects"] if effect.alive]
    game_state["weapon_orbs"] = [orb for orb in game_state["weapon_orbs"] if orb.alive]
    game_state["damage_texts"] = [damage_text for damage_text in game_state["damage_texts"] if damage_text.alive]
    game_state["death_particles"] = [particle for particle in game_state["death_particles"] if particle.alive]
    game_state["kill_banners"] = [banner for banner in game_state.get("kill_banners", []) if banner.alive]
    game_state["spell_trail_particles"] = [particle for particle in game_state["spell_trail_particles"] if particle.alive]
    game_state["melee_effects"] = [melee_effect for melee_effect in game_state["melee_effects"] if melee_effect.alive]
    game_state["melee_sparks"] = [spark for spark in game_state.get("melee_sparks", []) if spark.alive]
    game_state["blade_waves"] = [blade_wave for blade_wave in game_state.get("blade_waves", []) if blade_wave.alive]
    if game_state["shake_timer"] > 0:
        game_state["shake_timer"] = max(0.0, game_state["shake_timer"] - dt)
        if game_state["shake_timer"] == 0:
            game_state["shake_magnitude"] = 0.0


def draw_world(surface, game_state, label_font):
    for dagger in game_state.get("design_shadow_daggers", []):
        dagger.draw(surface)
    for orb in game_state["weapon_orbs"]:
        orb.draw(surface, label_font)
    for mine in game_state["mines"]:
        mine.draw(surface)
    for effect in game_state["design_effects"]:
        effect.draw(surface)
    for poison_field in game_state["poison_fields"]:
        poison_field.draw(surface)
    for shield_wall in game_state["shield_walls"]:
        shield_wall.draw(surface)
    for totem in game_state["totems"]:
        totem.draw(surface)
    for banner in game_state.get("banners", []):
        banner.draw(surface)
    for decoy in game_state["decoys"]:
        decoy.draw(surface)
    for summon in game_state["summons"]:
        summon.draw(surface)
    for summon in game_state["design_summons"]:
        summon.draw(surface)
    for frost_comet in game_state["frost_comets"]:
        frost_comet.draw(surface)
    for projectile in game_state["projectiles"]:
        projectile.draw(surface)
    for blade_wave in game_state.get("blade_waves", []):
        blade_wave.draw(surface)
    for beam_event in game_state["beam_events"]:
        beam_event.draw(surface)
    for attack_fx in game_state["attack_fx"]:
        attack_fx.draw(surface)
    for particle in game_state["spell_trail_particles"]:
        particle.draw(surface)
    # 唤雨师【季风骤雨】特效：斜雨丝 + 地面溅水花
    if game_state["global_rain_timer"] > 0:
        rain_elapsed = game_state.get("rain_elapsed", 0.0)
        slope = RAIN_FX_ANGLE_SLOPE
        fall_dist = ARENA_RECT.height + RAIN_FX_DROP_LEN * 3.0
        seed_base = 97
        for i in range(RAIN_FX_COUNT):
            phase = ((i * 2654435761) % 100000) / 100000.0
            x0 = ARENA_RECT.left + ((i * 31) % 1000) / 1000.0 * ARENA_RECT.width
            length = RAIN_FX_DROP_LEN * (0.7 + 0.6 * ((i * 17) % 100) / 100.0)
            progress = ((rain_elapsed * RAIN_FX_SPEED + phase * fall_dist) % fall_dist) / fall_dist
            y0 = ARENA_RECT.top + progress * fall_dist - RAIN_FX_DROP_LEN
            x1 = x0 + slope * RAIN_FX_DROP_LEN
            y1 = y0 + RAIN_FX_DROP_LEN
            darker = i % 3 == 0
            color = (102, 148, 208) if darker else RAIN_FX_COLOR
            pygame.draw.line(surface, color, (round(x0 + slope * length * 0.2), round(y0)), (round(x1), round(y1)), 1)
        for splash in game_state.get("rain_splashes", []):
            splash_progress = splash["t"] / RAIN_SPLASH_LIFETIME
            alpha = 1.0 - splash_progress
            radius = 2.0 + splash_progress * 5.0
            pygame.draw.circle(surface, RAIN_SPLASH_COLOR, (round(splash["x"]), round(splash["y"])), max(1, round(radius)), max(1, round(1 + alpha * 2)))
            pygame.draw.circle(surface, (210, 232, 252), (round(splash["x"]), round(splash["y"])), max(1, round(radius * 0.3)))
    # 144 苍穹术士【星陨天穹】：全屏变暗 + 闪烁星空（流星本体走 beam_events）
    if game_state.get("global_starfall_timer", 0.0) > 0:
        remaining = game_state["global_starfall_timer"]
        progress = 1.0 - remaining / max(0.01, STARFALL_DURATION)
        alpha = int(150 * max(0.0, min(1.0, min(progress * 4.0, remaining * 3.0))))
        if alpha > 0:
            overlay = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT), pygame.SRCALPHA)
            overlay.fill((8, 10, 30, alpha))
            surface.blit(overlay, (0, 0))
        elapsed = STARFALL_DURATION - remaining
        for index in range(STARFALL_STAR_COUNT):
            star_x = ARENA_RECT.left + (((index * 73) % 997) / 997.0) * ARENA_RECT.width
            star_y = ARENA_RECT.top + (((index * 151) % 991) / 991.0) * ARENA_RECT.height
            twinkle = 0.5 + 0.5 * math.sin(elapsed * 5.0 + index * 1.7)
            pygame.draw.circle(
                surface,
                STARFALL_HILITE_COLOR,
                (round(star_x), round(star_y)),
                1 + int(twinkle * 2),
            )
    # 145 断界剑豪【十方断界】：墨黑空间裂隙刀痕；归位炸裂时亮起银白并快速淡出
    rift_segments = game_state.get("global_riftblade_segments") or []
    if rift_segments:
        rift_overlay = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT), pygame.SRCALPHA)
        rift_elapsed = float(game_state.get("elapsed_time", 0.0))
        for segment in rift_segments:
            remaining = max(0.0, float(segment["life"]))
            total = max(0.01, float(segment.get("total", RIFTBLADE_TRAIL_LIFETIME)))
            ratio = remaining / total
            if segment.get("exploded"):
                alpha = int(170 * ratio)
                width = 4
            else:
                breathe = 0.5 + 0.5 * math.sin(rift_elapsed * 6.0 + segment["start"].x * 0.05)
                alpha = int(130 + 90 * breathe)
                width = 7
            if alpha <= 0:
                continue
            if segment.get("exploded"):
                # 归位炸裂：银白刀光沿裂隙贯出
                pygame.draw.line(rift_overlay, (*RIFTBLADE_HILITE_COLOR, max(0, alpha // 3)), segment["start"], segment["end"], width + 16)
                pygame.draw.line(rift_overlay, (*RIFTBLADE_HILITE_COLOR, max(0, int(alpha * 0.62))), segment["start"], segment["end"], width + 7)
                pygame.draw.line(rift_overlay, (*RIFTBLADE_WHITE_COLOR, alpha), segment["start"], segment["end"], width)
            else:
                # 瞬斩期间：深黑空间裂隙，外围冷白锋芒，落点金色斩击光
                pygame.draw.line(rift_overlay, (*RIFTBLADE_DARK_COLOR, max(0, alpha // 2)), segment["start"], segment["end"], width + 18)
                pygame.draw.line(rift_overlay, (22, 32, 54, max(0, int(alpha * 0.7))), segment["start"], segment["end"], width + 9)
                pygame.draw.line(rift_overlay, (*RIFTBLADE_HILITE_COLOR, alpha), segment["start"], segment["end"], 2)
                pygame.draw.circle(rift_overlay, (*RIFTBLADE_GOLD_COLOR, alpha), (round(segment["end"].x), round(segment["end"].y)), max(3, width // 2 + 2))
            # 刀痕两端的斩点光斑
            for tip in (segment["start"], segment["end"]):
                tip_color = RIFTBLADE_WHITE_COLOR if segment.get("exploded") else RIFTBLADE_HILITE_COLOR
                pygame.draw.circle(rift_overlay, (*tip_color, alpha), (round(tip.x), round(tip.y)), max(2, width // 2 + 2))
        surface.blit(rift_overlay, (0, 0))
    for character in game_state["characters"]:
        character.draw(surface, label_font)
    # 陨石等需要盖在角色之上的前景特效
    for effect in game_state["design_effects"]:
        draw_foreground = getattr(effect, "draw_foreground", None)
        if callable(draw_foreground):
            draw_foreground(surface)
    # 近战命中火花：盖在角色之上，短促迸溅
    for spark in game_state.get("melee_sparks", []):
        spark.draw(surface)
    # 147 圣咏医师【圣咏领域】：圣咏符文/五线谱、金色音波、满场上升的音符
    hymn_casters = [
        c for c in game_state.get("characters", [])
        if getattr(c, "design_hymn_domain_timer", 0.0) > 0
    ]
    if hymn_casters:
        hymn_elapsed = float(game_state.get("elapsed_time", 0.0))
        hymn_overlay = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT), pygame.SRCALPHA)
        hymn_overlay.fill((236, 214, 150, 14))
        hymn_max_radius = int(math.hypot(SCREEN_WIDTH, SCREEN_HEIGHT) * 0.52)
        for hymn_caster in hymn_casters:
            hymn_center = (round(hymn_caster.pos.x), round(hymn_caster.pos.y))
            domain_age = max(0.0, HYMN_DOMAIN_DURATION - float(hymn_caster.design_hymn_domain_timer))
            # 地面五线谱纹路
            for staff_offset in (-24, -12, 0, 12, 24):
                pygame.draw.line(
                    hymn_overlay, (*HYMN_COLOR, 34),
                    (ARENA_RECT.left, hymn_center[1] + staff_offset),
                    (ARENA_RECT.right, hymn_center[1] + staff_offset), 1,
                )
            # 领域边界与圣咏符文
            boundary_radius = min(hymn_max_radius, int(ARENA_RECT.width * 0.44))
            pygame.draw.circle(hymn_overlay, (*HYMN_HILITE_COLOR, 76), hymn_center, boundary_radius, 3)
            pygame.draw.circle(hymn_overlay, (*HYMN_COLOR, 46), hymn_center, boundary_radius - 8, 1)
            rune_count = 12
            for rune_index in range(rune_count):
                rune_angle = math.tau * rune_index / rune_count + domain_age * 0.35
                rune_pos = (
                    round(hymn_center[0] + math.cos(rune_angle) * (boundary_radius - 3)),
                    round(hymn_center[1] + math.sin(rune_angle) * (boundary_radius - 3)),
                )
                pygame.draw.circle(hymn_overlay, (*HYMN_HILITE_COLOR, 128), rune_pos, 3, 0)
                pygame.draw.circle(hymn_overlay, (*HYMN_COLOR, 180), rune_pos, 5, 1)
            # 每秒金色音波从中心向外扩散
            wave_phase = domain_age % 1.0
            wave_radius = int(wave_phase * hymn_max_radius)
            wave_alpha = int(112 * (1.0 - wave_phase))
            if wave_alpha > 0:
                pygame.draw.circle(hymn_overlay, (*HYMN_HILITE_COLOR, wave_alpha), hymn_center, max(4, wave_radius), 3)
                pygame.draw.circle(hymn_overlay, (*HYMN_COLOR, wave_alpha // 2), hymn_center, max(6, wave_radius + 6), 2)
        for index in range(HYMN_NOTE_COUNT):
            note_base_x = ARENA_RECT.left + (((index * 137) % 991) / 991.0) * ARENA_RECT.width
            note_phase = ((index * 53) % 100) / 100.0
            note_progress = (hymn_elapsed * 0.30 + note_phase) % 1.0
            note_x = note_base_x + math.sin(hymn_elapsed * 2.0 + index * 0.7) * 18.0
            note_y = ARENA_RECT.bottom - note_progress * (ARENA_RECT.height + 70.0)
            note_alpha = int(238 * min(1.0, note_progress * 6.0) * (1.0 - note_progress) ** 1.2)
            if note_alpha <= 0:
                continue
            note_head = (round(note_x), round(note_y))
            pygame.draw.circle(hymn_overlay, (*HYMN_HILITE_COLOR, note_alpha), note_head, 3)
            pygame.draw.line(
                hymn_overlay,
                (*HYMN_HILITE_COLOR, note_alpha),
                (round(note_x) + 3, round(note_y)),
                (round(note_x) + 3, round(note_y) - 12),
                2,
            )
            pygame.draw.line(
                hymn_overlay,
                (*HYMN_COLOR, note_alpha),
                (round(note_x) + 3, round(note_y) - 12),
                (round(note_x) + 9, round(note_y) - 8),
                2,
            )
        surface.blit(hymn_overlay, (0, 0))
    # 终局坍缩：安全圈外的危险区域压暗 + 收缩边界脉动
    shrink_radius = game_state.get("arena_safe_radius")
    if shrink_radius is not None and shrink_radius < SHRINK_INITIAL_RADIUS - 0.5:
        shrink_center = ARENA_RECT.center
        shrink_overlay = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT), pygame.SRCALPHA)
        shrink_overlay.fill((248, 92, 64, SHRINK_OUTSIDE_ALPHA))
        pygame.draw.circle(shrink_overlay, (0, 0, 0, 0), shrink_center, int(shrink_radius))
        surface.blit(shrink_overlay, (0, 0))
        shrink_pulse = 0.5 + 0.5 * math.sin(float(game_state.get("elapsed_time", 0.0)) * 6.0)
        pygame.draw.circle(surface, SHRINK_COLOR, shrink_center, int(shrink_radius), 3)
        pygame.draw.circle(surface, SHRINK_HILITE_COLOR, shrink_center, int(shrink_radius) + 4 + int(shrink_pulse * 3), 1)
    # 145 断界剑豪：起手全屏冷光闪一帧（无震屏）
    rift_flash = game_state.get("global_riftblade_flash", 0.0)
    if rift_flash > 0:
        flash_alpha = int(RIFTBLADE_FLASH_ALPHA * clamp(rift_flash / max(0.01, RIFTBLADE_FLASH_DURATION), 0.0, 1.0))
        if flash_alpha > 0:
            flash_overlay = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT), pygame.SRCALPHA)
            flash_overlay.fill((214, 232, 255, flash_alpha))
            surface.blit(flash_overlay, (0, 0))
    executioner_present = any(
        character.alive and character.design_meta.get("role_num") == 63 for character in game_state["characters"]
    )
    if executioner_present:
        for character in game_state["characters"]:
            if character.alive and character.hp > 0 and character.hp <= character.max_hp * 0.15:
                mark = label_font.render("!", True, (255, 72, 72))
                surface.blit(mark, mark.get_rect(midbottom=(round(character.pos.x), round(character.pos.y - character.radius - 15))))
    for particle in game_state["death_particles"]:
        particle.draw(surface)
    if GAME_SETTINGS.get("show_damage_numbers", True):
        for damage_text in game_state["damage_texts"]:
            damage_text.draw(surface, label_font)
    for banner in game_state.get("kill_banners", []):
        banner.draw(surface, label_font)
    active_members = [c for c in game_state.get("characters", []) if getattr(c, "design_tide_link_active", False)]
    if len(active_members) >= 2:
        hub = next((c for c in active_members if getattr(c, "design_tide_hub_id", None) is None), None)
        if hub is None:
            hub_id = active_members[0].design_tide_hub_id
            hub = next((c for c in game_state.get("characters", []) if c.alive and c.id == hub_id), None)
        if hub is not None:
            for member in active_members:
                if member is not hub:
                    pygame.draw.line(
                        surface,
                        TIDE_COLOR,
                        (round(hub.pos.x), round(hub.pos.y)),
                        (round(member.pos.x), round(member.pos.y)),
                        2,
                    )
    # 146 誓盾守卫【誓约链接】：守卫与受保护队友之间的金色流动锁链
    oath_members = [
        c
        for c in game_state.get("characters", [])
        if c.alive and getattr(c, "design_oath_guard_id", None) is not None and getattr(c, "design_oath_protect_timer", 0.0) > 0
    ]
    if oath_members:
        oath_elapsed = float(game_state.get("elapsed_time", 0.0))
        for member in oath_members:
            guard = next(
                (c for c in game_state.get("characters", []) if c.alive and c.id == member.design_oath_guard_id),
                None,
            )
            if guard is None:
                continue
            start = pygame.Vector2(guard.pos)
            end = pygame.Vector2(member.pos)
            direction = end - start
            length = direction.length()
            transfer_hot = float(getattr(guard, "design_oath_transfer_flash", 0.0)) > 0
            band_color = OATH_TRANSFER_COLOR if transfer_hot else OATH_COLOR
            pygame.draw.line(surface, band_color, start, end, 6 if transfer_hot else 4)
            pygame.draw.line(surface, OATH_HILITE_COLOR, start, end, 1)
            if length <= 1.0:
                continue
            unit_dir = direction / length
            step = 16.0
            along = (oath_elapsed * 46.0) % step
            while along < length:
                point = start + unit_dir * along
                dot_color = (255, 232, 214) if transfer_hot else OATH_HILITE_COLOR
                pygame.draw.circle(surface, dot_color, (round(point.x), round(point.y)), 3)
                pygame.draw.circle(surface, band_color, (round(point.x), round(point.y)), 6, 1)
                along += step


    # 近战特效置顶绘制（避免被角色覆盖）
    for melee_effect in game_state["melee_effects"]:
        melee_effect.draw(surface)

def apply_faction_bonuses(game_state):
    """结算阵营羁绊：同队同阵营存活 ≥2 人一阶、≥3 人二阶，写入每个角色的 faction_bonus。

    死斗战各自为战（owner_id 全不同）时，同队计数恒为 1，羁绊自然不生效。
    """
    faction_counts = {}  # owner_id -> {faction: count}
    for c in game_state["characters"]:
        if not c.alive:
            continue
        tag = getattr(c, "faction_tag", None)
        if tag:
            d = faction_counts.setdefault(c.owner_id, {})
            d[tag] = d.get(tag, 0) + 1

    for c in game_state["characters"]:
        tag = getattr(c, "faction_tag", None)
        bonus = {"damage": 0.0, "reduction": 0.0, "attack_speed": 0.0, "move_speed": 0.0}
        tier = 0
        if tag and c.alive:
            count = faction_counts.get(c.owner_id, {}).get(tag, 0)
            tier_def = FACTION_DEFS.get(tag, {})
            if count >= 3:
                bonus = dict(tier_def.get("tier2", bonus))
                tier = 2
            elif count >= 2:
                bonus = dict(tier_def.get("tier1", bonus))
                tier = 1
        c.faction_bonus = bonus
        c.faction_bonus_tier = tier
        # 保存神域·友方增益：同队钉锤工在场时全体友方双抗+20%；
        # 遮断阵营友方额外获得普攻伤害 +保存×1%（最多+10%）
        c.hammer_faction_damage_bonus = 0.0
        c.hammer_faction_reduction = 0.0
        if c.alive:
            hammer = None
            for ally in game_state["characters"]:
                if (
                    ally.alive
                    and ally.owner_id == c.owner_id
                    and getattr(ally, "job_name", None) == HAMMERMAN_JOB_NAME
                ):
                    hammer = ally
                    break
            if hammer is not None:
                c.hammer_faction_reduction = SANCTUARY_FACTION_REDUCTION
                if getattr(c, "faction_tag", None) == "遮断":
                    save = float(getattr(hammer, "hammer_save", 0.0))
                    c.hammer_faction_damage_bonus = min(
                        SANCTUARY_FACTION_DAMAGE_CAP,
                        save * SANCTUARY_FACTION_DAMAGE_RATIO,
                    )


def apply_interrupt_ticks(game_state, dt):
    """遮断阵营专属结算（边狱巴士震颤式）：
    - 场上任一 owner 的遮断角色 ≥2 时，「遮断」机制对所有目标生效
    - 每 3 秒：遮断条 += 当前强度 × 1；遮断层数 -1（归零 → 状态消散，条保留）
    - 遮断条 ≥ 目标当前生命值 → 爆发：条消失、眩晕 5 秒、期间物抗/法抗 = 2.5（5 秒后恢复）
    """
    # 玄血条视觉开关：玄血武者(132)登场过即永久显示（阵亡后保留）；未登场才隐藏
    if any(getattr(c, "job_name", None) == BLOODARTIST_JOB_NAME and c.alive for c in game_state["characters"]):
        Character._blood_visual_seen = True
    Character._blood_visual_enabled = Character._blood_visual_seen
    # 判定场上是否存在触发的遮断阵营（任一 owner 的遮断角色 ≥2）
    interrupt_active_global = False
    faction_counts = {}
    for c in game_state["characters"]:
        if not c.alive:
            continue
        tag = getattr(c, "faction_tag", None)
        if tag:
            d = faction_counts.setdefault(c.owner_id, {})
            d[tag] = d.get(tag, 0) + 1
            if d[tag] >= 2 and tag == "遮断":
                interrupt_active_global = True

    # 保存神域：场上任意钉锤工在场时，其敌方全体减速 + 爆引前移 +10%
    hammer_buff_owners = set()
    for c in game_state["characters"]:
        if c.alive and getattr(c, "job_name", None) == HAMMERMAN_JOB_NAME:
            hammer_buff_owners.add(c.owner_id)

    for target in get_targetables(game_state):
        if not target.alive or not hasattr(target, "design_interrupt_bar"):
            continue
        if (
            any(owner != target.owner_id for owner in hammer_buff_owners)
            and hasattr(target, "apply_slow")
        ):
            target.apply_slow(SANCTUARY_ENEMY_SLOW, 0.2)
        # 爆发状态计时（5 秒后恢复抗性）
        if getattr(target, "design_interrupt_break_timer", 0.0) > 0:
            target.design_interrupt_break_timer = max(0.0, target.design_interrupt_break_timer - dt)
            if target.design_interrupt_break_timer == 0:
                if getattr(target, "design_interrupt_break_phys_saved", 0.0) > 0:
                    target.physical_resistance = target.design_interrupt_break_phys_saved
                    target.design_interrupt_break_phys_saved = 0.0
                if getattr(target, "design_interrupt_break_spell_saved", 0.0) > 0:
                    target.spell_resistance = target.design_interrupt_break_spell_saved
                    target.design_interrupt_break_spell_saved = 0.0
        # 3 秒 tick 结算（仅遮断机制激活时增长）
        if interrupt_active_global and getattr(target, "design_interrupt_active", False):
            target.design_interrupt_tick += dt
            while target.design_interrupt_tick >= INTERRUPT_TICK_INTERVAL:
                target.design_interrupt_tick -= INTERRUPT_TICK_INTERVAL
                potency = float(getattr(target, "design_interrupt_potency", 0.0))
                count = float(getattr(target, "design_interrupt_count", 0.0))
                if potency > 0:
                    target.design_interrupt_bar += potency * INTERRUPT_BAR_GAIN_PER_POTENCY
                count -= INTERRUPT_COUNT_DECAY_PER_TICK
                target.design_interrupt_count = max(0.0, count)
                if count <= 0:
                    if (
                        (
                            float(
                                getattr(
                                    target,
                                    "hammer_interrupt_potency_bonus_timer",
                                    0.0,
                                )
                            )
                            > 0.0
                            and float(
                                getattr(
                                    target,
                                    "hammer_interrupt_potency_bonus",
                                    0.0,
                                )
                            )
                            > 0.0
                        )
                        or (
                            float(
                                getattr(
                                    target,
                                    "builder_interrupt_potency_bonus_timer",
                                    0.0,
                                )
                            )
                            > 0.0
                            and float(
                                getattr(
                                    target,
                                    "builder_interrupt_potency_bonus",
                                    0.0,
                                )
                            )
                            > 0.0
                        )
                        or (
                            float(
                                getattr(
                                    target,
                                    "bastion_interrupt_potency_bonus_timer",
                                    0.0,
                                )
                            )
                            > 0.0
                            and float(
                                getattr(
                                    target,
                                    "bastion_interrupt_potency_bonus",
                                    0.0,
                                )
                            )
                            > 0.0
                        )
                    ):
                        target.design_interrupt_active = True
                    else:
                        target.design_interrupt_active = False
                        target.design_interrupt_potency = 0.0
        # 爆发判定：遮断条 ≥ 当前生命值（只要有条就判，即使状态已消散）
        if target.design_interrupt_bar >= max(1.0, getattr(target, "hp", 1.0)):
            if getattr(target, "design_interrupt_break_timer", 0.0) <= 0:
                target.design_interrupt_break_phys_saved = getattr(target, "physical_resistance", 1.0)
                target.design_interrupt_break_spell_saved = getattr(target, "spell_resistance", 1.0)
            target.physical_resistance = INTERRUPT_BREAK_RESIST
            target.spell_resistance = INTERRUPT_BREAK_RESIST
            target.design_interrupt_break_timer = INTERRUPT_BREAK_RESIST_DURATION
            if hasattr(target, "apply_stun"):
                target.apply_stun(INTERRUPT_BREAK_STUN_DURATION)
            if game_state is not None:
                spawn_damage_text(game_state, target, 0.0, text="遮断爆发！", color=INTERRUPT_BAR_COLOR)
                spawn_attack_impact(game_state, target.pos, INTERRUPT_BAR_COLOR, radius=26, thickness=4, burst_count=20)
            # 清空遮断状态，重新累积
            target.design_interrupt_bar = 0.0
            target.design_interrupt_potency = 0.0
            target.design_interrupt_count = 0.0
            target.design_interrupt_active = False
            target.design_interrupt_tick = 0.0
