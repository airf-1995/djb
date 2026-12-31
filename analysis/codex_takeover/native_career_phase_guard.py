"""Bounded retry of the original unsent Entry phase before any Store change.

This is polled by Entry's existing loop. It never sends, writes, restores a
snapshot or retries an already committed transaction. Foreign/default paths
retain their original exception policy.
"""
import copy
from dataclasses import dataclass
from skill_support import build_cast_failure


@dataclass(frozen=True)
class Settlement:
    packet: bytes
    phase: dict
    motion_job: object
    until: float


def deadline(e,packet,phase,default):
    original=phase.get('expires',default)
    settled=getattr(e,'_career_phase_settlement',None)
    if settled is not None and settled.phase is phase and settled.packet==packet:
        return max(original,settled.until)
    return original


def _abort(e,phase):
    from native_career_motion_bridge import abandon
    for raw,row in list(e.issued.items()):
        if row is phase:abandon(e,raw,'description_phase_rejected')
    e.cancel('description_phase_rejected')


def invoke(owner,e,packet,callback):
    phase=e.authorize(packet)if e is not None else None
    if (e is None or e.profile.get('_description_semantics_enabled')is not True
        or phase is None or phase.get('kind')!='default'):
        return callback(owner,packet)
    from native_career_action_read import now as action_now
    now=action_now(e);io_now=e.clock();queue=getattr(e,'_career_phase_retries',None)
    if queue is None:queue={};e._career_phase_retries=queue
    prior=queue.get(packet)
    if prior and io_now<prior['next_at']:return []
    store=owner.store.state
    from native_career_state_patch import _rs_hash_py_graph
    if _rs_hash_py_graph is not None:
        before=_rs_hash_py_graph((e.state,e.serial,e.scope,e.generation,owner.rng.getstate()))
    else:
        before=copy.deepcopy((e.state,e.serial,e.scope,e.generation,owner.rng.getstate()))
    scope=[e._row_profile_revision,None];e._row_projection_scopes.append(scope)
    try:result=callback(owner,packet)
    except (OSError,ValueError)as error:
        from native_career_action_owner import StaleOwnerPosition
        # A post-Store failure must never turn into a second damage/heal.
        if owner.store.state is not store:
            queue.pop(packet,None)
            raise
        from native_career_action_read import active as current_action
        if isinstance(error,OSError) and current_action(owner) is not None:
            raise
        attempts=1+(prior['attempts']if prior else 0)
        current_tuple=(e.state,e.serial,e.scope,e.generation,owner.rng.getstate())
        unchanged=(_rs_hash_py_graph(current_tuple)==before) if _rs_hash_py_graph is not None else (current_tuple==before)
        retry=(isinstance(error,(OSError,StaleOwnerPosition))and unchanged and attempts<4
               and e.authorize(packet)is phase and now+.25<deadline(e,packet,phase,now))
        owner.emit('career_description_phase_exception',root=phase['root'],flow=phase['flow'],
            skill=phase['skill'],ordinal=phase['ordinal'],error=str(error),
            retry=retry,attempt=attempts,store_unchanged=True)
        if retry:
            fields=dict(owner=owner,phase=phase,scope=e.scope,generation=e.generation,
                attempts=attempts,next_at=io_now+min(1,.25*attempts))
            if prior is None:queue[packet]=fields
            else:prior.update(fields)
            from native_career_motion_bridge import retry_notification
            retry_notification(e,packet,queued=True)
            return []
        queue.pop(packet,None);_abort(e,phase)
        return [build_cast_failure(phase['root'],phase['flow'])]
    finally:
        e._row_projection_scopes.pop()
    queue.pop(packet,None)
    return result


def poll_one(e,raw,row):
    """只处理捕获的原行；授权使用动作时间，IO退避使用原时钟。"""
    queue=getattr(e,'_career_phase_retries',{})
    if queue.get(raw)is not row:return []
    if (e.scope!=row['scope']or e.generation!=row['generation']
        or e.authorize(raw)is not row['phase']
        or row['owner'].c.active[0].entry_skills is not e):
        queue.pop(raw)
        return []
    return [raw]if e.clock()>=row['next_at']else[]


def poll(e):
    queue=getattr(e,'_career_phase_retries',{})
    result=[]
    for raw,row in list(queue.items()):
        result.extend(poll_one(e,raw,row))
    return result
