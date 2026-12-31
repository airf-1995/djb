"""Source-qualified actual-input groups beyond CS/SD;no global chain rewrite."""
from dataclasses import replace
import json,os
from native_career_mechanic_state import profile_fingerprint
from native_career_state_patch import clone_plain as _clone_plain

# Original declared vectors,with only originalGB auto131019 attachedtoinput2.
SPECS={
 (0,18103001):dict(cd=20000,mode='chain',groups=tuple((sid,)for sid in(18103101,18103201,18103301,18103401,18103501))),
 (1,16101001):dict(cd=20000,mode='description_legacy',groups=((16101101,),(16101201,),(16101301,),(16101401,),(16101501,))),
 (3,13101001):dict(cd=20000,mode='chain',groups=((13101101,),(13101201,13101901),(13101301,))),
 (4,14101001):dict(cd=16000,mode='chain',groups=((14101101,),(14101201,),(14101301,))),
 (5,17102001):dict(cd=18000,mode='chain',groups=tuple((sid,)for sid in(17102101,17102201,17102301,17102401,17102501,17102601))),
 (6,11012000):dict(cd=20000,mode='variant',groups=tuple((sid,)for sid in(11012204,11012304,11012404,11012504,11012604))),
 (6,11008005):dict(cd=24000,mode='chain',groups=((11008000,11008001),(11008101,),(11008201,),(11008301,),(11008401,),(11008501,))),
 (7,12107001):dict(cd=20000,mode='chain',groups=((12107101,),(12107201,),(12107301,))),
 (10,11112000):dict(cd=20000,mode='chain',groups=tuple((sid,)for sid in(11112100,11112200,11112300,11112400,11112600))),
 (10,11118001):dict(cd=18000,mode='chain',groups=tuple((sid,)for sid in(11118101,11118201,11118301,11118411))),
 (11,11141026):dict(cd=20000,mode='chain',groups=tuple((sid,)for sid in(11141027,11141028,11141029,11141030,11141031))),
 (13,11160501):dict(cd=20000,mode='chain',groups=tuple((sid,)for sid in(11160502,11160503,11160504,11160505,11160506))),
 (9,20001001):dict(cd=20000,mode='chain',groups=tuple((sid,)for sid in(20001101,20001301,20001401,20001501,20001601))),
}
POLICY='source-specific actualC2S originalgroups;LOCAL existing3sec sliding cursor;firstoriginalCD/MP0 preserved'
LEDGER='actual_manual_input_series';MARKER='original_manual_chain'
WINDOW_SECONDS=3
_PAID_TIANFENG='_paid_tianfeng_source'

def spec(e,root):
 if e.profile.get('_description_semantics_enabled')is not True:return None
 if root==11118001:
  from native_career_mechanic_state import selected_knack
  if selected_knack(e.profile,11111023):return None
 return SPECS.get((e.profile['id'],root))

def cooldown_packets(e,root,remaining):
 s=spec(e,root)
 if s is None:return []
 # 原生4269 type0写actorCD+70；1A35110按FullSkill GCD向量合入显示缓存。
 # 只处理本连击入口与完整CD等长的专属组，不清公共0/9组或其他技能CD。
 from native_skill_cooldowns import binding
 groups=binding(root)['groups']
 from cooldown_protocol import CooldownRow,build_cooldown_instance
 values=[CooldownRow(0,g['id'],remaining,max(s['cd'],remaining)if remaining else 0)
         for g in groups if g['id']not in(0,9)and g['duration_ms']==s['cd']]
 return [build_cooldown_instance(values)]if values else []

def _module():import native_changsheng_five_source as m;return m

def _marker(c):return c.sequence.plan.get(MARKER,{})

def _future(own,root,generation):
 if own is None:return False
 for text in own.get('once',()):
  if text.startswith('once:authenticated_cast:'):
   parts=text.split(':')
   if len(parts)==5 and parts[2]==str(root)and int(parts[4])>generation:return True
  elif text.startswith('["cast",'):
   event=json.loads(text)
   if len(event)>3 and event[1]==root and event[3]>generation:return True
 return False

def _live(e,c):
 m=_module();o=c.owner
 from native_career_cast_bridge import _payload
 from native_career_sequence import _payload as sequence_payload,_row_stamp
 from native_career_tangmen_owned_channel import manual_source as tangmen_manual_source
 if(type(c)is not m.Source or c.seal is not m._SEAL or c.signature!=m._signature(c)or c.entry is not e
  or c.profile!=profile_fingerprint(e.profile)or(c.generation!=e.generation and not tangmen_manual_source(e,c))or c.scope!=e.scope
  or c.session!=getattr(o.c,'session_nonce',None)or o.c.active[0].entry_skills is not e or o.c.profile is not e.profile
  or not o.active()or not o.c.scene_ready or o.c.npcs.scene!=c.scope[2]or o.store.state.powers[0][0]<=0
  or c.token not in getattr(e,'_career_action_installed',{})or c.sequence.token not in getattr(e,'_career_sequence_receipts',{})
  or _payload(c.cast)!=c.cast.payload_sha256 or sequence_payload(c.sequence)!=c.sequence.payload_sha256
  or _row_stamp(e,c.root,c.stage)!=c.stamp):raise ValueError('Actual current manual input Source changed')
 cast=o.casts.get((c.root,c.flow))
 if not cast or cast.get('charged')is not True or cast.get('entry_controller')!=id(e)or cast.get('entry_generation')!=c.generation:raise ValueError('Actual charged manual cast required')
 return _marker(c)

def _settled(c):
 e=c.entry;o=c.owner;cast=o.casts.get((c.root,c.flow))
 if not cast:return False
 from native_career_tangmen_owned_channel import manual_source as tangmen_manual_source
 if tangmen_manual_source(e,c,settled=True):return True
 for ordinal,stage in enumerate(c.sequence.plan['stages'],1):
  found=[p for p in e.issued.values()if p.get('kind')=='default'and(p.get('root'),p.get('flow'),p.get('generation'),p.get('ordinal'),p.get('skill'))==(c.root,c.flow,c.generation,ordinal,stage['skill'])and p.get('done')is True and getattr(p.get('career_sequence'),'sequence',None)is c.sequence]
  receipt='entry:'+cast['entry_prefix']+f':{ordinal}:{stage["skill"]}'
  receipts=o.store.state.travel['instance']['casts']if c.scope[3]else o.state['receipts']
  if len(found)!=1:return False
  if c.root in(16101001,14101001,20001001) and cast.get('player_relation')is not None:
   if c.root==16101001 and found[0].get('tianfeng_release_source') is c:continue
   from native_player_combat_weiming import settled as player_settled
   if not player_settled(o,e,found[0]):return False
   continue
  if receipt not in receipts:
   from native_player_combat_weiming import settled as player_settled
   from native_player_combat_skills import WUDU_PHOENIX,LEAVES
   if c.root in(18103001,WUDU_PHOENIX)and player_settled(o,e,found[0]):continue
   if c.root==WUDU_PHOENIX and stage['skill']==LEAVES[WUDU_PHOENIX][-2]:
    from native_career_phase_sources import can_damage
    if not can_damage(e,c.sequence.plan['stages'][ordinal-1]['row']):continue
   # 镜像主击由受方扣血、源方确认后登记原阶段反馈，不能伪造本地NPC receipt。
   from native_career_image_transfer import DONE
   done=(e.state or{}).get('status',{}).get(DONE,())
   if not any(row['owner']is o and row['entry']is e and row['phase']is found[0]
      and row['scope']==c.scope and row['key']in done
      for row in getattr(e,'_remote_image_frames',{}).values()):return False
 return True

def lease(e,root,scope,now,*,own=None,for_ui=False):
 m=_module();s=spec(e,root);c=m._rows(e).get(root)
 if not s or c is None:return None
 try:
  mark=_live(e,c)
  fast_tianfeng=(root==16101001 and os.environ.get('TD_FAST_MOVEMENT')=='1')
  if fast_tianfeng and for_ui:
   time_ok=now<c.until
  elif fast_tianfeng:
   from native_career_cast_bridge import TIANFENG_PRECAST_TOLERANCE
   time_ok=(c.eligible_at-TIANFENG_PRECAST_TOLERANCE)<=now<c.until
  else:
   time_ok=c.eligible_at<=now<c.until
  if(mark.get('grouped')is not True or mark.get('terminal')is True or c.index>=len(s['groups'])-1 or c.scope!=tuple(scope)
   or not time_ok or (not(fast_tianfeng and for_ui) and not _settled(c))or _future(own,root,c.generation)):return None
  if e.pending and not(fast_tianfeng and for_ui):
   pending_next=e.pending.get('next_at',now)
   if fast_tianfeng:
    from native_career_cast_bridge import TIANFENG_PRECAST_TOLERANCE
    pending_blocked=now+TIANFENG_PRECAST_TOLERANCE<pending_next
   else:
    pending_blocked=now<pending_next
   if pending_blocked:
    from native_career_tangmen_owned_channel import manual_pending_allows
    if not manual_pending_allows(e,c):return None
  cursor=e.state.get('combos',{}).get(str(root))
  if cursor!=dict(index=c.index+1,until=c.until):return None
  return 'actual_manual_groups',dict(until=c.until,next_index=c.index+1,source_flow=c.flow,source_generation=c.generation,policy=POLICY)
 except(ValueError,KeyError,TypeError,AttributeError,IndexError):return None

def _source(e,root,context):
 c=_module()._rows(e).get(root)
 return c if c is not None and lease(e,root,tuple(context['scope']),e.clock())is not None else None

def empowered_next(e,context):
 c=_source(e,18103001,context)
 if c is not None and _marker(c).get('zhenwu_empowered') is True:
  return SPECS[(0,18103001)]['groups'][c.index+1][0]
 return None


def _candidate(e,root,context):
 s=spec(e,root)
 if not s:return None
 if(root not in e.profile.get('skills',())or not e.handles(root)or e._career_cast_owner.c.profile is not e.profile):raise ValueError('Actual learned manual root required')
 owner=e._career_cast_owner;cast=owner.casts.get((root,context['flow']))
 if not cast or cast.get('charged'):raise ValueError('Actual new uncharged manual request required')
 c=_source(e,root,context);index=c.index+1 if c is not None else 0
 firstflow=_marker(c)['first_flow']if c is not None else context['flow'];firstgen=_marker(c)['first_generation']if c is not None else context['generation']
 from native_career_sequence import _sha
 series='manual:'+_sha((e.actor,profile_fingerprint(e.profile),tuple(context['scope']),root,firstflow,firstgen))[:48]
 out=dict(index=index,first_flow=firstflow,first_generation=firstgen,series=series,combo_key=f'{root}:manual:{series}',count=len(s['groups']))
 if root in(14101001,20001001) and c is not None:
  previous=owner.casts[(root,c.flow)].get('player_relation');current=cast.get('player_relation')
  if (previous is not None or current is not None) and (previous is None or current is None
     or previous.duel!=current.duel or previous.target is not current.target):
   raise ValueError('手动连招续段须使用同一切磋及目标')
 if root==18103001:
  from native_player_combat_weiming import NATIVE,routed
  out[NATIVE]=routed(e,tuple(context['scope']),context['flow'])
  if c is not None and bool(_marker(c).get(NATIVE))!=out[NATIVE]:
   raise ValueError('微明续段须使用同一原入口')
  out['zhenwu_empowered']=c is not None and _marker(c).get('zhenwu_empowered')is True
 return out

def cast_facts(e,context):
 root=context['root'];s=spec(e,root)
 if not s:return context
 mark=_candidate(e,root,context);out=_clone_plain(context)
 out['actual_manual_input']=mark;out['input_segment']=mark['index']+1;out['input_phase']=1
 out.setdefault('fact_origins',{})['actual_manual_input']='exact currently learned originaldeclared group/actual unchargedC2S and previoussealed chargedSource/defaultStore/hold/3sec lease'
 if root in(18103001,16101001,13101001):out['manual_combo_key']=mark['combo_key']
 if root in(11112000,11118001):
  # Originalcallbacks have no pool writer. Existing pure grants are cast-only,
  # exactly3/2,2,3,3 per actualinput;never a second hitgrant.
  out['phase']=s['groups'][mark['index']][0]
 return out

def adapt(e,plan,context):
 root=plan['spell'];s=spec(e,root)
 if not s:return plan
 row=e.row(root);declared=tuple(x for g in s['groups']for x in g)
 original=e.profile.get('_career_enhancement',{}).get('original_rows',{}).get(str(root))or e.rows[root]
 if(tuple(row['subSkills']['values'])!=declared or original['cdLength']!=s['cd']or original['costMP']!=0
  or e.data['entries'][root]['mode']!=s['mode']):raise ValueError('Exact original manual root declared/CD/MP/mode changed')
 mark=context.get('actual_manual_input')
 if mark!=_candidate(e,root,context):raise ValueError('Source-qualified actual manual admission changed')
 mark=dict(mark)
 if root==18103001:
  empowerment=plan['state'].get('career_semantics',{}).get('0',{}).get('statuses',{}).get('empowered:'+mark['combo_key'])
  mark['zhenwu_empowered']=mark['zhenwu_empowered']or bool(empowerment and e.clock()<empowerment['until'])
  from native_player_combat_weiming import NATIVE,WUJI_RANGE_AT,extend_wuji_range,wuji_range_active
  if mark[NATIVE] and not mark['zhenwu_empowered']:
   raise ValueError('原冲盈·微明缺少已付款强化来源')
  if wuji_range_active(e.profile,plan['state'],context['now']):
   mark[WUJI_RANGE_AT]=context['now']
 index=mark['index'];out=_clone_plain(plan)
 from native_career_sequence import _stage
 special=(root==11141026 and context.get('target_super_armor')is True)
 if special:
  # Only currentdescription's already-owned two-hit replacement. Original27
  # PreCast explicitlybinds armor Category10 to11142012. Secondnumeric and
  # repeatedclip remainLOCAL;never invent a hidden FullSkill/learnedchild.
  group=(11141027,11141027);index=len(s['groups'])-1
 else:group=s['groups'][index]
 existing={st['skill']:st for st in out['stages']};stages=[]
 for sid in group:
  st=_clone_plain(existing[sid])if sid in existing else _stage(e,root,sid)
  st['career_actual_phase_precast_required']=True;st['semantic_ordinal']=index+1 if not special else len(stages)+1
  if root==16101001 and index and context['target']:
   cast=e._career_cast_owner.casts[(root,context['flow'])]
   relation=cast.get('player_relation')
   target_state=relation.target_snapshot.state if relation is not None else out['state']
   e.check(st['row'],target_state,context)
  if root==16101001 and index<len(s['groups'])-1:
   from native_skill_cooldowns import effective_gcd_groups
   group_zero,=(g for g in effective_gcd_groups(st['row'],[]) if g['id']==0)
   st['hold']=group_zero['duration_ms']/1000
  if root==18103001 and mark['zhenwu_empowered']:
   from native_player_combat_weiming import NATIVE,project_empowered,project_native_stage
   project_empowered(st['row'])
   if mark[NATIVE]:project_native_stage(e,st,out,context,index)
  if root==18103001 and WUJI_RANGE_AT in mark:extend_wuji_range(st['row'])
  if special:
   st['override']=11142012
   policy='LOCAL currenttwoheavyhits useoriginaldeclared27 numeric and original27armorbehavior11142012;secondnative source unknown'
   st['row']['_current_jingang_local_source']=dict(policy=policy,original_numeric_leaf=11141027)
   st['row']['_local_career_damage_source']=dict(root=root,skill=11141027,policy=policy)
  stages.append(st)
 window=WINDOW_SECONDS
 if root==18103001 and mark[NATIVE]:
  from native_player_combat_weiming import STAGE_WINDOW_MS
  window=STAGE_WINDOW_MS[index]/1000
 out['stages']=stages;out['state'].setdefault('combos',{})[str(root)]=dict(index=0 if special or index==len(s['groups'])-1 else index+1,until=e.clock()+window)
 out[MARKER]=dict(mark,index=index,grouped=True,terminal=special,repeat=bool(_source(e,root,context)),special_jingang=special,policy=POLICY)
 return out

def record_cast(prepared,proposal):
 m=_module();e=prepared.cast.controller;root=proposal['spell'];s=spec(e,root)
 if not s:return
 from native_career_cast_bridge import Commit,_SEAL as CAST_SEAL
 from native_career_sequence import _get,_SEAL as SEQ_SEAL,_row_stamp
 if type(prepared)is not Commit or prepared.seal is not CAST_SEAL:raise ValueError('Actual grouped manual Cast required')
 mark=proposal.get(MARKER);seq=_get(proposal)
 if not mark or not mark.get('grouped')or seq is None or seq.seal is not SEQ_SEAL:return
 if(seq.token not in getattr(e,'_career_sequence_receipts',{})or prepared.action.token not in getattr(e,'_career_action_installed',{})or prepared.cast.owner.store.state is not prepared.store):raise ValueError('Actual grouped manual Cast/Action/Sequence Store required')
 now=prepared.cast.mechanic_context['now'];duration=sum(max(st['hold'],st['delay']/1000)for st in proposal['stages']);head=proposal['stages'][0]['skill'];cursor=proposal['state']['combos'][str(root)]
 c=m.Source(m._SEAL,prepared.cast.owner,e,prepared.cast,seq,root,proposal['flow'],proposal['generation'],mark['index'],tuple(proposal['scope']),profile_fingerprint(e.profile),getattr(prepared.cast.owner.c,'session_nonce',None),prepared.action.token,cursor['until'],now+duration,head,_row_stamp(e,root,head),'')
 if root==16101001:
  proposal[_PAID_TIANFENG]=c
  return
 _publish(e,c)

def _publish(e,c):
 m=_module();m._rows(e)[c.root]=replace(c,signature=m._signature(c))
 cursor=getattr(e,'_career_tick_cursor',None)
 if cursor and tuple(cursor['scope'])==c.scope and cursor['profile']==c.profile and cursor['next_at']>c.eligible_at:e._career_tick_cursor=dict(cursor,next_at=c.eligible_at)

def install_tianfeng(e,plan,now):
 source=plan.pop(_PAID_TIANFENG,None)
 if source is None:return
 # 同一个安装时点开启动作调度和续按窗口。
 state=plan['state'];until=now+WINDOW_SECONDS
 state['combos'][str(source.root)]['until']=until
 hold=source.eligible_at-source.cast.mechanic_context['now']
 _publish(e,replace(source,until=until,eligible_at=now+hold))
 from native_taibai_mechanics import CAREER,LOCAL_RULES
 statuses=state['career_semantics'][str(CAREER)]['statuses']
 empowered=statuses.get('cast:'+plan[MARKER]['combo_key'])
 if empowered is not None:
  empowered['until']=now+LOCAL_RULES['empowered_cast_lease_seconds']

def phase_facts(owner,e,phase,row,facts):
 s=spec(e,phase['root'])
 if not s:return facts
 c=_module()._rows(e).get(phase['root'])
 if c is None:raise ValueError('Actual grouped manual Source missing')
 mark=_live(e,c);source=phase.get('career_sequence')
 if(c.owner is not owner or not any(p is phase for p in e.issued.values())or source is None or source.sequence is not c.sequence
  or source.ordinal!=phase['ordinal']or c.sequence.plan['stages'][source.ordinal-1]['skill']!=row['id']):raise ValueError('Actual grouped manual DEFAULT source required')
 out=_clone_plain(facts);special=mark.get('special_jingang')is True
 out.update(input_segment=source.ordinal if special else c.index+1,input_phase=source.ordinal,ordinal=source.ordinal if special else c.index+1,
  combo_id=mark['series'],last_phase=(c.index==len(s['groups'])-1 and source.ordinal==len(c.sequence.plan['stages'])))
 if c.root in(18103001,16101001,13101001):out['manual_combo_key']=mark['combo_key']
 if c.root==18103001:
  from native_player_combat_weiming import EMPOWERED,NATIVE,WIRE_STAGES,WUJI_RANGE_AT
  out[EMPOWERED]=mark['zhenwu_empowered']
  out[NATIVE]=mark[NATIVE]
  if WUJI_RANGE_AT in mark:out[WUJI_RANGE_AT]=mark[WUJI_RANGE_AT]
  if mark[NATIVE] and c.sequence.plan['stages'][source.ordinal-1]['wire_skill']!=WIRE_STAGES[c.index]:
   raise ValueError('冲盈·微明已付款原动作身份改变')
 out.setdefault('fact_origins',{})['input_segment']='actual sealed groupedmanual Source/physical issuedDEFAULT;automaticchild stays inside same realinput'
 return out

def completion(e,phase,state,context,primary):
 s=spec(e,phase['root'])
 if not s:return None
 c=_module()._rows(e).get(phase['root']);mark=_live(e,c);source=phase.get('career_sequence')
 if source is None or source.sequence is not c.sequence:raise ValueError('Actual groupedmanual completion source required')
 ledger=state.setdefault('status',{}).setdefault(LEDGER,{})
 node=ledger.setdefault(mark['series'],dict(scope=c.scope,root=c.root,count=mark['count'],groups={},special=mark.get('special_jingang',False)))
 if node['scope']!=c.scope or node['root']!=c.root or node['count']!=mark['count']:raise ValueError('Actual manual cumulative input budget changed')
 group=node['groups'].setdefault(str(c.index),dict(flow=c.flow,generation=c.generation,count=len(c.sequence.plan['stages']),phases={}))
 if(group['flow'],group['generation'],group['count'])!=(c.flow,c.generation,len(c.sequence.plan['stages'])):raise ValueError('One manual group cannot have two input owners')
 from native_career_phase_sources import can_damage
 damaging=can_damage(e,c.sequence.plan['stages'][source.ordinal-1]['row'])
 st=group['phases'].setdefault(str(phase['ordinal']),dict(settled=True,damaging=damaging,targets={}))
 if st['damaging']is not damaging:raise ValueError('Manual phase damage ownership changed')
 if primary is not None:
  actor=context.get('target');spawn=context.get('target_generation')
  if type(actor)is not int or type(spawn)is not int:raise ValueError('Actual manual target lifetime required')
  identity=f'{actor}:{spawn}';positive=primary['damage']>0
  if identity in st['targets']and st['targets'][identity]is not positive:raise ValueError('Manual settled phase changed')
  st['targets'][identity]=positive
 wanted=range(mark['count'])if not mark.get('special_jingang')else(c.index,)
 complete=c.index==mark['count']-1 and all(str(i)in node['groups']and len(node['groups'][str(i)]['phases'])==node['groups'][str(i)]['count']for i in wanted)
 common=None
 if complete:
  for i in wanted:
   g=node['groups'][str(i)]
   for ordinal,data in g['phases'].items():
    if not data['damaging']:continue
    hits={a for a,v in data['targets'].items()if v is True};common=hits if common is None else common&hits
 while len(ledger)>64:ledger.pop(next(iter(ledger)))
 return dict(sequence_complete=bool(complete),complete_hit=bool(complete and common),sequence_completion_origin='all actual separateC2S groups and their actualDEFAULTStores;not current one-input schedule alone')

def source_for_next_input(e,root,context,previous_index):
 c=_source(e,root,context)
 return c if c is not None and c.index==previous_index else None
