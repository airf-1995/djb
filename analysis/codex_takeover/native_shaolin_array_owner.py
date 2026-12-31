"""Actual paid ARRAY field on the existing Tick/ActionOwner transaction.

LOCAL numeric policy reuses the already approved zero-damage Shaolin BASIC
template, not an alleged original ARRAY child. Only its five numeric words
are copied. No donor decorators, callbacks, hidden issue, timer or Store.
"""
from dataclasses import dataclass,replace
import copy,math
from native_career_mechanic_state import NAMESPACE,profile_fingerprint
from native_career_target_registry import point,within,selected
from native_career_sequence import _sha

ROOT=11001800;BASIC=11001001;LEAF=11001101
WUQU=11001010;QISHA=11001009;POJUN=11001008
ATTR='_career_shaolin_array';KEY='career_shaolin_array';CAP='shaolin_array_source'
_SEAL=object();SECONDS=6.;INTERVAL=1.;RADIUS=500.;END_GRACE=.25
POLICY='LOCAL ARRAY numeric-only approved Shaolin BASIC template1.0;no donor knobs/callback/hidden issue'

def enabled(e):return e.profile.get('id')==6 and e.profile.get('_description_semantics_enabled')is True
def _missing(e):
 r=e.row(ROOT)
 return(r.get('words',[])[24:29]==[0]*5 and r.get('logicFunction','0x0')=='0x0'
  and not r.get('subSkills',{}).get('values')and not r.get('functions',{}).get('LogicFunc',{}).get('frames'))
def claim(e,a,facts=None):
 if not enabled(e)or a.get('kind')!='periodic_area_damage'or a.get('source_root')!=ROOT:return False
 if facts is None:return False
 try:f=_live(e,_service(e)['current'],facts)
 except(ValueError,KeyError):return False
 return(a.get('coefficient_from_root')==ROOT and a.get('radius_cm')==f.radius
  and a.get('interval_seconds')==INTERVAL and a.get('form_snapshot')==f.form
  and tuple(a.get('origin')or())==f.origin and a.get('trigger_recursive')is False
  and a.get('require_trusted_registry')is True and a.get('require_scene_position_revalidation')is True)
def _service(e):
 s=getattr(e,ATTR,None)
 if s is None:s=dict(current=None,caps={});setattr(e,ATTR,s)
 return s
def _cancel_pending(e,key):
 """Discard only this field's own unsent geometry;not unrelated effects."""
 if not key:return
 from native_career_target_motion_bridge import ATTR as MOTION
 prefix='array-push:'+key+':'
 for bridge in getattr(e,MOTION,{}).values():
  for identity,row in list(bridge.rows.items()):
   pending=row.get('pending')
   if(pending is not None and pending.bridge is bridge and pending.raw is None
    and pending.event_id.startswith(prefix)and any(a.get('shaolin_array_knockback')==key for a in pending.job.authority.actions)):
    bridge.service.discard(pending.job);bridge.rows.pop(identity,None)
def _selected(e):
 from native_knack_effects import expand_groups
 groups=[g for g in(WUQU,QISHA,POJUN)if g in e.profile.get('_knack_deco_groups',())]
 if len(groups)>1:raise ValueError('Mutually exclusive ARRAY forms required')
 if groups and not set(expand_groups(groups))<=set(e.profile.get('deco_ids',())):raise ValueError('Actual ARRAY physical selection required')
 return groups[0]if groups else 0
def numeric(e):
 """Unselected approved template; never e.stage_row(BASIC,...) overlays."""
 from native_basic_attacks import resources
 from native_basic_attack_damage import project,MARKER
 if not _missing(e):raise ValueError('Recovered original ARRAY source must replace LOCAL policy')
 if BASIC not in e.profile['skills']or not e.handles(BASIC):raise ValueError('Learned Shaolin BASIC numeric policy required')
 d=resources()
 if d['entries'][BASIC]['input_groups'][0]!=[LEAF]:raise ValueError('Unique original BASIC first input changed')
 r=project(e.profile,BASIC,d['rows'][LEAF])
 if MARKER not in r:raise ValueError('Existing approved zero-damage BASIC policy required')
 return copy.deepcopy(r),copy.deepcopy(r[MARKER])

@dataclass(frozen=True)
class Field:
 seal:object;key:str;owner:object;entry:object;token:object;paid:object;scope:tuple;profile:str;nonce:object
 flow:int;generation:int;origin:tuple;start:float;until:float;form:int;row:dict;numeric_source:dict;signature:str
 @property
 def radius(self):return RADIUS*2 if self.form==QISHA else RADIUS
 def __deepcopy__(self,memo):return self
def _signature(c):return _sha((c.key,id(c.owner),id(c.entry),id(c.token),id(c.paid),c.scope,c.profile,c.nonce,c.flow,c.generation,c.origin,c.start,c.until,c.form,c.row,c.numeric_source,POLICY))

def record_cast(prepared,proposal):
 """After successful original Cast Store and ActionOwner installation only."""
 if prepared is None:return
 from native_career_cast_bridge import Commit,_SEAL as SEAL,_payload
 if type(prepared)is not Commit or prepared.seal is not SEAL:raise ValueError('Actual sealed ARRAY Cast commit required')
 e=prepared.cast.controller
 if not enabled(e)or proposal['spell']!=ROOT:return
 if not _missing(e):return
 c=prepared.cast;o=c.owner
 if(proposal.get('_career_cast')is not c or c.payload_sha256!=_payload(c)
    or prepared.action.token not in getattr(e,'_career_action_installed',{})or o.store.state is not prepared.store
    or c.controller is not o.c.active[0].entry_skills or o.c.profile is not e.profile
    or proposal['generation']!=c.generation+1 or e.scope!=tuple(proposal['scope'])):
  raise ValueError('Actual installed ARRAY paid Cast receipt required')
 paid=o.casts.get((ROOT,proposal['flow']))
 # Shared install_career runs before the enclosing original owner marks its
 # very same cast dictionary charged. Preserve identity here; no field can
 # quote until _live observes that original post-Store charged completion.
 if type(paid)is not dict:raise ValueError('Original ARRAY Cast dictionary required')
 status=prepared.action.state.get(NAMESPACE,{}).get('6',{}).get('statuses',{}).get('array')
 start=c.mechanic_context['now'];origin=point(c.mechanic_context['position'])
 duration=3 if _selected(e)==POJUN else SECONDS
 if not status or point(status['origin'])!=origin or abs(status['until']-(start+duration))>1e-7 or status['form']!=_selected(e):raise ValueError('Original current ARRAY cast proposal required')
 row,source=numeric(e);key='shaolin-array:'+_sha((id(e),c.scope,proposal['flow'],proposal['generation'],start,origin))
 f=Field(_SEAL,key,o,e,prepared.action.token,paid,tuple(c.scope),profile_fingerprint(e.profile),getattr(o.c,'session_nonce',None),proposal['flow'],proposal['generation'],origin,start,start+duration,_selected(e),row,source,'')
 f=replace(f,signature=_signature(f));s=_service(e);_cancel_pending(e,s['current']);s['current']=key;s['caps']={key:f}
 # Entry state is transient;source exists only after original persistent fee.
 e.state.setdefault('status',{}).pop(KEY,None)
 cursor=getattr(e,'_career_tick_cursor',None)
 if cursor and cursor['scope']==e.scope and cursor['next_at']>start+1:e._career_tick_cursor=dict(cursor,next_at=start+1)

def _live(e,key,facts):
 s=_service(e);f=s['caps'].get(key);o=f.owner if f else None
 if(f is None or f.seal is not _SEAL or f.signature!=_signature(f)or s['current']!=key or f.entry is not e
  or not enabled(e)or f.profile!=profile_fingerprint(e.profile)or f.form!=_selected(e)
  or e.scope!=f.scope or tuple(facts.get('scope',()))!=f.scope or getattr(o.c,'session_nonce',None)!=f.nonce
  or f.token not in getattr(e,'_career_action_installed',{})or f.paid.get('charged')is not True
  or f.paid.get('entry_generation')!=f.generation or f.paid.get('entry_controller')!=id(e)
  or o.c.active[0].entry_skills is not e or o.c.profile is not e.profile
  or not o.c.scene_ready or not o.active()or o.store.state.powers[0][0]<=0
  or not f.start<=e.clock()<=f.until+END_GRACE):raise ValueError('ARRAY actual source role/scope/profile/nonce/expiry changed')
 row,src=numeric(e)
 if row!=f.row or src!=f.numeric_source:raise ValueError('Approved ARRAY numeric source changed')
 return f
def _record(e,key):
 r=(e.state or{}).get('status',{}).get(KEY)
 if not r:return dict(cap=key,index=0,next=_service(e)['caps'][key].start+1)
 if r.get('cap')!=key:raise ValueError('ARRAY field receipt source changed')
 return r
def _due(e,f,facts):
 r=_record(e,f.key)
 if type(r.get('index'))is not int or not 0<=r['index']<=6:raise ValueError('ARRAY finite pulse budget required')
 return r,f.form!=POJUN and r['index']<6 and facts['now']>=r['next'] and facts['now']<=f.until+END_GRACE
def form_multiplier(form,target_count):
 if type(target_count)is not int or not 0<=target_count<=255:raise ValueError('Actual ARRAY hostile count required')
 if form not in(0,WUQU,QISHA,POJUN):raise ValueError('Known ARRAY current form required')
 return 1.5 if form==QISHA else 0. if form==POJUN else 1.

def prepare_tick(e,state,facts,registry):
 if not enabled(e):return state,[]
 key=_service(e)['current']
 if not key:return state,[]
 from native_career_state_patch import clone_plain
 out=clone_plain(state);requests=[]
 try:f=_live(e,key,facts)
 except ValueError:_cancel_pending(e,key);out.setdefault('status',{}).pop(KEY,None);return out,requests
 before,due=_due(e,f,facts)
 if not due:return out,requests
 found=within(registry,f.origin,f.radius);n=len(found);pulse=before['index']+1
 multiplier=form_multiplier(f.form,n)
 for t in found:
  requests.append(dict(kind='owned_periodic_damage',source_root=ROOT,coefficient_from_root=ROOT,
   **{CAP:key},target=t.actor,target_generation=t.generation,array_pulse=pulse,
   array_center=list(f.origin),array_target_count=n,multiplier=multiplier,
   maximum_range_cm=10000,counter_receipt=key+':'+str(pulse),trigger_recursive=False,
   resources_consumed=False,coefficient_policy=POLICY))
 # One current event, no backlog. Six finite pulses; .25s terminal grace
 # only tolerates the existing poll interval,never starts another field.
 out.setdefault('status',{})[KEY]=dict(cap=key,index=pulse,next=facts['now']+INTERVAL,until=f.until+END_GRACE)
 return out,requests

def _action(e,a,c):
 f=_live(e,a.get(CAP),c);r,due=_due(e,f,c)
 if(not due or a.get('array_pulse')!=r['index']+1 or a.get('source_root')!=ROOT or a.get('coefficient_from_root')!=ROOT
  or a.get('kind')!='owned_periodic_damage'or a.get('trigger_recursive')is not False or a.get('resources_consumed')is not False
  or a.get('counter_receipt')!=f.key+':'+str(a['array_pulse'])or a.get('coefficient_policy')!=POLICY
  or tuple(a.get('array_center',()))!=f.origin or a.get('maximum_range_cm')!=10000):raise ValueError('Exact current due ARRAY request required')
 from native_career_target_registry import bind
 reg=bind(f.owner,e,c);targets=within(reg,f.origin,f.radius);t=selected(reg,a.get('target'))
 if t not in targets or t.generation!=a.get('target_generation')or a.get('array_target_count')!=len(targets):raise ValueError('Actual current ARRAY circle/generation changed')
 mult=form_multiplier(f.form,len(targets))
 if a.get('multiplier')!=mult:raise ValueError('ARRAY form multiplier changed')
 return f
def coefficient(e,a,c,source):
 reflect=a.get('shaolin_array_reflect')is True
 if CAP not in a and not reflect:return None
 if source!=ROOT:raise ValueError('ARRAY exact current root required')
 if reflect:
  f=_live(e,_service(e)['current'],c)
  if (f.form!=POJUN or c['now']>=f.until or a['target']!=c['attacker'] or c['incoming_is_attack']is not True
      or c['attacker_is_player']is not False or c['distance_cm']>3000):
   raise ValueError('破军反弹需要有效法阵和30米内本次来袭者')
 else:f=_action(e,a,c)
 reach=3000 if reflect else f.radius
 from native_dungeon_damage import _raw_node,player_from_profile
 data=player_from_profile(e.profile,e.actor,position=c['position']).skill_catalog
 base=_raw_node(e.row(ROOT));raw=_raw_node(f.row)
 base.update(fields=copy.deepcopy(raw['fields']),has_logic=False,functions={},declared_subskills=[],selection=dict(distanceMin=0,distanceMax=reach,range=reach))
 base['source']=POLICY;data['nodes'][str(ROOT)]=base
 return ROOT,None,ROOT,True,data
def caster(e,a,c,value):
 if CAP not in a:return value
 f=_action(e,a,c);return replace(value,position=f.origin,attack_source_actor=0,adapter_notes=(*value.adapter_notes,POLICY))
def metadata(a):return {CAP:a[CAP],'array_pulse':a['array_pulse'],'array_target_count':a['array_target_count']}if CAP in a else{}
def validate_actions(e,actions,c):
 seen=set()
 for a in actions:
  if CAP not in a:continue
  _action(e,a,c);identity=(a[CAP],a['array_pulse'],a['target'])
  if identity in seen:raise ValueError('One ARRAY pulse cannot damage target twice')
  seen.add(identity)
 return True
def validate_proposal(p):
 for q in p.quotes:
  d=q['damage_plan']
  if CAP not in d:continue
  f=_live(p.controller,d[CAP],dict(scope=p.scope));r,due=_due(p.controller,f,dict(now=p.controller.clock()))
  if not due or d['array_pulse']!=r['index']+1:raise ValueError('ARRAY quote current pulse lifetime changed')
 return True
def next_due(e,now):
 if not enabled(e):return None
 key=_service(e)['current'];f=_service(e)['caps'].get(key)
 if f is None or f.form==POJUN or now>f.until+END_GRACE:return None
 try:r=_record(e,key)
 except ValueError:return None
 return max(now,r['next'])if r['index']<6 else None

def finish_actions(e,action,routed,state,context,registry):
 """Settle motion and damage together for surviving targets of the current pulse."""
 if not enabled(e):return action,list(routed)
 requests=[]
 for a in routed:
  if CAP not in a:continue
  f=_action(e,a,context)
  if f.form!=QISHA and not(f.form==WUQU and a['array_target_count']==1):continue
  quotes=[q for q in action.quotes if q['target']==a['target']and q['damage_plan'].get(CAP)==f.key]
  if len(quotes)==1 and quotes[0]['damage_plan']['damage']>0 and not quotes[0]['damage_plan'].get('killed'):
   requests.append(dict(kind='pull_target' if f.form==QISHA else 'push',source_root=ROOT,target=a['target'],
    distance_cm=150 if f.form==QISHA else 300,
    shaolin_array_knockback=f.key,array_pulse=a['array_pulse'],trigger_recursive=False))
 if not requests:return action,list(routed)
 from native_career_action_owner import prepare_actions
 out=[*routed,*requests];new=prepare_actions(action.owner,e,out,state,context,registry=registry,cooldowns=action.owner.cooldowns)
 if action.quotes!=new.quotes:raise ValueError('ARRAY same-event push requote changed original HP/RNG')
 return new,out

def prepare_motion(e,action,context,store_draft,routed):
 requests=[a for a in routed if a.get('shaolin_array_knockback')is not None]
 if not requests:return None
 from native_career_target_motion_bridge import begin_or_ready
 ctx=dict(context,target_motion_actions=requests,event_id='array-push:'+requests[0]['shaolin_array_knockback']+':'+str(requests[0]['array_pulse']))
 return begin_or_ready(action.owner,e,action,ctx,store_draft=store_draft)

def motion_pending(value):
 from native_career_target_motion_bridge import Pending
 return isinstance(value,Pending)
def motion_signature(value):
 from native_career_target_motion_bridge import Prepared,Unexecuted
 if value is None:return None
 if isinstance(value,Prepared):return value.proposal.payload_sha256
 if isinstance(value,Unexecuted):return _sha((value.event_id,value.unexecuted_deferred,value.reason))
 raise ValueError('Only final ARRAY ground or explicit unexecuted motion may enter Tick')
def validate_motion(value,store):
 from native_career_target_motion_bridge import Prepared,Unexecuted,validate_store_draft
 if value is None or isinstance(value,Unexecuted):return True
 if not isinstance(value,Prepared):raise ValueError('ARRAY cannot Store while ground is pending')
 validate_store_draft(value,store);return True
def install_motion(owner,e,value):
 # Original Tick has already installed the one source ActionOwner,private HP
 # or World _install_hit. This issues only the proved original NPC Move7.
 from native_career_target_runtime import installed
 return installed(owner,e,value)
