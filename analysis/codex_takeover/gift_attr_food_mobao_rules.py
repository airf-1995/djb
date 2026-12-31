"""厨师菜与墨宝收藏奖励的属性效果（原 ItemTable other_effect / stBuffTable PersistFunc）。"""
import json,re
from pathlib import Path
from decimal import Decimal
from native_purchase_store import PurchaseError

ROOT=Path(__file__).resolve().parent
SECTION='offline_item_perm_primary'
PRIMES=('LiDao','GenGu','YuanQi','ShenFa','DongCha','RenJin')
CN_PRIMES={'力道':'LiDao','根骨':'GenGu','气劲':'YuanQi','身法':'ShenFa','洞察':'DongCha','气血':'RenJin'}
PERM_CHEF={2220255:'DongCha',2220257:'GenGu',2220259:'LiDao',2220262:'YuanQi',2220265:'ShenFa'}
MOBAO_RANGE=range(40103101,40103183)


def _data():
    food_path=ROOT/'static/gifts/chef_food_buff_effects.json'
    food=json.loads(food_path.read_text(encoding='utf-8')) if food_path.is_file() else {'effects':{},'items':{}}
    items=json.loads((ROOT/'static/gifts/item_gift_rows.json').read_text(encoding='utf-8'))['items']
    return food['effects'],food['items'],items


def _row_base(row):
    return dict(id=int(row['id']),name=row['name'],min_level=int(row.get('min_level') or 1),
                max_level=int(row.get('max_level') or 0),binding=1,
                cooldown_ms=int(row.get('cooldown') or 0),script='',grants=[],
                batch_max=max(1,int(row.get('batch_max') or 1)))


def apply_rules(doc):
    """将原物品脚本中的永久五维与食物 Buff 规则注册进道具目录。"""
    effects,food_items,items=_data()
    for tid,spec in food_items.items():
        row=items.get(tid)
        if row is None:continue
        rule=_row_base(row)
        rule.update(consumable_buffs=[dict(buff=spec['buff'],seconds=spec['seconds'])],
                    food_group=spec['group'],food_item=True)
        doc['items'][tid]=rule
        doc['unsupported'].pop(tid,None)
    for tid,attr in PERM_CHEF.items():
        row=items.get(str(tid))
        if row is None:continue
        notice=re.search(r'属性提升：([^+"]+)\+(\d+)',row.get('other_effect') or '')
        achv=re.search(r'IsAchvComplete\((\d+)\)',row.get('condition') or '')
        if notice is None or CN_PRIMES.get(notice.group(1))!=attr:
            raise ValueError('厨师菜永久属性脚本不一致 '+str(tid))
        rule=_row_base(row)
        rule['permanent_primary']=dict(attr=attr,amount=int(notice.group(2)),
                                       achv_once=int(achv.group(1)) if achv else None)
        doc['items'][str(tid)]=rule
        doc['unsupported'].pop(str(tid),None)
    for tid in MOBAO_RANGE:
        row=items.get(str(tid))
        if row is None:continue
        if row.get('explain')!='墨宝收藏奖励' or row.get('condition'):continue
        notice=re.search(r'属性提升：([^+"]+)\+(\d+)',row.get('other_effect') or '')
        if notice is None or notice.group(1) not in CN_PRIMES:
            raise ValueError('墨宝收藏奖励脚本不一致 '+str(tid))
        rule=_row_base(row)
        rule['permanent_primary']=dict(attr=CN_PRIMES[notice.group(1)],amount=int(notice.group(2)),achv_once=None)
        doc['items'][str(tid)]=rule
        doc['unsupported'].pop(str(tid),None)


def validate_perm(value):
    if value is None:return dict(used_achv=[],primary=[0]*6)
    if type(value) is not dict or not set(value)<= {'used_achv','primary'}:
        raise ValueError('离线永久属性账本无效')
    used=value.get('used_achv',[]);primary=value.get('primary',[0]*6)
    if (type(used) is not list or any(type(v) is not int or v<0 for v in used)
            or len(set(used))!=len(used) or type(primary) is not list or len(primary)!=6
            or any(type(v) is not int or not 0<=v<=10**7 for v in primary)):
        raise ValueError('离线永久属性账本无效')
    return dict(used_achv=sorted(used),primary=list(primary))


def _activities(state):
    identity=state.get('identity') if isinstance(state,dict) else getattr(state,'identity',None)
    return identity.get('activities',{}) if isinstance(identity,dict) else {}


def saved_perm(state):
    return validate_perm(_activities(state).get(SECTION))


def apply_perm(proposed,row,batch):
    spec=row['permanent_primary'];value=saved_perm(proposed)
    achv=spec.get('achv_once')
    if achv is not None and achv in value['used_achv']:
        raise PurchaseError('使用已达上限，无法使用。')
    index=PRIMES.index(spec['attr'])
    value['primary'][index]+=int(spec['amount'])*int(batch)
    if any(v>10**7 for v in value['primary']):raise PurchaseError('永久属性已超出上限')
    if achv is not None:value['used_achv'].append(achv)
    proposed.identity['activities'][SECTION]=validate_perm(value)


def _buff_source(buff_id,base_primary):
    effects,food_items,items=_data()
    spec=effects.get(str(buff_id))
    if spec is None:return None
    from additional_attributes import definitions,f32
    from native_attribute_units import wire_precision
    defs=definitions()
    row=dict(source_key='food_buff:'+str(buff_id),source_kind='food_buff',
             primary=[0]*6,fight=[0]*169,explicit_rating=0,explicit_pve_rating=0,unresolved_nonzero=[])
    for persist in spec['persist']:
        m=re.match(r'^Modify(Prime)?Property\((\w+),(Add|Mul),(-?[\d.]+)\)$',persist)
        if m is None:raise ValueError('未核验的食物Buff属性 '+persist)
        prime,name,op,value=m.groups();value=float(value)
        if prime:
            idx=PRIMES.index(name)
            row['primary'][idx]+=f32(f32(float(base_primary[idx])*f32(value))) if op=='Mul' else f32(value)
        else:
            suffix=re.sub(r'(?<=[a-z0-9])(?=[A-Z])','_',name).upper()
            definition=defs.get('E_RES_ATTR_'+suffix)
            if definition is None:raise ValueError('未核验的食物Buff属性枚举 '+name)
            index=int(definition['Id'])-1
            precision=float(wire_precision(index,definition['m_fPrecision']))
            delta=f32(f32(value)*f32(1/precision))
            if op=='Mul':delta=f32(f32(float(row['fight'][index]))*f32(value))
            row['fight'][index]+=int(delta)
    return row


def active_food(state,now):
    value=_activities(state).get('offline_consumable_buffs',{})
    food=value.get('food',{}) if type(value) is dict else {}
    ms=int(now*1000)
    return {int(bid):int(rec['until']) for bid,rec in food.items()
            if type(rec) is dict and type(rec.get('until')) is int and rec['until']>ms}


def state_sources(state,now,base_primary):
    """永久五维账本与生效食物Buff的属性来源（进入功力来源之前）。"""
    result=[]
    perm=saved_perm(state)
    if any(perm['primary']):
        result.append(dict(source_key='offline_item_perm_primary',source_kind='permanent_primary',
                           primary=[int(v) for v in perm['primary']],fight=[0]*169,
                           explicit_rating=0,explicit_pve_rating=0,unresolved_nonzero=[]))
    for buff_id in sorted(active_food(state,now)):
        source=_buff_source(buff_id,base_primary)
        if source is not None:result.append(source)
    return result
