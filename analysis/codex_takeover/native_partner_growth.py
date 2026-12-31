"""按原表重建伙伴属性；叠加和评分采用明确的离线规则。"""
from decimal import Decimal
from functools import cache
import json

import native_partner_catalog as catalog
from native_purchase_store import PurchaseError
from partner_equipment_effects import (equipment_accessories, pool_accessory_ids,
                                       special_accessory_ids, worn_effect_attributes)

PRIMES = ('lidao', 'gengu', 'yuanqi', 'shenfa', 'dongcha', 'renjin', 'gongli', 'jianxin')


@cache
def secondary_ids():
    source = catalog.HERE / 'static/shenbing/attribute_derivation_catalog.json'
    definitions = json.loads(source.read_text(encoding='utf-8'))['attribute_definitions']
    return {name.removeprefix('E_RES_ATTR_').lower(): int(row['Id']) - 1
            for name, row in definitions.items()}


def project_record(partner_id, progression, equipment=(), *, unlocked=1):
    base = (catalog.advanced_partners() if progression['advanced'] else catalog.partners())[partner_id]
    advancement = catalog.advancement_rows()[
        int(base['levelupcfg']), progression['adv_level'], progression['adv_progress']]
    favor = max((row for (group, _), row in catalog.favor_stages().items()
                 if group == int(base['favor_set_id']) and
                 int(row['stage_down']) <= progression['friendly']), key=lambda row: int(row['index']))
    # 原服务端叠加规则缺失：基础 + 每级成长 + 当前突破 + 当前好感阶段。
    attributes = {key[5:]: Decimal(value) + Decimal(base['grow_' + key[5:]]) * (progression['level'] - 1)
                  for key, value in base.items() if key.startswith('init_')}
    for row in (advancement, favor):
        for key, value in row.items():
            if key.startswith('partner_'):
                name = key[8:]
                attributes[name] = attributes.get(name, Decimal(0)) + Decimal(value)
    for item in equipment:
        if item['partner_id'] == partner_id:
            for name, value in equipment_attributes(item['template_id']).items():
                attributes[name] = attributes.get(name, Decimal(0)) + value
    for name, value in worn_effect_attributes(partner_id, equipment).items():
        attributes[name] = attributes.get(name, Decimal(0)) + value
    for row in catalog.tables()['attributes']:
        if int(row['group']) != int(base['attr_id']):
            continue
        primary = row['prime_attr'].removeprefix('PRIME_ATTR_').lower()
        for key, coefficient in row.items():
            if key.startswith('attr_'):
                name = key[5:]
                attributes[name] = attributes.get(name, Decimal(0)) + attributes[primary] * Decimal(coefficient)
    secondary = secondary_ids()
    return dict(id=partner_id, level=progression['level'], exp=progression['exp'],
                meridian_level=progression['adv_level'], acupoint_idx=progression['adv_progress'],
                unlocked=int(bool(unlocked)), attrib_updated=1, zhanli=int(attributes['gongli']),
                prime_attrs=[(i, float(attributes[name]), float(attributes[name])) for i, name in enumerate(PRIMES)],
                second_attrs=[(secondary[name], float(value), float(value))
                              for name, value in attributes.items() if name not in (*PRIMES, 'expedition_zhanli')],
                equip=[next((e['id'] for e in equipment if e['partner_id'] == partner_id and e['slot'] == slot), 0)
                       for slot in range(4)], friendly=progression['friendly'], last_dispatch=progression['last_dispatch'],
                npc_rid=0, advanced=progression['advanced'],
                advanced_quality=4 if progression['advanced'] else 0,
                expedition_zhanli=int(attributes['expedition_zhanli']))


def basic_accessories(template_id):
    row = catalog.equipment()[template_id]
    pool_id = int(row.get('nBasicAccessRandomPoolId', '0'))
    if not pool_id:
        return []
    from additional_attributes import PRIMARY_FIELDS, MAPPING
    fields = {key: (PRIMES[i],) for i, key in enumerate(PRIMARY_FIELDS)}
    fields.update({key: tuple(name.lower() for name in names) for key, names in MAPPING.items()})
    accessories = []
    for accessory_id in pool_accessory_ids(pool_id):
        attrs = {}
        for key, value in equipment_accessories()[accessory_id].items():
            if key not in fields:
                continue
            amount = sum(map(Decimal, value.split(';'))) / len(value.split(';'))
            for name in fields[key]:
                attrs[name] = attrs.get(name, Decimal(0)) + amount
        accessories.append((accessory_id, attrs))
    return accessories


def equipment_attributes(template_id):
    allowed = {*PRIMES, *secondary_ids()}
    row = catalog.equipment()[template_id]
    attrs = {key: sum(map(Decimal, value.split(';'))) / len(value.split(';'))
             for key, value in row.items() if key in allowed}
    basic = basic_accessories(template_id)
    for _, values in basic:
        for name, amount in values.items():
            attrs[name] = attrs.get(name, Decimal(0)) + amount
    special_ids = special_accessory_ids(template_id)
    expedition_zhanli = sum((Decimal(equipment_accessories()[accessory_id].get('nExpeditionZhanli', '0'))
                             for accessory_id in [tid for tid, _ in basic] + special_ids), Decimal(0))
    if expedition_zhanli:
        attrs['expedition_zhanli'] = expedition_zhanli
    return attrs


def equipment_record(item):
    record = dict(tid=item['template_id'], id=item['id'], partner_id=item['partner_id'],
                  bound=1, sell_times=0, trade_limit=0)
    if catalog.equipment()[item['template_id']].get('bWithAccessory') == 'TRUE':
        # 2e4851b：基础属性按数组下标累加，次级属性沿用零起始属性编号。
        record['accessories'] = [dict(tid=tid,
            prime_values=[float(attrs.get(name, 0)) for name in PRIMES],
            common_attrs=[(secondary_ids()[name], float(value)) for name, value in attrs.items() if name not in PRIMES],
            play_type=0) for tid, attrs in basic_accessories(item['template_id'])]
        # 334f10d/334f1b0按原池匹配iTid展示特殊词缀；静态Buff仅在伙伴总属性应用一次。
        # bPlay_type继续采用离线值0，不据此推断原玩法分类或启用关卡效果。
        record['accessories'].extend(dict(tid=tid, prime_values=[0.0] * 8, common_attrs=[], play_type=0)
                                     for tid in special_accessory_ids(item['template_id']))
        return record
    attrs = equipment_attributes(item['template_id'])
    return dict(record, prime_attrs=[(PRIMES.index(k), float(v), float(v)) for k, v in attrs.items() if k in PRIMES],
                second_attrs=[(secondary_ids()[k], float(v), float(v)) for k, v in attrs.items()
                              if k not in PRIMES and k != 'expedition_zhanli'])


def attribute_sources(state):
    from native_attribute_units import wire_precision
    from native_shenbing_profile import resources
    definitions = resources()[3]['attribute_definitions']
    params, = catalog.tables()['params']
    sources = []
    for key, progression in state['owned'].items():
        partner_id = int(key)
        base = (catalog.advanced_partners() if progression['advanced'] else catalog.partners())[partner_id]
        row = catalog.advancement_rows()[int(base['levelupcfg']), progression['adv_level'], progression['adv_progress']]
        ratio = params['nFightAttrTransRatio'] if partner_id == state['battle_array'][0] else (
            params['nAssistAttrTransRatio'] if partner_id in state['battle_array'][1:] else params['nBaseAttrTrans'])
        scale = Decimal(ratio)
        primary, fight = [Decimal(0)] * 6, [Decimal(0)] * 169
        for name, value in row.items():
            if not name.startswith('actor_') or not Decimal(value):
                continue
            name, amount = name[6:], Decimal(value) * scale
            if name in PRIMES[:6]:
                primary[PRIMES.index(name)] += amount
            elif name not in ('gongli', 'jianxin', 'total_display_gongli'):
                definition = definitions['E_RES_ATTR_' + name.upper()]
                index = int(definition['Id']) - 1
                fight[index] += amount / wire_precision(index, definition['m_fPrecision'])
        sources.append(dict(source_key='partner_' + key, primary=primary, fight=fight,
                            explicit_rating=Decimal(row['actor_total_display_gongli']) * scale))
    from additional_attributes import normalize
    for item in state['equipment']:
        master_id = int(catalog.equipment()[item['template_id']].get('nMasterEquipAddId', '0'))
        if item['partner_id'] and master_id:
            sources.append(normalize(master_id, source_kind='partner_equipment_' + str(item['id'])))
    return sources


def train(progression, partner_id, increment, chips, role_level):
    if increment not in (1, 5):
        raise PurchaseError('请选择提升1级或5级。')
    base = (catalog.advanced_partners() if progression['advanced'] else catalog.partners())[partner_id]
    levels = catalog.experience_levels()
    exp_id = int(base['exp_id'])
    cap = max(level for group, level in levels if group == exp_id)
    if progression['level'] >= cap:
        raise PurchaseError('伙伴已达到等级上限。')
    if progression['level'] >= role_level:
        raise PurchaseError('伙伴等级不可超过玩家等级。')
    materials = catalog.experience_items()
    if len({tid for tid, _ in chips}) != len(chips):
        raise PurchaseError('伙伴训练材料重复。')
    experience = 0
    for tid, count in chips:
        if tid not in materials or not 1 <= count <= 9999:
            raise PurchaseError('伙伴训练材料或数量无效。')
        experience += int(materials[tid]['exp']) * count
    # 达到本次目标等级后才返还多余材料阅历；未达目标的阅历继续累积。
    material_experience = experience
    level, experience = progression['level'], progression['exp'] + material_experience
    target = min(cap, role_level, level + increment)
    while level < target and experience >= levels[exp_id, level]:
        experience -= levels[exp_id, level]
        level += 1
    if not chips and level == progression['level']:
        raise PurchaseError('伙伴阅历不足，请选择侠影研习录。')
    unused_material_experience = min(material_experience, experience) if level == target else 0
    returned_chips, material_remainder = divmod(unused_material_experience, 500)
    experience = experience - unused_material_experience + material_remainder
    if experience >= 2**31:
        raise PurchaseError('伙伴剩余阅历超出上限。')
    return dict(progression, level=level, exp=experience), returned_chips
