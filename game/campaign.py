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

from game.data import JOB_DEFS, PROJECT_ROOT, CHARACTER_DATA, POKEDEX_LOCALIZATION, JOB_RESISTANCE_PROFILES

CAMPAIGN_STAGES = 10
CAMPAIGN_TEAM_MAX = 5
CAMPAIGN_TEAM_START = 2            # 初始只能选 2 名角色
HERO_OFFER_KEY = "__hero__"        # 奖励中的「随机英雄」选项
CAMPAIGN_BUFF_STACK_CAP = 3
CAMPAIGN_STAGE_HEAL = 0.35           # 每关胜利后全队回复 35% 最大生命
CAMPAIGN_REVIVE_HP_RATIO = 0.30      # 阵亡角色下关以 30% 生命复活
CAMPAIGN_RETRY_BONUS = 0.08          # 每次重试：全队攻击与生命 +8%（绝境成长）
CAMPAIGN_STAGE_POWER = 0.07          # 每关敌人生命与攻击额外 +9%（随关卡线性成长）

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
    "pojun": ("破军", "全队攻击力 +15%，普攻额外 +10% 伤害", "attack"),
    "armor2": ("铁壁 II", "全队受到伤害 -12%", "armor"),
    "regen2": ("再生 II", "全队每秒回复 1.8% 最大生命", "regen"),
    "start_mp2": ("先手 II", "每关开始全队 MP 全满，且攻击力 +10%", "start_mp"),
    "shield_core": ("护盾核心", "每关开始全队获得 20% 最大生命的护盾", "shield"),
    "hunter": ("猎杀者", "每击杀 1 名敌人，全队回复 8% 最大生命", "hunter"),
    "arcane": ("秘法加速", "全队充能速度 +25%", "arcane"),
    "undying": ("不屈", "每场战斗每名角色免死 1 次", "undying"),
}
BUFF_ORDER = ["attack", "hp", "speed", "armor", "regen", "start_mp", "extra_heal", "revive",
              "pojun", "armor2", "regen2", "start_mp2", "shield_core", "hunter", "arcane", "undying"]


# ===== 双模式 =====
CAMPAIGN_MODE_NORMAL = "normal"
CAMPAIGN_MODE_ROGUELIKE = "roguelike"
CAMPAIGN_MODES = {
    CAMPAIGN_MODE_NORMAL: ("普通闯关", 10, "10 关标准流程，每关后三选一增益"),
    CAMPAIGN_MODE_ROGUELIKE: ("肉鸽闯关", 20, "20 关长线挑战，每关后可从藏品中取舍（有增益也有减益）"),
}
CAMPAIGN_RELIC_CHOICES = 3
CAMPAIGN_LAYER_SIZE = 5              # 每 5 关为一层，第 5/10/15/20 关为各层 BOSS 关

# ===== 藏品：有增益也有减益 =====
# key -> (名称, 增益说明, 减益说明, 效果字典)
# 效果键：attack / hp / taken / interval / move / heal / no_heal / stage_hp_cost
RELIC_DEFS = {
    "blood_dagger": ("嗜血匕首", "攻击力 +30%", "最大生命 -15%",
                     {"attack": 0.30, "hp": -0.15}),
    "glass_cannon": ("玻璃大炮", "攻击力 +50%", "受到伤害 +25%",
                     {"attack": 0.50, "taken": 0.25}),
    "thorn_armor": ("荆棘甲", "受到伤害 -18%", "攻击速度 -12%",
                    {"taken": -0.18, "interval": 0.12}),
    "wind_boots": ("疾风靴", "移动速度 +25%", "最大生命 -10%",
                   {"move": 0.25, "hp": -0.10}),
    "greedy_cup": ("贪婪之杯", "关卡治疗 +25%", "受到伤害 +12%",
                   {"heal": 0.25, "taken": 0.12}),
    "blood_rite": ("血祭石", "攻击力 +35%", "每关开始失去 15% 当前生命",
                   {"attack": 0.35, "stage_hp_cost": 0.15}),
    "sacrifice_mask": ("献祭面具", "攻击力 +60%", "无法被治疗",
                       {"attack": 0.60, "no_heal": 1}),
    "iron_will": ("钢铁意志", "受到伤害 -25%", "攻击速度 -18%",
                  {"taken": -0.25, "interval": 0.18}),
    "swift_blade": ("迅捷之刃", "攻击速度 +25%", "攻击力 -12%",
                    {"interval": -0.25, "attack": -0.12}),
    "giant_heart": ("巨人之心", "最大生命 +35%", "移动速度 -15%",
                    {"hp": 0.35, "move": -0.15}),
    "vampire_fang": ("吸血獠牙", "关卡治疗 +40%", "攻击力 -10%",
                     {"heal": 0.40, "attack": -0.10}),
    "chaos_orb": ("混沌宝珠", "攻击力 +25%、最大生命 +20%", "每关开始失去 10% 当前生命",
                  {"attack": 0.25, "hp": 0.20, "stage_hp_cost": 0.10}),
    "behemoth_force": ("巨兽之力", "攻击力 +40%", "攻击速度 -20%",
                       {"attack": 0.40, "interval": 0.20}),
    "blood_pact": ("血契", "最大生命 +40%", "攻击力 -15%",
                   {"hp": 0.40, "attack": -0.15}),
    "all_in": ("破釜沉舟", "攻击力 +45%", "受到伤害 +30%",
               {"attack": 0.45, "taken": 0.30}),
    "silent_pendulum": ("沉默钟摆", "攻击速度 +35%", "攻击力 -20%",
                        {"interval": -0.35, "attack": -0.20}),
    "greedy_eye": ("贪婪之眼", "关卡治疗 +50%", "攻击力 -12%",
                   {"heal": 0.50, "attack": -0.12}),
    "iron_curtain": ("铁幕", "受到伤害 -30%", "攻击速度 -22%",
                     {"taken": -0.30, "interval": 0.22}),
    "hourglass": ("时光沙漏", "每关开始 MP 全满", "最大生命 -15%",
                  {"start_mp": 1, "hp": -0.15}),
    "thorn_heart": ("荆棘之心", "反弹 20% 受到的伤害", "最大生命 -12%",
                    {"reflect": 0.20, "hp": -0.12}),
}
RELIC_ORDER = [
    "blood_dagger",
    "glass_cannon",
    "thorn_armor",
    "wind_boots",
    "greedy_cup",
    "blood_rite",
    "sacrifice_mask",
    "iron_will",
    "swift_blade",
    "giant_heart",
    "vampire_fang",
    "chaos_orb",
    "behemoth_force",
    "blood_pact",
    "all_in",
    "silent_pendulum",
    "greedy_eye",
    "iron_curtain",
    "hourglass",
    "thorn_heart",
]


def layer_of(stage_index):
    """关卡所属层数（1 基）。"""
    return (max(1, stage_index) - 1) // CAMPAIGN_LAYER_SIZE + 1


def stage_in_layer(stage_index):
    """该关在本层中的序号（1 基）。"""
    return (max(1, stage_index) - 1) % CAMPAIGN_LAYER_SIZE + 1


def is_layer_boss_stage(stage_index):
    """是否为某层的最后一关（BOSS 关）。"""
    return stage_in_layer(stage_index) == CAMPAIGN_LAYER_SIZE


def stage_label(stage_index):
    """形如「第 2 层 · 第 3/5 关」。"""
    return "第 %d 层 · 第 %d/%d 关" % (layer_of(stage_index), stage_in_layer(stage_index), CAMPAIGN_LAYER_SIZE)


def mode_stages(mode):
    return CAMPAIGN_MODES.get(mode, CAMPAIGN_MODES[CAMPAIGN_MODE_NORMAL])[1]


def relic_totals(relics):
    """把已持有藏品汇总成乘区。"""
    totals = {"attack": 1.0, "hp": 1.0, "taken": 1.0, "interval": 1.0,
              "move": 1.0, "heal": 0.0, "no_heal": 0, "stage_hp_cost": 0.0,
              "start_mp": 0, "reflect": 0.0}
    for key in relics:
        definition = RELIC_DEFS.get(key)
        if definition is None:
            continue
        effects = definition[3]
        totals["attack"] *= (1.0 + effects.get("attack", 0.0))
        totals["hp"] *= (1.0 + effects.get("hp", 0.0))
        totals["taken"] *= (1.0 + effects.get("taken", 0.0))
        totals["interval"] *= (1.0 + effects.get("interval", 0.0))
        totals["move"] *= (1.0 + effects.get("move", 0.0))
        totals["heal"] += effects.get("heal", 0.0)
        totals["no_heal"] = max(totals["no_heal"], effects.get("no_heal", 0))
        totals["stage_hp_cost"] += effects.get("stage_hp_cost", 0.0)
        totals["start_mp"] = max(totals["start_mp"], effects.get("start_mp", 0))
        totals["reflect"] += effects.get("reflect", 0.0)
    return totals


def roll_hero_offer(state, rng=None):
    """随机一个可加入队伍的英雄（不重复、排除隐藏单位）。"""
    rng = rng or random
    if len(state["jobs"]) >= CAMPAIGN_TEAM_MAX:
        return None
    pool = [
        job for job in JOB_DEFS
        if job not in state["jobs"] and not JOB_DEFS.get(job, {}).get("hidden")
    ]
    if not pool:
        return None
    return rng.choice(pool)


def add_hero_to_party(state, job):
    """把新英雄加入队伍（满血、无 MP、未阵亡）。"""
    if job is None or len(state["jobs"]) >= CAMPAIGN_TEAM_MAX:
        return False
    state["jobs"].append(job)
    state["hp"].append(None)
    state["mp"].append(0.0)
    state["max_hp"].append(0.0)
    state["dead"].append(False)
    return True


def roll_hero_offers(state, rng=None, count=3):
    """抽取 count 个不重复的可加入英雄；队伍满员时返回空列表。"""
    rng = rng or random
    if len(state["jobs"]) >= CAMPAIGN_TEAM_MAX:
        return []
    pool = [
        job for job in JOB_DEFS
        if job not in state["jobs"] and not JOB_DEFS.get(job, {}).get("hidden")
    ]
    if not pool:
        return []
    picks = rng.sample(pool, min(count, len(pool)))
    return [(HERO_OFFER_KEY, job) for job in picks]


def roll_reward_groups(state, mode, rng=None):
    """返回若干奖励分组，每组玩家各选 1 项。

    肉鸽：藏品 3 选 1 + 英雄 3 选 1 + 增益 2 选 1
    普通：增益 2 选 1 + 英雄 3 选 1
    """
    rng = rng or random
    groups = []
    upgrade_offer = roll_upgrade_offer(state, rng)
    if mode == CAMPAIGN_MODE_ROGUELIKE:
        relics = roll_relic_choices(state, rng, 3)
        if upgrade_offer is not None:
            relics = list(relics) + [upgrade_offer]
        if relics:
            groups.append(("藏品 · 4 选 1", relics))
        heroes = roll_hero_offers(state, rng, 3)
        if heroes:
            groups.append(("随机英雄 · 3 选 1", heroes))
        buffs = roll_buff_choices(state["buffs"], rng, 2)
        if buffs:
            groups.append(("增益 · 2 选 1", buffs))
    else:
        buffs = roll_buff_choices(state["buffs"], rng, 2)
        if upgrade_offer is not None:
            buffs = list(buffs) + [upgrade_offer]
        if buffs:
            groups.append(("增益 · 3 选 1", buffs))
        heroes = roll_hero_offers(state, rng, 3)
        if heroes:
            groups.append(("随机英雄 · 3 选 1", heroes))
    return groups


def roll_reward_choices(state, mode, rng=None, count=3):
    """每关奖励：藏品（肉鸽）/ 增益（普通）+ 一个「随机英雄」选项。"""
    rng = rng or random
    if mode == CAMPAIGN_MODE_ROGUELIKE:
        pool = roll_relic_choices(state, rng, count - 1)
    else:
        pool = roll_buff_choices(state["buffs"], rng, count - 1)
    hero = roll_hero_offer(state, rng)
    rewards = list(pool)
    if hero is not None:
        rewards.append((HERO_OFFER_KEY, hero))
    return rewards


def roll_relic_choices(state, rng=None, count=CAMPAIGN_RELIC_CHOICES):
    rng = rng or random
    owned = set(state.get("relics", []))
    pool = [key for key in RELIC_ORDER if key not in owned]
    if not pool:
        return []
    return rng.sample(pool, min(count, len(pool)))


# ===== 小兵与 BOSS =====
MINION_POOL = [
    "CampaignMinion_Assassin", "CampaignMinion_Warrior", "CampaignMinion_Archer",
    "CampaignMinion_Tank", "CampaignMinion_HeavyTank",
]
BOSS_POOL = [
    "CampaignBoss_BloodGladiator", "CampaignBoss_VoidWeaver", "CampaignBoss_MagmaColossus",
    "CampaignBoss_DeathBishop", "CampaignBoss_ShadowStalker", "CampaignBoss_GiantHead",
    "CampaignBoss_AbyssLord",
    "CampaignBoss_TwinSwordWraith",
]
# 三部件 BOSS：头部 + 双臂一起出场
GIANT_PARTS = ["CampaignBoss_GiantHead", "CampaignBoss_GiantArmLeft", "CampaignBoss_GiantArmRight"]
# 第 5 / 10 / 15 / 20 关为 BOSS 关（10 与 20 为大 BOSS）
# 每层最后一关的 BOSS（第 20 关为最终双 BOSS）
BOSS_STAGES = {
    5: ["CampaignBoss_BloodGladiator"],
    10: ["CampaignBoss_VoidWeaver"],
    15: ["CampaignBoss_MagmaColossus"],
    20: ["CampaignBoss_MagmaColossus", "CampaignBoss_BloodGladiator"],
}


# BOSS 机制明细（部署界面展示具体数值）
BOSS_MECHANIC_DETAIL = {
    "CampaignBoss_TwinSwordWraith": [
        "两条命：剑士相 7000 生命，血尽后进入残心复苏",
        "残心：无敌 10 秒，每秒回复 10% 生命并进入剑鬼相",
        "剑士相普攻 2 连击（每下 75% 攻击力）",
        "剑士相技能：无敌 1 秒蓄力后突进 640，路径命中 150% 攻击力",
        "剑鬼相：受伤 +40%，攻击力 +50%，普攻 3 连击（每下 70%）",
        "剑鬼相普攻 20% 概率追加攻击另一名我方",
        "剑鬼相技能：四角分身对角突进，路径命中 300% 攻击力，施法全程免伤",
    ],
    "CampaignBoss_AbyssLord": [
        "三阶段：100~66% 熔核 / 66~33% 虚缚 / 33~0% 终焉",
        "阶段转换时锁血并无敌 1.2 秒，同时全屏击退",
        "一相：每 5 秒震地，60 半径 120 伤害并眩晕 1 秒",
        "二相：移速降至 60 并获得 25% 减伤；每 8 秒牵引减速，每 12 秒召唤 2 个小兵",
        "三相：攻速 +50%、震地冷却减半，200 半径持续灼烧，自身每秒流失 1.2% 生命",
    ],
    "CampaignBoss_BloodGladiator": [
        "残血时攻击力与攻速最高提升到 ×2（血量越低越强）",
        "每秒自愈 1.5% 最大生命",
    ],
    "CampaignBoss_VoidWeaver": [
        "每 6 秒把 340 范围内的敌人拉向自己",
        "并施加 35% 减速，持续 2 秒",
    ],
    "CampaignBoss_MagmaColossus": [
        "每 4 秒对周身 120 范围造成 55 点范围伤害",
        "受到的伤害降低 20%",
    ],
    "CampaignBoss_DeathBishop": [
        "每 10 秒召唤 2 名骷髅小兵（场上上限 6 名）",
        "血量低于 50% 时每秒回复 2% 最大生命，召唤间隔减半为 5 秒",
    ],
    "CampaignBoss_ShadowStalker": [
        "每 7 秒瞬移到血量最低的敌人身旁，打出双倍普攻伤害",
        "发动影袭后获得 1 秒 30% 减伤",
    ],
}


# ===== 随机强化奖励 =====
UPGRADE_OFFER_KEY = "__upgrade__"
UPGRADE_STATS = {
    "hp": ("生命", 0.12),
    "attack": ("攻击力", 0.12),
    "phys": ("物理抗性", 0.02),
    "spell": ("法术抗性", 0.02),
}


def apply_upgrade(state, slot, stat):
    """把一次随机强化记到某个槽位上（永久累积）。"""
    upgrades = state.setdefault("upgrades", [])
    while len(upgrades) <= slot:
        upgrades.append({})
    upgrades[slot][stat] = upgrades[slot].get(stat, 0.0) + UPGRADE_STATS[stat][1]
    return True


def apply_upgrades(character, upgrade_map):
    """把槽位强化应用到角色。"""
    if not upgrade_map:
        return character
    hp_bonus = upgrade_map.get("hp", 0.0)
    atk_bonus = upgrade_map.get("attack", 0.0)
    phys_bonus = upgrade_map.get("phys", 0.0)
    spell_bonus = upgrade_map.get("spell", 0.0)
    if hp_bonus:
        ratio = character.hp / max(1.0, character.max_hp)
        character.max_hp = float(character.max_hp) * (1.0 + hp_bonus)
        character.hp = max(1.0, character.max_hp * ratio)
    if atk_bonus:
        character.base_attack_damage = float(character.base_attack_damage) * (1.0 + atk_bonus)
    if phys_bonus:
        character.physical_resistance = float(getattr(character, "physical_resistance", 1.0)) * (1.0 - min(0.5, phys_bonus))
    if spell_bonus:
        character.spell_resistance = float(getattr(character, "spell_resistance", 1.0)) * (1.0 - min(0.5, spell_bonus))
    return character


def roll_upgrade_offer(state, rng=None, slots=None):
    """随机挑一名上场角色与一项属性，返回 (UPGRADE_OFFER_KEY, slot, stat)。"""
    rng = rng or random
    if slots is None:
        slots = [i for i, dead in enumerate(state["dead"]) if not dead]
    if not slots:
        return None
    slot = rng.choice(list(slots))
    stat = rng.choice(list(UPGRADE_STATS.keys()))
    return (UPGRADE_OFFER_KEY, slot, stat)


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
def stage_hero_count(stage_index):
    """敌方英雄数量：前 4 关为 0，之后逐步增加。"""
    if stage_index <= 4:
        return 0
    if stage_index <= 7:
        return 1
    if stage_index <= 11:
        return 2
    if stage_index <= 15:
        return 3
    return 4


def stage_enemy_count(stage_index):
    """每关敌人总数：小兵 + 敌方英雄。"""
    heroes = stage_hero_count(stage_index)
    boss_count = len(BOSS_STAGES.get(stage_index, []))
    if boss_count:
        return boss_count + 2
    if heroes == 0:
        return min(2 + stage_index, 6)
    return heroes + (2 if stage_index < 12 else 3)


def stage_power_scale(stage_index):
    """敌人强度系数：生命与攻击随关卡线性提升。"""
    return 1.0 + CAMPAIGN_STAGE_POWER * max(0, stage_index - 1)


def get_bossdex_entries():
    """BOSS 图鉴条目：详细数值、机制明细与部件信息。"""
    entries = []
    for boss_key in BOSS_POOL:
        cfg = JOB_DEFS.get(boss_key, {})
        profile = JOB_RESISTANCE_PROFILES.get(boss_key, {})
        localized = POKEDEX_LOCALIZATION.get(boss_key, {})
        name = localized.get("name") or CHARACTER_DATA.get(boss_key, {}).get("name") or boss_key
        mechanics = list(BOSS_MECHANIC_DETAIL.get(boss_key, []))
        if not mechanics:
            desc = CHARACTER_DATA.get(boss_key, {}).get("skill_description", "")
            if desc:
                mechanics = [desc.replace("BOSS：", "")]
        parts = []
        if boss_key == "CampaignBoss_GiantHead":
            for arm_key in ("CampaignBoss_GiantArmLeft", "CampaignBoss_GiantArmRight"):
                arm_cfg = JOB_DEFS.get(arm_key, {})
                arm_loc = POKEDEX_LOCALIZATION.get(arm_key, {})
                parts.append({
                    "name": arm_loc.get("name") or CHARACTER_DATA.get(arm_key, {}).get("name", arm_key),
                    "hp": float(arm_cfg.get("max_hp", 0)),
                    "attack": float(arm_cfg.get("attack_damage", 0)),
                    "interval": float(arm_cfg.get("attack_interval", 1.0)),
                    "speed": float(arm_cfg.get("move_speed", 0.0)),
                })
        entries.append({
            "key": boss_key,
            "name": name,
            "hp": float(cfg.get("max_hp", 0)),
            "attack": float(cfg.get("attack_damage", 0)),
            "interval": float(cfg.get("attack_interval", 1.0)),
            "speed": float(cfg.get("move_speed", 0.0)),
            "attack_range": float(cfg.get("attack_range", 0.0)),
            "attack_type": cfg.get("attack_type", "melee"),
            "phys": float(profile.get("physical_resistance", 1.0)),
            "spell": float(profile.get("spell_resistance", 1.0)),
            "radius_scale": float(cfg.get("radius_scale", 1.0)),
            "mechanics": mechanics,
            "parts": parts,
        })
    return entries


def build_stage_enemies(stage_index, rng=None, boss_plan=None):
    """前 4 关纯小兵；第 5 关起混入敌方英雄并逐步增多。"""
    rng = rng or random
    heroes = stage_hero_count(stage_index)
    picks = []
    plan = boss_plan or []
    if stage_index in BOSS_STAGES:
        layer = layer_of(stage_index)
        if plan and layer - 1 < len(plan):
            chosen_boss = plan[layer - 1]
        else:
            chosen_boss = BOSS_STAGES[stage_index][0]
        if chosen_boss == "CampaignBoss_GiantHead":
            return list(GIANT_PARTS)
        picks.append(chosen_boss)
    if heroes > 0 and not picks:
        pool = CAMPAIGN_POOL_WEAK if stage_index <= 7 else (
            CAMPAIGN_POOL_MID if stage_index <= 12 else CAMPAIGN_POOL_STRONG
        )
        pool = [job for job in pool if job in JOB_DEFS]
        boss_count = len(BOSS_STAGES.get(stage_index, []))
        while len(picks) < heroes + boss_count and pool:
            candidate = rng.choice(pool)
            if candidate not in picks or len(picks) >= len(pool) + boss_count:
                picks.append(candidate)
    if stage_index <= 2:
        minion_pool = MINION_POOL[:3]
    elif stage_index <= 8:
        minion_pool = MINION_POOL
    else:
        minion_pool = MINION_POOL[2:] + MINION_POOL[:2]
    while len(picks) < stage_enemy_count(stage_index):
        picks.append(rng.choice(minion_pool))
    return picks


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


def apply_buffs(character, buffs, retry_bonus=0, relics=None):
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
    # 藏品乘区（增益与减益同时生效）
    totals = relic_totals(relics or [])
    if totals["attack"] != 1.0:
        character.base_attack_damage = float(character.base_attack_damage) * totals["attack"]
    if totals["hp"] != 1.0:
        base_max = float(character.max_hp)
        ratio = (character.hp / base_max) if base_max > 0 else 1.0
        character.max_hp = max(1.0, base_max * totals["hp"])
        character.hp = max(1.0, character.max_hp * ratio)
    if totals["interval"] != 1.0:
        character.base_attack_interval = max(0.12, float(character.base_attack_interval) * totals["interval"])
    if totals["move"] != 1.0:
        character.base_move_speed = getattr(character, "base_move_speed", None) or getattr(character, "move_speed", 0.0)
        try:
            character.move_speed = float(getattr(character, "move_speed", 0.0)) * totals["move"]
        except (TypeError, ValueError):
            pass
    armor2_n = stacks.get("armor2", 0)
    regen2_n = stacks.get("regen2", 0)
    pojun_n = stacks.get("pojun", 0)
    start_mp2_n = stacks.get("start_mp2", 0)
    shield_n = stacks.get("shield_core", 0)
    hunter_n = stacks.get("hunter", 0)
    arcane_n = stacks.get("arcane", 0)
    undying_n = stacks.get("undying", 0)
    if pojun_n:
        character.base_attack_damage = float(character.base_attack_damage) * (1.15 ** pojun_n)
        character.campaign_basic_bonus = 0.10 * pojun_n
    if start_mp2_n:
        character.base_attack_damage = float(character.base_attack_damage) * (1.10 ** start_mp2_n)
    armor_bonus = 0.12 * armor2_n
    relic_armor = 0.0
    if totals["taken"] < 1.0:
        relic_armor = 1.0 - totals["taken"]
    character.campaign_armor = min(0.85, 0.10 * armor_n + armor_bonus + relic_armor)
    character.campaign_regen = 0.012 * regen_n + 0.018 * regen2_n
    character.campaign_no_heal = bool(totals["no_heal"])
    character.campaign_start_shield = 0.20 * shield_n
    character.campaign_kill_heal = 0.08 * hunter_n
    character.campaign_undying = 1 if undying_n else 0
    character.campaign_reflect = totals["reflect"]
    if arcane_n:
        # config 是共享的 JOB_DEFS 字典，必须复制后再改，避免污染全局
        try:
            cfg = dict(character.config)
            cfg["mp_rate"] = float(cfg.get("mp_rate", 0.0)) * (1.25 ** arcane_n)
            character.config = cfg
        except (TypeError, ValueError):
            pass
    if (start_mp2_n or totals["start_mp"]) and hasattr(character, "mp"):
        character.campaign_start_mp_full = True
    return character


def stage_heal_ratio(buffs, relics=None):
    stacks = buff_stacks(buffs)
    base = CAMPAIGN_STAGE_HEAL + stacks.get("extra_heal", 0) * 0.40
    return base + relic_totals(relics or [])["heal"]


# ===================== 队伍状态 =====================
def new_campaign_state(jobs, seed=None):
    _seed = random.randrange(1 << 30) if seed is None else seed
    _plan_rng = random.Random(_seed ^ 0x5F3759DF)
    boss_plan = _plan_rng.sample(BOSS_POOL, min(4, len(BOSS_POOL)))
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
        "mode": CAMPAIGN_MODE_NORMAL,
        "relics": [],
        "positions": None,
        "boss_plan": boss_plan,
        "upgrades": [],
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
    ratio = stage_heal_ratio(state["buffs"], state.get("relics"))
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
