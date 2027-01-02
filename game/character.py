# -*- coding: utf-8 -*-
"""Character 角色类（约 4600 行）。

底部导入 game.engine 以解 character ↔ engine 循环：
engine 顶部 `from game.character import Character`，此处待类定义完成后才导入 engine。
"""
import math
import random

import pygame

from game.data import *
from game.utils import *
from game.drawing import *
from game.character_figure import ATTACK_ANIM_DURATION, draw_character_figure, supports_character_figure
from game import runtime

# 149 共鸣咏者【慈光共鸣】：治疗事件广播的递归深度（共鸣产生的治疗不再触发共鸣）
_HEAL_NOTIFY_DEPTH = 0


def notify_heal_observed(target, healed):
    """任何角色获得实际治疗时调用：通知场上半径内的共鸣咏者吃对应比例的共鸣治疗。"""
    global _HEAL_NOTIFY_DEPTH
    if _HEAL_NOTIFY_DEPTH > 0 or healed <= 0 or target is None:
        return
    game_state = runtime._LIVE_GAME_STATE
    if game_state is None:
        return
    chanters = [
        unit
        for unit in game_state.get("characters", [])
        if getattr(unit, "alive", False) and unit is not target and unit.is_resonance_chanter()
    ]
    if not chanters:
        return
    _HEAL_NOTIFY_DEPTH += 1
    try:
        for chanter in chanters:
            chanter.resonance_on_heal_received(target, healed, game_state)
    finally:
        _HEAL_NOTIFY_DEPTH -= 1


_SNOW_FREEZE_DEPTH = 0


def notify_snow_freeze(target):
    """154 雪球术士【凛冬回响】：任何敌人被冰冻时，场上的雪球术士对其造成真伤。"""
    global _SNOW_FREEZE_DEPTH
    if _SNOW_FREEZE_DEPTH > 0 or target is None or not getattr(target, "alive", False):
        return
    game_state = runtime._LIVE_GAME_STATE
    if game_state is None:
        return
    casters = [
        unit
        for unit in game_state.get("characters", [])
        if getattr(unit, "alive", False) and unit.is_snowball_mage() and unit.owner_id != target.owner_id
    ]
    if not casters:
        return
    _SNOW_FREEZE_DEPTH += 1
    try:
        for caster in casters:
            caster.snow_true_damage(target, game_state)
    finally:
        _SNOW_FREEZE_DEPTH -= 1


_FROST_BURST_DEPTH = 0


def notify_frost_burst(target):
    """155 霜棺巫师【霜爆】：敌人被冻结时，按寒霜层数引爆真伤。"""
    global _FROST_BURST_DEPTH
    if _FROST_BURST_DEPTH > 0 or target is None or not getattr(target, "alive", False):
        return
    if getattr(target, "design_frost_chill", 0) <= 0:
        return
    game_state = runtime._LIVE_GAME_STATE
    if game_state is None:
        return
    casters = [
        unit
        for unit in game_state.get("characters", [])
        if getattr(unit, "alive", False) and unit.is_frost_coffin_mage() and unit.owner_id != target.owner_id
    ]
    if not casters:
        return
    _FROST_BURST_DEPTH += 1
    try:
        for caster in casters:
            caster.frost_burst(target, game_state)
    finally:
        _FROST_BURST_DEPTH -= 1


_CHASE_NOTIFY_DEPTH = 0


def notify_chase_triggered(source, target):
    """队友触发【追击】时通知场上的弹药中继师（source 为触发者，target 为被追击目标）。"""
    global _CHASE_NOTIFY_DEPTH
    if _CHASE_NOTIFY_DEPTH > 0 or source is None or target is None:
        return
    if not getattr(target, "alive", False):
        return
    game_state = runtime._LIVE_GAME_STATE
    if game_state is None:
        return
    relays = [
        unit
        for unit in game_state.get("characters", [])
        if getattr(unit, "alive", False)
        and unit.is_ammo_relay()
        and unit is not source
        and unit.owner_id != target.owner_id
    ]
    if not relays:
        return
    _CHASE_NOTIFY_DEPTH += 1
    try:
        for relay in relays:
            relay.consume_ammo_bullet(target, game_state)
    finally:
        _CHASE_NOTIFY_DEPTH -= 1


_STATUS_COUNT_FONT = None


def get_status_count_font():
    """状态行层数用的 10px 小字体（惰性初始化，避免导入期依赖 pygame.font）。"""
    global _STATUS_COUNT_FONT
    if _STATUS_COUNT_FONT is None:
        try:
            _STATUS_COUNT_FONT = pygame.font.Font(None, 12)
        except Exception:
            return None
    return _STATUS_COUNT_FONT


_BULLET_NOTIFY_DEPTH = 0


def notify_bullet_used(shooter, target, game_state=None):
    """通知场上的协同射手：队友消耗了一发子弹。"""
    global _BULLET_NOTIFY_DEPTH
    if _BULLET_NOTIFY_DEPTH > 0 or shooter is None:
        return
    gs = game_state if game_state is not None else runtime._LIVE_GAME_STATE
    if gs is None:
        return
    gunners = [
        unit
        for unit in gs.get("characters", [])
        if getattr(unit, "alive", False)
        and unit.is_cover_gunner()
        and unit is not shooter
        and unit.owner_id == shooter.owner_id
    ]
    if not gunners:
        return
    _BULLET_NOTIFY_DEPTH += 1
    try:
        for gunner in gunners:
            gunner.on_ally_bullet_used(shooter, target, gs)
    finally:
        _BULLET_NOTIFY_DEPTH -= 1


class Character:
    # 玄血条视觉开关：玄血武者(132)本场登场过即永久显示全体玄血条（阵亡后保留）
    _blood_visual_seen = False
    _blood_visual_enabled = False

    def __init__(self, job_name, character_id, pos, owner_id=None, is_main_character=True, clone_config=None):
        config = JOB_DEFS[job_name]
        resistance_profile = JOB_RESISTANCE_PROFILES.get(job_name, {})
        self.id = character_id
        self.owner_id = character_id if owner_id is None else owner_id
        self.job_name = job_name
        self.config = config
        self.monk_shi_stacks = 0
        self.monk_shi_timer = MONK_SHI_INTERVAL
        self.design_spring_guard_timer = 0.0
        self.knight_valor_stacks = 0
        self.paladin_hot_timer = 0.0
        self.mech_overdrive = False
        self.mech_burst_timer = 0.0
        self.mech_burst_remaining = 0
        self.mech_burst_target = None
        self.mech_burst_tick = 0.0
        self.gunslinger_barrage_timer = 0.0
        self.gunslinger_barrage_fired = 0
        self.paladin_hot_accumulator = 0.0
        self.paladin_empower_attacks = 0
        self.paladin_heal_accumulator = 0.0
        self.knight_shield_timer = KNIGHT_SHIELD_INTERVAL
        self.knight_shield_gained = 0.0
        self.giant_arms_lost = 0
        # BOSS 通用无敌计时（深渊之主阶段转换 / 双生剑鬼残心与剑狱）
        self.boss_invuln_timer = 0.0
        self.giant_enraged = False
        self.giant_laser_angle = 0.0
        self.shape = config["shape"]
        self.color = config["color"]
        self.base_radius = CHARACTER_RADIUS * config.get("radius_scale", 1.0)
        self.radius = self.base_radius
        self.max_hp = float(config["max_hp"])
        self.hp = float(config["max_hp"])
        self.mp = 0.0
        self.max_mp = float(config.get("max_mp", MAX_MP))
        self.hp_regen = float(config.get("hp_regen", 0.5))
        self.pos = pygame.Vector2(pos)
        self.vel = random_unit_vector() * random.uniform(35.0, 75.0)
        self.move_speed = config["move_speed"]
        # 【疾风】：被动移速 +50
        if self.job_name == "Windrunner":
            self.move_speed += WINDRUNNER_PASSIVE_SPEED
        self.base_attack_type = config["attack_type"]
        self.base_attack_damage = config["attack_damage"]
        self.base_attack_range = config["attack_range"]
        self.base_attack_interval = config["attack_interval"]
        self.base_projectile_speed = config["projectile_speed"]
        self.design_meta = DESIGN_ROLE_METADATA.get(job_name, {})
        self.physical_resistance = max(0.0, float(config.get("physical_resistance", resistance_profile.get("physical_resistance", 1.0))))
        self.spell_resistance = max(0.0, float(config.get("spell_resistance", resistance_profile.get("spell_resistance", 1.0))))
        self.base_physical_resistance = self.physical_resistance
        self.base_spell_resistance = self.spell_resistance
        self.attack_cooldown = random.uniform(0.0, self.base_attack_interval)
        self.held_weapon = None
        self.alive = True
        self.is_main_character = is_main_character
        self.is_decoy = False
        self.clone_mode = None
        self.clone_expire_timer = 0.0
        self.damage_multiplier = 1.0
        self.faction_tag = FACTION_TAGS.get(job_name)
        self.faction_bonus = {"damage": 0.0, "reduction": 0.0, "attack_speed": 0.0, "move_speed": 0.0}
        self.thunder_mark = 0
        self.thunder_enhance_timer = 0.0
        self.thunder_resist_timer = 0.0
        # 座敷童子 122 鬼火资源与技能状态
        self.soul_fire = 0
        self.soul_fire_thresholds = set()
        self.soul_fire_recent_hit_timer = 0.0
        self.soul_fire_decay_tick = 0.0
        self.soul_fire_warden_cd = 0.0
        self.soul_fire_warden_delay = 0.0
        self.soul_fire_luck_cd = 0.0
        self.soul_fire_luck_timer = 0.0
        self.soul_fire_luck_fire_tick = 0.0
        self.soul_fire_luck_consume_tick = 0.0
        self.soul_fire_shield = 0.0
        self.attack_slow_timer = 0.0
        self.soul_fire_spin_angle = 0.0
        # 嫉妒司教 123 怒火 / 记录本 / 反击 / 蓄力
        self.anger = 0
        # 嫉妒阵营羁绊（满4人）：已用复活次数（最多2次，40%最大生命复活）
        self.design_envy_revive_uses = 0
        self.envy_notebook = 0
        self.envy_charge_timer = 0.0
        self.envy_cast_type = None
        self.envy_counter_cd = 0.0
        self.envy_cast_dir = pygame.Vector2(1, 0)
        # 忠印卫士 124 嫉妒纹身 / 报复对象 / 保护（部分字段所有角色共用）
        self.envy_tattoo_hits = 0
        self.envy_harm = 0.0
        self.envy_blessing_timer = 0.0
        self.loyal_revenge_cd = 0.0
        self.loyal_revenge_target_id = None
        self.loyal_ledger_timer = 0.0
        self.loyal_tattoo_stacks = 0
        self.loyal_protect_counter = 0
        # 怨仇刃卫 125 复仇对象 / 复仇记录 / 反击形态（部分字段通用）
        self.envy_grudge = 0
        self.grudge_memories = 0
        self.envy_fortress = False
        self.grudge_self_timer = 0.0
        self.grudge_ally_timer = 0.0
        self.grudge_spree_cd = 0.0
        self.grudge_self_applies = 0
        self.grudge_fortress_done = False
        # 燃烧层数（通用）：每2秒造成层数×2伤害，每5秒衰减1层
        self.burn_stacks = 0
        self.burn_tick_timer = 0.0
        self.burn_decay_timer = 0.0
        # 嫉妒主教 126 嫉妒-仇怨 / 长姊 / 封印剑 / 报复对象 / 祝福
        self.prelate_resentment = 0
        self.prelate_elder_mark = 0
        self.prelate_seal_broken = 0
        self.prelate_leavatin = False
        self.prelate_revenge_target_id = None
        self.prelate_ten_sec_timer = 0.0
        self.prelate_grudge_timer = 0.0
        self.prelate_self_hit_timer = 0.0
        self.prelate_self_hit_count = 0
        self.prelate_ally_hit_timer = 0.0
        self.prelate_counter_cd = 0.0
        self.prelate_exe_charge = 0.0
        self.prelate_exe_target_id = None
        self.prelate_fort_done = False
        self.prelate_bless = False
        self.prelate_wrap_pending = False
        self.prelate_lone_buff = False
        self.prelate_had_envy_ally = False
        self.prelate_leavatin_pulse = 0.0
        self.prelate_charge = 0
        self.prelate_charge_progress = 0
        self.prelate_seals = PRELATE_INITIAL_SEALS
        self.prelate_unseal_cd = 0.0
        self.prelate_report_stacks = 0
        self.prelate_report_timer = 0.0
        self.prelate_record_stacks = 0
        self.prelate_record_timer = 0.0
        self.prelate_memory_stacks = 0
        self.prelate_memory_timer = 0.0
        self.prelate_skill_harm = 0.0
        self.prelate_ally_hit_timers = {}
        self.prelate_exe_bonus = 1.0
        self.prelate_counter_shield_amount = 0.0
        self.prelate_counter_shield_timer = 0.0
        self.rect = pygame.Rect(0, 0, CHARACTER_SIZE, CHARACTER_SIZE)
        self.wander_dir = random_unit_vector()
        self.wander_timer = random.uniform(0.8, 1.6)
        self.recent_move_dir = pygame.Vector2(self.wander_dir)
        self.facing_angle = 0.0
        self.attack_anim_timer = 0.0
        self.walk_anim_phase = (self.owner_id * 0.61803398875) % 1.0
        self.walk_anim_amount = 0.0
        self.strafe_sign = random.choice((-1, 1))
        self.strafe_timer = random.uniform(*STRAFE_SWITCH_INTERVAL)
        self.melee_gap_dash_timer = 0.0
        self.melee_gap_dash_cooldown = random.uniform(0.0, 0.6)
        self.chase_noise_angle = random.uniform(-CHASE_NOISE_MAX_DEG, CHASE_NOISE_MAX_DEG)
        self.chase_noise_target = self.chase_noise_angle
        self.chase_noise_timer = random.uniform(*CHASE_NOISE_RETARGET_INTERVAL)
        self.slow_timer = 0.0
        self.slow_factor = 0.0
        self.stun_timer = 0.0
        self.shield_timer = 0.0
        self.guard_timer = 0.0
        self.knight_recorded_damage = 0.0
        self.knight_backlash_timer = 0.0
        self.knight_backlash_tick_accumulator = 0.0
        self.knight_backlash_tick_damage = 0.0
        self.mage_burn_timer = 0.0
        self.mage_arcane_stacks = 0
        self.mage_arcane_field_timer = 0.0
        self.mage_arcane_field_tick_accumulator = 0.0
        self.berserker_spin_timer = 0.0
        self.berserker_tick_accumulator = 0.0
        self.berserker_spin_visual_timer = 0.0
        self.design_soul_moth_soul = 0
        self.design_soul_moth_form = False
        self.design_soul_moth_timer = 0.0
        self.design_confuse_timer = 0.0
        self._soul_moth_base_physical_resistance = self.physical_resistance
        self.design_execute_buff_timer = 0.0
        self.design_banner_zone_timer = 0.0
        self.design_banner_lifesteal_timer = 0.0
        self.design_banner_respawn_timer = 0.0
        self.design_banner_ever_placed = False
        self.design_potion_haste_timer = 0.0
        self.design_potion_cooldown_timer = POTION_INTERVAL
        self.design_wild_brew_timer = 0.0
        self.design_protect_timer = 0.0
        self.design_squad_mark_timer = 0.0
        self.design_squad_mark_owner_id = None
        self.design_squad_primary_timer = 0.0
        self.design_squad_primary_owner_id = None
        self.design_banish_mark = 0
        self.design_banished = False
        self.design_banish_points = 0
        self.design_banish_tick_timer = 0.0
        self.design_banish_roll_timer = 0.0
        self.design_sparrow_host_id = None
        self.design_sparrow_reattach_timer = 0.0
        self.design_corrupted_blood = 0.0
        self.design_sparrow_fury_timer = 0.0
        self.design_raikiri_stage = 0
        self.design_raikiri_mark = 0
        self.design_tide_link_active = False
        self.design_tide_link_timer = 0.0
        self.design_tide_heal_tick = 0.0
        self.design_tide_hub_id = None
        self._tide_share = False
        self.design_blood_curse = 0
        self.design_blood_curse_timer = 0.0
        self.design_blood_feast_timer = 0.0
        self.design_kenshi_counter_cd = 0.0
        self.design_kenshi_mark = 0
        self.design_kenshi_mark_timer = 0.0
        self.design_banish_pulse = 0.0
        self.design_banish_dust_timer = 0.0
        self.sniper_charge_timer = 0.0
        self.sniper_beam_direction = pygame.Vector2(1, 0)
        self.sniper_stationary_timer = 0.0
        self.sniper_stationary_ready = False
        self.assassin_bonus_recast_available = False
        self.assassin_haste_timer = 0.0
        self.necromancer_bone_stacks = 0
        self.necromancer_bone_timer = 0.0
        self.necromancer_bone_progress = 0.0
        self.paladin_holy_stacks = 0
        self.paladin_holy_timer = 0.0
        self.paladin_holy_progress = 0.0
        self.ninja_shadow_stacks = 0
        self.ninja_shadow_timer = 0.0
        self.ninja_shadow_progress = 0.0
        self.bomber_fuse_stacks = 0
        self.bomber_fuse_timer = 0.0
        self.bomber_fuse_progress = 0.0
        self.illusion_mirror_stacks = 0
        self.illusion_mirror_timer = 0.0
        self.illusion_mirror_progress = 0.0
        self.behemoth_stone_stacks = 0
        self.behemoth_stone_timer = 0.0
        self.behemoth_stone_progress = 0.0
        self.toxicologist_corrosion_stacks = 0
        self.toxicologist_corrosion_timer = 0.0
        self.toxicologist_corrosion_progress = 0.0
        self.frost_mage_core_stacks = 0
        self.frost_mage_core_timer = 0.0
        self.frost_mage_core_progress = 0.0
        self.pyro_ember_stacks = 0
        self.pyro_ember_timer = 0.0
        self.pyro_ember_progress = 0.0
        self.paladin_buff_timer = 0.0
        self.paladin_tick_accumulator = 0.0
        self.vampire_charge_timer = VAMPIRE_CHARGE_INTERVAL
        self.vampire_auto_timer = VAMPIRE_AUTO_INTERVAL
        self.vampire_ult_timer = 0.0
        self.vampire_ult_tick = 0.0
        self.vampire_channel_timer = 0.0
        self.vampire_channel_target_id = None
        self.vampire_regen_timer = 0.0
        self.ninja_dash_timer = 0.0
        self.freeze_timer = 0.0
        self.true_shield = 0.0
        self.poison_stacks = 0
        self.poison_stack_progress = 0.0
        self.poison_decay_accumulator = 0.0
        self.pyro_breath_timer = 0.0
        self.pyro_bolt_timer = PYRO_BOLT_INTERVAL
        self.pyro_breath_tick_accumulator = 0.0
        self.time_rewind_snapshots = []
        self.time_rewind_snapshot_timer = 0.0
        self.druid_form_timer = 0.0
        self.druid_bonus_hp_active = 0.0
        self.druid_sprite_timer = DRUID_SPRITE_INTERVAL
        self.doom_timer = 0.0
        self.control_timer = 0.0
        self.control_owner_id = None
        self.smasher_leap_timer = 0.0
        self.smasher_leap_target = None
        self.charm_timer = 0.0
        self.charm_owner_id = None
        self.succubus_barrage_timer = 0.0
        self.swordmaster_invuln_timer = 0.0
        self.swordmaster_haste_timer = 0.0
        self.windrunner_storm_timer = 0.0
        self.hex_curse_timer = 0.0
        self.chaos_charge_timer = CHAOS_CHARGE_INTERVAL
        self.root_timer = 0.0
        self.bard_song_timer = 0.0
        self.bounty_target_id = None
        self.bounty_coins = 0
        self.duel_haste_timer = 0.0
        self.gladiator_duel_timer = 0.0
        self.warlock_charge_timer = WARLOCK_CHARGE_INTERVAL
        self.tinkerer_overclock_timer = 0.0
        self.valkyrie_dive_timer = 0.0
        self.valkyrie_dive_target = None
        self.dark_reflect_timer = 0.0
        self.bloodwraith_rage_active = False
        self.bloodwraith_shield_timer = 0.0
        self.bloodwraith_shield_hp = 0.0
        self.phantom_lancer_throw_speed_timer = 0.0
        self.phantom_lancer_spear_hunt_timer = 0.0
        self.phantom_lancer_spear_charges = 0
        self.soul_arbiter_hunt_timer = 0.0
        self.soul_arbiter_chains = {}
        self.hit_flash_timer = 0.0
        self.damageDealt = 0.0
        self.damageTaken = 0.0
        self.design_untargetable_timer = 0.0
        self.disarm_timer = 0.0
        self.silence_timer = 0.0
        self.blind_timer = 0.0
        self.bleed_stacks = 0
        self.bleed_decay_timers = []
        self.bleed_tick_timer = 0.0
        self.cold_stacks = 0
        self.cold_decay_timer = 0.0
        self.equilibrium_mark_timer = 0.0
        self.equilibrium_mark_stacks = 0
        self.equilibrium_absolute_timer = 0.0
        self.hell_burn_timers = []
        self.hell_burn_source = None
        self.hell_burn_decay_timer = 0.0
        self.sleep_timer = 0.0
        self.control_immunity_timer = 0.0
        self.stationary_timer = 0.0
        self.position_lock = pygame.Vector2(self.pos)
        self.design_misc_timer = 0.0
        self.spawn_fx_timer = SPAWN_FX_DURATION
        self.gold_spawn_fx = False
        self.design_secondary_timer = 0.0
        self.design_tertiary_timer = 0.0
        self.design_passive_timer = 0.0
        self.design_passive_cooldown = 0.0
        self.design_passive_flag = False
        self.design_extra_counter = 0
        self.design_extra_counter_2 = 0
        self.design_marked = False
        self.design_mark_duration = 0.0
        self.design_poison_erosion = 0
        self.design_link_target_id = None
        self.design_link_timer = 0.0
        self.design_time_theft_stacks = 0
        self.design_bonus_speed = 0.0
        self.design_bonus_attack_speed = 0.0
        self.sunfire_combo_step = 1
        self.sunfire_fire_timer = 0.0
        self.sunfire_invuln_timer = 0.0
        self.sunfire_evasion_timer = 0.0
        self.sunfire_damage_reduction_stacks = 0
        self.equilibrium_resistance_penalty_timer = 0.0
        self.equilibrium_resistance_penalty = 0.0
        self.equilibrium_thresholds_triggered = set()
        self.windstorm_qi_stacks = 0
        self.windstorm_idle_timer = 0.0
        self.windstorm_decay_timer = 0.0
        self.windstorm_physical_resistance_bonus = 0.0
        self.windstorm_physical_resistance_timer = 0.0
        self.sea_tide_damage_bank = 0.0
        self.sea_tide_pick_timer = 0.0
        self.sea_tide_shield_hp = 0.0
        self.sea_tide_shield_timer = 0.0
        self.sea_tide_reduction_timers = []
        self.design_shadow_idle = 0.0
        self.design_crit_multiplier = 1.0
        self.design_element_mode = None
        self.design_element_ice_shield_timer = 0.0
        self.design_sentinel_lock = False
        self.design_sentinel_block_charges = 0
        self.design_sentinel_block_timer = 0.0
        self.design_sentinel_guard_shield_max = 0.0
        self.design_sentinel_guard_shield_timer = 0.0
        self.design_sentinel_guard_shield_ticks = 0
        self.design_fortify_stack_timers = []
        self.design_fortify_shield_entries = []
        self.design_grenadier_ammo = 0
        self.design_grenadier_reload_timer = 0.0
        self.design_white_line_timers = []
        self.design_red_line = False
        self.design_red_line_heal_timer = 0.0
        self.design_weaver_satin_stacks = 0
        self.design_weaver_passive_timer = 0.0
        self.design_arachnid_sting_timer = 0.0
        self.design_raincaller_cleanse_timer = 0.0
        self.design_weaver_chant_timer = 0.0
        self.design_weaver_chant_pending = False
        self.design_weaver_chant_effect = None
        self.design_gambler_lucky_charges = 0
        self.design_voidwalker_blackhole_timer = 0.0
        self.design_golem_armor_stacks = 0
        self.design_golem_armor_damage_pool = 0.0
        self.design_golem_petrify_timer = 0.0
        self.design_can_gain_mp = True
        self.design_recent_attack_target = None
        self.design_recent_damage_taken = 0.0
        self.design_has_revived = False
        self.design_low_hp_triggered = False
        self.design_hive_damage_accum = 0.0
        self.design_hive_spawn_timer = HIVE_LARVA_INTERVAL
        self._bloodhunter_scent_active = False
        # 遮断阵营（边狱巴士震颤式）：强度/层数/遮断条
        self.design_interrupt_potency = 0.0
        self.design_interrupt_count = 0.0
        self.design_interrupt_bar = 0.0
        self.design_interrupt_tick = 0.0
        self.hammer_interrupt_potency_bonus = 0.0
        self.hammer_interrupt_potency_bonus_timer = 0.0
        self.builder_interrupt_potency_bonus = 0.0
        self.builder_interrupt_potency_bonus_timer = 0.0
        self.bastion_interrupt_potency_bonus = 0.0
        self.bastion_interrupt_potency_bonus_timer = 0.0
        self.design_interrupt_break_timer = 0.0
        self.design_interrupt_break_phys_saved = 0.0
        self.design_interrupt_break_spell_saved = 0.0
        # 129 钉锤工：钉子 / 保存 / 漆黑之神的加护 / 保存神域
        self.hammer_nail_stacks = 0
        self.hammer_nail_timer = 0.0
        self.hammer_nail_out_of_range_timer = 0.0
        self.hammer_nail_source = None
        self._hammer_nail_frame = -1
        self.hammer_save = 0.0
        self.hammer_protection = (
            DARK_PROTECTION_INITIAL
            if self.job_name == HAMMERMAN_JOB_NAME
            else 0.0
        )
        self.hammer_protection_timer = 0.0
        self.hammer_save_timer = 0.0
        self.hammer_sanctuary = (
            self.job_name == HAMMERMAN_JOB_NAME
        )
        self.hammer_sanctuary_ally_shield_timer = 0.0
        # 130 修筑师：自身遮断条衰减计时
        self.builder_bar_decay_timer = 0.0
        self.builder_controlled_interrupt = 0.0
        self.builder_controllable_interrupt = 0.0
        # 131 重垒壁：不破壁垒累计损失
        self.bastion_lost_accum = 0.0
        self.bastion_wall_cooldown = 0.0
        self.bastion_charge = 0.0
        self.bastion_quake_charge = 0.0
        self.bastion_break_timer = 0.0
        self.bastion_break_phys_saved = 0.0
        self.bastion_break_spell_saved = 0.0
        # 132 玄血武者：玄血（第二生命条）
        self.design_blood_essence = 0.0
        self.design_blood_essence_max = 0.0
        self.design_blood_fused = False
        self.design_blood_guard_used = False
        self.design_blood_mark = 0.0
        self.design_blood_mark_max = 0.0
        self.design_blood_collapse_timer = 0.0
        # 133 赤刃血姬：血刃疾袭（攻速叠层）/ 狂血二连（二连击 + 攻击力 + 物理闪避）
        self.design_crimson_stacks = 0
        self.design_crimson_stack_idle = 0.0
        self.design_crimson_decay_ticks = 0
        self.design_crimson_frenzy_timer = 0.0
        self.design_crimson_frenzy_pulse = 0.0
        # 134 曦光祭司：余晖回响（3 秒后追疗排期）+ 曦光祝祷减伤（挂给任意角色）
        self.design_rainmender_pending = []
        self.design_dawn_shelter_timer = 0.0
    # 135 涟泉巫女：泉盾群体减伤（旧蓄势字段保留兼容）
        self.design_ripple_empowered = False
        self.design_ripple_guard_timer = 0.0
    # 136 血岩巨像：不破之力残血池 + 岩拳 + 崩岩二连跳锁定落点/损失生命
        self.design_colossus_pool = 0.0
        self.design_colossus_stage = 0
        self.design_colossus_air_timer = 0.0
        self.design_colossus_land_pos = pygame.Vector2(self.pos)
        self.design_colossus_locked_lost = 0.0
        # 137 铁律守望：每秒受击次数闸门 / 嘲讽反击
        self.design_ironvow_hits = 0
        self.design_ironvow_window_timer = IRONVOW_WINDOW
        self.design_ironvow_taunt_timer = 0.0
        self.design_ironvow_block_flash = 0.0
        # 61 浪人【心眼】：每 5 秒 1 秒免疫
        self.design_ronin_invuln_timer = 0.0
        self.design_ronin_mind_eye_cd = RONIN_MIND_EYE_INTERVAL
        # 62 霜巫妖【命匣 / 深度冰冻】
        self.design_lich_self_pending = False
        self.design_lich_self_revive_timer = 0.0
        self.design_lich_deep_frozen = False
        self.design_lich_deep_shield_hp = 0.0
        self.design_lich_saved_once = False
        # 65 机械师【废料回收】
        self.design_mechanist_attack_bonus = 0.0
        # 75 星灵【虚化体质 / 引力坍塌】
        self.design_astral_dodge_timer = 0.0
        self.design_astral_dodge_cd = 0.0
        self.design_astral_channel_timer = 0.0
        self.design_astral_channel_pending = False
        self.design_astral_channel_pos = pygame.Vector2()
        # 76 练气士【青溟剑势 / 定风波 / 万剑归宗·澄心境】
        self.design_qi_sword_intent = 0
        self.design_qi_dingfeng_cd = 0.0
        self.design_qi_chengxin_active = False
        self.design_qi_chengxin_timer = 0.0
        self.design_qi_chengxin_swords = 0
        self.design_qi_chengxin_tick = 0.0
        self.design_qi_temp_swords = 0
        self.design_qi_temp_sword_timer = 0.0
        # 77 影舞者【影值 / 贪影 / 弹射影刃 / 影步 / 利刃华尔兹】
        self.design_shadow_q_cd = 0.0
        self.design_shadow_e_cd = 0.0
        self.design_shadow_ult_cd = 0.0
        self.design_shadow_step_invuln_timer = 0.0
        self.design_shadow_waltz_active = False
        self.design_shadow_waltz_timer = 0.0
        self.design_shadow_waltz_tick = 0.0
        self.design_shadow_waltz_extends = 0
        self.design_damage_contributors = {}
        # 71 魔剑士【三相轮转】/【符文共鸣】
        self.design_spellblade_step = 0
        self.design_spellblade_runes = 0
        self.design_spellblade_rune_timer = 0.0
        # 149 共鸣咏者：溢出治疗护盾池（10 秒后消散）
        self.design_resonance_overheal_pool = 0.0
        self.design_resonance_overheal_timer = 0.0
        self.design_resonance_shield_pool = 0.0
        self.design_resonance_shield_timer = 0.0
        self.design_resonance_drain_timer = 0.0
        self.design_resonance_lonely_flash = 0.0
        self.design_resonance_heal_flash = 0.0
        # 150 电弧织者：窃电计时 / 电能环 / 电流
        self.design_arc_steal_timer = ARC_STEAL_INTERVAL
        self.design_arc_ring_timer = 0.0
        self.design_arc_ring_tick = 0.0
        self.design_arc_ring_hits = {}
        self.design_arc_ring_stun_done = {}
        self.design_arc_ring_pulses = 0
        self.design_arc_current_timer = 0.0
        self.design_arc_current_tick = 0.0
        self.design_arc_current_source_id = None
        self.design_arc_current_damage = ARC_CURRENT_DAMAGE
        self.design_arc_spell_penalty_timer = 0.0
        # 151 星痕突骑：星势 / 星痕 / 星痕弱化 / 五芒穿刺状态机
        self.design_star_momentum = 0
        self.design_star_momentum_timer = 0.0
        self.design_star_haste_timer = 0.0
        self.design_star_mark = 0
        self.design_star_mark_timer = 0.0
        self.design_star_weaken_timer = 0.0
        self.design_star_pierce_active = False
        self.design_star_pierce_index = 0
        self.design_star_pierce_timer = 0.0
        self.design_star_pierce_center = pygame.Vector2()
        self.design_star_flash = 0.0
        self.design_star_traces = []
        # 152 碎墙力士：蛮力 / 蓄力抓取 / 被投掷飞行
        self.design_rampart_rage = 0
        self.design_rampart_rage_timer = 0.0
        self.design_rampart_charge_timer = 0.0
        self.design_rampart_grab_target = None
        self.design_rampart_flying = False
        self.design_rampart_vel = pygame.Vector2()
        self.design_rampart_traveled = 0.0
        self.design_rampart_next_tick = 100.0
        self.design_rampart_source = None
        self.design_rampart_held = False
        # 153 圣拳战医：战伤资源 + 圣战姿态
        self.design_medic_warwound = 0.0
        self.design_medic_stance = False
        self.design_medic_stance_tick = 0.0
        self.design_medic_flash = 0.0
        self.design_medic_last_stand_uses = 0
        # 154 雪球术士：霜标 / 雪球弹射状态机
        self.design_snow_mark = 0
        self.design_snow_mark_timer = 0.0
        self.design_snow_flash = 0.0
        self.design_snow_bounce_left = 0
        self.design_snow_bounce_timer = 0.0
        self.design_snow_bounce_power = 0.0
        self.design_snow_bounce_hit_ids = []
        self.design_snow_bounce_last_pos = None
        # 155 霜棺巫师：寒霜层数 / 冰棺状态
        self.design_frost_chill = 0
        self.design_frost_chill_timer = 0.0
        self.design_frost_coffin_timer = 0.0
        self.design_frost_coffin_amp_timer = 0.0
        self.design_frost_coffin_shatter = 0.0
        self.design_frost_coffin_owner = None
        self.design_frost_flash = 0.0
        # 156 破军剑客：破标记 / 追击闪光
        self.design_break_mark = 0
        self.design_break_mark_timer = 0.0
        self.design_break_flash = 0.0
        # 157 弹药中继师：支援弹 / 装填状态
        self.design_ammo_bullets = 0
        self.design_ammo_state = False
        self.design_ammo_timer = 0.0
        self.design_ammo_idle = 0.0
        # 追击阵营【脆弱】标记
        self.design_vulnerable_timer = 0.0
        self.design_spell_vulnerable_timer = 0.0
        self.design_spell_vulnerable_amp = 0.0
        # 158 破片枪手：弹匣 / 装填 / 碎甲 / 全弹倾泻
        self.design_scatter_shells = SCATTER_SHELLS
        self.design_scatter_reload = 0.0
        self.design_scatter_reload_total = 0.0
        self.design_scatter_hits = {}
        self.design_scatter_break_timer = 0.0
        self.design_scatter_break_amp = 0.0
        self.design_scatter_fast_used = False
        self.design_scatter_fast_pending = False
        self.design_scatter_blast_left = 0
        self.design_scatter_blast_timer = 0.0
        self.design_scatter_flash = 0.0
        # 159 针刺游骑：弹匣 / 闪身 / 针孔 / 溯伤炸弹
        self.design_needle_mag = NEEDLE_MAGAZINE
        self.design_needle_reload = 0.0
        self.design_needle_bullet_count = 0
        self.design_needle_dodge_cd = 0.0
        self.design_needle_invuln = 0.0
        self.design_needle_hit_counts = {}
        self.design_needle_bombs = []
        self.design_needle_flash = 0.0
        self.design_needle_pinhole = 0
        self.design_needle_pinhole_timer = 0.0
        # 160 地脉守望：震荡计时 / 引动
        self.design_ley_quake_timer = LEY_QUAKE_INTERVAL
        self.design_ley_empower = 0.0
        self.design_ley_flash = 0.0
        # 89 音波大师：共振计数 / 施法护盾
        self.design_acoustic_ring_hits = {}
        self.design_acoustic_shield_left = 0.0
        self.design_acoustic_shield_timer = 0.0
        # 162 协同射手：协同冷却 / 弹匣
        self.design_cover_cd = 0.0
        self.design_cover_mag = COVER_MAGAZINE
        self.design_cover_reload = 0.0
        self.design_cover_flash = 0.0
        # 擂台超时效果（强化 / 蚀血）施加的修正
        self.overtime_damage_amp = 0.0
        self.overtime_heal_mult = 1.0
        # 163 三相咒士：寒冷层数（每层减速 + 受伤提升）
        self.design_cold_stacks = 0
        self.design_cold_timer = 0.0
        self.design_triad_poison_stacks = 0
        self.design_triad_poison_timer = 0.0
        self.design_triad_burn_stacks = 0
        self.design_triad_burn_timer = 0.0
        # 166 萦念祭司：虚念（虚血）/ 守心强化
        self.design_yearn_virtual = 0.0
        self.design_yearn_virtual_timer = 0.0
        self.design_yearn_virtual_cap = 0.0
        self.design_yearn_guard_timer = 0.0
        self.design_yearn_flash = 0.0
        self.design_yearn_start_done = False
        # 164 罪业术士：癫狂 / 最后癫狂 / 罪业
        self.design_hex_frenzy_timer = 0.0
        self.design_hex_last_frenzy = False
        self.design_hex_paralyze_timer = 0.0
        self.design_hex_stain = 0
        # 闯关模式增益（armor 减伤 / regen 每秒回血）
        self.campaign_armor = 0.0
        # 闯关 BOSS【熔岩巨像】：受到伤害降低 20%
        if self.job_name == "CampaignBoss_MagmaColossus":
            self.campaign_armor = 0.20
        self.campaign_regen = 0.0
        # 闯关增益/藏品扩展：破军、护盾核心、猎杀者、不屈、荆棘之心、先手
        self.campaign_basic_bonus = 0.0
        self.campaign_start_shield = 0.0
        self.campaign_kill_heal = 0.0
        self.campaign_undying = 0
        self.campaign_reflect = 0.0
        self.campaign_start_mp_full = False
        # 【虚弱】：攻击力与攻速降低，不可叠加
        self.design_weak_timer = 0.0
        # 【结冰】：移速与攻速降低，对 BOSS 效果减半
        self.design_freeze_debuff_timer = 0.0
        self.design_freeze_debuff_slow = 0.0
    # 138 千刃游侠：每2次普攻累计追加弹丸层数（无上限）+ 连射压制
        self.design_volley_attacks = 0
        self.design_volley_stacks = 0
        self.design_volley_idle = 0.0
        self.design_volley_flash = 0.0
        # 139 虚蓝咒士：被倾泻目标的法抗削减 + 护体断蓝计时
        self.design_aether_shred_timer = 0.0
        self.design_aether_shred_amount = 0.0
        self.design_aether_regen_lock = 0.0
        self.design_aether_absorb_second = 0.0
        self.design_aether_absorb_timer = 1.0
        self.design_aether_charge = 0.0
        self.design_aether_drain_cd = 0.0
        # 140 蓝脉导体：溢流注入的视觉效果计时
        self.design_conduit_glow = 0.0
        # 141 蓝律巫祝：蓝律层数 / 禁蓝（挂给任意角色）
        self.design_jurist_stacks = 0
        self.design_jurist_timer = 0.0
        self.design_jurist_ban_timer = 0.0
        self.design_jurist_owner_id = None
        # 通用：施法条件不满足时的重试冷却
        self.design_cast_retry_cooldown = 0.0
        # 142 审判悬剑者【达摩克利斯之剑】：每名敌人整场一次
        self.design_damocles_timer = 0.0
        self.design_damocles_accum = 0.0
        self.design_damocles_threshold = 0.0
        self.design_damocles_original_threshold = 0.0
        self.design_damocles_threshold_reduced = False
        self.design_damocles_residual_bonus = 0.0
        self.design_damocles_armed = False
        self.design_damocles_failed = False
        self.design_damocles_owner_id = None
        # 142 主动【加速审判】的增伤窗口
        self.design_verdict_target_id = None
        self.design_verdict_timer = 0.0
        # 143 不死葬仪者：复活次数 / 阶梯强化 / 复活无敌
        self.design_rites_revives = 0
        self.design_rites_attack_bonus = 0.0
        self.design_rites_haste = 0.0
        self.design_rites_lifesteal = 0.0
        self.design_rites_true_bonus = 0.0
        self.design_rites_reduction = 0.0
        self.design_rites_invuln_timer = 0.0
        self.design_rites_base_max_hp = 0.0
        self.design_rites_life_stacks = 0
        self.design_rites_shield_hp = 0.0
        self.design_rites_shield_timer = 0.0
        self.design_rites_team_buff_timer = 0.0
        # 144 苍穹术士：星标（挂给任意角色）
        self.design_star_marks = 0
        self.design_star_mark_timer = 0.0
        self.design_star_mark_owner_id = None
        self.design_starfall_last_hit = -999.0
        # 49 狂热者：血肉标记（挂给任意角色，普攻命中消耗）
        self.design_flesh_stacks = 0
        # 145 断界剑豪：刃痕（挂给任意角色）/ 十方断界瞬斩状态机
        self.design_rift_marks = 0
        self.design_rift_mark_timer = 0.0
        self.design_rift_mark_owner_id = None
        self.design_rift_mark_angle = 0.0
        self.design_rift_mark_flash = 0.0
        self.design_rift_explode_hits = 0
        self.design_rift_timer = 0.0
        self.design_rift_step = 0.0
        self.design_rift_strikes = 0
        self.design_rift_queue = []
        self.design_rift_origin = None
        self.design_rift_segments = []
        # 146 誓盾守卫：誓约链接（守卫侧计时 + 被保护的队友侧标记）/ 誓约层数 / 每秒转移额度
        self.design_oath_link_timer = 0.0
        self.design_oath_linked_ids = []
        self.design_oath_guard_id = None
        self.design_oath_protect_timer = 0.0
        self.design_oath_stacks = 0
        self.design_oath_transfer_accum = 0.0
        self.design_oath_window_start = -999.0
        self.design_oath_window_used = 0.0
        self.design_oath_solo_timer = 0.0
        self.design_oath_flash = 0.0
        self.design_oath_transfer_flash = 0.0
        self.design_oath_slam_flash = 0.0
        self.design_oath_charge_accum = 0.0
        self._oath_transfer_incoming = False
        self._oath_base_move_speed = None
        # 147 圣咏医师：圣咏领域 / 余音池（被延迟结算的伤害）/ 余音回响排队
        self.design_hymn_ally_timer = 0.0
        self.design_hymn_pool = 0.0
        self.design_hymn_pool_by_type = {}
        self.design_hymn_pool_flash = 0.0
        self.design_hymn_choir_stacks = 0
        self.design_hymn_settling = False
        self.design_hymn_domain_timer = 0.0
        self.design_hymn_heal_tick = 0.0
        self.design_hymn_echo_queue = []
        # 148 双相刺影：形态 / 双相共振 / 残影 / 刃痕（挂给任意角色）
        self.design_twin_pose = "shadow"
        self.design_twin_resonance_timer = 0.0
        self.design_twin_afterimage_timer = 0.0
        self.design_twin_blade_marks = 0
        self.design_twin_blade_mark_timer = 0.0
        self.design_twin_blade_mark_owner_id = None
        self.design_volley_barrage_timer = 0.0
        self.design_volley_barrage_cooldown = 0.0
        self.design_volley_barrage_shots = 0
        self.design_construct_timer = DESIGN_CONSTRUCT_INTERVAL
        self.design_powder_dying = False
        self.design_powder_death_timer = 0.0
        self._architect_game_state = None
        self._architect_constructs = []
        self.design_recently_hit = 0.0
        self.design_collect_fervor = 0
        self.design_collector_weapons = []
        self.design_collector_orbit_phase = 0.0
        self.design_charge_random_timer = self.config.get("mp_interval", 3.0)
        self.design_effects = []
        self.design_damage_reduction = 0.0
        self.design_fortress_timer = 0.0
        self.design_taunt_timer = 0.0
        self.design_taunt_owner_id = None
        self.design_taunt_target_id = None
        self.design_hell_timer = 0.0
        self.design_hell_target = None
        self.design_hell_trail_distance = 0.0
        self.design_disarm_source = None
        self.design_mark_owner_id = None
        self.design_mark_stacks = 0
        self.design_soulbinder_mark = False
        self.design_soulbinder_mark_cap_bonus = 0
        self.design_last_position = pygame.Vector2(self.pos)
        self.design_level = 1
        self.design_xp = 0.0
        self.design_level_fx_timer = 0.0
        self.design_level_fx_scale = 1.0
        self.design_xp_timer = 0.0
        self._design_upgrade_base_max_hp = self.max_hp
        self._design_upgrade_base_damage = self.base_attack_damage
        self._design_upgrade_base_physical_resistance = self.physical_resistance
        self._design_upgrade_base_spell_resistance = self.spell_resistance
        self._design_upgrade_base_move_speed = self.move_speed
        self.design_phoenix_fire = 0
        self.design_phoenix_feather = 0
        self.design_phoenix_fall = 0
        self.design_phoenix_egg_timer = 0.0
        self.design_phoenix_egg_shield = 0.0
        self.design_phoenix_base_max_hp = self.max_hp
        self.design_phoenix_same_target_id = None
        self.design_phoenix_same_hits = 0
        self.design_phoenix_wrath_timer = 0.0
        self.design_phoenix_wrath_accum = 0.0
        self.design_phoenix_wrath_source = None
        self.design_shell_stacks = 0
        self.design_shell_base_max_hp = self.max_hp
        self.design_shell_kill_count = 0
        self.kill_count = 0
        self.kill_streak = 0
        self.killstreak_buff_level = 0
        self.killstreak_buff_timer = 0.0
        # 104 幽灵祭司
        self.design_dread = 0
        self.design_dread_timer = 0.0
        self.design_fear_timer = 0.0
        self.design_fear_source_id = None
        self.design_fear_source_pos = None
        self.design_fear_speed_mult = 1.0
        self.design_ghost_aura_timer = 0.0
        # 105 炎舞姬
        self.design_ember = 0
        self.design_ember_timer = 0.0
        self.design_spell_haste_timer = 0.0
        # 106 深渊观测者
        self.design_gaze = 0
        self.design_gaze_timer = 0.0
        self.design_gaze_aura_timer = 0.0
        self.design_gaze_last_pos = pygame.Vector2(self.pos)
        self.design_gaze_is_moving = False
        # 107 夺心者
        self.design_stolen_marks = 0
        # 108 裂空者
        self.design_rift_phase_timer = 0.0
        self.design_rift_phase_haste_timer = 0.0
        # 109 魂缚剑匣
        self.design_immobile = False
        self.design_soul_blade = None
        self.design_soul_blade_timer = SOUL_BLADE_RESPAWN_DELAY
        if self.is_soul_casket():
            self.design_immobile = True
        self.design_wolf_cd_timer = 0.0
        self.design_shell_hit_counter = 0
        self.design_shell_guard_cooldown = 0.0
        self.design_shell_counter_timer = 0.0
        # 127 充能师
        self.design_overload_timer = 0.0
        self.design_overload_tick = 0.0
        self.design_drain_stash = 0.0
        self.charge_energy = 0.0
        self.design_charge_energy = 0.0
        self.design_charge_overflow_pool = 0.0
        self.design_charge_return_tick = 0.0
        # 128 聚光使：贯穿激光法抗削减（累计、结束恢复）
        self.design_ray_resist_timer = 0.0
        self.design_ray_resist_total = 0.0
        self.design_ray_channel_timer = 0.0
        self.gravekeeper_rot_stacks = 0
        self.gravekeeper_rot_timer = 0.0
        self.gravekeeper_empowered_hits = 0
        self.design_xuan_bulwark_timer = 0.0
        self.design_xuan_bulwark_shield = 0.0
        self.design_xuan_bulwark_broken_triggered = False
        # 101 白虎：裂伤（挂给任意角色）/ 虎魄 / 血影追击移速加成
        self.design_tiger_wound = 0
        self.design_tiger_wound_timer = 0.0
        self.design_tiger_power = 0
        self.design_tiger_trail_bonus = 0.0
        self.design_tiger_undying_timer = 0.0
        self.design_aurora_burn = 0
        self.design_aurora_burn_timer = 0.0
        self.design_aurora_burn_source = None
        self.design_susanoo_prowl = 0
        self.design_susanoo_chant_timer = 0.0
        self.design_susanoo_pending_target = None
        self.design_ranger_mark = 0
        self.design_ranger_speed_timer = 0.0
        self.design_ranger_lock_target_id = None
        self.design_ranger_lock_timer = 0.0
        self.design_shadow_stacks = 0
        self.design_shadow_blade_pos = None
        self.design_element_stacks = 0
        self.design_last_element = None
        self.design_dragon_form = "thunder"
        self.design_dragon_breath_thunder = 0
        self.design_dragon_breath_wood = 0
        self.design_dragon_hit_count = 0
        self.design_dragon_switch_bonus = 0.0
        self.design_dragon_move_distance = 0.0
        self.design_dragon_move_bonus_ready = False
        self.design_dragon_zap_timer = 0.0
        self.design_dragon_heal_timer = 0.0
        self.design_dragon_sweep_cooldown = 0.0
        self.design_dragon_awe = 0
        if clone_config is not None:
            self.is_main_character = False
            self.clone_mode = clone_config.get("mode", "illusion")
            self.clone_expire_timer = clone_config.get("duration", ILLUSION_CLONE_DURATION)
            self.damage_multiplier = clone_config.get("damage_multiplier", ILLUSION_CLONE_DAMAGE_PORTION)
            self.max_hp = max(1.0, self.max_hp * clone_config.get("hp_multiplier", ILLUSION_CLONE_HP_PORTION))
            self.hp = self.max_hp
            self.mp = 0.0
            self.color = tuple(clamp(channel + 25, 0, 255) for channel in self.color)
        # 92 镇灵判官：拘魂层数
        self.soul_arbiter_soul_stacks = 0
        self.soul_arbiter_kill_stacks = 0
        # 98 勇者：满级(10级)奖励状态
        self.design_hero_level10 = False
        self.design_hero_guard_shield = 0.0
        self.design_hero_guard_timer = 0.0
        if self.job_name == PHOENIX_JOB_NAME:
            self.design_phoenix_feather = PHOENIX_FEATHER_INITIAL
        if self.job_name == XUANWU_JOB_NAME:
            self.design_shell_base_max_hp = self.max_hp
        if self.job_name == BLOODARTIST_JOB_NAME:
            self.design_blood_essence_max = self.max_hp * BLOOD_ESSENCE_CAP_RATIO
        self.design_blood_mark_max = self.max_hp * 0.5
        if self.is_twin_mirror():
            self.init_twin_mirror_state()
        if self.is_elementalist() and self.design_element_mode is None:
            self.design_element_mode = random.choice(ELEMENTALIST_MODE_IDS)
        if self.is_sentinel():
            self.design_sentinel_block_charges = SENTINEL_BLOCK_CHARGES
            self.design_sentinel_block_timer = SENTINEL_BLOCK_INTERVAL
        if self.job_name == GRENADIER_JOB_NAME:
            self.design_grenadier_ammo = GRENADIER_MAGAZINE_SIZE
        if self.job_name == WEAVER_JOB_NAME:
            self.design_weaver_passive_timer = WEAVER_PASSIVE_INTERVAL
        if self.job_name == GOLEM_JOB_NAME:
            self.design_golem_armor_stacks = GOLEM_INITIAL_ARMOR
            self.design_golem_petrify_timer = GOLEM_PETRIFY_INTERVAL
        if self.job_name == ARACHNID_JOB_NAME:
            self.design_arachnid_sting_timer = ARACHNID_STING_INTERVAL
        if self.job_name == RAINCALLER_JOB_NAME:
            self.design_raincaller_cleanse_timer = RAINCALLER_CLEANSE_INTERVAL
        if self.job_name == ASTRAL_JOB_NAME:
            self.design_astral_dodge_cd = ASTRAL_DODGE_MIN_INTERVAL
        if self.job_name == QI_CULTIVATOR_JOB_NAME:
            self.design_qi_dingfeng_cd = QI_DINGFENG_COOLDOWN
        if self.job_name == SHADOW_DANCER_JOB_NAME:
            self.design_shadow_q_cd = SHADOW_Q_COOLDOWN
            self.design_shadow_e_cd = SHADOW_E_COOLDOWN
        self.update_rect()

    def update_rect(self):
        size = max(CHARACTER_SIZE, int(round(self.radius * 2)))
        self.rect.width = size
        self.rect.height = size
        self.rect.center = (round(self.pos.x), round(self.pos.y))

    def choose_wander_direction(self):
        self.wander_dir = random_unit_vector()
        self.wander_timer = random.uniform(0.7, 1.7)

    def update_strafe_state(self, dt):
        self.strafe_timer -= dt
        if self.strafe_timer <= 0:
            self.strafe_timer = random.uniform(*STRAFE_SWITCH_INTERVAL)
            self.strafe_sign = random.choice((-1, 1))

    def can_use_melee_dash(self):
        return self.get_current_basic_attack_type() == "melee" and self.held_weapon is None

    def can_pick_up_weapons(self):
        return self.is_main_character and self.clone_mode is None

    def is_design_role(self):
        return bool(self.design_meta)

    def is_sunfire_blademaster(self):
        return self.job_name == SUNFIRE_JOB_NAME

    def is_windstorm_fox(self):
        return self.job_name == WINDSTORM_FOX_JOB_NAME

    def is_sea_sage(self):
        return self.job_name == SEA_SAGE_JOB_NAME

    def is_equilibrium_arbiter(self):
        return self.job_name == EQUILIBRIUM_JOB_NAME

    def is_phoenix(self):
        return self.job_name == PHOENIX_JOB_NAME

    def is_necromancer(self):
        return self.job_name == "Necromancer"

    def is_paladin(self):
        return self.job_name == "Paladin"

    def is_ninja(self):
        return self.job_name == "Ninja"

    def is_bomber(self):
        return self.job_name == "Bomber"

    def is_vampire(self):
        return self.job_name == "Vampire"

    def get_vampire_blood_stacks(self):
        if not self.is_vampire():
            return 0
        missing_ratio = clamp((self.max_hp - self.hp) / max(1.0, self.max_hp), 0.0, 1.0)
        return min(5, int(missing_ratio / 0.10))

    def get_visual_color(self):
        if self.job_name == TWINSHADE_JOB_NAME:
            return TWINSHADE_BLADE_COLOR if self.design_twin_pose == "blade" else TWINSHADE_SHADOW_COLOR
        if self.is_sunfire_blademaster():
            return SUNFIRE_FIRE_COLOR if self.sunfire_fire_timer > 0 else SUNFIRE_WATER_COLOR
        if self.is_soul_moth() and self.design_soul_moth_form:
            return SOUL_MOTH_FORM_COLOR
        # 勇者 10 级（满级）：外观变为金色
        if self.job_name == HERO_JOB_NAME and getattr(self, "design_hero_level10", False):
            return HERO_LEVEL10_COLOR
        return self.color

    def add_design_xp(self, amount):
        if not self.is_design_role() or not self.is_main_character or not self.alive or amount <= 0:
            return
        self.design_xp += amount
        while self.design_level < 10 and self.design_xp >= 100.0:
            self.design_xp -= 100.0
            self.design_level += 1
            growth = self.design_level - 1
            is_hero_growth = self.job_name == HERO_JOB_NAME
            attack_growth = HERO_UPGRADE_ATTACK_GROWTH if is_hero_growth else 1.10
            self.max_hp = self._design_upgrade_base_max_hp * (1.15 ** growth)
            self.base_attack_damage = self._design_upgrade_base_damage * (attack_growth ** growth)
            self.physical_resistance = self._design_upgrade_base_physical_resistance + 0.03 * growth
            self.spell_resistance = self._design_upgrade_base_spell_resistance + 0.03 * growth
            self.move_speed = self._design_upgrade_base_move_speed + 2.0 * growth
            level_heal_ratio = HERO_UPGRADE_HEAL_RATIO if is_hero_growth else 0.12
            self.hp = min(self.max_hp, self.hp + self.max_hp * level_heal_ratio)
            self.design_level_fx_timer = 0.7
            self.design_level_fx_scale = 1.18
            self.update_rect()
            # 勇者满级(10级)：一次性 +1000 最大生命、回 30% 最大生命、普攻双连+50%真伤（永久）
            if self.design_level == 10 and self.job_name == HERO_JOB_NAME and not self.design_hero_level10:
                self.design_hero_level10 = True
                self.max_hp += HERO_LEVEL10_MAXHP_BONUS
                self.hp = min(self.max_hp, self.hp + self.max_hp * HERO_LEVEL10_HEAL_RATIO)

    def apply_windstorm_physical_resistance(self, amount=WINDSTORM_FOX_PHYS_RESIST_BONUS, duration=WINDSTORM_FOX_PHYS_RESIST_DURATION):
        if not self.is_windstorm_fox() or amount <= 0:
            return
        # 设计文档：SR 档「+0.5 物抗 3 秒」——一次性增益，不随命中次数叠加（旧实现每次命中都 +0.5，
        # 12 发风刃叠到 +6.0 → damage *= max(0, 1-6) = 0，完全免疫物理伤害）
        self.windstorm_physical_resistance_bonus = min(
            WINDSTORM_FOX_PHYS_RESIST_BONUS, self.windstorm_physical_resistance_bonus + amount
        )
        self.windstorm_physical_resistance_timer = max(self.windstorm_physical_resistance_timer, duration)

    def apply_equilibrium_resistance_penalty(self, amount=EQUILIBRIUM_THRESHOLD_RESIST_EXCHANGE, duration=EQUILIBRIUM_THRESHOLD_RESIST_DURATION):
        if amount <= 0:
            return
        if self.equilibrium_resistance_penalty_timer > 0 and self.equilibrium_resistance_penalty > 0:
            self.physical_resistance += self.equilibrium_resistance_penalty
            self.spell_resistance += self.equilibrium_resistance_penalty
        self.equilibrium_resistance_penalty = amount
        self.physical_resistance = max(0.0, self.physical_resistance - amount)
        self.spell_resistance = max(0.0, self.spell_resistance - amount)
        self.equilibrium_resistance_penalty_timer = max(self.equilibrium_resistance_penalty_timer, duration)

    def apply_laser_resist_penalty(self, amount=RAY_RESIST_STEP, duration=RAY_DURATION):
        """聚光使【贯穿激光】：累计削减法术抗性，最多5层，激光结束后恢复。"""
        if amount <= 0:
            return
        max_total = RAY_RESIST_STEP * RAY_MAX_STACKS
        current = getattr(self, "design_ray_resist_total", 0.0)
        added = min(amount, max(0.0, max_total - current))
        if added > 0:
            self.design_ray_resist_total = current + added
            self.spell_resistance = max(
                0.0, self.spell_resistance - added
            )
        self.design_ray_resist_timer = max(getattr(self, "design_ray_resist_timer", 0.0), duration)

    def clear_laser_resist_penalty(self):
        if self.design_ray_resist_total > 0:
            self.spell_resistance += self.design_ray_resist_total
            self.design_ray_resist_total = 0.0
        self.design_ray_resist_timer = 0.0

    def gain_interrupt_potency(self, potency, count=1.0):
        """遮断阵营通用入口：为目标叠加【遮断】强度与层数（技能/被动调用）。

        potency 由技能或被动给出；count 决定状态持续时间（每 3 秒 -1 层）。
        """
        if not self.alive or potency <= 0:
            return
        self.design_interrupt_active = True
        self.design_interrupt_potency = max(0.0, getattr(self, "design_interrupt_potency", 0.0) + potency)
        self.design_interrupt_count += max(0.0, count)

    def apply_hammer_interrupt_potency(
        self,
        potency=HAMMER_INTERRUPT_POTENCY,
        count=HAMMER_INTERRUPT_COUNT,
        duration=HAMMER_INTERRUPT_BONUS_DURATION,
    ):
        """钉锤工首段：+4遮断强度（6秒、不可叠加）与+3层遮断。"""
        if not self.alive:
            return
        if getattr(self, "hammer_interrupt_potency_bonus_timer", 0.0) <= 0.0:
            self.hammer_interrupt_potency_bonus = potency
            self.design_interrupt_active = True
            self.design_interrupt_potency = max(
                0.0,
                getattr(self, "design_interrupt_potency", 0.0),
            ) + potency
        self.hammer_interrupt_potency_bonus_timer = duration
        self.design_interrupt_count += max(0.0, count)

    def apply_builder_interrupt_potency(
        self,
        potency=BUILDER_QUAKE_POTENCY_GAIN,
        count=1.0,
        duration=BUILDER_INTERRUPT_BONUS_DURATION,
    ):
        """修筑师坍方顶砸：+4遮断强度（6秒、不可叠加），并附带基础层数。"""
        if not self.alive:
            return
        if (
            getattr(
                self, "builder_interrupt_potency_bonus_timer", 0.0
            )
            <= 0.0
        ):
            self.builder_interrupt_potency_bonus = potency
            self.design_interrupt_active = True
            self.design_interrupt_potency = max(
                0.0,
                getattr(self, "design_interrupt_potency", 0.0),
            ) + potency
        self.builder_interrupt_potency_bonus_timer = duration
        self.design_interrupt_count += max(0.0, count)

    def apply_bastion_interrupt_potency(
        self,
        potency=BASTION_QUAKE_POTENCY,
        count=BASTION_QUAKE_COUNT,
        duration=BASTION_QUAKE_BONUS_DURATION,
    ):
        """重垒壁全场震裂：+8遮断强度（6秒、不可叠加）与层数。"""
        if not self.alive:
            return
        if (
            getattr(
                self, "bastion_interrupt_potency_bonus_timer", 0.0
            )
            <= 0.0
        ):
            self.bastion_interrupt_potency_bonus = potency
            self.design_interrupt_active = True
            self.design_interrupt_potency = max(
                0.0,
                getattr(self, "design_interrupt_potency", 0.0),
            ) + potency
        self.bastion_interrupt_potency_bonus_timer = duration
        self.design_interrupt_count += max(0.0, count)

    def apply_hammer_nail(self, source=None, amount=1):
        """钉锤工【钉子】：最多4层、每层10秒，叠加刷新持续时间。"""
        if not self.alive or amount <= 0:
            return
        if self.hammer_nail_stacks <= 0:
            self.hammer_nail_out_of_range_timer = 0.0
        self.hammer_nail_stacks = min(
            NAIL_MAX_STACKS,
            self.hammer_nail_stacks + int(amount),
        )
        self.hammer_nail_timer = NAIL_DURATION
        self.hammer_nail_source = source

    def clear_hammer_nails(self):
        self.hammer_nail_stacks = 0
        self.hammer_nail_timer = 0.0
        self.hammer_nail_out_of_range_timer = 0.0
        self.hammer_nail_source = None

    def update_hammer_nail_debuffs(
        self,
        dt,
        game_state=None,
        source=None,
        skip_duration=False,
    ):
        if self.hammer_nail_stacks <= 0:
            return
        if not getattr(self, "alive", False):
            self.clear_hammer_nails()
            return
        frame = (
            game_state.get("frame_count")
            if game_state is not None
            else None
        )
        if frame is not None:
            if getattr(self, "_hammer_nail_frame", -1) == frame:
                return
            self._hammer_nail_frame = frame
        src = getattr(self, "hammer_nail_source", None)
        if src is None:
            src = source
        if not skip_duration:
            if src is None and self.hammer_nail_timer <= 0:
                self.hammer_nail_timer = NAIL_DURATION
            self.hammer_nail_timer = max(
                0.0, self.hammer_nail_timer - dt
            )
        if src is not None and getattr(src, "alive", False):
            distance = (self.pos - src.pos).length()
            if distance <= src.get_current_attack_range():
                self.hammer_nail_out_of_range_timer = 0.0
            else:
                self.hammer_nail_out_of_range_timer += dt
        if (
            self.hammer_nail_timer <= 0.0
            or self.hammer_nail_out_of_range_timer
            > NAIL_OUT_OF_RANGE_CLEAR
        ):
            self.clear_hammer_nails()

    def gain_save(self, amount):
        """钉锤工【保存】：上限20；溢出的每层×5转化为【漆黑之神的加护】。"""
        if not self.alive or amount <= 0:
            return 0.0
        before_cap = min(SAVE_CAP, self.hammer_save)
        self.hammer_save += amount
        overflow = max(0.0, self.hammer_save - SAVE_CAP)
        self.hammer_save = min(SAVE_CAP, self.hammer_save)
        if overflow > 0:
            gained = overflow * SAVE_OVERFLOW_TO_PROTECTION_MULT
            self.hammer_protection = min(DARK_PROTECTION_CAP, self.hammer_protection + gained)
        return self.hammer_save - before_cap

    def spawn_sea_fish(self, game_state, anchor=None):
        if not self.is_sea_sage() or game_state is None:
            return
        anchor = pygame.Vector2(self.pos if anchor is None else anchor)
        angle = random.uniform(0.0, math.tau)
        distance = random.uniform(self.radius + 14.0, self.radius + 30.0)
        offset = pygame.Vector2(math.cos(angle), math.sin(angle)) * distance
        add_design_effect(
            game_state,
            DesignEffect(
                "water_fish",
                self,
                anchor + offset,
                lifetime=9999.0,
                radius=8.0,
                color=SEA_SAGE_FISH_COLOR,
                orbit_angle=angle,
                orbit_radius=distance,
                orbit_speed=random.uniform(1.2, 2.4),
                follow_owner=True,
            ),
        )

    def get_sea_fish_effects(self, game_state):
        if game_state is None:
            return []
        return [
            effect
            for effect in game_state.get("design_effects", [])
            if effect.alive and effect.effect_type == "water_fish" and effect.owner_id == self.owner_id
        ]

    def consume_sea_fish(self, game_state, fish_effect=None):
        if not self.is_sea_sage() or not self.alive:
            return
        if fish_effect is not None:
            fish_effect.alive = False
        self.heal(SEA_SAGE_FISH_HEAL)
        self.sea_tide_shield_hp += self.max_hp * SEA_SAGE_FISH_SHIELD_RATIO
        self.sea_tide_shield_timer = max(self.sea_tide_shield_timer, SEA_SAGE_FISH_SHIELD_DURATION)
        if len(self.sea_tide_reduction_timers) < SEA_SAGE_REDUCTION_MAX_STACKS:
            self.sea_tide_reduction_timers.append(SEA_SAGE_REDUCTION_DURATION)
        else:
            weakest_index = min(range(len(self.sea_tide_reduction_timers)), key=self.sea_tide_reduction_timers.__getitem__)
            self.sea_tide_reduction_timers[weakest_index] = SEA_SAGE_REDUCTION_DURATION

    def consume_all_sea_fish(self, game_state):
        if not self.is_sea_sage():
            return
        for fish in self.get_sea_fish_effects(game_state):
            self.consume_sea_fish(game_state, fish)

    def spawn_sea_waves(self, game_state, direction):
        if not self.is_sea_sage() or direction.length_squared() == 0:
            return
        direction = direction.normalize()
        start_pos = pygame.Vector2(self.pos) + direction * (self.radius + 10.0)
        for stage, delay in ((1, 0.0), (2, SEA_SAGE_WAVE_DELAY_STEP), (3, SEA_SAGE_WAVE_DELAY_STEP * 2)):
            add_design_effect(
                game_state,
                DesignEffect(
                    "sea_wave",
                    self,
                    start_pos,
                    radius=SEA_SAGE_WAVE_WIDTH,
                    lifetime=4.5,
                    direction=direction,
                    velocity=direction * SEA_SAGE_WAVE_SPEED,
                    stage=stage,
                    delay=delay,
                    speed=SEA_SAGE_WAVE_SPEED,
                    range=SEA_SAGE_WAVE_RANGE,
                    return_speed=SEA_SAGE_WAVE_RETURN_SPEED,
                    return_heal=(
                        SEA_SAGE_WAVE_RETURN_HEAL
                        + self.get_current_basic_damage() * SEA_SAGE_WAVE_RETURN_ATTACK_RATIO
                    ),
                ),
            )

    def is_gravekeeper(self):
        return self.job_name == "DesignRole52_gravekeeper"

    def is_ghost_priest(self):
        return self.job_name == "DesignRole104_ghost_priest"

    def is_flame_dancer(self):
        return self.job_name == "DesignRole105_flame_dancer"

    def is_abyssal_watcher(self):
        return self.job_name == "DesignRole106_abyssal_watcher"

    def is_mind_thief(self):
        return self.job_name == "DesignRole107_mind_thief"

    def is_riftbreaker(self):
        return self.job_name == "DesignRole108_riftbreaker"

    def is_soul_casket(self):
        return self.job_name == SOUL_CASKET_JOB

    def spawn_soul_blade(self, game_state):
        if game_state is None:
            return None
        blade = DesignSummon(self, "soul_blade", self.pos + pygame.Vector2(SOUL_BLADE_ORBIT, 0))
        game_state["design_summons"].append(blade)
        self.design_soul_blade = blade
        return blade

    def update_soul_blade(self, dt, game_state):
        if not self.is_soul_casket() or game_state is None:
            return
        blade = self.design_soul_blade
        if blade is not None and not blade.alive:
            self.design_soul_blade = None
            blade = None
        if blade is None:
            self.design_soul_blade_timer = max(0.0, getattr(self, "design_soul_blade_timer", 0.0) - dt)
            if self.design_soul_blade_timer <= 0:
                self.spawn_soul_blade(game_state)

    def apply_dread(self, stacks=1):
        self.design_dread = min(GHOST_DREAD_MAX, self.design_dread + max(0, int(stacks)))
        self.design_dread_timer = GHOST_DREAD_DURATION

    def apply_fear(self, duration, source_id, source_pos=None, speed_mult=1.0):
        if self.control_immunity_timer > 0:
            return
        self.design_fear_timer = max(self.design_fear_timer, duration)
        self.design_fear_source_id = source_id
        if source_pos is not None:
            self.design_fear_source_pos = pygame.Vector2(source_pos)
        else:
            self.design_fear_source_pos = None
        self.design_fear_speed_mult = max(0.1, float(speed_mult))

    def apply_ember(self, stacks=1):
        self.design_ember = min(FLAME_EMBER_MAX, self.design_ember + max(0, int(stacks)))
        self.design_ember_timer = FLAME_EMBER_DURATION

    def apply_gaze(self, stacks=1):
        self.design_gaze = min(GAZE_MAX, self.design_gaze + max(0, int(stacks)))
        self.design_gaze_timer = GAZE_DURATION

    def get_gravekeeper_effects(self, game_state, effect_type):
        if game_state is None:
            return []
        return [
            effect
            for effect in game_state.get("design_effects", [])
            if effect.alive and effect.owner is self and effect.effect_type == effect_type
        ]

    def get_gravekeeper_active_field(self, game_state):
        fields = self.get_gravekeeper_effects(game_state, "grave_field")
        return fields[0] if fields else None

    def count_gravekeeper_tombstones(self, game_state, max_distance=None):
        markers = self.get_gravekeeper_effects(game_state, "grave_marker")
        if max_distance is None:
            return len(markers)
        return sum(
            1 for marker in markers
            if (marker.pos - self.pos).length() <= max_distance
        )

    def resolve_gravekeeper_field(self, field, game_state):
        if field is None or game_state is None or not field.alive:
            return
        stacks = int(field.data.get("grave_stacks", 0))
        field.data["grave_resolved"] = True
        field.alive = False
        wraith_count = stacks
        center = pygame.Vector2(field.pos)
        for index in range(wraith_count):
            angle = math.tau * index / max(1, wraith_count) + random.uniform(-0.35, 0.35)
            offset = pygame.Vector2(math.cos(angle), math.sin(angle)) * random.uniform(10.0, max(16.0, field.radius * 0.35))
            add_design_effect(
                game_state,
                DesignEffect(
                    "grave_wraith",
                    self,
                    center + offset,
                    radius=9.0,
                    lifetime=2.6,
                    direction=offset if offset.length_squared() > 0 else random_unit_vector(),
                    speed=GRAVEKEEPER_WRAITH_SPEED,
                    damage=GRAVEKEEPER_WRAITH_DAMAGE,
                    slow=GRAVEKEEPER_WRAITH_SLOW,
                    slow_duration=GRAVEKEEPER_WRAITH_SLOW_DURATION,
                ),
            )

    def use_gravekeeper_skill(self, game_state):
        if not self.is_gravekeeper() or game_state is None:
            return
        field = self.get_gravekeeper_active_field(game_state)
        if field is not None:
            self.resolve_gravekeeper_field(field, game_state)
        markers = self.get_gravekeeper_effects(game_state, "grave_marker")
        anchor = pygame.Vector2(self.pos)
        if markers:
            near_markers = [
                marker for marker in markers
                if (marker.pos - self.pos).length() <= GRAVEKEEPER_ANCHOR_RANGE
            ]
            if near_markers:
                near_markers.sort(key=lambda effect: (effect.pos - self.pos).length_squared())
                anchor = pygame.Vector2(near_markers[0].pos)
        add_design_effect(
            game_state,
            DesignEffect(
                "grave_field",
                self,
                anchor,
                radius=GRAVEKEEPER_FIELD_RADIUS,
                lifetime=GRAVEKEEPER_FIELD_DURATION,
                grave_stacks=0,
                grave_base_radius=GRAVEKEEPER_FIELD_RADIUS,
                grave_detonate=False,
            ),
        )
        self.gravekeeper_empowered_hits = GRAVEKEEPER_EMPOWERED_HITS

    def get_design_damage_kind(self):
        if self.is_dragon():
            return DAMAGE_KIND_PHYSICAL if self.design_dragon_form == "thunder" else DAMAGE_KIND_SPELL
        return self.design_meta.get("basic_damage_kind", DAMAGE_KIND_PHYSICAL)

    def get_design_damage_type(self, base_name):
        kind = self.get_design_damage_kind()
        if kind == "true":
            return f"true_design_{base_name}"
        if kind == DAMAGE_KIND_SPELL:
            return f"design_spell_{base_name}"
        return f"design_physical_{base_name}"

    def get_current_basic_attack_type(self):
        # 德鲁伊【巨熊形态】：普攻改为近战
        if self.job_name == "Druid" and getattr(self, "druid_form_timer", 0.0) > 0:
            return "melee"
        if self.druid_form_timer > 0 and self.held_weapon is None:
            return "melee"
        if self.is_dragon():
            return "melee" if self.design_dragon_form == "thunder" else "ranged"
        return self.base_attack_type

    def get_current_move_speed(self):
        _speed = float(self.move_speed)
        # 吸血鬼【血之渴求】：大招期间移速 +50%
        if self.is_vampire() and getattr(self, "vampire_ult_timer", 0.0) > 0:
            _speed *= 1.0 + VAMPIRE_ULT_MOVE_BONUS
        return _speed

    def refresh_architect_constructs(self, game_state=None):
        """81 造物主：同步自己的造物列表（以 game_state 为准）。"""
        if self.job_name != ARCHITECT_JOB_NAME:
            return []
        if game_state is not None:
            self._architect_game_state = game_state
        state = game_state if game_state is not None else self._architect_game_state
        if state is not None:
            self._architect_constructs = [
                effect for effect in state.get("design_effects", [])
                if getattr(effect, "alive", False)
                and getattr(effect, "effect_type", None) == "construct"
                and getattr(effect, "owner", None) is self
            ]
        else:
            self._architect_constructs = [
                effect for effect in self._architect_constructs
                if getattr(effect, "alive", False) and getattr(effect, "owner", None) is self
            ]
        return self._architect_constructs

    def get_architect_buff_count(self, game_state=None):
        """81 造物主：150 距离内造物数量（每个 +20% 攻击、+15% 减伤）。"""
        if self.job_name != ARCHITECT_JOB_NAME:
            return 0
        constructs = self.refresh_architect_constructs(game_state)
        return min(
            DESIGN_CONSTRUCT_MAX_COUNT,
            sum(
                1 for effect in constructs
                if (effect.pos - self.pos).length() <= DESIGN_CONSTRUCT_BUFF_RADIUS
            ),
        )

    def get_current_basic_damage(self):
        _base = self._get_current_basic_damage_impl()
        if self.job_name == SOUL_ARBITER_JOB_NAME:
            _base *= (
                1.0
                + self.soul_arbiter_kill_stacks * SOUL_ARBITER_KILL_ATTACK_BONUS
            )
            if self.soul_arbiter_hunt_timer > 0:
                _base *= 1.0 + SOUL_ARBITER_HUNT_ATTACK_BONUS
        if self.job_name == ARCHITECT_JOB_NAME:
            _base *= 1.0 + self.get_architect_buff_count() * DESIGN_CONSTRUCT_ATTACK_BONUS_PER
        if self.is_campaign_boss():
            return _base * self.boss_rage_factor()
        if self.job_name == WEAVER_JOB_NAME and self.design_weaver_satin_stacks > 0:
            _base *= 1.0 + self.design_weaver_satin_stacks * WEAVER_SATIN_ATTACK_BONUS
        return _base

    def _get_current_basic_damage_impl(self):
        damage = self.base_attack_damage * self.damage_multiplier
        # 闯关【破军】：普攻额外 +10% 伤害
        if getattr(self, "campaign_basic_bonus", 0.0) > 0:
            damage *= (1.0 + self.campaign_basic_bonus)
        # 【虚弱】：攻击力降低 50%
        if getattr(self, "design_weak_timer", 0.0) > 0:
            damage *= ASSASSIN_WEAK_DAMAGE_MULT
        # 106 深渊观测者【凝视】：每层攻击力 -2%
        if self.design_gaze > 0:
            damage *= max(
                0.0,
                1.0
                - GAZE_ATTACK_REDUCTION_PER_STACK
                * min(GAZE_MAX, self.design_gaze),
            )
        # 【重量级】：每 1000 生命值提升 20% 攻击力
        if self.job_name == "Smasher":
            heavy_stacks = int(self.max_hp // SMASHER_HEAVY_HP_STEP)
            if heavy_stacks > 0:
                damage *= 1.0 + heavy_stacks * SMASHER_HEAVY_ATTACK_BONUS
        # 圣骑士【神圣治愈】强化普攻：伤害 +150%（限 3 次）
        if getattr(self, "paladin_empower_attacks", 0) > 0:
            damage *= (1.0 + PALADIN_EMPOWER_BONUS)
        # 狂战士【旋风】：普攻伤害 +50%
        if getattr(self, "berserker_spin_timer", 0.0) > 0:
            damage *= (1.0 + BERSERKER_SPIN_BASIC_BONUS)
        if self.is_dragon():
            form_damage = DRAGON_THUNDER_DAMAGE if self.design_dragon_form == "thunder" else DRAGON_WOOD_DAMAGE
            damage = form_damage * self.damage_multiplier
            damage += self.design_dragon_switch_bonus
            self.design_dragon_switch_bonus = 0.0
            if self.design_dragon_move_bonus_ready:
                damage += DRAGON_MOVE_BONUS_BASE + DRAGON_MOVE_BONUS_PER_BREATH * self.get_dragon_breath()
                self.design_dragon_move_bonus_ready = False
        if self.job_name == "Mage" and self.mage_arcane_stacks > 0:
            damage *= 1.0 + self.mage_arcane_stacks * MAGE_ARCANE_DAMAGE_BONUS
        if self.job_name == "Illusionist" and self.illusion_mirror_stacks > 0:
            damage *= 1.0 + self.illusion_mirror_stacks * ILLUSION_MIRROR_STACK_DAMAGE_BONUS
        if self.job_name == "Behemoth" and self.behemoth_stone_stacks > 0:
            damage *= 1.0 + self.behemoth_stone_stacks * BEHEMOTH_STONE_DAMAGE_BONUS
        if self.job_name == "Toxicologist" and self.toxicologist_corrosion_stacks > 0:
            damage *= 1.0 + self.toxicologist_corrosion_stacks * TOXICOLOGIST_CORROSION_DAMAGE_BONUS
        if self.job_name == "Frost Mage" and self.frost_mage_core_stacks > 0:
            damage *= 1.0 + self.frost_mage_core_stacks * FROST_MAGE_CORE_DAMAGE_BONUS
        if self.job_name == "Pyro" and self.pyro_ember_stacks > 0:
            damage *= 1.0 + self.pyro_ember_stacks * PYRO_EMBER_DAMAGE_BONUS
        if self.is_necromancer() and self.necromancer_bone_stacks > 0:
            damage *= 1.0 + self.necromancer_bone_stacks * 0.05
        if self.is_paladin() and self.paladin_holy_stacks > 0:
            damage *= 1.0 + self.paladin_holy_stacks * 0.04
        if self.is_ninja() and self.ninja_shadow_stacks > 0:
            damage *= 1.0 + self.ninja_shadow_stacks * 0.06
        if self.is_bomber() and self.bomber_fuse_stacks > 0:
            damage *= 1.0
        if self.is_vampire():
            damage *= 1.0 + self.get_vampire_blood_stacks() * 0.05
        if self.job_name == "Bounty Hunter":
            # 每枚赏金币提升 5 点攻击力（换算为等比增伤）
            _base_atk = max(1.0, float(self.config.get("attack_damage", 1.0)))
            damage *= 1.0 + (self.bounty_coins * BOUNTY_COIN_ATTACK_BONUS) / _base_atk
            damage *= 1.0 + self.bounty_coins * BOUNTY_COIN_DAMAGE_BONUS
        if self.druid_form_timer > 0 and self.held_weapon is None:
            damage *= DRUID_FORM_DAMAGE_MULTIPLIER
        if self.job_name == "DesignRole66_blood_mage":
            missing_ratio = clamp((self.max_hp - self.hp) / max(1.0, self.max_hp - 100.0), 0.0, 1.0)
            damage *= 1.0 + 1.2 * missing_ratio
        if self.job_name == MECHANIST_JOB_NAME and self.design_mechanist_attack_bonus > 0:
            damage *= 1.0 + self.design_mechanist_attack_bonus
        if self.job_name == SWORD_SPIRIT_JOB_NAME:
            if any(
                other.alive and other.owner_id == self.owner_id and other is not self and other.get_current_basic_attack_type() == "melee"
                for other in getattr(self, "_design_cached_characters", [])
            ):
                damage *= 1.0 + SWORD_SPIRIT_MELEE_RESONANCE_BONUS
        if self.job_name == "DesignRole91_phantom_lancer":
            speed_ratio = (self.move_speed * self.get_speed_modifier()) / 100.0
            damage += max(0.0, speed_ratio - 1.0) * 60.0
        if self.is_phoenix():
            damage += (self.design_phoenix_feather // PHOENIX_FEATHER_PER_BONUS) * PHOENIX_FEATHER_DAMAGE_BONUS
        if self.job_name == "Bloodwraith" and self.bloodwraith_rage_active:
            damage *= BLOODWRAITH_RAGE_DAMAGE_MULTIPLIER
        if self.design_crit_multiplier > 1.0:
            damage *= self.design_crit_multiplier
            self.design_crit_multiplier = 1.0
        if self.killstreak_buff_level > 0:
            damage *= 1.0 + KILLSTREAK_GAIN_DAMAGE.get(self.killstreak_buff_level, 0.0)
        if getattr(self, "hammer_faction_damage_bonus", 0.0) > 0:
            damage *= 1.0 + self.hammer_faction_damage_bonus
        if self.design_sparrow_fury_timer > 0:
            damage *= 1.0 + SPARROW_FURY_DAMAGE_BONUS
        damage *= 1.0 + self.faction_bonus.get("damage", 0.0)
        if self.thunder_enhance_timer > 0:
            damage *= 1.0 + THUNDER_ENHANCE_ATTACK_BONUS
        if self.job_name == ZASHIKI_JOB_NAME:
            if self.soul_fire > 0:
                lost_ratio = max(0.0, self.max_hp - self.hp) / max(1.0, self.max_hp)
                damage += self.soul_fire * (ZASHIKI_WARDEN_ATTACK_PER_FIRE + ZASHIKI_WARDEN_ATTACK_LOST_RATIO * lost_ratio)
            if self.soul_fire_luck_timer > 0:
                damage *= 1.0 + ZASHIKI_LUCK_DAMAGE_BONUS
        if self.envy_blessing_timer > 0:
            damage *= 1.0 + LOYAL_PROTECT_DAMAGE
        if self.prelate_leavatin:
            damage += PRELATE_LEAVATIN_ATTACK_BONUS
        if self.prelate_bless:
            damage *= 1.0 + PRELATE_FORT_DAMAGE
        # 133 赤刃血姬【狂血二连】：技能期间攻击力 +80%
        if self.job_name == CRIMSON_JOB_NAME and self.design_crimson_frenzy_timer > 0:
            damage *= 1.0 + CRIMSON_FRENZY_ATTACK_BONUS
        # 139 虚蓝咒士【枯竭回响】：MP 越空，法术伤害越高（空蓝 +40%）
        if self.job_name == AETHER_JOB_NAME:
            damage *= 1.0 + self.get_aether_gap_bonus()
        # 140 蓝脉导体：充能型法器，普攻只有 60% 伤害
        if self.job_name == CONDUIT_JOB_NAME:
            damage *= CONDUIT_BASIC_DAMAGE_RATIO
        # 143 不死葬仪者：第 1 次复活后攻击力 +20%
        if self.job_name == RESURGENT_JOB_NAME and self.design_rites_attack_bonus > 0:
            damage *= 1.0 + self.design_rites_attack_bonus
        # 127 充能师【能量过载】：激活期间自身法术伤害 +20%
        if self.job_name == CHARGE_MASTER_JOB_NAME and self.design_overload_timer > 0:
            damage *= 1.0 + CHARGE_OVERLOAD_SELF_DAMAGE_BONUS
        return max(1.0, damage)

    def get_current_melee_stun_duration(self):
        if self.druid_form_timer > 0 and self.held_weapon is None:
            return DRUID_FORM_STUN
        if self.job_name == "DesignRole60_golem":
            return 0.35
        return 0.0

    def is_twin_mirror(self):
        return self.job_name == TWIN_MIRROR_JOB_NAME

    def init_twin_mirror_state(self):
        self.twin_mirror_form = "black"
        self.twin_mirror_white_max_hp = TWIN_MIRROR_WHITE_MAX_HP
        self.twin_mirror_black_max_hp = TWIN_MIRROR_BLACK_MAX_HP
        self.twin_mirror_white_hp = self.twin_mirror_white_max_hp
        self.twin_mirror_black_hp = self.twin_mirror_black_max_hp
        self.twin_mirror_white_locked = False
        self.twin_mirror_black_locked = False
        self.twin_mirror_chant_timer = 0.0
        self.twin_mirror_release_timer = 0.0
        self.twin_mirror_known_active_max_hp = self.twin_mirror_black_max_hp
        self.max_hp = self.twin_mirror_black_max_hp
        self.hp = self.twin_mirror_black_max_hp
        self.color = TWIN_MIRROR_BLACK_COLOR

    def twin_mirror_form_hp_attr(self, form):
        return f"twin_mirror_{form}_hp"

    def twin_mirror_form_lock_attr(self, form):
        return f"twin_mirror_{form}_locked"

    def twin_mirror_form_max_hp_attr(self, form):
        return f"twin_mirror_{form}_max_hp"

    def sync_twin_mirror_max_hp(self):
        """最大生命值提升对白镜/黑镜同时生效（当前形态的增减量同步到双形态）。"""
        if not self.is_twin_mirror() or not hasattr(self, "twin_mirror_white_max_hp"):
            return
        known = float(getattr(self, "twin_mirror_known_active_max_hp", 0.0) or 0.0)
        current = max(1.0, float(getattr(self, "max_hp", 1.0)))
        if known <= 0.0:
            self.twin_mirror_known_active_max_hp = current
            return
        if abs(current - known) <= 1e-6:
            return
        delta = current - known
        self.twin_mirror_white_max_hp = max(
            1.0, self.twin_mirror_white_max_hp + delta
        )
        self.twin_mirror_black_max_hp = max(
            1.0, self.twin_mirror_black_max_hp + delta
        )
        self.twin_mirror_known_active_max_hp = current
        for form in ("white", "black"):
            max_hp = getattr(self, self.twin_mirror_form_max_hp_attr(form))
            hp_attr = self.twin_mirror_form_hp_attr(form)
            setattr(self, hp_attr, min(getattr(self, hp_attr, 0.0), max_hp))
        self.hp = min(self.hp, self.max_hp)

    def get_twin_mirror_form_max_hp(self, form):
        self.sync_twin_mirror_max_hp()
        return float(
            getattr(
                self,
                self.twin_mirror_form_max_hp_attr(form),
                TWIN_MIRROR_WHITE_MAX_HP if form == "white" else TWIN_MIRROR_BLACK_MAX_HP,
            )
        )

    def set_twin_mirror_form(self, form):
        if not self.is_twin_mirror():
            return
        if form not in ("white", "black"):
            return
        self.sync_twin_mirror_max_hp()
        self.twin_mirror_form = form
        form_max_hp = getattr(self, self.twin_mirror_form_max_hp_attr(form), self.max_hp)
        self.max_hp = form_max_hp
        self.hp = min(
            getattr(self, self.twin_mirror_form_hp_attr(form), self.hp),
            self.max_hp,
        )
        self.twin_mirror_known_active_max_hp = self.max_hp
        self.twin_mirror_chant_timer = 0.0
        self.twin_mirror_release_timer = 0.0
        self.color = TWIN_MIRROR_WHITE_COLOR if form == "white" else TWIN_MIRROR_BLACK_COLOR
        self.update_rect()

    def switch_twin_mirror_form(self, force=False):
        if not self.is_twin_mirror():
            return False
        self.sync_twin_mirror_max_hp()
        current_form = self.twin_mirror_form
        next_form = "black" if current_form == "white" else "white"
        next_hp = getattr(self, self.twin_mirror_form_hp_attr(next_form), 0.0)
        if next_hp <= 0:
            return False
        if not force and getattr(self, self.twin_mirror_form_lock_attr(next_form), False):
            return False
        setattr(self, self.twin_mirror_form_hp_attr(current_form), max(0.0, self.hp))
        if self.hp <= 0:
            setattr(self, self.twin_mirror_form_lock_attr(current_form), True)
        self.set_twin_mirror_form(next_form)
        return True

    def apply_twin_mirror_background_heal(self, amount):
        if not self.is_twin_mirror() or amount <= 0:
            return 0.0
        self.sync_twin_mirror_max_hp()
        inactive_form = "black" if self.twin_mirror_form == "white" else "white"
        hp_attr = self.twin_mirror_form_hp_attr(inactive_form)
        lock_attr = self.twin_mirror_form_lock_attr(inactive_form)
        max_hp = getattr(self, self.twin_mirror_form_max_hp_attr(inactive_form), self.max_hp)
        previous = getattr(self, hp_attr, 0.0)
        healed = min(max_hp, previous + amount)
        setattr(self, hp_attr, healed)
        if getattr(self, lock_attr, False) and healed >= max_hp * TWIN_MIRROR_UNLOCK_RATIO:
            setattr(self, lock_attr, False)
        return healed - previous

    def handle_twin_mirror_lethal(self):
        if not self.is_twin_mirror():
            return False
        current_form = self.twin_mirror_form
        setattr(self, self.twin_mirror_form_hp_attr(current_form), 0.0)
        setattr(self, self.twin_mirror_form_lock_attr(current_form), True)
        return self.switch_twin_mirror_form(force=True)

    def finish_twin_mirror_release(self):
        """白莲/落影释放完毕：另一形态未锁定则立即自动切换。"""
        if not self.is_twin_mirror():
            return False
        self.twin_mirror_chant_timer = 0.0
        self.twin_mirror_release_timer = 0.0
        if self.switch_twin_mirror_form():
            self.design_misc_timer = 0.0
            return True
        return False

    def get_soul_arbiter_chain_limit(self):
        return SOUL_ARBITER_HUNT_CHAIN_LIMIT if self.soul_arbiter_hunt_timer > 0 else 1

    def register_soul_arbiter_kill(self, fallen, game_state):
        if self.job_name != SOUL_ARBITER_JOB_NAME:
            return
        if not isinstance(fallen, Character) or not getattr(fallen, "is_main_character", True) or fallen.owner_id == self.owner_id:
            return
        # 司命之缚·战功：本场每击杀或助攻 1 个敌人，攻击力+30%、最大生命值+20%
        self.soul_arbiter_kill_stacks += 1
        self.max_hp *= 1.0 + SOUL_ARBITER_KILL_MAX_HP_BONUS
        if self.hp > self.max_hp:
            self.hp = self.max_hp
        if game_state is not None:
            spawn_damage_text(
                game_state, self, 0.0, text="战功+1",
                color=SOUL_ARBITER_EXECUTION_COLOR,
            )

    def start_soul_chain(self, target, game_state):
        if self.job_name != SOUL_ARBITER_JOB_NAME or target is None or not getattr(target, "alive", False):
            return
        chains = self.soul_arbiter_chains
        target_id = id(target)
        if target_id not in chains and len(chains) >= self.get_soul_arbiter_chain_limit():
            oldest_id = next(iter(chains))
            chains.pop(oldest_id, None)
            for effect in game_state.get("design_effects", []):
                if effect.effect_type == "soul_chain" and effect.owner is self and effect.data.get("target_id") == oldest_id:
                    effect.alive = False
        chains[target_id] = {"target_id": target_id, "timer": SOUL_ARBITER_CHAIN_DURATION, "tick": 0.0}
        if game_state is not None:
            add_design_effect(
                game_state,
                DesignEffect("soul_chain", self, self.pos, target_id=target_id, lifetime=SOUL_ARBITER_CHAIN_DURATION),
            )

    def update_soul_arbiter_chains(self, dt, game_state):
        if self.job_name != SOUL_ARBITER_JOB_NAME:
            return
        if self.soul_arbiter_hunt_timer > 0:
            self.soul_arbiter_hunt_timer = max(0.0, self.soul_arbiter_hunt_timer - dt)
        limit = self.get_soul_arbiter_chain_limit()
        while len(self.soul_arbiter_chains) > limit:
            oldest_id = next(iter(self.soul_arbiter_chains))
            self.soul_arbiter_chains.pop(oldest_id, None)
        target_lookup = {id(target): target for target in get_targetables(game_state)}
        updated = {}
        for target_id, data in list(self.soul_arbiter_chains.items()):
            target = target_lookup.get(target_id)
            if target is None or not target.alive or target.owner_id == self.owner_id:
                continue
            if (target.pos - self.pos).length() > SOUL_ARBITER_CHAIN_BREAK_RANGE:
                continue
            data["timer"] -= dt
            if data["timer"] <= 0:
                continue
            data["tick"] += dt
            while data["tick"] >= SOUL_ARBITER_CHAIN_TICK and target.alive:
                data["tick"] -= SOUL_ARBITER_CHAIN_TICK
                chain_damage = (
                    self.get_current_basic_damage()
                    * SOUL_ARBITER_CHAIN_DAMAGE_RATIO
                )
                if target.hp > 0 and target.hp <= target.max_hp * SOUL_ARBITER_EXECUTE_RATIO:
                    target.take_damage(
                        target.hp + 1.0,
                        source=self,
                        damage_type="true_soul_arbiter_exec",
                        game_state=game_state,
                        ignore_shields=True,
                    )
                else:
                    dealt = target.take_damage(
                        chain_damage,
                        source=self,
                        damage_type="design_spell_soul_chain",
                        game_state=game_state,
                    )
                    if dealt > 0:
                        self.heal(dealt * SOUL_ARBITER_CHAIN_HEAL_RATIO)
                    if target.alive and target.hp > 0 and target.hp <= target.max_hp * SOUL_ARBITER_EXECUTE_RATIO:
                        target.take_damage(
                            target.hp + 1.0,
                            source=self,
                            damage_type="true_soul_arbiter_exec",
                            game_state=game_state,
                            ignore_shields=True,
                        )
                if not target.alive:
                    break
            if target.alive:
                updated[target_id] = data
        self.soul_arbiter_chains = updated

    def apply_phoenix_fire(self, stacks, source=None, game_state=None):
        if not self.alive:
            return
        self.design_phoenix_fire += max(0, int(stacks))
        if self.design_phoenix_fire >= PHOENIX_FIRE_EXPLODE_THRESHOLD:
            self.design_phoenix_fire = 0
            fall_stacks = getattr(source, "design_phoenix_fall", 0) if source is not None else 0
            explosion_damage = PHOENIX_FIRE_EXPLODE_FALL_MULTIPLIER * fall_stacks * PHOENIX_FIRE_EXPLODE_DAMAGE_BASE
            if explosion_damage > 0 and game_state is not None:
                spawn_damage_text(game_state, self, 0.0, text="凤炎爆", color=PHOENIX_EGG_COLOR)
                self.take_damage(
                    explosion_damage,
                    source=source,
                    damage_type="design_spell_phoenix_fire_explode",
                    game_state=game_state,
                )
            if source is not None and source.is_phoenix():
                source.design_phoenix_feather += PHOENIX_FEATHER_EXPLODE_GAIN

    def refresh_phoenix_max_hp(self):
        self.max_hp = round(max(1.0, self.design_phoenix_base_max_hp * (PHOENIX_FALL_MAX_HP_MULTIPLIER ** self.design_phoenix_fall)), 2)
        if self.hp > self.max_hp:
            self.hp = self.max_hp

    def add_phoenix_fall(self):
        self.design_phoenix_fall += 1
        self.refresh_phoenix_max_hp()

    def remove_phoenix_fall(self):
        if self.design_phoenix_fall > 0:
            self.design_phoenix_fall -= 1
            self.refresh_phoenix_max_hp()

    def start_phoenix_egg(self, game_state=None):
        egg_shield = (
            self.max_hp * PHOENIX_EGG_SHIELD_MAX_HP_RATIO
            + self.get_current_basic_damage() * PHOENIX_EGG_SHIELD_DAMAGE_RATIO
        )
        self.design_phoenix_feather = max(0, self.design_phoenix_feather - PHOENIX_EGG_FEATHER_COST)
        self.design_phoenix_egg_timer = PHOENIX_EGG_DURATION
        self.design_phoenix_egg_shield = egg_shield
        self.hp = max(1.0, self.hp)
        self.apply_root(PHOENIX_EGG_DURATION)
        if game_state is not None:
            spawn_damage_text(game_state, self, 0.0, text="不灭蛋", color=PHOENIX_EGG_COLOR)

    def end_phoenix_egg(self, game_state=None):
        self.design_phoenix_egg_timer = 0.0
        self.design_phoenix_egg_shield = 0.0
        self.root_timer = 0.0
        self.hp = self.max_hp
        if game_state is not None:
            for enemy in game_state["characters"]:
                if enemy.alive and enemy is not self and enemy.owner_id != self.owner_id:
                    enemy.apply_phoenix_fire(1, source=self, game_state=game_state)
            spawn_damage_text(game_state, self, 0.0, text="涅槃重生", color=PHOENIX_EGG_COLOR)
        self.add_phoenix_fall()

    def is_xuanwu(self):
        return self.job_name == XUANWU_JOB_NAME

    def get_shell_cap(self):
        return XUANWU_SHELL_MAX_BASE + XUANWU_SHELL_MAX_PER_KILL * self.design_shell_kill_count

    def refresh_shell_max_hp(self):
        self.max_hp = max(
            1.0,
            round(
                self.design_shell_base_max_hp
                * (1.0 + XUANWU_SHELL_MAX_HP_RATIO * self.design_shell_stacks),
                2,
            ),
        )
        if self.hp > self.max_hp:
            self.hp = self.max_hp

    def add_shell(self, amount=1):
        if not self.is_xuanwu():
            return
        self.design_shell_stacks = min(self.get_shell_cap(), self.design_shell_stacks + max(0, int(amount)))
        self.refresh_shell_max_hp()

    def consume_shells(self, amount, game_state=None):
        if not self.is_xuanwu():
            return 0
        consumed = min(max(0, int(amount)), self.design_shell_stacks)
        if consumed <= 0:
            return 0
        max_hp_before_consume = self.max_hp
        self.design_shell_stacks -= consumed
        self.add_true_shield(
            max_hp_before_consume
            * XUANWU_SHELL_GUARD_SHIELD_HP_RATIO
            * consumed
        )
        self.gain_mp_scaled(XUANWU_SHELL_CONSUME_MP_PER_SHELL * consumed, "xuanwu_shell_consume")
        self.refresh_shell_max_hp()
        return consumed

    def xuanwu_counterattack(self, game_state):
        if game_state is None:
            return
        enemies_list = [e for e in get_targetables(game_state) if e.alive and e.owner_id != self.owner_id]
        if not enemies_list:
            return
        nearest = sorted(enemies_list, key=lambda e: (e.pos - self.pos).length_squared())[:XUANWU_COUNTER_TARGETS]
        counter_damage = XUANWU_COUNTER_DAMAGE_BASE + XUANWU_COUNTER_DAMAGE_PER_SHELL * self.design_shell_stacks
        for enemy in nearest:
            enemy.take_damage(counter_damage, source=self, damage_type="design_spell_xuanwu_counter", game_state=game_state)
            if isinstance(enemy, Character):
                enemy.apply_slow(XUANWU_COUNTER_SLOW, XUANWU_COUNTER_SLOW_DURATION)
        self.consume_shells(XUANWU_COUNTER_SHELL_STEP, game_state)

    def xuanwu_bulwark_burst(self, game_state):
        if game_state is None:
            return
        burst_damage = (
            self.max_hp * XUANWU_BULWARK_BURST_HP_RATIO
            + XUANWU_BULWARK_BURST_PER_SHELL * self.design_shell_stacks
        )
        apply_aoe_damage(
            self.pos,
            XUANWU_BULWARK_BURST_RADIUS,
            burst_damage,
            self.owner_id,
            game_state,
            source=self,
            damage_type="design_spell_xuanwu_burst",
        )

    def is_tiger(self):
        return self.job_name == TIGER_JOB_NAME

    def apply_tiger_wound(self, stacks=1):
        """101 白虎【嗜血裂伤】：目标身上叠裂伤（最多 4 层，5 秒刷新）。"""
        self.design_tiger_wound = min(TIGER_LACERATION_MAX, self.design_tiger_wound + max(0, int(stacks)))
        self.design_tiger_wound_timer = TIGER_LACERATION_DURATION

    def tiger_gain_power(self):
        self.design_tiger_power = min(TIGER_POWER_MAX, self.design_tiger_power + 1)

    def tiger_refresh_move_bonus(self, game_state):
        """101 白虎【血影追击】：场上每 1 名带裂伤敌人 +5% 移速（最多 +20%）。"""
        if game_state is None:
            self.design_tiger_trail_bonus = 0.0
            return
        count = sum(
            1
            for unit in game_state.get("characters", [])
            if unit.alive and unit.owner_id != self.owner_id and getattr(unit, "design_tiger_wound", 0) > 0
        )
        self.design_tiger_trail_bonus = min(TIGER_TRAIL_MOVE_MAX, count * TIGER_TRAIL_MOVE_PER_ENEMY)

    def update_tiger_wound(self, dt):
        """裂伤到期清空（所有角色通用，仅裂伤>0 时生效）。"""
        if self.design_tiger_wound <= 0:
            return
        self.design_tiger_wound_timer = max(0.0, self.design_tiger_wound_timer - dt)
        if self.design_tiger_wound_timer == 0:
            self.design_tiger_wound = 0

    def thunder_add_mark(self, enemy, game_state=None):
        """121 雷刃【雷之呼吸】：为敌人叠 1 层雷印（上限 4）；满层清空并进入强化态。"""
        if enemy is None or not getattr(enemy, "alive", False):
            return
        current = min(THUNDER_MARK_MAX, int(getattr(enemy, "thunder_mark", 0)))
        enemy.thunder_mark = current + 1
        if enemy.thunder_mark >= THUNDER_MARK_MAX:
            enemy.thunder_mark = 0
            self.thunder_enhance_timer = max(self.thunder_enhance_timer, THUNDER_ENHANCE_DURATION)
            if game_state is not None:
                spawn_attack_impact(game_state, self.pos, THUNDER_COLOR, radius=26, thickness=3, burst_count=18)
                spawn_damage_text(game_state, self, 0.0, text="雷印满!", color=THUNDER_COLOR)


    def is_dragon(self):
        return self.job_name == DRAGON_JOB_NAME

    def is_susanoo(self):
        return self.job_name == SUSANOO_JOB_NAME

    def resolve_susanoo_raijin(self, game_state):
        """103 须佐之男【八雷神·霆临】：吟唱结束后降雷并引爆神威。"""
        if (
            not self.is_susanoo()
            or game_state is None
            or not self.alive
        ):
            return
        living = [
            enemy for enemy in game_state.get("characters", [])
            if getattr(enemy, "alive", False)
            and enemy.owner_id != self.owner_id
        ]
        if not living:
            self.design_susanoo_pending_target = None
            self.design_susanoo_chant_timer = 0.0
            return
        target = max(
            living,
            key=lambda enemy: (
                int(getattr(enemy, "design_susanoo_prowl", 0)),
                -(enemy.pos - self.pos).length_squared(),
            ),
        )
        prowl_before = min(
            SUSANOO_PROWL_MAX,
            int(getattr(target, "design_susanoo_prowl", 0)),
        )
        bolt_damage = self.base_attack_damage * SUSANOO_BOLT_ATTACK_RATIO
        explode_damage = (
            self.base_attack_damage * SUSANOO_PROWL_EXPLODE_ATTACK_RATIO
        )
        for _ in range(SUSANOO_RAIJIN_BOLTS):
            if not target.alive:
                break
            game_state["beam_events"].append(
                BeamEvent(
                    target.pos + pygame.Vector2(0, -120),
                    target.pos,
                    SUSANOO_THUNDER_COLOR,
                )
            )
            target.take_damage(
                bolt_damage, source=self,
                damage_type="design_spell_susanoo_bolt",
                game_state=game_state,
            )
        for _ in range(prowl_before):
            if not target.alive:
                break
            game_state["beam_events"].append(
                BeamEvent(
                    target.pos + pygame.Vector2(0, -90),
                    target.pos,
                    SUSANOO_ARC_COLOR,
                )
            )
            target.take_damage(
                explode_damage, source=self,
                damage_type="design_spell_susanoo_explode",
                game_state=game_state,
            )
        prep_pos = pygame.Vector2(target.pos)
        target.design_susanoo_prowl = 0
        spawn_attack_impact(
            game_state, prep_pos, SUSANOO_THUNDER_COLOR,
            radius=18, thickness=3, burst_count=12,
        )
        self.design_susanoo_chant_timer = 0.0
        self.design_susanoo_pending_target = None

    def get_dragon_breath(self, form=None):
        form = form or self.design_dragon_form
        return self.design_dragon_breath_thunder if form == "thunder" else self.design_dragon_breath_wood

    def set_dragon_breath(self, form, value):
        value = max(0, min(DRAGON_BREATH_MAX, int(value)))
        if form == "thunder":
            self.design_dragon_breath_thunder = value
        else:
            self.design_dragon_breath_wood = value

    def add_dragon_breath(self, amount=1):
        self.set_dragon_breath(self.design_dragon_form, self.get_dragon_breath() + max(0, int(amount)))

    def dragon_roar(self, game_state):
        if game_state is None:
            return
        roar_damage = (
            DRAGON_ROAR_BASE
            + DRAGON_ROAR_ATTACK_RATIO * self.base_attack_damage
        )
        for unit in game_state.get("characters", []):
            if unit.alive and unit is not self and unit.owner_id != self.owner_id:
                if (unit.pos - self.pos).length() <= DRAGON_ROAR_RADIUS + getattr(unit, "radius", 0):
                    unit.take_damage(
                        roar_damage, source=self,
                        damage_type="design_physical_dragon_roar",
                        game_state=game_state,
                    )
        self.gain_mp_scaled(DRAGON_CHARGE_ROAR, "dragon_roar")

    def dragon_switch(self, game_state, breath_before):
        old_form = self.design_dragon_form
        new_form = "wood" if old_form == "thunder" else "thunder"
        self.design_dragon_switch_bonus += breath_before * DRAGON_SWITCH_DAMAGE_PER_BREATH
        self.set_dragon_breath(old_form, 0)
        self.design_dragon_form = new_form
        self.gain_mp_scaled(DRAGON_CHARGE_SWITCH, "dragon_switch")
        if breath_before >= DRAGON_BREATH_MAX:
            self.dragon_roar(game_state)
            self.design_dragon_sweep_cooldown *= DRAGON_SWEEP_COOLDOWN_RETURN

    def get_attack_interval_multiplier(self):
        multiplier = 1.0
        # 148 双相刺影【刃相】：攻速 +25%（双相共振期间同样生效）
        if self.job_name == TWINSHADE_JOB_NAME and (self.design_twin_pose == "blade" or self.design_twin_resonance_timer > 0):
            multiplier *= 1.0 / (1.0 + TWINSHADE_BLADE_HASTE)
        # 71 魔剑士【符文共鸣】：每层符文攻速 +3%
        if self.is_spellblade() and self.design_spellblade_runes > 0:
            multiplier *= max(0.55, 1.0 - self.design_spellblade_runes * SPELLBLADE_RUNE_HASTE_PER)
        # 76 练气士【澄心境】：普攻攻速 +25%
        if self.job_name == QI_CULTIVATOR_JOB_NAME and self.design_qi_chengxin_active:
            multiplier *= 1.0 / (1.0 + QI_CHENGXIN_ATTACK_SPEED_BONUS)
        if self.job_name == "Illusionist" and self.illusion_mirror_stacks > 0:
            multiplier *= max(0.84, 1.0 - self.illusion_mirror_stacks * ILLUSION_MIRROR_STACK_INTERVAL_BONUS)
        if self.job_name == "Toxicologist" and self.toxicologist_corrosion_stacks > 0:
            multiplier *= max(0.80, 1.0 - self.toxicologist_corrosion_stacks * TOXICOLOGIST_CORROSION_INTERVAL_BONUS)
        if self.job_name == "Frost Mage" and self.frost_mage_core_stacks > 0:
            multiplier *= max(0.78, 1.0 - self.frost_mage_core_stacks * FROST_MAGE_CORE_INTERVAL_BONUS)
        if self.job_name == "Pyro" and self.pyro_ember_stacks > 0:
            multiplier *= max(0.80, 1.0 - self.pyro_ember_stacks * PYRO_EMBER_INTERVAL_BONUS)
        if self.is_necromancer() and self.necromancer_bone_stacks > 0:
            multiplier *= max(0.82, 1.0 - self.necromancer_bone_stacks * 0.03)
        if self.is_paladin() and self.paladin_holy_stacks > 0:
            multiplier *= max(0.80, 1.0 - self.paladin_holy_stacks * 0.04)
        if self.is_ninja() and self.ninja_shadow_stacks > 0:
            multiplier *= max(0.72, 1.0 - self.ninja_shadow_stacks * 0.05)
        if self.is_bomber() and self.bomber_fuse_stacks > 0:
            multiplier *= max(0.86, 1.0 - self.bomber_fuse_stacks * 0.02)
        if self.is_vampire():
            multiplier *= max(0.72, 1.0 - self.get_vampire_blood_stacks() * 0.05)
        if self.swordmaster_haste_timer > 0:
            multiplier *= 0.5
        if self.bard_song_timer > 0:
            multiplier /= BARD_SONG_ATTACK_MULTIPLIER
        if self.gladiator_duel_timer > 0:
            multiplier /= GLADIATOR_SELF_ATTACK_MULTIPLIER
        if self.duel_haste_timer > 0:
            multiplier /= GLADIATOR_TARGET_ATTACK_MULTIPLIER
        if self.cold_stacks > 0:
            multiplier *= 1.0 + min(0.8, self.cold_stacks * 0.02)
        if self.design_bonus_attack_speed > 0:
            multiplier /= 1.0 + self.design_bonus_attack_speed
        # 90 收藏家【狂热收藏】：每层普攻命中 +20% 攻速，上限 +200%（10层）
        if self.job_name == COLLECTOR_JOB_NAME and self.design_collect_fervor > 0:
            collect_stacks = min(
                COLLECTOR_FERVOR_CAP, int(self.design_collect_fervor)
            )
            multiplier /= 1.0 + collect_stacks * COLLECTOR_FERVOR_PER_STACK
        # 133 赤刃血姬【血刃疾袭】：每层普攻后 +2% 攻速（上限 80 层）
        if self.job_name == CRIMSON_JOB_NAME and self.design_crimson_stacks > 0:
            multiplier /= 1.0 + min(CRIMSON_AS_STACK_MAX, self.design_crimson_stacks) * CRIMSON_AS_PER_STACK
        if self.is_windstorm_fox() and self.windstorm_qi_stacks > 0:
            multiplier /= 1.0 + self.windstorm_qi_stacks * WINDSTORM_FOX_ATTACK_SPEED_BONUS_PER_QI
        if self.job_name == "Bloodwraith" and self.bloodwraith_rage_active:
            multiplier /= BLOODWRAITH_RAGE_ATTACK_SPEED_MULTIPLIER
        # 87 霜甲巨神【极寒光环】：自身周围 80 内所有敌人攻速降低 40%
        aura_characters = getattr(self, "_design_cached_characters", None)
        if aura_characters is None:
            live_state = runtime._LIVE_GAME_STATE
            if live_state is not None:
                aura_characters = live_state.get("characters", [])
        if aura_characters:
            for other in aura_characters:
                if other is self or not getattr(other, "alive", False):
                    continue
                if other.owner_id == self.owner_id:
                    continue
                if getattr(other, "job_name", None) != FROST_GIANT_JOB_NAME:
                    continue
                if (other.pos - self.pos).length() <= FROST_GIANT_AURA_RADIUS:
                    multiplier *= 1.0 / (1.0 - FROST_GIANT_AURA_ATTACK_SPEED_SLOW)
                    break
        if self.is_dragon() and self.design_dragon_form == "thunder":
            multiplier *= 1.0 - DRAGON_THUNDER_ATTACK_SPEED_BONUS
        if self.design_banner_zone_timer > 0:
            multiplier /= 1.0 + BANNER_HASTE_BONUS
        if self.design_potion_haste_timer > 0:
            multiplier /= 1.0 + POTION_HASTE_BONUS
        if self.design_wild_brew_timer > 0:
            multiplier /= 1.0 + WILD_BREW_HASTE
        if self.faction_bonus.get("attack_speed", 0.0) > 0:
            multiplier /= 1.0 + self.faction_bonus["attack_speed"]
        # 143 不死葬仪者：第 2 次复活后攻速 +12%
        if self.job_name == RESURGENT_JOB_NAME and self.design_rites_haste > 0:
            multiplier /= 1.0 + self.design_rites_haste
        if self.attack_slow_timer > 0:
            multiplier *= 1.0 + ZASHIKI_WARDEN_AS_SLOW
        # 151 星痕突骑【越星】：每次穿过敌人获得2秒15%攻速
        if self.is_star_piercer() and self.design_star_haste_timer > 0:
            multiplier /= 1.0 + STAR_MOMENTUM_HASTE
        return max(0.05, multiplier)

    def get_basic_attack_cooldown(self):
        if self.is_campaign_boss() and self.job_name == "CampaignBoss_BloodGladiator":
            return max(0.20, self.base_attack_interval * self.get_attack_interval_multiplier() / self.boss_rage_factor())
        return self._get_basic_attack_cooldown_impl()

    def _get_basic_attack_cooldown_impl(self):
        # 机械装甲：弹幕未打完时不能进行下一次普攻
        if getattr(self, "mech_burst_remaining", 0) > 0:
            return 999.0
        # 双生剑鬼：残心期间不攻击；剑鬼相改为 1.40 秒
        if getattr(self, "job_name", None) == TWIN_SWORD_WRAITH_JOB_NAME:
            if getattr(self, "twin_reviving", False):
                return 999.0
            if int(getattr(self, "twin_form", 1)) == 2:
                return TWIN_FORM2_INTERVAL
        _cooldown = self._get_basic_attack_cooldown_core()
        # 深渊之主三相：攻速 +50%
        if int(getattr(self, "abyss_phase", 0)) == 3:
            _cooldown /= ABYSS_P3_ATTACK_HASTE
        # 【虚弱】：攻速降低 20%（间隔 ×1.25）
        if getattr(self, "design_weak_timer", 0.0) > 0:
            _cooldown *= ASSASSIN_WEAK_INTERVAL_MULT
        # 【结冰】：攻速降低（按 debuff 强度换算间隔）
        _freeze_slow = float(getattr(self, "design_freeze_debuff_slow", 0.0))
        if getattr(self, "design_freeze_debuff_timer", 0.0) > 0 and _freeze_slow > 0:
            _cooldown /= max(0.2, 1.0 - _freeze_slow)
        return _cooldown

    def _get_basic_attack_cooldown_core(self):
        # 164 罪业术士：癫狂攻速 +100%，最后癫狂 +150%
        if self.is_hex_warlock() and self.hex_frenzied():
            base = self.base_attack_interval * self.get_attack_interval_multiplier()
            if self.design_hex_last_frenzy:
                return max(0.12, base * HEX_LAST_ATTACK_MULT)
            return max(0.12, base * HEX_FRENZY_ATTACK_MULT)
        if self.is_ammo_relay() and self.design_ammo_state:
            return AMMO_ATTACK_INTERVAL
        if self.is_soul_moth() and self.design_soul_moth_form:
            return SOUL_MOTH_FORM_ACCELERATION * self.get_attack_interval_multiplier()
        return self.base_attack_interval * self.get_attack_interval_multiplier()

    def get_weapon_attack_cooldown(self, base_interval):
        cooldown = base_interval * self.get_attack_interval_multiplier()
        if self.tinkerer_overclock_timer > 0 and self.held_weapon is not None and self.held_weapon.get("overclocked"):
            cooldown *= 0.5
        return max(0.05, cooldown)

    def get_target_attack_bonus(self, target):
        # 142 审判悬剑者【加速审判】：3 秒内对被审判目标伤害 +30%
        # 实际伤害统一在 take_damage 中叠加；此处保留旧查询接口返回值。
        if (
            self.job_name == VERDICT_JOB_NAME
            and self.design_verdict_timer > 0
            and target is not None
            and self.design_verdict_target_id == getattr(target, "id", None)
        ):
            return 1.0 + VERDICT_HASTE_DAMAGE_BONUS
        if self.job_name == "Bounty Hunter" and target is not None and target.owner_id == self.bounty_target_id:
            return 1.0 + BOUNTY_TARGET_DAMAGE_BONUS
        if self.job_name == "Sniper" and target is not None:
            distance = (target.pos - self.pos).length()
            distance_bonus = min(SNIPER_DISTANCE_BONUS_CAP, max(0.0, distance / SNIPER_DISTANCE_BONUS_STEP * SNIPER_DISTANCE_BONUS_PER_STEP))
            bonus = 1.0 + distance_bonus
            if self.sniper_stationary_ready:
                bonus *= 1.0 + SNIPER_STATIONARY_BONUS
            return bonus
        if self.is_tiger() and self.design_tiger_power > 0:
            return 1.0 + TIGER_POWER_DAMAGE_PER * self.design_tiger_power
        return 1.0

    def add_true_shield(self, amount):
        if amount > 0:
            self.true_shield += amount

    def add_poison_progress(self, amount):
        if amount <= 0:
            return
        # 163 三相咒士【三相免疫】：免疫中毒
        if self.is_triad_hexer():
            return
        self.poison_stack_progress += amount
        while self.poison_stack_progress >= 1.0:
            self.poison_stack_progress -= 1.0
            self.poison_stacks += 1

    def apply_vulnerable(self, duration=PURSUIT_VULNERABLE_DURATION):
        """【脆弱】：受到伤害提升（追击阵营施加）。"""
        self.design_vulnerable_timer = max(self.design_vulnerable_timer, duration)

    def pursuit_faction_count(self, game_state):
        """统计同队存活的「追击」阵营成员数。"""
        if game_state is None:
            return 0
        return sum(
            1
            for unit in game_state.get("characters", [])
            if getattr(unit, "alive", False)
            and unit.owner_id == self.owner_id
            and getattr(unit, "faction_tag", None) == PURSUIT_FACTION
        )

    def apply_disarm(self, duration):
        if self.control_immunity_timer > 0:
            return
        self.disarm_timer = max(self.disarm_timer, duration)

    def apply_silence(self, duration):
        if self.control_immunity_timer > 0:
            return
        self.silence_timer = max(self.silence_timer, duration)
        if self.is_rampart_breaker():
            self.rampart_interrupt_charge()

    def apply_blind(self, duration):
        if self.control_immunity_timer > 0:
            return
        self.blind_timer = max(self.blind_timer, duration)

    def apply_bleed(self, stacks=1, duration=DESIGN_BLEED_DURATION):
        stacks = max(1, int(stacks))
        if self.bleed_stacks <= 0:
            self.bleed_tick_timer = 0.0
        self.bleed_stacks += stacks
        for _ in range(stacks):
            self.bleed_decay_timers.append(duration)

    def apply_hell_burn(self, stacks=1, duration=HELLBRINGER_BURN_DURATION, source=None, max_stacks=None):
        stacks = max(1, int(stacks))
        duration = max(0.0, float(duration))
        if duration <= 0:
            return
        if self.is_burn_immune():
            return
        # 163 三相咒士【三相免疫】：免疫灼烧
        if self.is_triad_hexer():
            return
        requested_cap = HELLBRINGER_BURN_MAX_STACKS if max_stacks is None else int(max_stacks)
        stack_cap = min(HELLBRINGER_BURN_MAX_STACKS, requested_cap)
        if source is not None:
            self.hell_burn_source = source
        if not self.hell_burn_timers:
            self.hell_burn_decay_timer = 0.0
        for _ in range(stacks):
            if len(self.hell_burn_timers) < stack_cap:
                self.hell_burn_timers.append(duration)
            else:
                weakest_index = min(range(len(self.hell_burn_timers)), key=self.hell_burn_timers.__getitem__)
                self.hell_burn_timers[weakest_index] = duration

    def apply_cold(self, stacks=1):
        self.cold_stacks = min(40, self.cold_stacks + max(1, int(stacks)))
        self.cold_decay_timer = 10.0

    def bloodhunter_lowest_enemy(self, game_state):
        if game_state is None:
            return None
        return select_lowest_hp_enemy(self, game_state.get("characters", []))

    def bloodhunter_target_is_lowest(self, target, game_state):
        if self.job_name != BLOODHUNTER_JOB_NAME or target is None:
            return False
        if not getattr(target, "alive", False):
            return False
        lowest = self.bloodhunter_lowest_enemy(game_state)
        return lowest is target

    def bloodhunter_apply_scent_true_damage(self, target, game_state):
        """82 猎血者：对当前全场血量最低敌人的技能/普攻追加 20% 攻击力真伤。"""
        if not self.bloodhunter_target_is_lowest(target, game_state):
            return 0.0
        scent_damage = self.get_current_basic_damage() * BLOODHUNTER_SCENT_TRUE_RATIO
        return target.take_damage(
            scent_damage,
            source=self,
            damage_type="true_design_bloodhunter_scent",
            game_state=game_state,
        )

    def spawn_hive_larvae(self, game_state, count=HIVE_LARVA_BATCH):
        """84 瘟疫母体：在自身周围召唤幼虫。"""
        if self.job_name != HIVE_MIND_JOB_NAME or game_state is None or not self.alive:
            return []
        spawned = []
        for _ in range(max(0, int(count))):
            summon = DesignSummon(
                self, "larva", self.pos + random_unit_vector() * 12,
            )
            game_state["design_summons"].append(summon)
            spawned.append(summon)
        return spawned

    def soulbinder_mark_cap(self):
        """86 缚魂者：当前印记可叠加层数上限（基础5 + 每次加印2）。"""
        if self.job_name != SOULBINDER_JOB_NAME:
            return 0
        return SOULBINDER_MARK_BASE_CAP + max(
            0, int(getattr(self, "design_soulbinder_mark_cap_bonus", 0))
        )

    def apply_soulbinder_mark(self, attacker):
        """86 缚魂者普攻留印记：每层刷新持续时间并叠加至当前上限。"""
        if attacker is None:
            return 0
        if hasattr(attacker, "soulbinder_mark_cap"):
            cap = max(1, int(attacker.soulbinder_mark_cap()))
        else:
            cap = SOULBINDER_MARK_BASE_CAP
        owner_id = attacker.owner_id
        current = int(getattr(self, "design_mark_stacks", 0))
        if (
            not getattr(self, "design_marked", False)
            or getattr(self, "design_mark_owner_id", None) != owner_id
            or current <= 0
        ):
            current = 1
        else:
            current = min(cap, current + 1)
        self.design_marked = True
        self.design_mark_owner_id = owner_id
        self.design_mark_duration = max(
            float(getattr(self, "design_mark_duration", 0.0)),
            SOULBINDER_MARK_DURATION,
        )
        self.design_mark_stacks = current
        self.design_soulbinder_mark = True
        return current

    def trigger_soulbinder_link(self, damage, damage_type, source_character, game_state):
        """86 缚魂者：带印记目标受击时，其他带印记敌人按层数分摊伤害。"""
        if (
            game_state is None
            or damage <= 0
            or not getattr(self, "design_marked", False)
            or not getattr(self, "design_soulbinder_mark", False)
            or getattr(self, "design_mark_owner_id", None) is None
            or str(damage_type).startswith("true_design_soulbinder_link")
        ):
            return
        stacks = max(1, int(getattr(self, "design_mark_stacks", 0)))
        if source_character is self:
            return
        ratio = (
            SOULBINDER_LINK_BASE_RATIO
            + SOULBINDER_LINK_PER_LAYER_RATIO * max(0, stacks - 1)
        )
        share_damage = damage * ratio
        if share_damage <= 0:
            return
        owner_id = self.design_mark_owner_id
        for other in list(game_state.get("characters", [])):
            if other is self or not getattr(other, "alive", False):
                continue
            if (
                not getattr(other, "design_marked", False)
                or not getattr(other, "design_soulbinder_mark", False)
                or getattr(other, "design_mark_owner_id", None) != owner_id
            ):
                continue
            other.take_damage(
                share_damage,
                source=source_character,
                damage_type="true_design_soulbinder_link",
                game_state=game_state,
            )
            game_state["beam_events"].append(
                BeamEvent(self.pos, other.pos, SOULBINDER_COLOR)
            )

    def collector_gain_random_weapon(self):
        """90 收藏家【狂热收藏】：普攻随机获得一把环绕武器（上限10）。"""
        if self.job_name != COLLECTOR_JOB_NAME:
            return None
        if len(self.design_collector_weapons) >= COLLECTOR_WEAPON_CAP:
            return None
        if not WEAPON_ORB_POOL:
            return None
        weapon_id = random.choice(WEAPON_ORB_POOL)
        self.design_collector_weapons.append(weapon_id)
        return weapon_id

    def collector_fire_orbiting_weapons(self, target, game_state):
        """90 收藏家：环绕武器随普攻一同攻击当前目标。"""
        if (
            self.job_name != COLLECTOR_JOB_NAME
            or not self.alive
            or game_state is None
            or target is None
            or not getattr(target, "alive", False)
            or not self.design_collector_weapons
        ):
            return 0
        direction = target.pos - self.pos
        if direction.length_squared() <= 1e-9:
            direction = pygame.Vector2(1.0, 0.0)
        direction = direction.normalize()
        orb_damage = (
            self.get_current_basic_damage()
            * COLLECTOR_ORBIT_BASIC_RATIO
            * self.get_target_attack_bonus(target)
        )
        fired = 0
        for weapon_id in list(self.design_collector_weapons):
            weapon_def = WEAPON_DEFS.get(weapon_id, {})
            color = weapon_def.get("projectile_color", COLLECTOR_COLOR)
            spawn_design_projectile(
                self,
                game_state,
                direction,
                orb_damage,
                "design_physical_collector_orb",
                color,
                speed=max(float(self.config.get("projectile_speed", 310.0)), 340.0),
                max_range=self.get_current_attack_range(),
            )
            fired += 1
        return fired

    def draw_collector_weapons(self, surface, label_font):
        """90 收藏家：环绕自身旋转的收藏武器。"""
        if self.job_name != COLLECTOR_JOB_NAME or not self.design_collector_weapons:
            return
        count = len(self.design_collector_weapons)
        orbit_radius = self.radius + 21.0
        for index, weapon_id in enumerate(self.design_collector_weapons):
            angle = self.design_collector_orbit_phase + index * (2.0 * math.pi / count)
            wx = self.pos.x + math.cos(angle) * orbit_radius
            wy = self.pos.y + math.sin(angle) * orbit_radius
            weapon_def = WEAPON_DEFS.get(weapon_id, {})
            color = weapon_def.get("projectile_color", COLLECTOR_COLOR)
            center = (round(wx), round(wy))
            pygame.draw.circle(surface, (28, 24, 20), center, 10)
            pygame.draw.circle(surface, color, center, 10, 2)
            label = str(weapon_def.get("label", "?"))
            text = label_font.render(label, True, color)
            surface.blit(text, text.get_rect(center=center))

    def acoustic_basic_wave(self, game_state=None):
        """89 音波大师【随身音响】：普攻扩散 80 音波，随机蓝/红/绿效果。"""
        if (
            self.job_name != ACOUSTIC_JOB_NAME
            or not self.alive
            or game_state is None
        ):
            return None
        roll = random.random()
        if roll < 1.0 / 3.0:
            mode = "blue"
        elif roll < 2.0 / 3.0:
            mode = "red"
        else:
            mode = "green"
        color = ACOUSTIC_BASIC_COLORS.get(mode, (232, 238, 244))
        enemies = [
            target for target in get_targetables(game_state)
            if getattr(target, "alive", False)
            and target.owner_id != self.owner_id
            and (target.pos - self.pos).length() <= ACOUSTIC_PASSIVE_RADIUS
        ]
        if mode == "blue":
            self.add_true_shield(self.max_hp * ACOUSTIC_BASIC_SHIELD_RATIO)
            wave_damage = (
                self.get_current_basic_damage()
                * ACOUSTIC_BASIC_BLUE_DAMAGE_RATIO
            )
            for enemy in enemies:
                direction = enemy.pos - self.pos
                if direction.length_squared() > 0 and hasattr(enemy, "apply_knockback"):
                    enemy.apply_knockback(direction, ACOUSTIC_BASIC_KNOCKBACK)
                enemy.take_damage(
                    wave_damage * self.get_target_attack_bonus(enemy),
                    source=self,
                    damage_type="design_spell_acoustic_basic",
                    game_state=game_state,
                )
        elif mode == "red":
            wave_damage = (
                ACOUSTIC_BASIC_RED_BASE_DAMAGE
                + self.get_current_basic_damage()
                * ACOUSTIC_BASIC_RED_ATTACK_RATIO
            )
            for enemy in enemies:
                enemy.take_damage(
                    wave_damage * self.get_target_attack_bonus(enemy),
                    source=self,
                    damage_type="design_spell_acoustic_basic",
                    game_state=game_state,
                )
        else:
            heal_amount = (
                ACOUSTIC_BASIC_GREEN_BASE_HEAL
                + self.get_current_basic_damage()
                * ACOUSTIC_BASIC_GREEN_ATTACK_RATIO
                + self.max_hp * ACOUSTIC_BASIC_GREEN_MAX_HP_RATIO
            )
            self.heal(heal_amount)
            wave_damage = heal_amount
            for enemy in enemies:
                enemy.take_damage(
                    wave_damage * self.get_target_attack_bonus(enemy),
                    source=self,
                    damage_type="design_spell_acoustic_basic",
                    game_state=game_state,
                )
        add_design_effect(
            game_state,
            DesignEffect(
                "sound_ring",
                self,
                self.pos,
                start_radius=10.0,
                max_radius=ACOUSTIC_PASSIVE_RADIUS,
                expand_speed=ACOUSTIC_BASIC_WAVE_SPEED,
                lifetime=ACOUSTIC_BASIC_WAVE_LIFETIME,
                delay=0.0,
                thickness=8.0,
                damage=0.0,
                stun=0.0,
                color=color,
                mode=mode,
                visual_only=True,
            ),
        )
        return mode

    def powder_keg_detonate(self, game_state):
        """88 火药桶【自爆开关】：引爆自身并扣血、提升最大生命值。"""
        if (
            self.job_name != POWDER_KEG_JOB_NAME
            or not self.alive
            or getattr(self, "design_powder_dying", False)
            or game_state is None
        ):
            return 0.0
        pre_max_hp = float(self.max_hp)
        blast_damage = (
            POWDER_KEG_ACTIVE_BASE_DAMAGE
            + pre_max_hp * POWDER_KEG_ACTIVE_MAX_HP_RATIO
        )
        apply_aoe_damage(
            self.pos, POWDER_KEG_ACTIVE_RADIUS, blast_damage,
            self.owner_id, game_state, source=self,
            damage_type="design_physical_powder",
        )
        self.hp = max(0.0, self.hp * (1.0 - POWDER_KEG_ACTIVE_HP_COST_RATIO))
        self.max_hp = pre_max_hp * (1.0 + POWDER_KEG_ACTIVE_MAX_HP_BONUS)
        self.hp = min(self.hp, self.max_hp)
        spawn_attack_impact(
            game_state, self.pos, POWDER_KEG_COLOR,
            radius=70, thickness=5, burst_count=26,
        )
        try:
            game_state["shake_timer"] = max(game_state.get("shake_timer", 0.0), 0.28)
            game_state["shake_magnitude"] = max(game_state.get("shake_magnitude", 0.0), 6.0)
        except (KeyError, TypeError):
            pass
        return blast_damage

    def powder_keg_death_explode(self, game_state):
        """88 火药桶：死亡倒计时结束后的 150 范围爆炸。"""
        if game_state is not None:
            explosion_damage = (
                POWDER_KEG_DEATH_BASE_DAMAGE
                + float(self.max_hp) * POWDER_KEG_DEATH_MAX_HP_RATIO
            )
            apply_aoe_damage(
                self.pos, POWDER_KEG_DEATH_RADIUS, explosion_damage,
                self.owner_id, game_state, source=self,
                damage_type="design_physical_powder_death",
            )
            spawn_attack_impact(
                game_state, self.pos, POWDER_KEG_COLOR,
                radius=92, thickness=6, burst_count=30,
            )
            try:
                game_state["shake_timer"] = max(game_state.get("shake_timer", 0.0), 0.36)
                game_state["shake_magnitude"] = max(game_state.get("shake_magnitude", 0.0), 7.0)
            except (KeyError, TypeError):
                pass
        self.design_powder_dying = False
        self.design_powder_death_timer = 0.0
        self.hp = 0.0
        self.alive = False

    def enter_powder_keg_death_state(self, game_state=None):
        """88 火药桶：受到致命伤后进入 10 秒可移动的延迟自爆状态。"""
        if (
            self.job_name != POWDER_KEG_JOB_NAME
            or getattr(self, "design_powder_dying", False)
        ):
            return False
        self.design_powder_dying = True
        self.design_powder_death_timer = POWDER_KEG_DEATH_TIMER
        self.hp = 0.0
        self.alive = True
        self.vel = pygame.Vector2(0.0, 0.0)
        for attr in (
            "stun_timer", "sleep_timer", "freeze_timer", "root_timer",
            "control_timer", "charm_timer", "design_fear_timer",
            "design_confuse_timer", "design_taunt_timer",
        ):
            if hasattr(self, attr):
                setattr(self, attr, 0.0)
        for attr in ("control_owner_id", "charm_owner_id", "design_taunt_owner_id", "design_taunt_target_id"):
            if hasattr(self, attr):
                setattr(self, attr, None)
        if game_state is not None:
            spawn_damage_text(
                game_state, self, 0.0, text="自爆倒计时",
                color=POWDER_KEG_COLOR,
            )
            spawn_attack_impact(
                game_state, self.pos, POWDER_KEG_COLOR,
                radius=24, thickness=3, burst_count=12,
            )
        return True

    def apply_equilibrium_mark(self, duration=EQUILIBRIUM_MARK_DURATION, stacks=1):
        """施加均衡印记：最多2层；刷新/延长持续时间。"""
        if self.equilibrium_mark_timer <= 0:
            self.equilibrium_mark_stacks = 0
        current = max(0, int(getattr(self, "equilibrium_mark_stacks", 0)))
        self.equilibrium_mark_stacks = min(
            EQUILIBRIUM_MARK_MAX_STACKS,
            current + max(0, int(stacks)),
        )
        if self.equilibrium_mark_stacks > 0:
            self.equilibrium_mark_timer = max(
                self.equilibrium_mark_timer,
                float(duration),
            )

    def trigger_equilibrium_reaper(self, game_state, exclude_target=None):
        """97 均衡判官【杀生业报】：击杀后对自身周围80内敌人造成120%基础攻击力物理伤害。"""
        if (
            game_state is None
            or not self.alive
            or not self.is_equilibrium_arbiter()
        ):
            return
        depth = int(getattr(self, "_equilibrium_reaper_depth", 0))
        if depth >= 20:
            return
        self._equilibrium_reaper_depth = depth + 1
        try:
            damage = float(
                math.floor(
                    self.base_attack_damage * EQUILIBRIUM_REAPER_RATIO
                )
            )
            targets = list(get_targetables(game_state))
            for target in targets:
                if target is exclude_target:
                    continue
                if not getattr(target, "alive", False):
                    continue
                if getattr(target, "owner_id", None) == self.owner_id:
                    continue
                target_pos = getattr(target, "pos", None)
                if target_pos is None:
                    continue
                if (target_pos - self.pos).length() > EQUILIBRIUM_REAPER_RADIUS:
                    continue
                target.take_damage(
                    damage,
                    source=self,
                    damage_type="design_physical_equilibrium_reaper",
                    game_state=game_state,
                )
        finally:
            self._equilibrium_reaper_depth = depth

    def apply_sleep(self, duration):
        if self.control_immunity_timer > 0:
            return
        self.sleep_timer = max(self.sleep_timer, duration)
        self.apply_stun(duration)

    def _apply_freeze_impl(self, duration):
        if self.control_immunity_timer > 0:
            return
        self.freeze_timer = max(self.freeze_timer, duration)
        stun_before = self.stun_timer
        self.apply_stun(duration)
        # 真正进入冰冻（未被控制免疫挡掉）才广播给雪球术士
        if self.stun_timer > stun_before + 1e-6:
            notify_snow_freeze(self)
            notify_frost_burst(self)

    def apply_doom(self, duration):
        if self.control_immunity_timer > 0:
            return
        self.doom_timer = max(self.doom_timer, duration)

    def apply_control(self, owner_id, duration):
        if self.control_immunity_timer > 0:
            return
        self.control_owner_id = owner_id
        self.control_timer = max(self.control_timer, duration)

    def apply_charm(self, owner_id, duration):
        if self.control_immunity_timer > 0:
            return
        self.charm_owner_id = owner_id
        self.charm_timer = max(self.charm_timer, duration)

    def clear_negative_states(self):
        self.slow_timer = 0.0
        self.slow_factor = 0.0
        self.stun_timer = 0.0
        self.freeze_timer = 0.0
        self.root_timer = 0.0
        self.doom_timer = 0.0
        self.charm_timer = 0.0
        self.charm_owner_id = None
        self.disarm_timer = 0.0
        self.silence_timer = 0.0
        self.blind_timer = 0.0
        self.sleep_timer = 0.0
        self.bleed_stacks = 0
        self.bleed_decay_timers.clear()
        self.bleed_tick_timer = 0.0
        self.cold_stacks = 0
        self.cold_decay_timer = 0.0
        self.equilibrium_mark_timer = 0.0
        self.equilibrium_mark_stacks = 0
        self.equilibrium_absolute_timer = 0.0
        self.hell_burn_timers.clear()
        self.hell_burn_source = None
        self.hell_burn_decay_timer = 0.0
        self.design_poison_erosion = 0
        self.poison_stacks = 0
        self.poison_stack_progress = 0.0
        self.poison_decay_accumulator = 0.0
        self.mage_burn_timer = 0.0
        self.knight_backlash_timer = 0.0
        self.knight_backlash_tick_accumulator = 0.0
        self.hex_curse_timer = 0.0
        self.design_fear_timer = 0.0
        self.design_fear_source_id = None
        self.design_fear_source_pos = None
        self.design_fear_speed_mult = 1.0
        self.design_dread = 0
        self.design_dread_timer = 0.0

    def clear_control_states(self):
        self.slow_timer = 0.0
        self.slow_factor = 0.0
        self.stun_timer = 0.0
        self.freeze_timer = 0.0
        self.root_timer = 0.0
        self.charm_timer = 0.0
        self.charm_owner_id = None
        self.disarm_timer = 0.0
        self.silence_timer = 0.0
        self.blind_timer = 0.0
        self.sleep_timer = 0.0
        self.control_timer = 0.0
        self.control_owner_id = None

    def apply_knockback(self, direction, distance):
        if direction.length_squared() == 0 or distance <= 0:
            return
        push = direction.normalize() * distance
        self.pos += push
        self.pos.x = clamp(self.pos.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
        self.pos.y = clamp(self.pos.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
        self.vel += push * 1.2
        self.update_rect()

    def apply_knockup(self, direction, distance, duration):
        """击飞：沿方向抛起并短暂失控（击退 + 眩晕的组合硬控）。"""
        self.apply_knockback(direction, distance)
        self.apply_stun(duration)

    def update_soul_fire(self, dt, game_state):
        """座敷童子：鬼火资源与两个自动冷却技能（宅内厄除/福运昌隆）每帧结算。"""
        if self.job_name != ZASHIKI_JOB_NAME:
            return
        # 特质：生命回复随已损失生命成长（叠加在基础 hp_regen 之上）
        self.soul_fire_spin_angle += 1.5 * dt  # 鬼火独立缓慢公转
        regen = SOUL_FIRE_REGEN_BASE + SOUL_FIRE_REGEN_LOST_RATIO * max(0.0, self.max_hp - self.hp)
        self.heal(regen * dt)
        # 特质：鬼火每 5.5 秒消退 1 颗并回血
        if self.soul_fire > 0:
            self.soul_fire_decay_tick += dt
            while self.soul_fire_decay_tick >= SOUL_FIRE_DECAY_INTERVAL and self.soul_fire > 0:
                self.soul_fire_decay_tick -= SOUL_FIRE_DECAY_INTERVAL
                self.soul_fire -= 1
                self.heal(
                    SOUL_FIRE_DECAY_HEAL_BASE
                    + SOUL_FIRE_DECAY_HEAL_ATTACK_RATIO
                    * self.base_attack_damage
                )
        else:
            self.soul_fire_decay_tick = 0.0
        # 宅内厄除（冷却 10 秒，消耗 3% 当前生命，0.5 秒延迟后 AoE）
        if self.soul_fire_warden_cd > 0:
            self.soul_fire_warden_cd = max(0.0, self.soul_fire_warden_cd - dt)
        if self.soul_fire_warden_delay > 0:
            self.soul_fire_warden_delay = max(0.0, self.soul_fire_warden_delay - dt)
            if self.soul_fire_warden_delay == 0.0:
                self.release_soul_fire_warden(game_state)
        elif self.soul_fire_warden_cd <= 0.0 and get_targetables(game_state):
            self.soul_fire_warden_cd = ZASHIKI_WARDEN_CD
            self.soul_fire_warden_delay = ZASHIKI_WARDEN_DELAY
            self.take_damage(self.hp * 0.03, source=self, damage_type="true_zashiki_cost", game_state=game_state)
        # 福运昌隆（冷却 20 秒，消耗 4% 当前生命，福守 4 秒）
        if self.soul_fire_luck_cd > 0:
            self.soul_fire_luck_cd = max(0.0, self.soul_fire_luck_cd - dt)
        if self.soul_fire_luck_timer > 0:
            self.soul_fire_luck_timer = max(0.0, self.soul_fire_luck_timer - dt)
            self.soul_fire_luck_fire_tick += dt
            while self.soul_fire_luck_fire_tick >= ZASHIKI_LUCK_FIRE_INTERVAL:
                self.soul_fire_luck_fire_tick -= ZASHIKI_LUCK_FIRE_INTERVAL
                self.soul_fire = min(SOUL_FIRE_MAX, self.soul_fire + 1)
            self.soul_fire_luck_consume_tick += dt
            while self.soul_fire_luck_consume_tick >= ZASHIKI_LUCK_CONSUME_INTERVAL:
                self.soul_fire_luck_consume_tick -= ZASHIKI_LUCK_CONSUME_INTERVAL
                if self.soul_fire > 0:
                    self.soul_fire -= 1
                    self.soul_fire_shield += (
                        ZASHIKI_LUCK_SHIELD_BASE
                        + ZASHIKI_LUCK_SHIELD_ATTACK
                        * self.base_attack_damage
                        + ZASHIKI_LUCK_SHIELD_LOST * max(0.0, self.max_hp - self.hp)
                    )
            if self.soul_fire_luck_timer == 0.0:
                if self.soul_fire_shield > 0:
                    self.max_hp += self.soul_fire_shield * ZASHIKI_LUCK_SHIELD_CONVERT
                    self.soul_fire_shield = 0.0
        elif self.soul_fire_luck_cd <= 0.0:
            self.soul_fire_luck_cd = ZASHIKI_LUCK_CD
            self.soul_fire_luck_timer = ZASHIKI_LUCK_DURATION
            self.soul_fire_luck_fire_tick = 0.0
            self.soul_fire_luck_consume_tick = 0.0
            self.soul_fire = min(SOUL_FIRE_MAX, self.soul_fire + 1)
            self.take_damage(self.hp * 0.04, source=self, damage_type="true_zashiki_cost", game_state=game_state)
            spawn_attack_impact(game_state, self.pos, ZASHIKI_COLOR, radius=36, thickness=3, lifetime=0.28, burst_count=14)

    def release_soul_fire_warden(self, game_state):
        """宅内厄除：半径 50 范围法术伤害，命中角色 +1 鬼火并回血，满 6 颗鬼火时减速+降攻速。"""
        max_fire = self.soul_fire >= SOUL_FIRE_MAX
        for enemy in get_targetables(game_state):
            if enemy.alive and enemy.owner_id != self.owner_id and (enemy.pos - self.pos).length() <= ZASHIKI_WARDEN_RADIUS + getattr(enemy, "radius", 0):
                lost = max(0.0, self.max_hp - self.hp)
                warden_damage = (
                    ZASHIKI_WARDEN_DAMAGE_BASE
                    + ZASHIKI_WARDEN_LOST_RATIO * lost
                )
                if self.soul_fire_luck_timer > 0:
                    warden_damage *= (
                        1.0 + ZASHIKI_LUCK_DAMAGE_BONUS
                    )
                dealt = enemy.take_damage(
                    warden_damage,
                    source=self,
                    damage_type="design_spell_zashiki_warden",
                    game_state=game_state,
                )
                if isinstance(enemy, Character) and dealt > 0:
                    if max_fire:
                        enemy.apply_slow(ZASHIKI_WARDEN_SLOW, ZASHIKI_WARDEN_SLOW_DURATION)
                        enemy.attack_slow_timer = max(enemy.attack_slow_timer, ZASHIKI_WARDEN_AS_SLOW_DURATION)
                    self.soul_fire = min(SOUL_FIRE_MAX, self.soul_fire + 1)
                    cap = (
                        ZASHIKI_WARDEN_LIFESTEAL_CAP_BASE
                        + ZASHIKI_WARDEN_LIFESTEAL_CAP_ATTACK
                        * self.base_attack_damage
                    )
                    self.heal(min(cap, dealt * ZASHIKI_WARDEN_LIFESTEAL))
        spawn_attack_impact(game_state, self.pos, ZASHIKI_COLOR, radius=ZASHIKI_WARDEN_RADIUS, thickness=2, burst_count=12)

    def update_envy_cast(self, dt, game_state):
        """嫉妒司教：反击冷却递减 + 主动蓄力计时与释放。"""
        if self.job_name != ENVY_JOB_NAME:
            return
        if self.envy_counter_cd > 0:
            self.envy_counter_cd = max(0.0, self.envy_counter_cd - dt)
        if self.envy_charge_timer > 0:
            self.envy_charge_timer = max(0.0, self.envy_charge_timer - dt)
            if self.envy_charge_timer == 0.0:
                cast_type = self.envy_cast_type
                self.envy_cast_type = None
                if cast_type == "flash":
                    self.release_envy_flash(game_state)
                elif cast_type == "liquidation":
                    self.release_envy_liquidation(game_state)

    def release_envy_flash(self, game_state):
        """尝尝这个：蓄力完成，面前 30° 半径 100 范围造成 5×攻击力伤害。"""
        direction = self.envy_cast_dir
        if direction.length_squared() == 0:
            direction = random_unit_vector()
        targets = collect_targets_in_cone(self.pos, direction, ENVY_FLASH_RADIUS, ENVY_FLASH_HALF_ANGLE, self.owner_id, game_state)
        damage = (
            ENVY_FLASH_DAMAGE_MULT * self.base_attack_damage
        )
        for target in targets:
            if target.alive:
                target.take_damage(damage, source=self, damage_type="design_physical_envy_flash", game_state=game_state)
        spawn_attack_impact(game_state, self.pos, ENVY_COLOR, radius=ENVY_FLASH_RADIUS, thickness=3, burst_count=16)

    def release_envy_liquidation(self, game_state):
        """清算：撞向记录本最多敌人，命中 6×(攻击力+记录本) + 半径60 AoE，之后自损 40% 最大生命（最低留1血）。"""
        target = None
        best = -1
        for enemy in get_targetables(game_state):
            if enemy.alive and enemy.owner_id != self.owner_id:
                nb = int(getattr(enemy, "envy_notebook", 0))
                if nb > best:
                    best = nb
                    target = enemy
        if target is not None:
            dash_dir = target.pos - self.pos
            if dash_dir.length_squared() > 0:
                dash_dir = dash_dir.normalize()
                self.pos = target.pos - dash_dir * (target.radius + self.radius + 4)
                self.pos.x = clamp(self.pos.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
                self.pos.y = clamp(self.pos.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
                self.update_rect()
            hit_damage = (
                ENVY_LIQUIDATION_DAMAGE_MULT
                * (self.base_attack_damage + max(0, best))
            )
            target.take_damage(hit_damage, source=self, damage_type="design_physical_envy_liquidation", game_state=game_state)
            aoe_damage = (
                ENVY_LIQUIDATION_AOE_ATTACK_RATIO
                * self.base_attack_damage
            )
            for enemy in get_targetables(game_state):
                if enemy.alive and enemy.owner_id != self.owner_id and (enemy.pos - target.pos).length() <= ENVY_LIQUIDATION_AOE_RADIUS + getattr(enemy, "radius", 0):
                    enemy.take_damage(aoe_damage, source=self, damage_type="design_physical_envy_liquidation_aoe", game_state=game_state)
        self_loss = min(
            self.max_hp * ENVY_LIQUIDATION_SELF_LOSS,
            max(0.0, self.hp - 1.0),
        )
        self.hp -= self_loss
        self.anger = 0
        spawn_attack_impact(game_state, self.pos, ENVY_COLOR, radius=ENVY_LIQUIDATION_AOE_RADIUS, thickness=4, burst_count=24)

    def update_loyal_guard(self, dt, game_state):
        """忠印卫士：纹身层数 / 报复对象刷新 / 保护触发 / 反击冷却。"""
        if self.job_name != LOYAL_JOB_NAME:
            return
        if self.loyal_revenge_cd > 0:
            self.loyal_revenge_cd = max(0.0, self.loyal_revenge_cd - dt)
        if game_state is None:
            return
        allies_all = [c for c in game_state["characters"] if c.alive and c.owner_id == self.owner_id]
        if not allies_all:
            return
        # 纹身：友方嫉妒单位受击计数合计，每 3 次叠 1 层（上限 5 层）
        envy_allies = [c for c in allies_all if getattr(c, "faction_tag", None) == "嫉妒"]
        self.loyal_tattoo_stacks = min(
            LOYAL_TATTOO_MAX,
            sum(getattr(c, "envy_tattoo_hits", 0) for c in envy_allies) // LOYAL_TATTOO_HITS_PER_STACK,
        )
        # 报复对象：每秒刷新，标记对友方造成最多伤害的敌人
        self.loyal_ledger_timer += dt
        if self.loyal_ledger_timer >= LOYAL_REVENGE_REFRESH:
            self.loyal_ledger_timer -= LOYAL_REVENGE_REFRESH
            enemies = [c for c in game_state["characters"] if c.alive and c.owner_id != self.owner_id]
            if enemies:
                worst = max(enemies, key=lambda e: max(0.0, float(getattr(e, "envy_harm", 0.0))))
                self.loyal_revenge_target_id = worst.id
        # 保护：除体力上限最低友方外的友方，累计受击每 8 次 →
        # 给最低者伤害 +30% 持续 4.2 秒
        lowest = min(allies_all, key=lambda c: c.max_hp)
        others_hits = sum(
            getattr(c, "envy_tattoo_hits", 0)
            for c in allies_all
            if c is not lowest
        )
        triggered_now = others_hits // LOYAL_PROTECT_HITS
        if triggered_now > self.loyal_protect_counter:
            self.loyal_protect_counter = triggered_now
            lowest.envy_blessing_timer = LOYAL_PROTECT_DURATION

    def update_grudge_blade(self, dt, game_state):
        """怨仇刃卫：复仇对象/反击计时器递减 + 开场给体力比例最低友方常驻 -10% 减伤。"""
        if self.job_name != GRUDGE_JOB_NAME:
            return
        if self.grudge_self_timer > 0:
            self.grudge_self_timer = max(0.0, self.grudge_self_timer - dt)
            if self.grudge_self_timer <= 0.0:
                self.grudge_self_applies = 0
        if self.grudge_ally_timer > 0:
            self.grudge_ally_timer = max(0.0, self.grudge_ally_timer - dt)
        if self.grudge_spree_cd > 0:
            self.grudge_spree_cd = max(0.0, self.grudge_spree_cd - dt)
        if not self.grudge_fortress_done and game_state is not None:
            self.grudge_fortress_done = True
            allies = [c for c in game_state["characters"] if c.alive and c.owner_id == self.owner_id]
            if allies:
                lowest = min(allies, key=lambda c: (c.hp / max(1.0, c.max_hp), c.max_hp))
                lowest.envy_fortress = True

    def gain_prelate_resentment(
        self, amount, game_state, include_target_bonus=True,
    ):
        """获得嫉妒-仇怨（上限20），按目标报复对象追加，并推进技能充能。"""
        if self.job_name != PRELATE_JOB_NAME or amount <= 0:
            return
        bonus = 0
        if include_target_bonus and game_state is not None:
            target = select_nearest_enemy(
                self, game_state.get("characters", [])
            )
            if (
                target is not None
                and int(
                    getattr(target, "prelate_report_stacks", 0)
                ) > 0
            ):
                bonus = 1
        before = self.prelate_resentment
        self.prelate_resentment = min(
            PRELATE_RESENTMENT_MAX,
            before + amount + bonus,
        )
        gained = self.prelate_resentment - before
        if gained <= 0:
            return
        self.prelate_charge_progress += gained
        while (
            self.prelate_charge_progress >= PRELATE_CHARGE_PER
            and self.prelate_charge < PRELATE_CHARGE_MAX
        ):
            self.prelate_charge_progress -= PRELATE_CHARGE_PER
            self.prelate_charge += 1

    def gain_prelate_elder_from_resentment(self):
        """每消耗10层嫉妒-仇怨 → 1层长姊纹身（上限3层）。"""
        gained = self.prelate_resentment // PRELATE_ELDER_PER
        self.prelate_elder_mark = min(
            PRELATE_ELDER_MAX,
            self.prelate_elder_mark + gained,
        )

    def consume_prelate_resentment_for_skill(self):
        self.gain_prelate_elder_from_resentment()
        self.prelate_resentment = 0
        self.prelate_charge_progress = 0

    def prelate_effective_attack(self):
        attack = self.base_attack_damage
        if self.prelate_leavatin:
            attack += PRELATE_LEAVATIN_ATTACK_BONUS
        return attack

    def apply_prelate_report(self, target, stacks=1):
        if not isinstance(target, Character) or not target.alive:
            return
        target.prelate_report_stacks = min(
            PRELATE_REPORT_MAX,
            int(getattr(target, "prelate_report_stacks", 0))
            + max(0, stacks),
        )
        if target.prelate_report_stacks > 0:
            target.prelate_report_timer = PRELATE_REPORT_DURATION

    def convert_prelate_report_after_counter(self, target):
        if not isinstance(target, Character):
            return 0
        stacks = min(
            PRELATE_REPORT_MAX,
            int(getattr(target, "prelate_report_stacks", 0)),
        )
        if stacks <= 0:
            return 0
        target.prelate_report_stacks = 0
        target.prelate_report_timer = 0.0
        target.prelate_record_stacks = min(
            PRELATE_RECORD_MAX,
            int(getattr(target, "prelate_record_stacks", 0))
            + stacks,
        )
        target.prelate_record_timer = PRELATE_RECORD_DURATION
        target.envy_notebook = target.prelate_record_stacks
        self.prelate_memory_stacks = min(
            PRELATE_MEMORY_MAX,
            int(getattr(self, "prelate_memory_stacks", 0))
            + stacks,
        )
        self.prelate_memory_timer = PRELATE_MEMORY_DURATION
        self.grudge_memories = self.prelate_memory_stacks
        return stacks

    def apply_burn(self, stacks):
        if self.is_burn_immune():
            return
        self.burn_stacks += max(0, stacks)

    def unwrap_packaging(
        self, game_state, consume_elder=False, seal_driven=False,
    ):
        """拆开包装吧：攻击最近敌人 3×(2×攻击力) + 3流血 + 封印解除+1。"""
        target = select_nearest_enemy(self, game_state["characters"])
        if target is not None:
            damage = (
                PRELATE_UNWRAP_HITS
                * PRELATE_UNWRAP_ATTACK_RATIO
                * self.prelate_effective_attack()
            )
            target.take_damage(
                damage, source=self,
                damage_type="design_physical_prelate_unwrap",
                game_state=game_state,
            )
            if isinstance(target, Character):
                target.apply_bleed(PRELATE_UNWRAP_BLEED)
        if consume_elder and self.prelate_elder_mark > 0:
            self.prelate_elder_mark -= 1
        if seal_driven and self.prelate_seals > 0:
            self.prelate_seals -= 1
        if not self.prelate_leavatin:
            self.prelate_seal_broken += 1
            if self.prelate_seal_broken >= 3:
                self.prelate_seal_broken = 0
                self.prelate_leavatin = True
        spawn_attack_impact(game_state, self.pos, PRELATE_COLOR, radius=18, thickness=3, burst_count=12)

    def maybe_prelate_unseal(self, game_state):
        """低血量解封：主动/反击结束后触发，8秒冷却，消耗1层封印之剑。"""
        if (
            self.job_name != PRELATE_JOB_NAME
            or game_state is None
            or self.prelate_leavatin
            or self.prelate_seals <= 0
            or self.prelate_unseal_cd > 0.0
            or self.hp >= self.max_hp * PRELATE_HP_THRESHOLD
        ):
            return False
        self.prelate_unseal_cd = PRELATE_UNSEAL_CD
        self.unwrap_packaging(
            game_state, consume_elder=False, seal_driven=True,
        )
        return True

    def release_prelate_execution_final(self, game_state):
        """即刻处刑第五下（蓄力后）：80伤害 + 半径30 AoE 50 + 击退30。"""
        target = None
        if self.prelate_exe_target_id is not None:
            for c in game_state["characters"]:
                if c.id == self.prelate_exe_target_id:
                    target = c
                    break
        if target is None or not getattr(target, "alive", False):
            target = select_nearest_enemy(self, game_state["characters"])
        bonus = max(1.0, float(getattr(self, "prelate_exe_bonus", 1.0)))
        if target is not None:
            target.take_damage(
                PRELATE_EXE_FIFTH_DAMAGE * bonus,
                source=self,
                damage_type="design_physical_prelate_exe_final",
                game_state=game_state,
            )
            for enemy in get_targetables(game_state):
                if enemy.alive and enemy.owner_id != self.owner_id and (enemy.pos - target.pos).length() <= PRELATE_EXE_AOE_RADIUS + getattr(enemy, "radius", 0):
                    enemy.take_damage(
                        PRELATE_EXE_AOE_DAMAGE * bonus,
                        source=self,
                        damage_type="design_physical_prelate_exe_aoe",
                        game_state=game_state,
                    )
                    if isinstance(enemy, Character):
                        knock = enemy.pos - target.pos
                        if knock.length_squared() > 0:
                            enemy.apply_knockback(knock.normalize(), PRELATE_EXE_KNOCKBACK)
            spawn_attack_impact(game_state, target.pos, PRELATE_COLOR, radius=PRELATE_EXE_AOE_RADIUS, thickness=4, burst_count=24)
        self.consume_prelate_resentment_for_skill()
        self.prelate_exe_bonus = 1.0
        self.maybe_prelate_unseal(game_state)

    def update_prelate(self, dt, game_state):
        """嫉妒主教：光环 / 定时报复标记与仇怨 / 封印解封 / 即刻处刑蓄力。"""
        if self.job_name != PRELATE_JOB_NAME:
            return
        if self.prelate_leavatin:
            self.prelate_leavatin_pulse += dt
        if self.prelate_counter_cd > 0:
            self.prelate_counter_cd = max(0.0, self.prelate_counter_cd - dt)
        if self.prelate_grudge_timer > 0:
            self.prelate_grudge_timer = max(0.0, self.prelate_grudge_timer - dt)
        if self.prelate_self_hit_timer > 0:
            self.prelate_self_hit_timer = max(0.0, self.prelate_self_hit_timer - dt)
            if self.prelate_self_hit_timer == 0.0:
                self.prelate_self_hit_count = 0
        if self.prelate_ally_hit_timer > 0:
            self.prelate_ally_hit_timer = max(0.0, self.prelate_ally_hit_timer - dt)
        if self.prelate_unseal_cd > 0:
            self.prelate_unseal_cd = max(0.0, self.prelate_unseal_cd - dt)
        if self.prelate_counter_shield_timer > 0:
            self.prelate_counter_shield_timer = max(
                0.0, self.prelate_counter_shield_timer - dt
            )
            if self.prelate_counter_shield_timer <= 0.0:
                removed = min(
                    max(0.0, self.true_shield),
                    self.prelate_counter_shield_amount,
                )
                self.true_shield = max(0.0, self.true_shield - removed)
                self.prelate_counter_shield_amount = 0.0
        for ally_id in list(self.prelate_ally_hit_timers.keys()):
            remaining = max(
                0.0, self.prelate_ally_hit_timers[ally_id] - dt
            )
            if remaining <= 0.0:
                self.prelate_ally_hit_timers.pop(ally_id, None)
            else:
                self.prelate_ally_hit_timers[ally_id] = remaining
        if game_state is None:
            return
        if not self.prelate_fort_done:
            self.prelate_fort_done = True
            for c in game_state["characters"]:
                if c.alive and c.owner_id == self.owner_id and getattr(c, "faction_tag", None) == "嫉妒":
                    c.prelate_bless = True
        # 孤狼觉醒：友方其他嫉妒角色「全部阵亡」→ 立刻莱瓦汀 + 30%物理吸血 + 30%受伤减免
        # 注意：必须先真的拥有过嫉妒队友，否则（队伍里本就没有嫉妒角色）不算「全部阵亡」，
        # 否则 3v3 随机配队下会开局白送莱瓦汀 + 30% 吸血 + 30% 减伤（旧实现即如此）
        if not self.prelate_lone_buff:
            ally_envy = [c for c in game_state["characters"] if c.alive and c.owner_id == self.owner_id and c is not self and getattr(c, "faction_tag", None) == "嫉妒"]
            if ally_envy:
                self.prelate_had_envy_ally = True
            elif self.prelate_had_envy_ally:
                self.prelate_lone_buff = True
                self.prelate_leavatin = True
        self.prelate_ten_sec_timer += dt
        while self.prelate_ten_sec_timer >= PRELATE_REVENGE_REFRESH:
            self.prelate_ten_sec_timer -= PRELATE_REVENGE_REFRESH
            enemies = [c for c in game_state["characters"] if c.alive and c.owner_id != self.owner_id]
            if enemies:
                has_skill_harm = any(
                    float(getattr(e, "prelate_skill_harm", 0.0)) > 0.0
                    for e in enemies
                )
                if has_skill_harm:
                    worst = max(
                        enemies,
                        key=lambda e: float(
                            getattr(e, "prelate_skill_harm", 0.0)
                        ),
                    )
                else:
                    worst = max(
                        enemies,
                        key=lambda e: max(
                            0.0,
                            float(getattr(e, "envy_harm", 0.0)),
                        ),
                    )
                self.prelate_revenge_target_id = worst.id
                self.apply_prelate_report(worst, 1)
                total_report = 0
                for e in enemies:
                    total_report += int(
                        getattr(e, "prelate_report_stacks", 0)
                    )
                self.gain_prelate_resentment(
                    min(10, total_report),
                    game_state,
                    include_target_bonus=False,
                )
        if (
            self.prelate_elder_mark > 0
            and self.prelate_exe_charge <= 0.0
        ):
            target = select_nearest_enemy(
                self, game_state["characters"]
            )
            if target is not None:
                self.unwrap_packaging(
                    game_state, consume_elder=True
                )
        if self.prelate_exe_charge > 0:
            self.control_immunity_timer = max(
                self.control_immunity_timer,
                self.prelate_exe_charge,
            )
            target = None
            if self.prelate_exe_target_id is not None:
                for c in game_state["characters"]:
                    if c.id == self.prelate_exe_target_id:
                        target = c
                        break
            if target is not None and getattr(target, "alive", False):
                target.stun_timer = max(
                    target.stun_timer, PRELATE_EXE_STUN
                )
            self.prelate_exe_charge = max(0.0, self.prelate_exe_charge - dt)
            if self.prelate_exe_charge == 0.0:
                self.release_prelate_execution_final(game_state)

    def charge_energy_value(self):
        return max(
            float(getattr(self, "charge_energy", 0.0)),
            float(getattr(self, "design_charge_energy", 0.0)),
        )

    def add_charge_energy(self, amount):
        if self.job_name != CHARGE_MASTER_JOB_NAME or amount <= 0:
            return
        value = min(
            CHARGE_ENERGY_MAX,
            self.charge_energy_value() + amount,
        )
        self.charge_energy = value
        self.design_charge_energy = value

    def clear_charge_energy(self):
        self.charge_energy = 0.0
        self.design_charge_energy = 0.0

    def flush_charge_overflow(self, game_state):
        pool = float(
            getattr(self, "design_charge_overflow_pool", 0.0)
        )
        if pool <= 1e-9 or game_state is None:
            return
        self.design_charge_overflow_pool = 0.0
        allies = [
            unit
            for unit in game_state.get("characters", [])
            if unit is not self
            and getattr(unit, "alive", False)
            and unit.owner_id == self.owner_id
            and unit.mp < unit.max_mp - 1e-6
        ]
        if not allies:
            return
        lowest_ratio = min(
            unit.mp / max(1.0, unit.max_mp) for unit in allies
        )
        tied = [
            unit
            for unit in allies
            if unit.mp / max(1.0, unit.max_mp)
            <= lowest_ratio + 1e-6
        ]
        receiver = random.choice(tied)
        receiver.gain_mp(pool, "charge_overflow")

    def update_chargemaster(self, dt, game_state):
        """充能师：每8秒触发5秒过载；每0.5秒结算电容回流。"""
        if self.job_name != CHARGE_MASTER_JOB_NAME:
            return
        if game_state is None:
            return
        self.design_charge_return_tick += dt
        while (
            self.design_charge_return_tick
            >= CHARGE_OVERFLOW_CHECK_INTERVAL
        ):
            self.design_charge_return_tick -= (
                CHARGE_OVERFLOW_CHECK_INTERVAL
            )
            self.flush_charge_overflow(game_state)
        self.design_overload_tick -= dt
        if self.design_overload_tick <= 0:
            self.design_overload_tick += CHARGE_OVERLOAD_INTERVAL
            allies = [ally for ally in game_state.get("characters", []) if ally.alive and ally.owner_id == self.owner_id]
            # 激活瞬间先给一次 MP 注入（此时还没挂上过载，避免被 +80% 效率放大）
            for ally in allies:
                ally.gain_mp_scaled(CHARGE_OVERLOAD_BURST_MP, "charge_overload_burst")
            for ally in allies:
                ally.design_overload_timer = max(getattr(ally, "design_overload_timer", 0.0), CHARGE_OVERLOAD_DURATION)

    def update_hammerman(self, dt, game_state):
        """钉锤工：钉子施加/漆黑加护计时/保存转换/保存神域。”
        纯自身与队友增益由本方法结算；对敌方减速与遮断引爆加成在 world.apply_interrupt_ticks 里按保存神域判定。
        """
        if self.job_name != HAMMERMAN_JOB_NAME:
            return
        if game_state is None:
            return
        # 登场：首次激活保存神域 + 初始漆黑加护（首次护盾结算在10秒后）
        if not self.hammer_sanctuary:
            self.hammer_sanctuary = True
            self.hammer_protection = min(DARK_PROTECTION_CAP, self.hammer_protection + DARK_PROTECTION_INITIAL)
        # 每 5 秒给最近敌人 1 层钉子（最多 4 层、持续 10 秒）
        self.hammer_nail_timer += dt
        nails_applied_this_tick = set()
        while self.hammer_nail_timer >= NAIL_APPLY_INTERVAL:
            self.hammer_nail_timer -= NAIL_APPLY_INTERVAL
            target = select_nearest_enemy(self, game_state["characters"])
            if target is not None and target.alive and hasattr(target, "hammer_nail_stacks"):
                if hasattr(target, "apply_hammer_nail"):
                    target.apply_hammer_nail(self, 1)
                    nails_applied_this_tick.add(id(target))
                else:
                    target.hammer_nail_stacks = min(
                        NAIL_MAX_STACKS,
                        target.hammer_nail_stacks + 1,
                    )
        # 钉子持续时间与脱离攻击范围超过8秒的清零
        for enemy in game_state.get("characters", []):
            if (
                enemy.owner_id == self.owner_id
                or getattr(enemy, "hammer_nail_stacks", 0) <= 0
            ):
                continue
            source = getattr(enemy, "hammer_nail_source", None)
            if source is not None and source is not self:
                continue
            if hasattr(enemy, "update_hammer_nail_debuffs"):
                enemy.update_hammer_nail_debuffs(
                    dt,
                    game_state,
                    source=self,
                    skip_duration=id(enemy)
                    in nails_applied_this_tick,
                )
            else:
                enemy.hammer_nail_timer = max(
                    0.0, enemy.hammer_nail_timer - dt
                )
                if enemy.hammer_nail_timer <= 0:
                    enemy.hammer_nail_stacks = 0
        # 每 10 秒：消耗全部漆黑加护 → 护盾（每层 = max_hp × 1/5%）
        self.hammer_protection_timer += dt
        while self.hammer_protection_timer >= DARK_PROTECTION_CONSUME_INTERVAL:
            self.hammer_protection_timer -= DARK_PROTECTION_CONSUME_INTERVAL
            if self.hammer_protection > 0:
                consumed = self.hammer_protection
                self.hammer_protection = 0.0
                shield_ratio = consumed * DARK_PROTECTION_SHIELD_RATIO
                self.add_true_shield(max(1.0, shield_ratio * self.max_hp))
        # 每 20 秒：消耗全部保存 → 加护 ×3
        self.hammer_save_timer += dt
        while self.hammer_save_timer >= SAVE_TO_PROTECTION_INTERVAL:
            self.hammer_save_timer -= SAVE_TO_PROTECTION_INTERVAL
            if self.hammer_save > 0:
                saved = self.hammer_save
                self.hammer_save = 0.0
                self.hammer_protection = min(DARK_PROTECTION_CAP, self.hammer_protection + saved * SAVE_TO_PROTECTION_MULT)

    def update_builder(self, dt, game_state):
        """修筑师被动2【震荡自身】：每5秒衰减当前50%可控遮断层数（向下取整）。"""
        if self.job_name != BUILDER_JOB_NAME:
            return
        if game_state is None:
            return
        self.builder_bar_decay_timer += dt
        while self.builder_bar_decay_timer >= BUILDER_SELF_BAR_DECAY_INTERVAL:
            self.builder_bar_decay_timer -= BUILDER_SELF_BAR_DECAY_INTERVAL
            self.set_builder_controlled(
                math.floor(
                    self.builder_controlled_value()
                    * BUILDER_SELF_BAR_DECAY_RATIO
                )
            )

    def update_crimson_frenzy(self, dt, game_state):
        """133 赤刃血姬：狂血计时 + 血刃闲置衰减。
        连续5秒未普攻后，从第6秒开始每秒失去2层，直至归零或重新普攻。"""
        if self.job_name != CRIMSON_JOB_NAME:
            return
        if self.design_crimson_frenzy_timer > 0:
            self.design_crimson_frenzy_timer = max(0.0, self.design_crimson_frenzy_timer - dt)
            self.design_crimson_frenzy_pulse += dt
        if self.design_crimson_stacks > 0:
            self.design_crimson_stack_idle += dt
            if self.design_crimson_stack_idle >= CRIMSON_AS_DECAY_START:
                due_ticks = int(
                    math.floor(
                        (
                            self.design_crimson_stack_idle
                            - CRIMSON_AS_DECAY_START
                        )
                        / CRIMSON_AS_DECAY_INTERVAL
                        + 1e-9
                    )
                )
                if due_ticks > self.design_crimson_decay_ticks:
                    lose = (
                        due_ticks - self.design_crimson_decay_ticks
                    ) * CRIMSON_AS_DECAY_PER_TICK
                    self.design_crimson_stacks = max(
                        0, self.design_crimson_stacks - lose
                    )
                    self.design_crimson_decay_ticks = due_ticks
            if self.design_crimson_stacks == 0:
                self.design_crimson_stack_idle = 0.0
                self.design_crimson_decay_ticks = 0
        else:
            self.design_crimson_stack_idle = 0.0
            self.design_crimson_decay_ticks = 0

    def apply_jurist_stack(self, target, game_state=None):
        """141 蓝律巫祝【蓝律】：普攻命中给目标挂 1 层（最多 4 层，7 秒，命中刷新）。"""
        if target is None or not getattr(target, "alive", False):
            return
        if not hasattr(target, "design_jurist_stacks"):
            return
        target.design_jurist_stacks = min(JURIST_MAX_STACKS, target.design_jurist_stacks + 1)
        target.design_jurist_timer = JURIST_STACK_DURATION
        target.design_jurist_owner_id = self.owner_id
        if game_state is not None:
            spawn_attack_impact(game_state, target.pos, JURIST_HILITE_COLOR, radius=10, thickness=2, burst_count=4)

    def on_mp_spent(self, consumed, game_state=None):
        """141 蓝律巫祝：目标消耗 MP 时按层数受法术伤害；禁蓝期间施法额外眩晕 + 8% 最大生命伤害。"""
        if consumed <= 0:
            return
        owner = None
        if game_state is not None and self.design_jurist_owner_id is not None:
            for unit in game_state.get("characters", []):
                if unit.alive and unit.owner_id == self.design_jurist_owner_id and unit.job_name == JURIST_JOB_NAME:
                    owner = unit
                    break
        if self.design_jurist_ban_timer > 0:
            self.design_jurist_ban_timer = 0.0
            self.apply_stun(JURIST_BAN_STUN)
            self.take_damage(
                self.max_hp * JURIST_BAN_HP_RATIO,
                source=owner,
                damage_type="design_spell_jurist_ban",
                game_state=game_state,
            )
            if game_state is not None:
                game_state["beam_events"].append(BeamEvent(self.pos, self.pos + pygame.Vector2(0, -1) * 30.0, JURIST_HILITE_COLOR))
        if self.design_jurist_stacks > 0:
            burn = consumed * self.design_jurist_stacks * JURIST_BURN_PER_MP
            self.take_damage(burn, source=owner, damage_type="design_spell_jurist_burn", game_state=game_state)
            if game_state is not None:
                spawn_attack_impact(game_state, self.pos, JURIST_COLOR, radius=13, thickness=2, burst_count=8)

    def arm_damocles(self, source_character, game_state=None):
        """142 审判悬剑者：首次对某敌人造成伤害时，为其挂上达摩克利斯之剑（每名敌人整场一次）。"""
        if self.design_damocles_armed or self.design_damocles_failed or self.design_damocles_timer > 0:
            return
        base_attack = float(getattr(source_character, "base_attack_damage", 26.0))
        threshold = float(
            math.floor(base_attack * VERDICT_THRESHOLD_ATTACK_RATIO)
        )
        self.design_damocles_timer = VERDICT_WINDOW
        self.design_damocles_accum = 0.0
        self.design_damocles_threshold = threshold
        self.design_damocles_original_threshold = threshold
        self.design_damocles_threshold_reduced = False
        self.design_damocles_owner_id = getattr(source_character, "owner_id", None)
        if game_state is not None:
            spawn_attack_impact(game_state, self.pos, VERDICT_HILITE_COLOR, radius=16, thickness=2, burst_count=10)

    def trigger_damocles(self, game_state=None, source_character=None):
        """142 审判悬剑者：阈值达成 → 落剑，造成 2500% 基础攻击力真实伤害。"""
        if self.design_damocles_timer <= 0:
            return
        self.design_damocles_armed = True
        self.design_damocles_timer = 0.0
        self.design_damocles_accum = 0.0
        owner = None
        if game_state is not None and self.design_damocles_owner_id is not None:
            for unit in game_state.get("characters", []):
                if (
                    unit.owner_id == self.design_damocles_owner_id
                    and unit.job_name == VERDICT_JOB_NAME
                    and (unit.alive or owner is None)
                ):
                    owner = unit
                    if unit.alive:
                        break
        if owner is None and source_character is not None and getattr(source_character, "job_name", None) == VERDICT_JOB_NAME:
            owner = source_character
        if owner is None:
            owner = source_character
        base_attack = float(getattr(owner, "base_attack_damage", 26.0))
        sword_damage = float(
            math.floor(base_attack * VERDICT_SWORD_ATTACK_RATIO)
        )
        if game_state is not None:
            game_state["beam_events"].append(BeamEvent(self.pos + pygame.Vector2(0, -60), self.pos, VERDICT_HILITE_COLOR))
            spawn_attack_impact(game_state, self.pos, VERDICT_COLOR, radius=26, thickness=4, burst_count=22)
            game_state["shake_timer"] = max(game_state.get("shake_timer", 0.0), 0.18)
            game_state["shake_magnitude"] = max(game_state.get("shake_magnitude", 0.0), 7.0)
        self.take_damage(
            sword_damage,
            source=owner,
            damage_type="true_verdict_damocles",
            game_state=game_state,
            ignore_shields=True,
            ignore_damage_reductions=True,
        )
        # 悬剑正常落剑后：目标本场永久残留 5% 伤害加深。
        self.design_damocles_residual_bonus += VERDICT_RESIDUAL_DROP_BONUS

    def apply_starfall_mark(self, target, game_state=None):
        """144 苍穹术士【星标】：普攻命中挂 1 层（最多 3 层，6 秒刷新）。"""
        if target is None or not getattr(target, "alive", False):
            return
        if not hasattr(target, "design_star_marks"):
            return
        target.design_star_marks = min(STAR_MARK_MAX, target.design_star_marks + 1)
        target.design_star_mark_timer = STAR_MARK_DURATION
        target.design_star_mark_owner_id = self.owner_id
        if game_state is not None:
            spawn_attack_impact(game_state, target.pos, STARFALL_HILITE_COLOR, radius=9, thickness=2, burst_count=4)

    def update_star_mark(self, dt, game_state):
        """144 苍穹术士：星标到期清空。"""
        if self.design_star_marks <= 0:
            return
        if self.design_star_mark_timer <= 0:
            return
        self.design_star_mark_timer = max(0.0, self.design_star_mark_timer - dt)
        if self.design_star_mark_timer == 0:
            self.design_star_marks = 0
            self.design_star_mark_owner_id = None

    def apply_rift_mark(self, target, game_state=None):
        """145 断界剑豪【刃痕】：普攻命中叠 1 层（最多 5 层，5 秒刷新）。"""
        if target is None or not getattr(target, "alive", False):
            return
        if not hasattr(target, "design_rift_marks"):
            return
        target.design_rift_marks = min(RIFTBLADE_MARK_MAX, int(target.design_rift_marks) + 1)
        target.design_rift_mark_timer = RIFTBLADE_MARK_DURATION
        target.design_rift_mark_owner_id = self.owner_id
        delta = target.pos - self.pos
        if delta.length_squared() > 0:
            target.design_rift_mark_angle = delta.as_polar()[1]
        target.design_rift_mark_flash = 0.32
        if game_state is not None:
            spawn_attack_impact(game_state, target.pos, RIFTBLADE_HILITE_COLOR, radius=8, thickness=2, burst_count=4)

    def update_rift_mark(self, dt, game_state):
        """145 断界剑豪：刃痕到期清空。"""
        if self.design_rift_mark_timer <= 0:
            return
        self.design_rift_mark_timer = max(0.0, self.design_rift_mark_timer - dt)
        if self.design_rift_mark_timer == 0:
            self.design_rift_marks = 0
            self.design_rift_mark_owner_id = None
            self.design_rift_mark_angle = 0.0
            self.design_rift_mark_flash = 0.0
        elif self.design_rift_mark_flash > 0:
            self.design_rift_mark_flash = max(
                0.0, self.design_rift_mark_flash - dt
            )

    def trigger_flesh_mark_on_hit(self, target, game_state=None):
        """49 狂热者：普攻命中带“血肉”标记的敌人时消耗 1 层，
        追加（100% 攻击力 + 1% 目标最大生命值）法术伤害，并回复
        （20 + 5% 自身最大生命值）生命。"""
        if target is None:
            return 0.0, 0.0
        stacks = int(getattr(target, "design_flesh_stacks", 0))
        if stacks <= 0:
            return 0.0, 0.0
        target.design_flesh_stacks = stacks - 1
        bonus_damage = (
            self.get_current_basic_damage() * CULTIST_FLESH_ATTACK_RATIO
            + max(0.0, float(getattr(target, "max_hp", 0.0))) * CULTIST_FLESH_TARGET_HP_RATIO
        )
        dealt = 0.0
        if getattr(target, "alive", False):
            dealt = target.take_damage(
                bonus_damage, source=self, damage_type="design_spell_cultist_flesh",
                game_state=game_state,
            )
        heal_amount = CULTIST_FLESH_HEAL_BASE + self.max_hp * CULTIST_FLESH_HEAL_HP_RATIO
        healed = self.heal(heal_amount)
        if game_state is not None:
            spawn_attack_impact(
                game_state, target.pos, CULTIST_FLESH_HILITE_COLOR,
                radius=14, thickness=2, burst_count=8,
            )
            spawn_damage_text(
                game_state, self, 0.0,
                text="+%d" % round(healed), color=CULTIST_FLESH_HEAL_COLOR,
            )
        return dealt, healed

    def is_elementalist(self):
        return self.job_name == ELEMENTALIST_JOB_NAME

    def is_burn_immune(self):
        """50 元素使：火形态期间免疫燃烧。"""
        return self.is_elementalist() and self.design_element_mode == "fire"

    def get_elementalist_basic_damage_multiplier(self):
        if not self.is_elementalist():
            return 1.0
        return float(ELEMENTALIST_BASIC_DAMAGE_MULT.get(self.design_element_mode, 1.0))

    def clear_burn_effects(self):
        """清除燃烧相关状态（火形态免疫时使用）。"""
        self.hell_burn_timers = []
        self.hell_burn_source = None
        self.hell_burn_decay_timer = 0.0
        self.burn_stacks = 0
        self.burn_tick_timer = 0.0
        self.burn_decay_timer = 0.0
        self.mage_burn_timer = 0.0

    def apply_attack_speed_slow(self, amount, duration):
        """施加可刷新的攻速减速；与结冰的攻速部分共用同一乘区。"""
        if not self.alive or duration <= 0:
            return
        amount = max(0.0, min(0.95, float(amount)))
        current = self.design_freeze_debuff_slow if self.design_freeze_debuff_timer > 0 else 0.0
        self.design_freeze_debuff_slow = max(current, amount)
        self.design_freeze_debuff_timer = max(self.design_freeze_debuff_timer, float(duration))

    def elementalist_switch_mode(self, forced_mode=None):
        """随机切换到另一个元素；可选 forced_mode 供测试 / 调试强制指定。"""
        current = self.design_element_mode
        if forced_mode in ELEMENTALIST_MODE_IDS and forced_mode != current:
            new_mode = forced_mode
        else:
            choices = [mode for mode in ELEMENTALIST_MODE_IDS if mode != current]
            new_mode = random.choice(choices or list(ELEMENTALIST_MODE_IDS))
        self.design_element_mode = new_mode
        if new_mode == "fire":
            self.clear_burn_effects()
        return new_mode

    def apply_elementalist_impact(self, target, game_state=None):
        """元素切换时对最近敌人的对应元素冲击（按切换后的新形态结算）。"""
        if target is None or not getattr(target, "alive", False):
            return
        mode = self.design_element_mode
        attack = self.get_current_basic_damage()
        if mode == "ice":
            target.take_damage(
                ELEMENTALIST_SWITCH_ICE_BASE + attack * ELEMENTALIST_SWITCH_ICE_RATIO,
                source=self, damage_type="design_spell_elementalist_ice_burst",
                game_state=game_state,
            )
            call_target_method(
                target, "apply_slow",
                ELEMENTALIST_SWITCH_ICE_SLOW, ELEMENTALIST_SWITCH_ICE_SLOW_DURATION,
            )
            color = ELEMENTALIST_ICE_COLOR
        elif mode == "fire":
            target.take_damage(
                ELEMENTALIST_SWITCH_FIRE_BASE + attack * ELEMENTALIST_SWITCH_FIRE_RATIO,
                source=self, damage_type="design_spell_elementalist_fire_burst",
                game_state=game_state,
            )
            call_target_method(
                target, "apply_hell_burn",
                ELEMENTALIST_SWITCH_FIRE_BURN_STACKS, HELLBRINGER_BURN_DURATION, self,
            )
            color = ELEMENTALIST_FIRE_COLOR
        else:
            target.take_damage(
                ELEMENTALIST_SWITCH_ELECTRIC_BASE + attack * ELEMENTALIST_SWITCH_ELECTRIC_RATIO,
                source=self, damage_type="design_spell_elementalist_bolt_burst",
                game_state=game_state,
            )
            knock = target.pos - self.pos
            if knock.length_squared() <= 1e-6:
                knock = pygame.Vector2(1.0, 0.0)
            call_target_method(
                target, "apply_knockback",
                knock, ELEMENTALIST_SWITCH_ELECTRIC_KNOCKBACK,
            )
            call_target_method(target, "apply_stun", ELEMENTALIST_SWITCH_ELECTRIC_STUN)
            color = ELEMENTALIST_ELECTRIC_COLOR
        if game_state is not None:
            spawn_attack_impact(
                game_state, target.pos, color, radius=18, thickness=3, burst_count=10,
            )

    def update_elementalist(self, dt, game_state=None):
        """50 元素使：冰形态每 4 秒获得 40 护盾。"""
        if not self.is_elementalist():
            return
        if self.design_element_mode != "ice":
            self.design_element_ice_shield_timer = 0.0
            return
        self.design_element_ice_shield_timer += dt
        while self.design_element_ice_shield_timer >= ELEMENTALIST_ICE_SHIELD_INTERVAL:
            self.design_element_ice_shield_timer -= ELEMENTALIST_ICE_SHIELD_INTERVAL
            self.add_true_shield(ELEMENTALIST_ICE_SHIELD_AMOUNT)
            if game_state is not None:
                spawn_attack_impact(
                    game_state, self.pos, ELEMENTALIST_ICE_COLOR,
                    radius=14, thickness=2, burst_count=6,
                )

    def is_sentinel(self):
        return self.job_name == SENTINEL_JOB_NAME

    def is_ranged_basic_attack_source(self, source_character, damage_type):
        """判断一次伤害是否来自敌方角色的远程普攻。"""
        if source_character is None or source_character is self:
            return False
        if getattr(source_character, "owner_id", None) == self.owner_id:
            return False
        damage_text = str(damage_type)
        if not (damage_text == "basic" or damage_text.endswith("_basic")):
            return False
        getter = getattr(source_character, "get_current_basic_attack_type", None)
        try:
            attack_type = getter() if callable(getter) else getattr(source_character, "attack_type", None)
        except Exception:
            return False
        return attack_type == "ranged"

    def grant_fortify_stack(self, layers=1):
        """53 哨兵：给予 1 层【巩固】，每层独立持续 5 秒。"""
        for _ in range(max(0, int(layers))):
            self.design_fortify_stack_timers.append(float(SENTINEL_FORTIFY_DURATION))

    def trigger_fortify_on_damage(self, game_state=None):
        """【巩固】：受到伤害时消耗 1 层，并获得 10 秒的 1% 最大生命值护盾。"""
        if not self.design_fortify_stack_timers:
            return False
        self.design_fortify_stack_timers.pop(0)
        shield_amount = self.max_hp * SENTINEL_FORTIFY_SHIELD_HP_RATIO
        if shield_amount > 0:
            self.add_true_shield(shield_amount)
            self.design_fortify_shield_entries.append(
                [float(SENTINEL_FORTIFY_SHIELD_DURATION), shield_amount]
            )
            if game_state is not None:
                spawn_attack_impact(
                    game_state, self.pos, SENTINEL_FORTIFY_COLOR,
                    radius=12, thickness=2, burst_count=6,
                )
        return True

    def use_sentinel_guard(self, game_state):
        """53 哨兵【守护之力】：获得护盾并给予最近友方 1 层巩固。"""
        if not self.is_sentinel() or game_state is None or not self.alive:
            return False
        shield_grant = SENTINEL_GUARD_SHIELD_BASE + self.max_hp * SENTINEL_GUARD_SHIELD_HP_RATIO
        self.add_true_shield(shield_grant)
        self.design_sentinel_guard_shield_max = shield_grant
        self.design_sentinel_guard_shield_timer = SENTINEL_GUARD_SHIELD_DECAY_INTERVAL
        self.design_sentinel_guard_shield_ticks = SENTINEL_GUARD_SHIELD_DECAY_TICKS

        nearest_ally = None
        nearest_distance = None
        for unit in game_state.get("characters", []):
            if not getattr(unit, "alive", False) or unit is self:
                continue
            if getattr(unit, "owner_id", None) != self.owner_id:
                continue
            distance = (unit.pos - self.pos).length_squared()
            if nearest_distance is None or distance < nearest_distance:
                nearest_distance = distance
                nearest_ally = unit
        if nearest_ally is not None:
            nearest_ally.grant_fortify_stack(1)
            game_state["beam_events"].append(BeamEvent(self.pos, nearest_ally.pos, SENTINEL_GUARD_COLOR))
            spawn_attack_impact(
                game_state, nearest_ally.pos, SENTINEL_FORTIFY_COLOR,
                radius=12, thickness=2, burst_count=6,
            )
        spawn_attack_impact(
            game_state, self.pos, SENTINEL_GUARD_COLOR,
            radius=24, thickness=3, burst_count=12,
        )
        return True

    def update_sentinel_status(self, dt, game_state=None):
        """【巩固】对任意角色生效；哨兵自身处理格挡与护盾衰减。"""
        # 【巩固】独立层计时（每层 5 秒）
        if self.design_fortify_stack_timers:
            remaining_stacks = []
            for timer in self.design_fortify_stack_timers:
                timer -= dt
                if timer > 0:
                    remaining_stacks.append(timer)
            self.design_fortify_stack_timers = remaining_stacks
        # 【巩固】产生的临时护盾（持续 10 秒）
        if self.design_fortify_shield_entries:
            remaining_entries = []
            for entry in self.design_fortify_shield_entries:
                entry[0] -= dt
                if entry[0] > 0:
                    remaining_entries.append(entry)
                else:
                    removed = min(max(0.0, self.true_shield), entry[1])
                    if removed > 0:
                        self.true_shield = max(0.0, self.true_shield - removed)
            self.design_fortify_shield_entries = remaining_entries
        if not self.is_sentinel():
            return
        # 防御支架：每 5 秒刷新 2 次格挡
        self.design_sentinel_block_timer -= dt
        while self.design_sentinel_block_timer <= 0.0:
            self.design_sentinel_block_timer += SENTINEL_BLOCK_INTERVAL
            self.design_sentinel_block_charges = SENTINEL_BLOCK_CHARGES
        # 守护之力护盾：每 2 秒失去 10% 最大护盾
        if self.design_sentinel_guard_shield_ticks > 0:
            self.design_sentinel_guard_shield_timer -= dt
            while (
                self.design_sentinel_guard_shield_timer <= 0.0
                and self.design_sentinel_guard_shield_ticks > 0
            ):
                self.design_sentinel_guard_shield_timer += SENTINEL_GUARD_SHIELD_DECAY_INTERVAL
                self.design_sentinel_guard_shield_ticks -= 1
                decay = self.design_sentinel_guard_shield_max * SENTINEL_GUARD_SHIELD_DECAY_RATIO
                removed = min(max(0.0, self.true_shield), decay)
                if removed > 0:
                    self.true_shield = max(0.0, self.true_shield - removed)
            if self.design_sentinel_guard_shield_ticks <= 0:
                self.design_sentinel_guard_shield_timer = 0.0
                self.design_sentinel_guard_shield_max = 0.0

    def update_grenadier(self, dt, game_state=None):
        """55 榴弹炮手：弹匣打空后 6 秒换弹。"""
        if self.job_name != GRENADIER_JOB_NAME:
            return
        if self.design_grenadier_reload_timer > 0:
            self.design_grenadier_reload_timer = max(
                0.0, self.design_grenadier_reload_timer - dt
            )
            if self.design_grenadier_reload_timer <= 0.0:
                self.design_grenadier_reload_timer = 0.0
                self.design_grenadier_ammo = GRENADIER_MAGAZINE_SIZE

    def is_weaver(self):
        return self.job_name == WEAVER_JOB_NAME

    def grant_white_line(self, layers=1):
        """56 纺织灵【白线】：每层独立存在 20 秒。"""
        for _ in range(max(0, int(layers))):
            self.design_white_line_timers.append(float(WEAVER_WHITE_LINE_DURATION))

    def begin_weaver_fate_chant(self, game_state):
        """56 纺织灵【命运之线】：先吟唱 4 秒，再连接随机两名敌人。"""
        if not self.is_weaver() or game_state is None:
            return False
        old_effect = getattr(self, "design_weaver_chant_effect", None)
        if old_effect is not None:
            old_effect.alive = False
        self.design_weaver_chant_timer = float(WEAVER_FATE_CHANT_TIME)
        self.design_weaver_chant_pending = True
        effect = DesignEffect(
            "fate_link",
            self,
            pygame.Vector2(self.pos),
            radius=30.0,
            lifetime=float(WEAVER_FATE_CHANT_TIME),
        )
        self.design_weaver_chant_effect = effect
        add_design_effect(game_state, effect)
        return True

    def resolve_weaver_fate_link(self, game_state):
        """吟唱结束：随机连接两名敌人 8 秒，并各给予 1 层白线。"""
        if not self.is_weaver() or not self.design_weaver_chant_pending:
            return False
        self.design_weaver_chant_pending = False
        self.design_weaver_chant_timer = 0.0
        effect = getattr(self, "design_weaver_chant_effect", None)
        if effect is not None:
            effect.alive = False
        self.design_weaver_chant_effect = None
        if game_state is None or not self.alive:
            return False
        enemies = [
            unit for unit in game_state.get("characters", [])
            if getattr(unit, "alive", False)
            and getattr(unit, "owner_id", None) != self.owner_id
        ]
        if len(enemies) < 2:
            return False
        first, second = random.sample(enemies, 2)
        first.design_link_target_id = id(second)
        second.design_link_target_id = id(first)
        first.design_link_timer = float(DESIGN_ORACLE_LINK_DURATION)
        second.design_link_timer = float(DESIGN_ORACLE_LINK_DURATION)
        first.grant_white_line(1)
        second.grant_white_line(1)
        game_state["beam_events"].append(BeamEvent(first.pos, second.pos, WEAVER_WHITE_LINE_COLOR))
        spawn_attack_impact(game_state, first.pos, WEAVER_WHITE_LINE_COLOR, radius=14, thickness=2, burst_count=8)
        spawn_attack_impact(game_state, second.pos, WEAVER_WHITE_LINE_COLOR, radius=14, thickness=2, burst_count=8)
        return True

    def trigger_weaver_passive(self, game_state):
        """【丝之愈】：给无红线队友红线；若无法再给，则消耗全部红线并获得红绸缎。"""
        if not self.is_weaver() or game_state is None:
            return None
        teammates = [
            unit for unit in game_state.get("characters", [])
            if getattr(unit, "alive", False)
            and getattr(unit, "owner_id", None) == self.owner_id
            and unit is not self
        ]
        eligible = [unit for unit in teammates if not getattr(unit, "design_red_line", False)]
        if eligible:
            target = min(eligible, key=lambda unit: (unit.pos - self.pos).length_squared())
            target.design_red_line = True
            target.design_red_line_heal_timer = 1.0
            game_state["beam_events"].append(BeamEvent(self.pos, target.pos, WEAVER_RED_LINE_COLOR))
            spawn_attack_impact(game_state, target.pos, WEAVER_RED_LINE_COLOR, radius=12, thickness=2, burst_count=6)
            return "grant"
        redlined = [unit for unit in teammates if getattr(unit, "design_red_line", False)]
        attack = self.get_current_basic_damage()
        burst_heal = (
            WEAVER_RED_LINE_BURST_HEAL_BASE
            + attack * WEAVER_RED_LINE_BURST_HEAL_ATTACK_RATIO
        )
        for ally in redlined:
            ally.design_red_line = False
            ally.design_red_line_heal_timer = 0.0
            ally.heal(burst_heal)
            spawn_attack_impact(game_state, ally.pos, WEAVER_RED_LINE_COLOR, radius=18, thickness=3, burst_count=10)
        self.design_weaver_satin_stacks += 1
        spawn_attack_impact(game_state, self.pos, WEAVER_SATIN_COLOR, radius=20, thickness=3, burst_count=10)
        return "consume"

    def update_weaver_status(self, dt, game_state=None):
        """白线层计时对所有角色生效；【丝之愈】由纺织灵自身推进。"""
        if self.design_white_line_timers:
            remaining = []
            for timer in self.design_white_line_timers:
                timer -= dt
                if timer > 0:
                    remaining.append(timer)
            self.design_white_line_timers = remaining
        if self.job_name != WEAVER_JOB_NAME or not self.alive:
            return
        if self.design_weaver_chant_timer > 0:
            self.design_weaver_chant_timer = max(0.0, self.design_weaver_chant_timer - dt)
            if (
                self.design_weaver_chant_timer <= 0.0
                and self.design_weaver_chant_pending
                and game_state is not None
            ):
                self.resolve_weaver_fate_link(game_state)
        if game_state is None:
            return
        teammates = [
            unit for unit in game_state.get("characters", [])
            if getattr(unit, "alive", False)
            and getattr(unit, "owner_id", None) == self.owner_id
            and unit is not self
        ]
        # 红线队友每秒回复（15 + 100% 纺织灵攻击力）生命
        redlined = [unit for unit in teammates if getattr(unit, "design_red_line", False)]
        if redlined:
            heal_amount = (
                WEAVER_RED_LINE_HEAL_BASE
                + self.get_current_basic_damage() * WEAVER_RED_LINE_HEAL_ATTACK_RATIO
            )
            for ally in redlined:
                timer = float(getattr(ally, "design_red_line_heal_timer", 1.0))
                if timer <= 0.0:
                    timer = 1.0
                timer -= dt
                while timer <= 0.0:
                    if ally.alive:
                        ally.heal(heal_amount)
                    timer += 1.0
                ally.design_red_line_heal_timer = timer
        # 每 8 秒释放一次【丝之愈】
        self.design_weaver_passive_timer -= dt
        while self.design_weaver_passive_timer <= 0.0:
            self.design_weaver_passive_timer += WEAVER_PASSIVE_INTERVAL
            self.trigger_weaver_passive(game_state)

    def fire_arachnid_sting(self, game_state=None):
        """68 毒蜘蛛【毒刺】：对最近敌人造成法术伤害，30% 概率叠 1 层中毒。"""
        if self.job_name != ARACHNID_JOB_NAME or not self.alive or game_state is None:
            return
        target = select_nearest_enemy(self, game_state.get("characters", []))
        if target is None:
            return
        sting_damage = (
            ARACHNID_STING_BASE_DAMAGE
            + self.get_current_basic_damage() * ARACHNID_STING_ATTACK_RATIO
        )
        dealt = target.take_damage(
            sting_damage,
            source=self,
            damage_type="design_spell_arachnid_sting",
            game_state=game_state,
        )
        game_state["beam_events"].append(BeamEvent(self.pos, target.pos, ARACHNID_STING_COLOR))
        spawn_attack_impact(
            game_state, target.pos, ARACHNID_STING_COLOR,
            radius=12, thickness=2, burst_count=6,
        )
        if (
            dealt > 0
            and getattr(target, "alive", False)
            and random.random() < ARACHNID_STING_CHANCE
        ):
            call_target_method(target, "add_poison_progress", 1.0)

    def update_arachnid_status(self, dt, game_state=None):
        """68 毒蜘蛛【毒刺】：每 3 秒向最近敌人发射一根毒刺。"""
        if self.job_name != ARACHNID_JOB_NAME or not self.alive:
            return
        self.design_arachnid_sting_timer -= dt
        while self.design_arachnid_sting_timer <= 1e-9:
            self.design_arachnid_sting_timer += ARACHNID_STING_INTERVAL
            self.fire_arachnid_sting(game_state)

    def trigger_raincaller_cleanse(self, game_state=None):
        """70 唤雨师【滋润】：清除自身与最近友军的负面状态。"""
        self.clear_negative_states()
        if game_state is None:
            return
        spawn_attack_impact(
            game_state, self.pos, RAINCALLER_CLEANSE_COLOR,
            radius=16, thickness=2, burst_count=8,
        )
        allies = [
            character
            for character in game_state.get("characters", [])
            if getattr(character, "alive", False)
            and character is not self
            and character.owner_id == self.owner_id
        ]
        if allies:
            ally = min(allies, key=lambda candidate: (candidate.pos - self.pos).length_squared())
            ally.clear_negative_states()
            spawn_attack_impact(
                game_state, ally.pos, RAINCALLER_CLEANSE_COLOR,
                radius=16, thickness=2, burst_count=8,
            )

    def update_raincaller_status(self, dt, game_state=None):
        """70 唤雨师【滋润】：每隔 5 秒自动净化自身与最近友军。"""
        if self.job_name != RAINCALLER_JOB_NAME or not self.alive:
            return
        self.design_raincaller_cleanse_timer -= dt
        while self.design_raincaller_cleanse_timer <= 1e-9:
            self.design_raincaller_cleanse_timer += RAINCALLER_CLEANSE_INTERVAL
            self.trigger_raincaller_cleanse(game_state)

    def resolve_gambler_dice(self, game_state):
        """57 赌徒【生死掷骰】：1-3 自损，4-6 处决式法伤并回复；被动为下 3 次点数 +2。"""
        if self.job_name != GAMBLER_JOB_NAME or not self.alive:
            return None
        roll = random.randint(1, GAMBLER_DICE_MAX)
        charges = int(getattr(self, "design_gambler_lucky_charges", 0))
        if charges > 0:
            charges -= 1
            roll = min(GAMBLER_DICE_MAX, roll + GAMBLER_LUCKY_BONUS)
        if roll <= GAMBLER_DICE_LOW_MAX:
            self.design_gambler_lucky_charges = GAMBLER_LUCKY_CHARGES
            self.take_damage(
                self.max_hp * GAMBLER_DICE_BACKFIRE_MAXHP_RATIO,
                source=self,
                damage_type="true_design_dice_backfire",
                game_state=game_state,
            )
            return "low"
        self.design_gambler_lucky_charges = charges
        targets = get_targetables(game_state) if game_state is not None else []
        target = None
        for unit in targets:
            if not getattr(unit, "alive", False):
                continue
            if getattr(unit, "owner_id", None) == self.owner_id:
                continue
            if target is None or unit.hp > target.hp:
                target = unit
        if target is not None:
            target.take_damage(
                target.max_hp * GAMBLER_DICE_SPELL_TARGET_MAXHP_RATIO,
                source=self,
                damage_type="design_spell_gambler_dice",
                game_state=game_state,
            )
        self.heal(self.max_hp * GAMBLER_DICE_HEAL_MAXHP_RATIO)
        return "high"

    def begin_voidwalker_black_hole(self, game_state):
        """58 虚空行者【黑洞坍缩】：脚下生成 8 秒黑洞，吸附并周期真伤。"""
        if self.job_name != VOIDWALKER_JOB_NAME or not self.alive or game_state is None:
            return False
        self.design_voidwalker_blackhole_timer = float(VOIDWALKER_BLACKHOLE_DURATION)
        tick_damage = (
            VOIDWALKER_BLACKHOLE_DAMAGE_BASE
            + self.get_current_basic_damage() * VOIDWALKER_BLACKHOLE_ATTACK_RATIO
        )
        add_design_effect(
            game_state,
            DesignEffect(
                "black_hole",
                self,
                pygame.Vector2(self.pos),
                radius=float(VOIDWALKER_BLACKHOLE_RADIUS),
                lifetime=float(VOIDWALKER_BLACKHOLE_DURATION),
                pull=float(VOIDWALKER_BLACKHOLE_PULL_SPEED),
                damage_radius=float(VOIDWALKER_BLACKHOLE_DAMAGE_RADIUS),
                tick_interval=float(VOIDWALKER_BLACKHOLE_TICK_INTERVAL),
                tick_damage=tick_damage,
                tick_timer=0.0,
                color=VOIDWALKER_BLACKHOLE_COLOR,
            ),
        )
        spawn_attack_impact(
            game_state, self.pos, VOIDWALKER_BLACKHOLE_COLOR,
            radius=30, thickness=3, burst_count=16,
        )
        return True

    def update_voidwalker_status(self, dt, game_state=None):
        if self.design_voidwalker_blackhole_timer > 0:
            self.design_voidwalker_blackhole_timer = max(
                0.0, self.design_voidwalker_blackhole_timer - dt
            )

    def is_golem(self):
        return self.job_name == GOLEM_JOB_NAME

    def trigger_golem_petrify(self, game_state=None):
        """摘石：每 30 秒石化 5 秒（无法移动与普攻）并获得 3 层坚硬护甲。"""
        self.design_golem_armor_stacks = int(self.design_golem_armor_stacks) + GOLEM_PETRIFY_GAIN_ARMOR
        self.root_timer = max(self.root_timer, GOLEM_PETRIFY_DURATION)
        self.disarm_timer = max(self.disarm_timer, GOLEM_PETRIFY_DURATION)
        if game_state is not None:
            spawn_damage_text(
                game_state, self, 0.0, text="摘石 +%d" % GOLEM_PETRIFY_GAIN_ARMOR,
                color=GOLEM_ARMOR_COLOR,
            )
            spawn_attack_impact(
                game_state, self.pos, GOLEM_ARMOR_EDGE_COLOR,
                radius=28, thickness=3, burst_count=14,
            )

    def update_golem_status(self, dt, game_state=None):
        if not self.is_golem() or not self.alive:
            return
        self.design_golem_petrify_timer -= dt
        while self.design_golem_petrify_timer <= 0.0:
            self.design_golem_petrify_timer += GOLEM_PETRIFY_INTERVAL
            self.trigger_golem_petrify(game_state)

    def consume_golem_armor_from_damage(self, damage, game_state=None):
        """每累计受到 100 点实际伤害失去 1 层坚硬护甲。"""
        if not self.is_golem() or damage <= 0:
            return
        if self.design_golem_armor_stacks <= 0:
            self.design_golem_armor_damage_pool = 0.0
            return
        self.design_golem_armor_damage_pool += float(damage)
        lost = 0
        while (
            self.design_golem_armor_damage_pool >= GOLEM_ARMOR_DAMAGE_STEP
            and self.design_golem_armor_stacks > 0
        ):
            self.design_golem_armor_damage_pool -= GOLEM_ARMOR_DAMAGE_STEP
            self.design_golem_armor_stacks -= 1
            lost += 1
        if self.design_golem_armor_stacks <= 0:
            self.design_golem_armor_stacks = 0
            self.design_golem_armor_damage_pool = 0.0
        if lost > 0 and game_state is not None:
            spawn_damage_text(
                game_state, self, 0.0, text="护甲-%d" % lost,
                color=GOLEM_ARMOR_COLOR,
            )

    def update_lich_status(self, dt, game_state=None):
        """62 霜巫妖：命匣延迟复活与深度冰冻持续冻结。"""
        if self.design_lich_self_pending:
            self.design_lich_self_revive_timer = max(
                0.0, self.design_lich_self_revive_timer - dt
            )
            if self.design_lich_self_revive_timer <= 0.0:
                self.design_lich_self_pending = False
                self.design_lich_self_revive_timer = 0.0
                self.freeze_timer = 0.0
                self.stun_timer = 0.0
                if self.alive:
                    self.hp = max(self.hp, self.max_hp * LICH_SELF_REVIVE_HP_RATIO)
                if game_state is not None:
                    spawn_damage_text(
                        game_state, self, 0.0, text="命匣重生", color=LICH_ICE_COLOR,
                    )
                    spawn_attack_impact(
                        game_state, self.pos, LICH_ICE_COLOR,
                        radius=24, thickness=3, burst_count=12,
                    )
        if self.design_lich_deep_frozen and self.alive:
            # 深度冰冻期间保持冻结，直到被【解冻】移除
            # 本方法先于 process_effects 执行，补上本次 dt 以免被随后扣空
            hold = dt + LICH_DEEP_FREEZE_RUNTIME
            self.freeze_timer = max(self.freeze_timer, hold)
            self.stun_timer = max(self.stun_timer, hold)

    def enter_lich_deep_freeze(self):
        """队友被命匣救下：不低于 1 血，获得深度冰冻与 100% 最大生命值护盾。"""
        self.hp = 1.0
        self.design_lich_deep_frozen = True
        self.design_lich_deep_shield_hp = self.max_hp * LICH_DEEP_SHIELD_HP_RATIO
        self.add_true_shield(self.design_lich_deep_shield_hp)
        self.freeze_timer = max(self.freeze_timer, LICH_DEEP_FREEZE_INITIAL)
        self.stun_timer = max(self.stun_timer, LICH_DEEP_FREEZE_INITIAL)

    def release_lich_deep_freeze(self, game_state=None):
        """【解冻】：消耗解冻，移除深度冰冻并回复 50% 最大生命值。"""
        if not self.design_lich_deep_frozen:
            return False
        self.design_lich_deep_frozen = False
        self.design_lich_deep_shield_hp = 0.0
        self.freeze_timer = 0.0
        self.stun_timer = 0.0
        self.heal(self.max_hp * LICH_THAW_HEAL_RATIO)
        if game_state is not None:
            spawn_damage_text(game_state, self, 0.0, text="解冻", color=LICH_ICE_COLOR)
            spawn_attack_impact(
                game_state, self.pos, LICH_ICE_COLOR,
                radius=18, thickness=2, burst_count=10,
            )
        return True

    def is_ranger(self):
        return self.job_name == RANGER_JOB_NAME

    def ranger_crit_chance(self):
        """59 游侠：每层游侠印记 +30% 普攻/技能暴击率（最多 3 层）。"""
        if not self.is_ranger():
            return 0.0
        marks = max(0, min(RANGER_MARK_MAX, int(getattr(self, "design_ranger_mark", 0))))
        return marks * RANGER_CRIT_CHANCE_PER_MARK

    def ranger_on_basic_hit(self, crit, game_state=None):
        """猎手：普攻命中叠 1 层印记；若本次暴击则清空全部印记。"""
        if not self.is_ranger():
            return
        if crit:
            self.design_ranger_mark = 0
        else:
            self.design_ranger_mark = min(
                RANGER_MARK_MAX, int(getattr(self, "design_ranger_mark", 0)) + 1
            )

    def use_joker_box(self, game_state):
        """54 小丑【惊吓魔盒】：向面前 20 距离抛出白色小正方体魔盒。"""
        if self.job_name != JESTER_JOB_NAME or not self.alive or game_state is None:
            return False
        nearest_enemy = None
        nearest_distance = None
        for unit in game_state.get("characters", []):
            if not getattr(unit, "alive", False) or unit is self:
                continue
            if getattr(unit, "owner_id", None) == self.owner_id:
                continue
            distance = (unit.pos - self.pos).length_squared()
            if nearest_distance is None or distance < nearest_distance:
                nearest_distance = distance
                nearest_enemy = unit
        if nearest_enemy is not None:
            direction = nearest_enemy.pos - self.pos
        elif self.recent_move_dir.length_squared() > 0.0001:
            direction = pygame.Vector2(self.recent_move_dir)
        else:
            direction = pygame.Vector2(1.0, 0.0)
        if direction.length_squared() <= 1e-9:
            direction = pygame.Vector2(1.0, 0.0)
        direction = direction.normalize()
        box_pos = self.pos + direction * JOKER_BOX_THROW_DISTANCE
        add_design_effect(
            game_state,
            DesignEffect(
                "joker_box",
                self,
                box_pos,
                radius=10.0,
                lifetime=JOKER_BOX_OPEN_DELAY,
            ),
        )
        spawn_attack_impact(
            game_state, box_pos, JOKER_BOX_COLOR,
            radius=6, thickness=1, burst_count=4,
        )
        return True

    def begin_riftblade(self, game_state, candidates=None):
        """145 断界剑豪【十方断界】：排定瞬斩名单（优先刃痕最多，其次当前生命最低）。"""
        pool = []
        for unit in candidates or []:
            if not isinstance(unit, Character) or not unit.alive:
                continue
            if unit.owner_id == self.owner_id:
                continue
            pool.append(unit)
        pool.sort(
            key=lambda unit: (
                -int(getattr(unit, "design_rift_marks", 0)),
                float(getattr(unit, "hp", 0.0)),
                (unit.pos - self.pos).length_squared(),
                getattr(unit, "id", 0),
            )
        )
        queue_ids = [unit.id for unit in pool[:RIFTBLADE_STRIKE_COUNT]]
        if not queue_ids:
            return False
        # 重复释放只重置瞬斩与刀痕：移除自身旧刀痕（含淡出中的），不叠加状态。
        if game_state is not None:
            game_state["global_riftblade_segments"] = [
                segment
                for segment in game_state.get("global_riftblade_segments", [])
                if segment.get("owner_id") != self.owner_id
            ]
        self.design_rift_queue = queue_ids
        self.design_rift_segments = []
        self.design_rift_step = 0.0
        self.design_rift_strikes = 0
        self.design_rift_timer = RIFTBLADE_STRIKE_DURATION
        self.design_rift_origin = pygame.Vector2(self.pos)
        for unit in get_targetables(game_state):
            if isinstance(unit, Character):
                unit.design_rift_explode_hits = 0
        game_state["global_riftblade_flash"] = RIFTBLADE_FLASH_DURATION
        # 起手：竖直刀光、残像消散与空间涟漪
        game_state["beam_events"].append(
            BeamEvent(
                self.pos + pygame.Vector2(0, -120),
                self.pos + pygame.Vector2(0, 22),
                RIFTBLADE_WHITE_COLOR,
            )
        )
        spawn_attack_impact(game_state, self.pos, RIFTBLADE_HILITE_COLOR, radius=40, thickness=3, burst_count=24)
        spawn_attack_impact(game_state, self.pos, RIFTBLADE_DARK_COLOR, radius=22, thickness=2, burst_count=12)
        return True

    def update_riftblade(self, dt, game_state):
        """145 断界剑豪：十方断界逐段瞬斩推进，末尾刀痕同时炸裂。"""
        if self.design_rift_timer <= 0 and not self.design_rift_queue:
            return
        if game_state is None:
            return
        self.design_rift_timer = max(0.0, self.design_rift_timer - dt)
        if self.design_rift_timer < 1e-9:
            self.design_rift_timer = 0.0
        self.design_rift_step += dt
        while self.design_rift_step >= RIFTBLADE_STRIKE_INTERVAL - 1e-9 and self.design_rift_queue:
            self.design_rift_step = max(
                0.0, self.design_rift_step - RIFTBLADE_STRIKE_INTERVAL
            )
            self._riftblade_strike(game_state)
        if self.design_rift_timer <= 0 or not self.design_rift_queue:
            self._riftblade_finish(game_state)

    def _riftblade_mark_burst(self, game_state, target):
        """刃痕引爆：交叉银白刀光 + 纯白爆点。"""
        if game_state is None:
            return
        for index in range(4):
            angle = math.pi * 0.25 * index + 0.15
            direction = pygame.Vector2(math.cos(angle), math.sin(angle))
            game_state["beam_events"].append(
                BeamEvent(
                    target.pos - direction * 46.0,
                    target.pos + direction * 46.0,
                    RIFTBLADE_WHITE_COLOR,
                )
            )
        spawn_attack_impact(
            game_state, target.pos, RIFTBLADE_WHITE_COLOR,
            radius=32, thickness=4, burst_count=24,
        )
        game_state["shake_timer"] = max(game_state.get("shake_timer", 0.0), 0.08)
        game_state["shake_magnitude"] = max(game_state.get("shake_magnitude", 0.0), 3.0)

    def _riftblade_strike(self, game_state):
        target = None
        while self.design_rift_queue:
            target_id = self.design_rift_queue.pop(0)
            target = next((unit for unit in game_state.get("characters", []) if unit.alive and unit.id == target_id), None)
            if target is not None:
                break
        if target is None:
            return
        start_pos = pygame.Vector2(self.pos)
        approach = self.pos - target.pos
        if approach.length_squared() == 0:
            approach = random_unit_vector()
        approach = approach.normalize()
        stand_pos = target.pos + approach * (target.radius + self.radius + 10.0)
        stand_pos.x = clamp(stand_pos.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
        stand_pos.y = clamp(stand_pos.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
        self.pos = pygame.Vector2(stand_pos)
        self.update_rect()
        if (stand_pos - start_pos).length_squared() > 0:
            self.recent_move_dir = (stand_pos - start_pos).normalize()
        marks = min(RIFTBLADE_MARK_MAX, int(getattr(target, "design_rift_marks", 0)))
        strike_damage = float(
            math.floor(
                float(self.base_attack_damage)
                * RIFTBLADE_STRIKE_DAMAGE_RATIO
                + 1e-9
            )
        )
        target.take_damage(
            strike_damage,
            source=self,
            damage_type="design_physical_riftblade_slash",
            game_state=game_state,
        )
        if marks > 0:
            target.design_rift_marks = 0
            target.design_rift_mark_timer = 0.0
            target.design_rift_mark_owner_id = None
            target.design_rift_mark_angle = 0.0
            target.design_rift_mark_flash = 0.0
            true_damage = float(
                math.floor(
                    float(self.base_attack_damage)
                    * RIFTBLADE_MARK_TRUE_RATIO
                    + 1e-9
                )
            ) * marks
            target.take_damage(
                true_damage,
                source=self,
                damage_type="true_riftblade_mark",
                game_state=game_state,
                ignore_shields=True,
                ignore_damage_reductions=True,
            )
            spawn_damage_text(game_state, target, 0.0, text="刃痕%d" % marks, color=RIFTBLADE_WHITE_COLOR)
            self._riftblade_mark_burst(game_state, target)
        origin = self.design_rift_origin if self.design_rift_origin is not None else start_pos
        segment = {
            "start": pygame.Vector2(origin),
            "end": pygame.Vector2(target.pos),
            "life": RIFTBLADE_TRAIL_LIFETIME,
            "total": RIFTBLADE_TRAIL_LIFETIME,
            "exploded": False,
            "owner_id": self.owner_id,
        }
        game_state.setdefault("global_riftblade_segments", []).append(segment)
        self.design_rift_segments.append(segment)
        self.design_rift_strikes += 1
        # 刀光弧：在落点朝目标挥出一记银白近战弧
        strike_dir = target.pos - stand_pos
        if strike_dir.length_squared() == 0:
            strike_dir = random_unit_vector()
        strike_dir = strike_dir.normalize()
        game_state["melee_effects"].append(
            MeleeSwingEffect(
                stand_pos + strike_dir * (self.radius + 2),
                stand_pos + strike_dir * (self.get_current_attack_range() + 10),
                RIFTBLADE_WHITE_COLOR,
            )
        )
        # 命中目标：金色斩击冲击波（刃痕引爆另有纯白爆点）
        spawn_attack_impact(
            game_state, target.pos, RIFTBLADE_GOLD_COLOR,
            radius=20, thickness=3, burst_count=16,
        )
        spawn_attack_impact(
            game_state, target.pos, RIFTBLADE_DARK_COLOR,
            radius=12, thickness=2, burst_count=8,
        )

    def _riftblade_finish(self, game_state):
        """归位后所有刀痕炸裂：170%基础物理；刃痕每层+10%；多刀痕按85%乘算衰减，最低40%。"""
        if self.design_rift_origin is not None and self.alive:
            self.pos = pygame.Vector2(self.design_rift_origin)
            self.update_rect()
        self.design_rift_origin = None
        segments = [segment for segment in self.design_rift_segments if not segment.get("exploded")]
        hit_counts = {}
        scar_base = float(
            math.floor(
                float(self.base_attack_damage)
                * RIFTBLADE_SCAR_DAMAGE_RATIO
                + 1e-9
            )
        )
        for segment in segments:
            segment["exploded"] = True
            segment["life"] = min(segment["life"], 0.55)
            segment["total"] = max(0.01, segment["life"])
            if game_state is not None:
                game_state["beam_events"].append(
                    BeamEvent(segment["start"], segment["end"], RIFTBLADE_WHITE_COLOR)
                )
                spawn_attack_impact(
                    game_state,
                    (segment["start"] + segment["end"]) * 0.5,
                    RIFTBLADE_WHITE_COLOR,
                    radius=30, thickness=3, burst_count=18,
                )
            for victim in get_targetables(game_state):
                if not victim.alive or victim.owner_id == self.owner_id:
                    continue
                if distance_point_to_segment(victim.pos, segment["start"], segment["end"]) > RIFTBLADE_EXPLODE_RADIUS + getattr(victim, "radius", 0.0):
                    continue
                hits = hit_counts.get(id(victim), 0)
                hit_counts[id(victim)] = hits + 1
                marks = min(
                    RIFTBLADE_MARK_MAX,
                    int(getattr(victim, "design_rift_marks", 0)),
                )
                decay = max(
                    RIFTBLADE_EXPLODE_DECAY_MIN,
                    RIFTBLADE_EXPLODE_DECAY ** hits,
                )
                scar_damage = float(
                    math.floor(
                        scar_base
                        * (1.0 + marks * RIFTBLADE_MARK_EXPLODE_BONUS)
                        * decay
                        + 1e-9
                    )
                )
                victim.take_damage(
                    scar_damage,
                    source=self,
                    damage_type="design_physical_riftblade_burst",
                    game_state=game_state,
                )
        if game_state is not None:
            game_state["global_riftblade_flash"] = max(
                game_state.get("global_riftblade_flash", 0.0), 0.18
            )
        self.design_rift_segments = []
        self.design_rift_queue = []
        self.design_rift_timer = 0.0
        self.design_rift_step = 0.0

    # ---------------- 146 誓盾守卫：誓约链接 / 誓约护盾 / 誓约层数 ----------------
    def oath_transfer_room(self, game_state):
        """本自然秒还能从队友身上接过多少伤害（上限为自身最大生命的 12%/秒）。"""
        now = float(game_state.get("elapsed_time", 0.0)) if game_state is not None else 0.0
        current_second = float(math.floor(now))
        if current_second != float(self.design_oath_window_start):
            self.design_oath_window_start = current_second
            self.design_oath_window_used = 0.0
        cap = float(
            math.floor(self.max_hp * OATH_TRANSFER_CAP_RATIO + 1e-9)
        )
        return max(0.0, cap - self.design_oath_window_used)

    def apply_oath_move_bonus(self):
        if self._oath_base_move_speed is None:
            self._oath_base_move_speed = self.move_speed
        self.move_speed = self._oath_base_move_speed * (1.0 + OATH_STACK_MOVE * self.design_oath_stacks)

    def receive_oath_transfer(self, amount, source=None, damage_type="basic", game_state=None):
        """146 誓盾守卫：接过队友转移来的伤害——记额度，再按自身减伤/护盾规则承受。"""
        if amount <= 0 or not self.alive:
            return
        self.design_oath_window_used += amount
        if self._oath_transfer_incoming:
            return
        self._oath_transfer_incoming = True
        try:
            self.take_damage(amount, source=source, damage_type=damage_type, game_state=game_state)
        finally:
            self._oath_transfer_incoming = False
        if game_state is not None:
            self.design_oath_flash = max(self.design_oath_flash, 0.18)
            self.design_oath_transfer_flash = max(self.design_oath_transfer_flash, 0.28)
            spawn_attack_impact(
                game_state, self.pos, OATH_TRANSFER_COLOR,
                radius=24, thickness=3, burst_count=14,
            )
            spawn_attack_impact(
                game_state, self.pos, OATH_HILITE_COLOR,
                radius=34, thickness=2, burst_count=10,
            )
            spawn_damage_text(game_state, self, 0.0, text="誓约 -%d" % round(amount), color=OATH_HILITE_COLOR)

    def begin_oath_ward(self, game_state):
        """146 誓盾守卫【誓盾共鸣】：有队友时链接最近2人并嘲讽；无队友时35%盾+3秒40%减伤。"""
        self.design_oath_flash = 0.45
        allies = [
            unit
            for unit in game_state.get("characters", [])
            if unit.alive and unit is not self and unit.owner_id == self.owner_id
        ]
        allies.sort(key=lambda unit: (unit.pos - self.pos).length_squared())
        was_linked = bool(self.design_oath_link_timer > 0 and self.design_oath_linked_ids)
        active_linked = []
        if was_linked:
            by_id = {unit.id: unit for unit in allies}
            active_linked = [
                by_id[linked_id]
                for linked_id in self.design_oath_linked_ids
                if linked_id in by_id
            ]
        if active_linked:
            linked = active_linked
        else:
            linked = allies[:OATH_LINK_MAX_ALLIES]
        if not linked:
            # 无友方：若之前仍有链接则先断开结算，再进入单人自保
            if was_linked:
                self.end_oath_link(game_state)
            solo_shield = float(
                math.floor(self.max_hp * OATH_SOLO_SHIELD_RATIO + 1e-9)
            )
            # 单人护盾不可叠加：刷新自身护盾值，不追加层数
            self.true_shield = max(float(self.true_shield), solo_shield)
            self.design_oath_solo_timer = OATH_SOLO_DURATION
            self.design_oath_link_timer = 0.0
            self.design_oath_linked_ids = []
            spawn_attack_impact(game_state, self.pos, OATH_HILITE_COLOR, radius=38, thickness=4, burst_count=22)
            spawn_attack_impact(game_state, self.pos, OATH_COLOR, radius=48, thickness=3, burst_count=18)
            spawn_attack_impact(game_state, self.pos, (255, 248, 224), radius=58, thickness=2, burst_count=12)
            return True
        fresh_link = not was_linked or not active_linked
        if fresh_link:
            self.design_oath_window_start = -999.0
            self.design_oath_window_used = 0.0
        for ally in linked:
            ally.design_oath_guard_id = self.id
            ally.design_oath_protect_timer = OATH_LINK_DURATION
        self.design_oath_linked_ids = [ally.id for ally in linked]
        self.design_oath_link_timer = OATH_LINK_DURATION
        self.design_oath_solo_timer = 0.0
        # 起手嘲讽：把压力拉到自己身上
        for enemy in get_targetables(game_state):
            if not enemy.alive or enemy.owner_id == self.owner_id:
                continue
            if (enemy.pos - self.pos).length() > OATH_TAUNT_RADIUS + getattr(enemy, "radius", 0.0):
                continue
            enemy.design_taunt_timer = max(getattr(enemy, "design_taunt_timer", 0.0), OATH_TAUNT_DURATION)
            enemy.design_taunt_owner_id = self.owner_id
            enemy.design_taunt_target_id = self.id
        self.design_oath_slam_flash = 0.4
        spawn_attack_impact(game_state, self.pos, OATH_COLOR, radius=52, thickness=4, burst_count=28)
        spawn_attack_impact(game_state, self.pos, OATH_HILITE_COLOR, radius=38, thickness=3, burst_count=20)
        spawn_attack_impact(game_state, self.pos, (188, 166, 132), radius=66, thickness=2, burst_count=18)
        game_state["shake_timer"] = max(game_state.get("shake_timer", 0.0), 0.14)
        game_state["shake_magnitude"] = max(game_state.get("shake_magnitude", 0.0), 5.0)
        for ally in linked:
            game_state["beam_events"].append(BeamEvent(self.pos, ally.pos, OATH_HILITE_COLOR))
        return True

    def end_oath_link(self, game_state):
        """链接结束：解除保护，按誓约层数每层回复2.5%最大生命（向下取整）并清空层数。"""
        stacks = self.design_oath_stacks
        if game_state is not None:
            for unit in game_state.get("characters", []):
                if getattr(unit, "design_oath_guard_id", None) == self.id:
                    unit.design_oath_guard_id = None
                    unit.design_oath_protect_timer = 0.0
        self.design_oath_linked_ids = []
        self.design_oath_link_timer = 0.0
        self.design_oath_stacks = 0
        self.design_oath_transfer_accum = 0.0
        self.apply_oath_move_bonus()
        if stacks > 0 and self.alive:
            heal_amount = float(
                math.floor(
                    self.max_hp * OATH_STACK_HEAL_RATIO * stacks + 1e-9
                )
            )
            self.heal(heal_amount)
            if game_state is not None:
                spawn_damage_text(game_state, self, 0.0, text="+%d" % round(heal_amount), color=OATH_HILITE_COLOR)
                spawn_attack_impact(game_state, self.pos, OATH_COLOR, radius=38, thickness=4, burst_count=22)
                spawn_attack_impact(game_state, self.pos, OATH_HILITE_COLOR, radius=50, thickness=3, burst_count=18)
                spawn_attack_impact(game_state, self.pos, (255, 244, 206), radius=62, thickness=2, burst_count=12)

    def update_oath(self, dt, game_state):
        if self.design_oath_flash > 0:
            self.design_oath_flash = max(0.0, self.design_oath_flash - dt)
        if self.design_oath_transfer_flash > 0:
            self.design_oath_transfer_flash = max(
                0.0, self.design_oath_transfer_flash - dt
            )
        if self.design_oath_slam_flash > 0:
            self.design_oath_slam_flash = max(
                0.0, self.design_oath_slam_flash - dt
            )
        if self.design_oath_solo_timer > 0:
            self.design_oath_solo_timer = max(0.0, self.design_oath_solo_timer - dt)
        # 被保护的一方：守卫阵亡或计时结束即解除
        if self.design_oath_guard_id is not None:
            self.design_oath_protect_timer = max(0.0, self.design_oath_protect_timer - dt)
            guard_alive = True
            if game_state is not None:
                guard_alive = any(
                    unit.alive and unit.id == self.design_oath_guard_id for unit in game_state.get("characters", [])
                )
            if self.design_oath_protect_timer <= 0 or not guard_alive:
                self.design_oath_guard_id = None
                self.design_oath_protect_timer = 0.0
        # 守卫自身：链接计时 + 结束结算
        if self.job_name == OATHWARDEN_JOB_NAME and self.design_oath_link_timer > 0:
            self.design_oath_link_timer = max(0.0, self.design_oath_link_timer - dt)
            if self.design_oath_link_timer == 0:
                self.end_oath_link(game_state)

    # ---------------- 147 圣咏医师：圣咏领域 / 余音池 / 余音回响 ----------------
    def hymn_choir_stacks(self, game_state=None):
        """合唱共鸣层数：存活同队友方（含自身）计数，最少1、最多4。"""
        if game_state is None:
            return max(1, min(HYMN_CHORUS_MAX_ALLY, int(self.design_hymn_choir_stacks or 1)))
        allies = sum(
            1
            for unit in game_state.get("characters", [])
            if unit.alive and unit.owner_id == self.owner_id
        )
        return max(1, min(HYMN_CHORUS_MAX_ALLY, allies))

    def hymn_heal_multiplier(self, game_state=None):
        """【合唱共鸣】：场上每有 1 名同队友方（含自身）+10% 治疗与法伤，最多 +40%。"""
        stacks = self.hymn_choir_stacks(game_state)
        self.design_hymn_choir_stacks = stacks
        return 1.0 + HYMN_CHORUS_PER_ALLY * stacks

    def hymn_gain_heal_mp(self, healed, reason="healing"):
        # 新充能体系：治疗/回声/领域持续回复均不充能；仅普攻结算完成后+8。
        return

    def hymn_apply_heal(self, target, healed, game_state=None, nominal=None):
        """147 圣咏医师：一次直接治疗结算后登记【余音回响】（2.5秒后50%原始治疗量，快照增益）。"""
        if target is None or not getattr(target, "alive", False):
            return
        original = nominal if nominal is not None else healed
        original = float(max(0.0, original or 0.0))
        original = float(math.floor(original + 1e-9))
        if original > 0 and hasattr(target, "design_hymn_echo_queue"):
            echo_amount = float(
                math.floor(original * HYMN_ECHO_RATIO + 1e-9)
            )
            if echo_amount > 0:
                target.design_hymn_echo_queue.append(
                    [HYMN_ECHO_DELAY, echo_amount, HYMN_ECHO_DELAY]
                )
        if game_state is not None:
            spawn_attack_impact(game_state, target.pos, HYMN_HILITE_COLOR, radius=12, thickness=2, burst_count=7)
            spawn_attack_impact(game_state, target.pos, HYMN_COLOR, radius=18, thickness=1, burst_count=5)

    def begin_hymn_domain(self, game_state):
        """147 圣咏医师【圣咏领域】：全体同队友方 8 秒内持续回血、30% 受伤延迟到结束清算、伤害 +12%。"""
        allies = [
            unit
            for unit in game_state.get("characters", [])
            if unit.alive and unit.owner_id == self.owner_id
        ]
        self.design_hymn_domain_timer = HYMN_DOMAIN_DURATION
        self.design_hymn_heal_tick = 0.0
        self.design_hymn_choir_stacks = self.hymn_choir_stacks(game_state)
        for ally in allies:
            ally.design_hymn_ally_timer = HYMN_DOMAIN_DURATION
            game_state["beam_events"].append(BeamEvent(self.pos, ally.pos, HYMN_COLOR))
            spawn_attack_impact(game_state, ally.pos, HYMN_HILITE_COLOR, radius=16, thickness=2, burst_count=8)
        spawn_attack_impact(game_state, self.pos, HYMN_HILITE_COLOR, radius=54, thickness=4, burst_count=30)
        spawn_attack_impact(game_state, self.pos, HYMN_COLOR, radius=76, thickness=3, burst_count=22)
        spawn_attack_impact(game_state, self.pos, (255, 248, 222), radius=96, thickness=2, burst_count=16)
        return True

    def settle_hymn_pool(self, game_state):
        """领域结束：按原始伤害类型逐池清算（真伤穿盾；物/法按正常护盾与类型结算）。"""
        pool_total = float(self.design_hymn_pool)
        pools = dict(self.design_hymn_pool_by_type)
        self.design_hymn_pool = 0.0
        self.design_hymn_pool_by_type = {}
        if pool_total <= 0 or not self.alive:
            return
        if not pools:
            # 兼容旧字段直接写入：无类型信息时按终章真伤处理
            pools = {"true_hymn_requiem": pool_total}
        self.design_hymn_settling = True
        try:
            for damage_type, amount in pools.items():
                if amount <= 0 or not self.alive:
                    continue
                pool_true = str(damage_type).startswith("true_")
                self.take_damage(
                    float(amount),
                    source=None,
                    damage_type=damage_type,
                    game_state=game_state,
                    ignore_shields=pool_true,
                    ignore_damage_reductions=pool_true,
                    force_floor=True,
                )
        finally:
            self.design_hymn_settling = False
        if game_state is not None:
            spawn_attack_impact(game_state, self.pos, HYMN_POOL_COLOR, radius=38, thickness=4, burst_count=24)
            spawn_attack_impact(game_state, self.pos, (236, 92, 72), radius=52, thickness=3, burst_count=18)
            spawn_attack_impact(game_state, self.pos, HYMN_HILITE_COLOR, radius=66, thickness=1, burst_count=10)
            spawn_damage_text(game_state, self, 0.0, text="终章 %d" % round(pool_total), color=HYMN_POOL_COLOR)

    def update_hymn(self, dt, game_state):
        if self.design_hymn_pool_flash > 0:
            self.design_hymn_pool_flash = max(
                0.0, self.design_hymn_pool_flash - dt
            )
        if self.job_name == HYMN_JOB_NAME:
            self.design_hymn_choir_stacks = self.hymn_choir_stacks(game_state)
        # 余音回响：延迟治疗逐笔到期
        if self.design_hymn_echo_queue:
            remaining_echo = []
            for entry in self.design_hymn_echo_queue:
                entry[0] -= dt
                if entry[0] <= 0:
                    if self.alive:
                        echo_amount = float(
                            math.floor(max(0.0, entry[1]) + 1e-9)
                        )
                        echo_healed = self.heal(echo_amount)
                        if game_state is not None:
                            spawn_attack_impact(game_state, self.pos, HYMN_POOL_COLOR, radius=13, thickness=2, burst_count=8)
                            spawn_damage_text(game_state, self, 0.0, text="+%d" % round(echo_amount), color=HYMN_HILITE_COLOR)
                else:
                    remaining_echo.append(entry)
            self.design_hymn_echo_queue = remaining_echo
        # 领域：发起者每秒为全体同队回血
        if self.design_hymn_domain_timer > 0:
            self.design_hymn_domain_timer = max(0.0, self.design_hymn_domain_timer - dt)
            self.design_hymn_heal_tick += dt
            while self.design_hymn_heal_tick >= 1.0:
                self.design_hymn_heal_tick -= 1.0
                choir_multiplier = self.hymn_heal_multiplier(game_state)
                for ally in game_state.get("characters", []) if game_state is not None else []:
                    if not ally.alive or ally.owner_id != self.owner_id:
                        continue
                    if getattr(ally, "design_banished", False):
                        continue
                    heal_amount = float(
                        math.floor(
                            ally.max_hp
                            * HYMN_DOMAIN_HEAL_RATIO
                            * choir_multiplier
                            + 1e-9
                        )
                    )
                    domain_healed = ally.heal(heal_amount)
                    # 领域持续回血属于直接治疗：可登记余音（余音本身不会再触发余音）
                    self.hymn_apply_heal(
                        ally, domain_healed, game_state, nominal=heal_amount
                    )
                    if game_state is not None:
                        spawn_attack_impact(game_state, ally.pos, HYMN_COLOR, radius=14, thickness=2, burst_count=8)
        # 领域结束时由发起者统一触发其他成员的结算（成员自身计时器同步清零，避免重复）
        if (
            self.job_name == HYMN_JOB_NAME
            and self.design_hymn_domain_timer <= 0
            and game_state is not None
        ):
            for ally in game_state.get("characters", []):
                if ally is self or ally.owner_id != self.owner_id:
                    continue
                if ally.design_hymn_ally_timer > 0:
                    ally.design_hymn_ally_timer = 0.0
                if ally.design_hymn_pool > 0 or ally.design_hymn_pool_by_type:
                    ally.settle_hymn_pool(game_state)
        # 领域成员：计时结束 → 清算余音池
        if self.design_hymn_ally_timer > 0:
            self.design_hymn_ally_timer = max(0.0, self.design_hymn_ally_timer - dt)
            if self.design_hymn_ally_timer < 1e-9:
                self.design_hymn_ally_timer = 0.0
                if self.design_hymn_pool > 0 or self.design_hymn_pool_by_type:
                    self.settle_hymn_pool(game_state)

    # ---------------- 148 双相刺影：影相 / 刃相 / 双相共振 ----------------
    def twin_shadow_active(self):
        return self.design_twin_pose == "shadow" or self.design_twin_resonance_timer > 0

    def twin_blade_active(self):
        return self.design_twin_pose == "blade" or self.design_twin_resonance_timer > 0

    def twin_switch_pose(self):
        self.design_twin_pose = "blade" if self.design_twin_pose == "shadow" else "shadow"
        return self.design_twin_pose

    def apply_twin_blade_mark(self, target, game_state=None):
        """148 双相刺影【刃相/共振】：普攻命中叠 1 层【刃痕】（最多 5 层，5 秒刷新）。"""
        if target is None or not getattr(target, "alive", False):
            return
        if not hasattr(target, "design_twin_blade_marks"):
            return
        if not self.twin_blade_active():
            return
        target.design_twin_blade_marks = min(TWINSHADE_MARK_MAX, int(target.design_twin_blade_marks) + 1)
        target.design_twin_blade_mark_timer = TWINSHADE_MARK_DURATION
        target.design_twin_blade_mark_owner_id = self.owner_id
        if game_state is not None:
            spawn_attack_impact(game_state, target.pos, TWINSHADE_BLADE_COLOR, radius=8, thickness=2, burst_count=4)

    def twin_apply_shadow_true(self, target, game_state=None):
        """影相/共振命中：3%目标当前生命真实伤害；上限550%基础攻击力；向下取整并穿盾。"""
        if target is None or not getattr(target, "alive", False):
            return 0.0
        if not self.twin_shadow_active():
            return 0.0
        cap = float(
            math.floor(
                float(self.base_attack_damage)
                * TWINSHADE_SHADOW_TRUE_CAP_RATIO
                + 1e-9
            )
        )
        true_damage = min(
            cap,
            float(
                math.floor(
                    max(0.0, float(getattr(target, "hp", 0.0)))
                    * TWINSHADE_SHADOW_TRUE_RATIO
                    + 1e-9
                )
            ),
        )
        if true_damage <= 0:
            return 0.0
        target.take_damage(
            true_damage,
            source=self,
            damage_type="true_twin_shadow",
            game_state=game_state,
            ignore_shields=True,
            ignore_damage_reductions=True,
            force_floor=True,
        )
        if game_state is not None:
            # 暗紫能量裂隙 + 血色微光
            for angle in (0.55, 2.15, 3.75):
                direction = pygame.Vector2(math.cos(angle), math.sin(angle))
                game_state["beam_events"].append(
                    BeamEvent(
                        target.pos - direction * 26.0,
                        target.pos + direction * 26.0,
                        TWINSHADE_SHADOW_COLOR,
                    )
                )
            spawn_attack_impact(game_state, target.pos, (186, 54, 92), radius=14, thickness=2, burst_count=8)
            spawn_damage_text(
                game_state, target, 0.0,
                text="真伤 %d" % round(true_damage),
                color=TWINSHADE_SHADOW_COLOR,
            )
        return true_damage

    def twin_apply_pose_on_hit(self, target, game_state=None):
        """148 双相刺影：普攻命中→影相真伤→刃相叠层；共振两者同时生效。"""
        self.twin_apply_shadow_true(target, game_state)
        if target is not None and getattr(target, "alive", False) and self.twin_blade_active():
            self.apply_twin_blade_mark(target, game_state)

    def begin_twin_pose(self, game_state):
        """148 双相刺影【双相轮舞】：最近敌人、突进≤40、3段50%基础物伤（每段影相真伤）、切姿态、共振6秒。"""
        target = select_nearest_enemy(self, game_state["characters"])
        if target is None:
            return False
        direction = target.pos - self.pos
        if direction.length_squared() == 0:
            direction = random_unit_vector()
        direction = direction.normalize()
        start_pos = pygame.Vector2(self.pos)
        gap = max(0.0, (target.pos - self.pos).length() - (target.radius + self.radius + 8.0))
        landing = self.pos + direction * min(gap, TWINSHADE_DASH_DISTANCE)
        landing.x = clamp(landing.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
        landing.y = clamp(landing.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
        self.pos = pygame.Vector2(landing)
        self.update_rect()
        self.recent_move_dir = direction
        # 起手：紫黑与银白交织残影、交叉刃痕
        game_state["melee_effects"].append(MeleeSwingEffect(start_pos, landing, TWINSHADE_SHADOW_COLOR))
        game_state["melee_effects"].append(MeleeSwingEffect(start_pos, landing, TWINSHADE_BLADE_COLOR))
        game_state["beam_events"].append(BeamEvent(start_pos, landing, TWINSHADE_SHADOW_COLOR))
        game_state["beam_events"].append(BeamEvent(start_pos, landing, TWINSHADE_BLADE_COLOR))
        game_state["shake_timer"] = max(game_state.get("shake_timer", 0.0), 0.10)
        game_state["shake_magnitude"] = max(game_state.get("shake_magnitude", 0.0), 4.0)
        flurry_damage = float(self.base_attack_damage) * TWINSHADE_DASH_RATIO
        for hit_index in range(TWINSHADE_DASH_HITS):
            if not target.alive:
                break
            hit_color = (
                TWINSHADE_SHADOW_COLOR
                if hit_index == 0
                else TWINSHADE_BLADE_COLOR if hit_index == 1
                else (214, 198, 240)
            )
            target.take_damage(
                flurry_damage,
                source=self,
                damage_type="design_physical_twin_flurry",
                game_state=game_state,
            )
            # 斩击光影：前两段暗影/刃光，第三段双色X交汇
            swing_angle = (-28.0, 28.0, 0.0)[hit_index]
            slash_dir = (target.pos - self.pos)
            if slash_dir.length_squared() == 0:
                slash_dir = direction
            slash_dir = slash_dir.normalize()
            game_state["melee_effects"].append(
                MeleeSwingEffect(
                    self.pos + slash_dir.rotate(swing_angle) * (self.radius + 2),
                    self.pos + slash_dir.rotate(swing_angle) * (self.radius + 34),
                    hit_color,
                )
            )
            spawn_attack_impact(game_state, target.pos, hit_color, radius=14, thickness=2, burst_count=8)
            if hit_index == 2:
                for cross_angle in (0.78, -0.78):
                    cross_dir = pygame.Vector2(math.cos(cross_angle), math.sin(cross_angle))
                    game_state["beam_events"].append(
                        BeamEvent(
                            target.pos - cross_dir * 34.0,
                            target.pos + cross_dir * 34.0,
                            (214, 198, 240),
                        )
                    )
            # 影相/共振的每段真实伤害在物理斩击之后结算；刃相不触发
            if target.alive:
                self.twin_apply_shadow_true(target, game_state)
        pose = self.twin_switch_pose()
        self.design_twin_resonance_timer = TWINSHADE_RESONANCE_DURATION
        self.design_twin_afterimage_timer = 0.45
        # 姿态切换：紫银双色冲击波 + 交叉刃痕
        for switch_angle in (0.0, math.pi * 0.5):
            switch_dir = pygame.Vector2(math.cos(switch_angle), math.sin(switch_angle))
            game_state["beam_events"].append(
                BeamEvent(
                    self.pos - switch_dir * 42.0,
                    self.pos + switch_dir * 42.0,
                    TWINSHADE_SHADOW_COLOR if pose == "blade" else TWINSHADE_BLADE_COLOR,
                )
            )
        spawn_attack_impact(game_state, self.pos, TWINSHADE_SHADOW_COLOR, radius=34, thickness=4, burst_count=24)
        spawn_attack_impact(game_state, self.pos, TWINSHADE_BLADE_COLOR, radius=22, thickness=3, burst_count=18)
        game_state["beam_events"].append(
            BeamEvent(start_pos, landing, TWINSHADE_BLADE_COLOR if pose == "blade" else TWINSHADE_SHADOW_COLOR)
        )
        spawn_attack_impact(game_state, target.pos, (214, 198, 240), radius=20, thickness=2, burst_count=12)
        return True

    def update_twin(self, dt, game_state):
        if self.design_twin_afterimage_timer > 0:
            self.design_twin_afterimage_timer = max(0.0, self.design_twin_afterimage_timer - dt)
        if self.design_twin_resonance_timer > 0:
            self.design_twin_resonance_timer = max(0.0, self.design_twin_resonance_timer - dt)
            if self.design_twin_resonance_timer == 0:
                self.design_twin_afterimage_timer = 0.45
                if game_state is not None:
                    spawn_attack_impact(game_state, self.pos, TWINSHADE_SHADOW_COLOR, radius=22, thickness=3, burst_count=14)
        if self.design_twin_blade_mark_timer > 0:
            self.design_twin_blade_mark_timer = max(0.0, self.design_twin_blade_mark_timer - dt)
            if self.design_twin_blade_mark_timer == 0:
                self.design_twin_blade_marks = 0
                self.design_twin_blade_mark_owner_id = None

    def get_rites_base_max_hp(self):
        """143 当前基础最大生命值（未叠生命增幅）；首次使用时以当前上限初始化。"""
        if self.design_rites_base_max_hp <= 0:
            self.design_rites_base_max_hp = float(self.max_hp)
        return float(self.design_rites_base_max_hp)

    def get_rites_life_bonus(self):
        """143 生命增幅：每层+0.5%，全局最多+50%（主动最多40层=+20%）。"""
        return min(
            RESURGENT_MAX_LIFE_BONUS,
            max(0, int(self.design_rites_life_stacks)) * RESURGENT_LIFE_STACK_RATIO,
        )

    def refresh_rites_max_hp(self):
        """按当前基础最大生命与生命增幅重算上限；当前生命不因主动增幅额外回复。"""
        base = max(1.0, math.floor(self.get_rites_base_max_hp()))
        self.max_hp = max(
            1.0,
            float(
                math.floor(
                    base * (1.0 + self.get_rites_life_bonus()) + 1e-9
                )
            ),
        )
        if self.hp > self.max_hp:
            self.hp = self.max_hp

    def add_rites_shield(self, amount, duration=RESURGENT_SHIELD_DURATION):
        """143 葬仪护盾：可叠加、重复获得刷新持续时间；到期全部消失。"""
        if self.design_rites_shield_timer <= 0:
            self.design_rites_shield_hp = 0.0
        amount = float(math.floor(max(0.0, float(amount)) + 1e-9))
        if amount <= 0:
            return
        self.design_rites_shield_hp += amount
        self.true_shield = float(getattr(self, "true_shield", 0.0)) + amount
        self.design_rites_shield_timer = max(
            self.design_rites_shield_timer,
            float(duration),
        )

    def apply_rites_team_support(self, game_state):
        """143 复活团队辅助：90范围内其他友方恢复100%基础攻击力并+10%伤害3秒。"""
        if game_state is None:
            return
        heal_amount = float(
            math.floor(
                float(self.base_attack_damage) * RESURGENT_TEAM_HEAL_RATIO
                + 1e-9
            )
        )
        for ally in list(get_targetables(game_state)):
            if ally is self or not getattr(ally, "alive", False):
                continue
            if getattr(ally, "owner_id", None) != self.owner_id:
                continue
            ally_pos = getattr(ally, "pos", None)
            if ally_pos is None:
                continue
            if (ally_pos - self.pos).length() > RESURGENT_BURST_RADIUS + getattr(ally, "radius", 0.0):
                continue
            if hasattr(ally, "heal"):
                ally.heal(heal_amount)
            ally.design_rites_team_buff_timer = max(
                getattr(ally, "design_rites_team_buff_timer", 0.0),
                RESURGENT_TEAM_BUFF_DURATION,
            )

    def revive_as_rites(self, game_state=None):
        """143 不死葬仪者：五次复活——基础最大生命减半、按新上限70%复活、清负面+1秒无敌，
        并依次解锁永久强化（攻击 / 攻速 / 吸血 / 普攻真伤 / 受伤-80%），同时辅助周围友方。"""
        self.design_rites_revives += 1
        stage = self.design_rites_revives
        base = self.get_rites_base_max_hp()
        self.design_rites_base_max_hp = float(
            max(1.0, math.floor(base * RESURGENT_HP_HALVE + 1e-9))
        )
        self.refresh_rites_max_hp()
        self.hp = float(
            max(
                1.0,
                math.floor(
                    self.max_hp * RESURGENT_REVIVE_HP_RATIO + 1e-9
                ),
            )
        )
        self.alive = True
        self.clear_negative_states()
        self.design_rites_invuln_timer = RESURGENT_REVIVE_INVULN
        self.control_immunity_timer = max(
            self.control_immunity_timer, RESURGENT_REVIVE_INVULN
        )
        if stage == 1:
            self.design_rites_attack_bonus = RESURGENT_ATK_BONUS
        elif stage == 2:
            self.design_rites_haste = RESURGENT_HASTE
        elif stage == 3:
            self.design_rites_lifesteal = RESURGENT_LIFESTEAL
        elif stage == 4:
            self.design_rites_true_bonus = RESURGENT_TRUE_BONUS
        elif stage >= 5:
            self.design_rites_reduction = RESURGENT_LAST_REDUCTION
        if game_state is not None:
            game_state["beam_events"].append(BeamEvent(self.pos + pygame.Vector2(0, -50), self.pos, RESURGENT_COLOR))
            spawn_attack_impact(game_state, self.pos, RESURGENT_COLOR, radius=30, thickness=4, burst_count=22)
            spawn_damage_text(game_state, self, 0.0, text=f"葬仪 {stage}", color=RESURGENT_COLOR)
            game_state["shake_timer"] = max(game_state.get("shake_timer", 0.0), 0.16)
            game_state["shake_magnitude"] = max(game_state.get("shake_magnitude", 0.0), 6.0)
            self.apply_rites_team_support(game_state)

    def update_rites(self, dt, game_state):
        """143 不死葬仪者：复活无敌计时。"""
        if self.design_rites_invuln_timer > 0:
            self.design_rites_invuln_timer = max(0.0, self.design_rites_invuln_timer - dt)
        if self.design_rites_shield_timer > 0:
            self.design_rites_shield_timer = max(
                0.0, self.design_rites_shield_timer - dt
            )
            if self.design_rites_shield_timer == 0:
                self.true_shield = max(
                    0.0,
                    float(getattr(self, "true_shield", 0.0))
                    - self.design_rites_shield_hp,
                )
                self.design_rites_shield_hp = 0.0
        if self.design_rites_team_buff_timer > 0:
            self.design_rites_team_buff_timer = max(
                0.0, self.design_rites_team_buff_timer - dt
            )

    def update_damocles(self, dt, game_state):
        """142 审判悬剑者：悬剑 15 秒计时，超时则该敌人本场不再被标记。"""
        if self.design_damocles_timer <= 0:
            return
        self.design_damocles_timer = max(0.0, self.design_damocles_timer - dt)
        if self.design_damocles_timer == 0 and not self.design_damocles_armed:
            self.design_damocles_failed = True
            self.design_damocles_accum = 0.0
            # 超时消失：目标本场永久残留 2% 伤害加深。
            self.design_damocles_residual_bonus += VERDICT_RESIDUAL_TIMEOUT_BONUS

    def update_verdict(self, dt, game_state):
        """142 审判悬剑者：加速审判的增伤窗口计时。"""
        if self.design_verdict_timer > 0:
            self.design_verdict_timer = max(0.0, self.design_verdict_timer - dt)
            if self.design_verdict_timer == 0:
                self.design_verdict_target_id = None
            if self.design_verdict_timer == 0:
                self.design_verdict_target_id = None

    def update_jurist(self, dt, game_state):
        """141 蓝律巫祝：蓝律层数与禁蓝计时。"""
        if self.design_jurist_timer > 0:
            self.design_jurist_timer = max(0.0, self.design_jurist_timer - dt)
            if self.design_jurist_timer == 0:
                self.design_jurist_stacks = 0
                self.design_jurist_owner_id = None
        if self.design_jurist_ban_timer > 0:
            self.design_jurist_ban_timer = max(0.0, self.design_jurist_ban_timer - dt)

    def update_conduit(self, dt, game_state):
        """140 蓝脉导体：溢流注入闪光计时。"""
        if self.design_conduit_glow > 0:
            self.design_conduit_glow = max(0.0, self.design_conduit_glow - dt)

    def get_aether_gap_bonus(self):
        """139 虚蓝咒士【枯竭回响】：MP 缺失比例 × 40%（空蓝 +40%）。"""
        if self.job_name != AETHER_JOB_NAME:
            return 0.0
        missing_ratio = 1.0 - clamp(self.mp / max(1.0, self.max_mp), 0.0, 1.0)
        return missing_ratio * AETHER_GAP_DAMAGE_MAX

    def add_aether_charge(self, amount):
        """139 虚蓝咒士：主动充能整数累积，上限100。"""
        if self.job_name != AETHER_JOB_NAME:
            return
        self.design_aether_charge = min(
            AETHER_SKILL_CHARGE_MAX,
            float(self.design_aether_charge) + float(amount),
        )

    def apply_aether_resist_shred(self):
        """139 虚蓝咒士【法力倾泻】：法抗降低0.15，持续3秒；不叠加，重复只刷新时长；最低0。"""
        if not self.alive:
            return
        if self.design_aether_shred_timer > 0 and self.design_aether_shred_amount > 0:
            self.design_aether_shred_timer = AETHER_RESIST_SHRED_DURATION
            return
        if self.design_aether_shred_amount > 0 and self.design_aether_shred_timer <= 0:
            self.spell_resistance += self.design_aether_shred_amount
            self.design_aether_shred_amount = 0.0
        current = max(0.0, float(self.spell_resistance))
        amount = min(AETHER_RESIST_SHRED, current)
        if amount <= 0:
            return
        self.spell_resistance = current - amount
        self.design_aether_shred_amount = amount
        self.design_aether_shred_timer = AETHER_RESIST_SHRED_DURATION

    def update_aether(self, dt, game_state):
        """139 虚蓝咒士：冷却/断蓝/每秒护体额度刷新；法抗削减计时（兼容目标为Aether）。"""
        self.design_aether_absorb_timer -= dt
        if self.design_aether_absorb_timer <= 0:
            self.design_aether_absorb_timer = 1.0
            self.design_aether_absorb_second = 0.0
        if self.design_aether_regen_lock > 0:
            self.design_aether_regen_lock = max(0.0, self.design_aether_regen_lock - dt)
        if self.design_aether_drain_cd > 0:
            self.design_aether_drain_cd = max(0.0, self.design_aether_drain_cd - dt)
        if self.design_aether_shred_timer > 0:
            self.design_aether_shred_timer = max(
                0.0, self.design_aether_shred_timer - dt
            )
            if (
                self.design_aether_shred_timer <= 0
                and self.design_aether_shred_amount > 0
            ):
                self.spell_resistance += self.design_aether_shred_amount
                self.design_aether_shred_amount = 0.0

    def is_spellblade(self):
        return self.job_name == SPELLBLADE_JOB
    def spellblade_current_kind(self):
        """71 魔剑士【三相轮转】：法术 → 物理 → 真实 循环。"""
        step = int(getattr(self, "design_spellblade_step", 0)) % len(SPELLBLADE_CYCLE_KINDS)
        return SPELLBLADE_CYCLE_KINDS[step]

    def spellblade_advance_cycle(self):
        self.design_spellblade_step = (int(getattr(self, "design_spellblade_step", 0)) + 1) % len(SPELLBLADE_CYCLE_KINDS)

    def spellblade_damage_multiplier(self):
        runes = min(SPELLBLADE_RUNE_MAX, int(getattr(self, "design_spellblade_runes", 0)))
        return 1.0 + runes * SPELLBLADE_RUNE_DAMAGE_PER

    def spellblade_kind_multiplier(self):
        """【三相轮转】：真实属性那一刀额外 ×1.3（体现切坦身份）。"""
        if self.spellblade_current_kind() == "true":
            return 1.0 + SPELLBLADE_TRUE_KIND_DAMAGE_BONUS
        return 1.0

    def add_spellblade_rune(self, amount=1, game_state=None):
        """71 魔剑士【符文共鸣】：命中叠符文（上限 15 层，6 秒刷新）。"""
        before = int(getattr(self, "design_spellblade_runes", 0))
        self.design_spellblade_runes = min(SPELLBLADE_RUNE_MAX, before + max(0, int(amount)))
        self.design_spellblade_rune_timer = SPELLBLADE_RUNE_DURATION
        if self.design_spellblade_runes > before and self.design_spellblade_runes >= SPELLBLADE_RUNE_MAX and game_state is not None:
            spawn_attack_impact(game_state, self.pos, SPELLBLADE_KIND_COLORS["true"], radius=18, thickness=3, burst_count=10)

    def spellblade_try_rune_burst(self, origin, game_state=None):
        """满 5 层符文时：下一次普攻额外炸开 30 法术伤害并清空符文。"""
        if int(getattr(self, "design_spellblade_runes", 0)) < SPELLBLADE_RUNE_MAX:
            return False
        self.design_spellblade_runes = 0
        self.design_spellblade_rune_timer = 0.0
        if game_state is not None:
            spawn_attack_impact(game_state, origin, SPELLBLADE_KIND_COLORS["spell"], radius=SPELLBLADE_RUNE_BURST_RADIUS * 0.6, thickness=3, burst_count=16)
            for unit in get_targetables(game_state):
                if not unit.alive or unit.owner_id == self.owner_id:
                    continue
                if (unit.pos - pygame.Vector2(origin)).length() > SPELLBLADE_RUNE_BURST_RADIUS + getattr(unit, "radius", 0.0):
                    continue
                unit.take_damage(
                    SPELLBLADE_RUNE_BURST_DAMAGE,
                    source=self,
                    damage_type="design_spell_spellblade_burst",
                    game_state=game_state,
                )
        return True

    def update_astral_status(self, dt, game_state=None):
        """75 星灵：每 10 秒虚化 3 秒（100% 闪避），以及引力坍塌 1 秒吟唱。"""
        if self.job_name != ASTRAL_JOB_NAME:
            return
        if self.design_astral_dodge_timer > 0:
            self.design_astral_dodge_timer = max(
                0.0, self.design_astral_dodge_timer - dt
            )
        self.design_astral_dodge_cd -= dt
        while self.design_astral_dodge_cd <= 1e-9:
            self.design_astral_dodge_cd += ASTRAL_DODGE_MIN_INTERVAL
            self.design_astral_dodge_timer = ASTRAL_DODGE_DURATION
            if game_state is not None:
                spawn_damage_text(
                    game_state, self, 0.0, text="虚化", color=ASTRAL_COLOR,
                )
                spawn_attack_impact(
                    game_state, self.pos, ASTRAL_COLOR,
                    radius=20, thickness=2, burst_count=10,
                )
        if self.design_astral_channel_pending:
            self.design_astral_channel_timer -= dt
            if self.design_astral_channel_timer <= 1e-9:
                self.design_astral_channel_pending = False
                self.design_astral_channel_timer = 0.0
                if self.alive and game_state is not None:
                    field_pos = pygame.Vector2(self.design_astral_channel_pos)
                    tick_damage = (
                        self.get_current_basic_damage() * ASTRAL_GRAVITY_DAMAGE_RATIO
                    )
                    add_design_effect(
                        game_state,
                        DesignEffect(
                            "gravity",
                            self,
                            field_pos,
                            radius=ASTRAL_GRAVITY_RADIUS,
                            lifetime=ASTRAL_GRAVITY_DURATION,
                            pull=ASTRAL_GRAVITY_PULL_SPEED,
                            tick_interval=ASTRAL_GRAVITY_TICK_INTERVAL,
                            tick_damage=tick_damage,
                        ),
                    )
                    spawn_attack_impact(
                        game_state, field_pos, ASTRAL_COLOR,
                        radius=28, thickness=3, burst_count=14,
                    )

    def is_shadow_dancer(self):
        return self.job_name == SHADOW_DANCER_JOB_NAME

    def add_shadow_stack(self, amount=1, game_state=None):
        """77 影舞者【影值】：普攻命中/拾匕叠层，上限 3。"""
        if not self.is_shadow_dancer() or not self.alive or amount <= 0:
            return 0
        before = int(self.design_shadow_stacks)
        self.design_shadow_stacks = min(SHADOW_VALUE_MAX, before + int(amount))
        gained = self.design_shadow_stacks - before
        if (
            gained > 0
            and self.design_shadow_stacks >= SHADOW_VALUE_MAX
            and game_state is not None
        ):
            spawn_damage_text(
                game_state, self, 0.0, text="影·满", color=SHADOW_COLOR,
            )
        return gained

    def trigger_shadow_pickup_slash(self, game_state=None):
        """满 3 层后拾取影匕：半径 60 内 150% 攻击力物理斩击。"""
        if game_state is None:
            return 0
        slash_damage = self.get_current_basic_damage() * SHADOW_PICKUP_SLASH_RATIO
        hits = 0
        for target in get_targetables(game_state):
            if not target.alive or target.owner_id == self.owner_id:
                continue
            if (target.pos - self.pos).length() > SHADOW_PICKUP_SLASH_RADIUS + getattr(target, "radius", 0.0):
                continue
            dealt = target.take_damage(
                slash_damage * self.get_target_attack_bonus(target),
                source=self,
                damage_type="design_physical_shadow_dagger_slash",
                game_state=game_state,
            )
            if dealt > 0:
                hits += 1
                spawn_attack_impact(
                    game_state, target.pos, SHADOW_COLOR,
                    radius=18, thickness=2, burst_count=10,
                )
        spawn_attack_impact(
            game_state, self.pos, SHADOW_COLOR,
            radius=26, thickness=3, burst_count=16,
        )
        return hits

    def pickup_shadow_dagger(self, dagger, game_state=None):
        """拾取影匕：立即重置普攻冷却，+1 层影；满 3 层先斩击。"""
        if (
            not self.is_shadow_dancer()
            or not self.alive
            or dagger is None
            or not getattr(dagger, "alive", False)
        ):
            return False
        dagger.alive = False
        self.attack_cooldown = 0.0
        if int(self.design_shadow_stacks) >= SHADOW_VALUE_MAX:
            self.design_shadow_stacks = 0
            self.trigger_shadow_pickup_slash(game_state)
        self.add_shadow_stack(1, game_state)
        if game_state is not None:
            daggers = game_state.get("design_shadow_daggers")
            if daggers is not None:
                game_state["design_shadow_daggers"] = [
                    item for item in daggers if getattr(item, "alive", False)
                ]
        if game_state is not None:
            spawn_attack_impact(
                game_state, self.pos, SHADOW_DAGGER_COLOR,
                radius=16, thickness=2, burst_count=10,
            )
        return True

    def cast_shadow_q(self, game_state=None):
        """77 影舞者【弹射影刃】：120% 攻击力起手，弹射 2 次各衰减 30%，终点留影匕。"""
        if not self.is_shadow_dancer() or not self.alive or game_state is None:
            return False
        enemies = [
            target
            for target in get_targetables(game_state)
            if target.alive and target.owner_id != self.owner_id
        ]
        if not enemies:
            return False
        self.design_shadow_q_cd = SHADOW_Q_COOLDOWN
        target = min(enemies, key=lambda enemy: (enemy.pos - self.pos).length_squared())
        hit_ids = set()
        current = target
        current_pos = pygame.Vector2(target.pos)
        previous_pos = pygame.Vector2(self.pos)
        damage = self.get_current_basic_damage() * SHADOW_Q_DAMAGE_RATIO
        for hit_index in range(1 + SHADOW_Q_BOUNCE_COUNT):
            if current is None:
                break
            hit_ids.add(id(current))
            current_pos = pygame.Vector2(current.pos)
            game_state["beam_events"].append(
                BeamEvent(previous_pos, current_pos, SHADOW_COLOR)
            )
            current.take_damage(
                damage * self.get_target_attack_bonus(current),
                source=self,
                damage_type="design_physical_shadow_q",
                game_state=game_state,
            )
            spawn_attack_impact(
                game_state, current_pos, SHADOW_COLOR,
                radius=14, thickness=2, burst_count=8,
            )
            previous_pos = current_pos
            if hit_index >= SHADOW_Q_BOUNCE_COUNT:
                break
            next_candidates = [
                enemy for enemy in enemies
                if enemy.alive
                and id(enemy) not in hit_ids
                and (enemy.pos - current_pos).length() <= SHADOW_Q_BOUNCE_RANGE + getattr(enemy, "radius", 0.0)
            ]
            if not next_candidates:
                break
            next_target = min(
                next_candidates,
                key=lambda enemy: (enemy.pos - current_pos).length_squared(),
            )
            damage *= (1.0 - SHADOW_Q_BOUNCE_DECAY)
            current = next_target
        dagger = ShadowDagger(self, current_pos, SHADOW_DAGGER_DURATION)
        game_state.setdefault("design_shadow_daggers", []).append(dagger)
        spawn_attack_impact(
            game_state, current_pos, SHADOW_DAGGER_COLOR,
            radius=18, thickness=2, burst_count=10,
        )
        return True

    def cast_shadow_e(self, game_state=None):
        """77 影舞者【影步】：瞬移至最近影匕并拾取；落地 180% 范围伤害与 0.8 秒免伤。"""
        if not self.is_shadow_dancer() or not self.alive or game_state is None:
            return False
        daggers = [
            dagger for dagger in game_state.get("design_shadow_daggers", [])
            if getattr(dagger, "alive", False) and getattr(dagger, "owner", None) is self
        ]
        if not daggers:
            return False
        self.design_shadow_e_cd = SHADOW_E_COOLDOWN
        dagger = min(
            daggers, key=lambda item: (item.pos - self.pos).length_squared()
        )
        old_pos = pygame.Vector2(self.pos)
        self.pos = pygame.Vector2(dagger.pos)
        self.pos.x = clamp(self.pos.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
        self.pos.y = clamp(self.pos.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
        self.update_rect()
        game_state["beam_events"].append(BeamEvent(old_pos, self.pos, SHADOW_COLOR))
        # 拾取（满 3 层斩击优先结算，便于拾匕斩击击杀正确触发贪影）
        picked = self.pickup_shadow_dagger(dagger, game_state)
        if not picked:
            return False
        landing_damage = self.get_current_basic_damage() * SHADOW_E_DAMAGE_RATIO
        for target in get_targetables(game_state):
            if not target.alive or target.owner_id == self.owner_id:
                continue
            if (target.pos - self.pos).length() > SHADOW_E_RADIUS + getattr(target, "radius", 0.0):
                continue
            target.take_damage(
                landing_damage * self.get_target_attack_bonus(target),
                source=self,
                damage_type="design_physical_shadow_step",
                game_state=game_state,
            )
            spawn_attack_impact(
                game_state, target.pos, SHADOW_COLOR,
                radius=18, thickness=2, burst_count=10,
            )
        spawn_attack_impact(
            game_state, self.pos, SHADOW_COLOR,
            radius=28, thickness=3, burst_count=16,
        )
        self.design_shadow_step_invuln_timer = SHADOW_STEP_INVULN
        self.design_untargetable_timer = max(
            self.design_untargetable_timer, SHADOW_STEP_INVULN
        )
        return True

    def cast_shadow_waltz(self, game_state=None):
        """77 影舞者【利刃华尔兹】：无法普攻，2.8 秒每 0.2 秒最多 3 目标 40% 物理。"""
        if (
            not self.is_shadow_dancer()
            or not self.alive
            or game_state is None
            or self.design_shadow_waltz_active
            or self.design_shadow_ult_cd > 1e-9
        ):
            return False
        self.design_shadow_ult_cd = SHADOW_ULT_COOLDOWN
        self.design_shadow_waltz_active = True
        self.design_shadow_waltz_timer = SHADOW_ULT_DURATION
        self.design_shadow_waltz_tick = 0.0
        self.design_shadow_waltz_extends = 0
        spawn_damage_text(
            game_state, self, 0.0, text="利刃华尔兹", color=SHADOW_WALTZ_COLOR,
        )
        spawn_attack_impact(
            game_state, self.pos, SHADOW_WALTZ_COLOR,
            radius=30, thickness=3, burst_count=18,
        )
        return True

    def shadow_ult_apply_tick(self, game_state):
        if game_state is None or not self.design_shadow_waltz_active:
            return
        enemies = [
            target
            for target in get_targetables(game_state)
            if target.alive and target.owner_id != self.owner_id
            and (target.pos - self.pos).length() <= SHADOW_ULT_RADIUS + getattr(target, "radius", 0.0)
        ]
        enemies.sort(key=lambda target: (target.pos - self.pos).length_squared())
        tick_damage = self.get_current_basic_damage() * SHADOW_ULT_TICK_RATIO
        for target in enemies[:SHADOW_ULT_MAX_TARGETS]:
            if not target.alive:
                continue
            game_state["beam_events"].append(
                BeamEvent(self.pos, target.pos, SHADOW_WALTZ_COLOR)
            )
            target.take_damage(
                tick_damage * self.get_target_attack_bonus(target),
                source=self,
                damage_type="design_physical_shadow_waltz",
                game_state=game_state,
            )
            spawn_attack_impact(
                game_state, target.pos, SHADOW_WALTZ_COLOR,
                radius=14, thickness=2, burst_count=8,
            )

    def on_shadow_participated_kill(self, fallen, damage_type="", game_state=None):
        """77 影舞者【贪影】：参与击杀刷新 Q/E 40% 冷却；拾匕斩击杀敌刷新大招 20%；大招期间延长 1 秒。"""
        if not self.is_shadow_dancer() or not self.alive or fallen is self:
            return
        if getattr(fallen, "owner_id", None) == self.owner_id:
            return
        if self.design_shadow_q_cd > 0.0:
            self.design_shadow_q_cd *= 1.0 - SHADOW_GREED_BASIC_REFRESH
        if self.design_shadow_e_cd > 0.0:
            self.design_shadow_e_cd *= 1.0 - SHADOW_GREED_BASIC_REFRESH
        if str(damage_type) == "design_physical_shadow_dagger_slash":
            if self.design_shadow_ult_cd > 0.0:
                self.design_shadow_ult_cd *= 1.0 - SHADOW_GREED_ULT_REFRESH
        if (
            self.design_shadow_waltz_active
            and self.design_shadow_waltz_extends < SHADOW_ULT_MAX_EXTENDS
        ):
            self.design_shadow_waltz_extends += 1
            self.design_shadow_waltz_timer += SHADOW_ULT_EXTEND_TIME
            if game_state is not None:
                spawn_damage_text(
                    game_state, self, 0.0, text="华尔兹·延长",
                    color=SHADOW_WALTZ_COLOR,
                )

    def update_shadow_status(self, dt, game_state=None):
        """77 影舞者：Q/E/大招冷却与自动施放、大招时间轴、影匕寿命。"""
        if not self.is_shadow_dancer() or not self.alive:
            return
        if self.design_shadow_step_invuln_timer > 0.0:
            self.design_shadow_step_invuln_timer = max(
                0.0, self.design_shadow_step_invuln_timer - dt
            )
            if self.design_shadow_step_invuln_timer <= 1e-9:
                self.design_shadow_step_invuln_timer = 0.0
                self.design_untargetable_timer = 0.0
        if game_state is not None:
            daggers = game_state.get("design_shadow_daggers")
            if daggers is not None:
                for dagger in daggers:
                    if getattr(dagger, "owner", None) is self and dagger.alive:
                        dagger.lifetime -= dt
                        if dagger.lifetime <= 1e-9:
                            dagger.lifetime = 0.0
                            dagger.alive = False
                game_state["design_shadow_daggers"] = [
                    dagger for dagger in daggers if getattr(dagger, "alive", False)
                ]
        if self.design_shadow_q_cd > 0.0:
            self.design_shadow_q_cd = max(0.0, self.design_shadow_q_cd - dt)
        if self.design_shadow_e_cd > 0.0:
            self.design_shadow_e_cd = max(0.0, self.design_shadow_e_cd - dt)
        if self.design_shadow_ult_cd > 0.0:
            self.design_shadow_ult_cd = max(0.0, self.design_shadow_ult_cd - dt)
        if self.design_shadow_waltz_active:
            remaining = max(0.0, dt)
            while remaining > 1e-9 and self.design_shadow_waltz_active:
                time_to_tick = max(
                    0.0, SHADOW_ULT_TICK_INTERVAL - self.design_shadow_waltz_tick
                )
                time_to_end = max(0.0, self.design_shadow_waltz_timer)
                step = min(remaining, time_to_tick, time_to_end)
                if step <= 1e-12:
                    if time_to_end <= 1e-9:
                        self.design_shadow_waltz_active = False
                        self.design_shadow_waltz_timer = 0.0
                        self.design_shadow_waltz_tick = 0.0
                        self.design_shadow_waltz_extends = 0
                        break
                    if time_to_tick <= 1e-9:
                        self.design_shadow_waltz_tick = 0.0
                        self.shadow_ult_apply_tick(game_state)
                        continue
                    break
                self.design_shadow_waltz_timer -= step
                self.design_shadow_waltz_tick += step
                remaining -= step
                if self.design_shadow_waltz_tick >= SHADOW_ULT_TICK_INTERVAL - 1e-9:
                    self.design_shadow_waltz_tick -= SHADOW_ULT_TICK_INTERVAL
                    if self.design_shadow_waltz_tick < 0.0:
                        self.design_shadow_waltz_tick = 0.0
                    if game_state is not None:
                        self.shadow_ult_apply_tick(game_state)
                if self.design_shadow_waltz_timer <= 1e-9:
                    self.design_shadow_waltz_active = False
                    self.design_shadow_waltz_timer = 0.0
                    self.design_shadow_waltz_tick = 0.0
                    self.design_shadow_waltz_extends = 0
        if game_state is not None:
            if self.design_shadow_q_cd <= 1e-9:
                self.cast_shadow_q(game_state)
            if self.design_shadow_e_cd <= 1e-9:
                self.cast_shadow_e(game_state)

    def is_qi_cultivator(self):
        return self.job_name == QI_CULTIVATOR_JOB_NAME

    def gain_qi_sword_intent(self, amount=1, game_state=None):
        """76 练气士【剑心】：普攻/主动技能命中叠青溟剑势，上限 6 点。"""
        if not self.is_qi_cultivator() or not self.alive or amount <= 0:
            return 0
        # 澄心境爆发期间无法继续积蓄剑势；结束后固定返还 2 点
        if self.design_qi_chengxin_active:
            return 0
        before = int(self.design_qi_sword_intent)
        self.design_qi_sword_intent = before + int(amount)
        gained = self.design_qi_sword_intent - before
        if (
            gained > 0
            and before < QI_CHENGXIN_THRESHOLD <= self.design_qi_sword_intent
            and game_state is not None
        ):
            spawn_damage_text(
                game_state, self, 0.0, text="青溟剑势·满",
                color=QI_SWORD_COLOR,
            )
        return gained

    def qi_spawn_flying_sword(self, target, damage, source_kind, game_state, on_hit=None):
        if (
            not self.is_qi_cultivator()
            or not self.alive
            or target is None
            or not getattr(target, "alive", False)
            or game_state is None
        ):
            return
        offset = target.pos - self.pos
        if offset.length_squared() > 0:
            direction = offset.normalize()
        elif self.recent_move_dir.length_squared() > 0:
            direction = self.recent_move_dir.normalize()
        else:
            direction = pygame.Vector2(1.0, 0.0)
        user_on_hit = on_hit

        def qi_sword_hit_fx(projectile, hit_target, dealt, hgs, _user=user_on_hit, _state=game_state):
            if dealt > 0 and hit_target is not None:
                hit_dir = (
                    projectile.vel.normalize()
                    if getattr(projectile, "vel", pygame.Vector2()).length_squared() > 0
                    else pygame.Vector2(1.0, 0.0)
                )
                spawn_qi_sword_strike(
                    _state,
                    hit_target.pos - hit_dir * 24.0,
                    hit_target.pos,
                    color=QI_SWORD_COLOR, duration=0.16, scale=0.9, impact_only=True,
                )
                spawn_qi_sword_return(
                    _state,
                    hit_target.pos,
                    hit_target.pos,
                    self,
                    color=QI_SWORD_COLOR,
                    duration=0.28,
                    scale=0.9,
                    return_only=True,
                    return_offset=pygame.Vector2(-hit_dir.y, hit_dir.x) * 6.0,
                )
            if callable(_user):
                _user(projectile, hit_target, dealt, hgs)

        spawn_design_projectile(
            self,
            game_state,
            direction,
            damage,
            source_kind,
            QI_SWORD_COLOR,
            speed=QI_FLYING_SWORD_SPEED,
            max_range=QI_FLYING_SWORD_RANGE,
            visual_shape="qi_sword",
            visual_radius=5.0,
            homing_strength=QI_FLYING_SWORD_HOMING,
            homing_target_id=id(target),
            on_hit=qi_sword_hit_fx,
        )

    def start_qi_chengxin(self, game_state=None, sword_count=None):
        """76 练气士【万剑归宗·澄心境】：消耗全部剑势进入 10 秒爆发。"""
        self.design_qi_sword_intent = 0
        self.design_qi_chengxin_active = True
        self.design_qi_chengxin_timer = QI_CHENGXIN_DURATION
        if sword_count is None:
            self.design_qi_chengxin_swords = QI_CHENGXIN_BASE_SWORDS
        else:
            self.design_qi_chengxin_swords = max(1, int(sword_count))
        self.design_qi_chengxin_tick = 0.0
        if game_state is not None:
            spawn_damage_text(
                game_state, self, 0.0, text="澄心境", color=QI_CHENGXIN_COLOR,
            )
            spawn_attack_impact(
                game_state, self.pos, QI_CHENGXIN_COLOR,
                radius=34, thickness=3, burst_count=18,
            )

    def cast_qi_dingfeng(self, game_state=None):
        """76 练气士【定风波】：对前方斩出穿透剑气（200%攻击力 + 12×剑势），命中后获得 2 把临时飞剑。"""
        if (
            not self.is_qi_cultivator()
            or not self.alive
            or game_state is None
        ):
            return False
        enemies = [
            target
            for target in get_targetables(game_state)
            if target.alive and target.owner_id != self.owner_id
        ]
        if not enemies:
            return False
        target = min(enemies, key=lambda unit: (unit.pos - self.pos).length_squared())
        offset = target.pos - self.pos
        if offset.length_squared() > 0:
            direction = offset.normalize()
        elif self.recent_move_dir.length_squared() > 0:
            direction = self.recent_move_dir.normalize()
        else:
            radians = math.radians(getattr(self, "facing_angle", 0.0))
            direction = pygame.Vector2(math.cos(radians), math.sin(radians))
        start = pygame.Vector2(self.pos)
        wave_end = start + direction * QI_DINGFENG_RANGE
        slash_color = QI_CHENGXIN_COLOR if self.design_qi_chengxin_active else QI_SWORD_COLOR
        game_state["beam_events"].append(BeamEvent(start, wave_end, slash_color))
        intent_at_cast = int(self.design_qi_sword_intent)
        damage = (
            self.get_current_basic_damage() * QI_DINGFENG_DAMAGE_RATIO
            + QI_DINGFENG_INTENT_DAMAGE * intent_at_cast
        )
        hits = 0
        for enemy in enemies:
            if not getattr(enemy, "alive", False):
                continue
            if distance_point_to_segment(enemy.pos, start, wave_end) > enemy.radius + QI_DINGFENG_HALF_WIDTH:
                continue
            dealt = enemy.take_damage(
                damage * self.get_target_attack_bonus(enemy),
                source=self,
                damage_type="design_physical_qi_dingfeng",
                game_state=game_state,
            )
            if dealt > 0:
                hits += 1
                self.gain_qi_sword_intent(1, game_state)
                spawn_attack_impact(
                    game_state, enemy.pos, slash_color,
                    radius=16, thickness=2, burst_count=8,
                )
        if hits > 0:
            self.design_qi_temp_swords = (
                int(getattr(self, "design_qi_temp_swords", 0))
                + QI_DINGFENG_TEMP_SWORD_COUNT
            )
            self.design_qi_temp_sword_timer = QI_DINGFENG_TEMP_SWORD_DURATION
            spawn_damage_text(
                game_state, self, 0.0,
                text="飞剑 ×%d" % QI_DINGFENG_TEMP_SWORD_COUNT,
                color=QI_SWORD_COLOR,
            )
            spawn_attack_impact(
                game_state, self.pos, QI_SWORD_COLOR,
                radius=18, thickness=2, burst_count=8,
            )
        spawn_attack_impact(
            game_state, wave_end, slash_color,
            radius=22, thickness=3, burst_count=12,
        )
        self.design_qi_dingfeng_cd = QI_DINGFENG_COOLDOWN
        return True

    def qi_fire_chengxin_volley(self, game_state=None):
        if not self.is_qi_cultivator() or not self.alive or game_state is None:
            return
        target = select_nearest_enemy(self, game_state["characters"])
        if target is None:
            return
        sword_damage = self.get_current_basic_damage() * QI_CHENGXIN_PERIODIC_SWORD_RATIO
        for _ in range(QI_CHENGXIN_PERIODIC_COUNT):
            self.qi_spawn_flying_sword(
                target, sword_damage, "design_physical_qi_periodic_sword", game_state,
            )

    def qi_finish_chengxin(self, game_state=None):
        """澄心境结束：100 半径 300% 攻击力物理收尾，并返还 2 点剑势。"""
        self.design_qi_chengxin_active = False
        self.design_qi_chengxin_timer = 0.0
        self.design_qi_chengxin_swords = 0
        self.design_qi_chengxin_tick = 0.0
        if game_state is not None and self.alive:
            finish_damage = self.get_current_basic_damage() * QI_CHENGXIN_FINISH_DAMAGE_RATIO
            center = pygame.Vector2(self.pos)
            # 收势剑阵：8 道飞剑向四周射出
            for ring_index in range(8):
                ring_angle = ring_index * math.tau / 8.0 + 0.22
                ring_dir = pygame.Vector2(math.cos(ring_angle), math.sin(ring_angle))
                spawn_qi_sword_strike(
                    game_state,
                    center,
                    center + ring_dir * QI_CHENGXIN_FINISH_RADIUS,
                    color=QI_CHENGXIN_COLOR,
                    duration=0.28,
                    delay=ring_index * 0.012,
                    scale=1.32,
                )
            for target in get_targetables(game_state):
                if not target.alive or target.owner_id == self.owner_id:
                    continue
                if (target.pos - self.pos).length() > QI_CHENGXIN_FINISH_RADIUS + getattr(target, "radius", 0.0):
                    continue
                aim = target.pos - self.pos
                if aim.length_squared() > 0:
                    aim_angle = math.atan2(aim.y, aim.x)
                else:
                    aim_angle = 0.0
                for spread_index, spread_deg in enumerate((-26.0, 0.0, 26.0)):
                    shot_angle = aim_angle + math.radians(spread_deg)
                    shot_dir = pygame.Vector2(math.cos(shot_angle), math.sin(shot_angle))
                    spawn_qi_sword_strike(
                        game_state,
                        center + shot_dir * (self.radius * 0.35),
                        target.pos,
                        color=QI_CHENGXIN_COLOR,
                        duration=0.24,
                        delay=spread_index * 0.018,
                        scale=1.18,
                    )
                target.take_damage(
                    finish_damage * self.get_target_attack_bonus(target),
                    source=self,
                    damage_type="design_physical_qi_chengxin_finish",
                    game_state=game_state,
                )
                spawn_attack_impact(
                    game_state, target.pos, QI_CHENGXIN_COLOR,
                    radius=24, thickness=3, burst_count=12,
                )
            spawn_attack_impact(
                game_state, self.pos, QI_CHENGXIN_COLOR,
                radius=QI_CHENGXIN_FINISH_RADIUS, thickness=4, burst_count=24,
            )
            spawn_damage_text(
                game_state, self, 0.0, text="澄心境·收势",
                color=QI_CHENGXIN_COLOR,
            )
        self.gain_qi_sword_intent(QI_CHENGXIN_RETURN_INTENT, game_state)

    def update_qi_status(self, dt, game_state=None):
        """76 练气士：定风波自动冷却施放与澄心境周期飞剑/收尾。"""
        if not self.is_qi_cultivator() or not self.alive:
            return
        if self.design_qi_temp_sword_timer > 0.0:
            self.design_qi_temp_sword_timer = max(
                0.0, self.design_qi_temp_sword_timer - dt
            )
            if self.design_qi_temp_sword_timer <= 1e-9:
                self.design_qi_temp_sword_timer = 0.0
                self.design_qi_temp_swords = 0
        was_chengxin = self.design_qi_chengxin_active
        if was_chengxin:
            active_time = min(max(dt, 0.0), max(0.0, self.design_qi_chengxin_timer))
            self.design_qi_chengxin_timer = max(
                0.0, self.design_qi_chengxin_timer - dt
            )
            self.design_qi_chengxin_tick += active_time
            while (
                self.design_qi_chengxin_tick >= QI_CHENGXIN_PERIODIC_INTERVAL - 1e-9
                and self.design_qi_chengxin_active
            ):
                self.design_qi_chengxin_tick -= QI_CHENGXIN_PERIODIC_INTERVAL
                self.qi_fire_chengxin_volley(game_state)
            if self.design_qi_chengxin_timer <= 1e-9:
                self.qi_finish_chengxin(game_state)
        if not was_chengxin:
            if self.design_qi_dingfeng_cd > 0.0:
                self.design_qi_dingfeng_cd = max(0.0, self.design_qi_dingfeng_cd - dt)
            if self.design_qi_dingfeng_cd <= 1e-9 and game_state is not None:
                if any(
                    target.alive and target.owner_id != self.owner_id
                    for target in get_targetables(game_state)
                ):
                    self.cast_qi_dingfeng(game_state)

    def update_spellblade(self, dt, game_state):
        if not self.is_spellblade():
            return
        if self.design_spellblade_runes <= 0:
            return
        self.design_spellblade_rune_timer = max(0.0, self.design_spellblade_rune_timer - dt)
        if self.design_spellblade_rune_timer == 0:
            self.design_spellblade_runes = 0

    def is_resonance_chanter(self):
        return self.job_name == RESONANCE_JOB_NAME

    def resonance_radius_bonus(self):
        """【同频】：自身存在护盾期间，共鸣半径各 +10。"""
        if self.design_resonance_shield_pool > 0:
            return RESONANCE_SHIELD_RADIUS_BONUS
        return 0.0

    def resonance_on_heal_received(self, target, healed, game_state=None):
        """【慈光共鸣】：半径内的友方被治疗抽 50%，半径内的敌人被治疗抽 30%。"""
        if not self.is_resonance_chanter() or target is None or healed <= 0:
            return 0.0
        if target is self or not getattr(target, "alive", False):
            return 0.0
        distance = (target.pos - self.pos).length()
        radius_bonus = self.resonance_radius_bonus()
        if target.owner_id == self.owner_id:
            if distance > RESONANCE_ALLY_RADIUS + radius_bonus:
                return 0.0
            share = RESONANCE_ALLY_SHARE
            beam_color = RESONANCE_COLOR
        else:
            if distance > RESONANCE_ENEMY_RADIUS + radius_bonus:
                return 0.0
            share = RESONANCE_ENEMY_SHARE
            beam_color = (238, 168, 90)
        if game_state is not None:
            # 友方淡金光带 / 敌方暖橙光丝，从治疗目标飘向共鸣咏者
            game_state["beam_events"].append(BeamEvent(target.pos, self.pos, beam_color))
        gain = float(math.floor(healed * share + 1e-9))
        return self.resonance_gain(gain, game_state)

    def resonance_add_shield(self, amount, game_state=None):
        """给任意角色添加共鸣护盾（计入真实护盾池与10秒消散计时）。"""
        amount = float(math.floor(max(0.0, float(amount)) + 1e-9))
        if amount <= 0 or not self.alive:
            return 0.0
        self.add_true_shield(amount)
        self.design_resonance_shield_pool += amount
        self.design_resonance_shield_timer = RESONANCE_SHIELD_LIFETIME
        if self.is_resonance_chanter():
            self.design_resonance_overheal_pool = self.design_resonance_shield_pool
            self.design_resonance_overheal_timer = RESONANCE_SHIELD_LIFETIME
        self.design_resonance_heal_flash = max(
            self.design_resonance_heal_flash, 0.28
        )
        if game_state is not None:
            spawn_attack_impact(game_state, self.pos, RESONANCE_COLOR, radius=18, thickness=2, burst_count=10)
            spawn_attack_impact(game_state, self.pos, (255, 232, 166), radius=10, thickness=2, burst_count=6)
        return amount

    def resonance_gain(self, amount, game_state=None):
        """慈光共鸣获得的治疗：先回血，溢出转共鸣护盾；不充能、不连锁。"""
        amount = float(math.floor(max(0.0, float(amount)) + 1e-9))
        if amount <= 0 or not self.alive:
            return 0.0
        healed = self.heal(amount)
        overflow = max(0.0, amount - healed)
        if overflow > 0:
            cap = float(
                math.floor(
                    self.max_hp * RESONANCE_OVERHEAL_SHIELD_CAP + 1e-9
                )
            )
            room = max(0.0, cap - self.design_resonance_shield_pool)
            granted = min(float(math.floor(overflow + 1e-9)), room)
            if granted > 0:
                self.resonance_add_shield(granted, game_state)
            elif self.design_resonance_shield_pool > 0:
                # 已到基础上限：重复获得仍刷新10秒消散计时
                self.design_resonance_shield_timer = RESONANCE_SHIELD_LIFETIME
                self.design_resonance_overheal_timer = RESONANCE_SHIELD_LIFETIME
        self.design_resonance_heal_flash = 0.35
        if game_state is not None and healed + overflow > 1.0:
            spawn_attack_impact(game_state, self.pos, RESONANCE_COLOR, radius=14, thickness=2, burst_count=6)
        return healed

    def resonance_lonely_mp(self, game_state=None):
        """【共鸣兜底】：周围40半径内没有任何友方/敌方目标时，普攻命中额外+6充能。"""
        if not self.is_resonance_chanter() or game_state is None:
            return 0.0
        for unit in game_state.get("characters", []):
            if not unit.alive or unit is self:
                continue
            distance = (unit.pos - self.pos).length()
            if distance <= RESONANCE_LONELY_RADIUS:
                return 0.0
        gain = float(RESONANCE_LONELY_MP_GAIN)
        self.gain_mp(gain, "resonance_lonely")
        self.design_resonance_lonely_flash = 0.35
        return gain

    def resonance_consume_shield_heal(self, absorbed):
        """共鸣护盾被伤害消耗：每消耗1点回复0.4生命（向下取整，不触发慈光共鸣）。"""
        global _HEAL_NOTIFY_DEPTH
        if not self.is_resonance_chanter() or absorbed <= 0:
            return 0.0
        consumed = min(
            self.design_resonance_shield_pool,
            max(0.0, float(absorbed)),
        )
        if consumed <= 0:
            return 0.0
        self.design_resonance_shield_pool = max(
            0.0, self.design_resonance_shield_pool - consumed
        )
        self.design_resonance_overheal_pool = self.design_resonance_shield_pool
        if self.design_resonance_shield_pool <= 1e-9:
            self.design_resonance_shield_pool = 0.0
            self.design_resonance_overheal_pool = 0.0
            self.design_resonance_shield_timer = 0.0
            self.design_resonance_overheal_timer = 0.0
        heal_amount = float(
            math.floor(
                consumed * RESONANCE_SHIELD_HEAL_PER_POINT + 1e-9
            )
        )
        if heal_amount > 0:
            _HEAL_NOTIFY_DEPTH += 1
            try:
                self.heal(heal_amount)
            finally:
                _HEAL_NOTIFY_DEPTH -= 1
            self.design_resonance_heal_flash = max(
                self.design_resonance_heal_flash, 0.25
            )
        return heal_amount

    def update_resonance(self, dt, game_state=None):
        if self.design_resonance_heal_flash > 0:
            self.design_resonance_heal_flash = max(0.0, self.design_resonance_heal_flash - dt)
        if self.design_resonance_lonely_flash > 0:
            self.design_resonance_lonely_flash = max(
                0.0, self.design_resonance_lonely_flash - dt
            )
        if self.design_resonance_drain_timer > 0:
            self.design_resonance_drain_timer = max(
                0.0, self.design_resonance_drain_timer - dt
            )
        if self.design_resonance_shield_pool <= 0:
            self.design_resonance_shield_timer = 0.0
            return
        self.design_resonance_shield_timer = max(0.0, self.design_resonance_shield_timer - dt)
        if self.design_resonance_shield_timer <= 1e-9:
            expired = min(self.design_resonance_shield_pool, self.true_shield)
            self.true_shield = max(0.0, self.true_shield - expired)
            self.design_resonance_shield_pool = 0.0
            self.design_resonance_shield_timer = 0.0
            self.design_resonance_overheal_pool = 0.0
            self.design_resonance_overheal_timer = 0.0

    def is_arcweaver(self):
        return self.job_name == ARCAVER_JOB_NAME

    def begin_voltaic_ring(self):
        """150 电弧织者【电能环】：开始跟随自身的电能环，并清空本次的命中计数。"""
        self.design_arc_ring_timer = ARC_RING_DURATION
        self.design_arc_ring_tick = 0.0
        self.design_arc_ring_hits = {}
        self.design_arc_ring_stun_done = {}
        self.design_arc_ring_pulses = 0

    def apply_arc_current(
        self,
        duration=ARC_CURRENT_DURATION,
        source=None,
        damage=None,
    ):
        """施加【电流】：不可叠加，只刷新持续时间；连锁伤害按施加者基础攻击快照。"""
        was_active = self.design_arc_current_timer > 0
        self.design_arc_current_timer = max(
            self.design_arc_current_timer, float(duration)
        )
        if not was_active:
            self.design_arc_current_tick = 0.0
        if source is not None:
            source_id = getattr(source, "id", None)
            if source_id is not None:
                self.design_arc_current_source_id = source_id
            if damage is None:
                damage = float(
                    math.floor(
                        float(getattr(source, "base_attack_damage", 0.0))
                        * ARC_CURRENT_ATTACK_RATIO
                        + 1e-9
                    )
                )
        if damage is not None:
            self.design_arc_current_damage = float(
                math.floor(max(0.0, float(damage)) + 1e-9)
            )
        elif not was_active:
            self.design_arc_current_damage = float(ARC_CURRENT_DAMAGE)

    def arcweaver_steal_mp(self, game_state):
        """被动-窃电：半径 100 内每个敌人失去 5 点 MP，自身获得流失量的 60%（单次上限 10）。"""
        if not self.is_arcweaver() or game_state is None:
            return 0.0
        if self.design_arc_ring_timer > 0:
            return 0.0
        drained = 0.0
        for unit in get_targetables(game_state):
            if not unit.alive or unit.owner_id == self.owner_id or not isinstance(unit, Character):
                continue
            if (unit.pos - self.pos).length() > ARC_STEAL_RADIUS:
                continue
            loss = min(
                float(ARC_STEAL_MP_PER_ENEMY),
                float(
                    math.floor(
                        max(0.0, float(getattr(unit, "mp", 0.0))) + 1e-9
                    )
                ),
            )
            if loss <= 0:
                continue
            unit.mp = float(
                math.floor(max(0.0, float(unit.mp) - loss) + 1e-9)
            )
            drained += loss
            game_state["beam_events"].append(BeamEvent(unit.pos, self.pos, ARC_COLOR))
            spawn_attack_impact(
                game_state, unit.pos, (206, 180, 255),
                radius=8, thickness=2, burst_count=5,
            )
        if drained <= 0:
            return 0.0
        gain = float(
            math.floor(
                min(
                    float(ARC_STEAL_MAX_GAIN),
                    drained * ARC_STEAL_GAIN_RATIO,
                )
                + 1e-9
            )
        )
        self.arc_gain_mp(gain, "arc_steal")
        spawn_attack_impact(
            game_state, self.pos, ARC_COLOR,
            radius=14, thickness=2, burst_count=7,
        )
        return gain

    def arc_gain_mp(self, amount, reason="arc_gain"):
        """电弧织者获得MP后按通用规则向下取整；仍走禁蓝/蓝律/电能环封禁。"""
        self.gain_mp(amount, reason)
        if self.alive:
            self.mp = float(math.floor(max(0.0, self.mp) + 1e-9))

    def is_star_piercer(self):
        return self.job_name == STARPIERCER_JOB_NAME

    def star_momentum_multiplier(self):
        return 1.0 + self.design_star_momentum * STAR_MOMENTUM_DAMAGE_PER

    def add_star_momentum(self, amount=1, game_state=None):
        """【越星】：每穿过1名敌人叠1层星势，并获得2秒15%攻速（刷新）。"""
        if not self.is_star_piercer() or amount <= 0:
            return
        self.design_star_momentum = min(STAR_MOMENTUM_MAX, self.design_star_momentum + int(amount))
        self.design_star_momentum_timer = STAR_MOMENTUM_DURATION
        self.design_star_haste_timer = max(
            self.design_star_haste_timer, STAR_MOMENTUM_HASTE_DURATION
        )
        if game_state is not None:
            spawn_attack_impact(game_state, self.pos, STAR_PIERCER_COLOR, radius=12, thickness=2, burst_count=6)

    def apply_star_piercer_mark(self, target, game_state=None):
        """【星痕】：叠层（上限4）；已满4层时本次命中引爆5%已损失生命真伤并清空。"""
        if target is None or not getattr(target, "alive", False):
            return 0.0
        if not hasattr(target, "design_star_mark"):
            return 0.0
        if target.design_star_mark >= STAR_PIERCE_MARK_MAX:
            missing = max(0.0, float(getattr(target, "max_hp", 0.0)) - float(getattr(target, "hp", 0.0)))
            burst = missing * STAR_MARK_EXPLODE_MISSING_RATIO
            target.design_star_mark = 0
            target.design_star_mark_timer = 0.0
            if burst > 0:
                dealt = target.take_damage(
                    burst,
                    source=self,
                    damage_type="true_star_mark_burst",
                    game_state=game_state,
                )
                if game_state is not None:
                    spawn_attack_impact(game_state, target.pos, STAR_PIERCER_COLOR, radius=26, thickness=3, burst_count=14)
                return dealt
            return 0.0
        target.design_star_mark = min(STAR_PIERCE_MARK_MAX, int(target.design_star_mark) + 1)
        target.design_star_mark_timer = STAR_MARK_DURATION
        return 0.0

    def apply_star_mark(self, target, game_state=None):
        """兼容入口：144 使用星陨星标，151 使用星痕；避免同名方法互相覆盖。"""
        if self.job_name == STAR_JOB_NAME:
            return self.apply_starfall_mark(target, game_state)
        return self.apply_star_piercer_mark(target, game_state)

    def begin_star_pierce(self, center):
        self.design_star_pierce_active = True
        self.design_star_pierce_index = 0
        self.design_star_pierce_timer = 0.0
        self.design_star_pierce_center = pygame.Vector2(center)

    def _star_pierce_step(self, game_state):
        if game_state is None:
            return
        angle = math.radians(STAR_PIERCE_ANGLE_STEP * int(self.design_star_pierce_index))
        direction = pygame.Vector2(math.cos(angle), math.sin(angle))
        center = pygame.Vector2(self.design_star_pierce_center)
        start = center + direction * STAR_PIERCE_START_OFFSET
        end = center - direction * STAR_PIERCE_START_OFFSET
        start.x = clamp(start.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
        start.y = clamp(start.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
        end.x = clamp(end.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
        end.y = clamp(end.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
        self.pos = pygame.Vector2(start)
        self.update_rect()
        self.design_untargetable_timer = max(self.design_untargetable_timer, STAR_PIERCE_IFRAME)
        pierced = 0
        for unit in get_targetables(game_state):
            if not unit.alive or unit.owner_id == self.owner_id:
                continue
            if distance_point_to_segment(unit.pos, start, end) > getattr(unit, "radius", 0.0) + 14.0:
                continue
            damage = (
                self.base_attack_damage
                * STAR_PIERCE_ATTACK_RATIO
                * self.star_momentum_multiplier()
            )
            unit.take_damage(damage, source=self, damage_type="design_physical_star_pierce", game_state=game_state)
            if isinstance(unit, Character):
                self.apply_star_piercer_mark(unit, game_state)
            pierced += 1
            spawn_attack_impact(game_state, unit.pos, STAR_PIERCER_COLOR, radius=12, thickness=2, burst_count=8)
        if pierced:
            self.add_star_momentum(pierced, game_state)
            self.gain_mp_scaled(STAR_PIERCE_HIT_MP * pierced, "star_pierce_hit")
        game_state["beam_events"].append(BeamEvent(start, end, STAR_PIERCER_COLOR))
        self.design_star_traces.append({"start": pygame.Vector2(start), "end": pygame.Vector2(end), "life": 0.55, "max_life": 0.55})
        self.pos = pygame.Vector2(end)
        self.update_rect()
        self.design_star_flash = 0.20

    def _star_pierce_finish(self, game_state):
        center = pygame.Vector2(self.design_star_pierce_center)
        self.design_star_pierce_active = False
        self.design_star_pierce_index = 0
        self.design_star_pierce_timer = 0.0
        self.pos = pygame.Vector2(center)
        self.update_rect()
        self.design_untargetable_timer = max(self.design_untargetable_timer, STAR_PIERCE_IFRAME)
        self.design_star_flash = 0.35
        if game_state is None:
            return
        for unit in get_targetables(game_state):
            if not unit.alive or unit.owner_id == self.owner_id:
                continue
            if (unit.pos - center).length() > STAR_PIERCE_EXPLODE_RADIUS:
                continue
            burst_damage = (
                self.base_attack_damage
                * STAR_PIERCE_EXPLODE_ATTACK_RATIO
                * self.star_momentum_multiplier()
            )
            unit.take_damage(burst_damage, source=self, damage_type="design_physical_star_burst", game_state=game_state)
            if isinstance(unit, Character):
                unit.design_star_weaken_timer = max(unit.design_star_weaken_timer, STAR_PIERCE_WEAKEN_DURATION)
        spawn_attack_impact(game_state, center, STAR_PIERCER_COLOR, radius=STAR_PIERCE_EXPLODE_RADIUS, thickness=4, burst_count=22)
        # 五芒星轮廓：把 5 个外侧端点按 0→2→4→1→3→0 连起来，画出标准五芒星
        vertices = []
        for index in range(STAR_PIERCE_STEPS):
            angle = math.radians(STAR_PIERCE_ANGLE_STEP * index)
            vertices.append(center + pygame.Vector2(math.cos(angle), math.sin(angle)) * STAR_PIERCE_START_OFFSET)
        for index in range(STAR_PIERCE_STEPS):
            start_vertex = vertices[index]
            end_vertex = vertices[(index + 2) % STAR_PIERCE_STEPS]
            self.design_star_traces.append(
                {"start": pygame.Vector2(start_vertex), "end": pygame.Vector2(end_vertex), "life": 0.85, "max_life": 0.85}
            )

    def update_star_piercer(self, dt, game_state):
        """151 星痕突骑：星势衰减 + 五芒穿刺状态机。"""
        if self.design_star_weaken_timer > 0:
            self.design_star_weaken_timer = max(0.0, self.design_star_weaken_timer - dt)
        if self.design_star_mark > 0 and self.design_star_mark_timer > 0:
            self.design_star_mark_timer = max(0.0, self.design_star_mark_timer - dt)
            if self.design_star_mark_timer <= 1e-9:
                self.design_star_mark_timer = 0.0
                self.design_star_mark = 0
        if not self.is_star_piercer():
            return
        if self.design_star_traces:
            for trace in list(self.design_star_traces):
                trace["life"] -= dt
                if trace["life"] <= 0:
                    self.design_star_traces.remove(trace)
        if self.design_star_flash > 0:
            self.design_star_flash = max(0.0, self.design_star_flash - dt)
        if self.design_star_momentum_timer > 0:
            self.design_star_momentum_timer = max(0.0, self.design_star_momentum_timer - dt)
            if self.design_star_momentum_timer <= 1e-9:
                self.design_star_momentum_timer = 0.0
                self.design_star_momentum = 0
        if self.design_star_haste_timer > 0:
            self.design_star_haste_timer = max(0.0, self.design_star_haste_timer - dt)
        if not self.design_star_pierce_active:
            return
        self.design_star_pierce_timer -= dt
        if self.design_star_pierce_timer > 0:
            return
        if self.design_star_pierce_index < STAR_PIERCE_STEPS:
            self._star_pierce_step(game_state)
            self.design_star_pierce_index += 1
            self.design_star_pierce_timer = STAR_PIERCE_INTERVAL
        else:
            self._star_pierce_finish(game_state)

    def is_rampart_breaker(self):
        return self.job_name == RAMPART_JOB_NAME

    def rampart_damage_multiplier(self):
        return 1.0 + self.design_rampart_rage * RAMPART_RAGE_DAMAGE_PER

    def add_rampart_rage(self, amount=1, game_state=None):
        if not self.is_rampart_breaker() or amount <= 0:
            return
        self.design_rampart_rage = min(RAMPART_RAGE_MAX, self.design_rampart_rage + int(amount))
        self.design_rampart_rage_timer = RAMPART_RAGE_DURATION

    def rampart_interrupt_charge(self):
        """蓄力期间受到硬控/自身或目标阵亡：取消投掷、释放目标、不返还充能。"""
        if not self.is_rampart_breaker() or self.design_rampart_charge_timer <= 0:
            return False
        target = self.design_rampart_grab_target
        if target is not None and getattr(target, "design_rampart_held", False):
            target.design_rampart_held = False
        self.design_rampart_grab_target = None
        self.design_rampart_charge_timer = 0.0
        return True

    def begin_rampart_charge(self, target):
        self.design_rampart_grab_target = target
        self.design_rampart_charge_timer = RAMPART_CHARGE_TIME
        if target is not None:
            target.design_rampart_held = True

    def rampart_throw(self, game_state):
        """蓄力结束：把目标朝「以自身为起点最远的那面墙」掷出。"""
        target = self.design_rampart_grab_target
        self.design_rampart_grab_target = None
        self.design_rampart_charge_timer = 0.0
        if target is None or not getattr(target, "alive", False):
            return
        target.design_rampart_held = False
        origin = pygame.Vector2(self.pos)
        left = origin.x - ARENA_RECT.left
        right = ARENA_RECT.right - origin.x
        top = origin.y - ARENA_RECT.top
        bottom = ARENA_RECT.bottom - origin.y
        best = max((left, "left"), (right, "right"), (top, "top"), (bottom, "bottom"))
        direction = pygame.Vector2(0, 0)
        if best[1] == "left":
            direction = pygame.Vector2(-1, 0)
        elif best[1] == "right":
            direction = pygame.Vector2(1, 0)
        elif best[1] == "top":
            direction = pygame.Vector2(0, -1)
        else:
            direction = pygame.Vector2(0, 1)
        target.pos = pygame.Vector2(origin) + direction * (target.radius + self.radius + 4.0)
        target.design_rampart_flying = True
        target.design_rampart_vel = direction * RAMPART_THROW_SPEED
        target.design_rampart_traveled = 0.0
        target.design_rampart_next_tick = 100.0
        target.design_rampart_source = self
        if game_state is not None:
            game_state["beam_events"].append(BeamEvent(origin, target.pos, RAMPART_COLOR))

    def _rampart_finish_flight(self, game_state, damage_dealt_total=None, hit_wall=True):
        """飞行结束：先补足不足100距离的折算伤害，再结算撞墙/无墙保底。"""
        traveled = float(self.design_rampart_traveled)
        paid_distance = max(0.0, float(self.design_rampart_next_tick) - 100.0)
        remaining_distance = max(0.0, min(100.0, traveled - paid_distance))
        source = self.design_rampart_source
        self.design_rampart_flying = False
        self.design_rampart_vel = pygame.Vector2()
        self.design_rampart_source = None
        if source is not None and getattr(source, "alive", False) and self.alive:
            base_attack = float(getattr(source, "base_attack_damage", 0.0))
            if remaining_distance > 1e-9:
                partial_damage = float(
                    math.floor(
                        base_attack
                        * RAMPART_FLIGHT_ATTACK_RATIO
                        * remaining_distance
                        / 100.0
                        + 1e-9
                    )
                )
                if partial_damage > 0:
                    self.take_damage(
                        partial_damage,
                        source=source,
                        damage_type="design_physical_rampart_throw",
                        game_state=game_state,
                    )
                    if game_state is not None:
                        spawn_attack_impact(
                            game_state, self.pos, RAMPART_COLOR,
                            radius=12, thickness=2, burst_count=8,
                        )
            if self.alive:
                if hit_wall:
                    wall_damage = float(
                        math.floor(
                            base_attack * RAMPART_WALL_ATTACK_RATIO + 1e-9
                        )
                    )
                    if wall_damage > 0:
                        self.take_damage(
                            wall_damage,
                            source=source,
                            damage_type="design_physical_rampart_wall",
                            game_state=game_state,
                        )
                    if self.alive and hasattr(self, "apply_stun"):
                        self.apply_stun(RAMPART_STUN_DURATION)
                else:
                    landing_damage = float(
                        math.floor(
                            base_attack * RAMPART_NO_WALL_ATTACK_RATIO + 1e-9
                        )
                    )
                    if landing_damage > 0:
                        self.take_damage(
                            landing_damage,
                            source=source,
                            damage_type="design_physical_rampart_land",
                            game_state=game_state,
                        )
                    if self.alive and hasattr(self, "apply_slow"):
                        self.apply_slow(
                            RAMPART_NO_WALL_SLOW,
                            RAMPART_NO_WALL_SLOW_DURATION,
                        )
        if game_state is not None:
            impact_radius = 44 if hit_wall else 30
            spawn_attack_impact(
                game_state, self.pos, RAMPART_COLOR,
                radius=impact_radius, thickness=4,
                burst_count=24 if hit_wall else 16,
            )
            game_state["shake_timer"] = max(
                game_state.get("shake_timer", 0.0), 0.18 if hit_wall else 0.10
            )
            game_state["shake_magnitude"] = max(
                game_state.get("shake_magnitude", 0.0), 6.0 if hit_wall else 3.5
            )

    def update_rampart_throw(self, dt, game_state):
        """被投掷目标的飞行结算：每100距离44伤害（不足折算），最远600；撞墙或落地。"""
        if not self.design_rampart_flying:
            return
        if not self.alive:
            self.design_rampart_flying = False
            self.design_rampart_source = None
            return
        speed = self.design_rampart_vel.length()
        if speed <= 1e-9:
            self._rampart_finish_flight(game_state, hit_wall=False)
            return
        remaining_max = max(0.0, RAMPART_MAX_THROW_DISTANCE - self.design_rampart_traveled)
        if remaining_max <= 1e-9:
            self._rampart_finish_flight(game_state, hit_wall=False)
            return
        direction = self.design_rampart_vel / speed
        if direction.x > 0:
            wall_distance = (ARENA_RECT.right - self.radius) - self.pos.x
        elif direction.x < 0:
            wall_distance = self.pos.x - (ARENA_RECT.left + self.radius)
        elif direction.y > 0:
            wall_distance = (ARENA_RECT.bottom - self.radius) - self.pos.y
        else:
            wall_distance = self.pos.y - (ARENA_RECT.top + self.radius)
        wall_distance = max(0.0, wall_distance)
        will_hit_wall = wall_distance <= remaining_max + 1e-9
        move_distance = min(speed * dt, remaining_max)
        if will_hit_wall:
            move_distance = min(move_distance, wall_distance)
        self.pos += direction * move_distance
        if will_hit_wall:
            self.pos.x = clamp(
                self.pos.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius
            )
            self.pos.y = clamp(
                self.pos.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius
            )
        self.update_rect()
        self.design_rampart_traveled += move_distance
        source = self.design_rampart_source
        while self.design_rampart_traveled >= self.design_rampart_next_tick - 1e-9:
            self.design_rampart_next_tick += 100.0
            if source is not None and getattr(source, "alive", False):
                tick_damage = float(
                    math.floor(
                        float(getattr(source, "base_attack_damage", 0.0))
                        * RAMPART_FLIGHT_ATTACK_RATIO
                        + 1e-9
                    )
                )
                if tick_damage > 0:
                    self.take_damage(
                        tick_damage,
                        source=source,
                        damage_type="design_physical_rampart_throw",
                        game_state=game_state,
                    )
                    if game_state is not None:
                        spawn_attack_impact(
                            game_state, self.pos, RAMPART_COLOR,
                            radius=12, thickness=2, burst_count=8,
                        )
            if not self.alive:
                self.design_rampart_flying = False
                self.design_rampart_source = None
                return
        if not self.alive:
            self.design_rampart_flying = False
            self.design_rampart_source = None
            return
        if will_hit_wall and move_distance >= wall_distance - 1e-9:
            self._rampart_finish_flight(game_state, hit_wall=True)
            return
        if (
            not will_hit_wall
            and self.design_rampart_traveled >= RAMPART_MAX_THROW_DISTANCE - 1e-9
        ):
            self._rampart_finish_flight(game_state, hit_wall=False)

    def update_rampart(self, dt, game_state):
        """152 碎墙力士：蛮力衰减 + 蓄力推进。"""
        if self.design_rampart_rage_timer > 0:
            self.design_rampart_rage_timer = max(0.0, self.design_rampart_rage_timer - dt)
            if self.design_rampart_rage_timer == 0:
                self.design_rampart_rage = 0
        if getattr(self, "design_rampart_imbalance_timer", 0.0) > 0:
            self.design_rampart_imbalance_timer = max(
                0.0, self.design_rampart_imbalance_timer - dt
            )
            if self.design_rampart_imbalance_timer <= 1e-9:
                self.design_rampart_imbalance_timer = 0.0
        if not self.is_rampart_breaker():
            return
        # 蓄力期间自身阵亡 → 投掷取消（目标原地落下，不结算撞墙）
        if self.design_rampart_charge_timer > 0 and not self.alive:
            self.rampart_interrupt_charge()
            return
        if self.design_rampart_charge_timer <= 0:
            return
        target = self.design_rampart_grab_target
        if target is not None and not target.alive:
            self.rampart_interrupt_charge()
            return
        self.design_rampart_charge_timer = max(0.0, self.design_rampart_charge_timer - dt)
        if target is not None and target.alive:
            # 抓住期间把目标固定在身侧
            carry = pygame.Vector2(0, -1) * (self.radius + target.radius + 2.0)
            target.pos = self.pos + carry
            target.update_rect()
        if self.design_rampart_charge_timer <= 0:
            self.rampart_throw(game_state)

    def is_battle_medic(self):
        return self.job_name == MEDIC_JOB_NAME

    def add_medic_warwound(self, amount):
        amount = float(math.floor(max(0.0, float(amount)) + 1e-9))
        if amount <= 0:
            return
        self.design_medic_warwound = float(
            math.floor(
                min(
                    MEDIC_WARWOUND_MAX,
                    float(self.design_medic_warwound) + amount,
                )
                + 1e-9
            )
        )

    def medic_on_hit(self, dealt, target=None, game_state=None):
        """【战地包扎】：实际伤害60%自愈并等量分享给120内最低血友方英雄；双方溢出归自身战伤。"""
        if not self.is_battle_medic() or dealt <= 0:
            return 0.0
        heal_amount = float(
            math.floor(
                float(dealt) * MEDIC_LIFESTEAL_RATIO + 1e-9
            )
        )
        if heal_amount <= 0:
            return 0.0
        healed_self = self.heal(heal_amount)
        if game_state is not None and healed_self > 0:
            spawn_attack_impact(
                game_state, self.pos, MEDIC_COLOR,
                radius=10, thickness=2, burst_count=6,
            )
        actual_self = float(
            math.floor(max(0.0, float(healed_self)) + 1e-9)
        )
        warwound_gain = max(0.0, heal_amount - actual_self)
        shared = float(
            math.floor(
                heal_amount * MEDIC_SHARE_RATIO + 1e-9
            )
        )
        if shared > 0 and game_state is not None:
            allies = [
                unit
                for unit in game_state.get("characters", [])
                if unit.alive
                and unit is not self
                and unit.owner_id == self.owner_id
                and isinstance(unit, Character)
                and (unit.pos - self.pos).length() <= MEDIC_SHARE_RADIUS
            ]
            if allies:
                ally = min(allies, key=lambda unit: (unit.hp / max(1.0, unit.max_hp), (unit.pos - self.pos).length_squared()))
                healed_ally = ally.heal(shared)
                actual_ally = float(
                    math.floor(max(0.0, float(healed_ally)) + 1e-9)
                )
                warwound_gain += max(0.0, shared - actual_ally)
                if game_state is not None:
                    game_state["beam_events"].append(BeamEvent(self.pos, ally.pos, MEDIC_COLOR))
                    spawn_attack_impact(
                        game_state, ally.pos, MEDIC_COLOR,
                        radius=9, thickness=2, burst_count=5,
                    )
        if warwound_gain > 0:
            self.add_medic_warwound(warwound_gain)
        self.design_medic_flash = 0.25
        return healed_self

    def begin_medic_stance(self):
        self.design_medic_stance = True
        self.design_medic_stance_tick = 0.0
        self.design_medic_flash = 0.3

    def update_medic(self, dt, game_state=None):
        """153 圣拳战医：圣战姿态每自然秒消耗20战伤；不足20立即结束。"""
        if self.design_medic_flash > 0:
            self.design_medic_flash = max(0.0, self.design_medic_flash - dt)
        if not self.design_medic_stance:
            self.design_medic_stance_tick = 0.0
            return
        if not self.alive:
            self.design_medic_stance = False
            self.design_medic_warwound = 0.0
            self.design_medic_stance_tick = 0.0
            return
        if self.design_medic_warwound < MEDIC_STANCE_DRAIN:
            self.design_medic_stance = False
            self.design_medic_stance_tick = 0.0
            return
        self.design_medic_stance_tick += dt
        while self.design_medic_stance_tick >= 1.0 - 1e-9:
            self.design_medic_stance_tick -= 1.0
            if self.design_medic_warwound < MEDIC_STANCE_DRAIN:
                self.design_medic_stance = False
                self.design_medic_stance_tick = 0.0
                break
            self.design_medic_warwound = max(
                0.0, self.design_medic_warwound - MEDIC_STANCE_DRAIN
            )
            if self.design_medic_warwound < MEDIC_STANCE_MIN_WARWOUND:
                self.design_medic_stance = False
                self.design_medic_stance_tick = 0.0
                break

    def is_snowball_mage(self):
        return self.job_name == SNOWBALL_JOB_NAME

    def snow_true_damage(self, target, game_state=None):
        """【凛冬回响】：目标被冰冻时对其造成 (1% 最大生命 + 20) 真实伤害。"""
        if target is None or not getattr(target, "alive", False):
            return 0.0
        if target.owner_id == self.owner_id:
            return 0.0
        amount = float(getattr(target, "max_hp", 0.0)) * SNOW_TRUE_HP_RATIO + SNOW_TRUE_FLAT
        dealt = target.take_damage(amount, source=self, damage_type="true_snow_reverberation", game_state=game_state)
        if game_state is not None and dealt > 0:
            spawn_attack_impact(game_state, target.pos, SNOW_COLOR, radius=26, thickness=3, burst_count=14)
        return dealt

    def apply_snow_mark(self, target, stacks=1, game_state=None):
        """【霜标】：技能命中叠层；满 3 层冰冻 3 秒并清空。"""
        if not self.is_snowball_mage() or target is None or not getattr(target, "alive", False):
            return
        if not hasattr(target, "design_snow_mark"):
            return
        target.design_snow_mark = min(SNOW_MARK_MAX, int(target.design_snow_mark) + max(1, int(stacks)))
        target.design_snow_mark_timer = SNOW_MARK_DURATION
        self.gain_mp_scaled(SNOW_MARK_MP_GAIN * max(1, int(stacks)), "snow_mark")
        if target.design_snow_mark >= SNOW_MARK_MAX:
            target.design_snow_mark = 0
            target.design_snow_mark_timer = 0.0
            if hasattr(target, "apply_freeze"):
                target.apply_freeze(SNOW_MARK_FREEZE)
            if game_state is not None:
                spawn_attack_impact(game_state, target.pos, SNOW_COLOR, radius=30, thickness=4, burst_count=18)

    def begin_snowball(self, game_state):
        self.design_snow_bounce_left = SNOWBALL_BOUNCES
        self.design_snow_bounce_timer = 0.0
        self.design_snow_bounce_power = SNOWBALL_FIRST_DAMAGE
        self.design_snow_bounce_hit_ids = []
        self.design_snow_bounce_last_pos = None

    def _snowball_pick_target(self, game_state):
        if game_state is None:
            return None
        candidates = [
            unit
            for unit in get_targetables(game_state)
            if unit.alive and unit.owner_id != self.owner_id
        ]
        if not candidates:
            return None
        origin = self.design_snow_bounce_last_pos if self.design_snow_bounce_last_pos is not None else self.pos
        fresh = [unit for unit in candidates if id(unit) not in self.design_snow_bounce_hit_ids]
        pool = fresh if fresh else candidates
        near = [unit for unit in pool if (unit.pos - origin).length() <= SNOWBALL_RANGE + getattr(unit, "radius", 0.0)]
        if not near:
            return None
        return min(near, key=lambda unit: (unit.pos - origin).length_squared())

    def update_snowball(self, dt, game_state):
        """154 雪球术士：雪球弹射链推进（每段 0.10 秒）。"""
        if self.design_snow_flash > 0:
            self.design_snow_flash = max(0.0, self.design_snow_flash - dt)
        if self.design_snow_mark_timer > 0:
            self.design_snow_mark_timer = max(0.0, self.design_snow_mark_timer - dt)
            if self.design_snow_mark_timer == 0:
                self.design_snow_mark = 0
        if self.design_snow_bounce_left <= 0:
            return
        if not self.alive:
            self.design_snow_bounce_left = 0
            return
        self.design_snow_bounce_timer -= dt
        if self.design_snow_bounce_timer > 0:
            return
        target = self._snowball_pick_target(game_state)
        if target is None:
            self.design_snow_bounce_left = 0
            return
        origin = self.design_snow_bounce_last_pos if self.design_snow_bounce_last_pos is not None else self.pos
        self.design_snow_bounce_last_pos = pygame.Vector2(target.pos)
        self.design_snow_bounce_left -= 1
        self.design_snow_bounce_timer = SNOWBALL_SEGMENT_TIME
        self.design_snow_bounce_hit_ids.append(id(target))
        damage = self.design_snow_bounce_power
        self.design_snow_bounce_power *= SNOWBALL_DECAY
        dealt = target.take_damage(damage, source=self, damage_type="design_spell_snowball", game_state=game_state)
        if game_state is not None:
            game_state["beam_events"].append(BeamEvent(origin, target.pos, SNOW_COLOR))
            spawn_attack_impact(game_state, target.pos, SNOW_COLOR, radius=12, thickness=2, burst_count=8)
        if dealt > 0 and isinstance(target, Character):
            self.apply_snow_mark(target, 1, game_state)
        self.design_snow_flash = 0.20

    def is_frost_coffin_mage(self):
        return self.job_name == FROSTCOFFIN_JOB_NAME

    def apply_frost_chill(self, target, stacks=1, game_state=None):
        """【寒霜侵蚀】：叠层（上限 5，6 秒刷新），每层减速并提升其受到的法术伤害。"""
        if target is None or not getattr(target, "alive", False):
            return
        if not hasattr(target, "design_frost_chill"):
            return
        target.design_frost_chill = min(FROST_CHILL_MAX, int(target.design_frost_chill) + max(1, int(stacks)))
        target.design_frost_chill_timer = FROST_CHILL_DURATION
        if hasattr(target, "apply_slow"):
            target.apply_slow(target.design_frost_chill * FROST_CHILL_SLOW_PER, 1.2)
        if game_state is not None:
            spawn_attack_impact(game_state, target.pos, FROST_COLOR, radius=12, thickness=2, burst_count=6)

    def frost_burst(self, target, game_state=None):
        """【霜爆】：目标被冻结时，按其寒霜层数造成真伤并清空层数。"""
        stacks = int(getattr(target, "design_frost_chill", 0))
        if stacks <= 0:
            return 0.0
        amount = stacks * FROST_BURST_PER_STACK
        target.design_frost_chill = 0
        target.design_frost_chill_timer = 0.0
        dealt = target.take_damage(amount, source=self, damage_type="true_frost_burst", game_state=game_state)
        if game_state is not None and dealt > 0:
            spawn_attack_impact(game_state, target.pos, FROST_COLOR, radius=24, thickness=3, burst_count=14)
        return dealt

    def begin_frost_coffin(self, target, stacks, game_state=None):
        """【冰封棺椁】：冻结目标并附加冰棺（禁疗 + 法术易伤 40%），解冻时碎裂。"""
        self.design_frost_flash = 0.3
        if target is None or not getattr(target, "alive", False):
            return False
        shatter = max(0.0, stacks * FROST_COFFIN_SHATTER_PER_STACK)
        if hasattr(target, "apply_freeze"):
            target.apply_freeze(FROST_COFFIN_FREEZE)
        if target.stun_timer <= 0:
            return False  # 被免控：冰棺不生效，层数保留
        target.design_frost_chill = 0
        target.design_frost_chill_timer = 0.0
        target.design_frost_coffin_timer = FROST_COFFIN_FREEZE
        target.design_frost_coffin_amp_timer = FROST_COFFIN_FREEZE
        target.design_frost_coffin_shatter = shatter
        target.design_frost_coffin_owner = self
        if game_state is not None:
            spawn_attack_impact(game_state, target.pos, FROST_COLOR, radius=30, thickness=4, burst_count=18)
        return True

    def _frost_coffin_shatter(self, game_state=None):
        amount = self.design_frost_coffin_shatter
        owner = self.design_frost_coffin_owner
        self.design_frost_coffin_shatter = 0.0
        self.design_frost_coffin_owner = None
        if amount <= 0 or owner is None or not getattr(owner, "alive", False):
            return
        self.take_damage(amount, source=owner, damage_type="true_frost_coffin_shatter", game_state=game_state)
        if game_state is not None:
            spawn_attack_impact(game_state, self.pos, (250, 253, 255), radius=34, thickness=4, burst_count=20)

    def update_frost_coffin(self, dt, game_state=None):
        """155 霜棺巫师：寒霜衰减 + 冰棺禁疗/易伤计时与解冻碎裂。"""
        if self.design_frost_flash > 0:
            self.design_frost_flash = max(0.0, self.design_frost_flash - dt)
        if self.design_frost_chill_timer > 0:
            self.design_frost_chill_timer = max(0.0, self.design_frost_chill_timer - dt)
            if self.design_frost_chill_timer == 0:
                self.design_frost_chill = 0
        if self.design_frost_coffin_amp_timer > 0:
            self.design_frost_coffin_amp_timer = max(0.0, self.design_frost_coffin_amp_timer - dt)
        if self.design_frost_coffin_timer > 0:
            self.design_frost_coffin_timer = max(0.0, self.design_frost_coffin_timer - dt)
            if self.design_frost_coffin_timer == 0:
                self._frost_coffin_shatter(game_state)

    def is_breakpoint_duelist(self):
        return self.job_name == BREAKPOINT_JOB_NAME

    def apply_break_mark(self, target, stacks=1, game_state=None):
        """【破】：叠层（上限 4），获得时刷新 12 秒计时。"""
        if target is None or not getattr(target, "alive", False):
            return
        if not hasattr(target, "design_break_mark"):
            return
        target.design_break_mark = min(BREAK_MARK_MAX, int(target.design_break_mark) + max(1, int(stacks)))
        target.design_break_mark_timer = BREAK_MARK_DURATION
        self.design_break_flash = 0.25
        if game_state is not None:
            spawn_attack_impact(game_state, target.pos, BREAK_COLOR, radius=14, thickness=2, burst_count=8)

    def break_chase_strike(self, target, base_damage, game_state=None):
        """【追击】：对单个目标按层数打出 n 段 50% 普攻伤害（不叠破、不消耗、不给 MP）。"""
        if target is None or not getattr(target, "alive", False):
            return 0.0
        stacks = int(getattr(target, "design_break_mark", 0))
        if stacks <= 0:
            return 0.0
        total = 0.0
        if game_state is not None:
            game_state["beam_events"].append(
                BeamEvent(self.pos, target.pos, BREAK_COLOR_DEEP)
            )
        for _ in range(stacks):
            if not target.alive:
                break
            dealt = target.take_damage(
                base_damage * BREAK_CHASE_RATIO,
                source=self,
                damage_type="design_physical_breakpoint_chase",
                game_state=game_state,
            )
            total += dealt
            if dealt > 0:
                notify_chase_triggered(self, target)
            if game_state is not None:
                spawn_attack_impact(game_state, target.pos, BREAK_COLOR_DEEP, radius=10, thickness=2, burst_count=5)
        if total > 0:
            self.design_break_flash = 0.25
        return total

    def update_vulnerable(self, dt):
        if self.design_vulnerable_timer > 0:
            self.design_vulnerable_timer = max(0.0, self.design_vulnerable_timer - dt)
        if getattr(self, "design_spell_vulnerable_timer", 0.0) > 0:
            self.design_spell_vulnerable_timer = max(0.0, self.design_spell_vulnerable_timer - dt)

    def update_needle_pinhole(self, dt):
        if self.design_needle_pinhole_timer > 0:
            self.design_needle_pinhole_timer = max(0.0, self.design_needle_pinhole_timer - dt)
            if self.design_needle_pinhole_timer == 0:
                self.design_needle_pinhole = 0

    def update_break(self, dt, game_state=None):
        """156 破军剑客：破标记自然衰减（12 秒未刷新则清空）。"""
        if self.design_break_flash > 0:
            self.design_break_flash = max(0.0, self.design_break_flash - dt)
        if self.design_break_mark <= 0:
            return
        self.design_break_mark_timer = max(0.0, self.design_break_mark_timer - dt)
        if self.design_break_mark_timer <= 1e-9:
            self.design_break_mark_timer = 0.0
            self.design_break_mark = 0

    def is_ammo_relay(self):
        return self.job_name == AMMO_JOB_NAME

    def cooperative_basic_attack(self, target, game_state):
        """协同普攻：按该队友自身普攻规则结算，不占其攻击冷却，无视距离。"""
        if (
            not self.alive
            or target is None
            or not getattr(target, "alive", False)
            or game_state is None
        ):
            return False
        saved_cooldown = self.attack_cooldown
        saved_weapon_cooldown = (
            self.held_weapon.get("cooldown")
            if getattr(self, "held_weapon", None) is not None
            else None
        )
        previous_force = getattr(self, "_design_force_basic_range", None)
        distance = (target.pos - self.pos).length()
        self._design_force_basic_range = max(2000.0, distance + 800.0)
        try:
            self.fire_basic_attack(target, game_state)
        finally:
            self.attack_cooldown = saved_cooldown
            if getattr(self, "held_weapon", None) is not None and saved_weapon_cooldown is not None:
                self.held_weapon["cooldown"] = saved_weapon_cooldown
            if previous_force is None:
                if hasattr(self, "_design_force_basic_range"):
                    delattr(self, "_design_force_basic_range")
            else:
                self._design_force_basic_range = previous_force
        return True

    def begin_ammo_support(self):
        """【弹幕支援】：装填 5 发支援弹，进入装填期。"""
        self.design_ammo_bullets = AMMO_BULLETS
        self.design_ammo_state = True
        self.design_ammo_timer = AMMO_DURATION
        self.design_ammo_idle = 0.0

    def end_ammo_support(self):
        self.design_ammo_state = False
        self.design_ammo_bullets = 0
        self.design_ammo_timer = 0.0
        self.design_ammo_idle = 0.0

    def _ammo_wants_chase(self, unit):
        return getattr(unit, "is_breakpoint_duelist", None) is not None and unit.is_breakpoint_duelist()

    def pick_air_strike_ally(self, game_state):
        """选空投队友：优先具备【追击】机制的队友，其次按攻击力最高。"""
        if game_state is None:
            return None
        allies = [
            unit
            for unit in game_state.get("characters", [])
            if getattr(unit, "alive", False)
            and unit.owner_id == self.owner_id
            and unit is not self
            and isinstance(unit, Character)
        ]
        if not allies:
            return None
        return max(
            allies,
            key=lambda unit: (
                1 if self._ammo_wants_chase(unit) else 0,
                unit.get_current_basic_damage(),
            ),
        )

    def _ammo_nearest_enemy(self, game_state, origin):
        if game_state is None:
            return None
        enemies = [
            unit
            for unit in get_targetables(game_state)
            if getattr(unit, "alive", False) and unit.owner_id != self.owner_id
        ]
        if not enemies:
            return None
        return min(enemies, key=lambda unit: (unit.pos - pygame.Vector2(origin)).length_squared())

    def consume_ammo_bullet(self, target, game_state=None):
        """消耗1发支援弹：420%基础攻击追击法伤 + 协同普攻；目标死亡转移最近敌人。"""
        if not self.is_ammo_relay() or not self.design_ammo_state or self.design_ammo_bullets <= 0:
            return 0.0
        if game_state is None:
            game_state = runtime._LIVE_GAME_STATE
        if target is None or not getattr(target, "alive", False):
            return 0.0
        self.design_ammo_bullets -= 1
        self.design_ammo_idle = 0.0
        bullet_damage = float(
            math.floor(
                float(self.base_attack_damage) * AMMO_CHASE_ATTACK_RATIO + 1e-9
            )
        )
        dealt = target.take_damage(
            bullet_damage,
            source=self,
            damage_type="design_spell_ammo_chase",
            game_state=game_state,
        )
        if game_state is not None:
            game_state["beam_events"].append(BeamEvent(self.pos, target.pos, AMMO_COLOR))
            spawn_attack_impact(game_state, target.pos, AMMO_COLOR, radius=14, thickness=2, burst_count=8)
            if not target.alive:
                target = self._ammo_nearest_enemy(game_state, self.pos)
                if target is None:
                    self.end_ammo_support()
                    return dealt
            ally = self.pick_air_strike_ally(game_state)
            if ally is not None and getattr(target, "alive", False):
                ally.cooperative_basic_attack(target, game_state)
                game_state["beam_events"].append(BeamEvent(ally.pos, target.pos, AMMO_COLOR_DEEP))
                spawn_attack_impact(game_state, target.pos, AMMO_COLOR_DEEP, radius=16, thickness=3, burst_count=10)
        if self.design_ammo_bullets <= 0:
            self.end_ammo_support()
        elif game_state is not None and self._ammo_nearest_enemy(game_state, self.pos) is None:
            self.end_ammo_support()
        return dealt

    def update_ammo(self, dt, game_state=None):
        """157 弹药中继师：20秒/5弹；无敌人立即结束；3秒无联动自动射击。"""
        if not self.is_ammo_relay() or not self.design_ammo_state:
            return
        if not self.alive:
            self.end_ammo_support()
            return
        if game_state is None or self._ammo_nearest_enemy(game_state, self.pos) is None:
            self.end_ammo_support()
            return
        self.design_ammo_timer = max(0.0, self.design_ammo_timer - dt)
        if self.design_ammo_timer <= 1e-9:
            self.design_ammo_timer = 0.0
            self.end_ammo_support()
            return
        self.design_ammo_idle += dt
        if self.design_ammo_idle >= AMMO_IDLE_TRIGGER:
            target = self._ammo_nearest_enemy(game_state, self.pos)
            if target is None:
                self.end_ammo_support()
                return
            self.consume_ammo_bullet(target, game_state)

    def is_scattergunner(self):
        return self.job_name == SCATTER_JOB_NAME

    def scatter_can_fire(self):
        return self.is_scattergunner() and self.design_scatter_reload <= 0 and self.design_scatter_shells > 0

    def scatter_begin_reload(self, seconds=None):
        if not self.is_scattergunner():
            return
        duration = SCATTER_RELOAD_TIME if seconds is None else seconds
        # 快装：本弹匣任意一次霰弹有目标命中≥4枚，则本次装填-0.5秒（每次装填仅一次）
        if self.design_scatter_fast_pending:
            duration = max(0.5, duration - SCATTER_FAST_RELOAD_CUT)
            self.design_scatter_fast_used = True
        else:
            self.design_scatter_fast_used = False
        self.design_scatter_fast_pending = False
        self.design_scatter_reload = max(0.5, duration)
        self.design_scatter_reload_total = self.design_scatter_reload
        self.design_scatter_shells = 0

    def scatter_register_hit(self, target, game_state=None):
        """统计单次霰弹对同一目标的命中弹丸数，并施加碎甲。"""
        if not self.is_scattergunner() or target is None or not getattr(target, "alive", False):
            return
        key = id(target)
        self.design_scatter_hits[key] = int(self.design_scatter_hits.get(key, 0)) + 1
        hits = self.design_scatter_hits[key]
        # 快装：任一次霰弹中任意目标命中≥4，记入本弹匣，供下一次装填减0.5秒
        if hits >= SCATTER_FAST_RELOAD_HITS:
            self.design_scatter_fast_pending = True
        if hits >= 2 and hasattr(target, "design_scatter_break_timer"):
            amp = min(SCATTER_BREAK_LIFT_CAP, (hits - 1) * SCATTER_BREAK_LIFT_PER)
            if amp > target.design_scatter_break_amp:
                target.design_scatter_break_amp = amp
            target.design_scatter_break_timer = SCATTER_BREAK_DURATION

    def scatter_fire_volley(self, direction, damage, game_state, hits_counter=None):
        """12枚±15°均匀射线→每目标命中1~6枚；逐枚结算后才触发碎甲与快装标记。"""
        if game_state is None:
            return
        direction = pygame.Vector2(direction)
        if direction.length_squared() <= 1e-6:
            direction = random_unit_vector()
        direction = direction.normalize()
        if hits_counter is not None:
            hits_counter.clear()
        self.design_scatter_flash = 0.18
        half = SCATTER_SPREAD_DEG * 0.5
        ray_angles = []
        for index in range(SCATTER_PELLETS):
            if SCATTER_PELLETS <= 1:
                ray_angles.append(0.0)
            else:
                ray_angles.append(
                    -half + SCATTER_SPREAD_DEG * index / (SCATTER_PELLETS - 1)
                )
        targets = [
            unit
            for unit in get_targetables(game_state)
            if getattr(unit, "alive", False)
            and unit.owner_id != self.owner_id
        ]
        ray_hits = {}
        for angle in ray_angles:
            ray_dir = direction.rotate(angle)
            best_target = None
            best_projection = None
            for unit in targets:
                if not getattr(unit, "alive", False):
                    continue
                rel = unit.pos - self.pos
                projection = rel.dot(ray_dir)
                if projection < -getattr(unit, "radius", 0.0) or projection > SCATTER_PELLET_RANGE:
                    continue
                perpendicular = abs(rel.x * ray_dir.y - rel.y * ray_dir.x)
                if perpendicular > getattr(unit, "radius", 0.0):
                    continue
                if best_projection is None or projection < best_projection:
                    best_projection = projection
                    best_target = unit
            if best_target is not None:
                key = id(best_target)
                ray_hits[key] = ray_hits.get(key, 0) + 1
        pellet_damage = float(max(0.0, math.floor(float(damage) + 1e-9)))
        for unit in targets:
            key = id(unit)
            raw_hits = int(ray_hits.get(key, 0))
            if raw_hits <= 0:
                continue
            distance = (unit.pos - self.pos).length()
            distance_ratio = clamp(distance / max(1.0, SCATTER_PELLET_RANGE), 0.0, 1.0)
            max_by_distance = int(
                SCATTER_MAX_PELLET_HITS - math.floor(distance_ratio * 5.0 + 1e-9)
            )
            max_by_distance = max(
                SCATTER_MIN_PELLET_HITS,
                min(SCATTER_MAX_PELLET_HITS, max_by_distance),
            )
            hit_count = max(1, min(max_by_distance, raw_hits))
            if hits_counter is not None:
                hits_counter[key] = hit_count
            applied_hits = 0
            for _ in range(hit_count):
                if not unit.alive:
                    break
                unit.take_damage(
                    pellet_damage,
                    source=self,
                    damage_type="design_physical_scatter_pellet",
                    game_state=game_state,
                )
                applied_hits += 1
            if applied_hits >= SCATTER_FAST_RELOAD_HITS:
                self.design_scatter_fast_pending = True
            if (
                isinstance(unit, Character)
                and applied_hits >= 2
                and unit.alive
            ):
                amp = min(
                    SCATTER_BREAK_LIFT_CAP,
                    (applied_hits - 1) * SCATTER_BREAK_LIFT_PER,
                )
                if amp > unit.design_scatter_break_amp:
                    unit.design_scatter_break_amp = amp
                unit.design_scatter_break_timer = SCATTER_BREAK_DURATION
            if game_state is not None:
                spawn_attack_impact(
                    game_state, unit.pos, SCATTER_COLOR_DEEP,
                    radius=10, thickness=2, burst_count=max(3, applied_hits + 2),
                )
        # 视觉弹丸：12条均匀射线；真实伤害已在命中枚数判定中即时结算
        for angle in ray_angles:
            spawn_design_projectile(
                self,
                game_state,
                direction.rotate(angle),
                0.0,
                "design_visual_scatter_pellet",
                SCATTER_COLOR,
                speed=SCATTER_PELLET_SPEED,
                max_range=SCATTER_PELLET_RANGE,
            )
        game_state["shake_timer"] = max(game_state.get("shake_timer", 0.0), 0.06)
        game_state["shake_magnitude"] = max(game_state.get("shake_magnitude", 0.0), 3.0)

    def scatter_interrupt_blast(self):
        """倾泻中受到硬控：终止倾泻，剩余子弹回弹匣，不触发9秒装填。"""
        if not self.is_scattergunner() or self.design_scatter_blast_left <= 0:
            return False
        self.design_scatter_shells = max(
            int(self.design_scatter_shells),
            int(self.design_scatter_blast_left),
        )
        self.design_scatter_blast_left = 0
        self.design_scatter_blast_timer = 0.0
        return True

    def update_scattergun(self, dt, game_state=None):
        """158 破片枪手：装填计时 / 全弹倾泻推进 / 碎甲计时。"""
        if self.design_scatter_flash > 0:
            self.design_scatter_flash = max(0.0, self.design_scatter_flash - dt)
        if self.design_scatter_break_timer > 0:
            self.design_scatter_break_timer = max(0.0, self.design_scatter_break_timer - dt)
            if self.design_scatter_break_timer <= 1e-9:
                self.design_scatter_break_timer = 0.0
                self.design_scatter_break_amp = 0.0
        if not self.is_scattergunner():
            return
        if self.design_scatter_reload > 0:
            self.design_scatter_reload = max(0.0, self.design_scatter_reload - dt)
            if self.design_scatter_reload <= 1e-9:
                self.design_scatter_reload = 0.0
                self.design_scatter_shells = SCATTER_SHELLS
        # 全弹倾泻
        if self.design_scatter_blast_left <= 0:
            return
        self.design_scatter_blast_timer -= dt
        if self.design_scatter_blast_timer > 1e-9:
            return
        if not self.alive:
            self.design_scatter_blast_left = 0
            self.design_scatter_blast_timer = 0.0
            return
        if game_state is None:
            return
        target = select_nearest_enemy(self, game_state["characters"])
        if target is None:
            self.design_scatter_shells = max(
                int(self.design_scatter_shells),
                int(self.design_scatter_blast_left),
            )
            self.design_scatter_blast_left = 0
            self.design_scatter_blast_timer = 0.0
            return
        direction = target.pos - self.pos
        if direction.length_squared() <= 1e-6:
            direction = random_unit_vector()
        burst_damage = float(
            math.floor(
                float(self.base_attack_damage) * SCATTER_BLAST_DAMAGE_MULT + 1e-9
            )
        )
        notify_bullet_used(self, target, game_state)
        self.scatter_fire_volley(direction, burst_damage, game_state, self.design_scatter_hits)
        self.design_scatter_blast_left -= 1
        self.design_scatter_blast_timer = SCATTER_BLAST_INTERVAL
        if self.design_scatter_blast_left <= 0:
            self.scatter_begin_reload(SCATTER_BLAST_RELOAD)
            self.design_scatter_blast_timer = 0.0

    def is_needle_runner(self):
        return self.job_name == NEEDLE_JOB_NAME

    def needle_can_fire(self):
        return self.is_needle_runner() and self.design_needle_reload <= 0 and self.design_needle_mag > 0

    def needle_begin_reload(self):
        self.design_needle_reload = NEEDLE_RELOAD_TIME
        self.design_needle_mag = 0

    def needle_register_bullet(self):
        """统计打出的针刺弹（MP改由命中每发+0.5结算）。"""
        self.design_needle_bullet_count += 1

    def needle_register_hit(self, target, game_state=None):
        """每发命中+0.5MP；同一敌方英雄累计10发叠1层针孔（满层停止计数）。"""
        if target is None or not getattr(target, "alive", False):
            return
        self.gain_mp(NEEDLE_CHARGE_PER_HIT, "needle_hit")
        if not isinstance(target, Character) or not hasattr(target, "design_needle_pinhole"):
            return
        if int(target.design_needle_pinhole) >= NEEDLE_PINHOLE_MAX:
            return
        key = id(target)
        self.design_needle_hit_counts[key] = int(self.design_needle_hit_counts.get(key, 0)) + 1
        if self.design_needle_hit_counts[key] >= NEEDLE_PINHOLE_HITS:
            self.design_needle_hit_counts[key] -= NEEDLE_PINHOLE_HITS
            target.design_needle_pinhole = min(NEEDLE_PINHOLE_MAX, int(target.design_needle_pinhole) + 1)
            target.design_needle_pinhole_timer = NEEDLE_PINHOLE_DURATION
            if game_state is not None:
                spawn_attack_impact(game_state, target.pos, NEEDLE_COLOR, radius=14, thickness=2, burst_count=8)

    def needle_dodge_direction(self, game_state=None, source_pos=None):
        """闪身方向：默认远离最近敌人；靠墙时改为远离墙体。"""
        pos = pygame.Vector2(self.pos)
        enemy_dir = None
        if game_state is not None:
            enemies = [
                unit
                for unit in get_targetables(game_state)
                if getattr(unit, "alive", False) and unit.owner_id != self.owner_id
            ]
            if enemies:
                nearest = min(enemies, key=lambda unit: (unit.pos - pos).length_squared())
                delta = pos - nearest.pos
                if delta.length_squared() > 1e-6:
                    enemy_dir = delta.normalize()
        if enemy_dir is None and source_pos is not None:
            delta = pos - pygame.Vector2(source_pos)
            if delta.length_squared() > 1e-6:
                enemy_dir = delta.normalize()
        # 靠墙判定：离最近墙面小于闪避距离 + 体型时，改为远离该墙面
        margins = {
            "left": pos.x - ARENA_RECT.left,
            "right": ARENA_RECT.right - pos.x,
            "top": pos.y - ARENA_RECT.top,
            "bottom": ARENA_RECT.bottom - pos.y,
        }
        wall = min(margins, key=margins.get)
        if margins[wall] < NEEDLE_DODGE_DISTANCE + self.radius:
            wall_dir = {
                "left": pygame.Vector2(1.0, 0.0),
                "right": pygame.Vector2(-1.0, 0.0),
                "top": pygame.Vector2(0.0, 1.0),
                "bottom": pygame.Vector2(0.0, -1.0),
            }[wall]
            return wall_dir
        if enemy_dir is not None:
            return enemy_dir
        return random_unit_vector()

    def needle_try_dodge(self, source_pos=None, game_state=None):
        """【闪身】：冷却好了就完全闪避该次伤害并位移。"""
        if not self.is_needle_runner() or self.design_needle_dodge_cd > 0:
            return False
        self.design_needle_dodge_cd = NEEDLE_DODGE_COOLDOWN
        self.design_needle_invuln = max(self.design_needle_invuln, NEEDLE_DODGE_INVULN)
        direction = self.needle_dodge_direction(game_state, source_pos)
        target_pos = pygame.Vector2(self.pos) + direction * NEEDLE_DODGE_DISTANCE
        target_pos.x = clamp(target_pos.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
        target_pos.y = clamp(target_pos.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
        self.pos = target_pos
        self.design_needle_flash = 0.25
        return True

    def needle_place_bomb(self, target):
        """【溯伤炸弹】：挂在目标身上 5 秒后必爆。"""
        if target is None or not getattr(target, "alive", False):
            return False
        self.design_needle_bombs.append(
            {
                "target_id": id(target),
                "target": target,
                "timer": NEEDLE_BOMB_DELAY,
                "recorded": 0.0,
                "anchor_pos": None,
            }
        )
        return True

    def update_needle(self, dt, game_state=None):
        """159 针刺游骑：装填 / 闪身冷却 / 无敌 / 炸弹计时与爆炸。"""
        if self.design_needle_flash > 0:
            self.design_needle_flash = max(0.0, self.design_needle_flash - dt)
        if self.design_needle_dodge_cd > 0:
            self.design_needle_dodge_cd = max(0.0, self.design_needle_dodge_cd - dt)
        if self.design_needle_invuln > 0:
            self.design_needle_invuln = max(0.0, self.design_needle_invuln - dt)
        if self.design_needle_reload > 0:
            self.design_needle_reload = max(0.0, self.design_needle_reload - dt)
            if self.design_needle_reload == 0:
                self.design_needle_mag = NEEDLE_MAGAZINE
        if self.design_needle_bombs:
            exploded = []
            for bomb in self.design_needle_bombs:
                pre_target = bomb.get("target")
                if (
                    pre_target is not None
                    and not getattr(pre_target, "alive", False)
                    and bomb.get("anchor_pos") is None
                ):
                    # 目标死亡：炸弹立即脱落在死亡位置，后续不再跟随目标
                    bomb["anchor_pos"] = pygame.Vector2(pre_target.pos)
                bomb["timer"] -= dt
                if bomb["timer"] > 0:
                    continue
                target = bomb["target"]
                anchor = None
                stored_anchor = bomb.get("anchor_pos")
                if stored_anchor is not None:
                    anchor = pygame.Vector2(stored_anchor)
                if target is not None and getattr(target, "alive", False):
                    anchor = pygame.Vector2(target.pos)
                elif target is not None and anchor is None:
                    anchor = pygame.Vector2(target.pos)
                if anchor is None:
                    exploded.append(bomb)
                    continue
                amount = float(
                    math.floor(
                        NEEDLE_BOMB_BASE
                        + bomb["recorded"] * NEEDLE_BOMB_RECORD_RATIO
                        + 1e-9
                    )
                )
                if game_state is not None:
                    spawn_attack_impact(game_state, anchor, NEEDLE_COLOR, radius=NEEDLE_BOMB_RADIUS, thickness=5, burst_count=26)
                    game_state["shake_timer"] = max(game_state.get("shake_timer", 0.0), 0.18)
                    game_state["shake_magnitude"] = max(game_state.get("shake_magnitude", 0.0), 6.0)
                    for unit in get_targetables(game_state):
                        if not unit.alive or unit.owner_id == self.owner_id:
                            continue
                        if (unit.pos - anchor).length() > NEEDLE_BOMB_RADIUS:
                            continue
                        unit.take_damage(amount, source=self, damage_type="design_spell_needle_bomb", game_state=game_state)
                exploded.append(bomb)
            for bomb in exploded:
                if bomb in self.design_needle_bombs:
                    self.design_needle_bombs.remove(bomb)

    def needle_record_damage(self, target, amount):
        """把目标受到的伤害记入挂在它身上的炸弹。"""
        if not self.design_needle_bombs or amount <= 0:
            return
        for bomb in self.design_needle_bombs:
            if bomb["target_id"] == id(target):
                bomb["recorded"] += amount

    def is_leywarden(self):
        return self.job_name == LEY_JOB_NAME

    def ley_shield_cap(self):
        return self.max_hp * LEY_SHIELD_CAP_RATIO

    def ley_armor_reduction(self):
        """【岩甲】：每 100 点护盾提供 4% 减伤，最多 20%。"""
        if not self.is_leywarden() or self.true_shield <= 0:
            return 0.0
        return min(LEY_ARMOR_CAP, (self.true_shield / 100.0) * LEY_ARMOR_PER_100)

    def ley_quake(self, game_state):
        """【地脉震荡】：半径80；英雄伤害50%/非英雄25%转岩盾（向下取整）。"""
        if game_state is None or not self.alive:
            return 0.0
        radius = LEY_QUAKE_RADIUS
        ratio_damage = (
            LEY_EMPOWER_ATTACK_RATIO
            if self.design_ley_empower > 0
            else LEY_QUAKE_ATTACK_RATIO
        )
        damage = float(
            math.floor(float(self.base_attack_damage) * ratio_damage + 1e-9)
        )
        gained = 0.0
        for unit in get_targetables(game_state):
            if not unit.alive or unit.owner_id == self.owner_id:
                continue
            if (unit.pos - self.pos).length() > radius:
                continue
            dealt = unit.take_damage(damage, source=self, damage_type="design_physical_ley_quake", game_state=game_state)
            if dealt <= 0:
                continue
            ratio = LEY_SHIELD_RATIO if isinstance(unit, Character) else LEY_SHIELD_RATIO * LEY_MINION_SHIELD_RATIO
            gained += dealt * ratio
        gained = float(math.floor(gained + 1e-9))
        if gained > 0:
            room = self.ley_shield_cap() - self.true_shield
            if room > 0:
                self.true_shield += min(room, gained)
        spawn_attack_impact(game_state, self.pos, LEY_COLOR, radius=radius, thickness=4, burst_count=18)
        self.design_ley_flash = 0.3
        return gained

    def update_ley(self, dt, game_state=None):
        """160 地脉守望：震荡周期推进与引动计时。"""
        if self.design_ley_flash > 0:
            self.design_ley_flash = max(0.0, self.design_ley_flash - dt)
        if not self.is_leywarden():
            return
        if self.design_ley_empower > 0:
            self.design_ley_empower = max(0.0, self.design_ley_empower - dt)
        if not self.alive:
            return
        self.design_ley_quake_timer -= dt
        if self.design_ley_quake_timer > 0:
            return
        interval = LEY_EMPOWER_INTERVAL if self.design_ley_empower > 0 else LEY_QUAKE_INTERVAL
        self.design_ley_quake_timer = interval
        self.ley_quake(game_state)

    def update_acoustic(self, dt):
        """89 音波大师：施法护盾到期后回收剩余部分。"""
        if self.design_acoustic_shield_timer <= 0:
            return
        self.design_acoustic_shield_timer = max(0.0, self.design_acoustic_shield_timer - dt)
        if self.design_acoustic_shield_timer == 0 and self.design_acoustic_shield_left > 0:
            self.true_shield = max(0.0, self.true_shield - min(self.design_acoustic_shield_left, self.true_shield))
            self.design_acoustic_shield_left = 0.0

    def is_necropuppeteer(self):
        return self.job_name == PUPPET_JOB_NAME

    def puppet_count(self, game_state=None):
        gs = game_state if game_state is not None else runtime._LIVE_GAME_STATE
        if gs is None:
            return 0
        return sum(
            1
            for unit in gs.get("design_summons", [])
            if getattr(unit, "summon_type", "") == "puppet"
            and getattr(unit, "alive", False)
            and getattr(unit, "owner_id", None) == self.owner_id
        )

    def puppet_reduction(self, game_state=None):
        """【牵丝】：每具存活尸偶 -8% 受伤（上限 -32%）。"""
        if not self.is_necropuppeteer():
            return 0.0
        n = self.puppet_count(game_state)
        if n <= 0:
            return 0.0
        return min(PUPPET_REDUCTION_CAP, n * PUPPET_REDUCTION_PER)

    def puppet_inherit_ratio(self):
        """队友阵亡化偶比例：80% + 1%×自身攻击力。"""
        return PUPPET_STAT_RATIO + float(self.base_attack_damage) * 0.01

    def puppet_summon_ratio(self):
        """无偶主动召唤比例：50% + 1%×自身攻击力。"""
        return PUPPET_SELF_RATIO + float(self.base_attack_damage) * 0.01

    def spawn_self_puppet(self, game_state=None):
        """无存活尸偶时主动召唤：继承自身(50+1×攻击力)%属性的远程法术尸偶。"""
        gs = game_state if game_state is not None else runtime._LIVE_GAME_STATE
        if gs is None:
            return False
        gs["design_summons"].append(
            DesignSummon(
                self, "puppet", pygame.Vector2(self.pos),
                source_character=self, ratio=self.puppet_summon_ratio(),
            )
        )
        return True

    def puppet_boost_all(self, game_state=None):
        """【群魂强化】：所有存活尸偶基础属性按层数加法+5%（无上限）。"""
        gs = game_state if game_state is not None else runtime._LIVE_GAME_STATE
        if gs is None:
            return 0
        boosted = 0
        for unit in gs.get("design_summons", []):
            if getattr(unit, "summon_type", "") != "puppet" or not getattr(unit, "alive", False):
                continue
            if getattr(unit, "owner_id", None) != self.owner_id:
                continue
            apply_boost = getattr(unit, "puppet_apply_boost", None)
            if callable(apply_boost):
                apply_boost()
            else:
                boost = getattr(unit, "puppet_boost", 1.0) * (1.0 + PUPPET_BOOST_STEP)
                unit.puppet_boost = boost
                unit.damage = max(1.0, unit.damage * (1.0 + PUPPET_BOOST_STEP))
                unit.max_hp = max(1.0, unit.max_hp * (1.0 + PUPPET_BOOST_STEP))
                unit.hp = min(unit.max_hp, unit.hp * (1.0 + PUPPET_BOOST_STEP))
                unit.speed = max(40.0, unit.speed * (1.0 + PUPPET_BOOST_STEP))
            boosted += 1
        return boosted

    def is_cover_gunner(self):
        return self.job_name == COVER_JOB_NAME

    def cover_chase(self, target, game_state=None, multiplier=1.0, bright=False):
        """【追击】：150%基础攻击物理；必中、不耗弹、不给MP、不触发任何弹药/协同被动。"""
        if target is None or not getattr(target, "alive", False):
            return 0.0
        gs = game_state if game_state is not None else runtime._LIVE_GAME_STATE
        amount = float(
            math.floor(
                float(self.base_attack_damage) * COVER_CHASE_RATIO * multiplier + 1e-9
            )
        )
        dealt = target.take_damage(amount, source=self, damage_type="design_physical_cover_chase", game_state=gs)
        if gs is not None and dealt > 0:
            beam_color = COVER_STREAM_COLOR if bright else COVER_COLOR
            impact_color = COVER_COLOR if bright else COVER_COLOR_DEEP
            gs["beam_events"].append(BeamEvent(self.pos, target.pos, beam_color))
            spawn_attack_impact(
                gs, target.pos, impact_color,
                radius=12 if bright else 10,
                thickness=3 if bright else 2,
                burst_count=10 if bright else 6,
            )
        return dealt

    def _cover_pick_target(self, target, game_state):
        if target is not None and getattr(target, "alive", False):
            return target
        gs = game_state if game_state is not None else runtime._LIVE_GAME_STATE
        if gs is None:
            return None
        enemies = [
            unit
            for unit in gs.get("characters", [])
            if getattr(unit, "alive", False) and unit.owner_id != self.owner_id and isinstance(unit, Character)
        ]
        if not enemies:
            return None
        return min(enemies, key=lambda unit: (unit.pos - self.pos).length_squared())

    def on_ally_bullet_used(self, shooter, target, game_state=None):
        """队友开了一发子弹：被动1 按冷却追击；被动2 按 5% 概率无视冷却追加追击。"""
        if not self.is_cover_gunner() or not self.alive:
            return
        aim = self._cover_pick_target(target, game_state)
        if aim is None:
            return
        # 被动1：协同射击（受内置冷却限制）
        if self.design_cover_cd <= 0:
            self.design_cover_cd = COVER_CHASE_COOLDOWN
            self.cover_chase(aim, game_state)
            self.design_cover_flash = 0.2
        # 被动2：流弹（每发子弹 5% 概率，无视冷却）
        if random.random() < COVER_STRAY_CHANCE:
            self.cover_chase(self._cover_pick_target(target, game_state), game_state, bright=True)
            self.design_cover_flash = 0.25

    def cover_begin_reload(self):
        self.design_cover_reload = COVER_RELOAD_TIME
        self.design_cover_mag = 0

    def update_cover(self, dt, game_state=None):
        """162 协同射手：协同冷却与弹匣装填。"""
        if self.design_cover_flash > 0:
            self.design_cover_flash = max(0.0, self.design_cover_flash - dt)
        if self.design_cover_cd > 0:
            self.design_cover_cd = max(0.0, self.design_cover_cd - dt)
        if not self.is_cover_gunner():
            return
        if self.design_cover_reload > 0:
            self.design_cover_reload = max(0.0, self.design_cover_reload - dt)
            if self.design_cover_reload == 0:
                self.design_cover_mag = COVER_MAGAZINE

    def is_triad_hexer(self):
        return self.job_name == TRIAD_JOB_NAME

    def apply_cold(self, stacks=1):
        """【寒冷】：叠层（上限 5），每层移速 -6%、受伤 +2%，3 秒刷新。"""
        if self.is_triad_hexer():
            return
        if not self.alive:
            return
        self.design_cold_stacks = min(TRIAD_COLD_MAX, int(self.design_cold_stacks) + max(1, int(stacks)))
        self.design_cold_timer = TRIAD_COLD_DURATION
        self.apply_slow(self.design_cold_stacks * TRIAD_COLD_SLOW_PER, TRIAD_COLD_DURATION)

    def update_vampire(self, dt, game_state=None):
        """吸血鬼：大招持续伤害 + 每 3 秒自动吸血攻击。"""
        if not self.is_vampire() or not self.alive or game_state is None:
            return

        # ---- 大招：10 秒内移速 +50%，每 0.5 秒造成一次法术伤害并回复 200% ----
        if self.vampire_ult_timer > 0:
            self.vampire_ult_timer = max(0.0, self.vampire_ult_timer - dt)
            # 移速加成（直接作用于 move_speed，结束时还原）
            if not getattr(self, "_vampire_speed_applied", False):
                self._vampire_base_move = float(self.move_speed)
                self.move_speed = self._vampire_base_move * (1.0 + VAMPIRE_ULT_MOVE_BONUS)
                self._vampire_speed_applied = True
            # 每 0.5 秒一跳
            self.vampire_ult_tick += dt
            while self.vampire_ult_tick >= VAMPIRE_ULT_INTERVAL:
                self.vampire_ult_tick -= VAMPIRE_ULT_INTERVAL
                prey = select_nearest_enemy(self, game_state["characters"])
                if prey is not None:
                    raw = VAMPIRE_ULT_BASE + self.get_current_basic_damage() * VAMPIRE_ULT_RATIO
                    amount = math.ceil(raw)
                    dealt = prey.take_damage(
                        amount, source=self, damage_type="design_spell_vampire_ult", game_state=game_state
                    )
                    if dealt > 0:
                        self.hp = min(self.max_hp, self.hp + dealt * VAMPIRE_ULT_HEAL_RATIO)
            if self.vampire_ult_timer <= 0 and getattr(self, "_vampire_speed_applied", False):
                self.move_speed = getattr(self, "_vampire_base_move", self.move_speed)
                self._vampire_speed_applied = False
                self.vampire_ult_tick = 0.0

        # ---- 被动：每 3 秒自动攻击最近敌人（150% 攻击力）并回复该次伤害 100% ----
        self.vampire_auto_timer -= dt
        if self.vampire_auto_timer <= 0:
            self.vampire_auto_timer = VAMPIRE_AUTO_INTERVAL
            prey = select_nearest_enemy(self, game_state["characters"])
            if prey is not None:
                amount = self.get_current_basic_damage() * VAMPIRE_AUTO_RATIO
                dealt = prey.take_damage(
                    amount, source=self, damage_type="design_physical_vampire_auto", game_state=game_state
                )
                if dealt > 0:
                    self.hp = min(self.max_hp, self.hp + dealt * VAMPIRE_AUTO_LIFESTEAL)

    def update_pyro_bolt(self, dt, game_state=None):
        """炎术士被动【余烬】：每 10 秒对 200 距离内一名敌人发射火焰弹。"""
        if self.job_name != "Pyro" or not self.alive or game_state is None:
            return
        self.pyro_bolt_timer -= dt
        if self.pyro_bolt_timer > 0:
            return
        self.pyro_bolt_timer = PYRO_BOLT_INTERVAL
        candidates = [
            unit for unit in game_state.get("characters", [])
            if getattr(unit, "alive", False)
            and unit.owner_id != self.owner_id
            and (unit.pos - self.pos).length() <= PYRO_BOLT_RANGE + getattr(unit, "radius", 0.0)
        ]
        if not candidates:
            return
        target = min(candidates, key=lambda unit: (unit.pos - self.pos).length_squared())
        bolt_damage = PYRO_BOLT_DAMAGE + self.get_current_basic_damage() * PYRO_BOLT_ATTACK_RATIO
        target.take_damage(bolt_damage, source=self, damage_type="design_spell_pyro_bolt", game_state=game_state)
        if hasattr(target, "apply_hell_burn"):
            target.apply_hell_burn(1, HELLBRINGER_BURN_DURATION, self)

    def electro_basic_chain(self, first_target, base_damage, game_state=None):
        """普攻弹射：最多向 3 名其他敌人各弹射一次，造成 60% 伤害。"""
        if self.job_name != "Electro Trooper" or game_state is None:
            return
        hit_ids = {first_target.owner_id}
        last_pos = pygame.Vector2(first_target.pos)
        for _bounce in range(ELECTRO_BASIC_BOUNCES):
            candidate = None
            for unit in game_state.get("characters", []):
                if not getattr(unit, "alive", False) or unit.owner_id == self.owner_id:
                    continue
                if unit.owner_id in hit_ids:
                    continue
                if candidate is None or (unit.pos - last_pos).length_squared() < (candidate.pos - last_pos).length_squared():
                    candidate = unit
            if candidate is None:
                break
            candidate.take_damage(
                base_damage * 0.6, source=self,
                damage_type="design_spell_electro_chain", game_state=game_state,
            )
            try:
                game_state["beam_events"].append(BeamEvent(last_pos, candidate.pos, (255, 232, 90)))
            except (NameError, KeyError, AttributeError):
                pass
            hit_ids.add(candidate.owner_id)
            last_pos = pygame.Vector2(candidate.pos)

    def update_monk_shi(self, dt):
        """武僧【势】：每 5 秒 +1 层，上限 5 层。"""
        if self.job_name != "Monk" or not self.alive:
            return
        self.monk_shi_timer -= dt
        while self.monk_shi_timer <= 0:
            self.monk_shi_timer += MONK_SHI_INTERVAL
            self.monk_shi_stacks = min(MONK_SHI_MAX, self.monk_shi_stacks + 1)

    def convert_monk_shi_to_shield(self):
        """受伤时把【势】转化为护盾：每层 (2% 最大生命 + 50% 攻击力)。"""
        if self.job_name != "Monk" or self.monk_shi_stacks <= 0:
            return 0.0
        per_stack = self.max_hp * MONK_SHI_SHIELD_HP_RATIO + self.get_current_basic_damage() * MONK_SHI_SHIELD_ATTACK_RATIO
        total = per_stack * self.monk_shi_stacks
        self.monk_shi_stacks = 0
        try:
            self.true_shield = float(getattr(self, "true_shield", 0.0)) + total
        except (TypeError, ValueError):
            pass
        return total

    def _target_is_boss(self, target):
        """粗判是否为 BOSS：闯关 BOSS 或最大生命显著高于本体。"""
        try:
            if str(getattr(target, "job_name", "")).startswith("CampaignBoss_"):
                return True
            return float(getattr(target, "max_hp", 0.0)) >= 4000.0
        except (TypeError, ValueError):
            return False

    def is_frost_mage(self):
        return self.job_name == "Frost Mage"

    def apply_freeze(self, duration):
        """冰霜法师免疫「结冰」「冻结」。"""
        if self.job_name == "Frost Mage":
            return
        self._apply_freeze_impl(duration)

    def apply_weak(self, duration=None):
        """【虚弱】：攻击力 -50%、攻击速度 -20%，持续期间刷新但不叠加。"""
        if not self.alive:
            return
        duration = ASSASSIN_WEAK_DURATION if duration is None else duration
        self.design_weak_timer = max(self.design_weak_timer, float(duration))

    def update_freeze_debuff(self, dt):
        if self.design_freeze_debuff_timer > 0:
            self.design_freeze_debuff_timer = max(0.0, self.design_freeze_debuff_timer - dt)
            if self.design_freeze_debuff_timer == 0:
                self.design_freeze_debuff_slow = 0.0

    def update_weak(self, dt):
        if self.design_weak_timer > 0:
            self.design_weak_timer = max(0.0, self.design_weak_timer - dt)

    def triad_cold_reduction(self):
        if self.design_cold_stacks <= 0:
            return 0.0
        return self.design_cold_stacks * TRIAD_COLD_AMP_PER

    def triad_clear_cold(self):
        old_cold_slow = int(self.design_cold_stacks) * TRIAD_COLD_SLOW_PER
        self.design_cold_stacks = 0
        self.design_cold_timer = 0.0
        if self.slow_timer > 0 and self.slow_factor <= old_cold_slow + 1e-6:
            self.slow_factor = 0.0
            self.slow_timer = 0.0

    def triad_apply_poison(self, target, stacks=1):
        """三相中毒：仅作为引爆计数，无持续伤害；3秒共享计时，刷新全部层。"""
        if target is None or not getattr(target, "alive", False):
            return False
        if isinstance(target, Character) and target.is_triad_hexer():
            return False
        if not hasattr(target, "design_triad_poison_stacks"):
            return False
        target.design_triad_poison_stacks = int(target.design_triad_poison_stacks) + max(1, int(stacks))
        target.design_triad_poison_timer = TRIAD_COLD_DURATION
        return True

    def triad_apply_burn(self, target, stacks=1):
        """三相灼烧：仅作为引爆计数，无持续伤害；3秒共享计时，刷新全部层。"""
        if target is None or not getattr(target, "alive", False):
            return False
        if isinstance(target, Character) and target.is_triad_hexer():
            return False
        if not hasattr(target, "design_triad_burn_stacks"):
            return False
        target.design_triad_burn_stacks = int(target.design_triad_burn_stacks) + max(1, int(stacks))
        target.design_triad_burn_timer = TRIAD_COLD_DURATION
        return True

    def triad_apply_cold(self, target, stacks=1):
        if target is None or not getattr(target, "alive", False):
            return False
        if isinstance(target, Character):
            target.apply_cold(stacks)
            return int(getattr(target, "design_cold_stacks", 0)) > 0
        if not hasattr(target, "design_cold_stacks"):
            return False
        target.design_cold_stacks = min(
            TRIAD_COLD_MAX, int(target.design_cold_stacks) + max(1, int(stacks))
        )
        target.design_cold_timer = TRIAD_COLD_DURATION
        return True

    def triad_apply_random(self, target, game_state=None):
        """【三相轮转】：随机给目标上 1 层中毒 / 灼烧 / 寒冷。"""
        if target is None or not getattr(target, "alive", False):
            return None
        if isinstance(target, Character) and target.is_triad_hexer():
            return None
        roll = random.random()
        if roll < 1.0 / 3.0:
            self.triad_apply_poison(target, 1)
            return "poison"
        if roll < 2.0 / 3.0:
            self.triad_apply_burn(target, 1)
            return "burn"
        self.triad_apply_cold(target, 1)
        return "cold"

    def triad_detonate(self, target, game_state=None):
        """【三相引爆】：补各2层→结算真实引爆/三态额外→清空→寒冷定身。"""
        if target is None or not getattr(target, "alive", False):
            return 0.0
        gs = game_state if game_state is not None else runtime._LIVE_GAME_STATE
        # 1) 各附加 2 层
        for _ in range(TRIAD_DETONATE_STACKS):
            self.triad_apply_poison(target, 1)
            self.triad_apply_burn(target, 1)
            self.triad_apply_cold(target, 1)
        # 2) 统计三种层数
        poison_stacks = int(getattr(target, "design_triad_poison_stacks", 0))
        burn_stacks = int(getattr(target, "design_triad_burn_stacks", 0))
        cold_stacks = int(getattr(target, "design_cold_stacks", 0))
        total = poison_stacks + burn_stacks + cold_stacks
        if total <= 0:
            return 0.0
        poison_per = float(math.floor(float(self.base_attack_damage) * 0.50 + 1e-9))
        burn_per = float(math.floor(float(self.base_attack_damage) * 0.70 + 1e-9))
        cold_per = float(math.floor(float(self.base_attack_damage) * 0.40 + 1e-9))
        resonance_per = float(math.floor(float(self.base_attack_damage) * 0.25 + 1e-9))
        damage = poison_stacks * poison_per + burn_stacks * burn_per + cold_stacks * cold_per
        # 3) 三态共鸣
        if poison_stacks >= 1 and burn_stacks >= 1 and cold_stacks >= 1:
            damage += total * resonance_per
        # 4) 真实引爆：无视防御、所有减伤与护盾
        dealt = target.take_damage(
            float(math.floor(damage + 1e-9)),
            source=self,
            damage_type="true_triad_detonate",
            game_state=gs,
            ignore_shields=True,
            ignore_damage_reductions=True,
            force_floor=True,
        )
        # 5) 引爆后清空三种状态
        target.design_triad_poison_stacks = 0
        target.design_triad_poison_timer = 0.0
        target.design_triad_burn_stacks = 0
        target.design_triad_burn_timer = 0.0
        if isinstance(target, Character):
            target.triad_clear_cold()
        else:
            target.design_cold_stacks = 0
            target.design_cold_timer = 0.0
        # 6) 寒冷引爆后定身1秒（受控制免疫/减免影响）
        if cold_stacks >= 1 and hasattr(target, "apply_root"):
            target.apply_root(TRIAD_ROOT_TIME)
        if gs is not None:
            for tri_color in (TRIAD_POISON_COLOR, TRIAD_BURN_COLOR, TRIAD_COLD_COLOR):
                spawn_attack_impact(gs, target.pos, tri_color, radius=26, thickness=3, burst_count=12)
            gs["shake_timer"] = max(gs.get("shake_timer", 0.0), 0.12)
            gs["shake_magnitude"] = max(gs.get("shake_magnitude", 0.0), 4.0)
        return dealt

    def update_triad(self, dt):
        """三相异常衰减：三种状态3秒共享计时，获得新层刷新全部层。"""
        if self.design_triad_poison_stacks > 0:
            self.design_triad_poison_timer = max(0.0, self.design_triad_poison_timer - dt)
            if self.design_triad_poison_timer <= 1e-9:
                self.design_triad_poison_stacks = 0
                self.design_triad_poison_timer = 0.0
        if self.design_triad_burn_stacks > 0:
            self.design_triad_burn_timer = max(0.0, self.design_triad_burn_timer - dt)
            if self.design_triad_burn_timer <= 1e-9:
                self.design_triad_burn_stacks = 0
                self.design_triad_burn_timer = 0.0
        if self.design_cold_stacks > 0:
            self.design_cold_timer = max(0.0, self.design_cold_timer - dt)
            if self.design_cold_timer <= 1e-9:
                self.triad_clear_cold()

    def is_yearning_priest(self):
        return self.job_name == YEARNING_JOB_NAME

    def yearn_virtual_cap(self):
        """单个友方虚念上限：萦念祭司自身最大生命200%（向下取整）。"""
        return float(
            math.floor(float(self.max_hp) * YEARN_VIRTUAL_CAP_RATIO + 1e-9)
        )

    def yearn_friendly_targets(self, game_state):
        if game_state is None:
            return [self] if getattr(self, "alive", False) else []
        return [
            unit
            for unit in get_targetables(game_state)
            if getattr(unit, "alive", False)
            and unit.owner_id == self.owner_id
            and hasattr(unit, "design_yearn_virtual")
        ]

    def yearn_add_virtual(self, target, amount, refresh=True):
        """叠加虚念（向下取整）并受施法者最大生命200%上限限制。"""
        if target is None or not getattr(target, "alive", False) or amount <= 0:
            return 0.0
        if not hasattr(target, "design_yearn_virtual"):
            return 0.0
        cap = self.yearn_virtual_cap()
        current = max(0.0, float(getattr(target, "design_yearn_virtual", 0.0)))
        incoming = float(math.floor(float(amount) + 1e-9))
        new_value = min(cap, current + incoming)
        added = max(0.0, new_value - current)
        target.design_yearn_virtual = new_value
        target.design_yearn_virtual_cap = cap
        if refresh and new_value > 0:
            target.design_yearn_virtual_timer = YEARN_VIRTUAL_DURATION
        return added

    def yearn_basic_heal(self, game_state=None):
        """普攻替代：治疗生命比例最低友方；120%实际治疗转虚念；满血只叠虚念。"""
        if not self.alive or game_state is None:
            return False
        allies = self.yearn_friendly_targets(game_state)
        if not allies:
            return False
        target = min(
            allies,
            key=lambda unit: (
                float(unit.hp) / max(1.0, float(unit.max_hp)),
                (unit.pos - self.pos).length_squared(),
            ),
        )
        base_attack = float(self.base_attack_damage)
        cap = self.yearn_virtual_cap()
        current_virtual = max(0.0, float(getattr(target, "design_yearn_virtual", 0.0)))
        was_full = float(target.hp) >= float(target.max_hp) - 1e-6
        if was_full and current_virtual >= cap - 1e-6:
            return False
        actual_heal = 0.0
        if not was_full:
            heal_amount = float(
                math.floor(base_attack * YEARN_HEAL_RATIO + 1e-9)
            )
            actual_heal = float(target.heal(heal_amount))
            actual_heal = float(math.floor(actual_heal + 1e-9))
            virtual_amount = float(
                math.floor(actual_heal * YEARN_VIRTUAL_FROM_HEAL + 1e-9)
            )
        else:
            virtual_amount = float(
                math.floor(
                    base_attack * YEARN_HEAL_RATIO * YEARN_VIRTUAL_FROM_HEAL + 1e-9
                )
            )
        added = self.yearn_add_virtual(target, virtual_amount)
        if actual_heal <= 0 and added <= 0:
            return False
        if getattr(target, "design_yearn_virtual", 0.0) > 0:
            target.design_yearn_virtual_timer = YEARN_VIRTUAL_DURATION
        self.gain_mp(YEARN_CHARGE_PER_ACTION, "yearn_basic_success")
        self.design_yearn_flash = 0.25
        if game_state is not None:
            game_state["beam_events"].append(BeamEvent(self.pos, target.pos, YEARN_COLOR))
            spawn_attack_impact(
                game_state, target.pos, YEARN_COLOR,
                radius=18, thickness=2, burst_count=10,
            )
            if actual_heal > 0:
                spawn_damage_text(
                    game_state, target, 0.0,
                    text="+%d" % int(actual_heal), color=YEARN_COLOR,
                )
        return True

    def yearn_active_guard(self, game_state=None):
        """主动：全体友方治疗120%攻击、虚念200%攻击、5秒守心强化并刷新虚念。"""
        if game_state is None:
            return False
        allies = self.yearn_friendly_targets(game_state)
        if not allies:
            return False
        base_attack = float(self.base_attack_damage)
        heal_amount = float(
            math.floor(base_attack * YEARN_ACTIVE_HEAL_RATIO + 1e-9)
        )
        virtual_amount = float(
            math.floor(base_attack * YEARN_ACTIVE_VIRTUAL_RATIO + 1e-9)
        )
        for ally in allies:
            if float(ally.hp) < float(ally.max_hp) - 1e-6:
                ally.heal(heal_amount)
            self.yearn_add_virtual(ally, virtual_amount)
            ally.design_yearn_guard_timer = max(
                float(getattr(ally, "design_yearn_guard_timer", 0.0)),
                YEARN_GUARD_DURATION,
            )
            if getattr(ally, "design_yearn_virtual", 0.0) > 0:
                ally.design_yearn_virtual_timer = YEARN_VIRTUAL_DURATION
            ally.design_yearn_flash = max(
                float(getattr(ally, "design_yearn_flash", 0.0)), 0.35
            )
        self.design_yearn_flash = 0.35
        return True

    def update_yearn(self, dt, game_state=None):
        # 开局：萦念祭司给全体友方单位（含自身）叠 1000 虚念（仅一次）
        if (
            self.is_yearning_priest()
            and not self.design_yearn_start_done
            and game_state is not None
            and self.alive
        ):
            self.design_yearn_start_done = True
            for ally in game_state.get("characters", []):
                if (
                    getattr(ally, "alive", False)
                    and getattr(ally, "owner_id", None) == self.owner_id
                    and hasattr(ally, "design_yearn_virtual")
                ):
                    self.yearn_add_virtual(ally, YEARN_START_VIRTUAL)
        if self.design_yearn_flash > 0:
            self.design_yearn_flash = max(0.0, self.design_yearn_flash - dt)
        if self.design_yearn_virtual_timer > 0:
            self.design_yearn_virtual_timer = max(
                0.0, self.design_yearn_virtual_timer - dt
            )
            if self.design_yearn_virtual_timer <= 1e-9:
                self.design_yearn_virtual = 0.0
                self.design_yearn_virtual_timer = 0.0
        if self.design_yearn_guard_timer > 0:
            self.design_yearn_guard_timer = max(
                0.0, self.design_yearn_guard_timer - dt
            )

    def update_campaign_effects(self, dt, game_state=None):
        """闯关模式【再生】增益：每秒回复最大生命的固定比例。"""
        if self.campaign_regen > 0 and self.alive and self.hp < self.max_hp:
            self.hp = min(self.max_hp, self.hp + self.max_hp * self.campaign_regen * dt)

    def is_campaign_boss(self):
        return str(self.job_name).startswith("CampaignBoss_")

    def boss_rage_factor(self):
        """血怒角斗士：血量越低越强（上限 2.0 倍）。"""
        if self.job_name == TWIN_SWORD_WRAITH_JOB_NAME:
            # 剑鬼相：攻击力 +50%
            return TWIN_FORM2_ATTACK_BONUS if int(getattr(self, "twin_form", 1)) == 2 else 1.0
        if self.job_name != "CampaignBoss_BloodGladiator":
            return 1.0
        ratio = self.hp / max(1.0, self.max_hp)
        return 1.0 + 1.0 * (1.0 - max(0.0, ratio))

    def twin_form_name(self):
        """双生剑鬼当前形态名。"""
        if getattr(self, "twin_reviving", False):
            return "残心 · 复苏"
        return "剑士相" if int(getattr(self, "twin_form", 1)) == 1 else "剑鬼相"

    def _twin_start_revive(self, game_state):
        """第一管血被击穿：进入残心，无敌 10 秒并逐秒回血。"""
        self.twin_reviving = True
        self.twin_revive_timer = TWIN_REVIVE_DURATION
        self.twin_revive_tick = 0.0
        self.boss_invuln_timer = TWIN_REVIVE_DURATION
        self.max_hp = TWIN_FORM2_HP
        self.hp = 1.0
        self.twin_form = 2
        self.twin_dash_state = ""
        self.twin_prison_state = ""
        if game_state is None:
            return
        try:
            spawn_attack_impact(game_state, self.pos, (200, 150, 250), radius=90, thickness=5, burst_count=28)
        except (NameError, TypeError):
            pass
        try:
            game_state["shake_timer"] = max(game_state.get("shake_timer", 0.0), 0.45)
            game_state["shake_magnitude"] = max(game_state.get("shake_magnitude", 0.0), 7.0)
        except (KeyError, TypeError):
            pass
        try:
            banners = game_state.setdefault("kill_banners", [])
            banners.append(KillBanner(self, "残心 · 复苏", (206, 166, 250)))
        except (NameError, KeyError, TypeError):
            pass

    def _twin_line_hit(self, game_state, start, end, width, ratio, damage_type, hit_ids):
        """沿线段判定命中（每个目标每段只结算一次）。"""
        try:
            attack = float(self.get_current_basic_damage())
        except (AttributeError, TypeError, ValueError):
            attack = 0.0
        damage = attack * ratio
        for unit in get_targetables(game_state):
            if not getattr(unit, "alive", False) or unit.owner_id == self.owner_id:
                continue
            key = getattr(unit, "id", None)
            if key in hit_ids:
                continue
            if distance_point_to_segment(unit.pos, start, end) <= width * 0.5 + getattr(unit, "radius", 0.0):
                hit_ids.add(key)
                unit.take_damage(damage, source=self, damage_type=damage_type, game_state=game_state)

    def _twin_start_dash(self, game_state):
        """【断空突】：锁定最近敌人方向，蓄力后突进。"""
        target = select_nearest_enemy(self, game_state["characters"])
        if target is None:
            return
        offset = target.pos - self.pos
        if offset.length_squared() == 0:
            offset = random_unit_vector()
        self.twin_dash_dir = offset.normalize()
        self.twin_dash_state = "windup"
        self.twin_dash_timer = TWIN_DASH_WINDUP
        self.twin_dash_remaining = TWIN_DASH_DISTANCE
        self.twin_dash_hit_ids = set()
        self.boss_invuln_timer = TWIN_DASH_WINDUP

    def _twin_update_dash(self, dt, game_state):
        if self.twin_dash_state == "windup":
            self.twin_dash_timer = max(0.0, self.twin_dash_timer - dt)
            try:
                game_state["beam_events"].append(BeamEvent(
                    self.pos, self.pos + self.twin_dash_dir * TWIN_DASH_DISTANCE, (255, 210, 150)))
            except (NameError, KeyError, AttributeError):
                pass
            if self.twin_dash_timer <= 1e-6:
                self.twin_dash_state = "move"
        elif self.twin_dash_state == "move":
            step = min(self.twin_dash_remaining, TWIN_DASH_SPEED * dt)
            start_pos = pygame.Vector2(self.pos)
            self.pos += self.twin_dash_dir * step
            self.pos.x = clamp(self.pos.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
            self.pos.y = clamp(self.pos.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
            self.update_rect()
            self.twin_dash_remaining -= step
            self._twin_line_hit(game_state, start_pos, self.pos, TWIN_DASH_WIDTH,
                                TWIN_DASH_RATIO, "design_physical_twin_dash", self.twin_dash_hit_ids)
            if self.twin_dash_remaining <= 1e-6:
                self.twin_dash_state = ""

    def _twin_start_prison(self, game_state):
        """【四面剑狱】：四角向对角突进。"""
        arena = ARENA_RECT
        corners = [
            pygame.Vector2(arena.left + 24, arena.top + 24),
            pygame.Vector2(arena.right - 24, arena.top + 24),
            pygame.Vector2(arena.left + 24, arena.bottom - 24),
            pygame.Vector2(arena.right - 24, arena.bottom - 24),
        ]
        self.twin_prison_lines = []
        for corner in corners:
            opposite = pygame.Vector2(arena.centerx * 2 - corner.x, arena.centery * 2 - corner.y)
            self.twin_prison_lines.append((corner, opposite))
        self.twin_prison_state = "windup"
        self.twin_prison_timer = TWIN_PRISON_WINDUP
        self.twin_prison_hit_ids = set()
        self.boss_invuln_timer = TWIN_PRISON_WINDUP + TWIN_PRISON_ACTIVE

    def _twin_update_prison(self, dt, game_state):
        lines = getattr(self, "twin_prison_lines", [])
        if not lines:
            self.twin_prison_state = ""
            return
        color = (255, 120, 120) if self.twin_prison_state == "windup" else (255, 236, 200)
        for start, end in lines:
            try:
                game_state["beam_events"].append(BeamEvent(start, end, color))
            except (NameError, KeyError, AttributeError):
                pass
        if self.twin_prison_state == "windup":
            self.twin_prison_timer = max(0.0, self.twin_prison_timer - dt)
            if self.twin_prison_timer <= 1e-6:
                self.twin_prison_state = "active"
                self.twin_prison_timer = TWIN_PRISON_ACTIVE
        elif self.twin_prison_state == "active":
            self.twin_prison_timer = max(0.0, self.twin_prison_timer - dt)
            for start, end in lines:
                self._twin_line_hit(game_state, start, end, TWIN_PRISON_WIDTH,
                                    TWIN_PRISON_RATIO, "design_physical_twin_prison", self.twin_prison_hit_ids)
            if self.twin_prison_timer <= 1e-6:
                self.twin_prison_state = ""
                self.boss_invuln_timer = 0.0

    def update_twin_sword_wraith(self, dt, game_state=None):
        """双生剑鬼：剑士相 / 残心 / 剑鬼相。"""
        if not hasattr(self, "twin_form"):
            self.twin_form = 1
            self.twin_reviving = False
            self.twin_revive_timer = 0.0
            self.twin_revive_tick = 0.0
            self.twin_dash_state = ""
            self.twin_dash_timer = 0.0
            self.twin_dash_remaining = 0.0
            self.twin_dash_dir = pygame.Vector2(1.0, 0.0)
            self.twin_dash_cooldown_timer = TWIN_DASH_COOLDOWN * 0.6
            self.twin_prison_state = ""
            self.twin_prison_timer = 0.0
            self.twin_prison_cooldown_timer = TWIN_PRISON_COOLDOWN * 0.6

        if self.boss_invuln_timer > 0:
            self.boss_invuln_timer = max(0.0, self.boss_invuln_timer - dt)

        # 残心：无敌回复
        if getattr(self, "twin_reviving", False):
            self.twin_revive_timer = max(0.0, self.twin_revive_timer - dt)
            self.twin_revive_tick += dt
            while self.twin_revive_tick >= 1.0:
                self.twin_revive_tick -= 1.0
                self.hp = min(self.max_hp, self.hp + TWIN_FORM2_HP * TWIN_REVIVE_HEAL_PER_SEC)
            if self.twin_revive_timer <= 1e-6:
                self.twin_reviving = False
                self.hp = self.max_hp
                self.boss_invuln_timer = 0.0
                try:
                    banners = game_state.setdefault("kill_banners", [])
                    banners.append(KillBanner(self, "剑鬼相 · 觉醒", (255, 150, 150)))
                except (NameError, KeyError, TypeError):
                    pass
            return

        # 剑士相：断空突
        if int(self.twin_form) == 1:
            if self.twin_dash_state:
                self._twin_update_dash(dt, game_state)
                return
            self.twin_dash_cooldown_timer = max(0.0, self.twin_dash_cooldown_timer - dt)
            if self.twin_dash_cooldown_timer <= 0:
                self.twin_dash_cooldown_timer = TWIN_DASH_COOLDOWN
                self._twin_start_dash(game_state)
            return

        # 剑鬼相：四面剑狱
        if self.twin_prison_state:
            self._twin_update_prison(dt, game_state)
            return
        self.twin_prison_cooldown_timer = max(0.0, self.twin_prison_cooldown_timer - dt)
        if self.twin_prison_cooldown_timer <= 0:
            self.twin_prison_cooldown_timer = TWIN_PRISON_COOLDOWN
            self._twin_start_prison(game_state)

    def abyss_phase_name(self):
        """深渊之主当前阶段名（供血条与横幅显示）。"""
        return {1: "一相 · 熔核", 2: "二相 · 虚缚", 3: "三相 · 终焉"}.get(
            int(getattr(self, "abyss_phase", 1)), ""
        )

    def _abyss_enter_phase(self, phase, game_state):
        """进入新阶段：锁血 + 无敌 + 全屏击退 + 横幅。"""
        self.abyss_phase = phase
        if phase == 2:
            # 锁血到阈值，避免溢伤跳过阶段
            self.hp = max(self.hp, self.max_hp * ABYSS_PHASE_TWO_RATIO)
            self.move_speed = ABYSS_P2_MOVE_SPEED
            self.campaign_armor = max(float(getattr(self, "campaign_armor", 0.0)), ABYSS_P2_ARMOR)
        elif phase == 3:
            self.hp = max(self.hp, self.max_hp * ABYSS_PHASE_THREE_RATIO)
            self.move_speed = ABYSS_P3_MOVE_SPEED
            self.campaign_armor = 0.0
            self.abyss_burn_timer = 0.0
        self.boss_invuln_timer = ABYSS_PHASE_INVULN
        self.abyss_quake_timer = 0.0
        self.abyss_pull_timer = 0.0
        self.abyss_summon_timer = 0.0
        self.boss_timer = 0.0

        if game_state is None:
            return
        # 全屏击退 + 少量伤害
        for unit in game_state.get("characters", []):
            if not getattr(unit, "alive", False) or unit.owner_id == self.owner_id:
                continue
            offset = unit.pos - self.pos
            distance = offset.length()
            if distance > ABYSS_PHASE_SHOCK_RADIUS + getattr(unit, "radius", 0.0):
                continue
            unit.take_damage(
                ABYSS_PHASE_SHOCK_DAMAGE, source=self,
                damage_type="design_spell_abyss_phase", game_state=game_state,
            )
            if distance > 0:
                unit.pos += offset.normalize() * ABYSS_PHASE_KNOCKBACK
                unit.pos.x = clamp(unit.pos.x, ARENA_RECT.left + unit.radius, ARENA_RECT.right - unit.radius)
                unit.pos.y = clamp(unit.pos.y, ARENA_RECT.top + unit.radius, ARENA_RECT.bottom - unit.radius)
                unit.update_rect()
        colors = {2: (150, 120, 236), 3: (240, 110, 96)}
        color = colors.get(phase, (236, 196, 120))
        try:
            spawn_attack_impact(game_state, self.pos, color, radius=ABYSS_PHASE_SHOCK_RADIUS * 0.45,
                                thickness=5, burst_count=26)
        except (NameError, TypeError):
            pass
        try:
            game_state["shake_timer"] = max(game_state.get("shake_timer", 0.0), 0.34)
            game_state["shake_magnitude"] = max(game_state.get("shake_magnitude", 0.0), 6.0)
        except (KeyError, TypeError):
            pass
        try:
            banners = game_state.setdefault("kill_banners", [])
            banners.append(KillBanner(self, self.abyss_phase_name(), color))
        except (NameError, KeyError, TypeError):
            pass

    def _abyss_quake(self, game_state):
        """震地：60 半径 AOE + 击退 + 眩晕。"""
        for unit in get_targetables(game_state):
            if not getattr(unit, "alive", False) or unit.owner_id == self.owner_id:
                continue
            offset = unit.pos - self.pos
            if offset.length() > ABYSS_QUAKE_RADIUS + getattr(unit, "radius", 0.0):
                continue
            unit.take_damage(
                ABYSS_QUAKE_DAMAGE, source=self,
                damage_type="design_physical_abyss_quake", game_state=game_state,
            )
            if hasattr(unit, "apply_stun"):
                unit.apply_stun(ABYSS_QUAKE_STUN)
            if offset.length_squared() > 0:
                unit.pos += offset.normalize() * ABYSS_QUAKE_KNOCKBACK
                unit.pos.x = clamp(unit.pos.x, ARENA_RECT.left + unit.radius, ARENA_RECT.right - unit.radius)
                unit.pos.y = clamp(unit.pos.y, ARENA_RECT.top + unit.radius, ARENA_RECT.bottom - unit.radius)
                unit.update_rect()
        try:
            spawn_attack_impact(game_state, self.pos, (232, 178, 96),
                                radius=ABYSS_QUAKE_RADIUS, thickness=4, burst_count=16)
        except (NameError, TypeError):
            pass

    def _abyss_pull(self, game_state):
        """虚空牵引：拉近并减速。"""
        for unit in get_targetables(game_state):
            if not getattr(unit, "alive", False) or unit.owner_id == self.owner_id:
                continue
            offset = self.pos - unit.pos
            distance = offset.length()
            if distance <= 0 or distance > ABYSS_PULL_RADIUS:
                continue
            unit.pos += offset.normalize() * min(90.0, distance * 0.35)
            unit.pos.x = clamp(unit.pos.x, ARENA_RECT.left + unit.radius, ARENA_RECT.right - unit.radius)
            unit.pos.y = clamp(unit.pos.y, ARENA_RECT.top + unit.radius, ARENA_RECT.bottom - unit.radius)
            unit.update_rect()
            if hasattr(unit, "apply_slow"):
                unit.apply_slow(ABYSS_PULL_SLOW, ABYSS_PULL_SLOW_DURATION)
        try:
            game_state["beam_events"].append(BeamEvent(self.pos, self.pos + pygame.Vector2(0, 1), (150, 120, 236)))
        except (NameError, KeyError, AttributeError):
            pass

    def _abyss_summon(self, game_state):
        """亡语召唤：一次 2 只，场上上限 4。"""
        queue = game_state.setdefault("campaign_spawn_queue", [])
        for _slot in range(ABYSS_SUMMON_BATCH):
            if self.abyss_summons >= ABYSS_SUMMON_CAP:
                break
            job = random.choice(CAMPAIGN_SUMMON_POOL)
            offset = random_unit_vector() * random.uniform(40.0, 90.0)
            queue.append((job, self.pos + offset, self.owner_id))
            self.abyss_summons += 1

    def update_abyss_lord(self, dt, game_state=None):
        """深渊之主三阶段：熔核 / 虚缚 / 终焉。"""
        if not hasattr(self, "abyss_phase"):
            self.abyss_phase = 1
            self.boss_invuln_timer = 0.0
            self.abyss_quake_timer = 0.0
            self.abyss_pull_timer = 0.0
            self.abyss_summon_timer = 0.0
            self.abyss_burn_timer = 0.0
            self.abyss_summons = 0

        if self.boss_invuln_timer > 0:
            self.boss_invuln_timer = max(0.0, self.boss_invuln_timer - dt)

        # 阶段推进（锁血）
        ratio = self.hp / max(1.0, self.max_hp)
        if self.abyss_phase == 1 and ratio <= ABYSS_PHASE_TWO_RATIO:
            self._abyss_enter_phase(2, game_state)
        elif self.abyss_phase == 2 and ratio <= ABYSS_PHASE_THREE_RATIO:
            self._abyss_enter_phase(3, game_state)

        # 一相 / 三相：震地
        if self.abyss_phase != 2:
            interval = ABYSS_QUAKE_INTERVAL_P3 if self.abyss_phase == 3 else ABYSS_QUAKE_INTERVAL
            self.abyss_quake_timer += dt
            if self.abyss_quake_timer >= interval:
                self.abyss_quake_timer = 0.0
                self._abyss_quake(game_state)

        # 二相：牵引 + 召唤
        if self.abyss_phase == 2:
            self.abyss_pull_timer += dt
            if self.abyss_pull_timer >= ABYSS_PULL_INTERVAL:
                self.abyss_pull_timer = 0.0
                self._abyss_pull(game_state)
            self.abyss_summon_timer += dt
            if self.abyss_summon_timer >= ABYSS_SUMMON_INTERVAL:
                self.abyss_summon_timer = 0.0
                self._abyss_summon(game_state)

        # 三相：场地灼烧 + 软狂暴自伤
        if self.abyss_phase == 3:
            self.abyss_burn_timer += dt
            while self.abyss_burn_timer >= ABYSS_BURN_TICK:
                self.abyss_burn_timer -= ABYSS_BURN_TICK
                for unit in get_targetables(game_state):
                    if not getattr(unit, "alive", False) or unit.owner_id == self.owner_id:
                        continue
                    if (unit.pos - self.pos).length() <= ABYSS_BURN_RADIUS + getattr(unit, "radius", 0.0):
                        unit.take_damage(
                            ABYSS_BURN_DAMAGE, source=self,
                            damage_type="design_spell_abyss_burn", game_state=game_state,
                        )
            self.hp = max(0.0, self.hp - self.max_hp * ABYSS_P3_SELF_DPS_RATIO * dt)
            if self.hp <= 0:
                self.alive = False
                self.clear_weapon()

    def update_campaign_boss(self, dt, game_state=None):
        """闯关 BOSS 的专属行为。"""
        if not self.is_campaign_boss() or not self.alive or game_state is None:
            return
        self.boss_timer = getattr(self, "boss_timer", 0.0) + dt
        name = self.job_name
        if name == "CampaignBoss_BloodGladiator":
            # 持续自愈
            if self.hp < self.max_hp:
                self.hp = min(self.max_hp, self.hp + self.max_hp * 0.015 * dt)
        elif name == "CampaignBoss_VoidWeaver":
            # 每 6 秒牵引并减速
            if self.boss_timer >= 6.0:
                self.boss_timer = 0.0
                for unit in game_state.get("characters", []):
                    if not getattr(unit, "alive", False) or unit.owner_id == self.owner_id:
                        continue
                    offset = self.pos - unit.pos
                    if 0 < offset.length() <= 340.0:
                        unit.pos += offset.normalize() * min(90.0, offset.length() * 0.35)
                        unit.update_rect()
                        unit.apply_slow(0.35, 2.0)
        elif name == "CampaignBoss_GiantHead":
            # 不可移动；周期性射出宽 100 的无限长激光，以角速度 5 旋转
            self.giant_laser_angle = float(getattr(self, "giant_laser_angle", 0.0))
            enraged = bool(getattr(self, "giant_enraged", False))
            cooldown = GIANT_ENRAGED_COOLDOWN if enraged else GIANT_LASER_COOLDOWN
            duration = GIANT_ENRAGED_DURATION if enraged else GIANT_LASER_DURATION
            laser_damage = GIANT_ENRAGED_DAMAGE if enraged else GIANT_LASER_DAMAGE
            if self.boss_timer >= cooldown and not getattr(self, "_giant_firing", False):
                self.boss_timer = 0.0
                self._giant_firing = True
                self.giant_laser_timer = duration
            if getattr(self, "_giant_firing", False):
                self.giant_laser_timer = max(0.0, self.giant_laser_timer - dt)
                self.giant_laser_angle += GIANT_LASER_ANGULAR_SPEED * dt
                import math as _math
                direction = pygame.Vector2(_math.cos(self.giant_laser_angle), _math.sin(self.giant_laser_angle))
                for unit in game_state.get("characters", []):
                    if not getattr(unit, "alive", False) or unit.owner_id == self.owner_id:
                        continue
                    offset = unit.pos - self.pos
                    projection = offset.dot(direction)
                    if projection <= 0:
                        continue
                    perpendicular = abs(offset.x * direction.y - offset.y * direction.x)
                    if perpendicular <= GIANT_LASER_WIDTH * 0.5 + getattr(unit, "radius", 0.0):
                        unit.take_damage(
                            laser_damage * dt, source=self,
                            damage_type="design_spell_giant_laser", game_state=game_state,
                        )
                if game_state is not None:
                    beam_end = self.pos + direction * 2000.0
                    try:
                        game_state["beam_events"].append(BeamEvent(self.pos, beam_end, (255, 180, 90)))
                    except (NameError, KeyError, AttributeError):
                        pass
                if self.giant_laser_timer <= 0:
                    self._giant_firing = False
        elif name == "CampaignBoss_AbyssLord":
            self.update_abyss_lord(dt, game_state)
        elif name == "CampaignBoss_TwinSwordWraith":
            self.update_twin_sword_wraith(dt, game_state)
        elif name == "CampaignBoss_DeathBishop":
            # 残血祈祷：每秒回复 2% 最大生命，召唤间隔减半
            low_hp = self.hp < self.max_hp * 0.5
            if low_hp and self.hp < self.max_hp:
                self.hp = min(self.max_hp, self.hp + self.max_hp * 0.02 * dt)
            interval = 5.0 if low_hp else 10.0
            self.boss_summons = int(getattr(self, "boss_summons", 0))
            if self.boss_timer >= interval and self.boss_summons < 6:
                self.boss_timer = 0.0
                queue = game_state.setdefault("campaign_spawn_queue", [])
                for _slot in range(2):
                    if self.boss_summons >= 6:
                        break
                    job = random.choice(CAMPAIGN_SUMMON_POOL)
                    offset = random_unit_vector() * random.uniform(40.0, 90.0)
                    queue.append((job, self.pos + offset, self.owner_id))
                    self.boss_summons += 1
        elif name == "CampaignBoss_ShadowStalker":
            # 每 7 秒瞬移到血量最低的敌人身旁，打出双倍突袭并获得 1 秒减伤
            guard = getattr(self, "boss_guard_timer", 0.0)
            if guard > 0:
                self.boss_guard_timer = max(0.0, guard - dt)
                self.campaign_armor = 0.30 if self.boss_guard_timer > 0 else 0.0
            if self.boss_timer >= 7.0:
                prey = None
                for unit in game_state.get("characters", []):
                    if not getattr(unit, "alive", False) or unit.owner_id == self.owner_id:
                        continue
                    if prey is None or unit.hp < prey.hp:
                        prey = unit
                if prey is not None:
                    self.boss_timer = 0.0
                    direction = (prey.pos - self.pos)
                    if direction.length_squared() > 1.0:
                        self.pos = prey.pos - direction.normalize() * 34.0
                        self.update_rect()
                    prey.take_damage(
                        self.get_current_basic_damage() * 2.0,
                        source=self,
                        damage_type="design_physical_shadow_ambush",
                        game_state=game_state,
                    )
                    self.boss_guard_timer = 1.0
                    self.campaign_armor = 0.30
        elif name == "CampaignBoss_MagmaColossus":
            # 每 4 秒周身范围伤害
            if self.boss_timer >= 4.0:
                self.boss_timer = 0.0
                for unit in game_state.get("characters", []):
                    if not getattr(unit, "alive", False) or unit.owner_id == self.owner_id:
                        continue
                    if (unit.pos - self.pos).length() <= 120.0:
                        unit.take_damage(55.0, source=self, damage_type="design_spell_magma_burst", game_state=game_state)
                spawn_attack_impact(game_state, self.pos, (232, 120, 60), radius=60, thickness=4, burst_count=16)

    def is_hex_warlock(self):
        return self.job_name == HEX_JOB_NAME

    def hex_frenzied(self):
        """是否处于任一癫狂状态。"""
        return self.is_hex_warlock() and (self.design_hex_frenzy_timer > 0 or self.design_hex_last_frenzy)

    def hex_stain_bonus(self):
        """【罪业】：每层 +6% 法术伤害。"""
        if not self.is_hex_warlock():
            return 0.0
        return min(HEX_STAIN_MAX, int(self.design_hex_stain)) * HEX_STAIN_DAMAGE_PER

    def hex_basic_damage_mult(self):
        """最后癫狂：普攻伤害 +100%。"""
        if self.is_hex_warlock() and self.design_hex_last_frenzy:
            return HEX_LAST_DAMAGE_MULT
        return 1.0

    def hex_blast(self, game_state):
        """【混沌轰击】：打最近敌人；10% 概率打偏到随机队友，误伤致死则进入癫狂。"""
        if game_state is None:
            return 0.0
        enemies = [
            unit for unit in get_targetables(game_state)
            if getattr(unit, "alive", False) and unit.owner_id != self.owner_id
        ]
        allies = [
            unit for unit in game_state.get("characters", [])
            if getattr(unit, "alive", False) and unit.owner_id == self.owner_id and unit is not self
        ]
        misfire = bool(allies) and random.random() < HEX_MISFIRE_CHANCE
        if misfire:
            target = random.choice(allies)
        else:
            if not enemies:
                return 0.0
            target = min(enemies, key=lambda unit: (unit.pos - self.pos).length_squared())
        damage = HEX_BLAST_DAMAGE * (1.0 + self.hex_stain_bonus())
        dealt = target.take_damage(damage, source=self, damage_type="design_spell_hex_blast", game_state=game_state)
        if game_state is not None:
            beam_color = (255, 96, 96) if misfire else HEX_COLOR
            game_state["beam_events"].append(BeamEvent(self.pos, target.pos, beam_color))
            spawn_attack_impact(game_state, target.pos, beam_color, radius=20, thickness=3, burst_count=14)
        if misfire:
            # 误伤叠罪业
            self.design_hex_stain = min(HEX_STAIN_MAX, int(self.design_hex_stain) + 1)
            if not getattr(target, "alive", False):
                # 误伤致死 → 癫狂
                self.design_hex_frenzy_timer = HEX_FRENZY_DURATION
                if game_state is not None:
                    spawn_attack_impact(game_state, self.pos, HEX_COLOR_DEEP, radius=34, thickness=4, burst_count=20)
        return dealt

    def update_hex_warlock(self, dt, game_state=None):
        """164 罪业术士：癫狂计时与自伤 / 瘫痪 / 最后癫狂触发。"""
        if not self.is_hex_warlock() or not self.alive:
            return
        # 普通癫狂计时与流血
        if self.design_hex_frenzy_timer > 0 and not self.design_hex_last_frenzy:
            self.design_hex_frenzy_timer = max(0.0, self.design_hex_frenzy_timer - dt)
            self.take_damage(self.max_hp * HEX_FRENZY_BLEED * dt, source=None, damage_type="true_hex_bleed", game_state=game_state)
        # 最后癫狂流血（常驻，直到结束）
        if self.design_hex_last_frenzy:
            self.take_damage(self.max_hp * HEX_LAST_BLEED * dt, source=None, damage_type="true_hex_bleed", game_state=game_state)
        # 瘫痪计时
        if self.design_hex_paralyze_timer > 0:
            self.design_hex_paralyze_timer = max(0.0, self.design_hex_paralyze_timer - dt)
            # 瘫痪期间强制无法行动（复用眩晕早退，但不会免疫伤害）
            self.stun_timer = max(self.stun_timer, self.design_hex_paralyze_timer + 0.05)
            if self.design_hex_paralyze_timer == 0:
                self.design_hex_last_frenzy = True
                self.design_hex_frenzy_timer = 0.0
            return
        # 触发检查：己方只剩自己 → 瘫痪 5 秒并回满血
        if not self.design_hex_last_frenzy and game_state is not None:
            teammates = [
                unit for unit in game_state.get("characters", [])
                if getattr(unit, "alive", False) and unit.owner_id == self.owner_id and unit is not self
            ]
            if not teammates:
                self.design_hex_paralyze_timer = HEX_PARALYZE_TIME
                self.hp = self.max_hp

    def update_arc_current(self, dt, game_state):
        """【电流】：每0.5秒向20内最近同阵营敌人连锁；最多6跳，每目标单次连锁只受伤一次。"""
        if self.design_arc_spell_penalty_timer > 0:
            self.design_arc_spell_penalty_timer = max(0.0, self.design_arc_spell_penalty_timer - dt)
        if self.design_arc_current_timer <= 0:
            return
        previous_timer = self.design_arc_current_timer
        self.design_arc_current_timer = max(0.0, self.design_arc_current_timer - dt)
        active_dt = min(dt, previous_timer)
        self.design_arc_current_tick += active_dt
        while self.design_arc_current_tick >= ARC_CURRENT_INTERVAL - 1e-9:
            self.design_arc_current_tick -= ARC_CURRENT_INTERVAL
            if game_state is None:
                continue
            if not self.alive:
                continue
            source_character = None
            if self.design_arc_current_source_id is not None:
                source_character = next(
                    (
                        unit
                        for unit in game_state.get("characters", [])
                        if getattr(unit, "id", None)
                        == self.design_arc_current_source_id
                    ),
                    None,
                )
            chain_damage = float(
                math.floor(
                    max(
                        0.0,
                        float(
                            self.design_arc_current_damage
                            or ARC_CURRENT_DAMAGE
                        ),
                    )
                    + 1e-9
                )
            )
            if chain_damage <= 0:
                continue
            visited = {id(self)}
            current = self
            jumps = 0
            first_link = True
            while jumps < ARC_CURRENT_MAX_JUMPS and current is not None and current.alive:
                partners = [
                    unit
                    for unit in game_state.get("characters", [])
                    if unit.alive
                    and unit is not current
                    and id(unit) not in visited
                    and unit.owner_id == current.owner_id
                    and (unit.pos - current.pos).length() <= ARC_CURRENT_RADIUS
                ]
                if not partners:
                    break
                partner = min(
                    partners,
                    key=lambda unit: (
                        (unit.pos - current.pos).length_squared(),
                        getattr(unit, "id", 0),
                    ),
                )
                visited.add(id(partner))
                jumps += 1
                # 电弧随跳数变细变暗
                if jumps <= 3:
                    arc_color = ARC_COLOR
                elif jumps <= 5:
                    arc_color = ARC_COLOR_DEEP
                else:
                    arc_color = (154, 184, 218)
                game_state["beam_events"].append(
                    BeamEvent(current.pos, partner.pos, arc_color)
                )
                # 首跳双方互伤；后续跳只结算新目标，避免同一次连锁重复命中
                if first_link:
                    self.take_damage(
                        chain_damage,
                        source=source_character,
                        damage_type="design_spell_arc_current",
                        game_state=game_state,
                        force_floor=True,
                    )
                    first_link = False
                partner.take_damage(
                    chain_damage,
                    source=source_character,
                    damage_type="design_spell_arc_current",
                    game_state=game_state,
                    force_floor=True,
                )
                spawn_attack_impact(
                    game_state, partner.pos, arc_color,
                    radius=10, thickness=2, burst_count=6,
                )
                current = partner
        if self.design_arc_current_timer == 0:
            self.design_arc_current_tick = 0.0

    def update_arcweaver(self, dt, game_state):
        """130 电弧织者：被动窃电 + 电能环结算。"""
        if not self.is_arcweaver() or game_state is None:
            return
        # 电能环持续期间：窃电暂停（计时不走），且不能获得任何MP（gain_mp封禁）
        if self.design_arc_ring_timer <= 0:
            self.design_arc_steal_timer -= dt
            while self.design_arc_steal_timer <= 0:
                self.design_arc_steal_timer += ARC_STEAL_INTERVAL
                self.arcweaver_steal_mp(game_state)
            return
        previous_timer = self.design_arc_ring_timer
        self.design_arc_ring_timer = max(0.0, self.design_arc_ring_timer - dt)
        active_dt = min(dt, previous_timer)
        self.design_arc_ring_tick += active_dt
        max_pulses = int(round(ARC_RING_DURATION / ARC_RING_TICK_INTERVAL))
        ring_damage = float(
            math.floor(
                float(self.base_attack_damage) * ARC_RING_ATTACK_RATIO
                + float(self.max_hp) * ARC_RING_HP_RATIO
                + 1e-9
            )
        )
        while (
            self.design_arc_ring_tick >= ARC_RING_TICK_INTERVAL - 1e-9
            and self.design_arc_ring_pulses < max_pulses
        ):
            self.design_arc_ring_tick -= ARC_RING_TICK_INTERVAL
            self.design_arc_ring_pulses += 1
            for unit in get_targetables(game_state):
                if not unit.alive or unit.owner_id == self.owner_id:
                    continue
                if (unit.pos - self.pos).length() > ARC_RING_RADIUS:
                    continue
                unit.take_damage(
                    ring_damage,
                    source=self,
                    damage_type="design_spell_arc_ring",
                    game_state=game_state,
                    force_floor=True,
                )
                if hasattr(unit, "apply_slow"):
                    unit.apply_slow(ARC_RING_SLOW, ARC_RING_SLOW_DURATION)
                if isinstance(unit, Character):
                    unit.design_arc_spell_penalty_timer = max(
                        unit.design_arc_spell_penalty_timer,
                        ARC_RING_SPELL_PENALTY_DURATION,
                    )
                    loss = min(
                        float(ARC_RING_MP_DRAIN),
                        float(
                            math.floor(
                                max(0.0, float(getattr(unit, "mp", 0.0)))
                                + 1e-9
                            )
                        ),
                    )
                    unit.mp = float(
                        math.floor(
                            max(0.0, float(unit.mp) - loss) + 1e-9
                        )
                    )
                    spawn_attack_impact(
                        game_state, unit.pos, ARC_COLOR,
                        radius=12, thickness=2, burst_count=7,
                    )
                    hits = int(self.design_arc_ring_hits.get(id(unit), 0)) + 1
                    self.design_arc_ring_hits[id(unit)] = hits
                    stunned_before = bool(
                        self.design_arc_ring_stun_done.get(id(unit), False)
                    )
                    if hits >= ARC_RING_STUN_HITS and not stunned_before:
                        self.design_arc_ring_stun_done[id(unit)] = True
                        if hasattr(unit, "apply_stun"):
                            unit.apply_stun(ARC_RING_STUN_DURATION)
                        unit.apply_arc_current(
                            ARC_CURRENT_DURATION,
                            source=self,
                            damage=float(
                                math.floor(
                                    float(self.base_attack_damage)
                                    * ARC_CURRENT_ATTACK_RATIO
                                    + 1e-9
                                )
                            ),
                        )
                        spawn_attack_impact(
                            game_state, unit.pos, (246, 250, 255),
                            radius=30, thickness=4, burst_count=22,
                        )
        if self.design_arc_ring_timer == 0:
            self.design_arc_ring_hits = {}
            self.design_arc_ring_stun_done = {}
            self.design_arc_ring_pulses = 0
            self.design_arc_ring_tick = 0.0

    def update_ronin(self, dt, game_state):
        """61 浪人【心眼】：每 5 秒获得 1 秒免疫（此前该被动从未实现）。"""
        if self.job_name != "DesignRole61_ronin":
            return
        if self.design_ronin_invuln_timer > 0:
            self.design_ronin_invuln_timer = max(0.0, self.design_ronin_invuln_timer - dt)
        self.design_ronin_mind_eye_cd -= dt
        if self.design_ronin_mind_eye_cd <= 0:
            self.design_ronin_mind_eye_cd = RONIN_MIND_EYE_INTERVAL
            self.design_ronin_invuln_timer = RONIN_MIND_EYE_DURATION
            if game_state is not None:
                spawn_attack_impact(game_state, self.pos, RONIN_MIND_EYE_COLOR, radius=20, thickness=3, burst_count=12)

    def update_volley(self, dt, game_state):
        """138 千刃游侠：连射压制计时（2 秒 8 发，散布 ±6°，连射期间保留被动追加弹）+ 2击闪光。"""
        if self.job_name != VOLLEY_JOB_NAME:
            return
        if self.design_volley_flash > 0:
            self.design_volley_flash = max(0.0, self.design_volley_flash - dt)
        # 8 秒未普攻：掉 1 层（等价于已完成普攻数 -2，进度余数保持不变）
        if self.design_volley_attacks > 0:
            self.design_volley_idle += dt
            while self.design_volley_idle >= VOLLEY_DECAY_IDLE and self.design_volley_attacks >= VOLLEY_EXTRA_EVERY:
                self.design_volley_idle -= VOLLEY_DECAY_IDLE
                self.design_volley_attacks = max(0, self.design_volley_attacks - VOLLEY_EXTRA_EVERY)
                self.design_volley_stacks = self.design_volley_attacks // VOLLEY_EXTRA_EVERY
        if self.design_volley_barrage_timer <= 0:
            return
        self.design_volley_barrage_timer = max(0.0, self.design_volley_barrage_timer - dt)
        self.design_volley_barrage_cooldown -= dt
        if game_state is None:
            return
        while (
            self.design_volley_barrage_cooldown <= 0
            and self.design_volley_barrage_shots > 0
            and self.design_volley_barrage_timer > 0
        ):
            self.design_volley_barrage_cooldown += VOLLEY_BARRAGE_DURATION / VOLLEY_BARRAGE_SHOTS
            self.design_volley_barrage_shots -= 1
            enemies = [
                unit
                for unit in get_targetables(game_state)
                if unit.alive and unit.owner_id != self.owner_id
            ]
            if not enemies:
                continue
            target = min(enemies, key=lambda unit: (unit.pos - self.pos).length_squared())
            base_direction = target.pos - self.pos
            if base_direction.length_squared() <= 1e-6:
                base_direction = random_unit_vector()
            base_direction = base_direction.normalize()
            direction = base_direction.rotate(random.uniform(-VOLLEY_BARRAGE_SPREAD, VOLLEY_BARRAGE_SPREAD))
            spawn_design_projectile(
                self,
                game_state,
                direction,
                self.get_current_basic_damage() * VOLLEY_BARRAGE_RATIO,
                self.get_design_damage_type("basic"),
                VOLLEY_COLOR,
                max_range=self.get_current_attack_range(),
            )
            # 连射期间保留【千刃回响】被动追加弹（同方向、无散布）
            extra_stacks = self.design_volley_attacks // VOLLEY_EXTRA_EVERY
            for _ in range(max(0, extra_stacks)):
                spawn_design_projectile(
                    self,
                    game_state,
                    base_direction,
                    self.get_current_basic_damage() * VOLLEY_EXTRA_RATIO,
                    self.get_design_damage_type("basic"),
                    VOLLEY_HILITE_COLOR,
                    max_range=self.get_current_attack_range(),
                )
        if self.design_volley_barrage_timer == 0:
            self.design_volley_barrage_shots = 0

    def update_ironvow(self, dt, game_state):
        """137 铁律守望：1 秒固定窗口循环 + 嘲讽计时 + 格挡闪光。"""
        if self.job_name != IRONVOW_JOB_NAME:
            return
        self.design_ironvow_window_timer -= dt
        if self.design_ironvow_window_timer <= 0:
            self.design_ironvow_window_timer += IRONVOW_WINDOW
            if self.design_ironvow_window_timer <= 0:
                self.design_ironvow_window_timer = IRONVOW_WINDOW
            self.design_ironvow_hits = 0
        if self.design_ironvow_taunt_timer > 0:
            self.design_ironvow_taunt_timer = max(0.0, self.design_ironvow_taunt_timer - dt)
        if self.design_ironvow_block_flash > 0:
            self.design_ironvow_block_flash = max(0.0, self.design_ironvow_block_flash - dt)

    def colossus_pick_land_pos(self, game_state):
        """136 血岩巨像：取最近敌人方向上的落点（最多跳 120 距离，落点限制在场地内）。"""
        landing = pygame.Vector2(self.pos)
        enemies = [
            unit
            for unit in get_targetables(game_state)
            if unit.alive and unit.owner_id != self.owner_id
        ] if game_state is not None else []
        if enemies:
            nearest = min(enemies, key=lambda unit: (unit.pos - self.pos).length_squared())
            direction = nearest.pos - self.pos
            if direction.length_squared() > 1e-6:
                landing = self.pos + direction.normalize() * min(COLOSSUS_LEAP_DISTANCE, direction.length())
        landing.x = clamp(landing.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
        landing.y = clamp(landing.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
        return landing

    def start_colossus_slam(self, game_state):
        """136 血岩巨像【崩岩二连跳】：锁定落点与当前损失生命，起跳→第一段→原地第二段。"""
        self.design_colossus_locked_lost = max(
            0.0, float(self.max_hp - self.hp)
        )
        self.design_colossus_stage = 1
        self.design_colossus_air_timer = COLOSSUS_LEAP_AIR_TIME
        self.design_colossus_land_pos = self.colossus_pick_land_pos(game_state)

    def colossus_slam_land(self, game_state, stage):
        """落地结算：40 + 锁定损失生命×150%，40半径内敌人；每多1人衰减20%，最低60%。
        两段独立计算衰减；第二段附带0.5秒击飞与30击退。"""
        if game_state is None:
            return
        victims = []
        for unit in get_targetables(game_state):
            if not unit.alive or unit.owner_id == self.owner_id:
                continue
            if (unit.pos - self.pos).length() <= COLOSSUS_SLAM_RADIUS + getattr(unit, "radius", 0.0):
                victims.append(unit)
        if victims:
            decay = max(COLOSSUS_MULTI_MIN, 1.0 - COLOSSUS_MULTI_DECAY * (len(victims) - 1))
            slam_damage = float(
                math.floor(
                    (
                        COLOSSUS_SLAM_BASE
                        + self.design_colossus_locked_lost
                        * COLOSSUS_SLAM_LOST_HP_RATIO
                    )
                    * decay
                )
            )
            for unit in victims:
                dealt = unit.take_damage(
                    slam_damage,
                    source=self,
                    damage_type="design_physical_colossus_slam",
                    game_state=game_state,
                )
                if stage == 2 and dealt > 0 and isinstance(unit, Character):
                    knock_dir = unit.pos - self.pos
                    if knock_dir.length_squared() <= 1e-6:
                        knock_dir = random_unit_vector()
                    unit.apply_knockup(knock_dir, COLOSSUS_KNOCKUP_DISTANCE, COLOSSUS_KNOCKUP_DURATION)
        spawn_attack_impact(game_state, self.pos, COLOSSUS_COLOR, radius=COLOSSUS_SLAM_RADIUS, thickness=4, burst_count=20)
        game_state["shake_timer"] = max(game_state.get("shake_timer", 0.0), 0.14)
        game_state["shake_magnitude"] = max(game_state.get("shake_magnitude", 0.0), 5.0)

    def update_colossus(self, dt, game_state):
        """136 血岩巨像：滞空计时 → 落地结算 → 二段起跳。"""
        if self.job_name != COLOSSUS_JOB_NAME:
            return
        if self.design_colossus_air_timer > 0:
            self.design_colossus_air_timer = max(0.0, self.design_colossus_air_timer - dt)
            if self.design_colossus_air_timer == 0:
                self.pos = pygame.Vector2(self.design_colossus_land_pos)
                self.pos.x = clamp(self.pos.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
                self.pos.y = clamp(self.pos.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
                self.update_rect()
                stage = self.design_colossus_stage
                self.colossus_slam_land(game_state, stage)
                if stage == 1:
                    self.design_colossus_stage = 2
                    self.design_colossus_air_timer = COLOSSUS_LEAP_AIR_TIME
                else:
                    self.design_colossus_stage = 0

    def ripple_heal_chain(self, first_target, game_state):
        """135 涟泉巫女【涟泉普照】：普攻治疗链——最多 3 名友方，逐跳治疗量 ×0.75。
        基础治疗量 = 基础攻击力×150%，向下取整；每跳按原始量的0.75倍取整。
        目标生命 <50% 时额外恢复50固定生命，单轮上限100。"""
        if first_target is None or not first_target.alive:
            return 0.0
        raw_amount = float(self.base_attack_damage) * RIPPLE_HEAL_RATIO
        healed_ids = set()
        bonus_total = 0.0
        total_healed = 0.0
        treated = 0
        first_heal_pos = None
        channel_start = pygame.Vector2(self.pos)
        current = first_target
        for _ in range(RIPPLE_CHAIN_TARGETS):
            if current is None or not current.alive or id(current) in healed_ids:
                break
            healed_ids.add(id(current))
            treated += 1
            if first_heal_pos is None:
                first_heal_pos = pygame.Vector2(current.pos)
            heal_amount = max(0.0, float(math.floor(raw_amount)))
            bonus = 0.0
            if current.hp < current.max_hp * RIPPLE_LOW_HP_THRESHOLD and bonus_total < RIPPLE_LOW_HP_BONUS_CAP:
                bonus = min(RIPPLE_LOW_HP_BONUS, RIPPLE_LOW_HP_BONUS_CAP - bonus_total)
            healed = current.heal(heal_amount)
            if bonus > 0:
                healed += current.heal(bonus)
                bonus_total += bonus
            total_healed += healed
            if game_state is not None:
                game_state["beam_events"].append(BeamEvent(channel_start, current.pos, RIPPLE_HEAL_COLOR))
                spawn_attack_impact(game_state, current.pos, RIPPLE_HEAL_COLOR, radius=12, thickness=2, burst_count=6)
            channel_start = pygame.Vector2(current.pos)
            raw_amount *= RIPPLE_CHAIN_DECAY
            candidates = []
            if game_state is not None:
                candidates = [
                    unit
                    for unit in game_state.get("characters", [])
                    if unit.alive
                    and unit.owner_id == self.owner_id
                    and id(unit) not in healed_ids
                    and getattr(unit, "design_banished", False) is False
                    and (unit.pos - current.pos).length() <= RIPPLE_CHAIN_RADIUS
                ]
            current = (
                min(
                    candidates,
                    key=lambda unit: (unit.hp / max(1.0, unit.max_hp), (unit.pos - channel_start).length_squared()),
                )
                if candidates
                else None
            )
        # 【涟泉余波】：治疗链结束后，以「本次首个被治疗友方」为中心 50 范围内最近的敌人
        # 受到 30% 普攻伤害（范围内没有敌人则不造成伤害）
        if game_state is not None and treated > 0 and first_heal_pos is not None:
            splash_targets = [
                unit
                for unit in get_targetables(game_state)
                if unit.alive
                and unit.owner_id != self.owner_id
                and (unit.pos - first_heal_pos).length() <= RIPPLE_SPLASH_RADIUS
            ]
            if splash_targets:
                victim = min(splash_targets, key=lambda unit: (unit.pos - first_heal_pos).length_squared())
                splash_damage = float(
                    math.floor(
                        self.base_attack_damage * RIPPLE_SPLASH_RATIO
                    )
                )
                victim.take_damage(
                    splash_damage,
                    source=self,
                    damage_type="design_spell_ripple_splash",
                    game_state=game_state,
                )
                game_state["beam_events"].append(BeamEvent(first_heal_pos, victim.pos, RIPPLE_COLOR))
                spawn_attack_impact(game_state, victim.pos, RIPPLE_COLOR, radius=10, thickness=2, burst_count=5)
        return total_healed

    def rainmender_apply_heal(self, target, healed, game_state=None, nominal=None):
        """134 曦光祭司：一次治疗结算后 → 累计充能 + 排期 3 秒后追加该次 80%。
        - 充能按「名义治疗量」计（nominal）：被玄血抵消、过量治疗的部分同样计入；
        - 追疗按「实际治疗量」计（healed），玄血吃光时不产生空追疗；
        - 每笔治疗独立排期（可叠加），追疗本身不再触发新排期。"""
        if target is None:
            return
        counted = healed if nominal is None else nominal
        if counted is None or counted <= 0:
            return
        if self.config.get("mp_mode") == "healing_scaled":
            self.gain_mp(counted * float(self.config.get("mp_rate", 0.0)), "healing")
        if healed > 0:
            self.design_rainmender_pending.append([target, healed * RAINMENDER_DELAY_RATIO, RAINMENDER_DELAY])

    def update_rainmender(self, dt, game_state):
        """134 曦光祭司【余晖回响】：3 秒到点对同一友方追加治疗（该次治疗量的 80%）。"""
        if self.job_name != RAINMENDER_JOB_NAME:
            return
        if not self.design_rainmender_pending:
            return
        remaining = []
        for entry in self.design_rainmender_pending:
            target, amount, timer = entry
            timer -= dt
            if timer > 0:
                remaining.append([target, amount, timer])
                continue
            if target is not None and getattr(target, "alive", False) and amount > 0:
                healed = target.heal(amount)
                if self.config.get("mp_mode") == "healing_scaled":
                    self.gain_mp(healed * float(self.config.get("mp_rate", 0.0)), "healing_echo")
                if game_state is not None and healed > 0:
                    spawn_attack_impact(game_state, target.pos, RAINMENDER_HEAL_COLOR, radius=9, thickness=2, burst_count=4)
        self.design_rainmender_pending = remaining

    def apply_builder_self_interrupt(self):
        """修筑师被动2：使用技能时立即获得2层【可控遮断】。"""
        if self.job_name != BUILDER_JOB_NAME or not self.alive:
            return
        self.set_builder_controlled(
            self.builder_controlled_value()
            + BUILDER_CONTROLLED_GAIN
        )

    def builder_controlled_value(self):
        return min(
            BUILDER_CONTROLLED_CAP,
            max(
                0.0,
                float(
                    getattr(
                        self, "builder_controlled_interrupt", 0.0
                    )
                ),
                float(
                    getattr(
                        self, "builder_controllable_interrupt", 0.0
                    )
                ),
            ),
        )

    def set_builder_controlled(self, value):
        value = min(
            BUILDER_CONTROLLED_CAP,
            max(0.0, float(value)),
        )
        self.builder_controlled_interrupt = value
        self.builder_controllable_interrupt = value
        return value

    @property
    def builder_control(self):
        return self.builder_controlled_value()

    @builder_control.setter
    def builder_control(self, value):
        self.set_builder_controlled(value)

    @property
    def builder_control_layers(self):
        return self.builder_controlled_value()

    @builder_control_layers.setter
    def builder_control_layers(self, value):
        self.set_builder_controlled(value)

    @property
    def builder_controlled_layers(self):
        return self.builder_controlled_value()

    @builder_controlled_layers.setter
    def builder_controlled_layers(self, value):
        self.set_builder_controlled(value)

    def bastion_charge_value(self):
        return min(
            BASTION_CHARGE_CAP,
            max(
                0.0,
                float(getattr(self, "bastion_charge", 0.0)),
                float(getattr(self, "bastion_quake_charge", 0.0)),
            ),
        )

    def set_bastion_charge(self, value):
        value = min(
            BASTION_CHARGE_CAP,
            max(0.0, float(value)),
        )
        self.bastion_charge = value
        self.bastion_quake_charge = value
        return value

    @property
    def bastion_charge_stacks(self):
        return self.bastion_charge_value()

    @bastion_charge_stacks.setter
    def bastion_charge_stacks(self, value):
        self.set_bastion_charge(value)

    @property
    def bastion_seismic_charge(self):
        return self.bastion_charge_value()

    @bastion_seismic_charge.setter
    def bastion_seismic_charge(self, value):
        self.set_bastion_charge(value)

    def trigger_bastion_wall_shield(self):
        lost = max(0.0, self.max_hp - self.hp)
        self.bastion_lost_accum = 0.0
        self.bastion_wall_cooldown = BASTION_WALL_COOLDOWN
        if lost > 0:
            self.add_true_shield(lost * BASTION_WALL_SHIELD_RATIO)

    def trigger_bastion_overload(self, game_state=None):
        self.set_bastion_charge(0.0)
        if self.bastion_break_timer <= 0.0:
            self.bastion_break_phys_saved = self.physical_resistance
            self.bastion_break_spell_saved = self.spell_resistance
            self.physical_resistance *= BASTION_OVERLOAD_RESIST_MULT
            self.spell_resistance *= BASTION_OVERLOAD_RESIST_MULT
        self.bastion_break_timer = BASTION_OVERLOAD_BREAK_DURATION
        if game_state is None:
            return
        for other in get_targetables(game_state):
            if (
                not getattr(other, "alive", False)
                or other.owner_id == self.owner_id
            ):
                continue
            if isinstance(other, Character):
                other.gain_interrupt_potency(
                    BASTION_OVERLOAD_POTENCY,
                    BASTION_OVERLOAD_COUNT,
                )
            trigger_interrupt_break(other, game_state)
            if isinstance(other, Character):
                other.design_interrupt_count = max(
                    0.0, other.design_interrupt_count - 1.0
                )

    def blood_essence_cap(self):
        return max(
            1.0,
            float(self.max_hp) * BLOOD_ESSENCE_CAP_RATIO,
        )

    def blood_essence_value(self):
        return min(
            self.blood_essence_cap(),
            max(0.0, float(getattr(self, "design_blood_essence", 0.0))),
        )

    def set_blood_essence(self, value):
        cap = self.blood_essence_cap()
        value = min(cap, max(0.0, float(value)))
        self.design_blood_essence_max = cap
        self.design_blood_essence = value
        if (
            self.job_name == BLOODARTIST_JOB_NAME
            and value >= cap
        ):
            self.design_blood_fused = True
        return value

    def gain_blood_essence(self, amount, game_state=None):
        if (
            self.job_name != BLOODARTIST_JOB_NAME
            or not self.alive
            or amount <= 0
        ):
            return 0.0
        amount = float(math.floor(amount))
        if amount <= 0:
            return 0.0
        before = self.blood_essence_value()
        was_fused = self.design_blood_fused
        after = self.set_blood_essence(before + amount)
        if (
            after >= self.blood_essence_cap()
            and not was_fused
        ):
            self.design_blood_fused = True
            if game_state is not None:
                spawn_damage_text(
                    game_state,
                    self,
                    0.0,
                    text="玄成",
                    color=BLOOD_ESSENCE_COLOR,
                )
        return after - before

    def blood_mark_cap(self):
        return max(
            0.0,
            float(
                math.floor(self.max_hp * BLOOD_MARK_CAP_RATIO)
            ),
        )

    def blood_mark_value(self):
        raw = float(getattr(self, "design_blood_mark", 0.0))
        if self.job_name != BLOODARTIST_JOB_NAME:
            raw = max(
                raw,
                float(getattr(self, "design_blood_essence", 0.0)),
            )
        return min(self.blood_mark_cap(), max(0.0, raw))

    def set_blood_mark(self, value):
        cap = self.blood_mark_cap()
        value = min(cap, max(0.0, float(value)))
        self.design_blood_mark_max = cap
        self.design_blood_mark = value
        if self.job_name != BLOODARTIST_JOB_NAME:
            self.design_blood_essence = value
        if (
            cap > 0
            and value >= cap
            and self.design_blood_collapse_timer <= 0.0
        ):
            self.design_blood_collapse_timer = BLOOD_COLLAPSE_DURATION
        return value

    def add_blood_mark(self, amount):
        if not self.alive or amount <= 0:
            return 0.0
        cap = self.blood_mark_cap()
        if cap <= 0:
            return 0.0
        amount = float(math.floor(amount))
        if amount <= 0:
            return 0.0
        before = self.blood_mark_value()
        after = self.set_blood_mark(before + amount)
        if (
            after >= cap
            and self.design_blood_collapse_timer <= 0.0
        ):
            self.design_blood_collapse_timer = BLOOD_COLLAPSE_DURATION
        return after - before

    def consume_blood_mark(self, amount):
        if amount <= 0:
            return 0.0
        current = self.blood_mark_value()
        if current <= 0:
            return 0.0
        amount = float(math.floor(amount))
        if amount <= 0:
            return 0.0
        after = self.set_blood_mark(current - amount)
        consumed = current - after
        if after <= 0.0 and self.design_blood_collapse_timer > 0.0:
            self.design_blood_collapse_timer = 0.0
        return consumed

    def is_blood_collapsed(self):
        return self.design_blood_collapse_timer > 0.0

    @property
    def blood_essence(self):
        return self.blood_essence_value()

    @blood_essence.setter
    def blood_essence(self, value):
        self.set_blood_essence(value)

    @property
    def blood_fused(self):
        return self.design_blood_fused

    @blood_fused.setter
    def blood_fused(self, value):
        self.design_blood_fused = bool(value)

    @property
    def blood_essence_max(self):
        return self.blood_essence_cap()

    @property
    def blood_guard_used(self):
        return self.design_blood_guard_used

    @blood_guard_used.setter
    def blood_guard_used(self, value):
        self.design_blood_guard_used = bool(value)

    @property
    def blood_mark(self):
        return self.blood_mark_value()

    @blood_mark.setter
    def blood_mark(self, value):
        self.set_blood_mark(value)

    @property
    def blood_mark_max(self):
        return self.blood_mark_cap()

    @property
    def blood_collapse_timer(self):
        return self.design_blood_collapse_timer

    @blood_collapse_timer.setter
    def blood_collapse_timer(self, value):
        self.design_blood_collapse_timer = max(0.0, float(value))

    def apply_sanctuary_ally_shield(self, game_state):
        """保存神域·友方施法庇护：同队钉锤工在场且保存>0 时，本次使用技能获得
        max_hp ×（钉锤工保存×1）% 护盾；全体友方共享10秒冷却，上限15%最大生命。"""
        if game_state is None or self.clone_mode is not None:
            return
        hammer = None
        for ally in game_state.get("characters", []):
            if (
                ally.alive
                and ally.owner_id == self.owner_id
                and getattr(ally, "job_name", None) == HAMMERMAN_JOB_NAME
            ):
                hammer = ally
                break
        if hammer is None or getattr(hammer, "hammer_save", 0.0) <= 0:
            return
        if getattr(hammer, "hammer_sanctuary_ally_shield_timer", 0.0) > 0:
            return
        ratio = min(SANCTUARY_ALLY_SHIELD_CAP, hammer.hammer_save * SANCTUARY_ALLY_SHIELD_RATIO)
        hammer.hammer_sanctuary_ally_shield_timer = SANCTUARY_ALLY_SHIELD_CD
        if self is not hammer:
            self.hammer_sanctuary_ally_shield_timer = SANCTUARY_ALLY_SHIELD_CD
        if hasattr(self, "add_true_shield"):
            self.add_true_shield(max(1.0, ratio * self.max_hp))

    def record_rewind_snapshot(self, current_time):
        if self.job_name != "Time Walker" or not self.is_main_character:
            return
        self.time_rewind_snapshots.append((current_time, pygame.Vector2(self.pos), float(self.hp)))
        cutoff = current_time - TIME_WALKER_REWIND_SECONDS - 0.5
        self.time_rewind_snapshots = [snapshot for snapshot in self.time_rewind_snapshots if snapshot[0] >= cutoff]

    def rewind_to_snapshot(self, current_time):
        target_time = current_time - TIME_WALKER_REWIND_SECONDS
        snapshot = None
        for candidate in self.time_rewind_snapshots:
            if candidate[0] <= target_time:
                snapshot = candidate
            else:
                break
        if snapshot is None and self.time_rewind_snapshots:
            snapshot = self.time_rewind_snapshots[0]
        if snapshot is None:
            return
        _, pos, hp = snapshot
        self.pos = pygame.Vector2(pos)
        self.pos.x = clamp(self.pos.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
        self.pos.y = clamp(self.pos.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
        self.hp = clamp(hp, 1.0, self.max_hp)
        self.vel *= 0.0
        self.update_rect()

    def on_damage_dealt(self, damage, damage_type="basic"):
        if damage <= 0 or not self.alive:
            return
        self.damageDealt += damage
        # 136 血岩巨像【不破之力·残血转化】：实际造成伤害的50%从残血池等额转化为生命（向下取整，池空即止）
        if self.job_name == COLOSSUS_JOB_NAME and self.design_colossus_pool > 0 and "blood_cost" not in str(damage_type):
            convert = float(
                math.floor(damage * COLOSSUS_CONVERT_RATIO)
            )
            back = min(
                float(self.design_colossus_pool),
                float(math.floor(convert)),
            )
            if back > 0:
                self.design_colossus_pool -= back
                self.hp = min(self.max_hp, self.hp + back)
        if self.job_name == "Mage":
            self.mage_arcane_stacks = min(MAGE_ARCANE_MAX_STACKS, self.mage_arcane_stacks + 1)
        if self.job_name == "Illusionist":
            self.illusion_mirror_progress += damage
            while self.illusion_mirror_progress >= ILLUSION_MIRROR_BUILD and self.illusion_mirror_stacks < ILLUSION_MIRROR_STACK_MAX:
                self.illusion_mirror_progress -= ILLUSION_MIRROR_BUILD
                self.illusion_mirror_stacks += 1
            if self.illusion_mirror_stacks > 0:
                self.illusion_mirror_timer = ILLUSION_MIRROR_DURATION
        if self.job_name == "Toxicologist":
            # 【炼制】：每存活 5 秒获得 1 层（不再按伤害累积）
            self.toxicologist_corrosion_progress += 0.0
            while self.toxicologist_corrosion_progress >= TOXIC_CORROSION_INTERVAL and self.toxicologist_corrosion_stacks < TOXICOLOGIST_CORROSION_STACK_MAX:
                self.toxicologist_corrosion_progress -= TOXICOLOGIST_CORROSION_BUILD
                self.toxicologist_corrosion_stacks += 1
            if self.toxicologist_corrosion_stacks > 0:
                self.toxicologist_corrosion_timer = TOXICOLOGIST_CORROSION_DURATION
        if self.job_name == "Frost Mage":
            self.frost_mage_core_progress += damage
            while self.frost_mage_core_progress >= FROST_MAGE_CORE_BUILD and self.frost_mage_core_stacks < FROST_MAGE_CORE_STACK_MAX:
                self.frost_mage_core_progress -= FROST_MAGE_CORE_BUILD
                self.frost_mage_core_stacks += 1
            if self.frost_mage_core_stacks > 0:
                self.frost_mage_core_timer = FROST_MAGE_CORE_DURATION
        if self.job_name == "Pyro":
            self.pyro_ember_progress += damage
            while self.pyro_ember_progress >= PYRO_EMBER_BUILD and self.pyro_ember_stacks < PYRO_EMBER_STACK_MAX:
                self.pyro_ember_progress -= PYRO_EMBER_BUILD
                self.pyro_ember_stacks += 1
            if self.pyro_ember_stacks > 0:
                self.pyro_ember_timer = PYRO_EMBER_DURATION
        if self.is_necromancer():
            # 【亡骨共鸣】：每次造成伤害积攒 1 层（上限 10 层）
            self.necromancer_bone_progress += damage
            if self.necromancer_bone_stacks < 10:
                self.necromancer_bone_stacks += 1
                self.necromancer_bone_progress = 0.0
                # 每层提升 3% 移速（增量施加，可逆）
                _prev_bone = int(getattr(self, "necromancer_bone_speed_applied", 0))
                if _prev_bone != self.necromancer_bone_stacks:
                    self.move_speed *= (1.0 + self.necromancer_bone_stacks * NECRO_BONE_MOVE_BONUS) / (
                        1.0 + _prev_bone * NECRO_BONE_MOVE_BONUS
                    )
                    self.necromancer_bone_speed_applied = self.necromancer_bone_stacks
            if self.necromancer_bone_stacks > 0:
                self.necromancer_bone_timer = 8.0
        if self.is_bomber():
            # 每 3 次普攻伤害积攒 1 层【火药预热】（上限 15 层）
            self.bomber_fuse_progress += 1.0
            while self.bomber_fuse_progress >= 3.0 and self.bomber_fuse_stacks < 15:
                self.bomber_fuse_progress -= 3.0
                self.bomber_fuse_stacks += 1
            # 每层提升 2% 移动速度（按差值增量施加，可逆）
            _prev_stacks = int(getattr(self, "bomber_speed_applied", 0))
            if _prev_stacks != int(self.bomber_fuse_stacks):
                self.move_speed *= (1.0 + int(self.bomber_fuse_stacks) * 0.02) / (1.0 + _prev_stacks * 0.02)
                self.bomber_speed_applied = int(self.bomber_fuse_stacks)
            if self.bomber_fuse_stacks > 0:
                self.bomber_fuse_timer = 6.0
        # 55 榴弹炮手：炮台榴弹命中不提供 MP 充能
        # 89 音波大师：技能音环命中不提供 MP 充能
        if "mortar_shell" not in str(damage_type) and "design_spell_sound" not in str(damage_type):
            if self.config["mp_mode"] == "damage_dealt_flat":
                self.gain_mp(self.config["mp_rate"], "damage_dealt")
            elif self.config["mp_mode"] == "damage_dealt_scaled":
                base_mp = damage * self.config["mp_rate"]
                self.gain_mp(base_mp, "damage_dealt_scaled")
        if self.is_sunfire_blademaster():
            self.sunfire_damage_reduction_stacks = min(
                SUNFIRE_DAMAGE_REDUCTION_STACKS,
                self.sunfire_damage_reduction_stacks + 1,
            )
        if self.is_windstorm_fox():
            self.windstorm_qi_stacks = min(WINDSTORM_FOX_QI_MAX, self.windstorm_qi_stacks + 1)
        if self.is_twin_mirror():
            self.apply_twin_mirror_background_heal(damage)
        if self.job_name == "Bloodwraith" and self.bloodwraith_shield_timer > 0 and self.bloodwraith_shield_hp > 0 and str(damage_type).startswith("basic"):
            self.heal(damage * BLOODWRAITH_LIFESTEAL_RATIO)
        collector_hit_type = str(damage_type)
        collector_basic_hit = (
            collector_hit_type.startswith("basic")
            or collector_hit_type.endswith("_basic")
            or "_basic_" in collector_hit_type
        )
        if self.job_name == COLLECTOR_JOB_NAME and (
            collector_basic_hit or collector_hit_type.startswith("weapon_")
        ):
            self.design_collect_fervor = min(
                COLLECTOR_FERVOR_CAP, self.design_collect_fervor + 1
            )

    def on_attack_committed(self):
        if not self.alive:
            return
        if self.job_name == SOUL_EATER_JOB_NAME:
            # 72 噬魂者【灵魂收割】：每次普攻永久 +5 最大生命值，
            # 并回复 0.1% 当前最大生命值生命
            self.max_hp += SOUL_EATER_BASIC_MAXHP_GAIN
            self.hp = min(
                self.max_hp,
                self.hp + self.max_hp * SOUL_EATER_BASIC_HEAL_MAXHP_RATIO,
            )
        if self.job_name == CRIMSON_JOB_NAME:
            # 133 赤刃血姬【血刃疾袭】：每次普攻 +1 层攻速（二连击只算 1 次普攻）
            self.design_crimson_stacks = min(CRIMSON_AS_STACK_MAX, self.design_crimson_stacks + 1)
            self.design_crimson_stack_idle = 0.0
            self.design_crimson_decay_ticks = 0
        if self.job_name == AETHER_JOB_NAME:
            # 139 虚蓝咒士：普攻命中后获得12点主动充能（不受回蓝封禁影响）
            self.add_aether_charge(AETHER_CHARGE_PER_ATTACK)
        # 144 的主动充能改为在普攻命中时结算（见角色144的投射物 on_hit）。
        if (
            self.config["mp_mode"] == "attack_count"
            and self.job_name != STAR_JOB_NAME
            and self.job_name != RESONANCE_JOB_NAME
            and self.job_name != ARCAVER_JOB_NAME
            and self.job_name != RAMPART_JOB_NAME
            and self.job_name != MEDIC_JOB_NAME
            and self.job_name != BREAKPOINT_JOB_NAME
            and self.job_name != AMMO_JOB_NAME
            and self.job_name != SCATTER_JOB_NAME
            and self.job_name != LEY_JOB_NAME
            and self.job_name != PUPPET_JOB_NAME
            and self.job_name != COVER_JOB_NAME
            and self.job_name != YEARNING_JOB_NAME
            and self.job_name != SPRING_ACOLYTE_JOB_NAME
            and not (
                self.job_name == OATHWARDEN_JOB_NAME
                and self.design_oath_link_timer > 0
            )
        ):
            self.gain_mp(self.config["mp_rate"], "attack")
        if self.job_name == "Illusionist" and self.illusion_mirror_stacks > 0:
            self.illusion_mirror_timer = ILLUSION_MIRROR_DURATION
        if self.job_name == "Behemoth" and self.behemoth_stone_stacks > 0:
            self.behemoth_stone_timer = BEHEMOTH_STONE_DECAY
        if self.job_name == "Toxicologist" and self.toxicologist_corrosion_stacks > 0:
            self.toxicologist_corrosion_timer = TOXICOLOGIST_CORROSION_DURATION
        if self.job_name == "Frost Mage" and self.frost_mage_core_stacks > 0:
            self.frost_mage_core_timer = FROST_MAGE_CORE_DURATION
        if self.job_name == "Pyro" and self.pyro_ember_stacks > 0:
            self.pyro_ember_timer = PYRO_EMBER_DURATION
        if self.is_sunfire_blademaster():
            self.gain_mp_scaled(SUNFIRE_ATTACK_MP, "sunfire_attack")
        if self.is_windstorm_fox():
            self.windstorm_idle_timer = 0.0
            self.windstorm_decay_timer = 0.0
        if self.job_name == "DesignRole66_blood_mage":
            self.design_extra_counter += 1
            if self.design_extra_counter >= 5:
                self.design_extra_counter = 0
                self.take_damage(20.0, source=self, damage_type="true_design_blood_cost", game_state=None)
        if self.job_name == "Sniper" and self.sniper_stationary_ready:
            self.sniper_stationary_ready = False
            self.sniper_stationary_timer = 0.0
        self.design_shadow_idle = 0.0

    def on_distance_moved(self, distance, game_state=None):
        if not self.alive or distance <= 0:
            return
        if self.config["mp_mode"] == "distance_moved":
            self.gain_mp_scaled(distance * WINDRUNNER_MP_PER_PIXEL, "move")
        elif self.config["mp_mode"] == "distance_scaled":
            self.gain_mp(distance * self.config["mp_rate"], "move_scaled")
        if self.job_name == "Illusionist" and self.illusion_mirror_stacks > 0:
            self.illusion_mirror_timer = ILLUSION_MIRROR_DURATION
        if self.job_name == "Behemoth" and self.behemoth_stone_stacks > 0:
            self.behemoth_stone_timer = BEHEMOTH_STONE_DECAY
        if self.job_name == "Toxicologist" and self.toxicologist_corrosion_stacks > 0:
            self.toxicologist_corrosion_timer = TOXICOLOGIST_CORROSION_DURATION
        if self.job_name == "Frost Mage" and self.frost_mage_core_stacks > 0:
            self.frost_mage_core_timer = FROST_MAGE_CORE_DURATION
        if self.job_name == "Pyro" and self.pyro_ember_stacks > 0:
            self.pyro_ember_timer = PYRO_EMBER_DURATION
        if self.is_ninja():
            self.ninja_shadow_progress += distance
            while self.ninja_shadow_progress >= 120.0 and self.ninja_shadow_stacks < 3:
                self.ninja_shadow_progress -= 120.0
                self.ninja_shadow_stacks += 1
            if self.ninja_shadow_stacks > 0:
                self.ninja_shadow_timer = 6.0
        if self.job_name == "Sniper":
            self.sniper_stationary_timer = 0.0
            self.sniper_stationary_ready = False
        if self.job_name == "DesignRole78_hellbringer" and game_state is not None:
            self.design_hell_trail_distance += distance
            trail_spacing = max(8.0, self.radius * 0.8)
            while self.design_hell_trail_distance >= trail_spacing:
                self.design_hell_trail_distance -= trail_spacing
                add_design_effect(
                    game_state,
                    DesignEffect(
                        "fire_trail",
                        self,
                        self.pos,
                        radius=self.radius,
                        lifetime=HELLBRINGER_TRAIL_DURATION,
                        dps=HELLBRINGER_TRAIL_DAMAGE,
                        tick_interval=HELLBRINGER_TRAIL_TICK_INTERVAL,
                        damage_ratio=HELLBRINGER_TRAIL_DAMAGE_RATIO,
                        attack_snapshot=self.get_current_basic_damage(),
                        color=HELLBRINGER_TRAIL_COLOR,
                    ),
                )
        if self.is_dragon():
            self.design_dragon_move_distance += distance
            while self.design_dragon_move_distance >= DRAGON_MOVE_BONUS_DISTANCE:
                self.design_dragon_move_distance -= DRAGON_MOVE_BONUS_DISTANCE
                self.design_dragon_move_bonus_ready = True
        self.stationary_timer = 0.0

    def on_character_death(self, fallen, game_state):
        if not self.alive or fallen is self:
            return
        # 巨型 BOSS：手臂被摧毁后头部进入狂暴
        if self.job_name == "CampaignBoss_GiantHead" and str(getattr(fallen, "job_name", "")).startswith("CampaignBoss_GiantArm"):
            self.giant_arms_lost = int(getattr(self, "giant_arms_lost", 0)) + 1
            if self.giant_arms_lost >= 2:
                self.giant_enraged = True
        # 闯关【猎杀者】：击杀敌人时全队回复
        if getattr(self, "campaign_kill_heal", 0.0) > 0 and fallen.owner_id != self.owner_id and self.alive:
            self.hp = min(self.max_hp, self.hp + self.max_hp * self.campaign_kill_heal)
        # 164 罪业术士【献祭回响】：队友阵亡 → 回复 15% 最大生命 + 1 层罪业
        if self.is_hex_warlock() and fallen.owner_id == self.owner_id and fallen is not self:
            self.heal(self.max_hp * HEX_SACRIFICE_HEAL)
            self.design_hex_stain = min(HEX_STAIN_MAX, int(self.design_hex_stain) + 1)
        # 161 傀儡祭司【尸偶】：任意友方英雄阵亡时原地化作尸偶（80%+1%×攻击力）
        if (
            self.is_necropuppeteer()
            and self.alive
            and fallen is not self
            and isinstance(fallen, Character)
            and fallen.owner_id == self.owner_id
            and game_state is not None
        ):
            game_state["design_summons"].append(
                DesignSummon(
                    self, "puppet", pygame.Vector2(fallen.pos),
                    source_character=fallen,
                    ratio=self.puppet_inherit_ratio(),
                )
            )
        if self.config["mp_mode"] == "death_count":
            self.gain_mp(self.config["mp_rate"], "death_count")
        # 101 白虎【血影追击】：带裂伤敌人阵亡 → +40% 充能
        if self.is_tiger() and getattr(fallen, "design_tiger_wound", 0) > 0:
            self.gain_mp_scaled(TIGER_KILL_CHARGE, "tiger_laceration_kill")
        if self.is_gravekeeper() and game_state is not None:
            field = self.get_gravekeeper_active_field(game_state)
            inside_field = (
                field is not None
                and (fallen.pos - field.pos).length() <= field.radius + getattr(fallen, "radius", 0)
            )
            if field is not None and inside_field:
                stacks = min(GRAVEKEEPER_FIELD_MAX_STACKS, int(field.data.get("grave_stacks", 0)) + 1)
                field.data["grave_stacks"] = stacks
                field.radius = GRAVEKEEPER_FIELD_RADIUS + stacks * GRAVEKEEPER_FIELD_STACK_RADIUS
                field.lifetime = min(
                    field.lifetime + GRAVEKEEPER_FIELD_STACK_DURATION,
                    GRAVEKEEPER_FIELD_DURATION + GRAVEKEEPER_FIELD_MAX_STACKS * GRAVEKEEPER_FIELD_STACK_DURATION,
                )
            if (fallen.pos - self.pos).length() <= GRAVEKEEPER_TOMBSTONE_RANGE + getattr(fallen, "radius", 0):
                game_state["design_effects"].append(
                    DesignEffect(
                        "grave_marker",
                        self,
                        fallen.pos,
                        radius=12.0,
                        lifetime=GRAVEKEEPER_MARKER_DURATION,
                    )
                )
            if (
                (fallen.pos - self.pos).length() <= GRAVEKEEPER_NEARBY_CHARGE_RANGE + getattr(fallen, "radius", 0)
                or inside_field
            ):
                self.gain_mp_scaled(GRAVEKEEPER_NEARBY_CHARGE_BONUS, "gravekeeper_bonus")
        if (
            self.job_name == MECHANIST_JOB_NAME
            and (fallen.pos - self.pos).length() <= MECHANIST_RECYCLE_RADIUS
        ):
            # 65 机械师【废料回收】：周围有角色阵亡时自身攻击力 +20%（可叠加）
            self.design_mechanist_attack_bonus += MECHANIST_RECYCLE_ATTACK_BONUS
            if game_state is not None:
                spawn_damage_text(
                    game_state, self, 0.0, text="废料回收 +20%",
                    color=MECHANIST_DRONE_LASER_COLOR,
                )
        if self.is_design_role() and self.design_meta.get("role_num") == 98 and fallen.owner_id != self.owner_id:
            contributors = getattr(fallen, "design_damage_contributors", None) or {}
            if any(contributor is self for contributor in contributors.values()):
                self.add_design_xp(100.0)

    def get_ranged_attack_targets(self, primary_target, game_state):
        count = max(1, int(self.config.get("attack_targets", 1)))
        targets = [primary_target]
        if count == 1:
            return targets
        candidates = [
            target
            for target in get_targetables(game_state)
            if target.alive and target.owner_id != self.owner_id and target is not primary_target
        ]
        candidates.sort(key=lambda target: (target.pos - self.pos).length_squared())
        for candidate in candidates:
            targets.append(candidate)
            if len(targets) >= count:
                break
        return targets

    def update_chase_noise(self, dt):
        self.chase_noise_timer -= dt
        if self.chase_noise_timer <= 0:
            self.chase_noise_timer = random.uniform(*CHASE_NOISE_RETARGET_INTERVAL)
            self.chase_noise_target = random.uniform(-CHASE_NOISE_MAX_DEG, CHASE_NOISE_MAX_DEG)
        blend = clamp(CHASE_NOISE_LERP * dt, 0.0, 1.0)
        self.chase_noise_angle += (self.chase_noise_target - self.chase_noise_angle) * blend

    def apply_chase_noise(self, direction, dt):
        if direction.length_squared() == 0:
            return pygame.Vector2()
        self.update_chase_noise(dt)
        return direction.rotate(self.chase_noise_angle)

    def get_melee_intercept_position(self, target):
        predicted = pygame.Vector2(target.pos)
        if getattr(target, "vel", pygame.Vector2()).length_squared() > 0:
            distance = (target.pos - self.pos).length()
            own_speed = max(1.0, self.move_speed * self.get_speed_modifier())
            lead_time = clamp(
                distance / (own_speed + 120.0),
                MELEE_INTERCEPT_MIN_LEAD,
                MELEE_INTERCEPT_MAX_LEAD,
            )
            predicted += target.vel * lead_time
        predicted.x = clamp(predicted.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
        predicted.y = clamp(predicted.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
        return predicted

    def try_start_melee_dash(self, direction, distance, current_range):
        if not self.can_use_melee_dash():
            return False
        if self.melee_gap_dash_timer > 0 or self.melee_gap_dash_cooldown > 0:
            return False
        if not current_range < distance <= current_range + MELEE_DASH_TRIGGER_BUFFER:
            return False
        if direction.length_squared() == 0:
            return False
        dash_direction = direction.normalize()
        self.melee_gap_dash_timer = MELEE_DASH_DURATION
        self.melee_gap_dash_cooldown = MELEE_DASH_COOLDOWN
        self.vel += dash_direction * self.move_speed * 0.95
        self.recent_move_dir = pygame.Vector2(dash_direction)
        return True

    def get_separation_vector(self, game_state):
        separation = pygame.Vector2()
        neighbors = 0
        for other in game_state["characters"]:
            if other is self or not other.alive:
                continue
            offset = self.pos - other.pos
            distance = offset.length()
            if distance == 0:
                separation += random_unit_vector()
                neighbors += 1
                continue
            if distance >= SEPARATION_RADIUS:
                continue
            strength = (SEPARATION_RADIUS - distance) / SEPARATION_RADIUS
            minimum_gap = self.radius + other.radius
            if distance < minimum_gap:
                strength += (minimum_gap - distance) / minimum_gap
            separation += offset.normalize() * strength
            neighbors += 1
        if neighbors == 0 or separation.length_squared() == 0:
            return pygame.Vector2()
        separation /= neighbors
        if separation.length_squared() > 0:
            separation = separation.normalize() * min(1.0, separation.length())
        return separation

    def heal(self, amount):
        if not self.alive or amount <= 0:
            return 0.0
        if self.is_tiger() and getattr(self, "design_tiger_undying_timer", 0.0) > 0:
            return 0.0
        if self.design_corrupted_blood > 0:
            return 0.0

        # 闯关藏品【献祭面具】：无法被治疗
        if getattr(self, "campaign_no_heal", False):
            return 0.0
        # 擂台超时「强化」：受到的治疗降低
        mult = getattr(self, "overtime_heal_mult", 1.0)
        if mult < 1.0:
            amount = amount * mult
            if amount < 0.5:
                return 0.0
        # 155 霜棺巫师【冰棺】：冻结期间无法被任何方式治疗
        if self.design_frost_coffin_timer > 0:
            return 0.0
        if self.is_vampire():
            amount *= 1.0 + self.get_vampire_blood_stacks() * 0.05
        # 玄印：目标受到回复时，回复量先等额扣除玄印，剩余部分才回 HP
        mark = self.blood_mark_value()
        if mark > 0 and amount > 0:
            drain = min(amount, mark)
            consumed = self.consume_blood_mark(drain)
            amount -= consumed
        previous = self.hp
        self.hp = min(self.max_hp, self.hp + amount)
        healed = self.hp - previous
        if self.is_paladin() and healed > 0:
            # 【圣辉誓约】：每累计回复 200 生命获得 1 层
            self.paladin_heal_accumulator += healed
            while self.paladin_heal_accumulator >= PALADIN_HOLY_HEAL_THRESHOLD:
                self.paladin_heal_accumulator -= PALADIN_HOLY_HEAL_THRESHOLD
                self.paladin_holy_stacks += 1
                _prev_holy = int(getattr(self, "paladin_holy_speed_applied", 0))
                if _prev_holy != self.paladin_holy_stacks:
                    self.move_speed *= (1.0 + self.paladin_holy_stacks * PALADIN_HOLY_SPEED_BONUS) / (
                        1.0 + _prev_holy * PALADIN_HOLY_SPEED_BONUS
                    )
                    self.paladin_holy_speed_applied = self.paladin_holy_stacks
            if self.paladin_holy_stacks > 0:
                self.paladin_holy_timer = 8.0
        if healed >= 5 and runtime._LIVE_GAME_STATE is not None:
            spawn_damage_text(runtime._LIVE_GAME_STATE, self, healed, text=f"+{int(round(healed))}", color=HEAL_TEXT_COLOR)
            heal_particles = runtime._LIVE_GAME_STATE.setdefault("spell_trail_particles", [])
            for _ in range(2):
                heal_particles.append(
                    SpellTrailParticle(
                        self.pos + pygame.Vector2(0, -self.radius - 8),
                        (110, 230, 150),
                        velocity=pygame.Vector2(random.uniform(-10, 10), random.uniform(-42, -14)),
                        size=2,
                        lifetime=0.45,
                    )
                )
        # 153 圣拳战医【战伤】：自身每获得1点实际治疗量积累1点战伤（不触发额外MP）
        if healed > 0 and self.is_battle_medic():
            self.add_medic_warwound(
                float(math.floor(float(healed) + 1e-9))
            )
        # 149 共鸣咏者【慈光共鸣】：把「有角色获得治疗」这一事件广播给场上的共鸣咏者
        if healed > 0:
            notify_heal_observed(self, healed)
            if self.is_twin_mirror() and hasattr(self, "twin_mirror_form"):
                self.apply_twin_mirror_background_heal(healed)
        return healed

    def gain_mp_scaled(self, amount, reason):
        """以「100 点基准」给出的充能（固定点数 / 伤害或距离直接换算），按自身 MP 上限等比入账。"""
        if amount <= 0:
            return
        self.gain_mp(amount * self.max_mp / MAX_MP, reason)

    def gain_mp(self, amount, reason):
        if self.is_twin_mirror() and getattr(self, "twin_mirror_chant_timer", 0.0) > 0:
            return
        # 【增压】开启后 MP 不再积累
        if getattr(self, "mech_overdrive", False):
            return 0.0
        if not self.alive or amount <= 0:
            return
        # 恐惧期间无法回复 MP（普攻回能、被动充能与技能回蓝均被阻止）
        if self.design_fear_timer > 0:
            return
        if self.design_banished:
            return
        # 56 纺织灵【白线】：拥有白线时 MP 获得量 -50%
        if getattr(self, "design_white_line_timers", None):
            amount *= WEAVER_WHITE_LINE_MP_RATIO
        # 157 弹药中继师：装填期不获得任何 MP
        if self.is_ammo_relay() and self.design_ammo_state:
            return
        # 150 电弧织者：电能环持续期间不获得任何 MP
        if self.is_arcweaver() and self.design_arc_ring_timer > 0:
            return
        # 141 蓝律巫祝【蓝律】：每层降低目标 MP 获取速度；【禁蓝】期间完全无法获得 MP
        if self.design_jurist_ban_timer > 0:
            return
        if self.design_jurist_stacks > 0:
            amount *= max(0.0, 1.0 - self.design_jurist_stacks * JURIST_MP_SLOW_PER_STACK)
        # 赤刃血姬【狂血二连】持续期间：不获得任何 MP 充能
        if self.job_name == CRIMSON_JOB_NAME and self.design_crimson_frenzy_timer > 0:
            return
    # 虚蓝咒士【法力护体】：护体抵挡伤害后 0.5 秒内无法回复 MP
        if self.job_name == AETHER_JOB_NAME and self.design_aether_regen_lock > 0:
            return
        # 聚光使【贯穿激光】引导期间：停止自然MP回复（reason=passive）
        if (
            self.job_name == LIGHTWEAVER_JOB_NAME
            and getattr(self, "design_ray_channel_timer", 0.0) > 0
            and reason == "passive"
        ):
            return
        # 誓盾守卫【誓盾共鸣】链接期间：不获得任何 MP 充能（防止链接常驻）
        if self.job_name == OATHWARDEN_JOB_NAME and self.design_oath_link_timer > 0:
            return
        # 140 蓝脉导体【溢流】：MP 已满时，溢出的充能以 60% 效率转给「MP 比例最低」的队友
        if (
            self.job_name == CONDUIT_JOB_NAME
            and reason != "conduit_overflow"
            and self.mp >= self.max_mp - 1e-6
            and runtime._LIVE_GAME_STATE is not None
        ):
            allies = [
                unit
                for unit in runtime._LIVE_GAME_STATE.get("characters", [])
                if unit.alive
                and unit.owner_id == self.owner_id
                and unit is not self
                and unit.mp < unit.max_mp - 1e-6
            ]
            if allies:
                receiver = min(allies, key=lambda unit: (unit.mp / max(1.0, unit.max_mp), (unit.pos - self.pos).length_squared()))
                receiver.gain_mp(amount * CONDUIT_OVERFLOW_RATIO, "conduit_overflow")
                self.design_conduit_glow = 0.25
        # 充能师被动【能量过载】：期间同队充能效率 +80%（每获得 1 点 MP 额外 +0.8）
        if getattr(self, "design_overload_timer", 0.0) > 0:
            amount *= CHARGE_OVERLOAD_MP_MULT
        # 127 充能师【电容回流】：自身 MP 已满时，将后续 MP 暂存，
        # 每0.5秒由 update_chargemaster 统一转给MP比例最低的队友
        if self.job_name == CHARGE_MASTER_JOB_NAME:
            # 自身每获得1点MP同步积累1点能量充能（含随后被转移的溢出MP）
            self.add_charge_energy(amount)
            if (
                reason != "charge_overflow"
                and self.mp >= self.max_mp - 1e-6
            ):
                self.design_charge_overflow_pool += amount
                return
            space = max(0.0, self.max_mp - self.mp)
            if amount > space:
                self.mp = self.max_mp
                if reason != "charge_overflow":
                    self.design_charge_overflow_pool += (
                        amount - space
                    )
                return
            self.mp = clamp(
                self.mp + amount, 0.0, self.max_mp
            )
            return
        self.mp = clamp(self.mp + amount, 0.0, self.max_mp)

    def apply_slow(self, amount, duration):
        if self.control_immunity_timer > 0:
            return
        if self.is_sentinel():
            return
        if self.job_name == DREAMWEAVER_JOB_NAME:
            return
        if self.design_tide_link_active:
            duration *= 1.0 - TIDE_CC_REDUCTION
        self.slow_timer = max(self.slow_timer, duration)
        self.slow_factor = max(self.slow_factor, amount)

    def apply_stun(self, duration):
        if self.control_immunity_timer > 0 or self.job_name == DREAMWEAVER_JOB_NAME:
            return
        if self.design_tide_link_active:
            duration *= 1.0 - TIDE_CC_REDUCTION
        self.stun_timer = max(self.stun_timer, duration)
        if self.is_rampart_breaker():
            self.rampart_interrupt_charge()
        if self.is_scattergunner():
            self.scatter_interrupt_blast()

    def apply_root(self, duration):
        if self.control_immunity_timer > 0 or self.job_name == DREAMWEAVER_JOB_NAME:
            return
        if self.design_tide_link_active:
            duration *= 1.0 - TIDE_CC_REDUCTION
        self.root_timer = max(self.root_timer, duration)
        if self.is_rampart_breaker():
            self.rampart_interrupt_charge()
        if self.is_scattergunner():
            self.scatter_interrupt_blast()

    def try_pickup_weapon(self, weapon_orb):
        if not self.alive or not weapon_orb.alive or not self.can_pick_up_weapons():
            return False
        # 冷锋枪是绝影枪客的专属武器：绝影枪客拾取时不受「已持有武器」限制（立即化为枪意替换当前武器），
        # 其他角色不可拾取；普通武器仍需在未持有武器时才能拾取
        is_lancer_spear = weapon_orb.weapon_id == "ColdSpear" and self.job_name == PHANTOM_LANCER_JOB_NAME
        if self.held_weapon is not None and not is_lancer_spear:
            return False
        if (self.pos - weapon_orb.pos).length() > self.radius + weapon_orb.radius:
            return False
        # 冷锋枪是绝影枪客的专属武器：仅绝影枪客可拾取，其他角色无法捡起
        if weapon_orb.weapon_id == "ColdSpear" and self.job_name != PHANTOM_LANCER_JOB_NAME:
            return False
        weapon_def = WEAPON_DEFS[weapon_orb.weapon_id]
        self.held_weapon = {
            "weapon_id": weapon_orb.weapon_id,
            "ammo": weapon_def["ammo"],
            "cooldown": 0.0,
        }
        if self.job_name == "DesignRole91_phantom_lancer" and weapon_orb.weapon_id == "ColdSpear":
            self.phantom_lancer_spear_charges = 3
            self.clear_weapon()  # 冷锋枪立即化为枪意，普攻转为突刺
        weapon_orb.alive = False
        if self.config["mp_mode"] == "weapon_pickup":
            self.gain_mp(self.config["mp_rate"], "weapon_pickup")
        return True

    def clear_weapon(self):
        self.held_weapon = None

    def is_sparrow(self):
        return self.job_name == SPARROW_JOB_NAME

    def get_figure_variant(self):
        """当前角色小人造型需要使用的特殊外观形态。"""
        if self.job_name == QI_CULTIVATOR_JOB_NAME:
            return "white" if getattr(self, "design_qi_chengxin_active", False) else "black"
        if self.is_twin_mirror():
            return self.twin_mirror_form
        if self.is_sparrow() and self.design_sparrow_host_id is not None:
            return "sparrow_bird"
        return None

    def attach_sparrow_host(self, host, game_state=None):
        if not self.is_sparrow() or self.design_sparrow_host_id is not None:
            return
        if host is None or not getattr(host, "alive", False):
            return
        if getattr(host, "design_corrupted_blood", 0.0) > 0:
            return
        cost = min(host.max_hp * SPARROW_BLOOD_RATIO, max(0.0, host.hp - 1.0))
        if cost <= 0:
            return
        host.hp -= cost
        host.design_corrupted_blood = cost
        self.design_sparrow_host_id = host.id
        if game_state is not None:
            spawn_attack_impact(game_state, host.pos, SPARROW_BLOOD_COLOR, radius=16, thickness=2, burst_count=10)

    def get_sparrow_host(self, game_state):
        if self.design_sparrow_host_id is None or game_state is None:
            return None
        return next((c for c in game_state.get("characters", []) if c.id == self.design_sparrow_host_id and c.alive), None)

    def update_sparrow_host(self, dt, game_state):
        if not self.is_sparrow():
            return
        host = self.get_sparrow_host(game_state)
        if host is None:
            if self.design_sparrow_host_id is not None:
                self.design_sparrow_host_id = None
                self.design_sparrow_reattach_timer = SPARROW_REATTACH_DELAY
            if self.design_sparrow_reattach_timer > 0:
                self.design_sparrow_reattach_timer = max(0.0, self.design_sparrow_reattach_timer - dt)
            if self.design_sparrow_reattach_timer <= 0:
                allies = [
                    c for c in game_state.get("characters", [])
                    if c.alive and c.owner_id == self.owner_id and c is not self and getattr(c, "design_corrupted_blood", 0.0) <= 0
                ]
                if allies:
                    nearest = min(allies, key=lambda c: (c.pos - self.pos).length_squared())
                    self.attach_sparrow_host(nearest, game_state)
        else:
            # 附着中：雀影隐身挂机，位置跟随宿主（特效用）
            self.vel *= 0.0
            self.pos = pygame.Vector2(host.pos) + pygame.Vector2(0, -host.radius - 16)
            self.update_rect()

    def throw_potion(self, target, game_state=None):
        if (
            not self.alive
            or target is None
            or not getattr(target, "alive", False)
            or getattr(target, "design_banished", False)
        ):
            return
        roll = random.random()
        if roll < 0.34:
            target.design_potion_haste_timer = max(getattr(target, "design_potion_haste_timer", 0.0), POTION_HASTE_DURATION)
        elif roll < 0.67:
            if hasattr(target, "heal"):
                target.heal(target.max_hp * POTION_HEAL_RATIO)
        else:
            if hasattr(target, "add_true_shield"):
                target.add_true_shield(target.max_hp * POTION_SHIELD_RATIO)
        if game_state is not None:
            spawn_attack_impact(game_state, target.pos, ALCHEMIST_COLOR, radius=10, thickness=2, burst_count=6)

    def throw_potion_to_nearest_ally(self, game_state):
        allies = [
            c for c in game_state.get("characters", [])
            if c.alive
            and c.owner_id == self.owner_id
            and c is not self
            and not getattr(c, "design_banished", False)
        ]
        if not allies:
            return
        nearest = min(allies, key=lambda c: (c.pos - self.pos).length_squared())
        self.throw_potion(nearest, game_state)

    def is_soul_moth(self):
        return self.job_name == SOUL_MOTH_JOB_NAME

    def enter_soul_moth_form(self, game_state=None):
        if not self.is_soul_moth():
            return
        self.design_soul_moth_form = True
        self.design_soul_moth_timer = SOUL_MOTH_MOTH_DURATION
        self.design_soul_moth_soul = 0
        self.physical_resistance = float(SOUL_MOTH_FORM_PHYSICAL_RESISTANCE)
        if game_state is not None:
            spawn_attack_impact(game_state, self.pos, SOUL_MOTH_FORM_COLOR, radius=30, thickness=4, lifetime=0.3, burst_count=16)
            sparks = game_state.setdefault("spell_trail_particles", [])
            for spark_index in range(8):
                sparks.append(
                    SpellTrailParticle(
                        pygame.Vector2(self.pos),
                        SOUL_MOTH_FORM_COLOR if spark_index % 2 == 0 else (250, 236, 180),
                        velocity=random_unit_vector() * random.uniform(60.0, 160.0),
                        size=3,
                        lifetime=0.6,
                    )
                )

    def exit_soul_moth_form(self):
        if not self.is_soul_moth():
            return
        self.design_soul_moth_form = False
        self.design_soul_moth_timer = 0.0
        self.design_soul_moth_soul = 0
        self.physical_resistance = self._soul_moth_base_physical_resistance

    def take_damage(
        self,
        amount,
        source=None,
        damage_type="basic",
        game_state=None,
        count_on_damage_dealt=True,
        ignore_shields=False,
        ignore_equilibrium_thresholds=False,
        ignore_physical_resistance=False,
        blood_extra_shape_base=0.0,
        ignore_damage_reductions=False,
        force_floor=False,
    ):
        if not self.alive or amount <= 0:
            return 0.0
        if self.job_name == POWDER_KEG_JOB_NAME and getattr(self, "design_powder_dying", False):
            return 0.0
        if self.is_tiger() and getattr(self, "design_tiger_undying_timer", 0.0) > 0:
            self.hp = 1.0
            return 0.0
        xuanwu_bulwark_gained = False
        # 62 霜巫妖【命匣】：自身冻结等待复活期间免疫后续伤害
        if self.job_name == LICH_JOB_NAME and self.design_lich_self_pending:
            return 0.0
        # 75 星灵【虚化体质】：3 秒 100% 闪避期间免疫一切伤害
        if self.job_name == ASTRAL_JOB_NAME and self.design_astral_dodge_timer > 0:
            return 0.0
        # 地术师【岩石庇护】：受到伤害 30% 概率获得 2% 最大生命护盾
        if self.job_name == "Geomancer" and not str(damage_type).startswith("true_") and random.random() < GEOMANCER_SHELTER_CHANCE:
            self.true_shield = float(getattr(self, "true_shield", 0.0)) + self.max_hp * GEOMANCER_SHELTER_HP_RATIO
        if getattr(self, "boss_invuln_timer", 0.0) > 0:
            return 0.0
        if self.swordmaster_invuln_timer > 0 or self.smasher_leap_timer > 0 or self.valkyrie_dive_timer > 0 or self.design_untargetable_timer > 0:
            return 0.0
        if self.is_soul_moth() and self.design_soul_moth_form and not str(damage_type).startswith("true_") and random.random() < SOUL_MOTH_EVADE_CHANCE:
            if game_state is not None:
                spawn_damage_text(game_state, self, 0.0, text="蝶影", color=SOUL_MOTH_FORM_COLOR)
            return 0.0

        damage = amount
        # 擂台超时「强化」：攻击方造成伤害提升
        if source is not None and getattr(source, "overtime_damage_amp", 0.0) > 0:
            damage *= 1.0 + source.overtime_damage_amp
        is_true_damage = str(damage_type).startswith("true_")
        # 147 圣咏医师【圣咏领域】：在正常减伤/护盾前拆分30%入余音池，保留原始伤害类型
        if self.design_hymn_ally_timer > 0 and not self.design_hymn_settling and damage > 0:
            delayed = float(
                math.floor(damage * HYMN_DOMAIN_DELAY_RATIO + 1e-9)
            )
            if delayed > 0:
                damage -= delayed
                pool_type = str(damage_type or "design_spell_hymn_requiem")
                self.design_hymn_pool_by_type[pool_type] = (
                    float(self.design_hymn_pool_by_type.get(pool_type, 0.0))
                    + delayed
                )
                self.design_hymn_pool += delayed
                self.design_hymn_pool_flash = 0.32
                if game_state is not None:
                    spawn_damage_text(game_state, self, 0.0, text="余音 -%d" % round(delayed), color=HYMN_POOL_COLOR)
                    spawn_attack_impact(game_state, self.pos, HYMN_POOL_COLOR, radius=12, thickness=2, burst_count=5)
        # 58 虚空行者【黑洞坍缩】：技能期间自身所有减伤 +50%（受到伤害 ×0.5）
        if (
            self.job_name == VOIDWALKER_JOB_NAME
            and getattr(self, "design_voidwalker_blackhole_timer", 0.0) > 0
            and damage > 0
        ):
            damage *= VOIDWALKER_BLACKHOLE_SELF_DAMAGE_TAKEN_MULT
        # --- 玄血武者：伤害类型判定 / 输出增益 / 玄印玄溃形毁 ---
        _attacker = (
            source
            if isinstance(source, Character)
            else getattr(source, "owner", None)
            if source is not None
            else None
        )
        blood_source_is_artist = bool(
            _attacker is not None
            and getattr(_attacker, "job_name", None)
            == BLOODARTIST_JOB_NAME
        )
        if blood_source_is_artist and not _attacker.design_blood_fused:
            if (
                _attacker.blood_essence_value()
                >= _attacker.blood_essence_cap()
            ):
                _attacker.design_blood_fused = True
        if (
            self.job_name == BLOODARTIST_JOB_NAME
            and not self.design_blood_fused
            and self.blood_essence_value() >= self.blood_essence_cap()
        ):
            self.design_blood_fused = True
        blood_target_collapsed = self.is_blood_collapsed()
        if (
            not blood_target_collapsed
            and self.blood_mark_value() > 0
            and self.blood_mark_cap() > 0
            and self.blood_mark_value() >= self.blood_mark_cap()
        ):
            self.design_blood_collapse_timer = BLOOD_COLLAPSE_DURATION
            blood_target_collapsed = True
        blood_bypass_damage = 0.0
        blood_shape_consume = 0.0
        blood_shatter_bypass = False
        blood_protected = False
        dt_text_early = str(damage_type)
        early_basic_hit = (
            dt_text_early
            in {"basic", "basic_melee", "basic_ranged"}
            or dt_text_early.startswith("basic_")
            or dt_text_early.endswith("_basic")
            or dt_text_early.endswith("_basic_melee")
            or dt_text_early.startswith("weapon_")
        )
        if (
            damage > 0
            and blood_source_is_artist
            and early_basic_hit
        ):
            _attacker.gain_mp(
                BLOOD_MP_PER_BASIC_HIT, "blood_artist_basic_hit"
            )
        if (
            damage > 0
            and self.job_name == BLOODARTIST_JOB_NAME
        ):
            self.gain_mp(
                BLOOD_MP_ON_DAMAGED, "blood_artist_damaged"
            )
        if (
            damage > 0
            and blood_source_is_artist
            and getattr(_attacker, "design_blood_fused", False)
        ):
            damage *= 1.0 + BLOOD_FUSED_DAMAGE_BONUS
        forced_shape = (
            max(0.0, float(blood_extra_shape_base))
            * BLOOD_SHATTER_DAMAGE_MULT
        )
        if (
            forced_shape > 0
            and blood_source_is_artist
            and getattr(_attacker, "design_blood_fused", False)
        ):
            forced_shape *= 1.0 + BLOOD_FUSED_DAMAGE_BONUS
        normal_fraction = 1.0
        if damage > 0 and blood_source_is_artist:
            main_shape_fraction = (
                BLOOD_FUSED_SHATTER_RATIO
                if blood_target_collapsed
                else 0.0
            )
            normal_fraction = 1.0 - main_shape_fraction
            pre_definition_total = (
                normal_fraction
                + main_shape_fraction * BLOOD_SHATTER_DAMAGE_MULT
            )
            execute = (
                self.hp < self.max_hp * BLOOD_EXECUTE_HP_RATIO
                and self.blood_mark_value() > 0
            )
            shape = (
                damage
                * main_shape_fraction
                * BLOOD_SHATTER_DAMAGE_MULT
            )
            if execute:
                shape += (
                    damage
                    * BLOOD_SHATTER_EXECUTE_RATIO
                    * BLOOD_SHATTER_DAMAGE_MULT
                    * pre_definition_total
                )
            shape += forced_shape
            blood_bypass_damage = shape
            damage *= normal_fraction
        elif (
            damage > 0
            and blood_target_collapsed
            and _attacker is not None
            and _attacker.owner_id != self.owner_id
            and game_state is not None
        ):
            has_ally_blood_artist = False
            for _ally in game_state.get("characters", []):
                if (
                    _ally.alive
                    and _ally.owner_id == _attacker.owner_id
                    and getattr(_ally, "job_name", None)
                    == BLOODARTIST_JOB_NAME
                ):
                    has_ally_blood_artist = True
                    break
            if has_ally_blood_artist:
                blood_bypass_damage = (
                    damage
                    * BLOOD_ALLY_SHATTER_RATIO
                    * BLOOD_SHATTER_DAMAGE_MULT
                )
        elif forced_shape > 0:
            blood_bypass_damage = forced_shape
        blood_shape_consume = float(
            math.floor(blood_bypass_damage)
        )
        if getattr(self, "envy_fortress", False) and damage > 0:
            damage *= 1.0 - GRUDGE_FORT_REDUCTION
        if getattr(self, "prelate_bless", False) and damage > 0:
            damage *= 1.0 - PRELATE_FORT_REDUCTION
        if getattr(self, "hammer_faction_reduction", 0.0) > 0 and damage > 0:
            damage *= 1.0 - self.hammer_faction_reduction
        if getattr(self, "prelate_lone_buff", False) and damage > 0:
            damage *= 1.0 - PRELATE_LONE_REDUCTION
        if (
            self.design_tide_link_active
            and not self._tide_share
            and damage > 0
        ):
            damage *= 1.0 - TIDE_LINK_DAMAGE_REDUCTION
        if self.design_tide_link_active and not self._tide_share and damage > 0 and game_state is not None:
            members = [m for m in game_state.get("characters", []) if m.alive and getattr(m, "design_tide_link_active", False)]
            if len(members) >= 2:
                share = damage / len(members)
                for member in members:
                    member._tide_share = True
                    member.take_damage(share, source=source, damage_type=damage_type, game_state=game_state)
                    member._tide_share = False
                hub_id = self.design_tide_hub_id
                if hub_id is not None:
                    hub_char = next((c for c in game_state.get("characters", []) if c.id == hub_id), None)
                    if hub_char is not None and getattr(hub_char, "alive", False):
                        hub_char.gain_mp_scaled(damage * TIDE_MP_RATIO, "tide_share")
                return amount
        if self.job_name == "DesignRole91_phantom_lancer" and self.vel.length() > 30.0 and not is_true_damage:
            damage *= 0.88
        # 队友增益互联（112-114）：旗区减伤/掩护减伤/狂野加重/协同与集火增伤/旗区吸血
        src_char = None
        if isinstance(source, Character):
            src_char = source
        elif hasattr(source, "owner") and isinstance(source.owner, Character):
            src_char = source.owner
        if not is_true_damage:
            if self.job_name == ARCHITECT_JOB_NAME and damage > 0:
                construct_buff = self.get_architect_buff_count(game_state)
                if construct_buff > 0:
                    damage *= max(
                        0.0,
                        1.0 - DESIGN_CONSTRUCT_DAMAGE_REDUCTION_PER * construct_buff,
                    )
            if self.design_banner_zone_timer > 0:
                damage *= 1.0 - BANNER_REDUCTION
            if self.design_protect_timer > 0:
                damage *= 1.0 - SQUAD_PROTECT_REDUCTION
            if self.design_wild_brew_timer > 0:
                damage *= 1.0 + WILD_BREW_PENALTY
            if self.design_corrupted_blood > 0 and str(damage_type).startswith("design_spell_"):
                damage *= 1.0 - SPARROW_SPELL_REDUCTION
        # 146 誓盾守卫：护盾20% + 誓约层数2%/层 + 自保40% 的减伤按加法叠加（含真实伤害）
        if (
            self.job_name == OATHWARDEN_JOB_NAME
            and damage > 0
            and not ignore_damage_reductions
        ):
            total_reduction = 0.0
            if self.true_shield > 0:
                total_reduction += OATH_SHIELD_REDUCTION
            total_reduction += OATH_STACK_REDUCTION * min(
                OATH_STACK_MAX, int(self.design_oath_stacks)
            )
            if self.design_oath_solo_timer > 0:
                total_reduction += OATH_SOLO_REDUCTION
            if total_reduction > 0:
                damage *= max(0.0, 1.0 - total_reduction)
        # 148 双相刺影【影相】：脆皮代价 —— 受到的所有伤害 +6%（含真实伤害；双相共振期间免疫）
        if (
            self.job_name == TWINSHADE_JOB_NAME
            and self.design_twin_pose == "shadow"
            and self.design_twin_resonance_timer <= 0
            and damage > 0
        ):
            damage *= 1.0 + TWINSHADE_SHADOW_DAMAGE_TAKEN
        if src_char is not None and src_char.owner_id != self.owner_id:
            if self.design_squad_mark_timer > 0 and self.design_squad_mark_owner_id == src_char.owner_id:
                friends = max(1, sum(1 for c in game_state.get("characters", []) if c.alive and c.owner_id == src_char.owner_id))
                damage *= 1.0 + min(SQUAD_MARK_BONUS_CAP, friends * SQUAD_MARK_BONUS_PER_FRIEND)
            if self.design_squad_primary_timer > 0 and self.design_squad_primary_owner_id == src_char.owner_id:
                damage *= 1.0 + SQUAD_FOCUS_BONUS
            if getattr(src_char, "design_banner_lifesteal_timer", 0.0) > 0 and damage > 0:
                src_char.heal(damage * BANNER_LIFESTEAL)
            if src_char.design_meta.get("role_num") == 119 and damage > 0:
                curse_lifesteal = BLOODSUCKER_CURSE_LIFESTEAL_PER * min(BLOODSUCKER_CURSE_MAX, getattr(self, "design_blood_curse", 0))
                lifesteal_rate = BLOODSUCKER_LIFESTEAL_RATIO + curse_lifesteal
                if getattr(src_char, "design_blood_feast_timer", 0.0) > 0:
                    lifesteal_rate *= BLOODSUCKER_FEAST_LIFESTEAL_MULT
                src_char.heal(damage * lifesteal_rate)
            if self.design_kenshi_mark > 0 and src_char.design_meta.get("role_num") == 120:
                damage *= 1.0 + KENSHI_MARK_DAMAGE_PER * min(KENSHI_MARK_MAX, self.design_kenshi_mark)
        # 147 圣咏医师：合唱共鸣提升自身法伤；圣咏领域提升全体友方所有伤害
        if src_char is not None:
            domain_bonus = (
                HYMN_DOMAIN_DAMAGE_BONUS
                if getattr(src_char, "design_hymn_ally_timer", 0.0) > 0
                else 0.0
            )
            attack_type_text = str(damage_type)
            hymn_spell = (
                src_char.job_name == HYMN_JOB_NAME
                and not is_true_damage
                and (
                    "spell" in attack_type_text
                    or "magic" in attack_type_text
                )
            )
            if hymn_spell:
                choir_bonus = (
                    src_char.hymn_heal_multiplier(game_state) - 1.0
                )
                total_bonus = choir_bonus + domain_bonus
                if total_bonus != 0:
                    damage *= 1.0 + total_bonus
                if game_state is not None:
                    spawn_attack_impact(
                        game_state, self.pos, (232, 244, 255),
                        radius=10, thickness=2, burst_count=6,
                    )
            elif domain_bonus:
                damage *= 1.0 + domain_bonus
            # 148 双相刺影【刃相/共振】：每层刃痕使自身对其物理伤害+4%；影相非共振不生效
            if (
                getattr(self, "design_twin_blade_marks", 0) > 0
                and src_char.job_name == TWINSHADE_JOB_NAME
                and src_char.twin_blade_active()
                and getattr(src_char, "owner_id", None) == getattr(self, "design_twin_blade_mark_owner_id", None)
                and "physical" in str(damage_type)
            ):
                damage *= 1.0 + TWINSHADE_MARK_BONUS_PER_STACK * min(TWINSHADE_MARK_MAX, self.design_twin_blade_marks)
            # 双相刺影的物理伤害在护盾前取整，保证每次斩击/普攻都是整数伤害
            if (
                src_char.job_name == TWINSHADE_JOB_NAME
                and "physical" in str(damage_type)
            ):
                damage = float(math.floor(damage + 1e-9))
            # 145 断界剑豪【刃痕】：每层使自身对该目标的普攻伤害 +7%（仅普攻）
            if (
                getattr(self, "design_rift_marks", 0) > 0
                and src_char.design_meta.get("role_num") == 145
                and "basic" in str(damage_type)
            ):
                damage *= 1.0 + RIFTBLADE_MARK_DAMAGE_PER * min(RIFTBLADE_MARK_MAX, self.design_rift_marks)
        if self.job_name == KENSHI_JOB_NAME and damage > 0 and src_char is not None and src_char.owner_id != self.owner_id and self.design_kenshi_counter_cd <= 0:
            self.design_kenshi_counter_cd = KENSHI_COUNTER_CD
            away = self.pos - src_char.pos
            if away.length_squared() > 0:
                self.pos += away.normalize() * KENSHI_COUNTER_JUMP
                self.pos.x = clamp(self.pos.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
                self.pos.y = clamp(self.pos.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
                self.update_rect()
            counter_dealt = src_char.take_damage(
                self.base_attack_damage
                * KENSHI_COUNTER_ATTACK_RATIO,
                source=self,
                damage_type="design_physical_kenshi_counter",
                game_state=game_state,
            )
            if counter_dealt > 0:
                apply_kenshi_mark(self, src_char, 1, game_state)
            self.gain_mp_scaled(KENSHI_COUNTER_MP, "kenshi_counter")
            spawn_attack_impact(game_state, src_char.pos, KENSHI_COLOR, radius=12, thickness=2, burst_count=8)
        source_character = None
        if isinstance(source, Character):
            source_character = source
        elif hasattr(source, "owner") and isinstance(source.owner, Character):
            source_character = source.owner
        # 143 复活团队增伤：友方在复活辅助后3秒内造成的所有伤害 +10%。
        if (
            source_character is not None
            and getattr(source_character, "design_rites_team_buff_timer", 0.0) > 0
        ):
            damage *= 1.0 + RESURGENT_TEAM_DAMAGE_BONUS
        # 143 第五次复活后自身受到的所有伤害永久 -80%（含真实伤害、在护盾前结算）。
        if self.design_rites_reduction > 0 and not ignore_damage_reductions:
            damage *= max(0.0, 1.0 - self.design_rites_reduction)
        damage_kind = get_damage_kind(damage_type, source_character)
        if (
            source_character is not None
            and source_character.job_name == CHARGE_MASTER_JOB_NAME
            and float(
                getattr(source_character, "design_overload_timer", 0.0)
            )
            > 0.0
            and damage_kind == DAMAGE_KIND_SPELL
            and damage > 0
        ):
            dt_text = str(damage_type)
            is_basic = (
                dt_text in {"basic", "basic_melee", "basic_ranged"}
                or dt_text.startswith("basic_")
                or dt_text.endswith("_basic")
                or dt_text.endswith("_basic_melee")
                or dt_text.startswith("weapon_")
            )
            if not is_basic:
                damage *= (
                    1.0 + CHARGE_OVERLOAD_SELF_DAMAGE_BONUS
                )
        # 嫉妒主教：记录本/复仇记录的增伤与减伤、敌方技能伤害统计
        if source_character is not None and damage > 0:
            record_stacks = min(
                PRELATE_RECORD_MAX,
                int(
                    getattr(
                        source_character,
                        "prelate_record_stacks",
                        0,
                    )
                ),
            )
            if (
                record_stacks <= 0
                and int(getattr(source_character, "envy_notebook", 0))
                > 0
                and game_state is not None
                and any(
                    c.alive
                    and c.job_name == PRELATE_JOB_NAME
                    and c.owner_id != source_character.owner_id
                    for c in game_state.get("characters", [])
                )
            ):
                record_stacks = min(
                    PRELATE_RECORD_MAX,
                    int(source_character.envy_notebook),
                )
            if record_stacks > 0:
                damage *= max(
                    0.0,
                    1.0
                    - PRELATE_RECORD_DAMAGE_REDUCTION_PER
                    * record_stacks,
                )
            if source_character.job_name == PRELATE_JOB_NAME:
                memory_stacks = min(
                    PRELATE_MEMORY_MAX,
                    max(
                        int(
                            getattr(
                                source_character,
                                "prelate_memory_stacks",
                                0,
                            )
                        ),
                        int(
                            getattr(
                                source_character,
                                "grudge_memories",
                                0,
                            )
                        ),
                    ),
                )
                if memory_stacks > 0:
                    damage *= 1.0 + (
                        PRELATE_MEMORY_DAMAGE_BONUS_PER
                        * memory_stacks
                    )
            if (
                source_character.owner_id != self.owner_id
                and damage > 0
            ):
                dt_text = str(damage_type)
                is_basic = (
                    dt_text in {"basic", "basic_melee", "basic_ranged"}
                    or dt_text.startswith("basic_")
                    or dt_text.endswith("_basic")
                    or dt_text.endswith("_basic_melee")
                    or dt_text.startswith("weapon_")
                )
                if not is_basic:
                    source_character.prelate_skill_harm = (
                        float(
                            getattr(
                                source_character,
                                "prelate_skill_harm",
                                0.0,
                            )
                        )
                        + damage
                    )
        if self.job_name == PRELATE_JOB_NAME and damage > 0:
            memory_stacks = min(
                PRELATE_MEMORY_MAX,
                max(
                    int(getattr(self, "prelate_memory_stacks", 0)),
                    int(getattr(self, "grudge_memories", 0)),
                ),
            )
            if memory_stacks > 0:
                damage *= max(
                    0.0,
                    1.0
                    - PRELATE_MEMORY_DAMAGE_REDUCTION_PER
                    * memory_stacks,
                )
        # 73 光启者【耀眼】：攻击光启者的敌人，普攻有 50% 概率完全无效
        if self.job_name == ILLUMINATOR_JOB_NAME and damage > 0:
            dt_text = str(damage_type)
            basic_attack = (
                dt_text in {"basic", "basic_melee", "basic_ranged"}
                or dt_text.endswith("_basic")
                or dt_text.endswith("_basic_melee")
                or dt_text.startswith("weapon_")
            )
            attacker_is_enemy = (
                source_character is None
                or (source_character is not self and source_character.owner_id != self.owner_id)
            )
            if basic_attack and attacker_is_enemy and random.random() < ILLUMINATOR_DAZZLE_CHANCE:
                if game_state is not None:
                    spawn_damage_text(
                        game_state, self, 0.0, text="耀眼·无效",
                        color=ILLUMINATOR_DAZZLE_COLOR,
                    )
                return 0.0
        # 63 行刑官【处刑者 / 斩杀】：由行刑官造成的全部伤害加成
        if (
            source_character is not None
            and source_character is not self
            and source_character.job_name == EXECUTIONER_JOB_NAME
            and damage > 0
        ):
            if 0.0 < self.hp < self.max_hp * EXECUTIONER_LOW_HP_THRESHOLD:
                damage *= 1.0 + EXECUTIONER_LOW_HP_DAMAGE_BONUS
            if getattr(source_character, "design_execute_buff_timer", 0.0) > 0:
                damage *= 1.0 + EXECUTIONER_EXECUTE_BUFF_DAMAGE_BONUS
        if self.is_sunfire_blademaster() and source_character is not self:
            if self.sunfire_invuln_timer > 0:
                return 0.0
            if self.sunfire_evasion_timer > 0 and random.random() < SUNFIRE_EVADE_CHANCE:
                return 0.0
        # 143 不死葬仪者：复活后 1 秒无敌
        if self.design_rites_invuln_timer > 0:
            return 0.0
        # 61 浪人【心眼】：每 5 秒获得 1 秒免疫所有伤害
        if self.design_ronin_invuln_timer > 0:
            return 0.0
        # 133 赤刃血姬【狂血二连】：75% 物理闪避（仅物理伤害；法术/真伤照常承受）
        if (
            self.job_name == CRIMSON_JOB_NAME
            and self.design_crimson_frenzy_timer > 0
            and damage_kind == DAMAGE_KIND_PHYSICAL
            and source_character is not self
            and random.random() < CRIMSON_FRENZY_DODGE_CHANCE
        ):
            if game_state is not None:
                spawn_damage_text(game_state, self, 0.0, text="闪", color=CRIMSON_HILITE_COLOR)
            return 0.0
        if source_character is not None and source_character.owner_id == self.owner_id:
            pass
        elif self.job_name == MARTIAL_ARTIST_JOB_NAME and random.random() < MARTIAL_DODGE_CHANCE:
            # 67 武神【闪避本能】：完全闪避，并蓄力使下一次普攻伤害 +50%
            self.design_crit_multiplier = max(
                1.0, self.design_crit_multiplier, 1.0 + MARTIAL_COUNTER_DAMAGE_BONUS
            )
            if game_state is not None:
                spawn_damage_text(game_state, self, 0.0, text="闪", color=MARTIAL_COUNTER_COLOR)
                spawn_attack_impact(
                    game_state, self.pos, MARTIAL_COUNTER_COLOR,
                    radius=14, thickness=2, burst_count=6,
                )
            return 0.0
        if self.is_xuanwu() and self.design_shell_guard_cooldown <= 0:
            self.design_shell_hit_counter += 1
            if self.design_shell_hit_counter >= XUANWU_SHELL_GUARD_INTERVAL:
                self.design_shell_hit_counter = 0
                if self.design_shell_stacks >= XUANWU_SHELL_GUARD_COST:
                    self.consume_shells(XUANWU_SHELL_GUARD_COST, game_state)
                    self.design_shell_guard_cooldown = XUANWU_SHELL_GUARD_COOLDOWN
                    if game_state is not None:
                        spawn_damage_text(game_state, self, 0.0, text="玄甲守", color=XUANWU_SHELL_COLOR)
                    return 0.0
        if self.job_name == POWDER_KEG_JOB_NAME:
            damage_text = str(damage_type).lower()
            is_fire_damage = (
                "firearm" not in damage_text
                and any(
                    token in damage_text
                    for token in (
                        "fire", "flame", "burn", "dragon_breath", "hellcharge",
                        "lava", "magma", "ember", "ignite", "scorch", "pyro",
                    )
                )
            )
            if is_fire_damage:
                if game_state is not None:
                    self.powder_keg_detonate(game_state)
                return 0.0
        # 50 元素使【电形态】：每次受到攻击对攻击来源造成 40% 攻击力伤害。
        # 放在护盾吸收前：即使本次伤害被护盾完全吸收，被攻击这一事实仍会触发反击。
        if (
            damage > 0
            and self.is_elementalist()
            and self.design_element_mode == "electric"
            and source_character is not None
            and source_character is not self
            and source_character.owner_id != self.owner_id
            and source_character.alive
        ):
            dt_str = str(damage_type)
            if not any(
                token in dt_str
                for token in ("elementalist_shock", "burn", "poison", "bleed", "tick", "thorn")
            ):
                shock_damage = self.get_current_basic_damage() * ELEMENTALIST_ELECTRIC_REFLECT_RATIO
                source_character.take_damage(
                    shock_damage, source=self,
                    damage_type="design_spell_elementalist_shock",
                    game_state=game_state,
                )
        # 53 哨兵【防御支架】：每 5 秒抵挡 2 次远程普攻（放在护盾与减伤结算前）
        if (
            damage > 0
            and self.is_sentinel()
            and self.design_sentinel_block_charges > 0
            and self.is_ranged_basic_attack_source(source_character, damage_type)
        ):
            self.design_sentinel_block_charges -= 1
            if game_state is not None:
                spawn_damage_text(game_state, self, 0.0, text="格挡", color=SENTINEL_GUARD_COLOR)
                spawn_attack_impact(
                    game_state, self.pos, SENTINEL_GUARD_COLOR,
                    radius=14, thickness=2, burst_count=6,
                )
            return 0.0
        if self.bloodwraith_shield_hp > 0:
            absorbed = min(self.bloodwraith_shield_hp, damage)
            self.bloodwraith_shield_hp -= absorbed
            damage -= absorbed
            if damage <= 0:
                return 0.0
        # 163 三相咒士【寒冷】：每层使受到伤害 +2%（最多 5 层 +10%）
        if self.design_cold_stacks > 0 and not ignore_damage_reductions:
            damage *= 1.0 + self.triad_cold_reduction()
        # 闯关模式【铁壁】增益：受到伤害降低
        if self.campaign_armor > 0 and not is_true_damage:
            damage *= (1.0 - self.campaign_armor)
        # 164 罪业术士【癫狂】：双抗 +100%（受到伤害减半）
        if self.is_hex_warlock() and self.hex_frenzied() and not is_true_damage:
            damage *= HEX_FRENZY_TAKEN_RATIO
        # 161 傀儡祭司【牵丝】：每具存活尸偶 -8% 受伤（上限 -32%），所有伤害
        if self.is_necropuppeteer() and damage > 0 and not ignore_damage_reductions:
            reduce_ratio = self.puppet_reduction(game_state)
            if reduce_ratio > 0:
                damage *= max(0.0, 1.0 - reduce_ratio)
        # 160 地脉守望【岩甲】：每 100 点护盾 -4% 伤害（上限 -20%），需在护盾吸收前生效
        if self.is_leywarden() and damage > 0 and not ignore_damage_reductions:
            armor = self.ley_armor_reduction()
            if armor > 0:
                damage *= max(0.0, 1.0 - armor)
        # 52 守墓人：自身 200 距离内每有 1 块墓碑，受到的法术伤害 -2%
        if (
            self.is_gravekeeper()
            and damage_kind == DAMAGE_KIND_SPELL
            and not is_true_damage
            and game_state is not None
            and damage > 0
        ):
            tombstone_count = self.count_gravekeeper_tombstones(
                game_state, GRAVEKEEPER_TOMBSTONE_SPELL_RANGE,
            )
            if tombstone_count > 0:
                damage *= max(0.0, 1.0 - tombstone_count * GRAVEKEEPER_TOMBSTONE_SPELL_REDUCTION)
        # 60 巨石魔【坚硬护甲】：每层使受到伤害 -1（在护盾吸收前结算）
        if (
            self.job_name == GOLEM_JOB_NAME
            and damage > 0
            and getattr(self, "design_golem_armor_stacks", 0) > 0
        ):
            damage = max(
                0.0,
                damage
                - float(self.design_golem_armor_stacks)
                * GOLEM_ARMOR_DAMAGE_REDUCTION_PER_STACK,
            )
        # 142 审判悬剑者：悬剑/审判残留易伤（加法叠加），以及加速审判的自身增伤。
        # 易伤在护盾吸收前结算；首次命中时悬剑尚未挂上，因此首击不吃悬剑10%。
        verdict_vuln_bonus = float(
            getattr(self, "design_damocles_residual_bonus", 0.0)
        )
        if self.design_damocles_timer > 0:
            verdict_vuln_bonus += VERDICT_MARK_VULN_BONUS
        verdict_damage_modified = verdict_vuln_bonus > 0
        if verdict_vuln_bonus > 0:
            damage *= 1.0 + verdict_vuln_bonus
        if (
            source_character is not None
            and getattr(source_character, "job_name", None) == VERDICT_JOB_NAME
            and getattr(source_character, "design_verdict_timer", 0.0) > 0
            and getattr(source_character, "design_verdict_target_id", None) == self.id
        ):
            damage *= 1.0 + VERDICT_HASTE_DAMAGE_BONUS
            verdict_damage_modified = True
        if (
            damage > 0
            and source_character is not None
            and getattr(source_character, "job_name", None) == VERDICT_JOB_NAME
            and getattr(source_character, "owner_id", None) != self.owner_id
            and self.design_damocles_timer <= 0
            and not self.design_damocles_armed
            and not self.design_damocles_failed
        ):
            # 首次造成伤害即挂剑；此时尚未挂剑，所以本次伤害不吃悬剑10%。
            # 若本次伤害被护盾完全吸收，剑仍会挂上，但不会产生阈值进度。
            self.arm_damocles(source_character, game_state)
        # 142 的伤害向下取整需在护盾吸收前完成，避免护盾吃掉小数伤害。
        if verdict_damage_modified or (
            source_character is not None
            and getattr(source_character, "job_name", None) == VERDICT_JOB_NAME
        ):
            damage = float(math.floor(damage))
        # 165 涌泉祭司【甘泉减伤】：护盾前结算，所有伤害-30%（不可叠加）
        if (
            float(getattr(self, "design_spring_guard_timer", 0.0)) > 0
            and not ignore_damage_reductions
        ):
            damage *= max(0.0, 1.0 - SPRING_SURGE_GUARD_REDUCTION)
        # 143 葬仪护盾：主动技能提供的可叠加限时护盾，优先于其他护盾吸收。
        if self.design_rites_shield_hp > 0 and not ignore_shields:
            absorbed = min(self.design_rites_shield_hp, damage)
            self.design_rites_shield_hp -= absorbed
            self.true_shield = max(
                0.0,
                float(getattr(self, "true_shield", 0.0)) - absorbed,
            )
            damage -= absorbed
            if damage <= 0:
                return 0.0
        if self.true_shield > 0 and not ignore_shields:
            if self.design_lich_deep_frozen and self.design_lich_deep_shield_hp > 0:
                # 62 霜巫妖【命匣】：深度冰冻护盾优先吸收；护盾耗尽则队友立刻死亡
                absorbed = min(self.true_shield, self.design_lich_deep_shield_hp, damage)
                self.true_shield -= absorbed
                self.design_lich_deep_shield_hp -= absorbed
                damage -= absorbed
                if absorbed > 0 and self.is_resonance_chanter():
                    self.resonance_consume_shield_heal(absorbed)
                if self.design_lich_deep_shield_hp <= 1e-9:
                    self.design_lich_deep_shield_hp = 0.0
                    self.design_lich_deep_frozen = False
                    self.freeze_timer = 0.0
                    self.stun_timer = 0.0
                    self.hp = 1.0
                    self.take_damage(
                        self.max_hp * 10.0 + 100.0,
                        source=source_character,
                        damage_type="true_lich_deep_freeze_break",
                        game_state=game_state,
                        ignore_shields=True,
                        count_on_damage_dealt=False,
                    )
                    return 0.0
                if damage <= 0:
                    return 0.0
            else:
                absorbed = min(self.true_shield, damage)
                self.true_shield -= absorbed
                damage -= absorbed
            # 149 共鸣咏者【同频】：每消耗 1 点共鸣护盾回复 0.4 生命（仅共鸣护盾）
            if absorbed > 0 and self.is_resonance_chanter():
                self.resonance_consume_shield_heal(absorbed)
                if damage <= 0:
                    return 0.0
        if self.bloodwraith_shield_hp > 0 and not ignore_shields:
            absorbed = min(self.bloodwraith_shield_hp, damage)
            self.bloodwraith_shield_hp -= absorbed
            damage -= absorbed
            if damage <= 0:
                return 0.0
        if self.is_sea_sage() and self.sea_tide_shield_hp > 0 and not ignore_shields:
            absorbed = min(self.sea_tide_shield_hp, damage)
            self.sea_tide_shield_hp -= absorbed
            damage -= absorbed
            if damage <= 0:
                return 0.0
        if self.is_phoenix() and self.design_phoenix_egg_timer > 0 and self.design_phoenix_egg_shield > 0 and not ignore_shields:
            absorbed = min(self.design_phoenix_egg_shield, damage)
            self.design_phoenix_egg_shield -= absorbed
            damage -= absorbed
            if damage <= 0:
                return 0.0
        if self.is_xuanwu() and self.design_xuan_bulwark_shield > 0 and not ignore_shields:
            if not xuanwu_bulwark_gained:
                self.add_shell(1)
                xuanwu_bulwark_gained = True
            absorbed = min(self.design_xuan_bulwark_shield, damage)
            self.design_xuan_bulwark_shield -= absorbed
            damage -= absorbed
            if self.design_xuan_bulwark_shield <= 0 and not self.design_xuan_bulwark_broken_triggered:
                self.design_xuan_bulwark_broken_triggered = True
                self.xuanwu_bulwark_burst(game_state)
            if damage <= 0:
                return 0.0
        if self.guard_timer > 0 and not is_true_damage:
            damage *= 1.0 - KNIGHT_DAMAGE_REDUCTION
        if self.gladiator_duel_timer > 0 and not is_true_damage:
            damage *= 1.0 - GLADIATOR_DAMAGE_REDUCTION
        if self.design_damage_reduction > 0 and not is_true_damage:
            damage *= max(0.0, 1.0 - self.design_damage_reduction)
        # 127 充能师【能量过载】：激活期间自身受伤 -10%
        if self.job_name == CHARGE_MASTER_JOB_NAME and self.design_overload_timer > 0 and not is_true_damage:
            damage *= max(0.0, 1.0 - CHARGE_OVERLOAD_SELF_REDUCTION)
        # 134 曦光祭司【曦光祝祷】：受疗友方 3 秒内受到伤害 -10%
        if self.design_dawn_shelter_timer > 0 and not is_true_damage:
            damage *= max(0.0, 1.0 - RAINMENDER_SHELTER_RATIO)
        # 135 涟泉巫女【蓄势涟泉】：受疗友方 3 秒内受到伤害 -15%
        if self.design_ripple_guard_timer > 0:
            damage *= max(0.0, 1.0 - RIPPLE_ULT_REDUCTION)
        # 152 碎墙力士【蛮力】：每层受到所有伤害 -4%
        if self.is_rampart_breaker() and self.design_rampart_rage > 0 and not ignore_damage_reductions:
            damage *= max(0.0, 1.0 - self.design_rampart_rage * RAMPART_RAGE_REDUCTION_PER)
        # 152 碎墙力士【蛮力】：每层造成所有伤害 +6%
        if (
            source_character is not None
            and source_character.is_rampart_breaker()
            and source_character.design_rampart_rage > 0
        ):
            damage *= source_character.rampart_damage_multiplier()
        # 151 星痕突骑【越星】：每层星势使受到伤害 -2%
        if (
            self.is_star_piercer()
            and self.design_star_momentum > 0
            and not is_true_damage
        ):
            damage *= max(
                0.0,
                1.0
                - self.design_star_momentum
                * STAR_MOMENTUM_REDUCTION_PER,
            )
        # 151 星痕突骑【星痕】：每层使该目标受到星痕突骑的伤害 +5%
        if source_character is not None and source_character.is_star_piercer() and self.design_star_mark > 0 and not is_true_damage:
            damage *= 1.0 + STAR_MARK_TAKEN_PER * self.design_star_mark
        # 151 星痕突骑【星痕弱化】：受到所有伤害 +15%
        if self.design_star_weaken_timer > 0 and not is_true_damage:
            damage *= 1.0 + STAR_PIERCE_WEAKEN_BONUS
        # 157 弹药中继师：装填期受到所有伤害 -20%
        if self.is_ammo_relay() and self.design_ammo_state:
            damage *= max(0.0, 1.0 - AMMO_STANCE_REDUCTION)
        # 159 针刺游骑【闪身】：冷却就绪时完全闪避该次伤害并位移
        if self.is_needle_runner() and damage > 0:
            source_pos = source_character.pos if source_character is not None else None
            if self.needle_try_dodge(source_pos, game_state):
                if game_state is not None:
                    spawn_attack_impact(game_state, self.pos, NEEDLE_COLOR, radius=16, thickness=2, burst_count=8)
                return 0.0
        # 159 针刺游骑：闪身后的短暂无敌
        if self.design_needle_invuln > 0:
            return 0.0
        # 150 电弧织者：电能环持续期间自身受到的所有伤害 -40%
        if self.is_arcweaver() and self.design_arc_ring_timer > 0:
            damage *= max(0.0, 1.0 - ARC_RING_SELF_REDUCTION)
        if self.faction_bonus.get("reduction", 0.0) > 0 and not is_true_damage:
            damage *= max(0.0, 1.0 - self.faction_bonus["reduction"])
        if (
            self.job_name == LOYAL_JOB_NAME
            and self.loyal_tattoo_stacks > 0
            and not is_true_damage
        ):
            damage *= max(
                0.0,
                1.0
                - LOYAL_TATTOO_REDUCTION_PER
                * min(
                    LOYAL_TATTOO_MAX,
                    self.loyal_tattoo_stacks,
                ),
            )
        if self.soul_fire > 0 and not is_true_damage:
            damage *= max(0.0, 1.0 - self.soul_fire * SOUL_FIRE_REDUCTION_PER)
        if self.soul_fire_luck_timer > 0 and not is_true_damage:
            damage *= max(0.0, 1.0 - ZASHIKI_LUCK_RESIST_BONUS)
        if self.job_name == ENVY_JOB_NAME and self.anger > 0 and not is_true_damage:
            damage *= max(0.0, 1.0 - self.anger * ENVY_ANGER_REDUCTION_PER)
        if self.job_name == ENVY_JOB_NAME and self.envy_cast_type == "liquidation" and self.envy_charge_timer > 0 and not is_true_damage:
            damage *= 1.0 - ENVY_LIQUIDATION_REDUCTION
        if self.job_name == "Behemoth" and self.behemoth_stone_stacks > 0 and not is_true_damage:
            damage *= max(0.82, 1.0 - self.behemoth_stone_stacks * BEHEMOTH_STONE_DAMAGE_REDUCTION)
        # 【圣辉誓约】：每层减伤 2%（无硬性下限）
        if self.is_paladin() and self.paladin_holy_stacks > 0 and not is_true_damage:
            damage *= max(0.2, 1.0 - self.paladin_holy_stacks * PALADIN_HOLY_REDUCTION)
        if self.is_sea_sage() and not is_true_damage and self.sea_tide_reduction_timers:
            damage *= max(0.0, 1.0 - min(SEA_SAGE_REDUCTION_MAX_STACKS, len(self.sea_tide_reduction_timers)) * SEA_SAGE_REDUCTION_PER_STACK)
        if self.hex_curse_timer > 0:
            damage *= HEX_CURSE_DAMAGE_AMP
        if self.sleep_timer > 0:
            damage *= DESIGN_SLEEP_WAKE_MULTIPLIER
            self.sleep_timer = 0.0
            self.stun_timer = 0.0
        if self.is_sunfire_blademaster() and self.sunfire_damage_reduction_stacks > 0:
            damage *= max(0.0, 1.0 - SUNFIRE_DAMAGE_REDUCTION_PER_STACK * self.sunfire_damage_reduction_stacks)
        # 97 均衡判官【绝对均等】：效果期间受到的所有伤害提升25%（含真实伤害）
        if self.equilibrium_absolute_timer > 0:
            damage *= EQUILIBRIUM_ABSOLUTE_DAMAGE_AMP
        if damage_kind == DAMAGE_KIND_PHYSICAL:
            if not ignore_physical_resistance and not blood_shatter_bypass:
                damage *= self.physical_resistance
            # ignore_physical_resistance=True：无视物理抵抗，默认按物理抵抗 1（全额结算）
            if self.is_windstorm_fox() and self.windstorm_physical_resistance_bonus > 0:
                damage *= max(0.0, 1.0 - self.windstorm_physical_resistance_bonus)
            if self.thunder_resist_timer > 0:
                damage *= max(0.0, 1.0 - THUNDER_SLASH_RESIST_BONUS)
        elif damage_kind == DAMAGE_KIND_SPELL:
            if not blood_shatter_bypass:
                damage *= self.spell_resistance
            # 冻结：冻结期间内法术减伤 -50%（受到的法术伤害 +50%）
            if self.freeze_timer > 0:
                damage *= FREEZE_SPELL_DAMAGE_TAKEN_MULT
            # 150 电弧织者【电能环】：被环命中的敌人法术抗性 -20%（仅法术伤害受伤×1.2）
            if (
                self.design_arc_spell_penalty_timer > 0
                and not is_true_damage
                and "spell" in str(damage_type)
            ):
                damage *= 1.0 + ARC_RING_SPELL_PENALTY
            # 追击阵营【脆弱】：受到伤害 +15%
        if self.design_vulnerable_timer > 0 and not is_true_damage:
            damage *= 1.0 + PURSUIT_VULNERABLE_AMP
        # 159 针刺游骑【针孔】：每层使受到的所有伤害 +4%
        if self.design_needle_pinhole > 0 and not ignore_damage_reductions:
            damage *= 1.0 + self.design_needle_pinhole * NEEDLE_PINHOLE_AMP
        # 158 破片枪手【碎甲】：单次霰弹多枚命中后受到伤害提升（上限 +20%）
        if self.design_scatter_break_timer > 0 and self.design_scatter_break_amp > 0 and not ignore_damage_reductions:
            damage *= 1.0 + self.design_scatter_break_amp
        # 156 破军剑客【见血】：每层【破】使受到该角色的所有伤害 +5%
        if source_character is not None and source_character.is_breakpoint_duelist() and self.design_break_mark > 0:
            damage *= 1.0 + self.design_break_mark * BREAK_EXPOSE_PER_STACK
        # 155 霜棺巫师【寒霜侵蚀】：每层使受到的法术伤害 +3%
            if self.design_frost_chill > 0:
                damage *= 1.0 + self.design_frost_chill * FROST_CHILL_SPELL_AMP_PER
            # 155 霜棺巫师【冰棺】：冻结期间受到的法术伤害 +40%
            if self.design_frost_coffin_amp_timer > 0:
                damage *= 1.0 + FROST_COFFIN_SPELL_AMP
            if self.thunder_resist_timer > 0:
                damage *= max(0.0, 1.0 - THUNDER_SLASH_RESIST_BONUS)
        if self.is_xuanwu() and self.design_shell_stacks > 0 and not is_true_damage:
            damage *= max(0.0, 1.0 - XUANWU_SHELL_DAMAGE_REDUCTION_PER_STACK * self.design_shell_stacks)
        if source_character is not None and source_character.is_tiger() and self.design_tiger_wound > 0 and not is_true_damage:
            damage *= 1.0 + TIGER_LACERATION_DAMAGE_PER * min(TIGER_LACERATION_MAX, self.design_tiger_wound)
        if self.is_dragon() and not is_true_damage:
            if self.design_dragon_form == "thunder":
                damage *= 1.0 - DRAGON_THUNDER_DAMAGE_REDUCTION
            if self.design_dragon_awe > 0:
                damage *= 1.0 - DRAGON_AWE_RESIST_PER_STACK * self.design_dragon_awe
        if self.is_windstorm_fox() and self.windstorm_qi_stacks >= WINDSTORM_FOX_QI_MAX and not is_true_damage:
            damage *= 1.0 - WINDSTORM_FOX_FULL_QI_DAMAGE_REDUCTION
        if (
            self.job_name == "DesignRole83_aurora"
            and damage_kind == DAMAGE_KIND_SPELL
            and not is_true_damage
        ):
            damage *= DESIGN_AURORA_RESIST
        if self.design_susanoo_prowl > 0:
            damage *= 1.0 + SUSANOO_PROWL_BONUS_PER_STACK * min(
                SUSANOO_PROWL_MAX, self.design_susanoo_prowl
            )
        if (
            source_character is not None
            and source_character.is_susanoo()
            and self.design_susanoo_prowl > 0
            and game_state is not None
            and "arc" not in str(damage_type)
        ):
            arc_candidates = [
                c for c in game_state["characters"]
                if c.alive and c is not self
                and getattr(c, "owner_id", None) != source_character.owner_id
            ]
            arc_candidates.sort(
                key=lambda c: (c.pos - self.pos).length_squared()
            )
            for arc_target in arc_candidates[:SUSANOO_ARC_TARGETS]:
                arc_target.take_damage(
                    damage * SUSANOO_ARC_RATIO,
                    source=source_character,
                    damage_type="design_spell_susanoo_arc",
                    game_state=game_state,
                )
        if source_character is not None and source_character.is_ghost_priest() and self.design_dread > 0 and not is_true_damage:
            damage *= 1.0 + GHOST_DREAD_DAMAGE_BONUS_PER_STACK
        if source_character is not None and source_character.is_abyssal_watcher() and self.design_gaze > 0:
            gaze_moving = bool(getattr(self, "design_gaze_is_moving", False))
            gaze_last_pos = getattr(self, "design_gaze_last_pos", None)
            if (
                gaze_last_pos is None
                or (self.pos - gaze_last_pos).length_squared() > 0.25
            ):
                gaze_moving = True
            self.design_gaze_last_pos = pygame.Vector2(self.pos)
            if gaze_moving:
                damage += (
                    source_character.base_attack_damage
                    * GAZE_MOVE_ATTACK_RATIO
                    * min(GAZE_MAX, self.design_gaze)
                )
        # 嫉妒司教：嫉妒阵营角色对带【记录本】目标的伤害 +层数（每层+1）
        if (
            source_character is not None
            and getattr(source_character, "faction_tag", None) == "嫉妒"
            and getattr(self, "envy_notebook", 0) > 0
            and int(getattr(self, "prelate_record_stacks", 0)) <= 0
            and source_character.job_name != PRELATE_JOB_NAME
        ):
            damage += self.envy_notebook * ENVY_NOTEBOOK_DAMAGE_PER
        # 忠印卫士：对该角色的技能伤害 +20%（仅当此角色是它的【报复对象】）
        if (
            source_character is not None
            and source_character.job_name == LOYAL_JOB_NAME
            and source_character.loyal_revenge_target_id == self.id
            and str(damage_type).startswith("design_")
            and not is_true_damage
        ):
            damage *= 1.0 + LOYAL_REVENGE_SKILL_BONUS
        if self.design_stolen_marks > 0 and not is_true_damage:
            damage *= 1.0 - STOLEN_PASSIVE_DAMAGE_BONUS_PER_STACK * min(STOLEN_MARK_MAX, self.design_stolen_marks)
        if self.job_name == MIND_THIEF_JOB and source_character is not None and int(getattr(source_character, "design_stolen_marks", 0)) > 0 and not is_true_damage:
            damage *= 1.0 - STOLEN_CRIT_REDUCTION * 0.3  # 识破：带窃思的敌人对夺心者伤害降低
        if self.is_windstorm_fox() and damage > 0 and (source_character is None or source_character.owner_id != self.owner_id):
            self.gain_mp_scaled(5.0, "windstorm_hit")
        if self.job_name == "Behemoth" and damage > 0:
            # 【岩壳重压】：每受到 50 点伤害获得 1 层
            self.behemoth_stone_progress += damage
            while self.behemoth_stone_progress >= BEHEMOTH_STONE_BUILD and self.behemoth_stone_stacks < BEHEMOTH_STONE_STACK_MAX:
                self.behemoth_stone_progress -= BEHEMOTH_STONE_BUILD
                self.behemoth_stone_stacks += 1
            if self.behemoth_stone_stacks > 0:
                self.behemoth_stone_timer = BEHEMOTH_STONE_DECAY
        if self.job_name == "Berserker":
            self.gain_mp_scaled(damage, "damage_taken")
        elif self.config["mp_mode"] == "damage_taken_flat":
            self.gain_mp(self.config["mp_rate"], "damage_taken")
        elif self.config["mp_mode"] == "damage_taken_scaled":
            self.gain_mp(damage * self.config["mp_rate"], "damage_taken_scaled")
        if self.job_name == "DesignRole111_railhog" and damage > 0:
            self.gain_mp_scaled(damage * RAIL_TAKEN_MP_RATIO, "rail_taken")
        if self.config["mp_mode"] == "damage_event_any":
            self.gain_mp(self.config["mp_rate"], "damage_event_any")

        # 137 铁律守望【三击铁律】：每 1 秒窗口内前 3 次伤害正常结算，之后的伤害减伤 80%；
        # 嘲讽期间每次被格挡，立刻对来源反击 140% 攻击力的物理伤害（反击本身不再触发反击）
        if self.job_name == IRONVOW_JOB_NAME and source_character is not self and damage > 0:
            self.design_ironvow_hits += 1
            if self.design_ironvow_hits > IRONVOW_HIT_LIMIT:
                damage *= 1.0 - IRONVOW_BLOCK_REDUCTION
                self.design_ironvow_block_flash = 0.25
                if (
                    game_state is not None
                    and self.design_ironvow_taunt_timer > 0
                    and "ironvow_counter" not in str(damage_type)
                    and source_character is not None
                    and source_character.alive
                    and source_character.owner_id != self.owner_id
                ):
                    counter_damage = self.get_current_basic_damage() * IRONVOW_COUNTER_RATIO
                    source_character.take_damage(
                        counter_damage,
                        source=self,
                        damage_type="design_physical_ironvow_counter",
                        game_state=game_state,
                    )
                    spawn_attack_impact(game_state, source_character.pos, IRONVOW_COLOR, radius=10, thickness=2, burst_count=5)
        # 139 虚蓝咒士【法力护体】：非真实伤害优先由MP抵扣（1MP=8伤害，整数结算）；
        # 每自然秒最多消耗20MP（最高抵扣160伤害），超出部分/MP耗尽直接扣血
        if self.job_name == AETHER_JOB_NAME and damage > 0 and not is_true_damage:
            mp_room = max(
                0.0,
                AETHER_ABSORB_MP_CAP_PER_SECOND
                - float(self.design_aether_absorb_second),
            )
            mp_available = min(
                float(math.floor(max(0.0, self.mp))),
                float(math.floor(mp_room)),
            )
            damage_chunks = int(
                math.floor(damage / AETHER_MP_ABSORB_PER_POINT)
            )
            mp_use = int(min(mp_available, float(damage_chunks)))
            if mp_use > 0:
                absorbed = float(mp_use) * AETHER_MP_ABSORB_PER_POINT
                self.mp = max(0.0, self.mp - float(mp_use))
                self.design_aether_absorb_second += float(mp_use)
                damage -= absorbed
                self.design_aether_regen_lock = AETHER_MP_REGEN_LOCK
        # 146 誓盾守卫【誓约链接】：被保护的队友本次伤害的 60% 转移给守卫（守卫按自身抗性结算）
        if self.design_oath_protect_timer > 0 and self.design_oath_guard_id is not None and not self._oath_transfer_incoming and damage > 0 and game_state is not None:
            oath_guard = next(
                (unit for unit in game_state.get("characters", []) if unit.alive and unit.id == self.design_oath_guard_id),
                None,
            )
            if oath_guard is None:
                self.design_oath_protect_timer = 0.0
                self.design_oath_guard_id = None
            else:
                transfer = min(
                    float(math.floor(damage * OATH_LINK_SHARE + 1e-9)),
                    oath_guard.oath_transfer_room(game_state),
                )
                if transfer > 0:
                    damage -= transfer
                    self._oath_transfer_incoming = True
                    try:
                        oath_guard.receive_oath_transfer(transfer, source=source, damage_type=damage_type, game_state=game_state)
                    finally:
                        self._oath_transfer_incoming = False
        damage = max(0.0, damage)
        if self.is_sea_sage() and damage > 0:
            self.gain_mp_scaled(3.0, "sea_sage_damage_taken")
            self.sea_tide_damage_bank += damage
            while self.sea_tide_damage_bank >= SEA_SAGE_DAMAGE_BANK_THRESHOLD:
                self.sea_tide_damage_bank -= SEA_SAGE_DAMAGE_BANK_THRESHOLD
                self.spawn_sea_fish(game_state, self.pos)
        if self.is_sunfire_blademaster() and damage > 0 and source_character is not self:
            self.gain_mp_scaled(SUNFIRE_HIT_MP, "sunfire_hit")
        if self.job_name == "Knight" and self.guard_timer > 0:
            self.knight_recorded_damage += damage
        # 153 圣拳战医【不倒战意】：致命伤害时消耗 30 战伤免疫该次伤害（每场 3 次）
        if (
            self.is_battle_medic()
            and self.design_medic_last_stand_uses > 0
            and self.design_medic_warwound >= MEDIC_LAST_STAND_COST
            and damage >= self.hp > 0
        ):
            self.design_medic_last_stand_uses -= 1
            self.design_medic_warwound = max(0.0, self.design_medic_warwound - MEDIC_LAST_STAND_COST)
            self.design_medic_stance = True
            if game_state is not None:
                spawn_damage_text(game_state, self, 0.0, text="不倒!", color=MEDIC_COLOR)
                spawn_attack_impact(game_state, self.pos, MEDIC_COLOR, radius=34, thickness=4, burst_count=18)
            return 0.0
        # 69 铁卫【坚岩装甲】：最终单次实际伤害不超过自身最大生命的 4%
        if self.job_name == IRONCLAD_JOB_NAME and damage > 0:
            damage = min(damage, self.max_hp * DESIGN_IRONCLAD_HIT_CAP)
        if blood_bypass_damage > 0:
            if (
                not ignore_shields
                and self.true_shield > 0
                and blood_bypass_damage > 0
            ):
                bypass_absorbed = min(
                    self.true_shield, blood_bypass_damage
                )
                self.true_shield -= bypass_absorbed
                blood_bypass_damage -= bypass_absorbed
            damage = math.floor(damage + blood_bypass_damage)
        elif blood_source_is_artist:
            damage = math.floor(damage)
        # 玄成承伤：优先用玄血抵扣伤害，玄血耗尽后才扣生命
        if (
            self.job_name == BLOODARTIST_JOB_NAME
            and self.design_blood_fused
            and damage > 0
            and self.blood_essence_value() > 0
        ):
            blood_absorb = min(
                self.blood_essence_value(), damage
            )
            self.set_blood_essence(
                self.blood_essence_value() - blood_absorb
            )
            damage -= blood_absorb
        # 通用取整：赤刃血姬造成的最终伤害向下取整
        if force_floor or (
            source_character is not None
            and source_character.job_name
            in {
                CRIMSON_JOB_NAME,
                RIPPLE_JOB_NAME,
                COLOSSUS_JOB_NAME,
                AETHER_JOB_NAME,
                EQUILIBRIUM_JOB_NAME,
                VERDICT_JOB_NAME,
                RESURGENT_JOB_NAME,
                STAR_JOB_NAME,
                RIFTBLADE_JOB_NAME,
                OATHWARDEN_JOB_NAME,
                HYMN_JOB_NAME,
                TWINSHADE_JOB_NAME,
                ARCAVER_JOB_NAME,
                RAMPART_JOB_NAME,
                MEDIC_JOB_NAME,
                BREAKPOINT_JOB_NAME,
                AMMO_JOB_NAME,
                SCATTER_JOB_NAME,
                NEEDLE_JOB_NAME,
                LEY_JOB_NAME,
                PUPPET_JOB_NAME,
                COVER_JOB_NAME,
                TRIAD_JOB_NAME,
            }
        ):
            damage = float(math.floor(damage))
        # 166 萦念祭司【守心之念】：虚念仅在血量即将跌破 1 时兜底（先扣生命，血到 1 才抵扣）
        pre_yearn_hp = float(self.hp)
        yearn_virtual_before = float(getattr(self, "design_yearn_virtual", 0.0))
        if yearn_virtual_before > 0 and damage > 0:
            would_hp = pre_yearn_hp - damage
            if would_hp < 1.0:
                shortfall = 1.0 - would_hp
                yearn_mult = (
                    YEARN_GUARD_ABSORB_MULT
                    if float(getattr(self, "design_yearn_guard_timer", 0.0)) > 0
                    else 1.0
                )
                yearn_capacity = yearn_virtual_before * yearn_mult
                if shortfall <= yearn_capacity:
                    yearn_spent = min(
                        yearn_virtual_before,
                        float(math.ceil(shortfall / yearn_mult - 1e-9)),
                    )
                    self.design_yearn_virtual = max(
                        0.0, yearn_virtual_before - yearn_spent
                    )
                    would_hp = 1.0
                else:
                    self.design_yearn_virtual = 0.0
                    # 虚念耗尽后继续跌破 1（可致死）
                    would_hp = 1.0 - (shortfall - yearn_capacity)
            damage = max(0.0, pre_yearn_hp - max(0.0, would_hp))
        pre_damage_hp = self.hp
        actual_damage_taken = damage
        self.damageTaken += damage
        # 159 针刺游骑【溯伤炸弹】：把本次伤害记入挂在该目标身上的炸弹
        if (
            game_state is not None
            and damage > 0
            and damage_type != "design_spell_needle_bomb"
        ):
            for unit in game_state.get("characters", []):
                if getattr(unit, "alive", False) and getattr(unit, "is_needle_runner", None) is not None and unit.is_needle_runner():
                    unit.needle_record_damage(self, damage)
        # 88 火药桶：致命伤不立即阵亡，转入 10 秒延迟自爆状态
        if (
            self.job_name == POWDER_KEG_JOB_NAME
            and damage > 0
            and not getattr(self, "design_powder_dying", False)
            and self.hp - damage <= 0
        ):
            self.enter_powder_keg_death_state(game_state)
            return 0.0
        if self.design_corrupted_blood > 0:
            hp_absorb = min(damage, self.hp)
            self.hp -= hp_absorb
            leftover = damage - hp_absorb
            if leftover > 0:
                self.design_corrupted_blood -= leftover / SPARROW_BLOOD_ABSORB_RATIO
                if game_state is not None:
                    spawn_damage_text(game_state, self, 0.0, text=f"腐血-{leftover:.0f}", color=SPARROW_BLOOD_COLOR)
                if self.design_corrupted_blood <= 0:
                    self.design_corrupted_blood = 0.0
        else:
            self.hp -= damage
            # 参与击杀记录：用于 77 影舞者【贪影】与其它来源的击杀刷新
            if damage > 0 and source_character is not None and source_character is not self:
                contributors = getattr(self, "design_damage_contributors", None)
                if contributors is None:
                    contributors = {}
                    self.design_damage_contributors = contributors
                contributors[id(source_character)] = source_character
            # 53 哨兵【巩固】：每受到一次实际伤害消耗 1 层，并获得 10 秒的 1% 最大生命值护盾
        # 142 审判悬剑者：实际扣血后才计入悬剑阈值（护盾吸收不计），首击挂剑后本次扣血也计入。
        if actual_damage_taken > 0 and self.hp > 0:
            actual_hp_loss = max(
                0.0,
                min(float(pre_damage_hp), float(actual_damage_taken)),
            )
            if actual_hp_loss > 0:
                if self.design_damocles_timer > 0:
                    from_bearer = (
                        source_character is not None
                        and getattr(source_character, "job_name", None) == VERDICT_JOB_NAME
                        and source_character.owner_id == self.design_damocles_owner_id
                    )
                    progress_gain = float(
                        math.floor(
                            actual_hp_loss
                            * (
                                VERDICT_SELF_ACCUM_MULT
                                if from_bearer
                                else 1.0
                            )
                        )
                    )
                    self.design_damocles_accum += progress_gain
                    if self.design_damocles_accum >= self.design_damocles_threshold:
                        self.trigger_damocles(game_state, source_character)
        # 玄血武者：受到伤害后，将本次实际损伤的100%转化为玄血
        if (
            self.job_name == BLOODARTIST_JOB_NAME
            and actual_damage_taken > 0
        ):
            self.gain_blood_essence(
                float(math.floor(actual_damage_taken)),
                game_state,
            )
        # 86 缚魂者【灵魂链接】：带印记目标受到攻击后，其余带印记敌人分摊伤害
        if damage > 0:
            self.trigger_soulbinder_link(
                actual_damage_taken, damage_type, source_character, game_state,
            )
        if damage > 0 and self.design_fortify_stack_timers:
            self.trigger_fortify_on_damage(game_state)
        # 60 巨石魔【坚硬护甲】：每受到累计 100 点实际伤害失去 1 层
        if damage > 0 and self.job_name == GOLEM_JOB_NAME:
            self.consume_golem_armor_from_damage(damage, game_state)
        # 圣骑士【神圣治愈】：强化普攻命中 → 20 半径范围伤害 + 50% 伤害转护盾
        if (source is not None and getattr(source, "job_name", None) == "Paladin"
                and getattr(source, "paladin_empower_attacks", 0) > 0 and not getattr(self, "is_decoy", False)):
            if str(damage_type).startswith("basic") or str(damage_type) == "design_spell_basic":
                try:
                    attack = float(source.get_current_basic_damage())
                except (AttributeError, TypeError, ValueError):
                    attack = 0.0
                smite = PALADIN_SMITE_BASE + attack * PALADIN_SMITE_ATTACK_RATIO
                apply_aoe_damage(
                    self.pos, PALADIN_SMITE_RADIUS, smite, source.owner_id, game_state,
                    source=source, damage_type="design_physical_paladin_smite",
                )
                source.true_shield = float(getattr(source, "true_shield", 0.0)) + damage * PALADIN_HOLY_SHIELD_RATIO
                source.paladin_empower_attacks = max(0, int(source.paladin_empower_attacks) - 1)
        # 骑士【英勇】：受击后消耗 1 层并回血
        if getattr(self, "knight_valor_stacks", 0) > 0:
            self.consume_knight_valor()
                # 风行者【疾风】：移速每超出 100 的 10 点，获得 1% 闪避
        if self.job_name == "Windrunner" and not is_true_damage:
            _speed_now = float(getattr(self, "move_speed", 0.0))
            _dodge = max(0.0, (_speed_now - WINDRUNNER_DODGE_BASE_SPEED) / WINDRUNNER_DODGE_STEP) * WINDRUNNER_DODGE_PER_STEP
            if _dodge > 0 and random.random() < _dodge:
                return 0.0
        # 【法术脆弱】：受到的法术伤害提高（魅魔魅惑之吻附加，与通用脆弱不叠加）
        if getattr(self, "design_spell_vulnerable_timer", 0.0) > 0 and not is_true_damage:
            _amp = float(getattr(self, "design_spell_vulnerable_amp", 0.0))
            if _amp > 0 and str(damage_type).startswith("design_spell"):
                damage *= 1.0 + _amp
# 电磁兵【静电传导】：普攻命中后向其他敌人弹射
        if (source is not None and getattr(source, "job_name", None) == "Electro Trooper"
                and not is_true_damage and not getattr(self, "is_decoy", False)):
            if str(damage_type).startswith("basic") or str(damage_type) == "design_spell_basic":
                try:
                    source.electro_basic_chain(self, damage, game_state)
                except (AttributeError, TypeError, ValueError):
                    pass
        # 吸血鬼【血之滋味】：普攻命中回复该次伤害的 50%
        if source is not None and getattr(source, "job_name", None) == "Vampire" and not is_true_damage:
            if str(damage_type).startswith("basic") or str(damage_type) == "design_spell_basic":
                try:
                    source.hp = min(source.max_hp, source.hp + damage * VAMPIRE_BASIC_LIFESTEAL)
                except (TypeError, ValueError):
                    pass
        # 武僧【势】：受到伤害时转化为护盾
        if self.job_name == "Monk":
            self.convert_monk_shi_to_shield()
        # 骑士【英勇】：每层受到伤害 -2%，受击后掉 1 层并回血
        _valor = int(getattr(self, "knight_valor_stacks", 0))
        if _valor > 0 and not is_true_damage:
            damage *= max(0.0, 1.0 - _valor * KNIGHT_VALOR_REDUCTION)
        # 冰霜法师被动：物理伤害 -5%，受到灼烧伤害翻倍
        if getattr(self, "job_name", None) == "Frost Mage":
            if not is_true_damage and str(damage_type).startswith("design_physical"):
                damage *= (1.0 - FROST_PASSIVE_PHYSICAL_REDUCTION)
            if "burn" in str(damage_type) or "hell_burn" in str(damage_type):
                damage *= FROST_PASSIVE_BURN_MULTIPLIER
        # 双生剑鬼：剑鬼相受到伤害 +40%
        if (self.job_name == TWIN_SWORD_WRAITH_JOB_NAME
                and int(getattr(self, "twin_form", 1)) == 2 and not is_true_damage):
            damage *= TWIN_FORM2_TAKEN_MULT
        # 双生剑鬼：第一管血被击穿时留 1 点并进入残心
        if (self.hp <= 0 and self.job_name == TWIN_SWORD_WRAITH_JOB_NAME
                and int(getattr(self, "twin_form", 1)) == 1
                and not getattr(self, "twin_reviving", False)):
            self.hp = 1.0
            self._twin_start_revive(game_state)
        # 【不屈】：致命伤害保留 1 点血并消耗一次
        if self.hp <= 0 and getattr(self, "campaign_undying", 0) > 0:
            self.hp = 1.0
            self.campaign_undying = 0
        # 【荆棘之心】：反弹部分受到的伤害
        if getattr(self, "campaign_reflect", 0.0) > 0 and source is not None and isinstance(source, Character):
            if getattr(source, "alive", False) and source is not self:
                source.take_damage(damage * self.campaign_reflect, source=None,
                                   damage_type="design_true_reflect", game_state=game_state)
        handle_equilibrium_thresholds(self, pre_damage_hp, source_character, game_state, ignore_equilibrium_thresholds=ignore_equilibrium_thresholds)
        # 146 誓盾守卫【誓约之躯 / 铁誓回响 / 受击充能】：
        # 实际扣血→40%转护盾（上限30%）→每100伤害叠1层誓约→每200伤害+5充能（链接期间封禁）
        if self.job_name == OATHWARDEN_JOB_NAME and self.hp > 0:
            actual_life_loss = max(
                0.0,
                min(float(pre_damage_hp), float(actual_damage_taken)),
            )
            if actual_life_loss > 0:
                oath_gain = float(
                    math.floor(
                        actual_life_loss * OATH_HP_SHIELD_RATIO + 1e-9
                    )
                )
                oath_cap = float(
                    math.floor(
                        self.max_hp * OATH_SHIELD_CAP_RATIO + 1e-9
                    )
                )
                oath_room = max(0.0, oath_cap - float(self.true_shield))
                if oath_room > 0 and oath_gain > 0:
                    gained = min(oath_room, oath_gain)
                    self.true_shield = float(self.true_shield) + gained
                    if game_state is not None and gained > 0:
                        self.design_oath_flash = max(
                            self.design_oath_flash, 0.14
                        )
                        spawn_attack_impact(
                            game_state, self.pos, OATH_HILITE_COLOR,
                            radius=12, thickness=2, burst_count=6,
                        )
                if self.design_oath_stacks < OATH_STACK_MAX:
                    self.design_oath_transfer_accum += actual_life_loss
                    changed = False
                    while (
                        self.design_oath_transfer_accum >= OATH_STACK_DAMAGE_UNIT
                        and self.design_oath_stacks < OATH_STACK_MAX
                    ):
                        self.design_oath_transfer_accum -= OATH_STACK_DAMAGE_UNIT
                        self.design_oath_stacks += 1
                        changed = True
                    if self.design_oath_stacks >= OATH_STACK_MAX:
                        self.design_oath_transfer_accum = 0.0
                    if changed:
                        self.apply_oath_move_bonus()
                if self.design_oath_link_timer <= 0:
                    self.design_oath_charge_accum += actual_life_loss
                    while self.design_oath_charge_accum >= OATH_CHARGE_DAMAGE_UNIT:
                        self.design_oath_charge_accum -= OATH_CHARGE_DAMAGE_UNIT
                        self.gain_mp(OATH_CHARGE_ON_DAMAGE, "oath_damage_taken")
        if self.is_phoenix() and self.design_phoenix_egg_timer > 0:
            if self.design_phoenix_egg_shield <= 0:
                self.hp = 0.0
            elif self.hp <= 0:
                self.hp = 1.0
        elif self.is_phoenix() and self.hp <= 0 and self.design_phoenix_feather >= PHOENIX_EGG_FEATHER_COST:
            self.start_phoenix_egg(game_state)
        if self.is_twin_mirror() and self.hp <= 0:
            self.handle_twin_mirror_lethal()
        self.design_recently_hit = 0.0
        self.design_recent_damage_taken += damage
        if self.job_name == ZASHIKI_JOB_NAME and damage > 0 and self.hp > 0:
            lost_pct = (self.max_hp - self.hp) / max(1.0, self.max_hp) * 100.0
            for threshold in (15, 30, 45, 60, 75, 90):
                if lost_pct >= threshold and threshold not in self.soul_fire_thresholds:
                    self.soul_fire_thresholds.add(threshold)
                    if self.soul_fire < SOUL_FIRE_MAX:
                        self.soul_fire += 1
        # 嫉妒司教：受击怒火+1(同方嫉妒+1) + 来源叠记录本 + 攻击范围内反击
        if self.job_name == ENVY_JOB_NAME and damage > 0 and self.hp > 0:
            anger_gain = 1
            if (
                game_state is not None
                and any(
                    c is not self
                    and getattr(c, "alive", False)
                    and c.owner_id == self.owner_id
                    and getattr(c, "faction_tag", None) == "嫉妒"
                    for c in game_state.get("characters", [])
                )
            ):
                anger_gain += ENVY_GAIN_BONUS
            self.anger = min(
                ENVY_ANGER_MAX, self.anger + anger_gain
            )
            if source_character is not None and source_character is not self and source_character.alive:
                source_character.envy_notebook = min(ENVY_NOTEBOOK_MAX, getattr(source_character, "envy_notebook", 0) + 1)
            if (
                self.envy_counter_cd <= 0
                and source_character is not None
                and source_character is not self
                and source_character.alive
                and (source_character.pos - self.pos).length() <= self.get_current_attack_range()
            ):
                self.envy_counter_cd = ENVY_COUNTER_CD
                counter_damage = (
                    ENVY_COUNTER_BASE_MULT
                    * self.base_attack_damage
                    + self.anger * 1.0
                )
                source_character.take_damage(counter_damage, source=self, damage_type="design_physical_envy_counter", game_state=game_state)
        # 忠印卫士：受击计数 + 报复伤害账本 + 报复反击
        if damage > 0 and self.hp > 0:
            self.envy_tattoo_hits += 1
            loyal_guard = None
            if game_state is not None:
                for c in game_state["characters"]:
                    if c.job_name == LOYAL_JOB_NAME and c.owner_id == self.owner_id:
                        loyal_guard = c
                        break
            if (
                loyal_guard is not None
                and source_character is not None
                and source_character is not self
                and source_character.owner_id != self.owner_id
                and source_character.alive
            ):
                source_character.envy_harm += damage
            if (
                self.job_name == LOYAL_JOB_NAME
                and self.loyal_revenge_cd <= 0
                and source_character is not None
                and source_character is not self
                and source_character.owner_id != self.owner_id
                and source_character.alive
                and (source_character.pos - self.pos).length() <= self.get_current_attack_range()
            ):
                self.loyal_revenge_cd = LOYAL_COUNTER_CD
                counter_damage = (
                    LOYAL_COUNTER_MULT * self.base_attack_damage
                )
                source_character.take_damage(counter_damage, source=self, damage_type="design_physical_loyal_counter", game_state=game_state)
                if isinstance(source_character, Character):
                    source_character.apply_bleed(LOYAL_COUNTER_BLEED)
        # 怨仇刃卫：复仇对象消耗 + 施加 + 双形态反击（嫉妒≥3铭刻于心 / <3大闹一场）
        if damage > 0 and self.hp > 0:
            if source_character is not None and source_character.job_name == GRUDGE_JOB_NAME and getattr(self, "envy_grudge", 0) > 0:
                dt_str = str(damage_type)
                if "basic" in dt_str or "counter" in dt_str:
                    consumed = int(getattr(self, "envy_grudge", 0))
                    self.envy_grudge = 0
                    self.envy_notebook = min(ENVY_NOTEBOOK_MAX, getattr(self, "envy_notebook", 0) + consumed)
                    source_character.grudge_memories = getattr(source_character, "grudge_memories", 0) + consumed
            grudge_blade = None
            if game_state is not None:
                for c in game_state["characters"]:
                    if c.job_name == GRUDGE_JOB_NAME and c.owner_id == self.owner_id:
                        grudge_blade = c
                        break
            if grudge_blade is not None and source_character is not None and source_character is not self and source_character.owner_id != self.owner_id and source_character.alive:
                if self is grudge_blade:
                    if grudge_blade.grudge_self_timer <= 0.0:
                        grudge_blade.grudge_self_timer = GRUDGE_SELF_APPLY_CD
                        grudge_blade.grudge_self_applies = 0
                    if grudge_blade.grudge_self_applies < GRUDGE_SELF_APPLY_MAX:
                        grudge_blade.grudge_self_applies += 1
                        source_character.envy_grudge = getattr(source_character, "envy_grudge", 0) + 1
                elif self is not grudge_blade and grudge_blade.grudge_ally_timer <= 0.0:
                    grudge_blade.grudge_ally_timer = GRUDGE_ALLY_APPLY_CD
                    source_character.envy_grudge = getattr(source_character, "envy_grudge", 0) + 1
            if (
                self.job_name == GRUDGE_JOB_NAME
                and source_character is not None
                and source_character is not self
                and source_character.owner_id != self.owner_id
                and source_character.alive
                and (source_character.pos - self.pos).length() <= self.get_current_attack_range()
                and game_state is not None
                and game_state.get("elapsed_time", 0.0) - getattr(self, "_grudge_last_counter", -99.0) >= 0.3
            ):
                self._grudge_last_counter = game_state.get("elapsed_time", 0.0)
                envy_count = sum(1 for c in game_state["characters"] if c.alive and c.owner_id == self.owner_id and getattr(c, "faction_tag", None) == "嫉妒")
                if envy_count >= GRUDGE_FACTION_REQUIRED:
                    # 铭刻于心：2×攻击力×(1+复仇记录×5%/层) + 4流血 + 击退20
                    counter_damage = (
                        GRUDGE_ENGRAVE_DAMAGE_MULT
                        * self.base_attack_damage
                        * (
                            1.0
                            + self.grudge_memories
                            * GRUDGE_MEMORY_DAMAGE_PER
                        )
                    )
                    source_character.take_damage(counter_damage, source=self, damage_type="design_physical_grudge_counter", game_state=game_state)
                    if isinstance(source_character, Character):
                        source_character.apply_bleed(GRUDGE_ENGRAVE_BLEED)
                        knock = source_character.pos - self.pos
                        if knock.length_squared() > 0:
                            source_character.apply_knockback(knock.normalize(), GRUDGE_ENGRAVE_KNOCKBACK)
                elif self.grudge_spree_cd <= 0.0:
                    # 大闹一场：护盾(已失去体力35%) + 2×攻击力 + 2流血
                    self.grudge_spree_cd = GRUDGE_SPREE_CD
                    self.add_true_shield(max(0.0, self.max_hp - self.hp) * GRUDGE_SPREE_SHIELD_RATIO)
                    counter_damage = (
                        GRUDGE_SPREE_DAMAGE_MULT * self.base_attack_damage
                    )
                    source_character.take_damage(counter_damage, source=self, damage_type="design_physical_grudge_counter", game_state=game_state)
                    if isinstance(source_character, Character):
                        source_character.apply_bleed(GRUDGE_SPREE_BLEED)
        # 嫉妒主教：受击叠复仇对象 + 嫉妒-仇怨 + 反击之力；友方嫉妒受击→仇怨
        if damage > 0 and self.hp > 0:
            # 孤狼觉醒：主教物理伤害 30% 吸血
            if source_character is not None and getattr(source_character, "prelate_lone_buff", False) and damage_kind == DAMAGE_KIND_PHYSICAL:
                source_character.heal(damage * PRELATE_LONE_LIFESTEAL)
            # 莱瓦汀：每次普攻命中目标 +1 燃烧 +1 流血
            if source_character is not None and source_character.job_name == PRELATE_JOB_NAME and getattr(source_character, "prelate_leavatin", False) and "basic" in str(damage_type):
                self.burn_stacks += 1
                self.apply_bleed(1)
            prelate = None
            if game_state is not None:
                for c in game_state["characters"]:
                    if c.job_name == PRELATE_JOB_NAME and c.owner_id == self.owner_id:
                        prelate = c
                        break
            if prelate is not None and source_character is not None and source_character is not self and source_character.owner_id != self.owner_id and source_character.alive:
                if self is prelate:
                    if prelate.prelate_self_hit_timer <= 0.0:
                        prelate.prelate_self_hit_timer = PRELATE_SELF_HIT_CD
                        prelate.prelate_self_hit_count = 1
                        prelate.gain_prelate_resentment(1, game_state)
                    if (
                        prelate.prelate_counter_cd <= 0.0
                        and (source_character.pos - self.pos).length()
                        <= PRELATE_COUNTER_RADIUS
                    ):
                        prelate.prelate_counter_cd = PRELATE_COUNTER_CD
                        shield_amount = (
                            max(0.0, prelate.max_hp - prelate.hp)
                            * PRELATE_COUNTER_SHIELD_RATIO
                        )
                        prelate.add_true_shield(shield_amount)
                        prelate.prelate_counter_shield_amount += shield_amount
                        prelate.prelate_counter_shield_timer = (
                            PRELATE_COUNTER_SHIELD_DURATION
                        )
                        source_character.take_damage(PRELATE_COUNTER_DAMAGE, source=prelate, damage_type="design_physical_prelate_counter", game_state=game_state)
                        if isinstance(source_character, Character):
                            source_character.apply_bleed(PRELATE_COUNTER_BLEED)
                        prelate.convert_prelate_report_after_counter(
                            source_character
                        )
                        prelate.maybe_prelate_unseal(game_state)
                elif getattr(self, "faction_tag", None) == "嫉妒":
                    ally_timers = prelate.prelate_ally_hit_timers
                    if ally_timers.get(self.id, 0.0) <= 0.0:
                        ally_timers[self.id] = PRELATE_ALLY_HIT_CD
                        prelate.gain_prelate_resentment(1, game_state)
        self.hit_flash_timer = max(self.hit_flash_timer, HIT_FLASH_DURATION)
        if game_state is not None:
            game_state["damage_texts"].append(
                DamageText(
                    self.pos + pygame.Vector2(0, -self.radius - 10),
                    damage,
                    damage_kind=damage_kind,
                    is_true_damage=is_true_damage,
                    crit=is_true_damage or damage >= DAMAGE_TEXT_CRIT_THRESHOLD,
                )
            )
        # 76 练气士【澄心境·护命】：爆发状态下受到致命伤害 → 回复 20% 最大生命值并退出澄心境
        if (
            self.hp <= 0
            and self.job_name == QI_CULTIVATOR_JOB_NAME
            and getattr(self, "design_qi_chengxin_active", False)
        ):
            self.hp = self.max_hp * QI_CHENGXIN_FATAL_HEAL_RATIO
            self.design_qi_chengxin_active = False
            self.design_qi_chengxin_timer = 0.0
            self.design_qi_chengxin_tick = 0.0
            self.design_qi_chengxin_swords = 0
            if game_state is not None:
                spawn_damage_text(
                    game_state, self, 0.0, text="澄心境·护",
                    color=QI_CHENGXIN_COLOR,
                )
                spawn_attack_impact(
                    game_state, self.pos, QI_CHENGXIN_COLOR,
                    radius=30, thickness=3, burst_count=18,
                )
        if (
            self.hp <= 0
            and self.job_name == BLOODARTIST_JOB_NAME
            and self.design_blood_fused
            and self.blood_essence_value() > 0
            and not self.design_blood_guard_used
        ):
            # 玄血护体：消耗当前50%玄血并等额转化生命（最低1），单场1次
            current_blood = self.blood_essence_value()
            guard_consume = float(
                math.floor(current_blood * BLOOD_GUARD_RATIO)
            )
            self.set_blood_essence(
                current_blood - guard_consume
            )
            self.hp = max(1.0, guard_consume)
            self.design_blood_guard_used = True
            if game_state is not None:
                spawn_damage_text(
                    game_state,
                    self,
                    0.0,
                    text="玄血护体",
                    color=BLOOD_ESSENCE_COLOR,
                )
        if (
            self.hp <= 0
            and self.is_tiger()
            and self.design_tiger_power >= TIGER_UNDYING_POWER_COST
            and getattr(self, "design_tiger_undying_timer", 0.0) <= 0
        ):
            self.design_tiger_power -= TIGER_UNDYING_POWER_COST
            self.hp = 1.0
            self.design_tiger_undying_timer = TIGER_UNDYING_DURATION
            if game_state is not None:
                spawn_damage_text(
                    game_state, self, 0.0, text="虎魄护命",
                    color=TIGER_HUNT_MARKER_COLOR,
                )
                spawn_attack_impact(
                    game_state, self.pos, TIGER_HUNT_MARKER_COLOR,
                    radius=28, thickness=3, burst_count=16,
                )
        if self.hp <= 0 and self.alive and self.design_corrupted_blood <= 0:
            self.design_corrupted_blood = 0.0
            if game_state is not None:
                for candidate in game_state.get("characters", []):
                    if candidate.design_meta.get("role_num") == 116 and candidate.design_sparrow_host_id == self.id:
                        candidate.design_sparrow_host_id = None
                        candidate.design_sparrow_reattach_timer = SPARROW_REATTACH_DELAY
                    if getattr(candidate, "design_tide_hub_id", None) == self.id and candidate is not self:
                        candidate.design_tide_link_active = False
                        candidate.design_tide_link_timer = 0.0
                        candidate.design_tide_hub_id = None
                    # 146 誓盾守卫阵亡：所有被它保护的队友立刻解除誓约链接
                    if getattr(candidate, "design_oath_guard_id", None) == self.id and candidate is not self:
                        candidate.design_oath_guard_id = None
                        candidate.design_oath_protect_timer = 0.0
            if self.job_name == LICH_JOB_NAME and not self.design_has_revived:
                # 命匣（自身）：冻结 3 秒后以 50% 生命复活（限 1 次）
                self.design_has_revived = True
                self.design_lich_self_pending = True
                self.design_lich_self_revive_timer = float(LICH_SELF_FREEZE_DURATION)
                self.hp = 1.0
                self.freeze_timer = max(self.freeze_timer, LICH_SELF_FREEZE_DURATION)
                self.stun_timer = max(self.stun_timer, LICH_SELF_FREEZE_DURATION)
                if game_state is not None:
                    spawn_damage_text(game_state, self, 0.0, text="命匣冻结", color=LICH_ICE_COLOR)
                    spawn_attack_impact(
                        game_state, self.pos, LICH_ICE_COLOR,
                        radius=26, thickness=3, burst_count=14,
                    )
                return damage
            # 命匣（队友）：每名队友仅救 1 次，≥1 血、深度冰冻、100% 最大生命护盾
            if (
                game_state is not None
                and not self.design_lich_saved_once
                and not self.design_lich_deep_frozen
            ):
                lich_ally = next(
                    (
                        candidate for candidate in game_state.get("characters", [])
                        if candidate is not self
                        and getattr(candidate, "alive", False)
                        and candidate.owner_id == self.owner_id
                        and candidate.job_name == LICH_JOB_NAME
                    ),
                    None,
                )
                if lich_ally is not None:
                    self.design_lich_saved_once = True
                    self.enter_lich_deep_freeze()
                    spawn_damage_text(game_state, self, 0.0, text="深度冰冻", color=LICH_ICE_COLOR)
                    spawn_attack_impact(
                        game_state, self.pos, LICH_ICE_COLOR,
                        radius=26, thickness=3, burst_count=14,
                    )
                    return damage
            if self.job_name == "Bloodwraith" and not self.design_has_revived:
                self.design_has_revived = True
                self.clear_negative_states()
                self.control_timer = 0.0
                self.control_owner_id = None
                self.design_marked = False
                self.design_mark_duration = 0.0
                self.design_mark_owner_id = None
                self.design_mark_stacks = 0
                self.design_soulbinder_mark = False
                self.design_link_target_id = None
                self.design_link_timer = 0.0
                self.design_taunt_timer = 0.0
                self.design_taunt_owner_id = None
                self.design_hell_timer = 0.0
                self.design_hell_target = None
                self.design_disarm_source = None
                self.bloodwraith_rage_active = True
                self.bloodwraith_shield_timer = 0.0
                self.bloodwraith_shield_hp = 0.0
                self.hp = self.max_hp
                return damage
            if self.job_name == RESURGENT_JOB_NAME and self.design_rites_revives < RESURGENT_MAX_REVIVES:
                self.revive_as_rites(game_state)
                return damage
            # 嫉妒阵营羁绊（满4人）：嫉妒阵营角色以40%最大生命复活，单个角色最多2次
            if (
                getattr(self, "faction_tag", None) == "嫉妒"
                and int(getattr(self, "design_envy_revive_uses", 0)) < ENVY_FACTION_REVIVE_MAX
                and game_state is not None
            ):
                envy_alive = sum(
                    1
                    for candidate in game_state.get("characters", [])
                    if getattr(candidate, "alive", False)
                    and getattr(candidate, "owner_id", None) == self.owner_id
                    and getattr(candidate, "faction_tag", None) == "嫉妒"
                )
                if envy_alive >= ENVY_FACTION_REVIVE_REQUIRED:
                    self.design_envy_revive_uses = int(
                        getattr(self, "design_envy_revive_uses", 0)
                    ) + 1
                    self.clear_negative_states()
                    self.control_timer = 0.0
                    self.control_owner_id = None
                    self.hp = max(
                        1.0,
                        float(
                            math.floor(
                                float(self.max_hp) * ENVY_FACTION_REVIVE_HP_RATIO + 1e-9
                            )
                        ),
                    )
                    spawn_damage_text(game_state, self, 0.0, text="嫉火重燃", color=ENVY_COLOR)
                    spawn_attack_impact(
                        game_state, self.pos, ENVY_COLOR,
                        radius=28, thickness=3, burst_count=16,
                    )
                    return damage
            self.hp = 0
            self.alive = False
            if self.job_name == OATHWARDEN_JOB_NAME:
                # 死亡：誓约层数直接清零，解除链接但不结算回血
                self.design_oath_stacks = 0
                self.design_oath_transfer_accum = 0.0
                self.design_oath_charge_accum = 0.0
                self.design_oath_solo_timer = 0.0
                self.design_oath_link_timer = 0.0
                self.design_oath_linked_ids = []
                self.apply_oath_move_bonus()
                if game_state is not None:
                    for unit in game_state.get("characters", []):
                        if getattr(unit, "design_oath_guard_id", None) == self.id:
                            unit.design_oath_guard_id = None
                            unit.design_oath_protect_timer = 0.0
            # 147 圣咏医师：领域期间死亡，余音池与未触发余音全部作废
            if (
                self.design_hymn_pool > 0
                or self.design_hymn_pool_by_type
                or self.design_hymn_echo_queue
            ):
                self.design_hymn_pool = 0.0
                self.design_hymn_pool_by_type = {}
                self.design_hymn_pool_flash = 0.0
                self.design_hymn_echo_queue = []
            # 150 电弧织者：自身阵亡时电能环立即消失
            if self.job_name == ARCAVER_JOB_NAME:
                self.design_arc_ring_timer = 0.0
                self.design_arc_ring_tick = 0.0
                self.design_arc_ring_hits = {}
                self.design_arc_ring_stun_done = {}
                self.design_arc_ring_pulses = 0
            # 152 碎墙力士：阵亡时蓄力取消并释放擒抱目标
            if self.is_rampart_breaker():
                self.rampart_interrupt_charge()
            # 153 圣拳战医：阵亡时姿态结束、战伤清空
            if self.is_battle_medic():
                self.design_medic_stance = False
                self.design_medic_warwound = 0.0
                self.design_medic_stance_tick = 0.0
            if self.is_ammo_relay():
                self.end_ammo_support()
            if self.is_scattergunner():
                self.design_scatter_blast_left = 0
                self.design_scatter_blast_timer = 0.0
            if self.job_name == BASTION_JOB_NAME:
                self.set_bastion_charge(0.0)
            if self.job_name == COLOSSUS_JOB_NAME:
                self.design_colossus_pool = 0.0
            if self.is_tiger():
                self.design_tiger_power = 0
            self.clear_weapon()
            if game_state is not None:
                game_state.setdefault("design_death_positions", []).append(pygame.Vector2(self.pos))
                # 77 影舞者【贪影】/大招延长：通知所有参与击杀该敌人的角色
                contributors = list(
                    getattr(self, "design_damage_contributors", {}).values()
                )
                if (
                    source_character is not None
                    and source_character is not self
                    and source_character not in contributors
                ):
                    contributors.append(source_character)
                death_damage_type = str(damage_type)
                for contributor in contributors:
                    if contributor is self or not getattr(contributor, "alive", False):
                        continue
                    handler = getattr(contributor, "on_shadow_participated_kill", None)
                    if callable(handler):
                        handler(self, death_damage_type, game_state)
                    if contributor.job_name == SOUL_ARBITER_JOB_NAME:
                        contributor.register_soul_arbiter_kill(self, game_state)
                    if contributor.is_xuanwu():
                        contributor.design_shell_kill_count += 1
                soul_execution = (
                    source_character is not None
                    and source_character.job_name == SOUL_ARBITER_JOB_NAME
                    and str(damage_type) == "true_soul_arbiter_exec"
                )
                particle_color = SOUL_ARBITER_EXECUTION_COLOR if soul_execution else self.color
                particle_count = DEATH_PARTICLE_COUNT * 2 if soul_execution else DEATH_PARTICLE_COUNT
                for _ in range(particle_count):
                    game_state["death_particles"].append(DeathParticle(self.pos, particle_color, dust=soul_execution))
                for character in game_state["characters"]:
                    if character.alive and character is not self:
                        character.on_character_death(self, game_state)
                if source_character is not None and source_character.is_phoenix():
                    source_character.design_phoenix_fall = max(0, source_character.design_phoenix_fall - 1)
                    source_character.refresh_phoenix_max_hp()
                if source_character is not None and source_character.is_soul_moth():
                    if source_character.design_soul_moth_form:
                        source_character.design_soul_moth_timer = SOUL_MOTH_MOTH_DURATION
                    else:
                        source_character.design_soul_moth_soul = min(
                            SOUL_MOTH_MOTH_SOUL_LIMIT,
                            source_character.design_soul_moth_soul + 1,
                        )
                        if source_character.design_soul_moth_soul >= SOUL_MOTH_MOTH_SOUL_LIMIT:
                            source_character.enter_soul_moth_form(game_state)
                if source_character is not None and source_character.is_dragon():
                    source_character.design_dragon_awe = min(DRAGON_AWE_MAX, source_character.design_dragon_awe + 1)
                if getattr(self, "design_gaze", 0) > 0:
                    watcher_candidates = list(
                        game_state.get("characters", [])
                    )
                    if (
                        source_character is not None
                        and source_character.is_abyssal_watcher()
                    ):
                        watcher_candidates.append(source_character)
                    healed_watcher_ids = set()
                    for watcher in watcher_candidates:
                        if (
                            watcher is self
                            or id(watcher) in healed_watcher_ids
                            or not getattr(watcher, "alive", False)
                            or not watcher.is_abyssal_watcher()
                        ):
                            continue
                        healed_watcher_ids.add(id(watcher))
                        watcher.heal(
                            watcher.max_hp * GAZE_KILL_HEAL_RATIO
                        )
                if self.is_soul_casket() and self.design_soul_blade is not None:
                    self.design_soul_blade.alive = False
                    self.design_soul_blade = None
                if self.is_soul_casket() and game_state is not None:
                    for summoned in game_state.get("design_summons", []):
                        if summoned.summon_type == "soul_blade" and summoned.owner_id == self.owner_id:
                            summoned.alive = False
                if source_character is not None and source_character is not self and source_character.alive:
                    source_character.kill_count += 1
                    source_character.kill_streak += 1
                    if (
                        source_character.is_equilibrium_arbiter()
                        and self.owner_id != source_character.owner_id
                    ):
                        source_character.trigger_equilibrium_reaper(game_state)
                    if source_character.kill_streak in KILLSTREAK_BANNERS:
                        game_state.setdefault("kill_banners", []).append(
                            KillBanner(
                                source_character,
                                KILLSTREAK_BANNERS[source_character.kill_streak],
                            )
                        )
                    buff_level = KILLSTREAK_GAIN_THRESHOLDS.get(source_character.kill_streak)
                    if buff_level is not None:
                        source_character.killstreak_buff_level = max(source_character.killstreak_buff_level, buff_level)
                        source_character.killstreak_buff_timer = KILLSTREAK_GAIN_DURATION
                        heal_ratio = KILLSTREAK_GAIN_HEAL.get(buff_level, 0.0)
                        if heal_ratio > 0:
                            source_character.heal(source_character.max_hp * heal_ratio)
                    if game_state is not None:
                        spawn_attack_impact(
                            game_state,
                            source_character.pos,
                            (255, 224, 120),
                            radius=20,
                            thickness=3,
                            lifetime=0.3,
                            burst_count=10,
                        )
                        kill_sparks = game_state.setdefault("spell_trail_particles", [])
                        for _ in range(5):
                            spark_dir = random_unit_vector() * random.uniform(60.0, 150.0)
                            kill_sparks.append(
                                SpellTrailParticle(
                                    pygame.Vector2(self.pos),
                                    (255, 224, 120) if _ % 2 == 0 else (255, 170, 40),
                                    velocity=spark_dir,
                                    size=2,
                                    lifetime=0.5,
                                )
                            )
                        game_state["shake_timer"] = max(game_state.get("shake_timer", 0.0), 0.1)
                        game_state["shake_magnitude"] = max(game_state.get("shake_magnitude", 0.0), 6.0)
                self.kill_streak = 0
        if damage > 0:
            # 56 纺织灵【命运之线】：其中一人受到的任何伤害，另一人受到等量伤害
            # 不要求伤害来源是敌人；来源为空、队友或环境伤害同样传递。
            if (
                self.design_link_timer > 0
                and self.design_link_target_id is not None
                and not str(damage_type).startswith("true_design_link")
            ):
                linked = next(
                    (target for target in get_targetables(game_state) if id(target) == self.design_link_target_id),
                    None,
                ) if game_state is not None else None
                if linked is not None and linked.alive:
                    linked.take_damage(
                        damage * DESIGN_ORACLE_LINK_SHARE,
                        source=source_character,
                        damage_type="true_design_link",
                        game_state=game_state,
                    )
            if count_on_damage_dealt and source_character is not None and source_character.owner_id != self.owner_id:
                source_character.on_damage_dealt(damage, damage_type)
                if (
                    source_character.job_name == "Bounty Hunter"
                    and self.owner_id == source_character.bounty_target_id
                    and (damage_type.startswith("basic") or damage_type.startswith("weapon_"))
                ):
                    source_character.bounty_coins += 1
                if self.dark_reflect_timer > 0 and not is_true_damage and not damage_type.startswith("dark_reflect"):
                    source_character.take_damage(
                        damage * 0.5,
                        source=self,
                        damage_type="true_dark_reflect",
                        game_state=game_state,
                    )
        if self.job_name == HIVE_MIND_JOB_NAME and game_state is not None and damage > 0:
            # 寄生幼虫：累计受伤每达到 20 点出 3 只小虫；触发后累计清零重新计
            self.design_hive_damage_accum += damage
            if self.design_hive_damage_accum >= HIVE_LARVA_DAMAGE_THRESHOLD:
                batches = int(
                    self.design_hive_damage_accum // HIVE_LARVA_DAMAGE_THRESHOLD
                )
                self.design_hive_damage_accum = 0.0
                for _ in range(batches):
                    self.spawn_hive_larvae(game_state, HIVE_LARVA_BATCH)
        if damage > 0 and self.job_name == SOUL_EATER_JOB_NAME and self.alive:
            # 72 噬魂者【灵魂收割】：自身受伤永久 +10 最大 HP 并回复 10 HP
            self.max_hp += SOUL_EATER_DAMAGE_TAKEN_MAXHP_GAIN
            self.hp = min(self.max_hp, self.hp + SOUL_EATER_DAMAGE_TAKEN_HEAL)
        if damage > 0 and self.is_xuanwu() and not xuanwu_bulwark_gained:
            self.add_shell(1)
        # 136 血岩巨像【不破之力】：按扣除减伤后的实际生命损失50%存入残血池（向下取整，上限50%最大生命）
        if damage > 0 and self.job_name == COLOSSUS_JOB_NAME and self.alive:
            actual_loss = max(
                0.0,
                min(float(pre_damage_hp), float(actual_damage_taken)),
            )
            pool_cap = float(
                math.floor(self.max_hp * COLOSSUS_POOL_RATIO)
            )
            pool_gain = float(
                math.floor(actual_loss * COLOSSUS_POOL_RATIO)
            )
            self.design_colossus_pool = min(
                pool_cap,
                self.design_colossus_pool + pool_gain,
            )
        # 131 重垒壁：以伤铸震（震裂蓄能→60过载） + 不破壁垒（累计损失15%→已损失30%真盾）
        if (
            self.job_name == BASTION_JOB_NAME
            and damage > 0
            and self.alive
        ):
            charge_gain = int(
                min(
                    BASTION_SELF_POTENCY_CAP,
                    damage * BASTION_SELF_POTENCY_PER_HP,
                )
            )
            self.set_bastion_charge(
                self.bastion_charge_value() + charge_gain
            )
            if (
                self.bastion_charge_value()
                >= BASTION_CHARGE_CAP
                and self.alive
            ):
                self.trigger_bastion_overload(game_state)
            self.bastion_lost_accum += damage
            if (
                self.alive
                and self.bastion_wall_cooldown <= 0.0
                and self.bastion_lost_accum
                >= self.max_hp * BASTION_WALL_LOST_RATIO
            ):
                self.trigger_bastion_wall_shield()
        # 132 玄血武者：造成伤害→自身玄血50%；对敌方→玄印；形毁消耗玄印
        if (
            actual_damage_taken > 0
            and source_character is not None
            and source_character is not self
            and source_character.job_name == BLOODARTIST_JOB_NAME
        ):
            source_character.gain_blood_essence(
                float(
                    math.floor(
                        actual_damage_taken
                        * BLOOD_ESSENCE_GAIN_ON_HIT_RATIO
                    )
                ),
                game_state,
            )
            if (
                source_character.owner_id != self.owner_id
                and self.alive
            ):
                self.add_blood_mark(
                    float(math.floor(actual_damage_taken))
                )
        # 133 赤刃血姬【噬血本能】：普攻实际伤害40%回复，护盾吸收部分不计
        if (
            actual_damage_taken > 0
            and source_character is not None
            and source_character is not self
            and source_character.job_name == CRIMSON_JOB_NAME
        ):
            crimson_dt = str(damage_type)
            crimson_basic_hit = (
                crimson_dt
                in {"basic", "basic_melee", "basic_ranged"}
                or crimson_dt.startswith("basic_")
                or crimson_dt.endswith("_basic")
                or crimson_dt.endswith("_basic_melee")
                or crimson_dt.startswith("weapon_")
            )
            if crimson_basic_hit:
                crimson_heal = float(
                    math.floor(
                        actual_damage_taken
                        * CRIMSON_LIFESTEAL_RATIO
                    )
                )
                if crimson_heal > 0:
                    source_character.heal(crimson_heal)
                    if game_state is not None:
                        spawn_damage_text(
                            game_state,
                            source_character,
                            0.0,
                            text="+%d" % int(crimson_heal),
                            color=CRIMSON_HILITE_COLOR,
                        )
        if blood_shape_consume > 0 and self.alive:
            self.consume_blood_mark(blood_shape_consume)
        # 98 勇者·挨打升级：每次受到伤害获得 5 经验
        if damage > 0 and self.job_name == HERO_JOB_NAME:
            self.add_design_xp(5.0)
        if self.job_name == "DesignRole74_ghost_capt" and not self.design_low_hp_triggered and self.hp > 0 and self.hp < self.max_hp * 0.3 and game_state is not None:
            self.design_low_hp_triggered = True
            for _ in range(2):
                game_state["design_summons"].append(DesignSummon(self, "sailor", self.pos + random_unit_vector() * 20))
            # 幽灵船长被动光效：残血召唤水手时周身幽绿光环 + 两道水花升起点
            if game_state is not None:
                add_design_effect(
                    game_state,
                    DesignEffect(
                        "ghost_sailor_summon",
                        self,
                        pygame.Vector2(self.pos),
                        radius=20.0,
                        lifetime=0.9,
                    ),
                )
                spawn_attack_impact(game_state, self.pos, (116, 218, 142), radius=22, thickness=3, burst_count=14)
        return damage

    def get_speed_modifier(self):
        modifier = 1.0
        if getattr(self, "design_rampart_held", False):
            return 0.0
        if self.design_protect_timer > 0:
            modifier *= 1.0 + SQUAD_PROTECT_SPEED
        if self.is_soul_moth() and self.design_soul_moth_form:
            modifier *= 1.0 + SOUL_MOTH_FORM_MOVE_BONUS
        if self.job_name == "Illusionist" and self.illusion_mirror_stacks > 0:
            modifier *= 1.0 + self.illusion_mirror_stacks * ILLUSION_MIRROR_STACK_SPEED_BONUS
        if self.job_name == "Behemoth" and self.behemoth_stone_stacks > 0:
            modifier *= 1.0 + self.behemoth_stone_stacks * BEHEMOTH_STONE_SPEED_BONUS
        if self.job_name == "Toxicologist" and self.toxicologist_corrosion_stacks > 0:
            modifier *= 1.0 + self.toxicologist_corrosion_stacks * TOXICOLOGIST_CORROSION_SPEED_BONUS
        if self.job_name == "Frost Mage" and self.frost_mage_core_stacks > 0:
            modifier *= 1.0 + self.frost_mage_core_stacks * FROST_MAGE_CORE_SPEED_BONUS
        if self.job_name == "Pyro" and self.pyro_ember_stacks > 0:
            modifier *= 1.0 + self.pyro_ember_stacks * PYRO_EMBER_SPEED_BONUS
        if self.is_necromancer() and self.necromancer_bone_stacks > 0:
            modifier *= 1.0 + self.necromancer_bone_stacks * 0.04
        if self.is_paladin() and self.paladin_holy_stacks > 0:
            modifier *= 1.0 + self.paladin_holy_stacks * 0.03
        if self.is_ninja() and self.ninja_shadow_stacks > 0:
            modifier *= 1.0 + self.ninja_shadow_stacks * 0.04
        if self.is_bomber() and self.bomber_fuse_stacks > 0:
            modifier *= 1.0 + self.bomber_fuse_stacks * 0.03
        if self.is_vampire():
            modifier *= 1.0 + self.get_vampire_blood_stacks() * 0.03
        if (
            self.is_riftbreaker()
            and self.design_rift_phase_haste_timer > 0
        ):
            modifier *= 1.0 + RIFT_PHASE_HASTE
        if self.slow_timer > 0 and not self.is_sentinel():
            modifier *= max(0.15, 1.0 - self.slow_factor)
        if self.hex_curse_timer > 0 and not self.is_sentinel():
            modifier *= 0.5
        if self.design_fear_timer > 0:
            modifier *= max(0.1, float(getattr(self, "design_fear_speed_mult", 1.0)))
        if self.berserker_spin_timer > 0:
            modifier *= 1.35
        if self.paladin_buff_timer > 0:
            modifier *= 0.9
        if self.ninja_dash_timer > 0:
            modifier *= 1.7
        if self.melee_gap_dash_timer > 0:
            modifier *= MELEE_DASH_SPEED_MULTIPLIER
        if self.swordmaster_haste_timer > 0:
            modifier *= 1.12
        if self.windrunner_storm_timer > 0:
            modifier *= 1.5 * (1.0 + WINDRUNNER_STORM_SPEED_BONUS)
        if self.bard_song_timer > 0:
            modifier *= BARD_SONG_SPEED_MULTIPLIER
        if self.is_sunfire_blademaster() and self.sunfire_fire_timer > 0:
            modifier *= 1.3
        if self.is_windstorm_fox() and self.windstorm_qi_stacks > 0:
            modifier *= 1.0 + self.windstorm_qi_stacks * WINDSTORM_FOX_MOVE_BONUS_PER_QI
        if self.job_name == "Bloodwraith" and self.bloodwraith_rage_active:
            modifier *= BLOODWRAITH_RAGE_SPEED_MULTIPLIER
        if self.job_name == "DesignRole91_phantom_lancer" and self.phantom_lancer_throw_speed_timer > 0:
            modifier *= 1.0 + PHANTOM_LANCER_THROW_SPEED_BONUS
        if self.job_name == SOUL_ARBITER_JOB_NAME and self.soul_arbiter_hunt_timer > 0:
            modifier *= 1.0 + SOUL_ARBITER_HUNT_SPEED_BONUS
        if self.is_tiger():
            modifier *= 1.0 + self.design_tiger_trail_bonus
        if self.is_dragon():
            modifier *= 1.0 + DRAGON_AWE_MOVE_SPEED_PER_STACK * self.design_dragon_awe
        if self.job_name == "Assassin" and self.assassin_haste_timer > 0:
            modifier *= 1.3
        # 148 双相刺影【影相】：移速 +15%（双相共振期间同样生效）
        if self.job_name == TWINSHADE_JOB_NAME and (self.design_twin_pose == "shadow" or self.design_twin_resonance_timer > 0):
            modifier *= 1.0 + TWINSHADE_SHADOW_MOVE_BONUS
        if self.design_ranger_speed_timer > 0:
            modifier *= 1.0 + RANGER_DASH_SPEED_BONUS
        if self.gravekeeper_rot_stacks > 0 and not self.is_sentinel():
            modifier *= 1.0 - GRAVEKEEPER_ROT_SLOW_PER_STACK * min(GRAVEKEEPER_ROT_MAX, self.gravekeeper_rot_stacks)
        if self.design_dread > 0 and not self.is_sentinel():
            modifier *= 1.0 - GHOST_DREAD_SLOW_PER_STACK * min(GHOST_DREAD_MAX, self.design_dread)
        if self.design_spell_haste_timer > 0:
            modifier *= 1.0 + FLAME_DANCER_HASTE_BONUS
        if self.job_name == BLOODHUNTER_JOB_NAME and getattr(self, "_bloodhunter_scent_active", False):
            modifier *= 1.0 + BLOODHUNTER_SCENT_MOVE_BONUS
        # 151 星痕突骑【越星】：每层星势 +4%移速
        if self.is_star_piercer() and self.design_star_momentum > 0:
            modifier *= 1.0 + self.design_star_momentum * STAR_MOMENTUM_MOVE_PER
        speed_bonus = self.design_bonus_speed
        if self.is_sentinel():
            speed_bonus = max(0.0, speed_bonus)
        modifier *= max(0.6, 1.0 + speed_bonus)
        if self.faction_bonus.get("move_speed", 0.0) > 0:
            modifier *= 1.0 + self.faction_bonus["move_speed"]
        if self.soul_fire_luck_timer > 0:
            modifier *= 1.0 + ZASHIKI_LUCK_MOVE_BONUS
        # 152 碎墙力士：蓄力期间自身移速 -40%
        if self.is_rampart_breaker() and self.design_rampart_charge_timer > 0:
            modifier *= 1.0 - RAMPART_CHARGE_SLOW
        return modifier

    def get_target(self, game_state):
        # 164 罪业术士：癫狂期间自动攻击最近的任意单位（含队友）
        if self.is_hex_warlock() and self.hex_frenzied():
            hex_candidates = [
                unit for unit in get_targetables(game_state)
                if getattr(unit, "alive", False) and unit is not self
            ]
            if hex_candidates:
                return min(hex_candidates, key=lambda unit: (unit.pos - self.pos).length_squared())
        # 135 涟泉巫女【涟泉普照】：普攻优先治疗「血量比例最低且未满血」的友方（含自身）；
        # 全员满血（无人需要治疗）时回落为敌方目标，避免纯奶角色完全无法推进战局
        if self.job_name == RIPPLE_JOB_NAME:
            allies = [
                unit
                for unit in game_state.get("characters", [])
                if unit.alive
                and unit.owner_id == self.owner_id
                and getattr(unit, "design_banished", False) is False
            ]
            wounded = [unit for unit in allies if unit.hp < unit.max_hp - 0.5]
            if wounded:
                return min(
                    wounded,
                    key=lambda unit: (unit.hp / max(1.0, unit.max_hp), (unit.pos - self.pos).length_squared()),
                )
        # 147 圣咏医师【仁心圣咏】：普攻目标优先变为「血量百分比最低且未满血」的友方（含自身）
        if self.job_name == HYMN_JOB_NAME:
            wounded = [
                unit
                for unit in game_state.get("characters", [])
                if unit.alive
                and unit.owner_id == self.owner_id
                and unit.hp < unit.max_hp - 0.5
                and getattr(unit, "design_banished", False) is False
            ]
            if wounded:
                return min(
                    wounded,
                    key=lambda unit: (unit.hp / max(1.0, unit.max_hp), (unit.pos - self.pos).length_squared()),
                )
        # 134 曦光祭司【仁心普照】：普攻目标优先变为「血量百分比最低且未满血」的友方（含自身）
        if self.job_name == RAINMENDER_JOB_NAME:
            wounded = [
                unit
                for unit in game_state.get("characters", [])
                if unit.alive
                and unit.owner_id == self.owner_id
                and unit.hp < unit.max_hp - 0.5
                and getattr(unit, "design_banished", False) is False
            ]
            if wounded:
                return min(
                    wounded,
                    key=lambda unit: (unit.hp / max(1.0, unit.max_hp), (unit.pos - self.pos).length_squared()),
                )
        forced_owner_id = getattr(self, "design_taunt_owner_id", None)
        forced_target_id = getattr(self, "design_taunt_target_id", None)
        if self.design_taunt_timer > 0 and forced_target_id is not None:
            for candidate in get_targetables(game_state):
                if candidate.alive and candidate is not self and getattr(candidate, "id", None) == forced_target_id:
                    return candidate
        if self.design_taunt_timer > 0 and forced_owner_id is not None:
            forced = [
                target
                for target in get_targetables(game_state)
                if target.alive and target.owner_id == forced_owner_id and target is not self
            ]
            if forced:
                return min(forced, key=lambda target: (target.pos - self.pos).length_squared())
        if self.job_name == "Bounty Hunter" and self.bounty_target_id is not None:
            for target in get_targetables(game_state):
                if target.alive and target.owner_id == self.bounty_target_id and target.owner_id != self.owner_id:
                    return target
        blocked_owner_id = None
        if self.control_timer > 0:
            blocked_owner_id = self.control_owner_id
        if self.charm_timer > 0:
            return None
        if self.design_fear_timer > 0:
            return None
        if self.job_name == SOUL_ARBITER_JOB_NAME and self.soul_arbiter_hunt_timer > 0:
            chained_ids = set(self.soul_arbiter_chains.keys())
            unchained = [
                target
                for target in get_targetables(game_state)
                if target.owner_id != self.owner_id
                and target is not self
                and (blocked_owner_id is None or target.owner_id != blocked_owner_id)
                and id(target) not in chained_ids
            ]
            if unchained:
                return min(unchained, key=lambda target: (target.pos - self.pos).length_squared())
        if self.job_name == BLOODHUNTER_JOB_NAME:
            lowest = self.bloodhunter_lowest_enemy(game_state)
            if lowest is not None:
                return lowest
        nearest = None
        nearest_score = float("inf")
        for target in get_targetables(game_state):
            if target.owner_id == self.owner_id or target is self:
                continue
            if blocked_owner_id is not None and target.owner_id == blocked_owner_id:
                continue
            score = (target.pos - self.pos).length_squared()
            if getattr(target, "is_decoy", False):
                score *= 0.72
            if score < nearest_score:
                nearest_score = score
                nearest = target
        return nearest

    def get_nearest_weapon_orb(self, game_state):
        available_orbs = [orb for orb in game_state["weapon_orbs"] if orb.alive]
        if not available_orbs:
            return None
        is_lancer = self.job_name == PHANTOM_LANCER_JOB_NAME
        # 绝影枪客已持武器时只对专属冷锋枪感兴趣（换枪意），不会去捡普通武器
        if is_lancer and self.held_weapon is not None:
            spear_orbs = [orb for orb in available_orbs if orb.weapon_id == "ColdSpear"]
            if spear_orbs:
                return min(spear_orbs, key=lambda orb: (orb.pos - self.pos).length_squared())
            return None
        if is_lancer and self.phantom_lancer_spear_hunt_timer > 0:
            spear_orbs = [orb for orb in available_orbs if orb.weapon_id == "ColdSpear"]
            if spear_orbs:
                return min(spear_orbs, key=lambda orb: (orb.pos - self.pos).length_squared())
        return min(available_orbs, key=lambda orb: (orb.pos - self.pos).length_squared())

    def get_current_attack_range(self):
        forced_range = getattr(self, "_design_force_basic_range", None)
        if forced_range is not None:
            return float(forced_range)
        # 164 罪业术士：癫狂 / 最后癫狂期间暂时变为近战
        if self.is_hex_warlock() and self.hex_frenzied():
            return HEX_FRENZY_MELEE_RANGE
        if self.held_weapon is None:
            if self.druid_form_timer > 0:
                return 52.0
            if self.is_dragon() and self.design_dragon_form == "wood":
                return DRAGON_WOOD_RANGE_BASE * (1.0 + DRAGON_WOOD_RANGE_BONUS)
            return self.base_attack_range
        return WEAPON_DEFS[self.held_weapon["weapon_id"]]["range"]

    def fire_mech_burst(self, target, game_state):
        """机械装甲：启动弹幕，在 1.2 秒内分段打出 8（增压时 12）发。"""
        if self.mech_burst_remaining > 0:
            # 弹幕未打完，不能开始下一次普攻
            return
        overdrive = bool(getattr(self, "mech_overdrive", False))
        self.mech_burst_target = target
        self.mech_burst_remaining = MECH_OVERDRIVE_HITS if overdrive else MECH_PASSIVE_HITS
        self.mech_burst_timer = MECH_BURST_DURATION
        self.mech_burst_tick = 0.0

    def update_mech_burst(self, dt, game_state=None):
        """按固定节奏把剩余子弹打出；全部打完前不允许新的普攻。"""
        if self.job_name != "Mech Armor" or self.mech_burst_remaining <= 0:
            return
        target = self.mech_burst_target
        if target is None or not getattr(target, "alive", False):
            self.mech_burst_remaining = 0
            self.mech_burst_timer = 0.0
            self.mech_burst_target = None
            return
        overdrive = bool(getattr(self, "mech_overdrive", False))
        total = MECH_OVERDRIVE_HITS if overdrive else MECH_PASSIVE_HITS
        interval = MECH_BURST_DURATION / max(1, total)
        self.mech_burst_timer = max(0.0, self.mech_burst_timer - dt)
        self.mech_burst_tick += dt
        while self.mech_burst_remaining > 0 and self.mech_burst_tick >= interval:
            self.mech_burst_tick -= interval
            self.mech_burst_remaining -= 1
            multiplier = 1.0 + (MECH_OVERDRIVE_ATTACK_BONUS if overdrive else 0.0)
            per_hit = self.get_current_basic_damage() * MECH_HIT_RATIO * multiplier
            direction = target.pos - self.pos
            if direction.length_squared() == 0:
                direction = random_unit_vector()
            else:
                direction = direction.normalize()
            index = total - self.mech_burst_remaining
            offset = direction.rotate_rad((index - (total - 1) * 0.5) * 0.09)
            shot_start = self.pos + offset * (self.radius + 4)
            shot_end = self.pos + offset * (self.get_current_attack_range() + 8)
            if game_state is not None:
                game_state["melee_effects"].append(ThrustEffect(shot_start, shot_end, self.get_visual_color()))
            target.take_damage(
                per_hit, source=self,
                damage_type="design_physical_mech_burst", game_state=game_state,
            )
            if not overdrive:
                self.gain_mp(MECH_MP_PER_HIT, "mech_hit")
        if self.mech_burst_remaining <= 0:
            self.mech_burst_target = None

    def fire_basic_attack(self, target, game_state):
        if (
            self.job_name == LIGHTWEAVER_JOB_NAME
            and getattr(self, "design_ray_channel_timer", 0.0) > 0
        ):
            return
        if self.is_soul_casket():
            return
        if getattr(self, "design_powder_dying", False):
            return
        if self.is_twin_mirror() and getattr(self, "twin_mirror_chant_timer", 0.0) > 0:
            return
        if self.design_fear_timer > 0:
            return
        if self.disarm_timer > 0:
            return
        if getattr(self, "design_rampart_held", False):
            return
        self.attack_anim_timer = ATTACK_ANIM_DURATION
        if self.job_name == "Mech Armor":
            self.fire_mech_burst(target, game_state)
            return
        # 赏金猎人【赏金猎杀】：普攻 10% 概率消耗 1 枚金币追加 150% 攻击力
        if (self.job_name == "Bounty Hunter" and getattr(target, "alive", True)
                and getattr(self, "bounty_coins", 0) > 0 and random.random() < BOUNTY_SPEND_CHANCE):
            self.bounty_coins -= 1
            target.take_damage(
                self.get_current_basic_damage() * BOUNTY_SPEND_DAMAGE_RATIO,
                source=self, damage_type="design_physical_bounty_execute", game_state=game_state,
            )
        if self.job_name == "Gunslinger" and getattr(target, "alive", True):
            self.fire_ranged_basic_attack(target, game_state)
            if random.random() < GUNSLINGER_DOUBLE_SHOT_CHANCE:
                self.fire_ranged_basic_attack(target, game_state)
            return
        # 【涌泉祭司】普攻改为群体治疗：治疗 3 名生命比例最低的队友，每人 60% 攻击力
        if self.config.get("basic_heals"):
            self.perform_group_heal(game_state)
            self.attack_cooldown = self.get_basic_attack_cooldown()
            return
        if self.is_design_role():
            fire_design_basic_attack(self, target, game_state)
            return
        if self.get_current_basic_attack_type() == "melee":
            self.fire_melee_attack(target, game_state)
        else:
            self.fire_ranged_basic_attack(target, game_state)

    def update_windrunner_shell(self, dt, game_state=None):
        """风行者【飓风风暴】：10 半径风暴外壳持续弹开敌方子弹。"""
        if self.job_name != "Windrunner" or not self.alive or self.windrunner_storm_timer <= 0:
            return
        if game_state is None:
            return
        shell = self.radius + WINDRUNNER_SHELL_RADIUS
        for projectile in game_state.get("projectiles", []):
            if not getattr(projectile, "alive", True):
                continue
            if getattr(projectile, "owner_id", self.owner_id) == self.owner_id:
                continue
            if (projectile.pos - self.pos).length() <= shell:
                projectile.alive = False
                try:
                    spawn_attack_impact(game_state, projectile.pos, (170, 230, 255), radius=10, thickness=2, burst_count=5)
                except (NameError, TypeError):
                    pass

    def update_gunslinger_barrage(self, dt, game_state=None):
        """枪神【枪林弹雨】：3 秒内不可移动，均匀喷出 40 发随机方向子弹。"""
        if self.job_name != "Gunslinger" or not self.alive:
            return
        if self.gunslinger_barrage_timer <= 0:
            return
        self.vel *= 0.0
        self.gunslinger_barrage_timer = max(0.0, self.gunslinger_barrage_timer - dt)
        if self.gunslinger_barrage_timer <= 1e-6:
            target_fired = GUNSLINGER_BARRAGE_COUNT
        else:
            target_fired = int(
                GUNSLINGER_BARRAGE_COUNT
                * (1.0 - self.gunslinger_barrage_timer / GUNSLINGER_BARRAGE_DURATION)
            )
        bullet_damage = GUNSLINGER_BULLET_BASE + self.get_current_basic_damage() * GUNSLINGER_BULLET_ATTACK_RATIO
        while self.gunslinger_barrage_fired < min(GUNSLINGER_BARRAGE_COUNT, target_fired):
            self.gunslinger_barrage_fired += 1
            angle = random.uniform(0.0, math.tau)
            direction = pygame.Vector2(math.cos(angle), math.sin(angle))
            start = self.pos + direction * (self.radius + 6)
            if game_state is not None:
                game_state["projectiles"].append(
                    Projectile(
                        start,
                        direction * 300.0,
                        self,
                        bullet_damage,
                        self.color,
                        source_kind="bullet_rain",
                        max_range=250.0,
                    )
                )

    def update_druid_sprite(self, dt, game_state=None):
        """德鲁伊【精灵之佑】：每 5 秒 30% 概率治疗自身与最近友方各 50 点。"""
        if self.job_name != "Druid" or not self.alive:
            return
        self.druid_sprite_timer -= dt
        if self.druid_sprite_timer > 0:
            return
        self.druid_sprite_timer = DRUID_SPRITE_INTERVAL
        if random.random() > DRUID_SPRITE_CHANCE:
            return
        self.heal(DRUID_SPRITE_HEAL)
        if game_state is None:
            return
        nearest = None
        best = None
        for unit in game_state.get("characters", []):
            if not getattr(unit, "alive", False) or unit is self:
                continue
            if getattr(unit, "owner_id", None) != self.owner_id:
                continue
            dist = (unit.pos - self.pos).length_squared()
            if best is None or dist < best:
                best = dist
                nearest = unit
        if nearest is not None:
            nearest.heal(DRUID_SPRITE_HEAL)

    def update_paladin_hot(self, dt):
        """圣骑士：神圣治愈的 5 秒持续回复。"""
        if self.job_name != "Paladin" or not self.alive:
            return
        if self.paladin_hot_timer > 0:
            self.paladin_hot_timer = max(0.0, self.paladin_hot_timer - dt)
            self.paladin_hot_accumulator += dt
            while self.paladin_hot_accumulator >= PALADIN_HOT_TICK:
                self.paladin_hot_accumulator -= PALADIN_HOT_TICK
                self.heal(PALADIN_HOT_BASE + self.max_hp * PALADIN_HOT_HP_RATIO)

    def update_knight_valor(self, dt):
        """骑士：每 10 秒累积护盾（上限 50% 最大生命）。"""
        if self.job_name != "Knight" or not self.alive:
            return
        # 【开战壁垒】：本场战斗首次生效，最大生命 +15%（战斗结束重置）
        if not getattr(self, "_knight_opening_applied", False):
            self.max_hp = self.max_hp * (1.0 + KNIGHT_OPENING_HP_BONUS)
            self.hp = min(self.max_hp, self.hp * (1.0 + KNIGHT_OPENING_HP_BONUS))
            self._knight_opening_applied = True
        self.knight_shield_timer -= dt
        while self.knight_shield_timer <= 0:
            self.knight_shield_timer += KNIGHT_SHIELD_INTERVAL
            cap = self.max_hp * KNIGHT_SHIELD_CAP_RATIO
            grant = KNIGHT_SHIELD_BASE + self.max_hp * KNIGHT_SHIELD_HP_RATIO
            room = max(0.0, cap - getattr(self, "true_shield", 0.0))
            if room > 0:
                amount = min(grant, room)
                self.true_shield = float(getattr(self, "true_shield", 0.0)) + amount
                self.knight_shield_gained += amount

    def consume_knight_valor(self):
        """受到伤害后消耗 1 层英勇并回血。"""
        if self.job_name != "Knight" or self.knight_valor_stacks <= 0:
            return
        self.knight_valor_stacks -= 1
        heal_amount = (
            KNIGHT_VALOR_HEAL_BASE
            + self.get_current_basic_damage() * KNIGHT_VALOR_HEAL_ATTACK_RATIO
            + self.max_hp * KNIGHT_VALOR_HEAL_HP_RATIO
        )
        self.hp = min(self.max_hp, self.hp + heal_amount)

    def perform_group_heal(self, game_state, max_targets=3, ratio=0.60):
        """涌泉之愈：跳过满血，治疗生命比例最低的至多3名友方；每名60%基础攻击。"""
        if game_state is None:
            return 0
        allies = [
            unit for unit in get_targetables(game_state)
            if getattr(unit, "alive", False)
            and getattr(unit, "owner_id", None) == self.owner_id
            and hasattr(unit, "heal")
            and hasattr(unit, "hp") and hasattr(unit, "max_hp")
            and unit.hp < unit.max_hp - 0.01
        ]
        if not allies:
            return 0
        allies.sort(key=lambda unit: (
            unit.hp / max(1.0, unit.max_hp),
            (unit.pos - self.pos).length_squared(),
        ))
        amount = float(
            max(1.0, math.floor(float(self.base_attack_damage) * ratio + 1e-9))
        )
        healed = 0
        for unit in allies[:max_targets]:
            actual = float(unit.heal(amount))
            if actual > 0:
                healed += 1
                if game_state is not None:
                    try:
                        game_state["heal_events"].append((pygame.Vector2(unit.pos), actual))
                    except (KeyError, AttributeError, TypeError):
                        pass
        if healed >= 1:
            self.gain_mp(8.0, "spring_group_heal")
        return healed

    def fire_melee_attack(self, target, game_state):
        if self.job_name == CRIMSON_JOB_NAME:
            # 设计角色普攻统一走设计普攻管线（含狂血二连与命中结算）
            self.fire_basic_attack(target, game_state)
            return
        if self.job_name == COLOSSUS_JOB_NAME:
            # 设计角色普攻统一走设计普攻管线（含岩拳额外普攻伤害）
            self.fire_basic_attack(target, game_state)
            return
        if self.is_soul_casket():
            return
        if self.design_fear_timer > 0:
            return
        # 双生剑鬼：多段连击（剑士相 2 段 ×75%，剑鬼相 3 段 ×70%，20% 追加目标）
        if self.job_name == TWIN_SWORD_WRAITH_JOB_NAME:
            if getattr(self, "twin_reviving", False):
                return
            form_two = int(getattr(self, "twin_form", 1)) == 2
            combo = TWIN_FORM2_COMBO if form_two else TWIN_FORM1_COMBO
            ratio = TWIN_FORM2_RATIO if form_two else TWIN_FORM1_RATIO
            direction = target.pos - self.pos
            if direction.length_squared() == 0:
                direction = random_unit_vector()
            else:
                direction = direction.normalize()
            per_hit = self.get_current_basic_damage() * ratio
            for index in range(combo):
                if not getattr(target, "alive", True):
                    break
                sweep = direction.rotate_rad((index - (combo - 1) * 0.5) * 0.18)
                swing_start = self.pos + sweep * (self.radius + 2)
                swing_end = self.pos + sweep * (self.get_current_attack_range() + 10)
                game_state["melee_effects"].append(
                    MeleeSwingEffect(swing_start, swing_end, self.get_visual_color())
                )
                target.take_damage(
                    per_hit, source=self,
                    damage_type="design_physical_twin_slash", game_state=game_state,
                )
            if form_two and random.random() < TWIN_EXTRA_TARGET_CHANCE:
                others = [
                    unit for unit in get_targetables(game_state)
                    if getattr(unit, "alive", False) and unit.owner_id != self.owner_id and unit is not target
                ]
                if others:
                    game_state["melee_effects"].append(
                        MeleeSwingEffect(self.pos, self.pos + direction * (self.get_current_attack_range() + 10),
                                         self.get_visual_color())
                    )
                    random.choice(others).take_damage(
                        per_hit, source=self,
                        damage_type="design_physical_twin_slash_extra", game_state=game_state,
                    )
            self.attack_cooldown = self.get_basic_attack_cooldown()
            self.on_attack_committed()
            return
        # 德鲁伊【巨熊形态】：近战重击，150% 攻击力并眩晕 1 秒
        if self.job_name == "Druid" and getattr(self, "druid_form_timer", 0.0) > 0:
            direction = target.pos - self.pos
            if direction.length_squared() == 0:
                direction = random_unit_vector()
            else:
                direction = direction.normalize()
            swing_start = self.pos + direction * (self.radius + 2)
            swing_end = self.pos + direction * (self.get_current_attack_range() + 12)
            game_state["melee_effects"].append(
                MeleeSwingEffect(swing_start, swing_end, self.get_visual_color())
            )
            bear_damage = self.get_current_basic_damage() * DRUID_FORM_DAMAGE_MULTIPLIER
            target.take_damage(
                bear_damage, source=self,
                damage_type="design_physical_bear_maul", game_state=game_state,
            )
            if hasattr(target, "apply_stun"):
                target.apply_stun(DRUID_FORM_STUN)
            self.attack_cooldown = self.get_basic_attack_cooldown()
            self.on_attack_committed()
            return
        # 忍者【三连手里剑】：一次普攻打出 3 段，每段 60% 攻击力物理伤害
        if self.job_name == "Ninja":
            direction = target.pos - self.pos
            if direction.length_squared() == 0:
                direction = random_unit_vector()
            else:
                direction = direction.normalize()
            swing_start = self.pos + direction * (self.radius + 2)
            swing_end = self.pos + direction * (self.get_current_attack_range() + 10)
            hit_damage = self.get_current_basic_damage() * NINJA_TRIPLE_RATIO
            for index in range(NINJA_TRIPLE_HITS):
                if not getattr(target, "alive", True):
                    break
                offset = direction.rotate_rad((index - 1) * 0.22)
                slash_start = self.pos + offset * (self.radius + 2)
                slash_end = self.pos + offset * (self.get_current_attack_range() + 10)
                game_state["melee_effects"].append(
                    ThrustEffect(slash_start, slash_end, self.get_visual_color())
                )
                target.take_damage(
                    hit_damage, source=self,
                    damage_type="design_physical_ninja_triple", game_state=game_state,
                )
            self.attack_cooldown = self.get_basic_attack_cooldown()
            self.on_attack_committed()
            return
        direction = target.pos - self.pos
        if direction.length_squared() == 0:
            direction = random_unit_vector()
        else:
            direction = direction.normalize()
        swing_start = self.pos + direction * (self.radius + 2)
        swing_end = self.pos + direction * (self.get_current_attack_range() + 10)
        if self.job_name == "Assassin":
            # 刺客普攻为「戳刺」：细长刀锋快速刺出并回收
            game_state["melee_effects"].append(ThrustEffect(swing_start, swing_end, self.get_visual_color()))
        else:
            game_state["melee_effects"].append(MeleeSwingEffect(swing_start, swing_end, self.get_visual_color()))
        damage = self.get_current_basic_damage() * self.get_target_attack_bonus(target)
        if self.job_name == "Smasher":
            apply_aoe_damage(
                self.pos + direction * 14,
                self.config.get("melee_aoe_radius", 0.0),
                damage,
                self.owner_id,
                game_state,
                source=self,
                damage_type="basic_melee",
            )
        else:
            target.take_damage(
                damage,
                source=self,
                damage_type="basic_melee",
                game_state=game_state,
            )
        if self.is_ninja() and self.ninja_shadow_stacks > 0:
            if isinstance(target, Character):
                target.apply_blind(1.2 + 0.2 * self.ninja_shadow_stacks)
            self.ninja_shadow_stacks = 0
            self.ninja_shadow_timer = 0.0
        spawn_attack_impact(game_state, target.pos, self.get_visual_color(), radius=max(11, int(self.radius * 1.1)), damage=damage)
        stun_duration = self.get_current_melee_stun_duration()
        if stun_duration > 0 and isinstance(target, Character):
            target.apply_stun(stun_duration)
        cooldown = self.get_basic_attack_cooldown()
        self.attack_cooldown = cooldown
        self.on_attack_committed()

    def fire_ranged_basic_attack(self, target, game_state):
        if self.is_soul_casket():
            return
        if self.design_fear_timer > 0:
            return
        targets = self.get_ranged_attack_targets(target, game_state)
        if self.succubus_barrage_timer > 0:
            direction = target.pos - self.pos
            if direction.length_squared() == 0:
                return
            direction = direction.normalize()
            damage = self.get_current_basic_damage() * self.get_target_attack_bonus(target)
            muzzle_pos = self.pos + direction * (self.radius + 6)
            for spread_index in range(SUCCUBUS_BARRAGE_PELLETS):
                offset = 0 if SUCCUBUS_BARRAGE_PELLETS == 1 else ((spread_index / (SUCCUBUS_BARRAGE_PELLETS - 1)) - 0.5) * SUCCUBUS_BARRAGE_SPREAD
                shot_dir = direction.rotate(offset)
                velocity = shot_dir * self.base_projectile_speed
                start = self.pos + shot_dir * (self.radius + 6)
                game_state["projectiles"].append(
                    Projectile(
                        start,
                        velocity,
                        self,
                        damage * SUCCUBUS_BARRAGE_DAMAGE_MULTIPLIER,
                        self.color,
                        source_kind="basic",
                        max_range=self.get_current_attack_range(),
                    )
                )
            spawn_attack_impact(game_state, muzzle_pos, self.color, radius=10, thickness=2, burst_count=5)
        else:
            for chosen in targets:
                direction = chosen.pos - self.pos
                if direction.length_squared() == 0:
                    continue
                damage = self.get_current_basic_damage() * self.get_target_attack_bonus(chosen)
                projectile_speed = self.base_projectile_speed
                if self.job_name == "Mage":
                    projectile_speed *= 1.0 + self.mage_arcane_stacks * MAGE_ARCANE_PROJECTILE_BONUS
                velocity = direction.normalize() * projectile_speed
                start = self.pos + velocity.normalize() * (self.radius + 6)
                projectile_on_hit = None
                if self.job_name == "Bard":

                    def bard_on_hit(projectile, target, dealt, hit_game_state):
                        if dealt > 0 and random.random() < BARD_BASIC_SLOW_CHANCE and hasattr(target, "apply_slow"):
                            target.apply_slow(BARD_BASIC_SLOW_FACTOR, BARD_BASIC_SLOW_DURATION)

                    projectile_on_hit = bard_on_hit
                game_state["projectiles"].append(
                    Projectile(
                        start,
                        velocity,
                        self,
                        damage,
                        self.color,
                        source_kind="basic",
                        max_range=self.get_current_attack_range(),
                        on_hit=projectile_on_hit,
                    )
                )
                spawn_attack_impact(game_state, start, self.color, radius=10, thickness=2, burst_count=4)
                if self.is_ninja() and self.ninja_shadow_stacks > 0 and chosen is target and isinstance(chosen, Character):
                    chosen.apply_blind(1.2 + 0.2 * self.ninja_shadow_stacks)
                    self.ninja_shadow_stacks = 0
                    self.ninja_shadow_timer = 0.0
        cooldown = self.get_basic_attack_cooldown()
        self.attack_cooldown = cooldown
        self.on_attack_committed()

    def fire_equipped_weapon(self, target, game_state):
        if (
            self.job_name == LIGHTWEAVER_JOB_NAME
            and getattr(self, "design_ray_channel_timer", 0.0) > 0
        ):
            return
        if self.held_weapon is None:
            return
        if self.job_name == COLLECTOR_JOB_NAME:
            self.collector_gain_random_weapon()
        self.attack_anim_timer = ATTACK_ANIM_DURATION

        weapon_def = WEAPON_DEFS[self.held_weapon["weapon_id"]]
        if weapon_def.get("special_kind") == "spear_thrust":
            direction = target.pos - self.pos
            if direction.length_squared() == 0:
                return
            direction = direction.normalize()
            start_pos = pygame.Vector2(self.pos)
            dash_distance = min(42.0, max(18.0, (target.pos - self.pos).length() - (target.radius + self.radius + 2.0)))
            self.pos += direction * dash_distance
            self.pos.x = clamp(self.pos.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
            self.pos.y = clamp(self.pos.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
            self.update_rect()
            game_state["melee_effects"].append(MeleeSwingEffect(start_pos, self.pos + direction * (target.radius + 10), self.get_visual_color()))
            game_state["beam_events"].append(BeamEvent(start_pos, self.pos, (86, 224, 232)))
            damage = self.get_current_basic_damage() * 2.0 * self.get_target_attack_bonus(target)
            dealt = target.take_damage(
                damage,
                source=self,
                damage_type="basic_melee",
                game_state=game_state,
            )
            if dealt > 0:
                spawn_attack_impact(game_state, target.pos, (86, 224, 232), radius=12, thickness=2, burst_count=6)
                self.heal(40.0)
                self.phantom_lancer_throw_speed_timer = PHANTOM_LANCER_THROW_SPEED_DURATION
                self.phantom_lancer_spear_hunt_timer = max(self.phantom_lancer_spear_hunt_timer, PHANTOM_LANCER_SPEAR_HUNT_DURATION)
                if self.phantom_lancer_spear_charges <= 1:
                    self.clear_weapon()
                if self.phantom_lancer_spear_charges > 0:
                    self.phantom_lancer_spear_charges -= 1
                if random.random() < 0.5:
                    cast_design_skill(self, game_state, "phantom_lancer_throw")
        elif self.held_weapon["weapon_id"] == "Staff":
            targets = [candidate for candidate in get_targetables(game_state) if candidate.owner_id != self.owner_id]
            if not targets:
                return
            for _ in range(weapon_def["burst_count"]):
                chosen = random.choice(targets)
                direction = chosen.pos - self.pos
                if direction.length_squared() == 0:
                    direction = random_unit_vector()
                velocity = direction.normalize() * weapon_def["projectile_speed"]
                start = self.pos + velocity.normalize() * (self.radius + 6)
                game_state["projectiles"].append(
                    Projectile(
                        start,
                        velocity,
                        self,
                        weapon_def["damage"] * self.get_target_attack_bonus(chosen),
                        weapon_def["projectile_color"],
                        source_kind="weapon_staff",
                        homing_strength=weapon_def["homing"],
                        homing_target_id=id(chosen),
                        max_range=None,
                    )
                )
            trigger_screen_shake(game_state, SCREEN_SHAKE_STAFF)
        else:
            direction = target.pos - self.pos
            if direction.length_squared() == 0:
                return
            direction = direction.normalize().rotate(random.uniform(-weapon_def["spread_deg"], weapon_def["spread_deg"]))
            velocity = direction * weapon_def["projectile_speed"]
            start = self.pos + direction * (self.radius + 6)
            game_state["projectiles"].append(
                Projectile(
                    start,
                    velocity,
                    self,
                    weapon_def["damage"] * self.get_target_attack_bonus(target),
                    weapon_def["projectile_color"],
                    source_kind=f"weapon_{self.held_weapon['weapon_id'].lower()}",
                    stun_duration=weapon_def["stun_duration"],
                    max_range=weapon_def["range"],
                )
            )

        cooldown = self.get_weapon_attack_cooldown(weapon_def["fire_interval"])
        self.attack_cooldown = cooldown
        if self.job_name == COLLECTOR_JOB_NAME:
            self.collector_fire_orbiting_weapons(target, game_state)
        self.on_attack_committed()
        # 冷锋枪(spear_thrust)分支可能在上面 clear_weapon() 把 held_weapon 置 None，
        # 故弹药结算需在冷却/提交之后、并以 None 守卫包裹，避免 AttributeError。
        if self.held_weapon is not None:
            if not self.held_weapon.get("infinite_ammo"):
                self.held_weapon["ammo"] -= 1
            self.held_weapon["cooldown"] = cooldown
            if self.held_weapon["ammo"] <= 0:
                self.clear_weapon()

    def cast_skill(self, game_state):
        if getattr(self, "design_rampart_held", False):
            return
        if getattr(self, "design_powder_dying", False):
            return
        if self.is_twin_mirror() and getattr(self, "twin_mirror_chant_timer", 0.0) > 0:
            return
        if not self.alive or self.clone_mode is not None:
            return
        if self.design_banished:
            return
        # 施法失败后的短重试冷却：避免"满蓝但技能无条件释放"的角色每帧空转
        if self.design_cast_retry_cooldown > 0:
            return

        skill_id = self.config["skill_id"]
        if skill_id == "spring_surge":
            # 【甘泉涌动】：MP满100清空；全体友方恢复25%自身最大生命+3秒30%减伤
            if float(self.mp) + 1e-6 < SPRING_SURGE_CHARGE_MAX:
                return
            self.mp = 0.0
            for unit in get_targetables(game_state):
                if (
                    not getattr(unit, "alive", False)
                    or unit.owner_id != self.owner_id
                    or not hasattr(unit, "heal")
                    or not hasattr(unit, "max_hp")
                ):
                    continue
                amount = float(
                    math.floor(float(unit.max_hp) * SPRING_SURGE_HEAL_RATIO + 1e-9)
                )
                if unit.hp < unit.max_hp:
                    unit.heal(amount)
                try:
                    unit.design_spring_guard_timer = SPRING_SURGE_GUARD_DURATION
                except AttributeError:
                    pass
            if game_state is not None:
                try:
                    spawn_attack_impact(game_state, self.pos, (120, 232, 190), radius=70, thickness=3, burst_count=16)
                except (NameError, TypeError):
                    pass
            return
        if self.is_design_role():
            if self.silence_timer > 0:
                return
            if self.stun_timer > 0 and self.design_meta.get("skill_token") not in {"phase_shift", "sunfire_kagura"}:
                return
            rainmender_mp_before = None
            if self.job_name == RAINMENDER_JOB_NAME:
                rainmender_mp_before = max(0.0, float(self.mp))
            if cast_design_skill(self, game_state):
                if self.job_name == RAINMENDER_JOB_NAME:
                    # 曦光祝祷固定消耗80MP，不按“清空全部MP”处理
                    spent_mp = min(
                        RAINMENDER_SKILL_MP_COST,
                        rainmender_mp_before or 0.0,
                    )
                    self.mp = max(
                        0.0,
                        (rainmender_mp_before or 0.0)
                        - RAINMENDER_SKILL_MP_COST,
                    )
                elif self.job_name == CHARGE_MASTER_JOB_NAME:
                    # 能量强夺以【能量充能】为专属资源，不消耗MP
                    spent_mp = 0.0
                else:
                    spent_mp = max(0.0, self.mp)
                    self.mp = 0.0
                self.on_mp_spent(spent_mp, game_state)
                self.apply_builder_self_interrupt()
                self.apply_sanctuary_ally_shield(game_state)
                add_design_effect(
                    game_state,
                    DesignEffect(
                        "skill_precast",
                        self,
                        pygame.Vector2(self.pos),
                        radius=self.radius + 10,
                        lifetime=SKILL_PRECAST_DURATION,
                    ),
                )
            else:
                # 技能条件不满足（如无队友可分蓝）：0.35 秒后再试，避免每帧空转
                self.design_cast_retry_cooldown = 0.35
            return
        if self.stun_timer > 0 and skill_id != "time_rewind":
            return

        self.mp = 0.0
        self.apply_builder_self_interrupt()
        self.apply_sanctuary_ally_shield(game_state)
        if skill_id == "knight_guard":
            self.knight_valor_stacks = KNIGHT_VALOR_LAYERS
            self.shield_timer = KNIGHT_SHIELD_DURATION
            self.guard_timer = KNIGHT_GUARD_DURATION
            self.knight_recorded_damage = 0.0
            self.knight_backlash_timer = 0.0
            self.knight_backlash_tick_accumulator = 0.0
            self.knight_backlash_tick_damage = 0.0
        elif skill_id == "mage_nova":
            arcane_stacks = self.mage_arcane_stacks
            projectile_count = 8 + arcane_stacks
            projectile_damage = MAGE_NOVA_DAMAGE * (1.0 + arcane_stacks * MAGE_ARCANE_DAMAGE_BONUS)
            projectile_speed = 250.0 * (1.0 + arcane_stacks * MAGE_ARCANE_PROJECTILE_BONUS)
            for index in range(projectile_count):
                angle = math.tau * index / projectile_count
                direction = pygame.Vector2(math.cos(angle), math.sin(angle))
                game_state["projectiles"].append(
                    Projectile(
                        self.pos + direction * (self.radius + 6),
                        direction * projectile_speed,
                        self,
                        projectile_damage,
                        (205, 165, 255),
                        source_kind="mage_nova",
                        pierce=True,
                        slow_amount=SLOW_FACTOR,
                        slow_duration=SLOW_DURATION,
                    )
                )
            if arcane_stacks >= MAGE_ARCANE_MAX_STACKS:
                add_design_effect(
                    game_state,
                    DesignEffect(
                        "arcane_field",
                        self,
                        self.pos,
                        radius=MAGE_ARCANE_FIELD_RADIUS,
                        lifetime=MAGE_ARCANE_FIELD_DURATION,
                        damage=MAGE_ARCANE_FIELD_DAMAGE,
                        slow=MAGE_ARCANE_FIELD_SLOW,
                        slow_duration=MAGE_ARCANE_FIELD_TICK,
                        tick=MAGE_ARCANE_FIELD_TICK,
                    ),
                )
                self.mage_arcane_field_timer = MAGE_ARCANE_FIELD_DURATION
                self.mage_arcane_field_tick_accumulator = 0.0
            self.mage_arcane_stacks = 0
            self.mage_burn_timer = max(self.mage_burn_timer, MAGE_SELF_DOT_DURATION)
        elif skill_id == "assassin_blink":
            # 刺客【背刺连斩】：闪到目标朝向的反方向（背后），
            # 造成 3 次（15 + 60% 攻击力）物理伤害，并施加 3 秒虚弱
            target = select_lowest_hp_enemy(self, game_state["characters"])
            if target is not None:
                # 目标朝向：优先用其移动方向，静止时退化为"刺客所在方向"
                facing = getattr(target, "vel", None)
                if facing is None or facing.length_squared() <= 1.0:
                    facing = self.pos - target.pos
                if facing.length_squared() <= 1.0:
                    facing = random_unit_vector()
                facing = facing.normalize()
                # 朝向的反方向 = 背后
                destination = target.pos - facing * (target.radius + self.radius + 4)
                self.pos.x = clamp(destination.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
                self.pos.y = clamp(destination.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
                self.update_rect()
                per_hit = ASSASSIN_DAMAGE_BASE + self.get_current_basic_damage() * ASSASSIN_ATTACK_RATIO
                for _hit_index in range(ASSASSIN_HITS):
                    if not target.alive:
                        break
                    target.take_damage(per_hit, source=self, damage_type="assassin_blink", game_state=game_state)
                    spawn_attack_impact(game_state, target.pos, (226, 96, 120), radius=16, thickness=2, burst_count=6)
                if target.alive:
                    target.apply_weak(ASSASSIN_WEAK_DURATION)
                self.assassin_haste_timer = 1.0
        elif skill_id == "berserker_spin":
            self.berserker_spin_timer = BERSERKER_SPIN_DURATION
            self.berserker_tick_accumulator = 0.0
            self.berserker_spin_visual_timer = 0.0
            # D: 起手一次性圈闪（快速展开到范围边界）
            spawn_attack_impact(game_state, self.pos, (255, 90, 90), radius=BERSERKER_SPIN_RADIUS, thickness=3, lifetime=0.22, burst_count=14)
        elif skill_id == "sniper_beam":
            target = select_farthest_enemy(self, game_state["characters"])
            if target is not None:
                direction = target.pos - self.pos
                if direction.length_squared() == 0:
                    direction = pygame.Vector2(1, 0)
                self.sniper_beam_direction = direction.normalize()
                self.sniper_charge_timer = SNIPER_CHARGE_TIME
                self.sniper_stationary_ready = False
                self.sniper_stationary_timer = 0.0
        elif skill_id == "necro_summon":
            angles = (-0.8, 0.8)
            for angle in angles:
                direction = self.recent_move_dir.rotate_rad(angle)
                spawn_pos = self.pos + direction * 18
                game_state["summons"].append(Summon(self, spawn_pos, summon_type="skeleton"))
        if skill_id == "paladin_heal":
            # 【神圣治愈】：立刻回复 + 5 秒持续回复 + 3 次强化普攻
            self.heal(PALADIN_HEAL_INSTANT_BASE + self.max_hp * PALADIN_HEAL_INSTANT_HP_RATIO)
            self.paladin_hot_timer = PALADIN_HOT_DURATION
            self.paladin_hot_accumulator = 0.0
            self.paladin_empower_attacks = PALADIN_EMPOWER_ATTACKS
            self.paladin_buff_timer = PALADIN_BUFF_DURATION
            self.paladin_tick_accumulator = 0.0
        elif skill_id == "ninja_decoy":
            game_state["decoys"].append(Decoy(self, self.pos))
            dash_dir = -self.recent_move_dir if self.recent_move_dir.length_squared() > 0 else -self.wander_dir
            if dash_dir.length_squared() == 0:
                dash_dir = random_unit_vector()
            dash_dir = dash_dir.normalize()
            self.pos += dash_dir * 70
            self.pos.x = clamp(self.pos.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
            self.pos.y = clamp(self.pos.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
            self.vel += dash_dir * 90
            self.ninja_dash_timer = 0.45
            self.update_rect()
        elif skill_id == "bomber_mines":
            # 朝最近敌人方向扇形散射丢出 3 颗地雷
            target = select_nearest_enemy(self, game_state["characters"])
            if target is not None:
                basis = target.pos - self.pos
            else:
                basis = self.recent_move_dir if self.recent_move_dir.length_squared() > 0 else self.wander_dir
            if basis.length_squared() == 0:
                basis = random_unit_vector()
            basis = basis.normalize()
            spread_angles = (-0.28, 0.0, 0.28)
            for angle in spread_angles:
                direction = basis.rotate_rad(angle)
                placement = self.pos + direction * 90
                placement.x = clamp(placement.x, ARENA_RECT.left + 10, ARENA_RECT.right - 10)
                placement.y = clamp(placement.y, ARENA_RECT.top + 10, ARENA_RECT.bottom - 10)
                game_state["mines"].append(Mine(self, placement))
        elif skill_id == "vampire_drain":
            # 【血之渴求】：10 秒内移速 +50%，每 0.5 秒对最近敌人造成
            # ceil(10 + 33% 攻击力) 法术伤害并回复伤害 200%（不触发充能）
            self.vampire_ult_timer = VAMPIRE_ULT_DURATION
            self.vampire_ult_tick = 0.0
            self.vampire_channel_target_id = None
        elif skill_id == "illusion_twins":
            # 基础 1 个分身；每 5 层镜影额外 +1 个，并延长 5 秒
            tiers = int(self.illusion_mirror_stacks) // ILLUSION_CLONE_PER_STACK
            clone_count = 1 + tiers
            clone_duration = ILLUSION_CLONE_DURATION + tiers * ILLUSION_CLONE_DURATION_PER_TIER
            spread_angles = (-0.65, 0.0, 0.65, 1.15, -1.15, 1.9)
            for angle in spread_angles[:clone_count]:
                direction = self.recent_move_dir.rotate_rad(angle) if self.recent_move_dir.length_squared() > 0 else random_unit_vector()
                direction = direction.normalize() if direction.length_squared() > 0 else random_unit_vector()
                spawn_pos = self.pos + direction * 24
                spawn_pos.x = clamp(spawn_pos.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
                spawn_pos.y = clamp(spawn_pos.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
                game_state["characters"].append(
                    Character(
                        self.job_name,
                        self.id,
                        spawn_pos,
                        owner_id=self.owner_id,
                        is_main_character=False,
                        clone_config={"mode": "illusion", "duration": clone_duration},
                    )
                )
        elif skill_id == "behemoth_stomp":
            # 【践踏】：(25 + 100% 攻击力) 物理伤害；满层时伤害 +50%
            stomp_damage = BEHEMOTH_STOMP_DAMAGE + self.get_current_basic_damage() * BEHEMOTH_STOMP_ATTACK_RATIO
            if self.behemoth_stone_stacks >= BEHEMOTH_STONE_STACK_MAX:
                stomp_damage *= 1.0 + BEHEMOTH_STONE_ATTACK_BONUS
            for target in get_targetables(game_state):
                if not target.alive or target.owner_id == self.owner_id:
                    continue
                if (target.pos - self.pos).length() <= BEHEMOTH_STOMP_RADIUS + getattr(target, "radius", 0):
                    target.take_damage(stomp_damage, source=self, damage_type="behemoth_stomp", game_state=game_state)
                    if hasattr(target, "apply_stun"):
                        target.apply_stun(BEHEMOTH_STOMP_STUN)
            # 真实护盾：5% 最大生命；满层时获得量 +50%
            shield_gain = self.max_hp * BEHEMOTH_TRUE_SHIELD_HP_RATIO
            if self.behemoth_stone_stacks >= BEHEMOTH_STONE_STACK_MAX:
                shield_gain *= 1.0 + BEHEMOTH_STONE_ATTACK_BONUS
            self.add_true_shield(shield_gain)
        elif skill_id == "toxic_nova":
            # 向最近敌人丢毒瓶：命中造成 40 物理伤害，并在其脚下展开毒阵
            target = select_nearest_enemy(self, game_state["characters"])
            if target is not None:
                target.take_damage(
                    TOXIC_BOTTLE_DAMAGE, source=self,
                    damage_type="design_physical_toxic_bottle", game_state=game_state,
                )
                field_pos = pygame.Vector2(target.pos)
            else:
                field_pos = pygame.Vector2(self.pos)
            game_state["poison_fields"].append(PoisonField(self, field_pos))
        elif skill_id == "absolute_zero":
            # 【霜锥降临】：对最近敌人发射巨型冰锥
            target = select_nearest_enemy(self, game_state["characters"])
            if target is not None:
                cone_damage = FROST_CONE_DAMAGE_BASE + self.get_current_basic_damage() * FROST_CONE_DAMAGE_RATIO
                target.take_damage(
                    cone_damage, source=self,
                    damage_type="design_physical_frost_cone", game_state=game_state,
                )
                # 结冰 debuff（对 BOSS 效果减半）
                scale = FROST_FREEZE_BOSS_SCALE if self._target_is_boss(target) else 1.0
                target.design_freeze_debuff_timer = FROST_FREEZE_DEBUFF_DURATION
                target.design_freeze_debuff_slow = FROST_FREEZE_SLOW * scale
                # 降雪：150 半径内每 1 秒 (20 + 50% 攻击力) 法术伤害，持续 5 秒
                game_state.setdefault("frost_snow_fields", []).append(
                    {
                        "owner": self,
                        "owner_id": self.owner_id,
                        "pos": pygame.Vector2(target.pos),
                        "radius": FROST_SNOW_RADIUS,
                        "lifetime": FROST_SNOW_DURATION,
                        "tick": 0.0,
                        "damage": FROST_SNOW_DAMAGE_BASE + self.get_current_basic_damage() * FROST_SNOW_DAMAGE_RATIO,
                    }
                )
        elif skill_id == "dragon_breath":
            self.pyro_breath_timer = PYRO_BREATH_DURATION
            self.pyro_breath_tick_accumulator = 0.0
        elif skill_id == "time_rewind":
            self.clear_negative_states()
            self.rewind_to_snapshot(game_state["elapsed_time"])
        elif skill_id == "qi_wave":
            # 【崩拳冲击】：对 50 距离内一名敌人打出冲击波
            target = None
            for unit in get_targetables(game_state):
                if not getattr(unit, "alive", False) or unit.owner_id == self.owner_id:
                    continue
                if (unit.pos - self.pos).length() <= MONK_WAVE_RANGE + getattr(unit, "radius", 0.0):
                    if target is None or (unit.pos - self.pos).length_squared() < (target.pos - self.pos).length_squared():
                        target = unit
            if target is not None:
                wave_damage = (
                    MONK_WAVE_BASE
                    + self.get_current_basic_damage() * MONK_WAVE_ATTACK_RATIO
                    + self.max_hp * MONK_WAVE_HP_RATIO
                )
                target.take_damage(
                    wave_damage, source=self,
                    damage_type="design_physical_monk_wave", game_state=game_state,
                )
                # 击退 100 距离
                push_dir = target.pos - self.pos
                if push_dir.length_squared() > 1e-6:
                    push_dir = push_dir.normalize()
                else:
                    push_dir = random_unit_vector()
                old_pos = pygame.Vector2(target.pos)
                target.pos += push_dir * MONK_WAVE_KNOCKBACK
                target.pos.x = clamp(target.pos.x, ARENA_RECT.left + target.radius, ARENA_RECT.right - target.radius)
                target.pos.y = clamp(target.pos.y, ARENA_RECT.top + target.radius, ARENA_RECT.bottom - target.radius)
                target.update_rect()
                # 眩晕 5 秒
                if hasattr(target, "apply_stun"):
                    target.apply_stun(MONK_WAVE_STUN)
                # 击退路径撞到其他敌人：双方各受 5% 目标现存生命的真实伤害
                collision_damage = target.hp * MONK_WAVE_COLLISION_HP_RATIO
                for other in get_targetables(game_state):
                    if other is target or not getattr(other, "alive", False):
                        continue
                    if other.owner_id == self.owner_id:
                        continue
                    if (other.pos - target.pos).length() <= other.radius + target.radius + 4:
                        other.take_damage(
                            collision_damage, source=self,
                            damage_type="true_monk_wave_collision", game_state=game_state,
                        )
                        if target.alive:
                            target.take_damage(
                                collision_damage, source=self,
                                damage_type="true_monk_wave_collision", game_state=game_state,
                            )
                game_state["beam_events"].append(BeamEvent(old_pos, target.pos, (255, 230, 120)))
                spawn_attack_impact(game_state, target.pos, (255, 220, 140), radius=26, thickness=3, burst_count=12)
        elif skill_id == "missile_barrage":
            # 【增压】：攻击力 +100%、普攻改 12 连发，MP 停止积累，持续到死亡
            self.mech_overdrive = True
            return
        elif False:
            enemies = [enemy for enemy in get_targetables(game_state) if enemy.alive and enemy.owner_id != self.owner_id]
            if enemies:
                target_pool = random.sample(enemies, min(MECH_MISSILE_TARGETS, len(enemies)))
                for _ in range(MECH_MISSILE_COUNT):
                    chosen = random.choice(target_pool)
                    direction = chosen.pos - self.pos
                    if direction.length_squared() == 0:
                        direction = random_unit_vector()
                    velocity = direction.normalize() * 210.0
                    start = self.pos + velocity.normalize() * (self.radius + 8)
                    game_state["projectiles"].append(
                        Projectile(
                            start,
                            velocity,
                            self,
                            0.0,
                            (184, 194, 208),
                            source_kind="missile_barrage",
                            homing_strength=7.0,
                            homing_target_id=id(chosen),
                            max_range=WEAPON_RANGE_INFINITE,
                            explosion_radius=MECH_MISSILE_BLAST_RADIUS,
                            explosion_damage=MECH_MISSILE_DAMAGE,
                            explosion_damage_type="missile_barrage",
                        )
                    )
        elif skill_id == "bear_form":
            if self.druid_form_timer <= 0 and self.druid_bonus_hp_active <= 0:
                _bonus = self.max_hp * DRUID_FORM_BONUS_HP_RATIO
                self.max_hp += _bonus
                self.druid_bonus_hp_active = _bonus
            self.druid_form_timer = DRUID_FORM_DURATION
            self.radius = self.base_radius * 1.5
            self.heal(DRUID_FORM_HEAL)
            self.update_rect()
        elif skill_id == "chain_lightning":
            current = select_nearest_enemy(self, game_state["characters"])
            hit_ids = set()
            last_pos = pygame.Vector2(self.pos)
            bounce_count = 0
            while current is not None and bounce_count < ELECTRO_CHAIN_BOUNCES:
                chain_damage = ELECTRO_CHAIN_DAMAGE + self.get_current_basic_damage() * ELECTRO_CHAIN_ATTACK_RATIO
                current.take_damage(chain_damage, source=self, damage_type="design_spell_chain_lightning", game_state=game_state)
                if hasattr(current, "apply_doom"):
                    current.apply_doom(ELECTRO_DOOM_DURATION)
                game_state["beam_events"].append(BeamEvent(last_pos, current.pos, (255, 232, 90)))
                hit_ids.add(current.owner_id)
                last_pos = pygame.Vector2(current.pos)
                bounce_count += 1
                next_targets = [
                    target
                    for target in get_targetables(game_state)
                    if target.alive and target.owner_id != self.owner_id and target.owner_id not in hit_ids
                ]
                if not next_targets:
                    break
                current = min(next_targets, key=lambda target: (target.pos - last_pos).length_squared())
        elif skill_id == "mind_control":
            target = select_nearest_enemy(self, game_state["characters"])
            if target is not None:
                target.apply_control(self.owner_id, PUPPETEER_CONTROL_DURATION)
        elif skill_id == "ground_slam":
            target = select_nearest_enemy(self, game_state["characters"])
            leap_pos = pygame.Vector2(target.pos if target is not None else self.pos + self.recent_move_dir * 80)
            leap_pos.x = clamp(leap_pos.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
            leap_pos.y = clamp(leap_pos.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
            self.smasher_leap_target = leap_pos
            self.smasher_leap_timer = SMASHER_LEAP_DURATION
            self.vel *= 0.0
        elif skill_id == "charm_kiss":
            # 【魅惑之吻】：最近敌人受 (40 + 150% 攻击力) 法术伤害，魅惑 3 秒，
            # 并施加 5 秒法术脆弱（受到法术伤害 +50%）
            prey = select_nearest_enemy(self, game_state["characters"])
            if prey is not None:
                kiss_damage = SUCCUBUS_KISS_BASE + self.get_current_basic_damage() * SUCCUBUS_KISS_ATTACK_RATIO
                prey.take_damage(
                    kiss_damage, source=self,
                    damage_type="design_spell_charm_kiss", game_state=game_state,
                )
                if hasattr(prey, "apply_charm"):
                    prey.apply_charm(self.owner_id, SUCCUBUS_CHARM_DURATION)
                prey.design_spell_vulnerable_timer = SUCCUBUS_VULNERABLE_DURATION
                prey.design_spell_vulnerable_amp = SUCCUBUS_VULNERABLE_AMP
                try:
                    spawn_attack_impact(game_state, prey.pos, (255, 140, 190), radius=22, thickness=3, burst_count=14)
                except (NameError, TypeError):
                    pass
        elif False:
            target = select_nearest_enemy(self, game_state["characters"])
            if target is not None:
                direction = target.pos - self.pos
                if direction.length_squared() == 0:
                    direction = random_unit_vector()
                velocity = direction.normalize() * SUCCUBUS_KISS_SPEED
                start = self.pos + velocity.normalize() * (self.radius + 6)
                game_state["projectiles"].append(
                    Projectile(
                        start,
                        velocity,
                        self,
                        10.0,
                        (255, 122, 210),
                        source_kind="charm_kiss",
                        charm_duration=SUCCUBUS_CHARM_DURATION,
                        max_range=self.get_current_attack_range(),
                    )
                )
                self.succubus_barrage_timer = SUCCUBUS_CHARM_DURATION
        if skill_id == "bullet_rain":
            # 【枪林弹雨】：3 秒内不可移动，随机 360 度喷 40 发子弹
            self.vel *= 0.0
            self.gunslinger_barrage_timer = GUNSLINGER_BARRAGE_DURATION
            self.gunslinger_barrage_fired = 0
        elif skill_id == "energy_bulwark":
            facing = self.recent_move_dir if self.recent_move_dir.length_squared() > 0 else self.wander_dir
            if facing.length_squared() == 0:
                facing = pygame.Vector2(1, 0)
            game_state["shield_walls"].append(ShieldWall(self, facing))
        elif skill_id == "bladestorm_dash":
            enemies = [enemy for enemy in get_targetables(game_state) if enemy.alive and enemy.owner_id != self.owner_id]
            enemies.sort(key=lambda enemy: (enemy.pos - self.pos).length_squared())
            self.swordmaster_invuln_timer = SWORDMASTER_INVULN_DURATION
            if game_state is not None:
                spawn_damage_text(game_state, self, 0.0, text="无敌斩", color=(255, 255, 255))
            for slash_index in range(SWORDMASTER_SLASH_COUNT):
                if not enemies:
                    break
                target = enemies[slash_index % len(enemies)]
                blink_direction = random_unit_vector()
                blink_distance = target.radius + self.radius + 2
                destination = target.pos + blink_direction * blink_distance
                self.pos.x = clamp(destination.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
                self.pos.y = clamp(destination.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
                self.recent_move_dir = (target.pos - self.pos).normalize() if (target.pos - self.pos).length_squared() > 0 else blink_direction
                self.update_rect()
                game_state["melee_effects"].append(MeleeSwingEffect(self.pos, target.pos, self.get_visual_color()))
                game_state["beam_events"].append(BeamEvent(self.pos, target.pos, (255, 255, 255)))
                spawn_attack_impact(game_state, target.pos, (255, 255, 255), radius=14, thickness=2, burst_count=8)
                slash_damage = self.get_current_basic_damage() * SWORDMASTER_SLASH_DAMAGE_MULTIPLIER
                target.take_damage(slash_damage, source=self, damage_type="bladestorm_dash", game_state=game_state)
            self.swordmaster_haste_timer = SWORDMASTER_HASTE_DURATION
        elif skill_id == "hurricane_storm":
            self.windrunner_storm_timer = WINDRUNNER_STORM_DURATION
        elif skill_id == "doom_curse":
            # 【厄运诅咒】：标记当前血量最高的敌人，5 秒内移速减半并多承受 30% 伤害
            target = select_highest_hp_enemy(self, game_state["characters"])
            if target is not None:
                target.hex_curse_timer = max(getattr(target, "hex_curse_timer", 0.0), HEX_CURSE_DURATION)
                if hasattr(target, "apply_slow"):
                    target.apply_slow(0.5, HEX_CURSE_DURATION)
                try:
                    spawn_attack_impact(game_state, target.pos, (196, 132, 220), radius=20, thickness=3, burst_count=12)
                except (NameError, TypeError):
                    pass
            # 被动【咒印护体】：施放技能获得 50% 最大生命护盾
            self.add_true_shield(self.max_hp * HEX_SHIELD_HP_RATIO)
        elif skill_id == "chaos_law":
            # 【混沌法则】：五选一的完全随机效果，各 20%
            roll = random.uniform(0.0, 100.0)
            if roll < 20.0:
                # 回复 15% 最大生命
                self.heal(self.max_hp * 0.15)
            elif roll < 40.0:
                # 混沌惩戒：(50 + 150% 攻击力) 真实伤害
                target = select_random_targetable(self, game_state)
                if target is not None:
                    smite = 50.0 + self.get_current_basic_damage() * 1.50
                    target.take_damage(smite, source=self, damage_type="true_chaos_smite", game_state=game_state)
            elif roll < 60.0:
                # 混沌重击：(30 + 100% 攻击力) 物理伤害 + 1.5 秒眩晕
                target = select_nearest_enemy(self, game_state["characters"])
                if target is not None:
                    heavy = 30.0 + self.get_current_basic_damage() * 1.00
                    target.take_damage(heavy, source=self, damage_type="design_physical_chaos_heavy", game_state=game_state)
                    if hasattr(target, "apply_stun"):
                        target.apply_stun(1.5)
            elif roll < 80.0:
                # 全屏震荡：所有敌人眩晕 1.5 秒
                for target in get_targetables(game_state):
                    if target.alive and target.owner_id != self.owner_id and hasattr(target, "apply_stun"):
                        target.apply_stun(1.5)
            else:
                # 追踪弹幕：10 发，每发 30% 攻击力
                target = select_nearest_enemy(self, game_state["characters"])
                if target is not None:
                    bolt_damage = self.get_current_basic_damage() * 0.30
                    for index in range(10):
                        angle_offset = random.uniform(-18.0, 18.0)
                        direction = target.pos - self.pos
                        if direction.length_squared() == 0:
                            direction = random_unit_vector()
                        direction = direction.normalize().rotate_rad(math.radians(angle_offset))
                        start = self.pos + direction * (self.radius + 4)
                        game_state["projectiles"].append(
                            Projectile(
                                start,
                                direction * 320.0,
                                self,
                                bolt_damage,
                                self.color,
                                source_kind="chaos_bolt",
                                max_range=320.0,
                                homing_strength=3.2,
                                homing_target_id=target.owner_id,
                            )
                        )
        elif skill_id == "ultimate_bounty":
            enemies = [
                enemy
                for enemy in game_state["characters"]
                if enemy.alive and enemy.owner_id != self.owner_id and getattr(enemy, "is_main_character", True)
            ]
            if enemies:
                chosen = random.choice(enemies)
                self.bounty_target_id = chosen.owner_id
                for unit in game_state["characters"]:
                    unit.is_bounty_target = False
                chosen.is_bounty_target = True
        elif skill_id == "stone_spikes":
            enemies = [enemy for enemy in game_state["characters"] if enemy.alive and enemy.owner_id != self.owner_id]
            if enemies:
                for target in random.sample(enemies, min(3, len(enemies))):
                    spike_damage = (
                        GEOMANCER_SPIKE_DAMAGE
                        + target.max_hp * GEOMANCER_SPIKE_TARGET_HP_RATIO
                        + self.get_current_basic_damage() * GEOMANCER_SPIKE_ATTACK_RATIO
                    )
                    target.take_damage(spike_damage, source=self, damage_type="design_physical_stone_spikes", game_state=game_state)
                    target.apply_root(GEOMANCER_ROOT_DURATION)
                    game_state["beam_events"].append(BeamEvent(target.pos + pygame.Vector2(0, 24), target.pos, (168, 120, 80)))
        elif skill_id == "battle_song":
            for target in game_state["characters"]:
                if target.alive and target.owner_id == self.owner_id and (target.pos - self.pos).length() <= BARD_SONG_RADIUS + target.radius:
                    target.bard_song_timer = max(target.bard_song_timer, BARD_SONG_DURATION)
        elif skill_id == "lightning_totem":
            for totem in game_state.get("totems", []):
                if totem.alive and totem.owner_id == self.owner_id:
                    totem.alive = False
            game_state["totems"].append(Totem(self, self.pos))
        elif skill_id == "fatal_duel":
            target = select_nearest_enemy(self, game_state["characters"])
            if target is not None:
                direction = target.pos - self.pos
                if direction.length_squared() == 0:
                    direction = self.recent_move_dir if self.recent_move_dir.length_squared() > 0 else random_unit_vector()
                direction = direction.normalize()
                destination = self.pos + direction * (self.radius + target.radius + 4)
                target.pos.x = clamp(destination.x, ARENA_RECT.left + target.radius, ARENA_RECT.right - target.radius)
                target.pos.y = clamp(destination.y, ARENA_RECT.top + target.radius, ARENA_RECT.bottom - target.radius)
                target.vel *= 0.0
                target.apply_root(GLADIATOR_DUEL_DURATION)
                target.duel_haste_timer = max(target.duel_haste_timer, GLADIATOR_DUEL_DURATION)
                target.update_rect()
                self.gladiator_duel_timer = GLADIATOR_DUEL_DURATION
                game_state["beam_events"].append(BeamEvent(self.pos, target.pos, (212, 170, 116)))
        elif skill_id == "soul_siphon":
            hp_cost = min(WARLOCK_SKILL_HP_COST, max(0.0, self.hp - 1.0))
            if hp_cost > 0:
                self.take_damage(hp_cost, source=self, damage_type="true_soul_siphon_cost", game_state=game_state)
            target = select_nearest_enemy(self, game_state["characters"])
            direction = self.recent_move_dir if self.recent_move_dir.length_squared() > 0 else pygame.Vector2(1, 0)
            if target is not None and (target.pos - self.pos).length_squared() > 0:
                direction = (target.pos - self.pos).normalize()
            else:
                direction = direction.normalize()
            beam_start = self.pos
            beam_end = self.pos + direction * WARLOCK_BEAM_RANGE
            game_state["beam_events"].append(BeamEvent(beam_start, beam_end, (96, 214, 136)))
            hits = 0
            for victim in get_targetables(game_state):
                if not victim.alive or victim.owner_id == self.owner_id:
                    continue
                if distance_point_to_segment(victim.pos, beam_start, beam_end) <= victim.radius + WARLOCK_BEAM_WIDTH:
                    dealt = victim.take_damage(WARLOCK_BEAM_DAMAGE, source=self, damage_type="soul_siphon", game_state=game_state)
                    if dealt > 0:
                        hits += 1
            for _ in range(hits):
                self.heal(max(0.0, self.max_hp - self.hp) * 0.2)
        elif skill_id == "overclock_weapon":
            weapon_id = random.choice(WEAPON_ORB_POOL)
            weapon_def = WEAPON_DEFS[weapon_id]
            self.held_weapon = {
                "weapon_id": weapon_id,
                "ammo": weapon_def["ammo"],
                "cooldown": 0.0,
                "overclocked": True,
                "infinite_ammo": True,
            }
            self.tinkerer_overclock_timer = TINKERER_OVERCLOCK_DURATION
        elif skill_id == "skyfall_strike":
            enemies = [enemy for enemy in get_targetables(game_state) if enemy.alive and enemy.owner_id != self.owner_id]
            if enemies:
                best_target = max(
                    enemies,
                    key=lambda enemy: (
                        sum(1 for other in enemies if (other.pos - enemy.pos).length() <= VALKYRIE_SLAM_RADIUS),
                        -sum((other.pos - enemy.pos).length() for other in enemies),
                    ),
                )
                self.valkyrie_dive_target = pygame.Vector2(best_target.pos)
            else:
                self.valkyrie_dive_target = pygame.Vector2(self.pos)
            self.valkyrie_dive_timer = VALKYRIE_DIVE_DURATION
            self.vel *= 0.0
        elif skill_id == "revenge_thorns":
            self.dark_reflect_timer = DARK_REFLECT_DURATION
        elif skill_id == "telekinetic_redirect":
            candidates = [enemy for enemy in game_state["characters"] if enemy.alive and enemy.owner_id != self.owner_id]
            if candidates:
                target = random.choice(candidates)
                for projectile in game_state["projectiles"]:
                    if projectile.alive and projectile.owner_id != target.owner_id:
                        projectile.homing_target_id = id(target)
                        projectile.homing_strength = max(projectile.homing_strength, PSIONIC_REDIRECT_HOMING)
                game_state["beam_events"].append(BeamEvent(self.pos, target.pos, (255, 126, 228)))

    def apply_passive_mp(self, dt, game_state):
        if self.clone_mode is not None:
            return
        if self.config["mp_mode"] == "passive":
            self.gain_mp(self.config["mp_rate"] * dt, "passive")
        elif self.config["mp_mode"] == "damage_taken_scaled":
            pass
        elif self.config["mp_mode"] == "damage_dealt_scaled":
            pass
        elif self.config["mp_mode"] == "distance_scaled":
            pass
        elif self.config["mp_mode"] == "stationary":
            if (self.pos - self.position_lock).length() <= 4.0:
                self.stationary_timer += dt
                while self.stationary_timer >= 1.0:
                    self.stationary_timer -= 1.0
                    self.gain_mp(self.config["mp_rate"], "stationary")
            else:
                self.position_lock = pygame.Vector2(self.pos)
                self.stationary_timer = 0.0
        elif self.config["mp_mode"] == "timed_random":
            self.design_charge_random_timer -= dt
            if self.design_charge_random_timer <= 0:
                low, high = self.config.get("mp_random_range", (5.0, 25.0))
                self.gain_mp_scaled(random.uniform(low, high), "timed_random")
                self.design_charge_random_timer = self.config.get("mp_interval", 3.0)
        elif self.config["mp_mode"] == "death_count":
            pass
        elif self.config["mp_mode"] == "damage_event_any":
            pass
        elif self.config["mp_mode"] == "weapon_pickup":
            pass
        elif self.config["mp_mode"] == "timed":
            self.vampire_charge_timer -= dt
            if self.vampire_charge_timer <= 0:
                self.gain_mp_scaled(VAMPIRE_CHARGE_AMOUNT, "timed")
                self.vampire_charge_timer += VAMPIRE_CHARGE_INTERVAL
        elif self.config["mp_mode"] == "chaos_random":
            self.chaos_charge_timer -= dt
            if self.chaos_charge_timer <= 0:
                self.gain_mp_scaled(random.uniform(10.0, 25.0), "chaos_random")
                self.chaos_charge_timer += CHAOS_CHARGE_INTERVAL
        elif self.config["mp_mode"] == "health_sacrifice_timed":
            self.warlock_charge_timer -= dt
            if self.warlock_charge_timer <= 0:
                self.take_damage(WARLOCK_CHARGE_COST, source=self, damage_type="true_warlock_charge", game_state=game_state)
                if self.alive:
                    self.gain_mp_scaled(WARLOCK_CHARGE_MP, "health_sacrifice_timed")
                self.warlock_charge_timer += WARLOCK_CHARGE_INTERVAL

    def process_effects(self, dt, game_state):
        # 133 赤刃血姬：支持通过 process_effects 单独推进狂血计时/闲置衰减；
        # Character.update 已在本帧调用过 update_crimson_frenzy 时跳过，避免重复。
        if self.job_name == CRIMSON_JOB_NAME:
            if not getattr(self, "_crimson_update_ran", False):
                self.update_crimson_frenzy(dt, game_state)
            self._crimson_update_ran = False
        # 134 曦光祭司：支持通过 process_effects 单独推进余晖回响与祝祷庇护
        if self.job_name == RAINMENDER_JOB_NAME:
            if not getattr(self, "_rainmender_update_ran", False):
                self.update_rainmender(dt, game_state)
            self._rainmender_update_ran = False
        # 136 血岩巨像：支持通过 process_effects 单独推进崩岩二连跳滞空/落地
        if self.job_name == COLOSSUS_JOB_NAME:
            if not getattr(self, "_colossus_update_ran", False):
                self.update_colossus(dt, game_state)
            self._colossus_update_ran = False
        # 137 铁律守望：支持通过 process_effects 单独推进受击窗口与嘲讽计时
        if self.job_name == IRONVOW_JOB_NAME:
            if not getattr(self, "_ironvow_update_ran", False):
                self.update_ironvow(dt, game_state)
            self._ironvow_update_ran = False
        # 138 千刃游侠：支持通过 process_effects 单独推进连射计时与离战衰减
        if self.job_name == VOLLEY_JOB_NAME:
            if not getattr(self, "_volley_update_ran", False):
                self.update_volley(dt, game_state)
            self._volley_update_ran = False
        # 142 审判悬剑者：支持通过 process_effects 单独推进悬剑与加速审判计时
        if not getattr(self, "_damocles_update_ran", False):
            self.update_damocles(dt, game_state)
        self._damocles_update_ran = False
        if not getattr(self, "_verdict_update_ran", False):
            self.update_verdict(dt, game_state)
        self._verdict_update_ran = False
        # 143 不死葬仪者：支持通过 process_effects 单独推进复活无敌、葬仪护盾与团队增伤
        if not getattr(self, "_rites_update_ran", False):
            self.update_rites(dt, game_state)
        self._rites_update_ran = False
        # 144 苍穹术士：支持通过 process_effects 单独推进星标计时
        if not getattr(self, "_star_mark_update_ran", False):
            self.update_star_mark(dt, game_state)
        self._star_mark_update_ran = False
        # 145 断界剑豪：支持通过 process_effects 单独推进刃痕与十方断界状态
        if not getattr(self, "_rift_mark_update_ran", False):
            self.update_rift_mark(dt, game_state)
        self._rift_mark_update_ran = False
        if not getattr(self, "_riftblade_update_ran", False):
            self.update_riftblade(dt, game_state)
        self._riftblade_update_ran = False
        # 146 誓盾守卫：支持通过 process_effects 单独推进链接/自保/保护计时
        if not getattr(self, "_oath_update_ran", False):
            self.update_oath(dt, game_state)
        self._oath_update_ran = False
        # 147 圣咏医师：支持通过 process_effects 单独推进余音/领域余音池/合唱层数
        if not getattr(self, "_hymn_update_ran", False):
            self.update_hymn(dt, game_state)
        self._hymn_update_ran = False
        # 148 双相刺影：支持通过 process_effects 单独推进共振/刃痕计时
        if not getattr(self, "_twin_update_ran", False):
            self.update_twin(dt, game_state)
        self._twin_update_ran = False
        # 149 共鸣咏者：支持通过 process_effects 推进共鸣护盾消散/视觉计时
        if not getattr(self, "_resonance_update_ran", False):
            self.update_resonance(dt, game_state)
        self._resonance_update_ran = False
        # 150 电弧织者：支持通过 process_effects 单独推进电流/电能环/窃电
        if not getattr(self, "_arc_current_update_ran", False):
            self.update_arc_current(dt, game_state)
        self._arc_current_update_ran = False
        if not getattr(self, "_arcweaver_update_ran", False):
            self.update_arcweaver(dt, game_state)
        self._arcweaver_update_ran = False
        if not getattr(self, "_star_update_ran", False):
            self.update_star_piercer(dt, game_state)
        self._star_update_ran = False
        # 139 虚蓝咒士：支持通过 process_effects 推进护体额度、封蓝、冷却与法抗削减
        if self.job_name == AETHER_JOB_NAME:
            if not getattr(self, "_aether_update_ran", False):
                self.update_aether(dt, game_state)
            self._aether_update_ran = False
        # 139 虚蓝咒士【法力倾泻】：被标记目标（任意职业）法抗削减计时与到期恢复
        if (
            self.job_name != AETHER_JOB_NAME
            and self.design_aether_shred_timer > 0
        ):
            self.design_aether_shred_timer = max(
                0.0, self.design_aether_shred_timer - dt
            )
            if (
                self.design_aether_shred_timer <= 0
                and self.design_aether_shred_amount > 0
            ):
                self.spell_resistance += self.design_aether_shred_amount
                self.design_aether_shred_amount = 0.0
        # 134 曦光祝祷庇护：所有角色统一在状态更新中递减
        if self.design_dawn_shelter_timer > 0:
            self.design_dawn_shelter_timer = max(
                0.0, self.design_dawn_shelter_timer - dt
            )
        # 135 泉盾：3秒15%减伤，所有伤害类型均生效
        if self.design_ripple_guard_timer > 0:
            self.design_ripple_guard_timer = max(
                0.0, self.design_ripple_guard_timer - dt
            )
        # 88 火药桶：死亡倒计时期间保持可移动，仅推进自爆计时
        if self.job_name == POWDER_KEG_JOB_NAME and getattr(self, "design_powder_dying", False):
            self.hp = 0.0
            for attr in (
                "stun_timer", "sleep_timer", "freeze_timer", "root_timer",
                "control_timer", "charm_timer", "design_fear_timer",
                "design_confuse_timer", "design_taunt_timer",
            ):
                if hasattr(self, attr):
                    setattr(self, attr, 0.0)
            self.design_powder_death_timer = max(
                0.0, self.design_powder_death_timer - dt
            )
            if self.design_powder_death_timer <= 1e-9:
                self.powder_keg_death_explode(game_state)
            return
        if self.job_name == COLLECTOR_JOB_NAME:
            self.design_collector_orbit_phase = (
                self.design_collector_orbit_phase + dt * COLLECTOR_ORBIT_PHASE_SPEED
            ) % math.tau
        if self.is_twin_mirror() and hasattr(self, "twin_mirror_form"):
            self.sync_twin_mirror_max_hp()
            if self.twin_mirror_chant_timer > 0:
                self.twin_mirror_chant_timer = max(
                    0.0, self.twin_mirror_chant_timer - dt
                )
                if self.twin_mirror_chant_timer <= 0:
                    self.finish_twin_mirror_release()
            elif self.twin_mirror_release_timer > 0:
                self.twin_mirror_release_timer = max(
                    0.0, self.twin_mirror_release_timer - dt
                )
                if self.twin_mirror_release_timer <= 0:
                    self.finish_twin_mirror_release()
        self.apply_passive_mp(dt, game_state)
        self._design_cached_characters = game_state["characters"]
        self.design_recently_hit += dt
        self.design_shadow_idle += dt
        self.design_recent_damage_taken = 0.0
        if self.job_name == HIVE_MIND_JOB_NAME and game_state is not None:
            self.design_hive_spawn_timer -= dt
            while self.design_hive_spawn_timer <= 1e-9:
                self.design_hive_spawn_timer += HIVE_LARVA_INTERVAL
                self.spawn_hive_larvae(game_state, HIVE_LARVA_BATCH)
        if self.design_confuse_timer > 0:
            self.design_confuse_timer = max(0.0, self.design_confuse_timer - dt)
        if self.design_execute_buff_timer > 0:
            self.design_execute_buff_timer = max(0.0, self.design_execute_buff_timer - dt)
        if self.design_banner_zone_timer > 0:
            self.design_banner_zone_timer = max(0.0, self.design_banner_zone_timer - dt)
        if self.design_banner_lifesteal_timer > 0:
            self.design_banner_lifesteal_timer = max(0.0, self.design_banner_lifesteal_timer - dt)
        if self.design_banner_respawn_timer > 0:
            self.design_banner_respawn_timer = max(0.0, self.design_banner_respawn_timer - dt)
        if self.design_potion_haste_timer > 0:
            self.design_potion_haste_timer = max(0.0, self.design_potion_haste_timer - dt)
        if self.design_wild_brew_timer > 0:
            self.design_wild_brew_timer = max(0.0, self.design_wild_brew_timer - dt)
        if self.design_protect_timer > 0:
            self.design_protect_timer = max(0.0, self.design_protect_timer - dt)
        if self.design_sparrow_fury_timer > 0:
            self.design_sparrow_fury_timer = max(0.0, self.design_sparrow_fury_timer - dt)
        if self.design_tide_link_active:
            # 链接生命周期与周期治疗由涓灵本体统一结算
            if self.design_tide_hub_id == self.id:
                self.design_tide_link_timer = max(
                    0.0, self.design_tide_link_timer - dt
                )
                self.design_tide_heal_tick += dt
                while self.design_tide_heal_tick >= TIDE_HEAL_INTERVAL:
                    self.design_tide_heal_tick -= TIDE_HEAL_INTERVAL
                    if game_state is not None:
                        for member in game_state.get("characters", []):
                            if (
                                member.alive
                                and getattr(member, "design_tide_link_active", False)
                                and getattr(member, "design_tide_hub_id", None)
                                == self.id
                            ):
                                member.heal(
                                    member.max_hp * TIDE_HEAL_RATIO
                                )
                    else:
                        self.heal(self.max_hp * TIDE_HEAL_RATIO)
                if self.design_tide_link_timer <= 0:
                    if game_state is not None:
                        for member in game_state.get("characters", []):
                            if (
                                getattr(member, "design_tide_hub_id", None)
                                == self.id
                            ):
                                member.design_tide_link_active = False
                                member.design_tide_link_timer = 0.0
                                member.design_tide_hub_id = None
                    self.design_tide_link_active = False
                    self.design_tide_link_timer = 0.0
                    self.design_tide_hub_id = None
                    self.design_tide_heal_tick = 0.0
        else:
            self.design_tide_heal_tick = 0.0
        if self.design_blood_feast_timer > 0:
            self.design_blood_feast_timer = max(0.0, self.design_blood_feast_timer - dt)
        if self.design_blood_curse_timer > 0:
            self.design_blood_curse_timer = max(0.0, self.design_blood_curse_timer - dt)
            if self.design_blood_curse_timer <= 0:
                self.design_blood_curse = 0
        if self.design_kenshi_mark_timer > 0:
            self.design_kenshi_mark_timer = max(0.0, self.design_kenshi_mark_timer - dt)
            if self.design_kenshi_mark_timer <= 0:
                self.design_kenshi_mark = 0
        if self.prelate_report_timer > 0:
            self.prelate_report_timer = max(
                0.0, self.prelate_report_timer - dt
            )
            if self.prelate_report_timer <= 0:
                self.prelate_report_stacks = 0
        if self.prelate_record_timer > 0:
            self.prelate_record_timer = max(
                0.0, self.prelate_record_timer - dt
            )
            if self.prelate_record_timer <= 0:
                self.prelate_record_stacks = 0
                self.envy_notebook = 0
        if self.prelate_memory_timer > 0:
            self.prelate_memory_timer = max(
                0.0, self.prelate_memory_timer - dt
            )
            if self.prelate_memory_timer <= 0:
                self.prelate_memory_stacks = 0
                self.grudge_memories = 0
        if self.design_kenshi_counter_cd > 0:
            self.design_kenshi_counter_cd = max(0.0, self.design_kenshi_counter_cd - dt)
        if self.design_squad_mark_timer > 0:
            self.design_squad_mark_timer = max(0.0, self.design_squad_mark_timer - dt)
            if self.design_squad_mark_timer <= 0:
                self.design_squad_mark_owner_id = None
        if self.design_squad_primary_timer > 0:
            self.design_squad_primary_timer = max(0.0, self.design_squad_primary_timer - dt)
            if self.design_squad_primary_timer <= 0:
                self.design_squad_primary_owner_id = None
        if self.design_banished:
            self.design_banish_tick_timer -= dt
            while self.design_banish_tick_timer <= 0:
                self.design_banish_tick_timer += BANISH_TICK_INTERVAL
                self.take_damage(self.max_hp * BANISH_TICK_RATIO, source=None, damage_type="true_design_banish", game_state=game_state)
            self.design_banish_roll_timer -= dt
            while self.design_banish_roll_timer <= 0:
                self.design_banish_roll_timer += BANISH_ROLL_INTERVAL
                roll = random.randint(BANISH_ROLL_MIN, BANISH_ROLL_MAX)
                self.design_banish_points += roll
                self.design_banish_pulse = 0.35
                if game_state is not None:
                    spawn_damage_text(game_state, self, 0.0, text=f"判定{roll}/累计{self.design_banish_points}", color=BANISH_COLOR)
                if self.design_banish_points >= BANISH_POINTS_THRESHOLD:
                    self.design_banished = False
                    self.design_banish_points = 0
                    if game_state is not None:
                        spawn_damage_text(game_state, self, 0.0, text="放逐解除", color=(190, 215, 255))
            if self.design_banish_pulse > 0:
                self.design_banish_pulse = max(0.0, self.design_banish_pulse - dt)
            self.design_banish_dust_timer -= dt
            if self.design_banish_dust_timer <= 0:
                self.design_banish_dust_timer = 0.4
                if game_state is not None:
                    dust_velocity = pygame.Vector2(random.uniform(-6.0, 6.0), random.uniform(-26.0, -14.0))
                    game_state.setdefault("spell_trail_particles", []).append(
                        SpellTrailParticle(
                            pygame.Vector2(self.pos.x, self.pos.y + self.radius + 2),
                            BANISH_COLOR,
                            velocity=dust_velocity,
                            size=2,
                            lifetime=0.5,
                        )
                    )
        if self.job_name == BANNER_JOB_NAME:
            my_banners = [ban for ban in game_state.get("banners", []) if ban.owner_id == self.owner_id and ban.alive]
            if (
                not my_banners
                and self.design_banner_respawn_timer <= 0
                and getattr(self, "design_banner_ever_placed", False)
            ):
                game_state.setdefault("banners", []).append(Banner(self, pygame.Vector2(self.pos)))
        elif self.job_name == ALCHEMIST_JOB_NAME:
            self.design_potion_cooldown_timer -= dt
            while self.design_potion_cooldown_timer <= 0:
                self.design_potion_cooldown_timer += POTION_INTERVAL
                self.throw_potion_to_nearest_ally(game_state)
        self.update_sparrow_host(dt, game_state)
        if self.is_soul_moth() and self.design_soul_moth_form:
            self.design_soul_moth_timer = max(0.0, self.design_soul_moth_timer - dt)
            if self.design_soul_moth_timer <= 0:
                self.exit_soul_moth_form()
        if self.is_twin_mirror():
            self.design_misc_timer += dt
        if self.illusion_mirror_timer > 0:
            self.illusion_mirror_timer = max(0.0, self.illusion_mirror_timer - dt)
            if self.illusion_mirror_timer == 0:
                self.illusion_mirror_stacks = 0
                self.illusion_mirror_progress = 0.0
        if self.behemoth_stone_timer > 0:
            self.behemoth_stone_timer = max(0.0, self.behemoth_stone_timer - dt)
            if self.behemoth_stone_timer == 0:
                self.behemoth_stone_stacks = 0
                self.behemoth_stone_progress = 0.0
        if self.toxicologist_corrosion_timer > 0:
            self.toxicologist_corrosion_timer = max(0.0, self.toxicologist_corrosion_timer - dt)
            if self.toxicologist_corrosion_timer == 0:
                self.toxicologist_corrosion_stacks = 0
                self.toxicologist_corrosion_progress = 0.0
        if self.frost_mage_core_timer > 0:
            self.frost_mage_core_timer = max(0.0, self.frost_mage_core_timer - dt)
            if self.frost_mage_core_timer == 0:
                self.frost_mage_core_stacks = 0
                self.frost_mage_core_progress = 0.0
        if self.pyro_ember_timer > 0:
            self.pyro_ember_timer = max(0.0, self.pyro_ember_timer - dt)
            if self.pyro_ember_timer == 0:
                self.pyro_ember_stacks = 0
                self.pyro_ember_progress = 0.0
        if self.job_name == "Time Walker":
            self.time_rewind_snapshot_timer += dt
            if self.time_rewind_snapshot_timer >= TIME_WALKER_SNAPSHOT_INTERVAL:
                self.time_rewind_snapshot_timer = 0.0
                self.record_rewind_snapshot(game_state["elapsed_time"])

        if self.slow_timer > 0:
            self.slow_timer = max(0.0, self.slow_timer - dt)
            if self.slow_timer == 0:
                self.slow_factor = 0.0

        if self.control_timer > 0:
            self.control_timer = max(0.0, self.control_timer - dt)
            if self.control_timer == 0:
                self.control_owner_id = None
        if self.charm_timer > 0:
            self.charm_timer = max(0.0, self.charm_timer - dt)
            if self.charm_timer == 0:
                self.charm_owner_id = None
        if self.disarm_timer > 0:
            self.disarm_timer = max(0.0, self.disarm_timer - dt)
        if self.silence_timer > 0:
            self.silence_timer = max(0.0, self.silence_timer - dt)
        if self.blind_timer > 0:
            self.blind_timer = max(0.0, self.blind_timer - dt)
        if self.sleep_timer > 0:
            self.sleep_timer = max(0.0, self.sleep_timer - dt)
        if self.stun_timer > 0:
            self.stun_timer = max(0.0, self.stun_timer - dt)
        if self.freeze_timer > 0:
            self.freeze_timer = max(0.0, self.freeze_timer - dt)
        if self.root_timer > 0:
            self.root_timer = max(0.0, self.root_timer - dt)
        if self.design_untargetable_timer > 0:
            self.design_untargetable_timer = max(0.0, self.design_untargetable_timer - dt)
        if self.thunder_enhance_timer > 0:
            self.thunder_enhance_timer = max(0.0, self.thunder_enhance_timer - dt)
        if self.thunder_resist_timer > 0:
            self.thunder_resist_timer = max(0.0, self.thunder_resist_timer - dt)
        if self.attack_slow_timer > 0:
            self.attack_slow_timer = max(0.0, self.attack_slow_timer - dt)
        if self.envy_blessing_timer > 0:
            self.envy_blessing_timer = max(0.0, self.envy_blessing_timer - dt)
        # 燃烧：每2秒造成层数×2伤害，每5秒衰减1层
        if self.is_burn_immune():
            self.burn_stacks = 0
            self.burn_tick_timer = 0.0
            self.burn_decay_timer = 0.0
        elif self.burn_stacks > 0:
            self.burn_tick_timer += dt
            while self.burn_tick_timer >= PRELATE_BURN_TICK_INTERVAL:
                self.burn_tick_timer -= PRELATE_BURN_TICK_INTERVAL
                if game_state is not None:
                    self.take_damage(self.burn_stacks * PRELATE_BURN_DAMAGE_PER, source=None, damage_type="design_burn_tick", game_state=game_state)
            self.burn_decay_timer += dt
            while self.burn_decay_timer >= PRELATE_BURN_DECAY_INTERVAL:
                self.burn_decay_timer -= PRELATE_BURN_DECAY_INTERVAL
                self.burn_stacks = max(0, self.burn_stacks - 1)
        if self.control_immunity_timer > 0:
            self.control_immunity_timer = max(0.0, self.control_immunity_timer - dt)
        if self.equilibrium_mark_timer > 0:
            self.equilibrium_mark_timer = max(0.0, self.equilibrium_mark_timer - dt)
            if self.equilibrium_mark_timer == 0:
                self.equilibrium_mark_stacks = 0
        if self.equilibrium_absolute_timer > 0:
            self.equilibrium_absolute_timer = max(
                0.0, self.equilibrium_absolute_timer - dt
            )
        if self.design_mark_duration > 0:
            self.design_mark_duration = max(0.0, self.design_mark_duration - dt)
        if self.design_mark_duration == 0:
            self.design_marked = False
            self.design_mark_stacks = 0
            self.design_soulbinder_mark = False
        if self.gravekeeper_rot_timer > 0:
            self.gravekeeper_rot_timer = max(0.0, self.gravekeeper_rot_timer - dt)
            if self.gravekeeper_rot_timer == 0:
                self.gravekeeper_rot_stacks = 0
        if self.design_dread_timer > 0:
            self.design_dread_timer = max(0.0, self.design_dread_timer - dt)
            if self.design_dread_timer == 0:
                self.design_dread = 0
        if self.design_gaze_timer > 0:
            self.design_gaze_timer = max(0.0, self.design_gaze_timer - dt)
            if self.design_gaze_timer == 0:
                self.design_gaze = 0
        if self.design_fear_timer > 0:
            self.design_fear_timer = max(0.0, self.design_fear_timer - dt)
            if self.design_fear_timer == 0:
                self.design_fear_source_id = None
                self.design_fear_source_pos = None
                self.design_fear_speed_mult = 1.0
        if self.design_spell_haste_timer > 0:
            self.design_spell_haste_timer = max(0.0, self.design_spell_haste_timer - dt)
        if self.design_wolf_cd_timer > 0:
            self.design_wolf_cd_timer = max(0.0, self.design_wolf_cd_timer - dt)
        if self.design_link_timer > 0:
            self.design_link_timer = max(0.0, self.design_link_timer - dt)
            if self.design_link_timer == 0:
                self.design_link_target_id = None
        if self.necromancer_bone_timer > 0:
            self.necromancer_bone_timer = max(0.0, self.necromancer_bone_timer - dt)
            if self.necromancer_bone_timer == 0:
                self.necromancer_bone_stacks = 0
                self.necromancer_bone_progress = 0.0
        if self.paladin_holy_timer > 0:
            self.paladin_holy_timer = max(0.0, self.paladin_holy_timer - dt)
            if self.paladin_holy_timer == 0:
                self.paladin_holy_stacks = 0
                self.paladin_holy_progress = 0.0
        if self.ninja_shadow_timer > 0:
            self.ninja_shadow_timer = max(0.0, self.ninja_shadow_timer - dt)
            if self.ninja_shadow_timer == 0:
                self.ninja_shadow_stacks = 0
                self.ninja_shadow_progress = 0.0
        if self.bomber_fuse_timer > 0:
            self.bomber_fuse_timer = max(0.0, self.bomber_fuse_timer - dt)
            if self.bomber_fuse_timer == 0:
                self.bomber_fuse_stacks = 0
                self.bomber_fuse_progress = 0.0
        if self.design_taunt_timer > 0:
            self.design_taunt_timer = max(0.0, self.design_taunt_timer - dt)
        if self.design_taunt_timer == 0:
            self.design_taunt_owner_id = None
            self.design_taunt_target_id = None
        if self.design_fortress_timer > 0:
            self.design_fortress_timer = max(0.0, self.design_fortress_timer - dt)
            if self.design_fortress_timer == 0:
                self.design_damage_reduction = 0.0
        if self.design_hero_guard_timer > 0:
            self.design_hero_guard_timer = max(
                0.0, self.design_hero_guard_timer - dt
            )
            if self.design_hero_guard_timer <= 1e-9:
                self.design_hero_guard_timer = 0.0
                remaining = min(
                    self.design_hero_guard_shield,
                    max(0.0, self.true_shield),
                )
                self.true_shield = max(0.0, self.true_shield - remaining)
                self.design_hero_guard_shield = 0.0
        if self.sunfire_fire_timer > 0:
            self.sunfire_fire_timer = max(0.0, self.sunfire_fire_timer - dt)
        if self.sunfire_invuln_timer > 0:
            self.sunfire_invuln_timer = max(0.0, self.sunfire_invuln_timer - dt)
        if self.sunfire_evasion_timer > 0:
            self.sunfire_evasion_timer = max(0.0, self.sunfire_evasion_timer - dt)
        if self.equilibrium_resistance_penalty_timer > 0:
            self.equilibrium_resistance_penalty_timer = max(0.0, self.equilibrium_resistance_penalty_timer - dt)
            if self.equilibrium_resistance_penalty_timer == 0 and self.equilibrium_resistance_penalty > 0:
                self.physical_resistance += self.equilibrium_resistance_penalty
                self.spell_resistance += self.equilibrium_resistance_penalty
                self.equilibrium_resistance_penalty = 0.0
        if self.design_ray_resist_timer > 0:
            self.design_ray_resist_timer = max(0.0, self.design_ray_resist_timer - dt)
            if self.design_ray_resist_timer == 0 and self.design_ray_resist_total > 0:
                self.spell_resistance += self.design_ray_resist_total
                self.design_ray_resist_total = 0.0
        if self.hammer_sanctuary_ally_shield_timer > 0:
            self.hammer_sanctuary_ally_shield_timer = max(0.0, self.hammer_sanctuary_ally_shield_timer - dt)
        if self.hammer_interrupt_potency_bonus_timer > 0:
            self.hammer_interrupt_potency_bonus_timer = max(
                0.0,
                self.hammer_interrupt_potency_bonus_timer - dt,
            )
            if self.hammer_interrupt_potency_bonus_timer == 0.0:
                bonus = self.hammer_interrupt_potency_bonus
                self.hammer_interrupt_potency_bonus = 0.0
                if bonus > 0:
                    self.design_interrupt_potency = max(
                        0.0, self.design_interrupt_potency - bonus
                    )
                if (
                    self.design_interrupt_count <= 0
                    and self.design_interrupt_potency <= 0
                ):
                    self.design_interrupt_active = False
        if self.builder_interrupt_potency_bonus_timer > 0:
            self.builder_interrupt_potency_bonus_timer = max(
                0.0,
                self.builder_interrupt_potency_bonus_timer - dt,
            )
            if self.builder_interrupt_potency_bonus_timer == 0.0:
                bonus = self.builder_interrupt_potency_bonus
                self.builder_interrupt_potency_bonus = 0.0
                if bonus > 0:
                    self.design_interrupt_potency = max(
                        0.0, self.design_interrupt_potency - bonus
                    )
                if (
                    self.design_interrupt_count <= 0
                    and self.design_interrupt_potency <= 0
                ):
                    self.design_interrupt_active = False
        if self.bastion_interrupt_potency_bonus_timer > 0:
            self.bastion_interrupt_potency_bonus_timer = max(
                0.0,
                self.bastion_interrupt_potency_bonus_timer - dt,
            )
            if self.bastion_interrupt_potency_bonus_timer == 0.0:
                bonus = self.bastion_interrupt_potency_bonus
                self.bastion_interrupt_potency_bonus = 0.0
                if bonus > 0:
                    self.design_interrupt_potency = max(
                        0.0, self.design_interrupt_potency - bonus
                    )
                if (
                    self.design_interrupt_count <= 0
                    and self.design_interrupt_potency <= 0
                ):
                    self.design_interrupt_active = False
        if self.job_name == BASTION_JOB_NAME:
            if (
                self.alive
                and self.bastion_charge_value() >= BASTION_CHARGE_CAP
            ):
                self.trigger_bastion_overload(game_state)
            if self.bastion_break_timer > 0:
                self.bastion_break_timer = max(
                    0.0, self.bastion_break_timer - dt
                )
                if self.bastion_break_timer == 0.0:
                    self.physical_resistance = (
                        self.bastion_break_phys_saved
                    )
                    self.spell_resistance = (
                        self.bastion_break_spell_saved
                    )
                    self.bastion_break_phys_saved = 0.0
                    self.bastion_break_spell_saved = 0.0
            if self.bastion_wall_cooldown > 0:
                self.bastion_wall_cooldown = max(
                    0.0, self.bastion_wall_cooldown - dt
                )
        if (
            self.blood_mark_value() > 0
            and self.blood_mark_cap() > 0
            and self.blood_mark_value() >= self.blood_mark_cap()
            and self.design_blood_collapse_timer <= 0.0
        ):
            self.design_blood_collapse_timer = (
                BLOOD_COLLAPSE_DURATION
            )
        if self.design_blood_collapse_timer > 0:
            self.design_blood_collapse_timer = max(
                0.0, self.design_blood_collapse_timer - dt
            )
            if (
                self.design_blood_collapse_timer == 0.0
                or self.blood_mark_value() <= 0
            ):
                self.design_blood_collapse_timer = 0.0
                self.set_blood_mark(0.0)
        if (
            self.job_name == BLOODARTIST_JOB_NAME
            and not self.design_blood_fused
            and self.blood_essence_value() >= self.blood_essence_cap()
        ):
            self.design_blood_fused = True
        if self.hammer_nail_stacks > 0:
            self.update_hammer_nail_debuffs(dt, game_state)
        if self.is_sea_sage():
            # 先结算已有护盾/减伤，再拾取水灵鱼，避免同一帧的新护盾被大时间步立即耗尽
            if self.sea_tide_shield_timer > 0:
                self.sea_tide_shield_timer = max(0.0, self.sea_tide_shield_timer - dt)
                if self.sea_tide_shield_timer == 0:
                    self.sea_tide_shield_hp = 0.0
            if self.sea_tide_reduction_timers:
                updated = []
                for timer in self.sea_tide_reduction_timers:
                    timer -= dt
                    if timer > 0:
                        updated.append(timer)
                self.sea_tide_reduction_timers = updated
            self.sea_tide_pick_timer += dt
            while self.sea_tide_pick_timer >= SEA_SAGE_FISH_AUTO_INTERVAL:
                self.sea_tide_pick_timer -= SEA_SAGE_FISH_AUTO_INTERVAL
                fishes = self.get_sea_fish_effects(game_state)
                if fishes:
                    self.consume_sea_fish(game_state, fishes[0])
        if self.killstreak_buff_timer > 0:
            self.killstreak_buff_timer = max(0.0, self.killstreak_buff_timer - dt)
            if self.killstreak_buff_timer <= 0:
                self.killstreak_buff_level = 0
        if self.is_windstorm_fox():
            self.windstorm_idle_timer += dt
            if self.windstorm_physical_resistance_timer > 0:
                self.windstorm_physical_resistance_timer = max(0.0, self.windstorm_physical_resistance_timer - dt)
                if self.windstorm_physical_resistance_timer <= 0:
                    self.windstorm_physical_resistance_bonus = 0.0
            if self.windstorm_qi_stacks > 0:
                if self.windstorm_qi_stacks >= WINDSTORM_FOX_QI_MAX:
                    self.windstorm_decay_timer = 0.0
                    self.windstorm_idle_timer = 0.0
                elif self.windstorm_idle_timer >= WINDSTORM_FOX_IDLE_DECAY_DELAY:
                    self.windstorm_decay_timer += dt
                    while self.windstorm_decay_timer >= WINDSTORM_FOX_IDLE_DECAY_INTERVAL and self.windstorm_qi_stacks > 0:
                        self.windstorm_decay_timer -= WINDSTORM_FOX_IDLE_DECAY_INTERVAL
                        self.windstorm_qi_stacks -= 1
                else:
                    self.windstorm_decay_timer = 0.0
            else:
                self.windstorm_decay_timer = 0.0
        if self.design_aurora_burn > 0:
            self.design_aurora_burn_timer += dt
            while self.design_aurora_burn_timer >= AURORA_BURN_TICK:
                self.design_aurora_burn_timer -= AURORA_BURN_TICK
                self.design_aurora_burn -= 1
                if self.alive:
                    self.take_damage(
                        self.max_hp * AURORA_BURN_HP_PERCENT,
                        source=self.design_aurora_burn_source,
                        damage_type="design_spell_aurora_tick",
                        game_state=game_state,
                    )
        if self.assassin_haste_timer > 0:
            self.assassin_haste_timer = max(0.0, self.assassin_haste_timer - dt)
        if self.design_ranger_speed_timer > 0:
            self.design_ranger_speed_timer = max(0.0, self.design_ranger_speed_timer - dt)
        if self.design_ranger_lock_timer > 0:
            self.design_ranger_lock_timer = max(0.0, self.design_ranger_lock_timer - dt)
            if self.design_ranger_lock_timer <= 0:
                self.design_ranger_lock_target_id = None
        if self.doom_timer > 0:
            self.doom_timer = max(0.0, self.doom_timer - dt)
            self.take_damage(ELECTRO_DOOM_DPS * dt, source=self, damage_type="true_doom", game_state=game_state)
            if self.hp > 0 and self.hp <= self.max_hp * ELECTRO_DOOM_EXECUTE_RATIO:
                self.take_damage(self.hp + 1.0, source=self, damage_type="true_doom_execute", game_state=game_state)
        if self.hit_flash_timer > 0:
            self.hit_flash_timer = max(0.0, self.hit_flash_timer - dt)
        if self.clone_expire_timer > 0:
            self.clone_expire_timer = max(0.0, self.clone_expire_timer - dt)
            if self.clone_expire_timer == 0:
                self.alive = False
                return
        if self.poison_stacks > 0:
            self.take_damage(self.poison_stacks * POISON_STACK_DAMAGE * dt, source=self, damage_type="true_poison_stack", game_state=game_state)
            self.poison_decay_accumulator += dt
            while self.poison_decay_accumulator >= POISON_STACK_DECAY and self.poison_stacks > 0:
                self.poison_decay_accumulator -= POISON_STACK_DECAY
                self.poison_stacks -= 1
        else:
            self.poison_decay_accumulator = 0.0
        if self.toxicologist_corrosion_stacks > 0:
            self.toxicologist_corrosion_timer = max(self.toxicologist_corrosion_timer, TOXICOLOGIST_CORROSION_DURATION)
        if self.is_burn_immune():
            if self.hell_burn_timers:
                self.hell_burn_timers = []
                self.hell_burn_source = None
                self.hell_burn_decay_timer = 0.0
        elif self.hell_burn_timers:
            remaining = max(0.0, dt)
            while remaining > 1e-9 and self.hell_burn_timers:
                time_to_decay = max(
                    0.0, HELLBRINGER_BURN_DECAY_INTERVAL - self.hell_burn_decay_timer
                )
                if time_to_decay <= 1e-9:
                    self.hell_burn_timers.pop()
                    self.hell_burn_decay_timer = 0.0
                    if not self.hell_burn_timers:
                        self.hell_burn_source = None
                    continue
                step = min(remaining, time_to_decay)
                burn_damage = (
                    self.max_hp
                    * HELLBRINGER_BURN_DAMAGE_PER_STACK
                    * len(self.hell_burn_timers)
                    * step
                )
                if burn_damage > 0:
                    self.take_damage(
                        burn_damage,
                        source=self.hell_burn_source if self.hell_burn_source is not None else self,
                        damage_type="true_design_hell_burn",
                        game_state=game_state,
                        ignore_shields=True,
                    )
                self.hell_burn_decay_timer += step
                remaining -= step
                if (
                    self.hell_burn_decay_timer >= HELLBRINGER_BURN_DECAY_INTERVAL - 1e-9
                    and self.hell_burn_timers
                ):
                    self.hell_burn_timers.pop()
                    self.hell_burn_decay_timer = 0.0
                    if not self.hell_burn_timers:
                        self.hell_burn_source = None
                        break
            if not self.hell_burn_timers:
                self.hell_burn_source = None
                self.hell_burn_decay_timer = 0.0
        resisted_spell = self.base_spell_resistance
        if self.design_poison_erosion > 0:
            resisted_spell += self.design_poison_erosion * 0.02
        if (
            self.design_aether_shred_timer > 0
            and self.design_aether_shred_amount > 0
        ):
            resisted_spell -= self.design_aether_shred_amount
        self.spell_resistance = max(0.0, resisted_spell)
        if self.bleed_stacks > 0:
            remaining = max(0.0, dt)
            while remaining > 1e-9 and self.bleed_stacks > 0:
                time_to_tick = max(
                    0.0, DESIGN_BLEED_TICK_INTERVAL - self.bleed_tick_timer
                )
                if time_to_tick <= 1e-9:
                    bleed_damage = (
                        self.max_hp
                        * DESIGN_BLEED_HP_PERCENT_PER_STACK
                        * self.bleed_stacks
                    )
                    if bleed_damage > 0:
                        self.take_damage(
                            bleed_damage,
                            source=self,
                            damage_type="true_design_bleed",
                            game_state=game_state,
                        )
                    self.bleed_stacks = max(0, self.bleed_stacks - 1)
                    if self.bleed_decay_timers:
                        self.bleed_decay_timers.pop()
                    self.bleed_tick_timer = 0.0
                    if not getattr(self, "alive", True):
                        break
                    continue
                step = min(remaining, time_to_tick)
                self.bleed_tick_timer += step
                remaining -= step
                if (
                    self.bleed_tick_timer >= DESIGN_BLEED_TICK_INTERVAL - 1e-9
                    and self.bleed_stacks > 0
                ):
                    bleed_damage = (
                        self.max_hp
                        * DESIGN_BLEED_HP_PERCENT_PER_STACK
                        * self.bleed_stacks
                    )
                    if bleed_damage > 0:
                        self.take_damage(
                            bleed_damage,
                            source=self,
                            damage_type="true_design_bleed",
                            game_state=game_state,
                        )
                    self.bleed_stacks = max(0, self.bleed_stacks - 1)
                    if self.bleed_decay_timers:
                        self.bleed_decay_timers.pop()
                    self.bleed_tick_timer = 0.0
                    if not getattr(self, "alive", True):
                        break
            if self.bleed_stacks <= 0:
                self.bleed_stacks = 0
                self.bleed_tick_timer = 0.0
                self.bleed_decay_timers = []
        if self.cold_stacks > 0:
            self.cold_decay_timer -= dt
            if self.cold_decay_timer <= 0:
                self.cold_stacks = max(0, self.cold_stacks - 1)
                self.cold_decay_timer = 10.0 if self.cold_stacks > 0 else 0.0
        if self.job_name == "DesignRole76_qi_cultivator" and self.design_recently_hit >= 3.0:
            self.heal(QI_SWORD_REGEN_PER_SEC * dt)
        if self.job_name == ARCHITECT_JOB_NAME:
            self.refresh_architect_constructs(game_state)
            self.design_construct_timer -= dt
            while self.design_construct_timer <= 1e-9:
                self.design_construct_timer += DESIGN_CONSTRUCT_INTERVAL
                if len(self._architect_constructs) >= DESIGN_CONSTRUCT_MAX_COUNT:
                    break
                add_design_effect(
                    game_state,
                    DesignEffect(
                        "construct",
                        self,
                        random_spawn_point(ARENA_RECT, 20.0),
                        radius=DESIGN_CONSTRUCT_RADIUS,
                        lifetime=999.0,
                        attack_cooldown=DESIGN_CONSTRUCT_ATTACK_INTERVAL,
                    ),
                )
                self.refresh_architect_constructs(game_state)
            self.refresh_architect_constructs(game_state)
        if self.job_name == "Sniper":
            if (self.pos - self.position_lock).length() <= 4.0:
                self.sniper_stationary_timer = min(SNIPER_STATIONARY_READY_TIME, self.sniper_stationary_timer + dt)
                if self.sniper_stationary_timer >= SNIPER_STATIONARY_READY_TIME:
                    self.sniper_stationary_ready = True
            else:
                self.position_lock = pygame.Vector2(self.pos)
                self.sniper_stationary_timer = 0.0
                self.sniper_stationary_ready = False

        if self.shield_timer > 0:
            self.shield_timer = max(0.0, self.shield_timer - dt)
        if self.guard_timer > 0:
            previous_guard_timer = self.guard_timer
            self.guard_timer = max(0.0, self.guard_timer - dt)
            self.heal(self.max_hp * KNIGHT_GUARD_HEAL_RATE * dt)
            if previous_guard_timer > 0 and self.guard_timer == 0:
                self.knight_backlash_timer = KNIGHT_BACKLASH_DURATION
                self.knight_backlash_tick_accumulator = 0.0
                total_backlash = self.knight_recorded_damage * KNIGHT_BACKLASH_DAMAGE_FACTOR
                self.knight_backlash_tick_damage = total_backlash / max(1.0, KNIGHT_BACKLASH_DURATION / KNIGHT_BACKLASH_INTERVAL)
        if self.knight_backlash_timer > 0:
            self.knight_backlash_timer = max(0.0, self.knight_backlash_timer - dt)
            self.knight_backlash_tick_accumulator += dt
            while self.knight_backlash_tick_accumulator >= KNIGHT_BACKLASH_INTERVAL:
                self.knight_backlash_tick_accumulator -= KNIGHT_BACKLASH_INTERVAL
                if self.alive:
                    self.take_damage(
                        self.knight_backlash_tick_damage,
                        source=self,
                        damage_type="knight_backlash",
                        game_state=game_state,
                    )

        if self.is_burn_immune():
            self.mage_burn_timer = 0.0
        if self.mage_burn_timer > 0:
            self.mage_burn_timer = max(0.0, self.mage_burn_timer - dt)
            burn_rate = self.max_hp * MAGE_SELF_DOT_PORTION / MAGE_SELF_DOT_DURATION
            self.hp = max(0.0, self.hp - burn_rate * dt)
            if self.hp == 0:
                self.alive = False
                self.clear_weapon()

        if self.berserker_spin_timer > 0:
            self.berserker_spin_timer = max(0.0, self.berserker_spin_timer - dt)
            self.berserker_spin_visual_timer += dt
            self.berserker_tick_accumulator += dt
            while self.berserker_tick_accumulator >= BERSERKER_SPIN_INTERVAL:
                self.berserker_tick_accumulator -= BERSERKER_SPIN_INTERVAL
                # 注意：旋风期间普攻伤害已含 +50% 加成，这里先还原为基础攻击力再叠加 +20%
                raw_attack = self.get_current_basic_damage() / (1.0 + BERSERKER_SPIN_BASIC_BONUS)
                spin_attack = raw_attack * (1.0 + BERSERKER_SPIN_ATTACK_BONUS)
                spin_damage = BERSERKER_SPIN_DAMAGE + spin_attack * BERSERKER_SPIN_ATTACK_RATIO
                hits = apply_aoe_damage(
                    self.pos,
                    BERSERKER_SPIN_RADIUS,
                    spin_damage,
                    self.owner_id,
                    game_state,
                    source=self,
                    damage_type="design_physical_berserker_spin",
                )
                if hits > 0:
                    heal_per_hit = BERSERKER_SPIN_HEAL + spin_attack * BERSERKER_SPIN_HEAL_ATTACK_RATIO
                    self.heal(heal_per_hit * hits)
                # A: 圈内受击敌人各自爆点（视觉：全圈同时挨打，而非向外扩散）
                for target in get_targetables(game_state):
                    if target.alive and target.owner_id != self.owner_id:
                        if (target.pos - self.pos).length() <= BERSERKER_SPIN_RADIUS + getattr(target, "radius", 0):
                            spawn_attack_impact(game_state, target.pos, (255, 110, 90), radius=9, thickness=2, burst_count=5)

        if self.sniper_charge_timer > 0:
            self.sniper_charge_timer = max(0.0, self.sniper_charge_timer - dt)
            if self.sniper_charge_timer == 0:
                beam_start = self.pos
                beam_end = self.pos + self.sniper_beam_direction * 1200
                for target in get_targetables(game_state):
                    if not target.alive or target.owner_id == self.owner_id:
                        continue
                    if distance_point_to_segment(target.pos, beam_start, beam_end) <= target.radius + 10:
                        beam_damage = SNIPER_BEAM_BASE + self.get_current_basic_damage() * SNIPER_BEAM_RATIO
                        target.take_damage(
                            beam_damage,
                            source=self,
                            damage_type="design_physical_sniper_beam",
                            game_state=game_state,
                        )
                game_state["beam_events"].append(BeamEvent(beam_start, beam_end, (130, 255, 160)))
                trigger_screen_shake(game_state, SCREEN_SHAKE_SNIPER)

        if self.paladin_buff_timer > 0:
            self.paladin_buff_timer = max(0.0, self.paladin_buff_timer - dt)
            self.paladin_tick_accumulator += dt
            while self.paladin_tick_accumulator >= PALADIN_HEAL_TICK:
                self.paladin_tick_accumulator -= PALADIN_HEAL_TICK
                self.heal(1)

        if self.vampire_channel_timer > 0:
            self.vampire_channel_timer = max(0.0, self.vampire_channel_timer - dt)
            target = next(
                (
                    character
                    for character in game_state["characters"]
                    if character.alive and character.owner_id == self.vampire_channel_target_id
                ),
                None,
            )
            if target is not None:
                damage_rate = VAMPIRE_CHANNEL_DAMAGE / VAMPIRE_CHANNEL_DURATION
                target.take_damage(damage_rate * dt, source=self, damage_type="vampire_drain", game_state=game_state)
            else:
                self.vampire_channel_timer = 0.0

        if self.vampire_regen_timer > 0:
            self.vampire_regen_timer = max(0.0, self.vampire_regen_timer - dt)
            self.heal((VAMPIRE_REGEN_TOTAL / VAMPIRE_REGEN_DURATION) * dt)
        if self.succubus_barrage_timer > 0:
            self.succubus_barrage_timer = max(0.0, self.succubus_barrage_timer - dt)
        if self.bard_song_timer > 0:
            self.bard_song_timer = max(0.0, self.bard_song_timer - dt)
            self.hp = max(0.0, self.hp - self.max_hp * BARD_SONG_SELF_DRAIN * dt)
            if self.hp == 0:
                self.alive = False
                self.clear_weapon()
        if self.pyro_breath_timer > 0:
            self.pyro_breath_timer = max(0.0, self.pyro_breath_timer - dt)
            self.pyro_breath_tick_accumulator += dt
            while self.pyro_breath_tick_accumulator >= PYRO_BREATH_INTERVAL:
                self.pyro_breath_tick_accumulator -= PYRO_BREATH_INTERVAL
                facing = self.recent_move_dir if self.recent_move_dir.length_squared() > 0 else self.wander_dir
                if facing.length_squared() == 0:
                    facing = pygame.Vector2(1, 0)
                facing = facing.normalize()
                for target in get_targetables(game_state):
                    if not target.alive or target.owner_id == self.owner_id:
                        continue
                    offset = target.pos - self.pos
                    distance = offset.length()
                    if distance <= PYRO_BREATH_RANGE + target.radius and distance > 0:
                        direction = offset.normalize()
                        angle = math.degrees(math.acos(clamp(facing.dot(direction), -1.0, 1.0)))
                        if angle <= PYRO_BREATH_HALF_ANGLE:
                            breath_damage = PYRO_BREATH_DAMAGE + self.get_current_basic_damage() * PYRO_BREATH_ATTACK_RATIO
                            target.take_damage(breath_damage, source=self, damage_type="design_spell_pyro_breath", game_state=game_state)
                            if hasattr(target, "apply_hell_burn"):
                                target.apply_hell_burn(1, HELLBRINGER_BURN_DURATION, self)
                            if hasattr(target, "apply_slow"):
                                target.apply_slow(0.08 + self.pyro_ember_stacks * PYRO_EMBER_CHILL_BONUS * 0.1, 0.5)
        if self.druid_form_timer > 0:
            self.druid_form_timer = max(0.0, self.druid_form_timer - dt)
            self.radius = self.base_radius * 1.5
            # 每秒回复 2% ×(额外生命 + 最大生命)
            self.heal((self.druid_bonus_hp_active + self.max_hp) * DRUID_FORM_REGEN_RATIO * dt)
            if self.druid_form_timer == 0:
                self.radius = self.base_radius
                if self.druid_bonus_hp_active > 0:
                    self.max_hp -= self.druid_bonus_hp_active
                    self.druid_bonus_hp_active = 0.0
                    self.hp = min(self.hp, self.max_hp)
                self.update_rect()
        if self.smasher_leap_timer > 0:
            self.smasher_leap_timer = max(0.0, self.smasher_leap_timer - dt)
            if self.smasher_leap_timer == 0 and self.smasher_leap_target is not None:
                self.pos = pygame.Vector2(self.smasher_leap_target)
                self.pos.x = clamp(self.pos.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
                self.pos.y = clamp(self.pos.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
                self.update_rect()
                for target in get_targetables(game_state):
                    if not target.alive or target.owner_id == self.owner_id:
                        continue
                    if (target.pos - self.pos).length() <= SMASHER_SLAM_RADIUS + getattr(target, "radius", 0):
                        slam_damage = (
                            SMASHER_SLAM_DAMAGE
                            + self.max_hp * SMASHER_SLAM_HP_RATIO
                            + self.get_current_basic_damage() * SMASHER_SLAM_ATTACK_RATIO
                        )
                        target.take_damage(
                            slam_damage, source=self,
                            damage_type="design_physical_ground_slam", game_state=game_state,
                        )
                        if hasattr(target, "apply_slow"):
                            target.apply_slow(SMASHER_SLAM_SLOW, 3.0)
                self.smasher_leap_target = None
        if self.swordmaster_invuln_timer > 0:
            self.swordmaster_invuln_timer = max(0.0, self.swordmaster_invuln_timer - dt)
        if self.swordmaster_haste_timer > 0:
            self.swordmaster_haste_timer = max(0.0, self.swordmaster_haste_timer - dt)
        if self.windrunner_storm_timer > 0:
            self.windrunner_storm_timer = max(0.0, self.windrunner_storm_timer - dt)
            for target in get_targetables(game_state):
                if not target.alive or target.owner_id == self.owner_id or not hasattr(target, "get_current_basic_attack_type"):
                    continue
                if target.get_current_basic_attack_type() == "melee" and (target.pos - self.pos).length() <= WINDRUNNER_REPEL_RADIUS + target.radius:
                    target.apply_knockback(target.pos - self.pos, WINDRUNNER_REPEL_DISTANCE)
        if self.hex_curse_timer > 0:
            self.hex_curse_timer = max(0.0, self.hex_curse_timer - dt)
        if self.design_ember > 0:
            # 灼炎：按剩余持续时间结算每秒伤害，再扣除持续时间
            if self.design_ember_timer > 0:
                ember_active_dt = min(dt, self.design_ember_timer)
                if game_state is not None and ember_active_dt > 0:
                    self.take_damage(
                        FLAME_EMBER_DPS
                        * ember_active_dt
                        * self.design_ember,
                        source=next(
                            (
                                c for c in game_state["characters"]
                                if c.is_flame_dancer()
                                and c.owner_id != self.owner_id
                            ),
                            None,
                        ),
                        damage_type="design_spell_flame_ember",
                        game_state=game_state,
                    )
                self.design_ember_timer = max(
                    0.0, self.design_ember_timer - dt
                )
                if self.design_ember_timer == 0:
                    self.design_ember = 0
            else:
                self.design_ember = 0
        if self.is_ghost_priest() and game_state is not None:
            self.design_ghost_aura_timer += dt
            while self.design_ghost_aura_timer >= GHOST_DREAD_AURA_INTERVAL:
                self.design_ghost_aura_timer -= GHOST_DREAD_AURA_INTERVAL
                for aura_enemy in get_targetables(game_state):
                    if (
                        aura_enemy.alive
                        and aura_enemy.owner_id != self.owner_id
                        and (aura_enemy.pos - self.pos).length()
                        <= GHOST_DREAD_AURA_RADIUS
                    ):
                        apply_dread = getattr(aura_enemy, "apply_dread", None)
                        if apply_dread is not None:
                            apply_dread(1)
            self.design_misc_timer += dt
            while self.design_misc_timer >= GHOST_WHISPER_INTERVAL:
                self.design_misc_timer -= GHOST_WHISPER_INTERVAL
                whisper_target = None
                for candidate in get_targetables(game_state):
                    if (
                        candidate.alive
                        and candidate.owner_id != self.owner_id
                        and int(getattr(candidate, "design_dread", 0)) > 0
                        and (candidate.pos - self.pos).length()
                        <= GHOST_WHISPER_RANGE
                    ):
                        if whisper_target is None or (candidate.pos - self.pos).length_squared() < (whisper_target.pos - self.pos).length_squared():
                            whisper_target = candidate
                if whisper_target is not None:
                    whisper_target.take_damage(GHOST_WHISPER_DAMAGE, source=self, damage_type="design_spell_ghost_whisper", game_state=game_state)
                    whisper_target.apply_fear(
                        GHOST_WHISPER_FEAR, self.owner_id,
                        source_pos=self.pos,
                    )
                    spawn_attack_impact(game_state, whisper_target.pos, GHOST_FEAR_TEAL, radius=12, thickness=2, burst_count=8)
        if self.is_abyssal_watcher() and game_state is not None:
            self.design_gaze_aura_timer += dt
            while self.design_gaze_aura_timer >= GAZE_AURA_INTERVAL:
                self.design_gaze_aura_timer -= GAZE_AURA_INTERVAL
                for candidate in get_targetables(game_state):
                    if (
                        candidate.alive
                        and candidate.owner_id != self.owner_id
                        and (candidate.pos - self.pos).length()
                        <= GAZE_AURA_RADIUS
                    ):
                        apply_gaze = getattr(candidate, "apply_gaze", None)
                        if apply_gaze is not None:
                            apply_gaze(1)
        if self.is_riftbreaker() and game_state is not None:
            if self.design_rift_phase_haste_timer > 0:
                self.design_rift_phase_haste_timer = max(
                    0.0, self.design_rift_phase_haste_timer - dt
                )
            self.design_rift_phase_timer += dt
            while self.design_rift_phase_timer >= RIFT_PHASE_INTERVAL:
                self.design_rift_phase_timer -= RIFT_PHASE_INTERVAL
                phase_dir = random_unit_vector()
                phase_target = self.pos + phase_dir * RIFT_PHASE_DISTANCE
                phase_target.x = clamp(phase_target.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
                phase_target.y = clamp(phase_target.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
                self.pos = phase_target
                self.update_rect()
                self.design_rift_phase_haste_timer = (
                    RIFT_PHASE_HASTE_DURATION
                )
                if game_state is not None:
                    spawn_attack_impact(game_state, self.pos, RIFT_BLUE, radius=16, thickness=3, burst_count=10)
        if self.duel_haste_timer > 0:
            self.duel_haste_timer = max(0.0, self.duel_haste_timer - dt)
        if self.gladiator_duel_timer > 0:
            self.gladiator_duel_timer = max(0.0, self.gladiator_duel_timer - dt)
        if self.tinkerer_overclock_timer > 0:
            self.tinkerer_overclock_timer = max(0.0, self.tinkerer_overclock_timer - dt)
            if self.tinkerer_overclock_timer == 0 and self.held_weapon is not None and self.held_weapon.get("overclocked"):
                self.clear_weapon()
        if self.valkyrie_dive_timer > 0:
            self.valkyrie_dive_timer = max(0.0, self.valkyrie_dive_timer - dt)
            if self.valkyrie_dive_timer == 0 and self.valkyrie_dive_target is not None:
                current_enemies = [enemy for enemy in get_targetables(game_state) if enemy.alive and enemy.owner_id != self.owner_id]
                if current_enemies:
                    fresh_anchor = max(
                        current_enemies,
                        key=lambda enemy: (
                            sum(1 for other in current_enemies if (other.pos - enemy.pos).length() <= VALKYRIE_SLAM_RADIUS),
                            -sum((other.pos - enemy.pos).length() for other in current_enemies),
                        ),
                    )
                    if (fresh_anchor.pos - self.valkyrie_dive_target).length() > VALKYRIE_RETARGET_RADIUS:
                        self.valkyrie_dive_target = pygame.Vector2(fresh_anchor.pos)
                self.pos = pygame.Vector2(self.valkyrie_dive_target)
                self.pos.x = clamp(self.pos.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
                self.pos.y = clamp(self.pos.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
                if game_state is not None:
                    add_design_effect(
                        game_state,
                        DesignEffect(
                            "valkyrie_landing",
                            self,
                            pygame.Vector2(self.pos),
                            radius=VALKYRIE_SLAM_RADIUS,
                            lifetime=VALKYRIE_LANDING_LIFETIME,
                        ),
                    )
                    for _ in range(14):
                        game_state["death_particles"].append(DeathParticle(self.pos, VALKYRIE_LANDING_COLOR, dust=True))
                self.add_true_shield(VALKYRIE_TRUE_SHIELD)
                for target in get_targetables(game_state):
                    if not target.alive or target.owner_id == self.owner_id:
                        continue
                    if (target.pos - self.pos).length() <= VALKYRIE_SLAM_RADIUS + getattr(target, "radius", 0):
                        target.take_damage(VALKYRIE_SLAM_DAMAGE, source=self, damage_type="skyfall_strike", game_state=game_state)
                        if hasattr(target, "apply_stun"):
                            target.apply_stun(VALKYRIE_SLAM_STUN)
                self.valkyrie_dive_target = None
                self.update_rect()
        if self.dark_reflect_timer > 0:
            self.dark_reflect_timer = max(0.0, self.dark_reflect_timer - dt)
        if self.job_name == SOUL_ARBITER_JOB_NAME:
            self.update_soul_arbiter_chains(dt, game_state)
        if self.bloodwraith_shield_timer > 0:
            self.bloodwraith_shield_timer = max(0.0, self.bloodwraith_shield_timer - dt)
            if self.bloodwraith_shield_timer == 0:
                self.bloodwraith_shield_hp = 0.0
        if self.phantom_lancer_throw_speed_timer > 0:
            self.phantom_lancer_throw_speed_timer = max(0.0, self.phantom_lancer_throw_speed_timer - dt)
        if self.phantom_lancer_spear_hunt_timer > 0:
            self.phantom_lancer_spear_hunt_timer = max(0.0, self.phantom_lancer_spear_hunt_timer - dt)
        if self.bloodwraith_rage_active:
            self.take_damage(self.max_hp * BLOODWRAITH_RAGE_DRAIN_RATIO * dt, source=self, damage_type="true_bloodwraith_rage_drain", game_state=game_state)
        if self.design_phoenix_wrath_timer > 0:
            self.design_phoenix_wrath_timer = max(0.0, self.design_phoenix_wrath_timer - dt)
            self.design_phoenix_wrath_accum += dt
            while self.design_phoenix_wrath_accum >= 1.0:
                self.design_phoenix_wrath_accum -= 1.0
                if self.alive:
                    self.take_damage(
                        PHOENIX_WRATH_DOT_BASE + self.design_phoenix_fire,
                        source=self.design_phoenix_wrath_source,
                        damage_type="design_spell_phoenix_wrath",
                        game_state=game_state,
                    )
            if self.design_phoenix_wrath_timer == 0:
                self.design_phoenix_wrath_accum = 0.0
                self.design_phoenix_wrath_source = None
        if self.is_phoenix() and self.design_phoenix_egg_timer > 0:
            self.design_phoenix_egg_timer = max(0.0, self.design_phoenix_egg_timer - dt)
            if self.design_phoenix_egg_timer == 0:
                self.end_phoenix_egg(game_state)
        if self.is_xuanwu():
            if self.design_shell_guard_cooldown > 0:
                self.design_shell_guard_cooldown = max(0.0, self.design_shell_guard_cooldown - dt)
            self.design_shell_counter_timer += dt
            while self.design_shell_counter_timer >= XUANWU_COUNTER_INTERVAL:
                self.design_shell_counter_timer -= XUANWU_COUNTER_INTERVAL
                # 修复：原为 while stacks>=STEP 连打，但 xuanwu_counterattack 无敌人时提前 return 不消耗 → 死循环
                if self.design_shell_stacks >= XUANWU_COUNTER_SHELL_STEP:
                    self.xuanwu_counterattack(game_state)
            if self.design_xuan_bulwark_timer > 0:
                self.design_xuan_bulwark_timer = max(0.0, self.design_xuan_bulwark_timer - dt)
                if self.design_xuan_bulwark_timer == 0:
                    self.design_xuan_bulwark_shield = 0.0
        if self.is_tiger():
            # 血影追击：按带裂伤敌人数量结算移速加成
            self.tiger_refresh_move_bonus(game_state)
            if self.design_tiger_undying_timer > 0:
                self.design_tiger_undying_timer = max(
                    0.0, self.design_tiger_undying_timer - dt
                )
                if self.design_tiger_undying_timer <= 1e-9:
                    self.design_tiger_undying_timer = 0.0
                self.hp = 1.0
        if self.is_susanoo() and self.design_susanoo_chant_timer > 0:
            self.design_susanoo_chant_timer = max(
                0.0, self.design_susanoo_chant_timer - dt
            )
            if self.design_susanoo_chant_timer <= 1e-9:
                self.design_susanoo_chant_timer = 0.0
                self.resolve_susanoo_raijin(game_state)
        if self.is_dragon():
            if self.design_dragon_sweep_cooldown > 0:
                self.design_dragon_sweep_cooldown = max(0.0, self.design_dragon_sweep_cooldown - dt)
            if self.design_dragon_form == "thunder":
                self.design_dragon_zap_timer += dt
                while self.design_dragon_zap_timer >= DRAGON_THUNDER_ZAP_INTERVAL:
                    self.design_dragon_zap_timer -= DRAGON_THUNDER_ZAP_INTERVAL
                zap_target = select_nearest_enemy(self, game_state["characters"]) if game_state is not None else None
                if zap_target is not None and zap_target.alive:
                    zap_target.take_damage(
                        self.base_attack_damage * DRAGON_THUNDER_ZAP_ATTACK_RATIO,
                        source=self, damage_type="true_dragon_zap",
                        game_state=game_state,
                    )
            else:
                self.design_dragon_heal_timer += dt
                while self.design_dragon_heal_timer >= DRAGON_WOOD_HEAL_INTERVAL:
                    self.design_dragon_heal_timer -= DRAGON_WOOD_HEAL_INTERVAL
                    self.heal(self.max_hp * DRAGON_WOOD_HEAL_RATIO)
        if self.is_design_role() and self.design_meta.get("role_num") == 98:
            self.design_xp_timer += dt
            while self.design_xp_timer >= 5.0:
                self.design_xp_timer -= 5.0
                self.add_design_xp(25.0)
            if self.design_level_fx_timer > 0:
                self.design_level_fx_timer = max(0.0, self.design_level_fx_timer - dt)
                if self.design_level_fx_timer == 0:
                    self.design_level_fx_scale = 1.0

        if self.ninja_dash_timer > 0:
            self.ninja_dash_timer = max(0.0, self.ninja_dash_timer - dt)
        if self.melee_gap_dash_timer > 0:
            self.melee_gap_dash_timer = max(0.0, self.melee_gap_dash_timer - dt)
        if self.melee_gap_dash_cooldown > 0:
            self.melee_gap_dash_cooldown = max(0.0, self.melee_gap_dash_cooldown - dt)

        # 聚光使【贯穿激光】引导计时递减；引导期间即使 MP 满也不得再次释放主动技能
        if getattr(self, "design_ray_channel_timer", 0.0) > 0:
            self.design_ray_channel_timer = max(0.0, self.design_ray_channel_timer - dt)

        charge_energy_ready = (
            self.job_name == CHARGE_MASTER_JOB_NAME
            and self.charge_energy_value()
            + 1e-6
            >= CHARGE_ENERGY_MAX
        )
        if self.job_name == CHARGE_MASTER_JOB_NAME:
            auto_cast_ready = charge_energy_ready
        elif self.job_name == RAINMENDER_JOB_NAME:
            auto_cast_ready = (
                self.mp + 1e-6 >= RAINMENDER_SKILL_MP_COST
            )
        elif self.job_name == AETHER_JOB_NAME:
            auto_cast_ready = (
                self.design_aether_charge + 1e-6 >= AETHER_SKILL_CHARGE_MAX
                and self.design_aether_drain_cd <= 1e-6
                and self.mp + 1e-6 >= 1.0
            )
        else:
            auto_cast_ready = self.mp >= self.max_mp
        if (
            auto_cast_ready
            and self.clone_mode is None
            and (
            self.stun_timer <= 0
            or self.config["skill_id"] in {"time_rewind", "sunfire_kagura"}
        ) and (
            self.job_name != LIGHTWEAVER_JOB_NAME
            or getattr(self, "design_ray_channel_timer", 0.0) <= 0
        )
        ):
            self.cast_skill(game_state)

    def update(self, dt, game_state):
        if not self.alive:
            if self.job_name == COLOSSUS_JOB_NAME:
                self.design_colossus_pool = 0.0
            return
        twin_chanting_at_start = (
            self.is_twin_mirror()
            and getattr(self, "twin_mirror_chant_timer", 0.0) > 0
        )

        if self.attack_anim_timer > 0.0:
            self.attack_anim_timer = max(0.0, self.attack_anim_timer - dt)

        self.heal(self.hp_regen * dt)

        self.spawn_fx_timer = max(0.0, self.spawn_fx_timer - dt)
        if self.spawn_fx_timer > 0 and game_state is not None and game_state.get("elapsed_time", 0.0) <= SPAWN_FX_DURATION:
            # 开场登场演出：角色定格站立，仅播放登场特效
            self.vel *= 0.0
            self.recent_move_dir = pygame.Vector2(0, 0)
            self.update_rect()
            self.update_facing(game_state)
            return

        self.update_soul_fire(dt, game_state)
        self.update_envy_cast(dt, game_state)
        self.update_loyal_guard(dt, game_state)
        self.update_grudge_blade(dt, game_state)
        self.update_prelate(dt, game_state)
        self.update_chargemaster(dt, game_state)
        self.update_hammerman(dt, game_state)
        self.update_builder(dt, game_state)
        if self.job_name == CRIMSON_JOB_NAME:
            self._crimson_update_ran = True
        self.update_crimson_frenzy(dt, game_state)
        if self.job_name == RAINMENDER_JOB_NAME:
            self._rainmender_update_ran = True
        self.update_rainmender(dt, game_state)
        if self.job_name == COLOSSUS_JOB_NAME:
            self._colossus_update_ran = True
        self.update_colossus(dt, game_state)
        if self.job_name == IRONVOW_JOB_NAME:
            self._ironvow_update_ran = True
        self.update_ironvow(dt, game_state)
        if self.job_name == VOLLEY_JOB_NAME:
            self._volley_update_ran = True
        self.update_volley(dt, game_state)
        if self.job_name == AETHER_JOB_NAME:
            self._aether_update_ran = True
        self.update_aether(dt, game_state)
        self.update_conduit(dt, game_state)
        self.update_jurist(dt, game_state)
        self._damocles_update_ran = True
        self.update_damocles(dt, game_state)
        self._verdict_update_ran = True
        self.update_verdict(dt, game_state)
        self._rites_update_ran = True
        self.update_rites(dt, game_state)
        self._star_mark_update_ran = True
        self.update_star_mark(dt, game_state)
        self.update_elementalist(dt, game_state)
        self.update_sentinel_status(dt, game_state)
        self.update_grenadier(dt, game_state)
        self.update_weaver_status(dt, game_state)
        self.update_voidwalker_status(dt, game_state)
        self.update_golem_status(dt, game_state)
        self._rift_mark_update_ran = True
        self.update_rift_mark(dt, game_state)
        self._riftblade_update_ran = True
        self.update_riftblade(dt, game_state)
        self._oath_update_ran = True
        self.update_oath(dt, game_state)
        self._hymn_update_ran = True
        self.update_hymn(dt, game_state)
        self._twin_update_ran = True
        self.update_twin(dt, game_state)
        self.update_tiger_wound(dt)
        self.update_ronin(dt, game_state)
        self.update_lich_status(dt, game_state)
        self.update_arachnid_status(dt, game_state)
        self.update_raincaller_status(dt, game_state)
        self.update_spellblade(dt, game_state)
        self.update_astral_status(dt, game_state)
        self.update_qi_status(dt, game_state)
        self.update_shadow_status(dt, game_state)
        self._resonance_update_ran = True
        self.update_resonance(dt, game_state)
        self._arc_current_update_ran = True
        self.update_arc_current(dt, game_state)
        self._arcweaver_update_ran = True
        self.update_arcweaver(dt, game_state)
        self._star_update_ran = True
        self.update_star_piercer(dt, game_state)
        self.update_rampart(dt, game_state)
        self.update_rampart_throw(dt, game_state)
        self.update_medic(dt, game_state)
        self.update_snowball(dt, game_state)
        self.update_frost_coffin(dt, game_state)
        self.update_break(dt, game_state)
        self.update_vulnerable(dt)
        self.update_needle_pinhole(dt)
        self.update_ammo(dt, game_state)
        self.update_scattergun(dt, game_state)
        self.update_needle(dt, game_state)
        self.update_ley(dt, game_state)
        self.update_acoustic(dt)
        self.update_cover(dt, game_state)
        self.update_hex_warlock(dt, game_state)
        self.update_campaign_effects(dt, game_state)
        self.update_weak(dt)
        self.update_freeze_debuff(dt)
        self.update_pyro_bolt(dt, game_state)
        if self.design_spring_guard_timer > 0:
            self.design_spring_guard_timer = max(0.0, self.design_spring_guard_timer - dt)
        self.update_monk_shi(dt)
        self.update_knight_valor(dt)
        self.update_paladin_hot(dt)
        self.update_druid_sprite(dt, game_state)
        self.update_gunslinger_barrage(dt, game_state)
        self.update_mech_burst(dt, game_state)
        self.update_windrunner_shell(dt, game_state)
        # 毒师【炼制】：每存活 5 秒 +1 层
        if self.job_name == "Toxicologist" and self.alive:
            self.toxicologist_corrosion_progress += dt
            if self.toxicologist_corrosion_progress >= TOXIC_CORROSION_INTERVAL:
                self.toxicologist_corrosion_progress -= TOXIC_CORROSION_INTERVAL
                self.toxicologist_corrosion_stacks = min(
                    TOXICOLOGIST_CORROSION_STACK_MAX, self.toxicologist_corrosion_stacks + 1
                )
        self.update_vampire(dt, game_state)
        self.update_campaign_boss(dt, game_state)
        self.update_triad(dt)
        self.update_yearn(dt, game_state)
        if self.design_cast_retry_cooldown > 0:
            self.design_cast_retry_cooldown = max(0.0, self.design_cast_retry_cooldown - dt)
        self.update_soul_blade(dt, game_state)
        if self.design_overload_timer > 0:
            self.design_overload_timer = max(0.0, self.design_overload_timer - dt)
        if self.design_drain_stash > 0:
            self.gain_mp(self.design_drain_stash, "charge_drain_stash")
            self.design_drain_stash = 0.0
        if self.design_sparrow_host_id is not None:
            self.process_effects(dt, game_state)
            return

        self.process_effects(dt, game_state)
        if not self.alive:
            return
        if twin_chanting_at_start:
            self.vel *= 0.0
            self.update_rect()
            return

        if self.held_weapon is not None:
            self.held_weapon["cooldown"] = max(0.0, self.held_weapon["cooldown"] - dt)
            self.attack_cooldown = self.held_weapon["cooldown"]
        else:
            self.attack_cooldown = max(0.0, self.attack_cooldown - dt)

        self.wander_timer -= dt
        if self.wander_timer <= 0:
            self.choose_wander_direction()
        self.update_strafe_state(dt)

        if game_state.get("global_time_stop_timer", 0.0) > 0 and self.owner_id != game_state.get("global_time_stop_owner"):
            self.vel *= 0.0
            self.update_rect()
            return

        if self.stun_timer > 0 or self.smasher_leap_timer > 0 or self.valkyrie_dive_timer > 0 or self.sleep_timer > 0 or self.design_colossus_air_timer > 0:
            self.vel *= 0.0
            self.update_rect()
            return

        target = self.get_target(game_state)
        if self.held_weapon is None:
            weapon_orb_target = self.get_nearest_weapon_orb(game_state)
        elif self.job_name == PHANTOM_LANCER_JOB_NAME and self.phantom_lancer_spear_hunt_timer > 0:
            # 绝影枪客已持普通武器时仍可去拾取专属冷锋枪（化为枪意替换）
            weapon_orb_target = self.get_nearest_weapon_orb(game_state)
        else:
            weapon_orb_target = None
        desired = pygame.Vector2(self.wander_dir)
        current_range = self.get_current_attack_range()
        current_attack_type = self.get_current_basic_attack_type()
        if self.job_name == BLOODHUNTER_JOB_NAME:
            lowest = self.bloodhunter_lowest_enemy(game_state)
            self._bloodhunter_scent_active = bool(
                target is not None
                and lowest is target
                and (target.pos - self.pos).length() > current_range
                and weapon_orb_target is None
            )
        hold_position = False
        apply_chase_noise = False
        orb_distance = None
        orb_direction = None
        if self.clone_mode == "illusion":
            weapon_orb_target = None
            desired = pygame.Vector2(self.wander_dir)
        if self.charm_timer > 0 and self.charm_owner_id is not None:
            weapon_orb_target = None
            source = next((character for character in game_state["characters"] if character.alive and character.owner_id == self.charm_owner_id), None)
            if source is not None:
                to_source = source.pos - self.pos
                if to_source.length_squared() > 0:
                    desired = to_source.normalize()
            hold_position = False
            apply_chase_noise = False
            target = None
        if weapon_orb_target is not None:
            to_orb = weapon_orb_target.pos - self.pos
            orb_distance = to_orb.length()
            if orb_distance > 0:
                orb_direction = to_orb.normalize()
                desired = orb_direction
                apply_chase_noise = True
        if target is not None:
            to_target = target.pos - self.pos
            distance = to_target.length()
            if distance <= 0.0:
                # 目标与自身重叠（治疗型角色把自己当治疗目标时）：原地施放，不进入位移分支
                desired = pygame.Vector2()
                hold_position = True
                apply_chase_noise = False
                can_fire = (
                    self.attack_cooldown <= 0
                    and self.sniper_charge_timer <= 0
                    and self.charm_timer <= 0
                    and self.disarm_timer <= 0
                    and self.blind_timer <= 0
                )
                if can_fire and self.held_weapon is None:
                    self.fire_basic_attack(target, game_state)
            else:
                direction = to_target.normalize()
                pursuit_direction = direction
                if self.can_use_melee_dash():
                    intercept_pos = self.get_melee_intercept_position(target)
                    intercept_offset = intercept_pos - self.pos
                    if intercept_offset.length_squared() > 0:
                        pursuit_direction = intercept_offset.normalize()
                    if self.try_start_melee_dash(pursuit_direction, distance, current_range):
                        desired = pursuit_direction
                        apply_chase_noise = False
                if current_attack_type == "ranged" and distance < RANGED_SAFE_DISTANCE:
                    desired = -direction
                    apply_chase_noise = False
                    hold_position = False
                    if self.vel.length_squared() > 0:
                        self.vel *= -0.4
                elif current_attack_type == "ranged" and distance <= current_range:
                    perpendicular = pygame.Vector2(-direction.y, direction.x) * self.strafe_sign
                    midpoint = (RANGED_SAFE_DISTANCE + current_range) * 0.5
                    span = max(1.0, (current_range - RANGED_SAFE_DISTANCE) * 0.5)
                    radial_correction = clamp((distance - midpoint) / span, -1.0, 1.0)
                    desired = perpendicular * STRAFE_ORBIT_WEIGHT + direction * radial_correction * STRAFE_RADIAL_WEIGHT
                    apply_chase_noise = True
                    hold_position = False
                elif self.clone_mode == "illusion":
                    desired = pygame.Vector2(self.wander_dir)
                    apply_chase_noise = True
                    hold_position = False
                elif self.can_use_melee_dash() and distance > current_range:
                    if orb_direction is not None and orb_distance is not None and orb_distance > self.radius + weapon_orb_target.radius:
                        if distance <= current_range + MELEE_DASH_TRIGGER_BUFFER:
                            desired = pursuit_direction
                            apply_chase_noise = self.melee_gap_dash_timer <= 0
                        else:
                            desired = (orb_direction * 0.72 + pursuit_direction * 0.28)
                            apply_chase_noise = True
                    else:
                        desired = pursuit_direction
                        apply_chase_noise = self.melee_gap_dash_timer <= 0
                elif self.held_weapon is None and orb_direction is not None and orb_distance is not None:
                    if orb_distance > self.radius + weapon_orb_target.radius:
                        if distance <= current_range:
                            desired = (orb_direction * 0.8 + direction * 0.2)
                            apply_chase_noise = True
                        else:
                            desired = orb_direction
                            apply_chase_noise = True
                    else:
                        if distance > current_range:
                            desired = direction
                            apply_chase_noise = True
                        else:
                            desired = pygame.Vector2()
                            hold_position = True
                            apply_chase_noise = False
                elif distance > current_range:
                    desired = pursuit_direction
                    apply_chase_noise = True
                else:
                    desired = pygame.Vector2()
                    hold_position = True
                    apply_chase_noise = False

                can_fire = self.attack_cooldown <= 0 and self.sniper_charge_timer <= 0 and self.charm_timer <= 0 and self.disarm_timer <= 0 and self.blind_timer <= 0
                if self.is_soul_casket():
                    can_fire = False  # 本体不出手，由剑灵代打
                if (
                    self.job_name == LIGHTWEAVER_JOB_NAME
                    and getattr(self, "design_ray_channel_timer", 0.0) > 0
                ):
                    can_fire = False
                in_range = distance <= current_range or current_range >= WEAPON_RANGE_INFINITE
                if can_fire and in_range:
                    if self.held_weapon is None:
                        self.fire_basic_attack(target, game_state)
                    else:
                        self.fire_equipped_weapon(target, game_state)

        if self.root_timer > 0:
            desired = pygame.Vector2()
            hold_position = True
            apply_chase_noise = False

        if self.design_immobile:
            desired = pygame.Vector2()
            hold_position = True
            apply_chase_noise = False

        # 聚光使【贯穿激光】引导期间：角色定身，不可移动
        if getattr(self, "design_ray_channel_timer", 0.0) > 0:
            desired = pygame.Vector2()
            hold_position = True
            apply_chase_noise = False

        if self.design_fear_timer > 0 and game_state is not None:
            fear_origin = None
            if getattr(self, "design_fear_source_pos", None) is not None:
                fear_origin = pygame.Vector2(self.design_fear_source_pos)
            elif self.design_fear_source_id is not None:
                fear_source = next(
                    (c for c in game_state["characters"]
                     if c.owner_id == self.design_fear_source_id and c.alive),
                    None,
                )
                if fear_source is not None:
                    fear_origin = fear_source.pos
            if fear_origin is not None:
                away = self.pos - fear_origin
                if away.length_squared() > 0:
                    desired = away.normalize()
                else:
                    desired = random_unit_vector()
            else:
                desired = random_unit_vector()
            hold_position = False
            apply_chase_noise = True

        if apply_chase_noise and desired.length_squared() > 0:
            desired = self.apply_chase_noise(desired.normalize(), dt)
        separation = self.get_separation_vector(game_state)

        if hold_position:
            self.vel *= 0.12
        steer_vector = pygame.Vector2()
        if desired.length_squared() > 0:
            desired = desired.normalize()
            self.vel += desired * CHARACTER_ACCELERATION * dt
            steer_vector += desired
        if separation.length_squared() > 0:
            separation_scale = SEPARATION_FORCE * (SEPARATION_HOLD_BIAS if hold_position else 1.0)
            self.vel += separation * CHARACTER_ACCELERATION * separation_scale * dt
            steer_vector += separation * separation_scale
        if steer_vector.length_squared() > 0:
            self.recent_move_dir = steer_vector.normalize()

        max_speed = self.move_speed * self.get_speed_modifier()
        friction_scale = max(0.0, 1.0 - CHARACTER_FRICTION * dt)
        self.vel *= friction_scale
        if self.vel.length() > max_speed:
            self.vel.scale_to_length(max_speed)

        previous_pos = pygame.Vector2(self.pos)
        self.pos += self.vel * dt
        self.on_distance_moved((self.pos - previous_pos).length(), game_state)
        hit_x = False
        hit_y = False
        if self.pos.x - self.radius < ARENA_RECT.left:
            self.pos.x = ARENA_RECT.left + self.radius
            hit_x = True
        elif self.pos.x + self.radius > ARENA_RECT.right:
            self.pos.x = ARENA_RECT.right - self.radius
            hit_x = True
        if self.pos.y - self.radius < ARENA_RECT.top:
            self.pos.y = ARENA_RECT.top + self.radius
            hit_y = True
        elif self.pos.y + self.radius > ARENA_RECT.bottom:
            self.pos.y = ARENA_RECT.bottom - self.radius
            hit_y = True

        if hit_x:
            self.vel.x *= -CHARACTER_BOUNCE
            self.choose_wander_direction()
        if hit_y:
            self.vel.y *= -CHARACTER_BOUNCE
            self.choose_wander_direction()

        self.update_rect()
        self.update_facing(game_state)
        moved_distance = (self.pos - previous_pos).length()
        self.update_walk_anim(dt, moved_distance)

    def update_walk_anim(self, dt, moved_distance):
        """根据本帧实际移动距离推进步行动画；站立时平滑收束。"""
        if dt <= 0.0:
            return
        speed = moved_distance / dt
        moving = speed > 14.0
        self.design_gaze_is_moving = moving
        self.design_gaze_last_pos = pygame.Vector2(self.pos)
        target = 1.0 if moving else 0.0
        self.walk_anim_amount += (target - self.walk_anim_amount) * min(1.0, dt * 10.0)
        if self.walk_anim_amount < 0.002:
            self.walk_anim_amount = 0.0
        if moving and self.walk_anim_amount > 0.002:
            stride_freq = 1.45 + min(speed, 260.0) / 260.0 * 1.15
            self.walk_anim_phase = (self.walk_anim_phase + dt * stride_freq) % 1.0

    def update_facing(self, game_state):
        near = None
        near_d2 = float("inf")
        for other in game_state.get("characters", []):
            if other.alive and other.owner_id != self.owner_id:
                d2 = (other.pos - self.pos).length_squared()
                if d2 < near_d2:
                    near_d2 = d2
                    near = other
        if near is not None:
            self.facing_angle = math.degrees(math.atan2(near.pos.y - self.pos.y, near.pos.x - self.pos.x))
        elif self.recent_move_dir.length_squared() > 0.001:
            self.facing_angle = math.degrees(math.atan2(self.recent_move_dir.y, self.recent_move_dir.x))

    def resolve_overlap(self, other):
        if not self.alive or not other.alive:
            return

        offset = other.pos - self.pos
        distance = offset.length()
        min_distance = self.radius + other.radius - 1
        if 0 < distance < min_distance:
            normal = offset / distance
            overlap = min_distance - distance
            self.pos -= normal * (overlap / 2)
            other.pos += normal * (overlap / 2)
            self.vel -= normal * CHARACTER_PUSH_SPEED
            other.vel += normal * CHARACTER_PUSH_SPEED
        elif distance == 0:
            normal = random_unit_vector()
            self.pos -= normal * 1.5
            other.pos += normal * 1.5
            self.vel -= normal * CHARACTER_PUSH_SPEED
            other.vel += normal * CHARACTER_PUSH_SPEED

        self.pos.x = clamp(self.pos.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
        self.pos.y = clamp(self.pos.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
        other.pos.x = clamp(other.pos.x, ARENA_RECT.left + other.radius, ARENA_RECT.right - other.radius)
        other.pos.y = clamp(other.pos.y, ARENA_RECT.top + other.radius, ARENA_RECT.bottom - other.radius)
        self.update_rect()
        other.update_rect()

    def draw_shape(self, surface):
        center = pygame.Vector2(self.pos)
        draw_color = (255, 72, 72) if self.hit_flash_timer > 0 else self.get_visual_color()
        attack_progress = None
        if self.attack_anim_timer > 0.0:
            attack_progress = 1.0 - self.attack_anim_timer / ATTACK_ANIM_DURATION
            attack_progress = max(0.0, min(1.0, attack_progress))
        walk_phase = self.walk_anim_phase if self.walk_anim_amount > 0.18 else None
        figure_variant = self.get_figure_variant()
        hit_flash = self.hit_flash_timer > 0
        figure_radius = self.radius
        if (
            self.is_design_role()
            and self.design_meta.get("role_num") == 98
            and self.design_level_fx_timer > 0
        ):
            figure_radius *= max(1.0, self.design_level_fx_scale)
        if draw_character_figure(
            surface,
            self.job_name,
            draw_color,
            (round(center.x), round(center.y)),
            figure_radius,
            self.facing_angle,
            attack_progress=attack_progress,
            walk_phase=walk_phase,
            variant=figure_variant,
            hit_flash=hit_flash,
        ):
            return
        if self.is_twin_mirror():
            angle = self.design_misc_timer * 2.4
            orbit = pygame.Vector2(self.radius * 0.34, 0).rotate_rad(angle)
            primary = self.color
            secondary = TWIN_MIRROR_BLACK_COLOR if self.twin_mirror_form == "white" else TWIN_MIRROR_WHITE_COLOR
            left_center = (round(center.x - orbit.x), round(center.y - orbit.y))
            right_center = (round(center.x + orbit.x), round(center.y + orbit.y))
            pygame.draw.circle(surface, secondary, left_center, max(6, self.radius - 5))
            pygame.draw.circle(surface, primary, right_center, max(7, self.radius - 3))
            pygame.draw.circle(surface, BORDER_COLOR, left_center, max(6, self.radius - 5), 1)
            pygame.draw.circle(surface, BORDER_COLOR, right_center, max(7, self.radius - 3), 1)
            return
        if self.shape in ROTATABLE_SHAPES:
            size = int(self.radius * 2 + 12)
            icon_surface = pygame.Surface((size, size), pygame.SRCALPHA)
            draw_shape_icon(icon_surface, self.shape, draw_color, (size // 2, size // 2), self.radius - 2)
            rotate_deg = -90.0 - self.facing_angle
            rotated_surface = pygame.transform.rotozoom(icon_surface, rotate_deg, 1.0)
            surface.blit(rotated_surface, rotated_surface.get_rect(center=(round(center.x), round(center.y))))
        else:
            body_radius = self.radius - 2
            if self.shape == "tide_droplet":
                # 潮汐妖灵：呼吸缩放 + 扩散涟漪
                ticks = pygame.time.get_ticks()
                phase = (ticks % 2400) / 2400.0
                body_radius = int(round((self.radius - 2) * (1.0 + 0.06 * math.sin(phase * 6.28318))))
                ripple = (ticks % 1600) / 1600.0
                ripple_r = int(round((self.radius + 2) * (1.0 + ripple * 0.55)))
                ripple_alpha = int(90 * (1.0 - ripple))
                if ripple_alpha > 6:
                    ring = pygame.Surface((ripple_r * 2 + 8, ripple_r * 2 + 8), pygame.SRCALPHA)
                    pygame.draw.circle(
                        ring, (*mix_color(draw_color, (200, 246, 255), 0.6), ripple_alpha),
                        (ring.get_width() // 2, ring.get_height() // 2), ripple_r, 2,
                    )
                    surface.blit(ring, ring.get_rect(center=(round(center.x), round(center.y))))
            draw_shape_icon(surface, self.shape, draw_color, (round(center.x), round(center.y)), body_radius)
            rad = math.radians(self.facing_angle)
            dir_vec = pygame.Vector2(math.cos(rad), math.sin(rad))
            perpendicular = pygame.Vector2(-dir_vec.y, dir_vec.x) * 3
            tip = center + dir_vec * (self.radius + 6)
            base_1 = center + dir_vec * (self.radius + 1) + perpendicular
            base_2 = center + dir_vec * (self.radius + 1) - perpendicular
            pygame.draw.polygon(
                surface,
                (235, 240, 248),
                [(round(tip.x), round(tip.y)), (round(base_1.x), round(base_1.y)), (round(base_2.x), round(base_2.y))],
            )

    def draw_spawn_fx(self, surface):
        if self.spawn_fx_timer <= 0:
            return
        if self.gold_spawn_fx:
            self.draw_spawn_fx_gold(surface)
            return
        progress = 1.0 - self.spawn_fx_timer / max(0.1, SPAWN_FX_DURATION)
        center_x = round(self.pos.x)
        center_y = round(self.pos.y)
        local_radius = max(8, int(self.radius))
        # 局部叠加层，避免全屏 SRCALPHA 开销
        extents = local_radius * 3 + 24
        overlay = pygame.Surface((extents, extents), pygame.SRCALPHA)
        cx = extents // 2
        cy = extents // 2
        # 光柱：角色颜色垂直光带，随登场进度收缩
        pillar_half = max(3, int(local_radius * 0.55 * (1.0 - progress * 0.45)))
        pillar_height = int(extents * 0.72 * (1.15 - progress * 0.35))
        pillar_alpha = int(120 * (1.0 - progress))
        if pillar_alpha > 0:
            pillar_rect = pygame.Rect(cx - pillar_half, cy - local_radius - pillar_height, pillar_half * 2, pillar_height + local_radius * 2)
            pygame.draw.rect(overlay, (*self.get_visual_color(), min(255, pillar_alpha)), pillar_rect, border_radius=pillar_half)
            pygame.draw.rect(overlay, (*SPAWN_FX_GLOW_COLOR, max(30, pillar_alpha // 2)), pillar_rect.inflate(pillar_half, 6), border_radius=pillar_half + 4)
        # 扩散光环：从角色底部向四周扩散并淡出
        ring_radius = int(local_radius * (0.6 + progress * 1.6))
        ring_alpha = int(180 * (1.0 - progress))
        if ring_alpha > 0:
            pygame.draw.circle(overlay, (*self.get_visual_color(), max(28, ring_alpha)), (cx, cy), max(4, ring_radius), 3)
            pygame.draw.circle(overlay, (*SPAWN_FX_GLOW_COLOR, max(16, ring_alpha // 2)), (cx, cy), max(3, ring_radius - 4), 1)
        # 顶部星芒：登场初期向上扬起的闪光颗粒
        if progress < 0.65:
            spark_alpha = int(200 * (1.0 - progress / 0.65))
            spark_count = 6
            for index in range(spark_count):
                angle = math.tau * index / spark_count
                start_r = local_radius * 0.5
                end_r = local_radius * (0.75 + progress * 1.4)
                sx = cx + math.cos(angle) * start_r
                sy = cy + math.sin(angle) * start_r * 0.85
                ex = cx + math.cos(angle) * end_r
                ey = cy + math.sin(angle) * end_r * 0.85 - (progress * 14.0)
                pygame.draw.line(overlay, (*SPAWN_FX_GLOW_COLOR, max(24, spark_alpha)), (round(sx), round(sy)), (round(ex), round(ey)), 2)
        surface.blit(overlay, (center_x - extents // 2, center_y - extents // 2))

    def draw_spawn_fx_gold(self, surface):
        progress = 1.0 - self.spawn_fx_timer / max(0.1, SPAWN_FX_DURATION)
        center_x = round(self.pos.x)
        center_y = round(self.pos.y)
        local_radius = max(8, int(self.radius))
        gold = (255, 208, 54)
        gold_light = (255, 246, 190)
        extents = local_radius * 4 + 40
        overlay = pygame.Surface((extents, extents), pygame.SRCALPHA)
        cx = extents // 2
        cy = extents // 2
        fade = 1.0 - progress
        # 底部金色光晕垫片
        if fade > 0:
            glow_r = int(local_radius * (1.1 + progress * 0.9))
            pygame.draw.circle(overlay, (*gold, int(52 * fade)), (cx, cy), max(6, glow_r))
        # 金色双光柱：亮金主柱 + 暖白描边，更宽更高
        pillar_half = max(4, int(local_radius * 0.72 * (1.0 - progress * 0.4)))
        pillar_height = int(extents * 0.82 * (1.18 - progress * 0.3))
        pillar_alpha = int(170 * fade)
        if pillar_alpha > 0:
            pillar_rect = pygame.Rect(cx - pillar_half, cy - local_radius - pillar_height, pillar_half * 2, pillar_height + local_radius * 2)
            pygame.draw.rect(overlay, (*gold, min(255, pillar_alpha)), pillar_rect, border_radius=pillar_half)
            pygame.draw.rect(overlay, (*gold_light, max(34, pillar_alpha // 2)), pillar_rect.inflate(pillar_half - 2, 8), border_radius=pillar_half + 3)
            pygame.draw.rect(overlay, (*gold_light, max(18, pillar_alpha // 3)), pillar_rect.inflate(pillar_half + 4, 12), border_radius=pillar_half + 6)
        # 金色双层光环
        ring_alpha = int(200 * fade)
        if ring_alpha > 0:
            ring_r = int(local_radius * (0.7 + progress * 1.9))
            pygame.draw.circle(overlay, (*gold, max(34, ring_alpha)), (cx, cy), max(4, ring_r), 4)
            pygame.draw.circle(overlay, (*gold_light, max(18, ring_alpha // 2)), (cx, cy), max(3, ring_r - 7), 1)
        # 金色 8 道射线 + 顶部小皇冠
        if progress < 0.7:
            spark_alpha = int(230 * (1.0 - progress / 0.7))
            for index in range(8):
                angle = math.tau * index / 8
                start_r = local_radius * 0.55
                end_r = local_radius * (0.9 + progress * 1.6)
                sx = cx + math.cos(angle) * start_r
                sy = cy + math.sin(angle) * start_r * 0.9
                ex = cx + math.cos(angle) * end_r
                ey = cy + math.sin(angle) * end_r * 0.9 - (progress * 18.0)
                pygame.draw.line(overlay, (*gold_light, max(28, spark_alpha)), (round(sx), round(sy)), (round(ex), round(ey)), 3)
            crown_y = cy - local_radius - int(extents * 0.68)
            crown_width = local_radius * 0.9
            crown_alpha = max(60, int(255 * (1.0 - progress * 0.75)))
            pygame.draw.polygon(
                overlay,
                (*gold, crown_alpha),
                [
                    (cx - int(crown_width), crown_y),
                    (cx - int(crown_width * 0.55), crown_y - int(crown_width * 0.55)),
                    (cx - int(crown_width * 0.22), crown_y + int(crown_width * 0.06)),
                    (cx, crown_y - int(crown_width * 0.72)),
                    (cx + int(crown_width * 0.22), crown_y + int(crown_width * 0.06)),
                    (cx + int(crown_width * 0.55), crown_y - int(crown_width * 0.55)),
                    (cx + int(crown_width), crown_y),
                ],
            )
            pygame.draw.polygon(
                overlay,
                (*gold_light, min(255, crown_alpha)),
                [
                    (cx - int(crown_width), crown_y),
                    (cx - int(crown_width * 0.55), crown_y - int(crown_width * 0.55)),
                    (cx - int(crown_width * 0.22), crown_y + int(crown_width * 0.06)),
                    (cx, crown_y - int(crown_width * 0.72)),
                    (cx + int(crown_width * 0.22), crown_y + int(crown_width * 0.06)),
                    (cx + int(crown_width * 0.55), crown_y - int(crown_width * 0.55)),
                    (cx + int(crown_width), crown_y),
                ],
                2,
            )
        surface.blit(overlay, (center_x - extents // 2, center_y - extents // 2))

    def draw_bars(self, surface, label_font):
        # 小人造型的帽子/羽饰/光环更高：血条/蓝条整体上移 7px，避免压住头部装饰
        bar_lift = 7 if supports_character_figure(self.job_name) else 0
        if self.is_twin_mirror():
            bar_width = 34
            bar_height = 4
            active_form = self.twin_mirror_form
            passive_form = "black" if active_form == "white" else "white"
            active_hp = getattr(self, self.twin_mirror_form_hp_attr(active_form), 0.0)
            passive_hp = getattr(self, self.twin_mirror_form_hp_attr(passive_form), 0.0)
            active_locked = getattr(self, self.twin_mirror_form_lock_attr(active_form), False)
            passive_locked = getattr(self, self.twin_mirror_form_lock_attr(passive_form), False)
            active_rect = pygame.Rect(round(self.pos.x - bar_width / 2), round(self.pos.y - self.radius - 16 - bar_lift), bar_width, bar_height)
            passive_rect = pygame.Rect(round(self.pos.x - bar_width / 2), round(self.pos.y - self.radius - 10 - bar_lift), bar_width, bar_height)
            mp_rect = pygame.Rect(round(self.pos.x - bar_width / 2), round(self.pos.y - self.radius - 4 - bar_lift), bar_width, bar_height)
            for rect, hp_value, color, locked, label, form in (
                (active_rect, active_hp, self.color, active_locked, "W" if active_form == "white" else "B", active_form),
                (passive_rect, passive_hp, TWIN_MIRROR_BLACK_COLOR if passive_form == "black" else TWIN_MIRROR_WHITE_COLOR, passive_locked, "W" if passive_form == "white" else "B", passive_form),
            ):
                pygame.draw.rect(surface, HEALTH_BG, rect, border_radius=2)
                if hp_value > 0:
                    fill = rect.copy()
                    form_max_hp = max(1.0, self.get_twin_mirror_form_max_hp(form))
                    fill.width = max(1, int(rect.width * (hp_value / form_max_hp)))
                    pygame.draw.rect(surface, color, fill, border_radius=2)
                pygame.draw.rect(surface, (76, 76, 76) if locked else BORDER_COLOR, rect, 1, border_radius=2)
                tag = label_font.render(label, True, BORDER_COLOR)
                surface.blit(tag, (rect.left - tag.get_width() - 2, rect.top - 1))
            pygame.draw.rect(surface, MANA_BG, mp_rect, border_radius=2)
            mp_ratio = self.mp / max(1.0, self.max_mp)
            if mp_ratio > 0:
                fill = mp_rect.copy()
                fill.width = max(1, int(mp_rect.width * mp_ratio))
                pygame.draw.rect(surface, MANA_COLOR, fill, border_radius=2)
            pygame.draw.rect(surface, BORDER_COLOR, mp_rect, 1, border_radius=2)
            mp_text = label_font.render("{}/{}".format(int(round(self.mp)), int(round(self.max_mp))), True, MANA_COLOR)
            surface.blit(mp_text, (mp_rect.right + 3, mp_rect.centery - mp_text.get_height() // 2))
            total_shield = self.true_shield + self.bloodwraith_shield_hp + self.sea_tide_shield_hp
            if total_shield > 0:
                shield_rect = pygame.Rect(active_rect.left, active_rect.top - 7, active_rect.width, 4)
                pygame.draw.rect(surface, (46, 58, 78), shield_rect, border_radius=2)
                shield_cap = max(self.max_hp * BEHEMOTH_TRUE_SHIELD_HP_RATIO, self.max_hp * BLOODWRAITH_SHIELD_RATIO, total_shield)
                shield_ratio = clamp(total_shield / shield_cap, 0.0, 1.0)
                fill = shield_rect.copy()
                fill.width = max(1, int(shield_rect.width * shield_ratio))
                shield_color = (198, 226, 255) if self.true_shield > 0 else (198, 88, 108) if self.bloodwraith_shield_hp > 0 else SEA_SAGE_WAVE_OUTER_COLOR
                pygame.draw.rect(surface, shield_color, fill, border_radius=2)
                pygame.draw.rect(surface, BORDER_COLOR, shield_rect, 1, border_radius=2)
            if self.held_weapon is not None:
                weapon_id = self.held_weapon["weapon_id"]
                display_name = weapon_id.replace("Gun", " Gun")
                label = f"{display_name} {self.held_weapon['ammo']}"
                text = label_font.render(label, True, WEAPON_DEFS[weapon_id]["projectile_color"])
                text_rect = text.get_rect(center=(round(self.pos.x), round(self.pos.y - self.radius - 22)))
                surface.blit(text, text_rect)
            return
        bar_width = 34
        bar_height = 5
        hp_rect = pygame.Rect(round(self.pos.x - bar_width / 2), round(self.pos.y - self.radius - 12 - bar_lift), bar_width, bar_height)
        mp_rect = pygame.Rect(round(self.pos.x - bar_width / 2), round(self.pos.y - self.radius - 5 - bar_lift), bar_width, bar_height)
        pygame.draw.rect(surface, HEALTH_BG, hp_rect, border_radius=2)
        pygame.draw.rect(surface, MANA_BG, mp_rect, border_radius=2)

        hp_ratio = self.hp / self.max_hp if self.max_hp else 0
        mp_ratio = self.mp / max(1.0, self.max_mp)
        if hp_ratio > 0:
            fill = hp_rect.copy()
            fill.width = max(1, int(hp_rect.width * hp_ratio))
            pygame.draw.rect(surface, self.get_visual_color(), fill, border_radius=2)
        if mp_ratio > 0:
            fill = mp_rect.copy()
            fill.width = max(1, int(mp_rect.width * mp_ratio))
            pygame.draw.rect(surface, MANA_COLOR, fill, border_radius=2)

        pygame.draw.rect(surface, BORDER_COLOR, hp_rect, 1, border_radius=2)
        pygame.draw.rect(surface, BORDER_COLOR, mp_rect, 1, border_radius=2)
        # MP 具体数值：显示「当前/上限」（例 63/120）
        mp_text = label_font.render("{}/{}".format(int(round(self.mp)), int(round(self.max_mp))), True, MANA_COLOR)
        surface.blit(mp_text, (mp_rect.right + 3, mp_rect.centery - mp_text.get_height() // 2))
    # 136 血岩巨像【残血池】：血条上方暗红细条（有玄血条时上移避免重叠）
        if getattr(self, "design_colossus_pool", 0.0) > 0:
            pool_top = hp_rect.top - 17 if Character._blood_visual_enabled else hp_rect.top - 12
            pool_rect = pygame.Rect(hp_rect.left, pool_top, hp_rect.width, 4)
            pygame.draw.rect(surface, (30, 20, 22), pool_rect, border_radius=2)
            pool_cap = max(1.0, self.max_hp * COLOSSUS_POOL_RATIO)
            pool_ratio = clamp(self.design_colossus_pool / pool_cap, 0.0, 1.0)
            if pool_ratio > 0:
                fill = pool_rect.copy()
                fill.width = max(1, int(pool_rect.width * pool_ratio))
                pygame.draw.rect(surface, COLOSSUS_POOL_COLOR, fill, border_radius=2)
            pygame.draw.rect(surface, (120, 62, 62), pool_rect, 1, border_radius=2)
        # 玄血条（仅玄血武者在场时显示）：血条上方第二生命暗红条；玄成时金边
        if Character._blood_visual_enabled and getattr(self, "design_blood_essence_max", 0.0) > 0:
            blood_rect = pygame.Rect(hp_rect.left, hp_rect.top - 12, hp_rect.width, 4)
            pygame.draw.rect(surface, (28, 24, 32), blood_rect, border_radius=2)
            blood_ratio = clamp(self.design_blood_essence / max(1.0, self.design_blood_essence_max), 0.0, 1.0)
            if blood_ratio > 0:
                fill = blood_rect.copy()
                fill.width = max(1, int(blood_rect.width * blood_ratio))
                pygame.draw.rect(surface, BLOOD_ESSENCE_COLOR, fill, border_radius=2)
            border_c = (255, 214, 120) if getattr(self, "design_blood_fused", False) else (96, 52, 64)
            pygame.draw.rect(surface, border_c, blood_rect, 1, border_radius=2)
        # 遮断阵营【遮断条】：金色，位于血条 0 位置（左端起向右爬），比例 = 遮断条层数/当前生命值
        if getattr(self, "design_interrupt_bar", 0.0) > 0:
            interrupt_rect = pygame.Rect(hp_rect.left, mp_rect.bottom + 2, hp_rect.width, 4)
            pygame.draw.rect(surface, (46, 40, 30), interrupt_rect, border_radius=2)
            interrupt_ratio = clamp(self.design_interrupt_bar / max(1.0, self.hp), 0.0, 1.0)
            if interrupt_ratio > 0:
                fill = interrupt_rect.copy()
                fill.width = max(1, int(interrupt_rect.width * interrupt_ratio))
                pygame.draw.rect(surface, INTERRUPT_BAR_COLOR, fill, border_radius=2)
            pygame.draw.rect(surface, (120, 104, 70), interrupt_rect, 1, border_radius=2)
        if self.design_corrupted_blood > 0:
            blood_rect = pygame.Rect(hp_rect.left, mp_rect.bottom + 2, hp_rect.width, 4)
            pygame.draw.rect(surface, (40, 34, 52), blood_rect, border_radius=2)
            blood_cap = max(1.0, self.max_hp * SPARROW_BLOOD_RATIO)
            blood_ratio = clamp(self.design_corrupted_blood / blood_cap, 0.0, 1.0)
            if blood_ratio > 0:
                fill = blood_rect.copy()
                fill.width = max(1, int(blood_rect.width * blood_ratio))
                pygame.draw.rect(surface, SPARROW_BLOOD_COLOR, fill, border_radius=2)
            pygame.draw.rect(surface, BORDER_COLOR, blood_rect, 1, border_radius=2)
        total_shield = self.true_shield + self.bloodwraith_shield_hp + self.sea_tide_shield_hp
        if total_shield > 0:
            shield_rect = pygame.Rect(hp_rect.left, hp_rect.top - 7, hp_rect.width, 4)
            pygame.draw.rect(surface, (46, 58, 78), shield_rect, border_radius=2)
            shield_cap = max(self.max_hp * BEHEMOTH_TRUE_SHIELD_HP_RATIO, self.max_hp * BLOODWRAITH_SHIELD_RATIO, total_shield)
            shield_ratio = clamp(total_shield / shield_cap, 0.0, 1.0)
            fill = shield_rect.copy()
            fill.width = max(1, int(shield_rect.width * shield_ratio))
            shield_color = (198, 226, 255) if self.true_shield > 0 else (198, 88, 108) if self.bloodwraith_shield_hp > 0 else SEA_SAGE_WAVE_OUTER_COLOR
            pygame.draw.rect(surface, shield_color, fill, border_radius=2)
            pygame.draw.rect(surface, BORDER_COLOR, shield_rect, 1, border_radius=2)

        if self.held_weapon is not None:
            weapon_id = self.held_weapon["weapon_id"]
            display_name = weapon_id.replace("Gun", " Gun")
            label = f"{display_name} {self.held_weapon['ammo']}"
            text = label_font.render(label, True, WEAPON_DEFS[weapon_id]["projectile_color"])
            text_rect = text.get_rect(center=(round(self.pos.x), round(self.pos.y - self.radius - 20)))
            surface.blit(text, text_rect)
        if self.is_design_role() and self.design_meta.get("role_num") == 98:
            level_text = label_font.render(f"Lv.{self.design_level}", True, BORDER_COLOR)
            level_y = round(self.pos.y - self.radius - 22)
            surface.blit(level_text, level_text.get_rect(center=(round(self.pos.x), level_y)))

    def draw_skill_fx(self, surface):
        center = (round(self.pos.x), round(self.pos.y))
        if self.is_qi_cultivator() and self.design_qi_chengxin_active:
            pulse = 0.5 + 0.5 * math.sin(pygame.time.get_ticks() * 0.006)
            pygame.draw.circle(
                surface, QI_CHENGXIN_COLOR, center,
                round(self.radius + 10 + pulse * 2), 2,
            )
            # 飞剑不再环绕：平时只保留澄心境灵光环，飞剑仅在攻击时飞出并飞回
            pygame.draw.circle(
                surface, (190, 246, 224), center,
                round(self.radius + 6), 1,
            )
        if self.is_shadow_dancer() and self.design_shadow_waltz_active:
            phase = pygame.time.get_ticks() / 1000.0
            pygame.draw.circle(
                surface, SHADOW_WALTZ_COLOR, center,
                round(SHADOW_ULT_RADIUS), 2,
            )
            pygame.draw.circle(
                surface, SHADOW_COLOR, center,
                round(self.radius + 9), 1,
            )
            center_v = pygame.Vector2(center)
            for index in range(6):
                angle = phase * 8.0 + index * math.tau / 6.0
                radial = pygame.Vector2(math.cos(angle), math.sin(angle))
                orbit = center_v + radial * (self.radius + 20 + (index % 3) * 10)
                tangent = pygame.Vector2(-radial.y, radial.x)
                tip = orbit + tangent * 11.0
                tail = orbit - tangent * 9.0
                pygame.draw.line(
                    surface, (218, 190, 255),
                    (round(tail.x), round(tail.y)),
                    (round(tip.x), round(tip.y)), 2,
                )
                pygame.draw.polygon(
                    surface, SHADOW_WALTZ_COLOR,
                    [
                        (round(tip.x), round(tip.y)),
                        (round((tip - tangent * 5.0 + radial * 2.5).x), round((tip - tangent * 5.0 + radial * 2.5).y)),
                        (round((tip - tangent * 5.0 - radial * 2.5).x), round((tip - tangent * 5.0 - radial * 2.5).y)),
                    ],
                )
        if self.is_design_role() and self.design_meta.get("role_num") == 98 and self.design_level_fx_timer > 0:
            pulse_radius = round((self.radius + 6) * self.design_level_fx_scale)
            pygame.draw.circle(surface, (242, 242, 248), center, pulse_radius, 2)
        if self.is_windstorm_fox() and self.windstorm_qi_stacks > 0:
            aura_radius = self.radius + 6 + self.windstorm_qi_stacks
            aura_width = 3 if self.windstorm_qi_stacks >= WINDSTORM_FOX_QI_MAX else 2
            pygame.draw.circle(surface, WINDSTORM_FOX_AURA_COLOR, center, round(aura_radius), aura_width)
        if self.is_phoenix() and self.design_phoenix_egg_timer > 0:
            egg_pulse = 0.5 + 0.5 * math.sin(self.design_phoenix_egg_timer * 6.0)
            pygame.draw.circle(surface, PHOENIX_EGG_COLOR, center, round(self.radius + 9 + egg_pulse * 4), 2)
            if self.design_phoenix_egg_shield > 0:
                pygame.draw.circle(surface, PHOENIX_EGG_SHIELD_COLOR, center, round(self.radius + 14), 2)
        if self.is_xuanwu():
            if self.design_shell_stacks > 0:
                shell_ring = round(self.radius + 7 + min(6, self.design_shell_stacks // 2))
                pygame.draw.circle(surface, XUANWU_SHELL_COLOR, center, shell_ring, 2)
            if self.design_xuan_bulwark_timer > 0:
                pygame.draw.circle(surface, XUANWU_BULWARK_COLOR, center, round(self.radius + 13), 2)
        # 莱瓦汀：暗金火焰脉动光环 + 头顶小火苗（封印之剑觉醒）
        if self.job_name == PRELATE_JOB_NAME and self.prelate_leavatin:
            pulse = 0.5 + 0.5 * math.sin(self.prelate_leavatin_pulse * 6.0)
            pygame.draw.circle(surface, (238, 204, 108), center, round(self.radius + 9 + pulse * 4), 2)
            pygame.draw.circle(surface, (180, 110, 40), center, round(self.radius + 14 + pulse * 2), 1)
            flame_y = center[1] - self.radius - 15
            for i in range(3):
                pygame.draw.circle(surface, (238, 200, 90), (center[0], round(flame_y + i * 3)), 5 - i)
                pygame.draw.circle(surface, (120, 60, 20), (center[0], round(flame_y + i * 3)), 5 - i, 1)
        # 144 苍穹术士：头顶星标（紫色小星，每层一颗）
        if self.design_star_marks > 0:
            star_y = center[1] - self.radius - 14
            for index in range(self.design_star_marks):
                star_x = center[0] - (STAR_MARK_MAX - 1) * 3 + index * 6
                points = []
                for step in range(8):
                    angle = -math.pi / 2 + step * math.pi / 4
                    radius_step = 4 if step % 2 == 0 else 1.6
                    points.append((star_x + math.cos(angle) * radius_step, star_y + math.sin(angle) * radius_step))
                pygame.draw.polygon(surface, STARFALL_HILITE_COLOR, points)
        # 145 断界剑豪：墨黑弧形刃痕 + 冷白边；5层亮银刀气场
        if getattr(self, "design_rift_marks", 0) > 0:
            marks = min(RIFTBLADE_MARK_MAX, int(self.design_rift_marks))
            mark_angle = float(getattr(self, "design_rift_mark_angle", 0.0))
            flash = float(getattr(self, "design_rift_mark_flash", 0.0))
            for index in range(marks):
                arc_radius = self.radius + 4 + index * 2
                arc_rect = pygame.Rect(
                    center[0] - arc_radius,
                    center[1] - arc_radius,
                    arc_radius * 2,
                    arc_radius * 2,
                )
                arc_start = mark_angle - 0.95 - index * 0.10
                arc_end = mark_angle + 0.95 + index * 0.10
                core_color = (
                    RIFTBLADE_WHITE_COLOR if marks >= RIFTBLADE_MARK_MAX
                    else (
                        max(8, 52 - index * 10),
                        max(10, 56 - index * 10),
                        max(18, 64 - index * 10),
                    )
                )
                pygame.draw.arc(surface, core_color, arc_rect, arc_start, arc_end, 3)
                edge_color = (
                    (255, 255, 255) if flash > 0 or marks >= RIFTBLADE_MARK_MAX
                    else RIFTBLADE_HILITE_COLOR
                )
                edge_rect = arc_rect.inflate(-2, -2)
                pygame.draw.arc(surface, edge_color, edge_rect, arc_start, arc_end, 1)
            if marks >= RIFTBLADE_MARK_MAX:
                pulse = 0.5 + 0.5 * math.sin(self.design_rift_mark_timer * 8.0)
                aura_radius = round(self.radius + 9 + pulse * 3)
                pygame.draw.circle(surface, RIFTBLADE_WHITE_COLOR, center, aura_radius, 2)
                pygame.draw.circle(surface, RIFTBLADE_HILITE_COLOR, center, aura_radius + 3, 1)
        # 146 誓盾守卫：鎏金誓约光盾/符文、满盾深金纹章、层数刻痕、8层骑士气场
        if self.job_name == OATHWARDEN_JOB_NAME:
            if self.true_shield > 0:
                shield_cap = max(1.0, self.max_hp * OATH_SHIELD_CAP_RATIO)
                shield_ratio = clamp(self.true_shield / shield_cap, 0.0, 1.5)
                full_shield = self.true_shield >= shield_cap - 1e-6
                shield_radius = round(self.radius + 8 + min(1.5, shield_ratio) * 5)
                shield_color = OATH_DARK_GOLD_COLOR if full_shield else OATH_COLOR
                pygame.draw.circle(surface, shield_color, center, shield_radius, 3)
                pygame.draw.circle(surface, OATH_HILITE_COLOR, center, shield_radius + 3, 1)
                # 盾面誓约符文刻线（随护盾值增强）
                rune_count = max(3, min(8, int(round(3 + shield_ratio * 5))))
                for rune_index in range(rune_count):
                    rune_angle = math.tau * rune_index / rune_count + self.design_oath_flash * 2.0
                    inner = pygame.Vector2(center) + pygame.Vector2(math.cos(rune_angle), math.sin(rune_angle)) * (shield_radius - 4)
                    outer = pygame.Vector2(center) + pygame.Vector2(math.cos(rune_angle), math.sin(rune_angle)) * (shield_radius + 1)
                    pygame.draw.line(surface, OATH_HILITE_COLOR, inner, outer, 2)
                if full_shield:
                    # 满盾：完整誓约纹章（十字+菱形核心）
                    pygame.draw.circle(surface, OATH_DARK_GOLD_COLOR, center, shield_radius + 7, 2)
                    pygame.draw.line(surface, OATH_DARK_GOLD_COLOR, (center[0] - shield_radius, center[1]), (center[0] + shield_radius, center[1]), 2)
                    pygame.draw.line(surface, OATH_DARK_GOLD_COLOR, (center[0], center[1] - shield_radius), (center[0], center[1] + shield_radius), 2)
                    pygame.draw.polygon(
                        surface, OATH_HILITE_COLOR,
                        [(center[0], center[1] - 8), (center[0] + 5, center[1]), (center[0], center[1] + 8), (center[0] - 5, center[1])],
                    )
            if self.design_oath_solo_timer > 0:
                # 单人自保：1.5倍光盾 + 多层环形防御光幕
                pulse = 0.5 + 0.5 * math.sin(self.design_oath_solo_timer * 9.0)
                for extra in (14, 20, 27):
                    pygame.draw.circle(
                        surface,
                        OATH_HILITE_COLOR if extra != 20 else OATH_COLOR,
                        center,
                        round(self.radius + extra + pulse * 2),
                        2,
                    )
            if self.design_oath_stacks > 0:
                pip_y = center[1] - self.radius - 14
                for index in range(OATH_STACK_MAX):
                    pip_x = center[0] - (OATH_STACK_MAX - 1) * 3 + index * 6
                    pip_color = OATH_HILITE_COLOR if index < self.design_oath_stacks else (92, 82, 62)
                    pygame.draw.circle(surface, pip_color, (pip_x, pip_y), 2)
                if self.design_oath_stacks >= OATH_STACK_MAX:
                    # 8层满层：金色光流环 + 背后骑士虚影
                    pulse = 0.5 + 0.5 * math.sin(self.design_oath_flash * 8.0 + 1.3)
                    pygame.draw.circle(surface, OATH_PHANTOM_COLOR, center, round(self.radius + 11 + pulse * 2), 2)
                    phantom_y = center[1] - self.radius - 28
                    pygame.draw.circle(surface, OATH_PHANTOM_COLOR, (center[0], phantom_y), 8, 2)
                    pygame.draw.polygon(
                        surface, OATH_PHANTOM_COLOR,
                        [(center[0] - 10, phantom_y + 22), (center[0], phantom_y + 8), (center[0] + 10, phantom_y + 22)],
                        2,
                    )
                    pygame.draw.line(surface, OATH_PHANTOM_COLOR, (center[0], phantom_y + 22), (center[0], phantom_y + 40), 2)
            if self.design_oath_flash > 0:
                pygame.draw.circle(surface, OATH_HILITE_COLOR, center, round(self.radius + 12 + self.design_oath_flash * 18), 2)
            if self.design_oath_transfer_flash > 0:
                pygame.draw.circle(surface, OATH_TRANSFER_COLOR, center, round(self.radius + 16 + self.design_oath_transfer_flash * 24), 3)
            if self.design_oath_slam_flash > 0:
                pygame.draw.circle(surface, OATH_COLOR, center, round(self.radius + 24 + (0.4 - self.design_oath_slam_flash) * 80), 2)
        # 嘲讽目标：头顶金色挑衅标记
        if (
            getattr(self, "design_taunt_timer", 0.0) > 0
            and getattr(self, "design_taunt_target_id", None) is not None
        ):
            taunt_y = center[1] - self.radius - 27
            pygame.draw.circle(surface, OATH_HILITE_COLOR, (center[0], taunt_y), 8, 2)
            pygame.draw.line(surface, OATH_TRANSFER_COLOR, (center[0], taunt_y - 4), (center[0], taunt_y + 1), 2)
            pygame.draw.circle(surface, OATH_TRANSFER_COLOR, (center[0], taunt_y + 4), 1)
        # 146 誓盾守卫：被保护的队友头顶金色小盾
        if self.design_oath_protect_timer > 0 and self.design_oath_guard_id is not None:
            badge_x = center[0]
            badge_y = center[1] - self.radius - 14
            pygame.draw.polygon(
                surface,
                OATH_HILITE_COLOR,
                [
                    (badge_x - 4, badge_y - 4),
                    (badge_x + 4, badge_y - 4),
                    (badge_x + 3, badge_y + 1),
                    (badge_x, badge_y + 5),
                    (badge_x - 3, badge_y + 1),
                ],
            )
        # 147 圣咏医师：领域光膜、合唱音环、余音音符与余音光球
        if self.design_hymn_ally_timer > 0:
            hymn_pulse = 0.5 + 0.5 * math.sin(self.design_hymn_ally_timer * 6.0)
            pygame.draw.circle(surface, HYMN_COLOR, center, round(self.radius + 9 + hymn_pulse * 3), 3)
            pygame.draw.circle(surface, HYMN_HILITE_COLOR, center, round(self.radius + 14 + hymn_pulse * 2), 1)
        if self.job_name == HYMN_JOB_NAME:
            choir_stacks = max(1, min(HYMN_CHORUS_MAX_ALLY, int(self.design_hymn_choir_stacks or 1)))
            for index in range(choir_stacks):
                ring_radius = round(self.radius + 4 + index * 4 + (0.4 if index % 2 else 0.0))
                ring_color = HYMN_HILITE_COLOR if index == choir_stacks - 1 else HYMN_COLOR
                pygame.draw.circle(surface, ring_color, center, ring_radius, 1)
            if choir_stacks >= HYMN_CHORUS_MAX_ALLY:
                pygame.draw.circle(surface, (255, 244, 206), center, round(self.radius + 21), 2)
        if self.design_hymn_echo_queue:
            echo_base_y = center[1] - self.radius - 20
            echo_count = min(4, len(self.design_hymn_echo_queue))
            for index, entry in enumerate(self.design_hymn_echo_queue[:echo_count]):
                echo_total = float(entry[2]) if len(entry) > 2 else HYMN_ECHO_DELAY
                echo_progress = 1.0 - max(0.0, float(entry[0])) / max(0.01, echo_total)
                note_x = center[0] - (echo_count - 1) * 5 + index * 10
                note_y = echo_base_y - (index % 2) * 6 + math.sin(echo_progress * math.pi) * 5
                note_color = HYMN_HILITE_COLOR if echo_progress < 0.8 else (208, 190, 140)
                pygame.draw.circle(surface, note_color, (round(note_x), round(note_y)), 3)
                pygame.draw.line(surface, note_color, (round(note_x) + 3, round(note_y)), (round(note_x) + 3, round(note_y) - 10), 2)
                pygame.draw.line(surface, note_color, (round(note_x) + 3, round(note_y) - 10), (round(note_x) + 8, round(note_y) - 7), 2)
        if self.design_hymn_pool > 0:
            pool_flash = float(getattr(self, "design_hymn_pool_flash", 0.0))
            pool_items = list(self.design_hymn_pool_by_type.items())[:3]
            if not pool_items:
                pool_items = [("true_hymn_requiem", float(self.design_hymn_pool))]
            for index, (pool_type, amount) in enumerate(pool_items):
                is_true_pool = str(pool_type).startswith("true_")
                orb_x = center[0] + (self.radius + 14) * (1 if index % 2 == 0 else -1)
                orb_y = center[1] - 12 + index * 9 + math.sin(self.design_hymn_pool_flash * 20 + index) * 2
                orb_color = (226, 86, 68) if is_true_pool else HYMN_POOL_COLOR
                orb_radius = max(3, min(8, 3 + int(math.log10(max(1.0, float(amount))))))
                pygame.draw.circle(surface, orb_color, (round(orb_x), round(orb_y)), orb_radius, 0)
                pygame.draw.circle(surface, HYMN_HILITE_COLOR, (round(orb_x), round(orb_y)), orb_radius + 2, 1)
            if pool_flash > 0:
                pygame.draw.circle(surface, (226, 86, 68), center, round(self.radius + 18 + pool_flash * 20), 2)
        # 149 共鸣咏者：金色共鸣护盾、同频范围环、共命汲取法阵与独处光点
        if self.design_resonance_shield_pool > 0:
            resonance_cap = max(1.0, self.max_hp * RESONANCE_OVERHEAL_SHIELD_CAP)
            resonance_ratio = clamp(
                self.design_resonance_shield_pool / resonance_cap, 0.0, 1.5
            )
            resonance_pulse = 0.5 + 0.5 * math.sin(
                self.design_resonance_shield_timer * 4.0
            )
            shield_radius = round(self.radius + 8 + resonance_ratio * 5 + resonance_pulse * 2)
            shield_color = (255, 206, 92) if self.design_resonance_shield_pool >= resonance_cap - 1e-6 else (232, 190, 108)
            pygame.draw.circle(surface, shield_color, center, shield_radius, 3)
            pygame.draw.circle(surface, (255, 238, 190), center, shield_radius + 3, 1)
            # 环形共鸣波纹
            for ripple_index in range(4):
                ripple_angle = math.tau * ripple_index / 4.0 + self.design_resonance_heal_flash * 3.0
                ripple_point = (
                    round(center[0] + math.cos(ripple_angle) * (shield_radius - 2)),
                    round(center[1] + math.sin(ripple_angle) * (shield_radius - 2)),
                )
                pygame.draw.circle(surface, (255, 242, 200), ripple_point, 2)
            if resonance_ratio >= 1.0:
                pygame.draw.circle(surface, (255, 214, 110), center, shield_radius + 7, 2)
        if self.job_name == RESONANCE_JOB_NAME:
            has_resonance_shield = self.design_resonance_shield_pool > 0
            ally_radius = int(
                RESONANCE_ALLY_RADIUS
                + (RESONANCE_SHIELD_RADIUS_BONUS if has_resonance_shield else 0.0)
            )
            enemy_radius = int(
                RESONANCE_ENEMY_RADIUS
                + (RESONANCE_SHIELD_RADIUS_BONUS if has_resonance_shield else 0.0)
            )
            pygame.draw.circle(surface, (206, 240, 214), center, ally_radius, 1)
            pygame.draw.circle(surface, (206, 232, 222), center, enemy_radius, 1)
            if self.design_resonance_heal_flash > 0:
                pygame.draw.circle(surface, (255, 244, 208), center, round(self.radius + 14 + self.design_resonance_heal_flash * 18), 2)
            if self.design_resonance_lonely_flash > 0:
                lonely_y = center[1] - self.radius - 20
                pygame.draw.circle(surface, (255, 238, 170), (center[0], round(lonely_y)), 4)
                pygame.draw.circle(surface, (255, 250, 220), (center[0], round(lonely_y)), 7, 1)
            if self.design_resonance_drain_timer > 0:
                drain_pulse = self.design_resonance_drain_timer / 0.85
                array_radius = RESONANCE_DRAIN_RADIUS
                pygame.draw.circle(surface, (214, 168, 86), center, round(array_radius), 3)
                pygame.draw.circle(surface, (156, 108, 196), center, round(array_radius - 5), 2)
                pygame.draw.circle(surface, (255, 230, 166), center, round(array_radius + 5 + (1.0 - drain_pulse) * 10), 1)
                for rune_index in range(8):
                    rune_angle = math.tau * rune_index / 8.0 + self.design_resonance_drain_timer * 2.0
                    rune_point = (
                        round(center[0] + math.cos(rune_angle) * (array_radius - 2)),
                        round(center[1] + math.sin(rune_angle) * (array_radius - 2)),
                    )
                    pygame.draw.circle(surface, (255, 240, 196), rune_point, 3)
                    pygame.draw.circle(surface, (154, 104, 196), rune_point, 5, 1)
                # 敌方赤红、友方淡金的汇聚光粒
                for particle_index in range(6):
                    particle_angle = math.tau * particle_index / 6.0 + drain_pulse * 3.0
                    particle_distance = array_radius * (0.35 + 0.55 * drain_pulse)
                    particle_x = center[0] + math.cos(particle_angle) * particle_distance
                    particle_y = center[1] + math.sin(particle_angle) * particle_distance
                    particle_color = (226, 96, 82) if particle_index % 2 == 0 else (255, 230, 160)
                    pygame.draw.circle(surface, particle_color, (round(particle_x), round(particle_y)), 2)
        # 148 双相刺影：双相共振双色弧 / 切换残影 / 头顶刃痕
        if self.job_name == TWINSHADE_JOB_NAME:
            twin_phase = (pygame.time.get_ticks() / 1000.0) * 3.0
            shadow_visible = self.design_twin_pose == "shadow" or self.design_twin_resonance_timer > 0
            blade_visible = self.design_twin_pose == "blade" or self.design_twin_resonance_timer > 0
            # 影相：深紫偏黑暗影雾气 + 狭长残影
            if shadow_visible:
                mist_radius = round(self.radius + 8 + math.sin(twin_phase) * 2)
                pygame.draw.circle(surface, (62, 46, 98), center, mist_radius, 2)
                pygame.draw.circle(surface, (38, 28, 64), center, mist_radius + 4, 1)
                if self.recent_move_dir.length_squared() > 0:
                    ghost_center = (
                        round(center[0] - self.recent_move_dir.x * (self.radius + 7)),
                        round(center[1] - self.recent_move_dir.y * (self.radius + 7)),
                    )
                    pygame.draw.circle(surface, (86, 68, 128), ghost_center, round(self.radius * 0.82), 1)
            # 刃相：银白冷冽刃芒 + 金属光粒
            if blade_visible:
                glint_radius = round(self.radius + 11 + math.sin(twin_phase + 1.2) * 2)
                pygame.draw.circle(surface, TWINSHADE_BLADE_COLOR, center, glint_radius, 2)
                for glint_index in range(4):
                    glint_angle = twin_phase * 0.8 + glint_index * math.pi / 2.0
                    glint_start = pygame.Vector2(center) + pygame.Vector2(math.cos(glint_angle), math.sin(glint_angle)) * (self.radius + 5)
                    glint_end = pygame.Vector2(center) + pygame.Vector2(math.cos(glint_angle), math.sin(glint_angle)) * (self.radius + 16)
                    pygame.draw.line(surface, (244, 248, 255), glint_start, glint_end, 1)
            if self.design_twin_resonance_timer > 0:
                twin_pulse = 0.5 + 0.5 * math.sin(self.design_twin_resonance_timer * 9.0)
                outer_rect = pygame.Rect(
                    center[0] - self.radius - 10,
                    center[1] - self.radius - 10,
                    (self.radius + 10) * 2,
                    (self.radius + 10) * 2,
                )
                inner_rect = pygame.Rect(
                    center[0] - self.radius - 6,
                    center[1] - self.radius - 6,
                    (self.radius + 6) * 2,
                    (self.radius + 6) * 2,
                )
                pygame.draw.arc(surface, TWINSHADE_SHADOW_COLOR, outer_rect, 0.3, 3.0, 2)
                pygame.draw.arc(surface, TWINSHADE_BLADE_COLOR, inner_rect, 3.4, 6.0, 2 + int(twin_pulse))
                # 双生刺影：左右各一重紫/银虚影
                phantom_offset = round(16 + twin_pulse * 5)
                pygame.draw.circle(surface, TWINSHADE_SHADOW_COLOR, (center[0] - phantom_offset, center[1]), round(self.radius * 0.9), 1)
                pygame.draw.circle(surface, TWINSHADE_BLADE_COLOR, (center[0] + phantom_offset, center[1]), round(self.radius * 0.9), 1)
                pygame.draw.circle(surface, (214, 198, 240), center, round(self.radius + 14), 1)
            if self.design_twin_afterimage_timer > 0:
                twin_offset = round(8 + self.design_twin_afterimage_timer * 26)
                pygame.draw.circle(surface, TWINSHADE_SHADOW_COLOR, (center[0] - twin_offset, center[1]), self.radius, 1)
                pygame.draw.circle(surface, TWINSHADE_BLADE_COLOR, (center[0] + twin_offset, center[1]), self.radius, 1)
        # 165 涌泉祭司：甘泉水幕与泉眼
        if float(getattr(self, "design_spring_guard_timer", 0.0)) > 0:
            guard_pulse = 0.5 + 0.5 * math.sin(self.design_spring_guard_timer * 16.0)
            pygame.draw.circle(
                surface, (128, 218, 198),
                center, round(self.radius + 9 + guard_pulse * 2), 2,
            )
            pygame.draw.circle(
                surface, (190, 244, 232),
                center, round(self.radius + 14), 1,
            )
            for ripple_index in range(3):
                ripple_angle = math.pi * (ripple_index + 1) / 3 + self.design_spring_guard_timer
                ripple_pos = (
                    round(self.pos.x + math.cos(ripple_angle) * (self.radius + 18)),
                    round(self.pos.y + math.sin(ripple_angle) * (self.radius + 18)),
                )
                pygame.draw.circle(surface, (166, 234, 220), ripple_pos, 2)
        if self.job_name == SPRING_ACOLYTE_JOB_NAME:
            spring_pulse = 0.5 + 0.5 * math.sin(self.get_current_basic_damage() * 0.2)
            pygame.draw.circle(
                surface, (120, 226, 204),
                center, round(self.radius + 16 + spring_pulse * 2), 1,
            )
            for spring_index in range(3):
                spring_angle = math.tau * spring_index / 3 + self.design_spring_guard_timer
                spring_pos = (
                    round(self.pos.x + math.cos(spring_angle) * (self.radius + 12)),
                    round(self.pos.y - self.radius - 10 + math.sin(spring_angle) * 4),
                )
                pygame.draw.circle(surface, (186, 244, 228), spring_pos, 2)
        # 166 萦念祭司：虚念光带 / 守心强化 / 念力光环
        yearn_virtual_vis = float(getattr(self, "design_yearn_virtual", 0.0))
        if yearn_virtual_vis > 0:
            yearn_cap_vis = max(1.0, float(getattr(self, "design_yearn_virtual_cap", 0.0)) or float(self.max_hp) * 2.0)
            yearn_ratio_vis = clamp(yearn_virtual_vis / yearn_cap_vis, 0.0, 1.0)
            band_width = int(round(28 + 20 * yearn_ratio_vis))
            band_x = center[0] - band_width // 2
            band_y = center[1] - round(self.radius) - 24
            pygame.draw.rect(
                surface, (58, 58, 64),
                (band_x - 1, band_y - 1, band_width + 2, 6), border_radius=2,
            )
            band_color = (255, 226, 150) if getattr(self, "design_yearn_guard_timer", 0.0) > 0 else (246, 238, 214)
            pygame.draw.rect(
                surface, band_color,
                (band_x, band_y, max(1, int(band_width * yearn_ratio_vis)), 4),
                border_radius=2,
            )
            if getattr(self, "design_yearn_guard_timer", 0.0) > 0:
                pygame.draw.rect(
                    surface, (214, 176, 96),
                    (band_x - 2, band_y - 2, band_width + 4, 8), 1, border_radius=3,
                )
        if getattr(self, "design_yearn_guard_timer", 0.0) > 0:
            pygame.draw.circle(
                surface, (222, 190, 120),
                center, round(self.radius + 12), 2,
            )
            pygame.draw.circle(
                surface, (250, 240, 208),
                center, round(self.radius + 16), 1,
            )
        if self.is_yearning_priest():
            for halo_index in range(2):
                halo_angle = math.tau * halo_index / 2 + self.design_yearn_flash * 4.0
                halo_pos = (
                    round(self.pos.x + math.cos(halo_angle) * (self.radius + 18)),
                    round(self.pos.y + math.sin(halo_angle) * (self.radius + 18)),
                )
                pygame.draw.circle(surface, YEARN_COLOR, halo_pos, 3)
                pygame.draw.circle(surface, (210, 184, 132), halo_pos, 1)
            if self.design_yearn_flash > 0:
                pygame.draw.circle(
                    surface, (255, 248, 220),
                    center, round(self.radius + 20), 2,
                )
        # 163 三相咒士：目标三态异常可视化
        triad_poison_vis = int(getattr(self, "design_triad_poison_stacks", 0))
        triad_burn_vis = int(getattr(self, "design_triad_burn_stacks", 0))
        triad_cold_vis = int(getattr(self, "design_cold_stacks", 0))
        if triad_poison_vis > 0:
            fog_ring = self.radius + 5 + min(6, triad_poison_vis) * 1.5
            for fog_index in range(min(5, triad_poison_vis)):
                fog_angle = math.tau * fog_index / max(1, min(5, triad_poison_vis)) + self.design_triad_poison_timer * 0.8
                fog_pos = (
                    round(self.pos.x + math.cos(fog_angle) * fog_ring),
                    round(self.pos.y + math.sin(fog_angle) * fog_ring - 2),
                )
                pygame.draw.circle(surface, (92, 168, 82), fog_pos, 2)
            pygame.draw.circle(surface, (118, 202, 96), center, round(fog_ring), 1)
        if triad_burn_vis > 0:
            flame_count = min(6, triad_burn_vis)
            for flame_index in range(flame_count):
                flame_angle = math.pi * (0.15 + 0.7 * flame_index / max(1, flame_count - 1))
                flame_base = (
                    round(self.pos.x + math.cos(flame_angle) * (self.radius * 0.65)),
                    round(self.pos.y + self.radius * 0.45),
                )
                flame_tip = (
                    flame_base[0],
                    flame_base[1] - 8 - min(6, triad_burn_vis) * 0.6,
                )
                pygame.draw.line(surface, (240, 112, 66), flame_base, flame_tip, 2)
                pygame.draw.line(surface, (255, 196, 104), flame_base, (flame_tip[0], flame_tip[1] + 3), 1)
            pygame.draw.circle(surface, (236, 120, 72), center, round(self.radius + 4), 1)
        if triad_cold_vis > 0:
            for ice_index in range(min(5, triad_cold_vis)):
                ice_angle = math.tau * ice_index / max(1, min(5, triad_cold_vis)) + math.pi * 0.25
                ice_pos = (
                    round(self.pos.x + math.cos(ice_angle) * (self.radius + 4)),
                    round(self.pos.y + math.sin(ice_angle) * (self.radius + 4)),
                )
                pygame.draw.line(surface, (144, 208, 244), (ice_pos[0] - 2, ice_pos[1] - 2), (ice_pos[0] + 2, ice_pos[1] + 2), 1)
                pygame.draw.line(surface, (196, 232, 252), (ice_pos[0] + 2, ice_pos[1] - 2), (ice_pos[0] - 2, ice_pos[1] + 2), 1)
            pygame.draw.circle(surface, (130, 198, 238), center, round(self.radius + 6), 1)
        # 163 三相咒士：三色免疫屏障/轮转球
        if self.is_triad_hexer():
            for orb_index, orb_color in enumerate((TRIAD_POISON_COLOR, TRIAD_BURN_COLOR, TRIAD_COLD_COLOR)):
                orb_angle = math.tau * orb_index / 3 + self.get_current_basic_damage() * 0.04
                orb_pos = (
                    round(self.pos.x + math.cos(orb_angle) * (self.radius + 17)),
                    round(self.pos.y + math.sin(orb_angle) * (self.radius + 17)),
                )
                pygame.draw.circle(surface, orb_color, orb_pos, 3)
                pygame.draw.circle(surface, (218, 240, 232), orb_pos, 1)
            pygame.draw.circle(surface, (150, 210, 190), center, round(self.radius + 10), 1)
        # 162 协同射手：双管/弹匣/协同冷却/流弹枪口
        if self.is_cover_gunner():
            if self.design_cover_flash > 0:
                flash_alpha = clamp(self.design_cover_flash / 0.25, 0.0, 1.0)
                for barrel_index in range(2):
                    muzzle = (
                        round(self.pos.x + self.radius + 4),
                        round(self.pos.y - 6 + barrel_index * 10),
                    )
                    muzzle_end = (
                        round(muzzle[0] + 8 + flash_alpha * 8),
                        round(muzzle[1] - 3 + barrel_index * 6),
                    )
                    pygame.draw.line(surface, COVER_STREAM_COLOR, muzzle, muzzle_end, 2)
            for bullet_index in range(COVER_MAGAZINE):
                pip_col = bullet_index % 10
                pip_row = bullet_index // 10
                pip_x = center[0] - 24 + pip_col * 5
                pip_y = center[1] + self.radius + 12 + pip_row * 4
                if bullet_index < int(self.design_cover_mag):
                    pygame.draw.circle(surface, COVER_COLOR, (pip_x, pip_y), 2)
                else:
                    pygame.draw.circle(surface, (62, 74, 92), (pip_x, pip_y), 2)
            if self.design_cover_reload > 0:
                reload_ratio = clamp(1.0 - self.design_cover_reload / max(0.01, COVER_RELOAD_TIME), 0.0, 1.0)
                bar_width = 48
                bar_x = center[0] - bar_width // 2
                bar_y = center[1] + self.radius + 23
                pygame.draw.rect(surface, (38, 48, 64), (bar_x - 1, bar_y - 1, bar_width + 2, 6), border_radius=2)
                pygame.draw.rect(surface, (102, 126, 154), (bar_x, bar_y, bar_width, 4), border_radius=2)
                pygame.draw.rect(surface, (168, 208, 238), (bar_x, bar_y, max(1, int(bar_width * reload_ratio)), 4), border_radius=2)
            if self.design_cover_cd > 0:
                cd_ratio = clamp(1.0 - self.design_cover_cd / max(0.01, COVER_CHASE_COOLDOWN), 0.0, 1.0)
                pygame.draw.arc(
                    surface, (132, 188, 232),
                    pygame.Rect(center[0] - round(self.radius + 8), center[1] - round(self.radius + 8), round((self.radius + 8) * 2), round((self.radius + 8) * 2)),
                    -math.pi * 0.5, -math.pi * 0.5 + math.tau * cd_ratio, 2,
                )
        # 161 傀儡祭司：牵丝灵魂屏障与尸偶魂焰
        if self.is_necropuppeteer():
            live_state = runtime._LIVE_GAME_STATE
            puppet_units = []
            if live_state is not None:
                puppet_units = [
                    unit for unit in live_state.get("design_summons", [])
                    if getattr(unit, "summon_type", "") == "puppet"
                    and getattr(unit, "alive", False)
                    and getattr(unit, "owner_id", None) == self.owner_id
                ]
            reduction = self.puppet_reduction(live_state)
            if reduction > 0:
                barrier_pulse = 0.5 + 0.5 * math.sin(self.get_current_basic_damage() + reduction * 40)
                pygame.draw.circle(
                    surface, (154, 128, 184),
                    center, round(self.radius + 10 + reduction * 18 + barrier_pulse * 2), 2,
                )
                pygame.draw.circle(
                    surface, (196, 178, 214),
                    center, round(self.radius + 15 + reduction * 24), 1,
                )
            for puppet_index, puppet_unit in enumerate(puppet_units):
                thread_color = (104, 82, 136) if puppet_index % 2 == 0 else (142, 112, 166)
                pygame.draw.line(
                    surface, thread_color, center,
                    (round(puppet_unit.pos.x), round(puppet_unit.pos.y)), 1,
                )
                soul_center = (
                    round(puppet_unit.pos.x),
                    round(puppet_unit.pos.y - getattr(puppet_unit, "radius", 10) - 5),
                )
                pygame.draw.circle(surface, (62, 38, 88), soul_center, 5)
                pygame.draw.circle(surface, (186, 140, 230), soul_center, 3)
                stack_count = int(getattr(puppet_unit, "puppet_boost_stacks", 0))
                for stack_index in range(min(5, stack_count)):
                    pip = (soul_center[0] - 8 + stack_index * 4, soul_center[1] - 9)
                    pygame.draw.circle(surface, (224, 188, 250), pip, 1)
                if stack_count > 0:
                    for wisp_index in range(2):
                        wisp_angle = math.tau * wisp_index / 2 + stack_count * 0.5
                        wisp = (
                            round(puppet_unit.pos.x + math.cos(wisp_angle) * 14),
                            round(puppet_unit.pos.y + math.sin(wisp_angle) * 14),
                        )
                        pygame.draw.circle(surface, (156, 112, 204), wisp, 2)
        # 160 地脉守望：岩壳（护盾越厚壳越亮）+ 引动符文
        if self.is_leywarden() and self.true_shield > 0:
            ratio = clamp(self.true_shield / max(1.0, self.ley_shield_cap()), 0.0, 1.0)
            shell = pygame.Surface((int(self.radius * 3), int(self.radius * 3)), pygame.SRCALPHA)
            pygame.draw.circle(
                shell,
                (*LEY_COLOR, int(60 + 120 * ratio)),
                (int(self.radius * 1.5), int(self.radius * 1.5)),
                round(self.radius + 5),
                max(1, int(2 + 3 * ratio)),
            )
            surface.blit(shell, shell.get_rect(center=center))
            # 岩甲：护盾越厚，体表岩质碎块/地脉纹越密
            rock_count = max(3, int(round(3 + ratio * 7)))
            for rock_index in range(rock_count):
                rock_angle = math.tau * rock_index / rock_count + self.design_ley_quake_timer * 0.25
                rock_radius = self.radius + 7 + (rock_index % 2) * 3
                rock_pos = (
                    round(self.pos.x + math.cos(rock_angle) * rock_radius),
                    round(self.pos.y + math.sin(rock_angle) * rock_radius),
                )
                pygame.draw.circle(surface, LEY_COLOR_DEEP, rock_pos, 2)
            if ratio >= 0.66:
                vein_color = (102, 72, 42) if ratio >= 0.95 else (138, 98, 58)
                for vein_index in range(3):
                    vein_angle = math.tau * vein_index / 3 + self.design_ley_empower * 0.4
                    vein_start = (
                        round(self.pos.x + math.cos(vein_angle) * self.radius * 0.35),
                        round(self.pos.y + math.sin(vein_angle) * self.radius * 0.35),
                    )
                    vein_end = (
                        round(self.pos.x + math.cos(vein_angle) * (self.radius + 4)),
                        round(self.pos.y + math.sin(vein_angle) * (self.radius + 4)),
                    )
                    pygame.draw.line(surface, vein_color, vein_start, vein_end, 2)
        if self.is_leywarden() and self.design_ley_flash > 0:
            flash_ratio = clamp(self.design_ley_flash / 0.3, 0.0, 1.0)
            pygame.draw.circle(
                surface, (198, 156, 104),
                center, round(LEY_QUAKE_RADIUS * (1.0 - 0.15 * (1.0 - flash_ratio))), 2,
            )
            for spike_index in range(10):
                spike_angle = math.tau * spike_index / 10
                spike_base = (
                    round(self.pos.x + math.cos(spike_angle) * 26),
                    round(self.pos.y + math.sin(spike_angle) * 26),
                )
                spike_tip = (
                    round(self.pos.x + math.cos(spike_angle) * (34 + 8 * flash_ratio)),
                    round(self.pos.y + math.sin(spike_angle) * (34 + 8 * flash_ratio)),
                )
                pygame.draw.line(surface, LEY_COLOR_DEEP, spike_base, spike_tip, 2)
        if self.is_leywarden() and self.design_ley_empower > 0:
            pygame.draw.circle(surface, LEY_COLOR_DEEP, center, round(self.radius + 12), 2)
            for rune_index in range(4):
                rune_angle = math.tau * rune_index / 4 + self.design_ley_empower * 1.6
                rune_pos = (
                    round(self.pos.x + math.cos(rune_angle) * (self.radius + 15)),
                    round(self.pos.y + math.sin(rune_angle) * (self.radius + 15)),
                )
                pygame.draw.circle(surface, (224, 176, 96), rune_pos, 2)
        # 159 针刺游骑：目标针孔标记
        needle_layers = int(getattr(self, "design_needle_pinhole", 0))
        if needle_layers > 0:
            for hole_index in range(needle_layers):
                hole_angle = math.tau * hole_index / max(1, needle_layers) - math.pi * 0.5
                hole_pos = (
                    round(self.pos.x + math.cos(hole_angle) * (self.radius * 0.55)),
                    round(self.pos.y + math.sin(hole_angle) * (self.radius * 0.55)),
                )
                pygame.draw.circle(surface, (122, 28, 38), hole_pos, 3)
                pygame.draw.circle(surface, (206, 72, 74), hole_pos, 1)
            pygame.draw.circle(
                surface, (176, 52, 62),
                center, round(self.radius + 4 + needle_layers), 1,
            )
            if needle_layers >= NEEDLE_PINHOLE_MAX:
                halo_radius = self.radius + 9 + 2 * math.sin(self.design_needle_pinhole_timer * 6.0)
                pygame.draw.circle(surface, (232, 120, 104), center, round(halo_radius), 2)
        # 159 针刺游骑：闪身残影/无敌力场/炸弹计数
        if self.is_needle_runner():
            if self.design_needle_flash > 0:
                trail_alpha = clamp(self.design_needle_flash / 0.25, 0.0, 1.0)
                for trail_index in range(3):
                    trail_offset = (self.radius + 6) * (trail_index + 1) * 0.7
                    trail_center = (
                        round(self.pos.x - trail_offset),
                        round(self.pos.y + trail_index * 2),
                    )
                    pygame.draw.circle(
                        surface, (176, 224, 234),
                        trail_center, max(2, round(self.radius * (0.55 - trail_index * 0.12))), 1,
                    )
                pygame.draw.line(
                    surface, (206, 240, 244),
                    (center[0] - self.radius - 8, center[1]),
                    (int(self.pos.x - self.radius - 22 - trail_alpha * 14), center[1] + 3), 2,
                )
            if self.design_needle_invuln > 0:
                invuln_pulse = 0.5 + 0.5 * math.sin(self.design_needle_invuln * 36.0)
                pygame.draw.circle(
                    surface, (150, 216, 244),
                    center, round(self.radius + 8 + invuln_pulse * 2), 2,
                )
            for bomb in self.design_needle_bombs:
                bomb_target = bomb.get("target")
                if bomb_target is None:
                    continue
                if getattr(bomb_target, "alive", False):
                    bomb_pos = pygame.Vector2(bomb_target.pos)
                elif bomb.get("anchor_pos") is not None:
                    bomb_pos = pygame.Vector2(bomb["anchor_pos"])
                else:
                    bomb_pos = pygame.Vector2(bomb_target.pos)
                bomb_center = (round(bomb_pos.x), round(bomb_pos.y - self.radius - 8))
                pygame.draw.line(
                    surface, (92, 124, 176),
                    center, bomb_center, 1,
                )
                pygame.draw.circle(surface, (34, 52, 88), bomb_center, 6)
                pygame.draw.circle(surface, (110, 156, 216), bomb_center, 6, 1)
                recorded = float(bomb.get("recorded", 0.0))
                lit_pips = min(4, int(recorded / 40.0))
                for pip_index in range(4):
                    pip_center = (bomb_center[0] - 6 + pip_index * 4, bomb_center[1] - 11)
                    pygame.draw.circle(
                        surface,
                        (236, 86, 72) if pip_index < lit_pips else (72, 82, 106),
                        pip_center, 1,
                    )
                timer_ratio = clamp(float(bomb.get("timer", 0.0)) / max(0.01, NEEDLE_BOMB_DELAY), 0.0, 1.0)
                pygame.draw.arc(
                    surface, (206, 120, 96),
                    pygame.Rect(bomb_center[0] - 9, bomb_center[1] - 9, 18, 18),
                    0.0, math.tau * timer_ratio, 2,
                )
        # 158 破片枪手：目标碎甲裂纹
        scatter_amp = float(getattr(self, "design_scatter_break_amp", 0.0))
        scatter_break_timer = float(getattr(self, "design_scatter_break_timer", 0.0))
        if scatter_amp > 0 and scatter_break_timer > 0:
            crack_count = max(2, min(6, int(round(scatter_amp / 0.02)) + 1))
            crack_color = (255, 176, 72) if scatter_amp >= SCATTER_BREAK_LIFT_CAP - 1e-6 else (196, 112, 48)
            for crack_index in range(crack_count):
                angle = -0.9 + crack_index * (1.8 / max(1, crack_count - 1))
                inner = (
                    round(self.pos.x + math.cos(angle) * self.radius * 0.25),
                    round(self.pos.y + math.sin(angle) * self.radius * 0.25),
                )
                outer = (
                    round(self.pos.x + math.cos(angle) * (self.radius + 5)),
                    round(self.pos.y + math.sin(angle) * (self.radius + 5)),
                )
                pygame.draw.line(surface, crack_color, inner, outer, 2)
                mid = (
                    round((inner[0] + outer[0]) / 2 + 3),
                    round((inner[1] + outer[1]) / 2 - 3),
                )
                pygame.draw.line(surface, (255, 224, 160), mid, outer, 1)
            pygame.draw.circle(
                surface, crack_color,
                center, round(self.radius + 4 + scatter_amp * 30), 1,
            )
        # 158 破片枪手：弹匣/装填/倾泻/枪口火光
        if self.is_scattergunner():
            if self.design_scatter_blast_left > 0:
                heat_pulse = 0.5 + 0.5 * math.sin(self.design_scatter_blast_timer * 18.0)
                pygame.draw.circle(
                    surface, (214, 94, 36),
                    center, round(self.radius + 10 + heat_pulse * 4), 3,
                )
            if self.design_scatter_flash > 0:
                flash_alpha = clamp(self.design_scatter_flash / 0.18, 0.0, 1.0)
                muzzle = (
                    round(self.pos.x + self.radius + 4),
                    round(self.pos.y - 3),
                )
                for flash_index in range(3):
                    flash_end = (
                        round(self.pos.x + self.radius + 16 + flash_index * 8 + flash_alpha * 8),
                        round(self.pos.y - 9 + flash_index * 8),
                    )
                    pygame.draw.line(surface, (255, 196, 84), muzzle, flash_end, 2)
            # 8发弹匣指示点
            for shell_index in range(SCATTER_SHELLS):
                pip_x = center[0] - 21 + shell_index * 6
                pip_y = center[1] + self.radius + 13
                if shell_index < int(self.design_scatter_shells):
                    pygame.draw.circle(surface, (206, 160, 88), (pip_x, pip_y), 2)
                else:
                    pygame.draw.circle(surface, (74, 80, 92), (pip_x, pip_y), 2)
            if self.design_scatter_reload > 0 and self.design_scatter_reload_total > 0:
                reload_ratio = clamp(1.0 - self.design_scatter_reload / self.design_scatter_reload_total, 0.0, 1.0)
                bar_width = 50
                bar_x = center[0] - bar_width // 2
                bar_y = center[1] + self.radius + 20
                pygame.draw.rect(surface, (42, 46, 56), (bar_x - 1, bar_y - 1, bar_width + 2, 6), border_radius=2)
                pygame.draw.rect(surface, (112, 124, 146), (bar_x, bar_y, bar_width, 4), border_radius=2)
                pygame.draw.rect(
                    surface,
                    (236, 196, 92) if self.design_scatter_fast_used else (150, 178, 210),
                    (bar_x, bar_y, max(1, int(bar_width * reload_ratio)), 4),
                    border_radius=2,
                )
            if self.design_scatter_fast_pending or self.design_scatter_fast_used:
                pygame.draw.circle(
                    surface, (238, 214, 126),
                    center, self.radius + 8, 1,
                )
        # 157 弹药中继师：弹幕支援战术弹药架 / 护盾 / 雷达波
        if self.is_ammo_relay() and self.design_ammo_state:
            radar_ratio = clamp(self.design_ammo_timer / max(0.01, AMMO_DURATION), 0.0, 1.0)
            radar_pulse = 0.5 + 0.5 * math.sin(self.design_ammo_timer * 6.0)
            pygame.draw.circle(
                surface, (150, 202, 236),
                center, round(self.radius + 10 + radar_pulse * 2), 2,
            )
            pygame.draw.circle(
                surface, (206, 232, 250),
                center, round(self.radius + 16 + (1.0 - radar_ratio) * 12), 1,
            )
            # 战术弹药架：剩余支援弹为亮橙色，已消耗为暗色
            rack_radius = self.radius + 24
            for ammo_index in range(AMMO_BULLETS):
                ammo_angle = math.radians(-150 + ammo_index * 30.0)
                ammo_pos = (
                    round(self.pos.x + math.cos(ammo_angle) * rack_radius),
                    round(self.pos.y + math.sin(ammo_angle) * (rack_radius * 0.45)),
                )
                if ammo_index < int(self.design_ammo_bullets):
                    ammo_color = AMMO_COLOR
                    pygame.draw.circle(surface, (255, 226, 154), ammo_pos, 4)
                    pygame.draw.circle(surface, AMMO_COLOR, ammo_pos, 6, 1)
                else:
                    pygame.draw.circle(surface, (92, 86, 74), ammo_pos, 3)
            # 自动射击倒计时提示：接近3秒由橙转黄
            idle_ratio = clamp(self.design_ammo_idle / max(0.01, AMMO_IDLE_TRIGGER), 0.0, 1.0)
            idle_color = (244, 214, 96) if idle_ratio >= 0.75 else (190, 150, 80)
            bar_width = 34
            bar_x = center[0] - bar_width // 2
            bar_y = center[1] + self.radius + 12
            pygame.draw.rect(surface, (42, 48, 58), (bar_x - 1, bar_y - 1, bar_width + 2, 6), border_radius=2)
            pygame.draw.rect(surface, (120, 130, 146), (bar_x, bar_y, bar_width, 4), border_radius=2)
            pygame.draw.rect(surface, idle_color, (bar_x, bar_y, max(1, int(bar_width * idle_ratio)), 4), border_radius=2)
        # 156 破军剑客：破标记斜向剑痕与灰白剑气
        break_layers = int(getattr(self, "design_break_mark", 0))
        if break_layers > 0:
            for break_index in range(min(BREAK_MARK_MAX, break_layers)):
                offset = (break_index - (min(BREAK_MARK_MAX, break_layers) - 1) / 2.0) * 5.0
                start = (
                    round(self.pos.x - self.radius * 0.9 + offset),
                    round(self.pos.y - self.radius * 0.8 + offset * 0.3),
                )
                end = (
                    round(self.pos.x + self.radius * 0.9 + offset),
                    round(self.pos.y + self.radius * 0.8 + offset * 0.3),
                )
                pygame.draw.line(surface, (122, 38, 38), start, end, 2)
                pygame.draw.line(surface, (216, 214, 204), start, end, 1)
            pygame.draw.circle(
                surface, (176, 74, 54),
                center, round(self.radius + 6 + break_layers), 2,
            )
            for glint_index in range(break_layers):
                glint_angle = math.tau * glint_index / max(1, break_layers) + self.design_break_mark_timer * 0.5
                glint_pos = (
                    round(self.pos.x + math.cos(glint_angle) * (self.radius + 9)),
                    round(self.pos.y + math.sin(glint_angle) * (self.radius + 9)),
                )
                pygame.draw.circle(surface, (244, 228, 214), glint_pos, 2)
        if self.is_breakpoint_duelist() and self.design_break_flash > 0:
            flash_ratio = min(1.0, self.design_break_flash / 0.25)
            pygame.draw.circle(
                surface, (206, 62, 52),
                center, round(self.radius + 8 + flash_ratio * 8), 2,
            )
            sword_tip = (
                round(self.pos.x + self.radius + 18 + flash_ratio * 14),
                round(self.pos.y - 6),
            )
            pygame.draw.line(
                surface, (196, 48, 42),
                (center[0] + self.radius, center[1] - 4), sword_tip, 3,
            )
        # 153 圣拳战医：战伤条（脚下金色细条）+ 姿态光环
        if self.is_battle_medic():
            if self.design_medic_stance:
                pulse = 0.5 + 0.5 * math.sin(self.design_medic_flash * 20.0 + self.pos.x * 0.05)
                pygame.draw.circle(surface, (*MEDIC_COLOR_DEEP, int(120 + 90 * pulse)), center, round(self.radius + 8), 2)
                pygame.draw.circle(surface, (232, 96, 58), center, round(self.radius + 13 + pulse * 3), 1)
                for flame_index in range(5):
                    flame_angle = math.tau * flame_index / 5.0 + self.design_medic_stance_tick * 2.0
                    flame_pos = (
                        round(self.pos.x + math.cos(flame_angle) * (self.radius + 16)),
                        round(self.pos.y - 8 + math.sin(flame_angle) * (self.radius + 6)),
                    )
                    pygame.draw.circle(surface, (242, 158, 82), flame_pos, 3)
            if self.design_medic_flash > 0:
                flash_ratio = min(1.0, self.design_medic_flash / 0.3)
                pygame.draw.circle(surface, (255, 242, 198), center, round(self.radius + 10 + flash_ratio * 10), 2)
            # 战伤能量条：淡金→金红→亮红
            warwound_ratio = clamp(self.design_medic_warwound / MEDIC_WARWOUND_MAX, 0.0, 1.0)
            bar_width = 42
            bar_x = center[0] - bar_width // 2
            bar_y = center[1] + self.radius + 12
            pygame.draw.rect(surface, (46, 38, 34), (bar_x - 2, bar_y - 2, bar_width + 4, 8), border_radius=3)
            pygame.draw.rect(surface, (88, 62, 44), (bar_x, bar_y, bar_width, 4), border_radius=2)
            if warwound_ratio > 0:
                if warwound_ratio >= 1.0:
                    bar_color = (238, 72, 52)
                elif warwound_ratio >= 0.5:
                    bar_color = (230, 132, 66)
                else:
                    bar_color = (238, 198, 116)
                fill_width = max(1, int(bar_width * warwound_ratio))
                pygame.draw.rect(surface, bar_color, (bar_x, bar_y, fill_width, 4), border_radius=2)
                pygame.draw.circle(surface, bar_color, (bar_x + fill_width, bar_y + 2), 3)
        # 152 碎墙力士：失衡尘土 / 擒抱岩纹 / 投掷尘尾 / 蛮力岩甲
        if getattr(self, "design_rampart_imbalance_timer", 0.0) > 0:
            dust_pulse = 0.5 + 0.5 * math.sin(self.design_rampart_imbalance_timer * 10.0)
            pygame.draw.circle(surface, (146, 126, 102), center, round(self.radius + 7 + dust_pulse * 2), 2)
            for dust_index in range(4):
                dust_angle = math.tau * dust_index / 4.0 + self.design_rampart_imbalance_timer * 2.0
                dust_point = (
                    round(self.pos.x + math.cos(dust_angle) * (self.radius + 10)),
                    round(self.pos.y + math.sin(dust_angle) * (self.radius + 10)),
                )
                pygame.draw.circle(surface, (174, 148, 112), dust_point, 2)
        if getattr(self, "design_rampart_held", False):
            pygame.draw.circle(surface, RAMPART_DEEP, center, round(self.radius + 6), 3)
            pygame.draw.circle(surface, RAMPART_COLOR, center, round(self.radius + 11), 2)
            for bind_index in range(3):
                bind_y = center[1] - self.radius + bind_index * 9
                pygame.draw.line(
                    surface, (118, 72, 40),
                    (center[0] - self.radius - 8, bind_y),
                    (center[0] + self.radius + 8, bind_y + 3), 2,
                )
        if getattr(self, "design_rampart_flying", False):
            speed = self.design_rampart_vel.length()
            if speed > 1e-6:
                trail_dir = self.design_rampart_vel / speed
                for trail_index in range(1, 4):
                    trail_pos = self.pos - trail_dir * (trail_index * 15)
                    pygame.draw.circle(
                        surface, (188, 148, 104),
                        (round(trail_pos.x), round(trail_pos.y)),
                        12 - trail_index * 2, 2,
                    )
        if self.is_rampart_breaker():
            rage = int(getattr(self, "design_rampart_rage", 0))
            if rage > 0:
                rage_pulse = 0.5 + 0.5 * math.sin(self.design_rampart_rage_timer * 5.0)
                rage_radius = round(self.radius + 5 + rage * 2 + rage_pulse * 2)
                pygame.draw.circle(surface, RAMPART_DEEP, center, rage_radius, 3)
                pygame.draw.circle(surface, RAMPART_COLOR, center, rage_radius + 3, 1)
                for shard_index in range(rage):
                    shard_angle = math.tau * shard_index / max(1, rage) + self.design_rampart_rage_timer * 0.6
                    shard_center = (
                        round(self.pos.x + math.cos(shard_angle) * (rage_radius + 6)),
                        round(self.pos.y + math.sin(shard_angle) * (rage_radius + 6)),
                    )
                    pygame.draw.polygon(
                        surface, (122, 80, 48),
                        [
                            (shard_center[0], shard_center[1] - 5),
                            (shard_center[0] + 4, shard_center[1] + 3),
                            (shard_center[0] - 4, shard_center[1] + 3),
                        ],
                    )
            if getattr(self, "design_rampart_charge_timer", 0.0) > 0:
                charge_ratio = self.design_rampart_charge_timer / max(0.01, RAMPART_CHARGE_TIME)
                for crack_index in range(7):
                    crack_angle = math.tau * crack_index / 7.0
                    inner = (self.pos.x + math.cos(crack_angle) * (self.radius + 2), self.pos.y + math.sin(crack_angle) * (self.radius + 2))
                    outer = (self.pos.x + math.cos(crack_angle) * (self.radius + 22 + (1.0 - charge_ratio) * 12), self.pos.y + math.sin(crack_angle) * (self.radius + 22 + (1.0 - charge_ratio) * 12))
                    pygame.draw.line(surface, (112, 76, 46), inner, outer, 2)
                pygame.draw.circle(surface, RAMPART_COLOR, center, round(self.radius + 16), 1)
        # 151 星痕突骑：五芒穿刺留下的星银蓝轨迹
        for trace in self.design_star_traces:
            ratio = max(0.0, trace["life"] / max(0.01, trace["max_life"]))
            trace_color = tuple(int(channel * (0.35 + 0.65 * ratio)) for channel in STAR_PIERCER_COLOR)
            width = max(1, int(4 * ratio))
            pygame.draw.line(surface, trace_color, trace["start"], trace["end"], width)
        # 150 电弧织者：电能环（青蓝双环 + 旋转锯齿）
        if self.is_arcweaver() and self.design_arc_ring_timer > 0:
            ring_pulse = 0.5 + 0.5 * math.sin(self.design_arc_ring_timer * 9.0)
            arc_center = (round(self.pos.x), round(self.pos.y))
            pygame.draw.circle(surface, (*ARC_COLOR, 80), arc_center, round(ARC_RING_RADIUS), 2)
            pygame.draw.circle(surface, (*ARC_COLOR_DEEP, 60), arc_center, round(ARC_RING_RADIUS - 4 + ring_pulse * 2), 1)
            # 蓝紫外环与从环心向外扫过的脉冲波纹
            pygame.draw.circle(surface, (150, 106, 216), arc_center, round(ARC_RING_RADIUS - 8), 1)
            wave_phase = clamp(self.design_arc_ring_tick, 0.0, 1.0)
            wave_radius = max(8, round(ARC_RING_RADIUS * wave_phase))
            pygame.draw.circle(surface, (188, 154, 255), arc_center, wave_radius, max(1, round(3 - wave_phase * 2)))
            for index in range(12):
                angle = math.radians(self.design_arc_ring_timer * 180.0 + index * 30.0)
                tip_x = self.pos.x + math.cos(angle) * ARC_RING_RADIUS
                tip_y = self.pos.y + math.sin(angle) * ARC_RING_RADIUS
                inner_x = self.pos.x + math.cos(angle) * (ARC_RING_RADIUS - 9)
                inner_y = self.pos.y + math.sin(angle) * (ARC_RING_RADIUS - 9)
                mid_angle = angle + 0.035 * math.sin(self.design_arc_ring_timer * 31.0 + index)
                mid_x = self.pos.x + math.cos(mid_angle) * (ARC_RING_RADIUS + 3 * ring_pulse)
                mid_y = self.pos.y + math.sin(mid_angle) * (ARC_RING_RADIUS + 3 * ring_pulse)
                edge_color = (206, 184, 255) if index % 3 == 0 else ARC_COLOR
                pygame.draw.lines(
                    surface, edge_color, False,
                    [(inner_x, inner_y), (mid_x, mid_y), (tip_x, tip_y)], 2,
                )
        # 150 电弧织者【电流】：脚下电弧环
        if self.design_arc_current_timer > 0:
            spark_pulse = 0.5 + 0.5 * math.sin(self.design_arc_current_timer * 26.0)
            pygame.draw.circle(surface, (*ARC_COLOR, int(120 + 80 * spark_pulse)), center, round(self.radius + 9), 2)
        # 71 魔剑士：头顶符文刻度 + 当前属性剑光（紫/白/金）
        if self.is_spellblade():
            sb_kind = self.spellblade_current_kind()
            sb_color = SPELLBLADE_KIND_COLORS.get(sb_kind, SPELLBLADE_KIND_COLORS["spell"])
            if self.design_spellblade_runes > 0:
                sb_y = center[1] - self.radius - 16
                for index in range(SPELLBLADE_RUNE_MAX):
                    sb_x = center[0] - (SPELLBLADE_RUNE_MAX - 1) * 3 + index * 6
                    sb_pip = sb_color if index < self.design_spellblade_runes else (72, 66, 82)
                    pygame.draw.circle(surface, sb_pip, (sb_x, sb_y), 2)
            pygame.draw.circle(surface, sb_color, center, round(self.radius + 6), 1)
        if self.design_twin_blade_marks > 0:
            twin_mark_y = center[1] - self.radius - 14
            for index in range(min(TWINSHADE_MARK_MAX, int(self.design_twin_blade_marks))):
                twin_mark_x = center[0] - (TWINSHADE_MARK_MAX - 1) * 3 + index * 6
                pygame.draw.polygon(
                    surface,
                    TWINSHADE_BLADE_COLOR,
                    [
                        (twin_mark_x, twin_mark_y - 4),
                        (twin_mark_x + 3, twin_mark_y),
                        (twin_mark_x, twin_mark_y + 4),
                        (twin_mark_x - 3, twin_mark_y),
                    ],
                )
            # 目标身上的淡银纤细刃痕；层数越高越亮
            mark_count = min(TWINSHADE_MARK_MAX, int(self.design_twin_blade_marks))
            for index in range(mark_count):
                mark_angle = -0.95 + index * 0.38
                mark_dir = pygame.Vector2(math.cos(mark_angle), math.sin(mark_angle))
                mark_start = pygame.Vector2(center) + mark_dir * (self.radius * 0.35)
                mark_end = pygame.Vector2(center) + mark_dir * (self.radius * 1.05)
                brightness = 178 + index * 14
                mark_color = (
                    min(255, brightness),
                    min(255, brightness + 4),
                    255,
                )
                pygame.draw.line(surface, mark_color, mark_start, mark_end, 2 if index >= 3 else 1)
        # 101 白虎：被裂伤标记的角色头顶红色爪痕；白虎本人头顶虎魄刻度
        if self.design_tiger_wound > 0:
            wound_y = center[1] - self.radius - 14
            for index in range(min(TIGER_LACERATION_MAX, int(self.design_tiger_wound))):
                wound_x = center[0] - (TIGER_LACERATION_MAX - 1) * 3 + index * 6
                pygame.draw.line(surface, TIGER_WOUND_COLOR, (wound_x - 2, wound_y + 3), (wound_x, wound_y - 3), 2)
                pygame.draw.line(surface, TIGER_WOUND_COLOR, (wound_x, wound_y - 3), (wound_x + 2, wound_y + 3), 2)
        if self.is_tiger() and self.design_tiger_power > 0:
            power_y = center[1] - self.radius - 22
            for index in range(TIGER_POWER_MAX):
                power_x = center[0] - (TIGER_POWER_MAX - 1) * 4 + index * 8
                color = TIGER_HUNT_MARKER_COLOR if index < self.design_tiger_power else (92, 82, 62)
                pygame.draw.circle(surface, color, (power_x, power_y), 2)
        # 143 不死葬仪者：头顶显示剩余复活次数（暗红小方块）与已解锁阶段
        if self.job_name == RESURGENT_JOB_NAME:
            pip_y = center[1] - self.radius - 14
            for index in range(RESURGENT_MAX_REVIVES):
                pip_x = center[0] - (RESURGENT_MAX_REVIVES - 1) * 3 + index * 6
                rect = pygame.Rect(0, 0, 5, 5)
                rect.center = (pip_x, pip_y)
                if index < self.design_rites_revives:
                    pygame.draw.rect(surface, RESURGENT_COLOR, rect, border_radius=1)
                else:
                    pygame.draw.rect(surface, (232, 224, 214), rect, border_radius=1)
                pygame.draw.rect(surface, (40, 32, 30), rect, 1, border_radius=1)
            if self.design_rites_reduction > 0:
                pygame.draw.circle(surface, (255, 170, 120), center, round(self.radius + 9), 2)
            elif self.design_rites_revives > 0 and self.design_rites_invuln_timer > 0:
                pygame.draw.circle(surface, (255, 226, 190), center, round(self.radius + 12), 2)
        # 142 审判悬剑者：悬剑目标头顶的剑与阈值进度条
        if self.design_damocles_timer > 0:
            sword_y = center[1] - self.radius - 26
            pygame.draw.line(surface, VERDICT_HILITE_COLOR, (center[0], sword_y - 8), (center[0], sword_y + 6), 2)
            pygame.draw.polygon(
                surface,
                VERDICT_COLOR,
                [(center[0] - 4, sword_y + 2), (center[0] + 4, sword_y + 2), (center[0], sword_y + 9)],
            )
            bar = pygame.Rect(center[0] - 16, sword_y + 12, 32, 4)
            pygame.draw.rect(surface, (34, 32, 30), bar, border_radius=2)
            progress = clamp(self.design_damocles_accum / max(1.0, self.design_damocles_threshold), 0.0, 1.0)
            if progress > 0:
                fill = bar.copy()
                fill.width = max(1, int(bar.width * progress))
                pygame.draw.rect(surface, VERDICT_HILITE_COLOR, fill, border_radius=2)
            pygame.draw.rect(surface, VERDICT_COLOR, bar, 1, border_radius=2)
        # 141 蓝律巫祝：蓝律层数（头顶紫色菱形）+ 禁蓝标记（紫色戒环）
        if self.design_jurist_stacks > 0:
            mark_y = center[1] - self.radius - 14
            for index in range(self.design_jurist_stacks):
                mark_x = center[0] - (JURIST_MAX_STACKS - 1) * 3 + index * 6
                pygame.draw.polygon(
                    surface,
                    JURIST_HILITE_COLOR,
                    [(mark_x, mark_y - 3), (mark_x + 3, mark_y), (mark_x, mark_y + 3), (mark_x - 3, mark_y)],
                )
        if self.design_jurist_ban_timer > 0:
            pygame.draw.circle(surface, JURIST_HILITE_COLOR, center, round(self.radius + 11), 2)
            pygame.draw.circle(surface, JURIST_COLOR, center, round(self.radius + 15), 1)
        # 140 蓝脉导体：溢流时分蓝辉光；常驻荧光蓝导环
        if self.job_name == CONDUIT_JOB_NAME:
            pygame.draw.circle(surface, CONDUIT_COLOR, center, round(self.radius + 8), 2)
            if self.design_conduit_glow > 0:
                pygame.draw.circle(surface, CONDUIT_HILITE_COLOR, center, round(self.radius + 13), 2)
        # 139 虚蓝咒士：MP 护体（紫环随剩余 MP 收缩）+ 被倾泻目标的法抗削减标记
        if self.job_name == AETHER_JOB_NAME and self.mp > 0:
            mp_ratio = clamp(self.mp / max(1.0, self.max_mp), 0.0, 1.0)
            pygame.draw.circle(surface, AETHER_COLOR, center, round(self.radius + 6 + mp_ratio * 8), 2)
            pygame.draw.circle(surface, AETHER_HILITE_COLOR, center, round(self.radius + 13), 1)
        if self.design_aether_shred_timer > 0:
            pygame.draw.circle(surface, (110, 60, 160), center, round(self.radius + 10), 1)
    # 138 千刃游侠：头顶 2 格进度点（第 N%2 格亮）+ 追加弹丸层数刻条（无上限，最多画 10 格）
        if self.job_name == VOLLEY_JOB_NAME:
            dot_y = center[1] - self.radius - 13
            progress = self.design_volley_attacks % VOLLEY_EXTRA_EVERY
            for index in range(VOLLEY_EXTRA_EVERY):
                dot_x = center[0] - (VOLLEY_EXTRA_EVERY - 1) * 3 + index * 6
                pygame.draw.circle(
                    surface,
                    VOLLEY_HILITE_COLOR if index < progress else (58, 70, 84),
                    (dot_x, dot_y),
                    2,
                )
            if self.design_volley_stacks > 0:
                bar_y = dot_y - 7
                shown = min(10, self.design_volley_stacks)
                for index in range(shown):
                    bar_x = center[0] - (shown - 1) * 2 + index * 4
                    pygame.draw.rect(surface, VOLLEY_COLOR, pygame.Rect(bar_x - 1, bar_y - 1, 3, 3))
            if self.design_volley_flash > 0:
                pygame.draw.circle(surface, VOLLEY_HILITE_COLOR, center, round(self.radius + 8), 2)
        # 137 铁律守望：头顶三颗小方石，每挡掉一次熄灭一颗，1 秒窗口刷新后重新亮起
        if self.job_name == IRONVOW_JOB_NAME:
            remaining = max(0, IRONVOW_HIT_LIMIT - self.design_ironvow_hits)
            stone_y = center[1] - self.radius - 13
            for index in range(IRONVOW_HIT_LIMIT):
                stone_x = center[0] - (IRONVOW_HIT_LIMIT - 1) * 4 + index * 8
                rect = pygame.Rect(0, 0, 6, 6)
                rect.center = (stone_x, stone_y)
                if index < remaining:
                    pygame.draw.rect(surface, IRONVOW_STONE_COLOR, rect, border_radius=1)
                else:
                    pygame.draw.rect(surface, (52, 56, 50), rect, border_radius=1)
                pygame.draw.rect(surface, (30, 34, 28), rect, 1, border_radius=1)
            if self.design_ironvow_block_flash > 0:
                pygame.draw.circle(surface, IRONVOW_STONE_COLOR, center, round(self.radius + 7), 2)
        # 135 涟泉巫女：蓄势治疗增幅待命（蔚蓝水滴光环）
        if self.job_name == RIPPLE_JOB_NAME and self.design_ripple_empowered:
            pygame.draw.circle(surface, RIPPLE_HEAL_COLOR, center, round(self.radius + 9), 2)
            pygame.draw.circle(surface, RIPPLE_COLOR, center, round(self.radius + 14), 1)
        # 134 曦光祭司：曦光祝祷庇护（受疗友方 3 秒金色圣环）
        if self.design_dawn_shelter_timer > 0:
            pygame.draw.circle(surface, RAINMENDER_HEAL_COLOR, center, round(self.radius + 10), 2)
        # 133 赤刃血姬：狂血期间猩红脉动光环；血刃疾袭层数越高外圈越大
        if self.job_name == CRIMSON_JOB_NAME:
            if self.design_crimson_frenzy_timer > 0:
                frenzy_pulse = 0.5 + 0.5 * math.sin(self.design_crimson_frenzy_pulse * 8.0)
                pygame.draw.circle(surface, CRIMSON_COLOR, center, round(self.radius + 8 + frenzy_pulse * 5), 2)
                pygame.draw.circle(surface, CRIMSON_HILITE_COLOR, center, round(self.radius + 14 + frenzy_pulse * 3), 1)
            elif self.design_crimson_stacks > 0:
                stack_ring = round(self.radius + 6 + min(8, self.design_crimson_stacks // 12))
                pygame.draw.circle(surface, CRIMSON_COLOR, center, stack_ring, 2)
        # 充能师：能量过载激活时头顶脉动金色充能核（呼吸缩放 + 弧形微光）
        if self.job_name == CHARGE_MASTER_JOB_NAME and self.design_overload_timer > 0:
            overload_pulse = 0.5 + 0.5 * math.sin(self.design_overload_timer * 10.0)
            core_y = center[1] - self.radius - 13
            core_r = round(5 + overload_pulse * 2)
            pygame.draw.circle(surface, CHARGE_GOLD, (center[0], core_y), core_r)
            pygame.draw.circle(surface, (255, 244, 190), (center[0], core_y), core_r, 1)
            halo_r = round(9 + overload_pulse * 3)
            pygame.draw.circle(surface, CHARGE_GOLD, (center[0], core_y), halo_r, 1)
            # 上下两条弧形微光（能量脉冲残留）
            for side_y, side_off in ((core_y - 4, 0), (core_y + 4, 0)):
                pygame.draw.line(surface, (255, 238, 170), (center[0] - halo_r - 1, side_y - 1), (center[0] - 5, side_y - 1), 1)
                pygame.draw.line(surface, (255, 238, 170), (center[0] + 5, side_y - 1), (center[0] + halo_r + 1, side_y - 1), 1)
        if self.is_dragon():
            form_color = DRAGON_THUNDER_COLOR if self.design_dragon_form == "thunder" else DRAGON_WOOD_COLOR
            pygame.draw.circle(surface, form_color, center, round(self.radius + 8), 2)
            breath = self.get_dragon_breath()
            if breath > 0:
                dot_y = round(self.pos.y - self.radius) - 14
                for i in range(breath):
                    pygame.draw.circle(surface, form_color, (round(self.pos.x - 14 + i * 7), dot_y), 3)
        if self.is_susanoo():
            pygame.draw.circle(surface, SUSANOO_THUNDER_COLOR, center, round(self.radius + 8), 2)
        if self.is_sunfire_blademaster():
            pygame.draw.circle(surface, self.get_visual_color(), center, round(self.radius + 8), 2)
        if self.is_sea_sage() and (self.sea_tide_shield_hp > 0 or self.sea_tide_reduction_timers):
            pygame.draw.circle(surface, SEA_SAGE_WAVE_OUTER_COLOR, center, round(self.radius + 8), 2)
        if self.is_twin_mirror():
            ring_color = TWIN_MIRROR_WHITE_COLOR if self.twin_mirror_form == "white" else TWIN_MIRROR_BLACK_COLOR
            pygame.draw.circle(surface, ring_color, center, round(self.radius + 8), 1)
        if self.is_soul_moth():
            if self.design_soul_moth_form:
                pygame.draw.circle(surface, SOUL_MOTH_FORM_COLOR, center, round(self.radius + 7), 2)
                pygame.draw.circle(surface, (250, 236, 180), center, round(self.radius + 4), 1)
            else:
                for soul_index in range(self.design_soul_moth_soul):
                    dot_x = center[0] + (soul_index - 1) * 10
                    pygame.draw.circle(surface, SOUL_MOTH_COLOR, (dot_x, center[1] - self.radius - 9), 3)
                    pygame.draw.circle(surface, (232, 202, 120), (dot_x, center[1] - self.radius - 9), 3, 1)
        if self.design_banished:
            # 脚下虚空裂口（椭圆底座）
            base_center = (center[0], round(self.pos.y + self.radius - 2))
            base_rect = pygame.Rect(0, 0, round(max(14, self.radius * 2.6)), round(max(8, self.radius * 0.85)))
            base_rect.center = base_center
            pygame.draw.ellipse(surface, BANISH_COLOR, base_rect, 2)
            pygame.draw.ellipse(surface, (86, 58, 128), base_rect.inflate(-6, -3), 1)
            # roll 爆闪环（脉动扩散）
            pulse_ratio = clamp(self.design_banish_pulse / 0.35, 0.0, 1.0)
            if pulse_ratio > 0:
                pulse_r = round(self.radius + 7 + pulse_ratio * 13)
                pygame.draw.circle(surface, BANISH_COLOR, center, pulse_r, max(1, round(4 - pulse_ratio * 3)))
                pygame.draw.circle(surface, (206, 170, 255), center, max(1, pulse_r - 4), 1)
            # 头顶放逐进度条（points/20）
            progress_ratio = clamp(self.design_banish_points / BANISH_POINTS_THRESHOLD, 0.0, 1.0)
            bar_rect = pygame.Rect(center[0] - 15, center[1] - self.radius - 38, 30, 4)
            pygame.draw.rect(surface, (30, 30, 44), bar_rect, border_radius=2)
            pygame.draw.rect(surface, (26, 20, 40), bar_rect, 1, border_radius=2)
            if progress_ratio > 0:
                fill = bar_rect.copy()
                fill.width = max(1, int(bar_rect.width * progress_ratio))
                pygame.draw.rect(surface, BANISH_COLOR, fill, border_radius=2)
        # 115 虚空放逐者【虚空惩戒】印记层数：未放逐时头顶显示 1/2/3 层紫菱，满层瞬间清零转放逐
        if self.design_banish_mark > 0 and not self.design_banished:
            mark_count = min(BANISH_MARKS_REQUIRED - 1, int(self.design_banish_mark))
            for i in range(mark_count):
                mark_x = center[0] - (mark_count - 1) * 6 + i * 12
                mark_y = center[1] - self.radius - 32
                pygame.draw.polygon(
                    surface,
                    BANISH_COLOR,
                    [
                        (mark_x, mark_y - 5),
                        (mark_x + 4, mark_y),
                        (mark_x, mark_y + 5),
                        (mark_x - 4, mark_y),
                    ],
                )
                pygame.draw.polygon(
                    surface,
                    (206, 170, 255),
                    [
                        (mark_x, mark_y - 5),
                        (mark_x + 4, mark_y),
                        (mark_x, mark_y + 5),
                        (mark_x - 4, mark_y),
                    ],
                    1,
                )
            # 满层前最后 1 层时中心微光脉动（提醒即将放逐）
            if self.design_banish_mark >= BANISH_MARKS_REQUIRED - 1:
                last_pulse = 0.5 + 0.5 * math.sin(self.design_recently_hit * 10.0)
                pygame.draw.circle(surface, (206, 170, 255, int(120 + 100 * last_pulse)), (center[0], center[1] - self.radius - 32), 8, 1)
        # 129 钉锤工【钉子】：金色 T 字形钉在敌人身上（每层一个，竖直排布）
        if getattr(self, "hammer_nail_stacks", 0) > 0:
            for i in range(min(NAIL_MAX_STACKS, int(self.hammer_nail_stacks))):
                nail_x = center[0] - 6 + i * 6
                nail_y = center[1] - self.radius - 6
                pygame.draw.line(surface, HAMMER_NAIL_COLOR, (nail_x, nail_y - 5), (nail_x, nail_y + 5), 2)
                pygame.draw.line(surface, (255, 236, 190), (nail_x - 4, nail_y - 5), (nail_x + 4, nail_y - 5), 2)
        if self.design_corrupted_blood > 0:
            pygame.draw.circle(surface, SPARROW_COLOR, (center[0], center[1] - self.radius - 8), 3)
            pygame.draw.circle(surface, (255, 236, 210), (center[0], center[1] - self.radius - 8), 3, 1)
        if self.design_tide_link_active:
            pygame.draw.circle(surface, TIDE_COLOR, (center[0] - 5, center[1] - self.radius - 24), 2)
            pygame.draw.circle(surface, (180, 240, 255), (center[0] - 5, center[1] - self.radius - 24), 2, 1)
        if self.design_blood_feast_timer > 0:
            pygame.draw.circle(surface, BLOODSUCKER_COLOR, center, round(self.radius + 9), 2)
            pygame.draw.circle(surface, (120, 20, 30), center, round(self.radius + 5), 1)
        if self.job_name == ZASHIKI_JOB_NAME:
            # 鬼火数量特效：身边环绕幽绿色鬼火球，数量 = 当前鬼火数
            if self.soul_fire > 0:
                for i in range(self.soul_fire):
                    angle = math.tau * i / max(1, self.soul_fire) + self.soul_fire_spin_angle
                    orb_x = center[0] + math.cos(angle) * (self.radius + 13)
                    orb_y = center[1] + math.sin(angle) * (self.radius + 13)
                    pygame.draw.circle(surface, ZASHIKI_COLOR, (round(orb_x), round(orb_y)), 4)
                    pygame.draw.circle(surface, (220, 255, 220), (round(orb_x), round(orb_y)), 4, 1)
            # 福守状态：绿色光环 + 护盾环
            if self.soul_fire_luck_timer > 0:
                pygame.draw.circle(surface, ZASHIKI_COLOR, center, round(self.radius + 9), 2)
                if self.soul_fire_shield > 0:
                    pygame.draw.circle(surface, (190, 250, 190), center, round(self.radius + 13), 2)
            # 宅内厄除蓄力预警环（0.5 秒内逐渐扩亮）
            if self.soul_fire_warden_delay > 0:
                progress = 1.0 - self.soul_fire_warden_delay / max(0.01, ZASHIKI_WARDEN_DELAY)
                pygame.draw.circle(surface, ZASHIKI_COLOR, center, round(ZASHIKI_WARDEN_RADIUS * (0.5 + 0.5 * progress)), 2)
        if self.shield_timer > 0:
            pygame.draw.circle(surface, (120, 180, 255), center, round(self.radius + 6), 2)
        if self.berserker_spin_timer > 0:
            # B: 固定范围警戒圈（圈即伤害范围，不扩散）
            pygame.draw.circle(surface, (255, 90, 90), center, round(BERSERKER_SPIN_RADIUS), 2)
            # C: 旋转斩痕（随自转扫过的扇形红弧 + 边线）
            spin_angle = self.berserker_spin_visual_timer * 5.0
            half_sweep = 0.9
            sweep_start = spin_angle - half_sweep
            sweep_end = spin_angle + half_sweep
            circle_rect = pygame.Rect(0, 0, int(BERSERKER_SPIN_RADIUS * 2), int(BERSERKER_SPIN_RADIUS * 2))
            circle_rect.center = center
            pygame.draw.arc(surface, (255, 126, 90), circle_rect, sweep_start, sweep_end, 4)
            for sweep_a in (sweep_start, sweep_end):
                edge = pygame.Vector2(center) + pygame.Vector2(math.cos(sweep_a), math.sin(sweep_a)) * BERSERKER_SPIN_RADIUS
                pygame.draw.line(surface, (255, 126, 90), center, (round(edge.x), round(edge.y)), 2)
        if self.sniper_charge_timer > 0:
            aim = self.pos + self.sniper_beam_direction * 28
            pygame.draw.line(surface, (150, 255, 170), center, (round(aim.x), round(aim.y)), 2)
        if self.vampire_channel_timer > 0:
            pygame.draw.circle(surface, (220, 40, 70), center, round(self.radius + 5), 1)
        if self.stun_timer > 0:
            pygame.draw.circle(surface, (255, 228, 90), center, round(self.radius + 4), 1)
        if self.freeze_timer > 0:
            pygame.draw.circle(surface, (140, 226, 255), center, round(self.radius + 7), 2)
        if self.true_shield > 0:
            pygame.draw.circle(surface, (210, 228, 255), center, round(self.radius + 9), 1)
        if self.druid_form_timer > 0:
            pygame.draw.circle(surface, (104, 190, 104), center, round(self.radius + 6), 2)
        if self.pyro_breath_timer > 0:
            aim = self.pos + self.recent_move_dir.normalize() * (self.radius + 18) if self.recent_move_dir.length_squared() > 0 else self.pos + pygame.Vector2(18, 0)
            pygame.draw.line(surface, (255, 122, 90), center, (round(aim.x), round(aim.y)), 3)
        if self.doom_timer > 0:
            pygame.draw.circle(surface, (255, 210, 84), center, round(self.radius + 10), 1)
        if self.control_timer > 0:
            pygame.draw.circle(surface, (176, 112, 255), center, round(self.radius + 8), 2)
        if self.charm_timer > 0:
            pygame.draw.circle(surface, (255, 118, 214), center, round(self.radius + 8), 1)
        if self.equilibrium_mark_timer > 0:
            pulse_phase = (EQUILIBRIUM_MARK_DURATION - self.equilibrium_mark_timer) * 8.0
            pulse_strength = 0.5 + 0.5 * math.sin(pulse_phase)
            outer_alpha = int(110 + 80 * pulse_strength)
            inner_alpha = int(70 + 60 * pulse_strength)
            pygame.draw.circle(surface, (*EQUILIBRIUM_MARK_COLOR, outer_alpha), center, round(self.radius + 10 + pulse_strength * 2), 2)
            pygame.draw.circle(surface, (*EQUILIBRIUM_MARK_GLOW, inner_alpha), center, round(self.radius + 5), 1)
        if self.smasher_leap_timer > 0:
            pygame.draw.circle(surface, (255, 184, 122), center, round(self.radius + 10), 2)
        if self.swordmaster_invuln_timer > 0:
            pygame.draw.circle(surface, (250, 250, 250), center, round(self.radius + 10), 2)
            pygame.draw.circle(surface, (235, 244, 255), center, round(self.radius + 15), 1)
        if self.windrunner_storm_timer > 0:
            pygame.draw.circle(surface, (120, 248, 204), center, round(self.radius + 12), 2)
        if self.hex_curse_timer > 0:
            pygame.draw.circle(surface, (180, 72, 126), center, round(self.radius + 6), 2)
        if self.root_timer > 0:
            pygame.draw.circle(surface, (166, 132, 94), center, round(self.radius + 5), 1)
        if self.bard_song_timer > 0:
            pygame.draw.circle(surface, (142, 226, 188), center, round(self.radius + 11), 2)
        if self.gladiator_duel_timer > 0:
            pygame.draw.circle(surface, (206, 154, 98), center, round(self.radius + 9), 2)
        if self.dark_reflect_timer > 0:
            pygame.draw.circle(surface, (92, 92, 92), center, round(self.radius + 10), 2)
        if self.valkyrie_dive_timer > 0:
            pygame.draw.circle(surface, (255, 214, 88), center, round(self.radius + 12), 2)
        if self.bloodwraith_shield_timer > 0:
            pygame.draw.circle(surface, (184, 74, 92), center, round(self.radius + 7), 2)
        if self.bloodwraith_rage_active:
            pygame.draw.circle(surface, (120, 18, 24), center, round(self.radius + 11), 2)

    def get_status_entries(self):
        """收集当前生效的状态：返回 [(状态key, 层数)]，按显示优先级排序。"""
        entries = []
        # 控制类
        if getattr(self, "stun_timer", 0.0) > 0:
            entries.append(("stun", 1))
        if getattr(self, "sleep_timer", 0.0) > 0:
            entries.append(("sleep", 1))
        if getattr(self, "freeze_timer", 0.0) > 0:
            entries.append(("freeze", 1))
        if getattr(self, "design_lich_deep_frozen", False):
            entries.append(("deep_freeze", 1))
        if getattr(self, "root_timer", 0.0) > 0:
            entries.append(("root", 1))
        if getattr(self, "silence_timer", 0.0) > 0:
            entries.append(("silence", 1))
        if getattr(self, "disarm_timer", 0.0) > 0:
            entries.append(("disarm", 1))
        if getattr(self, "design_taunt_timer", 0.0) > 0:
            entries.append(("taunt", 1))
        # 持续伤害
        poison = int(getattr(self, "poison_stacks", 0))
        if poison > 0:
            entries.append(("poison", poison))
        burn = len(getattr(self, "hell_burn_timers", []) or [])
        if burn > 0:
            entries.append(("burn", burn))
        cold = int(getattr(self, "design_cold_stacks", 0))
        if cold > 0:
            entries.append(("cold", cold))
        # 标记类
        brk = int(getattr(self, "design_break_mark", 0))
        if brk > 0:
            entries.append(("break", brk))
        chill = int(getattr(self, "design_frost_chill", 0))
        if chill > 0:
            entries.append(("chill", chill))
        snow = int(getattr(self, "design_snow_mark", 0))
        if snow > 0:
            entries.append(("snowmark", snow))
        hole = int(getattr(self, "design_needle_pinhole", 0))
        if hole > 0:
            entries.append(("pinhole", hole))
        flesh = int(getattr(self, "design_flesh_stacks", 0))
        if flesh > 0:
            entries.append(("flesh", flesh))
        fortify = len(getattr(self, "design_fortify_stack_timers", []))
        if fortify > 0:
            entries.append(("fortify", fortify))
        white_lines = len(getattr(self, "design_white_line_timers", []))
        if white_lines > 0:
            entries.append(("white_line", white_lines))
        if getattr(self, "design_red_line", False):
            entries.append(("red_line", 1))
        satin = int(getattr(self, "design_weaver_satin_stacks", 0))
        if self.job_name == WEAVER_JOB_NAME and satin > 0:
            entries.append(("satin", satin))
        lucky = int(getattr(self, "design_gambler_lucky_charges", 0))
        if lucky > 0:
            entries.append(("gambler_lucky", lucky))
        ranger_marks = int(getattr(self, "design_ranger_mark", 0))
        if self.job_name == RANGER_JOB_NAME and ranger_marks > 0:
            entries.append(("ranger_mark", ranger_marks))
        golem_armor = int(getattr(self, "design_golem_armor_stacks", 0))
        if self.job_name == GOLEM_JOB_NAME and golem_armor > 0:
            entries.append(("golem_armor", golem_armor))
        if self.job_name == EXECUTIONER_JOB_NAME and self.design_execute_buff_timer > 0:
            entries.append(("execute_buff", 1))
        if self.job_name == MECHANIST_JOB_NAME and self.design_mechanist_attack_bonus > 0:
            entries.append((
                "scrap_recycle",
                max(1, int(round(self.design_mechanist_attack_bonus / MECHANIST_RECYCLE_ATTACK_BONUS))),
            ))
        if self.job_name == MARTIAL_ARTIST_JOB_NAME and self.design_crit_multiplier > 1.0:
            entries.append(("martial_counter", 1))
        if self.job_name == ASTRAL_JOB_NAME and self.design_astral_dodge_timer > 0:
            entries.append(("astral_dodge", 1))
        if self.job_name == QI_CULTIVATOR_JOB_NAME:
            qi_intent = int(getattr(self, "design_qi_sword_intent", 0))
            if qi_intent > 0:
                entries.append(("qi_sword_intent", qi_intent))
            if getattr(self, "design_qi_chengxin_active", False):
                entries.append(("qi_chengxin", 1))
            temp_swords = int(getattr(self, "design_qi_temp_swords", 0))
            if temp_swords > 0 and getattr(self, "design_qi_temp_sword_timer", 0.0) > 0.0:
                entries.append(("qi_temp_swords", temp_swords))
        if self.is_shadow_dancer():
            shadow_stacks = int(getattr(self, "design_shadow_stacks", 0))
            if shadow_stacks > 0:
                entries.append(("shadow_value", shadow_stacks))
            if getattr(self, "design_shadow_waltz_active", False):
                entries.append(("shadow_waltz", 1))
        if getattr(self, "design_frost_coffin_timer", 0.0) > 0:
            entries.append(("coffin", 1))
        if getattr(self, "design_vulnerable_timer", 0.0) > 0:
            entries.append(("vulnerable", 1))
        if getattr(self, "design_weak_timer", 0.0) > 0:
            entries.append(("weak", 1))
        if getattr(self, "design_scatter_break_timer", 0.0) > 0:
            entries.append(("scatterbreak", 1))
        if getattr(self, "design_rampart_imbalance_timer", 0.0) > 0:
            entries.append(("imbalance", 1))
        # 自身资源 / 增益
        warwound = float(getattr(self, "design_medic_warwound", 0.0))
        if warwound > 0:
            entries.append(("warwound", int(round(warwound))))
        if getattr(self, "design_ammo_state", False):
            entries.append(("ammo", int(getattr(self, "design_ammo_bullets", 0))))
        if self.is_scattergunner() and (self.design_scatter_shells < SCATTER_SHELLS or self.design_scatter_reload > 0):
            entries.append(("shells", int(self.design_scatter_shells)))
        if self.is_cover_gunner() and (self.design_cover_mag < COVER_MAGAZINE or self.design_cover_reload > 0):
            entries.append(("covermag", int(self.design_cover_mag)))
        if getattr(self, "design_ley_empower", 0.0) > 0:
            entries.append(("empower", 1))
        return entries

    def draw_bounty_marker(self, surface, label_font=None):
        """被悬赏标记：头顶绘制金色菱形与「悬赏」字样。"""
        if not self.alive:
            return
        cx = int(self.pos.x)
        top = int(self.pos.y - self.radius - 34)
        size = 7
        points = [(cx, top - size), (cx + size, top), (cx, top + size), (cx - size, top)]
        pygame.draw.polygon(surface, (255, 206, 92), points)
        pygame.draw.polygon(surface, (120, 82, 20), points, 1)
        if label_font is not None:
            text = label_font.render("悬赏", True, (255, 220, 120))
            surface.blit(text, text.get_rect(center=(cx, top - 16)))

    def draw_giant_laser(self, surface):
        """巨型头颅的激光：宽 100、长度贯穿全场的矩形光束。"""
        if self.job_name != "CampaignBoss_GiantHead" or not getattr(self, "_giant_firing", False):
            return
        import math as _math
        angle = float(getattr(self, "giant_laser_angle", 0.0))
        dir_x, dir_y = _math.cos(angle), _math.sin(angle)
        half_w = GIANT_LASER_WIDTH * 0.5
        nx, ny = -dir_y, dir_x
        length = 2400.0
        start = self.pos
        end = self.pos + pygame.Vector2(dir_x, dir_y) * length
        points = [
            (start.x + nx * half_w, start.y + ny * half_w),
            (end.x + nx * half_w, end.y + ny * half_w),
            (end.x - nx * half_w, end.y - ny * half_w),
            (start.x - nx * half_w, start.y - ny * half_w),
        ]
        enraged = bool(getattr(self, "giant_enraged", False))
        core = (255, 120, 70) if enraged else (255, 190, 110)
        try:
            overlay = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
            pygame.draw.polygon(overlay, (*core, 70), points)
            pygame.draw.polygon(overlay, (*core, 170), points, 3)
            surface.blit(overlay, (0, 0))
        except (pygame.error, TypeError, ValueError):
            pygame.draw.polygon(surface, core, points, 2)

    def draw_status_row(self, surface):
        """头顶统一状态行：图标 + 层数，最多 6 个，溢出显示 +N。"""
        entries = self.get_status_entries()
        if not entries:
            return
        max_icons = 6
        shown = entries[:max_icons]
        overflow = max(0, len(entries) - max_icons)
        spacing = 16
        icon_size = 10
        row_w = len(shown) * spacing + (18 if overflow else 0)
        start_x = round(self.pos.x - row_w / 2 + spacing / 2)
        row_y = round(self.pos.y - self.radius - 30)
        # 深色衬底：保证图标在任意背景上都清晰
        backing = pygame.Surface((int(row_w) + 10, 17), pygame.SRCALPHA)
        pygame.draw.rect(backing, (10, 14, 20, 175), backing.get_rect(), border_radius=5)
        surface.blit(backing, (start_x - spacing // 2 - 5, row_y - 8))
        for index, (key, count) in enumerate(shown):
            icon_def = STATUS_ICON_DEFS.get(key)
            if icon_def is None:
                continue
            kind, color = icon_def[0], icon_def[1]
            x = start_x + index * spacing
            draw_status_glyph(surface, kind, color, (x, row_y), icon_size)
            if count >= 2:
                count_font = get_status_count_font()
                if count_font is not None:
                    digit = count_font.render(str(min(count, 99)), True, (226, 234, 244))
                    surface.blit(digit, (x + 7, row_y - 1))
        if overflow:
            count_font = get_status_count_font()
            if count_font is not None:
                more = count_font.render("+%d" % overflow, True, (176, 188, 204))
                surface.blit(more, (start_x + len(shown) * spacing + 1, row_y - 5))

    def draw(self, surface, label_font):
        if not self.alive:
            return
        self.draw_spawn_fx(surface)
        self.draw_shape(surface)
        self.draw_collector_weapons(surface, label_font)
        self.draw_bars(surface, label_font)
        self.draw_status_row(surface)
        if getattr(self, "is_bounty_target", False):
            self.draw_bounty_marker(surface, label_font)
        self.draw_giant_laser(surface)
        self.draw_skill_fx(surface)
        if self.is_dragon():
            dragon_form_label = "雷形态" if self.design_dragon_form == "thunder" else "木形态"
            dragon_form_color = (
                DRAGON_THUNDER_COLOR
                if self.design_dragon_form == "thunder"
                else DRAGON_WOOD_COLOR
            )
            dragon_form_text = label_font.render(
                dragon_form_label, True, dragon_form_color
            )
            surface.blit(
                dragon_form_text,
                dragon_form_text.get_rect(
                    center=(round(self.pos.x), round(self.pos.y - self.radius - 30))
                ),
            )
        # 充能师过载受益者：头顶悬浮金色「充」字铭文（充能师本人已用充能核表示，不重复）
        if self.job_name != CHARGE_MASTER_JOB_NAME and self.design_overload_timer > 0:
            charge_mark = label_font.render("充", True, CHARGE_GOLD)
            surface.blit(charge_mark, charge_mark.get_rect(center=(round(self.pos.x), round(self.pos.y - self.radius - 30))))



# 底部导入：解 character ↔ engine 循环（须在 Character 定义完成后）
from game.engine import *
