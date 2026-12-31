"""Source-qualified LOCAL self broken-determination state,not control.

The producer is a committed original NPC or authorized-player positive-DP -> zero quote.
Supported skill cleanses consume it without granting DP or deleting Buffs.
Native broken-status/category/animation and arbitrary debuff producers are
not reconstructed. No timer, native call, Store writer or resource minting.
"""
from dataclasses import dataclass,replace
import copy,math
from native_career_mechanic_state import profile_fingerprint
from native_career_state_patch import make,apply
from native_career_sequence import _sha

KEY='career_self_dingli_break';ATTR='_career_self_dingli_break_sources';_SEAL=object()
ROOT=11150901;GROUP=11315300
POLICY='LOCAL original committed NPC/player positive-DP-to-zero self-break state;empty DP independent;no resource restoration/nativeBuff claim'

def enabled(e):return e.profile.get('_description_semantics_enabled')is True and e.profile.get('id')in(0,1,2,4,6,8,10,12,13)
def _pair(v):
 if(type(v)not in(tuple,list)or len(v)!=2 or any(type(x)is not int for x in v)or not 0<=v[0]<=v[1]<2**31):raise ValueError('Actual self determination pair required')
 return tuple(v)
def _tables(e):
 r=getattr(e,ATTR,None)
 if r is None:r={};setattr(e,ATTR,r)
 return r

@dataclass(frozen=True)
class Source:
 seal:object;key:str;owner:object;entry:object;scope:tuple;profile:str;nonce:object
 incoming:object;transition:object;attacker:object;original:dict;final:dict;before_dp:tuple;after_dp:tuple;signature:str
 def __deepcopy__(self,memo):return self
def _source_hash(s):
 from native_player_combat_targets import PlayerTarget
 from native_longshou_party import SharedNpcTarget
 attacker=s.attacker
 identity=(('shared_npc',attacker.member.instance,attacker.member.encounter.owner_lease.token,attacker.generation)
  if type(attacker)is SharedNpcTarget else('player',id(attacker.snapshot),attacker.snapshot.signature,attacker.relation.token)
  if type(attacker)is PlayerTarget else('npc',id(attacker.node)))
 return _sha((s.key,id(s.owner),id(s.entry),s.scope,s.profile,s.nonce,id(s.incoming),id(s.transition),s.transition.payload_sha256,attacker.actor,attacker.generation,identity,s.original,s.final,s.before_dp,s.after_dp,POLICY))

@dataclass(frozen=True)
class IncomingPatch:
 seal:object;source:object;owner:object;entry:object;incoming:object;transition:object
 before_entry:object;state_base:dict;after_state:dict;store:object;expected_hp:tuple;expected_dp:tuple
 profile:str;nonce:object;scope:tuple;signature:str
 def __deepcopy__(self,memo):return self
def _patch_hash(p):return _sha((id(p.source),id(p.owner),id(p.entry),id(p.incoming),id(p.transition),p.transition.payload_sha256,p.before_entry,p.state_base,p.after_state,id(p.store),p.store.powers,p.store.travel,p.expected_hp,p.expected_dp,p.profile,p.nonce,p.scope))
def _actual(owner,e):
 out=dict(owner.c.active[1].bag.effect_handler.powers);out.update(owner.store.state.powers);return out
def _stage(incoming,e):
 from native_combat_effect_pipeline import Incoming,POLICY as IN_POLICY
 from native_career_incoming import Controller,Transition,_SEAL as IN_SEAL
 from native_career_action_owner import ActionsProposal
 if type(incoming)is not Incoming or incoming.policy!=IN_POLICY:raise ValueError('Actual original Incoming required')
 rows=[s for s in incoming.stages if type(s.controller)is Controller and s.controller.entry is e]
 if len(rows)!=1:raise ValueError('Unique actual career incoming stage required')
 s=rows[0];t=s.transition
 if(type(t)is not Transition or t.seal is not IN_SEAL or t.controller is not s.controller
  or type(t.effects)is not ActionsProposal):raise ValueError('Actual final sealed incoming ActionOwner required')
 return s,t

def prepare_incoming(owner,e,incoming,original_quote,final_quote,store_draft,*,final_dingli):
 """After final death/reward reseal,before the original sole Store commit."""
 if e is None or not enabled(e):return None
 stage,t=_stage(incoming,e);ctl=stage.controller
 if ctl.owner is not owner or incoming.scope!=ctl.scope:raise ValueError('Self break actual original owner/scope differs')
 from native_combat_effect_pipeline import validate as validate_pipeline
 powers=_actual(owner,e)
 validate_pipeline(incoming,incoming.scope,powers)
 raw=ctl.attack_quote
 if(type(raw)is not dict or original_quote!=raw or raw.get('incoming_complete')is not True
  or raw.get('caster')!=ctl.attacker.actor or raw.get('target')!=e.actor
  or raw.get('skill_id')!=ctl.skill or tuple(incoming.scope)!=tuple(ctl.context['scope'])):
  raise ValueError('Original complete owned determination quote required')
 before=_pair(raw['expected_dingli']);base=_pair(raw['new_dingli']);actual=_pair(powers.get(3))
 if before!=actual or base[1]!=before[1]or base[0]>before[0]:raise ValueError('Actual original owned determination debit required')
 # The original owner computes its final DP tuple ONCE before this call.
 # The same tuple is bound here and used for its packet/live installation.
 # Do not duplicate the incoming/defense resource-merge formula here.
 expected=_pair(final_dingli)
 if expected[1]!=before[1]:raise ValueError('Original final determination maximum changed')
 if(_pair(final_quote.get('new_dingli'))!=expected or tuple(final_quote.get('new_hp',()))!=incoming.hp_after
  or tuple(store_draft.powers[0])!=incoming.hp_after or final_quote.get('expected_hp')!=raw.get('expected_hp')
  or final_quote.get('caster')!=raw['caster']or final_quote.get('target')!=e.actor):
  raise ValueError('Self break actual final HP/DP and same Store quote differ')
 clear=incoming.killed or expected[0]>0
 if clear and t.effects.state.get('status',{}).get(KEY) is None:return None
 if not clear and not(before[0]>0 and expected[1]>0 and any(h.get('hit')is True for h in raw.get('hits',()))):return None
 state=copy.deepcopy(t.effects.state);after=copy.deepcopy(state);status=after.setdefault('status',{})
 source=None
 if clear:del status[KEY]
 else:
  key='self-dingli-break:'+_sha((id(e),incoming.scope,incoming.event_id,ctl.attacker.actor,ctl.attacker.generation,ctl.skill,ctl.flow,before,expected))
  source=Source(_SEAL,key,owner,e,tuple(incoming.scope),profile_fingerprint(e.profile),getattr(owner.c,'session_nonce',None),incoming,t,ctl.attacker,copy.deepcopy(raw),copy.deepcopy(final_quote),before,expected,'')
  source=replace(source,signature=_source_hash(source));_tables(e)[key]=source
  while len(_tables(e))>32:_tables(e).pop(next(iter(_tables(e))))
  status[KEY]=dict(cap=key,scope=list(incoming.scope),profile=source.profile,nonce=source.nonce,
   source_actor=ctl.attacker.actor,source_generation=ctl.attacker.generation,source_skill=ctl.skill,source_flow=ctl.flow,
   source_event=incoming.event_id,empty_dp=list(expected),cleared=False,policy=POLICY)
 if status.get(KEY)==state.get('status',{}).get(KEY):return None
 p=IncomingPatch(_SEAL,source,owner,e,incoming,t,copy.deepcopy(e.state),state,after,store_draft,incoming.hp_after,expected,
  profile_fingerprint(e.profile),getattr(owner.c,'session_nonce',None),tuple(incoming.scope),'')
 p=replace(p,signature=_patch_hash(p));validate(p);return p

def validate(p):
 if p is None:return True
 if(type(p)is not IncomingPatch or p.seal is not _SEAL or p.signature!=_patch_hash(p)
  or p.entry.state!=p.before_entry or profile_fingerprint(p.entry.profile)!=p.profile
  or getattr(p.owner.c,'session_nonce',None)!=p.nonce or tuple(p.incoming.scope)!=p.scope
  or p.owner.c.active[0].entry_skills is not p.entry or p.owner.c.profile is not p.entry.profile):
  raise ValueError('Exact original self break incoming patch required')
 _,t=_stage(p.incoming,p.entry)
 if t is not p.transition:raise ValueError('Actual final incoming stage changed')
 from native_combat_effect_pipeline import validate as validate_pipeline
 validate_pipeline(p.incoming,p.scope,_actual(p.owner,p.entry));return True

def installed(p,*,committed_store):
 """Original Incoming/ActionOwner and final live HP/DP must install first."""
 if p is None:return False
 if(type(p)is not IncomingPatch or p.seal is not _SEAL or p.signature!=_patch_hash(p)
  or committed_store is not p.store or p.owner.store.state is not committed_store
  or p.entry.scope!=p.scope or profile_fingerprint(p.entry.profile)!=p.profile
  or getattr(p.owner.c,'session_nonce',None)!=p.nonce):raise ValueError('Committed exact self break incoming Store required')
 t=p.transition;e=p.entry;receipt=getattr(e,'_career_incoming_receipts',{}).get(t.receipt)
 installed=getattr(e,'_career_self_break_installed',None)
 if installed is None:installed=set();e._career_self_break_installed=installed
 if t.token in installed:raise ValueError('Self break source incoming already installed')
 if(not receipt or receipt['token']is not t.token or receipt.get('installed')is not True
  or t.effects.token not in getattr(e,'_career_action_installed',{})or _pair(_actual(p.owner,e)[3])!=p.expected_dp
  or tuple(committed_store.powers[0])!=p.expected_hp):raise ValueError('Actual final self break HP/DP/installed receipt required')
 e.state=apply(e.state,make(p.state_base,p.after_state));installed.add(t.token)
 # Long-lived current state has its own post-Store capability proof. Do not
 # require an unrelated bounded generic incoming history to retain forever
 # the first hit that reduced DP to zero.
 ready=getattr(e,'_career_self_break_ready',None)
 if ready is None:ready={};e._career_self_break_ready=ready
 if p.source is not None:ready[p.source.key]=p.source
 current=(e.state or{}).get('status',{}).get(KEY,{}).get('cap')
 for key in list(ready):
  if key!=current:ready.pop(key,None)
 if len(installed)>256:installed.clear();installed.add(t.token)
 return True

def _live(e,state,context):
 r=(state or{}).get('status',{}).get(KEY)
 if not r:return None
 s=_tables(e).get(r.get('cap'))
 if(s is None or s.seal is not _SEAL or s.signature!=_source_hash(s)or s.entry is not e or not enabled(e)
  or s.scope!=tuple(context.get('scope',()))or e.scope!=s.scope or s.profile!=profile_fingerprint(e.profile)
  or getattr(s.owner.c,'session_nonce',None)!=s.nonce or s.owner.c.active[0].entry_skills is not e
  or s.owner.c.profile is not e.profile or not s.owner.c.scene_ready or not s.owner.active()
  or s.owner.store.state.powers[0][0]<=0 or tuple(r.get('scope',()))!=s.scope or r.get('policy')!=POLICY
  or r.get('profile')!=s.profile or r.get('nonce')!=s.nonce):return None
 if getattr(e,'_career_self_break_ready',{}).get(s.key)is not s:return None
 pair=_pair(context.get('powers',{}).get(3))
 if pair[0]>0 or pair[1]!=s.after_dp[1]:return None
 return s,r

def facts(e,context,*,state=None):
 if not enabled(e):return context
 out=dict(context)
 pair=_pair(context.get('powers',{}).get(3));empty=pair[1]>0 and pair[0]==0
 out['source_dingli_empty']=empty
 from native_career_event_read import values
 current,_,_=values(e,context)
 view=_live(e,current if state is None else state,context)
 out['source_dingli_broken']=(not view[1]['cleared'])if view else False if not empty else None
 origins=dict(context.get('fact_origins',{}));origins['source_dingli_empty']='actual original owner resource3;not controlled'
 origins['source_dingli_broken']=POLICY if view else'No actual committed owned break source;empty pool alone does not fabricate a state'
 out['fact_origins']=origins
 return out

def clean_state(e,state,context):
 """Existing Tick's detached draft can retire invalid/positive-DP state."""
 if not state.get('status',{}).get(KEY):return state
 from native_career_state_patch import clone_plain
 out=clone_plain(state)
 if out.get('status',{}).get(KEY)and _live(e,out,context)is None:
  out['status'].pop(KEY,None)
 return out

def consume_clear(e,action,state,context):
 """本门描述明确允许的解控技能消费实际受击产生的破定来源。"""
 career=e.profile.get('id');root=context.get('root')
 if career==0 and root==18105001 and action.get('feature')=='daosheng.pojun':
  hit=context.get('_career_drinking_clear_hit')
  if hit is None:return None
  from native_career_drinking_owner import hit_facts
  return consume_daosheng_drinking(e,action,state,hit_facts(hit,context))
 roots={0:(18109501,18110001),1:(16112001,),2:(15310001,),4:(14111001,),6:(11005000,11010000),8:(19190001,),10:(11114000,11127001),12:(ROOT,),13:(11160701,11160801)}
 kind='cleanse'if career in(6,10,13)else'clear_control'
 flag='broken_determination'if career in(6,10,13)else'remove_dingli_break'
 if(not enabled(e)or root not in roots[career]or action.get('kind')!=kind or action.get('source_root')!=root
  or action.get('target')not in(('self',e.actor)if career==2 else(e.actor,))or action.get(flag)is not True
  or context.get('root')!=root or context.get('phase')!=root or root not in e.profile.get('skills',())
  or context.get('generation')!=e.generation+1
  or context.get('event_id')!=f'cast:{root}:{context.get("flow")}:{context.get("generation")}'):return None
 if career==0 and root==18110001:
  if action.get('feature')!='shangshan.pursuit' or context.get('pursuit_owner_eligible')is not True:return None
  context=dict(context,powers=context['_career_original_powers_before'])
 if career==12:
  stance=state.get('career_semantics',{}).get('12',{}).get('statuses',{}).get('fengling')
  if not stance or context['now']>=stance['until']:return None
 if career==4:
  group=14111100
  if group not in e.profile.get('_knack_deco_groups',()):return None
  from native_knack_effects import expand_groups
  if not set(expand_groups([group]))<=set(e.profile.get('deco_ids',())):raise ValueError('Actual selected break-cleanse Wuqu required')
 return _mark_cleared(e,state,context)

def consume_daosheng_drinking(e,action,state,context):
 if(not enabled(e)or e.profile['id']!=0 or 18105300 not in e.profile.get('_knack_deco_groups',())
  or context.get('root')!=18105001 or context.get('generation')!=e.generation
  or context.get('drinking_triggered')is not True
  or action!=dict(kind='clear_control',feature='daosheng.pojun',target=e.actor,states=['dingli_broken'],source_root=18105001)):
  return None
 return _mark_cleared(e,state,context)

def _mark_cleared(e,state,context):
 current=facts(e,context,state=state)
 if current['source_dingli_broken']is not True:return dict(handled=False,reason='No current source-qualified self break lease',native_status_removed=False)
 source,row=_live(e,state,context)
 record=copy.deepcopy(row);record.update(cleared=True,cleared_by=dict(root=context['root'],flow=context['flow'],generation=context['generation'],event=context['event_id'],policy=POLICY))
 state.setdefault('status',{})[KEY]=record
 return dict(handled=True,cap=source.key,source_event=source.incoming.event_id,resource_pair_unchanged=list(_pair(context['powers'][3])),native_status_removed=False,policy=POLICY)
