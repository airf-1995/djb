"""Two precise source omissions repaired inside the existing sealed Sequence.

Yuluo retains original positive children16113101/16113201, one actual input
per form. Jifeng's original Logic pointer is uncaptured; the visible original
description supplies KNIFE3/.143 exactly. That projection retains its original
root behavior/selection/CD and uses the existing3s/0.5s channel policy. No
cross-skill coefficient, hidden learned permission, writer or timer is added.
"""
from functools import lru_cache
from pathlib import Path
import copy,hashlib,json,math,os,struct
from native_career_action_read import now as action_now
from native_career_mechanic_state import profile_fingerprint

YULUO=16113001;CHILDREN=(16113101,16113201);JIFENG=15304001
NS='career_yuluo_two_input';POLICY='source-specific-yuluo-native-children-jifeng-description-literal-v1'
YULUO_WINDOW_SECONDS=3
DESCRIPTION=Path(__file__).resolve().parent/'static/skills/description_lua_audit.json'

def enabled(e,root):return bool(e.profile.get('_description_semantics_enabled')is True
    and (e.profile['id'],root)in((1,YULUO),(2,JIFENG))and root in e.profile.get('skills',()))

@lru_cache(maxsize=1)
def description_sources():
    raw=DESCRIPTION.read_bytes();data=json.loads(raw);rows={r['id']:r for r in data['rows']}
    if 'SkillValue(KNIFE,3,0.143)'not in rows[JIFENG]['detailed']or '每0.5秒'not in rows[JIFENG]['detailed']:
        raise ValueError('Original Jifeng literal/cadence description changed')
    if '共有二式'not in rows[YULUO]['detailed']or '连续施放'not in rows[YULUO]['detailed']:
        raise ValueError('Original Yuluo two-input contract changed')
    return dict(sha256=hashlib.sha256(raw).hexdigest(),rows={r:rows[r]for r in(YULUO,JIFENG)})

def project(e,root,row):
    if not enabled(e,root)or root!=JIFENG or row['id']!=JIFENG:return row
    description_sources();result=copy.deepcopy(row)
    from native_career_phase_sources import catalog
    # A future genuine resolved original callback/leaf wins over this exact
    # missing-callback reconstruction; never combine both coefficients.
    if not result.get('_current_jifeng_description'):
        _,leaves,_=catalog(e,result)
        if leaves:return result
    old=tuple(e.row(root)['words'][24:29])
    if any(old):raise ValueError('Jifeng original direct fields no longer missing')
    f32=lambda v:struct.unpack('<I',struct.pack('<f',v))[0]
    if os.environ.get('TD_FAST_MOVEMENT')=='1':
        # Real 15304301 (Jifeng tick leaf in runtime_20261029_103807/skills.json):
        # dmg=(1, 2, 0.337, 1.687) — restores authentic life & 破定 dingli damage.
        result['words'][24:29]=[1,2,f32(.337),f32(1.687),0]
        result['_current_jifeng_description']=dict(root=root,original_words=list(old),
            original_logic_pointer=e.row(root).get('logicFunction'),logic_recovered=False,
            description_sha256=description_sources()['sha256'],damage_type='KNIFE',flat=2,factor=.337,dingli_factor=1.687,policy=POLICY)
    else:
        result['words'][24:29]=[1,3,f32(.143),0,0]
        result['_current_jifeng_description']=dict(root=root,original_words=list(old),
            original_logic_pointer=e.row(root).get('logicFunction'),logic_recovered=False,
            description_sha256=description_sources()['sha256'],damage_type='KNIFE',flat=3,factor=.143,policy=POLICY)
    return result

def seed(e,plan):
    if enabled(e,plan['spell']):
        for stage in plan['stages']:stage['row']=project(e,plan['spell'],stage['row'])
    return plan

def _lease(e,scope):
    if not enabled(e,YULUO)or e.scope!=tuple(scope):return None
    row=(e.state or{}).get('status',{}).get(NS)
    if(not row or tuple(row.get('scope',()))!=tuple(scope)or row.get('profile')!=profile_fingerprint(e.profile)
        or(row.get('generation')!=e.generation and row.get('after_canglong_generation')!=e.generation)):return None
    now=action_now(e)
    tol=0.0
    if os.environ.get('TD_FAST_MOVEMENT')=='1':
        from native_career_cast_bridge import PRECAST_TOLERANCE
        tol=PRECAST_TOLERANCE
    if not row['ready_at']-tol<=now<row['until']:return None
    # 此凭据仅由已验证首式收据的苍龙封存计划创建，随同一次Store提交。
    if row.get('after_canglong_generation')==e.generation:return row
    # The actual first DEFAULT must have committed. Elapsed time/UI selection
    # cannot skip form one, including when its Store is waiting for retry.
    for raw,p in e.issued.items():
        if(e.authorize(raw)is p and p.get('done')is True and p.get('kind')=='default'
           and(p['root'],p['flow'],p['generation'],p['skill'])==(YULUO,row['flow'],row['generation'],CHILDREN[0])):
            return row
    return None

def allows_recast(e,scope,root):return bool(root==YULUO and _lease(e,scope))

def _gcd_seconds(e,row):
    groups=row.get('gcdGroups',{}).get('values',());lengths=row.get('gcdLengths',{}).get('values',());factors=row.get('gcdFactors',{}).get('values',())
    if 16113100 in e.profile.get('_knack_deco_groups',()):
        from native_knack_semantics import resources
        from native_knack_effects import expand_groups
        if not set(expand_groups([16113100]))<=set(e.profile.get('deco_ids',())):raise ValueError('Uncommitted Yuluo Wuqu')
        data=resources();definition=data['catalog']['definitions']['16113100'];tail=data['tails']['16113100']
        if definition['type']!=2 or definition['fields']!=[65,66,67]:raise ValueError('Original Yuluo GCD replacement changed')
        groups=tail['gcd_groups'];lengths=tail['gcd_lengths'];factors=tail['gcd_factors']
    if len(groups)!=len(lengths)or len(groups)!=len(factors)or not groups:raise ValueError('Original first-form GCD arrays unavailable')
    values=[length*factor for length,factor in zip(lengths,factors)]
    if any(type(x)not in(int,float)or not math.isfinite(x)or not 0<=x<=30000 for x in values):raise ValueError('Original GCD units invalid')
    return max(values)/1000

def adapt(e,plan,context):
    """Sequence.prepare after stage-action adaptation -> (plan,recast)."""
    root=plan['spell']
    if not enabled(e,root):return plan,False
    description_sources()
    if root==JIFENG:
        # Existing pure channel_schedule already owns3s/selectedQisha+2s.
        # In live mode, stage 1 plays root 15304001 (beh 153031, 6s continuous spin)
        # while ticks 2..N emit 15304301 (beh 153032, per-tick hit feedback) so the
        # client never restarts the 6-second spinning-spear animation every 0.5s.
        live=os.environ.get('TD_FAST_MOVEMENT')=='1'
        for ordinal,stage in enumerate(plan['stages'],1):
            stage['row']=project(e,root,stage['row']);stage['semantic_ordinal']=ordinal
            stage['career_minimum_gap']=0
            if live and ordinal>=2:
                stage['wire_skill']=15304301
        return plan,False
    if tuple(e.row(root).get('subSkills',{}).get('values',()))!=CHILDREN:raise ValueError('Original Yuluo two-child vector changed')
    from native_career_sequence import _stage
    recast=_lease(e,context['scope'])is not None
    ordinal=2 if recast else 1
    stage=_stage(e,root,CHILDREN[ordinal-1]);stage['semantic_ordinal']=ordinal
    stage['career_actual_phase_precast_required']=True
    plan['stages']=[stage]
    status=plan['state'].setdefault('status',{})
    if recast:status.pop(NS,None)
    else:
        from native_taibai_current_source import area_source
        row=stage['row']
        # CostExtra belongs to the actual first input. Stage damage can retry independently.
        cost_row=dict(row,functions=dict(row['functions'],CostExtraFunc=area_source()['first_cast_cost_extra']))
        cost_context=dict(context,powers={**context['powers'],**plan['costs']})
        _,costs=e.operations(cost_row,'CostExtraFunc',plan['state'],cost_context,plan['packets'])
        plan['costs'].update(costs)
        now=action_now(e);gcd=_gcd_seconds(e,row)
        plan['_yuluo_first_gcd']=gcd
        status[NS]=dict(scope=tuple(context['scope']),profile=profile_fingerprint(e.profile),
            generation=plan['generation'],flow=plan['flow'],ready_at=now+gcd,until=now+YULUO_WINDOW_SECONDS,
            policy='existing LOCAL3s combo lease;original860ms GCD or selected original600ms Wuqu GCD')
    return plan,recast

def install_yuluo(plan,now):
    gcd=plan.pop('_yuluo_first_gcd',None)
    if gcd is None:return
    plan['state']['status'][NS].update(ready_at=now+gcd,until=now+YULUO_WINDOW_SECONDS)
