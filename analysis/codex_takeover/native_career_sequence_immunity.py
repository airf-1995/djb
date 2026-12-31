"""Finite same-cast immunity, sourced from the actual accepted schedule.

No guessed two-second replacement for an until-end request. These leases
describe server control admission only; they do not assert native animation.
"""
import copy,math
from native_career_mechanic_state import profile_fingerprint

POLICY='LOCAL actual paid sequence control lease v1'
KINDS=('control_immunity','control_immunity_request','superarmor_request')

def schedule(e,plan,context):
 from native_career_sequence import validate,minimum_gap
 validate(e,plan,context)
 if not plan.get('_career_sequence'):raise ValueError('Original sealed career schedule required')
 started_at=e.clock()
 elapsed=0.;last=0.;ends=[]
 for s in plan['stages']:
  hold=s['hold'];delay=s['delay']/1000
  if any(type(v)not in(int,float)or not math.isfinite(v)or v<0 for v in(hold,delay)):raise ValueError('Finite actual stage timing required')
  last=elapsed+delay
  elapsed+=max(hold,delay+minimum_gap(s))if delay else hold
  ends.append(started_at+max(elapsed,last))
 seconds=max(.001,elapsed,last)
 if seconds>120:raise ValueError('Bounded actual sequence lifetime required')
 timing=dict(root=plan['spell'],flow=plan['flow'],generation=plan['generation'],
  scope=tuple(context['scope']),until=started_at+seconds,phase_ends=ends,profile=profile_fingerprint(e.profile),policy=POLICY)
 if plan.get('_current_taibai_feiyan_timing'):
  timing['started_at']=started_at
 if (e.profile['id'],plan['spell'])==(3,13108001):
  from native_entry_skills import damaging
  strike_ends=[end for stage,end in zip(plan['stages'],ends) if damaging(stage['row'])]
  timing['nusao_guard_until']=strike_ends[2]
 return timing

def _pending(e,root,key,context):
 p=e.pending
 if not p:return None
 plan=p['plan'];parts=str(key).split(':')
 if(parts!=[str(root),str(plan['flow']),str(plan['generation'])]or plan['spell']!=root
    or plan['generation']!=e.generation or tuple(plan['scope'])!=tuple(context['scope'])):return None
 source=plan.get('_career_sequence')
 from native_career_sequence import Sequence,_SEAL,_payload
 if(type(source)is not Sequence or source.seal is not _SEAL or source.controller is not e
    or source.payload_sha256!=_payload(source)or source.profile_sha256!=profile_fingerprint(e.profile)):return None
 return plan

def route(e,actions,state,context):
 """Called inside the one detached ActionOwner before its Store write."""
 from native_career_state_patch import clone_plain
 if not actions:return clone_plain(state),[]
 out=clone_plain(state);result=[];now=context.get('now',e.clock())
 for original in actions:
  a=clone_plain(original)
  if a['kind']=='end_sequence_control_immunity'and a.get('reason')=='expired_kuang_channel':
   leases=out.get('status',{}).get('career_effect_leases',{}).values()
   if any(lease.get('source')==19108001 and lease.get('cast_key')==a.get('cast_key')
          and lease.get('sequence_owner')and active(e,lease,now)for lease in leases):continue
  if a['kind']=='end_sequence_control_immunity'and a.get('source_root',0)<=0:
   root=str(a.get('cast_key','')).split(':')[0]
   if root.isdecimal()and int(root)in e.profile.get('skills',()):a['source_root']=int(root)
  if a['kind']not in KINDS or not(a.get('until_sequence_end')or a.get('until_phase_end')):
   result.append(a);continue
  root=a.get('source_root',context.get('root'));key=a.get('cast_key');meta=None
  draft=context.get('_career_immunity_schedule')
  if(type(draft)is dict and draft.get('policy')==POLICY and draft['root']==root
     and draft['scope']==tuple(context['scope'])and draft['generation']==e.generation+1
     and draft['profile']==profile_fingerprint(e.profile)):
   key=f'{root}:{draft["flow"]}:{draft["generation"]}';meta=copy.deepcopy(draft)
   if e.profile['id']==12 and root in(11151601,11150401):
    tag='high_channel'if root==11151601 else'burst_armor'
    channel=out['career_semantics']['12']['statuses'][tag]
    if channel['cast_key']!=key:raise ValueError('长生施展霸体必须对应本次已付款阶段')
    channel['until']=draft['until']
   if (e.profile['id'],root)==(3,13108001):
    channel=out['career_semantics']['3']['statuses']['nusao_channel']
    if channel['cast_key']!=key:raise ValueError('怒扫施展来源改变')
    channel['until']=draft['until'];channel['guard_until']=draft['nusao_guard_until']
    meta['until']=channel['guard_until']
  elif(e.profile['id'],root)==(3,13108001):
   status=out.get('career_semantics',{}).get('3',{}).get('statuses',{}).get('nusao_channel')
   if status:
    key=status.get('cast_key');plan=_pending(e,root,key,context)
    if plan and now<status['guard_until']:
     meta=dict(root=root,flow=plan['flow'],generation=plan['generation'],scope=tuple(context['scope']),
      until=status['guard_until'],profile=profile_fingerprint(e.profile),policy=POLICY)
  elif a.get('until_phase_end'):
   plan=(e.pending or{}).get('plan');key=f'{root}:{context.get("flow")}:{e.generation}'
   if plan and _pending(e,root,key,context):
    ordinal=context.get('physical_ordinal',context.get('ordinal',0))
    if type(ordinal)is int and 1<=ordinal<=len(plan['stages']):
     stage=plan['stages'][ordinal-1]
     if stage['skill']==context.get('phase'):
      meta=dict(root=root,flow=plan['flow'],generation=e.generation,scope=tuple(context['scope']),
       until=now+max(.001,stage['hold']-stage['delay']/1000),profile=profile_fingerprint(e.profile),policy=POLICY)
  if meta is None or not now<meta['until']:
   a['_sequence_immunity_unresolved']='Actual current paid schedule/status unavailable;no fixed duration substituted'
  else:
   a['seconds']=meta['until']-now;a['cast_key']=key;a['_sequence_immunity']=meta
  result.append(a)
 return out,result

def active(e,lease,now):
 meta=lease.get('sequence_owner')
 plan=(e.pending or{}).get('plan',{})
 if not meta:return True
 if not(meta.get('policy')==POLICY and meta.get('generation')==e.generation
  and meta.get('profile')==profile_fingerprint(e.profile)and tuple(meta.get('scope',()))==e.scope
  and plan.get('spell')==meta['root']and plan.get('flow')==meta['flow']and plan.get('generation')==meta['generation']):return False
 if(e.profile['id'],meta['root'])==(10,11132005)and plan.get('_hualong_fusion'):
  s=(e.state or{}).get('career_semantics',{}).get('10',{}).get('statuses',{}).get('hualong_channel')
  return bool(s and(s['root'],s['flow'],s['generation'])==(meta['root'],meta['flow'],meta['generation'])and now<plan['_hualong_fusion']['until'])
 if now<meta['until']:return True
 if (e.profile['id'],meta['root'])==(12,11150401):
  key=f'{meta["root"]}:{meta["flow"]}:{meta["generation"]}'
  if not _pending(e,meta['root'],key,dict(scope=e.scope)):return False
  return any(p.get('root')==meta['root']and p.get('flow')==meta['flow']
   and p.get('generation')==meta['generation']and p.get('skill')in(11150403,11150404)
   and p.get('kind')=='default'and p.get('last')is True and p.get('done')is not True
   and e.authorize(raw)is p and now<p['expires']for raw,p in e.issued.items())
 if (e.profile['id'],meta['root'])==(12,11151601)and plan.get('_career_sequence'):
  return any(p.get('root')==meta['root']and p.get('flow')==meta['flow']
   and p.get('generation')==meta['generation']and p.get('skill')==meta['root']
   and p.get('kind')=='default'and e.authorize(raw)is p and now<p['expires']
   for raw,p in e.issued.items())
 if ((e.profile['id']==1 and meta['root']==16106001 and plan.get('_current_taibai_feiyan_timing'))
     or (e.profile['id'],meta['root'])==(8,19108001)and _pending(e,meta['root'],lease['cast_key'],dict(scope=e.scope))):
  # 失败重试/轮询延迟不能提前结束免控；只借当前原生阶段的有限授权期限。
  if meta['root']==16106001:
   owner=getattr(e,'_career_cast_owner',None)
   player=getattr(owner.c,'player_combat',None) if owner is not None else None
   wave=player.zhenwu_area if player is not None else None
   if (wave is not None and wave.phase['root']==meta['root']
       and wave.phase['flow']==meta['flow'] and wave.phase['generation']==meta['generation']
       and e.authorize(wave.batch.selection.packet)is wave.phase and now<wave.phase['expires']):
    return True
  remaining=e.pending['index']<len(plan['stages'])
  return any(p.get('root')==meta['root']and p.get('kind')=='default'
   and(p.get('done')is not True or remaining)and e.authorize(raw)is p
   and now<p['expires']for raw,p in e.issued.items())
 return False

def end(leases,action,scope):
 key=action.get('cast_key');root=action.get('cause_skill',action.get('source_root'))
 removed=[]
 for tag,row in list(leases.items()):
  if(tuple(row.get('scope',()))==scope and row.get('kind')in('immunity','superarmor')
     and(key is not None and row.get('cast_key')==key or key is None and row.get('source')==root)):
   removed.append(tag);del leases[tag]
 return removed
