"""Original gates/costs with an explicit offline ordinary-Tengxin roll policy.

The original client exposes candidates but no draw weights. Policy v1 therefore
chooses each original allowed efficiency, source book, quality, and attribute
uniformly. This is a local reconstruction, NOT a claim of original-server odds.
Town type2 keeps Chengwu unselected and exposes five original Ningxin groups
for the player's choice. All validation precedes consuming physical scrolls.
"""
import copy,hashlib,json,re
from functools import lru_cache
from pathlib import Path
import xinfa_catalog as catalog
from xinfa_nodes import full_current_topology
from xinfa_tengxin_protocol import tengxin_response

POLICY='offline-xinfa-tengxin-uniform-original-candidates-v1'
POLICY_NOTICE='普通衍心采用离线等概率规则：效率、技能源、凝心品质及同品质属性分别等权，保留原表保底；不代表原服概率。'
TOWN_POLICY='offline-town-tengxin-uniform-original-candidates-v1'
TOWN_NOTICE='镇派衍心采用离线等概率规则：承武效率、凝心品质分别等权，同品质随机提供五个不同属性组供选择；承武从已拥有且原表允许的心法中选择，保留原表保底，不代表原服概率。'
ROOT=Path(__file__).resolve().parent/'static/xinfa'

@lru_cache(None)
def config():return json.loads((ROOT/'lua_config.json').read_text('utf-8'))

def check_gates(role):
    original=config();values=original['values'];level=int(values['GetTengxinConditionLevel'])
    quest=int(values['GetTengxinConditionQuestId']);finished=original['quest_finished_state']
    if role['level']<level:raise ValueError(f'衍心须达到原等级{level}级')
    states=role.get('quest_states',{})
    if states.get(str(quest),states.get(quest))!=finished:
        raise ValueError(f'衍心须先完成原任务{quest}')
    return dict(min_level=level,quest_id=quest,quest_finished_state=finished)

class Draw:
    def __init__(self,seed,policy=POLICY):
        if not isinstance(seed,bytes) or len(seed)<16:raise ValueError('衍心缺少服务端可信事务随机种子')
        self.seed=seed;self.counter=0;self.policy=policy
    def word(self,label):
        self.counter+=1
        return hashlib.sha256(self.seed+self.policy.encode()+label.encode()+self.counter.to_bytes(8,'big')).digest()
    def choice(self,values,label):
        if not values:raise ValueError('原衍心候选为空')
        maximum=(1<<256)-((1<<256)%len(values))
        while True:
            number=int.from_bytes(self.word(label),'big')
            if number<maximum:return values[number%len(values)]

def _one(table,key,value):
    found=[r for r in catalog.rows(table) if catalog.integer(r,key)==value]
    if len(found)!=1:raise ValueError('原衍心配置缺失或不唯一:'+table)
    return found[0]

def _pool(scroll):
    town=catalog.integer(scroll,'m_nHuajuanType')==2
    cg=catalog.integer(scroll,'m_nChengwuQualityGroup');ng=catalog.integer(scroll,'m_nNingxinQualityGroup')
    qualities={catalog.integer(r,'m_nAllowedSrcQuality') for r in catalog.rows('XinFa2ChengwuPoolTable') if catalog.integer(r,'m_nChengwuQualityGroup')==cg}
    sources=[catalog.integer(r,'m_nID') for r in catalog.rows('XinFaTable') if
             (int(re.search(r'(\d+)$',r['m_nQuality']).group(1))<=max(qualities) if town else
              int(re.search(r'(\d+)$',r['m_nQuality']).group(1)) in qualities)]
    efficiencies=[catalog.integer(r,'m_nEfficiencyLevel') for r in catalog.rows('XinFa2ChengwuEfficiencyTable') if catalog.integer(r,'m_nChengwuQualityGroup')==cg]
    nx=[r for r in catalog.rows('XinFa2NingxinAttrPoolTable') if catalog.integer(r,'m_nNingxinQualityGroup')==ng]
    if not sources or not efficiencies or not nx:raise ValueError('原衍心品质/属性候选缺失')
    if any(e not in (1,2,3,4) for e in efficiencies):raise ValueError('未知原承武效率')
    mappings={(catalog.integer(r,'m_nSrcXinfaID'),catalog.integer(r,'m_nEfficiencyLevel')) for r in catalog.rows('XinFa2ChengwuSkillMapTable')}
    # 原304698B/3046993：没有原承武技能的心法不进入选择候选。
    if town:sources=[sid for sid in sources if all((sid,eff) in mappings for eff in efficiencies)]
    if any((sid,eff) not in mappings for sid in sources for eff in efficiencies):
        raise ValueError('原承武候选有缺失技能映射')
    from xinfa_skills import metadata
    skill_ids=[catalog.integer(r,'m_nSkillID') for r in catalog.rows('XinFa2ChengwuSkillMapTable') if (catalog.integer(r,'m_nSrcXinfaID'),catalog.integer(r,'m_nEfficiencyLevel')) in {(s,e) for s in sources for e in efficiencies}]
    if any(sid not in metadata() for sid in skill_ids):raise ValueError('原承武候选有缺失客户端技能身份')
    from xinfa_attributes import additional_rows
    if any(catalog.integer(r,'m_nAddAttrID') not in additional_rows() for r in nx):raise ValueError('原凝心候选有缺失额外属性')
    return sorted(sources),sorted(efficiencies),nx,cg,ng

def _milestone(new,scroll):
    group=catalog.integer(scroll,'m_nMilestoneGroupID')
    if not group:return None,[]
    source=_one('XinFa2MilestoneTable','m_nMilestoneGroupID',group)
    levels=catalog.array(source,'m_nChengwuPityEfficiencyLevel')
    triggers=catalog.array(source,'m_nChengwuPityTriggerTengxinCount')
    slots=catalog.array(source,'m_nChengwuPityGuaranteeSlotCount')
    if len(levels)!=len(triggers) or len(levels)!=len(slots) or any(v!=1 for v in slots):
        raise ValueError('原衍心保底槽数未恢复')
    progress=new.setdefault('milestones',{}).setdefault(str(group),dict(group_id=group,total_count=0,claimed=0,cw_pity=[dict(efficiency=e,progress=0) for e in levels],nx_pity=[]))
    if {r['efficiency'] for r in progress['cw_pity']}!=set(levels):raise ValueError('衍心保底存档与原配置不一致')
    return progress,list(zip(levels,triggers))

def quote(role,progress,request,wall_now):
    gates=check_gates(role);position=request['position'];count=request['count'];item=request['item_id']
    if type(position) is not int or type(count) is not int or not 1<=count<=5:raise ValueError('衍心批次数或原心法位置无效')
    new=copy.deepcopy(progress);old=new.get('bag',{}).get(str(position))
    if old is None:raise ValueError('该位置没有已学习原心法')
    definition=_one('XinFa2UpgradeTable','m_nXinfaID',old['id'])
    scroll=_one('XinFa2HuajuanTable','m_nHuajuanItemID',item)
    if catalog.integer(definition,'m_nAllowedHuajuanType')!=catalog.integer(scroll,'m_nHuajuanType'):
        raise ValueError('卷轴不适用于该心法品级')
    allowed=catalog.integer(scroll,'m_nAllowedXinfaID')
    if allowed and allowed!=old['id']:raise ValueError('此卷轴仅适用于指定原心法')
    if definition.get('m_bNeedFullAcupoint')!='TRUE':raise ValueError('未核验的原满穴位要求')
    maximum=max(catalog.integer(r,'m_nCycle') for r in catalog.rows('XinFaTuPoTable') if catalog.integer(r,'m_nID')==old['id'])
    # Current GFX uses completed topology/cycle, not the retired legacy XP
    # level field (3030900/30356F0). Do not resurrect that obsolete gate here.
    if old.get('cycle',0)!=maximum or not full_current_topology(old):
        raise ValueError('须先完成原心法全部突破与穴位')
    if catalog.integer(definition,'m_nAttrCount')!=1:raise ValueError('多凝心槽首次衍心尚待恢复')
    sources,efficiencies,nx,cg,ng=_pool(scroll)
    destination=new.setdefault('new_bag',{})
    if sorted(map(int,destination))!=list(range(len(destination))) or len(destination)+count>500:raise ValueError('新心法背包容量不足或位置不连续')
    town=catalog.integer(scroll,'m_nHuajuanType')==2
    policy=TOWN_POLICY if town else POLICY
    draw=Draw(role.get('xinfa_seed',role.get('lingshi_seed')),policy)
    milestone,pity=_milestone(new,scroll)
    cost=catalog.integer(scroll,'m_nHuajuanCostNum')*count
    if cost<=0:raise ValueError('原卷轴费用无效')
    created=[];known_uids={int(r.get('instance_uid',0)) for r in destination.values()}
    for index in range(count):
        eligible=list(efficiencies)
        if milestone:
            current={r['efficiency']:r['progress'] for r in milestone['cw_pity']}
            minimum=max((level for level,trigger in pity if current[level]+1>=trigger),default=0)
            eligible=[e for e in eligible if e>=minimum]
        efficiency=draw.choice(eligible,'efficiency');source_id=0 if town else draw.choice(sources,'source-book')
        quality=draw.choice(sorted({catalog.integer(r,'m_nNingxinQuality') for r in nx}),'attribute-quality')
        candidates=[r for r in nx if catalog.integer(r,'m_nNingxinQuality')==quality]
        if town:
            selected=[]
            group_count={catalog.integer(r,'m_nSelectGroupCount') for r in candidates}
            if group_count!={5}:raise ValueError('原凝心候选组数未核验')
            for _ in range(5):
                attribute=draw.choice(candidates,'attribute-candidate');candidates.remove(attribute)
                selected.append(catalog.integer(attribute,'m_nAddAttrID'))
            attribute_id=0
        else:
            attribute_id=catalog.integer(draw.choice(candidates,'attribute'),'m_nAddAttrID');selected=[]
        while True:
            uid=int.from_bytes(draw.word('instance-uid')[:8],'big')
            if uid and uid not in known_uids:known_uids.add(uid);break
        initial_cycle=1;options=catalog.yanxi_rows(catalog.integer(definition,'m_nXinfa2ID'),initial_cycle)
        if len(options)!=int(config()['values']['GetXinfaYanxiAcupointNumOneCycle']):raise ValueError('原新心法初始研习节点数不一致')
        row=dict(id=catalog.integer(definition,'m_nXinfa2ID'),source_id=old['id'],source_position=position,
                 cw_ids=[source_id],cw_efficiency=[efficiency],cw_quality_group=cg,
                 nx_quality_group=ng,nx_qualities=[quality],nx_attrs=[attribute_id],nx_candidates=[selected],
                 # 离线规则：衍心（含无象衍心开出的衍心卷）产出的洞见默认非绑定/未锁定，可直接分解。
                 direct_select=0,cycle=initial_cycle,bitmap=[0]*(max(options)+1),locked=0,
                 instance_uid=str(uid),local_roll_policy=policy)
        target=len(destination);destination[str(target)]=row;created.append((target,row))
        if milestone:
            milestone['total_count']+=1
            for state in milestone['cw_pity']:state['progress']=0 if efficiency>=state['efficiency'] else state['progress']+1
    return dict(progress=new,costs={},materials=[{'template_id':item,'count':cost}],grants=[],skills=[],notifications=[],
                response=tengxin_response(position,item,created,milestone),effects=catalog.effect_ids(new),
                policy_notice=TOWN_NOTICE if town else POLICY_NOTICE,
                source=dict(policy=policy,gates=gates,candidates=dict(source_books=len(sources),efficiencies=efficiencies,nx_rows=len(nx)),
                            initial_cycle=1,activated_nodes=0,created_positions=[p for p,r in created]))
