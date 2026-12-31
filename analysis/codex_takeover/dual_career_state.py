"""衍武付费槽位永久保留。当前激活的门派与最后一次永久转职分别记录。"""
import re

from career_transfer_rules import transfer_genders
from dual_career_rules import rules
from weekly_calendar_state import week_start


def initial(main):
    return dict(main=main, active=main, learned=[], unlocks=[], selected_at=0,
                switch_at=0, switches=0, equipment=[], fashion=[])


def validate(data, permanent):
    from career_transfer_store import validate_origins

    if type(data) is not dict or set(data)-{'training','last_clear'} != set(initial(0)):
        raise ValueError('衍武记录格式错误。')
    main, active = data['main'], data['active']
    learned, unlocks = data['learned'], data['unlocks']
    careers = transfer_genders()
    if (type(learned) is not list or type(unlocks) is not list
            or len(unlocks)>len(careers)-2 or len(learned)>len(unlocks)+1
            or any(type(token) is not str or not re.fullmatch('[0-9a-f]{64}',token)
                   for token in unlocks + ([data['last_clear']] if 'last_clear' in data else []))
            or len(set(unlocks))!=len(unlocks)):
        raise ValueError('衍武扩充位记录无效。')
    if (any(type(n) is not int or n not in careers for n in (main,active,*learned))
            or main in learned or len(set(learned))!=len(learned)
            or active != main and active not in learned
            or permanent and permanent['after']['career']!=main):
        raise ValueError('主门派或辅门派记录不一致。')
    if (any(type(data[k]) is not int or not 0<=data[k]<2**31 for k in ('selected_at','switch_at','switches'))
            or bool(data['selected_at'])!=bool(learned)
            or bool(data['switches'])!=bool(data['switch_at'])
            or active!=main and not data['switch_at']):
        raise ValueError('衍武调息记录无效。')
    validate_origins(data,active==main)


def weekly_count(data, now):
    return data['switches'] if data['switch_at']>=week_start(now) else 0


def switch_cost(data, now):
    prices = rules().exchange_costs_raw
    return prices[min(weekly_count(data,now),len(prices)-1)]


def switch_proposal(state, target, now):
    """从辅门派切往另一派时，先在副本中还原主门派装备和师妹点数。"""
    from career_transfer_rules import prepare_equipment_wardrobe_and_longzhu
    from career_transfer_training import prepare_training
    from career_transfer_skills import prepare_skills
    from role_fashion_projection import _catalog

    data = state.dual_career
    main, source = data['main'],data['active']
    definitions = {int(key):row for key,row in _catalog()['fashions'].items()}
    draft = state
    if source!=main:
        origins = dict(source=main,target=source,
                       equipment={guid:(old,new) for guid,old,new in data['equipment']},
                       fashion=dict(data['fashion']))
        draft,_ = prepare_equipment_wardrobe_and_longzhu(draft,source,main,definitions,returning=origins,allow_collisions=True)
        prepare_training(draft.children['children'],source,main,undo=data.get('training',()))
        draft.dual_career.update(equipment=[],fashion=[])
        draft.dual_career.pop('training',None)
    if target!=main:
        draft,origins = prepare_equipment_wardrobe_and_longzhu(draft,main,target,definitions,allow_collisions=True)
        current = draft.dual_career
        current['equipment'] = [[guid,old,new] for guid,(old,new) in sorted(origins['equipment'].items())]
        current['fashion'] = [list(pair) for pair in sorted(origins['fashion'].items())]
        training = prepare_training(draft.children['children'],main,target)
        if training:
            current['training'] = training
    prepare_skills(draft,source,target,temporary=True)
    zp_slots = draft.cultivation.get('zhenpai', {}).get('slots')
    if zp_slots:
        from native_zhenpai import base as zhenpai_base
        for pos_key, row in zp_slots.items():
            if int(pos_key) in (0, 1):
                row['group'] = zhenpai_base(target, int(pos_key), row['level'])['group']
    draft.dual_career.update(active=target,switch_at=now,switches=weekly_count(data,now)+1)
    fee = switch_cost(data,now)
    bound = min(fee,draft.wallets.get('bound_silver',0))
    if bound:
        draft.wallets['bound_silver'] -= bound
    if fee>bound:
        draft.wallets['silver'] -= fee-bound
    return draft
