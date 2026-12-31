"""Sealed independent image target -> original primary subject settlement.

LOCAL shared-HP/defense policy: an owned mirror is a separate selectable
actor/pose, while its damageable HP, defenses and original predicates mirror
the current subject. The original source root/leaf/RNG/Store/death owner deals
the damage ONCE. No reflected-damage callback or second reward is generated.
"""
from dataclasses import dataclass,replace
import copy,math,hashlib
from native_career_image_owner import ImageOwner,_branch,_hash,NS
from native_career_target_registry import selected,validate as validate_target,point
from native_career_damage_modifiers import validate_binding
from native_dungeon_packets import build_unit_powers

POLICY='LOCAL owned Yihua mirror linked-subject HP and defenses v1'
TOKEN='career_image_selection';_SEAL=object()
@dataclass(frozen=True)
class Selection:
 seal:object;owner:object;actor:int;attacker:int;scope:tuple;image:dict;target:object;token:str;deadline:float
 def __deepcopy__(self,memo):return self
@dataclass(frozen=True)
class Hit:
 seal:object;selection:object;phase:object;row_id:int;plan:dict;signature:str
 def __deepcopy__(self,memo):return self
@dataclass(frozen=True)
class SubjectSettlement:
 """A separate HP-only subject view;the sealed original hit stays intact."""
 seal:object;hit:object;expected_dingli:tuple;plan:dict;signature:str
 def __deepcopy__(self,memo):return self
@dataclass(frozen=True)
class RequestAlias:
 seal:object;selection:object;raw:bytes;original_request:dict;resolved_request:dict;root:int;flow:int;signature:str
 def __deepcopy__(self,memo):return self
@dataclass(frozen=True)
class RemovedEffects:
 seal:object;owner:object;selection_token:str;scope:tuple;event:tuple;instances:tuple;diagnostics:tuple;signature:str
 def __len__(self):return len(self.diagnostics)
 def __iter__(self):return iter(copy.deepcopy(self.diagnostics))
 def __getitem__(self,index):return copy.deepcopy(self.diagnostics[index])
 def __deepcopy__(self,memo):return self
def _removed_signature(p):return _hash((p.selection_token,p.scope,p.event,p.instances,p.diagnostics))
def _hits(owner):
 value=getattr(owner,'_image_damage_hits',None)
 if value is None:value={};owner._image_damage_hits=value
 return value
def _selections(owner):
 value=getattr(owner,'_image_damage_selections',None)
 if value is None:value={};owner._image_damage_selections=value
 return value
def select(owner,actor,*,attacker):
 if type(owner)is not ImageOwner or type(actor)is not int:raise ValueError('Actual bound image owner and actor required')
 # Current SoloTeam has just the real human;do not synthesize other members.
 if attacker!=owner.e.actor:raise ValueError('Only actual current self/SoloTeam member may hit this mirror')
 owner._live();state=_branch(owner.e.state);row=next((r for r in state.get('entities',{}).values()if r['actor']==actor),None)
 if not row or row['purpose']!='jieyu'or row['phase']!='active'or owner.owner.clock()>=row['until']:raise ValueError('Current delivered living enemy mirror required')
 facts=owner.augment(dict(scope=owner.scope,target=actor),purpose='jieyu')
 if facts.get('image',{}).get('actor')!=actor:raise ValueError('Image transport/subject lifetime proof unavailable')
 target=selected(owner._live(),row['subject'])
 token='owned-image-selection:'+_hash((owner.scope,actor,row,target.before,attacker))
 p=Selection(_SEAL,owner,actor,attacker,owner.scope,copy.deepcopy(row),target,token,min(row['until'],owner.owner.clock()+5.))
 ledger=_selections(owner)
 for key,value in list(ledger.items()):
  if owner.owner.clock()>=value.deadline:ledger.pop(key,None)
 old=ledger.get(token)
 if old is not None and old.target.node is target.node and old.image==row and old.target.before==target.before:return old
 if len(ledger)>=128 and token not in ledger:raise ValueError('Bounded image target selection queue full')
 ledger[token]=p;return p
def request_alias(owner,e,inner):
 """Read the REAL received172;never re-encode a subject172 and call it native."""
 from skill_protocol import decode_cast_request
 from world_mob_combat import request_target
 if type(inner)is not bytes or len(inner)<28 or int.from_bytes(inner[:4],'big')!=len(inner)or int.from_bytes(inner[4:8],'big')!=0x172 or int.from_bytes(inner[16:24],'big')!=e.actor or int.from_bytes(inner[24:28],'big')!=0x172:raise ValueError('Original current-actor received C2S172 required')
 original=decode_cast_request(inner);actor=request_target(original)
 image_owner=getattr(owner.c,'career_image_owner',None)
 if type(image_owner)is not ImageOwner or image_owner.owner is not owner or image_owner.e is not e:raise ValueError('Actual image request owner unavailable')
 if original['spell_id']not in e.profile.get('skills',())or not e.handles(original['spell_id']):raise ValueError('Image request cannot grant unlearned root')
 p=select(image_owner,actor,attacker=e.actor);resolved=copy.deepcopy(original)
 if resolved.get('selected_target_id'):resolved['selected_target_id']=p.target.actor
 elif resolved.get('target_type')in(1,5):resolved['target_raw']=format(p.target.actor,'016x')
 else:raise ValueError('Original image request has no selected RID carrier')
 digest=_hash((hashlib.sha256(inner).hexdigest(),original,resolved,p.token))
 return RequestAlias(_SEAL,p,inner,original,resolved,original['spell_id'],original['request_flow'],digest)
def try_request_alias(owner,e,inner):
 from skill_protocol import decode_cast_request
 from world_mob_combat import request_target,WorldCombatRejected
 request=decode_cast_request(inner)
 try:actor=request_target(request)
 except WorldCombatRejected:return None
 if actor>>48!=0x1f:return None
 return request_alias(owner,e,inner)
def validate_request(p,inner=None):
 if type(p)is not RequestAlias or p.seal is not _SEAL or p.signature!=_hash((hashlib.sha256(p.raw).hexdigest(),p.original_request,p.resolved_request,p.selection.token)):raise ValueError('Sealed exact original image C2S alias required')
 if inner is not None and inner!=p.raw:raise ValueError('Original image C2S raw identity changed')
 validate(p.selection);return True
def refresh(p):
 """Fresh full phase quote after another HP event;no old quote/result reused."""
 if type(p)is not Selection or p.seal is not _SEAL or _selections(p.owner).get(p.token)is not p:raise ValueError('Sealed original image binding required')
 p.owner._live();row=_branch(p.owner.e.state).get('entities',{}).get('jieyu')
 same=lambda v:{k:x for k,x in v.items()if k not in('hp','damage_hp_policy')}
 if not row or same(row)!=same(p.image)or p.owner.owner.clock()>=p.deadline:raise ValueError('Image pose/source/lifetime changed before phase refresh')
 current=selected(p.owner._live(),p.target.actor)
 if current.node is not p.target.node or current.generation!=p.target.generation:raise ValueError('Image subject replaced before fresh quote')
 return select(p.owner,p.actor,attacker=p.attacker)
def phase_context(alias,original,*,root,flow):
 if type(alias)is not RequestAlias or alias.seal is not _SEAL or alias.signature!=_hash((hashlib.sha256(alias.raw).hexdigest(),alias.original_request,alias.resolved_request,alias.selection.token)):raise ValueError('Exact original image C2S alias required for phase')
 if(root,flow)!=(alias.root,alias.flow):raise ValueError('Image original source root/flow changed')
 image_owner=alias.selection.owner;e=image_owner.e;cast=image_owner.owner.casts.get((root,flow),{})
 generation=cast.get('entry_generation')if cast.get('charged')and cast.get('entry_controller')==id(e)else e.generation+1
 if type(generation)is not int or generation<0:raise ValueError('Actual original Entry cast serial unavailable')
 out=context(refresh(alias.selection),original);out.update(root=root,flow=flow,generation=generation)
 out['original_image_request_sha256']=hashlib.sha256(alias.raw).hexdigest();return out
def validate(p,*,target_hp=True):
 if type(p)is not Selection or p.seal is not _SEAL or _selections(p.owner).get(p.token)is not p:raise ValueError('Registered sealed image target required')
 owner=p.owner;owner._live()
 if owner.owner.clock()>=p.deadline:raise ValueError('Image target selection expired')
 row=_branch(owner.e.state).get('entities',{}).get('jieyu')
 if row!=p.image or row.get('phase')!='active':raise ValueError('Image identity/pose/lifetime/revision changed')
 if target_hp:validate_target(p.target)
 else:
  # Only after the original ActionOwner installed the SAME source quote may
  # its actual subject HP change. Lifetime/identity/pose still remain exact.
  current=selected(owner._live(),p.target.actor)
  if current.node is not p.target.node or current.generation!=p.target.generation or current.physical!=p.target.physical:raise ValueError('Image subject lifetime/pose changed')
 return True
def context(p,original):
 """Existing preflight maps selected image to this original registered subject.

 It does not grant a learned root/phase or append a fabricated world mob.
 Preserve the network image actor separately for actual visual feedback.
 """
 validate(p)
 if tuple(original.get('scope',()))!=p.scope or original.get('target')not in(None,0,p.actor,p.target.actor):raise ValueError('Image preflight foreign selected target')
 out=copy.deepcopy(original);out.update(target=p.target.actor,target_generation=p.target.generation,client_selected_image=p.actor)
 out[TOKEN]=p.token;return project_facts(p.owner.owner,p.owner.e,out)
def resolve(owner,e,facts):
 token=facts.get(TOKEN)
 if token is None:return None
 image_owner=getattr(owner.c,'career_image_owner',None)
 if type(image_owner)is not ImageOwner or image_owner.owner is not owner or image_owner.e is not e:raise ValueError('Actual mirror context owner changed')
 p=_selections(image_owner).get(token);validate(p)
 if facts.get('target')!=p.target.actor or tuple(facts.get('scope',()))!=p.scope:raise ValueError('Mirror alias subject/scope changed')
 return p
def selected_only(owner,e,issued,context):
 """After the existing area owner's _phase authentication,keep one image.

 No unknown image collision volume is added to the NPC set and the original
 subject cannot accidentally be counted a second time beside its alias.
 """
 p=resolve(owner,e,context)
 if p is None:return False
 if(issued.get('kind')!='default'or issued.get('done')or issued.get('generation')!=e.generation
    or issued.get('root')not in e.profile.get('skills',())or e.scope!=p.scope
    or not any(v is issued for v in e.issued.values())):raise ValueError('Actual issued source phase required for mirror selected-only fallback')
 return True
def project_facts(owner,e,facts):
 p=resolve(owner,e,facts)
 if p is None:return facts
 out=copy.deepcopy(facts);position=point(p.image['physical']);origin=point(out['position'])
 out.update(target_position=position,distance=math.dist(origin[:3],position[:3]),distance_cm=math.dist(origin[:3],position[:3]),
   target_powers={**out.get('target_powers',{}),0:tuple(p.target.before['hp'])},client_selected_image=p.actor,
   image=copy.deepcopy(p.owner.augment(out,purpose='jieyu')['image']),mirror_hit=False,
   image_damage_policy=POLICY,derived_damage=False,target_is_owned_image=True,
   image_target_effect_policy='Only primary HP damage reflects;no target control/debuff/motion is silently reflected')
 out.setdefault('effect_owners',{})['jieyu.shared100']='original_primary_subject_alias'
 return out
def filter_actions(owner,e,facts,actions):
 """Never let the alias silently apply enemy control/stat/motion to subject.

 Self resources/healing/CD and bound primary arithmetic remain original.
 Secondary-target damage needs a separate image-aware quote,so stays explicit
 deferred until that adapter exists;it cannot bypass a mirror through NPC ID.
 """
 from native_career_image_self_area import filter_actions as own_area_filter
 own_area=own_area_filter(owner,e,facts,actions)
 if own_area is not None:return own_area
 from native_career_image_remote import filter_actions as remote_filter
 remote=remote_filter(owner,e,facts,actions)
 if remote is not None:return remote
 p=resolve(owner,e,facts)
 if p is None:return list(copy.deepcopy(actions)),()
 routed=[];deferred=[]
 kinds={'control','control_request','clear_control','target_stat','debuff','status','stat_lease',
  'pull_target','target_displacement_request','add_buff_request','clear_buff_request',
  'followup_damage','counter_attack','owned_periodic_damage','owned_reflected_damage','heal_target'}
 for original in actions:
  a=copy.deepcopy(original);target=a.get('target','self');kind=a.get('kind')
  alias_target=target in(p.target.actor,'EventTarget','hit','selected','area','nearby')or('target'in a and target is None)
  follows_subject=kind=='delegate_mechanic'and a.get('feature')=='dayin.follow'and alias_target
  if(kind in kinds and alias_target)or follows_subject:
   deferred.append(dict(a,executed=False,original_image=p.actor,subject=p.target.actor,
    reason='Mirror only reflects primary HP;source-specific image control/motion/secondary-damage renderer required'))
  else:routed.append(a)
 return routed,tuple(deferred)
def isolate_original_target_effects(owner,e,facts,before,after):
 """Project raw Entry callbacks off the real subject;do not invent immunity."""
 p=resolve(owner,e,facts)
 if p is None:
  from native_career_image_remote import from_context
  p=from_context(owner,e,facts)
 if p is None:
  from native_career_state_patch import clone_plain
  return clone_plain(after),()
 event=tuple(facts.get(k)for k in('root','flow','generation'))
 if(any(type(v)is not int for v in event)or event[0]not in e.profile.get('skills',())or not 0<=event[1]<65536 or event[2]not in(e.generation,e.generation+1)):raise ValueError('Actual full source root/flow/cast serial required for image callback isolation')
 from native_career_state_patch import clone_plain
 state=clone_plain(after);removed=[];actor=str(p.target.actor);instances=[]
 paths=(('buffs',actor),('status','career_controls',actor))
 for path in paths:
  old=before or{};new=state
  for key in path[:-1]:old=old.get(key,{})if type(old)is dict else{};new=new.get(key,{})if type(new)is dict else{}
  if type(new)is not dict:continue
  old_value=old.get(path[-1])if type(old)is dict else None;new_value=new.get(path[-1])
  if old_value==new_value:continue
  wire_instances=[]
  if path[0]=='buffs':
   a=old_value or{};z=new_value or{}
   for slot in set(a)|set(z):
    if a.get(slot)==z.get(slot):continue
    for op,row in(('remove',a.get(slot)),('add',z.get(slot))):
     if type(row)is dict and row.get('native')is True and type(row.get('id'))is int and type(row.get('serial'))is int:
      wire_instances.append(dict(operation=op,buff=row['id'],serial=row['serial']))
      instances.append((op,row['id'],row['serial']))
  removed.append(dict(kind='image_original_target_effect_unexecuted',subject=p.target.actor,image=p.actor,path=path,
    selection_token=p.token,scope=p.scope,root=facts.get('root'),flow=facts.get('flow'),generation=facts.get('generation'),wire_instances=wire_instances,
    reason='Original raw target callback must not alter real subject through damage-only image alias'))
  if old_value is None:new.pop(path[-1],None)
  else:new[path[-1]]=copy.deepcopy(old_value)
 old_status=(before or{}).get('status',{});new_status=state.get('status',{})
 flat=('control_actor','control_until','control_ready')
 if(new_status.get('control_actor')==p.target.actor
    and any(old_status.get(k)!=new_status.get(k)or(k in old_status)!=(k in new_status)for k in flat)):
  for key in flat:
   if key in old_status:new_status[key]=copy.deepcopy(old_status[key])
   else:new_status.pop(key,None)
  removed.append(dict(kind='image_original_target_effect_unexecuted',subject=p.target.actor,image=p.actor,
   path=('status','flat_control'),fields=flat,selection_token=p.token,scope=p.scope,
   root=facts.get('root'),flow=facts.get('flow'),generation=facts.get('generation'),wire_instances=[],
   reason='Only this new legacy flat control_actor subject lease is isolated;prior other actor control fields restored'))
 proof=RemovedEffects(_SEAL,p.owner,p.token,p.scope,event,tuple(instances),tuple(removed),'');return state,replace(proof,signature=_removed_signature(proof))
def sanitize_original_packets(owner,e,facts,packets,removed_effects):
 """Suppress only exact removed source Buff instances,not arbitrary NPC wire.

 Called on the raw callback's status_packets BEFORE Store,using diagnostics
 returned by isolate_original_target_effects for this same selection/event.
 Original unrelated expiry/removal packets are preserved.
 """
 p=resolve(owner,e,facts)
 if p is None:
  from native_career_image_remote import from_context
  p=from_context(owner,e,facts)
 if p is None:return list(packets),()
 allowed=set()
 if removed_effects!=():
  proof=removed_effects
  if(type(proof)is not RemovedEffects or proof.seal is not _SEAL or proof.owner is not p.owner or proof.signature!=_removed_signature(proof)
     or proof.selection_token!=p.token or proof.scope!=p.scope or proof.event!=tuple(facts.get(k)for k in('root','flow','generation'))):raise ValueError('Exact sealed omitted mirror callback effects required')
  allowed=set(proof.instances)
 out=[];deferred=[]
 for packet in packets:
  mid=int.from_bytes(packet[4:8],'big')if type(packet)is bytes and len(packet)>=20 else None
  identity=None
  if mid==0x161 and len(packet)>=49 and int.from_bytes(packet[20:24],'big',signed=True)==1:
   identity=('add',int.from_bytes(packet[24:28],'big'),int.from_bytes(packet[36:40],'big'))
  elif mid==0x162 and len(packet)==32 and int.from_bytes(packet[20:24],'big',signed=True)==1:
   identity=('remove',int.from_bytes(packet[28:32],'big'),int.from_bytes(packet[24:28],'big'))
  if identity in allowed and int.from_bytes(packet[12:20],'big')==p.target.actor:
   # Identity and native source target are exact even for an unexpected
   # optional parameter extension. Never emit that omitted callback's wire.
   deferred.append(dict(kind='image_original_buff_wire_unexecuted',mid=mid,subject=p.target.actor,image=p.actor,
       buff=identity[1],serial=identity[2],packet_sha256=hashlib.sha256(packet).hexdigest(),
       reason='Exact omitted source target Buff instance must not reach real subject through damage-only mirror'))
  else:out.append(packet)
 return out,tuple(deferred)
def filter_original_packets(owner,e,facts,packets,removed_effects=()):
 return sanitize_original_packets(owner,e,facts,packets,removed_effects)
def _subject(owner,e,p):
 if p.target.registry.private:npc=owner._npc(p.target.node)
 else:
  from world_mob_combat import _mob,_context
  npc=_mob(owner.state['mobs'][p.target.actor],_context(owner.state),generation=p.target.generation,service_actor_ids=owner.c.npcs.by_actor)
  npc=e.modify_combatant(npc)
 if npc.actor_id!=p.target.actor or(npc.hp,npc.max_hp)!=tuple(p.target.before['hp']):raise ValueError('Actual image inherited subject HP changed')
 return replace(npc,position=point(p.image['physical']),rear_dingli_facing=None,adapter_notes=(*npc.adapter_notes,POLICY))
def quote_player(phase,owner,skill,caster,target,*,root,context=None,**kwargs):
 """Replace the external entry's phase_bridge.quote_player call,not its body.

 Actual subject actor/HP are retained so original DrinkingHit and modifiers
 stay sealed. Only its independently transported mirror pose replaces the
 physical hit position. The returned plan is the single original primary.
 """
 import native_career_phase_bridge as original
 facts=phase.facts if phase is not None else(context or{})
 e=phase.controller if phase is not None else None;actual=phase.owner if phase is not None else owner;p=resolve(actual,e,facts)if TOKEN in facts else None
 if p is None:return original.quote_player(phase,owner,skill,caster,target,root=root,context=context,**kwargs)
 if phase.seal is not original._SEAL or phase.generation!=e.generation or root!=phase.issued['root']or not any(v is phase.issued for v in e.issued.values())or phase.issued.get('done'):raise ValueError('Actual issued original source phase required for mirror hit')
 if root not in e.profile.get('skills',())or skill!=phase.issued['skill']or caster.actor_id!=p.attacker or target.actor_id!=p.target.actor:raise ValueError('Original mirror source root/issued leaf/actor/subject changed')
 npc=_subject(actual,e,p)
 if phase.math is not None:validate_binding(phase.math,actor=caster.actor_id,target=p.target.actor,root=root)
 key=(id(phase),p.token);ledger=_hits(p.owner)
 for old,h in list(ledger.items()):
  if actual.clock()>=h.selection.deadline:ledger.pop(old,None)
 if key in ledger:raise ValueError('One source phase cannot quote mirror primary twice')
 if len(ledger)>=128:raise ValueError('Bounded mirror source quote queue full')
 result=original.quote_player(phase,owner,skill,caster,npc,root=root,context=facts,owned_image=p,**kwargs)
 if tuple(result['expected_hp'])!=tuple(p.target.before['hp']):raise ValueError('Mirror original primary HP CAS changed')
 hit=Hit(_SEAL,p,phase,skill,copy.deepcopy(result),'');hit=replace(hit,signature=_hash((p.token,id(phase),skill,hit.plan)))
 ledger[key]=hit;return result
def quoted_hit(phase):
 p=resolve(phase.owner,phase.controller,phase.facts)
 return _hits(p.owner).get((id(phase),p.token))if p is not None else None

def prepare_subject_settlement(phase,primary):
 """Before Store,bind the actual original primary to an HP-only NPC view.

 This never requotes,advances RNG or changes DrinkingHit.damage_plan. The
 ordinary owner uses this separate view only for applying subject pools.
 """
 if phase is None:return None
 h=quoted_hit(phase)
 if h is None:return None
 if(type(h)is not Hit or h.seal is not _SEAL or h.phase is not phase
    or h.signature!=_hash((h.selection.token,id(phase),h.row_id,h.plan))or h.plan!=primary):raise ValueError('Exact original mirror primary required for HP-only settlement')
 validate(h.selection)
 expected=tuple(h.selection.target.before['dingli'])
 if tuple(primary['expected_dingli'])!=expected:raise ValueError('Actual subject Dingli CAS changed before mirror settlement')
 plan=copy.deepcopy(primary);plan['new_dingli']=expected
 p=SubjectSettlement(_SEAL,h,expected,plan,'')
 return replace(p,signature=_hash((h.signature,expected,plan)))

def validate_subject_settlement(p):
 if(type(p)is not SubjectSettlement or p.seal is not _SEAL
    or p.signature!=_hash((p.hit.signature,p.expected_dingli,p.plan))):raise ValueError('Sealed mirror HP-only subject settlement required')
 current=prepare_subject_settlement(p.hit.phase,p.hit.plan)
 if current.signature!=p.signature or current.hit is not p.hit:raise ValueError('Mirror subject settlement source changed')
 return True

def subject_plan(phase,primary):
 """Return the original owner's pool-application view,not a new hit quote."""
 p=prepare_subject_settlement(phase,primary)
 if p is None:return primary
 validate_subject_settlement(p);return copy.deepcopy(p.plan)

def settlement_dingli(phase,primary,otherwise=None):
 p=prepare_subject_settlement(phase,primary)
 if p is None:return otherwise if otherwise is not None else primary['new_dingli']
 validate_subject_settlement(p);return p.expected_dingli

def settlement_facts(phase,primary):
 p=prepare_subject_settlement(phase,primary)
 if p is None:return{}
 validate_subject_settlement(p)
 return dict(target_new_dingli=p.expected_dingli,target_broken=False,target_dingli_broken=False,
             image_subject_hp_only=True,image_subject_settlement_policy=POLICY)

def subject_quote(phase,quote):
 """A copy for existing world.apply_quote;keeps original quote for rewards."""
 p=prepare_subject_settlement(phase,quote['damage_plan'])
 if p is None:return quote
 validate_subject_settlement(p);out=copy.deepcopy(quote);out['damage_plan']=copy.deepcopy(p.plan);return out
def feedback(hit,visual):
 from native_career_image_feedback import damage as native_feedback
 if type(hit)is not Hit or hit.seal is not _SEAL or hit.signature!=_hash((hit.selection.token,id(hit.phase),hit.row_id,hit.plan)):raise ValueError('Actual sealed mirror quote required')
 validate(hit.selection);phase=hit.phase
 if phase.issued.get('done'):raise ValueError('Mirror feedback must encode before original Store')
 result=hit.plan
 return native_feedback(hit.selection,visual,result,caster=phase.controller.actor,skill=hit.row_id,flow=phase.issued['flow'])if result['damage']else visual
def prepare_commit(image_owner,commit):
 """Compose mirror HP feedback/receipt in the SAME original primary Store.

 The caller still installs original HP/death/reward exactly once first.
 This proposal changes only the owned image namespace and image HP packets.
 """
 import native_career_phase_bridge as phase
 if type(commit)is not phase.Commit or commit.seal is not phase._SEAL or commit.phase.owner is not image_owner.owner or commit.phase.controller is not image_owner.e:raise ValueError('Actual mirror phase Commit required')
 p=resolve(image_owner.owner,image_owner.e,commit.phase.facts)
 if p is None:return None
 h=_hits(image_owner).get((id(commit.phase),p.token))
 if type(h)is not Hit or h.seal is not _SEAL or h.signature!=_hash((p.token,id(h.phase),h.row_id,h.plan))or h.phase is not commit.phase:raise ValueError('Actual sealed mirror primary result required')
 from native_career_action_owner import validate as validate_action
 validate_action(commit.action,cooldowns=image_owner.owner.cooldowns)
 state,b=image_owner._base(commit.action.state);receipt='image-shared100:'+_hash((p.actor,p.image['parent_cast'],commit.phase.issued['root'],commit.phase.issued['flow'],commit.phase.generation,commit.phase.issued['ordinal']))
 if receipt in b.get('damage_receipts',()):raise ValueError('Duplicate mirror primary settlement')
 target=p.target
 if target.registry.private:
  ins=commit.store.travel.get('instance')
  if not ins or ins['id']!=p.scope[3]:raise ValueError('Mirror primary private instance changed')
  from native_dungeon_combat import retired_hp
  retired=retired_hp(commit.action,commit.store)
  hp=ins['hp'].get(str(target.actor),retired.get(target.actor))
  dead=target.actor in ins['dead']or(target.actor in retired and retired[target.actor][0]==0)
 else:
  world=commit.action.after_world_state;node=(world or{}).get('mobs',{}).get(target.actor)
  if not node or node['generation']!=target.generation:raise ValueError('Mirror original final public graph unavailable')
  hp=node['hp'];dead=not node.get('alive',False)
 if type(hp)not in(list,tuple)or len(hp)!=2 or any(type(x)is not int for x in hp)or not 0<=hp[0]<=hp[1]:raise ValueError('Actual final mirror subject HP unavailable')
 if hp[0]>h.plan['new_hp'][0]:raise ValueError('Original shared100 primary damage not present in final Store/world')
 if h.plan['killed']and(not dead or target.registry.private and target.actor not in commit.primary_deaths):raise ValueError('Original mirror primary death/reward owner not prepared')
 entity=b['entities']['jieyu'];entity['hp']=tuple(hp);entity['damage_hp_policy']=POLICY
 if hp[0]==0:entity['phase']='cleanup'
 b['damage_receipts']=(b.get('damage_receipts',[])+[receipt])[-256:]
 # Zero-damage misses retain one receipt but emit no fake damage or death.
 from native_career_image_feedback import hp as image_hp
 packets=(image_hp(p,tuple(hp)),)if h.plan['damage']>0 else()
 handled=[dict(kind='owned_reflected_damage',feature='jieyu.shared100',original_mirror=p.actor,target=target.actor,amount=h.plan['damage'],original_event=receipt,settlement_owner='original_primary_subject_alias',derived_damage=False,source_root=commit.phase.issued['root'],policy=POLICY)]
 return image_owner._plan('mirror_primary',b,state,source=commit.action,draft=commit.store,targets=[target],packets=packets,handled=handled)
