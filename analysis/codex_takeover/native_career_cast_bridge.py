"""Description proposals on the existing authenticated Entry transaction.

This is opt in until the full effect-owner closure is reviewed. It creates no
socket, timer, save writer, hidden learned skill, or replacement combat owner.
Original callbacks run on a detached controller. Original and described costs
are coalesced before the one Store write; effects install only after success.
"""
from dataclasses import dataclass,field,replace
import copy,hashlib,json,math,os
from native_career_mechanic_dispatch import Builder,module
from native_career_mechanic_state import copy_transient_state,profile_fingerprint
from native_career_mechanic_facts import augment
from native_career_target_registry import bind
from native_career_state_patch import _serialized_hash, clone_plain as _clone_plain, _rs_hash_py_graph
from native_purchase_store import copy_store_draft
import native_career_sequence as sequence
import native_career_action_owner as actions

_SEAL=object()
POLICY='offline-description-real-entry-transaction-v1'
# 翻滚与轻功永远可打断当前普攻/技能后摇，不进入 offline_action_hold。
INTERRUPT_ROOTS=frozenset((1101700,1101800,1103200,1106001))
# 18101001 重复输入只保留同帧防抖；本段发出后即可平滑衔接下一段或新技能。
REPEAT_DEBOUNCE=.05
# 客户端预输入容差：公共调息到期前略早送达的输入仍按到期受理（收紧至 30ms 对齐小爱实测，防止短 GCD 技被提前 150ms 抢跑打断）。
PRECAST_TOLERANCE=.03
# 天峰五云剑16101001实时连招续段预输入容差170ms，覆盖TIANFENG_FAST_BIND_MS到子段GCD的73~167ms衔接窗，避免2~5段误拒。
TIANFENG_PRECAST_TOLERANCE=.17


def enabled(e,root):
    return bool(e.profile.get('_description_semantics_enabled')is True
        and e.data['entries'].get(root,{}).get('description_semantics')is True
        and root in module(e.profile['id']).ROOTS)


def check_dafa_repeat(e):
    """18101001 连招手感：只防同帧重复，不再用公共调息或驱影阶段硬直锁。

    驱影(18102001)本段尚未发出时仍不衔接，避免消耗已付款的阴值却无阶段；
    段一旦发出，后撤(retreat)地形查询与回执等待都不再阻止下一段普攻。
    """
    from native_career_action_read import now as action_now
    if action_now(e)+1e-6<e._dafa_repeat_at:raise ValueError('offline_action_hold')
    from native_career_driver_parent import _service
    service=_service(e)
    driver=service.active if service else None
    if (driver and driver['window'].paid.root==18101001 and driver['pending']is None
        and driver['index']==0 and driver['generation']==e.generation and driver['scope']==e.scope
        and driver['cancellation']==e.cancellation_serial):
        raise ValueError('offline_action_hold')


def check_release_hold(e,owner,root,*,recast=False):
    """翻滚与轻功永远可打断；同一招式须实际消费，且不改变控制器或冷却。"""
    from native_roll_completion import ROLLS
    if root in ROLLS or root in INTERRUPT_ROOTS:return
    from native_career_action_read import now as action_now
    if root==18101001:check_dafa_repeat(e)
    if os.environ.get('TD_FAST_MOVEMENT')=='1':
        tol=TIANFENG_PRECAST_TOLERANCE if root==16101001 else PRECAST_TOLERANCE
    else:tol=0.
    if root==16105001 and action_now(e)+tol+1e-6<getattr(e,'_yuntai_repeat_at',0.):
        raise ValueError('offline_action_hold')
    pending=e.pending
    if recast or not pending or pending['plan']['spell']!=root:return
    from native_basic_attacks import DIRECT_ONLY,completed_segment
    from native_roll_completion import completed_common_phase
    if e.data['entries'][root].get('basic_attack'):
        ready=completed_segment(e,owner)
    elif root==DIRECT_ONLY.get(e.profile['id']):
        ready=completed_common_phase(e,owner,{root})
    elif action_now(e)+tol<pending['next_at']:
        ready=False
    else:return
    if not ready:raise ValueError('offline_action_hold')


def bind_owner(owner,e,context):
    """Called only by the existing snapshot authority, never by a C2S field."""
    if e.profile.get('_description_semantics_enabled')is not True:return
    if(owner.c.active[0].entry_skills is not e or owner.mall.actor!=e.actor
       or tuple(context['scope'])[0]!=e.actor):raise ValueError('Description Entry owner changed')
    e._career_cast_owner=owner
    shadow=getattr(owner.c,'shadow',None)
    if shadow is not None and shadow.created:
        context['presentation_puppets']={index:actor for index,actor,config in shadow.bindings}


def _hash(value):
    from native_career_state_patch import _freeze
    return hashlib.sha256(repr(_freeze(value)).encode('utf8')).hexdigest()


@dataclass(frozen=True)
class Cast:
    seal:object
    owner:object
    controller:object
    scope:tuple
    profile_sha256:str
    before_state:object
    before_scope:object
    generation:int
    before_serial:int
    original_context:dict
    mechanic_context:dict
    batch:object
    allocator_start:int
    power_changes:dict
    layers:object
    planned_state_sha256:str
    payload_sha256:str
    payload_snapshot:tuple=field(default=(),repr=False,compare=False)
    def __deepcopy__(self,memo):return self


def _payload_fields(p):
    return dict(scope=p.scope,profile=p.profile_sha256,before=p.before_state,
        context=p.original_context,mechanic_context=p.mechanic_context,
        namespace=p.batch.after_namespace,actions=p.batch.actions,powers=p.power_changes,
        allocator=p.allocator_start,generation=p.generation,serial=p.before_serial,
        layers=p.layers.signature if p.layers is not None else None,state=p.planned_state_sha256)


def _payload(p):
    fields=_payload_fields(p)
    # Reuse the canonical seal only while the exact detached payload still matches.
    if p.payload_snapshot and _serialized_hash(fields)==p.payload_snapshot[0]:
        return p.payload_snapshot[1]
    return _rs_hash_py_graph(fields) if _rs_hash_py_graph is not None else _hash(fields)


def _resource_facts(e,state,context,root):
    """Name real existing owners; unknown coefficients are not made up here."""
    out=_clone_plain(context)
    from native_career_motion_bridge import capability_facts
    out=capability_facts(e._career_cast_owner,e,out)
    from native_gaibang_zuiyin import cast_facts as gaibang_zuiyin_facts
    out=gaibang_zuiyin_facts(e._career_cast_owner,e,out)
    from native_shenwei_fusion import cast_facts as shenwei_fusion_facts
    out=shenwei_fusion_facts(e._career_cast_owner,e,out)
    from native_wudu_fusion import cast_facts as wudu_fusion_facts
    out=wudu_fusion_facts(e._career_cast_owner,e,out)
    from native_career_guard_owner import admission as guard_admission
    out=guard_admission(e._career_cast_owner,e,out)
    from native_career_counter_owner import cast_facts as counter_cast_facts
    out=counter_cast_facts(e._career_cast_owner,e,out)
    from native_changsheng_five_source import cast_facts as manual_input_cast_facts
    out=manual_input_cast_facts(e,out)
    if e.profile['id']==11 and getattr(e._career_cast_owner.c,'sister_runtime',None)is not None:
        from native_career_sister_request import facts as sister_facts
        out=sister_facts(e,out)
    if root==19290001:
        cast=e._career_cast_owner.casts.get((root,out['flow']))
        if cast is not None and 'zhuo_anchor' in cast['request']:
            out['zhuo_area_selected_target']=cast['request']['zhuo_anchor'][0]
    owners=out.setdefault('effect_owners',{})
    # Original drinking damage projection does not own a healing reward.
    if e.profile['id']==4:
        from native_career_puppet_request import facts as placement_facts
        out=placement_facts(e,out)
        from native_career_tangmen_owned_channel import cast_facts as channel_facts
        out=channel_facts(e,out)
        # Ordinary Baotianxing/Qianji have existing original callbacks only if
        # their actual evaluated fees are present. No zero-cost teleport grant.
        out.setdefault('baotianxing_cost_owner','local')
        out.setdefault('explicit_local_baotianxing_cost',40)
        out.setdefault('qianji_cost_owner','local')
        out.setdefault('explicit_local_qianji_cost_per_tick',10)
        out.setdefault('tangmen_cost_policy','LOCAL missing-fee policy: explode40; Qianji10/tick')
    if e.profile['id']==7:
        out['native_healing_stance']=bool(e._buff(state,e.actor,121180,e.clock()))
    if e.profile['id']==13:
        out['native_healing_stance']=bool(e._buff(state,e.actor,150011,e.clock()))
    return out


def plan(e,root,flow,direction,context):
    if not enabled(e,root):return e._description_legacy_plan(root,flow,direction,context)
    owner=getattr(e,'_career_cast_owner',None)
    if owner is None:raise ValueError('Description Entry snapshot owner unavailable')
    from native_basic_attacks import DIRECT_ONLY
    if e.data['entries'][root].get('basic_attack')or root==DIRECT_ONLY.get(e.profile['id']):
        check_release_hold(e,owner,root)
    state=e.fresh_state(context['scope'])
    facts=augment(owner,e,context,root=root,flow=flow,generation=e.generation+1,
        ordinal=0,phase=root,event_id=f'cast:{root}:{flow}:{e.generation+1}')
    if e.profile['id']==7 and root==12107001 and facts.get('original_native_is_air')is True:
        if facts.get('low_airborne')is not True:raise ValueError('tianxiang_qin_low_air_height')
    facts=_resource_facts(e,state,facts,root)
    if root==18114001 and facts.get('target_is_player')is True:
        from native_player_combat_wuji import cast_facts
        facts=cast_facts(e,facts)
    adapter=module(e.profile['id'])
    preliminary=adapter.evaluate('cast',e.profile,state,facts)
    # Bianfu retains its source-bound shield entry, cost and second-cast ledger.
    if root==17103001:
        base=e._description_legacy_plan(root,flow,direction,copy.deepcopy(facts))
        facts['bianfu_operation']=base['bianfu_transition'].kind
    else:
        base=sequence.base_plan(e,root,flow,direction,facts,mechanic=preliminary)
    from native_career_image_damage import isolate_original_target_effects,sanitize_original_packets
    base['state'],removed_image_effects=isolate_original_target_effects(owner,e,facts,state,base['state'])
    base['packets'],removed_image_wire=sanitize_original_packets(owner,e,facts,base['packets'],removed_image_effects)
    base.setdefault('precast_unresolved',[]).extend((*removed_image_effects,*removed_image_wire))
    legacy=dict(facts['powers']);legacy.update(base['costs'])
    claims={i for a in(preliminary.actions if preliminary else())
        if a['kind']=='resource_owner_claim'and a.get('suppress_duplicate_cost_extra')is True
        for i in a.get('pools',())}
    for index in claims:
        if index not in(9,10):raise ValueError('Unproved career custom resource claim')
        base['costs'].pop(index,None);legacy[index]=tuple(facts['powers'][index])
    # These facts mean a quoted original fee in this same transaction, not a
    # previously paid cast and never an independent discount permission.
    mechanic_context=_clone_plain(facts);mechanic_context['powers']=legacy
    mechanic_context['_career_original_powers_before']=_clone_plain(facts['powers'])
    mechanic_context['paid_costs']={i:max(0,pair[0]-legacy[i][0])for i,pair in facts['powers'].items()}
    if root==17103001:mechanic_context['bianfu_operation']=facts['bianfu_operation']
    builder=Builder(e.profile,state,mechanic_context)
    builder.add('cast');batch=builder.finish()
    combined=batch.merge_powers(legacy)
    base['costs']={i:pair for i,pair in combined.items()if tuple(facts['powers'][i])!=tuple(pair)}
    base['state']=batch.apply_to_state(base['state'])
    if root==16102001:
        from native_taibai_current_source import stage_wuhen_recast
        stage_wuhen_recast(e,base,mechanic_context)
    from native_conglong_team_source import cast_state as conglong_team_cast_state
    base['state']=conglong_team_cast_state(owner,e,base['state'],mechanic_context)
    layers=None
    if e.profile['id']==7:
        import native_tianxiang_layer_owner as layer_owner
        layers=layer_owner.prepare_grants(e,batch.actions,base['state'],mechanic_context,
            allocator_start=base.get('_career_base_serial_after',e.serial))
        base['state']=layer_owner.materialize(base['state'],layers)
        base['_career_base_serial_after']=layers.after_serial
    if 'bianfu_transition'not in base:
        prepared=sequence.prepare(e,base,batch,mechanic_context,cooldowns=owner.cooldowns,owner=owner)
        base=sequence.adapted_plan(prepared)
        if root in(18109501,18110001,18150001,18150010,16102001):
            from native_career_daquying_request import ack_skill
            clicked=ack_skill(e,prepared)
            if clicked is not None:base['ack_spell']=clicked
    serial=base.get('_career_base_serial_after',e.serial)
    seq=base.get('_career_sequence')
    if seq is not None:serial=seq.after_serial
    state_hash=_rs_hash_py_graph(base['state']) if _rs_hash_py_graph is not None else _hash(base['state'])
    draft=Cast(_SEAL,owner,e,tuple(context['scope']),profile_fingerprint(e.profile),
        copy_transient_state(e.state),e.scope,e.generation,e.serial,_clone_plain(context),
        mechanic_context,batch,serial,_clone_plain(base['costs']),layers,state_hash,'')
    fields=_payload_fields(draft)
    signature=_rs_hash_py_graph(fields) if _rs_hash_py_graph is not None else _hash(fields)
    draft=replace(draft,payload_sha256=signature,payload_snapshot=(_serialized_hash(fields),signature))
    base['_career_cast']=draft
    return base


def validate_plan(e,proposal,context):
    p=proposal.get('_career_cast')
    if p is None:return None
    if(type(p)is not Cast or p.seal is not _SEAL or p.controller is not e
       or p.owner is not getattr(e,'_career_cast_owner',None)or p.payload_sha256!=_payload(p)
       or e.state!=p.before_state or e.scope!=p.before_scope or e.generation!=p.generation
       or e.serial!=p.before_serial or profile_fingerprint(e.profile)!=p.profile_sha256
       or tuple(context['scope'])!=p.scope):raise ValueError('Description Entry proposal changed before Store')
    if context['powers']!=p.original_context['powers']:raise ValueError('Description Entry resource snapshot changed')
    from native_player_combat_wuji import validate_cast as validate_player_wuji
    validate_player_wuji(e,p.mechanic_context)
    if 'remote_image_token'in p.original_context:
        from native_career_image_remote import from_context as remote_image_context
        remote_image_context(p.owner,e,p.original_context)
    from native_shenwei_team_source import validate_cast as validate_longgang_team
    validate_longgang_team(p.owner,e,p.mechanic_context,context)
    from native_tangmen_fusion import validate_cast as validate_tangmen_fusion
    validate_tangmen_fusion(p.owner,e,p.mechanic_context)
    from native_wudu_fusion import validate_cast as validate_wudu_fusion
    validate_wudu_fusion(e,p.before_state,p.mechanic_context)
    from native_shaolin_fusion import validate_cast as validate_shaolin_fusion
    validate_shaolin_fusion(e,p)
    from native_tianxiang_fusion import validate_cast as validate_tianxiang_fusion
    validate_tianxiang_fusion(p.owner,e,p.mechanic_context)
    if p.layers is not None:
        cur_state_hash=_rs_hash_py_graph(proposal['state']) if _rs_hash_py_graph is not None else _hash(proposal['state'])
        if cur_state_hash!=p.planned_state_sha256:raise ValueError('Description prepared layer state changed')
        from native_tianxiang_layer_owner import validate
        validate(p.layers,e,p.layers.before_state,p.mechanic_context)
    sequence.validate(e,proposal,context)
    return p


@dataclass(frozen=True)
class Commit:
    seal:object
    cast:object
    action:object
    store:object
    changes:dict
    death_receipts:tuple
    threat_actions:tuple
    threat_targets:tuple
    speed:object=None
    image:object=None
    puppet:object=None
    sister:object=None
    shadow:object=None
    presentation:tuple=()
    wudu_marker:object=None
    automatic_weiming:bool=False
    def __deepcopy__(self,memo):return self


def prepare_commit(owner,e,proposal,context,store_draft,changes,*,bianfu=None,initial_cooldowns=None):
    p=validate_plan(e,proposal,context)
    if p is None:return None
    if p.owner is not owner:raise ValueError('Description original Store owner changed')
    qctx=_clone_plain(p.mechanic_context)
    if proposal.get('_career_sequence') is not None and any(a.get('until_sequence_end')or a.get('until_phase_end')for a in p.batch.actions):
        from native_career_sequence_immunity import schedule as immunity_schedule
        qctx['_career_immunity_schedule']=immunity_schedule(e,proposal,context)
    allocator=max(p.allocator_start,bianfu.serial_after if bianfu is not None else e.serial)
    qctx.update(store_draft=store_draft,_career_allocator_start=allocator)
    qctx['_career_initial_cooldowns']=dict(initial_cooldowns or{})
    qctx['powers']=dict(context['powers']);qctx['powers'].update(changes)
    handled=set(p.layers.handled_indices)if p.layers is not None else set()
    routed=[a for i,a in enumerate(p.batch.actions)if i not in handled]
    from native_career_combat_closure import route as combat_closure
    routed=combat_closure(e,proposal,routed,context=qctx)
    from native_wanxiang_guard_counter import cast_actions as wanxiang_guard_cast_actions,finish_cast_actions as finish_wanxiang_guard_cast
    routed=wanxiang_guard_cast_actions(e,proposal,routed,qctx)
    from native_wudu_parasite_owner import cast_actions as wudu_parasite_cast_actions
    routed=wudu_parasite_cast_actions(e,proposal,routed,qctx)
    from native_tianxiang_current_source import cast_actions as tianxiang_current_actions,finish_cast as finish_tianxiang_current
    routed=tianxiang_current_actions(e,proposal,routed,qctx)
    from native_dungeon_heloumingyue_source import prepare_guard as prepare_document_guard
    guard=prepare_document_guard(owner,e,proposal,context,store_draft)
    if guard is not None:qctx['_heloumingyue_guard']=guard
    action=actions.prepare_actions(owner,e,routed,proposal['state'],qctx,
        registry=bind(owner,e,context),cooldowns=owner.cooldowns)
    action=finish_tianxiang_current(e,proposal,action,qctx,routed)
    action=finish_wanxiang_guard_cast(e,proposal,action,qctx)
    from native_wudu_parasite_owner import finish_cast_actions as finish_wudu_parasite_cast
    action=finish_wudu_parasite_cast(e,proposal,action,qctx,routed)
    if bianfu is not None:action=actions.precompose_bianfu(action,bianfu)
    proposed=copy_store_draft(action.after_store_state);deaths=[]
    if action.death_requests and context['private']:
        import dungeon_journal
        rng=actions.staged_owner_rng(action)
        for death in action.death_requests:
            if not death['private']:continue
            from native_dungeon_units import target,prepare_death
            boss=target(owner,death['target'])
            if not boss:raise ValueError('Description private death target changed')
            prepare_death(owner,proposed,boss,rng.rng)
            deaths.append(death['receipt'])
        action=actions.with_owner_rng(action,rng)
    actions.validate(action,cooldowns=owner.cooldowns)
    actions.validate_store_draft(action,proposed,death_owner_prepared=deaths)
    combined=dict(changes);combined.update(dict(action.power_changes))
    from native_career_speed_runtime import prepare as prepare_speed
    from native_longshou_party_combat import prepare_cast_threat
    threat_actions,threat_targets=prepare_cast_threat(owner,p)
    committed=Commit(_SEAL,p,action,proposed,combined,tuple(deaths),threat_actions,threat_targets)
    from native_career_puppet_request import prepare as prepare_puppet
    puppet=prepare_puppet(owner,e,committed)
    if puppet is not None:
        proposed=puppet.after_store_state
        actions.validate_store_draft(action,proposed,death_owner_prepared=deaths)
    from native_career_sister_request import prepare as prepare_sister
    sister=prepare_sister(owner,e,committed)if getattr(owner.c,'sister_runtime',None)is not None else None
    if sister is not None:
        proposed=sister.after_store_state
        actions.validate_store_draft(action,proposed,death_owner_prepared=deaths)
    from native_changsheng_shadow_owner import prepare_source as cs_shadow_prepare,validate as cs_shadow_validate
    shadow=cs_shadow_prepare(owner,e,replace(committed,store=proposed))
    if shadow is not None:proposed=shadow.after_store_state
    cs_shadow_validate(shadow,proposed)
    speed=prepare_speed(owner,e,action.state,qctx,proposed,routed)
    committed=replace(committed,store=proposed,speed=speed,puppet=puppet,sister=sister,shadow=shadow)
    from native_career_image_runtime import prepare as prepare_image,validate_store_draft as validate_image
    image=prepare_image(owner,e,committed)
    from native_career_image_runtime import get as get_image
    image_owner=get_image(owner,e)
    if image_owner is not None:
        from native_career_image_actions import prepare as prepare_image_actions
        image=prepare_image_actions(image_owner,committed,initial=image)
    validate_image(image,proposed)
    from native_zhenwu_shadow import cast_position
    from native_career_driver_parent import ROOT as DRIVER_ROOT,automatic_weiming
    automatic=automatic_weiming(owner,e,proposal,p.original_context)
    presentation=cast_position(e,DRIVER_ROOT if automatic else proposal['spell'],context,
        new_array=any((a['kind']=='area_marker' and a.get('feature')=='shouzhong.array')
            or (a['kind']=='daquying_armor' and a['active']) for a in p.batch.actions))
    from native_wudu_fusion import prepare_marker as prepare_wudu_marker
    marker=prepare_wudu_marker(owner,e,committed)
    return replace(committed,image=image,presentation=tuple(presentation),wudu_marker=marker,automatic_weiming=automatic)


def installed(owner,e,proposal,prepared):
    if prepared is None:return []
    if type(prepared)is not Commit or prepared.seal is not _SEAL or prepared.cast is not proposal.get('_career_cast'):
        raise ValueError('Sealed committed description Entry required')
    result=actions.install_after_store(prepared.action,cooldowns=owner.cooldowns,
        committed_store=owner.store.state,death_owner_prepared=prepared.death_receipts)
    from native_career_shendao_flaw import cast_installed as install_shendao_flaw_cast
    install_shendao_flaw_cast(owner,e,proposal,prepared)
    packets=[*prepared.presentation,*result['packets']]
    if proposal['spell']==18109501:
        deadlines=dict(prepared.action.primitive.cooldown_after)
        if 18110001 in deadlines:
            # 守中缩短上善调息，只更新上善自己写入的第5组。
            summons=owner.c.fashion_summons
            key=(e.actor,5)
            until=summons.cooldowns.get(key)
            record=summons.shared_group_sources.get(key)
            if record is not None and record[:2]==(18110001,until):
                from cooldown_protocol import CooldownRow,build_cooldown_instance
                import math
                now=prepared.cast.mechanic_context['now']
                after=deadlines[18110001]
                left=max(0,math.ceil((after-now)*1000))
                total=record[2]
                summons.cooldowns[key]=after
                summons.shared_group_records[key]=(after,total)
                summons.shared_group_sources[key]=(18110001,after,total)
                packets.append(build_cooldown_instance([CooldownRow(0,5,left,total if left else 0)]))
    from native_wudu_fusion import install_marker as install_wudu_marker
    packets.extend(install_wudu_marker(prepared.wudu_marker))
    from native_career_speed_runtime import installed as install_speed
    speed_packets,unexecuted=install_speed(owner,e,prepared.speed,result['unexecuted_deferred'])
    packets.extend(speed_packets)
    if not prepared.cast.mechanic_context['private']:
        from native_dungeon_packets import build_unit_dead
        import time
        packets.extend(build_unit_dead(d['target'],timestamp=int(time.time()))for d in result['death_requests'])
    from native_career_image_subject_rebind import prepare_world_install,after_world_install
    image_rebind=None
    if result['quotes']and not prepared.cast.mechanic_context['private']:
        image_rebind=prepare_world_install(owner,e,result['after_world_state'],source=prepared.action)
        key=(proposal['spell'],proposal['flow']);cast=owner.casts[key]
        # This original install owns spawn lifetimes, deaths and respawn clocks.
        packets.extend(owner._install_hit(result['after_world_state'],result['quotes'],key,
            dict(cast,entry_controller=id(e)),dict(skill_id=proposal['spell']))or[])
    if prepared.death_receipts:
        from native_dungeon_packets import build_unit_dead
        import time
        for death in prepared.action.death_requests:
            if death['receipt']not in prepared.death_receipts:continue
            packets.append(build_unit_dead(death['target'],timestamp=int(time.time())))
            if owner.boss and death['target']==owner.boss['actor']:owner.next_stage=owner.clock()+3
    packets.extend(sequence.committed(e,proposal,merge_state=True))
    from native_changsheng_shadow_owner import installed as cs_shadow_installed
    packets.extend(cs_shadow_installed(prepared.shadow))
    from native_career_puppet_request import installed as install_puppet
    packets.extend(install_puppet(owner,e,prepared.puppet))
    from native_career_sister_request import installed as install_sister
    packets.extend(install_sister(owner,e,prepared.sister,action=prepared.action))
    from native_career_image_runtime import installed as install_image
    packets.extend(install_image(owner,e,prepared.image)['packets'])
    after_world_install(image_rebind)
    if proposal['spell']==16102001:
        from native_career_action_read import now as action_now
        from native_taibai_current_source import install_wuhen
        install_wuhen(e,prepared.cast.mechanic_context['now'],action_now(e))
    proposal['state']=copy_transient_state(e.state)
    from native_career_driver_parent import record_paid
    packets.extend(record_paid(prepared,proposal))
    from native_career_tangmen_owned_channel import record_cast as channel_cast
    channel_cast(prepared,proposal)
    from native_shendao_fenghuo_owner import record_cast as shendao_channel_cast
    shendao_channel_cast(prepared,proposal)
    from native_career_umbrella_source import record_cast as umbrella_cast
    umbrella_cast(prepared,proposal)
    from native_yihua_wuyun_charge import record_cast as yihua_charge_cast
    yihua_charge_cast(prepared,proposal)
    from native_shaolin_array_owner import record_cast as shaolin_array_cast
    shaolin_array_cast(prepared,proposal)
    from native_tianxiang_team_source import record_aura as tianxiang_aura_cast
    tianxiang_aura_cast(prepared)
    from native_tianxiang_follow_motion import record_cast as follow_cast
    follow_cast(prepared,proposal)
    from native_dungeon_tangxuanling import Tangxuanling
    from native_dungeon_jiuchi import Jiuchi
    mechanic=getattr(owner,'document_mechanics',None)
    if type(mechanic)in(Tangxuanling,Jiuchi):mechanic.cast_installed(prepared,proposal)
    from native_longshou_party_combat import cast_installed as shared_cast_installed
    shared_feedback=shared_cast_installed(owner,prepared)
    if shared_feedback:packets=[packet for packet in packets if packet not in shared_feedback]
    if proposal['spell']==18110001:
        from native_player_combat_control import record_shouzhong_counter
        record_shouzhong_counter(owner,e,proposal,prepared)
    from native_player_combat_pojun_field import record as record_pojun_control
    record_pojun_control(owner,e,prepared.cast.batch.actions)
    owner.emit('career_description_cast_committed',root=proposal['spell'],flow=proposal['flow'],
        actions=len(prepared.action.applied),unexecuted=unexecuted,policy=POLICY)
    return packets
