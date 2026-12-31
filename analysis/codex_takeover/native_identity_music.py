"""Owned solo original-score adapter, preserving the existing free-play path.

Original score playback/proficiency/CD plus the explicitly approved local
10-minute self gain for completed learned scores1/7/9. Buff IDs/numbers are
actual original Persist definitions; activation/rank association/TTL are
declared local policy, not a recovered original server implementation.
"""
import copy,time,math,hashlib,json
import identity_music as rules
import identity_performance as performance
import identity_performance_protocol as wire
import identity_music_resources as native_resources
import identity_music_local_gain as gain
from native_buff_protocol import build_buff_add,build_buff_remove
from native_purchase_store import PurchaseError,transaction_lock

GAIN_KEY='music_local_gain'
GAIN_DURATION_MS=600000 # User explicitly chose10minutes; never wire-supplied.
INSTANCE_BASE=0x6D000000
INSTANCE_MASK=0xFFFFFF

class Music:
 def __init__(self,host,*,monotonic=time.monotonic):
  self.h=host;self.c=host.c;self.mono=monotonic;self.active=None
  self.gain_producer=gain.CompletionProducer();self._gain_presented={}
 def _now_ms(self):
  now=self.h.clock()
  if type(now)not in(int,float)or not math.isfinite(now)or not 0<=now<2**50:raise ValueError('music finite server wall clock required')
  return int(now*1000)
 def _gain_state(self):return self.h.state['activities'].get(GAIN_KEY,{})
 def _instance(self,receipt):
  # Reserved music namespace agreed with the host; deterministic and frozen
  # across IO retries. Never reuse any instance in this role's music ledger.
  used={r['instance_id']for r in gain.validate_state(self._gain_state(),actor=self.h.mall.actor)['completed'].values()}
  low=int(hashlib.sha256(receipt.encode()).hexdigest()[:8],16)&INSTANCE_MASK
  for _ in range(len(used)+1):
   instance=INSTANCE_BASE|low
   if instance not in used:return instance
   low=(low+1)&INSTANCE_MASK
  raise ValueError('reserved music Buff instance namespace exhausted')
 def _gain_packets(self,removed,added,now_ms):
  actor=self.h.mall.actor;out=[];seen=set();presented=copy.deepcopy(self._gain_presented)
  for row in removed:
   key=(row['buff_id'],row['instance_id'])
   if key not in seen:out.append(build_buff_remove(actor,*key));seen.add(key)
   presented.pop(key,None)
  for row in added:
   remaining=row['expires_at_ms']-now_ms
   if remaining<=0:continue
   out.append(build_buff_add(actor,row['buff_id'],actor,row['instance_id'],remaining))
   presented[(row['buff_id'],row['instance_id'])]=copy.deepcopy(row)
  self._gain_presented=presented
  return out
 def _reconcile_gain(self,now_ms):
  before=self._gain_state()
  if not before and not self._gain_presented:return []
  scene=self.c.npcs.scene
  if not self._gain_presented and not before.get('leases'):
   sig=(id(before),scene)
   if getattr(self,'_gain_empty_verified',None)==sig:return []
  q=gain.for_scene(before,actor=self.h.mall.actor,scene=scene,now_ms=now_ms)
  state=q['state_after'];current={}
  for receipt in state['leases'].values():
   row=state['completed'][receipt];current[(row['buff_id'],row['instance_id'])]=row
  removed=list(q['removed_leases'])
  removed.extend(row for key,row in self._gain_presented.items()if key not in current)
  added=[row for key,row in current.items()if key not in self._gain_presented]
  changed=state!=before
  if not changed and not removed and not added:
   if not self._gain_presented and not before.get('leases'):
    self._gain_empty_verified=(id(before),scene)
   return []
  self._gain_empty_verified=None
  if not changed:
   with transaction_lock(self.h.mall.store):
    self.h.mall.store.assert_current_save()
    return self._gain_packets(removed,added,now_ms)
  proposed=copy.deepcopy(self.h.state);proposed['activities'][GAIN_KEY]=state
  operation='music_gain_expire'if q['removed_leases']else'music_gain_reconcile'
  command=dict(actor=self.h.mall.actor,scene=self.c.npcs.scene,now_ms=now_ms,
   state_sha256=hashlib.sha256(json.dumps(state,sort_keys=True,separators=(',',':')).encode()).hexdigest())
  inner=json.dumps(command,sort_keys=True,separators=(',',':')).encode()
  # Real profile preflight+identity save must succeed before any161/162.
  out=self.h._commit(operation,command,inner,self.h._plan(proposed,response=[]),now_ms=now_ms)
  out+=self._gain_packets(removed,added,now_ms)
  self.h.emit('identity_music_gain_reconciled',operation=operation,active=len(current),removed=len(removed),
    policy=gain.POLICY,duration_ms=GAIN_DURATION_MS,official_ttl_recovered=False)
  return out
 def initial(self):
  try:return self._reconcile_gain(self._now_ms())
  except(OSError,ValueError,TypeError,KeyError)as error:
   self.h.emit('identity_music_gain_initial_failure',reason=str(error));return []
 def _context(self):
  context=self.h._music_context()
  if context:
   context=dict(context)
   # Current offline host has only one actual connected actor. A host that
   # implements parties must expose its authoritative member list here.
   provider=getattr(self.h,'music_party_members',None)
   context['party_members']=list(provider())if callable(provider)else[self.h.mall.actor]
  return context
 def _stop(self,reason):
  self.gain_producer.cancel()
  if self.active is None:return []
  old=self.active;self.active=None;actor=old['quote']['scope']['actor']
  self.h.emit('identity_music_stopped',reason=reason,music_id=int(old['quote']['song']['ID']),session=old['id'])
  return [wire.stop_sync(actor,actor),wire.group_remove(actor)]
 def close(self):
  packets=self._stop('disconnect')
  # The next scene/login must re-present the saved lease with its original
  # remaining time, even when this Identity object survives a map transfer.
  self._gain_presented={}
  return packets
 def _valid(self):
  if self.active is None:return False
  try:
   context=self._context();scope,instrument,_=rules._solo(context)
   old=self.active['quote']
   if(scope!=old['scope']or instrument!=old['instrument']or
      self.h.performance['pattern']!=1 or self.h.performance['scope']!=scope):return False
   rows=rules._rows(context,self.h.state['activities']['music'])
   return(rows==old['rows_after']and rules.source_sha()==old['song_source_sha256']and
          native_resources.source_sha()==old['runtime_source_sha256'])
  except(ValueError,TypeError,KeyError,OSError):return False
 def _receipt_command(self,command):
  if command['action']=='music_play':return dict(action='music_play',music_id=command['music_id'])
  return dict(action='music_prelude',count=command['count'],inputs_hex=command['inputs'].hex())
 def handle_request(self,mid,inner):
  if mid not in wire.REQUESTS:return None
  command=None;packets=[]
  try:
   command=wire.decode_request(mid,inner,self.h.mall.actor);action=command['action']
   if action in('music_mode','music_stop'):
    if action=='music_stop'or command.get('pattern')!=1:packets=self._stop('requested_mode_or_stop')
    return [*packets,*self.h._music(command)]
   if action=='music_free':
    packets=self._stop('switch_to_free_inputs')
    return [*packets,*self.h._music(command)]
   if action=='music_join':
    # No other local actor is materialized or authorized by an arbitrary RID.
    return [wire.join_result(command['group_id'],-1)]
   self.h._ready()
   if self.active is not None and not self._valid():packets+=self._stop('context_revoked')
   context=self._context();scope,_,_=rules._solo(context)
   if self.h.performance['pattern']!=1 or self.h.performance['scope']!=scope:raise ValueError('original normal score mode must be active')
   receipt=self._receipt_command(command);token=self.h.tx.token('music_start',inner)
   try:previous=self.h.tx.previous('music_start',receipt,inner)
   except PurchaseError as error:
    self.h.emit('identity_music_rejected',reason=str(error),mid=mid)
    return [*packets,wire.play_result(self.h.mall.actor,command.get('music_id',0),0,-1)]
   if previous is not None:
    if self.active and self.active['id']==token:return packets # no restart animation/timer
    if self.active:
     # Old receipt traffic cannot stop a newer, genuinely playing score.
     return [*packets,*performance.owned_music(self.h.state['core'],self.h.state['activities']['music'])['packets']]
    # A completed/disconnected old request cannot resurrect a stale group.
    return [*packets,*performance.owned_music(self.h.state['core'],self.h.state['activities']['music'])['packets'],wire.stop_sync(self.h.mall.actor,self.h.mall.actor),wire.group_remove(self.h.mall.actor)]
   if self.active is not None:raise ValueError('an original score is already playing')
   now_ms=self._now_ms();started=self.mono()
   q=rules.quote_start(context,self.h.state['activities']['music'],command,now_ms//1000)
   candidate=int(q['song']['ID'])in gain.SONGS;instance=None
   if candidate:
    instance=self._instance(token)
    self.gain_producer.begin(context,q,command,start_receipt=token,started_monotonic_ms=int(started*1000))
   proposed=copy.deepcopy(self.h.state);proposed['activities']['music']=q['rows_after']
   out=self.h._commit('music_start',receipt,inner,self.h._plan(proposed,response=q['packets']))
   self.active=dict(id=token,quote=q,started=started,inner=bytes(inner),gain_candidate=candidate,gain_instance=instance)
   self.h.emit('identity_music_started',music_id=int(q['song']['ID']),duration_sec=q['duration_sec'],policy=rules.POLICY,
               buff_applied=False,original_buff_effects_pending=not candidate,runtime_equivalence_verified=True,
               gain_on_completion=candidate,local_gain_duration_ms=GAIN_DURATION_MS if candidate else 0,
               driver_buff_id=q['buff_id'],driver_classification=q['driver_classification'],benefit_support=q['benefit_support'])
   return [*packets,*out]
  except OSError as error:
   if self.active is None:self.gain_producer.cancel()
   self.h.emit('identity_music_io_failure',reason=str(error),mid=mid)
   return [*packets,wire.play_result(self.h.mall.actor,0,0,-1)]
  except(ValueError,TypeError,KeyError)as error:
   self.h.emit('identity_music_rejected',reason=str(error),mid=mid)
   packets+=self._stop('request_rejected')
   sid=command.get('music_id',0)if command else 0
   return [*packets,wire.play_result(self.h.mall.actor,sid,0,-1)]
 def poll_replies(self):
  try:
   now_ms=self._now_ms();packets=self._reconcile_gain(now_ms)
  except(OSError,ValueError,TypeError,KeyError)as error:
   self.h.emit('identity_music_gain_reconcile_failure',reason=str(error));return []
  if self.active is None:return packets
  if not self._valid():return [*packets,*self._stop('context_revoked')]
  session=self.active;elapsed=self.mono()-session['started']
  if elapsed<session['quote']['duration_sec']:return packets
  try:
   context=self._context()
   q=rules.quote_complete(context,self.h.state['activities']['music'],session['quote'],now_ms//1000,elapsed)
   proposed=copy.deepcopy(self.h.state);proposed['activities']['music']=q['rows_after']
   gain_quote=None;proof=None
   if session['gain_candidate']:
    proof=self.gain_producer.complete(context,self.h.state,q,completion_receipt=self.h.tx.token('music_complete',session['inner']),
      now_ms=now_ms,monotonic_ms=int(self.mono()*1000))
    gain_quote=gain.quote_gain(self._gain_state(),proof,duration_ms=GAIN_DURATION_MS,now_ms=now_ms,instance_id=session['gain_instance'])
    proposed['activities'][GAIN_KEY]=gain_quote['state_after']
   actor=session['quote']['scope']['actor'];responses=[*q['packets'],wire.stop_sync(actor,actor),wire.group_remove(actor)]
   out=self.h._commit('music_complete',{'session_id':session['id']},session['inner'],self.h._plan(proposed,response=responses),now_ms=now_ms)
   if gain_quote:
    self.gain_producer.acknowledge(proof)
    out+=self._gain_packets(gain_quote['removed_leases'],gain_quote['added_leases'],now_ms)
   self.active=None
   self.h.emit('identity_music_completed',music_id=int(session['quote']['song']['ID']),proficiency_gain=q['proficiency_gain'],policy=rules.POLICY,
    gain_applied=bool(gain_quote and gain_quote['added_leases']),gain_policy=gain.POLICY if gain_quote else None,
    gain_duration_ms=GAIN_DURATION_MS if gain_quote else 0,official_ttl_recovered=False,music_instance_namespace='0x6D000000..0x6DFFFFFF')
   return [*packets,*out]
  except OSError as error:
   # A durable completion that could not be saved is retried with the same
   # session receipt; it cannot advance proficiency twice.
   self.h.emit('identity_music_completion_io_failure',reason=str(error));return packets
  except(ValueError,TypeError,KeyError)as error:
   self.h.emit('identity_music_completion_rejected',reason=str(error))
   return [*packets,*self._stop('completion_rejected')]
