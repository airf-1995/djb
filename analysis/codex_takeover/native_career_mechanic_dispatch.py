"""One scene-local proposal ledger for the fourteen career adapters.

No independent gameplay owner is introduced. The existing authenticated
cast/hit/incoming/timer owner quotes a batch, merges the extra pool deltas into
its single Store proposal, validates, then installs its namespace and effects.
"""
from dataclasses import dataclass
import copy,importlib,json
from native_career_mechanic_state import NAMESPACE,copy_transient_state,namespace_blob,profile_fingerprint

MODULES=('native_zhenwu_mechanics','native_taibai_mechanics','native_shenwei_mechanics',
    'native_gaibang_mechanics','native_tangmen_mechanics','native_wudu_mechanics',
    'native_shaolin_mechanics','native_tianxiang_mechanics','native_shendao_mechanics',
    'native_yihua_mechanics','native_conglong_mechanics','native_xueyi_mechanics',
    'native_changsheng_mechanics','native_wanxiang_mechanics')
EVENTS=frozenset(('cast','before_damage','hit','incoming','tick','reset'))


def _blob(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)


def module(career):
    if type(career)is not int or not 0<=career<len(MODULES):raise ValueError('Original career required')
    return importlib.import_module(MODULES[career])


def _powers(values):
    if type(values)is not dict:raise ValueError('Career authoritative pools required')
    out={}
    for index,pair in values.items():
        if(type(index)is not int or not 0<=index<15 or type(pair)not in(tuple,list)
           or len(pair)!=2 or any(type(v)is not int for v in pair)or not 0<=pair[0]<=pair[1]<2**31):
            raise ValueError('Career pool shape/bounds invalid')
        out[index]=tuple(pair)
    if 0 not in out:raise ValueError('Career HP required')
    return out


@dataclass(frozen=True)
class Batch:
    career:int
    scope:tuple
    before_namespace:str
    after_namespace:str
    profile_sha256:str
    before_powers:tuple
    after_powers:tuple
    actions_blob:str
    events:tuple
    modifiers_blob:str

    @property
    def actions(self):return json.loads(self.actions_blob)
    @property
    def modifiers(self):return json.loads(self.modifiers_blob)
    def power_changes(self):
        old={i:(cur,mx)for i,cur,mx in self.before_powers}
        return {i:(cur,mx)for i,cur,mx in self.after_powers if old[i]!=(cur,mx)}
    def validate(self,profile,state,context):
        if profile_fingerprint(profile)!=self.profile_sha256:raise ValueError('Career batch profile changed')
        if context.get('scope')!=self.scope:raise ValueError('Career batch scope changed')
        if namespace_blob(state.get(NAMESPACE,{}))!=self.before_namespace:raise ValueError('Career batch namespace changed')
        powers=_powers(context['powers'])
        if tuple((i,*p)for i,p in sorted(powers.items()))!=self.before_powers:raise ValueError('Career batch pools changed')
        return True
    def apply_to_state(self,state):
        if namespace_blob(state.get(NAMESPACE,{}))!=self.before_namespace:raise ValueError('Career batch installation stale')
        result=copy_transient_state({key:None if key==NAMESPACE else value for key,value in state.items()})
        result[NAMESPACE]=json.loads(self.after_namespace)
        return result
    def merge_powers(self,original_after):
        """Compose extra deltas with already-quoted legacy costs/heals once.

        A new module's paid_costs facts must suppress costs already owned by
        the legacy callback. This method does not guess duplicate ownership;
        it rejects an overdraw instead of clipping an unpaid cost to zero.
        """
        result=_powers(original_after);old={i:(cur,mx)for i,cur,mx in self.before_powers}
        for index,pair in self.power_changes().items():
            if index not in result or result[index][1]!=old[index][1]or pair[1]!=old[index][1]:
                raise ValueError('Career combined maximum changed')
            delta=pair[0]-old[index][0];current,maximum=result[index]
            if current+delta<0:raise ValueError('Career combined resource overdraft')
            # Every mechanic heal uses Draft's no-revive guard; a legacy
            # concurrent death also cannot be undone by merging that heal.
            if index==0 and current==0 and delta>0:continue
            result[index]=(min(maximum,current+delta),maximum)
        return result


class Builder:
    """Detached ordered proposals; same-thread owner installs only finish()."""
    def __init__(self,profile,state,context):
        scope=context.get('scope')
        if type(scope)is not tuple or len(scope)!=4:raise ValueError('Career batch owned scope required')
        from native_career_state_patch import clone_plain
        self.profile=profile
        self.source=copy_transient_state(state)
        self.state=copy_transient_state(state)
        self.context=clone_plain(context);self.original=_powers(context['powers']);self.powers=dict(self.original)
        self.actions=[];self.events=[];self.modifiers={};self.adapter=module(profile['id'])
    def add(self,event,**facts):
        if event not in EVENTS:raise ValueError('Unknown career mechanic event')
        from native_career_state_patch import clone_plain
        context=dict(self.context)
        context.update(clone_plain({key:value for key,value in self.context.items()
                                      if key not in facts and key!='powers'}))
        context.update(facts);context['powers']=dict(self.powers)
        if context.get('scope')!=self.context['scope']:raise ValueError('Career event cannot replace its owned scope')
        if event in('cast','before_damage','hit'):
            root=context.get('root')
            if root not in self.profile.get('skills',()):raise ValueError('Career event root must be learned')
            if root not in self.adapter.ROOTS:raise ValueError('Career event outside current principal root adapter')
        plan=self.adapter.evaluate(event,self.profile,self.state,context)
        from native_wudu_parasite_owner import apply as wudu_parasite
        plan=wudu_parasite(event,self.profile,self.state,context,plan)
        from native_xueyi_original_knacks import apply as original_knacks
        plan=original_knacks(event,self.profile,self.state,context,plan)
        from native_wanxiang_original_core_knacks import apply as original_wanxiang_core
        plan=original_wanxiang_core(event,self.profile,self.state,context,plan)
        from native_wanxiang_original_attack_knacks import apply as original_wanxiang_attack
        plan=original_wanxiang_attack(event,self.profile,self.state,context,plan)
        from native_career_neixi_restore import apply as restore_neixi
        plan=restore_neixi(event,self.profile,self.state,context,plan)
        if plan is None:return None
        plan.validate(self.profile,self.state,context)
        self.state=plan.install(self.state);self.powers.update(plan.power_changes())
        self.actions.extend(plan.actions);self.events.append((event,plan.event_key,plan.duplicate))
        # Per-event arithmetic is not multiplied across sibling stages.
        # The last event's modifiers describe exactly that current quote.
        self.modifiers=plan.modifiers
        return plan
    def finish(self):
        return Batch(self.profile['id'],self.context['scope'],namespace_blob(self.source.get(NAMESPACE,{})),
            namespace_blob(self.state.get(NAMESPACE,{})),profile_fingerprint(self.profile),
            tuple((i,*p)for i,p in sorted(self.original.items())),tuple((i,*p)for i,p in sorted(self.powers.items())),
            _blob(self.actions),tuple(self.events),_blob(self.modifiers))
