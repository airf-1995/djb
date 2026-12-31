"""One issued original target set replaces the selected primary attack.

Per-target effects use one ordered career ledger and the original RNG. A
bounded pure replay reconciles description 'actual targets hit' bonuses with
the actual hit rolls. No fees, Store, live owner state or RNG advance occurs
here. A zero target set is a whiff; it cannot fall back to the selected mob.
"""
from dataclasses import dataclass,replace
import copy,time,math
from native_career_phase_sources import can_damage,caster as source_caster
from native_career_state_patch import clone_plain as _clone_plain
from native_career_mechanic_dispatch import Builder
from native_dungeon_packets import build_damage_feedback_packets,build_unit_powers,build_unit_dead
from native_dungeon_damage import DamageRejected,damage_row
from native_shenbing_hit import quote_player
from world_mob_combat import _context,_mob,_apply_quote_to_draft
from native_player_combat_skills import GUIXUAN
from native_longshou_party import SharedNpcTarget
import native_career_area_owner as area
import native_career_phase_bridge as bridge


@dataclass(frozen=True)
class Batch:
    selection:object
    phase:object
    quotes:tuple
    world:object
    visuals:tuple
    tails:tuple
    primary:object
    attempts:int
    actual_hit_count:int
    player_wave:object=None

    @property
    def feedback(self):
        return self.visuals+self.tails


def quote(owner,e,packet,visual,phase,row,context,state,changes,*,player_hits=0,original=None,ground_hints=None):
    # 追打只对原来袭者报价，根招的自身选区不会参与这次结算。
    if '_original_shangshan_pursuit_source' in row or not bridge.enabled(e,phase)or not can_damage(e,row):return None
    selection=original.selection if original is not None else area.select_targets(owner,e,packet,context)
    if selection is None:return None
    npc_position_at=selection.context.get('_npc_position_at')
    if npc_position_at is not None:
        context=dict(context,_npc_position_at=npc_position_at)
    if ground_hints is not None:
        from native_zhenwu_guixuan_gather import prefetch_ground
        prefetch_ground(owner.terrain,selection,ground_hints)
    from native_career_sequence_hits import hit_budget
    sequence_budget=hit_budget(e,phase,context)
    from native_player_combat_zhenwu_area import peer_for_wave
    player_wave=original.player_wave if original is not None else peer_for_wave(selection) if not context['private'] else None
    private=bool(context['private']);count=len(selection.targets)
    from native_career_image_remote import RemoteTarget
    images=[t for t in selection.targets if type(t)is RemoteTarget]
    zhuo_area=phase['root']==19290001 and selection.source_geometry['shape']=='shendao_zhuo_selected_player_area'
    for attempt in range(1,4):
        current=None;builder=None;rng=copy.deepcopy(owner.rng)
        world=None if private else _clone_plain(owner.state);quotes=[]
        private_caster=None;public_caster=None;public_position=None
        nearby_by_pose={} if len(selection.targets)>1 else None
        for target in selection.targets:
            if type(target)is RemoteTarget:continue
            if zhuo_area:
                from native_player_combat_shendao_zhuo import area_row
                row=area_row(e,selection.source_geometry,target.actor)
            ctx=dict(context,target=target.actor,target_powers={0:tuple(target.before['hp'])},
                distance=math.dist(tuple(context['position'])[:3],target.physical[:3]))
            current=bridge.prepare(owner,e,phase,row,ctx,state,changes,builder=builder,rng=rng,nearby_by_pose=nearby_by_pose,
                fact_overrides=dict(target_count=count+player_hits,target_player_count=player_hits,player_target_count=player_hits,
                    defer_guixuan_single=player_wave is not None and phase['root']==GUIXUAN,
                    defer_feiyan_immunity=player_wave is not None and phase['root']==16106001,
                    primary_area_geometry=selection.source_geometry,
                    target_count_origin='actual primary hits reconciled with the same original RNG'))
            builder=current.builder
            if private:
                from native_career_action_read import get as action_read
                action=action_read(e,ctx)
                # 啄君眸主击与邻敌使用不同数值，其余目标复用同一施法者目录。
                if private_caster is None or zhuo_area:private_caster=source_caster(e,owner._player(context['position'],**({'context':ctx} if action is not None else {})),row)[0]
                caster=private_caster
                node=target.before if type(target)is SharedNpcTarget else target.node
                npc=owner._npc(dict(node,physical=target.physical),**({'context':ctx} if action is not None else {}))
            else:
                sample=owner._sample()
                if sample is None:raise ValueError('Actual area primary fresh position unavailable')
                position=tuple(sample['physical_position'])+(sample['position'][3],)
                if position!=public_position or zhuo_area:
                    public_caster=source_caster(e,owner._caster(sample),row)[0]
                    public_position=position
                caster=public_caster
                node=world['mobs'][target.actor]
                npc=_mob(node,_context(world),generation=target.generation,service_actor_ids=owner.c.npcs.by_actor)
                npc=e.modify_combatant(npc)
            if selection.source_geometry.get('shape') in ('LOCAL_Guixuan_logical_energy_round','wudu_feique_selected_ground'):
                caster=replace(caster,position=tuple(selection.source_geometry['center']))
            from native_career_image_damage import quote_player as quote_image_primary
            arguments=bridge.quote_arguments(current)
            if phase['root']==18108001:
                from native_player_combat_heguang import POJUN_AREA_SHAPE,pojun_area_catalog
                if selection.source_geometry['shape']==POJUN_AREA_SHAPE:
                    arguments['catalog_data']=pojun_area_catalog(caster.skill_catalog,row['id'])
            plan=quote_image_primary(current,current.quote_owner,row['id'],caster,npc,root=phase['root'],context=current.facts,
                policy='offline-dungeon-combat-v1',rng=rng,aggregate_combo=False,**arguments)
            receipt=selection.receipt+':primary:'+str(target.actor)
            q=dict(context=dict(owner=e.actor,map_id=context['scope'][1],scene=context['scope'][2])if private else _context(world),
                receipt=receipt,cast_serial=selection.cast.get('serial'),request_flow=phase['flow'],
                target=target.actor,template_id=target.before.get('template_id'),generation=target.generation,
                expected_position=target.physical,damage_plan=plan,
                death_token=f'{context["scope"][2]}:{target.actor}:{target.generation}'if plan['killed']else None)
            quotes.append(q)
            if world is not None:
                if plan.get('actual_fusion_puppet')is True:
                    from native_changsheng_fusion_puppet import apply_source_world
                    world,_=apply_source_world(current,world,q)
                elif plan.get('actual_sister_source')is True:
                    from native_career_sister_combat import apply_source_world
                    world,_=apply_source_world(current,world,q)
                else:_apply_quote_to_draft(world,q)
            bridge.resolved_hit(current,plan,primary_area=selection,sequence_budget=sequence_budget,
                                sequence_complete=phase.get('last')is True)
        for target in images:
            from native_career_image_area import shared_quote
            image=shared_quote(selection,target,context,row,state,changes,rng,count,quotes)
            if image is not None:quotes.append(image)
        actual=sum(any(h['hit'] for h in q['damage_plan']['hits']) for q in quotes)
        if actual==count:break
        count=actual
    else:raise ValueError('Actual primary hit-count description quote did not converge before Store')
    if current is None:
        # Keep one legal resolved whiff, with no fabricated hostile or hit.
        ctx=dict(context,target=None,target_powers={},distance=0)
        current=bridge.prepare(owner,e,phase,row,ctx,state,changes,rng=rng,
            fact_overrides=dict(target_count=player_hits,target_player_count=player_hits,player_target_count=player_hits,
                primary_area_geometry=selection.source_geometry,
                defer_feiyan_immunity=player_wave is not None and phase['root']==16106001,
                target_count_origin='empty actual issued original target set'))
        bridge.resolved_hit(current,None,sequence_budget=sequence_budget,sequence_complete=phase.get('last')is True)
    # 回风默认动作的施放者定身只刷新一次，空挥、多目标、命中人数重算共用此处。
    if phase['root']==16108001 and phase['behavior'] in (161080,161081) and phase['strike_type']==0:
        current.builder.actions.append(dict(kind='taibai_huifeng_bind',source_root=phase['root'],behavior=phase['behavior']))
    if (phase['root']==16108001 and 16108200 in e.profile.get('_knack_deco_groups',())
        and actual and player_wave is None):
        from native_taibai_mechanics import huifeng_npc_group
        current.builder.add('hit',**huifeng_npc_group(current.facts,quotes,selection.receipt,current.facts['now']))
    from native_zhenwu_shouzhong_swords import SHAPE as SWORD_SHAPE
    if player_hits and selection.source_geometry['shape']==SWORD_SHAPE:
        # The area owner installs this replay only after a real player contact.
        peer=player_wave[0] if isinstance(player_wave,tuple) else player_wave
        facts=dict(current.facts,target=peer.target.actor,target_is_player=True,hit=True,
                   event_id=selection.receipt+':sword_player_contact')
        current.builder.add('hit',**facts)
    if world is not None:world['receipts']=[*world['receipts'],selection.receipt][-512:]
    damages=[damage_row(q['target'],q['damage_plan'])for q in quotes if q['damage_plan']['damage']]
    actual_caster=quotes[0]['damage_plan']['caster']if quotes else e.actor
    from native_changsheng_fusion_puppet import feedback as fusion_puppet_feedback
    visuals=fusion_puppet_feedback(e,phase,visual,damages,row['id'],quotes)
    wire_skill=row['id']
    source=phase.get('career_sequence')
    if source is not None:
        wire_skill=source.sequence.plan['stages'][source.ordinal-1].get('wire_skill',wire_skill)
    if images:
        from native_career_image_self_area import feedback as image_feedback
        visuals=(image_feedback(visual,quotes,images,actor=actual_caster,skill=wire_skill,flow=phase['flow']),)
    elif visuals is None:
        visuals=build_damage_feedback_packets(visual,damages,caster=actual_caster,skill_id=wire_skill,request_flow=phase['flow'])
    tails=[]
    if not private:
        for q in quotes:
            plan=q['damage_plan'];tails.append(build_unit_powers(q['target'],hp=plan['new_hp'],dingli=plan['new_dingli']))
            if plan['killed']:tails.append(build_unit_dead(q['target'],timestamp=int(time.time())))
    area.validate(selection)
    return Batch(selection,current,tuple(quotes),world,visuals,tuple(tails),quotes[0]['damage_plan']if private and quotes else None,
        attempt,actual,player_wave)


def validate(p):
    if type(p)is not Batch:raise ValueError('Actual primary target batch required')
    return area.validate(p.selection)
