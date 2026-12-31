"""Original Lingshi slot feature costs, power eligibility and active AddAttr IDs.

207A is one slot byte;207B consumes iRet,slot byte,new level. The native sender
290CCB0 reads equipped ext5.iLingli against Feature.iLingliReq; consumer29074DF
stores the new level at manager+68+slot*4. Source arrays remain the original table.
"""
import copy
from native_lingshi_catalog import tables,enum_slot,validate_template_item
from lingshi_protocol import feature_response

def _features():return {enum_slot(r['eSlotType']):r for r in tables()['LingshiFeatureTable']}
def _values(row,key):return [int(v) for v in row[key].split(';')]
def _equipped(equipped,slot):
    rows=[r for r in equipped if r.get('container')==52 and r.get('position')==slot]
    if len(rows)!=1:raise ValueError('该灵势槽位未装备有效灵势')
    item=rows[0];ext=item.get('lingshi')
    validate_template_item(item['template_id'],ext)
    definition=next(r for r in tables()['LingshiTable'] if int(r['iItemId'])==item['template_id'])
    # 淬灵待确认预览期间装备上的 refining=1 不影响已存特性加成投影，否则 compose_profile 会回滚淬灵事务。
    if enum_slot(definition['eSlotType'])!=slot or ext['identified']!=1:raise ValueError('灵势装备槽位或鉴定/淬灵状态无效')
    return item

def feature_effect_ids(progress,equipped):
    """Only the highest eligible stored level per equipped slot contributes."""
    result=[]
    for key,stored in progress.get('slots',{}).items():
        slot=int(key);feature=_features().get(slot)
        if feature is None or type(stored) is not int or not 0<=stored<=len(_values(feature,'iFeatureLevel')):raise ValueError('灵势特性存档等级无效')
        if not stored:continue
        if not any(r.get('container')==52 and r.get('position')==slot for r in equipped):continue
        item=_equipped(equipped,slot)
        power=item['lingshi']['lingli'];eligible=sum(power>=threshold for threshold in _values(feature,'iLingliReq'))
        level=min(stored,eligible)
        if level:result.append(_values(feature,'iAttrId')[level-1])
    return result

def quote_upgrade(role,progress,request,wall_now):
    slot=request['slot']
    if type(slot) is not int or slot not in _features():raise ValueError('灵势特性槽位无效')
    feature=_features()[slot]
    if feature['bSlotIsOpen'].upper()!='TRUE' or role['level']<int(feature['iSlotOpenLevel']):raise ValueError('此灵势槽位尚未开放')
    item=_equipped(role.get('equipped',[]),slot)
    current=progress.get('slots',{}).get(str(slot),0);levels=_values(feature,'iFeatureLevel')
    if type(current) is not int or not 0<=current<=len(levels):raise ValueError('灵势特性等级无效')
    if current>=len(levels):raise ValueError('灵势特性已达最高等级')
    if item['lingshi']['lingli']<_values(feature,'iLingliReq')[current]:raise ValueError('当前灵势功力不足以升级该特性')
    out=copy.deepcopy(progress);out.setdefault('slots',{})[str(slot)]=levels[current]
    material=int(tables()['LingshiCommTable'][0]['iXushizhifuItemId']);count=_values(feature,'iCostItemNum')[current]
    return {'progress':out,'costs':{},'materials':[{'template_id':material,'count':count}],'grants':[],'skills':[],
       'response':feature_response(slot,levels[current]),'effect_ids':feature_effect_ids(out,role.get('equipped',[]))}
