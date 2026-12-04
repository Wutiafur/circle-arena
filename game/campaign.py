# -*- coding: utf-8 -*-
"""闯关模式数据层：关卡生成、增益池、存档、状态应用。

设计要点（对应主人选定方案）：
- 1A 队伍状态跨关卡延续（血量/MP/已选增益）
- 2B 敌方每关从池子里随机抽 + 每 5 关一个精英/BOSS
- 3A 共 10 关
- 4A 增益数值见 BUFF_DEFS
- 5A 同类增益最多叠 3 次
- 6C 阵亡角色下一关以 30% 生命复活
- 7A 进度写入 campaign.json
- 8A 失败重试本关（满血满蓝、保留增益）
"""
import json
import random

from game.data import JOB_DEFS, PROJECT_ROOT

CAMPAIGN_STAGES = 10
CAMPAIGN_TEAM_MAX = 3
CAMPAIGN_BUFF_STACK_CAP = 3
CAMPAIGN_STAGE_HEAL = 0.35           # 每关胜利后全队回复 35% 最大生命
CAMPAIGN_REVIVE_HP_RATIO = 0.30      # 阵亡角色下关以 30% 生命复活
CAMPAIGN_RETRY_BONUS = 0.08          # 每次重试：全队攻击与生命 +8%（绝境成长）

# 敌方随机池（按强度分层）
CAMPAIGN_POOL_WEAK = [
    "Mage", "Assassin", "Bomber", "Illusionist", "Sniper",
    "DesignRole41_trapmaster", "DesignRole45_plague_doc", "DesignRole52_gravekeeper",
]
CAMPAIGN_POOL_MID = [
    "Knight", "Swordmaster", "Valkyrie", "Smasher", "Monk", "Toxicologist",
    "DesignRole68_arachnid", "DesignRole73_illuminator", "DesignRole89_acoustician",
    "DesignRole94_sunfire_blademaster",
]
CAMPAIGN_POOL_STRONG = [
    "DesignRole121_thunderblade", "DesignRole122_zashiki", "DesignRole133_crimson_blade",
    "DesignRole135_ripple_miko", "DesignRole138_volley_ranger", "DesignRole151_star_piercer",
    "DesignRole152_rampart_breaker", "DesignRole155_frost_coffin_mage",
    "DesignRole156_breakpoint_duelist", "DesignRole160_leywarden",
]
# 每 5 关的精英 / BOSS 固定阵容
CAMPAIGN_ELITE_STAGES = {
    5: ["DesignRole131_bastion", "DesignRole89_acoustician", "DesignRole131_bastion"],
    10: ["Behemoth", "DesignRole122_zashiki", "DesignRole151_star_piercer", "DesignRole160_leywarden"],
}

# 增益池：key -> (名称, 说明, 类型)
BUFF_DEFS = {
    "attack": ("蛮力", "全队攻击力 +18%", "attack"),
    "hp": ("坚韧", "全队最大生命 +22%（并立即回满）", "hp"),
    "speed": ("疾风", "全队攻击速度 +15%", "speed"),
    "armor": ("铁壁", "全队受到伤害 -10%", "armor"),
    "regen": ("再生", "全队每秒回复 1.2% 最大生命", "regen"),
    "start_mp": ("先手", "每关开始时全队 MP 全满", "start_mp"),
    "extra_heal": ("圣愈", "每关结束额外回复 40% 最大生命", "extra_heal"),
    "revive": ("复苏", "复活一名阵亡队友（50% 生命）", "revive"),
}
BUFF_ORDER = ["attack", "hp", "speed", "armor", "regen", "start_mp", "extra_heal", "revive"]


# ===================== 存档 =====================
def _campaign_path():
    return str(PROJECT_ROOT / "campaign.json")


def load_campaign_progress():
    default = {"best_stage": 0, "clears": 0, "runs": 0}
    try:
        with open(_campaign_path(), "r", encoding="utf-8") as handle:
            data = json.load(handle)
        for key, value in default.items():
            data.setdefault(key, value)
        return data
    except (OSError, ValueError, TypeError):
        return dict(default)


def save_campaign_progress(progress):
    try:
        with open(_campaign_path(), "w", encoding="utf-8") as handle:
            json.dump(progress, handle, ensure_ascii=False, indent=2)
    except OSError:
        pass


def record_stage_clear(stage_index):
    """stage_index 为 1 基关卡号。"""
    progress = load_campaign_progress()
    if stage_index > int(progress.get("best_stage", 0)):
        progress["best_stage"] = stage_index
    if stage_index >= CAMPAIGN_STAGES:
        progress["clears"] = int(progress.get("clears", 0)) + 1
    save_campaign_progress(progress)
    return progress


# ===================== 关卡生成 =====================
def stage_enemy_count(stage_index):
    if stage_index in CAMPAIGN_ELITE_STAGES:
        return len(CAMPAIGN_ELITE_STAGES[stage_index])
    if stage_index <= 1:
        return 1
    if stage_index <= 4:
        return stage_index
    if stage_index >= CAMPAIGN_STAGES:
        return 4
    return 3


def build_stage_enemies(stage_index, rng=None):
    """生成某一关（1 基）的敌方阵容。"""
    rng = rng or random
    if stage_index in CAMPAIGN_ELITE_STAGES:
        return list(CAMPAIGN_ELITE_STAGES[stage_index])
    count = stage_enemy_count(stage_index)
    if stage_index <= 4:
        pool = CAMPAIGN_POOL_WEAK + CAMPAIGN_POOL_MID[:3]
    elif stage_index <= 8:
        pool = CAMPAIGN_POOL_MID + CAMPAIGN_POOL_STRONG[:4]
    else:
        pool = CAMPAIGN_POOL_STRONG[:6] + CAMPAIGN_POOL_MID[:6]
    picks = []
    while len(picks) < count:
        candidate = rng.choice(pool)
        if candidate not in picks:
            picks.append(candidate)
        elif len(picks) >= len(pool):
            picks.append(candidate)
    return picks[:count]


# ===================== 增益 =====================
def buff_stacks(buffs):
    stacks = {}
    for key in buffs:
        stacks[key] = stacks.get(key, 0) + 1
    return stacks


def available_buffs(buffs):
    """返回还可被选中的增益 key（同类最多 3 次）。"""
    stacks = buff_stacks(buffs)
    return [key for key in BUFF_ORDER if stacks.get(key, 0) < CAMPAIGN_BUFF_STACK_CAP]


def roll_buff_choices(buffs, rng=None, count=3):
    rng = rng or random
    pool = available_buffs(buffs)
    if not pool:
        return []
    return rng.sample(pool, min(count, len(pool)))


def apply_buffs(character, buffs, retry_bonus=0):
    """把已选增益应用到角色身上（重建角色后调用）。retry_bonus 为绝境成长层数。"""
    if retry_bonus:
        character.base_attack_damage = float(character.base_attack_damage) * (1.0 + CAMPAIGN_RETRY_BONUS * retry_bonus)
        character.max_hp = float(character.max_hp) * (1.0 + CAMPAIGN_RETRY_BONUS * retry_bonus)
        character.hp = character.max_hp
    stacks = buff_stacks(buffs)
    attack_n = stacks.get("attack", 0)
    hp_n = stacks.get("hp", 0)
    speed_n = stacks.get("speed", 0)
    armor_n = stacks.get("armor", 0)
    regen_n = stacks.get("regen", 0)
    if attack_n:
        character.base_attack_damage = float(character.base_attack_damage) * ((1.18) ** attack_n)
    if hp_n:
        base_max = float(character.max_hp)
        new_max = base_max * ((1.22) ** hp_n)
        ratio = (character.hp / base_max) if base_max > 0 else 1.0
        character.max_hp = new_max
        character.hp = max(1.0, new_max * ratio)
    if speed_n:
        character.base_attack_interval = max(
            0.15, float(character.base_attack_interval) / ((1.15) ** speed_n)
        )
    character.campaign_armor = min(0.60, 0.10 * armor_n)
    character.campaign_regen = 0.012 * regen_n
    return character


def stage_heal_ratio(buffs):
    stacks = buff_stacks(buffs)
    return CAMPAIGN_STAGE_HEAL + stacks.get("extra_heal", 0) * 0.40


# ===================== 队伍状态 =====================
def new_campaign_state(jobs, seed=None):
    return {
        "jobs": list(jobs),
        "stage": 1,
        "buffs": [],
        "hp": [None] * len(jobs),
        "mp": [0.0] * len(jobs),
        "max_hp": [0.0] * len(jobs),
        "dead": [False] * len(jobs),
        "seed": random.randrange(1 << 30) if seed is None else seed,
        "retry_bonus": 0,
        "elapsed": 0.0,
    }


def snapshot_party(state, characters):
    """战斗结束后按槽位记录队伍状态（血量 / MP / 阵亡 / 最大生命）。"""
    found = set()
    for character in characters:
        slot = getattr(character, "campaign_slot", None)
        if slot is None or slot >= len(state["jobs"]):
            continue
        found.add(slot)
        state["hp"][slot] = float(character.hp)
        state["mp"][slot] = float(character.mp)
        state["max_hp"][slot] = float(character.max_hp)
        state["dead"][slot] = False
    for slot in range(len(state["jobs"])):
        if slot not in found:
            state["dead"][slot] = True
            state["hp"][slot] = 0.0
            state["mp"][slot] = 0.0
    return state


def apply_stage_clear(state, characters):
    """通关结算：先按关卡治疗比例回血，再快照。"""
    ratio = stage_heal_ratio(state["buffs"])
    for character in characters:
        slot = getattr(character, "campaign_slot", None)
        if slot is None:
            continue
        character.hp = min(character.max_hp, character.hp + character.max_hp * ratio)
    return snapshot_party(state, characters)


def reset_party_for_retry(state):
    """失败重试本关：满血满蓝、清空阵亡标记，保留已选增益，并累加绝境成长。"""
    state["retry_bonus"] = int(state.get("retry_bonus", 0)) + 1
    for index in range(len(state["jobs"])):
        state["hp"][index] = None
        state["mp"][index] = 0.0
        state["dead"][index] = False
    return state


def prepare_party(state):
    """进入下一关前：处理阵亡复活（6C：以 30% 生命复活）。

    返回 (可上场索引列表, 本关被复苏复活的索引列表)。
    """
    revived = []
    if "revive" in state["buffs"]:
        for index, is_dead in enumerate(state["dead"]):
            if is_dead:
                state["dead"][index] = False
                state["hp"][index] = None  # 由 30% 规则在重建角色时决定
                state["buffs"].remove("revive")
                revived.append(index)
                break
    alive = [index for index, is_dead in enumerate(state["dead"]) if not is_dead]
    return alive, revived
