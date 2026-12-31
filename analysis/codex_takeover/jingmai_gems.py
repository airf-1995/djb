"""Audited legacy gem bag/attachment operations, no implicit gem grants.

PLACE sender1F72529 writes bag_type=0 and uses independent Acupoint gem bag.
Normal inventory conversion must be committed by the shared item transaction.
"""
from functools import lru_cache
import copy,json
from jingmai_catalog import HERE,node_tables
from jingmai_protocol import build_gem_attachment,build_gem_upgrade,build_info,build_gem_update
from literal_gem_imports import resources as script_imports

YULINGONG_GEM = 4
YULINGONG_MOTHER = 5

@lru_cache(maxsize=1)
def item_catalog():
    return json.loads((HERE.parent/'mall/item_catalog.json').read_text(encoding='utf-8'))['items']

def import_item_quote(role,progress,template_id,count=1,flags=0,*,guid=None):
    """Normal item ext13/type_param -> original gem ID; debit via root transaction.

    Cross-check ext13/type_param against the original BackItemId. The private
    gem bag retains source binding independently of the native trade deadline.
    """
    item=item_catalog().get(str(template_id));named=script_imports().get(str(template_id))
    if not item or item.get('kind')!='normal' or (named is None and item.get('ext_param_type')!=13):raise ValueError('该物品不是已核验砭石')
    if flags not in (0,1) or type(count) is not int or count!=1:raise ValueError('砭石入库仅支持单件和原绑定标记')
    consumes=[]
    if guid is not None:
        owned=[i for i in role.get('inventory',[]) if i.get('guid')==guid and i.get('container')==2]
        if len(owned)!=1 or owned[0]['template_id']!=template_id or owned[0].get('count',0)<1 or owned[0].get('flags',0)!=flags:raise ValueError('砭石物品实例不匹配')
        consumes=[dict(guid=guid,count=1)]
    node_id=item['type_param'] if named is None else named['gem_id']
    matches=[r for r in catalog().values() if int(r['m_nAcupointID'])==node_id]
    if len(matches)!=1:raise ValueError('砭石物品参数不明确')
    row=matches[0]
    if named is not None and row!=named['gem']:raise ValueError('具名砭石原目标记录改变')
    expected_back=template_id if named is None else named['canonical_back_item_id']
    ability=int(row['m_nAbilityType'])
    if int(row['m_nBackItemId'])!=expected_back:raise ValueError('砭石原资源无法安全转换')
    # 溟泉砭石以及石母的 ItemTable 直接调用同一砭石库导入入口。
    if ability not in (YULINGONG_GEM,YULINGONG_MOTHER):
        if ability not in (0,1,2,3):raise ValueError('砭石原资源无法安全转换')
    if role['level']<int(row.get('m_nLevelCond',0)):raise ValueError('使用所需角色等级不足')
    state=copy.deepcopy(progress);gems=state.setdefault('gems',[])
    used={g['position'] for g in gems};position=next((p for p in range(350) if p not in used),None)
    if position is None:raise ValueError('砭石背包已满')
    group=int(row['m_nAcupointGroup']);level=int(row['m_nAcupointLevel'])
    gem=dict(position=position,group=group,level=level,exp=thresholds(group)[level],trade_forbid=0,attachments=[[0,0] for _ in range(10)])
    if flags&1:gem['bound']=True
    gems.append(gem)
    return dict(progress=state,costs={},materials=[] if consumes else [dict(template_id=template_id,count=1)],consumes=consumes,grants=[],skills=[],response=build_info(state),
                source=dict(template_id=template_id,node_id=int(row['m_nAcupointID']),bag_position=position))

@lru_cache(maxsize=1)
def catalog():
    tables=json.loads((HERE/'resource_tables.json').read_text(encoding='utf-8'))
    table=next(t for t in tables if t['source']['name'].endswith('AcupointGemTable'))
    rows=[r['attributes'] for r in table['rows'] if 'm_nAcupointID' in r['attributes']]
    if len(rows)!=4189:raise ValueError('Original gem table differs')
    levels={}
    for row in rows:
        key=(int(row['m_nAcupointGroup']),int(row['m_nAcupointLevel']))
        if key in levels:raise ValueError('Ambiguous original gem level')
        levels[key]=row
    return levels

def row_for(gem):
    row=catalog().get((gem['group'],gem['level']))
    if row is None:raise ValueError('未知砭石等级')
    return row

def delta_notifications(before,after):
    """Original4598 updates retaining native attachment transitions.

    1F59EF0 redraws empty->attached and attached->empty. A move between
    occupied coordinates, or a mounted level change, needs a detached
    intermediate row before the final row. Only the final state is saved.
    """
    notices=[]
    if before is not None:
        old=before.get('attachments',[[0,0] for _ in range(10)])
        new=after.get('attachments',[[0,0] for _ in range(10)])
        bridge=copy.deepcopy(before);attached=copy.deepcopy(old);needed=False
        for page,(a,b) in enumerate(zip(old,new)):
            if a!=[0,0] and b!=[0,0] and (a!=b or (before['group'],before['level'])!=(after['group'],after['level'])):
                attached[page]=[0,0];needed=True
        if needed:
            bridge['attachments']=attached;notices.append(build_gem_update(bridge,0))
    return [*notices,build_gem_update(after,0)]

@lru_cache(maxsize=1)
def unique_gem_groups():
    """Original 13 unique gem groups marked '唯一砭石！经脉中只允许使用一颗。'.

    Only these groups are unique across the meridian. Ordinary gem groups may
    be mounted in multiple acupoints on the same page.
    """
    rows=json.loads((HERE.parent/'cultivation/cultivation_item_use_boundaries_20261206.json').read_text(encoding='utf-8'))['original']
    groups=set()
    for row in rows.values():
        entry=row.get('row',{})
        if '唯一砭石' in str(entry.get('explain','')):
            effect=str(entry.get('client_effect',''))
            if effect.isdigit():groups.add(int(effect))
    if len(groups)!=13:raise ValueError('原版唯一砭石组数改变')
    return frozenset(groups)

@lru_cache(maxsize=None)
def thresholds(group):
    """Native1F48069 ->1F58250: sum m_nExp rows1..level, map0=0."""
    result={0:0};level=1
    while (group,level) in catalog():
        exp=int(catalog()[group,level].get('m_nExp',0))
        if exp<0:raise ValueError('非法原始砭石经验')
        result[level]=result[level-1]+exp;level+=1
    if len(result)==1:raise ValueError('未知砭石经验组')
    return result

def upgrade_quote(role,progress,request,wall_now):
    if not request['items'] and not request['gems']:raise ValueError('请选择砭石培养材料')
    state=copy.deepcopy(progress)
    gems={g['position']:g for g in state.get('gems',[])}
    target=gems.get(request['position'])
    if target is None:raise ValueError('培养目标砭石不存在')
    row=row_for(target)
    ability=int(row['m_nAbilityType'])
    if ability not in (0,1,2,YULINGONG_GEM):raise ValueError('此类砭石培养折算尚未核验')
    seasonal=ability==YULINGONG_GEM
    bag_feed_types=(YULINGONG_MOTHER,) if seasonal else (0,1,2,3)
    item_feed_type=YULINGONG_MOTHER if seasonal else 3
    if int(row.get('m_nCostGem',0)):raise ValueError('此砭石额外培养费用尚未核验')
    bounds=thresholds(target['group']);maximum=max(bounds) if role['level']>=110 else min(max(bounds),role['level']//10)
    if target['level']>=maximum:raise ValueError('砭石已达到当前角色等级允许的上限')
    old_exp=target.get('exp')
    if type(old_exp) is not int or old_exp<bounds[target['level']] or old_exp>=bounds[target['level']+1]:raise ValueError('砭石累计经验与等级不一致')
    inventory=role.get('inventory',[]);consumes=[];incoming=0;slots=set()
    sources=set(request['gems'])
    if len(sources)!=len(request['gems']) or target['position'] in sources:
        raise ValueError('不能将目标或同一砭石作为重复材料')
    bound=target.get('bound',False)
    for position in request['gems']:
        source=gems.get(position)
        if source is None or any(channel or slot for channel,slot in source.get('attachments',())):
            raise ValueError('培养材料不存在或正在镶嵌')
        source_row=row_for(source)
        if int(source_row['m_nAbilityType']) not in bag_feed_types:
            raise ValueError('此类砭石培养材料尚未核验')
        if seasonal and source_row['m_nStageId']!=row['m_nStageId']:
            raise ValueError('请选择同阶溟泉石母')
        source_exp=source['exp']
        source_bounds=thresholds(source['group'])
        minimum=source_bounds[source['level']]
        next_level=source_bounds.get(source['level']+1)
        if source_exp<minimum or (next_level is None and source_exp!=minimum) or (next_level is not None and source_exp>=next_level):
            raise ValueError('培养材料累计经验与等级不一致')
        # The native preview uses the source's entire recorded experience.
        # 1F58740 uses 1.0 for these normal targets and for same-stage seasonal material.
        incoming+=source_exp
        bound|=source.get('bound',False)
    for part in request['items']:
        slot,count=part['slot'],part['count']
        if slot in slots or type(count) is not int or count<1:raise ValueError('重复或无效材料槽')
        slots.add(slot)
        owned=[i for i in inventory if i.get('container')==2 and i.get('position')==slot]
        if len(owned)!=1:raise ValueError('培养材料槽不存在')
        item=owned[0];resource=item_catalog().get(str(item['template_id']))
        if item.get('flags',0) not in (0,1) or item.get('count',0)<count:raise ValueError('培养材料数量或绑定标记不符')
        if not resource or resource.get('ext_param_type')!=13:raise ValueError('此材料不是原生砭石物品')
        feed=next((r for r in catalog().values() if int(r['m_nAcupointID'])==resource['type_param']),None)
        if not feed or int(feed['m_nAbilityType'])!=item_feed_type or int(feed['m_nBackItemId'])!=item['template_id']:raise ValueError('此材料不是已核验石母')
        if seasonal and feed['m_nStageId']!=row['m_nStageId']:
            raise ValueError('请选择同阶溟泉石母')
        # Native1F58669..1F586D6 uses sum-by-group/level times item count.
        incoming+=thresholds(int(feed['m_nAcupointGroup']))[int(feed['m_nAcupointLevel'])]*count
        consumes.append(dict(guid=item['guid'],count=count))
        bound|=bool(item.get('flags',0)&1)
    exp=old_exp+incoming
    if incoming<=0 or exp>0x7fffffff:raise ValueError('培养经验不在原生范围内')
    if exp>bounds[maximum]:exp=bounds[maximum]
    level=max(l for l,required in bounds.items() if l<=maximum and required<=exp)
    for n in range(target['level']+1,level+1):
        if role['level']<int(catalog()[target['group'],n].get('m_nLevelCond',0)):raise ValueError('所需角色等级不足')
    target.update(level=level,exp=exp)
    if bound:target['bound']=True
    notifications=delta_notifications(next(g for g in progress['gems'] if g['position']==target['position']),target)
    if sources:
        state['gems']=[gem for gem in state['gems'] if gem['position'] not in sources]
        # Patch mounted visuals before replacing the bag snapshot, which removes the materials.
        notifications.append(build_info(state))
    return dict(progress=state,costs={},materials=[],consumes=consumes,grants=[],skills=[],
                response=build_gem_upgrade(),notifications=notifications,
                source=dict(previous_level=row['m_nAcupointLevel'],level=level,previous_exp=old_exp,exp=exp,added_exp=incoming))

def quote(role,progress,request,wall_now):
    """Place/take a stone already in the persisted separate native gem bag."""
    state=copy.deepcopy(progress);pages=state.get('pages',['经脉一']);page=state.get('page',0)
    if not 0<=page<len(pages):raise ValueError('无效经脉页')
    selections=state.setdefault('selections',[[] for _ in pages])
    if len(selections)!=len(pages):raise ValueError('经脉页状态不一致')
    selected=selections[page];key=(request['channel'],request['position'])
    place=node_tables()[1].get(key)
    if not place or place.get('m_eTopologyType')!='AcupointTopology_Gem':raise ValueError('该位置不是砭石槽')
    if int(place.get('m_nMistID',0)):raise ValueError('迷雾前置尚未核验')
    gems=state.setdefault('gems',[])
    if request['action']=='gem_place':
        from jingmai_catalog import require_gem_slot_unlocked
        require_gem_slot_unlocked(role,state,*key)
        if request['bag']!=0:raise ValueError('尚未核验的砭石背包类型')
        gem=next((g for g in gems if g['position']==request['bag_position']),None)
        if gem is None:raise ValueError('砭石背包中没有该物品')
        row=row_for(gem)
        allowed={'AcupointTopology_Gem_ATK':0,'AcupointTopology_Gem_DEF':1,'AcupointTopology_Gem_PRIME':2,'AcupointTopology_Gem_YULINGONG':YULINGONG_GEM}
        if place.get('m_eTopologyGemType') not in allowed or int(row['m_nAbilityType'])!=allowed[place['m_eTopologyGemType']]:raise ValueError('砭石类型不符合穴位要求')
        if int(row['m_nAbilityType'])==YULINGONG_GEM and int(row.get('m_nAbilitySubType',0))!=int(place.get('m_eTopologyGemSubType',0)):raise ValueError('砭石类型不符合穴位要求')
        if role['level']<int(row.get('m_nLevelCond',0)):raise ValueError('镶嵌所需角色等级不足')
        old_key=tuple(gem.get('attachments',[[0,0] for _ in range(10)])[page])
        if key[0]!=3 and any(s['group']==gem['group'] and (s['channel'],s['position']) not in (key,old_key) for s in selected):raise ValueError('当前页已镶嵌同组砭石')
        if gem['group'] in unique_gem_groups():
            if any(s['group']==gem['group'] and (s['channel'],s['position']) not in (key,old_key)
                   for page_selected in selections for s in page_selected):
                raise ValueError('唯一砭石在经脉中只允许镶嵌一颗')
        active={(r['channel'],r['position']) for r in state.get('nodes',[]) if r['level']>0}
        active.update((s['channel'],s['position']) for s in selected)
        connected=[(int(place.get(f'm_nConnectID{i}',0)),int(place.get(f'm_nConnectPos{i}',0))) for i in range(1,13)]
        if not any(k in active for k in connected if k!=(0,0)):raise ValueError('请先打通相连穴位')
        # Replacing/moving never consumes a stone. Each bag row has one slot/page.
        for g in gems:
            attachments=g.setdefault('attachments',[[0,0] for _ in range(10)])
            if len(attachments)!=10:raise ValueError('砭石页数异常')
            if tuple(attachments[page])==key:attachments[page]=[0,0]
        old=old_key
        selected[:]=[s for s in selected if (s['channel'],s['position']) not in (key,old)]
        gem['attachments'][page]=list(key)
        selected.append(dict(channel=key[0],position=key[1],group=gem['group']))
        node_id=int(row['m_nAcupointID'])
    elif request['action']=='gem_take':
        gem=next((g for g in gems if tuple(g.get('attachments',[[0,0]]*10)[page])==key),None)
        if gem is None:raise ValueError('该穴位没有砭石')
        gem['attachments'][page]=[0,0]
        selected[:]=[s for s in selected if (s['channel'],s['position'])!=key]
        node_id=0
    else:raise ValueError('未知砭石操作')
    selected.sort(key=lambda s:(s['channel'],s['position']))
    # Native4598(type0) compares old/new attachments before replacing the bag
    # row and redraws affected points. A full4589 first erases that difference,
    # leaving the existing GFX point unchanged until the page is reopened.
    old_gems={g['position']:g for g in progress.get('gems',[])}
    changed=[g for g in gems if g!=old_gems.get(g['position'])]
    # Detach a replaced stone before attaching the new one to the same slot.
    changed.sort(key=lambda g:(g['position']==gem['position'],g['position']))
    return dict(progress=state,costs={},materials=[],grants=[],skills=[],
                response=build_gem_attachment(request,node_id),notifications=[p for g in changed for p in delta_notifications(old_gems.get(g['position']),g)])

def attributes(progress):
    from decimal import Decimal
    from additional_attributes import NODE_MAPPING, NODE_PRIMARY

    attribute_fields = NODE_MAPPING.keys() | set(NODE_PRIMARY)
    total={};page=progress.get('page',0)
    pages=progress.get('pages',['经脉一'])
    if not 0<=page<len(pages):raise ValueError('无效经脉页')
    selected=progress.get('selections',[[] for _ in pages])[page]
    for s in selected:
        owners=[g for g in progress.get('gems',[]) if tuple(g.get('attachments',[[0,0]]*10)[page])==(s['channel'],s['position']) and g['group']==s['group']]
        if len(owners)!=1:raise ValueError('砭石所属或镶嵌状态不一致')
        for key,value in row_for(owners[0]).items():
            if key in attribute_fields:
                total[key]=total.get(key,Decimal(0))+Decimal(value)
    return {key:str(value) for key,value in total.items() if value}
