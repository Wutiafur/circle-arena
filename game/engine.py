# -*- coding: utf-8 -*-
"""战斗核心：目标选择 / 特效实体 / 技能分派。

与 character.py 相互引用（isinstance / 构造），由 character.py 底部导入本模块解环。
"""
import math
import random

import pygame

from game.data import *
from game.utils import *
from game.drawing import *
from game.character import Character, notify_bullet_used

def get_living_characters(game_state):
    return [character for character in game_state["characters"] if character.alive]


def get_living_main_characters(game_state):
    return [character for character in game_state["characters"] if character.alive and getattr(character, "is_main_character", True)]


def get_targetables(game_state):
    targetables = []
    for character in game_state["characters"]:
        if character.alive and getattr(character, "design_untargetable_timer", 0.0) <= 0 and not getattr(character, "design_banished", False) and getattr(character, "design_sparrow_host_id", None) is None:
            targetables.append(character)
    for decoy in game_state["decoys"]:
        if decoy.alive:
            targetables.append(decoy)
    for summon in game_state["summons"]:
        if summon.alive:
            targetables.append(summon)
    for summon in game_state.get("design_summons", []):
        if summon.alive:
            targetables.append(summon)
    for totem in game_state.get("totems", []):
        if totem.alive:
            targetables.append(totem)
    for banner in game_state.get("banners", []):
        if banner.alive:
            targetables.append(banner)
    return targetables


class _TargetableProps:
    """非角色「可被选为目标」实体（诱饵/召唤物/图腾/旗帜）的宽容属性兜底。

    get_targetables 会混入这些非角色实体，而技能/普攻代码可能访问 Character
    专属属性（design_* / id），此前会抛 AttributeError 崩溃。这里统一兜底：
      - id          -> None（表示非角色、无角色编号）
      - design_*    -> 按后缀返回 None/False/[]/0.0（等效"未施加该状态"）
    注意：__getattr__ 仅在属性未定义时被调用，不影响真实属性与 take_damage 等方法。
    """
    def __getattr__(self, name):
        if name == "id":
            return None
        if not name.startswith("design_"):
            raise AttributeError(name)
        if name.endswith(("_owner_id", "_target_id", "_source", "_target")):
            return None
        if name.endswith(("_marked", "_flag", "_locked")):
            return False
        if name.endswith("_effects"):
            return []
        return 0.0


def select_nearest_enemy(character, characters):
    nearest = None
    nearest_distance_sq = float("inf")
    for other in characters:
        if not other.alive or other.owner_id == character.owner_id or getattr(other, "design_banished", False):
            continue
        distance_sq = (other.pos - character.pos).length_squared()
        if distance_sq < nearest_distance_sq:
            nearest_distance_sq = distance_sq
            nearest = other
    return nearest


def select_lowest_hp_enemy(character, characters):
    enemies = [other for other in characters if other.alive and other.owner_id != character.owner_id and not getattr(other, "design_banished", False)]
    if not enemies:
        return None
    return min(enemies, key=lambda other: (other.hp, (other.pos - character.pos).length_squared()))


def select_farthest_enemy(character, characters):
    enemies = [other for other in characters if other.alive and other.owner_id != character.owner_id and not getattr(other, "design_banished", False)]
    if not enemies:
        return None
    return max(enemies, key=lambda other: (other.pos - character.pos).length_squared())


def select_highest_hp_enemy(character, characters):
    enemies = [other for other in characters if other.alive and other.owner_id != character.owner_id and not getattr(other, "design_banished", False)]
    if not enemies:
        return None
    return max(enemies, key=lambda other: (other.hp, -(other.pos - character.pos).length_squared()))


def select_nearest_targetable(unit, game_state):
    nearest = None
    nearest_score = float("inf")
    for target in get_targetables(game_state):
        if target.owner_id == unit.owner_id or target is unit:
            continue
        base_distance_sq = (target.pos - unit.pos).length_squared()
        score = base_distance_sq * (0.72 if getattr(target, "is_decoy", False) else 1.0)
        if score < nearest_score:
            nearest_score = score
            nearest = target
    return nearest


def trigger_interrupt_break(target, game_state=None, ratio=1.0):
    """遮断引爆：令目标混乱阈值（遮断条）立刻前移与当前遮断强度相同的数值。

    ratio 可提供额外倍率（如保存神域对敌方 +10% → 1.1）。前移后若遮断条 ≥ 当前生命值，
    由 apply_interrupt_ticks 在下一帧结算触发爆发（由调用方主动调也立即校验）。
    修筑师【崩塌反震】：引爆时若场上有同队修筑师存活，对目标追加
    前移量 30% 的真实伤害（向下取整、最多 20）。
    """
    if target is None or not getattr(target, "alive", False) or not hasattr(target, "design_interrupt_bar"):
        return 0.0
    if game_state is not None and any(
        c.alive
        and getattr(c, "job_name", None) == HAMMERMAN_JOB_NAME
        and c.owner_id != getattr(target, "owner_id", None)
        for c in game_state.get("characters", [])
    ):
        ratio *= 1.0 + SANCTUARY_INTERRUPT_BOOST
    potency = float(getattr(target, "design_interrupt_potency", 0.0))
    target.design_interrupt_bar += potency * ratio
    # 崩塌反震：引爆命中时若同队有存活修筑师 → 真伤
    if game_state is not None and potency > 0:
        builder_present = False
        for c in game_state.get("characters", []):
            if c.alive and getattr(c, "job_name", None) == BUILDER_JOB_NAME and c.owner_id != getattr(target, "owner_id", None):
                builder_present = True
                break
        if builder_present:
            rumble = min(BUILDER_RUMBLE_TRUE_CAP, int((potency * ratio) * BUILDER_RUMBLE_TRUE_RATIO))
            if rumble >= 1 and hasattr(target, "take_damage"):
                source = next((c for c in game_state.get("characters", []) if c.alive and c.job_name == BUILDER_JOB_NAME and c.owner_id != getattr(target, "owner_id", None)), None)
                target.take_damage(float(rumble), source=source, damage_type="true_builder_rumble", game_state=game_state)
    return potency * ratio


def select_random_targetable(unit, game_state):
    targets = [target for target in get_targetables(game_state) if target.owner_id != unit.owner_id and target is not unit]
    if not targets:
        return None
    return random.choice(targets)


def apply_aoe_damage(center, radius, amount, owner_id, game_state, source=None, damage_type="skill", count_on_damage_dealt=True):
    hits = 0
    for target in get_targetables(game_state):
        if not target.alive or target.owner_id == owner_id:
            continue
        if (target.pos - center).length() <= radius + getattr(target, "radius", 0):
            if isinstance(target, Character):
                dealt = target.take_damage(
                    amount,
                    source=source,
                    damage_type=damage_type,
                    game_state=game_state,
                    count_on_damage_dealt=count_on_damage_dealt,
                )
            else:
                dealt = target.take_damage(amount, source=source, damage_type=damage_type, game_state=game_state)
            if dealt > 0:
                hits += 1
    return hits


def apply_cone_damage(
    origin,
    direction,
    max_distance,
    half_angle_degrees,
    amount,
    owner_id,
    game_state,
    source=None,
    damage_type="skill",
    count_on_damage_dealt=True,
):
    hits = 0
    if direction.length_squared() == 0:
        return 0
    forward = direction.normalize()
    angle_limit = math.cos(math.radians(half_angle_degrees))
    for target in get_targetables(game_state):
        if not target.alive or target.owner_id == owner_id:
            continue
        offset = target.pos - origin
        distance = offset.length()
        if distance > max_distance + getattr(target, "radius", 0):
            continue
        if distance == 0:
            if isinstance(target, Character):
                dealt = target.take_damage(
                    amount,
                    source=source,
                    damage_type=damage_type,
                    game_state=game_state,
                    count_on_damage_dealt=count_on_damage_dealt,
                )
            else:
                dealt = target.take_damage(amount, source=source, damage_type=damage_type, game_state=game_state)
        else:
            facing = offset.normalize().dot(forward)
            if facing < angle_limit:
                continue
            if isinstance(target, Character):
                dealt = target.take_damage(
                    amount,
                    source=source,
                    damage_type=damage_type,
                    game_state=game_state,
                    count_on_damage_dealt=count_on_damage_dealt,
                )
            else:
                dealt = target.take_damage(amount, source=source, damage_type=damage_type, game_state=game_state)
        if dealt > 0:
            hits += 1
    return hits


def apply_segment_damage(
    start,
    end,
    width,
    amount,
    owner_id,
    game_state,
    source=None,
    damage_type="skill",
    count_on_damage_dealt=True,
):
    hits = 0
    for target in get_targetables(game_state):
        if not target.alive or target.owner_id == owner_id:
            continue
        if distance_point_to_segment(target.pos, start, end) <= width + getattr(target, "radius", 0):
            if isinstance(target, Character):
                dealt = target.take_damage(
                    amount,
                    source=source,
                    damage_type=damage_type,
                    game_state=game_state,
                    count_on_damage_dealt=count_on_damage_dealt,
                )
            else:
                dealt = target.take_damage(amount, source=source, damage_type=damage_type, game_state=game_state)
            if dealt > 0:
                hits += 1
    return hits


def collect_targets_in_cone(origin, direction, max_distance, half_angle_degrees, owner_id, game_state):
    targets = []
    if direction.length_squared() == 0:
        return targets
    forward = direction.normalize()
    angle_limit = math.cos(math.radians(half_angle_degrees))
    for target in get_targetables(game_state):
        if not target.alive or target.owner_id == owner_id:
            continue
        offset = target.pos - origin
        distance = offset.length()
        if distance > max_distance + getattr(target, "radius", 0):
            continue
        if distance == 0 or offset.normalize().dot(forward) >= angle_limit:
            targets.append(target)
    return targets


def has_living_design_summon(game_state, owner_id, summon_type):
    return any(
        summon.alive and summon.owner_id == owner_id and getattr(summon, "summon_type", None) == summon_type
        for summon in game_state.get("design_summons", [])
    )


def trigger_screen_shake(game_state, magnitude, duration=SCREEN_SHAKE_DURATION):
    game_state["shake_timer"] = max(game_state["shake_timer"], duration)
    game_state["shake_magnitude"] = max(game_state["shake_magnitude"], magnitude)


def get_active_equilibrium_arbiter(game_state, exclude_owner_id=None):
    if game_state is None:
        return None
    for character in game_state.get("characters", []):
        if (
            character.alive
            and character.job_name == EQUILIBRIUM_JOB_NAME
            and character.owner_id != exclude_owner_id
        ):
            return character
    return None


def spawn_damage_text(game_state, target, amount, damage_kind=None, is_true_damage=False, text=None, color=None, crit=False):
    if game_state is None or target is None:
        return
    offset = pygame.Vector2(0, -getattr(target, "radius", CHARACTER_RADIUS) - 10)
    new_pos = target.pos + offset
    merge_window = 0.15
    for existing in reversed(game_state["damage_texts"][-6:]):
        if existing.alive and (DAMAGE_TEXT_DURATION - existing.lifetime) < merge_window:
            if (existing.pos - new_pos).length() < 16.0:
                existing.add_amount(amount, text=text, crit=crit)
                return
    game_state["damage_texts"].append(
        DamageText(
            new_pos,
            amount,
            damage_kind=damage_kind,
            is_true_damage=is_true_damage,
            text=text,
            color=color,
            crit=crit,
        )
    )


def apply_equilibrium_field_damage(game_state, source_character, exclude_target=None):
    if game_state is None or source_character is None:
        return
    if not getattr(source_character, "is_equilibrium_arbiter", lambda: False)():
        return
    source_character.trigger_equilibrium_reaper(game_state, exclude_target)


def handle_equilibrium_thresholds(target, pre_damage_hp, source_character, game_state, ignore_equilibrium_thresholds=False):
    if ignore_equilibrium_thresholds or game_state is None or not hasattr(target, "hp") or not hasattr(target, "max_hp"):
        return
    if source_character is None or not getattr(source_character, "alive", False):
        return
    if not getattr(source_character, "is_equilibrium_arbiter", lambda: False)():
        return
    if target.owner_id == source_character.owner_id:
        return
    pending = getattr(source_character, "_equilibrium_defer_thresholds", None)
    if pending is not None:
        pending.append((target, float(pre_damage_hp)))
        return
    threshold_flags = getattr(target, "equilibrium_thresholds_triggered", None)
    if threshold_flags is None:
        threshold_flags = set()
        setattr(target, "equilibrium_thresholds_triggered", threshold_flags)
    crossed_thresholds = []
    for threshold_ratio in EQUILIBRIUM_THRESHOLD_RATIOS:
        if threshold_ratio in threshold_flags:
            continue
        threshold_hp = float(target.max_hp) * threshold_ratio
        if pre_damage_hp > threshold_hp and target.hp <= threshold_hp:
            crossed_thresholds.append(threshold_ratio)
    if not crossed_thresholds:
        return
    # 同一次伤害跨越多个阈限时，只按最低（最致命）的阈限触发一次。
    threshold_ratio = min(crossed_thresholds)
    threshold_flags.add(threshold_ratio)
    arbiter = source_character
    mark_stacks = 0
    if getattr(target, "equilibrium_mark_timer", 0.0) > 0:
        mark_stacks = max(0, int(getattr(target, "equilibrium_mark_stacks", 0)))
    else:
        target.equilibrium_mark_stacks = 0
    absolute_active = getattr(target, "equilibrium_absolute_timer", 0.0) > 0
    forced_rejudge = mark_stacks > 0 or absolute_active
    if forced_rejudge:
        rejudge = True
    else:
        rejudge = random.random() < EQUILIBRIUM_REJUDGE_CHANCE
    attack = float(arbiter.base_attack_damage)
    threshold_ratio_damage = (
        EQUILIBRIUM_EXECUTE_JUDGMENT_RATIO
        if threshold_ratio <= 0.25
        else EQUILIBRIUM_BASE_JUDGMENT_RATIO
    )
    judgment_damage = attack * threshold_ratio_damage
    if rejudge:
        judgment_damage *= EQUILIBRIUM_REJUDGE_MULTIPLIER
    if mark_stacks > 0:
        judgment_damage += (
            attack * EQUILIBRIUM_MARK_BONUS_RATIO * mark_stacks
        )
        target.equilibrium_mark_stacks = 0
        target.equilibrium_mark_timer = 0.0
    judgment_damage = float(math.floor(judgment_damage))
    if judgment_damage > 0:
        target.take_damage(
            judgment_damage,
            source=arbiter,
            damage_type="true_equilibrium_judgment",
            game_state=game_state,
        )
    # 判定失败：本次基础审判仍结算，随后附加1层印记（4秒，最多2层）。
    if not rejudge and getattr(target, "alive", False):
        if hasattr(target, "apply_equilibrium_mark"):
            target.apply_equilibrium_mark(EQUILIBRIUM_MARK_DURATION, 1)


DAMAGE_TEXT_CRIT_THRESHOLD = 40.0
SKILL_PRECAST_DURATION = 0.4
HEAL_TEXT_COLOR = (110, 230, 150)


class DamageText:
    def __init__(self, pos, amount, damage_kind=None, is_true_damage=False, text=None, color=None, crit=False):
        self.pos = pygame.Vector2(pos)
        self.amount = max(1, int(round(amount)))
        self.text = text if text is not None else f"-{self.amount}"
        self.color = color if color is not None else get_damage_text_color(damage_kind, is_true_damage)
        self.crit = crit
        self.lifetime = DAMAGE_TEXT_DURATION
        self.alive = True

    def add_amount(self, amount, text=None, crit=False):
        self.amount += max(1, int(round(amount)))
        self.text = text if text is not None else f"-{self.amount}"
        if crit:
            self.crit = True
        self.lifetime = DAMAGE_TEXT_DURATION

    def update(self, dt):
        self.pos.y -= 32 * dt
        self.lifetime -= dt
        if self.lifetime <= 0:
            self.alive = False

    def draw(self, surface, font):
        alpha = int(255 * clamp(self.lifetime / DAMAGE_TEXT_DURATION, 0.0, 1.0))
        if self.crit:
            age = DAMAGE_TEXT_DURATION - self.lifetime
            scale = 1.7 - 0.7 * clamp(age / 0.10, 0.0, 1.0)
            text_surface = font.render(self.text, True, (255, 224, 120))
            text_surface.set_alpha(alpha)
            w, h = text_surface.get_size()
            scaled_size = (max(1, int(w * scale)), max(1, int(h * scale)))
            glow_surface = pygame.transform.smoothscale(font.render(self.text, True, (255, 170, 40)), scaled_size)
            glow_surface.set_alpha(max(0, alpha // 2))
            text_surface = pygame.transform.smoothscale(text_surface, scaled_size)
            center = (round(self.pos.x), round(self.pos.y))
            surface.blit(glow_surface, glow_surface.get_rect(center=(center[0] + 1, center[1] + 2)))
            surface.blit(text_surface, text_surface.get_rect(center=center))
            return
        text = font.render(self.text, True, self.color)
        text.set_alpha(alpha)
        surface.blit(text, text.get_rect(center=(round(self.pos.x), round(self.pos.y))))


class AttackImpactEffect:
    def __init__(self, pos, color, radius=14, thickness=3, lifetime=0.16, burst_count=6):
        self.pos = pygame.Vector2(pos)
        self.color = color
        self.radius = radius
        self.thickness = thickness
        self.lifetime = lifetime
        self.total_lifetime = lifetime
        self.burst_count = burst_count
        self.alive = True

    def update(self, dt):
        self.lifetime -= dt
        if self.lifetime <= 0:
            self.alive = False

    def draw(self, surface):
        progress = 1.0 - clamp(self.lifetime / self.total_lifetime, 0.0, 1.0)
        alpha = int(255 * clamp(self.lifetime / self.total_lifetime, 0.0, 1.0))
        center = (round(self.pos.x), round(self.pos.y))
        overlay = pygame.Surface((self.radius * 5, self.radius * 5), pygame.SRCALPHA)
        overlay_center = (overlay.get_width() // 2, overlay.get_height() // 2)
        pulse_radius = self.radius + int(progress * self.radius * 1.35)
        ring_color = (*mix_color(self.color, (255, 255, 255), 0.24), alpha)
        core_color = (*self.color, max(48, alpha))
        pygame.draw.circle(overlay, ring_color, overlay_center, max(2, pulse_radius), self.thickness)
        pygame.draw.circle(overlay, core_color, overlay_center, max(2, int(self.radius * 0.45)))
        for index in range(self.burst_count):
            angle = math.tau * index / self.burst_count + progress * 0.8
            inner = pygame.Vector2(math.cos(angle), math.sin(angle)) * (self.radius * 0.22)
            outer = pygame.Vector2(math.cos(angle), math.sin(angle)) * (self.radius + self.radius * progress * 0.85)
            pygame.draw.line(
                overlay,
                (*mix_color(self.color, (255, 255, 255), 0.35), max(28, alpha // 2)),
                (round(overlay_center[0] + inner.x), round(overlay_center[1] + inner.y)),
                (round(overlay_center[0] + outer.x), round(overlay_center[1] + outer.y)),
                2,
            )
        surface.blit(overlay, (center[0] - overlay_center[0], center[1] - overlay_center[1]))


class DeathParticle:
    def __init__(self, pos, color, dust=False):
        self.pos = pygame.Vector2(pos)
        self.vel = random_unit_vector() * random.uniform(55.0, 155.0)
        self.color = color
        self.dust = dust
        self.size = random.randint(2, 4) if dust else random.randint(3, 6)
        self.lifetime = DEATH_PARTICLE_DURATION
        self.alive = True

    def update(self, dt):
        self.pos += self.vel * dt
        self.vel *= max(0.0, 1.0 - 2.2 * dt)
        self.lifetime -= dt
        if self.lifetime <= 0:
            self.alive = False

    def draw(self, surface):
        alpha = int(255 * clamp(self.lifetime / DEATH_PARTICLE_DURATION, 0.0, 1.0))
        overlay = pygame.Surface((self.size * 2, self.size * 2), pygame.SRCALPHA)
        if self.dust:
            pygame.draw.rect(overlay, (*self.color, alpha), (1, 1, self.size * 2, self.size * 2))
        else:
            pygame.draw.circle(overlay, (*self.color, alpha), (self.size, self.size), self.size)
        surface.blit(overlay, (round(self.pos.x - self.size), round(self.pos.y - self.size)))


class KillBanner:
    def __init__(self, character, text, color=None):
        self.character = character
        self.text = text
        self.color = color if color is not None else (255, 214, 120)
        self.lifetime = 2.2
        self.total_lifetime = 2.2
        self.alive = True
        self.pos = pygame.Vector2(character.pos)

    def update(self, dt):
        self.pos.y -= 22 * dt
        self.lifetime -= dt
        if self.lifetime <= 0:
            self.alive = False

    def draw(self, surface, font):
        progress = 1.0 - clamp(self.lifetime / self.total_lifetime, 0.0, 1.0)
        alpha = int(255 * (1.0 - progress)) if progress < 0.15 else int(255 * clamp(self.lifetime / (self.total_lifetime * 0.5), 0.0, 1.0))
        alpha = max(0, min(255, alpha))
        text = font.render(self.text, True, self.color)
        text.set_alpha(alpha)
        rect = text.get_rect(center=(round(self.pos.x), round(self.pos.y)))
        panel = rect.inflate(24, 10)
        overlay = pygame.Surface((panel.width, panel.height), pygame.SRCALPHA)
        pygame.draw.rect(overlay, (16, 20, 28, int(alpha * 0.66)), overlay.get_rect(), border_radius=9)
        pygame.draw.rect(overlay, (*self.color, min(255, alpha)), overlay.get_rect(), 2, border_radius=9)
        surface.blit(overlay, panel.topleft)
        surface.blit(text, rect)


KILLSTREAK_BANNERS = {
    3: "三连击破！",
    5: "五连绝杀！",
    8: "八连屠戮！",
    12: "十二连神罚！",
}


class SpellTrailParticle:
    def __init__(self, pos, color, velocity=None, size=3, lifetime=0.24):
        self.pos = pygame.Vector2(pos)
        self.vel = pygame.Vector2(velocity) if velocity is not None else random_unit_vector() * random.uniform(12.0, 32.0)
        self.color = color
        self.size = max(1, int(size))
        self.lifetime = lifetime
        self.total_lifetime = lifetime
        self.alive = True

    def update(self, dt):
        self.pos += self.vel * dt
        self.vel *= max(0.0, 1.0 - 4.8 * dt)
        self.size = max(1, self.size - int(dt * 4))
        self.lifetime -= dt
        if self.lifetime <= 0:
            self.alive = False

    def draw(self, surface):
        alpha = int(220 * clamp(self.lifetime / self.total_lifetime, 0.0, 1.0))
        overlay = pygame.Surface((self.size * 6, self.size * 6), pygame.SRCALPHA)
        center = (overlay.get_width() // 2, overlay.get_height() // 2)
        glow_color = (*mix_color(self.color, (255, 255, 255), 0.55), max(70, alpha))
        core_color = (*self.color, max(40, alpha))
        pygame.draw.circle(overlay, glow_color, center, self.size * 2)
        pygame.draw.circle(overlay, core_color, center, self.size)
        surface.blit(overlay, (round(self.pos.x - center[0]), round(self.pos.y - center[1])))


class ThrustEffect:
    """戳刺特效：一道快速伸出并回收的尖长刀锋。"""

    def __init__(self, start_pos, end_pos, color=TEXT_COLOR):
        self.start_pos = pygame.Vector2(start_pos)
        self.end_pos = pygame.Vector2(end_pos)
        self.color = color
        self.timer = 0.20
        self.total_timer = self.timer
        self.alive = True

    def update(self, dt):
        self.timer -= dt
        if self.timer <= 0:
            self.alive = False

    def draw(self, surface):
        progress = 1.0 - clamp(self.timer / self.total_timer, 0.0, 1.0)
        alpha_ratio = clamp(self.timer / self.total_timer, 0.0, 1.0)
        alpha = int(255 * alpha_ratio)
        direction = self.end_pos - self.start_pos
        if direction.length_squared() == 0:
            return
        length = direction.length()
        direction = direction.normalize()
        normal = pygame.Vector2(-direction.y, direction.x)
        # 伸出→回收：前半程刺出到全长，后半程略微回收
        reach = length * (1.0 if progress > 0.45 else progress / 0.45)
        tip = self.start_pos + direction * reach
        width = max(5.0, length * 0.17) * (0.65 + 0.35 * alpha_ratio)

        pad = int(width * 4 + 12)
        min_x = min(self.start_pos.x, tip.x) - pad
        min_y = min(self.start_pos.y, tip.y) - pad
        max_x = max(self.start_pos.x, tip.x) + pad
        max_y = max(self.start_pos.y, tip.y) + pad
        size_w = max(8, int(max_x - min_x))
        size_h = max(8, int(max_y - min_y))
        overlay = pygame.Surface((size_w, size_h), pygame.SRCALPHA)
        offset = pygame.Vector2(min_x, min_y)

        s = self.start_pos - offset
        t = tip - offset
        base_l = s + normal * width
        base_r = s - normal * width
        mid = (self.start_pos + direction * (reach * 0.45)) - offset
        mid_l = mid + normal * width * 1.35
        mid_r = mid - normal * width * 1.35
        # 外层辉光（更宽更透）+ 内层刀锋（亮）
        glow = [(s.x, s.y), (mid_l.x, mid_l.y), (t.x, t.y), (mid_r.x, mid_r.y)]
        pygame.draw.polygon(overlay, (*self.color, int(alpha * 0.30)),
                            [(s.x, s.y), (mid_l.x, mid_l.y), (t.x, t.y),
                             (mid_r.x, mid_r.y), (base_l.x, base_l.y), (base_r.x, base_r.y)])
        bright = tuple(min(255, int(c * 0.5 + 128)) for c in self.color)
        pygame.draw.polygon(overlay, (*bright, int(alpha * 0.85)), glow)
        pygame.draw.line(
            overlay, (255, 255, 255, alpha),
            (s.x, s.y), (t.x, t.y), max(2, int(width * 0.55)),
        )
        surface.blit(overlay, (int(min_x), int(min_y)))


class MeleeSwingEffect:
    def __init__(self, start_pos, end_pos, color=TEXT_COLOR):
        self.start_pos = pygame.Vector2(start_pos)
        self.end_pos = pygame.Vector2(end_pos)
        self.color = color
        self.timer = 0.18
        self.total_timer = self.timer
        self.alive = True

    def update(self, dt):
        self.timer -= dt
        if self.timer <= 0:
            self.alive = False

    def draw(self, surface):
        progress = 1.0 - clamp(self.timer / self.total_timer, 0.0, 1.0)
        alpha = int(255 * clamp(self.timer / self.total_timer, 0.0, 1.0))
        direction = self.end_pos - self.start_pos
        if direction.length_squared() == 0:
            direction = pygame.Vector2(1, 0)
        length = direction.length()
        direction = direction.normalize()
        angle = math.degrees(math.atan2(direction.y, direction.x))
        center = (self.start_pos + self.end_pos) * 0.5
        arc_radius = max(20, int(length * 0.58))
        overlay = pygame.Surface((arc_radius * 6, arc_radius * 6), pygame.SRCALPHA)
        overlay_center = (overlay.get_width() // 2, overlay.get_height() // 2)
        arc_rect = pygame.Rect(0, 0, arc_radius * 2, arc_radius * 2)
        arc_rect.center = overlay_center
        # 动态扫过：弧从起手角逐渐展开到收势角（刀光转瞬划过，而非静止残影）
        sweep_start = math.radians(198)
        sweep_span = math.radians(342 - 198)
        sweep_end = sweep_start + sweep_span * progress
        # 残影层：三层同心弧（外宽内窄），形成挥动残影
        for layer_index, (scale_f, alpha_mul, width) in enumerate(((0.94, 0.30, 5), (1.0, 0.62, 6), (1.07, 1.0, 7))):
            layer_rect = pygame.Rect(0, 0, int(arc_radius * 2 * scale_f), int(arc_radius * 2 * scale_f))
            layer_rect.center = overlay_center
            layer_alpha = int(alpha * alpha_mul)
            pygame.draw.arc(
                overlay,
                (*mix_color(self.color, (255, 255, 255), 0.22), max(18, layer_alpha)),
                layer_rect,
                sweep_start,
                sweep_end,
                width,
            )
        # 亮核月牙（实心带：外弧-内弧多边形）——随扫过角度增长
        core_radius = arc_radius * 1.0
        inner_radius = arc_radius * 0.78
        mid_angle = (sweep_start + sweep_end) / 2.0
        half_sweep = (sweep_end - sweep_start) / 2.0
        if half_sweep > 0.03:
            steps = 10
            outer_points = [
                pygame.Vector2(overlay_center) + pygame.Vector2(math.cos(a), math.sin(a)) * core_radius
                for a in [mid_angle - half_sweep + (sweep_end - sweep_start) * i / steps for i in range(steps + 1)]
            ]
            inner_points = [
                pygame.Vector2(overlay_center) + pygame.Vector2(math.cos(a), math.sin(a)) * inner_radius
                for a in [mid_angle + half_sweep - (sweep_end - sweep_start) * i / steps for i in range(steps + 1)]
            ]
            crescent_poly = [(round(p.x), round(p.y)) for p in outer_points + inner_points]
            pygame.draw.polygon(overlay, (*mix_color(self.color, (255, 255, 255), 0.45), int(alpha * 0.8)), crescent_poly)
        # 高光尾尖 + 火花点（随扫过淡入，避免提前突兀出现）
        tip_alpha = int(alpha * progress)
        tip_start = pygame.Vector2(overlay_center) + pygame.Vector2(arc_radius * 0.15, -arc_radius * 0.18)
        tip_end = pygame.Vector2(overlay_center) + pygame.Vector2(arc_radius * 0.78, arc_radius * 0.12)
        pygame.draw.line(overlay, (*mix_color(self.color, (255, 255, 255), 0.7), max(0, tip_alpha)), tip_start, tip_end, 3)
        sparkle = [
            (overlay_center[0] + arc_radius * 0.42, overlay_center[1] - arc_radius * 0.08),
            (overlay_center[0] + arc_radius * 0.56, overlay_center[1] - arc_radius * 0.24),
            (overlay_center[0] + arc_radius * 0.74, overlay_center[1] - arc_radius * 0.04),
            (overlay_center[0] + arc_radius * 0.60, overlay_center[1] + arc_radius * 0.18),
        ]
        pygame.draw.polygon(overlay, (*mix_color(self.color, (255, 255, 255), 0.55), max(0, int(alpha * progress * 0.9))), sparkle)
        rotated = pygame.transform.rotozoom(overlay, angle, 1.0)
        surface.blit(rotated, rotated.get_rect(center=(round(center.x), round(center.y))))


class MeleeHitSpark:
    """近战命中火花（克制档）：命中点迸出少量粒子 + 一帧白闪；重击型多一圈冲击环。"""

    def __init__(self, pos, direction, color, heavy=False, light=False):
        self.alive = True
        self.timer = MELEE_SPARK_LIFETIME
        self.flash_timer = MELEE_SPARK_FLASH_LIFETIME
        self.color = color
        self.shockwave = heavy
        if heavy:
            count, size, speed = MELEE_SPARK_HEAVY_COUNT, MELEE_SPARK_HEAVY_SIZE, MELEE_SPARK_HEAVY_SPEED
        elif light:
            count, size, speed = MELEE_SPARK_LIGHT_COUNT, MELEE_SPARK_LIGHT_SIZE, MELEE_SPARK_LIGHT_SPEED
        else:
            count, size, speed = MELEE_SPARK_NORMAL_COUNT, MELEE_SPARK_NORMAL_SIZE, MELEE_SPARK_NORMAL_SPEED
        self.origin = pygame.Vector2(pos)
        base_angle = math.atan2(direction.y, direction.x)
        self.particles = []
        for _ in range(count):
            angle = base_angle + random.uniform(-0.9, 0.9)
            speed_i = speed * random.uniform(0.55, 1.0)
            self.particles.append(
                {
                    "pos": pygame.Vector2(pos),
                    "vel": pygame.Vector2(math.cos(angle), math.sin(angle)) * speed_i,
                    "size": size * random.uniform(0.7, 1.2),
                }
            )

    def update(self, dt):
        self.timer -= dt
        self.flash_timer -= dt
        for particle in self.particles:
            particle["pos"] += particle["vel"] * dt
            particle["vel"] *= 0.86
            particle["size"] = max(0.4, particle["size"] * 0.92)
        if self.timer <= 0:
            self.alive = False

    def draw(self, surface):
        alpha = int(255 * clamp(self.timer / MELEE_SPARK_LIFETIME, 0.0, 1.0))
        for particle in self.particles:
            pygame.draw.circle(
                surface,
                mix_color(self.color, (255, 255, 255), 0.25),
                (round(particle["pos"].x), round(particle["pos"].y)),
                max(1, round(particle["size"])),
            )
        if self.shockwave:
            ring_radius = round((1.0 - self.timer / MELEE_SPARK_LIFETIME) * 16.0 + 3.0)
            if ring_radius > 2:
                pygame.draw.circle(
                    surface,
                    mix_color(self.color, (255, 255, 255), 0.6),
                    (round(self.origin.x), round(self.origin.y)),
                    ring_radius,
                    1,
                )
        if self.flash_timer > 0:
            pygame.draw.circle(
                surface,
                (255, 255, 255),
                (round(self.origin.x), round(self.origin.y)),
                3,
            )


class BladeWave:
    """重击型近战：向前方飞出的半月剑气，穿透至多 2 名敌人，伤害低、距离短。"""

    def __init__(self, owner, pos, direction, damage, color):
        self.owner_id = owner.owner_id
        self.source = owner
        self.pos = pygame.Vector2(pos)
        self.direction = direction
        self.damage = damage
        self.color = color
        self.max_range = BLADE_WAVE_RANGE
        self.traveled = 0.0
        self.pierce_left = BLADE_WAVE_PIERCE
        self.hit_ids = set()
        self.alive = True

    def update(self, dt, game_state):
        step = BLADE_WAVE_SPEED * dt
        start_pos = pygame.Vector2(self.pos)
        end_pos = self.pos + self.direction * step
        if self.pierce_left > 0:
            for unit in get_targetables(game_state):
                if not unit.alive or unit.owner_id == self.owner_id:
                    continue
                if id(unit) in self.hit_ids:
                    continue
                if distance_point_to_segment(unit.pos, start_pos, end_pos) > BLADE_WAVE_HALF_WIDTH + getattr(unit, "radius", 0.0):
                    continue
                self.hit_ids.add(id(unit))
                self.pierce_left -= 1
                unit.take_damage(self.damage, source=self.source, damage_type="design_physical_blade_wave", game_state=game_state)
                spawn_melee_hit_spark(self.source, unit, game_state)
                if self.pierce_left <= 0:
                    break
        self.pos = end_pos
        self.traveled += step
        if self.traveled >= self.max_range:
            self.alive = False

    def draw(self, surface):
        radius = 15.0
        sweep = math.radians(120.0)
        mid_angle = math.atan2(self.direction.y, self.direction.x)
        half = sweep / 2.0
        steps = 8
        outer = [
            pygame.Vector2(self.pos) + pygame.Vector2(math.cos(a), math.sin(a)) * radius
            for a in [mid_angle - half + sweep * i / steps for i in range(steps + 1)]
        ]
        inner = [
            pygame.Vector2(self.pos) + pygame.Vector2(math.cos(a), math.sin(a)) * (radius * 0.55)
            for a in [mid_angle + half - sweep * i / steps for i in range(steps + 1)]
        ]
        crescent = [(round(p.x), round(p.y)) for p in outer + inner]
        pygame.draw.polygon(surface, mix_color(self.color, (255, 255, 255), 0.55), crescent)
        pygame.draw.polygon(surface, mix_color(self.color, (255, 255, 255), 0.25), crescent, 1)


def spawn_blade_wave(attacker, game_state, direction):
    """重击型近战挥刀后向前方飞出半月剑气。"""
    game_state.setdefault("blade_waves", []).append(
        BladeWave(
            attacker,
            attacker.pos + direction * (attacker.radius + 8),
            direction,
            BLADE_WAVE_DAMAGE,
            attacker.get_visual_color(),
        )
    )


def spawn_melee_hit_spark(attacker, target, game_state):
    """近战命中火花：在命中点沿撞击方向迸出粒子（重击大粒少、轻灵细粒多）。"""
    if not isinstance(target, Character) or not target.alive:
        return
    direction = target.pos - attacker.pos
    if direction.length_squared() == 0:
        direction = random_unit_vector()
    else:
        direction = direction.normalize()
    role_num = attacker.design_meta.get("role_num")
    game_state.setdefault("melee_sparks", []).append(
        MeleeHitSpark(
            target.pos,
            direction,
            attacker.get_visual_color(),
            heavy=role_num in MELEE_SPARK_HEAVY_ROLES,
            light=role_num in MELEE_SPARK_LIGHT_ROLES,
        )
    )


class WeaponOrb:
    def __init__(self, weapon_id, pos, lifetime=None):
        self.weapon_id = weapon_id
        self.weapon_def = WEAPON_DEFS[weapon_id]
        self.pos = pygame.Vector2(pos)
        self.radius = WEAPON_ORB_RADIUS
        self.color = self.weapon_def["projectile_color"]
        self.alive = True
        self.lifetime = lifetime

    def draw(self, surface, font):
        center = (round(self.pos.x), round(self.pos.y))
        if self.weapon_id == "ColdSpear":
            # 冷锋枪：发光枪尖 + 长矛杆，带青色光晕
            pygame.draw.circle(surface, mix_color(self.color, (255, 255, 255), 0.5), center, int(self.radius * 1.6), 2)
            pygame.draw.circle(surface, self.color, center, self.radius + 2)
            pygame.draw.line(surface, (240, 248, 255), (center[0] - 3, center[1] - 2), (center[0] + 1, center[1] + 9), 3)
            pygame.draw.polygon(surface, (120, 232, 246), [(center[0] - 4, center[1] - 3), (center[0] + 3, center[1] - 2), (center[0] - 1, center[1] - 11)])
            pygame.draw.line(surface, (200, 240, 255), (center[0] - 8, center[1] + 8), (center[0] + 6, center[1] - 4), 1)
            return
        pygame.draw.circle(surface, self.color, center, self.radius)
        pygame.draw.circle(surface, BORDER_COLOR, center, self.radius, 2)
        label = font.render(self.weapon_def["label"], True, (18, 22, 28))
        surface.blit(label, label.get_rect(center=center))


class ShadowDagger:
    """77 影舞者【影匕】：Q 终点留下、持续 5 秒的紫影匕首，供影步拾取。"""

    def __init__(self, owner, pos, lifetime=SHADOW_DAGGER_DURATION):
        self.owner = owner
        self.owner_id = owner.owner_id if owner is not None else None
        self.pos = pygame.Vector2(pos)
        self.radius = SHADOW_DAGGER_PICKUP_RADIUS
        self.lifetime = float(lifetime)
        self.max_lifetime = float(lifetime)
        self.alive = True
        self.color = SHADOW_DAGGER_COLOR

    def draw(self, surface):
        if not self.alive:
            return
        center = (round(self.pos.x), round(self.pos.y))
        phase = pygame.time.get_ticks() / 300.0
        pulse = 0.5 + 0.5 * math.sin(phase)
        fade = 1.0 if self.lifetime > 1.0 else max(0.35, self.lifetime / 1.0)
        glow = mix_color(SHADOW_COLOR, (255, 255, 255), 0.25)
        pygame.draw.circle(surface, mix_color(SHADOW_COLOR, (18, 12, 32), 0.45), center, 15 + int(pulse * 2), 1)
        pygame.draw.circle(surface, glow, center, 10, 1)
        # 斜插地面的紫影匕首：刀身 + 护手 + 柄
        blade = [
            (center[0] - 9, center[1] - 8),
            (center[0] - 4, center[1] - 11),
            (center[0] + 9, center[1] + 2),
            (center[0] + 6, center[1] + 6),
        ]
        pygame.draw.polygon(surface, (238, 226, 255), blade)
        pygame.draw.lines(surface, SHADOW_DAGGER_COLOR, True, blade, 1)
        pygame.draw.line(surface, SHADOW_COLOR, (center[0] - 5, center[1] + 4), (center[0] - 11, center[1] + 10), 2)
        pygame.draw.line(surface, (255, 238, 198), (center[0] - 4, center[1] + 5), (center[0] - 12, center[1] + 12), 2)
        pygame.draw.circle(surface, (255, 246, 220), (center[0] - 12, center[1] + 12), 2)
        if fade < 0.99:
            pygame.draw.circle(surface, (255, 255, 255), (center[0] - 7, center[1] - 7), 1)


def spawn_weapon_orb(arena_rect, characters, weapon_orbs):
    for _ in range(200):
        position = random_spawn_point(arena_rect, WEAPON_ORB_RADIUS + 12)
        too_close_to_character = any(
            character.alive and (character.pos - position).length() < CHARACTER_RADIUS + 42
            for character in characters
        )
        too_close_to_orb = any(orb.alive and (orb.pos - position).length() < WEAPON_ORB_RADIUS * 3 for orb in weapon_orbs)
        if not too_close_to_character and not too_close_to_orb:
            return WeaponOrb(random.choice(WEAPON_ORB_POOL), position)
    return WeaponOrb(random.choice(WEAPON_ORB_POOL), random_spawn_point(arena_rect, WEAPON_ORB_RADIUS + 12))


def draw_qi_sword_shape(surface, center, angle, length, width, color, alpha=255):
    """76 练气士：绘制一把带灵光与护手的飞剑，支持半透明拖尾。"""
    if alpha <= 0:
        return
    center = pygame.Vector2(center)
    forward = pygame.Vector2(math.cos(angle), math.sin(angle))
    side = pygame.Vector2(-forward.y, forward.x)
    half_len = length * 0.5
    half_w = width * 0.5
    tip = center + forward * half_len
    back = center - forward * half_len
    glow_color = (*mix_color(color, (255, 255, 255), 0.45), max(20, int(alpha * 0.34)))
    blade_fill = (*mix_color(color, (255, 255, 255), 0.62), int(alpha))
    edge_color = (*mix_color(color, (255, 255, 255), 0.25), int(alpha))
    # 外晕
    glow = [
        back + side * half_w * 1.8,
        center + forward * half_len * 0.2 + side * half_w * 2.2,
        tip + forward * 4.0,
        center + forward * half_len * 0.2 - side * half_w * 2.2,
        back - side * half_w * 1.8,
    ]
    pygame.draw.polygon(surface, glow_color, [(round(p.x), round(p.y)) for p in glow])
    # 剑身
    blade = [
        back + side * half_w * 0.7,
        center + forward * half_len * 0.18 + side * half_w,
        tip,
        center + forward * half_len * 0.18 - side * half_w,
        back - side * half_w * 0.7,
    ]
    pygame.draw.polygon(surface, blade_fill, [(round(p.x), round(p.y)) for p in blade])
    pygame.draw.aalines(surface, edge_color, True, [(round(p.x), round(p.y)) for p in blade])
    # 剑脊
    pygame.draw.line(
        surface, (*mix_color(color, (255, 255, 255), 0.85), max(80, int(alpha * 0.75))),
        (round(back.x), round(back.y)), (round(tip.x), round(tip.y)), 1,
    )
    # 护手与剑柄
    guard_center = center - forward * half_len * 0.72
    guard_half = side * (half_w * 2.0 + 1.6)
    pygame.draw.line(
        surface, (*mix_color(color, (255, 244, 210), 0.55), int(alpha)),
        (round((guard_center + guard_half).x), round((guard_center + guard_half).y)),
        (round((guard_center - guard_half).x), round((guard_center - guard_half).y)), 2,
    )
    hilt_end = guard_center - forward * (half_len * 0.45)
    pygame.draw.line(
        surface, (58, 86, 80, int(alpha)),
        (round(guard_center.x), round(guard_center.y)),
        (round(hilt_end.x), round(hilt_end.y)), max(2, round(width * 0.5)),
    )
    pygame.draw.circle(
        surface, (*mix_color(color, (255, 255, 255), 0.78), int(alpha)),
        (round(hilt_end.x), round(hilt_end.y)), max(1, round(width * 0.38)),
    )


class QiSwordStrikeEffect:
    """76 练气士飞剑攻击动画：飞剑突刺 + 残影拖尾 + 命中剑弧（可仅播放命中弧）。"""

    def __init__(
        self, start, end, color=QI_SWORD_COLOR, duration=0.22, delay=0.0,
        scale=1.0, impact_only=False,
    ):
        self.start = pygame.Vector2(start)
        self.end = pygame.Vector2(end)
        self.color = color
        self.duration = max(0.06, float(duration))
        self.delay = max(0.0, float(delay))
        self.scale = max(0.4, float(scale))
        self.impact_only = bool(impact_only)
        self.timer = 0.0
        self.alive = True
        self.effect_type = "qi_sword_strike"

    def update(self, dt, game_state=None):
        self.timer += dt
        if self.timer >= self.delay + self.duration:
            self.alive = False

    def draw(self, surface):
        if not self.alive or self.timer < self.delay:
            return
        progress = clamp((self.timer - self.delay) / self.duration, 0.0, 1.0)
        end = pygame.Vector2(self.end)
        direction = end - self.start
        if direction.length_squared() > 0:
            direction = direction.normalize()
        else:
            direction = pygame.Vector2(1.0, 0.0)
        angle = math.atan2(direction.y, direction.x)
        fade_in = clamp(progress / 0.18, 0.0, 1.0)
        fade_out = clamp((1.0 - progress) / 0.32, 0.0, 1.0)
        alpha = int(255 * fade_in * (0.35 + 0.65 * fade_out))
        # 命中剑弧
        if self.impact_only or progress >= 0.68:
            arc_progress = 1.0 if self.impact_only else clamp((progress - 0.68) / 0.32, 0.0, 1.0)
            arc_alpha = int(255 * (1.0 - progress) if self.impact_only else 230 * (1.0 - arc_progress))
            if arc_alpha > 0:
                side = pygame.Vector2(-direction.y, direction.x)
                radius = (14.0 + 12.0 * arc_progress) * self.scale
                pad = int(radius + 12)
                overlay = pygame.Surface((pad * 2, pad * 2), pygame.SRCALPHA)
                c = (pad, pad)
                points_outer = []
                points_inner = []
                for step in range(9):
                    a = angle + math.radians(-70.0 + 140.0 * step / 8.0)
                    ray = pygame.Vector2(math.cos(a), math.sin(a))
                    points_outer.append((round(c[0] + ray.x * radius), round(c[1] + ray.y * radius)))
                    points_inner.append((round(c[0] + ray.x * radius * 0.56), round(c[1] + ray.y * radius * 0.56)))
                crescent = points_outer + list(reversed(points_inner))
                pygame.draw.polygon(overlay, (*self.color, max(20, int(arc_alpha * 0.45))), crescent)
                pygame.draw.lines(
                    overlay, (*mix_color(self.color, (255, 255, 255), 0.7), arc_alpha),
                    False, points_outer, 2,
                )
                pygame.draw.circle(
                    overlay, (*mix_color(self.color, (255, 255, 255), 0.85), max(30, arc_alpha // 2)),
                    c, max(2, round(radius * 0.18)), 1,
                )
                surface.blit(overlay, (round(end.x) - pad, round(end.y) - pad))
            if self.impact_only:
                return
        # 飞行中的飞剑与残影
        eased = 1.0 - (1.0 - progress) ** 2.4
        current = self.start.lerp(end, eased)
        blade_len = 26.0 * self.scale
        blade_w = 7.0 * self.scale
        min_x = int(min(self.start.x, end.x) - 36)
        min_y = int(min(self.start.y, end.y) - 36)
        max_x = int(max(self.start.x, end.x) + 36)
        max_y = int(max(self.start.y, end.y) + 36)
        overlay = pygame.Surface((max(1, max_x - min_x), max(1, max_y - min_y)), pygame.SRCALPHA)
        for ghost_index in range(5, 0, -1):
            ghost_progress = max(0.0, eased - ghost_index * 0.048)
            ghost_pos = self.start.lerp(end, ghost_progress)
            ghost_alpha = int(alpha * (0.26 * (6 - ghost_index) / 5.0))
            if ghost_index == 1:
                ghost_pos_local = pygame.Vector2(ghost_pos.x - min_x, ghost_pos.y - min_y)
                pygame.draw.circle(
                    overlay, (*mix_color(self.color, (255, 255, 255), 0.5), max(25, ghost_alpha * 2)),
                    (round(ghost_pos_local.x), round(ghost_pos_local.y)), int(7 * self.scale), 1,
                )
            draw_qi_sword_shape(
                overlay,
                (ghost_pos.x - min_x, ghost_pos.y - min_y),
                angle,
                blade_len * (1.0 - ghost_index * 0.07),
                blade_w * (1.0 - ghost_index * 0.06),
                self.color,
                max(16, ghost_alpha),
            )
        draw_qi_sword_shape(
            overlay,
            (current.x - min_x, current.y - min_y),
            angle,
            blade_len,
            blade_w,
            self.color,
            alpha,
        )
        surface.blit(overlay, (min_x, min_y))


def spawn_qi_sword_strike(
    game_state, start, end, color=QI_SWORD_COLOR, duration=0.22, delay=0.0,
    scale=1.0, impact_only=False,
):
    """把飞剑攻击动画加入全局特效列表（随 design_effects 自动更新/清理）。"""
    if game_state is None:
        return None
    effect = QiSwordStrikeEffect(
        start, end, color=color, duration=duration, delay=delay,
        scale=scale, impact_only=impact_only,
    )
    game_state["design_effects"].append(effect)
    return effect


class QiSwordReturnEffect:
    """76 练气士飞剑往返动画：飞剑飞出 → 划向目标 → 命中剑弧 → 飞回练气士身边。"""

    def __init__(
        self, start, end, owner, color=QI_SWORD_COLOR, duration=0.46, delay=0.0,
        scale=1.0, return_offset=(0.0, 0.0), return_only=False,
    ):
        self.start = pygame.Vector2(start)
        self.end = pygame.Vector2(end)
        self.return_to = owner
        self.color = color
        self.duration = max(0.12, float(duration))
        self.delay = max(0.0, float(delay))
        self.scale = max(0.4, float(scale))
        self.return_offset = pygame.Vector2(return_offset)
        self.return_only = bool(return_only)
        self.timer = 0.0
        self.alive = True
        self.effect_type = "qi_sword_strike"
        self.impact_only = False

    def update(self, dt, game_state=None):
        self.timer += dt
        if self.timer >= self.delay + self.duration:
            self.alive = False

    def _return_target_pos(self):
        owner = self.return_to
        if owner is None:
            base = pygame.Vector2(self.end)
        elif hasattr(owner, "pos"):
            base = pygame.Vector2(owner.pos)
        else:
            base = pygame.Vector2(owner)
        return base + self.return_offset

    def _draw_hit_arc(self, surface, center, direction, arc_progress, alpha):
        if alpha <= 0:
            return
        if direction.length_squared() > 0:
            direction = direction.normalize()
        else:
            direction = pygame.Vector2(1.0, 0.0)
        angle = math.atan2(direction.y, direction.x)
        radius = (14.0 + 12.0 * arc_progress) * self.scale
        pad = int(radius + 12)
        overlay = pygame.Surface((pad * 2, pad * 2), pygame.SRCALPHA)
        c = (pad, pad)
        outer = []
        inner = []
        for step in range(9):
            ray_angle = angle + math.radians(-70.0 + 140.0 * step / 8.0)
            ray = pygame.Vector2(math.cos(ray_angle), math.sin(ray_angle))
            outer.append((round(c[0] + ray.x * radius), round(c[1] + ray.y * radius)))
            inner.append((round(c[0] + ray.x * radius * 0.56), round(c[1] + ray.y * radius * 0.56)))
        crescent = outer + list(reversed(inner))
        pygame.draw.polygon(overlay, (*self.color, max(18, int(alpha * 0.45))), crescent)
        pygame.draw.lines(
            overlay, (*mix_color(self.color, (255, 255, 255), 0.7), int(alpha)),
            False, outer, 2,
        )
        pygame.draw.circle(
            overlay, (*mix_color(self.color, (255, 255, 255), 0.85), max(24, int(alpha * 0.5))),
            c, max(2, round(radius * 0.18)), 1,
        )
        surface.blit(overlay, (round(center.x) - pad, round(center.y) - pad))

    def _draw_flight(self, surface, segment_start, segment_end, fraction, direction, alpha):
        if fraction <= 0.0 or alpha <= 0:
            return
        fraction = clamp(fraction, 0.0, 1.0)

        def ease(value):
            return 1.0 - (1.0 - value) ** 2.4

        current = segment_start.lerp(segment_end, ease(fraction))
        if direction.length_squared() > 0:
            direction = direction.normalize()
        else:
            direction = pygame.Vector2(1.0, 0.0)
        angle = math.atan2(direction.y, direction.x)
        blade_len = 26.0 * self.scale
        blade_w = 7.0 * self.scale
        min_x = int(min(segment_start.x, segment_end.x, current.x) - 40)
        min_y = int(min(segment_start.y, segment_end.y, current.y) - 40)
        max_x = int(max(segment_start.x, segment_end.x, current.x) + 40)
        max_y = int(max(segment_start.y, segment_end.y, current.y) + 40)
        overlay = pygame.Surface((max(1, max_x - min_x), max(1, max_y - min_y)), pygame.SRCALPHA)
        for ghost_index in range(5, 0, -1):
            ghost_fraction = max(0.0, fraction - ghost_index * 0.07)
            ghost_pos = segment_start.lerp(segment_end, ease(ghost_fraction))
            ghost_alpha = int(alpha * (0.30 * (6 - ghost_index) / 5.0))
            draw_qi_sword_shape(
                overlay,
                (ghost_pos.x - min_x, ghost_pos.y - min_y),
                angle,
                blade_len * (1.0 - ghost_index * 0.06),
                blade_w * (1.0 - ghost_index * 0.05),
                self.color,
                max(14, ghost_alpha),
            )
        # 飞行方向光轨
        trail_start = segment_start.lerp(current, 0.62)
        pygame.draw.line(
            overlay, (*mix_color(self.color, (255, 255, 255), 0.55), max(18, int(alpha * 0.40))),
            (round(trail_start.x - min_x), round(trail_start.y - min_y)),
            (round(current.x - min_x), round(current.y - min_y)),
            max(1, round(3.0 * self.scale)),
        )
        draw_qi_sword_shape(
            overlay,
            (current.x - min_x, current.y - min_y),
            angle,
            blade_len,
            blade_w,
            self.color,
            alpha,
        )
        surface.blit(overlay, (min_x, min_y))

    def draw(self, surface):
        if not self.alive or self.timer < self.delay:
            return
        progress = clamp((self.timer - self.delay) / self.duration, 0.0, 1.0)
        start = self.start
        end = self.end
        dest = self._return_target_pos()
        out_direction = end - start
        return_direction = dest - end
        if self.return_only:
            direction = dest - start
            fade_in = clamp(progress / 0.14, 0.0, 1.0)
            fade_out = clamp((1.0 - progress) / 0.24, 0.0, 1.0)
            alpha = int(255 * fade_in * (0.25 + 0.75 * fade_out))
            self._draw_flight(surface, start, dest, progress, direction, alpha)
            return
        out_end = 0.40
        hit_end = 0.58
        if progress < out_end:
            out_fraction = progress / out_end
            alpha = int(255 * clamp(out_fraction / 0.18, 0.0, 1.0))
            self._draw_flight(surface, start, end, out_fraction, out_direction, alpha)
        elif progress < hit_end:
            hit_progress = (progress - out_end) / (hit_end - out_end)
            self._draw_hit_arc(
                surface, end, out_direction, hit_progress,
                int(245 * (1.0 - 0.35 * hit_progress)),
            )
            # 命中时剑身短暂悬停
            self._draw_flight(
                surface, start, end, 1.0, out_direction,
                int(200 * (0.55 + 0.45 * (1.0 - hit_progress))),
            )
        else:
            return_fraction = (progress - hit_end) / (1.0 - hit_end)
            alpha = int(255 * (0.30 + 0.70 * clamp((1.0 - return_fraction) / 0.22, 0.0, 1.0)))
            self._draw_flight(surface, end, dest, return_fraction, return_direction, alpha)


def spawn_qi_sword_return(
    game_state, start, end, owner, color=QI_SWORD_COLOR, duration=0.46, delay=0.0,
    scale=1.0, return_offset=(0.0, 0.0), return_only=False,
):
    """飞行→命中→飞回练气士的飞剑往返动画。"""
    if game_state is None:
        return None
    effect = QiSwordReturnEffect(
        start, end, owner, color=color, duration=duration, delay=delay,
        scale=scale, return_offset=return_offset, return_only=return_only,
    )
    game_state["design_effects"].append(effect)
    return effect


def apply_yearn_virtual_absorption(target, amount):
    """166 萦念祭司【守心】虚念承伤（护盾后）——先扣生命，血即将跌破 1 时虚念兜底。"""
    if target is None or amount <= 0:
        return amount
    virtual_before = float(getattr(target, "design_yearn_virtual", 0.0))
    if virtual_before <= 0:
        return amount
    pre_hp = float(target.hp)
    would_hp = pre_hp - amount
    if would_hp >= 1.0:
        return amount
    shortfall = 1.0 - would_hp
    guard_mult = (
        YEARN_GUARD_ABSORB_MULT
        if float(getattr(target, "design_yearn_guard_timer", 0.0)) > 0
        else 1.0
    )
    capacity = virtual_before * guard_mult
    if shortfall <= capacity:
        spent = min(virtual_before, float(math.ceil(shortfall / guard_mult - 1e-9)))
        target.design_yearn_virtual = max(0.0, virtual_before - spent)
        would_hp = 1.0
    else:
        target.design_yearn_virtual = 0.0
        would_hp = 1.0 - (shortfall - capacity)
    return max(0.0, pre_hp - max(0.0, would_hp))


class Projectile:
    def __init__(
        self,
        pos,
        vel,
        owner,
        damage,
        color,
        source_kind="basic",
        pierce=False,
        slow_amount=0.0,
        slow_duration=0.0,
        radius=PROJECTILE_RADIUS,
        stun_duration=0.0,
        homing_strength=0.0,
        homing_target_id=None,
        max_range=None,
        explosion_radius=0.0,
        explosion_damage=None,
        explosion_damage_type=None,
        explosion_mp_per_hit=0.0,
        charm_duration=0.0,
        visual_shape="circle",
        on_hit=None,
        spell_trail=False,
        visual_radius=None,
        allow_initial_outside=False,
    ):
        self.pos = pygame.Vector2(pos)
        self.vel = pygame.Vector2(vel)
        self.owner = owner
        self.owner_id = owner.owner_id
        self.damage = damage
        self.color = color
        self.source_kind = source_kind
        self.pierce = pierce
        self.slow_amount = slow_amount
        self.slow_duration = slow_duration
        self.radius = radius
        self.visual_radius = PROJECTILE_RADIUS if visual_radius is None else float(visual_radius)
        self.stun_duration = stun_duration
        self.homing_strength = homing_strength
        self.homing_target_id = homing_target_id
        self.max_range = max_range
        self.explosion_radius = explosion_radius
        self.explosion_damage = damage if explosion_damage is None else explosion_damage
        self.explosion_damage_type = explosion_damage_type or source_kind
        self.explosion_mp_per_hit = explosion_mp_per_hit
        self.charm_duration = charm_duration
        self.visual_shape = visual_shape
        self.on_hit = on_hit
        self.spell_trail = bool(
            spell_trail
            or str(source_kind).startswith("design_spell_")
            or source_kind in SPELL_DAMAGE_TYPES
            or (source_kind == "basic" and getattr(owner, "job_name", None) in SPELL_BASIC_JOBS)
        )
        self.distance_traveled = 0.0
        self.prev_pos = pygame.Vector2(pos)
        self.lifetime = PROJECTILE_LIFETIME
        self.alive = True
        self.allow_initial_outside = bool(allow_initial_outside)
        self.entered_arena = False
        self.hit_ids = set()
        source_kind_str = str(source_kind)
        if source_kind_str.startswith("true_"):
            self.trail_style = "white"
        elif any(t in source_kind_str for t in ("mortar", "shell", "cannon", "broadside", "powder", "rock", "comet", "flare", "bomb")):
            self.trail_style = "flame"
        elif self.spell_trail:
            self.trail_style = "glow"
        else:
            self.trail_style = "thin"

    def explode(self, game_state):
        if not self.alive:
            return
        self.alive = False
        if self.explosion_radius > 0:
            hits = apply_aoe_damage(
                self.pos,
                self.explosion_radius,
                self.explosion_damage,
                self.owner_id,
                game_state,
                source=self.owner,
                damage_type=self.explosion_damage_type,
            )
            if self.explosion_mp_per_hit > 0 and hits > 0 and isinstance(self.owner, Character) and self.owner.alive:
                self.owner.gain_mp(hits * self.explosion_mp_per_hit, "mortar_blast")

    def find_homing_target(self, game_state):
        if self.homing_target_id is None:
            return None
        for target in get_targetables(game_state):
            if target.alive and id(target) == self.homing_target_id:
                return target
        return None

    def emit_spell_trail(self, game_state, previous_pos):
        if not self.spell_trail:
            return
        if previous_pos.distance_squared_to(self.pos) <= 0:
            return
        trail_particles = game_state.setdefault("spell_trail_particles", [])
        travel = self.pos - previous_pos
        distance = travel.length()
        if distance <= 0:
            return
        steps = max(1, min(5, int(distance / 8.0) + 1))
        for index in range(steps):
            t = (index + random.random()) / steps
            particle_pos = previous_pos.lerp(self.pos, t)
            particle_pos += random_unit_vector() * random.uniform(0.0, 2.0)
            particle_velocity = -self.vel * random.uniform(0.04, 0.16) + random_unit_vector() * random.uniform(8.0, 20.0)
            particle_size = max(1, int(round(self.radius * random.uniform(0.45, 0.9))))
            trail_particles.append(
                SpellTrailParticle(
                    particle_pos,
                    mix_color(self.color, (255, 255, 255), 0.45),
                    velocity=particle_velocity,
                    size=particle_size,
                    lifetime=random.uniform(0.16, 0.28),
                )
            )

    def update(self, dt, game_state):
        if not self.alive:
            return

        previous_pos = pygame.Vector2(self.pos)
        self.prev_pos = pygame.Vector2(previous_pos)
        target = self.find_homing_target(game_state)
        if self.homing_strength > 0 and target is not None and self.vel.length_squared() > 0:
            speed = self.vel.length()
            desired = (target.pos - self.pos)
            if desired.length_squared() > 0:
                desired = desired.normalize() * speed
                blend = clamp(self.homing_strength * dt, 0.0, 1.0)
                self.vel = self.vel.lerp(desired, blend)
                if self.vel.length_squared() > 0:
                    self.vel.scale_to_length(speed)

        step = self.vel * dt
        self.pos += step
        self.distance_traveled += step.length()
        self.emit_spell_trail(game_state, previous_pos)
        self.lifetime -= dt
        if self.lifetime <= 0:
            self.alive = False
            return
        if point_inside_arena(self.pos, self.radius + 2):
            self.entered_arena = True
        elif not (self.allow_initial_outside and not self.entered_arena):
            self.alive = False
            return
        if self.max_range is not None and self.distance_traveled >= self.max_range:
            self.alive = False
            return

        for shield_wall in game_state.get("shield_walls", []):
            if not shield_wall.alive or shield_wall.owner_id == self.owner_id:
                continue
            if segment_intersects_rect(previous_pos, self.pos, shield_wall.rect):
                self.alive = False
                return

        for character in game_state["characters"]:
            if (
                character.alive
                and character.owner_id != self.owner_id
                and getattr(character, "windrunner_storm_timer", 0.0) > 0
                and (character.pos - self.pos).length() <= WINDRUNNER_REPEL_RADIUS + self.radius
            ):
                self.alive = False
                return

        for target in get_targetables(game_state):
            if not target.alive or target.owner_id == self.owner_id:
                continue
            object_id = id(target)
            if object_id in self.hit_ids:
                continue
            if (target.pos - self.pos).length_squared() <= (self.radius + target.radius) ** 2:
                if self.explosion_radius > 0:
                    self.explode(game_state)
                    return
                dealt = target.take_damage(self.damage, source=self.owner, damage_type=self.source_kind, game_state=game_state)
                if dealt > 0 and self.slow_amount > 0 and hasattr(target, "apply_slow"):
                    target.apply_slow(self.slow_amount, self.slow_duration)
                if dealt > 0 and self.stun_duration > 0 and hasattr(target, "apply_stun"):
                    target.apply_stun(self.stun_duration)
                if dealt > 0 and self.charm_duration > 0 and hasattr(target, "apply_charm"):
                    target.apply_charm(self.owner_id, self.charm_duration)
                if dealt > 0 and self.source_kind == "design_physical_twin_white" and hasattr(self.owner, "add_true_shield"):
                    if hasattr(self.owner, "get_twin_mirror_form_max_hp"):
                        white_max_hp = self.owner.get_twin_mirror_form_max_hp("white")
                    else:
                        white_max_hp = self.owner.max_hp
                    self.owner.add_true_shield(
                        white_max_hp * TWIN_MIRROR_WHITE_SHIELD_RATIO
                    )
                if dealt > 0 and callable(self.on_hit):
                    self.on_hit(self, target, dealt, game_state)
                if dealt > 0:
                    spawn_attack_impact(game_state, target.pos, self.color, radius=max(10, int(self.radius * 2.8)), damage=dealt)
                self.hit_ids.add(object_id)
                if not self.pierce:
                    self.alive = False
                    return

    def draw(self, surface):
        center = (round(self.pos.x), round(self.pos.y))
        draw_radius = int(max(1, round(getattr(self, "visual_radius", self.radius))))
        trail_alpha = int(200 * clamp(self.lifetime / PROJECTILE_LIFETIME, 0.0, 1.0))
        trail_color = (*shade_color(self.color, 0.5), max(50, trail_alpha // 2))
        body_color = (*self.color, trail_alpha)
        pad = max(18, draw_radius * 5)
        if self.prev_pos.distance_squared_to(self.pos) > 0:
            min_x = int(min(self.prev_pos.x, self.pos.x) - pad)
            min_y = int(min(self.prev_pos.y, self.pos.y) - pad)
            max_x = int(max(self.prev_pos.x, self.pos.x) + pad)
            max_y = int(max(self.prev_pos.y, self.pos.y) + pad)
        else:
            min_x = int(self.pos.x - pad)
            min_y = int(self.pos.y - pad)
            max_x = int(self.pos.x + pad)
            max_y = int(self.pos.y + pad)
        overlay = pygame.Surface((max(1, max_x - min_x), max(1, max_y - min_y)), pygame.SRCALPHA)
        center_local = (round(self.pos.x - min_x), round(self.pos.y - min_y))
        if self.prev_pos.distance_squared_to(self.pos) > 0:
            prev_local = (round(self.prev_pos.x - min_x), round(self.prev_pos.y - min_y))
            if self.trail_style == "flame":
                flame_layers = ((max(2, draw_radius * 3), 0.45, 0.10), (max(1, draw_radius * 2), 0.72, 0.24), (1, 1.0, 0.5))
                for width, alpha_mul, white_mix in flame_layers:
                    pygame.draw.line(
                        overlay,
                        (*mix_color(self.color, (255, 255, 255), white_mix), int(trail_alpha * alpha_mul)),
                        prev_local,
                        center_local,
                        width,
                    )
            elif self.trail_style == "white":
                pygame.draw.line(
                    overlay,
                    (*mix_color(self.color, (255, 255, 255), 0.85), int(trail_alpha * 0.55)),
                    prev_local,
                    center_local,
                    max(2, draw_radius * 2),
                )
                pygame.draw.line(
                    overlay,
                    (*mix_color(self.color, (255, 255, 255), 0.95), trail_alpha),
                    prev_local,
                    center_local,
                    max(1, draw_radius),
                )
            else:
                pygame.draw.line(
                    overlay,
                    trail_color,
                    prev_local,
                    center_local,
                    max(2, draw_radius * 2),
                )
                pygame.draw.line(
                    overlay,
                    (*mix_color(self.color, (255, 255, 255), 0.3), max(72, trail_alpha)),
                    prev_local,
                    center_local,
                    max(1, draw_radius),
                )
            pygame.draw.circle(overlay, (*mix_color(self.color, (255, 255, 255), 0.45), max(80, trail_alpha)), center_local, draw_radius + 3)
        if self.visual_shape == "qi_sword":
            angle = math.atan2(self.vel.y, self.vel.x) if self.vel.length_squared() > 0 else 0.0
            pulse = 0.5 + 0.5 * math.sin(pygame.time.get_ticks() * 0.02 + self.pos.x * 0.03)
            pygame.draw.circle(
                overlay, (*mix_color(self.color, (255, 255, 255), 0.55), max(35, trail_alpha // 3)),
                center_local, max(3, draw_radius + 2 + int(pulse * 2)), 1,
            )
            draw_qi_sword_shape(
                overlay,
                center_local,
                angle,
                max(16.0, draw_radius * 4.4),
                max(5.0, draw_radius * 1.35),
                self.color,
                trail_alpha,
            )
        elif self.visual_shape == "crescent":
            blade_radius = max(6, draw_radius + 3)
            blade_size = blade_radius * 4
            blade_surface = pygame.Surface((blade_size, blade_size), pygame.SRCALPHA)
            blade_center = (blade_size // 2, blade_size // 2)
            pygame.draw.circle(blade_surface, (*self.color, trail_alpha), blade_center, blade_radius)
            cutout_center = (round(blade_center[0] + blade_radius * 0.36), round(blade_center[1] - blade_radius * 0.08))
            pygame.draw.circle(blade_surface, (0, 0, 0, 0), cutout_center, round(blade_radius * 0.82))
            angle = -math.degrees(math.atan2(self.vel.y, self.vel.x)) if self.vel.length_squared() > 0 else 0.0
            blade_surface = pygame.transform.rotozoom(blade_surface, angle, 1.0)
            blade_rect = blade_surface.get_rect(center=center_local)
            overlay.blit(blade_surface, blade_rect)
        else:
            body_shape = self.visual_shape
            if body_shape == "circle" and self.source_kind in {"basic", "weapon_staff"}:
                body_shape = "diamond"
            if body_shape == "circle":
                pygame.draw.circle(overlay, body_color, center_local, draw_radius)
            else:
                draw_shape_icon(overlay, body_shape, self.color, center_local, max(4, draw_radius + 1), outline=False)
        surface.blit(overlay, (min_x, min_y))


class BeamEvent:
    def __init__(self, start, end, color, style="line"):
        self.start = pygame.Vector2(start)
        self.end = pygame.Vector2(end)
        self.color = color
        self.style = style
        self.timer = 0.22
        self.alive = True

    def update(self, dt, game_state):
        self.timer -= dt
        if self.timer <= 0:
            self.alive = False

    def draw(self, surface):
        alpha = int(255 * clamp(self.timer / 0.22, 0.0, 1.0))
        overlay = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT), pygame.SRCALPHA)
        start = (round(self.start.x), round(self.start.y))
        end = (round(self.end.x), round(self.end.y))
        if self.style == "crescent":
            pygame.draw.line(overlay, (*self.color, max(40, alpha // 2)), start, end, 3)
            direction = self.end - self.start
            if direction.length_squared() > 0:
                direction = direction.normalize()
                angle = -math.degrees(math.atan2(direction.y, direction.x))
                blade_radius = max(10, min(24, int(self.start.distance_to(self.end) * 0.12) + 8))
                blade_size = blade_radius * 4
                blade_surface = pygame.Surface((blade_size, blade_size), pygame.SRCALPHA)
                blade_center = (blade_size // 2, blade_size // 2)
                pygame.draw.circle(blade_surface, (*self.color, alpha), blade_center, blade_radius)
                cutout_center = (round(blade_center[0] + blade_radius * 0.38), round(blade_center[1] - blade_radius * 0.08))
                pygame.draw.circle(blade_surface, (0, 0, 0, 0), cutout_center, round(blade_radius * 0.82))
                blade_surface = pygame.transform.rotozoom(blade_surface, angle, 1.0)
                blade_rect = blade_surface.get_rect(center=(round((self.start.x + self.end.x) * 0.5), round((self.start.y + self.end.y) * 0.5)))
                overlay.blit(blade_surface, blade_rect)
        else:
            pygame.draw.line(overlay, (*self.color, alpha), start, end, 5)
        surface.blit(overlay, (0, 0))


class Summon(_TargetableProps):
    def __init__(self, owner, pos, summon_type="basic"):
        self.owner = owner
        self.owner_id = owner.owner_id
        self.design_break_mark = 0
        self.design_break_mark_timer = 0.0
        self.design_triad_poison_stacks = 0
        self.design_triad_poison_timer = 0.0
        self.design_triad_burn_stacks = 0
        self.design_triad_burn_timer = 0.0
        self.design_cold_stacks = 0
        self.design_cold_timer = 0.0
        self.design_yearn_virtual = 0.0
        self.design_yearn_virtual_timer = 0.0
        self.design_yearn_virtual_cap = 0.0
        self.design_yearn_guard_timer = 0.0
        self.design_spring_guard_timer = 0.0
        self.pos = pygame.Vector2(pos)
        self.vel = random_unit_vector() * 90.0
        self.radius = 8
        self.color = (248, 248, 248)
        self.hp = 6
        self.max_hp = 6
        self.speed = 145.0
        self.lifetime = 9.0
        self.alive = True
        self.is_decoy = False
        self.summon_type = summon_type
        self.burst_damage = 0.0
        self.burst_radius = 0.0
        if summon_type == "skeleton":
            self.shape = "diamond"
            self.color = (210, 214, 224)
            self.radius = 9
            self.hp = NECRO_SKELETON_HP
            self.max_hp = NECRO_SKELETON_HP
            self.speed = 154.0
            self.lifetime = 12.0
            # 亡骨层数提升骷髅伤害
            bone_stacks = int(getattr(owner, "necromancer_bone_stacks", 0)) if owner is not None else 0
            self.damage = NECRO_SKELETON_ATTACK * (1.0 + bone_stacks * NECRO_BONE_SKELETON_DAMAGE)
            self.burst_damage = 0.0
            self.burst_radius = 36.0

    def take_damage(self, amount, source=None, damage_type="basic", game_state=None, ignore_shields=False, ignore_equilibrium_thresholds=False, ignore_physical_resistance=False, ignore_damage_reductions=False, force_floor=False):
        if not self.alive:
            return 0.0
        if float(getattr(self, "design_spring_guard_timer", 0.0)) > 0 and not ignore_damage_reductions:
            amount *= max(0.0, 1.0 - SPRING_SURGE_GUARD_REDUCTION)
        if (
            not ignore_damage_reductions
            and getattr(self, "design_cold_stacks", 0) > 0
        ):
            amount *= 1.0 + int(self.design_cold_stacks) * TRIAD_COLD_AMP_PER
            amount = float(math.floor(amount + 1e-9))
        # 152 碎墙力士【蛮力】：对任意敌方目标的伤害加成同样作用于召唤物
        if (
            source is not None
            and callable(getattr(source, "is_rampart_breaker", None))
            and source.is_rampart_breaker()
        ):
            amount *= source.rampart_damage_multiplier()
            amount = float(math.floor(amount + 1e-9))
        if (
            source is not None
            and callable(getattr(source, "is_breakpoint_duelist", None))
            and source.is_breakpoint_duelist()
        ):
            if getattr(self, "design_break_mark", 0) > 0:
                amount *= 1.0 + self.design_break_mark * BREAK_EXPOSE_PER_STACK
            amount = float(math.floor(amount + 1e-9))
        amount = apply_yearn_virtual_absorption(self, amount)
        if amount <= 0:
            return 0.0
        pre_damage_hp = self.hp
        self.hp -= amount
        handle_equilibrium_thresholds(self, pre_damage_hp, source if hasattr(source, "on_damage_dealt") else getattr(source, "owner", None), game_state, ignore_equilibrium_thresholds=ignore_equilibrium_thresholds)
        if self.hp <= 0:
            if self.summon_type == "skeleton":
                self._explode_on_fall(game_state)
            self.alive = False
        source_character = source if hasattr(source, "on_damage_dealt") else getattr(source, "owner", None)
        if source_character is not None and getattr(source_character, "owner_id", None) != self.owner_id and hasattr(source_character, "on_damage_dealt"):
            source_character.on_damage_dealt(amount, damage_type)
        return amount

    def apply_slow(self, amount, duration):
        return None

    def apply_stun(self, duration):
        return None

    def apply_root(self, duration):
        return None

    def apply_knockback(self, direction, distance):
        return None

    def heal(self, amount):
        if not self.alive or amount <= 0:
            return 0.0
        previous_hp = self.hp
        self.hp = min(self.max_hp, self.hp + amount)
        return self.hp - previous_hp

    def update(self, dt, game_state):
        if not self.alive:
            return
        if self.design_break_mark > 0:
            self.design_break_mark_timer = max(
                0.0, self.design_break_mark_timer - dt
            )
            if self.design_break_mark_timer <= 1e-9:
                self.design_break_mark = 0
                self.design_break_mark_timer = 0.0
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
                self.design_cold_stacks = 0
                self.design_cold_timer = 0.0
        if self.design_yearn_virtual_timer > 0:
            self.design_yearn_virtual_timer = max(0.0, self.design_yearn_virtual_timer - dt)
            if self.design_yearn_virtual_timer <= 1e-9:
                self.design_yearn_virtual = 0.0
                self.design_yearn_virtual_timer = 0.0
        if self.design_yearn_guard_timer > 0:
            self.design_yearn_guard_timer = max(0.0, self.design_yearn_guard_timer - dt)
        if self.design_spring_guard_timer > 0:
            self.design_spring_guard_timer = max(0.0, self.design_spring_guard_timer - dt)

        self.lifetime -= dt
        if self.lifetime <= 0:
            if self.summon_type == "skeleton":
                self._explode_on_fall(game_state)
            self.alive = False
            return

        target = select_nearest_targetable(self, game_state)
        if target is not None:
            direction = target.pos - self.pos
            if direction.length_squared() > 0:
                move_speed = self.speed
                if self.summon_type == "skeleton" and hasattr(self.owner, "necromancer_bone_stacks"):
                    move_speed *= 1.0 + self.owner.necromancer_bone_stacks * 0.03
                self.vel = direction.normalize() * move_speed

        self.pos += self.vel * dt
        self.pos.x = clamp(self.pos.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
        self.pos.y = clamp(self.pos.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)

        for target in get_targetables(game_state):
            if not target.alive or target.owner_id == self.owner_id:
                continue
            if (target.pos - self.pos).length() <= self.radius + target.radius:
                damage = 3
                if self.summon_type == "skeleton":
                    damage = self.damage
                    if hasattr(self.owner, "necromancer_bone_stacks"):
                        damage *= 1.0 + self.owner.necromancer_bone_stacks * 0.05
                target.take_damage(damage, source=self.owner, damage_type="summon", game_state=game_state)
                if self.summon_type == "skeleton":
                    self._explode_on_fall(game_state)
                self.alive = False
                return

    def draw(self, surface):
        pygame.draw.circle(surface, self.color, (round(self.pos.x), round(self.pos.y)), self.radius)
        pygame.draw.circle(surface, (30, 30, 30), (round(self.pos.x), round(self.pos.y)), self.radius, 1)

    def _explode_on_fall(self, game_state):
        if self.summon_type != "skeleton" or game_state is None:
            return
        owner = self.owner
        try:
            attack = float(owner.get_current_basic_damage()) if owner is not None else 0.0
        except (AttributeError, TypeError, ValueError):
            attack = 0.0
        burst = NECRO_BONE_BURST_BASE + attack * NECRO_BONE_BURST_ATTACK_RATIO
        apply_aoe_damage(
            self.pos, self.burst_radius, burst, self.owner_id, game_state,
            source=owner, damage_type="design_spell_necro_bone_burst",
        )
        if owner is not None and hasattr(owner, "heal"):
            owner.hp = min(owner.max_hp, owner.hp + owner.max_hp * NECRO_BONE_BURST_HEAL_RATIO)


class Mine:
    def __init__(self, owner, pos):
        self.owner = owner
        self.owner_id = owner.owner_id
        self.pos = pygame.Vector2(pos)
        self.radius = 10
        self.color = (220, 50, 50)
        self.lifetime = 12.0
        self.alive = True
        self.is_decoy = False

    def take_damage(self, amount, source=None, damage_type="basic", game_state=None, ignore_shields=False, ignore_equilibrium_thresholds=False, ignore_physical_resistance=False):
        if not self.alive:
            return 0.0
        pre_damage_hp = self.hp
        self.explode(None)
        handle_equilibrium_thresholds(self, pre_damage_hp, source if hasattr(source, "on_damage_dealt") else getattr(source, "owner", None), game_state, ignore_equilibrium_thresholds=ignore_equilibrium_thresholds)
        source_character = source if hasattr(source, "on_damage_dealt") else getattr(source, "owner", None)
        if source_character is not None and getattr(source_character, "owner_id", None) != self.owner_id and hasattr(source_character, "on_damage_dealt"):
            source_character.on_damage_dealt(amount, damage_type)
        return amount

    def explode(self, game_state):
        if not self.alive:
            return
        self.alive = False
        if game_state is not None:
            radius = 48.0
            # 地雷爆炸 = (50 + 80% 攻击力)，每层【火药预热】+5% 威力
            try:
                owner_attack = float(self.owner.get_current_basic_damage())
            except (AttributeError, TypeError, ValueError):
                owner_attack = 0.0
            damage = 50.0 + owner_attack * 0.80
            if getattr(self.owner, "job_name", None) == "Bomber":
                stacks = getattr(self.owner, "bomber_fuse_stacks", 0)
                if stacks > 0:
                    damage *= 1.0 + stacks * 0.05
            apply_aoe_damage(
                self.pos, radius, damage, self.owner_id, game_state,
                source=self.owner, damage_type="design_physical_mine",
            )

    def update(self, dt, game_state):
        if not self.alive:
            return

        self.lifetime -= dt
        if self.lifetime <= 0:
            self.alive = False
            return

        for target in get_targetables(game_state):
            if not target.alive or target.owner_id == self.owner_id:
                continue
            if (target.pos - self.pos).length() <= self.radius + target.radius:
                self.explode(game_state)
                return

    def draw(self, surface):
        rect = pygame.Rect(0, 0, self.radius * 2, self.radius * 2)
        rect.center = (round(self.pos.x), round(self.pos.y))
        pygame.draw.rect(surface, self.color, rect)
        pygame.draw.rect(surface, BORDER_COLOR, rect, 1)


class PoisonField:
    def __init__(self, owner, pos):
        self.owner = owner
        self.owner_id = owner.owner_id
        self.pos = pygame.Vector2(pos)
        self.corrosion_stacks = getattr(owner, "toxicologist_corrosion_stacks", 0)
        # 每 5 层【炼制】：毒阵半径 +10%、持续时间 +2 秒
        self.tiers = self.corrosion_stacks // TOXIC_CORROSION_TIER
        self.radius = TOXIC_FIELD_RADIUS * (1.0 + self.tiers * TOXICOLOGIST_CORROSION_FIELD_RADIUS_PCT)
        self.lifetime = TOXIC_FIELD_DURATION + self.tiers * TOXICOLOGIST_CORROSION_FIELD_DURATION_BONUS
        self.alive = True
        self.is_decoy = False
        self.color = (110, 220, 86)
        # 每秒 +1 层中毒
        self.poison_progress_rate = 1.0
        try:
            _attack = float(owner.get_current_basic_damage())
        except (AttributeError, TypeError, ValueError):
            _attack = 0.0
        # 每秒造成 (5 + 50% 攻击力) 真实伤害
        self.damage_per_second = TOXIC_FIELD_TRUE_BASE + _attack * TOXIC_FIELD_TRUE_RATIO
        self.is_true_damage = True

    def update(self, dt, game_state):
        if not self.alive:
            return
        self.lifetime -= dt
        if self.lifetime <= 0:
            self.alive = False
            return
        for target in get_targetables(game_state):
            if not target.alive or target.owner_id == self.owner_id:
                continue
            if (target.pos - self.pos).length() <= self.radius + getattr(target, "radius", 0):
                target.take_damage(self.damage_per_second * dt, source=self.owner, damage_type="true_poison_field", game_state=game_state)
                if hasattr(target, "add_poison_progress"):
                    target.add_poison_progress(self.poison_progress_rate * dt)

    def draw(self, surface):
        overlay = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT), pygame.SRCALPHA)
        alpha = int(120 * clamp(self.lifetime / TOXIC_FIELD_DURATION, 0.35, 1.0))
        pygame.draw.circle(overlay, (*self.color, alpha), (round(self.pos.x), round(self.pos.y)), round(self.radius))
        pygame.draw.circle(overlay, (188, 255, 150, min(200, alpha + 40)), (round(self.pos.x), round(self.pos.y)), round(self.radius), 2)
        surface.blit(overlay, (0, 0))


class FrostComet:
    def __init__(self, owner, target):
        self.owner = owner
        self.owner_id = owner.owner_id
        self.core_stacks = getattr(owner, "frost_mage_core_stacks", 0)
        self.pos = pygame.Vector2(owner.pos)
        self.target_pos = pygame.Vector2(target.pos)
        self.radius = 10
        direction = self.target_pos - self.pos
        if direction.length_squared() == 0:
            direction = pygame.Vector2(1, 0)
        self.vel = direction.normalize() * 270.0
        self.color = (156, 232, 255)
        self.alive = True

    def explode(self, game_state):
        if not self.alive:
            return
        self.alive = False
        for target in get_targetables(game_state):
            if not target.alive or target.owner_id == self.owner_id:
                continue
            if (target.pos - self.pos).length() <= FROST_NOVA_RADIUS + getattr(target, "radius", 0):
                if hasattr(target, "apply_freeze"):
                    target.apply_freeze(FROST_NOVA_FREEZE * (1.0 + self.core_stacks * FROST_MAGE_CORE_FREEZE_BONUS))
                missing_hp = max(0.0, getattr(target, "max_hp", 0.0) - getattr(target, "hp", 0.0))
                per_tick = 1.0 + missing_hp * 0.01
                total_damage = (FROST_NOVA_TICKS + self.core_stacks * FROST_MAGE_CORE_TICKS_BONUS) * per_tick * (1.0 + self.core_stacks * FROST_MAGE_CORE_DAMAGE_BONUS)
                target.take_damage(total_damage, source=self.owner, damage_type="absolute_zero", game_state=game_state)
        game_state["beam_events"].append(BeamEvent(self.pos, self.pos + pygame.Vector2(1, 0), (150, 240, 255)))

    def update(self, dt, game_state):
        if not self.alive:
            return
        to_target = self.target_pos - self.pos
        step = self.vel * dt
        if step.length_squared() >= to_target.length_squared():
            self.pos = pygame.Vector2(self.target_pos)
            self.explode(game_state)
            return
        self.pos += step
        if not point_inside_arena(self.pos, self.radius + 4):
            self.explode(game_state)
            return
        for target in get_targetables(game_state):
            if not target.alive or target.owner_id == self.owner_id:
                continue
            if (target.pos - self.pos).length_squared() <= (self.radius + target.radius) ** 2:
                self.explode(game_state)
                return

    def draw(self, surface):
        pygame.draw.circle(surface, self.color, (round(self.pos.x), round(self.pos.y)), self.radius)
        pygame.draw.circle(surface, BORDER_COLOR, (round(self.pos.x), round(self.pos.y)), self.radius, 1)


class ShieldWall:
    def __init__(self, owner, direction):
        self.owner = owner
        self.owner_id = owner.owner_id
        self.pos = pygame.Vector2(owner.pos)
        self.direction = pygame.Vector2(direction)
        if self.direction.length_squared() == 0:
            self.direction = pygame.Vector2(1, 0)
        self.direction = self.direction.normalize()
        self.lifetime = SHIELD_WALL_DURATION
        self.alive = True
        tangent = pygame.Vector2(-self.direction.y, self.direction.x)
        center = self.pos + self.direction * (owner.radius + SHIELD_WALL_THICKNESS)
        width = SHIELD_WALL_LENGTH if abs(tangent.x) > abs(tangent.y) else SHIELD_WALL_THICKNESS
        height = SHIELD_WALL_LENGTH if abs(tangent.y) > abs(tangent.x) else SHIELD_WALL_THICKNESS
        self.rect = pygame.Rect(0, 0, width, height)
        self.rect.center = (round(center.x), round(center.y))

    def update(self, dt, game_state):
        self.lifetime -= dt
        if self.lifetime <= 0:
            self.alive = False

    def block_character(self, character):
        if not self.alive or character.owner_id == self.owner_id or not self.rect.colliderect(character.rect):
            return
        overlap = character.rect.clip(self.rect)
        if overlap.width <= 0 or overlap.height <= 0:
            return
        if overlap.width < overlap.height:
            shift = overlap.width + 1
            if character.pos.x < self.rect.centerx:
                character.pos.x -= shift
            else:
                character.pos.x += shift
            character.vel.x *= -0.15
        else:
            shift = overlap.height + 1
            if character.pos.y < self.rect.centery:
                character.pos.y -= shift
            else:
                character.pos.y += shift
            character.vel.y *= -0.15
        character.pos.x = clamp(character.pos.x, ARENA_RECT.left + character.radius, ARENA_RECT.right - character.radius)
        character.pos.y = clamp(character.pos.y, ARENA_RECT.top + character.radius, ARENA_RECT.bottom - character.radius)
        character.update_rect()

    def draw(self, surface):
        overlay = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT), pygame.SRCALPHA)
        alpha = int(150 * clamp(self.lifetime / SHIELD_WALL_DURATION, 0.3, 1.0))
        pygame.draw.rect(overlay, (120, 190, 255, alpha), self.rect, border_radius=4)
        pygame.draw.rect(overlay, (235, 245, 255, min(220, alpha + 40)), self.rect, 2, border_radius=4)
        surface.blit(overlay, (0, 0))


class Totem(_TargetableProps):
    def __init__(self, owner, pos):
        self.owner = owner
        self.owner_id = owner.owner_id
        self.pos = pygame.Vector2(pos)
        self.radius = 14
        self.hp = SHAMAN_TOTEM_HP
        self.max_hp = SHAMAN_TOTEM_HP
        self.cooldown = SHAMAN_TOTEM_INTERVAL
        self.alive = True
        self.is_decoy = False
        self.color = (220, 48, 48)
        self.shape = "square"
        self.rect = pygame.Rect(0, 0, self.radius * 2, self.radius * 2)
        self.rect.center = (round(self.pos.x), round(self.pos.y))

    def take_damage(self, amount, source=None, damage_type="basic", game_state=None, ignore_shields=False, ignore_equilibrium_thresholds=False, ignore_physical_resistance=False):
        if not self.alive or amount <= 0:
            return 0.0
        pre_damage_hp = self.hp
        self.hp -= amount
        handle_equilibrium_thresholds(self, pre_damage_hp, source if hasattr(source, "on_damage_dealt") else getattr(source, "owner", None), game_state, ignore_equilibrium_thresholds=ignore_equilibrium_thresholds)
        if self.hp <= 0:
            self.hp = 0
            self.alive = False
        return amount

    def update(self, dt, game_state):
        if not self.alive:
            return
        self.cooldown -= dt
        if self.cooldown > 0:
            return
        self.cooldown += SHAMAN_TOTEM_INTERVAL
        candidates = [
            target
            for target in get_targetables(game_state)
            if target.alive
            and target.owner_id != self.owner_id
            and (target.pos - self.pos).length() <= SHAMAN_TOTEM_RANGE + getattr(target, "radius", 0)
        ]
        if not candidates:
            return
        target = max(candidates, key=lambda candidate: (candidate.pos - self.pos).length_squared())
        target.take_damage(SHAMAN_TOTEM_DAMAGE, source=self.owner, damage_type="lightning_totem", game_state=game_state)
        game_state["beam_events"].append(BeamEvent(self.pos, target.pos, (255, 92, 92)))

    def draw(self, surface):
        center = (round(self.pos.x), round(self.pos.y))
        draw_shape_icon(surface, self.shape, self.color, center, self.radius - 1)
        bar_width = 24
        hp_rect = pygame.Rect(round(self.pos.x - bar_width / 2), round(self.pos.y - self.radius - 10), bar_width, 4)
        pygame.draw.rect(surface, HEALTH_BG, hp_rect, border_radius=2)
        if self.hp > 0:
            fill = hp_rect.copy()
            fill.width = max(1, int(hp_rect.width * (self.hp / self.max_hp)))
            pygame.draw.rect(surface, self.color, fill, border_radius=2)
        pygame.draw.rect(surface, BORDER_COLOR, hp_rect, 1, border_radius=2)


class Banner(_TargetableProps):
    def __init__(self, owner, pos):
        self.owner = owner
        self.owner_id = owner.owner_id
        self.pos = pygame.Vector2(pos)
        self.radius = 12
        self.hp = BANNER_HP
        self.max_hp = BANNER_HP
        self.lifesteal_timer = 0.0
        self.alive = True
        self.rect = pygame.Rect(0, 0, self.radius * 2, self.radius * 2)
        self.rect.center = (round(self.pos.x), round(self.pos.y))

    def take_damage(self, amount, source=None, damage_type="basic", game_state=None, ignore_shields=False, ignore_equilibrium_thresholds=False, ignore_physical_resistance=False):
        if not self.alive or amount <= 0:
            return 0.0
        if source is not None and getattr(source, "owner_id", None) == self.owner_id:
            return 0.0
        # 战旗耐久按“攻击次数”计算：每次敌方命中消耗1点耐久
        self.hp -= 1.0
        if self.hp <= 0:
            self.hp = 0
            self.alive = False
            if self.owner is not None and getattr(self.owner, "alive", False) and hasattr(self.owner, "design_banner_respawn_timer"):
                self.owner.design_banner_respawn_timer = BANNER_RESPAWN_DELAY
        return amount

    def update(self, dt, game_state):
        if not self.alive:
            return
        if self.lifesteal_timer > 0:
            self.lifesteal_timer = max(0.0, self.lifesteal_timer - dt)
        for ally in game_state.get("characters", []):
            if (
                not ally.alive
                or ally.owner_id != self.owner_id
                or getattr(ally, "design_banished", False)
            ):
                continue
            if (ally.pos - self.pos).length() <= BANNER_RADIUS + getattr(ally, "radius", 0):
                ally.design_banner_zone_timer = 0.6
                ally.design_banner_lifesteal_timer = 0.6

    def draw(self, surface, label_font=None):
        center = (round(self.pos.x), round(self.pos.y))
        pygame.draw.circle(surface, BANNER_COLOR, center, 14, 2)
        pygame.draw.line(surface, (200, 208, 216), (center[0], center[1] - 8), (center[0], center[1] - 34), 3)
        flag_points = [
            (center[0], center[1] - 34),
            (center[0] + 18, center[1] - 28),
            (center[0], center[1] - 22),
        ]
        pygame.draw.polygon(surface, (60, 92, 64), flag_points)
        pygame.draw.polygon(surface, (*BANNER_COLOR, 220), flag_points)
        hp_rect = pygame.Rect(center[0] - 12, center[1] - 46, 24, 4)
        pygame.draw.rect(surface, HEALTH_BG, hp_rect, border_radius=2)
        if self.hp > 0:
            fill = hp_rect.copy()
            fill.width = max(1, int(hp_rect.width * (self.hp / self.max_hp)))
            pygame.draw.rect(surface, (120, 220, 120), fill, border_radius=2)


class DesignEffect:
    def __init__(self, effect_type, owner, pos=None, **params):
        self.effect_type = effect_type
        self.owner = owner
        self.owner_id = owner.owner_id if owner is not None else params.get("owner_id")
        self.pos = pygame.Vector2(pos if pos is not None else owner.pos)
        self.params = dict(params)
        self.radius = float(params.get("radius", 24.0))
        self.lifetime = float(params.get("lifetime", 1.0))
        self.alive = True
        self.timer = 0.0
        self.hit_ids = set()
        self.hit_counts = {}
        self.direction = pygame.Vector2(params.get("direction", pygame.Vector2()))
        if self.direction.length_squared() > 0:
            self.direction = self.direction.normalize()
        self.velocity = pygame.Vector2(params.get("velocity", pygame.Vector2()))
        self.data = dict(params)
        self.rect = pygame.Rect(0, 0, 0, 0)

    def affect_targets(self, game_state, predicate, callback):
        for target in get_targetables(game_state):
            if not target.alive or target.owner_id == self.owner_id:
                continue
            if predicate(target):
                callback(target)

    def draw(self, surface):
        """特效绘制：陷阱显形为一个带齿的警示圆环。"""
        if not self.alive or self.effect_type != "trap":
            return
        cx, cy = int(self.pos.x), int(self.pos.y)
        radius = int(self.radius)
        pulse = 0.75 + 0.25 * ((self.timer * 3.0) % 1.0)
        body = pygame.Surface((radius * 2 + 8, radius * 2 + 8), pygame.SRCALPHA)
        center = (radius + 4, radius + 4)
        pygame.draw.circle(body, (255, 96, 96, int(70 * pulse)), center, radius)
        pygame.draw.circle(body, (255, 140, 120, 220), center, radius, 2)
        for step in range(8):
            angle = step * 0.785398
            inner = (center[0] + math.cos(angle) * radius * 0.55, center[1] + math.sin(angle) * radius * 0.55)
            outer = (center[0] + math.cos(angle) * radius * 1.0, center[1] + math.sin(angle) * radius * 1.0)
            pygame.draw.line(body, (255, 200, 160, 200), inner, outer, 2)
        surface.blit(body, (cx - center[0], cy - center[1]))

    def update(self, dt, game_state):
        if not self.alive:
            return
        self.timer += dt
        self.lifetime -= dt
        if self.effect_type == "trap":
            # 陷阱显形后缓慢追踪最近敌人（每秒 10 距离）
            nearest = None
            best_dist = None
            for unit in get_targetables(game_state):
                if not getattr(unit, "alive", False) or unit.owner_id == self.owner_id:
                    continue
                dist = (unit.pos - self.pos).length_squared()
                if best_dist is None or dist < best_dist:
                    best_dist = dist
                    nearest = unit
            if nearest is not None and self.data.get("chase", True):
                offset = nearest.pos - self.pos
                if offset.length_squared() > 1e-6:
                    self.pos += offset.normalize() * self.data.get("chase_speed", 10.0) * dt

            def on_touch(target):
                owner = self.owner
                try:
                    attack = float(owner.get_current_basic_damage())
                except (AttributeError, TypeError, ValueError):
                    attack = 0.0
                trap_damage = self.data.get("damage")
                if trap_damage is None:
                    trap_damage = 30.0 + attack * 0.20
                target.take_damage(trap_damage, source=owner, damage_type="design_physical_trap", game_state=game_state)
                # 眩晕 3 秒，BOSS 减半
                stun_time = self.data.get("stun_duration", 3.0)
                is_boss = str(getattr(target, "job_name", "")).startswith("CampaignBoss_") or float(
                    getattr(target, "max_hp", 0.0)
                ) >= 4000.0
                if is_boss:
                    stun_time *= 0.5
                if hasattr(target, "apply_stun"):
                    target.apply_stun(stun_time)
                self.alive = False

            self.affect_targets(
                game_state,
                lambda target: (target.pos - self.pos).length() <= self.radius + getattr(target, "radius", 0),
                on_touch,
            )
        elif self.effect_type == "meteor":
            if self.lifetime <= 0:
                apply_aoe_damage(
                    self.pos,
                    self.radius,
                    self.data.get("damage", 150.0),
                    self.owner_id,
                    game_state,
                    source=self.owner,
                    damage_type=self.data.get("damage_type", "design_spell_meteor"),
                )
                if game_state is not None:
                    impact_radius = max(18, int(round(self.radius * 0.42)))
                    spawn_attack_impact(
                        game_state, self.pos, METEOR_FX_IMPACT_COLOR,
                        radius=impact_radius, thickness=4,
                        lifetime=0.34, burst_count=22,
                    )
                    shake = 2.0 + min(4.5, self.radius * 0.03)
                    game_state["shake_timer"] = max(game_state.get("shake_timer", 0.0), 0.14)
                    game_state["shake_magnitude"] = max(game_state.get("shake_magnitude", 0.0), shake)
                self.alive = False
        elif self.effect_type == "windstorm_blades":
            interval = float(self.data.get("interval", 0.10))
            total = int(self.data.get("total", 8))
            fired = int(self.data.get("fired", 0))
            while fired < total and self.timer >= (fired + 1) * interval:
                fired += 1
                self.fire_windstorm_blade(game_state, fired)
            self.data["fired"] = fired
            if fired >= total:
                global_damage = float(self.data.get("global_damage", 0.0))
                if global_damage > 0:
                    for target in get_targetables(game_state):
                        if target.alive and target.owner_id != self.owner_id:
                            target.take_damage(global_damage, source=self.owner, damage_type="design_physical_windstorm_global", game_state=game_state)
                self.alive = False
        elif self.effect_type == "rail_train":
            delay = float(self.data.get("delay", 0.0))
            if delay > 0:
                self.data["delay"] = max(0.0, delay - dt)
                return
            speed = float(self.data.get("speed", RAIL_SPEED))
            traveled = float(self.data.get("traveled", 0.0)) + speed * dt
            self.data["traveled"] = traveled
            self.pos += self.direction * speed * dt
            half_len = float(self.data.get("length", RAIL_LENGTH)) * 0.5
            half_w = float(self.data.get("width", RAIL_WIDTH)) * 0.5
            for target in get_targetables(game_state):
                if not target.alive or target.owner_id == self.owner_id:
                    continue
                offset = target.pos - self.pos
                along = offset.dot(self.direction)
                if abs(along) > half_len + getattr(target, "radius", 0.0):
                    continue
                perp = offset - self.direction * along
                if perp.length() > half_w + getattr(target, "radius", 0.0):
                    continue
                target_id = id(target)
                if target_id not in self.hit_ids:
                    # 首撞（V1）：重撞伤害 + 垂直撞飞 + 眩晕
                    self.hit_ids.add(target_id)
                    target.take_damage(
                        float(self.data.get("damage", RAIL_DAMAGE)),
                        source=self.owner,
                        damage_type="design_physical_rail_train",
                        game_state=game_state,
                    )
                    call_target_method(target, "apply_stun", RAIL_STUN_DURATION)
                    knock_side = pygame.Vector2(-self.direction.y, self.direction.x) * random.choice((-1.0, 1.0))
                    call_target_method(target, "apply_knockback", knock_side, RAIL_KNOCKBACK)
                    spawn_attack_impact(game_state, target.pos, RAIL_LIGHT_COLOR, radius=12, thickness=2, burst_count=8)
                else:
                    # 碾压持续：被车体压住每 0.5s 受一次碾伤
                    grind_t = self.hit_counts.get(target_id, 0.0) + dt
                    self.hit_counts[target_id] = grind_t
                    while grind_t >= RAIL_GRIND_INTERVAL:
                        grind_t -= RAIL_GRIND_INTERVAL
                        target.take_damage(
                            float(
                                self.data.get(
                                    "grind_damage", RAIL_GRIND_DAMAGE
                                )
                            ),
                            source=self.owner,
                            damage_type="design_physical_rail_grind",
                            game_state=game_state,
                        )
                        spawn_attack_impact(game_state, target.pos, (232, 200, 120), radius=8, thickness=2, burst_count=4)
                    self.hit_counts[target_id] = grind_t
            if traveled >= float(self.data.get("total_travel", 0.0)):
                spawn_attack_impact(game_state, self.pos, RAIL_LIGHT_COLOR, radius=16, thickness=3, burst_count=12)
                game_state["shake_timer"] = max(game_state.get("shake_timer", 0.0), 0.1)
                game_state["shake_magnitude"] = max(game_state.get("shake_magnitude", 0.0), 4.0)
                self.alive = False
        elif self.effect_type == "soul_chain":
            target_id = self.data.get("target_id")
            target = next((candidate for candidate in get_targetables(game_state) if id(candidate) == target_id), None)
            chain = getattr(self.owner, "soul_arbiter_chains", {}).get(target_id) if self.owner is not None else None
            if self.owner is None or not getattr(self.owner, "alive", False) or chain is None or target is None or not target.alive:
                self.alive = False
            else:
                self.pos = pygame.Vector2(self.owner.pos)
        elif self.effect_type == "equilibrium_mark":
            target_id = self.data.get("target_id")
            target = next((candidate for candidate in get_targetables(game_state) if id(candidate) == target_id), None)
            if target is None or not target.alive:
                self.alive = False
            else:
                self.pos = pygame.Vector2(target.pos)
                self.radius = getattr(target, "radius", CHARACTER_RADIUS) + 10.0
        elif self.effect_type == "equilibrium_pulse":
            if self.lifetime <= 0:
                self.alive = False
        elif self.effect_type == "valkyrie_landing":
            if self.lifetime <= 0:
                self.alive = False
        elif self.effect_type == "abyss_charge":
            if self.lifetime <= 0:
                self._abyss_ray_resolve(game_state)
        elif self.effect_type == "flame_ring":
            self.affect_targets(
                game_state,
                lambda target: (target.pos - self.pos).length() <= self.radius + getattr(target, "radius", 0),
                lambda target: target.take_damage(
                    self.data.get("dps", FLAME_WHEEL_CIRCLE_DPS) * dt,
                    source=self.owner,
                    damage_type="design_spell_flame_ring",
                    game_state=game_state,
                ),
            )
        elif self.effect_type == "rift_line":
            self.affect_targets(
                game_state,
                lambda target: distance_point_to_segment(target.pos, self.pos - self.data.get("direction", pygame.Vector2(0, 0)) * self.data.get("length", 1.0) * 0.5, self.pos + self.data.get("direction", pygame.Vector2(0, 0)) * self.data.get("length", 1.0) * 0.5) <= getattr(target, "radius", 0) + self.radius,
                lambda target: target.take_damage(
                    self.data.get("dps", RIFT_LINE_DPS) * dt,
                    source=self.owner,
                    damage_type="design_spell_rift_line",
                    game_state=game_state,
                ),
            )
        elif self.effect_type == "rift_field":
            rift_start = self.data.get("start_pos", self.pos)
            rift_end = self.data.get("end_pos", self.pos)
            self.affect_targets(
                game_state,
                lambda target: distance_point_to_segment(
                    target.pos, rift_start, rift_end
                ) <= self.radius + getattr(target, "radius", 0),
                lambda target: target.apply_slow(RIFT_SLOW, 0.25) if hasattr(target, "apply_slow") else None,
            )
            if self.lifetime <= 0:
                apply_aoe_damage(
                    rift_end,
                    RIFT_DETONATION_RADIUS,
                    self.data.get(
                        "detonation_damage", RIFT_DETONATION_DAMAGE
                    ),
                    self.owner_id,
                    game_state,
                    source=self.owner,
                    damage_type="design_spell_rift_detonate",
                )
                self.alive = False
        elif self.effect_type == "soul_slash":
            blade_id = self.data.get("blade_id")
            blade = None
            if blade_id is not None:
                for summoned in game_state.get("design_summons", []):
                    if summoned.summon_type == "soul_blade" and id(summoned) == blade_id and summoned.alive:
                        blade = summoned
                        break
            if blade is not None:
                self.pos = pygame.Vector2(blade.pos)
            else:
                # 剑灵死亡：斩击中断
                self.alive = False
                return
            if self.lifetime <= 0:
                strikes_left = int(self.data.get("strikes_left", 9))
                max_total = int(self.data.get("max_total", SOUL_NINE_SLASH_MAX_TOTAL))
                total_done = int(self.data.get("total_done", 0))
                target = None
                target_id = self.data.get("target_id")
                for candidate in get_targetables(game_state):
                    if id(candidate) == target_id and candidate.alive:
                        target = candidate
                        break
                if target is None or not target.alive:
                    target = select_nearest_enemy(self.owner, game_state["characters"]) if self.owner is not None else None
                    if target is not None:
                        self.data["target_id"] = id(target)
                if target is not None and target.alive and self.owner is not None:
                    crit = random.random() < SOUL_NINE_SLASH_CRIT_CHANCE
                    missing_hp = max(0.0, getattr(target, "max_hp", 0.0) - max(0.0, getattr(target, "hp", 0.0)))
                    attack_power = (
                        self.owner.base_attack_damage
                        if self.owner is not None
                        else SOUL_NINE_SLASH_DAMAGE
                    )
                    damage = (
                        attack_power * SOUL_NINE_SLASH_ATTACK_RATIO
                        + SOUL_NINE_SLASH_LOST_HP_RATIO * missing_hp
                    ) * (SOUL_NINE_SLASH_CRIT_MULT if crit else 1.0)
                    dealt = target.take_damage(damage, source=self.owner, damage_type="design_physical_soul_slash", game_state=game_state)
                    slash_color = SOUL_SLASH_CRIT_COLOR if crit else SOUL_SLASH_COLOR
                    attack_origin = pygame.Vector2(self.pos)
                    # 【灭魂九连斩】每段一道月牙刀光：以目标为圆心、朝剑灵方向随机偏转 ±25° 挥出
                    strike_dir = target.pos - attack_origin
                    if strike_dir.length_squared() <= 1e-6:
                        strike_dir = random_unit_vector()
                    strike_dir = strike_dir.normalize().rotate(random.uniform(-25.0, 25.0))
                    arc_len = 46.0 if crit else 36.0
                    game_state["melee_effects"].append(
                        MeleeSwingEffect(
                            target.pos - strike_dir * (arc_len * 0.5),
                            target.pos + strike_dir * (arc_len * 0.5),
                            slash_color,
                        )
                    )
                    game_state["beam_events"].append(BeamEvent(attack_origin, target.pos, slash_color))
                    spawn_attack_impact(game_state, target.pos, slash_color, radius=12 if not crit else 20, thickness=3, burst_count=10 if not crit else 16)
                    if not target.alive:
                        target = select_nearest_enemy(self.owner, game_state["characters"]) if self.owner is not None else None
                        if target is not None:
                            self.data["target_id"] = id(target)
                            self.data["retargeted"] = True
                    extra_gain = SOUL_NINE_SLASH_CRIT_EXTRA if crit else 0
                else:
                    extra_gain = 0
                total_done += 1
                self.data["total_done"] = total_done
                strikes_left = strikes_left - 1 + extra_gain
                if total_done < max_total:
                    strikes_left = min(strikes_left, max_total - total_done)
                self.data["strikes_left"] = strikes_left
                if strikes_left <= 0 or total_done >= max_total:
                    # 收束炸裂：九连斩结束时残痕向内收束后炸开
                    finish_pos = pygame.Vector2(target.pos) if target is not None and getattr(target, "alive", False) else pygame.Vector2(self.pos)
                    spawn_attack_impact(game_state, finish_pos, SOUL_SLASH_COLOR, radius=40, thickness=4, burst_count=24)
                    spawn_attack_impact(game_state, finish_pos, SOUL_SLASH_CRIT_COLOR, radius=20, thickness=3, burst_count=14)
                    self.alive = False
                else:
                    self.lifetime = SOUL_NINE_SLASH_DELAY
        elif self.effect_type == "charge_siphon":
            # 吸能流光（纯视觉）：金色光点从目标起沿直线飞向充能师，0.4 秒后消散
            owner = self.owner
            if owner is not None and getattr(owner, "alive", False):
                start_vec = pygame.Vector2(self.data.get("start_pos", pygame.Vector2(self.pos)))
                progress = clamp(self.timer / max(0.001, CHARGE_SIPHON_FX_DURATION), 0.0, 1.0)
                self.pos = start_vec.lerp(owner.pos, progress)
            if self.lifetime <= 0:
                self.alive = False
        elif self.effect_type == "laze":
            # 聚光使【激光滋人】：跟随目标，第 1/2/3 秒各结算 30/40/50 法伤，每次结算给自身回蓝
            target_id = self.data.get("target_id")
            target = None
            for candidate in get_targetables(game_state):
                if id(candidate) == target_id and candidate.alive:
                    target = candidate
                    break
            if (
                target is None
                or not target.alive
                or self.owner is None
                or not getattr(self.owner, "alive", False)
                or getattr(self.owner, "design_ray_channel_timer", 0.0) > 0
            ):
                self.alive = False
                return
            self.pos = pygame.Vector2(target.pos)
            schedule = self.data.get("damage_schedule", (30.0, 40.0, 50.0))
            step = int(min(len(schedule), self.timer // 1.0))
            done = int(self.data.get("ticks_done", 0))
            while done < step:
                done += 1
                if done <= len(schedule):
                    target.take_damage(
                        float(schedule[done - 1]),
                        source=self.owner,
                        damage_type="design_spell_laze",
                        game_state=game_state,
                    )
                    if self.owner is not None and getattr(self.owner, "alive", False):
                        self.owner.gain_mp(getattr(self.owner, "max_hp", 1000.0) * self.data.get("mp_gain_ratio", LAZE_MP_GAIN_RATIO), "laze_hit")
                    game_state["beam_events"].append(BeamEvent(self.owner.pos, target.pos, LAZE_CORE_COLOR))
                    spawn_attack_impact(game_state, target.pos, LAZE_COLOR, radius=10, thickness=2, burst_count=6)
            self.data["ticks_done"] = done
            if self.lifetime <= 0:
                self.alive = False
        elif self.effect_type == "pierce_ray":
            # 贯穿激光：慢速转向跟随最近敌人，每秒对激光命中敌人造成 40 法伤 + 削减 1% 法抗
            owner = self.owner
            ray_targets = self.data.setdefault("ray_targets", [])

            def clear_ray_targets():
                for victim in ray_targets:
                    if hasattr(victim, "clear_laser_resist_penalty"):
                        victim.clear_laser_resist_penalty()
                ray_targets.clear()

            if owner is None or not getattr(owner, "alive", False):
                clear_ray_targets()
                if owner is not None:
                    owner.design_ray_channel_timer = 0.0
                self.alive = False
                return
            # 慢速转向最近敌人（转角速度限制）
            nearest = select_nearest_enemy(owner, game_state["characters"])
            if nearest is not None:
                desired = nearest.pos - owner.pos
                if desired.length_squared() > 0.001:
                    desired = desired.normalize()
                    current = self.direction
                    max_turn = self.data.get("turn_speed", RAY_TURN_SPEED) * dt
                    # 计算当前方向与期望方向夹角，一帧内最多转过 max_turn 弧度
                    cross = current.x * desired.y - current.y * desired.x
                    dot = clamp(current.x * desired.x + current.y * desired.y, -1.0, 1.0)
                    angle_diff = math.acos(dot)
                    if angle_diff > 1e-4:
                        turn = min(angle_diff, max_turn)
                        sign = 1.0 if cross >= 0 else -1.0
                        self.direction = current.rotate(math.degrees(sign * turn))
            # 每秒结算一次（每秒 40 法伤 + 每秒 -1% 法抗）
            self.data["tick_acc"] = self.data.get("tick_acc", 0.0) + dt
            ticks_done = int(self.data.get("ticks_done", 0))
            while (
                self.data["tick_acc"] >= 1.0
                and ticks_done < int(RAY_DURATION)
            ):
                self.data["tick_acc"] -= 1.0
                ticks_done += 1
                start_pos = self.pos - self.direction * 750.0
                end_pos = self.pos + self.direction * 750.0
                beam_hit = False
                for victim in get_targetables(game_state):
                    if not victim.alive or victim.owner_id == self.owner_id:
                        continue
                    dist_to_ray = distance_point_to_segment(victim.pos, start_pos, end_pos)
                    if dist_to_ray <= victim.radius + self.radius:
                        victim.take_damage(float(self.data.get("dps", RAY_DPS)), source=owner, damage_type="design_spell_pierce_ray", game_state=game_state)
                        if hasattr(victim, "apply_laser_resist_penalty"):
                            victim.apply_laser_resist_penalty(
                                self.data.get("resist_step", RAY_RESIST_STEP),
                                RAY_DURATION,
                            )
                            if not any(
                                target is victim
                                for target in ray_targets
                            ):
                                ray_targets.append(victim)
                        beam_hit = True
                if beam_hit:
                    spawn_attack_impact(game_state, start_pos + (end_pos - start_pos) * 0.3, RAY_COLOR, radius=16, thickness=3, burst_count=6)
            self.data["ticks_done"] = ticks_done
            if self.lifetime <= 0:
                clear_ray_targets()
                if owner is not None and getattr(owner, "alive", False):
                    owner.design_ray_channel_timer = 0.0
                self.alive = False
        elif self.effect_type == "ghost_ship":
            # 幽灵船（纯视觉）：跟随方向保持，寿命结束自动消散
            if self.lifetime <= 0:
                self.alive = False
        elif self.effect_type == "ghost_sailor_summon":
            # 水手召唤光（纯视觉）：0.9 秒后消散
            if self.lifetime <= 0:
                self.alive = False
        elif self.effect_type == "swamp":
            self.affect_targets(
                game_state,
                lambda target: (target.pos - self.pos).length() <= self.radius + getattr(target, "radius", 0),
                lambda target: target.apply_slow(self.data.get("slow", 0.7), 0.25) if hasattr(target, "apply_slow") else None,
            )
        elif self.effect_type == "black_hole":
            if self.owner is not None:
                self.owner.design_voidwalker_blackhole_timer = max(0.0, self.lifetime)
            # 缓慢吸附半径内所有角色（不吸附自身）
            pull_strength = float(self.data.get("pull", VOIDWALKER_BLACKHOLE_PULL_SPEED))
            for unit in game_state.get("characters", []):
                if not getattr(unit, "alive", False) or unit is self.owner:
                    continue
                offset = self.pos - unit.pos
                distance = offset.length()
                if distance <= 0.0 or distance > self.radius + getattr(unit, "radius", 0.0):
                    continue
                step = min(pull_strength * dt, distance)
                unit.pos += offset / distance * step
                if hasattr(unit, "update_rect"):
                    unit.update_rect()
            # 每 0.5 秒对距离施法者 100 内的所有其他角色造成真实伤害
            tick_timer = float(self.data.get("tick_timer", 0.0)) + dt
            interval = max(0.05, float(self.data.get("tick_interval", VOIDWALKER_BLACKHOLE_TICK_INTERVAL)))
            while tick_timer >= interval:
                tick_timer -= interval
                self.apply_black_hole_tick(game_state)
            self.data["tick_timer"] = tick_timer
            if self.lifetime <= 0:
                self.alive = False
        elif self.effect_type == "twin_white_lotus":
            owner = self.owner
            if owner is None or not getattr(owner, "alive", False):
                self.alive = False
            else:
                self.pos = pygame.Vector2(owner.pos)
                self.radius = float(self.data.get("radius", self.radius))
                interval = max(
                    0.05,
                    float(self.data.get("tick_interval", TWIN_MIRROR_WHITE_LOTUS_TICK)),
                )
                self.data["tick_accumulator"] = (
                    self.data.get("tick_accumulator", 0.0) + dt
                )
                while (
                    self.data["tick_accumulator"] + 1e-9 >= interval
                    and getattr(owner, "alive", False)
                ):
                    self.data["tick_accumulator"] -= interval
                    if hasattr(owner, "get_twin_mirror_form_max_hp"):
                        white_max_hp = owner.get_twin_mirror_form_max_hp("white")
                    else:
                        white_max_hp = owner.max_hp
                    heal_amount = white_max_hp * float(
                        self.data.get("heal_ratio", TWIN_MIRROR_WHITE_LOTUS_HEAL_RATIO)
                    )
                    radius = float(self.data.get("radius", self.radius))
                    for ally in game_state.get("characters", []):
                        if (
                            getattr(ally, "alive", False)
                            and ally.owner_id == owner.owner_id
                            and (ally.pos - self.pos).length()
                            <= radius + getattr(ally, "radius", 0)
                        ):
                            ally.heal(heal_amount)
                    for enemy in get_targetables(game_state):
                        if not enemy.alive or enemy.owner_id == owner.owner_id:
                            continue
                        if (
                            (enemy.pos - self.pos).length()
                            <= radius + getattr(enemy, "radius", 0)
                        ):
                            direction = enemy.pos - owner.pos
                            if direction.length_squared() == 0:
                                direction = random_unit_vector()
                            enemy.apply_knockback(
                                direction,
                                float(self.data.get("knockback", TWIN_MIRROR_WHITE_KNOCKBACK)),
                            )
                if self.lifetime <= 1e-9:
                    self.alive = False
        elif self.effect_type == "mirror_void":
            self.affect_targets(
                game_state,
                lambda target: (target.pos - self.pos).length() <= self.radius + getattr(target, "radius", 0),
                lambda target: self._pull_target(target, dt, self.data.get("pull", 55.0)),
            )
            if self.lifetime <= 1e-9:
                affected = [
                    target
                    for target in get_targetables(game_state)
                    if target.alive and target.owner_id != self.owner_id and (target.pos - self.pos).length() <= self.radius + getattr(target, "radius", 0)
                ]
                apply_aoe_damage(
                    self.pos,
                    self.radius,
                    self.data.get("damage", 55.0),
                    self.owner_id,
                    game_state,
                    source=self.owner,
                    damage_type="design_spell_mirror_shatter",
                )
                slow_amount = self.data.get("slow", 0.5)
                slow_duration = self.data.get("slow_duration", 3.0)
                for target in affected:
                    if hasattr(target, "apply_slow"):
                        target.apply_slow(slow_amount, slow_duration)
                self.alive = False
        elif self.effect_type == "gravity":
            pull_speed = float(self.data.get("pull", ASTRAL_GRAVITY_PULL_SPEED))
            tick_interval = float(self.data.get("tick_interval", ASTRAL_GRAVITY_TICK_INTERVAL))
            tick_damage = float(self.data.get(
                "tick_damage",
                self.data.get("dps", 0.0) * tick_interval,
            ))
            self.affect_targets(
                game_state,
                lambda target: (target.pos - self.pos).length() <= self.radius + getattr(target, "radius", 0),
                lambda target: self._pull_target(target, dt, pull_speed),
            )
            self.data["tick_accumulator"] = self.data.get("tick_accumulator", 0.0) + dt
            while self.data["tick_accumulator"] >= tick_interval - 1e-9:
                self.data["tick_accumulator"] -= tick_interval
                for target in get_targetables(game_state):
                    if not target.alive or target.owner_id == self.owner_id:
                        continue
                    if (target.pos - self.pos).length() <= self.radius + getattr(target, "radius", 0):
                        target.take_damage(
                            tick_damage,
                            source=self.owner,
                            damage_type="design_spell_gravity",
                            game_state=game_state,
                        )
        elif self.effect_type == "pillar":
            pillar_dps = self.data.get("dps", 25.0)
            soul_eater_mult = float(self.data.get("vs_soul_eater_mult", 1.0))

            def pillar_hit(target):
                pillar_damage = pillar_dps * dt
                if getattr(target, "job_name", None) == SOUL_EATER_JOB_NAME:
                    pillar_damage *= soul_eater_mult
                target.take_damage(
                    pillar_damage,
                    source=self.owner,
                    damage_type="design_spell_pillar",
                    game_state=game_state,
                )

            self.affect_targets(
                game_state,
                lambda target: (target.pos - self.pos).length() <= self.radius + getattr(target, "radius", 0),
                pillar_hit,
            )
            # 光启者在光柱内：每秒回复 4% 最大生命值（不要求光柱命中敌人）
            if (
                self.owner is not None
                and getattr(self.owner, "alive", False)
                and (self.owner.pos - self.pos).length() <= self.radius + getattr(self.owner, "radius", 0.0)
            ):
                heal_ratio = float(self.data.get("heal_ratio", ILLUMINATOR_PILLAR_HEAL_MAXHP_RATIO))
                if heal_ratio > 0:
                    self.owner.heal(self.owner.max_hp * heal_ratio * dt)
        elif self.effect_type == "fire_trail":
            trail_tick = float(self.data.get("tick_interval", HELLBRINGER_TRAIL_TICK_INTERVAL))
            self.data["tick_accumulator"] = self.data.get("tick_accumulator", 0.0) + dt
            owner = self.owner
            while self.data["tick_accumulator"] >= trail_tick - 1e-9:
                self.data["tick_accumulator"] -= trail_tick
                attack = None
                if owner is not None and getattr(owner, "alive", False):
                    try:
                        attack = float(owner.get_current_basic_damage())
                    except (AttributeError, TypeError, ValueError):
                        attack = None
                if attack is None:
                    attack = float(self.data.get("attack_snapshot", 0.0))
                damage_ratio = float(self.data.get("damage_ratio", 0.0))
                if damage_ratio > 0:
                    trail_damage = attack * damage_ratio
                else:
                    trail_damage = float(self.data.get("dps", 5.0)) * trail_tick

                def trail_burn(target):
                    target.take_damage(
                        trail_damage,
                        source=owner,
                        damage_type="design_spell_firetrail",
                        game_state=game_state,
                    )
                    if hasattr(target, "apply_hell_burn"):
                        target.apply_hell_burn(
                            1, HELLBRINGER_BURN_DURATION, owner,
                        )

                self.affect_targets(
                    game_state,
                    lambda target: (target.pos - self.pos).length() <= self.radius + getattr(target, "radius", 0),
                    trail_burn,
                )
        elif self.effect_type == "hell_ring":
            # 炼狱使者【焦土火圈】：原地不跟随，每 0.5 秒对圈内敌人造成 2% 其最大生命法术伤害
            tick = self.data.get("tick_interval", HELLBRINGER_RING_TICK)
            percent = self.data.get("hp_percent", HELLBRINGER_RING_HP_PERCENT)
            self.data["tick_accumulator"] = self.data.get("tick_accumulator", 0.0) + dt
            while self.data["tick_accumulator"] >= tick:
                self.data["tick_accumulator"] -= tick

                def ring_burn(target):
                    target.take_damage(
                        max(1.0, getattr(target, "max_hp", 0.0) * percent),
                        source=self.owner,
                        damage_type="design_spell_hellring",
                        game_state=game_state,
                    )

                self.affect_targets(
                    game_state,
                    lambda target: (target.pos - self.pos).length() <= self.radius + getattr(target, "radius", 0),
                    ring_burn,
                )
        elif self.effect_type == "construct":
            owner = self.owner
            if owner is not None and getattr(owner, "alive", False):
                owner._architect_game_state = game_state
                offset = owner.pos - self.pos
                distance = offset.length()
                if distance > 1e-6:
                    step = min(DESIGN_CONSTRUCT_MOVE_SPEED * dt, distance)
                    self.pos += offset.normalize() * step
                attack_cooldown = max(
                    0.0,
                    float(self.data.get("attack_cooldown", DESIGN_CONSTRUCT_ATTACK_INTERVAL)) - dt,
                )
                if hasattr(owner, "refresh_architect_constructs"):
                    owner.refresh_architect_constructs(game_state)
                if attack_cooldown <= 1e-9:
                    candidates = []
                    for target in get_targetables(game_state):
                        if not getattr(target, "alive", False) or target.owner_id == self.owner_id:
                            continue
                        if (target.pos - self.pos).length() > DESIGN_CONSTRUCT_ATTACK_RANGE:
                            continue
                        if (target.pos - owner.pos).length() > owner.get_current_attack_range():
                            continue
                        candidates.append(target)
                    if candidates:
                        target = min(
                            candidates,
                            key=lambda unit: (unit.pos - self.pos).length_squared(),
                        )
                        construct_damage = (
                            owner.get_current_basic_damage()
                            * DESIGN_CONSTRUCT_ATTACK_RATIO
                        )
                        target.take_damage(
                            construct_damage,
                            source=owner,
                            damage_type="true_design_construct_attack",
                            game_state=game_state,
                        )
                        attack_cooldown = DESIGN_CONSTRUCT_ATTACK_INTERVAL
                        game_state["beam_events"].append(
                            BeamEvent(self.pos, target.pos, (246, 246, 250))
                        )
                        spawn_attack_impact(
                            game_state, target.pos, (246, 246, 250),
                            radius=12, thickness=2, burst_count=6,
                        )
                    else:
                        attack_cooldown = 0.0
                self.data["attack_cooldown"] = attack_cooldown
                if hasattr(owner, "refresh_architect_constructs"):
                    owner.refresh_architect_constructs(game_state)
        elif self.effect_type == "arcane_field":
            if self.owner is None or not getattr(self.owner, "alive", False):
                self.alive = False
            else:
                tick = self.data.get("tick", MAGE_ARCANE_FIELD_TICK)
                self.data["tick_accumulator"] = self.data.get("tick_accumulator", 0.0) + dt
                while self.data["tick_accumulator"] >= tick:
                    self.data["tick_accumulator"] -= tick

                    def field_hit(target):
                        target.take_damage(
                            self.data.get("damage", MAGE_ARCANE_FIELD_DAMAGE),
                            source=self.owner,
                            damage_type="design_spell_arcane_field",
                            game_state=game_state,
                        )
                        if hasattr(target, "apply_slow"):
                            target.apply_slow(self.data.get("slow", MAGE_ARCANE_FIELD_SLOW), self.data.get("slow_duration", MAGE_ARCANE_FIELD_TICK))

                    self.affect_targets(
                        game_state,
                        lambda target: (target.pos - self.pos).length() <= self.radius + getattr(target, "radius", 0),
                        field_hit,
                    )
            if self.lifetime <= 0:
                self.alive = False
        elif self.effect_type == "sound_ring":
            if self.timer < self.data.get("delay", 0.0):
                return
            active_time = self.timer - self.data.get("delay", 0.0)
            start_radius = self.data.get("start_radius", 10.0)
            speed = self.data.get("expand_speed", 120.0)
            max_radius = self.data.get("max_radius", start_radius + speed)
            previous_radius = float(self.data.get("_swept_radius", start_radius))
            current_radius = min(max_radius, start_radius + active_time * speed)
            self.radius = current_radius
            # 扩散到最大半径后，短暂停留一帧再消失
            if current_radius >= max_radius - 0.5:
                hold = self.data.get("hold_after_max", 0.0) + dt
                self.data["hold_after_max"] = hold
                if hold >= 0.05:
                    self.alive = False
            if self.data.get("visual_only", False):
                self.data["_swept_radius"] = current_radius
                return
            def ring_hit(target):
                target_id = id(target)
                if target_id in self.hit_ids:
                    return
                distance = (target.pos - self.pos).length()
                band = self.data.get("thickness", 14.0) + getattr(target, "radius", 0)
                if (
                    distance <= current_radius + band
                    and distance >= max(0.0, previous_radius - band)
                ):
                    self.hit_ids.add(target_id)
                    hit_damage = self.data.get("damage", 40.0)
                    target.take_damage(hit_damage, source=self.owner, damage_type="design_spell_sound", game_state=game_state)
                    if hasattr(target, "apply_stun"):
                        target.apply_stun(self.data.get("stun", ACOUSTIC_WAVE_STUN))

            self.affect_targets(game_state, lambda target: True, ring_hit)
            self.data["_swept_radius"] = current_radius
        elif self.effect_type == "aurora":
            self.pos += self.velocity * dt
            direction = self.data.get("direction")
            if direction is None:
                direction = pygame.Vector2(self.velocity)
            else:
                direction = pygame.Vector2(direction)
            if direction.length_squared() > 0:
                direction = direction.normalize()
            else:
                direction = pygame.Vector2(1.0, 0.0)
            side_axis = pygame.Vector2(-direction.y, direction.x)
            half_width = float(self.data.get("width", AURORA_WALL_WIDTH)) * 0.5
            half_length = float(self.data.get("length", AURORA_WALL_LENGTH)) * 0.5

            def in_aurora_wall(target):
                delta = target.pos - self.pos
                target_radius = getattr(target, "radius", 0)
                return (
                    abs(delta.dot(direction)) <= half_length + target_radius
                    and abs(delta.dot(side_axis)) <= half_width + target_radius
                )

            def first_hit(target):
                target_id = id(target)
                if target_id in self.hit_ids:
                    return
                self.hit_ids.add(target_id)
                target.take_damage(self.data.get("damage", 60.0), source=self.owner, damage_type="design_spell_aurora", game_state=game_state)
                if hasattr(target, "apply_blind"):
                    target.apply_blind(self.data.get("blind", 2.0))
                if isinstance(target, Character):
                    target.design_aurora_burn = AURORA_BURN_STACKS
                    target.design_aurora_burn_timer = 0.0
                    target.design_aurora_burn_source = self.owner

            self.affect_targets(game_state, in_aurora_wall, first_hit)
            if not point_inside_arena(self.pos, self.radius + 4):
                self.alive = False
        elif self.effect_type == "water_fish":
            if self.owner is None or not getattr(self.owner, "alive", False):
                self.alive = False
            elif self.data.get("follow_owner", True):
                self.data["orbit_angle"] = self.data.get("orbit_angle", 0.0) + self.data.get("orbit_speed", 1.8) * dt
                angle = self.data["orbit_angle"]
                orbit_radius = self.data.get("orbit_radius", 24.0)
                bob = math.sin(self.timer * 3.0) * 3.0
                self.pos = pygame.Vector2(self.owner.pos) + pygame.Vector2(math.cos(angle), math.sin(angle)) * orbit_radius + pygame.Vector2(0, bob)
        elif self.effect_type == "sea_wave":
            if self.owner is None or not getattr(self.owner, "alive", False):
                self.alive = False
            elif self.timer >= self.data.get("delay", 0.0):
                if not self.data.get("returning", False):
                    start_pos = pygame.Vector2(self.pos)
                    self.pos += self.direction * self.data.get("speed", SEA_SAGE_WAVE_SPEED) * dt
                    self.data["travel"] = self.data.get("travel", 0.0) + (self.pos - start_pos).length()
                    self._sea_wave_collide(game_state, start_pos, self.pos)
                    if self.data.get("stage", 1) == 3:
                        if self.data.get("returning", False) or self.data.get("travel", 0.0) >= self.data.get("range", SEA_SAGE_WAVE_RANGE):
                            self.data["returning"] = True
                    else:
                        if self.data.get("travel", 0.0) >= self.data.get("range", SEA_SAGE_WAVE_RANGE):
                            self.alive = False
                if self.data.get("returning", False) and self.alive:
                    to_owner = self.owner.pos - self.pos
                    if to_owner.length_squared() > 0:
                        self.direction = to_owner.normalize()
                    self.pos += self.direction * self.data.get("return_speed", SEA_SAGE_WAVE_RETURN_SPEED) * dt
                    if (self.owner.pos - self.pos).length() <= self.owner.radius + self.radius:
                        self.owner.heal(self.data.get("return_heal", SEA_SAGE_WAVE_RETURN_HEAL))
                        self.owner.consume_all_sea_fish(game_state)
                        self.alive = False
        elif self.effect_type == "grave_field":
            self.radius = self.data.get("grave_base_radius", GRAVEKEEPER_FIELD_RADIUS) + int(self.data.get("grave_stacks", 0)) * GRAVEKEEPER_FIELD_STACK_RADIUS
            marker_present = any(
                effect.alive
                and effect.effect_type == "grave_marker"
                and effect.owner is self.owner
                and (effect.pos - self.pos).length() <= self.radius + getattr(effect, "radius", 0)
                for effect in game_state.get("design_effects", [])
            )
            slow_amount = GRAVEKEEPER_FIELD_EMPOWERED_SLOW if marker_present else GRAVEKEEPER_FIELD_SLOW
            self.affect_targets(
                game_state,
                lambda target: (target.pos - self.pos).length() <= self.radius + getattr(target, "radius", 0),
                lambda target: target.apply_slow(slow_amount, 0.25) if hasattr(target, "apply_slow") else None,
            )
            if self.data.get("grave_detonate", False) or self.lifetime <= 0:
                if self.owner is not None and hasattr(self.owner, "resolve_gravekeeper_field"):
                    self.owner.resolve_gravekeeper_field(self, game_state)
                else:
                    self.alive = False
        elif self.effect_type == "grave_wraith":
            max_hits = int(self.data.get("max_hits", 1))
            target = None
            target_distance = None
            for candidate in get_targetables(game_state):
                if not candidate.alive or candidate.owner_id == self.owner_id:
                    continue
                distance = (candidate.pos - self.pos).length_squared()
                if target is None or distance < target_distance:
                    target = candidate
                    target_distance = distance
            if target is not None:
                to_target = target.pos - self.pos
                if to_target.length_squared() > 0:
                    self.direction = to_target.normalize()
            if self.direction.length_squared() <= 0:
                self.direction = random_unit_vector()
            self.pos += self.direction * self.data.get("speed", GRAVEKEEPER_WRAITH_SPEED) * dt
            if target is not None:
                if (target.pos - self.pos).length() <= self.radius + getattr(target, "radius", 0):
                    hits_done = int(self.data.get("hits_done", 0))
                    target_id = id(target)
                    if self.hit_counts.get(target_id, 0.0) <= 0:
                        target.take_damage(
                            self.data.get("damage", GRAVEKEEPER_WRAITH_DAMAGE),
                            source=self.owner,
                            damage_type="design_spell_grave_wraith",
                            game_state=game_state,
                        )
                        if hasattr(target, "apply_slow"):
                            target.apply_slow(self.data.get("slow", GRAVEKEEPER_WRAITH_SLOW), self.data.get("slow_duration", GRAVEKEEPER_WRAITH_SLOW_DURATION))
                        hits_done += 1
                        self.data["hits_done"] = hits_done
                        self.hit_counts[target_id] = GRAVEKEEPER_GUARD_HIT_COOLDOWN if max_hits > 1 else 0.0
                        if hits_done >= max_hits:
                            self.alive = False
            if self.hit_counts:
                for hit_id in list(self.hit_counts):
                    self.hit_counts[hit_id] = max(0.0, self.hit_counts[hit_id] - dt)
            if not point_inside_arena(self.pos, self.radius + 4):
                self.alive = False

        elif self.effect_type == "joker_box":
            if self.lifetime <= 0:
                self.open_joker_box(game_state)

        elif self.effect_type == "grenadier_shell":
            launch_delay = float(self.data.get("launch_delay", 0.0))
            flight_time = max(0.01, float(self.data.get("flight_time", GRENADIER_SHELL_FLIGHT_TIME)))
            target = None
            for candidate in get_targetables(game_state):
                if not getattr(candidate, "alive", False):
                    continue
                if getattr(candidate, "owner_id", None) == self.owner_id:
                    continue
                if id(candidate) == self.data.get("target_id"):
                    target = candidate
                    break
            if target is not None:
                self.data["target_pos"] = pygame.Vector2(target.pos)
            if self.timer >= launch_delay + flight_time - 1e-9:
                if target is not None:
                    target.take_damage(
                        self.data.get("damage", GRENADIER_SHELL_BASE_DAMAGE),
                        source=self.owner,
                        damage_type=self.data.get("damage_type", "design_physical_mortar_shell"),
                        game_state=game_state,
                    )
                end_pos = pygame.Vector2(self.data.get("target_pos", self.pos))
                spawn_attack_impact(
                    game_state, end_pos, GRENADIER_SHELL_TRAIL_COLOR,
                    radius=18, thickness=3, burst_count=12,
                )
                self.alive = False
            elif self.timer >= launch_delay:
                p = clamp((self.timer - launch_delay) / flight_time, 0.0, 1.0)
                start = pygame.Vector2(self.data.get("start_pos", self.pos))
                end = pygame.Vector2(self.data.get("target_pos", self.pos))
                ground = start.lerp(end, p)
                arc = GRENADIER_SHELL_ARC_HEIGHT * 4.0 * p * (1.0 - p)
                self.pos = pygame.Vector2(ground.x, ground.y - arc)

        elif self.effect_type == "giant_sword":
            start = pygame.Vector2(self.data.get("start", self.pos))
            end = pygame.Vector2(self.data.get("end", self.pos))
            duration = max(
                0.01, float(self.data.get("duration", SWORD_SPIRIT_GIANT_SWORD_DURATION))
            )
            progress = clamp(self.timer / duration, 0.0, 1.0)
            eased = 1.0 - (1.0 - progress) * (1.0 - progress)
            self.pos = start.lerp(end, eased)

        elif self.effect_type == "fate_link":
            if self.lifetime <= 0:
                owner = self.owner
                if owner is not None and hasattr(owner, "resolve_weaver_fate_link"):
                    owner.resolve_weaver_fate_link(game_state)
                self.alive = False

        if self.lifetime <= 1e-9 and self.effect_type not in {"meteor", "black_hole"}:
            self.alive = False

    def open_joker_box(self, game_state):
        """惊吓魔盒打开：50% 三发飞刀，50% 范围恐惧。"""
        if not self.alive or self.effect_type != "joker_box":
            return None
        outcome = "daggers" if random.random() < JOKER_BOX_OPEN_CHANCE else "fear"
        self.data["joker_box_outcome"] = outcome
        if outcome == "daggers":
            self.fire_joker_daggers(game_state)
        else:
            self.fear_joker_targets(game_state)
        self.alive = False
        return outcome

    def fire_joker_daggers(self, game_state):
        owner = self.owner
        if owner is None or game_state is None:
            return 0
        target = None
        nearest_distance = None
        for unit in get_targetables(game_state):
            if not getattr(unit, "alive", False) or unit is owner:
                continue
            if getattr(unit, "owner_id", None) == self.owner_id:
                continue
            distance = (unit.pos - self.pos).length_squared()
            if nearest_distance is None or distance < nearest_distance:
                nearest_distance = distance
                target = unit
        if target is None:
            return 0
        try:
            attack_damage = float(owner.get_current_basic_damage())
        except (AttributeError, TypeError, ValueError):
            attack_damage = 0.0
        dagger_damage = attack_damage * JOKER_DAGGER_ATTACK_RATIO
        base_direction = target.pos - self.pos
        if base_direction.length_squared() <= 1e-9:
            base_direction = pygame.Vector2(1.0, 0.0)
        base_direction = base_direction.normalize()
        perpendicular = pygame.Vector2(-base_direction.y, base_direction.x)
        for index in range(JOKER_DAGGER_COUNT):
            offset = (index - (JOKER_DAGGER_COUNT - 1) * 0.5) * 6.0
            start = self.pos + perpendicular * offset
            aim = target.pos - start
            if aim.length_squared() <= 1e-9:
                aim = base_direction
            spawn_design_projectile(
                owner, game_state, aim, dagger_damage,
                "design_physical_joker_dagger", JOKER_DAGGER_COLOR,
                speed=JOKER_DAGGER_SPEED,
                max_range=JOKER_DAGGER_MAX_RANGE,
                visual_shape="crescent",
                visual_radius=6.0,
                stun_duration=JOKER_DAGGER_STUN_DURATION,
                start=start,
            )
        spawn_attack_impact(
            game_state, self.pos, JOKER_DAGGER_COLOR,
            radius=16, thickness=2, burst_count=10,
        )
        return JOKER_DAGGER_COUNT

    def fear_joker_targets(self, game_state):
        feared = 0
        for unit in get_targetables(game_state):
            if not getattr(unit, "alive", False):
                continue
            if getattr(unit, "owner_id", None) == self.owner_id:
                continue
            if (unit.pos - self.pos).length() > JOKER_FEAR_RADIUS + getattr(unit, "radius", 0.0):
                continue
            if hasattr(unit, "apply_fear"):
                unit.apply_fear(
                    JOKER_FEAR_DURATION, self.owner_id,
                    pygame.Vector2(self.pos), JOKER_FEAR_MOVE_SPEED_MULT,
                )
                feared += 1
        spawn_attack_impact(
            game_state, self.pos, JOKER_FEAR_COLOR,
            radius=26, thickness=3, burst_count=16,
        )
        return feared

    def _abyss_ray_resolve(self, game_state):
        if self.owner is None:
            self.alive = False
            return
        target = None
        target_id = self.data.get("target_id")
        for candidate in get_targetables(game_state):
            if id(candidate) == target_id and candidate.alive:
                target = candidate
                break
        if (
            target is not None
            and (target.pos - self.owner.pos).length() > ABYSS_RAY_RANGE
        ):
            target = None
        if target is not None:
            game_state["beam_events"].append(BeamEvent(self.pos + pygame.Vector2(0, -140), target.pos, ABYSS_EYE_COLOR))
            target.take_damage(self.data.get("damage", 80.0), source=self.owner, damage_type="true_design_abyss_ray", game_state=game_state)
            if hasattr(target, "apply_stun"):
                target.apply_stun(self.data.get("stun", 1.0))
            spawn_attack_impact(game_state, target.pos, ABYSS_EYE_COLOR, radius=22, thickness=4, burst_count=16)
            if (
                not target.alive
                and getattr(self.owner, "alive", False)
            ):
                self.owner.gain_mp_scaled(
                    ABYSS_RAY_MP_REFUND * 100.0,
                    "abyss_ray_kill_refund",
                )
        self.alive = False

    def _sea_wave_collide(self, game_state, start_pos, end_pos):
        stage = int(self.data.get("stage", 1))
        for target in get_targetables(game_state):
            if not target.alive or target.owner_id == self.owner_id:
                continue
            target_id = id(target)
            if target_id in self.hit_ids:
                continue
            if not segment_intersects_oriented_rect(
                target.pos,
                start_pos,
                end_pos,
                self.radius,
                self.data.get("length", SEA_SAGE_WAVE_LENGTH),
                getattr(target, "radius", 0),
            ):
                continue
            self.hit_ids.add(target_id)
            if stage == 1:
                target.take_damage(SEA_SAGE_WAVE_STAGE1_DAMAGE, source=self.owner, damage_type="design_spell_sea_wave_1", game_state=game_state)
                if hasattr(target, "apply_stun"):
                    target.apply_stun(SEA_SAGE_WAVE_STAGE1_STUN)
            elif stage == 2:
                target.take_damage(SEA_SAGE_WAVE_STAGE2_DAMAGE, source=self.owner, damage_type="design_spell_sea_wave_2", game_state=game_state)
                if hasattr(target, "apply_stun"):
                    target.apply_stun(SEA_SAGE_WAVE_STAGE2_STUN)
                if hasattr(target, "apply_slow"):
                    target.apply_slow(SEA_SAGE_WAVE_STAGE2_SLOW, SEA_SAGE_WAVE_SLOW_DURATION)
            else:
                target.take_damage(SEA_SAGE_WAVE_STAGE3_DAMAGE, source=self.owner, damage_type="design_spell_sea_wave_3", game_state=game_state)
                if hasattr(target, "apply_stun"):
                    target.apply_stun(SEA_SAGE_WAVE_STAGE3_STUN)
                self.data["returning"] = True
                break

    def _pull_and_damage(self, target, dt, game_state, dps, damage_type):
        offset = self.pos - target.pos
        if offset.length_squared() > 0 and hasattr(target, "apply_knockback"):
            direction = offset.normalize()
            target.pos += direction * min(self.data.get("pull", 40.0) * dt, offset.length())
            if hasattr(target, "update_rect"):
                target.update_rect()
        target.take_damage(dps * dt, source=self.owner, damage_type=damage_type, game_state=game_state)

    def apply_black_hole_tick(self, game_state):
        if game_state is None:
            return
        owner = self.owner
        center = owner.pos if owner is not None and getattr(owner, "alive", False) else self.pos
        radius = float(self.data.get("damage_radius", VOIDWALKER_BLACKHOLE_DAMAGE_RADIUS))
        tick_damage = float(self.data.get("tick_damage", VOIDWALKER_BLACKHOLE_DAMAGE_BASE))
        for unit in game_state.get("characters", []):
            if unit is owner or not getattr(unit, "alive", False):
                continue
            if (unit.pos - center).length() > radius + getattr(unit, "radius", 0.0):
                continue
            unit.take_damage(
                tick_damage,
                source=owner,
                damage_type="true_design_black_hole_tick",
                game_state=game_state,
            )

    def _pull_target(self, target, dt, strength):
        offset = self.pos - target.pos
        if offset.length_squared() <= 0:
            return
        direction = offset.normalize()
        target.pos += direction * min(strength * dt, offset.length())
        if hasattr(target, "update_rect"):
            target.update_rect()

    def fire_windstorm_blade(self, game_state, shot_index):
        living = [t for t in get_targetables(game_state) if t.alive and t.owner_id != self.owner_id]
        if living:
            chosen = random.choice(living)
            direction = chosen.pos - self.owner.pos
            if direction.length_squared() == 0:
                direction = random_unit_vector()
            direction = direction.normalize()
        else:
            direction = random_unit_vector()
        sway = float(self.data.get("sway_angle", 8.0))
        direction = direction.rotate((shot_index % 3 - 1) * sway)
        spawn_windstorm_blade_projectile(
            self.owner,
            game_state,
            direction,
            float(self.data.get("damage", WINDSTORM_FOX_SKILL_BLADE_DAMAGE)),
            self.data.get("damage_type", "design_physical_windstorm_blade"),
            speed=float(self.data.get("speed", 720.0)),
            max_range=float(self.data.get("max_range", 920.0)),
            apply_resist=bool(self.data.get("apply_resist", False)),
            lifesteal_ratio=float(self.data.get("lifesteal_ratio", 0.0)),
            ricochet=bool(self.data.get("ricochet", False)),
        )

    def collapse_gravity(self, game_state):
        for target in get_targetables(game_state):
            if not target.alive or target.owner_id == self.owner_id:
                continue
            if (target.pos - self.pos).length() <= self.radius + getattr(target, "radius", 0):
                offset = self.pos - target.pos
                if offset.length_squared() > 0:
                    direction = offset.normalize()
                    target.pos += direction * 60.0
                    if hasattr(target, "update_rect"):
                        target.update_rect()
                target.take_damage(60.0, source=self.owner, damage_type="design_spell_gravity_collapse", game_state=game_state)

    def draw(self, surface):
        overlay = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT), pygame.SRCALPHA)
        if self.effect_type == "trap":
            alpha = 60 if not self.data.get("hidden", True) else 28
            pygame.draw.circle(overlay, (140, 180, 220, alpha), (round(self.pos.x), round(self.pos.y)), round(self.radius))
        elif self.effect_type == "soul_chain":
            target_id = self.data.get("target_id")
            target = next((candidate for candidate in getattr(self.owner, "_design_cached_characters", []) if id(candidate) == target_id), None)
            chain = getattr(self.owner, "soul_arbiter_chains", {}).get(target_id) if self.owner is not None else None
            if chain is not None and target is not None and target.alive:
                start = (round(self.owner.pos.x), round(self.owner.pos.y))
                end = (round(target.pos.x), round(target.pos.y))
                pygame.draw.line(overlay, (*SOUL_ARBITER_EXECUTION_COLOR, 82), start, end, 7)
                pygame.draw.line(overlay, (*SOUL_ARBITER_EXECUTION_COLOR, 220), start, end, 2)
        elif self.effect_type == "equilibrium_mark":
            pulse = 0.55 + 0.45 * math.sin(self.timer * 8.0)
            outer_color = (*EQUILIBRIUM_MARK_COLOR, int(92 + 88 * pulse))
            inner_color = (*EQUILIBRIUM_MARK_GLOW, int(58 + 62 * pulse))
            center = (round(self.pos.x), round(self.pos.y))
            pygame.draw.circle(overlay, outer_color, center, round(self.radius), 2)
            pygame.draw.circle(overlay, inner_color, center, max(4, round(self.radius - 6)), 1)
        elif self.effect_type == "equilibrium_pulse":
            pulse_progress = clamp(self.timer / max(0.01, self.lifetime + self.timer), 0.0, 1.0)
            ring_radius = round(self.radius + pulse_progress * 28.0)
            alpha = int(180 * (1.0 - pulse_progress))
            center = (round(self.pos.x), round(self.pos.y))
            pygame.draw.circle(overlay, (*EQUILIBRIUM_PULSE_COLOR, max(36, alpha)), center, ring_radius, 3)
            pygame.draw.circle(overlay, (*EQUILIBRIUM_MARK_GLOW, max(24, alpha // 2)), center, max(2, ring_radius - 6), 1)
        elif self.effect_type == "skill_precast":
            progress = clamp(1.0 - self.lifetime / max(0.1, SKILL_PRECAST_DURATION), 0.0, 1.0)
            alpha = int(210 * (1.0 - progress))
            center = (round(self.pos.x), round(self.pos.y))
            outer_r = round(self.radius * (2.4 - 1.4 * progress))
            pygame.draw.circle(overlay, (255, 226, 130, max(24, alpha)), center, outer_r, 3)
            pygame.draw.circle(overlay, (255, 250, 220, max(16, alpha // 2)), center, max(2, outer_r - 5), 1)
            inner_r = round(self.radius * (0.4 + 0.8 * progress))
            pygame.draw.circle(overlay, (255, 240, 180, max(30, alpha)), center, inner_r, 2)
            for i in range(4):
                orbit_angle = self.timer * 5.0 + math.tau * i / 4
                orbit_r = max(2.0, self.radius * (2.6 - 2.2 * progress))
                dot = pygame.Vector2(center) + pygame.Vector2(math.cos(orbit_angle), math.sin(orbit_angle)) * orbit_r
                pygame.draw.circle(overlay, (255, 255, 220, max(40, alpha)), (round(dot.x), round(dot.y)), 2)
        elif self.effect_type == "rail_track":
            half_len = float(self.data.get("length", RAIL_LENGTH)) * 0.5
            width = float(self.data.get("width", RAIL_WIDTH))
            perp = pygame.Vector2(-self.direction.y, self.direction.x)
            for rail_side in (-1.0, 1.0):
                offset_vec = perp * (width * 0.5 - 5.0) * rail_side
                for segment_index in range(12):
                    t = -1.0 + 2.0 * segment_index / 11.0
                    p = self.pos + self.direction * (t * half_len) + offset_vec
                    pb = p - self.direction * (half_len / 14.0)
                    alpha_rail = int(200 * clamp(t, 0.0, 1.0)) + 20
                    pygame.draw.line(
                        overlay,
                        (*RAIL_TRACK_COLOR, max(40, alpha_rail)),
                        (round(pb.x), round(pb.y)),
                        (round(p.x), round(p.y)),
                        3,
                    )
        elif self.effect_type == "rail_train":
            length = float(self.data.get("length", RAIL_LENGTH))
            width = float(self.data.get("width", RAIL_WIDTH))
            angle = -math.degrees(math.atan2(self.direction.y, self.direction.x))
            car_surface = pygame.Surface((int(length) + 60, int(width) + 24), pygame.SRCALPHA)
            cy = car_surface.get_height() // 2
            body_rect = pygame.Rect(28, cy - int(width / 2), int(length), int(width))
            pygame.draw.rect(car_surface, (*RAIL_BODY_COLOR, 240), body_rect, border_radius=8)
            pygame.draw.rect(car_surface, (92, 100, 108, 240), body_rect, 2, border_radius=8)
            nose_rect = pygame.Rect(int(length) + 12, cy - int(width / 2) + 6, 30, int(width) - 12)
            pygame.draw.rect(car_surface, (*RAIL_LIGHT_COLOR, 255), nose_rect, border_radius=6)
            pygame.draw.circle(car_surface, (255, 255, 235, 255), (int(length) + 24, cy - 8), 5)
            for box_index in range(4):
                window_x = 48 + box_index * 96
                pygame.draw.rect(car_surface, (58, 64, 72, 235), (window_x, cy - int(width * 0.28), 46, int(width * 0.5)), border_radius=5)
            for wheel_x in (70, 170, 270, int(length) - 70):
                pygame.draw.circle(car_surface, (36, 40, 46, 255), (wheel_x, cy + int(width / 2) - 2), 6)
            rotated_car = pygame.transform.rotozoom(car_surface, angle, 1.0)
            overlay.blit(rotated_car, rotated_car.get_rect(center=(round(self.pos.x), round(self.pos.y))))
        elif self.effect_type == "valkyrie_landing":
            progress = clamp(1.0 - self.lifetime / max(0.1, VALKYRIE_LANDING_LIFETIME), 0.0, 1.0)
            alpha = int(230 * (1.0 - progress))
            center = (round(self.pos.x), round(self.pos.y))
            # 落地冲击环：向外扩散
            ring_radius = round(8.0 + progress * (self.radius * 1.25))
            pygame.draw.circle(overlay, (*VALKYRIE_LANDING_COLOR, max(30, alpha)), center, ring_radius, 4)
            pygame.draw.circle(overlay, (255, 250, 224, max(20, alpha // 3)), center, max(3, ring_radius - 6), 2)
            # 上升光柱：从地面冲向天空
            column_height = round(46.0 + (1.0 - progress) * 34.0)
            column_alpha = max(28, alpha)
            glow_rect = pygame.Rect(center[0] - 7, center[1] - column_height, 14, column_height)
            pygame.draw.rect(overlay, (*VALKYRIE_LANDING_COLOR, column_alpha), glow_rect, border_radius=5)
            pygame.draw.rect(overlay, (255, 252, 230, max(18, column_alpha - 40)), glow_rect.inflate(6, 8), border_radius=7)
            # 光柱顶部尖刺
            tip_y = center[1] - column_height
            pygame.draw.polygon(
                overlay,
                (*VALKYRIE_LANDING_COLOR, column_alpha),
                [(center[0] - 10, tip_y), (center[0] + 10, tip_y), (center[0], tip_y - 16)],
            )
            # 地面散落火花
            for index in range(8):
                angle = math.tau * index / 8 + progress * 0.6
                spark_radius = round(14.0 + progress * (self.radius * 1.15))
                spark_pos = (
                    round(center[0] + math.cos(angle) * spark_radius),
                    round(center[1] + math.sin(angle) * spark_radius * 0.35),
                )
                pygame.draw.circle(overlay, (*VALKYRIE_LANDING_COLOR, max(16, alpha // 2)), spark_pos, 2)
        elif self.effect_type == "abyss_charge":
            pulse = 0.5 + 0.5 * math.sin(self.timer * 9.0)
            alpha = int(90 + 90 * pulse)
            center = (round(self.pos.x), round(self.pos.y))
            pygame.draw.circle(overlay, (*ABYSS_EYE_COLOR, alpha), center, round(self.radius * (0.6 + 0.4 * pulse)))
            pygame.draw.circle(overlay, (*ABYSS_EYE_COLOR, min(255, alpha + 40)), center, max(4, round(self.radius * 0.9)), 3)
            pygame.draw.line(overlay, (*ABYSS_EYE_COLOR, alpha), (center[0] - 18, center[1]), (center[0] - self.radius - 8, center[1]), 2)
            pygame.draw.line(overlay, (*ABYSS_EYE_COLOR, alpha), (center[0] + 18, center[1]), (center[0] + self.radius + 8, center[1]), 2)
        elif self.effect_type == "flame_ring":
            alpha = int(110 * clamp(self.lifetime / max(0.1, self.data.get("lifetime", 1.0)), 0.0, 1.0))
            center = (round(self.pos.x), round(self.pos.y))
            pygame.draw.circle(overlay, (232, 86, 52, max(24, alpha)), center, round(self.radius), 5)
            pygame.draw.circle(overlay, (255, 180, 92, max(18, alpha // 2)), center, max(3, round(self.radius - 4)), 2)
        elif self.effect_type == "rift_line":
            alpha = int(130 * clamp(self.lifetime / max(0.1, self.data.get("lifetime", 1.0)), 0.0, 1.0))
            direction = self.data.get("direction", pygame.Vector2(0, 0))
            length = float(self.data.get("length", RIFT_DASH_DISTANCE))
            start_pos = self.pos - direction * length * 0.5
            end_pos = self.pos + direction * length * 0.5
            perp = pygame.Vector2(-direction.y, direction.x) * self.radius
            points = [
                (round(start_pos.x + perp.x), round(start_pos.y + perp.y)),
                (round(end_pos.x + perp.x), round(end_pos.y + perp.y)),
                (round(end_pos.x), round(end_pos.y)),
                (round(end_pos.x - perp.x), round(end_pos.y - perp.y)),
                (round(start_pos.x - perp.x), round(start_pos.y - perp.y)),
            ]
            pygame.draw.polygon(overlay, (*RIFT_BLUE, max(26, alpha)), points)
            pygame.draw.line(overlay, (*RIFT_BLUE, min(255, alpha + 30)), (round(start_pos.x), round(start_pos.y)), (round(end_pos.x), round(end_pos.y)), 4)
            pygame.draw.line(overlay, (224, 244, 255, max(30, alpha)), (round(start_pos.x), round(start_pos.y)), (round(end_pos.x), round(end_pos.y)), 2)
        elif self.effect_type == "rift_field":
            pulse = 0.5 + 0.5 * math.sin(self.timer * 6.0)
            alpha = int(70 + 60 * pulse)
            rift_start = self.data.get("start_pos", self.pos)
            rift_end = self.data.get("end_pos", self.pos)
            start_center = (round(rift_start.x), round(rift_start.y))
            end_center = (round(rift_end.x), round(rift_end.y))
            width = max(3, round(self.radius * 2))
            pygame.draw.line(
                overlay, (*RIFT_BLUE, alpha),
                start_center, end_center, width,
            )
            pygame.draw.line(
                overlay, (*RIFT_BLUE, min(255, alpha + 40)),
                start_center, end_center, max(2, width // 3),
            )
            pygame.draw.circle(
                overlay, (*RIFT_BLUE, min(255, alpha + 30)),
                end_center, max(4, round(self.radius * 0.8)), 2,
            )
        elif self.effect_type == "soul_slash":
            pulse = 0.5 + 0.5 * math.sin(self.timer * 24.0)
            center = (round(self.pos.x), round(self.pos.y))
            pygame.draw.circle(overlay, (*SOUL_SLASH_COLOR, int(70 + 80 * pulse)), center, round(4 + 4 * pulse))
        elif self.effect_type == "charge_siphon":
            # 吸能流光：飞行光点 + 累积拖尾（沿起点→充能师方向渐隐）
            owner = self.owner
            if owner is not None and getattr(owner, "alive", False):
                start_vec = pygame.Vector2(self.data.get("start_pos", pygame.Vector2(self.pos)))
                progress = clamp(self.timer / max(0.001, CHARGE_SIPHON_FX_DURATION), 0.0, 1.0)
                flow = start_vec - owner.pos
                flow_len = flow.length()
                flow_dir = flow / flow_len if flow_len > 0.001 else pygame.Vector2(1, 0)
                center = (round(self.pos.x), round(self.pos.y))
                pygame.draw.circle(overlay, (*CHARGE_GOLD, 200), center, 3)
                pygame.draw.circle(overlay, (255, 244, 190, 220), center, 1)
                # 拖尾：往回 3 段渐隐小点
                for i in range(3):
                    tail_p = self.pos + flow_dir * (6 + i * 7)
                    pygame.draw.circle(overlay, (*CHARGE_GOLD, max(24, 120 - i * 34)), (round(tail_p.x), round(tail_p.y)), max(1, 2 - i // 2))
        elif self.effect_type == "laze":
            # 激光滋人：从充能师到目标的细激光束（红芯 + 白炽描边）
            owner = self.owner
            if owner is not None and getattr(owner, "alive", False):
                start = (round(owner.pos.x), round(owner.pos.y))
                end = (round(self.pos.x), round(self.pos.y))
                pulse = 0.7 + 0.3 * math.sin(self.timer * 20.0)
                pygame.draw.line(overlay, (*LAZE_COLOR, int(150 * pulse)), start, end, 7)
                pygame.draw.line(overlay, (*LAZE_CORE_COLOR, int(235 * pulse)), start, end, 3)
        elif self.effect_type == "pierce_ray":
            # 贯穿激光：宽 50 的粗光束（红晕外层 + 白炽内核），贯穿全场
            owner = self.owner
            if owner is not None and getattr(owner, "alive", False):
                start_pos = self.pos - self.direction * 750.0
                end_pos = self.pos + self.direction * 750.0
                perp = pygame.Vector2(-self.direction.y, self.direction.x)
                half = RAY_WIDTH / 2.0
                pulse = 0.85 + 0.15 * math.sin(self.timer * 14.0)
                outer_color = (*RAY_COLOR, int(70 * pulse))
                inner_color = (*RAY_CORE_COLOR, int(180 * pulse))
                poly = [
                    (round(start_pos.x + perp.x * half), round(start_pos.y + perp.y * half)),
                    (round(end_pos.x + perp.x * half), round(end_pos.y + perp.y * half)),
                    (round(end_pos.x), round(end_pos.y)),
                    (round(end_pos.x - perp.x * half), round(end_pos.y - perp.y * half)),
                    (round(start_pos.x - perp.x * half), round(start_pos.y - perp.y * half)),
                ]
                pygame.draw.polygon(overlay, outer_color, poly)
                pygame.draw.line(overlay, inner_color, (round(start_pos.x), round(start_pos.y)), (round(end_pos.x), round(end_pos.y)), 5)
                pygame.draw.line(overlay, (*LAZE_CORE_COLOR, int(90 * pulse)), (round(start_pos.x), round(start_pos.y)), (round(end_pos.x), round(end_pos.y)), 10)
        elif self.effect_type == "ghost_ship":
            # 幽灵船：半透明幽灵青船体（船底弧+船帮+桅杆），朝向 direction
            ship_direction = self.direction if self.direction.length_squared() > 0 else pygame.Vector2(1, 0)
            ship_direction = ship_direction.normalize()
            perp_vec = pygame.Vector2(-ship_direction.y, ship_direction.x)
            half_len = GHOST_SHIP_LEN * 0.5
            hull_half = 9.0
            pos_v = pygame.Vector2(self.pos)
            bow = pos_v + ship_direction * half_len
            stern = pos_v - ship_direction * half_len
            # 船底弧（用线段多边形轮廓）
            hull_alpha = GHOST_SHIP_ALPHA
            ship_color = (*GHOST_SHIP_COLOR, hull_alpha)
            # 船帮（侧舷）上半部分：梯形
            side_points = [
                (round(stern.x + perp_vec.x * hull_half), round(stern.y + perp_vec.y * hull_half)),
                (round(bow.x + perp_vec.x * hull_half), round(bow.y + perp_vec.y * hull_half)),
                (round(bow.x - perp_vec.x * hull_half * 0.6), round(bow.y - perp_vec.y * hull_half * 0.6)),
                (round(stern.x - perp_vec.x * hull_half), round(stern.y - perp_vec.y * hull_half)),
            ]
            pygame.draw.polygon(overlay, ship_color, side_points)
            # 船底（下方弧线）
            arc_rect = pygame.Rect(0, 0, round(GHOST_SHIP_LEN), round(hull_half * 2))
            arc_rect.center = (round(pos_v.x), round(pos_v.y) + 6)
            pygame.draw.arc(overlay, (*GHOST_SHIP_COLOR, min(255, hull_alpha + 40)), arc_rect, 0.0, math.pi, 2)
            # 桅杆 + 帆（中心竖线 + 顶部小三角）
            mast_top = pos_v - ship_direction * (half_len * 0.1) + perp_vec * (hull_half + 14.0)
            mast_base = pos_v - ship_direction * (half_len * 0.1) + perp_vec * hull_half
            pygame.draw.line(overlay, (*GHOST_SHIP_COLOR, min(255, hull_alpha + 30)), (round(mast_base.x), round(mast_base.y)), (round(mast_top.x), round(mast_top.y)), 2)
            sail_tip = mast_top + perp_vec * 9.0
            pygame.draw.polygon(
                overlay,
                (*GHOST_SHIP_COLOR, hull_alpha - 20),
                [(round(mast_top.x), round(mast_top.y)), (round(sail_tip.x), round(sail_tip.y)), (round(mast_base.x + perp_vec.x * 3), round(mast_base.y + perp_vec.y * 3))],
            )
        elif self.effect_type == "ghost_sailor_summon":
            # 水手召唤：幽绿扩散光环 + 两道水花升起点
            pulse = clamp(self.timer / max(0.01, self.lifetime + self.timer), 0.0, 1.0)
            alpha = int(160 * (1.0 - pulse))
            ring_r = round(self.radius + pulse * 22.0)
            center_fx = (round(self.pos.x), round(self.pos.y))
            pygame.draw.circle(overlay, (*GHOST_SHIP_COLOR, max(20, alpha)), center_fx, ring_r, 2)
            pygame.draw.circle(overlay, (116, 218, 142, max(16, alpha // 2)), center_fx, max(2, ring_r - 5), 1)
            # 两缕向上水花
            for side in (-1.0, 1.0):
                base = pygame.Vector2(self.pos) + pygame.Vector2(side * 10.0, 4.0)
                tip = base + pygame.Vector2(side * 3.0, -14.0)
                pygame.draw.line(overlay, (116, 218, 142, max(24, alpha)), (round(base.x), round(base.y)), (round(tip.x), round(tip.y)), 2)
        elif self.effect_type == "meteor":
            pygame.draw.circle(overlay, (255, 180, 110, 70), (round(self.pos.x), round(self.pos.y)), round(self.radius))
            pygame.draw.circle(overlay, (255, 220, 160, 180), (round(self.pos.x), round(self.pos.y)), round(self.radius), 2)
        elif self.effect_type == "ronin_swallow":
            total = max(0.01, float(self.data.get("lifetime", 0.22)))
            progress = clamp(1.0 - self.lifetime / total, 0.0, 1.0)
            direction = self.direction if self.direction.length_squared() > 0 else pygame.Vector2(1.0, 0.0)
            base_angle = math.atan2(direction.y, direction.x)
            half_angle = math.radians(RONIN_SWALLOW_HALF_ANGLE)
            radius = float(self.radius)
            cx, cy = round(self.pos.x), round(self.pos.y)
            alpha = int(205 * max(0.0, 1.0 - progress) ** 1.15)
            if alpha > 0:
                steps = 18
                points = [(cx, cy)]
                for index in range(steps + 1):
                    angle = base_angle - half_angle + 2.0 * half_angle * index / steps
                    reach = radius * (0.80 + 0.20 * min(1.0, progress * 2.5))
                    points.append((round(cx + math.cos(angle) * reach), round(cy + math.sin(angle) * reach)))
                pygame.draw.polygon(overlay, (*RONIN_SWALLOW_COLOR, max(18, alpha // 4)), points)
                pygame.draw.lines(overlay, (*RONIN_SWALLOW_COLOR, alpha), False, points[1:], 3)
                tip = (round(cx + math.cos(base_angle) * radius), round(cy + math.sin(base_angle) * radius))
                pygame.draw.line(overlay, (250, 250, 255, alpha), (cx, cy), tip, 2)
                pygame.draw.circle(overlay, (*RONIN_SWALLOW_COLOR, alpha), tip, 4)
        elif self.effect_type == "black_hole":
            cx = round(self.pos.x)
            cy = round(self.pos.y)
            breath = 0.5 + 0.5 * math.sin(self.timer * 4.0)
            # 280 吸附范围
            pygame.draw.circle(overlay, (*VOIDWALKER_BLACKHOLE_COLOR, 38), (cx, cy), round(self.radius))
            pygame.draw.circle(overlay, (*VOIDWALKER_BLACKHOLE_COLOR, 120), (cx, cy), round(self.radius), 2)
            # 100 真实伤害范围
            damage_radius = float(self.data.get("damage_radius", VOIDWALKER_BLACKHOLE_DAMAGE_RADIUS))
            pygame.draw.circle(overlay, (46, 32, 88, int(60 + 40 * breath)), (cx, cy), round(damage_radius))
            pygame.draw.circle(
                overlay, (*VOIDWALKER_BLACKHOLE_CORE_COLOR, int(100 + 70 * breath)),
                (cx, cy), round(damage_radius), 2,
            )
            # 旋转的引力漩涡
            for index in range(8):
                angle = self.timer * 1.4 + index * math.tau / 8.0
                inner_radius = 24
                outer_radius = 72 + 45 * math.sin(self.timer * 1.8 + index * 1.3)
                start = (
                    round(cx + math.cos(angle) * inner_radius),
                    round(cy + math.sin(angle) * inner_radius),
                )
                end = (
                    round(cx + math.cos(angle + 0.75) * outer_radius),
                    round(cy + math.sin(angle + 0.75) * outer_radius),
                )
                pygame.draw.line(overlay, (*VOIDWALKER_BLACKHOLE_CORE_COLOR, 95), start, end, 2)
            # 奇点核心
            pygame.draw.circle(overlay, (14, 10, 28, 235), (cx, cy), 20)
            pygame.draw.circle(overlay, (*VOIDWALKER_BLACKHOLE_CORE_COLOR, 200), (cx, cy), 27, 2)
        elif self.effect_type in {"swamp", "gravity", "pillar", "fire_trail", "black_hole", "tiger_blood_trail", "hell_ring"}:
            color_map = {
                "swamp": (112, 90, 64),
                "gravity": (156, 118, 220),
                "pillar": (250, 244, 176),
                "fire_trail": (220, 88, 42),
                "black_hole": (74, 64, 122),
                "tiger_blood_trail": (210, 70, 58),
                "hell_ring": HELLBRINGER_RING_COLOR,
            }
            color = self.data.get("color", color_map.get(self.effect_type, (180, 180, 180)))
            pygame.draw.circle(overlay, (*color, 72), (round(self.pos.x), round(self.pos.y)), round(self.radius))
            pygame.draw.circle(overlay, (*color, 180), (round(self.pos.x), round(self.pos.y)), round(self.radius), 2)
        elif self.effect_type == "grave_field":
            alpha = 72 + min(50, int(self.data.get("grave_stacks", 0)) * 12)
            center = (round(self.pos.x), round(self.pos.y))
            pygame.draw.circle(overlay, (*GRAVEKEEPER_FIELD_COLOR, alpha), center, round(self.radius))
            pygame.draw.circle(overlay, (*GRAVEKEEPER_FIELD_EDGE_COLOR, 200), center, round(self.radius), 2)
            if self.data.get("grave_stacks", 0) > 0:
                for index in range(int(self.data.get("grave_stacks", 0))):
                    ring_radius = max(8, round(self.radius - 8 - index * 5))
                    pygame.draw.circle(overlay, (108, 84, 66, 100), center, ring_radius, 1)
        elif self.effect_type == "grave_marker":
            alpha = max(40, int(220 * clamp(self.lifetime / max(0.1, GRAVEKEEPER_MARKER_DURATION), 0.0, 1.0)))
            center = (round(self.pos.x), round(self.pos.y))
            body = pygame.Rect(0, 0, max(10, round(self.radius * 0.95)), max(18, round(self.radius * 1.8)))
            body.center = center
            top = pygame.Rect(0, 0, max(8, round(body.width * 0.72)), max(8, round(body.height * 0.36)))
            top.center = (center[0], center[1] - round(body.height * 0.18))
            pygame.draw.rect(overlay, (*GRAVEKEEPER_MARKER_COLOR, alpha), body, border_radius=2)
            pygame.draw.rect(overlay, (*GRAVEKEEPER_MARKER_EDGE_COLOR, min(255, alpha + 35)), body, 2, border_radius=2)
            pygame.draw.rect(overlay, (*GRAVEKEEPER_MARKER_COLOR, alpha), top, border_radius=2)
            pygame.draw.line(overlay, (126, 126, 132, min(255, alpha + 20)), (body.left + 3, body.centery - 2), (body.right - 4, body.centery + 4), 1)
            pygame.draw.line(overlay, (74, 74, 78, min(255, alpha + 20)), (body.left + 4, body.top + 5), (body.right - 3, body.bottom - 6), 1)
        elif self.effect_type == "grave_wraith":
            is_guard = int(self.data.get("max_hits", 1)) > 1
            alpha = 90 + max(0, int(90 * clamp(self.lifetime / max(0.1, self.data.get("lifetime", 1.0)), 0.0, 1.0)))
            center = (round(self.pos.x), round(self.pos.y))
            direction = self.direction if self.direction.length_squared() > 0 else pygame.Vector2(1, 0)
            trail_start = (round(self.pos.x - direction.x * self.radius * 1.6), round(self.pos.y - direction.y * self.radius * 1.6))
            pygame.draw.line(overlay, (*GRAVEKEEPER_WRAITH_TRAIL_COLOR, 120), trail_start, center, max(2, round(self.radius * 0.55)))
            body_color = GRAVEKEEPER_WRAITH_COLOR if not is_guard else (168, 226, 178)
            pygame.draw.circle(overlay, (*body_color, alpha), center, round(self.radius))
            pygame.draw.polygon(
                overlay,
                (*GRAVEKEEPER_WRAITH_TRAIL_COLOR, min(255, alpha + 25)),
                [
                    (center[0], center[1] - self.radius),
                    (center[0] + self.radius, center[1]),
                    (center[0], center[1] + self.radius),
                    (center[0] - self.radius, center[1]),
                ],
            )
            if is_guard:
                pygame.draw.circle(overlay, (150, 226, 166, min(255, alpha + 10)), center, round(self.radius + 3), 2)
        elif self.effect_type == "joker_box":
            bob = math.sin(self.timer * 5.0) * 1.4
            cx = round(self.pos.x)
            cy = round(self.pos.y + bob)
            size = max(7, round(self.radius * 0.95))
            # 地面阴影
            pygame.draw.ellipse(
                overlay, (8, 10, 18, 70),
                pygame.Rect(cx - size - 4, cy + size + 3, size * 2 + 8, max(4, size // 2)),
            )
            # 白色小正方体（等距三面）
            top = [
                (cx, cy - size),
                (cx + size, cy - round(size * 0.42)),
                (cx, cy + round(size * 0.18)),
                (cx - size, cy - round(size * 0.42)),
            ]
            left = [
                (cx - size, cy - round(size * 0.42)),
                (cx, cy + round(size * 0.18)),
                (cx, cy + round(size * 1.18)),
                (cx - size, cy + round(size * 0.58)),
            ]
            right = [
                (cx, cy + round(size * 0.18)),
                (cx + size, cy - round(size * 0.42)),
                (cx + size, cy + round(size * 0.58)),
                (cx, cy + round(size * 1.18)),
            ]
            pygame.draw.polygon(overlay, (*JOKER_BOX_COLOR, 252), top)
            pygame.draw.polygon(overlay, (*JOKER_BOX_SIDE_COLOR, 248), left)
            pygame.draw.polygon(overlay, (191, 193, 204, 248), right)
            for face in (top, left, right):
                pygame.draw.polygon(overlay, (*JOKER_BOX_EDGE_COLOR, 238), face, 1)
            # 撞色红蓝缎带装饰
            pygame.draw.line(
                overlay, (*JOKER_BOX_ACCENT_COLOR, 220),
                (cx - round(size * 0.58), cy - round(size * 0.12)),
                (cx - round(size * 0.12), cy + round(size * 0.32)), 2,
            )
            pygame.draw.line(
                overlay, (78, 120, 214, 200),
                (cx + round(size * 0.18), cy + round(size * 0.42)),
                (cx + round(size * 0.62), cy + round(size * 0.12)), 2,
            )
            pygame.draw.line(
                overlay, (255, 255, 255, 235),
                (cx - round(size * 0.6), cy - round(size * 0.38)),
                (cx - round(size * 0.08), cy - round(size * 0.75)), 1,
            )
            pulse = 0.5 + 0.5 * math.sin(self.timer * 7.0)
            pygame.draw.circle(
                overlay, (*JOKER_BOX_COLOR, int(80 + 120 * pulse)),
                (cx, cy - size - 3), 2,
            )
        elif self.effect_type == "grenadier_shell":
            launch_delay = float(self.data.get("launch_delay", 0.0))
            flight_time = max(0.01, float(self.data.get("flight_time", GRENADIER_SHELL_FLIGHT_TIME)))
            start = pygame.Vector2(self.data.get("start_pos", self.pos))
            end = pygame.Vector2(self.data.get("target_pos", self.pos))

            def arc_point(t):
                ground = start.lerp(end, t)
                return pygame.Vector2(
                    ground.x,
                    ground.y - GRENADIER_SHELL_ARC_HEIGHT * 4.0 * t * (1.0 - t),
                )

            if self.timer < launch_delay:
                pygame.draw.circle(
                    overlay, (*GRENADIER_SHELL_TRAIL_COLOR, 70),
                    (round(start.x), round(start.y)), 3, 1,
                )
            else:
                p = clamp((self.timer - launch_delay) / flight_time, 0.0, 1.0)
                # 整条抛物线弹道的淡色虚线预示
                arc_steps = 20
                for index in range(arc_steps):
                    if index % 2:
                        continue
                    t0 = index / arc_steps
                    t1 = (index + 1) / arc_steps
                    point_a = arc_point(t0)
                    point_b = arc_point(t1)
                    pygame.draw.line(
                        overlay, (*GRENADIER_SHELL_TRAIL_COLOR, 50),
                        (round(point_a.x), round(point_a.y)),
                        (round(point_b.x), round(point_b.y)), 1,
                    )
                # 已飞过段的火焰拖尾
                trail_start_t = max(0.0, p - 0.30)
                trail_points = [
                    arc_point(trail_start_t + (p - trail_start_t) * step / 8.0)
                    for step in range(9)
                ]
                if len(trail_points) >= 2 and p > 0.0:
                    trail_coords = [(round(q.x), round(q.y)) for q in trail_points]
                    pygame.draw.lines(
                        overlay, (*GRENADIER_SHELL_TRAIL_COLOR, 170),
                        False, trail_coords, 4,
                    )
                    pygame.draw.lines(
                        overlay, (255, 236, 196, 205),
                        False, trail_coords[4:], 2,
                    )
                head = arc_point(p)
                ground = start.lerp(end, p)
                # 落点警示圈与地面影子
                pygame.draw.circle(
                    overlay, (*GRENADIER_SHELL_TARGET_COLOR, int(75 + 105 * min(1.0, p * 1.4))),
                    (round(end.x), round(end.y)), 16, 2,
                )
                pygame.draw.ellipse(
                    overlay, (10, 12, 16, 65),
                    pygame.Rect(round(ground.x - 9), round(ground.y - 2), 18, 6),
                )
                head_pos = (round(head.x), round(head.y))
                pygame.draw.circle(overlay, (*GRENADIER_SHELL_TRAIL_COLOR, 120), head_pos, 9)
                pygame.draw.circle(overlay, (*GRENADIER_SHELL_COLOR, 252), head_pos, 5)
                pygame.draw.circle(overlay, (218, 228, 198, 240), (head_pos[0] - 1, head_pos[1] - 1), 2)
                if p > 0.08:
                    behind = arc_point(p - 0.08)
                    pygame.draw.line(
                        overlay, (*GRENADIER_SHELL_TRAIL_COLOR, 225),
                        (round(behind.x), round(behind.y)), head_pos, 4,
                    )
                    pygame.draw.line(
                        overlay, (255, 242, 204, 230),
                        (round(behind.x), round(behind.y)), head_pos, 1,
                    )
        elif self.effect_type == "fate_link":
            owner = self.owner
            if owner is not None and getattr(owner, "alive", False):
                cx, cy = round(owner.pos.x), round(owner.pos.y)
            else:
                cx, cy = round(self.pos.x), round(self.pos.y)
            progress = clamp(1.0 - self.lifetime / max(0.1, WEAVER_FATE_CHANT_TIME), 0.0, 1.0)
            pulse = 0.5 + 0.5 * math.sin(self.timer * 6.0)
            for index in range(3):
                rx = 20 + index * 7 + int(progress * 5)
                ry = 7 + index * 2 + int(progress * 2)
                color = WEAVER_WHITE_LINE_COLOR if index != 1 else WEAVER_SATIN_COLOR
                pygame.draw.ellipse(
                    overlay, (*color, int(70 + 70 * pulse)),
                    pygame.Rect(cx - rx, cy - ry, rx * 2, ry * 2), 2,
                )
            for index in range(6):
                angle = self.timer * 1.6 + index * math.tau / 6.0
                start = (round(cx + math.cos(angle) * 16), round(cy + math.sin(angle) * 7))
                end = (round(cx + math.cos(angle) * (32 + progress * 12)), round(cy + math.sin(angle) * (12 + progress * 5)))
                pygame.draw.line(overlay, (*WEAVER_WHITE_LINE_COLOR, 110), start, end, 1)
            pygame.draw.circle(
                overlay, (*WEAVER_SATIN_COLOR, int(90 + 100 * progress)),
                (cx, cy), 5 + int(progress * 6), 1,
            )
        elif self.effect_type == "twin_white_lotus":
            center = (round(self.pos.x), round(self.pos.y))
            pulse = 0.5 + 0.5 * math.sin(self.timer * 4.2)
            radius = max(8, round(self.radius))
            pygame.draw.circle(
                overlay, (255, 252, 240, int(26 + 18 * pulse)), center, radius,
            )
            pygame.draw.circle(
                overlay, (255, 247, 224, int(150 + 70 * pulse)),
                center, radius, 3,
            )
            pygame.draw.circle(
                overlay, (238, 246, 255, int(95 + 55 * pulse)),
                center, max(4, radius - 9), 1,
            )
            for index in range(8):
                angle = index * (math.pi / 4.0) + self.timer * 0.35
                petal_x = self.pos.x + math.cos(angle) * radius * 0.68
                petal_y = self.pos.y + math.sin(angle) * radius * 0.68
                petal_rect = pygame.Rect(
                    round(petal_x - 7), round(petal_y - 4), 14, 8,
                )
                pygame.draw.ellipse(
                    overlay, (255, 250, 236, int(110 + 70 * pulse)), petal_rect,
                )
            pygame.draw.circle(
                overlay, (255, 255, 255, int(180 + 60 * pulse)), center,
                max(3, round(radius * 0.14)),
            )
        elif self.effect_type == "mirror_void":
            pygame.draw.circle(overlay, (92, 88, 104, 82), (round(self.pos.x), round(self.pos.y)), round(self.radius))
            pygame.draw.circle(overlay, (176, 168, 184, 180), (round(self.pos.x), round(self.pos.y)), round(self.radius), 2)
        elif self.effect_type == "construct":
            cx, cy = round(self.pos.x), round(self.pos.y)
            long_r = max(8, int(self.radius))
            pygame.draw.circle(
                overlay, (236, 240, 252, 36), (cx, cy), round(long_r * 1.35)
            )
            long_triangle = [
                (cx, cy - round(long_r * 1.65)),
                (cx - round(long_r * 0.66), cy + round(long_r * 1.15)),
                (cx + round(long_r * 0.66), cy + round(long_r * 1.15)),
            ]
            pygame.draw.polygon(overlay, (247, 248, 252, 238), long_triangle)
            pygame.draw.lines(overlay, (188, 218, 255, 255), True, long_triangle, 2)
            pygame.draw.line(
                overlay, (214, 232, 255, 230),
                (cx, cy - round(long_r * 1.1)), (cx, cy + round(long_r * 0.9)), 1,
            )
        elif self.effect_type == "arcane_field":
            pulse = 0.55 + 0.45 * math.sin(self.timer * 5.5)
            center = (round(self.pos.x), round(self.pos.y))
            outer = (176, 108, 236, int(78 + 44 * pulse))
            mid = (214, 180, 255, int(54 + 36 * pulse))
            inner = (248, 238, 255, int(34 + 22 * pulse))
            pygame.draw.circle(overlay, outer, center, round(self.radius))
            pygame.draw.circle(overlay, mid, center, max(4, round(self.radius - 9)), 2)
            pygame.draw.circle(overlay, inner, center, max(2, round(self.radius - 18)), 1)
        elif self.effect_type == "sound_ring":
            if self.timer >= self.data.get("delay", 0.0):
                ring_color = self.data.get("color", (232, 238, 244))
                ring_width = max(2, round(float(self.data.get("thickness", 14.0)) * 0.25))
                center = (round(self.pos.x), round(self.pos.y))
                pygame.draw.circle(
                    overlay, (*ring_color[:3], 70), center,
                    round(self.radius), ring_width + 4,
                )
                pygame.draw.circle(
                    overlay, (*ring_color[:3], 210), center,
                    round(self.radius), ring_width,
                )
        elif self.effect_type == "aurora":
            center = pygame.Vector2(round(self.pos.x), round(self.pos.y))
            direction = self.data.get("direction")
            if direction is None:
                direction = pygame.Vector2(self.velocity)
            else:
                direction = pygame.Vector2(direction)
            if direction.length_squared() > 0:
                direction = direction.normalize()
            else:
                direction = pygame.Vector2(1.0, 0.0)
            side_axis = pygame.Vector2(-direction.y, direction.x)
            half_w = float(self.data.get("width", AURORA_WALL_WIDTH)) * 0.5
            half_l = float(self.data.get("length", AURORA_WALL_LENGTH)) * 0.5

            def wall_corners(w_scale=1.0, l_scale=1.0):
                return [
                    center - direction * (half_l * l_scale) - side_axis * (half_w * w_scale),
                    center - direction * (half_l * l_scale) + side_axis * (half_w * w_scale),
                    center + direction * (half_l * l_scale) + side_axis * (half_w * w_scale),
                    center + direction * (half_l * l_scale) - side_axis * (half_w * w_scale),
                ]

            pygame.draw.polygon(overlay, (70, 112, 176, 46), wall_corners(1.16, 1.10))
            pygame.draw.polygon(overlay, (94, 186, 200, 88), wall_corners())
            pygame.draw.polygon(overlay, (150, 236, 224, 176), wall_corners(0.58, 0.92))
            pygame.draw.polygon(overlay, (238, 248, 255, 200), wall_corners(0.22, 0.86))
            pygame.draw.lines(
                overlay, (172, 242, 232, 238), True, wall_corners(), 2,
            )
        elif self.effect_type == "giant_sword":
            start = pygame.Vector2(self.data.get("start", self.pos))
            end = pygame.Vector2(self.data.get("end", self.pos))
            center = pygame.Vector2(self.pos)
            direction = self.data.get("direction")
            if direction is None:
                direction = end - start
            else:
                direction = pygame.Vector2(direction)
            if direction.length_squared() > 0:
                direction = direction.normalize()
            else:
                direction = pygame.Vector2(1.0, 0.0)
            side_axis = pygame.Vector2(-direction.y, direction.x)
            duration = max(
                0.01, float(self.data.get("duration", SWORD_SPIRIT_GIANT_SWORD_DURATION))
            )
            progress = clamp(self.timer / duration, 0.0, 1.0)
            alpha = int(238 * (1.0 - 0.55 * progress))
            sword_length = float(self.data.get("length", SWORD_SPIRIT_GIANT_SWORD_LENGTH))
            sword_width = float(self.data.get("width", SWORD_SPIRIT_GIANT_SWORD_WIDTH))

            # 身后残影：从起点拖到当前位置的巨剑光带
            trail_end = center
            if (trail_end - start).length_squared() > 4.0:
                trail_half = sword_width * (0.62 - 0.20 * progress)
                trail = [
                    start + side_axis * trail_half,
                    start - side_axis * trail_half,
                    trail_end - side_axis * trail_half * 0.6,
                    trail_end + side_axis * trail_half * 0.6,
                ]
                pygame.draw.polygon(
                    overlay, (142, 220, 244, int(alpha * 0.22)), trail,
                )
                pygame.draw.line(
                    overlay, (214, 242, 255, int(alpha * 0.55)),
                    (round(start.x), round(start.y)),
                    (round(trail_end.x), round(trail_end.y)),
                    max(2, round(sword_width * 0.16)),
                )

            guard_pos = center - direction * (sword_length * 0.16)
            tip = center + direction * (sword_length * 0.64)
            butt = center - direction * (sword_length * 0.43)
            blade_half = sword_width * 0.46
            blade = [
                guard_pos + side_axis * blade_half,
                guard_pos - side_axis * blade_half,
                center - direction * (sword_length * 0.02) - side_axis * (blade_half * 0.72),
                tip,
                center - direction * (sword_length * 0.02) + side_axis * (blade_half * 0.72),
            ]
            glow = [
                guard_pos + side_axis * (blade_half * 1.45),
                guard_pos - side_axis * (blade_half * 1.45),
                tip + direction * (sword_length * 0.08),
            ]
            pygame.draw.polygon(
                overlay, (150, 226, 248, int(alpha * 0.26)), glow,
            )
            pygame.draw.polygon(
                overlay, (244, 250, 255, alpha), blade,
            )
            pygame.draw.lines(
                overlay, (183, 228, 250, alpha), True, blade, 2,
            )
            pygame.draw.line(
                overlay, (210, 240, 255, alpha),
                (round(guard_pos.x), round(guard_pos.y)),
                (round(tip.x), round(tip.y)),
                max(1, round(sword_width * 0.10)),
            )
            # 护手
            guard_half = sword_width * 0.80
            guard_a = guard_pos + side_axis * guard_half - direction * 3.0
            guard_b = guard_pos - side_axis * guard_half - direction * 3.0
            py_guard = [
                guard_pos + side_axis * guard_half + direction * 3.0,
                guard_a,
                guard_b,
                guard_pos - side_axis * guard_half + direction * 3.0,
            ]
            pygame.draw.polygon(overlay, (192, 226, 247, alpha), py_guard)
            pygame.draw.lines(overlay, (243, 251, 255, alpha), True, py_guard, 2)
            # 剑柄与剑首
            pygame.draw.line(
                overlay, (170, 202, 230, alpha),
                (round(guard_pos.x), round(guard_pos.y)),
                (round(butt.x), round(butt.y)),
                max(4, round(sword_width * 0.20)),
            )
            pygame.draw.line(
                overlay, (235, 246, 255, alpha),
                (round(guard_pos.x), round(guard_pos.y)),
                (round(butt.x), round(butt.y)),
                max(2, round(sword_width * 0.07)),
            )
            pygame.draw.circle(
                overlay, (214, 238, 253, alpha),
                (round(butt.x), round(butt.y)), max(4, round(sword_width * 0.20)),
            )
            for index in range(3):
                spark_t = 0.25 + index * 0.25
                spark_pos = start.lerp(center, clamp(spark_t, 0.0, 1.0))
                spark_pos += side_axis * ((index - 1) * sword_width * 0.42)
                pygame.draw.circle(
                    overlay, (236, 248, 255, int(alpha * 0.65)),
                    (round(spark_pos.x), round(spark_pos.y)),
                    max(2, round(sword_width * (0.07 + 0.02 * index))),
                )

        elif self.effect_type == "water_fish":
            fish_center = (round(self.pos.x), round(self.pos.y))
            pygame.draw.circle(overlay, (*SEA_SAGE_FISH_COLOR, 220), fish_center, max(4, round(self.radius)))
            pygame.draw.circle(overlay, (245, 255, 255, 180), fish_center, max(2, round(self.radius * 0.45)), 1)
        elif self.effect_type == "sea_wave":
            stage = int(self.data.get("stage", 1))
            outer = SEA_SAGE_WAVE_OUTER_COLOR if stage != 2 else (70, 132, 235)
            direction = self.direction if self.direction.length_squared() > 0 else pygame.Vector2(1, 0)
            center = self.pos + direction * (self.data.get("length", SEA_SAGE_WAVE_LENGTH) * 0.5)
            wave_rect = pygame.Rect(0, 0, round(self.data.get("length", SEA_SAGE_WAVE_LENGTH)), round(self.radius * 2))
            wave_rect.center = (round(center.x), round(center.y))
            wave_surface = pygame.Surface(wave_rect.size, pygame.SRCALPHA)
            pygame.draw.rect(wave_surface, (*outer, 88), wave_surface.get_rect(), border_radius=8)
            pygame.draw.rect(wave_surface, (*SEA_SAGE_WAVE_INNER_COLOR, 180), wave_surface.get_rect().inflate(-8, -8), 2, border_radius=6)
            pygame.draw.rect(wave_surface, (*outer, 220), wave_surface.get_rect(), 2, border_radius=8)
            angle = -math.degrees(math.atan2(direction.y, direction.x))
            wave_surface = pygame.transform.rotate(wave_surface, angle)
            overlay.blit(wave_surface, wave_surface.get_rect(center=(round(center.x), round(center.y))))
        surface.blit(overlay, (0, 0))


    def draw_foreground(self, surface):
        """陨石等需要盖在角色之上的前景特效。"""
        if not self.alive:
            return
        if self.effect_type == "glacier_spikes":
            self._draw_glacier_spikes(surface)
            return
        if self.effect_type != "meteor":
            return
        total = float(self.data.get("lifetime", self.lifetime + self.timer))
        if total <= 0.001:
            total = 1.0
        progress = clamp(1.0 - self.lifetime / total, 0.0, 1.0)
        fall = progress ** METEOR_FX_FALL_EASE
        start = pygame.Vector2(self.pos.x, self.pos.y - METEOR_FX_FALL_HEIGHT)
        head = start.lerp(self.pos, fall)
        trail_len = 72.0 + 160.0 * progress
        tail = head - pygame.Vector2(0.0, trail_len)

        # 使用局部叠加层，避免为每颗陨石每帧分配整屏 Surface
        pad = 48
        min_x = int(math.floor(min(head.x, tail.x, self.pos.x) - pad))
        max_x = int(math.ceil(max(head.x, tail.x, self.pos.x) + pad))
        min_y = int(math.floor(min(head.y, tail.y, self.pos.y) - pad))
        max_y = int(math.ceil(max(head.y, tail.y, self.pos.y) + pad))
        overlay = pygame.Surface((max(1, max_x - min_x), max(1, max_y - min_y)), pygame.SRCALPHA)

        def local(point):
            return (round(point.x - min_x), round(point.y - min_y))

        head_local = local(head)
        tail_local = local(tail)
        head_half = 10.0 + 7.0 * progress
        tail_half = 1.5
        pygame.draw.polygon(
            overlay, (*METEOR_FX_TRAIL_COLOR, int(55 + 80 * progress)),
            [
                (head_local[0] + head_half, head_local[1]),
                (tail_local[0] + tail_half, tail_local[1]),
                (tail_local[0] - tail_half, tail_local[1]),
                (head_local[0] - head_half, head_local[1]),
            ],
        )
        inner_head = head_half * 0.5
        pygame.draw.polygon(
            overlay, (*METEOR_FX_CORE_COLOR, int(150 + 80 * progress)),
            [
                (head_local[0] + inner_head, head_local[1]),
                (tail_local[0] + 0.5, tail_local[1]),
                (tail_local[0] - 0.5, tail_local[1]),
                (head_local[0] - inner_head, head_local[1]),
            ],
        )
        glow_radius = max(8, int(round(22 + 16 * progress)))
        pygame.draw.circle(overlay, (*METEOR_FX_TRAIL_COLOR, 50), head_local, glow_radius)
        pygame.draw.circle(
            overlay, (*METEOR_FX_IMPACT_COLOR, 190), head_local,
            max(8, int(round(12 + 6 * progress))),
        )
        pygame.draw.circle(
            overlay, (*METEOR_FX_CORE_COLOR, 240), head_local,
            max(4, int(round(6 + 3 * progress))),
        )
        for index in range(6):
            phase = (self.timer * 2.4 + index * 0.173) % 1.0
            spark = tail.lerp(head, 1.0 - phase * 0.85)
            spark_x = spark.x + math.sin(index * 2.1 + self.timer * 9.0) * (5.0 + 8.0 * (1.0 - phase))
            spark_y = spark.y
            spark_pos = (round(spark_x - min_x), round(spark_y - min_y))
            spark_radius = max(1, int(round(1 + 2.4 * (1.0 - phase))))
            spark_alpha = int(80 + 160 * (1.0 - phase))
            pygame.draw.circle(overlay, (*METEOR_FX_CORE_COLOR, spark_alpha), spark_pos, spark_radius)
        if progress > 0.45:
            flare = (progress - 0.45) / 0.55
            ring_radius = max(8, int(round(self.radius * (0.28 + 0.20 * flare))))
            pygame.draw.circle(
                overlay, (*METEOR_FX_IMPACT_COLOR, int(40 + 90 * flare)),
                local(self.pos), ring_radius, 2,
            )
        surface.blit(overlay, (min_x, min_y))

    def _draw_glacier_spikes(self, surface):
        """87 霜甲巨神【冰川震击】：全图三层冰刺前景动画。"""
        if not self.alive:
            return
        duration = max(
            0.01, float(self.data.get("duration", GLACIER_SHOCK_SPIKES_DURATION))
        )
        progress = clamp(self.timer / duration, 0.0, 1.0)
        overlay = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT), pygame.SRCALPHA)

        flash_alpha = int(64 * max(0.0, 1.0 - progress * 1.6))
        if flash_alpha > 0:
            pygame.draw.rect(overlay, (164, 222, 255, flash_alpha), ARENA_RECT)
            pygame.draw.rect(overlay, (214, 244, 255, min(180, flash_alpha * 3)), ARENA_RECT, 3)

        spikes = self.data.get("_spike_records")
        if spikes is None:
            rng = random.Random(int(self.data.get("seed", 1)))
            spike_count = 72
            pulses = max(1, int(self.data.get("pulses", GLACIER_SHOCK_HITS)))
            spikes = []
            for wave in range(pulses):
                for _ in range(spike_count):
                    x = rng.uniform(ARENA_RECT.left + 14, ARENA_RECT.right - 14)
                    y = rng.uniform(ARENA_RECT.top + 24, ARENA_RECT.bottom - 10)
                    height = rng.uniform(36.0, 88.0)
                    width = rng.uniform(11.0, 23.0)
                    lean = rng.uniform(-0.42, 0.42)
                    delay = wave * 0.24 + rng.uniform(0.0, 0.07)
                    spikes.append((x, y, height, width, lean, delay))
            self.data["_spike_records"] = spikes

        for x, y, height, width, lean, delay in spikes:
            local = (self.timer - delay) / 0.26
            if local <= 0.0 or local >= 1.0:
                continue
            rise = math.sin(math.pi * clamp(local, 0.0, 1.0)) ** 0.62
            if rise <= 0.04:
                continue
            tip_x = x + lean * height * rise
            tip_y = y - height * rise
            base_left = (x - width * 0.55, y + 5.0)
            base_right = (x + width * 0.55, y + 5.0)
            shadow_rect = pygame.Rect(
                round(x - width * 1.15), round(y - 4),
                round(width * 2.3), 12,
            )
            pygame.draw.ellipse(
                overlay, (20, 56, 88, int(95 * rise)), shadow_rect,
            )
            back_point = (x + width * 0.12, y - height * 0.56 * rise)
            pygame.draw.polygon(
                overlay, (76, 158, 212, int(170 * rise)),
                [base_left, back_point, base_right],
            )
            front = [base_left, (tip_x, tip_y), base_right]
            pygame.draw.polygon(overlay, (198, 238, 255, int(238 * rise)), front)
            pygame.draw.lines(
                overlay, (64, 140, 194, int(236 * rise)), True, front, 2,
            )
            pygame.draw.line(
                overlay, (250, 255, 255, int(210 * rise)),
                (round(x), round(y + 1)), (round(tip_x), round(tip_y)),
                max(1, round(width * 0.17)),
            )
            side_x = x + width * 0.46
            side_tip = (
                side_x + lean * height * 0.4 + width * 0.33,
                y - height * 0.42 * rise,
            )
            pygame.draw.polygon(
                overlay, (160, 222, 250, int(205 * rise)),
                [(side_x - width * 0.30, y + 4.0), side_tip, (side_x + width * 0.22, y + 4.0)],
            )
            if rise > 0.7:
                pygame.draw.circle(
                    overlay, (255, 255, 255, int(190 * rise)),
                    (round(tip_x), round(tip_y)), max(2, round(width * 0.22)),
                )

        pulse_strength = max(0.0, math.sin(progress * math.pi))
        for index in range(34):
            angle = index * 2.399963
            radius_x = ARENA_RECT.width * 0.45 * (0.28 + 0.72 * ((index * 37) % 100) / 100.0)
            radius_y = ARENA_RECT.height * 0.45 * (0.28 + 0.72 * ((index * 53) % 100) / 100.0)
            px = ARENA_RECT.centerx + math.cos(angle) * radius_x
            py = ARENA_RECT.centery + math.sin(angle) * radius_y
            alpha = int(90 * pulse_strength)
            if alpha > 0:
                pygame.draw.circle(
                    overlay, (226, 247, 255, alpha),
                    (round(px), round(py)), 2,
                )

        surface.blit(overlay, (0, 0))


class DesignSummon(_TargetableProps):
    def __init__(self, owner, summon_type, pos, source_character=None, ratio=None):
        self.owner = owner
        self.owner_id = owner.owner_id
        self.job_name = None
        self.design_break_mark = 0
        self.design_break_mark_timer = 0.0
        self.design_triad_poison_stacks = 0
        self.design_triad_poison_timer = 0.0
        self.design_triad_burn_stacks = 0
        self.design_triad_burn_timer = 0.0
        self.design_cold_stacks = 0
        self.design_cold_timer = 0.0
        self.design_yearn_virtual = 0.0
        self.design_yearn_virtual_timer = 0.0
        self.design_yearn_virtual_cap = 0.0
        self.design_yearn_guard_timer = 0.0
        self.design_spring_guard_timer = 0.0
        self.summon_type = summon_type
        self.source_character = source_character
        self.pos = pygame.Vector2(pos)
        self.vel = pygame.Vector2()
        self.alive = True
        self.is_decoy = False
        self.attack_cooldown = 0.0
        self._death_notified = False
        self.mage_burn_timer = 0.0
        if summon_type == "wolf":
            self.shape = "diamond"
            self.color = (168, 176, 186)
            self.radius = 10
            self.hp = 35
            self.max_hp = 35
            self.damage = 6
            self.speed = 140.0
            self.lifetime = DESIGN_WOLF_DURATION
            self.attack_type = "melee"
            self.attack_interval = 1.5
            self.projectile_speed = 0.0
            self.attack_range = 40.0
        elif summon_type == "drone":
            self.shape = "triangle"
            self.color = (210, 224, 240)
            self.radius = 9
            self.hp = 30
            self.max_hp = 30
            owner_damage = owner.get_current_basic_damage() if hasattr(owner, "get_current_basic_damage") else 10.0
            self.damage = MECHANIST_DRONE_LASER_BASE + MECHANIST_DRONE_LASER_ATTACK_RATIO * owner_damage
            self.speed = 120.0
            self.lifetime = DESIGN_DRONE_DURATION
            self.attack_type = "ranged"
            self.projectile_speed = 290.0
            self.attack_range = MECHANIST_DRONE_ATTACK_RANGE
            self.attack_interval = MECHANIST_DRONE_INTERVAL
            self.attack_cooldown = MECHANIST_DRONE_INTERVAL
            self.summon_follow_offset = pygame.Vector2(MECHANIST_DRONE_FOLLOW_OFFSET)
        elif summon_type == "ghost_ship":
            self.shape = "ship"
            self.color = GHOST_SHIP_COLOR
            self.radius = GHOST_SHIP_RADIUS
            self.hp = GHOST_SHIP_SUMMON_HP
            self.max_hp = GHOST_SHIP_SUMMON_HP
            self.damage = GHOST_SHIP_ATTACK_RATIO * owner.get_current_basic_damage()
            self.speed = 0.0
            self.lifetime = float("inf")
            self.attack_type = "ranged"
            self.projectile_speed = 0.0
            self.attack_range = GHOST_SHIP_ATTACK_RANGE
            self.attack_interval = GHOST_SHIP_ATTACK_INTERVAL
            self.attack_cooldown = GHOST_SHIP_ATTACK_INTERVAL
            self.ship_direction = pygame.Vector2(1.0, 0.0)
        elif summon_type == "sailor":
            self.shape = "diamond"
            self.color = (116, 218, 142)
            self.radius = 9
            self.hp = 50
            self.max_hp = 50
            self.damage = 10
            self.speed = 136.0
            self.lifetime = DESIGN_GHOST_SAILOR_DURATION
            self.attack_type = "ranged"
            self.projectile_speed = 300.0
            self.attack_range = 220.0
            self.attack_interval = 0.9
            self.attack_cooldown = 0.9
        elif summon_type == "puppet":
            source = source_character or owner
            self.shape = getattr(source, "shape", "square")
            src_color = getattr(source, "color", PUPPET_COLOR)
            self.color = tuple(clamp(int(channel * 0.70 + 30), 0, 255) for channel in src_color)
            self.radius = max(8, int(round(getattr(source, "radius", 12) * 0.9)))
            inherit_ratio = float(ratio if ratio is not None else PUPPET_STAT_RATIO)
            self.puppet_inherit_ratio = inherit_ratio
            self.hp = float(max(1, math.floor(getattr(source, "max_hp", 100.0) * inherit_ratio + 1e-9)))
            self.max_hp = self.hp
            self.damage = float(max(1, math.floor(getattr(source, "base_attack_damage", 10.0) * inherit_ratio + 1e-9)))
            self.speed = float(max(40, math.floor(getattr(source, "move_speed", 100.0) * inherit_ratio + 1e-9)))
            self.lifetime = float("inf")
            self.attack_type = getattr(source, "base_attack_type", "melee")
            self.projectile_speed = max(140.0, float(getattr(source, "base_projectile_speed", 260.0)))
            self.attack_range = float(max(20, math.floor(getattr(source, "base_attack_range", 40.0) * inherit_ratio + 1e-9)))
            self.attack_interval = max(0.1, float(getattr(source, "base_attack_interval", 0.8)) * inherit_ratio)
            self.attack_damage_kind = get_damage_kind("basic", source)
            self.physical_resistance = float(getattr(source, "physical_resistance", 1.0)) * inherit_ratio
            self.spell_resistance = float(getattr(source, "spell_resistance", 1.0)) * inherit_ratio
            self.puppet_boost = 1.0
            self.puppet_boost_stacks = 0
            self.puppet_base_max_hp = self.max_hp
            self.puppet_base_damage = self.damage
            self.puppet_base_speed = self.speed
            self.puppet_base_attack_interval = self.attack_interval
            self.puppet_base_attack_range = self.attack_range
            self.puppet_base_physical_resistance = self.physical_resistance
            self.puppet_base_spell_resistance = self.spell_resistance
        elif summon_type == "spirit":
            source = source_character or owner
            self.shape = getattr(source, "shape", "crescent")
            source_color = getattr(source, "color", owner.color)
            self.color = tuple(clamp(int(channel * 0.78 + 34), 0, 255) for channel in source_color)
            self.radius = max(8, int(round(getattr(source, "radius", 12) * 0.85)))
            self.hp = max(10.0, getattr(source, "max_hp", 100.0) * SOUL_ARBITER_SPIRIT_SCALE)
            self.max_hp = self.hp
            self.damage = max(1.0, getattr(source, "base_attack_damage", 10.0) * SOUL_ARBITER_SPIRIT_SCALE)
            self.speed = max(70.0, getattr(source, "move_speed", 100.0) * SOUL_ARBITER_SPIRIT_SCALE)
            self.lifetime = SOUL_ARBITER_SPIRIT_LIFETIME
            self.attack_type = getattr(source, "base_attack_type", "melee")
            self.projectile_speed = max(150.0, getattr(source, "base_projectile_speed", 260.0) * SOUL_ARBITER_SPIRIT_SCALE)
            self.attack_range = max(28.0, getattr(source, "base_attack_range", 40.0) * 0.75)
            self.attack_interval = max(0.22, getattr(source, "base_attack_interval", 0.8) * 0.75)
            self.attack_damage_kind = get_damage_kind("basic", source)
        elif summon_type == "soul_blade":
            self.shape = "slim_diamond"
            self.color = SOUL_BLADE_COLOR
            self.radius = 11
            self.hp = float(getattr(owner, "max_hp", 1000.0)) * SOUL_BLADE_MAX_HP_RATIO
            self.max_hp = self.hp
            self.damage = SOUL_BLADE_DAMAGE
            self.speed = SOUL_BLADE_SPEED
            self.lifetime = float("inf")
            self.attack_type = "melee"
            self.projectile_speed = 0.0
            self.attack_range = SOUL_BLADE_ATTACK_RANGE
            self.attack_interval = SOUL_BLADE_ATTACK_INTERVAL
            self.attack_damage_kind = DAMAGE_KIND_PHYSICAL
        else:
            self.shape = "square"
            self.color = (156, 162, 86)
            self.radius = 6
            self.hp = 5
            self.max_hp = 5
            self.damage = 5
            self.speed = 150.0
            # 幼虫不再限制持续作战时间：存活到被击杀/被主动引爆
            self.lifetime = float("inf")
            self.attack_type = "melee"
            self.attack_interval = 2.0
            self.attack_cooldown = 2.0
            self.projectile_speed = 0.0
            self.attack_range = 24.0
            self.attack_damage_kind = DAMAGE_KIND_PHYSICAL
            # 出生短暂无敌：1 秒内免疫伤害（避免出生即被敌人普攻秒杀）
            self.spawn_grace_timer = LARVA_SPAWN_GRACE
        self.rect = pygame.Rect(0, 0, self.radius * 2, self.radius * 2)
        self.update_rect()

    def puppet_apply_boost(self):
        """群魂强化：按层数加法+5%全部基础属性；永久至尸偶死亡。"""
        if self.summon_type != "puppet" or not getattr(self, "alive", False):
            return False
        self.puppet_boost_stacks = int(getattr(self, "puppet_boost_stacks", 0)) + 1
        multiplier = 1.0 + PUPPET_BOOST_STEP * self.puppet_boost_stacks
        self.puppet_boost = multiplier
        old_max_hp = max(1.0, float(getattr(self, "max_hp", 1.0)))
        old_hp = max(0.0, float(getattr(self, "hp", old_max_hp)))
        self.max_hp = float(
            max(
                1,
                math.floor(
                    float(getattr(self, "puppet_base_max_hp", old_max_hp)) * multiplier + 1e-9
                ),
            )
        )
        hp_ratio = clamp(old_hp / old_max_hp, 0.0, 1.0)
        self.hp = float(
            max(1, min(self.max_hp, math.floor(self.max_hp * hp_ratio + 1e-9)))
        )
        self.damage = float(
            max(
                1,
                math.floor(
                    float(getattr(self, "puppet_base_damage", self.damage)) * multiplier + 1e-9
                ),
            )
        )
        self.speed = float(
            max(
                40,
                math.floor(
                    float(getattr(self, "puppet_base_speed", self.speed)) * multiplier + 1e-9
                ),
            )
        )
        self.attack_interval = max(
            0.1,
            float(getattr(self, "puppet_base_attack_interval", self.attack_interval)) * multiplier,
        )
        self.attack_range = float(
            max(
                20,
                math.floor(
                    float(getattr(self, "puppet_base_attack_range", self.attack_range)) * multiplier + 1e-9
                ),
            )
        )
        self.physical_resistance = float(
            getattr(self, "puppet_base_physical_resistance", self.physical_resistance)
        ) * multiplier
        self.spell_resistance = float(
            getattr(self, "puppet_base_spell_resistance", self.spell_resistance)
        ) * multiplier
        return True

    def update_rect(self):
        self.rect.size = (self.radius * 2, self.radius * 2)
        self.rect.center = (round(self.pos.x), round(self.pos.y))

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
        ignore_damage_reductions=False,
        force_floor=False,
    ):
        if not self.alive or amount <= 0:
            return 0.0
        # 出生短暂无敌：幼虫 1 秒内免疫所有伤害
        if getattr(self, "spawn_grace_timer", 0.0) > 0:
            return 0.0
        if float(getattr(self, "design_spring_guard_timer", 0.0)) > 0 and not ignore_damage_reductions:
            amount *= max(0.0, 1.0 - SPRING_SURGE_GUARD_REDUCTION)
        if self.summon_type == "soul_blade":
            blade_amount = amount
            absorbed = blade_amount * 0.9
            transferred = blade_amount * SOUL_BLADE_TRANSFER_RATIO
            if transferred > 0 and self.owner is not None and getattr(self.owner, "alive", False):
                self.owner.take_damage(transferred, source=source, damage_type="true_soul_blade_link", game_state=game_state)
            pre_damage_hp = self.hp
            self.hp -= absorbed
            if self.hp <= 0:
                self.hp = 0
                self.alive = False
                if self.owner is not None and hasattr(self.owner, "design_soul_blade_timer"):
                    self.owner.design_soul_blade_timer = SOUL_BLADE_RESPAWN_DELAY
            return amount
        if self.summon_type == "puppet" and amount > 0:
            dtype = str(damage_type).lower()
            if "true" not in dtype:
                if "spell" in dtype:
                    amount *= max(0.0, float(getattr(self, "spell_resistance", 1.0)))
                elif "physical" in dtype or dtype == "basic":
                    amount *= max(0.0, float(getattr(self, "physical_resistance", 1.0)))
                amount = float(math.floor(amount + 1e-9))
        if (
            not ignore_damage_reductions
            and getattr(self, "design_cold_stacks", 0) > 0
        ):
            amount *= 1.0 + int(self.design_cold_stacks) * TRIAD_COLD_AMP_PER
            amount = float(math.floor(amount + 1e-9))
        # 152 碎墙力士【蛮力】：对任意敌方目标的伤害加成同样作用于召唤物
        if (
            source is not None
            and callable(getattr(source, "is_rampart_breaker", None))
            and source.is_rampart_breaker()
        ):
            amount *= source.rampart_damage_multiplier()
            amount = float(math.floor(amount + 1e-9))
        if (
            source is not None
            and callable(getattr(source, "is_breakpoint_duelist", None))
            and source.is_breakpoint_duelist()
        ):
            if getattr(self, "design_break_mark", 0) > 0:
                amount *= 1.0 + self.design_break_mark * BREAK_EXPOSE_PER_STACK
            amount = float(math.floor(amount + 1e-9))
        amount = apply_yearn_virtual_absorption(self, amount)
        if amount <= 0:
            return 0.0
        pre_damage_hp = self.hp
        self.hp -= amount
        handle_equilibrium_thresholds(self, pre_damage_hp, source if hasattr(source, "on_damage_dealt") else getattr(source, "owner", None), game_state, ignore_equilibrium_thresholds=ignore_equilibrium_thresholds)
        if self.hp <= 0:
            self.hp = 0
            self.alive = False
            if self.summon_type == "drone":
                self.notify_character_death(game_state)
            if self.summon_type == "wolf" and self.owner is not None and hasattr(self.owner, "design_wolf_cd_timer"):
                self.owner.design_wolf_cd_timer = max(self.owner.design_wolf_cd_timer, BEASTMASTER_WOLF_DEATH_CD)
        return amount

    def apply_slow(self, amount, duration):
        return None

    def apply_stun(self, duration):
        return None

    def apply_root(self, duration):
        return None

    def apply_knockback(self, direction, distance):
        return None

    def heal(self, amount):
        if not self.alive or amount <= 0:
            return 0.0
        previous_hp = self.hp
        self.hp = min(self.max_hp, self.hp + amount)
        return self.hp - previous_hp

    def notify_character_death(self, game_state):
        """65 机械师：浮游炮消失视为 1 次角色阵亡，广播阵亡事件。"""
        if self.summon_type != "drone" or getattr(self, "_death_notified", False):
            return
        self._death_notified = True
        if game_state is None:
            return
        for character in game_state.get("characters", []):
            if getattr(character, "alive", False) and character is not self:
                if hasattr(character, "on_character_death"):
                    character.on_character_death(self, game_state)

    def update_mechanist_drone(self, dt, game_state):
        owner = self.owner
        if owner is None or not getattr(owner, "alive", False):
            self.alive = False
            self.notify_character_death(game_state)
            return
        offset = getattr(self, "summon_follow_offset", pygame.Vector2(MECHANIST_DRONE_FOLLOW_OFFSET))
        desired = owner.pos + offset
        delta = desired - self.pos
        if delta.length_squared() > 4.0:
            direction = delta.normalize()
            self.pos += direction * min(delta.length(), self.speed * dt)
            self.vel = direction * self.speed
        else:
            self.vel *= 0.2
        self.pos.x = clamp(self.pos.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
        self.pos.y = clamp(self.pos.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
        self.update_rect()
        target = select_nearest_targetable(self, game_state)
        if target is None:
            return
        offset_to_target = target.pos - self.pos
        distance = offset_to_target.length()
        if self.attack_cooldown > 1e-6 or distance > self.attack_range + getattr(target, "radius", 0):
            return
        direction = offset_to_target.normalize() if distance > 0 else random_unit_vector()
        attack = owner.get_current_basic_damage()
        self.damage = MECHANIST_DRONE_LASER_BASE + MECHANIST_DRONE_LASER_ATTACK_RATIO * attack
        side_axis = direction.rotate(90.0)
        for shot_index in range(int(MECHANIST_DRONE_SHOTS)):
            side_sign = -1.0 if shot_index == 0 else 1.0
            shot_dir = direction
            velocity = shot_dir * self.projectile_speed
            start = (
                self.pos
                + side_axis * (side_sign * min(6.0, self.radius * 0.6))
                + shot_dir * (self.radius + 4)
            )
            game_state["projectiles"].append(
                Projectile(
                    start,
                    velocity,
                    self.owner,
                    self.damage,
                    MECHANIST_DRONE_LASER_COLOR,
                    source_kind="design_spell_drone_laser",
                    max_range=self.attack_range,
                )
            )
        self.attack_cooldown = float(self.attack_interval)

    def update_ghost_ship(self, dt, game_state):
        owner = self.owner
        if owner is None or not getattr(owner, "alive", False):
            return
        target = select_nearest_targetable(self, game_state)
        if target is None:
            return
        offset = target.pos - self.pos
        distance = offset.length()
        if offset.length_squared() > 0:
            self.ship_direction = offset.normalize()
        if self.attack_cooldown > 1e-6 or distance > self.attack_range + getattr(target, "radius", 0):
            return
        ship_damage = owner.get_current_basic_damage() * GHOST_SHIP_ATTACK_RATIO
        self.damage = ship_damage
        target.take_damage(
            ship_damage,
            source=owner,
            damage_type="design_physical_pirate_ship",
            game_state=game_state,
        )
        self.attack_cooldown = float(self.attack_interval)
        if game_state is not None:
            game_state["beam_events"].append(BeamEvent(self.pos, target.pos, GHOST_SHIP_COLOR))
            spawn_attack_impact(
                game_state, target.pos, GHOST_SHIP_SUMMON_COLOR,
                radius=14, thickness=2, burst_count=8,
            )

    def update(self, dt, game_state):
        if not self.alive:
            return
        if game_state.get("global_time_stop_timer", 0.0) > 0 and self.owner_id != game_state.get("global_time_stop_owner"):
            return
        if self.design_break_mark > 0:
            self.design_break_mark_timer = max(
                0.0, self.design_break_mark_timer - dt
            )
            if self.design_break_mark_timer <= 1e-9:
                self.design_break_mark = 0
                self.design_break_mark_timer = 0.0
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
                self.design_cold_stacks = 0
                self.design_cold_timer = 0.0
        if self.design_yearn_virtual_timer > 0:
            self.design_yearn_virtual_timer = max(0.0, self.design_yearn_virtual_timer - dt)
            if self.design_yearn_virtual_timer <= 1e-9:
                self.design_yearn_virtual = 0.0
                self.design_yearn_virtual_timer = 0.0
        if self.design_yearn_guard_timer > 0:
            self.design_yearn_guard_timer = max(0.0, self.design_yearn_guard_timer - dt)
        if self.design_spring_guard_timer > 0:
            self.design_spring_guard_timer = max(0.0, self.design_spring_guard_timer - dt)
        self.lifetime -= dt
        if self.lifetime <= 1e-9:
            self.alive = False
            if self.summon_type == "drone":
                self.notify_character_death(game_state)
            if self.summon_type == "wolf" and self.owner is not None and hasattr(self.owner, "design_wolf_cd_timer"):
                self.owner.design_wolf_cd_timer = max(self.owner.design_wolf_cd_timer, BEASTMASTER_WOLF_DEATH_CD)
            return
        if getattr(self, "spawn_grace_timer", 0.0) > 0:
            self.spawn_grace_timer = max(0.0, self.spawn_grace_timer - dt)
        self.attack_cooldown = max(0.0, self.attack_cooldown - dt)
        if self.summon_type == "drone":
            self.update_mechanist_drone(dt, game_state)
            return
        if self.summon_type == "ghost_ship":
            self.update_ghost_ship(dt, game_state)
            return
        if self.summon_type in {"spirit", "puppet"}:
            target = select_nearest_targetable(self, game_state)
            if target is None:
                self.vel *= 0.92
                self.pos += self.vel * dt
                self.pos.x = clamp(self.pos.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
                self.pos.y = clamp(self.pos.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
                self.update_rect()
                return
            offset = target.pos - self.pos
            distance = offset.length()
            direction = offset.normalize() if distance > 0 else random_unit_vector()
            if self.attack_type == "melee":
                if distance > self.attack_range + target.radius:
                    self.vel = direction * self.speed
                    self.pos += self.vel * dt
                else:
                    self.vel *= 0.2
                    if self.attack_cooldown <= 0:
                        target.take_damage(self.damage, source=self.owner, damage_type=self.attack_damage_kind or "design_physical_spirit", game_state=game_state)
                        self.attack_cooldown = self.attack_interval
            else:
                desired_distance = max(70.0, self.attack_range * 0.65)
                if distance > desired_distance:
                    self.vel = direction * self.speed
                    self.pos += self.vel * dt
                else:
                    self.vel *= 0.2
                if self.attack_cooldown <= 0 and distance <= self.attack_range + target.radius:
                    attack_kind = self.attack_damage_kind or DAMAGE_KIND_PHYSICAL
                    if attack_kind == DAMAGE_KIND_SPELL:
                        damage_type = "design_spell_spirit"
                    elif attack_kind == "true":
                        damage_type = "true_soul_spirit"
                    else:
                        damage_type = "design_physical_spirit"
                    velocity = direction * self.projectile_speed
                    start = self.pos + direction * (self.radius + 4)
                    game_state["projectiles"].append(
                        Projectile(
                            start,
                            velocity,
                            self.owner,
                            self.damage,
                            self.color,
                            source_kind=damage_type,
                            max_range=self.attack_range,
                        )
                    )
                    self.attack_cooldown = self.attack_interval
            self.pos.x = clamp(self.pos.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
            self.pos.y = clamp(self.pos.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
            self.update_rect()
            return
        if self.summon_type == "soul_blade":
            if self.owner is not None and not getattr(self.owner, "alive", False):
                self.alive = False
                return
            target = select_nearest_targetable(self, game_state)
            if target is None:
                return
            offset = target.pos - self.pos
            distance = offset.length()
            direction = offset.normalize() if distance > 0 else random_unit_vector()
            if distance > self.attack_range + target.radius:
                self.vel = direction * self.speed
                self.pos += self.vel * dt
            else:
                self.vel *= 0.2
                if self.attack_cooldown <= 0:
                    target.take_damage(self.damage, source=self.owner, damage_type="design_physical_soul_blade", game_state=game_state)
                    self.attack_cooldown = self.attack_interval
            self.pos.x = clamp(self.pos.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
            self.pos.y = clamp(self.pos.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
            self.update_rect()
            return
        target = select_nearest_targetable(self, game_state)
        if target is None:
            return
        offset = target.pos - self.pos
        distance = offset.length()
        direction = offset.normalize() if distance > 0 else random_unit_vector()
        if self.attack_type == "melee":
            self.vel = direction * self.speed
            self.pos += self.vel * dt
            if distance <= self.attack_range + target.radius and self.attack_cooldown <= 0:
                target.take_damage(self.damage, source=self.owner, damage_type="design_physical_summon", game_state=game_state)
                if self.summon_type == "wolf" and random.random() < 0.25 and hasattr(target, "apply_bleed"):
                    target.apply_bleed(1)
                self.attack_cooldown = max(0.1, float(getattr(self, "attack_interval", 1.0)))
                # 幼虫不再攻击后自毁：持续作战直到被击杀 / 寿命到期 / 主动【虫群风暴】引爆
        else:
            desired_distance = max(70.0, self.attack_range * 0.6)
            if distance > desired_distance:
                self.vel = direction * self.speed
                self.pos += self.vel * dt
            else:
                self.vel *= 0.2
            if self.attack_cooldown <= 0 and distance <= self.attack_range + target.radius:
                shots = 2 if self.summon_type == "drone" else 1
                for shot_index in range(shots):
                    shot_dir = direction.rotate((-8 if shots == 2 else 0) + shot_index * 16)
                    velocity = shot_dir * self.projectile_speed
                    start = self.pos + shot_dir * (self.radius + 4)
                    game_state["projectiles"].append(
                        Projectile(
                            start,
                            velocity,
                            self.owner,
                            self.damage,
                            self.color,
                            source_kind="design_physical_summon",
                            max_range=self.attack_range,
                        )
                    )
                self.attack_cooldown = max(0.1, float(getattr(self, "attack_interval", 1.0)))
        self.pos.x = clamp(self.pos.x, ARENA_RECT.left + self.radius, ARENA_RECT.right - self.radius)
        self.pos.y = clamp(self.pos.y, ARENA_RECT.top + self.radius, ARENA_RECT.bottom - self.radius)
        self.update_rect()

    def draw_pirate_ship(self, surface):
        """74 幽灵船长海盗船：幽灵青船体 + 破帆/骷髅旗 + 侧舷炮门 + 幽光水纹。"""
        forward = self.ship_direction if self.ship_direction.length_squared() > 0 else pygame.Vector2(1.0, 0.0)
        forward = forward.normalize()
        up = pygame.Vector2(forward.y, -forward.x)
        center = pygame.Vector2(self.pos)

        def pt(x, y):
            v = center + forward * x + up * y
            return (round(v.x), round(v.y))

        hull_dark = (32, 64, 76)
        hull_mid = (56, 108, 116)
        hull_light = (86, 146, 148)
        trim = (190, 238, 230)
        ghost_sail = (180, 234, 224)
        ghost_sail_dark = (124, 202, 200)
        wood = (128, 102, 74)
        wood_hi = (190, 162, 116)
        flag_dark = (24, 42, 52)
        gold = (224, 190, 108)
        lantern = (255, 234, 150)

        # 幽灵水纹
        ripple_y = round(self.pos.y + 15)
        for offset, alpha_color in ((0, (74, 132, 138)), (5, (54, 104, 114))):
            rect = pygame.Rect(round(self.pos.x - 26 + offset), ripple_y - 7 + offset, round(52 - offset * 2), 14)
            pygame.draw.ellipse(surface, alpha_color, rect, 1)

        # 船体与船底
        hull_points = [
            pt(-27, 7), pt(-8, 6), pt(18, 6), pt(30, 2),
            pt(26, -4), pt(18, -10), pt(-2, -12), pt(-20, -9), pt(-28, -1),
        ]
        pygame.draw.polygon(surface, hull_dark, hull_points)
        deck_points = [pt(-25, 7), pt(18, 7), pt(29, 3), pt(25, -1), pt(-24, -1)]
        pygame.draw.polygon(surface, hull_mid, deck_points)
        # 船舷亮边与船壳板线
        pygame.draw.lines(surface, trim, False, [pt(-27, 7), pt(18, 7), pt(30, 2)], 2)
        pygame.draw.lines(surface, hull_light, False, [pt(-24, -3), pt(-2, -5), pt(21, -4)], 1)
        pygame.draw.line(surface, hull_light, pt(-20, 1), pt(-22, -7), 1)
        pygame.draw.line(surface, hull_light, pt(2, 1), pt(0, -5), 1)
        # 船艏斜桅 + 三角前帆
        pygame.draw.line(surface, wood_hi, pt(26, 6), pt(42, 12), 2)
        pygame.draw.polygon(surface, ghost_sail_dark, [pt(27, 9), pt(38, 12), pt(27, 20)])
        pygame.draw.lines(surface, trim, False, [pt(27, 10), pt(37, 12), pt(27, 19)], 1)
        # 船艉楼
        stern_points = [pt(-29, 9), pt(-14, 10), pt(-14, 19), pt(-26, 18)]
        pygame.draw.polygon(surface, hull_mid, stern_points)
        pygame.draw.lines(surface, trim, False, [pt(-29, 9), pt(-14, 10), pt(-14, 19), pt(-26, 18)], 2)
        pygame.draw.rect(surface, hull_dark, pygame.Rect(*pt(-25, 15), 7, 4), border_radius=1)
        # 船艉灯
        px, py = pt(-30, 12)
        pygame.draw.circle(surface, (176, 166, 112), (px, py), 5)
        pygame.draw.circle(surface, (118, 110, 76), (px, py), 5, 1)
        pygame.draw.circle(surface, lantern, (px, py), 2)
        # 主桅与帆
        pygame.draw.line(surface, wood, pt(-4, 7), pt(-4, 37), 3)
        pygame.draw.line(surface, wood_hi, pt(-4, 7), pt(-4, 37), 1)
        main_sail = [
            pt(-17, 31), pt(-4, 35), pt(9, 31), pt(7, 21),
            pt(10, 13), pt(1, 16), pt(-4, 11), pt(-10, 15), pt(-16, 12),
        ]
        pygame.draw.polygon(surface, ghost_sail, main_sail)
        pygame.draw.lines(surface, trim, False, main_sail, 1)
        for sail_x in (-11, -4, 3):
            pygame.draw.line(surface, ghost_sail_dark, pt(sail_x, 13), pt(sail_x, 31), 1)
        pygame.draw.line(surface, ghost_sail_dark, pt(-17, 22), pt(8, 22), 1)
        # 帆上的小骷髅徽记
        skull_c = pt(-4, 23)
        pygame.draw.circle(surface, (40, 70, 78), skull_c, 3)
        pygame.draw.circle(surface, (208, 242, 232), (skull_c[0] - 1, skull_c[1] - 1), 1)
        pygame.draw.circle(surface, (208, 242, 232), (skull_c[0] + 2, skull_c[1] - 1), 1)
        pygame.draw.line(surface, (40, 70, 78), pt(-9, 17), pt(1, 14), 2)
        pygame.draw.line(surface, (40, 70, 78), pt(-8, 15), pt(0, 18), 2)
        # 前桅与帆
        pygame.draw.line(surface, wood, pt(14, 7), pt(14, 28), 2)
        fore_sail = [pt(8, 24), pt(14, 27), pt(21, 24), pt(20, 17), pt(23, 11), pt(16, 13), pt(13, 10), pt(8, 13)]
        pygame.draw.polygon(surface, ghost_sail_dark, fore_sail)
        pygame.draw.lines(surface, trim, False, fore_sail, 1)
        # 主桅顶旗（海盗骷髅旗）
        flag = [pt(-4, 37), pt(-16, 41), pt(-16, 35), pt(-4, 34)]
        pygame.draw.polygon(surface, flag_dark, flag)
        pygame.draw.lines(surface, trim, False, flag, 1)
        fx, fy = pt(-12, 37)
        pygame.draw.circle(surface, trim, (fx, fy), 2)
        pygame.draw.line(surface, flag_dark, (fx - 2, fy + 1), (fx + 2, fy + 1), 1)
        # 索具
        pygame.draw.line(surface, (120, 178, 176), pt(-4, 36), pt(27, 8), 1)
        pygame.draw.line(surface, (120, 178, 176), pt(-4, 36), pt(-27, 15), 1)
        pygame.draw.line(surface, (120, 178, 176), pt(14, 27), pt(26, 7), 1)
        # 侧舷炮门与炮口
        for cannon_x in (0, 8, 16):
            cx, cy = pt(cannon_x, 2)
            pygame.draw.circle(surface, (24, 42, 50), (cx, cy), 2)
            pygame.draw.circle(surface, gold, (cx, cy), 2, 1)
        # 幽灵辉光外环
        ring_rect = pygame.Rect(round(self.pos.x - 31), round(self.pos.y - 26), 62, 52)
        pygame.draw.ellipse(surface, (92, 164, 162), ring_rect, 1)
        pygame.draw.ellipse(surface, (64, 118, 124), ring_rect.inflate(8, 8), 1)

        # 血条（宽 48，显示强化后的最大生命）
        bar_width = 48
        hp_rect = pygame.Rect(round(self.pos.x - bar_width / 2), round(self.pos.y - 48), bar_width, 5)
        pygame.draw.rect(surface, HEALTH_BG, hp_rect, border_radius=2)
        if self.hp > 0:
            fill = hp_rect.copy()
            fill.width = max(1, int(hp_rect.width * clamp(self.hp / max(1.0, self.max_hp), 0.0, 1.0)))
            pygame.draw.rect(surface, (132, 228, 198), fill, border_radius=2)
        pygame.draw.rect(surface, BORDER_COLOR, hp_rect, 1, border_radius=2)

    def draw(self, surface):
        if self.summon_type == "ghost_ship":
            self.draw_pirate_ship(surface)
            return
        center = (round(self.pos.x), round(self.pos.y))
        draw_shape_icon(surface, self.shape, self.color, center, self.radius - 1)
        hp_rect = pygame.Rect(round(self.pos.x - 12), round(self.pos.y - self.radius - 9), 24, 4)
        pygame.draw.rect(surface, HEALTH_BG, hp_rect, border_radius=2)
        if self.hp > 0:
            fill = hp_rect.copy()
            fill.width = max(1, int(hp_rect.width * (self.hp / self.max_hp)))
            pygame.draw.rect(surface, self.color, fill, border_radius=2)
        pygame.draw.rect(surface, BORDER_COLOR, hp_rect, 1, border_radius=2)


def add_design_effect(game_state, effect):
    game_state["design_effects"].append(effect)


def spawn_attack_impact(game_state, pos, color, radius=14, thickness=3, lifetime=0.16, burst_count=6, damage=None):
    if damage is not None and damage >= 35:
        radius = radius * 1.5
        thickness += 2
        lifetime = max(lifetime, 0.24)
        burst_count = 10
        game_state["shake_timer"] = max(game_state.get("shake_timer", 0.0), 0.12)
        game_state["shake_magnitude"] = max(game_state.get("shake_magnitude", 0.0), 5.0)
    elif damage is not None and damage >= 15:
        radius = radius * 1.22
        thickness += 1
        lifetime = max(lifetime, 0.2)
        burst_count = 8
        game_state["shake_timer"] = max(game_state.get("shake_timer", 0.0), 0.06)
        game_state["shake_magnitude"] = max(game_state.get("shake_magnitude", 0.0), 3.0)
    game_state["attack_fx"].append(
        AttackImpactEffect(
            pos,
            color,
            radius=radius,
            thickness=thickness,
            lifetime=lifetime,
            burst_count=burst_count,
        )
    )


def spawn_design_projectile(
    owner,
    game_state,
    direction,
    damage,
    damage_type,
    color=None,
    *,
    speed=None,
    max_range=None,
    pierce=False,
    slow_amount=0.0,
    slow_duration=0.0,
    stun_duration=0.0,
    visual_shape="circle",
    on_hit=None,
    explosion_radius=0.0,
    explosion_damage=None,
    explosion_damage_type=None,
    explosion_mp_per_hit=0.0,
    visual_radius=None,
    start=None,
    allow_initial_outside=False,
    radius=None,
    homing_strength=0.0,
    homing_target_id=None,
):
    if direction.length_squared() == 0:
        direction = random_unit_vector()
    direction = direction.normalize()
    velocity = direction * (speed if speed is not None else owner.base_projectile_speed)
    start_pos = pygame.Vector2(start) if start is not None else owner.pos + direction * (owner.radius + 6)
    game_state["projectiles"].append(
        Projectile(
            start_pos,
            velocity,
            owner,
            damage,
            color or owner.color,
            source_kind=damage_type,
            max_range=max_range if max_range is not None else owner.get_current_attack_range(),
            pierce=pierce,
            slow_amount=slow_amount,
            slow_duration=slow_duration,
            radius=radius if radius is not None else PROJECTILE_RADIUS,
            stun_duration=stun_duration,
            homing_strength=homing_strength,
            homing_target_id=homing_target_id,
            visual_shape=visual_shape,
            on_hit=on_hit,
            explosion_radius=explosion_radius,
            explosion_damage=explosion_damage,
            explosion_damage_type=explosion_damage_type or damage_type,
            explosion_mp_per_hit=explosion_mp_per_hit,
            visual_radius=visual_radius,
            spell_trail=damage_type.startswith("design_spell_"),
            allow_initial_outside=allow_initial_outside,
        )
    )


def call_target_method(target, method_name, *args, **kwargs):
    method = getattr(target, method_name, None)
    if callable(method):
        return method(*args, **kwargs)
    return None


def spawn_windstorm_blade_projectile(
    caster,
    game_state,
    direction,
    damage,
    damage_type,
    *,
    speed=620.0,
    max_range=None,
    pierce=False,
    apply_resist=False,
    lifesteal_ratio=0.0,
    ricochet=False,
):
    def on_hit(projectile, target, dealt, hit_game_state):
        if dealt <= 0:
            return
        if isinstance(target, Character):
            apply_design_hit_effects(caster, target, hit_game_state, True)
            # 狂风灵狐：每一发额外造成敌人最大生命 0.5% 的真实伤害
            true_bonus = getattr(target, "max_hp", 0.0) * WINDSTORM_FOX_MAXHP_TRUE_RATIO
            if true_bonus > 0:
                target.take_damage(true_bonus, source=caster, damage_type="true_windstorm_fox_maxhp", game_state=hit_game_state)
            if apply_resist:
                caster.apply_windstorm_physical_resistance()
            if lifesteal_ratio > 0:
                caster.heal(dealt * lifesteal_ratio)
        if ricochet and random.random() < WINDSTORM_FOX_RICOCHET_CHANCE:
            bounce = select_nearest_enemy(target, hit_game_state["characters"])
            if bounce is not None and bounce is not target and bounce.alive and bounce.owner_id != caster.owner_id:
                bounce_direction = bounce.pos - target.pos
                if bounce_direction.length_squared() == 0:
                    bounce_direction = random_unit_vector()
                spawn_windstorm_blade_projectile(
                    caster,
                    hit_game_state,
                    bounce_direction,
                    damage,
                    damage_type,
                    speed=speed,
                    max_range=max_range,
                    pierce=False,
                    apply_resist=False,
                    lifesteal_ratio=lifesteal_ratio,
                    ricochet=False,
                )

    spawn_design_projectile(
        caster,
        game_state,
        direction,
        damage,
        damage_type,
        WINDSTORM_FOX_BLADE_COLOR,
        speed=speed,
        max_range=max_range,
        pierce=pierce,
        visual_shape="crescent",
        on_hit=on_hit,
    )


def apply_raikiri_mark(attacker, target, amount, game_state):
    if not isinstance(target, Character):
        return
    previous = getattr(target, "design_raikiri_mark", 0)
    new_mark = min(RAIKIRI_MARK_MAX, previous + amount)
    target.design_raikiri_mark = new_mark
    if new_mark > 0 and hasattr(target, "apply_slow"):
        target.apply_slow(RAIKIRI_MARK_SLOW_PER * new_mark, 3.0)
    if game_state is not None:
        spawn_damage_text(game_state, target, 0.0, text=f"雷痕{new_mark}", color=RAIKIRI_COLOR)


def apply_kenshi_mark(attacker, target, amount, game_state):
    if not isinstance(target, Character):
        return
    new_mark = min(KENSHI_MARK_MAX, getattr(target, "design_kenshi_mark", 0) + amount)
    target.design_kenshi_mark = new_mark
    target.design_kenshi_mark_timer = KENSHI_MARK_DURATION
    if game_state is not None:
        spawn_damage_text(game_state, target, 0.0, text=f"狐印{new_mark}", color=KENSHI_COLOR)


def apply_design_hit_effects(attacker, target, game_state, is_melee):
    role_num = attacker.design_meta.get("role_num")
    if role_num == 152:
        # 152 碎墙力士：英雄吃失衡；任意敌方目标叠蛮力并回复8充能
        if getattr(target, "owner_id", None) != attacker.owner_id:
            if isinstance(target, Character):
                call_target_method(
                    target, "apply_slow",
                    RAMPART_IMBALANCE_SLOW, RAMPART_IMBALANCE_DURATION,
                )
                target.design_rampart_imbalance_timer = max(
                    getattr(target, "design_rampart_imbalance_timer", 0.0),
                    RAMPART_IMBALANCE_DURATION,
                )
            attacker.add_rampart_rage(1, game_state)
            attacker.gain_mp(RAMPART_CHARGE_PER_ATTACK, "rampart_hit")
        if not isinstance(target, Character):
            return
    if not isinstance(target, Character):
        return
    if role_num == 44 and random.random() < 0.6:
        call_target_method(target, "apply_bleed", 1)
    if role_num == 45 and random.random() < PLAGUE_BASIC_POISON_CHANCE:
        call_target_method(target, "add_poison_progress", 1.0)
    if role_num == 68 and random.random() < ARACHNID_BASIC_POISON_CHANCE:
        call_target_method(target, "add_poison_progress", 1.0)
    if role_num == 62 and random.random() < 0.1:
        call_target_method(target, "apply_cold", 1)
    if role_num == 64 and random.random() < 0.01:
        call_target_method(target, "apply_sleep", 5.0)
    if role_num == 105:
        target.design_ember = min(FLAME_EMBER_MAX, target.design_ember + 1)
        target.design_ember_timer = FLAME_EMBER_DURATION
        if target.design_ember >= FLAME_EMBER_MAX:
            target.take_damage(FLAME_EMBER_BURST_DAMAGE, source=attacker, damage_type="design_spell_flame_ember_burst", game_state=game_state)
            target.design_ember = 0
            target.design_ember_timer = 0.0
            spawn_attack_impact(game_state, target.pos, (232, 86, 52), radius=18, thickness=3, burst_count=12)
    if role_num == 107:
        target.design_stolen_marks = min(STOLEN_MARK_MAX, target.design_stolen_marks + 1)
        target.design_bonus_speed = max(-0.3, target.design_bonus_speed - STOLEN_STEAL_RATIO)
        attacker.design_bonus_speed = min(0.2, attacker.design_bonus_speed + STOLEN_STEAL_RATIO)
    if role_num == 108:
        rift_start = pygame.Vector2(attacker.pos)
        rift_end = pygame.Vector2(target.pos)
        add_design_effect(
            game_state,
            DesignEffect(
                "rift_field",
                attacker,
                (rift_start + rift_end) * 0.5,
                radius=RIFT_WIDTH * 0.5,
                lifetime=RIFT_FIELD_DURATION,
                start_pos=rift_start,
                end_pos=rift_end,
                detonation_damage=(
                    attacker.base_attack_damage
                    * RIFT_DETONATION_ATTACK_RATIO
                ),
            ),
        )
    if role_num == 78 and random.random() < 0.2:
        call_target_method(target, "apply_hell_burn", 1, HELLBRINGER_BURN_DURATION, attacker)
    if role_num == 80:
        target.design_bonus_speed = max(-0.25, target.design_bonus_speed - 0.05)
        attacker.design_bonus_speed = min(0.25, attacker.design_bonus_speed + 0.05)
        attacker.design_time_theft_stacks = min(5, attacker.design_time_theft_stacks + 1)
    if role_num == 86:
        if hasattr(target, "apply_soulbinder_mark"):
            target.apply_soulbinder_mark(attacker)
        else:
            target.design_marked = True
            target.design_mark_duration = max(target.design_mark_duration, SOULBINDER_MARK_DURATION)
            target.design_mark_owner_id = attacker.owner_id
    if role_num == 99:
        if attacker.design_phoenix_same_target_id != id(target):
            attacker.design_phoenix_same_target_id = id(target)
            attacker.design_phoenix_same_hits = 1
        else:
            attacker.design_phoenix_same_hits += 1
        if attacker.design_phoenix_same_hits >= 12:
            attacker.design_phoenix_same_hits = 0
            target.apply_phoenix_fire(1, source=attacker, game_state=game_state)
    if role_num == 100:
        attacker.add_shell(1)
    if role_num == 102:
        attacker.design_dragon_hit_count += 1
        if attacker.design_dragon_hit_count % DRAGON_BREATH_HIT_INTERVAL == 0:
            attacker.add_dragon_breath(1)
    if role_num == 103:
        target.design_susanoo_prowl = min(SUSANOO_PROWL_MAX, target.design_susanoo_prowl + SUSANOO_PROWL_APPLY_ON_HIT)
    if role_num == 114:
        target.design_squad_mark_timer = SQUAD_MARK_DURATION
        target.design_squad_mark_owner_id = attacker.owner_id
    if role_num == 117 and getattr(target, "design_raikiri_mark", 0) > 0:
        chain_candidates = [
            candidate for candidate in get_targetables(game_state)
            if candidate.alive
            and candidate.owner_id != attacker.owner_id
            and candidate is not target
            and (candidate.pos - target.pos).length() <= RAIKIRI_CHAIN_RANGE
        ]
        chain_target = (
            min(
                chain_candidates,
                key=lambda candidate: (
                    candidate.pos - target.pos
                ).length_squared(),
            )
            if chain_candidates else None
        )
        if chain_target is not None:
            chain_damage = attacker.get_current_basic_damage() * RAIKIRI_CHAIN_RATIO
            chain_target.take_damage(chain_damage, source=attacker, damage_type="design_spell_raikiri_chain", game_state=game_state)
            game_state["beam_events"].append(BeamEvent(target.pos, chain_target.pos, (180, 230, 255)))
            target.design_raikiri_mark = max(
                0, getattr(target, "design_raikiri_mark", 0) - 1
            )
    if role_num == 69 and random.random() < 0.2:
        call_target_method(target, "apply_stun", 0.3)
    if role_num == 50 and attacker.design_element_mode:
        elem = attacker.design_element_mode
        if elem == "ice":
            call_target_method(
                target, "apply_attack_speed_slow",
                ELEMENTALIST_ICE_AS_SLOW, ELEMENTALIST_ICE_AS_SLOW_DURATION,
            )
        elif elem == "fire":
            call_target_method(target, "apply_hell_burn", 1, HELLBRINGER_BURN_DURATION, attacker)
        elif elem == "electric":
            if random.random() < ELEMENTALIST_ELECTRIC_STUN_CHANCE:
                call_target_method(target, "apply_stun", ELEMENTALIST_ELECTRIC_STUN_DURATION)
    if role_num == 71 and is_melee:
        spawn_design_projectile(
            attacker,
            game_state,
            target.pos - attacker.pos,
            SPELLBLADE_ORB_DAMAGE,
            "design_spell_spellblade_orb",
            (214, 168, 255),
            speed=SPELLBLADE_ORB_SPEED,
            max_range=SPELLBLADE_ORB_RANGE,
            homing_strength=SPELLBLADE_ORB_HOMING,
            homing_target_id=id(target),
        )
    # 近战命中火花（克制档）：重击大粒少 / 轻灵细粒多，统一在命中入口接入
    if is_melee:
        spawn_melee_hit_spark(attacker, target, game_state)


def fire_design_basic_attack(attacker, target, game_state):
    if getattr(attacker, "design_powder_dying", False):
        return
    if getattr(attacker, "twin_mirror_chant_timer", 0.0) > 0:
        return
    if (
        attacker.job_name == LIGHTWEAVER_JOB_NAME
        and getattr(attacker, "design_ray_channel_timer", 0.0) > 0
    ):
        return
    role_num = attacker.design_meta.get("role_num")
    if getattr(attacker, "design_fear_timer", 0.0) > 0:
        return
    if getattr(attacker, "design_confuse_timer", 0.0) > 0:
        return
    if getattr(attacker, "design_sparrow_host_id", None) is not None:
        return  # 雀影附着中不普攻
    if role_num == 166:
        # 166 萦念祭司：普攻无伤害，治疗生命比例最低友方并叠虚念/充能
        attacker._design_cached_characters = game_state["characters"]
        attacker.yearn_basic_heal(game_state)
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    if target is None or not target.alive:
        return
    attacker._design_cached_characters = game_state["characters"]
    if role_num == 55:
        # 55 榴弹炮手：弹匣打空后进入换弹，换弹期间无法普攻
        if (
            getattr(attacker, "design_grenadier_reload_timer", 0.0) > 0
            or getattr(attacker, "design_grenadier_ammo", 0) <= 0
        ):
            attacker.attack_cooldown = max(
                getattr(attacker, "attack_cooldown", 0.0),
                getattr(attacker, "design_grenadier_reload_timer", 0.0),
                0.25,
            )
            return
    if role_num == 138 and getattr(attacker, "design_volley_barrage_timer", 0.0) > 0:
        # 138 千刃游侠【连射压制】期间：普攻由连射取代
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        return
    if role_num == 135 and getattr(target, "owner_id", None) == attacker.owner_id:
        # 135 涟泉巫女【涟泉普照】：普攻治疗友方并沿链跳跃（最多 3 人，逐跳 ×0.75）
        attacker.ripple_heal_chain(target, game_state)
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    if role_num == 134 and getattr(target, "owner_id", None) == attacker.owner_id:
        # 134 曦光祭司【仁心普照】：普攻目标为友方 → 治疗（治疗量 = 当前普攻伤害的 200%）
        heal_amount = attacker.get_current_basic_damage() * RAINMENDER_BASIC_HEAL_RATIO
        healed = target.heal(heal_amount) if hasattr(target, "heal") else 0.0
        attacker.rainmender_apply_heal(target, healed, game_state, nominal=heal_amount)
        game_state["beam_events"].append(BeamEvent(attacker.pos, target.pos, RAINMENDER_HEAL_COLOR))
        spawn_attack_impact(game_state, target.pos, RAINMENDER_HEAL_COLOR, radius=12, thickness=2, burst_count=6)
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    if role_num == 147 and getattr(target, "owner_id", None) == attacker.owner_id:
        # 147 圣咏医师【仁心圣咏】：普攻目标为友方 → 治疗（普攻伤害 350%，吃【合唱共鸣】加成）
        heal_amount = float(
            math.floor(
                float(attacker.base_attack_damage)
                * HYMN_BASIC_HEAL_RATIO
                * attacker.hymn_heal_multiplier(game_state)
                + 1e-9
            )
        )
        healed = target.heal(heal_amount) if hasattr(target, "heal") else 0.0
        attacker.hymn_apply_heal(target, healed, game_state, nominal=heal_amount)
        game_state["beam_events"].append(BeamEvent(attacker.pos, target.pos, HYMN_HILITE_COLOR))
        spawn_attack_impact(game_state, target.pos, HYMN_COLOR, radius=14, thickness=2, burst_count=8)
        spawn_attack_impact(game_state, target.pos, (255, 248, 226), radius=22, thickness=1, burst_count=6)
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    if role_num == 128:
        # 聚光使被动【激光滋人】：普攻替换为锁定目标照射 3 秒的激光（逐秒 30/40/50 法伤），攻击间隔 6 秒
        add_design_effect(
            game_state,
            DesignEffect(
                "laze",
                attacker,
                pygame.Vector2(target.pos),
                radius=LAZE_CORE_WIDTH,
                lifetime=LAZE_DURATION,
                target_id=id(target),
                damage_schedule=LAZE_DAMAGES,
                mp_gain_ratio=LAZE_MP_GAIN_RATIO,
            ),
        )
        game_state["beam_events"].append(BeamEvent(attacker.pos, target.pos, LAZE_CORE_COLOR))
        attacker.attack_cooldown = LAZE_INTERVAL
        attacker.on_attack_committed()
        return
    if role_num == 91 and getattr(attacker, "phantom_lancer_spear_charges", 0) > 0:
        # 枪意突刺（冷锋枪化为 3 层枪意，普攻变为短距冲刺突刺）
        direction = target.pos - attacker.pos
        if direction.length_squared() == 0:
            return
        direction = direction.normalize()
        start_pos = pygame.Vector2(attacker.pos)
        dash_distance = min(42.0, max(18.0, (target.pos - attacker.pos).length() - (target.radius + attacker.radius + 2.0)))
        attacker.pos += direction * dash_distance
        attacker.pos.x = clamp(attacker.pos.x, ARENA_RECT.left + attacker.radius, ARENA_RECT.right - attacker.radius)
        attacker.pos.y = clamp(attacker.pos.y, ARENA_RECT.top + attacker.radius, ARENA_RECT.bottom - attacker.radius)
        attacker.update_rect()
        game_state["melee_effects"].append(MeleeSwingEffect(start_pos, attacker.pos + direction * (target.radius + 10), attacker.get_visual_color()))
        game_state["beam_events"].append(BeamEvent(start_pos, attacker.pos, (86, 224, 232)))
        thrust_damage = attacker.get_current_basic_damage() * 0.8 * attacker.get_target_attack_bonus(target)
        dealt = target.take_damage(thrust_damage, source=attacker, damage_type="basic_melee", game_state=game_state, ignore_physical_resistance=True)
        if dealt > 0:
            spawn_attack_impact(game_state, target.pos, (86, 224, 232), radius=12, thickness=2, burst_count=6)
            attacker.heal(40.0)
        attacker.phantom_lancer_spear_charges -= 1
        attacker.phantom_lancer_throw_speed_timer = PHANTOM_LANCER_THROW_SPEED_DURATION
        attacker.phantom_lancer_spear_hunt_timer = max(getattr(attacker, "phantom_lancer_spear_hunt_timer", 0.0), PHANTOM_LANCER_SPEAR_HUNT_DURATION)
        if random.random() < 0.5:
            cast_design_skill(attacker, game_state, "phantom_lancer_throw")
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    if role_num == 85:
        # 85 剑灵【御剑飞刺】：普攻连出 3 道剑气，每道 60% 攻击力物理伤害
        direction = target.pos - attacker.pos
        if direction.length_squared() == 0:
            direction = random_unit_vector()
        direction = direction.normalize()
        shot_damage = (
            attacker.get_current_basic_damage()
            * SWORD_SPIRIT_BASIC_RATIO
            * attacker.get_target_attack_bonus(target)
        )
        for _ in range(SWORD_SPIRIT_BASIC_HITS):
            spawn_design_projectile(
                attacker,
                game_state,
                direction,
                shot_damage,
                attacker.get_design_damage_type("basic"),
                SWORD_SPIRIT_COLOR,
                speed=max(attacker.config.get("projectile_speed", 310.0), 380.0),
                max_range=attacker.get_current_attack_range(),
                visual_shape="qi_sword",
            )
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    if role_num == 89:
        # 89 音波大师【随身音响】：普攻变为半径80扩散音波，随机蓝/红/绿
        attacker.acoustic_basic_wave(game_state)
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    if role_num == 90:
        # 90 收藏家【狂热收藏】：随机获得环绕武器，并让所有环绕武器随普攻攻击
        attacker.collector_gain_random_weapon()
        direction = target.pos - attacker.pos
        if direction.length_squared() == 0:
            direction = random_unit_vector()
        direction = direction.normalize()
        spawn_design_projectile(
            attacker,
            game_state,
            direction,
            attacker.get_current_basic_damage() * attacker.get_target_attack_bonus(target),
            attacker.get_design_damage_type("basic"),
            max_range=attacker.get_current_attack_range(),
        )
        attacker.collector_fire_orbiting_weapons(target, game_state)
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    repeats = max(1, int(attacker.config.get("attack_repeat", 1)))
    # 142 的加速增伤已统一在 take_damage 中按“所有伤害”结算，这里避免普攻重复乘算。
    basic_target_bonus = (
        1.0
        if attacker.job_name == VERDICT_JOB_NAME
        else attacker.get_target_attack_bonus(target)
    )
    damage = attacker.get_current_basic_damage() * basic_target_bonus
    if role_num == 136:
        # 136 血岩巨像【岩拳】：额外附带100%基础攻击力的物理伤害，
        # 与基础普攻伤害合并为同一次同步结算，均视为普攻伤害。
        damage += attacker.base_attack_damage * COLOSSUS_ROCK_FIST_RATIO
    if role_num == 139:
        # 139 虚蓝咒士：枯竭回响增伤后的普攻法术伤害向下取整
        damage = float(math.floor(damage))
    if role_num == 52 and getattr(attacker, "gravekeeper_empowered_hits", 0) > 0:
        damage = (
            GRAVEKEEPER_EMPOWERED_BASE_DAMAGE
            + attacker.get_current_basic_damage() * GRAVEKEEPER_EMPOWERED_ATTACK_RATIO
        )
        attacker.gravekeeper_empowered_hits = max(0, int(attacker.gravekeeper_empowered_hits) - 1)
    if role_num == 50:
        damage *= attacker.get_elementalist_basic_damage_multiplier()
    if role_num == 135:
        # 135 涟泉巫女：无可治疗友方时，替代攻击为80%基础攻击力法术伤害
        damage = float(
            math.floor(
                attacker.base_attack_damage
                * RAINMENDER_ENEMY_DAMAGE_RATIO
            )
        )
    elif role_num == 147:
        # 147 圣咏医师：无可治疗友方时，替代攻击为70%基础攻击力法术伤害
        damage = float(attacker.base_attack_damage) * HYMN_ENEMY_DAMAGE_RATIO
    elif role_num == 134:
        # 134 曦光祭司：没有可治疗的友方时对敌人只造成衰减普攻伤害
        damage *= RAINMENDER_ENEMY_DAMAGE_RATIO
    if role_num == 59 and isinstance(target, Character) and attacker.design_ranger_lock_timer > 0 and attacker.design_ranger_lock_target_id == target.id:
        damage *= RANGER_LOCK_DAMAGE_MULTIPLIER
    if role_num == 57:
        damage = random.choice(attacker.config.get("attack_random_values", [damage]))
    if role_num == 53 and attacker.design_sentinel_lock:
        damage *= 3.0
    if role_num == 92:
        direction = target.pos - attacker.pos
        if direction.length_squared() == 0:
            direction = random_unit_vector()
        direction = direction.normalize()
        game_state["melee_effects"].append(MeleeSwingEffect(attacker.pos + direction * (attacker.radius + 2), attacker.pos + direction * (attacker.get_current_attack_range() + 10)))
        attacker.start_soul_chain(target, game_state)
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    if role_num == 94:
        direction = target.pos - attacker.pos
        if direction.length_squared() == 0:
            direction = random_unit_vector()
        direction = direction.normalize()
        combo_step = max(1, min(5, int(getattr(attacker, "sunfire_combo_step", 1))))
        fire_form = attacker.sunfire_fire_timer > 0
        if combo_step == 1:
            half_angle = 34.0 * (1.5 if fire_form else 1.0)
            targets = collect_targets_in_cone(attacker.pos, direction, 82.0, half_angle, attacker.owner_id, game_state)
            for victim in targets:
                dealt = victim.take_damage(10.0, source=attacker, damage_type="design_physical_sunfire_1", game_state=game_state)
                if dealt > 0:
                    apply_design_hit_effects(attacker, victim, game_state, True)
            if fire_form:
                bonus_damage = attacker.max_hp * SUNFIRE_TRUE_RATIO_1
                for victim in targets:
                    if victim.alive:
                        if isinstance(victim, Character):
                            victim.take_damage(
                                bonus_damage,
                                source=attacker,
                                damage_type="true_sunfire_1",
                                game_state=game_state,
                                count_on_damage_dealt=False,
                            )
                        else:
                            victim.take_damage(bonus_damage, source=attacker, damage_type="true_sunfire_1", game_state=game_state)
        elif combo_step == 2:
            start_pos = pygame.Vector2(attacker.pos)
            distance = (target.pos - attacker.pos).length()
            dash_distance = clamp(distance - (target.radius + attacker.radius + 4.0), 26.0, 84.0)
            end_pos = attacker.pos + direction * dash_distance
            end_pos.x = clamp(end_pos.x, ARENA_RECT.left + attacker.radius, ARENA_RECT.right - attacker.radius)
            end_pos.y = clamp(end_pos.y, ARENA_RECT.top + attacker.radius, ARENA_RECT.bottom - attacker.radius)
            dash_targets = []
            for victim in get_targetables(game_state):
                if not victim.alive or victim.owner_id == attacker.owner_id:
                    continue
                if distance_point_to_segment(victim.pos, start_pos, end_pos) <= victim.radius + attacker.radius + 12.0:
                    dash_targets.append(victim)
            game_state["melee_effects"].append(MeleeSwingEffect(start_pos, end_pos))
            for victim in dash_targets:
                dealt = victim.take_damage(12.0, source=attacker, damage_type="design_physical_sunfire_2", game_state=game_state)
                if dealt > 0:
                    apply_design_hit_effects(attacker, victim, game_state, True)
            if fire_form:
                bonus_damage = attacker.max_hp * SUNFIRE_TRUE_RATIO_2
                for victim in dash_targets:
                    if victim.alive:
                        if isinstance(victim, Character):
                            victim.take_damage(
                                bonus_damage,
                                source=attacker,
                                damage_type="true_sunfire_2",
                                game_state=game_state,
                                count_on_damage_dealt=False,
                            )
                        else:
                            victim.take_damage(bonus_damage, source=attacker, damage_type="true_sunfire_2", game_state=game_state)
                attacker.sunfire_invuln_timer = SUNFIRE_INVULN_DURATION
            attacker.pos = end_pos
            attacker.update_rect()
            attacker.recent_move_dir = direction
        elif combo_step == 3:
            for _ in range(3):
                if not target.alive:
                    break
                dealt = target.take_damage(5.0, source=attacker, damage_type="design_physical_sunfire_3", game_state=game_state)
                if dealt > 0:
                    apply_design_hit_effects(attacker, target, game_state, True)
                    if fire_form:
                        bonus_damage = attacker.max_hp * SUNFIRE_TRUE_RATIO_3
                        if isinstance(target, Character):
                            target.take_damage(
                                bonus_damage,
                                source=attacker,
                                damage_type="true_sunfire_3",
                                game_state=game_state,
                                count_on_damage_dealt=False,
                            )
                        else:
                            target.take_damage(bonus_damage, source=attacker, damage_type="true_sunfire_3", game_state=game_state)
            attacker.sunfire_evasion_timer = SUNFIRE_EVADE_DURATION
        elif combo_step == 4:
            targets = collect_targets_in_cone(attacker.pos, direction, 92.0, 38.0, attacker.owner_id, game_state)
            for victim in targets:
                dealt = victim.take_damage(23.0, source=attacker, damage_type="design_physical_sunfire_4", game_state=game_state)
                if dealt > 0:
                    apply_design_hit_effects(attacker, victim, game_state, True)
                    if isinstance(victim, Character):
                        victim.apply_slow(0.2, 2.0)
            if fire_form:
                bonus_damage = attacker.max_hp * SUNFIRE_TRUE_RATIO_4
                for victim in targets:
                    if victim.alive:
                        if isinstance(victim, Character):
                            victim.take_damage(
                                bonus_damage,
                                source=attacker,
                                damage_type="true_sunfire_4",
                                game_state=game_state,
                                count_on_damage_dealt=False,
                            )
                        else:
                            victim.take_damage(bonus_damage, source=attacker, damage_type="true_sunfire_4", game_state=game_state)
        elif combo_step == 5:
            targets = []
            for victim in get_targetables(game_state):
                if not victim.alive or victim.owner_id == attacker.owner_id:
                    continue
                if (victim.pos - attacker.pos).length() <= attacker.radius + 72.0 + getattr(victim, "radius", 0):
                    targets.append(victim)
            for victim in targets:
                dealt = victim.take_damage(15.0, source=attacker, damage_type="design_physical_sunfire_5", game_state=game_state)
                if dealt > 0:
                    apply_design_hit_effects(attacker, victim, game_state, True)
            if fire_form:
                for victim in targets:
                    if victim.alive:
                        bonus_damage = max(1.0, (getattr(victim, "max_hp", 0.0) - getattr(victim, "hp", 0.0)) * SUNFIRE_TRUE_RATIO_5)
                        if isinstance(victim, Character):
                            victim.take_damage(
                                bonus_damage,
                                source=attacker,
                                damage_type="true_sunfire_5",
                                game_state=game_state,
                                count_on_damage_dealt=False,
                            )
                        else:
                            victim.take_damage(bonus_damage, source=attacker, damage_type="true_sunfire_5", game_state=game_state)
                attacker.heal(60.0)
            else:
                attacker.heal(30.0)
            primary_target = select_nearest_enemy(attacker, game_state["characters"])
            if fire_form and primary_target is not None:
                knockback_dir = primary_target.pos - attacker.pos
                if knockback_dir.length_squared() > 0:
                    primary_target.apply_knockback(knockback_dir, 160.0)
        attacker.sunfire_combo_step = 1 if combo_step >= 5 else combo_step + 1
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    if role_num == 95:
        full_qi = getattr(attacker, "windstorm_qi_stacks", 0) >= WINDSTORM_FOX_QI_MAX
        blade_damage = damage * (WINDSTORM_FOX_DOUBLE_BLADE_RATIO if full_qi else 1.0)
        attack_dir = target.pos - attacker.pos
        if attack_dir.length_squared() == 0:
            attack_dir = random_unit_vector()
        attack_dir = attack_dir.normalize()
        blade_dirs = [attack_dir]
        if full_qi:
            blade_dirs = [
                attack_dir.rotate(-WINDSTORM_FOX_DOUBLE_BLADE_ROTATION),
                attack_dir.rotate(WINDSTORM_FOX_DOUBLE_BLADE_ROTATION),
            ]
        for blade_dir in blade_dirs:
            spawn_windstorm_blade_projectile(
                attacker,
                game_state,
                blade_dir,
                blade_damage,
                attacker.get_design_damage_type("windstorm_blade"),
                speed=max(attacker.base_projectile_speed * 1.45, 620.0),
                max_range=max(attacker.get_current_attack_range() + 80.0, 520.0),
            )
        if full_qi and random.random() < WINDSTORM_FOX_DASH_CHANCE:
            retreat = -attack_dir
            if retreat.length_squared() > 0:
                retreat = retreat.normalize()
                attacker.pos += retreat * WINDSTORM_FOX_DASH_DISTANCE
                attacker.pos.x = clamp(attacker.pos.x, ARENA_RECT.left + attacker.radius, ARENA_RECT.right - attacker.radius)
                attacker.pos.y = clamp(attacker.pos.y, ARENA_RECT.top + attacker.radius, ARENA_RECT.bottom - attacker.radius)
                attacker.recent_move_dir = retreat
                attacker.update_rect()
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    if role_num == 148:
        # 148 双相刺影：双相斩——影相附真伤 / 刃相叠刃痕（双相共振时两者同时生效）
        direction = target.pos - attacker.pos
        if direction.length_squared() == 0:
            direction = random_unit_vector()
        direction = direction.normalize()
        twin_damage = attacker.get_current_basic_damage() * attacker.get_target_attack_bonus(target)
        if attacker.twin_shadow_active():
            game_state["melee_effects"].append(
                MeleeSwingEffect(
                    attacker.pos + direction * (attacker.radius + 2),
                    attacker.pos + direction * (attacker.get_current_attack_range() + 10),
                    TWINSHADE_SHADOW_COLOR,
                )
            )
        if attacker.twin_blade_active():
            game_state["melee_effects"].append(
                MeleeSwingEffect(
                    attacker.pos + direction.rotate(20.0) * (attacker.radius + 2),
                    attacker.pos + direction.rotate(20.0) * (attacker.get_current_attack_range() + 12),
                    TWINSHADE_BLADE_COLOR,
                )
            )
        dealt = target.take_damage(twin_damage, source=attacker, damage_type="design_physical_twin_slash", game_state=game_state)
        if dealt > 0:
            apply_design_hit_effects(attacker, target, game_state, True)
        if target.alive:
            # 命中即触发姿态被动；即使物理伤害被护盾完全吸收，真伤/刃痕仍生效
            attacker.twin_apply_pose_on_hit(target, game_state)
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    if role_num == 77:
        # 77 影舞者【暗影双刀】：单次物理普攻，命中 +1 层【影】；大招期间无法普攻
        if getattr(attacker, "design_shadow_waltz_active", False):
            return
        direction = target.pos - attacker.pos
        if direction.length_squared() == 0:
            direction = random_unit_vector()
        direction = direction.normalize()
        slash_color = SHADOW_WALTZ_COLOR if getattr(
            attacker, "design_shadow_waltz_active", False
        ) else SHADOW_COLOR
        game_state["melee_effects"].append(
            MeleeSwingEffect(
                attacker.pos + direction * (attacker.radius + 2),
                attacker.pos + direction * (attacker.get_current_attack_range() + 10),
                slash_color,
            )
        )
        damage = (
            attacker.get_current_basic_damage()
            * attacker.get_target_attack_bonus(target)
        )
        dealt = target.take_damage(
            damage,
            source=attacker,
            damage_type="design_physical_shadow_basic",
            game_state=game_state,
        )
        if dealt > 0:
            apply_design_hit_effects(attacker, target, game_state, True)
            attacker.add_shadow_stack(1, game_state)
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    if role_num == 76:
        # 76 练气士【快剑】：80% 攻击力物理；命中 +1 青溟剑势；
        # 澄心境期间普攻伤害 +60%，并令所有飞剑随普攻齐射（每把 10% 攻击力）
        direction = target.pos - attacker.pos
        if direction.length_squared() == 0:
            direction = random_unit_vector()
        direction = direction.normalize()
        chengxin = bool(getattr(attacker, "design_qi_chengxin_active", False))
        slash_color = QI_CHENGXIN_COLOR if chengxin else QI_SWORD_COLOR
        game_state["melee_effects"].append(
            MeleeSwingEffect(
                attacker.pos + direction * (attacker.radius + 2),
                attacker.pos + direction * (attacker.get_current_attack_range() + 10),
                slash_color,
            )
        )
        basic_damage = attacker.get_current_basic_damage() * QI_BASIC_DAMAGE_RATIO
        if chengxin:
            basic_damage *= 1.0 + QI_CHENGXIN_BASIC_DAMAGE_BONUS
        dealt = target.take_damage(
            basic_damage * attacker.get_target_attack_bonus(target),
            source=attacker,
            damage_type="design_physical_qi_sword",
            game_state=game_state,
        )
        if dealt > 0:
            apply_design_hit_effects(attacker, target, game_state, True)
            attacker.gain_qi_sword_intent(1, game_state)
        temp_swords = 0
        if getattr(attacker, "design_qi_temp_sword_timer", 0.0) > 0.0:
            temp_swords = max(0, int(getattr(attacker, "design_qi_temp_swords", 0)))
        state_swords = (
            max(0, int(getattr(attacker, "design_qi_chengxin_swords", 0)))
            if chengxin
            else 0
        )
        sword_count = state_swords + temp_swords
        if sword_count > 0:
            sword_damage = (
                attacker.get_current_basic_damage() * QI_CHENGXIN_SYNC_SWORD_RATIO
            )
            side_vec = pygame.Vector2(-direction.y, direction.x)
            center_index = (sword_count - 1) * 0.5
            sword_color = QI_CHENGXIN_COLOR if chengxin else QI_SWORD_COLOR
            for sword_index in range(sword_count):
                offset = sword_index - center_index
                sword_start = (
                    attacker.pos - direction * (attacker.radius * 0.3)
                    + side_vec * (offset * 3.5)
                )
                sword_end = (
                    target.pos
                    + side_vec * (((sword_index % 3) - 1) * 4.0)
                    - direction * (((sword_index % 2) - 0.5) * 4.0)
                )
                spawn_qi_sword_return(
                    game_state,
                    sword_start,
                    sword_end,
                    attacker,
                    color=sword_color,
                    duration=0.46,
                    delay=(sword_index % 3) * 0.015,
                    scale=1.12,
                    return_offset=side_vec * (offset * 3.0),
                )
                if getattr(target, "alive", False):
                    sync_dealt = target.take_damage(
                        sword_damage * attacker.get_target_attack_bonus(target),
                        source=attacker,
                        damage_type="design_physical_qi_chengxin_sync",
                        game_state=game_state,
                    )
                    if sync_dealt > 0:
                        attacker.heal(attacker.max_hp * QI_CHENGXIN_SYNC_HEAL_RATIO)
            if sword_count > 0 and game_state is not None:
                spawn_attack_impact(
                    game_state, target.pos, sword_color,
                    radius=18, thickness=2, burst_count=10,
                )
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    if role_num == 71:
        # 71 魔剑士【三相轮转】：法术 → 物理 → 真实 三属性循环，命中叠符文；满 5 层下一次普攻炸裂
        direction = target.pos - attacker.pos
        if direction.length_squared() == 0:
            direction = random_unit_vector()
        direction = direction.normalize()
        sb_kind = attacker.spellblade_current_kind()
        sb_color = SPELLBLADE_KIND_COLORS.get(sb_kind, SPELLBLADE_KIND_COLORS["spell"])
        game_state["melee_effects"].append(
            MeleeSwingEffect(
                attacker.pos + direction * (attacker.radius + 2),
                attacker.pos + direction * (attacker.get_current_attack_range() + 10),
                sb_color,
            )
        )
        sb_damage = (
            attacker.get_current_basic_damage()
            * attacker.get_target_attack_bonus(target)
            * attacker.spellblade_damage_multiplier()
            * attacker.spellblade_kind_multiplier()
        )
        sb_type = SPELLBLADE_KIND_DAMAGE_TYPES.get(sb_kind, "design_spell_spellblade_cycle")
        dealt = target.take_damage(sb_damage, source=attacker, damage_type=sb_type, game_state=game_state)
        if dealt > 0:
            apply_design_hit_effects(attacker, target, game_state, True)
            attacker.add_spellblade_rune(1, game_state)
        attacker.spellblade_advance_cycle()
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    if role_num == 149:
        # 149 共鸣咏者：法术远程普攻；命中后+8基础充能，空场时额外+6
        direction = target.pos - attacker.pos
        if direction.length_squared() <= 1e-6:
            direction = random_unit_vector()
        direction = direction.normalize()

        def _resonance_on_hit(projectile, hit_target, dealt, hit_game_state):
            # 充能在普攻命中后结算：先+8，再判定周围40内是否无人（额外+6）
            attacker.gain_mp(RESONANCE_CHARGE_PER_ATTACK, "resonance_attack")
            attacker.resonance_lonely_mp(hit_game_state)

        spawn_design_projectile(
            attacker,
            game_state,
            direction,
            attacker.get_current_basic_damage(),
            attacker.get_design_damage_type("basic"),
            RESONANCE_COLOR,
            on_hit=_resonance_on_hit,
        )
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    if role_num == 156:
        # 156 破军剑客【裂斩】：命中后对场上所有带【破】的敌人各打出 n 段【追击】
        direction = target.pos - attacker.pos
        if direction.length_squared() <= 1e-6:
            direction = random_unit_vector()
        direction = direction.normalize()
        game_state["melee_effects"].append(
            MeleeSwingEffect(
                attacker.pos + direction * (attacker.radius + 2),
                attacker.pos + direction * (attacker.get_current_attack_range() + 8),
                BREAK_COLOR,
            )
        )
        base_damage = attacker.get_current_basic_damage()
        dealt = target.take_damage(
            base_damage * attacker.get_target_attack_bonus(target),
            source=attacker,
            damage_type="design_physical_break_slash",
            game_state=game_state,
        )
        if dealt > 0:
            apply_design_hit_effects(attacker, target, game_state, True)
        # 追击：对场上每个带【破】的敌人（含当前目标）各 n 段，每段 50% 普攻
        for unit in get_targetables(game_state):
            if not unit.alive or unit.owner_id == attacker.owner_id:
                continue
            attacker.break_chase_strike(unit, attacker.base_attack_damage, game_state)
        if dealt > 0:
            attacker.gain_mp(BREAKPOINT_CHARGE_PER_ATTACK, "break_hit")
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    if role_num == 164:
        # 164 罪业术士【罪业弹】：伤害吃【罪业】加成；最后癫狂期间普攻伤害翻倍
        direction = target.pos - attacker.pos
        if direction.length_squared() <= 1e-6:
            direction = random_unit_vector()
        direction = direction.normalize()
        hex_damage = attacker.get_current_basic_damage() * attacker.hex_basic_damage_mult() * (1.0 + attacker.hex_stain_bonus())
        spawn_design_projectile(
            attacker,
            game_state,
            direction,
            hex_damage,
            attacker.get_design_damage_type("basic"),
            HEX_COLOR,
            speed=760.0,
            max_range=attacker.get_current_attack_range(),
        )
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    if role_num == 163:
        # 163 三相咒士【三相咒弹】：命中时随机给目标上 1 层中毒 / 灼烧 / 寒冷
        direction = target.pos - attacker.pos
        if direction.length_squared() <= 1e-6:
            direction = random_unit_vector()
        direction = direction.normalize()

        def _triad_on_hit(projectile, hit_target, dealt, hit_game_state):
            if dealt > 0:
                attacker.triad_apply_random(hit_target, hit_game_state)
                # 163 充能：普攻命中敌人 +10 点 MP
                attacker.gain_mp(10.0, "triad_basic_hit")

        spawn_design_projectile(
            attacker,
            game_state,
            direction,
            attacker.get_current_basic_damage(),
            attacker.get_design_damage_type("basic"),
            (TRIAD_BURN_COLOR if random.random() < 0.5 else TRIAD_COLD_COLOR),
            speed=760.0,
            max_range=attacker.get_current_attack_range(),
            on_hit=_triad_on_hit,
        )
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    if role_num == 162:
        # 162 协同射手【双管连射】：弹匣 20 发，打空换弹 2 秒；开火会触发同队其他协同射手
        if attacker.design_cover_reload > 0:
            attacker.attack_cooldown = max(0.05, attacker.design_cover_reload)
            return
        if attacker.design_cover_mag <= 0:
            attacker.cover_begin_reload()
            attacker.attack_cooldown = attacker.design_cover_reload
            return
        direction = target.pos - attacker.pos
        if direction.length_squared() <= 1e-6:
            direction = random_unit_vector()
        direction = direction.normalize()
        attacker.design_cover_mag -= 1
        notify_bullet_used(attacker, target, game_state)
        spawn_design_projectile(
            attacker,
            game_state,
            direction,
            attacker.get_current_basic_damage(),
            "design_physical_cover_shot",
            COVER_COLOR,
            speed=820.0,
            max_range=attacker.get_current_attack_range(),
            on_hit=lambda proj, tgt, dealt, hgs: attacker.gain_mp(
                COVER_CHARGE_PER_ATTACK, "cover_basic"
            ),
        )
        if attacker.design_cover_mag <= 0:
            attacker.cover_begin_reload()
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    if role_num == 159:
        # 159 针刺游骑【针刺弹】：单发 1 伤害，弹匣 100 发，打空换弹 3 秒
        if attacker.design_needle_reload > 0:
            attacker.attack_cooldown = max(0.05, attacker.design_needle_reload)
            return
        if attacker.design_needle_mag <= 0:
            attacker.needle_begin_reload()
            attacker.attack_cooldown = attacker.design_needle_reload
            return
        direction = target.pos - attacker.pos
        if direction.length_squared() <= 1e-6:
            direction = random_unit_vector()
        direction = direction.normalize()
        attacker.design_needle_mag -= 1
        attacker.needle_register_bullet()
        notify_bullet_used(attacker, target, game_state)

        def _needle_on_hit(projectile, hit_target, dealt, hit_game_state):
            if dealt > 0:
                attacker.needle_register_hit(hit_target, hit_game_state)

        spawn_design_projectile(
            attacker,
            game_state,
            direction,
            NEEDLE_BULLET_DAMAGE,
            "design_physical_needle",
            NEEDLE_COLOR,
            speed=NEEDLE_BULLET_SPEED,
            max_range=attacker.get_current_attack_range(),
            on_hit=_needle_on_hit,
            visual_radius=NEEDLE_BULLET_VISUAL_RADIUS,
        )
        if attacker.design_needle_mag <= 0:
            attacker.needle_begin_reload()
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    if role_num == 158:
        # 158 破片枪手【霰弹】：消耗 1 发子弹射出 12 枚扇形弹丸；空匣 / 装填中无法射击
        if attacker.design_scatter_reload > 0:
            attacker.attack_cooldown = max(0.1, attacker.design_scatter_reload)
            return
        if attacker.design_scatter_shells <= 0:
            attacker.scatter_begin_reload()
            attacker.attack_cooldown = attacker.design_scatter_reload
            return
        direction = target.pos - attacker.pos
        if direction.length_squared() <= 1e-6:
            direction = random_unit_vector()
        direction = direction.normalize()
        attacker.design_scatter_shells -= 1
        notify_bullet_used(attacker, target, game_state)
        pellet_damage = float(
            math.floor(float(attacker.base_attack_damage) + 1e-9)
        )
        attacker.scatter_fire_volley(direction, pellet_damage, game_state, attacker.design_scatter_hits)
        attacker.gain_mp(SCATTER_CHARGE_PER_ATTACK, "scatter_shot")
        if attacker.design_scatter_shells <= 0:
            attacker.scatter_begin_reload()
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    if role_num == 155:
        # 155 霜棺巫师【冰棱】：法术远程弹道，命中叠 1 层寒霜
        direction = target.pos - attacker.pos
        if direction.length_squared() <= 1e-6:
            direction = random_unit_vector()
        direction = direction.normalize()

        def _frost_lance_on_hit(projectile, hit_target, dealt, hit_game_state):
            if dealt > 0 and isinstance(hit_target, Character):
                attacker.apply_frost_chill(hit_target, 1, hit_game_state)

        spawn_design_projectile(
            attacker,
            game_state,
            direction,
            attacker.get_current_basic_damage(),
            attacker.get_design_damage_type("basic"),
            FROST_COLOR,
            on_hit=_frost_lance_on_hit,
        )
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    if role_num == 153:
        # 153 圣拳战医【圣拳】：常态 100%，圣战姿态下 240% + 身后 40x40 矩形溅射 80%
        direction = target.pos - attacker.pos
        if direction.length_squared() <= 1e-6:
            direction = random_unit_vector()
        direction = direction.normalize()
        game_state["melee_effects"].append(
            MeleeSwingEffect(
                attacker.pos + direction * (attacker.radius + 2),
                attacker.pos + direction * (attacker.get_current_attack_range() + 8),
                MEDIC_COLOR,
            )
        )
        stance = attacker.design_medic_stance
        base_damage = attacker.get_current_basic_damage()
        main_damage = float(
            math.floor(
                base_damage
                * (MEDIC_STANCE_DAMAGE_MULT if stance else 1.0)
                + 1e-9
            )
        )
        dealt = target.take_damage(
            main_damage * attacker.get_target_attack_bonus(target),
            source=attacker,
            damage_type="design_physical_holy_fist",
            game_state=game_state,
        )
        if stance:
            # 溅射：目标身后40距离、宽40的矩形（不会命中主目标；不触发包扎/战伤/充能）
            splash_origin = pygame.Vector2(target.pos)
            axis_u = direction
            axis_v = pygame.Vector2(-axis_u.y, axis_u.x)
            splash_damage = float(
                math.floor(
                    base_damage * MEDIC_STANCE_SPLASH_MULT + 1e-9
                )
            )
            for unit in get_targetables(game_state):
                if not unit.alive or unit.owner_id == attacker.owner_id or unit is target:
                    continue
                relative = unit.pos - splash_origin
                along = relative.dot(axis_u)
                across = abs(relative.dot(axis_v))
                body = getattr(unit, "radius", 0.0)
                if along < -body or along > MEDIC_STANCE_SPLASH_LENGTH + body:
                    continue
                if across > MEDIC_STANCE_SPLASH_HALF_WIDTH + body:
                    continue
                unit.take_damage(
                    splash_damage,
                    source=attacker,
                    damage_type="design_physical_holy_splash",
                    game_state=game_state,
                )
                spawn_attack_impact(game_state, unit.pos, MEDIC_COLOR_DEEP, radius=10, thickness=2, burst_count=6)
        # 普攻结算顺序：主目标伤害→溅射→英雄战地包扎→姿态命中+16战伤→+10MP
        if dealt > 0:
            apply_design_hit_effects(attacker, target, game_state, True)
            if isinstance(target, Character) and target.owner_id != attacker.owner_id:
                attacker.medic_on_hit(dealt, target, game_state)
            if stance:
                attacker.add_medic_warwound(MEDIC_STANCE_HIT_WARWOUND)
            attacker.gain_mp(MEDIC_CHARGE_PER_ATTACK, "medic_hit")
            spawn_attack_impact(game_state, target.pos, MEDIC_COLOR, radius=12, thickness=2, burst_count=8)
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    if role_num == 151:
        # 151 星痕突骑【星冲】：向目标突进并穿过路径上所有敌人，停在目标身后
        direction = target.pos - attacker.pos
        if direction.length_squared() <= 1e-6:
            direction = random_unit_vector()
        direction = direction.normalize()
        start_pos = pygame.Vector2(attacker.pos)
        dash = min(STAR_DASH_DISTANCE, (target.pos - attacker.pos).length() + STAR_DASH_STOP_GAP)
        end_pos = pygame.Vector2(start_pos) + direction * max(dash, 30.0)
        attacker.pos = pygame.Vector2(end_pos)
        attacker.pos.x = clamp(attacker.pos.x, ARENA_RECT.left + attacker.radius, ARENA_RECT.right - attacker.radius)
        attacker.pos.y = clamp(attacker.pos.y, ARENA_RECT.top + attacker.radius, ARENA_RECT.bottom - attacker.radius)
        end_pos = pygame.Vector2(attacker.pos)
        attacker.update_rect()
        game_state["beam_events"].append(BeamEvent(start_pos, end_pos, STAR_PIERCER_COLOR))
        game_state["melee_effects"].append(
            MeleeSwingEffect(start_pos, end_pos, STAR_PIERCER_COLOR)
        )
        base_damage = attacker.get_current_basic_damage() * attacker.star_momentum_multiplier()
        pierced = 0
        for unit in get_targetables(game_state):
            if not unit.alive or unit.owner_id == attacker.owner_id:
                continue
            if distance_point_to_segment(unit.pos, start_pos, end_pos) > getattr(unit, "radius", 0.0) + 14.0:
                continue
            dealt = unit.take_damage(
                base_damage * attacker.get_target_attack_bonus(unit),
                source=attacker,
                damage_type="design_physical_star_dash",
                game_state=game_state,
            )
            if dealt <= 0:
                continue
            if isinstance(unit, Character):
                apply_design_hit_effects(attacker, unit, game_state, True)
                attacker.apply_star_piercer_mark(unit, game_state)
                attacker.gain_mp_scaled(STAR_PIERCE_HIT_MP, "star_dash_hit")
            pierced += 1
            spawn_attack_impact(game_state, unit.pos, STAR_PIERCER_COLOR, radius=12, thickness=2, burst_count=8)
        if pierced:
            attacker.add_star_momentum(pierced, game_state)
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    if role_num == 97:
        direction = target.pos - attacker.pos
        if direction.length_squared() == 0:
            direction = random_unit_vector()
        direction = direction.normalize()
        swing_start = attacker.pos + direction * (attacker.radius + 2)
        swing_end = attacker.pos + direction * (attacker.get_current_attack_range() + 10)
        game_state["melee_effects"].append(MeleeSwingEffect(swing_start, swing_end))
        packet_damage = damage * 0.5
        dealt_physical = target.take_damage(
            packet_damage,
            source=attacker,
            damage_type="design_physical_equilibrium",
            game_state=game_state,
        )
        dealt_spell = target.take_damage(
            packet_damage,
            source=attacker,
            damage_type="design_spell_equilibrium",
            game_state=game_state,
        )
        if dealt_physical > 0 or dealt_spell > 0:
            apply_design_hit_effects(attacker, target, game_state, True)
        attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
        attacker.on_attack_committed()
        return
    if attacker.get_current_basic_attack_type() == "melee":
        direction = target.pos - attacker.pos
        if direction.length_squared() == 0:
            direction = random_unit_vector()
        direction = direction.normalize()
        game_state["melee_effects"].append(MeleeSwingEffect(attacker.pos + direction * (attacker.radius + 2), attacker.pos + direction * (attacker.get_current_attack_range() + 10)))
        # 重击型近战：挥刀向前方飞出半月剑气（穿透 2 人，低伤害溅射）
        if role_num in MELEE_SPARK_HEAVY_ROLES:
            spawn_blade_wave(attacker, game_state, direction)
        # 勇者满级(10级)：普攻双连击
        hero_twice = role_num == 98 and getattr(attacker, "design_hero_level10", False)
        # 133 赤刃血姬【狂血二连】：狂血期间普攻变二连击
        crimson_twice = role_num == 133 and getattr(attacker, "design_crimson_frenzy_timer", 0.0) > 0
        hit_steps = range(2) if (hero_twice or crimson_twice) else range(repeats)
        if crimson_twice:
            game_state["melee_effects"].append(
                MeleeSwingEffect(
                    attacker.pos + direction.rotate(18.0) * (attacker.radius + 2),
                    attacker.pos + direction.rotate(18.0) * (attacker.get_current_attack_range() + 12),
                    CRIMSON_COLOR,
                )
            )
        if role_num == 145:
            # 145 断界剑豪：断界斩为双弧冷色刀光
            game_state["melee_effects"].append(
                MeleeSwingEffect(
                    attacker.pos + direction.rotate(-16.0) * (attacker.radius + 2),
                    attacker.pos + direction.rotate(-16.0) * (attacker.get_current_attack_range() + 12),
                    RIFTBLADE_HILITE_COLOR,
                )
            )
        if role_num == 146:
            # 146 誓盾守卫：誓盾重砸为琥珀金厚弧
            game_state["melee_effects"].append(
                MeleeSwingEffect(
                    attacker.pos + direction.rotate(14.0) * (attacker.radius + 4),
                    attacker.pos + direction.rotate(14.0) * (attacker.get_current_attack_range() + 16),
                    OATH_HILITE_COLOR,
                )
            )
        for _ in hit_steps:
            if (
                role_num == 63
                and target.hp > 0
                and target.hp < target.max_hp * EXECUTIONER_EXECUTE_HP_THRESHOLD
            ):
                # 63 行刑官【斩杀】：对生命低于 15% 的敌人普攻直接一击必杀
                target.take_damage(
                    target.hp + max(0.0, target.true_shield) + 1.0,
                    source=attacker,
                    damage_type="true_design_execute",
                    game_state=game_state,
                    ignore_shields=True,
                )
                if not target.alive or target.hp <= 0:
                    attacker.design_execute_buff_timer = EXECUTIONER_EXECUTE_BUFF_DURATION
                    spawn_damage_text(
                        game_state, attacker, 0.0, text="斩杀", color=EXECUTIONER_COLOR,
                    )
                dealt = 0.0
            else:
                dealt = target.take_damage(damage, source=attacker, damage_type=attacker.get_design_damage_type("basic_melee"), game_state=game_state)
            if dealt > 0:
                apply_design_hit_effects(attacker, target, game_state, True)
                if role_num == 160:
                    attacker.gain_mp(LEY_CHARGE_PER_ATTACK, "ley_basic_hit")
                if role_num == 82:
                    # 82 猎血者：普攻 25% 概率施加 1 层流血；命中当前血量最低敌人追加 20% 攻击力真伤
                    if isinstance(target, Character):
                        if random.random() < BLOODHUNTER_BLEED_CHANCE:
                            target.apply_bleed(1)
                        attacker.bloodhunter_apply_scent_true_damage(target, game_state)
                # 49 狂热者【血肉】：普攻命中带标记目标时消耗 1 层，
                # 追加法术伤害并回复自身生命
                if role_num == 49:
                    attacker.trigger_flesh_mark_on_hit(target, game_state)
                # 145 断界剑豪【刃痕】：普攻命中叠 1 层（最多 5 层）
                if role_num == 145:
                    attacker.apply_rift_mark(target, game_state)
                # 101 白虎【嗜血裂伤】：普攻命中叠裂伤；命中带裂伤目标回复该次伤害 25%
                if role_num == 101 and isinstance(target, Character):
                    target.apply_tiger_wound(1)
                    if getattr(target, "design_tiger_wound", 0) > 0:
                        heal_amount = dealt * TIGER_LACERATION_LIFESTEAL
                        attacker.heal(heal_amount)
                        spawn_damage_text(game_state, attacker, 0.0, text="+%d" % round(heal_amount), color=TIGER_WOUND_COLOR)
                # 121 雷刃【雷之呼吸】：普攻命中 25% 概率叠 1 层雷印（满 4 层进入强化）
                if role_num == 121 and isinstance(target, Character):
                    if random.random() < THUNDER_BASIC_MARK_CHANCE:
                        attacker.thunder_add_mark(target, game_state)
                # 143 不死葬仪者：第 3 次复活普攻吸血 15%、第 4 次复活普攻附带 30% 真伤
                if role_num == 143:
                    true_dealt = 0.0
                    if getattr(attacker, "design_rites_true_bonus", 0.0) > 0:
                        true_damage = float(
                            math.floor(
                                float(attacker.base_attack_damage)
                                * attacker.design_rites_true_bonus
                                + 1e-9
                            )
                        )
                        true_dealt = target.take_damage(
                            true_damage,
                            source=attacker,
                            damage_type="true_rites_true",
                            game_state=game_state,
                        )
                    if getattr(attacker, "design_rites_lifesteal", 0.0) > 0:
                        lifesteal_base = float(dealt) + float(true_dealt or 0.0)
                        attacker.heal(
                            float(
                                math.floor(
                                    lifesteal_base
                                    * attacker.design_rites_lifesteal
                                    + 1e-9
                                )
                            )
                        )
                # 勇者满级：每次命中额外造成 50% 普攻伤害的真实伤害
                if hero_twice:
                    target.take_damage(damage * HERO_LEVEL10_TRUE_DAMAGE_RATIO, source=attacker, damage_type="true_hero_level10", game_state=game_state)
                if role_num == 119 and attacker.design_blood_feast_timer > 0:
                    target.design_blood_curse = min(BLOODSUCKER_CURSE_MAX, getattr(target, "design_blood_curse", 0) + 1)
                    target.design_blood_curse_timer = BLOODSUCKER_CURSE_DURATION
                    lost_hp = max(0.0, target.max_hp - target.hp)
                    target.take_damage(lost_hp * BLOODSUCKER_FEAST_TRUE_RATIO, source=attacker, damage_type="true_design_blood_feast", game_state=game_state)
        stun_duration = attacker.get_current_melee_stun_duration()
        if stun_duration > 0:
            call_target_method(target, "apply_stun", stun_duration)
    else:
        direction = target.pos - attacker.pos
        if role_num == 93:
            if getattr(attacker, "twin_mirror_form", "black") == "white":
                spawn_design_projectile(
                    attacker,
                    game_state,
                    direction,
                    damage,
                    "design_physical_twin_white",
                    TWIN_MIRROR_WHITE_COLOR,
                    speed=max(attacker.config.get("projectile_speed", 310.0), 380.0),
                    max_range=attacker.get_current_attack_range(),
                )
            else:
                black_max_hp = (
                    attacker.get_twin_mirror_form_max_hp("black")
                    if hasattr(attacker, "get_twin_mirror_form_max_hp")
                    else attacker.max_hp
                )
                black_hit_damage = (
                    black_max_hp * TWIN_MIRROR_BLACK_HIT_RATIO
                    * attacker.get_target_attack_bonus(target)
                )

                def twin_black_extra_hits(projectile, hit_target, dealt, hit_state, _damage=black_hit_damage):
                    if dealt <= 0 or hit_target is None:
                        return
                    for _ in range(TWIN_MIRROR_BLACK_HITS - 1):
                        if not getattr(hit_target, "alive", False):
                            break
                        hit_target.take_damage(
                            _damage,
                            source=attacker,
                            damage_type="design_spell_twin_black",
                            game_state=hit_state,
                        )

                spawn_design_projectile(
                    attacker,
                    game_state,
                    direction,
                    black_hit_damage,
                    "design_spell_twin_black",
                    TWIN_MIRROR_BLACK_COLOR,
                    speed=max(attacker.config.get("projectile_speed", 310.0) * 1.35, 420.0),
                    max_range=attacker.get_current_attack_range(),
                    on_hit=twin_black_extra_hits,
                )
            attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
            attacker.on_attack_committed()
            return
        if role_num == 48:
            for _ in range(attacker.config.get("shotgun_pellets", 12)):
                shot_dir = (direction.normalize() if direction.length_squared() > 0 else random_unit_vector()).rotate(random.uniform(-20.0, 20.0))
                spawn_design_projectile(attacker, game_state, shot_dir, attacker.config.get("shotgun_damage", 3.0), "design_physical_shotgun", max_range=attacker.config.get("shotgun_range", 180.0))
        elif role_num == 56:
            game_state["beam_events"].append(BeamEvent(attacker.pos, target.pos, (255, 222, 120)))
            dealt = target.take_damage(damage, source=attacker, damage_type="design_spell_oracle_beam", game_state=game_state)
            if dealt > 0:
                apply_design_hit_effects(attacker, target, game_state, False)
        elif role_num == 75:
            beam_dir = direction.normalize() if direction.length_squared() > 0 else pygame.Vector2(1, 0)
            beam_end = attacker.pos + beam_dir * 1200.0
            game_state["beam_events"].append(BeamEvent(attacker.pos, beam_end, attacker.color))
            for victim in get_targetables(game_state):
                if victim.alive and victim.owner_id != attacker.owner_id and distance_point_to_segment(victim.pos, attacker.pos, beam_end) <= victim.radius + 8:
                    dealt = victim.take_damage(damage, source=attacker, damage_type="design_spell_astral_beam", game_state=game_state)
                    if dealt > 0:
                        apply_design_hit_effects(attacker, victim, game_state, False)
        elif role_num == 55:
            blast_radius = attacker.config.get("attack_aoe_radius", GRENADIER_BLAST_RADIUS)
            blast_damage = attacker.get_current_basic_damage() * GRENADIER_BASIC_ATTACK_RATIO
            attacker.design_grenadier_ammo = max(0, int(attacker.design_grenadier_ammo) - 1)
            notify_bullet_used(attacker, target, game_state)
            if attacker.design_grenadier_ammo <= 0:
                attacker.design_grenadier_ammo = 0
                attacker.design_grenadier_reload_timer = GRENADIER_RELOAD_TIME
            spawn_design_projectile(
                attacker,
                game_state,
                direction,
                blast_damage,
                attacker.get_design_damage_type("mortar_blast"),
                speed=max(attacker.config.get("projectile_speed", 310.0), 360.0),
                max_range=attacker.get_current_attack_range(),
                explosion_radius=blast_radius,
                explosion_damage=blast_damage,
                explosion_damage_type="design_physical_mortar_blast",
                explosion_mp_per_hit=2.0,
            )
        elif role_num == 78:  # 炼狱使者：远程法术火弹
            spawn_design_projectile(
                attacker,
                game_state,
                direction,
                damage,
                "design_spell_hellfire_orb",
                color=(232, 74, 58),
                speed=max(attacker.config.get("projectile_speed", 310.0), 360.0),
                max_range=attacker.get_current_attack_range(),
                on_hit=lambda proj, tgt, dealt, hgs: apply_design_hit_effects(attacker, tgt, hgs, False),
            )
        elif role_num == 144:  # 144 苍穹术士：普攻命中挂【星标】
            def starfall_basic_on_hit(proj, tgt, dealt, hgs):
                attacker.apply_starfall_mark(tgt, hgs)
                if attacker.alive:
                    attacker.gain_mp(STARFALL_CHARGE_PER_ATTACK, "attack")

            spawn_design_projectile(
                attacker,
                game_state,
                direction,
                damage,
                attacker.get_design_damage_type("basic"),
                STARFALL_COLOR,
                max_range=attacker.get_current_attack_range(),
                on_hit=starfall_basic_on_hit,
            )
        elif role_num == 141:  # 141 蓝律巫祝：普攻命中挂【蓝律】
            spawn_design_projectile(
                attacker,
                game_state,
                direction,
                damage,
                attacker.get_design_damage_type("basic"),
                JURIST_COLOR,
                max_range=attacker.get_current_attack_range(),
                on_hit=lambda proj, tgt, dealt, hgs: attacker.apply_jurist_stack(tgt, hgs),
            )
        elif role_num == 110:  # 噬魂蝶母：常态蚀鳞粉 / 幻蝶形态双发幻蝶
            form_active = getattr(attacker, "design_soul_moth_form", False)
            if form_active:
                for shot_index in range(2):
                    shot_dir = direction.rotate(-14.0 if shot_index == 0 else 14.0)

                    def moth_form_hit(proj, tgt, dealt, hgs):
                        if dealt <= 0 or not isinstance(tgt, Character):
                            return
                        apply_design_hit_effects(attacker, tgt, hgs, False)
                        tgt.take_damage(
                            tgt.max_hp * SOUL_MOTH_TRUE_RATIO,
                            source=attacker,
                            damage_type="true_soul_moth_powder",
                            game_state=hgs,
                        )
                        if random.random() < SOUL_MOTH_POISON_CHANCE_FORM:
                            call_target_method(tgt, "add_poison_progress", 1.0)
                        attacker.heal(dealt * SOUL_MOTH_LIFESTEAL_RATIO)

                    spawn_design_projectile(
                        attacker,
                        game_state,
                        shot_dir,
                        SOUL_MOTH_FORM_ATTACK_DAMAGE,
                        "design_spell_soul_moth_form",
                        color=SOUL_MOTH_FORM_COLOR,
                        speed=max(attacker.config.get("projectile_speed", 310.0), 340.0),
                        max_range=attacker.get_current_attack_range(),
                        visual_shape="crescent",
                        on_hit=moth_form_hit,
                    )
            else:
                def moth_normal_hit(proj, tgt, dealt, hgs):
                    if dealt <= 0 or not isinstance(tgt, Character):
                        return
                    apply_design_hit_effects(attacker, tgt, hgs, False)
                    if random.random() < SOUL_MOTH_POISON_CHANCE_NORMAL:
                        call_target_method(tgt, "add_poison_progress", 1.0)

                spawn_design_projectile(
                    attacker,
                    game_state,
                    direction,
                    damage,
                    "design_spell_soul_moth_powder",
                    color=SOUL_MOTH_COLOR,
                    speed=max(attacker.config.get("projectile_speed", 310.0), 340.0),
                    max_range=attacker.get_current_attack_range(),
                    visual_shape="crescent",
                    on_hit=moth_normal_hit,
                )
        else:
            ranger_crit = False
            if role_num == 59:
                ranger_crit = random.random() < attacker.ranger_crit_chance()
                if ranger_crit:
                    damage *= RANGER_CRIT_MULTIPLIER

            def ranger_basic_on_hit(proj, tgt, dealt, hgs, _crit=ranger_crit):
                if dealt <= 0 or role_num != 59:
                    return
                if getattr(tgt, "owner_id", None) == attacker.owner_id:
                    return
                attacker.ranger_on_basic_hit(_crit, hgs)

            if role_num == 79:
                # 79 狂徒【亡命之徒】：普攻 20% 概率连发 3 次
                total_shots = (
                    OUTLAW_TRIPLE_SHOT_COUNT
                    if random.random() < OUTLAW_TRIPLE_SHOT_CHANCE
                    else 1
                )
            else:
                total_shots = repeats
            for shot_index in range(total_shots):
                shot_dir = direction.normalize() if direction.length_squared() > 0 else random_unit_vector()
                if total_shots > 1:
                    shot_dir = shot_dir.rotate((shot_index - (total_shots - 1) / 2) * 6.0)
                spawn_design_projectile(
                    attacker,
                    game_state,
                    shot_dir,
                    damage,
                    attacker.get_design_damage_type("basic"),
                    max_range=1200.0 if role_num == 53 and attacker.design_sentinel_lock else attacker.get_current_attack_range(),
                    pierce=role_num == 59,
                    on_hit=(
                        ranger_basic_on_hit if role_num == 59
                        else (lambda proj, tgt, dealt, hgs: apply_design_hit_effects(attacker, tgt, hgs, False))
                        if role_num in {103, 104, 106, 108}
                        else (lambda proj, tgt, dealt, hgs: attacker.arc_gain_mp(ARC_CHARGE_PER_ATTACK, "arc_basic"))
                        if role_num == 150
                        else (lambda proj, tgt, dealt, hgs: attacker.gain_mp(AMMO_CHARGE_PER_ATTACK, "ammo_basic"))
                        if role_num == 157
                        else (lambda proj, tgt, dealt, hgs: attacker.gain_mp(PUPPET_CHARGE_PER_ATTACK, "puppet_basic"))
                        if role_num == 161
                        else None
                    ),
                )
        attacker.design_sentinel_lock = False
    if role_num == 138:
        # 138 千刃游侠【千刃回响】：每完成 2 次普攻，永久 +1 发追加弹丸（无上限叠加）
        completed = attacker.design_volley_attacks
        attacker.design_volley_attacks = completed + 1
        attacker.design_volley_idle = 0.0
        stacks = completed // VOLLEY_EXTRA_EVERY
        display_stacks = attacker.design_volley_attacks // VOLLEY_EXTRA_EVERY
        if display_stacks > attacker.design_volley_stacks:
            attacker.design_volley_stacks = display_stacks
            attacker.design_volley_flash = VOLLEY_FLASH_DURATION
        if stacks > 0:
            extra_dir = direction.normalize() if direction.length_squared() > 0 else random_unit_vector()
            for _ in range(stacks):
                spawn_design_projectile(
                    attacker,
                    game_state,
                    extra_dir,
                    damage * VOLLEY_EXTRA_RATIO,
                    attacker.get_design_damage_type("basic"),
                    VOLLEY_HILITE_COLOR,
                    max_range=attacker.get_current_attack_range(),
                )
    attacker.attack_cooldown = attacker.get_basic_attack_cooldown()
    attacker.on_attack_committed()


def cast_design_skill(caster, game_state, token=None):
    if getattr(caster, "design_rampart_held", False):
        return False
    if getattr(caster, "design_powder_dying", False):
        return False
    if getattr(caster, "twin_mirror_chant_timer", 0.0) > 0:
        return False
    if getattr(caster, "design_banished", False):
        return False
    token = token or caster.design_meta.get("skill_token")
    role_num = caster.design_meta.get("role_num")
    caster._design_cached_characters = game_state["characters"]
    enemies = [target for target in get_targetables(game_state) if target.alive and target.owner_id != caster.owner_id]
    if token != "mimic":
        game_state["last_design_skill_token"] = token
    if token == "trap":
        add_design_effect(game_state, DesignEffect("trap", caster, random_spawn_point(ARENA_RECT, 20.0), radius=18.0, lifetime=12.0, damage=40.0, disarm_duration=3.0, hidden=True))
    elif token == "hero_triple":
        if float(getattr(caster, "mp", 0.0)) + 1e-6 < HERO_ACTIVE_MP_COST:
            return False
        choice = random.choice(("hero_slash", "hero_guard", "hero_dash"))
        if choice == "hero_slash":
            direction = (
                pygame.Vector2(caster.recent_move_dir)
                if caster.recent_move_dir.length_squared() > 0
                else pygame.Vector2()
            )
            if direction.length_squared() == 0:
                slash_target = select_nearest_enemy(caster, game_state["characters"])
                if slash_target is not None:
                    direction = slash_target.pos - caster.pos
            if direction.length_squared() == 0:
                direction = random_unit_vector()
            direction = direction.normalize()
            end_pos = caster.pos + direction * HERO_SLASH_RANGE
            game_state["beam_events"].append(BeamEvent(caster.pos, end_pos, caster.color))
            slash_damage = (
                caster.get_current_basic_damage() * HERO_SLASH_ATTACK_RATIO
            )
            for enemy in collect_targets_in_cone(
                caster.pos,
                direction,
                HERO_SLASH_RANGE,
                HERO_SLASH_HALF_ANGLE,
                caster.owner_id,
                game_state,
            ):
                enemy.take_damage(
                    slash_damage,
                    source=caster,
                    damage_type="design_physical_hero_slash",
                    game_state=game_state,
                )
        elif choice == "hero_guard":
            guard_shield = caster.max_hp * HERO_GUARD_SHIELD_RATIO
            caster.add_true_shield(guard_shield)
            caster.design_hero_guard_shield = (
                getattr(caster, "design_hero_guard_shield", 0.0) + guard_shield
            )
            caster.design_hero_guard_timer = max(
                getattr(caster, "design_hero_guard_timer", 0.0),
                HERO_GUARD_DURATION,
            )
            caster.design_damage_reduction = max(
                caster.design_damage_reduction, HERO_GUARD_DAMAGE_REDUCTION
            )
            caster.design_fortress_timer = max(
                caster.design_fortress_timer, HERO_GUARD_DURATION
            )
        else:
            target = select_nearest_enemy(caster, game_state["characters"])
            if target is not None:
                direction = target.pos - caster.pos
                if direction.length_squared() == 0:
                    direction = random_unit_vector()
                direction = direction.normalize()
                landing = caster.pos + direction * HERO_DASH_DISTANCE
                landing.x = clamp(landing.x, ARENA_RECT.left + caster.radius, ARENA_RECT.right - caster.radius)
                landing.y = clamp(landing.y, ARENA_RECT.top + caster.radius, ARENA_RECT.bottom - caster.radius)
                game_state["beam_events"].append(BeamEvent(caster.pos, landing, caster.color))
                dash_damage = (
                    caster.get_current_basic_damage() * HERO_DASH_ATTACK_RATIO
                )
                for enemy in enemies:
                    if distance_point_to_segment(enemy.pos, caster.pos, landing) <= enemy.radius + 14:
                        enemy.take_damage(dash_damage, source=caster, damage_type="design_physical_hero_dash", game_state=game_state)
                        if isinstance(enemy, Character):
                            enemy.apply_slow(HERO_DASH_SLOW, HERO_DASH_SLOW_DURATION)
                caster.pos = landing
                caster.update_rect()
    elif token == "sunfire_kagura":
        caster.clear_control_states()
        caster.sunfire_fire_timer = SUNFIRE_FIRE_DURATION
    elif token == "crimson_frenzy":
        # 133 赤刃血姬【狂血二连】：10 秒内普攻变二连击、攻击力+80%、75% 物理闪避
        if caster.mp + 1e-6 < HYMN_CHARGE_MAX:
            return False
        caster.design_crimson_frenzy_timer = CRIMSON_FRENZY_DURATION
        caster.design_crimson_frenzy_pulse = 0.0
        game_state["beam_events"].append(BeamEvent(caster.pos, caster.pos + pygame.Vector2(0, -1) * 46.0, CRIMSON_COLOR))
        spawn_attack_impact(game_state, caster.pos, CRIMSON_COLOR, radius=26, thickness=3, burst_count=18)
        game_state["shake_timer"] = max(game_state.get("shake_timer", 0.0), 0.10)
        game_state["shake_magnitude"] = max(game_state.get("shake_magnitude", 0.0), 3.0)
    elif token == "starfall":
        # 144 苍穹术士【星陨天穹】：5秒50颗流星（0.1秒/颗），结束时全场苍穹炸裂
        # 持续期间重复释放只刷新时长与流星计数，不叠加。
        if caster.mp + 1e-6 < STARFALL_CHARGE_MAX:
            return False
        caster.mp = 0.0
        game_state["global_starfall_timer"] = STARFALL_DURATION
        game_state["global_starfall_owner"] = caster.owner_id
        game_state["global_starfall_tick"] = 0.0
        game_state["global_starfall_spawned"] = 0
        spawn_attack_impact(game_state, caster.pos, STARFALL_HILITE_COLOR, radius=26, thickness=3, burst_count=16)
    elif token == "tenfold_rift":
        # 145 断界剑豪【十方断界】：1.2 秒内瞬斩全场最多 8 名敌人（优先刃痕层数最多者），
        # 每刀留下一条刀痕，结束时所有刀痕同时炸裂；无敌人则不消耗充能
        if caster.mp + 1e-6 < RIFTBLADE_CHARGE_MAX:
            return False
        if not caster.begin_riftblade(game_state, enemies):
            return False
        caster.mp = 0.0
        return True
    elif token == "twin_pose":
        # 148 双相刺影【双相轮舞】：突进三连击 + 切换形态 + 双相共振 6 秒
        if caster.mp + 1e-6 < TWINSHADE_CHARGE_MAX:
            return False
        if not caster.begin_twin_pose(game_state):
            return False
        caster.mp = 0.0
        return True
    elif token == "hymn_domain":
        # 147 圣咏医师【圣咏领域】：全体同队友方 8 秒回血 + 30% 受伤延迟清算 + 伤害 +12%
        if caster.mp + 1e-6 < caster.max_mp:
            return False
        if not caster.begin_hymn_domain(game_state):
            return False
        caster.mp = 0.0
        return True
    elif token == "oath_ward":
        # 146 誓盾守卫【誓盾共鸣】：链接最近 2 名同队队友，其受到伤害的 60% 转移给自己；无队友则自保
        if caster.mp + 1e-6 < OATH_CHARGE_MAX:
            return False
        if not caster.begin_oath_ward(game_state):
            return False
        caster.mp = 0.0
        return True
    elif token == "rites_burst":
        # 143 不死葬仪者【葬仪震荡】：90范围120%基础攻击真伤；每命中1名敌人叠护盾/生命增幅
        if caster.mp + 1e-6 < RESURGENT_CHARGE_MAX:
            return False
        caster.mp = 0.0
        burst_hits = 0
        burst_damage = float(
            math.floor(
                float(caster.base_attack_damage)
                * RESURGENT_BURST_DAMAGE_RATIO
                + 1e-9
            )
        )
        for unit in list(get_targetables(game_state)):
            if not unit.alive or unit.owner_id == caster.owner_id:
                continue
            if (unit.pos - caster.pos).length() > RESURGENT_BURST_RADIUS + getattr(unit, "radius", 0.0):
                continue
            unit.take_damage(burst_damage, source=caster, damage_type="true_rites_burst", game_state=game_state)
            burst_hits += 1
        if burst_hits > 0:
            base_attack = float(caster.base_attack_damage)
            own_shield = float(
                math.floor(
                    base_attack * RESURGENT_SELF_SHIELD_RATIO + 1e-9
                )
            ) * burst_hits
            caster.add_rites_shield(own_shield, RESURGENT_SHIELD_DURATION)
            caster.design_rites_life_stacks = min(
                RESURGENT_LIFE_STACK_MAX,
                int(caster.design_rites_life_stacks) + burst_hits,
            )
            caster.refresh_rites_max_hp()
            team_shield = float(
                math.floor(
                    base_attack * RESURGENT_TEAM_SHIELD_RATIO + 1e-9
                )
            ) * burst_hits
            if team_shield > 0:
                for ally in list(get_targetables(game_state)):
                    if ally is caster or not getattr(ally, "alive", False):
                        continue
                    if getattr(ally, "owner_id", None) != caster.owner_id:
                        continue
                    if (ally.pos - caster.pos).length() > RESURGENT_BURST_RADIUS + getattr(ally, "radius", 0.0):
                        continue
                    if hasattr(ally, "add_rites_shield"):
                        ally.add_rites_shield(team_shield, RESURGENT_SHIELD_DURATION)
        spawn_attack_impact(game_state, caster.pos, RESURGENT_COLOR, radius=RESURGENT_BURST_RADIUS * 0.6 + 10, thickness=3, burst_count=16)
        if burst_hits > 0:
            spawn_attack_impact(game_state, caster.pos, (255, 214, 170), radius=RESURGENT_BURST_RADIUS * 0.35, thickness=2, burst_count=10)
    elif token == "accel_verdict":
        # 142 审判悬剑者【加速审判】：悬剑中→削减剩余阈值并3秒增伤；已触发→220%物理；未标记→挂剑+300%进度
        if caster.mp + 1e-6 < VERDICT_CHARGE_MAX:
            return False
        verdict_enemies = [
            unit
            for unit in game_state.get("characters", [])
            if getattr(unit, "alive", False)
            and getattr(unit, "owner_id", None) != caster.owner_id
        ]
        if not verdict_enemies:
            return False
        def _verdict_dist_sq(unit):
            return (unit.pos - caster.pos).length_squared() if hasattr(unit, "pos") else 0.0
        sword_targets = [
            unit for unit in verdict_enemies
            if getattr(unit, "design_damocles_timer", 0.0) > 0
        ]
        if sword_targets:
            verdict_target = max(
                sword_targets,
                key=lambda unit: (
                    float(getattr(unit, "design_damocles_accum", 0.0)),
                    -_verdict_dist_sq(unit),
                    -getattr(unit, "id", 0),
                ),
            )
        else:
            triggered_targets = [
                unit for unit in verdict_enemies
                if getattr(unit, "design_damocles_armed", False)
                or getattr(unit, "design_damocles_failed", False)
                or float(getattr(unit, "design_damocles_residual_bonus", 0.0)) > 0
            ]
            if triggered_targets:
                verdict_target = min(
                    triggered_targets,
                    key=lambda unit: (_verdict_dist_sq(unit), getattr(unit, "id", 0)),
                )
            else:
                unmarked_targets = [
                    unit for unit in verdict_enemies
                    if getattr(unit, "design_damocles_timer", 0.0) <= 0
                    and not getattr(unit, "design_damocles_armed", False)
                    and not getattr(unit, "design_damocles_failed", False)
                ] or verdict_enemies
                verdict_target = min(
                    unmarked_targets,
                    key=lambda unit: (_verdict_dist_sq(unit), getattr(unit, "id", 0)),
                )
        caster.mp = 0.0
        if isinstance(verdict_target, Character) and verdict_target.design_damocles_timer > 0:
            if not verdict_target.design_damocles_threshold_reduced:
                original_threshold = float(
                    verdict_target.design_damocles_original_threshold
                    or verdict_target.design_damocles_threshold
                )
                remaining_needed = max(
                    0.0,
                    float(verdict_target.design_damocles_threshold)
                    - float(verdict_target.design_damocles_accum),
                )
                verdict_target.design_damocles_threshold = max(
                    original_threshold * VERDICT_THRESHOLD_RATIO,
                    float(verdict_target.design_damocles_accum)
                    + remaining_needed * VERDICT_THRESHOLD_RATIO,
                )
                verdict_target.design_damocles_threshold_reduced = True
            caster.design_verdict_target_id = verdict_target.id
            caster.design_verdict_timer = VERDICT_HASTE_DURATION
            game_state["beam_events"].append(BeamEvent(caster.pos, verdict_target.pos, VERDICT_HILITE_COLOR))
            spawn_attack_impact(game_state, verdict_target.pos, VERDICT_COLOR, radius=16, thickness=3, burst_count=12)
        elif (
            isinstance(verdict_target, Character)
            and (
                verdict_target.design_damocles_armed
                or verdict_target.design_damocles_failed
                or verdict_target.design_damocles_residual_bonus > 0
            )
        ):
            verdict_damage = float(
                math.floor(
                    caster.base_attack_damage * VERDICT_ACTIVE_DAMAGE_RATIO
                )
            )
            verdict_target.take_damage(
                verdict_damage,
                source=caster,
                damage_type="design_physical_verdict_strike",
                game_state=game_state,
            )
            spawn_attack_impact(game_state, verdict_target.pos, VERDICT_COLOR, radius=14, thickness=3, burst_count=10)
        else:
            verdict_target.arm_damocles(caster, game_state)
            verdict_target.design_damocles_accum += float(
                math.floor(
                    caster.base_attack_damage
                    * VERDICT_ACTIVE_INITIAL_PROGRESS_RATIO
                )
            )
            spawn_attack_impact(game_state, verdict_target.pos, VERDICT_HILITE_COLOR, radius=16, thickness=3, burst_count=12)
    elif token == "jurist_ban":
        # 141 蓝律巫祝【断律裁决】：目标 3 秒内无法获得 MP；期间施法额外眩晕 1 秒并受 8% 最大生命伤害
        ban_target = select_nearest_enemy(caster, game_state["characters"])
        if ban_target is None:
            return False
        if isinstance(ban_target, Character):
            ban_target.design_jurist_ban_timer = JURIST_BAN_DURATION
            ban_target.design_jurist_owner_id = caster.owner_id
        game_state["beam_events"].append(BeamEvent(caster.pos, ban_target.pos, JURIST_HILITE_COLOR))
        spawn_attack_impact(game_state, ban_target.pos, JURIST_COLOR, radius=18, thickness=3, burst_count=14)
    elif token == "conduit_infuse":
        # 140 蓝脉导体【蓝脉灌注】：自身当前 MP 的 70% 平均 1:1 转给 MP 比例最低的 2 名队友
        infuse_allies = [
            unit
            for unit in game_state.get("characters", [])
            if unit.alive and unit.owner_id == caster.owner_id and unit is not caster
        ]
        if not infuse_allies or caster.mp <= 0:
            return False
        infuse_allies.sort(key=lambda unit: (unit.mp / max(1.0, unit.max_mp), (unit.pos - caster.pos).length_squared()))
        chosen = infuse_allies[:CONDUIT_INFUSE_TARGETS]
        pool = caster.mp * CONDUIT_INFUSE_RATIO
        share = pool / len(chosen)
        caster.mp = max(0.0, caster.mp - pool)
        caster.design_conduit_glow = 0.35
        for ally in chosen:
            ally.gain_mp(share, "conduit_infuse")
            game_state["beam_events"].append(BeamEvent(caster.pos, ally.pos, CONDUIT_COLOR))
            spawn_attack_impact(game_state, ally.pos, CONDUIT_HILITE_COLOR, radius=12, thickness=2, burst_count=8)
        spawn_attack_impact(game_state, caster.pos, CONDUIT_COLOR, radius=16, thickness=2, burst_count=10)
    elif token == "aether_drain":
        # 139 虚蓝咒士【法力倾泻】：满100充能+冷却完毕+MP≥1 → 消耗全部MP并清零充能，
        # 对最近敌人造成(60+消耗MP×4)法术伤害，并削减目标法抗0.15（3秒，不叠加）
        if caster.design_aether_charge + 1e-6 < AETHER_SKILL_CHARGE_MAX:
            return False
        if caster.design_aether_drain_cd > 1e-6:
            return False
        if caster.mp + 1e-6 < 1.0:
            return False
        drain_target = select_nearest_enemy(caster, game_state["characters"])
        if drain_target is None:
            return False
        consumed_mp = float(math.floor(max(0.0, caster.mp)))
        caster.mp = 0.0
        caster.design_aether_charge = 0.0
        caster.design_aether_drain_cd = AETHER_DRAIN_COOLDOWN
        gap_bonus = caster.get_aether_gap_bonus()
        drain_damage = float(
            math.floor(
                (AETHER_DRAIN_BASE + consumed_mp * AETHER_DRAIN_PER_MP)
                * (1.0 + gap_bonus)
            )
        )
        drain_target.take_damage(
            drain_damage,
            source=caster,
            damage_type="design_spell_aether_drain",
            game_state=game_state,
        )
        if isinstance(drain_target, Character) and getattr(drain_target, "alive", False):
            drain_target.apply_aether_resist_shred()
        game_state["beam_events"].append(BeamEvent(caster.pos, drain_target.pos, AETHER_COLOR))
        spawn_attack_impact(game_state, drain_target.pos, AETHER_HILITE_COLOR, radius=22, thickness=3, burst_count=16)
        spawn_attack_impact(game_state, caster.pos, AETHER_COLOR, radius=16, thickness=2, burst_count=10)
    elif token == "volley_barrage":
        # 138 千刃游侠【连射压制】：锁定最近敌人，2 秒内连射 8 发（每发 75% 普攻，散布 ±6°）
        caster.design_volley_barrage_timer = VOLLEY_BARRAGE_DURATION
        caster.design_volley_barrage_shots = VOLLEY_BARRAGE_SHOTS
        caster.design_volley_barrage_cooldown = 0.0
        spawn_attack_impact(game_state, caster.pos, VOLLEY_COLOR, radius=18, thickness=3, burst_count=10)
    elif token == "ironvow_taunt":
        # 137 铁律守望【铁律嘲讽】：范围内敌人3秒强制攻击自己；期间每次被格挡反击140%攻击力物理伤害
        caster.design_ironvow_taunt_timer = IRONVOW_TAUNT_DURATION
        caster.design_taunt_timer = max(caster.design_taunt_timer, IRONVOW_TAUNT_DURATION)
        taunted = 0
        for unit in get_targetables(game_state):
            if not unit.alive or unit.owner_id == caster.owner_id:
                continue
            if (unit.pos - caster.pos).length() > IRONVOW_TAUNT_RADIUS:
                continue
            if not isinstance(unit, Character):
                continue
            unit.design_taunt_timer = max(unit.design_taunt_timer, IRONVOW_TAUNT_DURATION)
            unit.design_taunt_owner_id = caster.owner_id
            taunted += 1
        spawn_attack_impact(game_state, caster.pos, IRONVOW_COLOR, radius=IRONVOW_TAUNT_RADIUS * 0.6, thickness=3, burst_count=14)
        if taunted > 0:
            spawn_attack_impact(game_state, caster.pos, IRONVOW_STONE_COLOR, radius=IRONVOW_TAUNT_RADIUS * 0.35, thickness=2, burst_count=8)
    elif token == "colossus_slam":
        # 136 血岩巨像【崩岩二连跳】：180MP；120范围内需有敌人；锁定落点与损失生命
        if caster.mp + 1e-6 < COLOSSUS_ULT_MP_COST:
            return False
        enemies = [
            unit
            for unit in get_targetables(game_state)
            if unit.alive and unit.owner_id != caster.owner_id
        ]
        if not enemies:
            return False
        nearest = min(
            enemies,
            key=lambda unit: (unit.pos - caster.pos).length_squared(),
        )
        if (nearest.pos - caster.pos).length() > COLOSSUS_CAST_RANGE:
            return False
        caster.start_colossus_slam(game_state)
        spawn_attack_impact(game_state, caster.pos, COLOSSUS_COLOR, radius=18, thickness=3, burst_count=10)
    elif token == "ripple_blessing":
        # 135 涟泉巫女【蓄势涟泉】：消耗120MP，全体友方治疗（基础攻击力200%+自身最大生命8%），并附3秒泉盾
        if caster.mp + 1e-6 < RIPPLE_ULT_MP_COST:
            return False
        allies = [unit for unit in game_state.get("characters", []) if unit.alive and unit.owner_id == caster.owner_id]
        ripple_amount = float(
            math.floor(
                caster.base_attack_damage * RIPPLE_SKILL_HEAL_RATIO
                + caster.max_hp * RIPPLE_ULT_HP_RATIO
            )
        )
        for ally in allies:
            healed = ally.heal(ripple_amount)
            ally.design_ripple_guard_timer = max(ally.design_ripple_guard_timer, RIPPLE_ULT_REDUCTION_DURATION)
            game_state["beam_events"].append(BeamEvent(caster.pos, ally.pos, RIPPLE_HEAL_COLOR))
            spawn_attack_impact(game_state, ally.pos, RIPPLE_HEAL_COLOR, radius=14, thickness=2, burst_count=8)
        spawn_attack_impact(game_state, caster.pos, RIPPLE_COLOR, radius=26, thickness=3, burst_count=16)
    elif token == "dawn_blessing":
        # 134 曦光祭司【曦光祝祷】：治疗血量百分比最低的 3 名友方（含自身），并给 3 秒 -10% 受伤
        if caster.mp + 1e-6 < RAINMENDER_SKILL_MP_COST:
            return False
        allies = [unit for unit in game_state.get("characters", []) if unit.alive and unit.owner_id == caster.owner_id]
        allies.sort(key=lambda unit: (unit.hp / max(1.0, unit.max_hp), (unit.pos - caster.pos).length_squared()))
        dawn_amount = RAINMENDER_SKILL_BASE + RAINMENDER_SKILL_HP_RATIO * caster.max_hp
        for ally in allies[:RAINMENDER_SKILL_TARGETS]:
            healed = ally.heal(dawn_amount)
            caster.rainmender_apply_heal(ally, healed, game_state, nominal=dawn_amount)
            ally.design_dawn_shelter_timer = max(ally.design_dawn_shelter_timer, RAINMENDER_SHELTER_DURATION)
            game_state["beam_events"].append(BeamEvent(caster.pos, ally.pos, RAINMENDER_COLOR))
            spawn_attack_impact(game_state, ally.pos, RAINMENDER_HEAL_COLOR, radius=14, thickness=2, burst_count=8)
        spawn_attack_impact(game_state, caster.pos, RAINMENDER_COLOR, radius=22, thickness=3, burst_count=14)
    elif role_num == 96 or token == "tide_flood":
        caster.spawn_sea_fish(game_state, caster.pos)
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is not None:
            direction = target.pos - caster.pos
        else:
            direction = caster.recent_move_dir if caster.recent_move_dir.length_squared() > 0 else random_unit_vector()
        if direction.length_squared() == 0:
            direction = pygame.Vector2(1, 0)
        caster.spawn_sea_waves(game_state, direction)
    elif role_num == 97 or token == "absolute_equality":
        if caster.mp + 1e-6 < EQUILIBRIUM_CHARGE_MAX:
            return False
        enemies = [
            unit
            for unit in game_state.get("characters", [])
            if getattr(unit, "alive", False)
            and getattr(unit, "owner_id", None) != caster.owner_id
            and hasattr(unit, "hp")
        ]
        if not enemies:
            return False
        caster.mp = 0.0
        ranked = sorted(
            enemies,
            key=lambda unit: (
                -float(unit.hp),
                (unit.pos - caster.pos).length_squared()
                if hasattr(unit, "pos")
                else 0.0,
                getattr(unit, "id", 0),
            ),
        )
        highest = ranked[0]
        lowest = ranked[-1]
        base_attack = float(caster.base_attack_damage)
        pending_thresholds = []
        caster._equilibrium_defer_thresholds = pending_thresholds
        try:
            if len(enemies) == 1:
                target = highest
                immediate_damage = float(
                    math.floor(
                        base_attack * EQUILIBRIUM_ACTIVE_SINGLE_RATIO
                    )
                )
                if immediate_damage > 0:
                    target.take_damage(
                        immediate_damage,
                        source=caster,
                        damage_type="true_equilibrium_absolute",
                        game_state=game_state,
                    )
                if getattr(target, "alive", False):
                    target.apply_equilibrium_mark(
                        EQUILIBRIUM_MARK_DURATION,
                        EQUILIBRIUM_ACTIVE_MARK_STACKS,
                    )
                    target.equilibrium_absolute_timer = max(
                        float(getattr(target, "equilibrium_absolute_timer", 0.0)),
                        EQUILIBRIUM_ABSOLUTE_DURATION,
                    )
                affected = [target]
            else:
                average_hp = (float(highest.hp) + float(lowest.hp)) * 0.5
                if float(highest.hp) > average_hp:
                    immediate_damage = float(
                        math.floor(
                            (float(highest.hp) - average_hp)
                            * EQUILIBRIUM_ACTIVE_DIFF_RATIO
                            + base_attack
                            * EQUILIBRIUM_ACTIVE_DAMAGE_RATIO
                        )
                    )
                    if immediate_damage > 0:
                        highest.take_damage(
                            immediate_damage,
                            source=caster,
                            damage_type="true_equilibrium_absolute",
                            game_state=game_state,
                        )
                if (
                    float(lowest.hp) < average_hp
                    and getattr(lowest, "alive", False)
                ):
                    lowest.apply_equilibrium_mark(
                        EQUILIBRIUM_MARK_DURATION,
                        EQUILIBRIUM_ACTIVE_MARK_STACKS,
                    )
                for unit in (highest, lowest):
                    if getattr(unit, "alive", False):
                        unit.equilibrium_absolute_timer = max(
                            float(
                                getattr(
                                    unit,
                                    "equilibrium_absolute_timer",
                                    0.0,
                                )
                            ),
                            EQUILIBRIUM_ABSOLUTE_DURATION,
                        )
                affected = [highest, lowest]
            midpoint = (
                sum(
                    (pygame.Vector2(unit.pos) for unit in affected),
                    pygame.Vector2(0.0, 0.0),
                )
                / max(1, len(affected))
            )
            add_design_effect(
                game_state,
                DesignEffect(
                    "equilibrium_pulse",
                    caster,
                    midpoint,
                    radius=max(
                        24.0,
                        min(
                            58.0,
                            (
                                affected[0].pos.distance_to(affected[-1].pos)
                                if len(affected) > 1
                                else 0.0
                            )
                            * 0.35
                            + 22.0,
                        ),
                    ),
                    lifetime=EQUILIBRIUM_PULSE_DURATION,
                ),
            )
            caster._equilibrium_defer_thresholds = None
            for target, previous_hp in pending_thresholds:
                if getattr(target, "alive", False):
                    handle_equilibrium_thresholds(
                        target,
                        previous_hp,
                        caster,
                        game_state,
                    )
        finally:
            caster._equilibrium_defer_thresholds = None
    elif role_num == 112 or role_num == 113 or role_num == 114:
        if role_num == 112:
            my_banner = next((flag for flag in game_state.get("banners", []) if flag.owner_id == caster.owner_id and flag.alive), None)
            if (
                my_banner is None
                and caster.design_banner_respawn_timer > 0
            ):
                return False
            if caster.mp + 1e-6 < BANNER_MP_COST:
                return False
            if my_banner is None:
                my_banner = Banner(caster, pygame.Vector2(caster.pos))
                game_state["banners"].append(my_banner)
            else:
                my_banner.pos = pygame.Vector2(caster.pos)
                my_banner.rect.center = (round(my_banner.pos.x), round(my_banner.pos.y))
                my_banner.hp = my_banner.max_hp
            caster.design_banner_ever_placed = True
            caster.design_banner_respawn_timer = 0.0
            spawn_attack_impact(game_state, my_banner.pos, BANNER_COLOR, radius=14, thickness=3, burst_count=8)
            return True
        if role_num == 113:
            if token == "potion_wild":
                return False
            allies = [
                c for c in game_state.get("characters", [])
                if c.alive
                and c.owner_id == caster.owner_id
                and c is not caster
                and not getattr(c, "design_banished", False)
            ]
            if not allies:
                return False
            for ally in allies:
                caster.throw_potion(ally, game_state)
            return True
        if token == "squad_protect":
            allies = [c for c in game_state.get("characters", []) if c.alive and c.owner_id == caster.owner_id and c is not caster]
            if not allies:
                return False
            ally = min(allies, key=lambda c: (c.pos - caster.pos).length_squared())
            ally.design_protect_timer = max(getattr(ally, "design_protect_timer", 0.0), SQUAD_PROTECT_DURATION)
            spawn_attack_impact(game_state, ally.pos, COMMANDER_COLOR, radius=12, thickness=2, burst_count=8)
            return True
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is None:
            return False
        target.design_squad_primary_timer = SQUAD_FOCUS_DURATION
        target.design_squad_primary_owner_id = caster.owner_id
        target.apply_slow(SQUAD_FOCUS_SLOW, 2.0)
        spawn_attack_impact(game_state, target.pos, (255, 90, 90), radius=12, thickness=3, burst_count=10)
        return True
    elif role_num == 120 or token == "kenshi_flash":
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is None:
            return False
        direction = target.pos - caster.pos
        if direction.length_squared() == 0:
            direction = random_unit_vector()
        direction = direction.normalize()
        distance = (target.pos - caster.pos).length()
        step = min(KENSHI_FLASH_DASH, max(0.0, distance - target.radius - caster.radius - 4.0))
        caster.pos += direction * step
        caster.pos.x = clamp(caster.pos.x, ARENA_RECT.left + caster.radius, ARENA_RECT.right - caster.radius)
        caster.pos.y = clamp(caster.pos.y, ARENA_RECT.top + caster.radius, ARENA_RECT.bottom - caster.radius)
        caster.update_rect()
        dealt = target.take_damage(
            caster.base_attack_damage * KENSHI_FLASH_ATTACK_RATIO,
            source=caster,
            damage_type="design_physical_kenshi_flash",
            game_state=game_state,
        )
        mark_count = getattr(target, "design_kenshi_mark", 0)
        if dealt > 0 and mark_count >= KENSHI_FLASH_EXECUTE_MIN_MARK:
            lost_hp = max(0.0, target.max_hp - target.hp)
            target.take_damage(lost_hp * KENSHI_FLASH_EXECUTE_RATIO, source=caster, damage_type="true_design_kenshi_execute", game_state=game_state)
        spawn_attack_impact(game_state, target.pos, KENSHI_COLOR, radius=12, thickness=2, burst_count=8)
        return True
    elif role_num == 119 or token == "blood_feast":
        caster.design_blood_feast_timer = BLOODSUCKER_FEAST_DURATION
        spawn_attack_impact(game_state, caster.pos, BLOODSUCKER_COLOR, radius=20, thickness=3, burst_count=14)
        return True
    elif role_num == 118 or token == "tide_link":
        if caster.mp + 1e-6 < TIDE_LINK_MP_COST:
            return False
        if caster.design_tide_link_active:
            for ally in game_state.get("characters", []):
                if getattr(ally, "design_tide_hub_id", None) == caster.id:
                    ally.design_tide_link_active = False
                    ally.design_tide_link_timer = 0.0
                    ally.design_tide_hub_id = None
            caster.design_tide_link_active = False
            caster.design_tide_link_timer = 0.0
            caster.design_tide_hub_id = None
            return True
        allies = [
            c for c in game_state.get("characters", [])
            if c.alive
            and c.owner_id == caster.owner_id
            and not getattr(c, "design_banished", False)
        ]
        if len(allies) < 2:
            return False  # 团队战才有效（无同队无法链接）
        for ally in allies:
            ally.design_tide_link_active = True
            ally.design_tide_link_timer = TIDE_LINK_DURATION
            ally.design_tide_hub_id = caster.id
        spawn_attack_impact(game_state, caster.pos, TIDE_COLOR, radius=26, thickness=3, burst_count=14)
        return True
    elif role_num == 117 or token == "raikiri_first":
        stage = getattr(caster, "design_raikiri_stage", 0)
        if stage == 0:
            target = select_nearest_enemy(caster, game_state["characters"])
            if target is None:
                return False
            direction = target.pos - caster.pos
            if direction.length_squared() == 0:
                direction = random_unit_vector()
            direction = direction.normalize()
            distance = (target.pos - caster.pos).length()
            dash = min(RAIKIRI_STAGE1_DASH, max(0.0, distance - target.radius - caster.radius - 4.0))
            start_pos = pygame.Vector2(caster.pos)
            caster.pos += direction * dash
            caster.pos.x = clamp(caster.pos.x, ARENA_RECT.left + caster.radius, ARENA_RECT.right - caster.radius)
            caster.pos.y = clamp(caster.pos.y, ARENA_RECT.top + caster.radius, ARENA_RECT.bottom - caster.radius)
            caster.update_rect()
            game_state["beam_events"].append(BeamEvent(start_pos, caster.pos, RAIKIRI_COLOR))
            dealt = target.take_damage(
                caster.base_attack_damage
                * RAIKIRI_STAGE1_ATTACK_RATIO,
                source=caster,
                damage_type="design_physical_raikiri_1",
                game_state=game_state,
            )
            if dealt > 0:
                target.apply_slow(RAIKIRI_STAGE1_SLOW, 1.0)
                apply_raikiri_mark(caster, target, 1, game_state)
            spawn_attack_impact(game_state, target.pos, RAIKIRI_COLOR, radius=12, thickness=2, burst_count=8)
        elif stage == 1:
            target = select_nearest_enemy(caster, game_state["characters"])
            pre_pos = pygame.Vector2(caster.pos)
            if caster.recent_move_dir.length_squared() > 0:
                back = -pygame.Vector2(caster.recent_move_dir)
            elif (
                target is not None
                and (target.pos - pre_pos).length_squared() > 0
            ):
                back = -(target.pos - pre_pos)
            else:
                back = random_unit_vector()
            back = back.normalize()
            caster.pos += back * RAIKIRI_STAGE2_JUMP
            caster.pos.x = clamp(caster.pos.x, ARENA_RECT.left + caster.radius, ARENA_RECT.right - caster.radius)
            caster.pos.y = clamp(caster.pos.y, ARENA_RECT.top + caster.radius, ARENA_RECT.bottom - caster.radius)
            caster.update_rect()
            if (
                target is not None
                and (target.pos - pre_pos).length_squared() > 0
            ):
                whip_dir = (target.pos - pre_pos).normalize()
            elif caster.recent_move_dir.length_squared() > 0:
                whip_dir = pygame.Vector2(caster.recent_move_dir).normalize()
            else:
                whip_dir = -back
            whip_end = pre_pos + whip_dir * RAIKIRI_STAGE2_RANGE
            whip_damage = (
                caster.base_attack_damage
                * RAIKIRI_STAGE2_ATTACK_RATIO
            )
            beam_spawned = False
            for victim in enemies:
                if not victim.alive:
                    continue
                offset = victim.pos - pre_pos
                along = offset.dot(whip_dir)
                perp = abs(
                    offset.x * (-whip_dir.y)
                    + offset.y * whip_dir.x
                )
                victim_radius = getattr(victim, "radius", 0.0)
                if (
                    along < -victim_radius
                    or along > RAIKIRI_STAGE2_RANGE + victim_radius
                    or perp > RAIKIRI_STAGE2_HALF_WIDTH + victim_radius
                ):
                    continue
                if not beam_spawned:
                    game_state["beam_events"].append(
                        BeamEvent(
                            pre_pos, whip_end, (180, 230, 255)
                        )
                    )
                    beam_spawned = True
                dealt = victim.take_damage(
                    whip_damage, source=caster,
                    damage_type="design_spell_raikiri_2",
                    game_state=game_state,
                )
                if dealt > 0:
                    call_target_method(
                        victim, "apply_root",
                        RAIKIRI_STAGE2_ROOT,
                    )
                    apply_raikiri_mark(
                        caster, victim, 1, game_state
                    )
                    spawn_attack_impact(
                        game_state, victim.pos, RAIKIRI_COLOR,
                        radius=12, thickness=2, burst_count=8,
                    )
        else:
            hit_any = False
            stage3_damage = (
                caster.base_attack_damage
                * RAIKIRI_STAGE3_ATTACK_RATIO
            )
            for victim in enemies:
                if victim.alive and (victim.pos - caster.pos).length() <= RAIKIRI_STAGE3_RADIUS + getattr(victim, "radius", 0):
                    dealt = victim.take_damage(stage3_damage, source=caster, damage_type="design_spell_raikiri_3", game_state=game_state)
                    if dealt > 0:
                        call_target_method(victim, "apply_stun", RAIKIRI_STAGE3_STUN)
                        apply_raikiri_mark(caster, victim, 3, game_state)
                        spawn_attack_impact(game_state, victim.pos, RAIKIRI_COLOR, radius=14, thickness=3, burst_count=12)
                        hit_any = True
            if hit_any:
                game_state["shake_timer"] = max(game_state.get("shake_timer", 0.0), 0.08)
                game_state["shake_magnitude"] = max(game_state.get("shake_magnitude", 0.0), 3.0)
        caster.design_raikiri_stage = (stage + 1) % 3
        caster.gain_mp(RAIKIRI_SKILL_HIT_MP, "raikiri_hit")
        return True
    elif role_num == 116 or token == "sparrow_swap":
        if caster.mp + 1e-6 < SPARROW_SWAP_MP_COST:
            return False
        current_host = caster.get_sparrow_host(game_state)
        for victim in enemies:
            if victim.alive and (victim.pos - caster.pos).length() <= 90.0 + getattr(victim, "radius", 0):
                victim.take_damage(SPARROW_SWAP_DAMAGE, source=caster, damage_type="design_spell_sparrow_swap", game_state=game_state)
                knock = victim.pos - caster.pos
                if knock.length_squared() > 0:
                    call_target_method(victim, "apply_knockback", knock.normalize(), 50.0)
        if current_host is not None:
            current_host.design_sparrow_fury_timer = max(getattr(current_host, "design_sparrow_fury_timer", 0.0), SPARROW_FURY_DURATION)
            caster.design_sparrow_host_id = None
        allies = [
            c for c in game_state.get("characters", [])
            if c.alive and c.owner_id == caster.owner_id and c is not caster and c is not current_host and getattr(c, "design_corrupted_blood", 0.0) <= 0
        ]
        if allies:
            new_host = min(allies, key=lambda c: (c.pos - caster.pos).length_squared())
            caster.attach_sparrow_host(new_host, game_state)
        return True
    elif role_num == 115 or token == "void_banish":
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is None:
            return False
        # 虚空惩戒特效：暗紫光束从施法者射向目标（含命中闪烁）
        game_state["beam_events"].append(BeamEvent(caster.pos, target.pos, BANISH_COLOR))
        dealt = target.take_damage(
            caster.base_attack_damage * BANISH_SKILL_ATTACK_RATIO,
            source=caster,
            damage_type="design_spell_void_banish",
            game_state=game_state,
        )
        if dealt > 0:
            target.design_banish_mark += 1
            spawn_attack_impact(game_state, target.pos, BANISH_COLOR, radius=14, thickness=3, burst_count=10)
            if target.design_banish_mark >= BANISH_MARKS_REQUIRED:
                target.design_banish_mark = 0
                target.design_banished = True
                target.design_banish_points = 0
                target.design_banish_tick_timer = BANISH_TICK_INTERVAL
                target.design_banish_roll_timer = BANISH_ROLL_INTERVAL
                spawn_damage_text(game_state, target, 0.0, text="放逐！", color=BANISH_COLOR)
        return True
    elif role_num == 111 or token == "rail_train":
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is None:
            return False
        direction = target.pos - caster.pos
        if direction.length_squared() == 0:
            direction = random_unit_vector()
        direction = direction.normalize()
        # 铁轨警示线（先铺轨）
        add_design_effect(
            game_state,
            DesignEffect(
                "rail_track",
                caster,
                pygame.Vector2(caster.pos),
                direction=direction,
                length=RAIL_LENGTH,
                width=RAIL_WIDTH,
                lifetime=RAIL_TRACK_DURATION,
            ),
        )
        # 列车：从屏幕外驶入，沿直线横穿
        diagonal_half = (ARENA_RECT.width + ARENA_RECT.height) * 0.5
        start_pos = caster.pos - direction * (diagonal_half + RAIL_LENGTH * 0.5)
        add_design_effect(
            game_state,
            DesignEffect(
                "rail_train",
                caster,
                start_pos,
                direction=direction,
                length=RAIL_LENGTH,
                width=RAIL_WIDTH,
                speed=RAIL_SPEED,
                delay=RAIL_ENTER_DELAY,
                damage=(
                    caster.base_attack_damage
                    * RAIL_DAMAGE_ATTACK_RATIO
                ),
                grind_damage=(
                    caster.base_attack_damage
                    * RAIL_GRIND_ATTACK_RATIO
                ),
                total_travel=diagonal_half * 2.0 + RAIL_LENGTH,
                lifetime=8.0,
            ),
        )
        return True
    elif role_num == 110 or token == "soul_moth_silk":
        if caster.design_soul_moth_form:
            living = [enemy for enemy in enemies if enemy.alive]
            if not living:
                return False
            chosen_targets = random.sample(living, min(SOUL_MOTH_FLUTTER_TARGETS, len(living)))
            for chosen in chosen_targets:
                chosen.take_damage(SOUL_MOTH_FLUTTER_DAMAGE, source=caster, damage_type="design_spell_soul_moth_flutter", game_state=game_state)
                if isinstance(chosen, Character):
                    chosen.design_confuse_timer = max(getattr(chosen, "design_confuse_timer", 0.0), SOUL_MOTH_FLUTTER_CONFUSE_DURATION)
                spawn_attack_impact(game_state, chosen.pos, SOUL_MOTH_FORM_COLOR, radius=12, thickness=2, burst_count=8)
            return True
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is None:
            return False
        target.take_damage(
            caster.base_attack_damage * SOUL_MOTH_SILK_ATTACK_RATIO,
            source=caster,
            damage_type="design_spell_soul_moth_silk",
            game_state=game_state,
        )
        drag = target.pos - caster.pos
        if drag.length_squared() > 0:
            pull_distance = min(SOUL_MOTH_SILK_DRAG, drag.length())
            target.pos -= drag.normalize() * pull_distance
            if hasattr(target, "update_rect"):
                target.update_rect()
        if hasattr(target, "apply_root"):
            target.apply_root(SOUL_MOTH_SILK_ROOT_DURATION)
        spawn_attack_impact(game_state, target.pos, SOUL_MOTH_COLOR, radius=14, thickness=3, burst_count=8)
        return True
    elif role_num == 95 or token == "windstorm_blade_roll":
        def add_windstorm_volley():
            living_enemies = [enemy for enemy in enemies if enemy.alive]
            if not living_enemies:
                return False
            roll = random.random()
            if roll < 0.50:
                tier = dict(total=8, speed=700.0, max_range=900.0, apply_resist=False, lifesteal_ratio=0.0, ricochet=False, global_damage=WINDSTORM_FOX_GLOBAL_BLADE_DAMAGE)
            elif roll < 0.85:
                tier = dict(total=12, speed=730.0, max_range=920.0, apply_resist=True, lifesteal_ratio=0.0, ricochet=False, global_damage=0.0)
            else:
                tier = dict(total=20, speed=760.0, max_range=940.0, apply_resist=False, lifesteal_ratio=WINDSTORM_FOX_LIFESTEAL_RATIO, ricochet=True, global_damage=0.0)
            add_design_effect(
                game_state,
                DesignEffect(
                    "windstorm_blades",
                    caster,
                    pygame.Vector2(caster.pos),
                    lifetime=tier["total"] * 0.10 + 1.0,
                    interval=0.10,
                    damage=WINDSTORM_FOX_SKILL_BLADE_DAMAGE,
                    damage_type="design_physical_windstorm_blade",
                    **tier,
                ),
            )
            return True

        if not add_windstorm_volley():
            return False  # 无活敌：不消耗
        if random.random() < 0.30:
            add_windstorm_volley()
    elif role_num == 93 or token == "twin_mirror_pulse":
        current_form = getattr(caster, "twin_mirror_form", "black")
        if current_form == "white":
            add_design_effect(
                game_state,
                DesignEffect(
                    "twin_white_lotus",
                    caster,
                    pygame.Vector2(caster.pos),
                    radius=TWIN_MIRROR_WHITE_LOTUS_RADIUS,
                    lifetime=TWIN_MIRROR_WHITE_LOTUS_DURATION,
                    tick_interval=TWIN_MIRROR_WHITE_LOTUS_TICK,
                    tick_accumulator=0.0,
                    heal_ratio=TWIN_MIRROR_WHITE_LOTUS_HEAL_RATIO,
                    knockback=TWIN_MIRROR_WHITE_KNOCKBACK,
                ),
            )
            caster.twin_mirror_release_timer = TWIN_MIRROR_WHITE_RELEASE_DURATION
            caster.twin_mirror_chant_timer = 0.0
        else:
            target = select_nearest_enemy(caster, game_state["characters"])
            anchor = pygame.Vector2(target.pos if target is not None else caster.pos)
            mirror_damage = (
                TWIN_MIRROR_BLACK_AOE_DAMAGE
                + caster.get_current_basic_damage()
                * TWIN_MIRROR_BLACK_ACTIVE_ATTACK_RATIO
            )
            add_design_effect(
                game_state,
                DesignEffect(
                    "mirror_void",
                    caster,
                    anchor,
                    radius=TWIN_MIRROR_BLACK_PULL_RADIUS,
                    lifetime=TWIN_MIRROR_BLACK_DURATION,
                    pull=TWIN_MIRROR_BLACK_PULL_STRENGTH,
                    damage=mirror_damage,
                    slow=TWIN_MIRROR_BLACK_SLOW,
                    slow_duration=TWIN_MIRROR_BLACK_SLOW_DURATION,
                ),
            )
            caster.twin_mirror_chant_timer = TWIN_MIRROR_BLACK_CHANT
            caster.twin_mirror_release_timer = 0.0
    elif token == "charge_dash":
        target = select_farthest_enemy(caster, game_state["characters"])
        if target is not None:
            direction = (target.pos - caster.pos).normalize() if (target.pos - caster.pos).length_squared() > 0 else random_unit_vector()
            end_pos = caster.pos + direction * 300.0
            beam_end = pygame.Vector2(clamp(end_pos.x, ARENA_RECT.left + caster.radius, ARENA_RECT.right - caster.radius), clamp(end_pos.y, ARENA_RECT.top + caster.radius, ARENA_RECT.bottom - caster.radius))
            game_state["beam_events"].append(BeamEvent(caster.pos, beam_end, caster.color))
            for enemy in enemies:
                if distance_point_to_segment(enemy.pos, caster.pos, beam_end) <= enemy.radius + 16:
                    enemy.take_damage(30.0, source=caster, damage_type="design_physical_charge", game_state=game_state)
                    if isinstance(enemy, Character):
                        enemy.apply_knockback(enemy.pos - caster.pos, 55.0)
            caster.pos = beam_end
            caster.update_rect()
    elif token == "phase_shift":
        caster.pos = random_spawn_point(ARENA_RECT, caster.radius + 4)
        caster.design_untargetable_timer = 3.5
        caster.update_rect()
    elif token == "summon_wolf":
        if has_living_design_summon(game_state, caster.owner_id, "wolf"):
            return False
        if getattr(caster, "design_wolf_cd_timer", 0.0) > 0:
            return False
        game_state["design_summons"].append(DesignSummon(caster, "wolf", caster.pos + random_unit_vector() * 18))
    elif token == "plague_mark":
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is not None:
            target.take_damage(PLAGUE_SKILL_DAMAGE, source=caster, damage_type="design_spell_plague", game_state=game_state)
            if target.design_marked and target.design_mark_owner_id == caster.owner_id:
                target.add_poison_progress(PLAGUE_BURST_STACKS)
                target.design_poison_erosion += 1
                target.design_marked = False
                target.design_mark_duration = 0.0
                # 毒爆扩散：半径 100 内其他敌人各叠 2 层
                for other in get_targetables(game_state):
                    if not other.alive or other.owner_id == caster.owner_id or other is target:
                        continue
                    if (other.pos - target.pos).length() > PLAGUE_SPREAD_RADIUS + getattr(other, "radius", 0.0):
                        continue
                    call_target_method(other, "add_poison_progress", PLAGUE_SPREAD_STACKS)
                    spawn_attack_impact(game_state, other.pos, (132, 226, 108), radius=12, thickness=2, burst_count=8)
            else:
                target.design_marked = True
                target.design_mark_owner_id = caster.owner_id
                target.design_mark_duration = 8.0
    elif token == "meteor_storm":
        meteor_damage = (
            ASTROMANCER_METEOR_BASE_DAMAGE
            + caster.get_current_basic_damage() * ASTROMANCER_METEOR_ATTACK_RATIO
        )
        for _ in range(ASTROMANCER_METEOR_COUNT):
            pos = random_spawn_point(ARENA_RECT, 0.0)
            add_design_effect(
                game_state,
                DesignEffect(
                    "meteor", caster, pos,
                    radius=ASTROMANCER_METEOR_RADIUS,
                    lifetime=ASTROMANCER_METEOR_DELAY,
                    damage=meteor_damage,
                ),
            )
    elif token == "fortress":
        caster.design_fortress_timer = 5.0
        caster.design_damage_reduction = DESIGN_FORTRESS_REDUCTION
        caster.design_taunt_timer = 5.0
        for enemy in enemies:
            if isinstance(enemy, Character) and (enemy.pos - caster.pos).length() <= DESIGN_FORTRESS_RADIUS + enemy.radius:
                enemy.design_taunt_timer = max(enemy.design_taunt_timer, 5.0)
                enemy.design_taunt_owner_id = caster.owner_id
    elif token == "cannon_support":
        shell_damage = (
            CANNON_SUPPORT_BASE_DAMAGE
            + caster.get_current_basic_damage() * CANNON_SUPPORT_ATTACK_RATIO
        )
        arena = ARENA_RECT
        count = CANNON_SUPPORT_SHOTS_PER_AXIS
        margin = CANNON_SUPPORT_OUTSIDE_MARGIN
        lane_margin = CANNON_SUPPORT_LANE_MARGIN

        def fire_edge_shell(start, direction):
            spawn_design_projectile(
                caster, game_state, pygame.Vector2(direction), shell_damage,
                "design_physical_cannon", CANNON_SUPPORT_COLOR,
                speed=CANNON_SUPPORT_SPEED,
                max_range=CANNON_SUPPORT_MAX_RANGE,
                visual_radius=CANNON_SUPPORT_VISUAL_RADIUS,
                start=start,
                allow_initial_outside=True,
            )

        # 横向直线炮弹：左、右边缘交替发射，各 6 发（共 12 发）
        for index in range(count):
            from_left = index % 2 == 0
            lane = (index + 0.5) / float(count)
            y = arena.top + lane_margin + (arena.height - lane_margin * 2.0) * lane
            if from_left:
                fire_edge_shell((arena.left - margin, y), (1.0, 0.0))
            else:
                fire_edge_shell((arena.right + margin, y), (-1.0, 0.0))
        # 竖向直线炮弹：上、下边缘交替发射，各 6 发（共 12 发）
        for index in range(count):
            from_top = index % 2 == 0
            lane = (index + 0.5) / float(count)
            x = arena.left + lane_margin + (arena.width - lane_margin * 2.0) * lane
            if from_top:
                fire_edge_shell((x, arena.top - margin), (0.0, 1.0))
            else:
                fire_edge_shell((x, arena.bottom + margin), (0.0, -1.0))
    elif token == "blood_ritual":
        # 49 狂热者【鲜血祭祀】：吸收 100 距离内所有其他角色 5% 最大生命值，
        # 总量转为自身护盾（上限为自身最大生命值的 150%），并给予每名受影响角色
        # 1 层“血肉”标记。敌方按真实伤害结算，友方最多扣至 1 点生命。
        center = pygame.Vector2(caster.pos)
        drained_total = 0.0
        for unit in get_targetables(game_state):
            if not isinstance(unit, Character) or unit is caster or not unit.alive:
                continue
            if (unit.pos - center).length() > CULTIST_BLOOD_RITUAL_RADIUS + unit.radius:
                continue
            drain_amount = unit.max_hp * CULTIST_BLOOD_RITUAL_DRAIN_RATIO
            if unit.owner_id == caster.owner_id:
                actual = min(drain_amount, max(0.0, unit.hp - 1.0))
                if actual > 0:
                    unit.hp -= actual
                    drained_total += actual
            else:
                dealt = unit.take_damage(
                    drain_amount, source=caster,
                    damage_type="true_cultist_blood_ritual",
                    game_state=game_state, ignore_shields=True,
                )
                drained_total += dealt
            if unit.alive:
                unit.design_flesh_stacks = (
                    int(getattr(unit, "design_flesh_stacks", 0)) + CULTIST_FLESH_MARK_LAYERS
                )
                game_state["beam_events"].append(BeamEvent(unit.pos, center, CULTIST_BLOOD_COLOR))
                spawn_attack_impact(
                    game_state, unit.pos, CULTIST_BLOOD_COLOR,
                    radius=10, thickness=2, burst_count=6,
                )
        if drained_total > 0:
            shield_cap = caster.max_hp * CULTIST_BLOOD_RITUAL_SHIELD_CAP_RATIO
            shield_gain = min(drained_total, max(0.0, shield_cap - caster.true_shield))
            if shield_gain > 0:
                caster.add_true_shield(shield_gain)
        spawn_attack_impact(
            game_state, center, CULTIST_BLOOD_COLOR,
            radius=CULTIST_BLOOD_RITUAL_RADIUS, thickness=3, burst_count=24,
        )
    elif token == "bloodwraith_blood_pool":
        caster.bloodwraith_shield_timer = BLOODWRAITH_SHIELD_DURATION
        caster.bloodwraith_shield_hp = max(caster.bloodwraith_shield_hp, caster.max_hp * BLOODWRAITH_SHIELD_RATIO)
    elif token == "phoenix_wrath":
        nearest = sorted(
            (enemy for enemy in enemies if enemy.alive and isinstance(enemy, Character)),
            key=lambda enemy: (enemy.pos - caster.pos).length_squared(),
        )[:PHOENIX_WRATH_TARGETS]
        for enemy in nearest:
            if isinstance(enemy, Character):
                enemy.apply_phoenix_fire(1, source=caster, game_state=game_state)
                enemy.design_phoenix_wrath_timer = PHOENIX_WRATH_DOT_DURATION
            enemy.design_phoenix_wrath_accum = 0.0
            enemy.design_phoenix_wrath_source = caster
    elif token == "xuanwu_bulwark":
        caster.design_xuan_bulwark_shield = (
            caster.max_hp * XUANWU_BULWARK_SHIELD_HP_RATIO
            + XUANWU_BULWARK_SHIELD_PER_SHELL * caster.design_shell_stacks
        )
        caster.design_xuan_bulwark_timer = XUANWU_BULWARK_DURATION
        caster.design_xuan_bulwark_broken_triggered = False
        caster.design_damage_reduction = max(caster.design_damage_reduction, XUANWU_BULWARK_DAMAGE_REDUCTION)
        caster.design_fortress_timer = max(caster.design_fortress_timer, XUANWU_BULWARK_DURATION)
        for enemy in enemies:
            if isinstance(enemy, Character) and (enemy.pos - caster.pos).length() <= XUANWU_BULWARK_TAUNT_RADIUS + enemy.radius:
                enemy.design_taunt_timer = max(enemy.design_taunt_timer, XUANWU_BULWARK_TAUNT_DURATION)
                enemy.design_taunt_owner_id = caster.owner_id
    elif token == "tiger_roar":
        # 101 白虎【虎啸处决】：扑向最近带裂伤最多的敌人，对沿途及目标造成 (60 + 已损失生命 25%) 物理伤害并减速；
        # 击杀则刷新普攻冷却、回复 25% 最大生命、叠 1 层虎魄
        enemies = [
            enemy
            for enemy in get_targetables(game_state)
            if enemy.alive and isinstance(enemy, Character) and enemy.owner_id != caster.owner_id
        ]
        if not enemies:
            return False
        target = max(
            enemies,
            key=lambda enemy: (getattr(enemy, "design_tiger_wound", 0), -(enemy.pos - caster.pos).length_squared()),
        )
        direction = target.pos - caster.pos
        if direction.length_squared() == 0:
            direction = random_unit_vector()
        direction = direction.normalize()
        start_pos = pygame.Vector2(caster.pos)
        gap = max(0.0, (target.pos - caster.pos).length() - (target.radius + caster.radius + 6.0))
        landing = caster.pos + direction * min(gap, TIGER_EXECUTE_DASH_RANGE)
        landing.x = clamp(landing.x, ARENA_RECT.left + caster.radius, ARENA_RECT.right - caster.radius)
        landing.y = clamp(landing.y, ARENA_RECT.top + caster.radius, ARENA_RECT.bottom - caster.radius)
        caster.pos = pygame.Vector2(landing)
        caster.update_rect()
        caster.recent_move_dir = direction
        game_state["melee_effects"].append(MeleeSwingEffect(start_pos, landing, TIGER_WOUND_COLOR))
        game_state["beam_events"].append(BeamEvent(start_pos, landing, TIGER_HUNT_MARKER_COLOR))
        executed = False
        for enemy in enemies:
            if not enemy.alive:
                continue
            if distance_point_to_segment(enemy.pos, start_pos, landing) > TIGER_EXECUTE_PATH_WIDTH + enemy.radius:
                continue
            lost_hp = max(0.0, enemy.max_hp - enemy.hp)
            exec_damage = TIGER_EXECUTE_DAMAGE_BASE + lost_hp * TIGER_EXECUTE_DAMAGE_LOST_HP_RATIO
            enemy.take_damage(exec_damage, source=caster, damage_type="design_physical_tiger_execute", game_state=game_state)
            enemy.apply_tiger_wound(1)
            enemy.apply_slow(TIGER_EXECUTE_SLOW, TIGER_EXECUTE_SLOW_DURATION)
            spawn_attack_impact(game_state, enemy.pos, TIGER_WOUND_COLOR, radius=16, thickness=3, burst_count=10)
            if not enemy.alive:
                executed = True
        if executed:
            caster.attack_cooldown = 0.0
            caster.heal(caster.max_hp * TIGER_EXECUTE_HEAL_RATIO)
            caster.tiger_gain_power()
            spawn_attack_impact(game_state, caster.pos, TIGER_HUNT_MARKER_COLOR, radius=30, thickness=4, burst_count=18)
            spawn_damage_text(game_state, caster, 0.0, text="处决!", color=TIGER_HUNT_MARKER_COLOR)
        return True
    elif token == "dragon_sweep":
        if caster.design_dragon_sweep_cooldown > 0:
            return False
        if caster.design_dragon_sweep_cooldown <= 0:
            direction = (
                pygame.Vector2(caster.recent_move_dir)
                if caster.recent_move_dir.length_squared() > 0
                else pygame.Vector2()
            )
            if direction.length_squared() == 0:
                sweep_target = select_nearest_enemy(caster, game_state["characters"])
                if sweep_target is not None:
                    direction = sweep_target.pos - caster.pos
            if direction.length_squared() == 0:
                direction = random_unit_vector()
            direction = direction.normalize()
            sweep_start = pygame.Vector2(caster.pos)
            sweep_end = sweep_start + direction * DRAGON_SWEEP_RANGE
            sweep_end.x = clamp(sweep_end.x, ARENA_RECT.left + caster.radius, ARENA_RECT.right - caster.radius)
            sweep_end.y = clamp(sweep_end.y, ARENA_RECT.top + caster.radius, ARENA_RECT.bottom - caster.radius)
            game_state["beam_events"].append(
                BeamEvent(sweep_start, sweep_end, DRAGON_THUNDER_COLOR if caster.design_dragon_form == "thunder" else DRAGON_WOOD_COLOR)
            )
            sweep_damage_type = caster.get_design_damage_type("dragon_sweep")
            sweep_damage = caster.base_attack_damage * DRAGON_SWEEP_ATTACK_RATIO
            for enemy in enemies:
                if enemy.alive and distance_point_to_segment(enemy.pos, sweep_start, sweep_end) <= DRAGON_SWEEP_PATH_WIDTH * 0.5 + getattr(enemy, "radius", 0):
                    enemy.take_damage(sweep_damage, source=caster, damage_type=sweep_damage_type, game_state=game_state)
            breath_before = caster.get_dragon_breath()
            caster.pos = sweep_end
            caster.update_rect()
            caster.design_dragon_sweep_cooldown = DRAGON_SWEEP_COOLDOWN
            caster.dragon_switch(game_state, breath_before)
    elif token == "susanoo_ominous_raijin":
        living = [enemy for enemy in enemies if enemy.alive and isinstance(enemy, Character)]
        if not living:
            return False
        prey = max(
            living,
            key=lambda e: (
                int(getattr(e, "design_susanoo_prowl", 0)),
                -((e.pos - caster.pos).length_squared()),
            ),
        )
        caster.design_susanoo_pending_target = prey
        caster.design_susanoo_chant_timer = SUSANOO_CHANT_TIME
        caster.design_untargetable_timer = max(
            caster.design_untargetable_timer, SUSANOO_CAST_INVULN
        )
        game_state["beam_events"].append(
            BeamEvent(caster.pos, prey.pos, SUSANOO_THUNDER_COLOR)
        )
    elif token == "ghost_fear":
        living = [enemy for enemy in enemies if enemy.alive and isinstance(enemy, Character)]
        for enemy in living:
            if (enemy.pos - caster.pos).length() <= GHOST_BARAGE_RADIUS + getattr(enemy, "radius", 0):
                dread = min(GHOST_DREAD_MAX, int(getattr(enemy, "design_dread", 0)))
                if dread <= 0:
                    continue
                dealt = enemy.take_damage(
                    GHOST_BARAGE_BASE + GHOST_BARAGE_PER_STACK * dread,
                    source=caster,
                    damage_type="design_spell_ghost_fear",
                    game_state=game_state,
                )
                if dread >= GHOST_BARAGE_FEAR_STACKS:
                    enemy.apply_fear(
                        GHOST_BARAGE_FEAR, caster.owner_id,
                        source_pos=caster.pos,
                    )
                    enemy.design_dread = 0
                    enemy.design_dread_timer = 0.0
        spawn_attack_impact(game_state, caster.pos, GHOST_FEAR_TEAL, radius=30, thickness=3, burst_count=14)
    elif token == "flame_wheel":
        wheel_damage = caster.base_attack_damage * FLAME_WHEEL_ATTACK_RATIO
        wheel_dps = caster.base_attack_damage * FLAME_WHEEL_DPS_ATTACK_RATIO
        for enemy in enemies:
            ring_distance = (enemy.pos - caster.pos).length()
            if ring_distance <= FLAME_WHEEL_RADIUS + getattr(enemy, "radius", 0):
                enemy.take_damage(wheel_damage, source=caster, damage_type="design_spell_flame_wheel", game_state=game_state)
                knock_dir = enemy.pos - caster.pos
                if knock_dir.length_squared() > 0 and isinstance(enemy, Character):
                    enemy.apply_knockback(knock_dir, FLAME_WHEEL_KNOCKBACK)
        add_design_effect(
            game_state,
            DesignEffect("flame_ring", caster, pygame.Vector2(caster.pos), radius=FLAME_WHEEL_RADIUS, lifetime=FLAME_WHEEL_REMAIN, dps=wheel_dps),
        )
        caster.design_spell_haste_timer = FLAME_DANCER_HASTE_DURATION
        spawn_attack_impact(game_state, caster.pos, (232, 86, 52), radius=26, thickness=3, burst_count=16)
    elif token == "abyss_eye":
        if caster.mp + 1e-6 < ABYSS_RAY_MP_COST:
            return False
        living = [
            enemy for enemy in enemies
            if enemy.alive
            and (enemy.pos - caster.pos).length() <= ABYSS_RAY_RANGE
        ]
        if not living:
            return False
        prey = max(living, key=lambda e: (min(GAZE_MAX, int(getattr(e, "design_gaze", 0))), -((e.pos - caster.pos).length_squared())))
        target_pos = pygame.Vector2(prey.pos)
        add_design_effect(
            game_state,
            DesignEffect(
                "abyss_charge",
                caster,
                target_pos,
                radius=30.0,
                lifetime=ABYSS_CHARGE_TIME,
                damage=ABYSS_RAY_BASE + ABYSS_RAY_PER_STACK * min(GAZE_MAX, int(getattr(prey, "design_gaze", 0))),
                stun=ABYSS_RAY_STUN,
                target_id=id(prey),
            ),
        )
    elif token == "mind_steal":
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is not None and target.alive:
            stolen = min(MIND_STEAL_MAX_STEAL, target.max_hp * MIND_STEAL_LIFESTEAL_RATIO)
            stolen = min(stolen, max(0.0, target.hp))
            if stolen > 0:
                target.take_damage(stolen, source=caster, damage_type="true_design_mind_steal", game_state=game_state)
                caster.heal(stolen)
            marks = min(STOLEN_MARK_MAX, int(getattr(target, "design_stolen_marks", 0)))
            for enemy in enemies:
                if enemy is not target and (enemy.pos - caster.pos).length() <= MIND_STEAL_AOE_RADIUS + getattr(enemy, "radius", 0):
                    enemy.take_damage(
                        MIND_STEAL_AOE_BASE + MIND_STEAL_AOE_PER_STACK * marks,
                        source=caster,
                        damage_type="design_spell_mind_steal_aoe",
                        game_state=game_state,
                    )
            target.design_stolen_marks = 0
        spawn_attack_impact(game_state, caster.pos, (176, 108, 236), radius=22, thickness=3, burst_count=12)
    elif token == "rift_slash":
        direction = (
            pygame.Vector2(caster.recent_move_dir)
            if caster.recent_move_dir.length_squared() > 0
            else pygame.Vector2()
        )
        if direction.length_squared() == 0:
            living = [enemy for enemy in enemies if enemy.alive]
            if living:
                nearest = min(
                    living,
                    key=lambda enemy: (
                        enemy.pos - caster.pos
                    ).length_squared(),
                )
                direction = nearest.pos - caster.pos
            else:
                direction = pygame.Vector2(1, 0)
        direction = direction.normalize()
        start_pos = pygame.Vector2(caster.pos)
        end_pos = caster.pos + direction * RIFT_DASH_DISTANCE
        end_pos.x = clamp(end_pos.x, ARENA_RECT.left + caster.radius, ARENA_RECT.right - caster.radius)
        end_pos.y = clamp(end_pos.y, ARENA_RECT.top + caster.radius, ARENA_RECT.bottom - caster.radius)
        game_state["beam_events"].append(BeamEvent(start_pos, end_pos, RIFT_BLUE))
        rift_dash_damage = (
            caster.base_attack_damage * RIFT_DASH_ATTACK_RATIO
        )
        for enemy in enemies:
            if enemy.alive and distance_point_to_segment(enemy.pos, start_pos, end_pos) <= getattr(enemy, "radius", 0) + 16:
                enemy.take_damage(rift_dash_damage, source=caster, damage_type="design_spell_rift_dash", game_state=game_state)
                perp = pygame.Vector2(-direction.y, direction.x)
                side = 1.0 if (enemy.pos - start_pos).dot(perp) >= 0 else -1.0
                if isinstance(enemy, Character):
                    enemy.apply_knockback(perp * side, RIFT_DASH_KNOCKBACK)
        caster.pos = end_pos
        caster.update_rect()
        add_design_effect(
            game_state,
            DesignEffect("rift_line", caster, (start_pos + end_pos) * 0.5, radius=10.0, lifetime=RIFT_LINE_DURATION, dps=RIFT_LINE_DPS, direction=direction, length=(end_pos - start_pos).length()),
        )
        spawn_attack_impact(game_state, end_pos, RIFT_BLUE, radius=18, thickness=4, burst_count=12)
    elif token == "soul_nine_slash":
        living = [enemy for enemy in enemies if enemy.alive]
        blade = getattr(caster, "design_soul_blade", None)
        if not living or blade is None or not blade.alive:
            return False  # 剑灵不在场或场上无敌人：不消耗，等剑灵重生后再触发
        target = select_nearest_enemy(caster, game_state["characters"])
        add_design_effect(
            game_state,
            DesignEffect(
                "soul_slash",
                caster,
                pygame.Vector2(blade.pos),
                radius=10.0,
                lifetime=SOUL_NINE_SLASH_DELAY,
                target_id=id(target) if target is not None else None,
                strikes_left=9,
                max_total=SOUL_NINE_SLASH_MAX_TOTAL,
                total_done=0,
                blade_id=id(blade),
            ),
        )
    elif token == "charge_drain":
        if caster.charge_energy_value() + 1e-6 < CHARGE_ENERGY_MAX:
            return False
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is None or not target.alive:
            return False
        caster.clear_charge_energy()
        if target is not None and target.alive:
            target_mp = max(0.0, float(getattr(target, "mp", 0.0)))
            # 能量强夺：削减 30% 当前 MP，并造成（40 + 目标最大生命 1%）法术伤害；
            # 转化 12% 目标当前 MP 存入 stash，待 cast_skill 消耗后下一帧注入自身
            target.mp = max(0.0, target_mp - target_mp * CHARGE_DRAIN_MP_RATIO)
            caster.design_drain_stash = min(
                caster.max_mp,
                getattr(caster, "design_drain_stash", 0.0)
                + target_mp * CHARGE_DRAIN_SELF_MP_RATIO,
            )
            drain_damage = CHARGE_DRAIN_DAMAGE + getattr(target, "max_hp", 0.0) * CHARGE_DRAIN_HP_RATIO
            if (
                target_mp <= 0.0
                or float(getattr(target, "max_mp", 0.0)) <= 0.0
            ):
                # 目标没有可夺取的 MP（不靠蓝的角色）→ 额外造成 3% 最大生命法伤
                drain_damage += getattr(target, "max_hp", 0.0) * CHARGE_DRAIN_NO_MP_HP_RATIO
            target.take_damage(drain_damage, source=caster, damage_type="design_spell_charge_drain", game_state=game_state)
            game_state["beam_events"].append(BeamEvent(caster.pos, target.pos, CHARGE_GOLD))
            spawn_attack_impact(game_state, target.pos, CHARGE_GOLD, radius=13, thickness=3, burst_count=10)
            # 吸能流光：0.4 秒金色光点从目标飞向充能师
            add_design_effect(
                game_state,
                DesignEffect(
                    "charge_siphon",
                    caster,
                    pygame.Vector2(target.pos),
                    lifetime=CHARGE_SIPHON_FX_DURATION,
                    target_id=id(target),
                    start_pos=pygame.Vector2(target.pos),
                ),
            )
    elif token == "pierce_ray":
        # 聚光使【贯穿激光】：从角色面向方向发射宽 50 全场激光，持续 5 秒；
        # 引导期间角色定身、不回复 MP 且不能再次释放主动技能
        if getattr(caster, "design_ray_channel_timer", 0.0) > 0:
            return False
        if caster.mp + 1e-6 < caster.max_mp:
            return False
        # 进入引导后无法继续普通攻击：终止自身尚未结束的激光滋人
        for effect in game_state.get("design_effects", []):
            if (
                getattr(effect, "effect_type", None) == "laze"
                and getattr(effect, "owner", None) is caster
            ):
                effect.alive = False
        # 初始方向 = 角色当前面向（facing_angle），而非直接瞄准最近敌人
        face_rad = math.radians(getattr(caster, "facing_angle", 0.0))
        direction = pygame.Vector2(math.cos(face_rad), math.sin(face_rad))
        if direction.length_squared() < 0.01:
            direction = pygame.Vector2(caster.recent_move_dir) if caster.recent_move_dir.length_squared() > 0.01 else pygame.Vector2(1, 0)
        direction = direction.normalize()
        add_design_effect(
            game_state,
            DesignEffect(
                "pierce_ray",
                caster,
                pygame.Vector2(caster.pos),
                lifetime=RAY_DURATION,
                radius=RAY_WIDTH / 2.0,
                direction=pygame.Vector2(direction),
                dps=RAY_DPS,
                resist_step=RAY_RESIST_STEP,
                turn_speed=RAY_TURN_SPEED,
            ),
        )
        caster.design_ray_channel_timer = RAY_DURATION
        game_state["beam_events"].append(BeamEvent(caster.pos, caster.pos + direction * 1200, RAY_COLOR))
    elif token == "phantom_lancer_throw":
        target = select_nearest_enemy(caster, game_state["characters"])
        direction = caster.recent_move_dir if caster.recent_move_dir.length_squared() > 0 else pygame.Vector2(1, 0)
        if target is not None:
            offset = target.pos - caster.pos
            if offset.length_squared() > 0:
                direction = offset.normalize()
                target.take_damage(30.0, source=caster, damage_type="design_physical_spear_throw", game_state=game_state)
                target.apply_slow(0.3, 2.0)
                spawn_attack_impact(game_state, target.pos, (86, 224, 232), radius=12, thickness=2, burst_count=8)
        if direction.length_squared() == 0:
            direction = pygame.Vector2(1, 0)
        landing_pos = caster.pos + direction * 120.0
        landing_pos.x = clamp(landing_pos.x, ARENA_RECT.left + 12, ARENA_RECT.right - 12)
        landing_pos.y = clamp(landing_pos.y, ARENA_RECT.top + 12, ARENA_RECT.bottom - 12)
        game_state["beam_events"].append(BeamEvent(caster.pos, landing_pos, (86, 224, 232)))
        spawn_attack_impact(game_state, landing_pos, (86, 224, 232), radius=10, thickness=2, burst_count=6)
        # 冷锋枪插地实体：这是技能自带的实体长枪（有绘制、可拾取、5 秒后消失），
        # 不受「定时武器掉落」开关限制——关掉定时掉落时冷锋枪实体依然存在
        game_state["weapon_orbs"].append(WeaponOrb("ColdSpear", landing_pos, lifetime=PHANTOM_LANCER_SPEAR_LIFETIME))
        caster.phantom_lancer_throw_speed_timer = PHANTOM_LANCER_THROW_SPEED_DURATION
        caster.phantom_lancer_spear_hunt_timer = PHANTOM_LANCER_SPEAR_HUNT_DURATION
    elif token == "soul_arbiter_bond":
        if float(getattr(caster, "mp", 0.0)) + 1e-6 < SOUL_ARBITER_ACTIVE_MP_COST:
            return False
        purge_damage = (
            SOUL_ARBITER_ACTIVE_BASE_DAMAGE
            + caster.get_current_basic_damage() * SOUL_ARBITER_ACTIVE_ATTACK_RATIO
        )
        for enemy in enemies:
            if (
                (enemy.pos - caster.pos).length()
                <= SOUL_ARBITER_ACTIVE_RADIUS + getattr(enemy, "radius", 0)
            ):
                enemy.take_damage(
                    purge_damage, source=caster,
                    damage_type="design_spell_soul_purge",
                    game_state=game_state,
                )
        caster.soul_arbiter_hunt_timer = SOUL_ARBITER_HUNT_DURATION
    elif token == "element_switch":
        caster.elementalist_switch_mode()
        impact_target = select_nearest_enemy(caster, game_state["characters"])
        if impact_target is not None:
            caster.apply_elementalist_impact(impact_target, game_state)
    elif token == "mimic":
        copied = game_state.get("last_design_skill_token")
        if copied and copied != "mimic":
            cast_design_skill(caster, game_state, copied)
    elif token == "grave_swamp":
        caster.use_gravekeeper_skill(game_state)
    elif token == "guardian_force":
        caster.use_sentinel_guard(game_state)
    elif token == "eagle_eye":
        caster.design_sentinel_lock = True
    elif token == "joker_box":
        caster.use_joker_box(game_state)
    elif token == "mortar_barrage":
        caster.apply_root(GRENADIER_BARRAGE_DURATION)
        eligible_targets = [
            unit for unit in get_targetables(game_state)
            if getattr(unit, "alive", False)
            and getattr(unit, "owner_id", None) != caster.owner_id
            and (unit.pos - caster.pos).length()
            <= GRENADIER_BARRAGE_RANGE + getattr(unit, "radius", 0.0)
        ]
        if eligible_targets:
            shell_damage = (
                GRENADIER_SHELL_BASE_DAMAGE
                + caster.get_current_basic_damage() * GRENADIER_SHELL_ATTACK_RATIO
            )
            for index in range(GRENADIER_BARRAGE_SHELLS):
                target = random.choice(eligible_targets)
                launch_delay = index * GRENADIER_SHELL_LAUNCH_SPACING
                add_design_effect(
                    game_state,
                    DesignEffect(
                        "grenadier_shell",
                        caster,
                        pygame.Vector2(caster.pos),
                        radius=10.0,
                        lifetime=launch_delay + GRENADIER_SHELL_FLIGHT_TIME,
                        start_pos=pygame.Vector2(caster.pos),
                        target_id=id(target),
                        target_pos=pygame.Vector2(target.pos),
                        launch_delay=launch_delay,
                        flight_time=GRENADIER_SHELL_FLIGHT_TIME,
                        damage=shell_damage,
                        damage_type="design_physical_mortar_shell",
                    ),
                )
    elif token == "fate_link":
        caster.begin_weaver_fate_chant(game_state)
    elif token == "dice_roll":
        caster.resolve_gambler_dice(game_state)
    elif token == "black_hole":
        caster.begin_voidwalker_black_hole(game_state)
    elif token == "arrow_rain":
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is None:
            return False
        # 猎影锁魂：后跳 30 + 自身叠满 3 层印记 + 锁定/减速 + 1 支大箭
        away = caster.pos - target.pos
        if away.length_squared() == 0:
            away = random_unit_vector()
        away = away.normalize()
        caster.pos += away * RANGER_DASH_DISTANCE
        caster.pos.x = clamp(caster.pos.x, ARENA_RECT.left + caster.radius, ARENA_RECT.right - caster.radius)
        caster.pos.y = clamp(caster.pos.y, ARENA_RECT.top + caster.radius, ARENA_RECT.bottom - caster.radius)
        caster.design_ranger_speed_timer = max(caster.design_ranger_speed_timer, RANGER_DASH_SPEED_DURATION)
        caster.design_ranger_mark = RANGER_MARK_MAX
        target.apply_slow(0.4, 2.0)
        caster.design_ranger_lock_target_id = target.id
        caster.design_ranger_lock_timer = RANGER_LOCK_DURATION
        aim = target.pos - caster.pos
        if aim.length_squared() == 0:
            aim = random_unit_vector()
        aim = aim.normalize()
        arrow_damage = (
            RANGER_BIG_ARROW_BASE
            + caster.get_current_basic_damage() * RANGER_BIG_ARROW_ATTACK_RATIO
        )
        crit = random.random() < caster.ranger_crit_chance()
        if crit:
            arrow_damage *= RANGER_CRIT_MULTIPLIER

        def ranger_big_arrow_on_hit(proj, hit_target, dealt, hgs, _crit=crit):
            if dealt > 0 and _crit:
                caster.design_ranger_mark = 0

        spawn_design_projectile(
            caster,
            game_state,
            aim,
            arrow_damage,
            "design_physical_ranger_big_arrow",
            RANGER_BIG_ARROW_COLOR,
            max_range=1200.0,
            visual_shape="crescent",
            visual_radius=9.0,
            on_hit=ranger_big_arrow_on_hit,
        )
        return True
    elif token == "stone_skin":
        caster.clear_negative_states()
        armor_layers = max(0, int(getattr(caster, "design_golem_armor_stacks", 0)))
        caster.heal(armor_layers * GOLEM_SKILL_HEAL_PER_ARMOR)
        caster.control_immunity_timer = GOLEM_SKILL_IMMUNITY_DURATION
        spawn_attack_impact(
            game_state, caster.pos, GOLEM_ARMOR_COLOR,
            radius=26, thickness=3, burst_count=14,
        )
    elif token == "swallow_return":
        # 燕返：前方半径 100、45° 扇形拔刀斩，摧毁弹丸并命中回血
        if getattr(caster, "recent_move_dir", pygame.Vector2()).length_squared() > 0:
            direction = pygame.Vector2(caster.recent_move_dir).normalize()
        else:
            face_rad = math.radians(getattr(caster, "facing_angle", 0.0))
            direction = pygame.Vector2(math.cos(face_rad), math.sin(face_rad))
            if direction.length_squared() <= 0:
                direction = pygame.Vector2(1.0, 0.0)
        slash_damage = (
            RONIN_SWALLOW_BASE_DAMAGE
            + caster.get_current_basic_damage() * RONIN_SWALLOW_ATTACK_RATIO
        )
        targets = collect_targets_in_cone(
            caster.pos, direction, RONIN_SWALLOW_RADIUS,
            RONIN_SWALLOW_HALF_ANGLE, caster.owner_id, game_state,
        )
        hits = 0
        for enemy in targets:
            dealt = enemy.take_damage(
                slash_damage, source=caster,
                damage_type="design_physical_swallow", game_state=game_state,
            )
            if dealt > 0:
                hits += 1
        half_cos = math.cos(math.radians(RONIN_SWALLOW_HALF_ANGLE))
        for projectile in game_state.get("projectiles", []):
            if not projectile.alive or projectile.owner_id == caster.owner_id:
                continue
            offset = projectile.pos - caster.pos
            distance = offset.length()
            if distance > RONIN_SWALLOW_RADIUS + getattr(projectile, "radius", 0.0):
                continue
            if distance > 0 and offset.normalize().dot(direction) < half_cos:
                continue
            projectile.alive = False
        if hits > 0:
            caster.heal(caster.max_hp * RONIN_SWALLOW_HEAL_RATIO * hits)
        add_design_effect(
            game_state,
            DesignEffect(
                "ronin_swallow",
                caster,
                pygame.Vector2(caster.pos),
                radius=RONIN_SWALLOW_RADIUS,
                direction=direction,
                lifetime=0.22,
                color=RONIN_SWALLOW_COLOR,
            ),
        )
        return True
    elif token == "frost_burst":
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is not None:
            frost_damage = (
                LICH_FROST_BURST_BASE
                + caster.get_current_basic_damage() * LICH_FROST_BURST_ATTACK_RATIO
            )
            target.take_damage(
                frost_damage, source=caster,
                damage_type="design_spell_frostburst", game_state=game_state,
            )
            target.apply_freeze(LICH_FROST_BURST_FREEZE)
            game_state["beam_events"].append(BeamEvent(caster.pos, target.pos, LICH_ICE_COLOR))
            spawn_attack_impact(
                game_state, target.pos, LICH_ICE_COLOR,
                radius=16, thickness=3, burst_count=10,
            )
        # 使 1 位深度冰冻状态的队友获得【解冻】
        deep_frozen_allies = [
            unit for unit in game_state.get("characters", [])
            if unit is not caster
            and getattr(unit, "alive", False)
            and unit.owner_id == caster.owner_id
            and getattr(unit, "design_lich_deep_frozen", False)
        ]
        if deep_frozen_allies:
            thaw_target = min(
                deep_frozen_allies,
                key=lambda unit: (unit.pos - caster.pos).length_squared(),
            )
            thaw_target.release_lich_deep_freeze(game_state)
    elif token == "guillotine":
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is not None:
            guillotine_damage = (
                GUILLOTINE_BASE_DAMAGE
                + caster.get_current_basic_damage() * GUILLOTINE_ATTACK_RATIO
            )
            if target.hp > 0 and target.hp < target.max_hp * GUILLOTINE_LOW_HP_THRESHOLD:
                guillotine_damage *= GUILLOTINE_LOW_HP_DAMAGE_MULT
            target.take_damage(guillotine_damage, source=caster, damage_type="true_design_guillotine", game_state=game_state)
            call_target_method(target, "apply_bleed", GUILLOTINE_BLEED_STACKS)
            spawn_attack_impact(
                game_state, target.pos, EXECUTIONER_COLOR,
                radius=22, thickness=3, burst_count=12,
            )
    elif token == "deep_sleep":
        target = select_highest_hp_enemy(caster, game_state["characters"])
        if target is not None:
            target.apply_sleep(DREAMWEAVER_SLEEP_DURATION)
            if game_state is not None:
                spawn_damage_text(
                    game_state, target, 0.0, text="深度睡眠",
                    color=DREAMWEAVER_SLEEP_COLOR,
                )
                spawn_attack_impact(
                    game_state, target.pos, DREAMWEAVER_SLEEP_COLOR,
                    radius=20, thickness=2, burst_count=10,
                )
    elif token == "drone":
        for existing_drone in list(game_state.get("design_summons", [])):
            if (
                existing_drone.alive
                and existing_drone.summon_type == "drone"
                and existing_drone.owner_id == caster.owner_id
            ):
                existing_drone.alive = False
                existing_drone.notify_character_death(game_state)
        spawn_pos = caster.pos + pygame.Vector2(MECHANIST_DRONE_FOLLOW_OFFSET)
        game_state["design_summons"].append(DesignSummon(caster, "drone", spawn_pos))
    elif token == "blood_contract":
        hp_cost = min(50.0, max(0.0, caster.hp - 1.0))
        if hp_cost > 0:
            caster.take_damage(hp_cost, source=caster, damage_type="true_design_blood_contract", game_state=game_state)
        direction = caster.recent_move_dir if caster.recent_move_dir.length_squared() > 0 else random_unit_vector()
        direction = direction.normalize()
        beam_end = caster.pos + direction * 150.0
        game_state["beam_events"].append(BeamEvent(caster.pos, beam_end, (214, 72, 72)))
        for enemy in enemies:
            if distance_point_to_segment(enemy.pos, caster.pos, beam_end) <= enemy.radius + 18:
                enemy.take_damage(hp_cost, source=caster, damage_type="true_design_blood_contract_hit", game_state=game_state)
                if isinstance(enemy, Character):
                    enemy.apply_silence(2.0)
    elif token == "one_inch_punch":
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is not None:
            # 67 武神【寸劲】：400% 攻击力物理伤害；闪避蓄力只作用于下一次普攻，
            # 施放寸劲时暂不读取、也不消耗蓄力倍率
            saved_counter_multiplier = caster.design_crit_multiplier
            caster.design_crit_multiplier = 1.0
            punch_attack = caster.get_current_basic_damage()
            caster.design_crit_multiplier = saved_counter_multiplier
            punch_damage = punch_attack * MARTIAL_PUNCH_ATTACK_RATIO
            target.take_damage(punch_damage, source=caster, damage_type="design_physical_punch", game_state=game_state)
            target.apply_knockback(target.pos - caster.pos, MARTIAL_PUNCH_KNOCKBACK)
            target.apply_stun(MARTIAL_PUNCH_STUN)
            spawn_attack_impact(
                game_state, target.pos, MARTIAL_COUNTER_COLOR,
                radius=18, thickness=3, burst_count=10,
            )
    elif token == "web_bind":
        # 68 蛛后【蛛网束缚】：以最近敌人为中心，半径 100 内所有敌人受伤 + 减速 + 禁技
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is not None:
            web_damage = (
                ARACHNID_WEB_BASE_DAMAGE
                + caster.get_current_basic_damage() * ARACHNID_WEB_ATTACK_RATIO
            )
            for enemy in get_targetables(game_state):
                if not enemy.alive or enemy.owner_id == caster.owner_id:
                    continue
                if (enemy.pos - target.pos).length() > ARACHNID_WEB_RADIUS + getattr(enemy, "radius", 0.0):
                    continue
                enemy.take_damage(web_damage, source=caster, damage_type="design_spell_web", game_state=game_state)
                if hasattr(enemy, "apply_slow"):
                    enemy.apply_slow(ARACHNID_WEB_SLOW, ARACHNID_WEB_SLOW_DURATION)
                if hasattr(enemy, "apply_silence"):
                    enemy.apply_silence(ARACHNID_WEB_SILENCE)
                spawn_attack_impact(game_state, enemy.pos, (186, 148, 226), radius=14, thickness=2, burst_count=8)
    elif token == "taunt_roar":
        # 69 铁卫【挑衅怒吼】：锁定自身 + 80% 减伤，持续 3 秒
        caster.design_fortress_timer = max(caster.design_fortress_timer, IRONCLAD_TAUNT_DURATION)
        caster.design_damage_reduction = max(
            caster.design_damage_reduction, IRONCLAD_TAUNT_DAMAGE_REDUCTION
        )
        caster.design_taunt_timer = max(caster.design_taunt_timer, IRONCLAD_TAUNT_DURATION)
        for enemy in enemies:
            if isinstance(enemy, Character) and (enemy.pos - caster.pos).length() <= IRONCLAD_TAUNT_RADIUS + enemy.radius:
                enemy.design_taunt_timer = max(enemy.design_taunt_timer, IRONCLAD_TAUNT_DURATION)
                enemy.design_taunt_owner_id = caster.owner_id
                enemy.design_taunt_target_id = caster.id
        spawn_attack_impact(
            game_state, caster.pos, (214, 176, 96),
            radius=30, thickness=3, burst_count=16,
        )
    elif token == "monsoon":
        game_state["global_rain_timer"] = DESIGN_RAIN_DURATION
        game_state["global_rain_owner"] = caster.owner_id
        game_state["global_rain_tick"] = 0.0
        game_state["global_rain_damage"] = (
            caster.get_current_basic_damage() * DESIGN_RAIN_ATTACK_RATIO
        )
    elif token == "hex_blast":
        # 164 罪业术士【混沌轰击】：10% 概率误伤队友，误伤致死则进入癫狂
        dealt = caster.hex_blast(game_state)
        if dealt <= 0 and not caster.design_hex_stain:
            return False
    elif token == "triad_detonate":
        # 163 三相咒士【三相引爆】：MP满100清零；对最近敌方目标补各2层后引爆；无目标也清空
        if caster.mp + 1e-6 < TRIAD_CHARGE_MAX:
            return False
        caster.mp = 0.0
        candidates = [
            unit for unit in get_targetables(game_state)
            if getattr(unit, "alive", False) and unit.owner_id != caster.owner_id
        ]
        if not candidates:
            return True
        target = min(candidates, key=lambda unit: (unit.pos - caster.pos).length_squared())
        caster.triad_detonate(target, game_state)
    elif token == "yearn_guard":
        # 166 萦念祭司【万念守护】：MP满100清空；全体治疗+虚念+5秒守心强化
        if caster.mp + 1e-6 < YEARN_CHARGE_MAX:
            return False
        caster.mp = 0.0
        caster.yearn_active_guard(game_state)
        spawn_attack_impact(
            game_state, caster.pos, YEARN_COLOR,
            radius=34, thickness=3, burst_count=18,
        )
    elif token == "cover_barrage":
        # 162 协同射手【全弹协同】：满充能100清零；全场存活敌方各1发追击；无敌人也清空
        if caster.mp + 1e-6 < COVER_CHARGE_MAX:
            return False
        caster.mp = 0.0
        targets = [unit for unit in get_targetables(game_state) if getattr(unit, "alive", False) and unit.owner_id != caster.owner_id]
        for unit in targets:
            caster.cover_chase(unit, game_state)
    elif token == "puppet_boost":
        # 161 傀儡祭司：满充能100；有偶→全偶基础属性加法+5%；无偶→召唤(50+攻击)%基础尸偶
        if caster.mp + 1e-6 < PUPPET_CHARGE_MAX:
            return False
        caster.mp = 0.0
        living = caster.puppet_count(game_state)
        if living <= 0:
            caster.spawn_self_puppet(game_state)
            spawn_attack_impact(game_state, caster.pos, PUPPET_COLOR, radius=18, thickness=3, burst_count=12)
        else:
            caster.puppet_boost_all(game_state)
            for unit in game_state.get("design_summons", []):
                if getattr(unit, "summon_type", "") == "puppet" and getattr(unit, "alive", False) and getattr(unit, "owner_id", None) == caster.owner_id:
                    spawn_attack_impact(game_state, unit.pos, PUPPET_COLOR, radius=16, thickness=2, burst_count=10)
    elif token == "earth_sunder":
        # 160 地脉守望【大地崩裂】：满充能100；半径150伤害+眩晕1秒；6秒引动并重置震荡计时
        if caster.mp + 1e-6 < LEY_CHARGE_MAX:
            return False
        caster.mp = 0.0
        sunder_damage = float(
            math.floor(
                float(caster.base_attack_damage) * LEY_SUNDER_ATTACK_RATIO + 1e-9
            )
        )
        for unit in get_targetables(game_state):
            if not unit.alive or unit.owner_id == caster.owner_id:
                continue
            if (unit.pos - caster.pos).length() > LEY_SUNDER_RADIUS:
                continue
            unit.take_damage(sunder_damage, source=caster, damage_type="design_physical_ley_sunder", game_state=game_state)
            if hasattr(unit, "apply_stun"):
                unit.apply_stun(LEY_SUNDER_STUN)
        caster.design_ley_empower = LEY_EMPOWER_DURATION
        # 主动释放后立即重置地脉震荡计时：引动期间下一跳间隔为1.5秒
        caster.design_ley_quake_timer = LEY_EMPOWER_INTERVAL
        spawn_attack_impact(game_state, caster.pos, LEY_COLOR, radius=LEY_SUNDER_RADIUS, thickness=6, burst_count=28)
        game_state["shake_timer"] = max(game_state.get("shake_timer", 0.0), 0.2)
        game_state["shake_magnitude"] = max(game_state.get("shake_magnitude", 0.0), 7.0)
    elif token == "needle_bomb":
        # 159 针刺游骑【溯伤炸弹】：满充能100且最近敌方英雄存在；投置后清零
        if caster.mp + 1e-6 < NEEDLE_CHARGE_MAX:
            return False
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is None:
            return False
        if not caster.needle_place_bomb(target):
            return False
        caster.mp = 0.0
        spawn_attack_impact(game_state, target.pos, NEEDLE_COLOR, radius=18, thickness=3, burst_count=10)
    elif token == "scattergunner_blast":
        # 158 破片枪手【全弹倾泻】：满充能且弹匣≥1；打光剩余子弹（每发200%），之后9秒装填
        if caster.mp + 1e-6 < SCATTER_CHARGE_MAX:
            return False
        if caster.design_scatter_reload > 0 or caster.design_scatter_shells <= 0:
            return False
        caster.mp = 0.0
        caster.design_scatter_blast_left = caster.design_scatter_shells
        caster.design_scatter_blast_timer = 0.0
        caster.design_scatter_shells = 0
        spawn_attack_impact(game_state, caster.pos, SCATTER_COLOR, radius=24, thickness=3, burst_count=14)
    elif token == "ammo_support":
        # 157 弹药中继师【弹幕支援】：装填 5 发支援弹并进入装填期（攻速 6 秒、不获得 MP）
        if caster.mp + 1e-6 < AMMO_CHARGE_MAX:
            return False
        caster.mp = 0.0
        caster.begin_ammo_support()
        spawn_attack_impact(game_state, caster.pos, AMMO_COLOR, radius=28, thickness=3, burst_count=16)
    elif token == "break_mark":
        # 156 破军剑客【破绽印记】：满充能释放；未带破者各受165%法伤并+1层；全带则层数最低者+1层
        if caster.mp + 1e-6 < BREAKPOINT_CHARGE_MAX:
            return False
        caster.mp = 0.0
        spawn_attack_impact(
            game_state, caster.pos, BREAK_COLOR,
            radius=60, thickness=3, burst_count=20,
        )
        candidates = [
            unit
            for unit in get_targetables(game_state)
            if unit.alive and unit.owner_id != caster.owner_id
        ]
        if not candidates:
            return True
        skill_damage = float(
            math.floor(
                float(caster.base_attack_damage) * BREAK_SKILL_ATTACK_RATIO + 1e-9
            )
        )
        unmarked = [unit for unit in candidates if int(getattr(unit, "design_break_mark", 0)) <= 0]
        if unmarked:
            for unit in unmarked:
                unit.take_damage(skill_damage, source=caster, damage_type="design_spell_break_mark", game_state=game_state)
                caster.apply_break_mark(unit, 1, game_state)
        else:
            lowest = min(
                candidates,
                key=lambda unit: (
                    int(getattr(unit, "design_break_mark", 0)),
                    unit.hp / max(1.0, unit.max_hp),
                    (unit.pos - caster.pos).length_squared(),
                ),
            )
            lowest.take_damage(skill_damage, source=caster, damage_type="design_spell_break_mark", game_state=game_state)
            caster.apply_break_mark(lowest, 1, game_state)
    elif token == "frost_coffin":
        # 155 霜棺巫师【冰封棺椁】：90 法伤 + 叠寒霜；寒霜 ≥3 层则冻结 3 秒并附加冰棺
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is None:
            return False
        stacks_before = int(getattr(target, "design_frost_chill", 0))
        dealt = target.take_damage(FROST_COFFIN_DAMAGE, source=caster, damage_type="design_spell_frost_coffin", game_state=game_state)
        spawn_attack_impact(game_state, target.pos, FROST_COLOR, radius=16, thickness=3, burst_count=12)
        if isinstance(target, Character):
            caster.apply_frost_chill(target, 1, game_state)
            if stacks_before >= FROST_COFFIN_MIN_STACKS:
                caster.begin_frost_coffin(target, stacks_before, game_state)
    elif token == "snowball":
        # 154 雪球术士【雪球弹射】：首弹 60，至多再弹 4 次（每次 ×0.9），每次命中叠 1 层霜标
        # 场上只有 1 名敌人时不弹射，改为直接给该敌人 2 层霜标
        enemies = [unit for unit in get_targetables(game_state) if unit.alive and unit.owner_id != caster.owner_id]
        if not enemies:
            return False
        nearest = min(enemies, key=lambda unit: (unit.pos - caster.pos).length_squared())
        only_one = len([unit for unit in enemies if isinstance(unit, Character)]) == 1
        caster.begin_snowball(game_state)
        caster.design_snow_bounce_last_pos = pygame.Vector2(caster.pos)
        dealt = nearest.take_damage(SNOWBALL_FIRST_DAMAGE, source=caster, damage_type="design_spell_snowball", game_state=game_state)
        game_state["beam_events"].append(BeamEvent(caster.pos, nearest.pos, SNOW_COLOR))
        spawn_attack_impact(game_state, nearest.pos, SNOW_COLOR, radius=14, thickness=2, burst_count=10)
        caster.design_snow_bounce_last_pos = pygame.Vector2(nearest.pos)
        caster.design_snow_bounce_power = SNOWBALL_FIRST_DAMAGE * SNOWBALL_DECAY
        caster.design_snow_bounce_left = SNOWBALL_BOUNCES - 1
        caster.design_snow_bounce_timer = SNOWBALL_SEGMENT_TIME
        caster.design_snow_bounce_hit_ids = [id(nearest)]
        if isinstance(nearest, Character) and dealt > 0:
            if only_one:
                # 只有一个敌人：不弹射，但给予 2 层霜标
                caster.apply_snow_mark(nearest, SNOWBALL_SINGLE_ENEMY_STACKS, game_state)
                caster.design_snow_bounce_left = 0
            else:
                caster.apply_snow_mark(nearest, 1, game_state)
    elif token == "battle_stance":
        # 153 圣拳战医【圣战姿态】：MP满且战伤≥30才能开启；释放清空MP
        if caster.mp + 1e-6 < MEDIC_CHARGE_MAX:
            return False
        if caster.design_medic_warwound < MEDIC_STANCE_MIN_WARWOUND:
            return False
        caster.mp = 0.0
        caster.begin_medic_stance()
        spawn_attack_impact(game_state, caster.pos, MEDIC_COLOR_DEEP, radius=36, thickness=4, burst_count=18)
        game_state["shake_timer"] = max(game_state.get("shake_timer", 0.0), 0.08)
    elif token == "rampart_throw":
        # 152 碎墙力士【撞墙摔】：抓住半径 60 内生命比例最低的敌人，蓄力 0.35 秒后掷向最远的墙
        if caster.mp + 1e-6 < RAMPART_CHARGE_MAX:
            return False
        grab_candidates = [
            unit
            for unit in get_targetables(game_state)
            if unit.alive
            and unit.owner_id != caster.owner_id
            and isinstance(unit, Character)
            and not getattr(unit, "design_rampart_held", False)
            and (unit.pos - caster.pos).length() <= RAMPART_GRAB_RADIUS
        ]
        if not grab_candidates:
            return False  # 无目标：不消耗充能
        grab_target = min(
            grab_candidates,
            key=lambda unit: (unit.hp / max(1.0, unit.max_hp), (unit.pos - caster.pos).length_squared()),
        )
        caster.mp = 0.0
        caster.begin_rampart_charge(grab_target)
        spawn_attack_impact(game_state, grab_target.pos, RAMPART_COLOR, radius=18, thickness=3, burst_count=10)
    elif token == "star_pierce":
        # 151 星痕突骑【五芒穿刺】：锁定最近敌人为星心，5 个方向依次穿刺，最后星心爆炸
        if caster.mp + 1e-6 < caster.max_mp:
            return False
        pierce_target = select_nearest_enemy(caster, game_state["characters"])
        if pierce_target is None:
            return False
        caster.mp = 0.0
        caster.begin_star_pierce(pierce_target.pos)
        spawn_attack_impact(game_state, pierce_target.pos, STAR_PIERCER_COLOR, radius=24, thickness=3, burst_count=14)
    elif token == "voltaic_ring":
        # 150 电弧织者【电能环】：原地展开半径 200 跟随自身的电能环（无位移）
        # 每秒 40 法术伤害 + 偷 3 MP + 减速 25%；同一敌人累计被命中 4 次 → 击晕 + 【电流】
        if caster.mp + 1e-6 < ARC_CHARGE_MAX:
            return False
        caster.mp = 0.0
        caster.begin_voltaic_ring()
        spawn_attack_impact(game_state, caster.pos, ARC_COLOR, radius=ARC_RING_RADIUS, thickness=3, burst_count=18)
        game_state["beam_events"].append(BeamEvent(caster.pos, caster.pos + pygame.Vector2(1, 0), ARC_COLOR_DEEP))
    elif token == "resonance_drain":
        # 149 共鸣咏者【共命汲取】：半径 30 内抽敌 5% 最大生命（真伤+减速）、抽友 5%（不致死）；
        # 抽取总量 ×150% 转真盾（上限 60% 最大生命），并把抽取量的 50% 均分返还给被抽取的友方
        if caster.mp + 1e-6 < RESONANCE_CHARGE_MAX:
            return False
        caster.mp = 0.0
        center = pygame.Vector2(caster.pos)
        drained_total = 0.0
        drained_allies = []
        caster.design_resonance_drain_timer = 0.85
        for unit in get_targetables(game_state):
            if not unit.alive or unit is caster:
                continue
            if (unit.pos - center).length() > RESONANCE_DRAIN_RADIUS:
                continue
            if unit.owner_id == caster.owner_id:
                if not isinstance(unit, Character):
                    continue
                ally_amount = float(
                    math.floor(unit.max_hp * RESONANCE_DRAIN_RATIO + 1e-9)
                )
                floor_hp = unit.max_hp * RESONANCE_DRAIN_ALLY_FLOOR
                if unit.hp <= floor_hp + 1e-9:
                    continue
                ally_amount = float(
                    math.floor(
                        min(ally_amount, max(0.0, unit.hp - floor_hp))
                        + 1e-9
                    )
                )
                if ally_amount <= 0:
                    continue
                unit.hp = max(floor_hp, unit.hp - ally_amount)
                drained_total += ally_amount
                drained_allies.append(unit)
                game_state["beam_events"].append(BeamEvent(unit.pos, center, RESONANCE_COLOR))
            else:
                enemy_amount = float(
                    math.floor(unit.max_hp * RESONANCE_DRAIN_RATIO + 1e-9)
                )
                if enemy_amount <= 0:
                    continue
                unit.take_damage(
                    enemy_amount,
                    source=caster,
                    damage_type="true_resonance_drain",
                    game_state=game_state,
                    ignore_shields=True,
                    ignore_damage_reductions=True,
                    force_floor=True,
                )
                if hasattr(unit, "apply_slow"):
                    unit.apply_slow(RESONANCE_DRAIN_SLOW, RESONANCE_DRAIN_SLOW_DURATION)
                drained_total += enemy_amount
                game_state["beam_events"].append(BeamEvent(unit.pos, center, RESONANCE_COLOR_DEEP))
                spawn_attack_impact(game_state, unit.pos, RESONANCE_COLOR, radius=10, thickness=2, burst_count=6)
        if drained_total > 0:
            shield_total = float(
                math.floor(
                    drained_total * RESONANCE_DRAIN_SHIELD_MULT + 1e-9
                )
            )
            shield_cap = float(
                math.floor(
                    caster.max_hp * RESONANCE_DRAIN_SHIELD_CAP + 1e-9
                )
            )
            shield_gain = max(
                0.0,
                min(
                    shield_total,
                    shield_cap - caster.design_resonance_shield_pool,
                ),
            )
            if shield_gain > 0:
                caster.resonance_add_shield(shield_gain, game_state)
            elif caster.design_resonance_shield_pool > 0:
                # 已到共鸣护盾上限或已有共鸣盾：刷新10秒持续时间
                caster.design_resonance_shield_timer = RESONANCE_SHIELD_LIFETIME
                caster.design_resonance_overheal_timer = RESONANCE_SHIELD_LIFETIME
            if drained_allies:
                refund_total = float(
                    math.floor(
                        drained_total * RESONANCE_DRAIN_REFUND_RATIO + 1e-9
                    )
                )
                refund = float(
                    math.floor(
                        refund_total / len(drained_allies) + 1e-9
                    )
                )
                for ally in drained_allies:
                    if ally.alive and refund > 0:
                        ally.resonance_add_shield(refund, game_state)
        if caster.design_resonance_shield_pool > 0:
            # 重复释放时刷新自身共鸣护盾的10秒消散计时
            caster.design_resonance_shield_timer = RESONANCE_SHIELD_LIFETIME
            caster.design_resonance_overheal_timer = RESONANCE_SHIELD_LIFETIME
        spawn_attack_impact(game_state, center, RESONANCE_COLOR, radius=RESONANCE_DRAIN_RADIUS, thickness=3, burst_count=22)
        spawn_attack_impact(game_state, center, RESONANCE_COLOR_DEEP, radius=RESONANCE_DRAIN_RADIUS + 10, thickness=2, burst_count=16)
        spawn_attack_impact(game_state, center, (255, 228, 150), radius=14, thickness=3, burst_count=10)
    elif token == "arc_blade":
        # 71 魔剑士【三相剑气】：穿透剑气，伤害 = 20 + 符文层数×6，属性跟随当前斩击属性
        # 宽度 50（命中半径 25）、射程 360
        if caster.recent_move_dir.length_squared() > 0:
            direction = pygame.Vector2(caster.recent_move_dir).normalize()
        else:
            aim_target = select_nearest_enemy(caster, game_state["characters"])
            if aim_target is not None and (aim_target.pos - caster.pos).length_squared() > 0:
                direction = (aim_target.pos - caster.pos).normalize()
            else:
                direction = random_unit_vector()
        sb_kind = caster.spellblade_current_kind()
        sb_color = SPELLBLADE_KIND_COLORS.get(sb_kind, SPELLBLADE_KIND_COLORS["spell"])
        sb_damage = (
            SPELLBLADE_BLADE_BASE + caster.design_spellblade_runes * SPELLBLADE_BLADE_PER_RUNE
        ) * caster.spellblade_kind_multiplier()
        sb_type = SPELLBLADE_KIND_DAMAGE_TYPES.get(sb_kind, "design_spell_spellblade_cycle")

        def arc_blade_extra(projectile, target, dealt, hit_game_state):
            if target is None or dealt <= 0:
                return
            caster.add_spellblade_rune(1, hit_game_state)
            spawn_attack_impact(hit_game_state, target.pos, sb_color, radius=12, thickness=2, burst_count=8)

        spawn_design_projectile(
            caster,
            game_state,
            direction,
            sb_damage,
            sb_type,
            sb_color,
            speed=320.0,
            max_range=SPELLBLADE_BLADE_RANGE,
            pierce=True,
            radius=SPELLBLADE_BLADE_WIDTH * 0.5,
            visual_radius=SPELLBLADE_BLADE_WIDTH * 0.5,
            visual_shape="crescent",
            on_hit=arc_blade_extra,
        )
    elif token == "soul_feast":
        drain_amount = (
            SOUL_EATER_FEAST_BASE_DRAIN
            + caster.max_hp * SOUL_EATER_FEAST_MAXHP_RATIO
        )
        drained_total = 0.0
        hits = 0
        for enemy in enemies:
            if not enemy.alive or enemy.owner_id == caster.owner_id:
                continue
            if (enemy.pos - caster.pos).length() > SOUL_EATER_FEAST_RADIUS + getattr(enemy, "radius", 0.0):
                continue
            dealt = enemy.take_damage(drain_amount, source=caster, damage_type="true_design_soul_feast", game_state=game_state)
            if dealt > 0:
                drained_total += dealt
                hits += 1
                game_state["beam_events"].append(BeamEvent(caster.pos, enemy.pos, SOUL_EATER_COLOR))
                spawn_attack_impact(
                    game_state, enemy.pos, SOUL_EATER_COLOR,
                    radius=14, thickness=2, burst_count=8,
                )
        if hits > 0:
            caster.max_hp += drained_total
            caster.heal(SOUL_EATER_FEAST_HEAL_PER_TARGET * hits)
            spawn_damage_text(
                game_state, caster, 0.0,
                text="灵魂吞噬 +%d" % round(drained_total),
                color=SOUL_EATER_COLOR,
            )
    elif token == "holy_pillar":
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is not None:
            pillar_dps = (
                caster.get_current_basic_damage() * ILLUMINATOR_PILLAR_DAMAGE_RATIO
            )
            add_design_effect(
                game_state,
                DesignEffect(
                    "pillar",
                    caster,
                    target.pos,
                    radius=ILLUMINATOR_PILLAR_RADIUS,
                    lifetime=ILLUMINATOR_PILLAR_DURATION,
                    dps=pillar_dps,
                    heal_ratio=ILLUMINATOR_PILLAR_HEAL_MAXHP_RATIO,
                    vs_soul_eater_mult=ILLUMINATOR_PILLAR_SOUL_EATER_MULT,
                ),
            )
    elif token == "broadside":
        # 幽灵船长【侧舷齐射】：召唤 1 艘海盗船；存活时再次施放为其 +100 生命
        existing_ship = None
        for summon in game_state.get("design_summons", []):
            if (
                getattr(summon, "alive", False)
                and getattr(summon, "summon_type", None) == "ghost_ship"
                and getattr(summon, "owner", None) is caster
            ):
                existing_ship = summon
                break
        if existing_ship is not None:
            existing_ship.max_hp += GHOST_SHIP_HP_GAIN
            existing_ship.hp = min(
                existing_ship.max_hp,
                existing_ship.hp + GHOST_SHIP_HP_GAIN,
            )
            spawn_damage_text(
                game_state, caster, 0.0,
                text="海盗船 +%d HP" % int(GHOST_SHIP_HP_GAIN),
                color=GHOST_SHIP_SUMMON_COLOR,
            )
            spawn_attack_impact(
                game_state, existing_ship.pos, GHOST_SHIP_SUMMON_COLOR,
                radius=26, thickness=3, burst_count=14,
            )
        else:
            aim_target = select_nearest_enemy(caster, game_state["characters"])
            if aim_target is not None:
                aim_offset = aim_target.pos - caster.pos
                if aim_offset.length_squared() > 0.001:
                    direction = aim_offset.normalize()
                else:
                    direction = caster.recent_move_dir if caster.recent_move_dir.length_squared() > 0 else pygame.Vector2(1.0, 0.0)
                    direction = pygame.Vector2(direction).normalize() if direction.length_squared() > 0 else pygame.Vector2(1.0, 0.0)
            else:
                direction = caster.recent_move_dir if caster.recent_move_dir.length_squared() > 0 else pygame.Vector2(1.0, 0.0)
                direction = pygame.Vector2(direction).normalize() if direction.length_squared() > 0 else pygame.Vector2(1.0, 0.0)
            ship_pos = pygame.Vector2(caster.pos) + direction * GHOST_SHIP_SUMMON_OFFSET
            ship_pos.x = clamp(
                ship_pos.x,
                ARENA_RECT.left + GHOST_SHIP_RADIUS,
                ARENA_RECT.right - GHOST_SHIP_RADIUS,
            )
            ship_pos.y = clamp(
                ship_pos.y,
                ARENA_RECT.top + GHOST_SHIP_RADIUS,
                ARENA_RECT.bottom - GHOST_SHIP_RADIUS,
            )
            ship = DesignSummon(caster, "ghost_ship", ship_pos)
            ship.ship_direction = pygame.Vector2(direction)
            game_state["design_summons"].append(ship)
            spawn_damage_text(
                game_state, caster, 0.0, text="海盗船",
                color=GHOST_SHIP_SUMMON_COLOR,
            )
            spawn_attack_impact(
                game_state, ship_pos, GHOST_SHIP_SUMMON_COLOR,
                radius=30, thickness=3, burst_count=16,
            )
    elif token == "gravity_field":
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is not None:
            channel_pos = pygame.Vector2(target.pos)
        else:
            direction = caster.recent_move_dir if caster.recent_move_dir.length_squared() > 0 else pygame.Vector2(1.0, 0.0)
            if direction.length_squared() <= 0:
                direction = pygame.Vector2(1.0, 0.0)
            channel_pos = caster.pos + direction.normalize() * 80.0
        caster.design_astral_channel_pending = True
        caster.design_astral_channel_timer = ASTRAL_GRAVITY_CHANNEL_TIME
        caster.design_astral_channel_pos = channel_pos
        spawn_damage_text(
            game_state, caster, 0.0, text="引力吟唱", color=ASTRAL_COLOR,
        )
        spawn_attack_impact(
            game_state, channel_pos, ASTRAL_COLOR,
            radius=18, thickness=2, burst_count=8,
        )
    elif token == "flying_swords":
        # 76 练气士【万剑归宗】：剑势无上限；< 10 点常态，≥ 10 点自动强化【澄心境】
        if caster.design_qi_chengxin_active:
            return False
        if caster.design_qi_sword_intent >= QI_CHENGXIN_THRESHOLD:
            over_threshold = max(
                0, int(caster.design_qi_sword_intent) - QI_CHENGXIN_THRESHOLD
            )
            caster.start_qi_chengxin(
                game_state,
                sword_count=QI_CHENGXIN_BASE_SWORDS + over_threshold,
            )
        else:
            weapon_points = (
                game_state.get("weapon_orbs", [])
                if game_state is not None
                else []
            )
            orb_count = QI_SWORD_MIN_COUNT + sum(
                1 for orb in weapon_points if getattr(orb, "alive", True)
            )
            target = select_nearest_enemy(caster, game_state["characters"])

            def qi_sword_on_hit(projectile, hit_target, dealt, hgs, _caster=caster):
                if dealt > 0 and getattr(_caster, "alive", False):
                    _caster.gain_qi_sword_intent(1, hgs)

            if target is not None:
                for _ in range(int(orb_count)):
                    caster.qi_spawn_flying_sword(
                        target,
                        QI_SWORD_DAMAGE,
                        "design_physical_qi_flying_sword",
                        game_state,
                        on_hit=qi_sword_on_hit,
                    )
            caster.gain_qi_sword_intent(QI_FLYING_SWORD_GAIN_AFTER, game_state)
    elif token in {"ding_feng_bo", "dingfengbo"}:
        caster.cast_qi_dingfeng(game_state)
    elif token in {"shadow_q", "shadow_blade_throw", "design_shadow_q"}:
        return caster.cast_shadow_q(game_state)
    elif token in {"shadow_e", "shadow_step", "design_shadow_e"}:
        return caster.cast_shadow_e(game_state)
    elif token == "shadow_waltz":
        return caster.cast_shadow_waltz(game_state)
    elif token == "hell_charge":
        attack_range = caster.get_current_attack_range()
        burn_targets = []
        for enemy in game_state["characters"]:
            if not enemy.alive or enemy.owner_id == caster.owner_id:
                continue
            distance_sq = (enemy.pos - caster.pos).length_squared()
            max_distance = attack_range + getattr(enemy, "radius", 0)
            if distance_sq <= max_distance * max_distance:
                burn_targets.append((distance_sq, enemy))
        burn_targets.sort(key=lambda item: item[0])
        ring_attack = float(caster.get_current_basic_damage())
        ring_hp_percent = (
            HELLBRINGER_RING_BASE_PERCENT
            + ring_attack * HELLBRINGER_RING_ATTACK_PERCENT_PER_POINT
        )
        for _, target in burn_targets[:3]:
            call_target_method(target, "apply_hell_burn", HELLBRINGER_BURN_SKILL_STACKS, HELLBRINGER_BURN_DURATION, caster)
            # 命中处生成 2 秒固定火圈（不跟随目标移动）
            add_design_effect(
                game_state,
                DesignEffect(
                    "hell_ring",
                    caster,
                    pygame.Vector2(target.pos),
                    radius=HELLBRINGER_RING_RADIUS,
                    lifetime=HELLBRINGER_RING_LIFETIME,
                    tick_interval=HELLBRINGER_RING_TICK,
                    hp_percent=ring_hp_percent,
                    color=HELLBRINGER_RING_COLOR,
                ),
            )
    elif token == "bullet_storm":
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is not None:
            direction = target.pos - caster.pos
        else:
            direction = caster.recent_move_dir if caster.recent_move_dir.length_squared() > 0 else random_unit_vector()
        if direction.length_squared() == 0:
            direction = random_unit_vector()
        direction = direction.normalize()
        bullet_damage = (
            caster.get_current_basic_damage() * OUTLAW_BULLET_STORM_DAMAGE_RATIO
        )
        half_spread = OUTLAW_BULLET_STORM_SPREAD_DEG * 0.5
        for _ in range(OUTLAW_BULLET_STORM_COUNT):
            angle = random.uniform(-half_spread, half_spread)
            spawn_design_projectile(
                caster,
                game_state,
                direction.rotate(angle),
                bullet_damage,
                "design_physical_outlaw",
                (236, 198, 116),
                max_range=260.0,
            )
    elif token == "time_stop":
        game_state["global_time_stop_timer"] = DESIGN_TIMESTOP_DURATION
        game_state["global_time_stop_owner"] = caster.owner_id
    elif token == "matrix_collapse":
        # 81 造物主【矩力】：周围 50 距离内的造物撞向敌人，命中后摧毁
        caster.refresh_architect_constructs(game_state)
        constructs = [
            effect for effect in game_state["design_effects"]
            if getattr(effect, "alive", False)
            and getattr(effect, "effect_type", None) == "construct"
            and getattr(effect, "owner", None) is caster
            and (effect.pos - caster.pos).length() <= DESIGN_CONSTRUCT_CRASH_RANGE
        ]
        if constructs:
            attack_power = float(caster.get_current_basic_damage())
            crash_damage = (
                DESIGN_CONSTRUCT_CRASH_BASE_DAMAGE
                + attack_power * DESIGN_CONSTRUCT_CRASH_ATTACK_RATIO
            )
            for effect in constructs:
                enemies = [
                    target for target in get_targetables(game_state)
                    if getattr(target, "alive", False)
                    and target.owner_id != caster.owner_id
                ]
                if not enemies:
                    break
                target = min(
                    enemies,
                    key=lambda unit: (unit.pos - effect.pos).length_squared(),
                )
                impact_pos = pygame.Vector2(target.pos)
                effect.alive = False
                game_state["beam_events"].append(
                    BeamEvent(effect.pos, impact_pos, (248, 248, 252))
                )
                target.take_damage(
                    crash_damage,
                    source=caster,
                    damage_type="design_physical_construct",
                    game_state=game_state,
                )
                spawn_attack_impact(
                    game_state, impact_pos, (248, 248, 252),
                    radius=18, thickness=3, burst_count=12,
                )
                if getattr(target, "alive", False) and hasattr(target, "apply_stun"):
                    is_boss = False
                    boss_check = getattr(target, "is_campaign_boss", None)
                    if callable(boss_check):
                        try:
                            is_boss = bool(boss_check())
                        except Exception:
                            is_boss = False
                    if not is_boss:
                        is_boss = bool(getattr(target, "is_boss", False)) or str(
                            getattr(target, "job_name", "")
                        ).startswith("CampaignBoss_")
                    stun_duration = DESIGN_CONSTRUCT_CRASH_STUN
                    if is_boss:
                        stun_duration *= DESIGN_CONSTRUCT_CRASH_BOSS_STUN_MULT
                    target.apply_stun(stun_duration)
        caster.refresh_architect_constructs(game_state)
    elif token == "rend":
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is not None:
            rend_damage = (
                caster.get_current_basic_damage() * BLOODHUNTER_REND_ATTACK_RATIO
            )
            game_state["beam_events"].append(
                BeamEvent(caster.pos, target.pos, (220, 62, 72))
            )
            target.take_damage(
                rend_damage, source=caster,
                damage_type="design_physical_rend", game_state=game_state,
            )
            spawn_attack_impact(
                game_state, target.pos, (220, 62, 72),
                radius=16, thickness=3, burst_count=10,
            )
            if isinstance(target, Character):
                target.apply_bleed(BLOODHUNTER_REND_BLEED_STACKS)
                caster.bloodhunter_apply_scent_true_damage(target, game_state)
    elif token == "aurora_wall":
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is not None:
            direction = target.pos - caster.pos
        else:
            direction = caster.recent_move_dir if caster.recent_move_dir.length_squared() > 0 else random_unit_vector()
        if direction.length_squared() == 0:
            direction = random_unit_vector()
        direction = direction.normalize()
        wall_damage = caster.get_current_basic_damage() * AURORA_WALL_DAMAGE_RATIO
        add_design_effect(
            game_state,
            DesignEffect(
                "aurora",
                caster,
                caster.pos + direction * 24,
                radius=max(AURORA_WALL_WIDTH, AURORA_WALL_LENGTH) * 0.5,
                lifetime=AURORA_WALL_LIFETIME,
                damage=wall_damage,
                blind=AURORA_WALL_BLIND,
                width=AURORA_WALL_WIDTH,
                length=AURORA_WALL_LENGTH,
                direction=direction,
                velocity=direction * AURORA_WALL_SPEED,
            ),
        )
    elif token == "swarm_storm":
        swarm_damage = caster.get_current_basic_damage() * HIVE_SWARM_DAMAGE_RATIO
        for summon in game_state["design_summons"]:
            if summon.alive and summon.owner_id == caster.owner_id and summon.summon_type == "larva":
                summon.alive = False
                apply_aoe_damage(
                    summon.pos, HIVE_SWARM_RADIUS, swarm_damage,
                    caster.owner_id, game_state, source=caster,
                    damage_type="design_spell_larva_burst",
                )
    elif token == "sword_dash":
        corners = [
            pygame.Vector2(ARENA_RECT.left + caster.radius, ARENA_RECT.top + caster.radius),
            pygame.Vector2(ARENA_RECT.right - caster.radius, ARENA_RECT.top + caster.radius),
            pygame.Vector2(ARENA_RECT.left + caster.radius, ARENA_RECT.bottom - caster.radius),
            pygame.Vector2(ARENA_RECT.right - caster.radius, ARENA_RECT.bottom - caster.radius),
        ]
        corner = random.choice(corners)
        start_pos = pygame.Vector2(caster.pos)
        dash_direction = corner - start_pos
        if dash_direction.length_squared() > 0:
            dash_direction = dash_direction.normalize()
        else:
            dash_direction = pygame.Vector2(1.0, 0.0)
        dash_damage = caster.get_current_basic_damage() * SWORD_SPIRIT_DASH_RATIO
        add_design_effect(
            game_state,
            DesignEffect(
                "giant_sword",
                caster,
                start_pos,
                lifetime=SWORD_SPIRIT_GIANT_SWORD_DURATION,
                duration=SWORD_SPIRIT_GIANT_SWORD_DURATION,
                start=start_pos,
                end=corner,
                direction=dash_direction,
                length=SWORD_SPIRIT_GIANT_SWORD_LENGTH,
                width=SWORD_SPIRIT_GIANT_SWORD_WIDTH,
                color=SWORD_SPIRIT_COLOR,
            ),
        )
        game_state["beam_events"].append(BeamEvent(start_pos, corner, (250, 250, 255)))
        for enemy in enemies:
            if (distance_point_to_segment(enemy.pos, start_pos, corner)
                    <= enemy.radius + SWORD_SPIRIT_DASH_LINE_HALF_WIDTH):
                enemy.take_damage(
                    dash_damage, source=caster,
                    damage_type="design_physical_sword_dash",
                    game_state=game_state,
                )
        caster.pos = pygame.Vector2(corner)
        caster.update_rect()
    elif token == "chain_net":
        # 86 缚魂者【加印】：本场战斗所有敌人印记叠加上限 +2，可重复叠加
        caster.design_soulbinder_mark_cap_bonus = (
            int(getattr(caster, "design_soulbinder_mark_cap_bonus", 0))
            + SOULBINDER_MARK_CAP_GAIN
        )
        if game_state is not None:
            spawn_damage_text(
                game_state, caster, 0.0,
                text="印记上限+%d" % SOULBINDER_MARK_CAP_GAIN,
                color=SOULBINDER_COLOR,
            )
            spawn_attack_impact(
                game_state, caster.pos, SOULBINDER_COLOR,
                radius=24, thickness=3, burst_count=12,
            )
    elif token == "glacier_shock":
        add_design_effect(
            game_state,
            DesignEffect(
                "glacier_spikes",
                caster,
                pygame.Vector2(ARENA_RECT.center),
                lifetime=GLACIER_SHOCK_SPIKES_DURATION,
                duration=GLACIER_SHOCK_SPIKES_DURATION,
                pulses=GLACIER_SHOCK_HITS,
                seed=random.randint(1, 999999),
            ),
        )
        glacier_hit = (
            GLACIER_SHOCK_BASE_DAMAGE
            + caster.get_current_basic_damage() * GLACIER_SHOCK_ATTACK_RATIO
        )
        for enemy in enemies:
            if not getattr(enemy, "alive", False):
                continue
            velocity = getattr(enemy, "vel", None)
            if velocity is not None and velocity.length() > GLACIER_SHOCK_STATIONARY_SPEED:
                continue
            for _ in range(GLACIER_SHOCK_HITS):
                if not getattr(enemy, "alive", False):
                    break
                enemy.take_damage(
                    glacier_hit, source=caster,
                    damage_type="design_spell_glacier",
                    game_state=game_state,
                )
            spawn_attack_impact(
                game_state, enemy.pos, GLACIER_SHOCK_SPIKES_COLOR,
                radius=20, thickness=3, burst_count=12,
            )
    elif token == "powder_blast":
        if float(getattr(caster, "mp", 0.0)) + 1e-6 < POWDER_KEG_ACTIVE_MP_COST:
            return False
        caster.powder_keg_detonate(game_state)
    elif token == "infrasound":
        caster.design_acoustic_ring_hits.clear()
        wave_damage = (
            ACOUSTIC_WAVE_DAMAGE_BASE
            + caster.get_current_basic_damage() * ACOUSTIC_WAVE_DAMAGE_RATIO
        )
        for index in range(ACOUSTIC_WAVE_COUNT):
            is_last = index == ACOUSTIC_WAVE_COUNT - 1
            speed = ACOUSTIC_WAVE_LAST_SPEED if is_last else ACOUSTIC_WAVE_SPEED
            max_radius = (
                ACOUSTIC_WAVE_LAST_RADIUS if is_last else ACOUSTIC_WAVE_RADIUS
            )
            delay = ACOUSTIC_CAST_CHARGE + index * ACOUSTIC_WAVE_INTERVAL
            travel_time = max(
                0.01,
                (max_radius - ACOUSTIC_WAVE_START_RADIUS) / speed,
            )
            add_design_effect(
                game_state,
                DesignEffect(
                    "sound_ring",
                    caster,
                    caster.pos,
                    radius=ACOUSTIC_WAVE_START_RADIUS,
                    start_radius=ACOUSTIC_WAVE_START_RADIUS,
                    lifetime=delay + travel_time + 0.25,
                    delay=delay,
                    damage=wave_damage,
                    stun=ACOUSTIC_WAVE_STUN,
                    expand_speed=speed,
                    max_radius=max_radius,
                    thickness=14.0,
                    color=(250, 250, 255),
                ),
            )
    elif token == "thunder_breath":
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is None:
            return False
        if caster.thunder_enhance_timer > 0:
            # 第二形态：霹雳一闪·六连（用一次后变回常态）
            caster.thunder_enhance_timer = 0.0
            caster.design_untargetable_timer = max(caster.design_untargetable_timer, 1.0)
            dash_dir = target.pos - caster.pos
            if dash_dir.length_squared() > 0:
                dash_dir = dash_dir.normalize()
                caster.pos = target.pos - dash_dir * (target.radius + caster.radius + 6.0)
                caster.pos.x = clamp(caster.pos.x, ARENA_RECT.left + caster.radius, ARENA_RECT.right - caster.radius)
                caster.pos.y = clamp(caster.pos.y, ARENA_RECT.top + caster.radius, ARENA_RECT.bottom - caster.radius)
                caster.update_rect()
            game_state["beam_events"].append(BeamEvent(caster.pos, target.pos, THUNDER_COLOR))
            knock = target.pos - caster.pos
            if knock.length_squared() == 0:
                knock = random_unit_vector()
            target.apply_knockup(knock, THUNDER_SIX_KNOCKUP_DISTANCE, THUNDER_SIX_KNOCKUP_DURATION)
            six_first_damage = (
                caster.base_attack_damage
                * THUNDER_SIX_FIRST_ATTACK_RATIO
            )
            six_final_base = (
                caster.base_attack_damage
                * THUNDER_SIX_FINAL_ATTACK_RATIO
            )
            for _ in range(5):
                target.take_damage(six_first_damage, source=caster, damage_type="design_physical_thunder_six", game_state=game_state)
            for enemy in enemies:
                if enemy.alive and (enemy.pos - target.pos).length() <= THUNDER_SIX_FINAL_RADIUS + getattr(enemy, "radius", 0):
                    final_damage = six_final_base
                    if enemy is target:
                        final_damage += max(0.0, target.max_hp - target.hp) * THUNDER_SIX_EXECUTE_RATIO
                    enemy.take_damage(final_damage, source=caster, damage_type="design_physical_thunder_lightning", game_state=game_state)
            spawn_attack_impact(game_state, target.pos, THUNDER_COLOR, radius=THUNDER_SIX_FINAL_RADIUS, thickness=3, burst_count=20)
            return True
        # 第一形态：霹雳一闪（三段冲刺，命中叠雷印，满 4 层进入强化）
        caster.thunder_resist_timer = THUNDER_SLASH_RESIST_DURATION
        slash_dir = target.pos - caster.pos
        if slash_dir.length_squared() == 0:
            slash_dir = caster.recent_move_dir if caster.recent_move_dir.length_squared() > 0 else random_unit_vector()
        slash_dir = slash_dir.normalize()
        for segment_index in range(3):
            dash_distance = (
                THUNDER_SLASH_FIRST_DASH
                if segment_index == 0
                else THUNDER_SLASH_DASH
            )
            start = pygame.Vector2(caster.pos)
            end = caster.pos + slash_dir * dash_distance
            end.x = clamp(end.x, ARENA_RECT.left + caster.radius, ARENA_RECT.right - caster.radius)
            end.y = clamp(end.y, ARENA_RECT.top + caster.radius, ARENA_RECT.bottom - caster.radius)
            game_state["beam_events"].append(BeamEvent(start, end, THUNDER_COLOR))
            for enemy in enemies:
                if enemy.alive and distance_point_to_segment(enemy.pos, start, end) <= getattr(enemy, "radius", 0) + 16:
                    mark = min(THUNDER_MARK_MAX, int(getattr(enemy, "thunder_mark", 0)))
                    slash_damage = THUNDER_SLASH_DAMAGE * (1.0 + mark * THUNDER_SLASH_MARK_DAMAGE_BONUS)
                    enemy.take_damage(slash_damage, source=caster, damage_type="design_physical_thunder_slash", game_state=game_state)
                    if isinstance(enemy, Character):
                        caster.heal(THUNDER_SLASH_HEAL_CHAR)
                        caster.thunder_add_mark(enemy, game_state)
                    else:
                        caster.heal(THUNDER_SLASH_HEAL_PROP)
            caster.pos = end
            caster.update_rect()
        return True
    elif token == "grudge_ult":
    # 加倍奉还：最近敌人 20+1×攻击力 + 2流血 + 击退40，流血≥6时威力+20%
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is not None:
            ult_damage = (
                GRUDGE_ULT_DAMAGE_BASE
                + GRUDGE_ULT_ATTACK
                * caster.base_attack_damage
            )
            if int(getattr(target, "bleed_stacks", 0)) >= GRUDGE_ULT_BLEED_THRESHOLD:
                ult_damage *= 1.0 + GRUDGE_ULT_BLEED_BONUS
            target.take_damage(ult_damage, source=caster, damage_type="design_physical_grudge_ult", game_state=game_state)
            if isinstance(target, Character):
                target.apply_bleed(GRUDGE_ULT_BLEED)
                knock = target.pos - caster.pos
                if knock.length_squared() > 0:
                    target.apply_knockback(knock.normalize(), GRUDGE_ULT_KNOCKBACK)
            spawn_attack_impact(game_state, target.pos, GRUDGE_COLOR, radius=14, thickness=3, burst_count=12)
        return True
    elif token == "prelate_ult":
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is None:
            return False
        if caster.prelate_exe_charge > 0.0:
            return False
        if (
            caster.prelate_charge <= 0
            and caster.prelate_resentment >= PRELATE_CHARGE_PER
        ):
            caster.prelate_charge = min(
                PRELATE_CHARGE_MAX,
                caster.prelate_resentment // PRELATE_CHARGE_PER,
            )
        if caster.prelate_charge <= 0:
            return False
        caster.prelate_charge -= 1
        if caster.prelate_leavatin:
            # 即刻处刑：长姊+10%、燃烧+流血每2层+1%(≤40%)、前三段2×普攻、第四眩晕3s、第五蓄力3s
            bonus = 1.0 + (PRELATE_EXE_ELDER_BONUS if caster.prelate_elder_mark >= 1 else 0.0)
            burnbleed = int(getattr(target, "burn_stacks", 0)) + int(getattr(target, "bleed_stacks", 0))
            bonus += min(PRELATE_EXE_MAX_BONUS, (burnbleed // PRELATE_EXE_BURNBLEED_PER) * 0.01)
            first = PRELATE_EXE_ATTACK_MULT * caster.get_current_basic_damage() * bonus
            target.take_damage(first * PRELATE_EXE_FIRST_HITS, source=caster, damage_type="design_physical_prelate_exe", game_state=game_state)
            if isinstance(target, Character):
                target.apply_burn(PRELATE_EXE_BURN)
                target.apply_bleed(PRELATE_EXE_BLEED)
            target.take_damage(PRELATE_EXE_FOURTH_DAMAGE * bonus, source=caster, damage_type="design_physical_prelate_exe3", game_state=game_state)
            if isinstance(target, Character):
                target.apply_stun(PRELATE_EXE_STUN)
            caster.prelate_exe_bonus = bonus
            caster.prelate_exe_charge = PRELATE_EXE_CHARGE
            caster.prelate_exe_target_id = target.id
            caster.control_immunity_timer = max(
                caster.control_immunity_timer,
                PRELATE_EXE_CHARGE,
            )
        else:
            # 仇怨重踏：4 次攻击，每次 12 物理 + 1 流血
            for _ in range(PRELATE_ULT_HITS):
                target.take_damage(PRELATE_ULT_DAMAGE, source=caster, damage_type="design_physical_prelate_ult", game_state=game_state)
                if isinstance(target, Character):
                    target.apply_bleed(PRELATE_ULT_BLEED)
            caster.consume_prelate_resentment_for_skill()
            caster.maybe_prelate_unseal(game_state)
        return True
    elif token == "loyal_vanguard":
    # 忠义的证明：对最近敌人造成 40+2×攻击力 物理伤害并眩晕 3 秒
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is not None:
            ult_damage = (
                LOYAL_ULT_DAMAGE_BASE
                + LOYAL_ULT_ATTACK
                * caster.base_attack_damage
            )
            target.take_damage(ult_damage, source=caster, damage_type="design_physical_loyal_ult", game_state=game_state)
            if isinstance(target, Character):
                target.apply_stun(LOYAL_ULT_STUN)
            spawn_attack_impact(game_state, target.pos, LOYAL_COLOR, radius=16, thickness=3, burst_count=12)
        return True
    elif token == "envy_priest":
        if caster.anger >= ENVY_ANGER_MAX:
            # 清算：蓄力 5 秒（期间受伤 -80% 在 take_damage 处理），
            # 释放后清空全部怒火
            caster.envy_cast_type = "liquidation"
            caster.envy_charge_timer = ENVY_LIQUIDATION_CHARGE
        else:
            # 尝尝这个：蓄力 3 秒，记录面朝方向
            direction = caster.recent_move_dir if caster.recent_move_dir.length_squared() > 0 else random_unit_vector()
            caster.envy_cast_type = "flash"
            caster.envy_charge_timer = ENVY_FLASH_CHARGE
            caster.envy_cast_dir = direction.normalize()
        return True
    elif token == "zashiki":
        # 祸福相生：消耗 8% 当前生命，半径 100 AoE，缺失生命越高伤害越高，命中角色 +2 鬼火
        caster.take_damage(caster.hp * 0.08, source=caster, damage_type="true_zashiki_cost", game_state=game_state)
        for enemy in enemies:
            if enemy.alive and (enemy.pos - caster.pos).length() <= ZASHIKI_ULT_RADIUS + getattr(enemy, "radius", 0):
                base = (
                    ZASHIKI_ULT_DAMAGE_BASE
                    + ZASHIKI_ULT_ATTACK_RATIO
                    * caster.base_attack_damage
                    + ZASHIKI_ULT_MAXHP_RATIO * caster.max_hp
                )
                if caster.soul_fire_luck_timer > 0:
                    base *= 1.0 + ZASHIKI_LUCK_DAMAGE_BONUS
                missing_pct = max(0.0, enemy.max_hp - enemy.hp) / max(1.0, enemy.max_hp) * 100.0
                execute_bonus = min(ZASHIKI_ULT_EXECUTE_CAP, missing_pct * 0.01)
                dealt = enemy.take_damage(base * (1.0 + execute_bonus), source=caster, damage_type="design_spell_zashiki_ult", game_state=game_state)
                if isinstance(enemy, Character) and dealt > 0:
                    caster.soul_fire = min(SOUL_FIRE_MAX, caster.soul_fire + ZASHIKI_ULT_FIRE_GAIN)
        spawn_attack_impact(game_state, caster.pos, ZASHIKI_COLOR, radius=ZASHIKI_ULT_RADIUS, thickness=3, burst_count=20)
        return True
    elif token == "throw_arsenal":
        weapon_ids = list(getattr(caster, "design_collector_weapons", []))
        if caster.held_weapon is not None:
            weapon_ids.append(caster.held_weapon.get("weapon_id"))
        throw_damage = (
            COLLECTOR_ACTIVE_BASE_DAMAGE
            + caster.get_current_basic_damage() * COLLECTOR_ACTIVE_ATTACK_RATIO
        )
        target = (
            select_nearest_enemy(caster, game_state["characters"])
            if weapon_ids else None
        )
        if target is not None and target.alive:
            direction = target.pos - caster.pos
            if direction.length_squared() <= 1e-9:
                direction = random_unit_vector()
            direction = direction.normalize()
            for weapon_id in weapon_ids:
                weapon_def = WEAPON_DEFS.get(weapon_id, {}) if weapon_id else {}
                color = weapon_def.get("projectile_color", COLLECTOR_COLOR)
                spawn_design_projectile(
                    caster,
                    game_state,
                    direction,
                    throw_damage * caster.get_target_attack_bonus(target),
                    "design_physical_throw",
                    color,
                    speed=COLLECTOR_THROW_SPEED,
                    max_range=COLLECTOR_THROW_RANGE,
                )
        if hasattr(caster, "design_collector_weapons"):
            caster.design_collector_weapons.clear()
        caster.clear_weapon()
    elif token == "hammerman_smite":
        # 钉锤工【裁决钉击】：对最近敌人 3 次 (40+5×钉子) 物理伤害；
        # 每次命中 +1 钉子、自身 +8 保存；首段后 +4 强度 +3 层遮断并引爆(层数-1)；
        # 若目标钉子 ≥3 再引爆(层数-1)。
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is None:
            return False
        if caster.mp + 1e-6 < caster.max_mp:
            return False
        nail_gain_first = HAMMER_NAIL_GAIN_PER_HIT
        for hit_index in range(HAMMER_SMITE_HITS):
            if target is None or not target.alive:
                break
            nail_stacks = int(getattr(target, "hammer_nail_stacks", 0))
            strike_damage = HAMMER_SMITE_BASE + HAMMER_SMITE_PER_NAIL * nail_stacks
            dealt = target.take_damage(strike_damage, source=caster, damage_type="design_physical_hammerman_smite", game_state=game_state)
            if hasattr(target, "hammer_nail_stacks"):
                if hasattr(target, "apply_hammer_nail"):
                    target.apply_hammer_nail(caster, nail_gain_first)
                else:
                    target.hammer_nail_stacks = min(
                        NAIL_MAX_STACKS,
                        target.hammer_nail_stacks + nail_gain_first,
                    )
            if hasattr(caster, "gain_save"):
                caster.gain_save(HAMMER_SAVE_GAIN)
            spawn_attack_impact(game_state, target.pos, HAMMER_COLOR, radius=12, thickness=3, burst_count=8)
            if hit_index == 0:
                # 首段命中：施加遮断强度/层数并引爆
                if hasattr(target, "apply_hammer_interrupt_potency"):
                    target.apply_hammer_interrupt_potency(
                        HAMMER_INTERRUPT_POTENCY,
                        HAMMER_INTERRUPT_COUNT,
                        HAMMER_INTERRUPT_BONUS_DURATION,
                    )
                else:
                    target.gain_interrupt_potency(HAMMER_INTERRUPT_POTENCY, HAMMER_INTERRUPT_COUNT)
                after_nail_stacks = int(getattr(target, "hammer_nail_stacks", 0))
                trigger_interrupt_break(target, game_state)
                if hasattr(target, "design_interrupt_count"):
                    target.design_interrupt_count = max(0.0, target.design_interrupt_count - 1)
                # 钉子 ≥3：再次引爆（层数再 -1）
                if after_nail_stacks >= HAMMER_SMITE_NAIL_THRESHOLD:
                    trigger_interrupt_break(target, game_state)
                    if hasattr(target, "design_interrupt_count"):
                        target.design_interrupt_count = max(0.0, target.design_interrupt_count - 1)
        # 主目标命中后，对周围小范围其他敌人各施加1层钉子
        if target is not None:
            splash_center = pygame.Vector2(target.pos)
            for other in game_state.get("characters", []):
                if (
                    other is target
                    or not getattr(other, "alive", False)
                    or other.owner_id == caster.owner_id
                    or not hasattr(other, "hammer_nail_stacks")
                ):
                    continue
                if (
                    (other.pos - splash_center).length()
                    <= NAIL_SPLASH_RADIUS + getattr(other, "radius", 0.0)
                ):
                    if hasattr(other, "apply_hammer_nail"):
                        other.apply_hammer_nail(caster, 1)
                    else:
                        other.hammer_nail_stacks = min(
                            NAIL_MAX_STACKS,
                            other.hammer_nail_stacks + 1,
                        )
        return True
    elif token == "builder_construct":
        # 修筑师【坍方顶砸】：消耗10层可控遮断可+50%威力并额外+3层；
        # 对最近敌人 (40+5×自身可控遮断层数) 法伤、目标+4强度(6秒不可叠加)；
        # 击退100，沿线碰撞其他敌人则引爆并受同数值法伤
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is None:
            return False
        if caster.mp + 1e-6 < caster.max_mp:
            return False
        consumed = False
        if hasattr(caster, "builder_controlled_value"):
            own_layers = float(caster.builder_controlled_value())
        else:
            own_layers = float(
                getattr(caster, "design_interrupt_count", 0.0)
            )
        if own_layers >= BUILDER_QUAKE_CHARGE_COST:
            if hasattr(caster, "set_builder_controlled"):
                caster.set_builder_controlled(
                    own_layers - BUILDER_QUAKE_CHARGE_COST
                )
            else:
                caster.design_interrupt_count = max(
                    0.0, own_layers - BUILDER_QUAKE_CHARGE_COST
                )
            consumed = True
        # 伤害按消耗前层数计算；消耗时威力 +50%
        damage_ratio = 1.0 + (BUILDER_QUAKE_POWER_BONUS if consumed else 0.0)
        strike = (BUILDER_QUAKE_BASE + BUILDER_QUAKE_PER_LAYER * own_layers) * damage_ratio
        target.take_damage(strike, source=caster, damage_type="design_spell_builder_quakestrike", game_state=game_state)
        if hasattr(target, "apply_builder_interrupt_potency"):
            target.apply_builder_interrupt_potency(
                BUILDER_QUAKE_POTENCY_GAIN,
                1.0,
                BUILDER_INTERRUPT_BONUS_DURATION,
            )
        else:
            target.gain_interrupt_potency(BUILDER_QUAKE_POTENCY_GAIN, 1.0)
        if consumed and hasattr(target, "design_interrupt_count"):
            target.design_interrupt_count += BUILDER_QUAKE_EXTRA_LAYERS
        spawn_attack_impact(game_state, target.pos, BUILDER_COLOR, radius=14, thickness=3, burst_count=12)
        # 击退 100 + 沿线扫查碰撞 → 命中其他敌人则引爆（被撞者）
        direction = target.pos - caster.pos
        if direction.length_squared() == 0:
            direction = random_unit_vector()
        direction = direction.normalize()
        start_pos = pygame.Vector2(target.pos)
        end_pos = start_pos + direction * BUILDER_QUAKE_KNOCKBACK
        for other in get_targetables(game_state):
            if other is target or not other.alive or other.owner_id == caster.owner_id:
                continue
            if distance_point_to_segment(other.pos, start_pos, end_pos) <= other.radius + 14.0:
                trigger_interrupt_break(other, game_state)
                if hasattr(other, "design_interrupt_count"):
                    other.design_interrupt_count = max(
                        0.0, other.design_interrupt_count - 1.0
                    )
                other.take_damage(
                    strike,
                    source=caster,
                    damage_type="design_spell_builder_quakestrike",
                    game_state=game_state,
                )
                spawn_attack_impact(game_state, other.pos, BUILDER_COLOR, radius=14, thickness=3, burst_count=10)
        target.apply_knockback(direction, BUILDER_QUAKE_KNOCKBACK)
        return True
    elif token == "bastion_quake":
        # 重垒壁【全场震裂】：180MP；全体敌人+8强度(6秒不可叠加) +3层(+蓄能增幅)，
        # 并立即引爆一次（消耗1层）；释放后清空震裂蓄能。
        # 防线铁律：get_targetables 含 Banner/图腾/召唤物等非角色，角色专属方法必须 isinstance 过滤
        if caster.mp + 1e-6 < caster.max_mp:
            return False
        charge = (
            caster.bastion_charge_value()
            if hasattr(caster, "bastion_charge_value")
            else 0.0
        )
        extra_layers = min(
            BASTION_QUAKE_EXTRA_LAYER_CAP,
            float(int(charge // BASTION_QUAKE_CHARGE_PER_LAYER)),
        )
        total_layers = BASTION_QUAKE_COUNT + extra_layers
        for other in get_targetables(game_state):
            if not other.alive or other.owner_id == caster.owner_id:
                continue
            if isinstance(other, Character):
                if hasattr(other, "apply_bastion_interrupt_potency"):
                    other.apply_bastion_interrupt_potency(
                        BASTION_QUAKE_POTENCY,
                        total_layers,
                        BASTION_QUAKE_BONUS_DURATION,
                    )
                else:
                    other.gain_interrupt_potency(
                        BASTION_QUAKE_POTENCY, total_layers
                    )
            trigger_interrupt_break(other, game_state)
            if isinstance(other, Character):
                other.design_interrupt_count = max(
                    0.0, other.design_interrupt_count - 1.0
                )
            spawn_attack_impact(game_state, other.pos, BASTION_COLOR, radius=14, thickness=3, burst_count=10)
        if hasattr(caster, "set_bastion_charge"):
            caster.set_bastion_charge(0.0)
        game_state["shake_timer"] = max(game_state.get("shake_timer", 0.0), 0.12)
        game_state["shake_magnitude"] = max(game_state.get("shake_magnitude", 0.0), 4.0)
        spawn_attack_impact(game_state, caster.pos, BASTION_COLOR, radius=30, thickness=4, burst_count=24)
        return True
    elif token == "blood_slash":
        # 玄血武者【玄斩】：3段172%基础攻击力物理伤害；
        # 目标处于玄溃时每段额外附加30%基础攻击力的形毁伤害
        target = select_nearest_enemy(caster, game_state["characters"])
        if target is None:
            return False
        if caster.mp + 1e-6 < caster.max_mp:
            return False
        for _ in range(BLOOD_SLASH_HITS):
            if target is None or not target.alive:
                break
            strike = (
                caster.base_attack_damage * BLOOD_SLASH_ATTACK_RATIO
            )
            extra_shape_base = 0.0
            if (
                not target.is_blood_collapsed()
                and target.blood_mark_value() > 0
                and target.blood_mark_cap() > 0
                and target.blood_mark_value()
                >= target.blood_mark_cap()
            ):
                target.design_blood_collapse_timer = (
                    BLOOD_COLLAPSE_DURATION
                )
            if target.is_blood_collapsed():
                extra_shape_base = (
                    caster.base_attack_damage
                    * BLOOD_SHATTER_EXECUTE_RATIO
                )
            target.take_damage(
                strike,
                source=caster,
                damage_type="design_physical_blood_slash",
                game_state=game_state,
                blood_extra_shape_base=extra_shape_base,
            )
            spawn_attack_impact(game_state, target.pos, BLOODARTIST_COLOR, radius=13, thickness=3, burst_count=10)
        return True
    return True


class Decoy(_TargetableProps):
    def __init__(self, owner, pos):
        self.owner = owner
        self.owner_id = owner.owner_id
        self.pos = pygame.Vector2(pos)
        self.radius = 11
        self.color = tuple(clamp(channel + 35, 0, 255) for channel in owner.color)
        self.hp = 1
        self.max_hp = 1
        self.lifetime = 5.5
        self.alive = True
        self.is_decoy = True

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
    ):
        if not self.alive:
            return 0.0
        pre_damage_hp = self.hp
        self.hp -= amount
        handle_equilibrium_thresholds(self, pre_damage_hp, source if hasattr(source, "on_damage_dealt") else getattr(source, "owner", None), game_state, ignore_equilibrium_thresholds=ignore_equilibrium_thresholds)
        if self.hp <= 0:
            self.alive = False
            # 【影分身】：被摧毁时在 100 半径内造成 (30 + 150% 攻击力) 物理伤害
            owner = getattr(self, "owner", None)
            if owner is not None and getattr(owner, "alive", False):
                try:
                    attack = float(owner.get_current_basic_damage())
                except (AttributeError, TypeError, ValueError):
                    attack = 0.0
                blast = NINJA_DECOY_EXPLODE_BASE + attack * NINJA_DECOY_EXPLODE_RATIO
                apply_aoe_damage(
                    self.pos,
                    NINJA_DECOY_EXPLODE_RADIUS,
                    blast,
                    self.owner_id,
                    game_state,
                    source=owner,
                    damage_type="design_physical_ninja_decoy",
                )
                if game_state is not None:
                    try:
                        spawn_attack_impact(
                            game_state, self.pos, (186, 120, 240),
                            radius=NINJA_DECOY_EXPLODE_RADIUS * 0.6, thickness=4, burst_count=18,
                        )
                    except (NameError, TypeError):
                        pass
        source_character = source if hasattr(source, "on_damage_dealt") else getattr(source, "owner", None)
        if source_character is not None and getattr(source_character, "owner_id", None) != self.owner_id and hasattr(source_character, "on_damage_dealt"):
            source_character.on_damage_dealt(amount, damage_type)
        return amount

    def update(self, dt, game_state):
        self.lifetime -= dt
        if self.lifetime <= 0:
            self.alive = False

    def draw(self, surface):
        points = regular_polygon_points((self.pos.x, self.pos.y), self.radius, 6, math.pi / 6)
        pygame.draw.polygon(surface, self.color, points)
        pygame.draw.polygon(surface, BORDER_COLOR, points, 1)


ROTATABLE_SHAPES = {"triangle", "triangle_down", "half_circle", "crescent", "arrow", "chevron", "hammer", "long_blade", "squad_flag", "sparrow_feather", "raikiri_blade", "shiro_fox", "zashiki_lantern", "star4"}
