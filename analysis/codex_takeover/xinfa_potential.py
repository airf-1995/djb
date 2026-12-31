"""Original old-heart potential-rank costs and fixed per-rank attributes.

303E3F0 looks up XinFaAwakePeiyangTable in manager+740, stride2C.
3037ED0 displays its fixed values times saved rank. This is NOT old_row.primary.
30379E0 looks up XinFaPeiYangTable[attr,next_rank] and mulss PeiYangRate.
Complete ranks use each stage's original five-axis multiplier.

522/523/525/526 are absent from that legacy table: they use
XinFaAwakePeiyangNewTable's five multi-attribute groups, with per-rank costs in
XinFaAwakePeiyangExpNewTable and caps in XinFaAwakePeiyangLevelLimitNewTable.
Both schemas keep the five axis ranks in primary_levels/primary_exp[0..4]; the
new books also mirror them onto old_row attr_positions (see xinfa_catalog).
"""
import copy
import xinfa_catalog as catalog
from xinfa_protocol import bag_update,potential_reset_response,simple_response

def row_definition(row):
    found=[r for r in catalog.rows('XinFaAwakePeiyangTable')
           if catalog.integer(r,'m_nXinFaID')==row['id']
           and catalog.integer(r,'m_nAwakeLevel')==row.get('awake_level',0)]
    if len(found)>1:raise ValueError('心法潜修配置不唯一')
    if found:return found[0]
    grouped=catalog.potential_row(row['id'],row.get('awake_level',0))
    if grouped is None:raise ValueError('此心法没有已核验的潜修配置')
    return grouped

def groups(row):
    """Five (QianXiuAttrsType, per-rank value) groups, or None for old hearts."""
    return catalog.potential_groups(row['id'],row.get('awake_level',0))

def axis_arrays(row):
    ranks=row.get('primary_levels',[0]*8);partial=row.get('primary_exp',[0]*8)
    if len(ranks)!=8 or len(partial)!=8 or any(type(n) is not int or n<0 for n in ranks+partial):
        raise ValueError('心法潜修等级/经验数组无效')
    if groups(row) is None:return ranks,partial
    if any(ranks[5:]) or any(partial[5:]):raise ValueError('新版潜修只使用前五项属性位置')
    return ranks,partial

def primary_per_rank(row):
    if groups(row) is not None:raise ValueError('新版多属性分组没有五维逐级固定值')
    source=row_definition(row)
    # Formal native APA order, rather than table XML display order.
    return [catalog.integer(source,'m_nPY'+name) for name in
            ('Lidao','Gengu','Qijin','Shenfa','Dongcha','Renjin','Gongli','Jianxin')]

def primary_attributes(row):
    ranks,_=axis_arrays(row)
    if groups(row) is not None:return catalog.potential_contributions(row)[0]
    if not any(ranks):return [0]*8
    return [base*rank for base,rank in zip(primary_per_rank(row),ranks)]

def common_attributes(row):
    """General attributes of the new groups at the saved ranks."""
    if groups(row) is None:return []
    return catalog.potential_contributions(row)[1]

def quote(role,progress,request,wall_now):
    new=copy.deepcopy(progress);position=request['position'];axis=request['attribute']
    if type(position) is not int or type(axis) is not int or not 0<=axis<5:
        raise ValueError('心法潜修位置或原属性序号无效')
    bag=new.get('bag',{});row=bag.get(str(position))
    if row is None:raise ValueError('该位置没有已学习心法')
    if row.get('is_awake'):raise ValueError('请先完成当前心法高阶突破')
    if row.get('awake_level'):
        stage=catalog.awakening_row(row['id'],level=row['awake_level'])
        if stage is None or catalog.integer(stage,'m_nCycle')>row.get('cycle',0):
            raise ValueError('已保存的觉醒层数与突破重数不一致')
    source=row_definition(row);grouped=groups(row)
    ranks,exp=axis_arrays(row)
    if grouped is None:
        if primary_per_rank(row)[axis]<=0:raise ValueError('该心法没有此项潜修加成')
        limit=catalog.cultivation_limits(row['id'],row.get('cycle',0))[axis]
    else:
        limit=catalog.potential_limits(row['id'],row.get('cycle',0))[axis]
    rank=ranks[axis]
    if rank>=limit:raise ValueError('此属性已到当前层数潜修上限')
    if exp[axis]:raise ValueError('已有部分潜修经验的迁移规则尚待核验')
    if grouped is None:
        entries=[r for r in catalog.rows('XinFaPeiYangTable')
                 if catalog.integer(r,'m_nAttrType')==axis and catalog.integer(r,'m_nLevel')==rank+1]
        if len(entries)!=1:raise ValueError('原潜修费用不存在或不唯一')
        raw=catalog.integer(entries[0],'m_nExp')
    else:
        raw=catalog.potential_rank_exp(axis,rank+1)
    target=int(catalog.f32(catalog.f32(raw)*catalog.f32(source['m_fPeiYangRate'])))
    if target<=0:raise ValueError('原潜修费用无效')
    pool=row.get('peiyang_value',0)
    if type(pool) is not int or pool<target:raise ValueError('潜修值不足以完成下一等级')
    ranks[axis]+=1;row['primary_levels']=ranks;row['primary_exp']=exp
    row['peiyang_value']=pool-target
    return dict(progress=new,costs={},materials=[],grants=[],skills=[],
                notifications=[bag_update(position,row,0)],
                response=simple_response(0x4557 if request.get('mid')==0x4556 else 0x45a6),
                effects=catalog.effect_ids(new))


def total_standard_potential(row):
    """3028470 and 302819E sum spent standard ranks and current potential."""
    ranks,partial=axis_arrays(row)
    available = row.get('peiyang_value', 0)
    if (any(ranks[5:]) or any(partial[5:])
            or type(available) is not int or available < 0):
        raise ValueError('已存心法潜修数据超出已核验的五维规则')
    if not any(ranks) and not any(partial):
        if available > 2**31 - 1:raise ValueError('心法潜修总值超出原生范围')
        return available
    multiplier = catalog.f32(row_definition(row)['m_fPeiYangRate'])
    legacy = groups(row) is None
    costs = {(catalog.integer(r, 'm_nAttrType'), catalog.integer(r, 'm_nLevel')): catalog.integer(r, 'm_nExp')
             for r in catalog.rows('XinFaPeiYangTable')} if legacy else {}
    spent = sum(partial)
    for axis, rank in enumerate(ranks[:5]):
        if legacy:
            if rank > 0 and (axis, rank) not in costs:
                raise ValueError('已存心法潜修等级超出原表')
            axis_cost = sum(costs[axis, level] for level in range(1, rank + 1))
        else:
            axis_cost = sum(catalog.potential_rank_exp(axis, level) for level in range(1, rank + 1))
        spent += int(catalog.f32(catalog.f32(axis_cost) * multiplier))
    total = spent + available
    if total > 2**31 - 1:
        raise ValueError('心法潜修总值超出原生范围')
    return total


def quote_reset(role, progress, request):
    position = request['position']
    row = progress.get('bag', {}).get(str(position))
    if row is None:
        raise ValueError('该位置没有已收藏的心法')
    heart = row['id']
    rules = [r for r in catalog.rows('XinFaPeiyangResetTable') if catalog.integer(r, 'nXinFaID') == heart]
    if len(rules) != 1:
        raise ValueError('该心法没有原潜修重置配置')
    rule, = rules
    rate = catalog.integer(rule, 'nExchRate')
    if rate <= 0 or row_definition(row)['m_fPeiYangRate'] != '1':
        raise ValueError('该心法潜修重置倍率尚未核验')
    total = total_standard_potential(row)
    count, remainder = divmod(total, rate)
    if not count:
        raise ValueError('心法潜修值不足以兑换一个返还道具')
    if count > role['bag_slots'] * 9999:
        raise ValueError('返还道具数量超过背包上限')

    material = catalog.integer(rule, 'nExpendItemID')
    reward = catalog.integer(rule, 'nExchItemID')
    # Return bound items so bound potential cannot be transferred to another character.
    grants = [{'template_id': reward, 'count': min(65535, count - delivered), 'flags': 1}
              for delivered in range(0, count, 65535)]
    state = copy.deepcopy(progress)
    reset = state['bag'][str(position)]
    reset.update(primary=[0] * 8, primary_levels=[0] * 8, primary_exp=[0] * 8, peiyang_value=remainder)
    return dict(progress=state, costs={}, grants=grants, skills=[],
                materials=[{'template_id': material, 'count': catalog.integer(rule, 'nExpendItemNum')}],
                notifications=[bag_update(position, reset, 0)],
                response=potential_reset_response(position, heart))
