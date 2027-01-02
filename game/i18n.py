# -*- coding: utf-8 -*-
"""中英文语言层：全局语言状态 + 文案表 + t() 取词函数。

设计约定：
- 文案 key 统一用 "区域.名称" 形式，例如 "menu.start"。
- 缺失英文时回退中文，缺失中文时回退 key 本身，保证永不抛错。
- 语言写入 settings.json 的 "language" 字段，启动时由 data.load_settings 应用。
"""

LANGUAGE = "zh"

TEXTS = {
    # ===== 主菜单 =====
    "menu.title": {"zh": "圆环斗场", "en": "CIRCLE ARENA"},
    "menu.subtitle": {"zh": "自动对战竞技场 · 百余名角色混战", "en": "Auto-battler arena · 160+ characters"},
    "menu.player_count": {"zh": "参赛人数: {}", "en": "Players: {}"},
    "menu.player_range": {"zh": "最少 1 人，最多 20 人", "en": "1 to 20 players"},
    "menu.start": {"zh": "死斗战", "en": "DEATHMATCH"},
    "menu.pokedex": {"zh": "图鉴", "en": "Codex"},
    "menu.duel": {"zh": "擂台模式", "en": "Duel"},
    "menu.random_duel": {"zh": "随机擂台", "en": "Random Duel"},
    "menu.effects": {"zh": "效果图鉴", "en": "Effects"},
    "menu.ban": {"zh": "禁用角色 ({}/{})", "en": "Ban ({}/{})"},
    "menu.faction": {"zh": "阵营图鉴", "en": "Factions"},
    "menu.win_rate": {"zh": "胜率", "en": "Win Rate"},
    "menu.campaign": {"zh": "闯关模式", "en": "Campaign"},
    "menu.ban_count": {"zh": "禁用 {}/3", "en": "Ban {}/3"},
    "menu.settings": {"zh": "设置", "en": "Settings"},
    "menu.weapon_drops": {"zh": "关闭定时武器掉落", "en": "Disable timed weapon drops"},
    "menu.footer": {
        "zh": "已收录 {} 名角色 · 圆环斗场 v0.9.5.138",
        "en": "{} characters · Circle Arena v0.9.5.138",
    },
    "menu.keyboard_hint": {"zh": "方向键 / Tab 选择 · Enter 确认", "en": "Arrows / Tab to move · Enter to confirm"},
    "menu.language": {"zh": "EN", "en": "中文"},
    # ===== 通用 =====
    "common.return": {"zh": "返回主菜单", "en": "Back to Menu"},
    "common.back": {"zh": "返回", "en": "Back"},
    "common.confirm": {"zh": "确定", "en": "Confirm"},
    "common.cancel": {"zh": "取消", "en": "Cancel"},
    # ===== 图鉴 =====
    "pokedex.title": {"zh": "角色图鉴", "en": "Character Codex"},
    "pokedex.collected": {"zh": "已收录 {} / {}", "en": "Collected {} / {}"},
    "pokedex.search": {"zh": "搜索角色名…", "en": "Search name..."},
    "pokedex.category": {"zh": "定位", "en": "Role"},
    "pokedex.stat.max_hp": {"zh": "最大生命", "en": "Max HP"},
    "pokedex.stat.move_speed": {"zh": "移动速度", "en": "Move Speed"},
    "pokedex.stat.attack_type": {"zh": "攻击类型", "en": "Attack Type"},
    "pokedex.stat.attack_range": {"zh": "攻击距离", "en": "Range"},
    "pokedex.stat.attack_damage": {"zh": "攻击力", "en": "Attack"},
    "pokedex.stat.attack_interval": {"zh": "攻速", "en": "Attack Interval"},
    "pokedex.stat.attack_tag": {"zh": "伤害类型", "en": "Damage Type"},
    "pokedex.stat.attack_repeat": {"zh": "连击次数", "en": "Hits per Attack"},
    "pokedex.stat.physical_resistance": {"zh": "物理抵抗", "en": "Physical Resist"},
    "pokedex.stat.spell_resistance": {"zh": "法术抵抗", "en": "Spell Resist"},
    "pokedex.stat.hp_regen": {"zh": "生命回复", "en": "HP Regen"},
    "pokedex.stat.mp_charge": {"zh": "充能方式", "en": "MP Charge"},
    "pokedex.skill": {"zh": "技能描述", "en": "Skill"},
    "pokedex.passive": {"zh": "专属被动", "en": "Passive"},
    "pokedex.melee": {"zh": "近战", "en": "Melee"},
    "pokedex.ranged": {"zh": "远程", "en": "Ranged"},
    # ===== 效果图鉴 =====
    "effects.title": {"zh": "效果图鉴", "en": "Effect Codex"},
    "effects.category": {"zh": "标签分类", "en": "Category"},
    "effects.tags": {"zh": "效果标签", "en": "Tags"},
    "effects.sources": {"zh": "来源角色", "en": "Sources"},
    "effects.description": {"zh": "效果说明", "en": "Description"},
    # ===== 阵营图鉴 =====
    "faction.title": {"zh": "阵营图鉴", "en": "Faction Codex"},
    "faction.condition": {
        "zh": "羁绊条件：同队同阵营 ≥2 人激活一阶，≥3 人激活二阶",
        "en": "Bond: 2+ allies of the same faction unlock Tier 1, 3+ unlock Tier 2",
    },
    "faction.tier1": {"zh": "一阶（2 人）", "en": "Tier 1 (2)"},
    "faction.tier2": {"zh": "二阶（3 人）", "en": "Tier 2 (3)"},
    "faction.special": {"zh": "特殊机制", "en": "Special"},
    "faction.members": {"zh": "成员（{}）", "en": "Members ({})"},
    "category.damage": {"zh": "输出", "en": "Damage"},
    "category.support": {"zh": "辅助", "en": "Support"},
    "category.tank": {"zh": "坦克", "en": "Tank"},
    "category.damage.short": {"zh": "输出", "en": "DMG"},
    "category.support.short": {"zh": "辅助", "en": "SUP"},
    "category.tank.short": {"zh": "坦克", "en": "TNK"},
    "pokedex.single_hit": {"zh": "单次", "en": "Single"},
    "pokedex.tag.melee_phys": {"zh": "近物", "en": "Melee Phys"},
    "pokedex.tag.melee_spell": {"zh": "近法", "en": "Melee Spell"},
    "pokedex.tag.melee_true": {"zh": "近真", "en": "Melee True"},
    "pokedex.tag.melee_mix": {"zh": "近混", "en": "Melee Mix"},
    "pokedex.tag.melee": {"zh": "近", "en": "Melee"},
    "pokedex.tag.ranged_phys": {"zh": "远物", "en": "Ranged Phys"},
    "pokedex.tag.ranged_spell": {"zh": "远法", "en": "Ranged Spell"},
    "pokedex.tag.ranged_true": {"zh": "远真", "en": "Ranged True"},
    "pokedex.tag.ranged_mix": {"zh": "远混", "en": "Ranged Mix"},
    "pokedex.tag.ranged": {"zh": "远", "en": "Ranged"},
    "unit.sec_per_hit": {"zh": "秒/次", "en": "s/hit"},
    "unit.hp_per_sec": {"zh": "点/秒", "en": "HP/s"},
    "faction.count": {"zh": "{} 名成员", "en": "{} members"},
}


def get_language():
    return LANGUAGE


def is_english():
    return LANGUAGE == "en"


def set_language(language):
    global LANGUAGE
    LANGUAGE = "en" if str(language).lower().startswith("en") else "zh"
    return LANGUAGE


def toggle_language():
    return set_language("zh" if is_english() else "en")


def t(key, *args):
    """取词：按当前语言返回文案，支持 {} 占位符顺序填充。"""
    entry = TEXTS.get(key)
    if entry is None:
        return key
    text = entry.get(LANGUAGE) or entry.get("zh") or key
    if args:
        try:
            return text.format(*args)
        except (IndexError, KeyError, ValueError):
            return text
    return text
