"""Single-hit offline combat for the current practice child's equipped skill."""

from functools import cache
import json
import math

from child_lessons import attending
from child_skill_books import SOURCE, combined_book, combined_groups
from native_dungeon_damage import POLICY
from native_purchase_store import PurchaseError
from native_system_chat import build_system_chat
from native_skill_cooldowns import build_skill_cooldown
from npc_terrain import show_native_damage_if_missing
from skill_protocol import build_cast_visual_probe, decode_cast_request
from skill_support import build_cast_failure
from static.world_mobs.world_mob_packets import hit_feedback
from world_mob_combat import apply_quote


COOLDOWN_SECONDS = 120
CHILD_REACH = 600
COMBINED_ID_BLOCK = 1000
# The current original entrances and their declared stages use these ID blocks.
COMBINED_ID_BLOCKS = frozenset((11014, 11130, 11145, 11152, 11162, 12401, 13321,
                                14131, 15321, 16121, 17141, 18121, 19121, 20021))


@cache
def entrances():
    source = SOURCE.with_name('companion_combat_sources_20261123.json')
    ranks = json.loads(source.read_bytes())['child']['ranks']
    return {row['actor_skill']: (int(rank), row['group'], row['level']) for rank, row in ranks.items()}


@cache
def _combat_skill_fields():
    source = SOURCE.with_name('companion_skill_lookup_20261123.json')
    skills = json.loads(source.read_bytes())['skills']
    roots = entrances()
    combined = set(roots)
    for spell in roots:
        combined.update(skills[str(spell)]['fields']['m_kSubSkillsArray'])
    columns = ('m_nSkillID', 'm_kSubSkillsArray', 'm_nCastGroupID', 'm_nCastGroupSN',
               'm_fCDLength', 'm_nNeedsDistanceMax', 'm_nBehaviorID')
    result = {}
    for spell in combined:
        fields = skills[str(spell)]['fields']
        result[spell] = {column: fields[column] for column in columns}
    return result


@cache
def stage_bindings():
    skills = _combat_skill_fields()
    result = {}
    for spell in entrances():
        fields = skills[spell]
        stages = {}
        for subskill in fields['m_kSubSkillsArray']:
            if subskill // COMBINED_ID_BLOCK != spell // COMBINED_ID_BLOCK:
                raise ValueError('combined skill stage ID block differs from its entrance')
            subfields = skills[subskill]
            if int(subfields['m_nCastGroupID']) != spell:
                raise ValueError('combined skill stage group source mismatch')
            stage = int(subfields['m_nCastGroupSN'])
            stages.setdefault(stage, []).append(subskill)
        if stages and sorted(stages) != list(range(1, max(stages) + 1)):
            raise ValueError('combined skill stage sequence is not contiguous')
        last_stage = max(stages, default=0)
        for stage, skills_at_stage in stages.items():
            for subskill in skills_at_stage:
                if subskill in result:
                    raise ValueError('combined skill stage is shared by multiple entrances')
                result[subskill] = (spell, stage, last_stage)
    return result


@cache
def cooldown_bindings():
    skills = _combat_skill_fields()
    result = {}
    for spell in entrances():
        fields = skills[spell]
        if fields['m_nSkillID'] != spell:
            raise ValueError('combined skill cooldown source ID mismatch')
        cooldown_ms = int(fields['m_fCDLength'])
        if cooldown_ms != COOLDOWN_SECONDS * 1000:
            raise ValueError('combined skill cooldown differs from the shared offline rule')
        # Base definitions use their own ID as the type-1 cache key. The
        # captured combined-skill closure has no parent alias for these entries.
        result[spell] = dict(id=spell, cd_id=spell, native_cd_ms=cooldown_ms)
    return result


@cache
def reach_bindings():
    skills = _combat_skill_fields()
    result = {}
    for spell in entrances():
        fields = skills[spell]
        if fields['m_nSkillID'] != spell:
            raise ValueError('combined skill reach source ID mismatch')
        reach = int(fields['m_nNeedsDistanceMax'])
        if not 0 < reach <= 10000:
            raise ValueError('combined skill reach outside the recovered resource bounds')
        result[spell] = reach
    return result


def _combined_skill_equipped(service, children, child, rank, group):
    if child is None:
        return False
    skills = children['skills']
    return (
        group == combined_book()['book']['career_skills'][str(service.role['career'])]
        and any(known == rank for known, _, _ in skills['entries'])
    )


def _resolve_combined_spell(children, career):
    """Resolve client group-entrance request to the learned equipped (or max learned) rank skill."""
    group = combined_book()['book']['career_skills'][str(career)]
    ents = entrances()
    rank_to_actor = {rk: aid for aid, (rk, g, _lv) in ents.items() if g == group}
    skills = children['skills']
    learned = {row[0] for row in skills['entries']}
    equipped = 0
    pages = skills['pages']
    sel = skills['selected']
    child = next((row for row in children['children'] if row['index'] == children['practice']), None)
    if child is not None and 0 <= sel < len(pages):
        page_row = next((row for row in pages[sel].get('children', ())
                         if row['index'] == child['index']), None)
        if page_row and page_row.get('combine'):
            equipped = page_row['combine'][0] or 0
    candidates = ([equipped] if equipped else []) + sorted(
        (rk for rk in learned if rk in rank_to_actor), reverse=True)
    for rk in candidates:
        if rk and rk in learned and rk in rank_to_actor:
            actor_skill = rank_to_actor[rk]
            return rk, group, ents[actor_skill][2], actor_skill
    raise PurchaseError('尚未学会当前门派的师妹合击技能。')


def _auto_spawn_companion(service, delivery, store, child, sample, direction):
    import hashlib, time
    from fashion_child_companion import Companion, TEMPLATE, _appearance, build_spawn
    from child_fashion import project_child
    from npc_protocol import NpcSpawn

    m = delivery.m
    scope = delivery.binding[3] if delivery.binding else m._scope()
    child_proj = project_child(child, store.state.fashion_owned, store.wall_clock())
    x, y, z, layer = sample['position']
    seed = f'{child["rid"]}:{time.time_ns()}'.encode('ascii')
    actor_rid = (2 << 48) | int.from_bytes(hashlib.sha256(seed).digest()[:6], 'big')
    npc = NpcSpawn(actor_rid, TEMPLATE, round(x), round(y), round(z), layer,
                   name=child_proj['name'], direction=direction, level=20,
                   hp=(700, 700), camp=14, nature=3)
    spawn = build_spawn(npc, child_proj, service.actor, service.role['career'],
                        m.c.profile['_role_gender'], m.c.role['name'])
    companion = Companion(scope, child['rid'], actor_rid, npc, _appearance(child_proj))
    visibility = delivery.set_target(companion, spawn)
    return companion, visibility


@cache
def offline_schedules():
    """离线约定：原 SN 顺序、默认 Strike 时长；不是原阶段 producer。"""
    skills = _combat_skill_fields()
    source = SOURCE.with_name('child_combined_schedule_20261126.json')
    behaviors = json.loads(source.read_bytes())['behaviors']
    durations = {}
    for behavior, row in behaviors.items():
        duration = sum(next((strike['time']
                             for role in ('mAttackerInfos', 'mPuppetInfos', 'mDefenderInfos', 'mAffectedInfos')
                             for strike in element['roles'][role] if strike['strike_type'] == 0), 0)
                       for element in row['elements'])
        if not math.isfinite(duration) or duration < 0:
            raise ValueError('combined skill behavior duration is invalid')
        durations[int(behavior)] = duration
    result = {}
    bindings = stage_bindings()
    for root in entrances():
        stages = {}
        for spell in skills[root]['m_kSubSkillsArray']:
            behavior = skills[spell]['m_nBehaviorID']
            stages.setdefault(bindings[spell][1], []).append(
                (spell, durations[behavior] if behavior else 0))
        result[root] = tuple(tuple(stages[stage]) for stage in sorted(stages))
    return result


def _validated_stage(service, world, delivery):
    active = service.combined_combat_stage
    if active is None:
        raise PurchaseError('师妹合击阶段已结束。')
    store = service.mall.store
    try:
        store.assert_current_save()
        if (world is None or not world.active() or world.story_instance
                or store.state.travel['instance'] or store.state.travel['pending'] is not None
                or store.state.powers[0][0] <= 0):
            raise PurchaseError('当前状态无法继续师妹合击。')
        # 离线阶段最多存活至本入口冷却结束，不把旧轮续段留到下一轮。
        if world.clock() >= active.get('expires_at', service.combined_combat_ready_at):
            raise PurchaseError('师妹合击阶段已过期。')
        if active['scene'] != world.scene or active['map_id'] != world.map_id:
            raise PurchaseError('师妹合击场景已变化。')

        delivery.bind()
        children = store.state.children
        child = next((row for row in children['children'] if row['index'] == children['practice']), None)
        companion = delivery.registered
        if (child is None or companion is None or delivery.target is not companion
                or child['rid'] != active['child_rid'] or companion.actor != active['companion_actor']
                or companion.pupil != active['child_rid'] or attending(child, int(store.wall_clock()))):
            raise PurchaseError('当前修习的师妹已变化。')

        rank, group, _ = entrances()[active['spell']]
        if not _combined_skill_equipped(service, children, child, rank, group):
            raise PurchaseError('当前师妹合击配置已变化。')

        mob = world.state['mobs'].get(active['target'])
        if mob is None or mob['generation'] != active['generation']:
            raise PurchaseError('师妹合击目标已变化。')
        sample = world._sample()
        layer = mob['wire_position'][3]
        if (sample is None or sample['position'][3] != layer
                or companion.npc.layer != layer):
            raise PurchaseError('师妹合击的同层位置已无法确认。')
    except PurchaseError:
        service.combined_combat_stage = None
        raise
    return active


OFFLINE_COOLDOWN_SECONDS = 8


def _stage_damage_amount(child, level):
    base = max(1000, sum(int(v) for v in child['prime'][:5]))
    return int(base * (20 + max(1, level)))


def _strike_target(service, world, store, child, target, visual_spell, amount, flow, direction, tag, key):
    mob = world.state['mobs'].get(target)
    if mob is None or not mob.get('alive') or mob['hp'][0] <= 0:
        return [build_cast_visual_probe(visual_spell, service.actor, flow, routine=0x100,
                                        caster_direction=direction, target=target)], 0, (mob['hp'] if mob else (0, 0))
    current, maximum = mob['hp']
    damage = max(1, min(current - mob.get('hp_floor', 0), int(amount)))
    hp = (current - damage, maximum)
    dingli = mob.get('dingli', (0, 0))
    new_dingli = (int(dingli[0]), int(dingli[1]))
    killed = hp[0] == 0
    generation = mob['generation']
    serial = world.serial + 1
    plan = dict(policy=POLICY, caster=service.actor, target=target, damage=damage, killed=killed,
                expected_hp=mob['hp'], new_hp=hp, expected_dingli=mob['dingli'], new_dingli=new_dingli)
    quote = dict(context=dict(map_id=world.map_id, scene=world.scene, owner=service.actor),
                 receipt=f'{world.scene}:{service.actor}:{serial}:child:{tag}', target=target,
                 template_id=mob['template_id'], generation=generation,
                 expected_position=tuple(mob['physical_position']), damage_plan=plan,
                 death_token=f'{world.scene}:{target}:{generation}' if killed else None)
    draft, _ = apply_quote(world.state, quote)
    ack = build_cast_visual_probe(visual_spell, service.actor, flow, routine=0x100,
                                 caster_direction=direction, target=target)
    feedback = hit_feedback(ack, target=target, damage=damage, hp=hp, caster=service.actor,
                            skill_id=visual_spell, request_flow=flow, dingli=new_dingli,
                            timestamp=int(store.wall_clock()) if killed else None)
    world._capture_deaths(draft)
    world.serial = serial
    feedback.extend(world._install_hit(draft, [quote], key, dict(serial=serial), dict(skill_id=visual_spell)))
    # feedback[0] 才是带 37 号伤害事件的 15F，不能误传后面的 spawn/DA3 包。
    show_native_damage_if_missing(world.terrain, (service.actor, world.map_id, world.scene, 0), feedback[0])
    return feedback, damage, hp


def _advance_stage(service, spell, flow, direction, now):
    active = service.combined_combat_stage
    if active['stage'] == active['last_stage']:
        service.combined_combat_stage = None
    else:
        candidates = offline_schedules()[active['spell']][active['stage'] - 1]
        duration = next(duration for candidate, duration in candidates if candidate == spell)
        active.update(stage=active['stage'] + 1, next_at=now + duration, direction=direction)
    service.combined_combat_requests[active['spell'], active['flow']].add((spell, flow))


def _accept_stage(service, spell, flow, direction, now):
    active = service.combined_combat_stage
    packet = build_cast_visual_probe(spell, service.actor, flow, routine=0x100,
                                     caster_direction=direction, target=active['target'])
    _advance_stage(service, spell, flow, direction, now)
    return packet


def poll(service, world, delivery):
    """每次轮询最多发一续段；由会话轮询显式接入，不伪造客户端请求。"""
    with service.lock:
        if service.combined_combat_stage is None:
            return []
        try:
            active = _validated_stage(service, world, delivery)
        except PurchaseError:
            return []
        now = world.clock()
        if now < active['next_at']:
            return []
        candidates = offline_schedules()[active['spell']][active['stage'] - 1]
        # 同 SN 的零动作控制分支不与其动作分支重复派发。
        spell, _ = max(candidates, key=lambda row: row[1] > 0)
        store = service.mall.store
        children = store.state.children
        child = next((row for row in children['children'] if row['index'] == children['practice']), None)
        flow = active['flow']
        direction = active['direction']
        target = active['target']
        if child is not None:
            amount = _stage_damage_amount(child, entrances()[active['spell']][2])
            try:
                packets, damage, hp = _strike_target(
                    service, world, store, child, target, spell, amount, flow, direction,
                    f"st{active['stage']}", (spell, flow))
            except (OSError, ValueError):
                packets = [build_cast_visual_probe(spell, service.actor, flow, routine=0x100,
                                                   caster_direction=direction, target=target)]
                damage = 0
        else:
            packets = [build_cast_visual_probe(spell, service.actor, flow, routine=0x100,
                                               caster_direction=direction, target=target)]
            damage, hp = 0, None
        _advance_stage(service, spell, flow, direction, now)
        world.emit('child_combined_stage_hit', actor=service.actor, target=target, spell=spell,
                   stage=active['stage'], damage=damage)
        return packets


def cast(service, world, delivery, inner):
    spell = int.from_bytes(inner[32:36], 'big')
    if spell // COMBINED_ID_BLOCK not in COMBINED_ID_BLOCKS:
        return None
    entrance = spell in entrances()
    stages = stage_bindings()
    if not entrance and spell not in stages:
        return None
    if int.from_bytes(inner[16:24], 'big') != service.actor:
        return []
    try:
        request = decode_cast_request(inner)
    except ValueError:
        return []
    flow = request['request_flow']
    if not entrance:
        parent, stage, last_stage = stages[spell]
        key = spell, flow
        with service.lock:
            completed = next(reversed(service.combined_combat_requests.values()), ())
            if key in completed:
                return []
            try:
                active = _validated_stage(service, world, delivery)
                if (active['spell'] != parent or active['stage'] != stage
                        or active['last_stage'] != last_stage or not math.isfinite(request['caster_direction'])):
                    raise PurchaseError('师妹合击阶段已结束。')
            except PurchaseError:
                # 续段由服务端 poll 驱动；对迟到/不匹配的客户端续段不返 17D 以免打断当前连击。
                return []

            return [_accept_stage(service, spell, flow, request['caster_direction'], world.clock())]
    key = spell, flow
    store = service.mall.store
    with service.lock:
        if key in service.combined_combat_requests:
            return []
        now = world.clock() if world is not None else 0.0
        if now < service.combined_combat_ready_at:
            # 冷却中静默忽略重复点击，避免刷屏与 17D 打断客户端本地冷却表现。
            return []
        try:
            store.assert_current_save()
            if world is None or not world.active() or store.state.travel['instance'] or world.story_instance:
                raise PurchaseError('师妹合击可在公开地图对野怪施放。')
            now = world.clock()
            if store.state.powers[0][0] <= 0 or store.state.travel['pending'] is not None:
                raise PurchaseError('当前状态无法施放师妹合击。')

            children = store.state.children
            child = next((row for row in children['children'] if row['index'] == children['practice']), None)
            if child is None:
                raise PurchaseError('请先设置修习师妹。')
            rank, group, level, active_spell = _resolve_combined_spell(children, service.role['career'])
            cooldown = cooldown_bindings()[active_spell]
            reach = max(reach_bindings()[active_spell], 1200)
            if not _combined_skill_equipped(service, children, child, rank, group):
                raise PurchaseError('请在当前配置页装配本门派已学会的师妹合击。')

            delivery.bind()
            sample = world._sample()
            if sample is None:
                raise PurchaseError('当前场景尚未确认角色位置。')
            visibility = []
            companion = delivery.registered
            if (companion is None or delivery.target is not companion
                    or companion.pupil != child['rid'] or delivery.target.scope != delivery.binding[3]):
                companion, visibility = _auto_spawn_companion(
                    service, delivery, store, child, sample, request['caster_direction'])

            target = world._explicit_target(request)
            mob = world.state['mobs'].get(target)
            if (mob is None or not mob['alive'] or not mob['enemy'] or not mob['visible']
                    or mob['service'] or target in world.c.npcs.by_actor):
                raise PurchaseError('请选中同场存活的野怪。')
            point = world.points[mob['point_id']]
            if point.get('story_group') or point.get('story_credit'):
                raise PurchaseError('该剧情目标不能使用师妹合击。')
            sample = world._sample()
            npc = companion.npc
            wire = mob['wire_position']
            if (sample is None or not math.isfinite(request['caster_direction'])
                    or sample['position'][3] != wire[3] or npc.layer != wire[3]
                    or math.dist(sample['physical_position'], mob['physical_position'][:3]) > reach
                    or math.dist((npc.x, npc.y, npc.z), wire[:3]) > CHILD_REACH * 4):
                raise PurchaseError('你或师妹离目标太远，无法施放合击。')
            current, maximum = mob['hp']
            if min(current - mob.get('hp_floor', 0), 1) <= 0:
                raise PurchaseError('当前目标无法受到师妹合击伤害。')
            generation = mob['generation']
        except PurchaseError as error:
            return [build_cast_failure(*key), build_system_chat(str(error), server_time=int(store.wall_clock()))]

        amount = _stage_damage_amount(child, level)
        try:
            strike_packets, damage, hp = _strike_target(
                service, world, store, child, target, spell, amount, flow,
                request['caster_direction'], 's1', key)
        except (OSError, ValueError) as error:
            return [build_cast_failure(*key), build_system_chat(str(error), server_time=int(store.wall_clock()))]
        packets = [*visibility, *strike_packets]
        cd_ms = OFFLINE_COOLDOWN_SECONDS * 1000
        service.combined_combat_ready_at = now + OFFLINE_COOLDOWN_SECONDS
        packets.append(build_skill_cooldown(dict(cooldown, id=spell, cd_id=spell),
                                           remaining_ms=cd_ms, total_ms=cd_ms))
        last_stage = len(offline_schedules()[active_spell])
        first_stage_dur = max((d for _s, d in offline_schedules()[active_spell][0]), default=1.0)
        service.combined_combat_stage = dict(
            spell=active_spell, stage=1, last_stage=last_stage, target=target,
            generation=generation, child_rid=child['rid'], companion_actor=companion.actor,
            scene=world.scene, map_id=world.map_id, flow=flow, expires_at=now + 45.0,
            direction=request['caster_direction'], next_at=now + first_stage_dur)
        # 只按成功入口保留512轮回执；续段重发仅在所属轮次内去重。
        # active_spell 对应的键放最后，供非入口分支 next(reversed(...)) 取到本轮续段集合。
        service.combined_combat_requests[key] = set()
        service.combined_combat_requests[active_spell, flow] = set()
        if len(service.combined_combat_requests) > 512:
            del service.combined_combat_requests[next(iter(service.combined_combat_requests))]
        world.emit('child_combined_hit', actor=companion.actor, owner=service.actor, skill=spell,
                   target=target, damage=damage, hp=list(hp), killed=(hp[0] == 0), generation=generation)
        return packets
