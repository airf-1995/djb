"""Original career transfer mappings for equipment, wardrobe and role progress."""
from collections import defaultdict
from copy import deepcopy
from dataclasses import replace
from datetime import datetime
from functools import cache
import json
import os
from pathlib import Path
import struct

from fashion_protocol import decode_set_wire
from native_items import EquipmentItem, NormalItem
from weekly_calendar_state import LOCAL_TIME, week_start

SOURCE = Path(__file__).resolve().parent / 'static/mall/career_transfer_original_tables_20261119.json'
BOX_PRODUCT = 8309
TRANSFER_REJECTED = -120008
YANWU_BOX = 2491031

# 转职前置表只存任务编号，名称取自对应 QuestTable 的 szStepName。
QUALIFICATION_QUEST_NAMES = {
    2666: '一飞冲天', 3421: '拜会师兄', 3486: '拜会阁主',
    **dict.fromkeys((5401, 5411, 5412, 5413, 5417, 5418, 5419, 5470, 5471, 5472), '齐聚杭州'),
    13845: '门派大轻功真武', 13846: '门派大轻功天香', 13847: '门派大轻功唐门',
    13848: '门派大轻功丐帮', 13849: '门派大轻功神威', 13850: '门派大轻功五毒',
    13852: '门派大轻功神刀', 13853: '门派移花大轻功', 13865: '唐林门派',
}


@cache
def original_tables():
    tables = json.loads(SOURCE.read_bytes())
    if tables['schema'] != 'original-career-transfer-v1':
        raise ValueError('Unsupported career transfer resources')
    return tables


@cache
def _source_index(kind, source_career):
    index = defaultdict(list)
    for row in original_tables()['mappings'][kind]['rows']:
        source = row[source_career + 1]
        if source is not None:
            index[source].append(row)
    return index


def mapped_id(kind, value, source_career, target_career):
    """Return the original counterpart for resource IDs with a verified mapping."""
    if not 0 <= source_career <= 13 or not 0 <= target_career <= 13:
        raise ValueError('Invalid career transfer mapping')
    rows = _source_index(kind, source_career).get(value)
    if not rows or source_career == target_career:
        return value
    targets = {row[target_career + 1] for row in rows}
    if len(targets) != 1 or None in targets:
        raise ValueError(f'转职资源 {kind} {value} 在原表的行 {[row[0] for row in rows]} 无唯一目标')
    return targets.pop()


def remap_bound_equipment(items, source_career, target_career, *, origin_by_guid=None):
    """Plan transfer of existing instances while preserving slots and upgrades."""
    result = []
    for item in items:
        if type(item) is EquipmentItem and item.flags & 1 and item.lingshi is None and item.wenxin is None:
            origin = origin_by_guid.get(item.guid) if origin_by_guid is not None else None
            template = (origin[0] if origin and origin[1] == item.template_id
                        else mapped_id('equip', item.template_id, source_career, target_career))
            if template != item.template_id:
                item = replace(item, template_id=template)
        result.append(item)
    return result


def prepare_equipment_wardrobe_and_longzhu(state, source_career, target_career, fashion_definitions, *, returning=None, allow_collisions=False):
    """Build the proposal and its reversible equipment and wardrobe identity map."""
    from native_longzhu import normalize

    if returning is not None and (returning['source'], returning['target']) != (target_career, source_career):
        raise ValueError('回转门派与来源记录不匹配')
    result = deepcopy(state)
    previous_equipment = returning['equipment'] if returning is not None else None
    previous_fashion = returning['fashion'] if returning is not None else {}
    result.items = remap_bound_equipment(result.items, source_career, target_career, origin_by_guid=previous_equipment)
    result.equipped = remap_bound_equipment(result.equipped, source_career, target_career, origin_by_guid=previous_equipment)
    changed_equipment = {old.guid:(old.template_id,new.template_id)
                         for old,new in zip(state.items+state.equipped,result.items+result.equipped,strict=True)
                         if old.template_id != new.template_id}
    fashion_origins = {}

    def map_fashion_target(fid):
        target = previous_fashion.get(fid)
        if target is None:
            if allow_collisions:
                try:
                    target = mapped_id('fashion', fid, source_career, target_career)
                except ValueError:
                    target = fid
            else:
                target = mapped_id('fashion', fid, source_career, target_career)
        if allow_collisions and target != fid and target not in fashion_definitions:
            target = fid
        return target

    if allow_collisions:
        for field in ('fashion_owned', 'fashion_dyes'):
            previous = getattr(result, field)
            mapped = {}
            for fid, value in previous.items():
                target = map_fashion_target(fid)
                if target in mapped:
                    continue
                mapped[target] = value
                fashion_origins.setdefault(target, fid)
            setattr(result, field, mapped)
        for index, encoded in result.fashion_sets.items():
            wire = bytes.fromhex(encoded)
            ids = decode_set_wire(wire)['fashion_ids']
            mapped = []
            for slot, old in enumerate(ids):
                if not old:
                    mapped.append(0)
                    continue
                target = map_fashion_target(old)
                if target != old and (target not in fashion_definitions
                                      or slot not in (fashion_definitions[target]['allowed_set_slots'] or ())):
                    target = old
                mapped.append(target)
            result.fashion_sets[index] = (struct.pack('>35i', *mapped) + wire[140:]).hex()
    else:
        def map_fashion(fid):
            target = map_fashion_target(fid)
            if target in fashion_origins and fashion_origins[target] != fid:
                raise ValueError('多个外观或染色记录映射到同一目标，不能丢弃已有记录')
            fashion_origins[target] = fid
            return target

        for field in ('fashion_owned', 'fashion_dyes'):
            previous = getattr(result, field)
            mapped = {}
            for fid, value in previous.items():
                target = map_fashion(fid)
                if target != fid and target not in fashion_definitions:
                    raise ValueError('目标门派衣柜缺少原外观定义')
                mapped[target] = value
            setattr(result, field, mapped)
        for index, encoded in result.fashion_sets.items():
            wire = bytes.fromhex(encoded)
            ids = decode_set_wire(wire)['fashion_ids']
            mapped = tuple(map_fashion(fid) if fid else 0 for fid in ids)
            for slot, (old, new) in enumerate(zip(ids, mapped, strict=True)):
                if new != old and (new not in fashion_definitions or slot not in (fashion_definitions[new]['allowed_set_slots'] or ())):
                    raise ValueError(f'搭配 {index} 的转职外观 {new} 与原时装栏位不符')
            result.fashion_sets[index] = (struct.pack('>35i', *mapped) + wire[140:]).hex()
    if result.cultivation['longzhu']:
        progress = normalize(result.cultivation['longzhu'], source_career)
        for slot in progress['slots']:
            if slot['teji_id']:
                slot['teji_id'] = mapped_id('longzhu', slot['teji_id'], source_career, target_career)
        result.cultivation['longzhu'] = normalize(progress, target_career)
    return result, dict(source=source_career,target=target_career,equipment=changed_equipment,
                        fashion={target:fid for target,fid in fashion_origins.items() if target != fid})


RELAXED_TRANSFER_CD_SECONDS = 5


def projected_transfer_time(at, now):
    if os.environ.get('TD_FAST_MOVEMENT') != '1' or not at:
        return at
    raw_cd = original_tables()['basic']['rows'][0]['nZhuanzhiCD'] * 3600
    if now < at + RELAXED_TRANSFER_CD_SECONDS:
        return max(0, at + RELAXED_TRANSFER_CD_SECONDS - raw_cd)
    return max(0, now - raw_cd - 1)


def timing_issue(state, now):
    rules = original_tables()['basic']['rows'][0]
    if os.environ.get('TD_FAST_MOVEMENT') == '1':
        transfer = state.career_transfer
        if transfer and now < transfer['at'] + RELAXED_TRANSFER_CD_SECONDS:
            return -120008, '仍在 5 秒转职冷却内，请稍后再试。'
        return None
    start, end = (datetime.fromisoformat(rules[field]).replace(tzinfo=LOCAL_TIME).timestamp()
                  for field in ('nZhuanzhiBeginTime', 'nZhuanzhiEndTime'))
    elapsed = now - week_start(now)
    # The original 0x78b5 confirmation checks delta > 10 and delta+2 < 604800.
    if not start <= now < end or elapsed <= 10 or elapsed >= 604798:
        return -211525, '当前时段暂不可转职。'
    transfer = state.career_transfer
    if transfer and now < transfer['at'] + rules['nZhuanzhiCD'] * 3600:
        return -120008, '仍在转职冷却内。'
    return None


@cache
def transfer_genders():
    profiles = SOURCE.parents[1] / 'careers' / 'equipment_profiles.json'
    return {int(career): frozenset(map(int, row['appearances']))
            for career, row in json.loads(profiles.read_bytes())['profiles'].items()}


def valid_transfer_gender(role, target_career, target_gender, returning_to=None):
    current = int(role['model'][:8], 16)
    allowed = transfer_genders()[target_career]
    if current in allowed:
        return target_gender == current
    if returning_to is not None:
        original = int(returning_to['model'][:8], 16)
        return target_gender == original and original in allowed
    return target_gender in allowed


def transfer_model(role, state, target, model, returning_to):
    from native_appearance_unlock import validate_skin_change

    current = bytes.fromhex(role['model'])
    # 同体型确认省略模型，离开少林时可单独发送发型。
    if not any(model[:8] + model[12:]):
        hair = model[8:12]
        model = current
        if any(hair):
            if role['career'] != 6:
                raise ValueError('仅离开少林时可单独选择发型。')
            model = current[:8] + hair + current[12:]
    if not valid_transfer_gender(role, target, int.from_bytes(model[:4], 'big'), returning_to):
        raise ValueError('转职体型不符合目标门派的原版要求。')
    validate_skin_change(state, current, model)
    return model.hex()


def transfer_pill_id(target_career, returning):
    rules = original_tables()['basic']['rows'][0]
    index = rules['TargetCareersArray'].index(target_career)
    return rules['BackwardItemIdsArray' if returning else 'ForwardItemIdsArray'][index]


def ordinary_pill(item):
    return (type(item) is NormalItem and item.container == 2 and item.subtype == 0
            and all(type(n) is int for n in (item.guid, item.count, item.subtype)))


def transfer_pills(items, target_career, returning, now):
    template = transfer_pill_id(target_career, returning)
    return sorted((item for item in items if ordinary_pill(item)
                   and item.template_id == template
                   and (item.expire_time > now or not item.expire_time and not returning)),
                  key=lambda item: item.position)


def is_return(prior, target):
    return bool(prior and not prior['returning'] and target == prior['before']['career'])


def confirmation_issue(role, state, command, now):
    target = command.career
    if target == role['career']:
        return TRANSFER_REJECTED, '请选择不同的目标门派。'
    if state is None:
        return TRANSFER_REJECTED, '角色背包中没有转职丹药。'
    if state.dual_career and state.dual_career['main'] != role['career']:
        return TRANSFER_REJECTED, '请先在薛无泪处切回主门派再转职。'
    prior = state.career_transfer
    if prior and (prior['pending'] or prior['after']['career'] != role['career']):
        return TRANSFER_REJECTED, '角色仍有转职记录待恢复，请重新登录。'
    if issue := timing_issue(state, now):
        return issue
    returning = is_return(prior, target)
    if not returning and (issue := qualification_issue(role, state, now)):
        return issue
    level = original_tables()['basic']['rows'][0]['nLevel']
    if returning and role['level'] < level:
        return TRANSFER_REJECTED, f'转回需要达到{level}级。'
    pills = transfer_pills(state.items, target, returning, now)
    if not pills:
        pill = '初心丹' if returning else '洗髓丹'
        return TRANSFER_REJECTED, f'角色背包中没有有效的{pill}。'
    if command.unlock_ids:
        return TRANSFER_REJECTED, '请选择已解锁的妆容后重试。'
    try:
        transfer_model(role, state, target, command.model, prior['before'] if returning else None)
    except ValueError as error:
        return TRANSFER_REJECTED, str(error)
    return None


def qualification_issue(role, state, now):
    """Check the current school's submitted quests and completed events."""
    from native_quick_events import completed_events, jianwen_names
    from native_story_quick import all_completed

    level = original_tables()['basic']['rows'][0]['nLevel']
    if role['level'] < level:
        return -120008, f'转职需要达到{level}级。'
    checks = [row for row in original_tables()['upgrade']['rows']
              if row['Career'] == role['career'] and row['enumUpgradeType'] == 0]
    finished = all_completed(state, role['level'], now)
    missing = [row['QuestId'] for row in checks if row['QuestId'] and row['QuestId'] not in finished]
    if missing:
        tasks = '、'.join(f'《{QUALIFICATION_QUEST_NAMES[qid]}》' for qid in missing)
        return -211506, f'转职前请先完成任务{tasks}。'
    events = completed_events(state.quick_events)
    missing_events = [eid for row in checks for eid in row['EventIdsArray'] if eid not in events]
    if missing_events:
        names = jianwen_names()
        chapters = '、'.join(f'《{names[eid]}》' for eid in missing_events)
        return -211507, f'转职前请先完成见闻{chapters}。'
    return None
