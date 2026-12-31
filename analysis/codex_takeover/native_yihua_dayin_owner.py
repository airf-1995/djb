"""Source-qualified actual Dayin image periodic damage on original Tick.

Original own numeric group20003201 is physically bound to20003001 tips.
The callback/timing was not recovered: LOCAL one current pulse/second,
circle350 from original scalar,at most5,only delivered active owned image5s.
No hidden learned child,primary recursion,mirror alias,writer or timer.
"""
from dataclasses import dataclass,replace
from pathlib import Path
from functools import lru_cache
import copy,json,hashlib,math
from native_career_mechanic_state import profile_fingerprint
from native_career_sequence import _sha
from native_career_target_registry import point,within,selected
from native_career_image_owner import ImageOwner,NS,POSE_POLICY

ROOT=20003001;LEAF=20003201;WUQU=20008010;QISHA=20008020;POJUN=20008030
KEY='career_yihua_dayin_periodic';CAP='yihua_dayin_source';ATTR='_career_yihua_dayin_sources';_SEAL=object()
RADIUS=350.;INTERVAL=1.;MAX_PULSES=5
POLICY='LOCAL active-delivered Dayin image1s/circle350/fixed owned5s;original own-tip20003201 numeric-only,no alias/no hidden issue'
SOURCE='static/feature_resources/runtime_20261029_082307/skills.json'
FILE_SHA='a846fa8b1abc1e578dc83afb69212fad519e3ab218ccd640ba586a3fedeb4c2e'
ROW_SHA='8fd6040ec361118dfbde22e336e896fd986f84130d2b252f3c09614465ca2113'
WORDS=(8,9,1036181832,1052959048,0)
HERE=Path(__file__).resolve().parent
def enabled(e):return e.profile.get('id')==9 and e.profile.get('_description_semantics_enabled')is True
def _hash_json(v):return hashlib.sha256(json.dumps(v,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
@lru_cache(maxsize=1)
def _source_json():
 raw=(HERE/SOURCE).read_bytes()
 if hashlib.sha256(raw).hexdigest()!=FILE_SHA:raise ValueError('Original Dayin prefix capture changed')
 rows=[r for r in json.loads(raw)['rows']if r['id']==LEAF]
 if len(rows)!=1 or _hash_json(rows[0])!=ROW_SHA or tuple(rows[0]['words'][24:29])!=WORDS:raise ValueError('Exact original Dayin numeric row required')
 from native_knack_semantics import resources
 defs=resources()['catalog']['definitions']
 for sid in(WUQU,QISHA,POJUN):
  r=defs[str(sid)]
  if r['level_group_ids']!=[str(LEAF)]or r['level_group_tip_ids']!=[str(ROOT)]:raise ValueError('Original Dayin physical own damage-tip binding changed')
 return json.dumps(rows[0],sort_keys=True,separators=(',',':'))
def numeric():return json.loads(_source_json())
def _form(e):
 from native_knack_effects import expand_groups
 groups=[g for g in(WUQU,QISHA,POJUN)if g in e.profile.get('_knack_deco_groups',())]
 if len(groups)>1:raise ValueError('Exclusive Dayin current form required')
 if groups and not set(expand_groups(groups))<=set(e.profile.get('deco_ids',())):raise ValueError('Committed physical Dayin form required')
 return groups[0]if groups else 0
def _missing(e):
 r=e.row(ROOT)
 return(r['words'][24:29]==[0]*5 and r.get('logicFunction','0x0')=='0x0'and not r.get('subSkills',{}).get('values')
  and not r.get('functions',{}).get('LogicFunc',{}).get('frames'))
def _active(e,owner,context):
 """Do not accept caller image.exists flags or an unsent future endpoint."""
 from native_career_image_runtime import get
 b=get(owner,e)
 if(type(b)is not ImageOwner or b.owner is not owner or b.e is not e or tuple(context.get('scope',()))!=b.scope
  or b.scope!=e.scope or b.nonce!=getattr(owner.c,'session_nonce',None)):
  raise ValueError('Actual current Dayin ImageOwner required')
 blob=b._last_image_blob
 if(type(blob)is not str or hashlib.sha256(blob.encode()).hexdigest()!=b._last_image_blob_sha
  or b._last_image_profile_sha!=profile_fingerprint(e.profile)or not b._installed):raise ValueError('Original installed image snapshot proof required')
 snapshot=json.loads(blob);current=(e.state or{}).get(NS,{})
 # The exact image namespace is sole ImageOwner territory. Other career
 # status/HP changes do not invalidate its delivered position proof.
 if _hash_json(snapshot)!=_hash_json(current):raise ValueError('Image namespace changed outside original owner')
 row=current.get('entities',{}).get('dayin');image=b.augment(dict(context),purpose='dayin').get('image')
 if(not row or not image or image.get('purpose')!='dayin'or row.get('purpose')!='dayin'
  or row.get('phase')!='active'or row.get('pose_origin')!=POSE_POLICY or row.get('client_observed')is not False
  or type(row.get('transport_write'))is not int or not 0<row['transport_write']<=b._write
  or row.get('source_root')!=ROOT or row['actor']!=image['actor']or row['parent_cast']!=image['parent_cast']
  or point(row['physical'])!=point(image['position'])or not owner.clock()<row['until']):
  raise ValueError('Actual delivered active Dayin image/pose/lifetime required')
 if(ROOT not in e.profile.get('skills',())or not e.handles(ROOT)or not _missing(e)):
  raise ValueError('Current learned missing-source Dayin root required;restored source wins')
 parent=str(row['parent_cast']).split(':')
 if len(parent)!=3 or parent[0]!=str(ROOT)or any(not v.isdigit()for v in parent):raise ValueError('Original Dayin parent cast identity required')
 generation,flow=map(int,parent[1:]);paid=owner.casts.get((ROOT,flow))
 if(paid is None or paid.get('charged')is not True or paid.get('entry_generation')!=generation
  or paid.get('entry_controller')!=id(e)):raise ValueError('Actual original paid Dayin cast required')
 return b,copy.deepcopy(row),image,paid

@dataclass(frozen=True)
class Field:
 seal:object;key:str;owner:object;entry:object;image_owner:object;actor:int;parent:str;scope:tuple;profile:str;nonce:str
 until:float;first_seen:float;form:int;paid:object;source:dict;signature:str
 def __deepcopy__(self,memo):return self
def _signature(f):return _sha((f.key,id(f.owner),id(f.entry),id(f.image_owner),f.actor,f.parent,f.scope,f.profile,f.nonce,f.until,f.first_seen,f.form,id(f.paid),f.source,POLICY))
def _tables(e):
 r=getattr(e,ATTR,None)
 if r is None:r={};setattr(e,ATTR,r)
 return r

def _cancel_pending(e,key):
 """Only this sealed image's unsent geometry;never another effect/path."""
 f=_tables(e).get(key)
 if f is None or f.seal is not _SEAL or f.signature!=_signature(f):return
 from native_career_target_motion_bridge import ATTR as MOTION
 prefix='dayin-gather:'+key+':'
 for bridge in getattr(e,MOTION,{}).values():
  for identity,row in list(bridge.rows.items()):
   pending=row.get('pending')
   if(pending is not None and pending.bridge is bridge and pending.raw is None
    and pending.event_id.startswith(prefix)
    and any(a.get('dayin_gather_source')==key and a.get('source_root')==ROOT for a in pending.job.authority.actions)):
    bridge.service.discard(pending.job);bridge.rows.pop(identity,None)
def _field(e,owner,context):
 b,row,image,paid=_active(e,owner,context)
 key='dayin-periodic:'+_sha((id(e),id(b),row['actor'],row['parent_cast'],row['until'],b.scope,b.nonce,profile_fingerprint(e.profile)))
 fields=_tables(e);f=fields.get(key)
 if f is None:
  f=Field(_SEAL,key,owner,e,b,row['actor'],row['parent_cast'],b.scope,profile_fingerprint(e.profile),b.nonce,row['until'],owner.clock(),_form(e),paid,numeric(),'')
  f=replace(f,signature=_signature(f));fields[key]=f
  for k,x in list(fields.items()):
   if k!=key:_cancel_pending(e,k);fields.pop(k,None)
 if(f.seal is not _SEAL or f.signature!=_signature(f)or f.owner is not owner or f.entry is not e or f.image_owner is not b
  or f.form!=_form(e)or f.paid is not paid or f.source!=numeric()):raise ValueError('Actual Dayin field source changed')
 return f,row
def _record(e,f):
 r=(e.state or{}).get('status',{}).get(KEY)
 return r if r and r.get('cap')==f.key else dict(cap=f.key,index=0,next=f.first_seen,cd_done=False,gathered=[])
def _due(e,f,context):
 r=_record(e,f)
 if type(r.get('index'))is not int or not 0<=r['index']<=MAX_PULSES:raise ValueError('Finite Dayin current pulse budget required')
 return r,r['index']<MAX_PULSES and context['now']>=r['next']and context['now']<f.until

def prepare_tick(e,state,facts,registry):
 if not enabled(e):return state,[]
 from native_career_state_patch import clone_plain
 out=clone_plain(state);actions=[]
 try:f,row=_field(e,registry.owner,facts)
 except ValueError:
  # Ground/transport/follow gaps suspend,not fake arrival or backfill. The
  # old source counter may remain transient until normal expiry cleanup.
  old=out.get('status',{}).get(KEY)
  for key in list(_tables(e)):_cancel_pending(e,key)
  if old and facts['now']>=old.get('until',0):out['status'].pop(KEY,None)
  return out,actions
 before,due=_due(e,f,facts)
 if not due:return out,actions
 center=point(row['physical']);targets=within(registry,center,RADIUS);pulse=before['index']+1
 for t in targets:
  actions.append(dict(kind='owned_periodic_damage',source_root=ROOT,coefficient_from_root=ROOT,**{CAP:f.key},target=t.actor,target_generation=t.generation,
   dayin_pulse=pulse,image_actor=f.actor,image_revision=row['revision'],image_center=list(center),image_write=row['transport_write'],
   actual_target_count=len(targets),multiplier=1.,determination_multiplier=1.1 if f.form==WUQU else 1.,maximum_range_cm=10000,
   counter_receipt=f.key+':'+str(pulse),trigger_recursive=False,resources_consumed=False,coefficient_policy=POLICY))
 out.setdefault('status',{})[KEY]=dict(cap=f.key,index=pulse,next=facts['now']+INTERVAL,cd_done=before['cd_done'],gathered=copy.deepcopy(before.get('gathered',[])),until=f.until)
 return out,actions

def _action(e,a,context):
 f=_tables(e).get(a.get(CAP))
 if f is None:raise ValueError('Unknown actual Dayin source key')
 current,row=_field(e,f.owner,context)
 if current is not f:raise ValueError('Current original Dayin image source changed')
 r,due=_due(e,f,context)
 if(not due or a.get('kind')!='owned_periodic_damage'or a.get('source_root')!=ROOT or a.get('coefficient_from_root')!=ROOT
  or a.get('dayin_pulse')!=r['index']+1 or a.get('image_actor')!=f.actor or a.get('image_revision')!=row['revision']
  or tuple(a.get('image_center',()))!=point(row['physical'])or a.get('image_write')!=row['transport_write']
  or a.get('counter_receipt')!=f.key+':'+str(a['dayin_pulse'])or a.get('trigger_recursive')is not False
  or a.get('resources_consumed')is not False or a.get('coefficient_policy')!=POLICY or a.get('multiplier')!=1.
  or a.get('determination_multiplier')!=(1.1 if f.form==WUQU else 1.)or a.get('maximum_range_cm')!=10000):raise ValueError('Exact current delivered-image Dayin pulse action required')
 from native_career_target_registry import bind
 reg=bind(f.owner,e,context);found=within(reg,point(row['physical']),RADIUS);t=selected(reg,a.get('target'))
 if t not in found or t.generation!=a.get('target_generation')or a.get('actual_target_count')!=len(found):raise ValueError('Actual Dayin pulse current NPC circle/lifetime changed')
 return f,row
def coefficient(e,a,context,source):
 if CAP not in a:return None
 if source!=ROOT:raise ValueError('Actual Dayin source root required')
 f,row=_action(e,a,context)
 from native_dungeon_damage import player_from_profile,_raw_node
 data=player_from_profile(e.profile,e.actor,position=context['position']).skill_catalog
 base=_raw_node(e.row(ROOT));value=_raw_node(f.source)
 base.update(fields=copy.deepcopy(value['fields']),has_logic=False,functions={},declared_subskills=[],selection=dict(distanceMin=0,distanceMax=RADIUS,range=RADIUS),source=POLICY)
 data['nodes'][str(ROOT)]=base;return ROOT,None,ROOT,True,data
def caster(e,a,context,value):
 if CAP not in a:return value
 _,row=_action(e,a,context);return replace(value,position=point(row['physical']),attack_source_actor=row['actor'],adapter_notes=(*value.adapter_notes,POLICY))
def metadata(a):return{CAP:a[CAP],'dayin_pulse':a['dayin_pulse'],'dayin_image_actor':a['image_actor'],'dayin_image_revision':a['image_revision'],'dayin_center':a['image_center']}if CAP in a else{}
def validate_actions(e,actions,context):
 seen=set()
 for a in actions:
  if CAP not in a:continue
  _action(e,a,context);key=(a[CAP],a['dayin_pulse'],a['target'])
  if key in seen:raise ValueError('One Dayin current pulse cannot damage target twice')
  seen.add(key)
 return True
def validate_proposal(p):
 seen=set()
 for q in p.quotes:
  d=q['damage_plan'];key=d.get(CAP)
  if key is None:continue
  f=_tables(p.controller).get(key)
  if f is None:raise ValueError('Actual quoted Dayin source absent')
  current,row=_field(p.controller,p.owner,dict(scope=p.scope));r,due=_due(p.controller,current,dict(now=p.controller.clock()))
  identity=(key,d['dayin_pulse'],q['target'])
  if(current is not f or not due or d['dayin_pulse']!=r['index']+1 or identity in seen
   or d.get('dayin_image_revision')!=row['revision']or tuple(d.get('dayin_center',()))!=point(row['physical'])):raise ValueError('Quoted actual Dayin source/pulse/pose changed')
  seen.add(identity)
 return True
def next_due(e,now):
 if not enabled(e):return None
 owner=getattr(e,'_career_tick_owner',None)or getattr(e,'_career_cast_owner',None)
 if owner is None or e.scope is None:return None
 try:f,_=_field(e,owner,dict(scope=e.scope))
 except ValueError:return None
 r=_record(e,f)
 return max(now+.25,r['next'])if r['index']<MAX_PULSES else None

def _post_effects(action,extra,state,context):
 """Apply target-stat leases AFTER quote;never reroll/alter triggering HP."""
 from native_career_action_owner import _fingerprint,validate
 import native_career_effects as effects
 if not extra and state==action.state:return action
 old=action.primitive
 added=effects.prepare(action.controller,extra,state,context,registry=action.registry,cooldowns=action.owner.cooldowns,allocator_start=old.after_serial)
 if added.after_serial!=old.after_serial:raise ValueError('Dayin postquote cannot allocate native Buff instances')
 targets={p.target.actor:p for p in old.targets};quoted={p.actor:p for p in action.targets}
 for patch in added.targets:
  if patch.changes or patch.target.actor not in quoted:raise ValueError('Dayin postquote only binds already-quoted target stat CAS')
  original=quoted[patch.target.actor]
  if patch.target.node is not original.node or patch.target.before!=original.before or patch.target.generation!=original.generation:raise ValueError('Dayin postquote target lifetime differs from original quote')
  targets.setdefault(patch.target.actor,patch)
 before=dict(old.cooldown_before);after=dict(old.cooldown_after)
 for k,v in added.cooldown_before:
  if k in before and before[k]!=v:raise ValueError('Dayin postquote cooldown baseline conflict')
  before[k]=v
 for k,v in added.cooldown_after:
  if k in after:raise ValueError('Dayin cooldown adjustment must have exactly one postquote owner')
  after[k]=v
 primitive=replace(old,state=added.state,packets=(*old.packets,*added.packets),targets=tuple(targets[k]for k in sorted(targets)),
  cooldown_before=tuple(sorted(before.items())),cooldown_after=tuple(sorted(after.items())),
  deferred=(*old.deferred,*added.deferred),applied=(*old.applied,*added.applied),payload_sha256='')
 primitive=replace(primitive,payload_sha256=effects._fingerprint(primitive))
 out=replace(action,primitive=primitive,state=copy.deepcopy(added.state),packets=(*action.packets,*added.packets),
  unexecuted_deferred=(*action.unexecuted_deferred,*added.deferred),applied=(*action.applied,*added.applied),payload_sha256='')
 out=replace(out,payload_sha256=_fingerprint(out));validate(out,cooldowns=action.owner.cooldowns);return out

def finish_actions(e,action,routed,context):
 """Real same-pulse positive results only;no primary hit callback recursion."""
 if not enabled(e):return action,list(routed)
 requests=[a for a in routed if CAP in a]
 if not requests:return action,list(routed)
 if len({(a[CAP],a['dayin_pulse'])for a in requests})!=1:raise ValueError('One current Dayin field/pulse per original Tick')
 f,row=_action(e,requests[0],context);extra=[];gathers=[];state=copy.deepcopy(action.state)
 budget=state['status'][KEY]
 positive=[q for q in action.quotes if q['damage_plan'].get(CAP)==f.key and q['damage_plan']['damage']>0
  and any(h.get('hit')is True for h in q['damage_plan']['hits'])]
 if f.form==QISHA and not budget['cd_done']:
  from native_career_owner_facts import _kind
  for q in positive:
   target=selected(action.registry,q['target']);boss=_kind(target)[1]
   if boss is True or boss is None and action.registry.private and target.node is action.owner.boss:
    extra.append(dict(kind='cooldown',source_root=ROOT,skill=ROOT,delta_ms=-1000,
     feature='dayin.qisha_once_first_positive_boss',policy='LOCAL existing Yihua1s per accepted cast;not per enemy or per pulse'))
    budget['cd_done']=True;break
 if f.form==POJUN and len(positive)>=2:
  for q in positive:
   if q['damage_plan'].get('killed'):continue
   extra.append(dict(kind='target_stat_modifier',source_root=ROOT,target=q['target'],seconds=10,
    modifiers={'tenacity_multiplier':.8},feature='dayin.pojun_tenacity',
    policy='LOCAL described resilience proxy to existing fAntiCriticalHitRate/fight40 tenacity only;not full native resilience or critical-damage resistance'))
 gathered={tuple(v)for v in budget.get('gathered',[])}
 for q in positive:
  if q['damage_plan'].get('killed'):continue
  identity=(q['target'],q['generation'])
  if identity in gathered:continue
  gathered.add(identity)
  gathers.append(dict(kind='target_displacement_request',source_root=ROOT,target=q['target'],mode='pull_to_effect_center',
   dayin_gather_source=f.key,dayin_pulse=requests[0]['dayin_pulse'],image_actor=f.actor,image_revision=row['revision'],
   image_center=list(point(row['physical'])),image_write=row['transport_write'],maximum_range_cm=10000,
   trigger_recursive=False,policy='LOCAL one gather per actual image/enemy generation at first positive pulse;actual native terrain/Store required'))
 budget['gathered']=[list(v)for v in sorted(gathered)]
 action=_post_effects(action,extra,state,context)
 hearts=[h for h in e.profile.get('_longzhu_effects',())if h['position']==4 and h['current']==29401]
 if(hearts and len(hearts)==1 and hearts[0]['skill_group_ids']==[ROOT]
  and [d['mID']for d in hearts[0]['behavior_decorators']]==[90401]
  and positive and context['now']+INTERVAL>=f.until):
  import native_career_action_owner as actions
  rng=actions.staged_owner_rng(action);gain=rng.rng.random()<.9
  action=actions.with_owner_rng(action,rng)
  if gain:
   changes=dict(action.power_changes);current,maximum=changes.get(9,context['powers'][9])
   pair=(min(maximum,current+10),maximum)
   if pair!=(current,maximum):
    changes[9]=pair
    action=replace(action,power_changes=tuple(sorted(changes.items())),payload_sha256='')
    action=replace(action,payload_sha256=actions._fingerprint(action));actions.validate(action,cooldowns=action.owner.cooldowns)
 if gathers:
  from native_career_action_owner import _fingerprint
  diagnostics=tuple(dict(a,executed=False,reason='Actual delivered Dayin image gather requires original four-point terrain owner')for a in gathers)
  action=replace(action,unexecuted_deferred=(*action.unexecuted_deferred,*diagnostics),payload_sha256='')
  action=replace(action,payload_sha256=_fingerprint(action))
 return action,[*routed,*gathers]

def gather_center(authority,a):
 if a.get('dayin_gather_source')is None:return None
 from native_career_target_motion import EffectAuthority
 import native_career_action_owner as actions
 if type(authority)is not EffectAuthority or type(authority.source)is not actions.ActionsProposal:raise ValueError('Actual sealed Dayin pulse ActionOwner required')
 p=authority.source;e=p.controller;actions.validate(p,cooldowns=p.owner.cooldowns)
 f=_tables(e).get(a['dayin_gather_source'])
 if f is None:raise ValueError('Actual delivered Dayin gather source missing')
 current,row=_field(e,p.owner,dict(scope=p.scope));quotes=[q for q in p.quotes if q['target']==a.get('target')and q['damage_plan'].get(CAP)==f.key]
 if(current is not f or len(quotes)!=1 or a.get('source_root')!=ROOT or a.get('mode')!='pull_to_effect_center'
  or a.get('image_actor')!=f.actor or a.get('image_revision')!=row['revision']or a.get('image_write')!=row['transport_write']
  or tuple(a.get('image_center',()))!=point(row['physical'])):raise ValueError('Current Dayin gather delivered-image identity/pose differs')
 q=quotes[0];d=q['damage_plan']
 if d['damage']<=0 or d.get('killed')or d['dayin_pulse']!=a.get('dayin_pulse')or tuple(d['dayin_center'])!=point(row['physical']):raise ValueError('Dayin gather needs exact current positive original pulse')
 return point(row['physical'])

def prepare_motion(e,action,context,store_draft,routed):
 requests=[a for a in routed if a.get('dayin_gather_source')is not None]
 if not requests:return None
 from native_career_target_motion_bridge import begin_or_ready
 ctx=dict(context,target_motion_actions=requests,event_id='dayin-gather:'+requests[0]['dayin_gather_source']+':'+str(requests[0]['dayin_pulse']))
 return begin_or_ready(action.owner,e,action,ctx,store_draft=store_draft)
def motion_pending(value):
 from native_career_target_motion_bridge import Pending
 return isinstance(value,Pending)
def motion_signature(value):
 from native_shaolin_array_owner import motion_signature as signature
 return signature(value)
def validate_motion(value,store):
 from native_shaolin_array_owner import validate_motion as validate
 return validate(value,store)
def install_motion(owner,e,value):
 from native_career_target_runtime import installed
 return installed(owner,e,value)
