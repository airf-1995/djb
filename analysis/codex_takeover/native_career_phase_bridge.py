"""One issued Entry leaf's description effects, owned by its original caller.

Primary damage/reward and derived effects share a detached original RNG stream
and the caller's one Store transaction. No child grants or independent timers.
The default gate remains off. Area/ground/pet owners supply their own proved
facts; an unsupported request remains listed as unexecuted.
"""
from dataclasses import dataclass,replace,field
import copy,math
from native_career_cast_bridge import enabled as cast_enabled
from native_career_mechanic_dispatch import Builder
from native_career_mechanic_facts import augment
from native_career_mechanic_state import copy_transient_state,profile_fingerprint
from native_career_target_registry import bind
from native_purchase_store import copy_store_draft
from native_career_damage_modifiers import bind as bind_math
from native_first_jump import STAGES as JUMP_STAGES
from native_roll_completion import ROLLS
from native_player_combat_skills import DAFA,DAOSHENG,DRIVER,GUIXUAN,HEGUANG,WEIMING,WUJI
import native_career_action_owner as actions
import native_career_sequence as sequence

_SEAL=object()


def enabled(e,phase):
    return bool(cast_enabled(e,phase['root'])and phase['kind']=='default')


def working_controller(e,phase):
    common_motion = phase['kind']=='default' and (phase['root'] in ROLLS or phase['root'] in JUMP_STAGES)
    if not common_motion and not enabled(e,phase)and not phase.get('literal_book_anchor'):return e
    from native_career_state_patch import clone_plain
    clone=copy.copy(e);clone.state=clone_plain(e.state);clone.serial=e.serial
    return clone


@dataclass(frozen=True)
class Phase:
    seal:object
    owner:object
    controller:object
    issued:object
    scope:tuple
    before_state:object
    generation:int
    serial:int
    profile_sha256:str
    builder:object
    facts:dict
    rng:object
    quote_owner:object
    math:object
    event:object
    per_quote_actions:tuple
    actual_leaf:object=None
    drinking_hits:list=field(default_factory=list)
    heloumingyue:object=None


def prepare(owner,e,phase,row,context,state,changes,*,builder=None,rng=None,fact_overrides=None,nearby_by_pose=None):
    if not enabled(e,phase):return None
    if not any(p is phase for p in e.issued.values())or e.generation!=phase['generation']:
        raise ValueError('Description requires actual issued current Entry phase')
    facts=augment(owner,e,context,root=phase['root'],flow=phase['flow'],generation=phase['generation'],
        ordinal=context.get('ordinal',phase['ordinal']),phase=row['id'],
        event_id=f'phase:{phase["root"]}:{phase["flow"]}:{phase["generation"]}:{phase["ordinal"]}',row=row,
        nearby_by_pose=nearby_by_pose)
    facts['powers'].update(changes)
    facts['paid_costs']={i:max(0,pair[0]-facts['powers'][i][0])for i,pair in context['powers'].items()}
    facts['damage_source']='owner';facts['damage_source_actor']=e.actor
    if fact_overrides:
        allowed={'target_count','target_player_count','player_target_count','target_count_origin','sequence_complete','complete_hit',
                 'primary_area_geometry','defer_guixuan_single','defer_feiyan_immunity'}
        if set(fact_overrides)-allowed:raise ValueError('Unknown actual primary target-set facts')
        from native_career_state_patch import clone_plain
        facts.update(clone_plain(fact_overrides))
    from native_career_phase_sources import resolution
    damage_leaves,_=resolution(e,row)
    if len(damage_leaves)>1:raise ValueError('Description actual multi-Logic damage leaves require their own issued-stage owner')
    actual_leaf=damage_leaves[0]if damage_leaves else None
    facts['actual_skill_id']=actual_leaf or row['id']
    source=phase.get('career_sequence')
    if source is not None:
        facts['last_phase']=source.ordinal==len(source.sequence.plan['stages'])
        if phase['root']==HEGUANG:
            from native_player_combat_heguang import POJUN_REPLACEMENT
            facts['heguang_replacement']=source.sequence.plan.get('ack_spell')==POJUN_REPLACEMENT
        facts['fact_origins']['last_phase']='actual sealed original sequence physical final DEFAULT;not inferred from damage count'
    if actual_leaf and facts.get('target'):
        facts['damage_attempt']=True
        facts.setdefault('fact_origins',{})['damage_attempt']='actual owned positive DEFAULT about to original quote;not support/preview/utility contact'
    from native_xueyi_dash_source import facts as xueyi_dash_facts
    facts=xueyi_dash_facts(e,row,facts)
    from native_career_sister_combat import source_facts
    facts=source_facts(owner,e,phase,facts)
    from native_career_sister_image_coattack import settlement_facts as coattack_facts
    facts=coattack_facts(owner,e,phase,facts)
    from native_career_tangmen_channels import source_facts as tangmen_facts
    facts=tangmen_facts(owner,e,phase,row,facts)
    from native_tangmen_fusion import facts as tangmen_fusion_facts
    facts=tangmen_fusion_facts(owner,e,phase,row,facts)
    from native_shaolin_fusion import phase_facts as shaolin_fusion_facts
    facts=shaolin_fusion_facts(e,facts)
    from native_changsheng_fusion import phase_facts as changsheng_fusion_facts
    facts=changsheng_fusion_facts(e,facts)
    from native_wanxiang_fusion import facts as wanxiang_fusion_facts
    facts=wanxiang_fusion_facts(e,facts,state)
    from native_changsheng_fusion_puppet import phase_facts as fusion_puppet_facts
    facts=fusion_puppet_facts(owner,e,phase,facts)
    from native_career_bound_selectors import phase_facts as bound_facts
    facts=bound_facts(owner,e,phase,row,facts)
    if builder is None:builder=Builder(e.profile,state,facts)
    elif(type(builder)is not Builder or builder.profile is not e.profile
         or builder.context['scope']!=tuple(context['scope'])):raise ValueError('Existing actual phase builder required')
    from native_career_tangmen_channels import prepare_builder as tangmen_builder
    builder=tangmen_builder(e,phase,row,facts,builder)
    from native_career_umbrella_source import prepare_builder as umbrella_builder
    builder=umbrella_builder(e,phase,row,facts,builder)
    from native_zhenwu_visual_resources import phase_visual
    phase_visual(e,phase,row,builder)
    if phase['root']==16400000:
        from native_taibai_current_source import stage_jianlv_fifth
        stage_jianlv_fifth(phase,row,builder)
    elif phase['root']==16103001:
        from native_taibai_current_source import stage_canglong_bind
        stage_canglong_bind(phase,row,builder)
    elif phase['root']==16112001:
        if (phase['skill'],phase['ordinal'],phase['behavior'],phase['strike_type'])!=(16112001,1,161120,0):
            raise ValueError('燕回朝阳施法者状态须来自原161120后撤阶段')
        builder.actions.append(dict(kind='taibai_yanhui_actor_buffs',source_root=phase['root']))
    elif phase['root']==16107001:
        from native_taibai_current_source import fenglei_bind_action
        builder.actions.append(fenglei_bind_action(phase))
    elif phase['root']==16106001:
        from native_taibai_current_source import stage_feiyan_actor
        stage_feiyan_actor(phase,row,builder)
    from native_entry_event_bridge import has_events
    from native_skill_event_modifiers import prepare as event_prepare,require_complete
    event=phase.get('event_modifiers')
    if event is not None and event.identity.target!=(facts.get('target')or 0):event=None
    if event is None and has_events(e,phase['root'],row['id']):
        event=event_prepare(e,phase['root'],row['id'],state,facts,flow=phase['flow'],
            generation=phase['generation'],phase='default:'+str(phase['ordinal']))
        require_complete(event)
    from native_career_description_overrides import filter_event_modifiers
    event=filter_event_modifiers(e.profile,phase['root'],event)
    from native_career_owner_facts import event_ownership
    facts=event_ownership(e,facts,event)
    if event is not None:
        native_groups=[];features=[]
        for operand in event.operands:
            if(operand.property,operand.mode)!=('CritRatio','Add'):continue
            if(operand.row_id,operand.group_id,operand.value)==(15305300,15305300,'0.5'):native_groups.append(15305300)
            if(operand.row_id,operand.group_id,operand.value)==(14114101,14114100,'0.25'):features.append('fenghua.wuqu_crit')
        facts['native_event_crit_groups']=native_groups
        facts['already_applied_features']=list(dict.fromkeys((*facts.get('already_applied_features',()),*features)))
    before=None;math_modifier=None;instant=[]
    if actual_leaf and facts.get('target'):
        before=builder.add('before_damage',**facts)
        values=dict(before.modifiers)if before else{}
        for action in before.actions if before else():
            if(action['kind']=='combat_stat_modifier'and 'seconds'not in action
               and 'duration'not in action and(action.get('exact_component_only')is True
               or action.get('passive_skill')in e.profile.get('skills',()))):
                for key in('external_attack_multiplier','internal_attack_multiplier'):
                    if key in action:values[key]=values.get(key,1)*action[key]
                instant.append(action)
        multiplier=context.get('sequence_damage_multiplier',1)
        if type(multiplier)not in(int,float)or not math.isfinite(multiplier)or not 0<=multiplier<=1000:
            raise ValueError('Actual sequence damage multiplier invalid')
        values['damage_multiplier']=values.get('damage_multiplier',1)*multiplier
        from native_career_target_conditions import amplify as target_condition_damage
        values=target_condition_damage(e,facts['target'],values,registry=bind(owner,e,context))
        if e.profile['id']==7:
            from native_tianxiang_layer_owner import damage_factor
            values['damage_multiplier']*=damage_factor(e,state,facts)
        from native_shenwei_description_source import damage_values as shenwei_damage_values
        values=shenwei_damage_values(owner,e,facts,values)
        from native_shaolin_team_source import damage_values as shaolin_team_damage
        values=shaolin_team_damage(owner,e,facts,values,builder.state)
        from native_shendao_team_source import damage_values as shendao_team_damage
        values=shendao_team_damage(owner,e,facts,values,builder.state)
        from native_shenwei_team_source import damage_values as longgang_team_damage
        values=longgang_team_damage(owner,e,facts,values)
        from native_yihua_team_source import damage_values as yihua_team_damage
        values=yihua_team_damage(owner,e,facts,values,builder.state)
        from native_tianxiang_team_source import damage_values as tianxiang_team_damage
        values=tianxiang_team_damage(owner,e,facts,values,builder.state)
        from native_tianxiang_fusion import damage_values as tianxiang_follow_damage
        values=tianxiang_follow_damage(owner,e,facts,values)
        from native_conglong_team_source import damage_values as conglong_team_damage
        values=conglong_team_damage(owner,e,facts,values,builder.state)
        from native_gaibang_jianghu import team_damage as jianghu_team_damage
        values=jianghu_team_damage(owner,e,facts,values,builder.state)
        math_modifier=bind_math(values,actor=e.actor,target=facts['target'],root=phase['root'],
            skill=actual_leaf,scope=tuple(context['scope']),flow=phase['flow'],generation=phase['generation'],
            phase='default:'+str(phase['ordinal']))
    rng=copy.deepcopy(owner.rng)if rng is None else rng
    quote_owner=copy.copy(owner);quote_owner.rng=rng
    from native_dungeon_heloumingyue_combat import begin as begin_heloumingyue
    document=begin_heloumingyue(owner,owner.store.state)if context['private']else None
    return Phase(_SEAL,owner,e,phase,tuple(context['scope']),copy_transient_state(e.state),e.generation,e.serial,
        profile_fingerprint(e.profile),builder,facts,rng,quote_owner,math_modifier,event,tuple(instant),actual_leaf,
        heloumingyue=document)


def quote_arguments(p,legacy=None):
    if p is None:return dict(legacy or{})
    out={}
    if p.event is not None:out['event_modifiers']=p.event
    if p.math is not None:out['career_modifiers']=p.math
    if p.heloumingyue is not None:out['document_combat']=p.heloumingyue
    return out


def quote_owner(p,owner):return p.quote_owner if p is not None else owner
def quote_rng(p,owner):return p.rng if p is not None else owner.rng


def quote_player(p,owner,skill,caster,target,*,root,context=None,remote_image=None,owned_image=None,**kwargs):
    """Keep the sealed drinking result beside this actual issued quote."""
    if target.cannot_block_until and 'now' not in kwargs:kwargs['now']=owner.clock()
    from native_career_tangmen_channels import adjust_caster as tangmen_caster
    caster=tangmen_caster(p,caster)
    from native_career_bound_selectors import adjust_caster as bound_caster
    caster=bound_caster(p,caster)
    from native_changsheng_fusion_puppet import quote_source as fusion_puppet_quote
    puppet=fusion_puppet_quote(p,skill,caster,target,**kwargs)
    if puppet is not None:return puppet
    from native_career_sister_combat import quote_source
    sister=quote_source(p,skill,target,**kwargs)
    if sister is not None:return sister
    execution=None
    if p is not None and p.heloumingyue is not None and remote_image is None and owned_image is None:
        from native_dungeon_heloumingyue_source import prepare_execute
        execution=prepare_execute(p,target)
        if execution is not None:
            p.heloumingyue.authorize_execute(execution,p.owner.store.state)
            target=p.heloumingyue.project(target)
    from native_career_drinking_owner import enabled,prepare,quote
    if p is None or not enabled(p.controller.profile,root):
        from native_shenbing_hit import quote_player as original
        result=original(owner,skill,caster,target,root=root,context=context,remote_image=remote_image,owned_image=owned_image,**kwargs)
        return p.heloumingyue.execution_plan(result)if execution is not None else result
    e=p.controller;facts=p.facts;state=p.builder.state;ids=[];groups=[]
    for buff in state.get('buffs',{}).get(str(target.actor_id),{}).values():
        if buff.get('until',0)<=facts['now']:continue
        if type(buff.get('id'))is int:ids.append(buff['id'])
        if buff.get('definition_captured')and type(buff.get('group'))is int:groups.append(buff['group'])
    projection=prepare(e.profile,owner.store.state.shenbing,caster,target,root=root,
        resolved=p.actual_leaf or skill,context=facts,state=state,
        target_rage=facts.get('target_powers',{}).get(9),target_buff_ids=ids,
        target_buff_groups=groups,owned_decorators=e.profile.get('deco_ids',()))
    from native_dungeon_quwuyi import Quwuyi
    mechanic=getattr(p.owner,'document_mechanics',None)
    if type(mechanic)is Quwuyi and mechanic.eligible_finisher(projection):
        target=replace(target,hp_floor=0)
        projection=prepare(e.profile,owner.store.state.shenbing,caster,target,root=root,
            resolved=p.actual_leaf or skill,context=facts,state=state,
            target_rage=facts.get('target_powers',{}).get(9),target_buff_ids=ids,
            target_buff_groups=groups,owned_decorators=e.profile.get('deco_ids',()))
    hit=quote(projection,rng=p.rng,now=owner.clock(),event_modifiers=kwargs.get('event_modifiers'),
        career_modifiers=kwargs.get('career_modifiers'),document_combat=p.heloumingyue if execution is not None else None)
    p.drinking_hits.append(hit)
    return hit.damage_plan


@dataclass(frozen=True)
class Commit:
    seal:object
    phase:object
    action:object
    store:object
    changes:dict
    deaths:tuple
    primary_deaths:tuple
    views:object
    motion:object=None
    speed:object=None
    image:object=None
    shadow:object=None
    sister_command:object=None
    shared_target_statuses:tuple=()
    yulingong_profile:object=None
    fenglei_players:object=None
    bamen_transition:object=None


def _shared_phase(p):
    if not p.facts['private']:return None
    from native_longshou_party_combat import service
    shared=service(p.owner)
    if shared is not None and shared.pending is not None and shared.pending.get('phase') is p.issued:
        return shared


def resolved_hit(p,primary,*,primary_area=None,sequence_budget=None,**extra):
    from native_career_public_combat import impact
    impact(p.builder.state,p.facts,primary)
    from native_career_sequence_hits import record
    completion={}if p.facts.get('remote_sister_coattack_committed')else record(
        p.controller,p.issued,p.builder.state,p.facts,primary,budget=sequence_budget)
    extra.update(completion)
    from native_career_hit_rng import facts as primary_rng_facts
    extra.update(primary_rng_facts(p,primary))
    if primary:
        facts=dict(hit=bool(primary['damage']),actual_attack_landed=any(h['hit']for h in primary['hits']),
            damage=primary['damage'],killed=bool(primary['killed']),
            target=p.facts.get('target'),target_new_hp=tuple(primary['new_hp']),
            target_new_dingli=tuple(primary['new_dingli']),
            target_broken=primary['new_dingli'][1]>0 and primary['new_dingli'][0]==0,actual_hit_count=1,
            critical=any(h['critical']for h in primary['hits']),blocked=any(h['blocked']for h in primary['hits']),
            target_dingli_broken=primary['new_dingli'][1]>0 and primary['new_dingli'][0]==0)
    else:facts=dict(hit=False,actual_attack_landed=False,damage=0,killed=False,actual_hit_count=0)
    from native_gaibang_jianghu import contacts as jianghu_contacts
    spray_targets=jianghu_contacts(p,primary)
    if spray_targets:
        facts.update(hit=True,utility_contact=True,jianghu_spray_targets=spray_targets,target_count=len(spray_targets),
                     target_is_player=False,utility_contact_policy='LOCAL same-layer frontal 500cm NPC contact')
    if primary:
        from native_career_image_damage import settlement_facts as image_settlement_facts
        facts.update(image_settlement_facts(p,primary))
        if p.controller.profile['id']==0 and p.issued['root'] in(DAFA,DAOSHENG,DRIVER,GUIXUAN,HEGUANG,WEIMING,WUJI):
            # 阙阴、阳明、珑铸与势沉读取实际命中，护卫减伤可将气血扣除降至零。
            facts['hit']=any(h['hit']for h in primary['hits'])
        if p.controller.profile['id']==9 and p.issued['root']==20007001:
            # 漱玉诀按实际命中回复香意；伤害为零的确认命中仍满足该描述。
            facts['hit']=any(h['hit']for h in primary['hits'])
        if p.controller.profile['id']==1:
            # 太白的命中奖励和控制读取实际接触，NPC气血下限不应将其变成落空。
            facts['hit']=facts['actual_attack_landed']
            if p.issued['root']==16103001:
                from native_taibai_current_source import CANGLONG_FLOAT_MS,dash_control_contact
                if dash_control_contact(primary):
                    p.builder.actions.append(dict(kind='control_request',control='knockup',
                        target=primary['target'],seconds=CANGLONG_FLOAT_MS/1000,
                        feature='canglong.defender',source_root=p.issued['root']))
            elif p.issued['root']==16107001:
                from native_taibai_current_source import FENGLEI_DEFENDER_MS,dash_control_contact
                if dash_control_contact(primary):facts['fenglei_bind_ms']=FENGLEI_DEFENDER_MS
            elif p.issued['root'] in (16105001,16108001,16113001):
                from native_taibai_current_source import input_defender_statuses
                defender=input_defender_statuses(p.issued['root'],p.issued['skill'],p.issued['behavior'],
                    p.issued['strike_type'],primary)
                if defender:
                    bind_ms=defender[0][1] if p.issued['root']==16108001 else next(ms for buff,ms in defender if buff in (1002,1054))
                    p.builder.actions.append(dict(kind='control_request',control='bind',
                        target=primary['target'],seconds=bind_ms/1000,defender_statuses=defender,
                        feature='taibai.input_defender',source_root=p.issued['root']))
            elif p.issued['root']==16106001 and facts['hit'] and not facts['killed']:
                from native_taibai_current_source import feiyan_defender_statuses
                defender=feiyan_defender_statuses(p.issued['behavior'],p.issued['strike_type'])
                if defender:
                    p.builder.actions.append(dict(kind='control_request',control='suppression',
                        target=primary['target'],seconds=defender[0][1]/1000,defender_statuses=defender,
                        feature='feiyan.defender',source_root=p.issued['root']))
    # Strict impact contracts never receive a fabricated hit on support/whiff.
    drinking=None
    if p.drinking_hits:
        from native_career_drinking_owner import hit_facts
        drinking=p.drinking_hits[-1]
        if drinking.damage_plan!=primary:raise ValueError('Actual drinking result changed before hit effects')
        actual_result=dict(facts)
        facts.update(hit_facts(drinking,p.facts))
        facts.update(actual_result) # Never let pre-hit context replace actual HP/DP/critical outcomes.
    from native_career_shendao_flaw import original_hit_facts as shendao_actual_hit
    facts.update(shendao_actual_hit(p,primary))
    if facts['hit']or p.controller.profile['id']not in(0,4,9,11):
        context=dict(p.facts);context.update(facts);context.update(extra)
        before_hit_actions=len(p.builder.actions)
        hit_plan=p.builder.add('hit',**context)
        from native_career_additional_owner import capture_hit as additional_hit
        additional_hit(p,primary,before_hit_actions,hit_plan)
        from native_career_shendao_flaw import record_hit as shendao_flaw_hit
        shendao_flaw_hit(p,primary,before_hit_actions,hit_plan)
        from native_career_tangmen_channels import resolved_hit as tangmen_hit
        tangmen_hit(p,primary)
        from native_career_periodic_owner import capture as periodic_capture
        periodic_capture(p,primary)
        from native_wudu_blood_area import capture as wudu_blood_area_capture
        wudu_blood_area_capture(p,primary)
        from native_zhenwu_guixuan_gather import capture as guixuan_gather
        guixuan_gather(p,primary,area=primary_area)
        from native_career_umbrella_source import record_hit as umbrella_hit
        umbrella_hit(p,primary)
        from native_wanxiang_original_core_knacks import record_hit as original_wanxiang_hit
        original_wanxiang_hit(p,primary)
    from native_tangmen_followups import capture as capture_tangmen_coattack
    capture_tangmen_coattack(p,primary)
    if drinking is not None:
        from native_career_drinking_owner import prepare_rewards,materialize_reward
        ctx=dict(p.facts,powers=dict(p.builder.powers))
        reward=prepare_rewards(p.controller,drinking,p.builder.state,ctx)
        p.builder.state=materialize_reward(reward,p.builder.state,ctx)
        p.builder.powers.update(dict(reward.power_changes))
        p.builder.actions.extend((*reward.actions,*reward.deferred))


def finish(p,state,context,primary,changes,store_draft,*,world_draft=None,allocator_start=None,primary_deaths=(),
           resolved=False,motion=None,primary_quotes=(),jiuchi=None,bamen_transition=None):
    if p is None:return None
    e=p.controller;owner=p.owner
    from native_changsheng_fusion import validate_phase as validate_changsheng_fusion_phase
    validate_changsheng_fusion_phase(p)
    from native_changsheng_fusion_puppet import validate_phase as validate_puppet_phase
    validate_puppet_phase(p)
    from native_wanxiang_fusion import validate_phase as validate_wanxiang_fusion_phase
    validate_wanxiang_fusion_phase(p)
    from native_tangmen_fusion import validate_phase as validate_tangmen_fusion
    validate_tangmen_fusion(owner,e,p.facts)
    from native_shaolin_team_source import validate_damage as validate_shaolin_team_damage
    validate_shaolin_team_damage(owner,e,p.facts)
    from native_shendao_team_source import validate_damage as validate_shendao_team_damage
    validate_shendao_team_damage(owner,e,p.facts)
    from native_shenwei_team_source import validate_damage as validate_longgang_team_damage
    validate_longgang_team_damage(owner,e,p.facts)
    from native_yihua_team_source import validate_damage as validate_yihua_team_damage
    validate_yihua_team_damage(owner,e,p.facts)
    from native_tianxiang_team_source import validate_damage as validate_tianxiang_team_damage
    validate_tianxiang_team_damage(owner,e,p.facts)
    from native_tianxiang_fusion import validate_damage as validate_tianxiang_follow_damage
    validate_tianxiang_follow_damage(owner,e,p.facts)
    from native_conglong_team_source import validate_damage as validate_conglong_team_damage
    validate_conglong_team_damage(owner,e,p.facts)
    from native_gaibang_jianghu import validate_team_damage as validate_jianghu_team_damage
    validate_jianghu_team_damage(owner,e,p.facts)
    if(e.state!=p.before_state or e.generation!=p.generation or e.serial!=p.serial
       or profile_fingerprint(e.profile)!=p.profile_sha256 or e.scope!=p.scope):
        raise ValueError('Description phase source changed before Store')
    if not resolved:resolved_hit(p,primary)
    from native_zhenwu_visual_resources import pursuit_attacker_actions
    pursuit_actions=pursuit_attacker_actions(motion)
    if pursuit_actions:
        p.builder.actions.extend(pursuit_actions)
        target=motion.proposal.job.target.actor
        quotes=[q.get('damage_plan',q) for q in primary_quotes] if primary_quotes else [primary]
        if any(q and q['target']==target and not q['killed']
                and any(hit['hit'] for hit in q['hits']) for q in quotes):
            from native_zhenwu_visual_resources import SHANGSHAN_PURSUIT_CONTROL_MS
            p.builder.actions.append(dict(kind='control',control='suppression',source_root=p.issued['root'],
                target=target,seconds=SHANGSHAN_PURSUIT_CONTROL_MS/1000,feature='zhenwu.pursuit_control'))
    from native_dungeon_conglongyu import Conglongyu
    from native_dungeon_sisters import Sisters
    from native_dungeon_heloumingyue import Heloumingyue
    if p.heloumingyue is not None:
        if jiuchi is not None and jiuchi is not p.heloumingyue:raise ValueError('贺楼主命中不能替换已认证的同批事务')
        if jiuchi is None:
            jiuchi=p.heloumingyue
            if primary_quotes:
                from native_dungeon_combat import advance
                advance(jiuchi,store_draft,p.facts['event_id']+':primary-batch',[q['damage_plan']for q in primary_quotes],p.rng)
    elif jiuchi is None and type(getattr(owner,'document_mechanics',None))in(Conglongyu,Sisters) and primary_quotes:
        from native_dungeon_combat import begin,advance
        jiuchi=begin(owner,owner.store.state)
        if jiuchi is not None:advance(jiuchi,store_draft,p.facts['event_id']+':primary-batch',[q['damage_plan']for q in primary_quotes],p.rng)
    from native_career_sister_combat import prepare_phase as prepare_sister_hit,absorb as absorb_sister,compose_action as compose_sister,stage_impact as stage_sister_impact
    sister=prepare_sister_hit(p,primary,store_draft,world_draft=world_draft,primary_quotes=primary_quotes,jiuchi=jiuchi)
    sister=stage_sister_impact(sister,jiuchi)
    if sister is not None:
        store_draft=absorb_sister(sister,p.builder)
        p.rng.setstate(sister.rng_after)
        if world_draft is not None:world_draft=sister.world_after
    from native_career_tangmen_channels import finish_phase as tangmen_finish_phase
    tangmen_finish_phase(p)
    from native_shenwei_fusion import finish_phase as shenwei_fusion_finish
    shenwei_fusion_finish(p)
    from native_shendao_fusion import finish_phase as tianya_finish
    tianya_finish(p)
    from native_conglong_fusion import finish_phase as hualong_finish
    hualong_finish(p)
    from native_longshou_party_combat import take_target_statuses
    shared_target_statuses=take_target_statuses(p)
    batch=p.builder.finish()
    combined=dict(context['powers']);combined.update(changes)
    combined=batch.merge_powers(combined)
    changed={i:pair for i,pair in combined.items()if tuple(context['powers'][i])!=tuple(pair)}
    from native_career_state_patch import make,apply as apply_patch
    state=apply_patch(state,make(p.builder.source,p.builder.state));proposed=copy_store_draft(store_draft)
    if p.issued['root']==WEIMING:
        from native_zhenwu_weiming_coattack import schedule
        coattack_primary=primary
        if coattack_primary is None and primary_quotes:
            single,=primary_quotes
            coattack_primary=single['damage_plan']
        schedule(p,state,coattack_primary)
    for i,pair in changed.items():
        if i in(0,1,4):proposed.powers[i]=pair
    if motion is not None:
        import native_career_motion_bridge as motion_bridge
        # 共享苍龙的前冲状态只在源方确认原起点后安装。
        if p.issued['root']!=16103001 or _shared_phase(p) is None:
            state=motion_bridge.merge_state(motion,state)
        proposed=motion_bridge.merge_store_draft(motion,proposed)
    # Timeless passive component modifiers applied to this exact damage quote
    # are not converted into persistent leases with an invented lifetime.
    routed=[a for a in batch.actions if not(a['kind']=='combat_stat_modifier'
        and 'seconds'not in a and 'duration'not in a and(a.get('exact_component_only')is True
        or a.get('passive_skill')in e.profile.get('skills',())))]
    from native_career_state_patch import clone_plain
    qctx=clone_plain(p.facts);qctx.update(store_draft=proposed,
        _career_original_rng_after=p.rng.getstate(),_career_allocator_start=allocator_start if allocator_start is not None else e.serial)
    if jiuchi is not None:qctx['_jiuchi_combat']=jiuchi
    qctx['powers']=dict(combined)
    if p.facts['root']==18105001 and p.drinking_hits:
        qctx['_career_drinking_clear_hit']=p.drinking_hits[-1]
    qctx['_career_primary_dingli_after']={}
    qctx['_career_primary_hp_after']={}
    if primary and p.facts.get('target'):
        qctx['_career_primary_dingli_after'][p.facts['target']]=tuple(primary['new_dingli'])
        qctx['_career_primary_hp_after'][p.facts['target']]=tuple(primary['new_hp'])
    for quoted in primary_quotes:
        quoted_plan=quoted.get('damage_plan',quoted)
        if quoted_plan.get('target')and quoted_plan.get('new_dingli'):
            qctx['_career_primary_dingli_after'][quoted_plan['target']]=tuple(quoted_plan['new_dingli'])
    if world_draft is not None:qctx['world_draft']=world_draft
    from native_career_additional_owner import route as additional_actions
    # 批量命中已逐目标捕获凭据，收尾只消费这些凭据；展示用首目标不属于末目标 Phase。
    routed,qctx=additional_actions(p,routed,qctx,None if primary_quotes else primary)
    from native_xueyi_sister_command import prepare_phase as prepare_xueyi_command
    sister_command=prepare_xueyi_command(p,state,qctx['store_draft'])
    if sister_command is not None:
        state=sister_command.service.merge_state(sister_command,state)
        qctx['store_draft']=sister_command.after_store_state
        from native_xueyi_fusion import unclaimed as sister_fusion_unclaimed
        routed=sister_fusion_unclaimed(routed,sister_command.applied)
    action=actions.prepare_actions(owner,e,routed,state,qctx,registry=bind(owner,e,context),cooldowns=owner.cooldowns)
    from native_tangmen_followups import finish_actions as finish_tangmen_followups
    action=finish_tangmen_followups(e,action,routed,state,qctx,bind(owner,e,context))
    if sister is not None:action=compose_sister(sister,action)
    proposed=copy_store_draft(action.after_store_state);deaths=[]
    if action.death_requests and context['private']:
        import dungeon_journal
        rng=actions.staged_owner_rng(action)
        for death in action.death_requests:
            if not death['private']:continue
            from native_dungeon_units import target,prepare_death
            boss=target(owner,death['target']);ctx=proposed.travel['instance']
            if not boss:raise ValueError('Description private phase death target changed')
            if death['target']in ctx['dead']:
                if death['target']in primary_deaths:continue
                from native_dungeon_juezhi_combat import Transition as JuezhiTransition
                if type(action.jiuchi)is JuezhiTransition and action.jiuchi.payload['state']['closed']:
                    deaths.append(death['receipt'])
                    continue
                raise ValueError('Description duplicate private phase death')
            prepare_death(owner,proposed,boss,rng.rng,root=p.facts['root'])
            deaths.append(death['receipt'])
        action=actions.with_owner_rng(action,rng)
    if context['private']:
        from native_dungeon_leizang import Leizang
        if type(owner.document_mechanics) is Leizang:
            owner.document_mechanics.stage_boundary(proposed)
        from native_dungeon_xuewumei import current as xue_current
        xue = xue_current(owner)
        if xue is not None:xue.prepare_stage(proposed)
        from native_dungeon_peidaoshi import current as pei_current
        pei = pei_current(owner)
        if pei is not None:pei.prepare_stage(proposed)
        from native_dungeon_xuanjia import current as xuanjia_current
        xuan = xuanjia_current(owner)
        if xuan is not None:xuan.prepare_stage(proposed)
        from native_dungeon_xuezi import current as xuezi_current
        xuezi = xuezi_current(owner)
        if xuezi is not None:xuezi.prepare_stage(proposed)
        from native_dungeon_ximen import current as ximen_current
        ximen = ximen_current(owner)
        if ximen is not None:
            ximen.prepare_stage(proposed)
        from native_dungeon_luxiaofeng import current as lu_current
        lu = lu_current(owner)
        if lu is not None:
            lu.prepare_quoted_books(proposed, qctx['_career_primary_dingli_after'], action)
            lu.prepare_stage(proposed)
        from native_dungeon_conglongxuan import current as clx_current
        clx = clx_current(owner)
        if clx is not None:clx.prepare_stage(proposed)
        from native_dungeon_huamanlou import current as hua_current
        hua = hua_current(owner)
        if hua is not None:
            hua_rng=actions.staged_owner_rng(action)
            hua.prepare_stage(proposed,rng=hua_rng.rng)
            action=actions.with_owner_rng(action,hua_rng)
        from native_dungeon_rongsuwen import current as rong_current
        rong = rong_current(owner)
        if rong is not None:
            rong_rng=actions.staged_owner_rng(action)
            rong.prepare_stage(proposed,rng=rong_rng.rng)
            action=actions.with_owner_rng(action,rong_rng)
        from native_dungeon_suyelai import current as su_current
        su = su_current(owner)
        if su is not None:
            su_rng=actions.staged_owner_rng(action)
            su.prepare_stage(proposed,rng=su_rng.rng)
            action=actions.with_owner_rng(action,su_rng)
        from native_dungeon_liqinglian import current as li_current
        li = li_current(owner)
        if li is not None:
            li_rng=actions.staged_owner_rng(action)
            li.prepare_stage(proposed,rng=li_rng.rng)
            action=actions.with_owner_rng(action,li_rng)
        from native_dungeon_gongsunling import current as gsl_current
        gsl = gsl_current(owner)
        if gsl is not None:gsl.prepare_stage(proposed)
        from native_dungeon_zhuque import current as zhu_current
        zhu = zhu_current(owner)
        if zhu is not None:
            at=zhu.at_ms(p.facts['now'])
            action,sister_death=actions.precompose_zhuque_reflection(action,proposed,zhu,at,p.facts['event_id'])
            if sister_death is not None:
                sister_command=sister_death
                proposed=copy_store_draft(sister_death.after_store_state)
            zhu.prepare_quoted_phantom(proposed,qctx['_career_primary_dingli_after'],at=at,action=action)
            zhu.prepare_stage(proposed,captured_ms=at)
        from native_dungeon_wanchunliu import current as wan_current
        wan = wan_current(owner)
        if wan is not None:
            wan_rng=actions.staged_owner_rng(action)
            wan.prepare_stage(proposed,rng=wan_rng.rng)
            action=actions.with_owner_rng(action,wan_rng)
        from native_dungeon_tujiaojiao import current as tu_current
        tu = tu_current(owner)
        if tu is not None:
            tu_rng=actions.staged_owner_rng(action)
            tu.prepare_stage(proposed,rng=tu_rng.rng)
            action=actions.with_owner_rng(action,tu_rng)
        from native_dungeon_yannantian import current as yan_current
        yan = yan_current(owner)
        if yan is not None:
            yan_rng=actions.staged_owner_rng(action)
            yan.prepare_stage(proposed,rng=yan_rng.rng)
            action=actions.with_owner_rng(action,yan_rng)
        from native_dungeon_jiangxiaoyu import current as jiang_current
        jiang = jiang_current(owner)
        if jiang is not None:
            jiang_rng=actions.staged_owner_rng(action)
            jiang.prepare_stage(proposed,rng=jiang_rng.rng)
            action=actions.with_owner_rng(action,jiang_rng)
        from native_dungeon_zhangjing import current as zhang_current
        zhang = zhang_current(owner)
        if zhang is not None:
            zhang_rng=actions.staged_owner_rng(action)
            zhang.prepare_stage(proposed,rng=zhang_rng.rng)
            action=actions.with_owner_rng(action,zhang_rng)
        from native_dungeon_xianhe import Xianhe
        if type(owner.document_mechanics) is Xianhe:
            owner.document_mechanics.stage_boundary(proposed)
    if bamen_transition is not None:
        dingli_effects=tuple((patch.target.actor,patch.changes['dingli'])
                            for patch in action.primitive.targets if 'dingli'in patch.changes)
        if dingli_effects:
            bamen_transition=owner.document_mechanics.stage_hits(
                proposed,(),dingli_effects=dingli_effects,preceding=bamen_transition)
    changed.update(dict(action.power_changes))
    views=sequence.prepare_views(e,action.state,p.facts,cooldowns=owner.cooldowns)
    actions.validate(action,cooldowns=owner.cooldowns);sequence.validate_views(views)
    actions.validate_store_draft(action,proposed,death_owner_prepared=deaths)
    yulingong_profile=None
    if context['private'] and 'yulingong' in proposed.travel['instance'] and owner.yulingong_transaction is not None:
        yulingong_profile=owner.yulingong_transaction[0](proposed)
        if yulingong_profile is not None:
            action=actions.precompose_yulingong_powers(action,proposed)
            changed.update(dict(action.power_changes))
        actions.validate_store_draft(action,proposed,death_owner_prepared=deaths)
    if motion is not None:motion_bridge.validate_store_draft(motion,proposed)
    from native_career_speed_runtime import prepare as prepare_speed
    speed=prepare_speed(owner,e,action.state,p.facts,proposed,routed)
    committed=Commit(_SEAL,p,action,proposed,changed,tuple(deaths),tuple(primary_deaths),views,motion,speed,
                     bamen_transition=bamen_transition)
    from native_changsheng_shadow_owner import prepare_phase as cs_shadow_prepare,validate as cs_shadow_validate
    shadow=cs_shadow_prepare(owner,e,committed)
    if shadow is not None:
        proposed=shadow.after_store_state
        committed=replace(committed,store=proposed,shadow=shadow)
    cs_shadow_validate(shadow,proposed)
    from native_career_image_runtime import prepare as prepare_image,validate_store_draft as validate_image
    image=prepare_image(owner,e,committed)
    from native_career_image_runtime import get as get_image
    image_owner=get_image(owner,e)
    if image_owner is not None:
        from native_career_image_actions import prepare as prepare_image_actions
        image=prepare_image_actions(image_owner,committed,initial=image)
    validate_image(image,proposed)
    if sister_command is not None:sister_command=sister_command.service.bind_store(sister_command,proposed)
    from native_dungeon_quwuyi import Quwuyi
    mechanic=getattr(owner,'document_mechanics',None)
    if type(mechanic)is Quwuyi:
        for hit in p.drinking_hits:
            if hit.result['killed']and hit.projection.original.target.actor_id==mechanic.boss['actor']and not mechanic.eligible_finisher(hit.projection,fresh=True):
                raise ValueError('曲无忆饮血终结资格在写盘前改变')
    from native_taibai_fenglei_mixed import prepare_npc as prepare_fenglei_players
    return replace(committed,fenglei_players=prepare_fenglei_players(committed),image=image,sister_command=sister_command,shared_target_statuses=shared_target_statuses,
                   yulingong_profile=yulingong_profile)


def installed(prepared):
    if prepared is None:return None
    if type(prepared)is not Commit or prepared.seal is not _SEAL:raise ValueError('Sealed description phase commit required')
    p=prepared.phase;e=p.controller;owner=p.owner
    taibai_windows=e.profile['id']==1 and (p.issued['root']==16103001 or 16107200 in e.profile.get('_knack_deco_groups',()))
    shared=_shared_phase(p) if taibai_windows else None
    if taibai_windows:
        if shared is None:
            hit_at=e.clock()
        else:
            job=shared.member.encounter.combat_active
            hit_at=(job['azhu_completed'].installed_at if shared.member.encounter.azhu_admission
                    else job['target_committed_at'])
    result=actions.install_after_store(prepared.action,cooldowns=owner.cooldowns,
        committed_store=owner.store.state,death_owner_prepared=prepared.deaths,finish_document_targets=False)
    from native_taibai_fenglei_mixed import install_npc as install_fenglei_players
    install_fenglei_players(prepared)
    from native_career_shendao_flaw import installed as shendao_flaw_installed
    shendao_flaw_installed(prepared)
    from native_career_periodic_owner import installed as periodic_installed
    periodic_installed(prepared)
    from native_career_tangmen_owned_channel import record_phase as channel_phase
    channel_phase(prepared)
    from native_shendao_fenghuo_owner import record_phase as shendao_channel_phase
    shendao_channel_phase(prepared)
    from native_career_umbrella_source import installed as umbrella_installed
    shared_canglong=p.issued['root']==16103001 and shared is not None
    if not shared_canglong:umbrella_installed(prepared)
    from native_player_combat_heguang_pojun_control import record_phase as record_heguang_pojun_control
    record_heguang_pojun_control(prepared)
    motion_cancelled=False
    if prepared.motion is not None:
        from native_career_motion_bridge import install as install_motion
        from native_career_motion_owner import MotionOriginChanged
        try:
            install_motion(prepared.motion,committed_store=owner.store.state)
        except MotionOriginChanged as error:
            if not shared_canglong:raise
            prepared.motion.bridge.abandon(prepared.motion.raw,error)
            prepared=replace(prepared,motion=None)
            motion_cancelled=True
        if e.profile['id']==2 and p.issued['root']==15322450 and getattr(owner.c,'player_combat',None) is not None:
            from native_player_combat_shenwei_pojun import landed
            landed(prepared)
    if shared_canglong:umbrella_installed(prepared)
    from native_longshou_party_combat import control_feedback
    shared_feedback=control_feedback(prepared.action)
    packets=[*(q for q in result['packets'] if q not in shared_feedback),*sequence.committed_views(prepared.views)]
    if p.drinking_hits:
        from native_dungeon_heiwugong import Heiwugong
        mechanic=getattr(owner,'document_mechanics',None)
        if type(mechanic) is Heiwugong:
            packets.extend(mechanic.drinking_committed(p.drinking_hits))
    if p.issued['root']==16400000:
        from native_taibai_current_source import install_jianlv_phase_groups
        packets.extend(install_jianlv_phase_groups(p))
    from native_xueyi_sister_command import installed as install_xueyi_command
    packets.extend(install_xueyi_command(prepared))
    from native_career_driver_parent import record_phase as driver_phase
    packets.extend(driver_phase(prepared))
    from native_changsheng_shadow_owner import installed as cs_shadow_installed
    packets.extend(cs_shadow_installed(prepared.shadow))
    from native_changsheng_fusion_puppet import installed as fusion_puppet_installed
    fusion_puppet_installed(prepared)
    from native_career_speed_runtime import installed as install_speed
    speed_packets,unexecuted=install_speed(owner,e,prepared.speed,result['unexecuted_deferred'])
    packets.extend(speed_packets)
    if taibai_windows:
        from native_taibai_current_source import commit_hit_windows
        commit_hit_windows(p,hit_at)
    from native_career_image_runtime import installed as install_image
    packets.extend(install_image(owner,e,prepared.image)['packets'])
    if not p.facts['private']:
        from native_dungeon_packets import build_unit_dead
        import time
        packets.extend(build_unit_dead(d['target'],timestamp=int(time.time()))for d in result['death_requests'])
    from native_dungeon_juezhi import JuezhiPuppets
    if prepared.deaths and type(owner.document_mechanics)is not JuezhiPuppets:
        from native_dungeon_packets import build_unit_dead
        import time
        for death in prepared.action.death_requests:
            if death['receipt']not in prepared.deaths:continue
            packets.append(build_unit_dead(death['target'],timestamp=int(time.time())))
            if owner.boss and death['target']==owner.boss['actor']:owner.next_stage=owner.clock()+3
    owner.emit('career_description_phase_committed',root=p.issued['root'],skill=p.issued['skill'],
        flow=p.issued['flow'],ordinal=p.issued['ordinal'],actions=len(prepared.action.applied),
        unexecuted=unexecuted,motion_issued=prepared.motion is not None,
        motion_receipt=prepared.motion.proposal.receipt if prepared.motion is not None else None,
        policy='offline-description-real-issued-phase-v1')
    from native_career_state_patch import clone_plain
    return dict(state=clone_plain(e.state),world=result['after_world_state'],quotes=list(result['quotes']),
        packets=packets,changes=prepared.changes,motion_cancelled=motion_cancelled)


def bind_shared_store(prepared,final_store_draft,transition):
    from native_career_speed_owner import Speed
    if prepared is None or type(prepared.speed)is not Speed:return prepared
    from native_career_speed_owner import bind_shared_store as bind_shared_speed_store
    speed=bind_shared_speed_store(prepared.speed,final_store_draft,transition)
    return replace(prepared,speed=speed)
