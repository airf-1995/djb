"""太白当前增距、接续及苍龙接雨落的凭据进入封存原阶段。"""
import copy,json,math,os,struct
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

import native_taibai_mechanics as tb
from skill_cast_routines import FINISH,INTERRUPT
from skill_protocol import build_cast_visual_probe

POLICY='current Taibai Fenglei actual cast actions;described500cm range each source;LOCAL empowered hold and outgoing group 0 x0.5'
AREA_POLICY='雨落、苍龙和回风使用原选区偏移和尺寸，苍龙沿已锁定的施放起点，同层按目标中心点判定'
AREA_SOURCE=Path(__file__).resolve().parent/'static/skill_semantics/taibai_yuluo_area_source_20261212.json'
AREA_SOURCE_SHA='575873267aafe463fdedf4fcd28de73cd4a6891e508ddb28252ea116e020ffc9'
HUIFENG_AREA_SOURCE=AREA_SOURCE.with_name('taibai_huifeng_area_source_20261212.json')
HUIFENG_AREA_SHA='2b3b487e226993a060ebf852ce95b17de178ba400a2e0be346645fed4784645c'
YULUO_LEAVES=(16113101,16113201)
YULUO_POJUN=16113300
FEIYAN_TIMING='飞燕原PreCast一次ReadingTime；无痕破军由本次强化读取原诀要；后续暂取castLengthMs160（LOCAL）'
FEIYAN_MARK=161064
FEIYAN_PROTECTION=161060
FEIYAN_BIND=1002
FEIYAN_COMBO=1024
FEIYAN_RELATED=1050
FEIYAN_ACTOR_SOURCE=Path(__file__).resolve().parent/'static/skill_semantics/taibai_feiyan_actor_source_20261212.json'
FEIYAN_ACTOR_SHA='4da35e7e929239dfc0439a8b0bbf9e21d42af611a8178936a8a7b53902006290'
FEIYAN_DEFENDER_SOURCE=Path(__file__).resolve().parent/'static/skill_semantics/taibai_feiyan_defender_source_20261212.json'
FEIYAN_DEFENDER_SHA='8f09b2f6401c2ec92689c8dde09dfaef6b8492b9342e41c8e22fdde4a6257308'
FEIYAN_SOURCE=Path(__file__).resolve().parent/'static/skill_semantics/taibai_feiyan_cast_source_20261211.json'
FEIYAN_SOURCE_SHA='d65d88cc9d27b7a82a23b1fc301cf416cf2a35889023b842dfb18ceb3536ee89'
CANGLONG_BIND=1002
CANGLONG_BIND_MS=800
# SkillBehaviorHS 161070, usage 1, ST_DEFAULT。双方首帧均为 StatusBind。
FENGLEI_BIND=1002
FENGLEI_ACTOR_MS=600
FENGLEI_DEFENDER_MS=1000
# SkillBehaviorHS 161030, usage 1, defender ST_DEFAULT.
CANGLONG_SUPPRESSION=1005
CANGLONG_SUPPRESSION_MS=1000
CANGLONG_FLOAT_MS=900
# 原161011–161015，usage 1，受方 ST_DEFAULT 的第0帧。
TIANFENG_TARGET_GATE_SOURCE=Path(__file__).resolve().parent/'static/skill_semantics/taibai_tianfeng_target_gate_source_20261212.json'
TIANFENG_TARGET_GATE_SHA='4aa14c5dac439f335b4d3466feb94879e3b99e87f3f83020501d174190a600c3'
TIANFENG_PRESSURE=1005
TIANFENG_RELATED=1049
TIANFENG_DEFENDER_MS=(1000,900,1000,1200,1200)
JIANLV_FIFTH=16400015
JIANLV_BIND=1002
JIANLV_COMBO=1024
JIANLV_FIFTH_SECONDS=3.

TIANFENG_ACTOR_BIND=1002
TIANFENG_ACTOR_BIND_MS=(900,833,800,1000,1600)
TIANFENG_FAST_BIND_MS=(500,360,440,600,800)
TIANFENG_FAST_COMBO_MS=(667,433,533,767,800)
TIANFENG_ACTOR_COMBOS={
 0:(1066,(903,833,800,1000,1600)),
 1:(1024,(903,830,800,1000,1600)),
}


# SkillBehaviorHS 施法者第 0 帧。云台末式与雨落二式只在开招时授予，命中不刷新。
# 回风 161080 的开招和默认打击各有一次 1002；瞬发替换行为 161081 仅有单段 usage=1 的 500ms 1002。
HUIFENG_BIND_MS=1000
HUIFENG_INSTANT_BIND_MS=500
HUIFENG_MONSTER_MS=300
# 原动作、起手阶段、1002 毫秒、1024 毫秒（默认、enSex 3）。
INPUT_ACTOR_STATES={
 (tb.YUNTAI,16105101):(161051,'default',800,(1300,1300)),
 (tb.YUNTAI,16105201):(161052,'default',800,(1100,1100)),
 (tb.YUNTAI,16105301):(161053,'open',1180,None),
 (tb.HUIFENG,tb.HUIFENG):(161080,'open',HUIFENG_BIND_MS,None),
 (tb.YULUO,16113101):(161131,'default',980,(2000,1600)),
 (tb.YULUO,16113201):(161132,'open',1100,(460,1000)),
}
WUHEN_ESCAPE=1057
INPUT_ACTOR_ROOTS=frozenset(root for root,_ in INPUT_ACTOR_STATES)|{tb.WUHEN}


@lru_cache(maxsize=1)
def _input_source():
 raw=(FEIYAN_DEFENDER_SOURCE.parent/'taibai_rain_yuntai_actor_source_20261212.json').read_bytes()
 if sha256(raw).hexdigest()!='674c02dfff7b16b3f8498ae26a7c2501a75cc5794aac224d594b6e13be53a3f6':
  raise ValueError('云台、雨落原动作与受方状态来源已变化')
 return json.loads(raw)


def input_defender_statuses(root,skill,behavior,strike_type,plan):
 expected_behavior=INPUT_ACTOR_STATES[root,skill][0]
 if behavior!=expected_behavior and not (root==tb.HUIFENG and behavior==161081):raise ValueError('云台、雨落受方动作与原子技能不符')
 if plan['killed'] or plan.get('duel_defeat') or not any(h['hit'] for h in plan['hits']):return ()
 if root==tb.HUIFENG:
  return ((1011,HUIFENG_MONSTER_MS),) if strike_type==0 else ()
 stage=next(r for r in _input_source()['stages'] if r['leaf']==skill and r['behavior']==behavior)
 case=next((r for r in stage['defender'] if r['usage']==1 and r['strike']==strike_type),None)
 if case is None:return ()
 return tuple((buff,ms) for (buff,ms),raw in zip(case['grants'],case['raw'],strict=True)
              if raw['m_bPenetration'] or dash_control_contact(plan))


@lru_cache(maxsize=1)
def poxue_source():
 raw=(FEIYAN_DEFENDER_SOURCE.parent/'taibai_poxue_states_source_20261212.json').read_bytes()
 if sha256(raw).hexdigest()!='667ebe2b65630e9e706e876651ed7590cf3311ccd22b3bc823e6220620f084f2':
  raise ValueError('破穴指诀原状态来源已变化')
 return json.loads(raw)


@lru_cache(maxsize=1)
def yanhui_source():
 raw=(FEIYAN_DEFENDER_SOURCE.parent/'taibai_yanhui_actor_source_20261212.json').read_bytes()
 if sha256(raw).hexdigest()!='940667b579ed58a99501a6296818c47d75998032e8ae1f48db0be8a349dc19f3':
  raise ValueError('燕回朝阳原动作与状态来源已变化')
 return json.loads(raw)


def input_buff_definition(buff):
 if buff==161300:table=yanhui_source()
 elif buff in (160030,160031,161090):table=poxue_source()
 else:table=_input_source()
 row=table['buffs'][str(buff)]
 f=row['fields']
 def commands(items):
  return [dict(operation_name=op['mName'],arguments=[dict(value=p['mValue']) for p in op['mParams']]) for op in items]
 functions={k:dict(null=fn['kind']=='None',frames=[
    dict(conditions=commands(cmd['mCondition']),operations=commands(cmd['mAction'])) for cmd in fn.get('commands',())])
    for k,fn in f.items() if k.endswith('Func')}
 categories=[f[f'Category{i}'] for i in range(1,5)]
 return dict(id=f['dwBuffID'],group=f['Group'],behavior=f['dwBehaviorID'],param=f['Param'],
  name=f['sName'],show=f['bShow'],level=f['Level'],max_stack=f['MaxStack'],categories=categories,
  all_categories=sorted(set(categories+f['CategoryArray'])),extra_categories=f['CategoryArray'].copy(),
  extra_categories_captured=True,functions=functions,raw_sha256=row['sha256'],
  native_status_parameters=((12,1),) if buff in (1054,161090) else ())


def input_actor_packets(entry,phase,stage,now):
 from native_career_mechanic_state import copy_transient_state
 root=phase['root']
 if root==tb.TIANFENG:
  combo,times=TIANFENG_ACTOR_COMBOS[phase['strike_type']]
  index=stage['semantic_ordinal']-1
  if os.environ.get('TD_FAST_MOVEMENT')=='1':
   grants=((TIANFENG_ACTOR_BIND,TIANFENG_FAST_BIND_MS[index]),(combo,TIANFENG_FAST_COMBO_MS[index]))
  else:
   grants=((TIANFENG_ACTOR_BIND,TIANFENG_ACTOR_BIND_MS[index]),(combo,times[index]))
 else:
  from native_career_sequence import enabled
  if not enabled(entry,root):return []
  if root==tb.WUHEN:
   if (phase['kind'],phase['behavior'],phase['strike_type'])!=('default',161020,0):return []
   grants=((WUHEN_ESCAPE,2000),)
  else:
   behavior,kind,bind_ms,combo=INPUT_ACTOR_STATES[root,phase['skill']]
   if (phase['kind'],phase['behavior'],phase['strike_type'])!=(kind,behavior,0):return []
   grants=((1002,bind_ms),)
   if combo:grants+=((1024,combo[entry.profile.get('_role_gender')==2]),)
 caster=copy.copy(entry);state=copy_transient_state(entry.state);packets=[]
 for buff,ms in grants:
  serial=caster.serial
  caster.add_buff(state,entry.actor,buff,ms,packets,at=now)
  if caster.serial==serial:continue
  state['buffs'][str(entry.actor)][str(buff)].update(
   career_effect_source=root,career_effect_scope=entry.scope)
 entry.state=state;entry.serial=caster.serial
 return packets


@lru_cache(maxsize=1)
def tianfeng_target_gate():
 raw=TIANFENG_TARGET_GATE_SOURCE.read_bytes()
 if sha256(raw).hexdigest()!=TIANFENG_TARGET_GATE_SHA:raise ValueError('天峰续式原状态条件来源已变化')
 return json.loads(raw)


def tianfeng_defender_statuses(ordinal,actual_precast=None):
 if ordinal==5 and actual_precast and actual_precast['override'] and actual_precast['override']['override']==250126:
  # 珑铸替换行为250126的两项时长不同。
  return ((TIANFENG_PRESSURE,1167),(TIANFENG_RELATED,1168))
 milliseconds=TIANFENG_DEFENDER_MS[ordinal-1]
 return ((TIANFENG_PRESSURE,milliseconds),(TIANFENG_RELATED,milliseconds))


@lru_cache(maxsize=1)
def _feiyan_defender_source():
 raw=FEIYAN_DEFENDER_SOURCE.read_bytes()
 if sha256(raw).hexdigest()!=FEIYAN_DEFENDER_SHA:raise ValueError('飞燕受方原表来源已变化')
 return json.loads(raw)


def feiyan_defender_statuses(behavior,strike_type):
 source=_feiyan_defender_source()
 if behavior!=source['behavior']:return ()
 case=next((row for row in source['defender_cases']
            if row['behavior']==behavior and row['strike_type']==strike_type),None)
 if case is None:return ()
 return tuple((row['buff'],row['duration_ms']) for row in case['effects'])


def feiyan_related_definition():
 row=_feiyan_defender_source()['buffs'][str(FEIYAN_RELATED)]
 f=row['fields']
 categories=[f[f'Category{n}'] for n in range(1,5)]
 return dict(id=f['dwBuffID'],group=f['Group'],behavior=f['dwBehaviorID'],param=f['Param'],
  name=f['sName'],show=f['bShow'],level=f['Level'],max_stack=f['MaxStack'],categories=categories,
  all_categories=sorted(set(categories+f['CategoryArray'])),extra_categories=f['CategoryArray'].copy(),
  extra_categories_captured=True,functions={k:dict(null=True,frames=[]) for k in f if k.endswith('Func')},
  raw_sha256=row['sha256'])


@lru_cache(maxsize=1)
def _feiyan_cast_source():
 raw=FEIYAN_SOURCE.read_bytes()
 if sha256(raw).hexdigest()!=FEIYAN_SOURCE_SHA:raise ValueError('飞燕起手原表来源已变化')
 return json.loads(raw)

def feiyan_precast():
 return dict(null=False,**copy.deepcopy(_feiyan_cast_source()['skill']['precast']))

def feiyan_buff_definition():
 row=_feiyan_cast_source()['buff']
 fields=row['fields']
 categories=[fields[f'Category{n}'] for n in range(1,5)]
 return dict(id=fields['dwBuffID'],group=fields['Group'],behavior=fields['dwBehaviorID'],param=fields['Param'],
  categories=categories,all_categories=sorted(set(categories+fields['CategoryArray'])),
  extra_categories=fields['CategoryArray'].copy(),extra_categories_captured=True,
  level=fields['Level'],max_stack=fields['MaxStack'],name=fields['sName'],show=fields['bShow'],
  functions={name:dict(null=True,frames=[]) for name in fields if name.endswith('Func')},
  raw_sha256=row['sha256'])

@lru_cache(maxsize=1)
def _feiyan_actor_source():
 raw=FEIYAN_ACTOR_SOURCE.read_bytes()
 if sha256(raw).hexdigest()!=FEIYAN_ACTOR_SHA:raise ValueError('飞燕原施法者状态来源已变化')
 return json.loads(raw)


def feiyan_protection_definition():
 row=_feiyan_actor_source()['protection'];f=row['fields']
 categories=[f[f'Category{i}'] for i in range(1,5)]
 ops=f['PersistFunc']['commands'][0]['mAction']
 functions=dict(PersistFunc=dict(null=False,frames=[dict(conditions=[], operations=[
  dict(operation_name=op['mName'],arguments=[dict(type=a['mType'],value=a['mValue']) for a in op['mParams']])
  for op in ops])]))
 return dict(id=f['dwBuffID'],group=f['Group'],behavior=f['dwBehaviorID'],param=f['Param'],
  categories=categories,all_categories=sorted(set(categories+f['CategoryArray'])),
  extra_categories=f['CategoryArray'].copy(),extra_categories_captured=True,
  level=f['Level'],max_stack=f['MaxStack'],name=f['sName'],show=f['bShow'],
  functions=functions,raw_sha256=row['sha256'])


def feiyan_actor_grants():
 return tuple(tuple(grant) for grant in _feiyan_actor_source()['grants'])


def feiyan_protected(profile,state,scope,now):
 if profile['id']!=tb.CAREER or profile.get('_description_semantics_enabled') is not True or scope is None:return False
 actor=scope[0]
 row=(state or {}).get('buffs',{}).get(str(actor),{}).get(str(FEIYAN_PROTECTION))
 return bool(row and row['source']==actor and row.get('career_effect_source')==tb.FEIYAN
             and tuple(row['career_effect_scope'])==tuple(scope) and now<row['until'])


def check_feiyan_npc_target(entry,selection,scope,now):
 if ((selection.get('method'),selection.get('modelType'))==(0,1)
     and feiyan_protected(entry.profile,entry.state,scope,now)):
  from native_dungeon_damage import DamageRejected
  raise DamageRejected('taibai_feiyan_single_target')


def feiyan_block_rate(rate):
 return max(0,rate+_feiyan_actor_source()['block_rate']['raw_add'])


def stage_feiyan_actor(phase,row,builder):
 if phase['kind']!='default' or not feiyan_visual_phase(phase):return
 if row['id']!=tb.FEIYAN or phase['behavior']!=_feiyan_actor_source()['behavior']:
  raise ValueError('飞燕施法者状态须来自原161060主阶段')
 builder.actions.append(dict(kind='taibai_feiyan_actor_buffs',source_root=tb.FEIYAN))


def _feiyan_cast(plan):
 statuses=plan['state']['career_semantics'][str(tb.CAREER)]['statuses']
 return statuses[f"cast:{tb.FEIYAN}:{plan['flow']}:{plan['generation']}"]

def _pojun_feiyan_reading(row,sword):
 from native_entry_skills import args

 conditions=[
  ('MatchRes',['EventSource','Jianyi','=',str(sword),'Number']),
  ('IsHaveBuff',['EventSource','ID','161020','Stack','1','Source','All','>=','0','True']),
  ('And',[]),
 ]
 frames=[frame for frame in row['functions']['PreCastFunc']['frames']
         if frame.get('_knack_source',{}).get('row_id')==16122300
         and [(cell['operation_name'],args(cell)) for cell in frame['conditions']]==conditions]
 if len(frames)!=1:raise ValueError('飞燕·破军的原强化读条分支缺失或重复')
 operation=frames[0]['operations'][0]
 reading=args(operation)
 if operation['operation_name']!='ModifyEventSkill' or reading[:2]!=['ReadingTime','Replace'] or reading[3:]!=['None','0']:
  raise ValueError('飞燕·破军的原强化读条操作已变化')
 return int(reading[2])

def install_feiyan(entry,plan,now):
 state=plan['state'];flow=plan['flow']
 paid=_feiyan_cast(plan)
 paid['until']=now+tb.LOCAL_RULES['empowered_cast_lease_seconds']
 if paid['sword_spent']==5:
  marker=state['buffs'][str(entry.actor)][str(FEIYAN_MARK)]
  marker['until']=now+marker['original_lifetime_literal']/1000
 lease=state['status']['career_effect_leases'].get(f'immunity:{tb.FEIYAN}:{flow}')
 if lease is None:return
 timing=lease['sequence_owner']
 shift=now-timing['started_at']
 timing['started_at']=now
 timing['phase_ends']=[end+shift for end in timing['phase_ends']]
 timing['until']+=shift
 lease['until']=timing['until']

def feiyan_visual_phase(phase):
 source=phase['career_sequence']
 return (phase['root']==tb.FEIYAN and source is not None
         and '_current_taibai_feiyan_timing' in source.sequence.plan)

def finish_feiyan_visual(entry,phase):
 if not(feiyan_visual_phase(phase) and phase['last'] and phase['valid'] and phase['done']):
  return []
 sequence=phase['career_sequence'].sequence
 if entry.generation!=phase['generation'] or entry.scope!=sequence.scope:return []
 return [build_cast_visual_probe(tb.FEIYAN,entry.actor,phase['flow'],routine=FINISH,
                                caster_direction=sequence.plan['direction'])]

def interrupt_feiyan_visual(entry,reason):
 pending=entry.pending
 plan=pending['plan']
 if (reason in ('scene_reset','dead','scope_changed','scope_unavailable','world_scope_unavailable','world_target_scope_changed')
     or not pending['valid'] or plan['generation']!=entry.generation or plan['scope']!=entry.scope):
  return None
 if pending['index']==len(plan['stages']) and entry.issued[plan['stages'][-1]['default']].get('done'):
  return None
 owner=entry._career_cast_owner
 cast=owner.casts.get((tb.FEIYAN,plan['flow']))
 if not(cast and cast['charged'] and cast['entry_controller']==id(entry)
        and cast['entry_generation']==entry.generation):
  return None
 packet=build_cast_visual_probe(tb.FEIYAN,entry.actor,plan['flow'],routine=INTERRUPT,
                                caster_direction=plan['direction'])
 cast['feiyan_interrupt_visual']=(plan['scope'],packet)
 return packet

def is_feiyan_interrupt(packet):
 return (len(packet)>=46 and int.from_bytes(packet[4:8],'big')==0x15f
         and int.from_bytes(packet[12:16],'big')==tb.FEIYAN
         and packet[32]==0 and int.from_bytes(packet[35:37],'big')==INTERRUPT)

def deliver_feiyan_interrupt(owner,entry,packet):
 flow=int.from_bytes(packet[33:35],'big')
 cast=owner.casts.get((tb.FEIYAN,flow))
 if cast and cast.get('feiyan_interrupt_visual')==(entry.scope,packet):
  del cast['feiyan_interrupt_visual']
  return [packet]
 return []

def stage_jianlv_fifth(phase,row,builder):
 if row['id']!=JIANLV_FIFTH:return
 if phase['ordinal']!=5 or row['behaviorID']!=1640041:raise ValueError('剑履山河第五段原行为与已授权阶段不符')
 # 原1640041三个施法者Case均在第0帧授予定身和连击状态。
 for buff in (JIANLV_BIND,JIANLV_COMBO):
  builder.actions.append(dict(kind='buff_lease_request',source_root=tb.XP,buff_id=buff,
   target='self',seconds=JIANLV_FIFTH_SECONDS))

def stage_canglong_bind(phase,row,builder):
 if row['id']!=tb.CANGLONG or row['behaviorID']!=161030 or phase['ordinal']!=1:
  raise ValueError('苍龙出水的原施法者定身须来自已授权的161030主阶段')
 # SkillBehaviorHS 161030, usage1: ST_DEFAULT and ST_TYPE1 apply Buff 1002 at frame zero.
 builder.actions.append(dict(kind='taibai_canglong_bind',source_root=tb.CANGLONG))

def fenglei_bind_action(phase):
 if (phase['root'],phase['skill'],phase['ordinal'],phase['behavior'],phase['strike_type'])!=(
     tb.FENGLEI,tb.FENGLEI,1,161070,0):
  raise ValueError('风雷定身须来自原161070主阶段')
 return dict(kind='taibai_fenglei_bind',source_root=tb.FENGLEI)


def dash_control_contact(plan):
 # 软控制读取实际命中和定力结果。仍有定力的格挡保留伤害结算。
 if plan['killed'] or plan.get('duel_defeat'):
  return False
 current,maximum=plan['new_dingli']
 broken=maximum>0 and current==0
 return any(hit['hit'] and (not hit['blocked'] or broken) for hit in plan['hits'])

def commit_hit_windows(phase,hit_at):
 # 只移动本次命中新建或刷新的期限。已有增益、落空及施放时的调息不随保存耗时延长。
 entry=phase.controller
 root=phase.issued['root']
 delay=hit_at-phase.facts['now']
 before=phase.builder.source['career_semantics']['1']['statuses']
 statuses=entry.state['career_semantics']['1']['statuses']
 for tag in ('canglong_fenglei','canglong_yuluo','fenglei_recast','jianshi'):
  row=statuses.get(tag)
  if not row or row['source']!=root or row==before.get(tag):continue
  if tag=='jianshi' and tag in before and hit_at>=before[tag]['until']:
   # 报价后旧剑势已到期，只有风雷本身能在命中时重新起层。
   if root!=tb.FENGLEI:
    del statuses[tag]
    continue
   row['layers']=1
  row['until']+=delay
  if tag=='canglong_fenglei':
   # 移速投影已核对同一次苍龙命中的原租约，此处只同步到期时间。
   lease=entry.state['status']['career_effect_leases'][f'{entry.actor}:{tb.CANGLONG}:longzhu.speed']
   lease['until']+=delay

def active_self_buff(entry,state,scope,now,source,buff):
 if entry.profile['id']!=tb.CAREER or state is None:return None
 row=state['buffs'].get(str(entry.actor),{}).get(str(buff))
 if row and row['source']==entry.actor and row.get('career_effect_source')==source and tuple(
  row['career_effect_scope'])==scope and now<row['until']:return row
 return None

COMBO_NAMES={tb.XP:'jianlv',tb.TIANFENG:'tianfeng',tb.FEIYAN:'feiyan',tb.YUNTAI:'yuntai',tb.YULUO:'yuluo'}


def combo_skill_out(entry,state,row,flow,context):
 from native_career_action_read import now as action_now
 now=action_now(entry);scope=context['scope']
 for root in COMBO_NAMES:
  combo=active_self_buff(entry,state,scope,now,root,1024)
  if combo:break
 else:return None
 from native_career_daquying_request import outgoing_skill_attributes
 group,_,categories=outgoing_skill_attributes(entry,scope,row,flow)
 if group==280000:
  raise ValueError(f"original_{COMBO_NAMES[root]}_combo_SkillOut_blocked")
 if 39 in categories or 74 in categories:return combo
 return None


def end_self_buffs_on_skill_out(entry,before,context,combo,plan):
 if entry.profile['id']!=tb.CAREER:return
 from native_buff_protocol import build_buff_remove
 from native_career_action_read import now as action_now
 # 公共技能已有原 SkillOutFunc，读条技能由它在默认阶段清除。
 escape=None if plan['spell'] in entry.common_entries else active_self_buff(
  entry,before,context['scope'],action_now(entry),tb.WUHEN,WUHEN_ESCAPE)
 rows=plan['state']['buffs'].get(str(entry.actor),{})
 for old in (combo,escape):
  if old is None:continue
  buff=old['id']
  remaining=rows.get(str(buff))
  if remaining and remaining['serial']==old['serial']:
   del rows[str(buff)]
   plan['packets'].append(build_buff_remove(entry.actor,buff,old['serial']))


def combo_interrupt_for_bind(entry,state,scope,now):
 # 121051和20003015的原束缚均为Category1=1。1024与1066保留Category 10例外。
 pending=entry.pending
 if not pending or not pending['valid']:return None
 root=pending['plan']['spell']
 if root not in COMBO_NAMES:return None
 combo=active_self_buff(entry,state,scope,now,root,1024)
 if not combo and root==tb.TIANFENG:
  combo=active_self_buff(entry,state,scope,now,root,TIANFENG_ACTOR_COMBOS[0][0])
 if combo and not entry.members(state,entry.actor,'Category',10,now):
  return f'{COMBO_NAMES[root]}_combo_BuffIn'
 return None


def install_jianlv_phase_groups(phase):
 from cooldown_protocol import CooldownRow,build_cooldown_instance
 from native_skill_cooldowns import effective_gcd_groups

 entry=phase.controller
 skill=phase.issued['skill']
 if skill==JIANLV_FIFTH:
  from native_career_action_read import now as action_now
  until=action_now(entry)+JIANLV_FIFTH_SECONDS
  rows=entry.state['buffs'][str(entry.actor)]
  for buff in (JIANLV_BIND,JIANLV_COMBO):rows[str(buff)]['until']=until
 groups=effective_gcd_groups(entry.stage_row(tb.XP,skill),())
 summons=phase.owner.c.fashion_summons
 now=summons.clock()
 packets=summons._install_shared_groups(entry.actor,dict(id=skill,groups=groups),now)

 group,=(g for g in groups if g['id']==0)
 total=int(group['duration_ms'])
 key=(entry.actor,0)
 until=now+total/1000
 pending=entry.pending
 if (pending and pending['plan']['generation']==phase.issued['generation']
     and pending['index']==phase.issued['ordinal']):
  # 已结算子段按原公共调息续段。未完成保存的阶段仍沿原重试时序。
  pending['next_at']=until
 # 自动阶段可能重叠。后发短调息不能提前解除仍有效的公共窗口。
 if until<=summons.cooldowns.get(key,0):return packets
 summons.cooldowns[key]=until
 summons.performance_gcd=(entry.actor,until,total)
 summons.shared_group_sources[key]=(skill,until,total)
 return [build_cooldown_instance([CooldownRow(0,0,total,total)]),*packets]

def paid_jianlv(entry,scope,*,owner=None):
 if entry is None or entry.scope!=scope:return None
 pending=entry.pending
 if pending is None or not pending['valid']:return None
 plan=pending['plan']
 if plan['spell']!=tb.XP or plan['scope']!=scope or plan['generation']!=entry.generation:return None
 runtime=getattr(entry,'_career_cast_owner',None)
 if runtime is None or (owner is not None and runtime is not owner):return None
 cast=runtime.casts.get((tb.XP,plan['flow']))
 if (cast and cast['charged'] and cast.get('entry_controller')==id(entry)
     and cast.get('entry_generation')==entry.generation):return pending
 return None

def _remember_jianlv_repeat(entry,flow):
 key=(tb.XP,flow)
 casts=entry._career_cast_owner.casts
 if key in casts and not casts[key]['charged']:casts.pop(key)
 entry.seen[key]=True
 while len(entry.seen)>256:entry.seen.popitem(last=False)

def acknowledge_jianlv_repeat(entry,pending,flow,now):
 from native_career_action_read import active
 if active(entry) is not None:return False
 if (tb.XP,flow) in entry.seen:return True
 if not pending['index']:return False
 raw=pending['plan']['stages'][pending['index']-1]['default']
 phase=entry.authorize(raw)
 if phase is None or not phase.get('done') or not phase.get('jianlv_automatic'):return False
 summons=entry._career_cast_owner.c.fashion_summons
 key=(entry.actor,0)
 until=summons.cooldowns.get(key,0)
 source=summons.shared_group_sources.get(key)
 if now>=until or not source or source[:2]!=(phase['skill'],until):return False
 # 同一子段已经由服务器主动下发。这次根续请求没有新动作。
 _remember_jianlv_repeat(entry,flow)
 entry.last_result=dict(accepted=False,already_released=True,spell=tb.XP,flow=flow,continuation=True)
 return True

def continue_jianlv(entry,flow,scope):
 from native_career_action_read import active,now as action_now

 pending=paid_jianlv(entry,scope)
 if pending is None or entry.next_paid_phase_delay(include_due=True) is None:return None
 plan=pending['plan']
 index=pending['index']
 entry.last_result=dict(accepted=False,spell=tb.XP,flow=flow,continuation=True)
 # 原客户端收到前一段 Start 后自动再请求根技能。周期动作按自己的边界发段。
 if not index or active(entry) is not None:return []
 previous=entry.issued[plan['stages'][index-1]['default']]
 if not previous.get('done'):return []

 # 入口快照已校验根技能的原公共调息。继续已付款计划并保留原流水。
 pending['next_at']=action_now(entry)
 packets=entry._next_entry_phase(jianlv_requested=True)
 if not packets:return packets
 _remember_jianlv_repeat(entry,flow)
 entry.last_result=dict(accepted=True,spell=tb.XP,flow=flow,continuation=True)
 return packets

def wuhen_recast_window(entry,scope):
 lease=entry.state['career_semantics']['1']['statuses'].get('wuhen_recast')
 marker=entry.state['buffs'].get(str(entry.actor),{}).get(str(tb.WUHEN_SECOND_BUFF))
 if (lease and marker and lease['source']==tb.WUHEN
     and marker['until']==lease['until'] and entry.clock()<lease['until']
     and (marker['source'],marker['group'],marker['career_effect_scope'],marker['wuhen_recast_key'])
         ==(entry.actor,tb.WUHEN_SECOND_BUFF,scope,lease['cast_key'])):
  return lease
 return None


def stage_wuhen_recast(e,plan,context):
 state=plan['state']
 actor=str(e.actor);buff=tb.WUHEN_SECOND_BUFF
 rows=state['buffs'].get(actor,{})
 lease=state['career_semantics']['1']['statuses'].get('wuhen_recast')
 if lease is not None:
  # The marker and the paid recast share one deadline and are prepared on the same cast draft.
  clone=copy.copy(e)
  clone.serial=plan.get('_career_base_serial_after',e.serial)
  duration=round((lease['until']-context['now'])*1000)
  clone.add_buff(state,e.actor,buff,duration,plan['packets'],at=context['now'])
  state['buffs'][actor][str(buff)].update(career_effect_source=tb.WUHEN,
      career_effect_scope=tuple(context['scope']),wuhen_recast_key=lease['cast_key'])
  plan['_career_base_serial_after']=clone.serial
 else:
  old=rows.pop(str(buff),None)
  if old is not None:
   from native_buff_protocol import build_buff_remove
   plan['packets'].append(build_buff_remove(e.actor,buff,old['serial']))


def install_wuhen(e,quoted_at,installed_at):
 statuses=e.state['career_semantics']['1']['statuses']
 guard=statuses['wuhen']
 guard['until']=installed_at+(guard['until']-quoted_at)
 lease=statuses.get('wuhen_recast')
 if lease is not None:
  lease['until']=installed_at+(lease['until']-quoted_at)
  e.state['buffs'][str(e.actor)][str(tb.WUHEN_SECOND_BUFF)]['until']=lease['until']


def self_cast(profile,root):
 return (profile['id']==1 and profile.get('_description_semantics_enabled')is True
         and root in(tb.WUHEN,tb.YANXIA,tb.YANHUI))

def yuluo_pojun(profile):
 return (profile['id']==1 and profile.get('_description_semantics_enabled')is True
         and YULUO_POJUN in profile.get('_knack_deco_groups',()))

def yuluo_wuqu(profile):
 from native_career_mechanic_state import selected_knack
 return (profile['id']==1 and profile.get('_description_semantics_enabled') is True
         and selected_knack(profile,16113100))

@lru_cache(maxsize=1)
def area_source():
 raw=AREA_SOURCE.read_bytes()
 if sha256(raw).hexdigest()!=AREA_SOURCE_SHA:raise ValueError('太白原选区来源已变化')
 huifeng=HUIFENG_AREA_SOURCE.read_bytes()
 if sha256(huifeng).hexdigest()!=HUIFENG_AREA_SHA:raise ValueError('回风落雁原选区来源已变化')
 source=json.loads(raw)
 source['areas'].update(json.loads(huifeng)['areas'])
 return source


def area_contains(geometry,origin,position):
 from native_career_area_owner import inside_shape
 from native_career_target_registry import inside_radius
 if not inside_radius(origin,position,geometry['scalar_max']):return False
 direction=geometry['direction_radians'];offset=geometry['distanceOffset']
 center=(origin[0]+math.cos(direction)*offset,origin[1]+math.sin(direction)*offset,*origin[2:])
 return inside_shape(geometry,center,direction,position)


def shifted_area_row(row):
 selection=row['selection']
 if row['id']==tb.HUIFENG or row['id'] in YULUO_LEAVES:
  original=area_source()['areas'][str(row['id'])]
  if row['id']==tb.HUIFENG:
   if (selection['distanceMin'],selection['distanceMax'],selection['range'])!=(0,original['range'],original['range']):
    raise ValueError('回风落雁原射程或范围已变化')
  elif selection['distanceMax']:return row
 else:
  # 云台和剑履保留了完整原行。零射程不能用起手半径或本段半径截断前移选区。
  from world_mob_targeting import decode_geometry
  original=decode_geometry(row['raw_hex'])
  if original['distanceMax']:return row
 length=selection['range'];offset=original['distanceOffset'];height=original['height']
 # The damage quote measures distance from the caster. Bound the shifted shape
 # so its edges can reach the quote, then use the shape for actual selection.
 if original['modelType'] in (2,3):
  reach=math.hypot(abs(offset)+length,height)
 else:
  reach=math.hypot(max(abs(offset),abs(offset+length)),original['width']/2,height)
 return dict(row,selection=dict(selection,distanceMax=reach))

def adapt(e,plan,context,mechanic):
 if(e.profile.get('_description_semantics_enabled')is not True or e.profile['id']!=1
    or plan['spell']not in(tb.FENGLEI,tb.CANGLONG,tb.YULUO,tb.HUIFENG,tb.FEIYAN,tb.WUHEN,tb.XP,tb.YUNTAI)or mechanic is None):return plan
 if plan['spell'] in (tb.XP,tb.YUNTAI):
  return dict(plan,stages=[dict(stage,row=shifted_area_row(stage['row'])) for stage in plan['stages']])
 if plan['spell'] in (tb.YULUO,tb.HUIFENG):
  stage,=plan['stages']
  return dict(plan,stages=[dict(stage,row=shifted_area_row(stage['row']))])
 if plan['spell']==tb.WUHEN:
  from native_career_daquying_request import routed_second
  from native_career_state_patch import clone_plain
  clicked=routed_second(e,tuple(context['scope']),tb.WUHEN,plan['flow'])
  if clicked is None:return plan
  out=clone_plain(plan)
  stage,=out['stages']
  stage['wire_skill']=clicked
  return out
 from native_career_state_patch import clone_plain
 out=clone_plain(plan)
 if plan['spell']==tb.FEIYAN:
  from native_taibai_player_feiyan import check_anchor
  check_anchor(context)
  row=e.row(tb.FEIYAN);interval_ms=struct.unpack('<f',struct.pack('<I',row['words'][23]))[0]
  if row['words'][21]!=5 or interval_ms!=160:raise ValueError('原飞燕castType5/160ms来源改变，须复核连击节奏')
  interval=interval_ms/1000;reading=out['stages'][0]['delay']
  cast=_feiyan_cast(out)
  if cast['feiyan_special']:
   # 本次施放实际消耗的初次无痕强化决定破军读条，剑意取消费前的已结算数量。
   reading=_pojun_feiyan_reading(row,cast['sword_spent'])
  channel_ms=reading
  fast_channel=os.environ.get('TD_FAST_MOVEMENT')=='1'
  if fast_channel:
   # 飞燕逐月原表 castType=5 (CT_CHANNEL)，ReadingTime 表示引导总时长（如 5 剑意 1600ms），
   # 并非首击前蓄力前摇；实时模式下第 1 击立即触发，后续按 160ms 间隔连续结算。
   reading=0
  for index,stage in enumerate(out['stages']):
   if stage['skill']!=tb.FEIYAN:raise ValueError('飞燕连击必须沿本次原技能阶段')
   delay=reading if index==0 else 0
   stage.update(delay=delay,hold=delay/1000+interval,career_minimum_gap=0,
    open_routine=3 if delay else 0x101,default_routine=0x101)
  timing=dict(reading_ms=reading,interval_ms=interval_ms,policy=FEIYAN_TIMING,
      reading_branch='wuhen_pojun' if cast['feiyan_special'] else 'entry_precast')
  if fast_channel:
   timing['channel_ms']=channel_ms
  out['_current_taibai_feiyan_timing']=timing
  return out
 if plan['spell']==tb.CANGLONG:
  from native_career_missing_damage import _lease,NS
  first=_lease(e,context['scope'])
  if first:
   # 首式已实际结算；苍龙成功提交后仍可接二式，才能在一秒出水窗口内命中。
   out['state']['status'][NS]=dict(first,after_canglong_generation=plan['generation'])
  for stage in out['stages']:stage['row']['_current_taibai_area_origin']=tuple(context['position'])
  return out
 adds=[a['centimeters']for a in mechanic.actions if a['kind']=='range_add_request'and a.get('skill')==tb.FENGLEI]
 holds=[a['multiplier']for a in mechanic.actions if a['kind']=='action_hold_multiplier_request'and a.get('skill')==tb.FENGLEI]
 for stage in out['stages']:
  if stage['skill']!=tb.FENGLEI:raise ValueError('风雷强化必须沿真实已学风雷阶段')
  if adds:
   row=stage['row'];before=row['selection']['distanceMax'];row['selection']['distanceMax']+=sum(adds)
   row['_current_taibai_fenglei_range']=dict(before=before,added=sum(adds),policy=POLICY)
  if holds:
   if holds!=[tb.LOCAL_RULES['empowered_fenglei_hold_multiplier']]:raise ValueError('无痕风雷只能消费一次当前接续倍率')
   stage['hold']=max(stage['delay']/1000,stage['hold']*holds[0]);stage['career_minimum_gap']=0
   stage['_current_taibai_fenglei_hold']=dict(multiplier=holds[0],policy=POLICY)
 return out


def fenglei_followup_groups(binding,plan):
 # 施放计划已核验。接续倍率只影响本次将写入的 0 组，保留现有 9 组与招式自身调息。
 stage,=plan['stages']
 hold=stage.get('_current_taibai_fenglei_hold')
 if hold is None:return binding
 return dict(binding,groups=[
  dict(group,duration_ms=round(group['duration_ms']*hold['multiplier'])) if group['id']==0 else group
  for group in binding['groups']])


def area_geometry(e,root,row,direction):
 selection=row['selection'];skill=row['id']
 original=area_source()['areas'][str(skill)]
 if any(selection[key]!=original[key] for key in ('cooperatorType','refPoint','method','modelType','identity')):
  raise ValueError('太白群伤的原选择类型已变化')
 rectangle=original['modelType']==4
 return dict(shape='rectangle' if rectangle else 'round',range=selection['range'],
             width=original['width'] if rectangle else 0,height=original['height'],direction_radians=direction,
             distanceOffset=original['distanceOffset'],
             scalar_max=selection['distanceMax'] or selection['range'],original_dimensions_source=skill,
             yuluo_pojun=(root==tb.YULUO and yuluo_pojun(e.profile)),
             yuluo_wuqu=(root==tb.YULUO and yuluo_wuqu(e.profile)))

def select_targets(owner,e,packet,context,data):
 phase,row,registry,cast,origin=data;root=phase['root']
 if(e.profile.get('_description_semantics_enabled')is not True or e.profile['id']!=1
    or root not in(tb.YULUO,tb.CANGLONG,tb.HUIFENG)):return None
 center=row['_current_taibai_area_origin']if root==tb.CANGLONG else origin
 geometry=area_geometry(e,root,row,cast['request']['caster_direction']);targets=[];excluded=[]
 from native_career_target_registry import within
 candidates=within(registry,center,geometry['scalar_max'])
 if (root==tb.HUIFENG and registry.private and not registry.remote_geometry and cast.get('remote_image_locks')
     and owner.shared_npc is not None and owner.shared_npc.encounter.azhu_admission):
  from native_career_image_remote import shared_huifeng_targets
  candidates+=shared_huifeng_targets(registry,phase)
 for t in candidates:
  if not registry.private and cast['generation_map'].get(t.actor)!=t.generation:
   excluded.append((t.actor,'not_in_accepted_generation_lock'));continue
  if area_contains(geometry,center,t.physical):targets.append(t)
  else:excluded.append((t.actor,'outside_current_taibai_front_width_or_height'))
 from native_career_description_selection import _result
 return _result(owner,e,packet,context,data,targets,center,geometry,excluded,policy=AREA_POLICY)

