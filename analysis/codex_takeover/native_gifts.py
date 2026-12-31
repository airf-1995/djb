"""Original fixed/self-choice boxes and approved offline draws, atomically."""
import copy,hashlib,secrets
from contextlib import nullcontext
from dataclasses import asdict,replace
from functools import cache
from family_league_rewards import VICTORY_GIFT_MODE
from gift_catalog import load_catalog,reward_grants,level_rule
from key_box_catalog import BREAKTHROUGH_BOX, LANGWEN_BOX, LANGWEN_NOTICE, draw_index
from gift_weighted_rules import TAMBOURINE_GIFT
from native_items import EquipmentItem,NormalItem,decode_use,build_result,build_used
from native_purchase_store import Offer,PurchaseError,MAX_RECEIPTS,MAX_LINES,MAX_MONEY,transaction_lock
import island_profit_state
import gift_generic_rules
import gift_generic_batch_rules
import gift_offline_drop_rules
import gift_pity_rules
import offline_gift_probability
import gift_cooldowns
import gift_local_control_rules
import gift_finite_use_rules
import gift_context_rules

WEIGHTED_MODES = ('native_weighted_normal', 'native_weighted_refreshing', gift_pity_rules.MODE, gift_generic_rules.MODE, gift_generic_batch_rules.MODE,
                  gift_offline_drop_rules.MODE, VICTORY_GIFT_MODE)

@cache
def runtime_catalog():
    return load_catalog()

class Gifts:
    def __init__(self,mall,role,nonce,emit,*,catalog=None,clock=None,randbelow=secrets.randbelow,island_profit_limit=None,
                 child_profile_hooks=None,timed_appearance=None,housing=None,lingshi_item_power=None,family_item_context=None,region_context=None,achievement_context=None,title_notice_context=None,power_inputs=None,shared_cooldown_context=None,consumable_buffs=None,charm_power_inputs=None):
        self.mall=mall;self.role=role;self.nonce=nonce;self.emit=emit;self.clock=mall.store.mono_clock if clock is None else clock
        self.catalog=runtime_catalog() if catalog is None else catalog;self.randbelow=randbelow
        self.island_profit_limit=island_profit_limit
        self.child_profile_hooks=child_profile_hooks
        self.timed_appearance=timed_appearance
        self.consumable_buffs=consumable_buffs
        self.housing=housing
        self.lingshi_item_power=lingshi_item_power
        self.family_item_context=family_item_context
        self.region_context=region_context
        self.power_inputs=power_inputs
        self.charm_power_inputs=charm_power_inputs
        self.achievement_context=achievement_context
        self.title_notice_context=title_notice_context
        self.shared_cooldowns=None
        if shared_cooldown_context is not None:
            from native_item_shared_cooldowns import ItemSharedCooldown,SOURCE
            self.shared_cooldowns=ItemSharedCooldown(shared_cooldown_context,mall.actor,self.clock)
            if self.catalog['items'].get(str(SOURCE),{}).get('item_shared_groups'):
                self.shared_cooldowns.restore(self.ready_at.get(SOURCE,0))
        self.region_skills=None
        if region_context is not None and shared_cooldown_context is not None:
            from gift_region_skills import RegionItemSkills
            self.region_skills=RegionItemSkills(region_context,shared_cooldown_context,mall,self.clock)
        offline=[int(key) for key,row in self.catalog['items'].items() if row.get('mode')=='offline_equal_choice']
        selected=sum(row.get('mode')=='native_select' for row in self.catalog['items'].values())
        guaranteed=[int(key) for key,row in self.catalog['items'].items() if row.get('mode')=='offline_guaranteed_only']
        weighted=[int(key)for key,row in self.catalog['items'].items()if row.get('mode') in WEIGHTED_MODES]
        cached=[int(key)for key,row in self.catalog['items'].items()if row.get('mode')=='native_cached_random']
        nonrepeat=[int(key)for key,row in self.catalog['items'].items()if row.get('mode')in ('native_nonrepeat_fashion','native_nonrepeat_reward')]
        self.emit('gift_rules_initialized',actor=mall.actor,fixed=len(self.catalog['items'])-len(offline)-selected-len(guaranteed)-len(weighted)-len(cached)-len(nonrepeat),
                  offline=sorted(offline),selected=selected,guaranteed_only=sorted(guaranteed),weighted=sorted(weighted),cached_random=sorted(cached),nonrepeat=sorted(nonrepeat))

    @property
    def ready_at(self):return self.mall.store.state.gift_ready_at

    def _identified_lingshi(self,item,seed):
        from native_lingshi_catalog import RandomStream
        from native_lingshi_gold import identified_draw_reward

        try:
            extension=identified_draw_reward(item.template_id,RandomStream(seed),self.lingshi_item_power)
        except ValueError as error:
            raise PurchaseError(str(error)) from error
        return replace(item,lingshi=extension)

    def repair_legacy_lingshi_rewards(self):
        store=self.mall.store
        grants={f"use.{r['id']}.1.0":r['lingshi_reward'] for r in self.catalog['items'].values()
                if 'lingshi_reward' in r}
        targets=set(grants.values())
        with transaction_lock(store):
            state=store.state
            missing=[index for index,item in enumerate(state.items)
                     if type(item) is EquipmentItem and item.flags==1 and item.lingshi is None
                     and item.template_id in targets]
            if not missing:return
            issued={line['template_id'] for receipt in state.receipts.values() for line in store._receipt_lines(receipt)
                    if grants.get(line['product_id'])==line['template_id']
                    and (line['flags'],line['pack_count'],line['quantity'])==(1,1,1)}
            repairs=[index for index in missing if state.items[index].template_id in issued]
            if not repairs:return
            store.assert_current_save()
            proposed=copy.deepcopy(state)
            for index in repairs:
                item=proposed.items[index]
                seed=hashlib.sha256(f'lingshi-box-repair:{store.actor}:{item.guid}:{item.template_id}'.encode()).digest()
                proposed.items[index]=self._identified_lingshi(item,seed)
            store._commit(proposed)
            self.mall._restore()
            self.emit('legacy_lingshi_rewards_repaired',actor=store.actor,count=len(repairs))

    @staticmethod
    def select_grants(row,request,batch=1):
        """Original UI indices are zero-based; no implicit first-option grant."""
        choices=row['choices']
        if row.get('choose_num') not in (1,2) or row['choose_num']==2 and row.get('multi_select')!=1:raise PurchaseError('unsupported_choice_count')
        if row.get('multi_select')==1:
            indices=request['slots'];amounts=request['amounts']
            if request['reward'] or not indices or len(indices)!=len(amounts) or len(indices)>20:
                raise PurchaseError('missing_or_conflicting_selection')
            if len(set(indices))!=len(indices):raise PurchaseError('duplicate_selection_index')
            if any(type(i)is not int or not 0<=i<len(choices) for i in indices):
                raise PurchaseError('selection_index_out_of_bounds')
            if any(type(n)is not int or not 0<=n<=batch for n in amounts) or sum(amounts)!=batch*row['choose_num']:
                raise PurchaseError('selection_count_must_equal_batch')
            selected=[(index,count) for index,count in zip(indices,amounts) if count]
        else:
            if request['slots'] or request['amounts']:raise PurchaseError('unexpected_selection_arrays')
            index=request['reward']
            if type(index)is not int or not 0<=index<len(choices):
                raise PurchaseError('selection_index_out_of_bounds')
            selected=[(index,batch)]
        result=[]
        for index,count in selected:
            choice=choices[index]
            if choice['index']!=index or not (choice['grants'] or choice.get('wallet_grants')):raise PurchaseError('invalid_selection_rule')
            result.append(dict(choice,quantity=count))
        return result

    def _request_token(self,inner):
        # The header sequence distinguishes separate clicks with identical bodies.
        return 'gift.'+self.nonce+'.'+hashlib.sha256(inner).hexdigest()

    def _presentation_packets(self,row):
        import struct
        from skill_protocol import response
        from native_system_chat import build_system_chat
        packets=[]
        for entry in row.get('presentation',[]):
            if entry['kind']=='read_text':packets.append(response(0xbe3,struct.pack('>I',entry['id'])))
            else:packets.append(build_system_chat(entry['text'],server_time=int(self.mall.store.wall_clock())))
        return packets

    def _receipt_reply(self,request,previous):
        store=self.mall.store
        line=store._receipt_lines(previous)[0];_,source_id,source_bound,_=line['product_id'].split('.')
        source_id=int(source_id)
        replay_rule=self.catalog['items'][str(source_id)]
        try:
            if 'social_item_skill'in replay_rule and (self.region_context is None or self.region_context.social_item_effects is None):
                raise PurchaseError('道具技能效果服务未就绪。')
            if 'consumable_buffs'in replay_rule and self.consumable_buffs is None:
                raise PurchaseError('消耗品效果服务未就绪。')
            if 'family_contribution'in replay_rule and self.family_item_context is None:
                raise PurchaseError('family_contribution_session_context_missing')
            if 'family_wine_score'in replay_rule and self.family_item_context is None:
                raise PurchaseError('family_wine_score_session_context_missing')
            if 'title_primary_skill'in replay_rule and self.child_profile_hooks is None:
                raise PurchaseError('title_attribute_profile_hooks_missing')
            if replay_rule.get('item_shared_groups') and self.shared_cooldowns is None:
                raise PurchaseError('item_shared_cooldown_session_context_missing')
            store.assert_current_save()
        except (PurchaseError,OSError) as error:
            self.emit('gift_use_rejected',actor=store.actor,template_id=source_id,reason=str(error))
            return [build_result(request['action'],-120008,source_id,request['callback'])]
        pity=replay_rule.get('mode')==gift_pity_rules.MODE
        extra=[self.mall.money()]if (pity or replay_rule.get('mode') in (gift_generic_rules.MODE,offline_gift_probability.MODE)
                                    or replay_rule.get('wallet_grants')or replay_rule.get('cached_wallets')
                                    or any(c.get('wallet_grants')for c in replay_rule.get('choices',[]))
                                    or any(c.get('wallet_grants')for d in replay_rule.get('weighted_draws',[])for c in d['choices']))else[]
        if pity:extra.append(gift_pity_rules.snapshot(store.state.gift_pity))
        if 'item_use_limit' in replay_rule:
            from native_identity_cook_boxes import shared_counter_packet
            extra.append(shared_counter_packet(store.state.identity,int(store.wall_clock())))
        if 'identity_exp_amount' in replay_rule:
            from gift_identity_exp_items import snapshot as identity_exp_snapshot
            extra.append(identity_exp_snapshot(self))
        if 'family_contribution'in replay_rule:
            from family_contribution_item import reward_snapshot
            extra.append(reward_snapshot(self.family_item_context))
        if 'family_wine_score'in replay_rule:
            from gift_family_wine_rules import snapshot as wine_score_snapshot
            extra.append(wine_score_snapshot(self.family_item_context))
        if 'charm_unlock' in replay_rule:
            from charm_reward_items import packets as charm_packets
            extra.extend([self.mall.money(), *charm_packets(store.state,replay_rule['charm_unlock'],now=store.wall_clock())])
        if 'title_primary_skill'in replay_rule:
            profile,_=self.child_profile_hooks[0](store.state)
            extra.extend(self.child_profile_hooks[1](profile))
        if 'quick_events' in replay_rule:
            from native_quick_events import projection
            from jingmai_protocol import build_xiuwei_sync
            extra.extend([self.mall.money(),build_xiuwei_sync(store.state.wallets.get('xiuwei',0)),*projection(store.state),self.region_context.calendar.force_quick.snapshot(store.state)])
        if 'story_quick' in replay_rule:
            extra.append(self.region_context.calendar.force_quick.snapshot(store.state))
        if 'effigy' in replay_rule:
            from native_island_effigy import packets as effigy_packets
            extra.extend(effigy_packets(store.state,replay_rule['effigy'],store))
        if any(g['currency']=='xiuwei'for g in replay_rule.get('wallet_grants',[])):
            from jingmai_protocol import build_xiuwei_sync
            extra.append(build_xiuwei_sync(store.state.wallets.get('xiuwei',0)))
        if 'head_print' in replay_rule:
            from native_head_print import initial as head_print_sync
            extra.extend(head_print_sync(store.state,store.wall_clock()))
        if 'achievement_item' in replay_rule:
            from achievement_item_catalog import packets as achievement_packets
            extra.extend(achievement_packets(self,replay_rule['achievement_item']))
        if 'avatar_frame' in replay_rule or 'card_background' in replay_rule or 'head_image' in replay_rule:
            from native_avatar_frame import initial as avatar_frame_sync
            extra.extend(avatar_frame_sync(store.state,store.wall_clock()))
        if 'wallpaper' in replay_rule:
            from housing_wallpaper import notification
            extra.append(notification(store.state))
        if 'child_skill' in replay_rule:
            from child_protocol import build_full
            extra.append(build_full(store.state.children))
        if 'medal' in replay_rule:
            from native_medals import query_packet
            key=replay_rule['medal']['key']
            extra.append(query_packet(key,store.state.medals[key]))
        if 'photo_weather' in replay_rule:
            from native_photo_weather import sync
            extra.append(sync(store.state))
        if any(key in replay_rule for key in ('footprint','bliss_flower','timed_appearance')):
            extra.extend(self.timed_appearance.sync())
        if 'consumable_buffs' in replay_rule:
            if self.consumable_buffs is None:raise PurchaseError('消耗品效果服务未就绪。')
            extra.extend(self.consumable_buffs.sync())
        if 'social_item_skill'in replay_rule:
            extra.extend(self.region_context.social_item_effects.sync())
        if 'villa_template' in replay_rule:
            from housing_template_books import snapshot as villa_snapshot
            extra.append(villa_snapshot(store.state))
        if 'villa_furniture' in replay_rule:
            from housing_villa_placement import warehouse_snapshot
            extra.extend((self.mall.money(),warehouse_snapshot(store.state,store=store)))
        if 'hair_palette' in replay_rule:
            from native_hair_palette import snapshot
            extra.append(snapshot(store.state))
        if 'tie_dye_pattern' in replay_rule:
            from native_fashion_tie_dye import pattern_sync
            extra.append(pattern_sync(store.state))
        if 'sumeru_gift' in replay_rule:
            from housing_sumeru_placement import warehouse_snapshot
            extra.append(warehouse_snapshot(store.state))
        if 'rare_collection_theme' in replay_rule or 'rare_background' in replay_rule or 'rare_unlock_options' in replay_rule:
            from rare_collection_protocol import state_info
            extra.append(state_info(store.state))
        if source_id == TAMBOURINE_GIFT:
            from wardrobe_achievements import refresh_packets
            extra.extend(refresh_packets(store.state,self.role['career'],gift_used=source_id,now=store.wall_clock()))
        if replay_rule.get('item_shared_groups'):
            extra.extend(self.shared_cooldowns.packets(self.ready_at.get(source_id,0)))
        if source_id==gift_cooldowns.VICTORY_BOX:
            extra.extend(gift_cooldowns.victory_packets(self.ready_at,self.clock()))
        extra.extend(self._presentation_packets(replay_rule))
        return [*self.mall.snapshot_packets(),*extra,build_used(source_id,request['batch'] or 1,int(source_bound)),
                build_result(request['action'],0,source_id,request['callback'])]

    def replay_request(self,inner):
        previous=self.mall.store.state.receipts.get(self._request_token(inner))
        if previous is not None:
            return self._receipt_reply(decode_use(inner),previous)

    def handle_request(self,mid,inner):
        if mid==gift_pity_rules.QUERY:
            return gift_pity_rules.query(inner,self.mall.actor,self.mall.store.state.gift_pity)
        if mid!=0x3e80 or len(inner)<29 or inner[28] not in (3,7,8):return None
        request=decode_use(inner);actor=self.mall.actor
        if int.from_bytes(inner[16:24],'big')!=actor:raise ValueError('foreign gift request owner')
        token=self._request_token(inner)
        store=self.mall.store;previous=store.state.receipts.get(token)
        if previous is not None:
            return self._receipt_reply(request,previous)
        source=self.mall.items.bag.items.get((request['container'],request['position']))
        if type(source) is not NormalItem:return None
        if source.template_id == 9554053:
            from native_system_chat import build_system_chat
            self.emit('item_use_rejected', actor=actor, template_id=source.template_id, reason='flying_boost_consumer_pending')
            return [build_system_chat('一飞冲天的等级直升及配套奖励规则尚未接通，道具已保留。', server_time=int(store.wall_clock())),
                    build_result(request['action'], -120008, source.template_id, request['callback'])]
        if source.template_id in (18031387, 18031388):
            from native_system_chat import build_system_chat
            return [build_system_chat('名士堂计分尚未接通，道具已保留。', server_time=int(store.wall_clock())),
                    build_result(request['action'], -120008, source.template_id, request['callback'])]
        from child_skill_books import LEGACY_BOOKS, LEGACY_NOTICE
        if source.template_id in LEGACY_BOOKS:
            from native_system_chat import build_system_chat
            return [build_system_chat(LEGACY_NOTICE,server_time=int(store.wall_clock())),
                    build_result(request['action'],-120008,source.template_id,request['callback'])]
        from native_mall_catalog import SHIP_SAIL_PAINT
        if source.template_id == SHIP_SAIL_PAINT:
            from native_ship_refit import PAINT_USE_NOTICE
            from native_system_chat import build_system_chat
            return [build_system_chat(PAINT_USE_NOTICE, server_time=int(store.wall_clock())),
                    build_result(request['action'], -120008, source.template_id, request['callback'])]
        from native_mall_catalog import RALLY_ITEMS,RALLY_UNAVAILABLE,RALLY_USE_NOTICE
        if source.template_id in RALLY_ITEMS:
            from native_system_chat import build_system_chat
            self.emit('item_use_rejected',actor=actor,template_id=source.template_id,reason=RALLY_UNAVAILABLE)
            return [build_system_chat(RALLY_USE_NOTICE,server_time=int(store.wall_clock())),
                    build_result(request['action'],-120008,source.template_id,request['callback'])]
        from medal_calendar import item_use_issue
        from yulingong_season import stone_use_issue,STONE_SEASON_NOTICE,STONE_PRACTICE_NOTICE
        use_at=store.wall_clock()
        if issue:=item_use_issue(source.template_id,use_at) or stone_use_issue(source.template_id,use_at,store.state.travel):
            from native_system_chat import build_system_chat
            self.emit('gift_use_rejected',actor=actor,template_id=source.template_id,reason=issue)
            return [build_system_chat(issue,server_time=int(store.wall_clock())),
                    build_result(request['action'],-120008,source.template_id,request['callback'])]
        row=self.catalog['items'].get(str(source.template_id))
        if row is not None and ('friendship_amount'in row or row.get('mode')=='native_mentor_gift'):
            from gift_friendship_rules import use as use_friendship_item
            return use_friendship_item(self,row,source,request,token)
        if row is not None and isinstance(row.get('child_skill'),dict):
            row=dict(row,**row['child_skill'][str(self.role['career'])])
        if row is not None and 'source_bound_variants'in row:
            row=row['source_bound_variants'][int(bool(source.flags&1) or row['binding']in(1,2))]
        if row is not None and 'level_variants'in row:
            row=level_rule(row,self.role['level'])
        if row is not None and 'career_variants'in row:
            row=next((v['rule']for v in row['career_variants']if v['career']==self.role['career']),None)
            if row is None:
                self.emit('gift_use_rejected',actor=actor,template_id=source.template_id,reason='career_not_in_original_gift')
                return [build_result(request['action'],-120008,source.template_id,request['callback'])]
        power_reason=None
        if row is not None and 'power_gate'in row:
            provider=self.charm_power_inputs if row['power_gate'].get('use_charm') else self.power_inputs
            if provider is None:power_reason='dynamic_power_context_missing'
            else:
                from gift_dynamic_power_rules import passes_gate
                power=provider()
                passed=passes_gate(row['power_gate'],power)
                if 'power_variants'in row:
                    row=dict(row['power_variants'][0 if passed else 1],power_gate=row['power_gate'])
                elif not passed:power_reason=row['power_gate']['notice']
        unsupported=self.catalog['unsupported'].get(str(source.template_id))
        if row is None and unsupported is None:return None
        reason=None;selections=[];is_select=row is not None and row.get('mode')=='native_select'
        simple=row is not None and row.get('mode')in('native_simple_rewards','native_reusable_wallet_rewards')
        pity=row is not None and row.get('mode')==gift_pity_rules.MODE
        progressive=row is not None and row.get('mode')==offline_gift_probability.MODE
        weighted=row is not None and row.get('mode') in WEIGHTED_MODES
        cached=row is not None and row.get('mode')in('native_cached_random','offline_original_reward_program')
        nonrepeat=row is not None and row.get('mode')in ('native_nonrepeat_fashion','native_nonrepeat_reward')
        state_reward=row is not None and any(key in row for key in ('head_print','avatar_frame','card_background','head_image','wallpaper','child_skill','medal','photo_weather','footprint','bliss_flower','timed_appearance','hair_palette','villa_template','villa_furniture','tie_dye_pattern','rare_collection_theme','rare_background','rare_unlock_options','sumeru_gift','charm_unlock','achievement_item','effigy','story_quick','quick_events','identity_exp_amount','consumable_buffs','offline_activity_stat','context_use','social_item_skill','permanent_primary'))
        local_control=row is not None and row.get('mode')==gift_local_control_rules.MODE
        supports_batch=is_select or simple or weighted or nonrepeat or progressive or local_control or (cached and row.get('cached_batch'))
        batch=request['batch'] or 1
        if row is None:reason=unsupported['reason']
        elif request['action']!=3:reason='batch_open_not_supported'
        elif supports_batch and not 1<=batch<=min(row['batch_max'],source.count):reason='selection_batch_out_of_bounds'
        elif not supports_batch and request['batch'] not in (0,1):reason='batch_open_not_supported'
        elif 'npc_gift_target'not in row and(request['target_type']!=0 or any(request['target'])):reason='unexpected_item_target'
        elif not is_select and (request['reward'] or request['slots'] or request['amounts']):reason='unexpected_target_or_choice'
        elif request['container']!=2:reason='not_in_bag'
        elif source.template_id in (BREAKTHROUGH_BOX,LANGWEN_BOX,gift_cooldowns.VICTORY_BOX) and source.subtype:reason='invalid_box_subtype'
        elif 'charm_genders' in row and int.from_bytes(bytes.fromhex(self.role['model'])[:4],'big') not in row['charm_genders']:reason='unsupported_gender'
        elif 'charm_careers' in row and self.role['career'] not in row['charm_careers']:reason='unsupported_career'
        elif 'program_careers' in row and self.role['career'] not in row['program_careers']:reason='unsupported_career'
        elif self.role['level']<row['min_level'] or (row['max_level'] and self.role['level']>row['max_level']):reason='level_restricted'
        elif self.clock()<self.ready_at.get(source.template_id,0):reason='item_cooldown'
        elif source.template_id==gift_cooldowns.VICTORY_BOX and self.clock()<self.ready_at.get(gift_cooldowns.VICTORY_GROUP_KEY,0):
            reason='victory_group_cooldown'
        if reason is None and source.template_id==LANGWEN_BOX:
            available=[k for k in row['keys'] if sum(i.count for i in store._exchange_candidates(
                store.state,k['template_id']))>=k['cost']]
            if len(available)!=1:
                reason='choose_langwen_key' if available else 'missing_langwen_key'
        if reason is None and row.get('item_shared_groups'):
            try:
                if self.shared_cooldowns is None:raise PurchaseError('item_shared_cooldown_session_context_missing')
                self.shared_cooldowns.check()
            except PurchaseError as error:reason=str(error)
        if reason is None and power_reason is not None:reason=power_reason
        if reason is None and 'context_checks'in row:
            try:gift_context_rules.check(self,row,store.state,request)
            except PurchaseError as error:reason=str(error)
        if reason is None and 'required_region'in row and 'item_skill'not in row:
            from gift_inventory_rules import in_required_region
            if not in_required_region(self.region_context,actor,row['required_region']):reason='outside_original_gift_region'
        if reason is None and 'npc_gift_target'in row:
            from gift_targeted_npc_rules import check_target
            try:check_target(self.region_context,request,row)
            except PurchaseError as error:reason=str(error)
        if reason is None and 'can_learn_spells' in row:
            from literal_skill_books import unlocked
            if not set(row['can_learn_spells']).difference(unlocked(store.state.skill_books)):
                reason='skill_already_learned'
        if reason is None and is_select:
            try:selections=self.select_grants(row,request,batch)
            except PurchaseError as error:reason=str(error)
        if reason is None:
            from native_item_lifetime import initial_fields,activate
            try:
                activate(source,store.wall_clock())
                grants=[g for choice in selections for g in choice['grants']]if is_select else reward_grants(row)
                # Random pools are checked before drawing; unsupported timed
                # branches must not become a free reroll of the other rewards.
                for grant in grants:initial_fields(grant['template_id'],store.wall_clock())
            except ValueError as error:reason=str(error)
        if reason:
            from career_transfer_rules import YANWU_BOX
            self.emit('gift_use_rejected',actor=actor,template_id=source.template_id,reason=reason)
            result=build_result(request['action'],-120008,source.template_id,request['callback'])
            if source.template_id==gift_cooldowns.VICTORY_BOX and reason in ('item_cooldown','victory_group_cooldown','level_restricted'):
                from native_system_chat import build_system_chat
                notice='八十级起可开启胜利宝箱。' if reason=='level_restricted' else '胜利宝箱尚在调息，共用调息为三分钟。'
                return [*gift_cooldowns.victory_packets(self.ready_at,self.clock()),
                        build_system_chat(notice+'宝箱已保留。',server_time=int(store.wall_clock())),result]
            if source.template_id==LANGWEN_BOX and reason in ('level_restricted','choose_langwen_key','missing_langwen_key'):
                from native_system_chat import build_system_chat
                notice={'level_restricted':'八十一级起可开启琅纹宝箱。','choose_langwen_key':'请先选择要使用的钥匙。'+LANGWEN_NOTICE,
                        'missing_langwen_key':LANGWEN_NOTICE}[reason]
                return [build_system_chat(notice+'宝箱已保留，未扣钥匙。',server_time=int(store.wall_clock())),result]
            if reason=='level_restricted' and source.template_id==BREAKTHROUGH_BOX:
                from native_system_chat import build_system_chat
                notice='三十一级起可开启四十级突破活动宝箱，宝箱和钥匙已保留。'
                return [build_system_chat(notice,server_time=int(store.wall_clock())),result]
            if reason=='level_restricted' and source.template_id==YANWU_BOX:
                from native_system_chat import build_system_chat
                notice='达到一百二十级才能开启衍武丹礼盒。礼盒已保留，衍武丹自获得之日起三十天内有效。'
                return [build_system_chat(notice,server_time=int(store.wall_clock())),result]
            if row is not None and(reason==row.get('npc_gift_notice')or reason==row.get('power_gate',{}).get('notice')or any(c['notice']==reason for c in row.get('context_checks',[]))):
                from native_system_chat import build_system_chat
                return [build_system_chat(reason,server_time=int(store.wall_clock())),result]
            if reason=='outside_original_gift_region':
                from native_system_chat import build_system_chat
                return [build_system_chat(row['required_region']['notice'],server_time=int(store.wall_clock())),result]
            if row is None:
                from gift_decoded_cached_rules import (
                    PENDING_SPECIAL_OFFER_BOXES,PENDING_WELCOME_GIFT,SPECIAL_OFFER_USE_NOTICE,
                    ZANHUA_GIFT,ZANHUA_GIFT_USE_NOTICE,
                )
                notice=None
                if source.template_id in PENDING_SPECIAL_OFFER_BOXES or source.template_id == PENDING_WELCOME_GIFT:
                    notice=SPECIAL_OFFER_USE_NOTICE
                elif source.template_id == ZANHUA_GIFT:
                    notice=ZANHUA_GIFT_USE_NOTICE
                if notice:
                    from native_system_chat import build_system_chat
                    return [build_system_chat(notice,server_time=int(store.wall_clock())),result]
            return [result]
        before=store.state
        if 'once_notice' in row:
            prefix=f'use.{source.template_id}.'
            if any(store._receipt_lines(receipt)[0]['product_id'].startswith(prefix)
                   for key,receipt in before.receipts.items() if key.startswith('gift.')):
                from native_system_chat import build_system_chat
                return [build_system_chat(row['once_notice'],server_time=int(store.wall_clock())),
                        build_result(request['action'],-120008,source.template_id,request['callback'])]
        proposed=copy.deepcopy(before)
        if len(proposed.receipts)>=MAX_RECEIPTS:return [build_result(request['action'],-120008,source.template_id,request['callback'])]
        original=next((i for i in proposed.items if i.guid==source.guid),None)
        if original!=source:raise ValueError('gift source differs from authoritative inventory')
        consumed=batch if row.get('consume_source',True) and 'finite_uses'not in row else 0
        if consumed:
            proposed.items.remove(source)
            if source.count>consumed:proposed.items.append(replace(source,count=source.count-consumed))
        entries=[];draw_results=[];drawn_wallets=[];source_bound=int(bool(source.flags&1) or row['binding'] in (1,2))
        child_profile=None
        story_quick_plan=None
        quick_event_packets=[]
        rare_box_packets=None
        region_skill_reply=None
        consumable_plan=None
        social_plan=None
        replay_previous=None
        achievement_updates=[]
        try:
            if source.template_id==BREAKTHROUGH_BOX:
                key, = row['keys']
                store._consume_exchange_items(proposed,key['template_id'],key['cost'])
            if 'offline_practice_policy' in row:
                from gift_offline_practice_rules import resolve_rule as resolve_practice_gift
                row=resolve_practice_gift(row,proposed.identity)
            if 'identity_exp_amount' in row:
                from gift_identity_exp_items import credit as credit_identity_exp
                credit_identity_exp(self,proposed,row['identity_exp_amount'])
            if 'family_contribution'in row and self.family_item_context is None:
                raise PurchaseError('family_contribution_session_context_missing')
            if 'family_wine_score'in row and self.family_item_context is None:
                raise PurchaseError('family_wine_score_session_context_missing')
            if row.get('family_xiuwei'):
                from gift_guarded_reward_rules import check_family_xiuwei
                check_family_xiuwei(self.family_item_context)
            if 'charm_unlock' in row and 'title' not in row['charm_unlock']:
                from charm_reward_items import unlock as unlock_charm_reward
                drawn_wallets.extend(unlock_charm_reward(proposed,row['charm_unlock'],store.wall_clock()))
            if 'effigy' in row:
                from native_island_effigy import unlock as unlock_effigy
                unlock_effigy(proposed,row['effigy'])
            if 'story_quick' in row:
                from native_story_quick import prepare_item
                story_quick_plan=prepare_item(self,proposed,row)
            if 'quick_events' in row:
                from native_quick_events import prepare_item as prepare_quick_events
                row,quick_event_packets=prepare_quick_events(self,proposed,row,token)
            if 'achievement_item' in row:
                from achievement_item_catalog import complete
                achievement_token=self.nonce+'.'+hashlib.sha256(inner).hexdigest()
                complete(store,proposed,self.role,row['achievement_item'],achievement_token)
            if 'avatar_frame' in row:
                from native_avatar_frame import unlock
                unlock(proposed,row['avatar_frame'],row['avatar_frame_seconds'],store.wall_clock(),
                       row['avatar_frame_duplicate'],category='frame')
            if 'head_image' in row:
                from native_avatar_frame import unlock_head_image
                unlock_head_image(proposed,row['head_image'],row['head_image_seconds'],store.wall_clock(),row['head_image_duplicate'])
            if 'wallpaper' in row:
                from housing_wallpaper import unlock as unlock_wallpaper
                unlock_wallpaper(proposed,row['wallpaper'])
            if 'child_skill' in row:
                from child_skill_books import learn
                learn(proposed.children,row)
                from achievement_events import record_child_skill
                record_child_skill(proposed,row['child_skill'])
            if 'medal' in row:
                from native_medals import unlock as unlock_medal
                unlock_medal(proposed,row['medal'])
            if 'photo_weather' in row:
                from native_photo_weather import unlock as unlock_photo_weather
                unlock_photo_weather(proposed,row['photo_weather'])
            if 'hair_palette' in row:
                from native_hair_palette import unlock as unlock_palette
                palette_rid=unlock_palette(store,proposed,row['hair_palette'])
            if 'tie_dye_pattern' in row:
                from native_fashion_tie_dye import unlock
                unlock(proposed,row['tie_dye_pattern'],row['pattern_duplicate_notice'])
            if 'unique_fashion' in row:
                grant, = row['grants']
                expiry = proposed.fashion_owned.get(row['unique_fashion'])
                if (expiry==0 or expiry is not None and expiry>store.wall_clock()
                        or any(i.template_id==grant['template_id'] for i in proposed.items)):
                    raise PurchaseError(row['fashion_duplicate_notice'])
            if 'rare_unlock_options' in row:
                from rare_collection_state import resolve_unlock
                row=resolve_unlock(row,proposed,self.catalog['items'])
            if 'rare_collection_theme' in row:
                from rare_collection_state import unlock_theme
                unlock_theme(proposed,row['rare_collection_theme'],row['theme_duplicate_notice'])
            if 'rare_background' in row:
                if row['rare_background'] in proposed.rare_backgrounds:
                    raise PurchaseError(row['background_duplicate_notice'])
                proposed.rare_backgrounds = sorted([*proposed.rare_backgrounds,row['rare_background']])
            if 'sumeru_gift' in row:
                from housing_sumeru_gifts import unlock as unlock_room
                unlock_room(proposed,row['sumeru_gift'])
            if 'villa_template' in row:
                from housing_template_books import unlock_template
                unlock_template(proposed,row['villa_template'])
            if 'villa_furniture' in row:
                from housing_template_books import unpack_furniture
                if self.housing is None:raise PurchaseError('别业仓库尚未就绪，图纸未消耗。')
                modified,refunds=unpack_furniture(self.housing,proposed,row['villa_furniture'])
                drawn_wallets.extend(refunds)
            if 'required_free_slots'in row:
                occupied={i.position for i in store.state.items if i.container==2 and i.position<store.state.bag_slots}
                if store.state.bag_slots-len(occupied)<row['required_free_slots']:
                    raise PurchaseError('gift_requires_free_bag_slots_before_consumption')
            if row.get('mode')=='offline_original_reward_program':
                for check in row['wallet_capacity_checks']:
                    if not check['required']:continue
                    if not check['min_level']<=self.role['level']<=check['max_level']:raise PurchaseError('unrecovered_money_limit_level')
                    if proposed.wallets.get(check['currency'],0)+check['required']*batch>check['maximum']:
                        raise PurchaseError(check['notice'])
            if is_select:
                planned=[(grant,choice['quantity']) for choice in selections for grant in choice['grants']]
                drawn_wallets=[dict(currency=grant['currency'],count=grant['count']*choice['quantity'])
                               for choice in selections for grant in choice.get('wallet_grants',[])]
            elif row.get('mode')=='offline_equipment_affix':
                from gift_equipment_affix_rules import draw as draw_equipment_affixes
                planned,draw_results,drawn_wallets=draw_equipment_affixes(row,self.randbelow)
            elif source.template_id==LANGWEN_BOX:
                key, = available
                store._consume_exchange_items(proposed,key['template_id'],key['cost'])
                planned=[(key['choices'][draw_index(key,self.randbelow)],1)]
            elif row.get('mode')=='offline_rare_merchant_box':
                from rare_merchant_rules import draw as draw_rare_merchant_box
                planned,draw_results=draw_rare_merchant_box(store,proposed,row,self.randbelow)
            elif local_control:
                planned,draw_results,drawn_wallets=gift_local_control_rules.draw(row,batch,proposed.gift_local_controls,self.randbelow)
            elif progressive:
                planned,draw_results,drawn_wallets=offline_gift_probability.draw(row,batch,proposed.gift_pity,self.randbelow)
            elif row.get('mode')=='offline_equal_choice':
                choices=row['random_choices'];planned=[(g,1) for g in choices[self.randbelow(len(choices))]]
            elif row.get('mode')=='native_career':
                career=self.role['career']
                if career not in row['career_grants']:raise PurchaseError('unsupported_career')
                planned=[(g,1) for g in row['career_grants'][career]]
            elif row.get('mode')=='native_gender':
                gender=int.from_bytes(bytes.fromhex(self.role['model'])[:4],'big')
                if gender not in row['gender_grants']:raise PurchaseError('unsupported_gender')
                planned=[(g,1)for g in row['gender_grants'][gender]]
            elif nonrepeat:
                from gift_nonrepeat_rules import draw_nonrepeat
                planned,draw_results=draw_nonrepeat(row,store,self.randbelow,batch)
            elif pity:
                planned,draw_results,drawn_wallets=gift_pity_rules.draw(row,batch,proposed.gift_pity,self.randbelow)
            elif row.get('mode')==gift_generic_rules.MODE:
                planned,draw_results,drawn_wallets=gift_generic_rules.draw(row,store,self.randbelow)
            elif row.get('mode')==gift_generic_batch_rules.MODE:
                planned,draw_results,drawn_wallets=gift_generic_batch_rules.draw(row,batch,proposed,self.randbelow)
            elif row.get('mode')==gift_offline_drop_rules.MODE:
                planned,draw_results,drawn_wallets=gift_offline_drop_rules.draw(row,batch,proposed,self.randbelow)
            elif weighted:
                from gift_weighted_rules import draw_weighted
                planned,draw_results,drawn_wallets=draw_weighted(row,batch,proposed.treasure_gift_draws,self.randbelow,include_wallets=True)
                if 'league_victory_chapters' in row:
                    (grant, _), = planned
                    weapon, chapter, soul = row['league_victory_chapters'][draw_results[0]['reward_id']]
                    owned = proposed.shenbing['rows'].get(weapon)
                    part = owned['zhiliao'].get(chapter) if owned else None
                    if part is not None and part['level'] == 16:
                        planned = []
                        drawn_wallets.append(dict(currency='shenbing_soul', count=soul))
            elif cached:
                from gift_cached_random_rules import draw_cached
                if row['mode']=='offline_original_reward_program':
                    from gift_reward_program_rules import draw as draw_reward_program
                    planned,draw_results,drawn_wallets=draw_reward_program(row,self.role,proposed.gift_local_controls,self.randbelow,equipped=proposed.equipped)
                elif row.get('cached_batch'):
                    from gift_cached_batch_rules import draw as draw_cached_batch
                    planned,draw_results,drawn_wallets=draw_cached_batch(row,batch,self.randbelow)
                else:
                    planned,draw_results,drawn_wallets=draw_cached(row,self.randbelow,include_wallets=True)
            else:planned=[(g,batch if simple else 1) for g in row['grants']]
            if len(planned)>MAX_LINES or not (planned or drawn_wallets or row.get('wallet_grants') or weighted or cached or state_reward or progressive or row.get('empty_level_branch') or row.get('mode')=='native_gender'):
                raise PurchaseError('gift_reward_line_bound_exceeded')
            wallet_rewards=[dict(currency=g['currency'],count=g['count']*(batch if not weighted or g['batch_scaled']else 1))for g in row.get('wallet_grants',[])]
            wallet_rewards.extend(drawn_wallets)
            xiuwei_rewards=[reward for reward in wallet_rewards if reward['currency']=='xiuwei']
            if xiuwei_rewards:
                from pet_passive import max_effect
                rate=max_effect(proposed,'PST_XIUWEI_ADD_RATE')
                for reward in xiuwei_rewards:
                    reward['count']+=reward['count']*rate//100
            capacity_checks=row.get('wallet_capacity_checks',[])
            for check in capacity_checks:
                actual=sum(g['count']for g in wallet_rewards if g['currency']==check['currency'])
                required=max(check['required']*batch,actual)
                if not required:continue
                if not check['min_level']<=self.role['level']<=check['max_level']:raise PurchaseError('unrecovered_money_limit_level')
                if proposed.wallets.get(check['currency'],0)+required>check['maximum']:
                    if 'island_profit' in row:raise PurchaseError(island_profit_state.BALANCE_LIMIT_NOTICE)
                    raise PurchaseError(check.get('notice','reward_currency_capacity_exceeded'))
            silver=sum(g['count'] for g in wallet_rewards if g['currency']=='silver')
            if silver:
                from gift_simple_rules import unbound_silver_limits
                level=self.role['level']
                if not 1<=level<=200:raise PurchaseError('unrecovered_money_limit_level')
                if proposed.wallets.get('silver',0)+silver>unbound_silver_limits()[level-1]:
                    raise PurchaseError('reward_currency_capacity_exceeded')
            if 'island_profit' in row:
                if self.island_profit_limit is None:raise PurchaseError('缺少角色宋钱利润上限')
                proposed.island_profit=island_profit_state.credit(proposed.island_profit,store.wall_clock(),
                    row['island_profit']*batch,self.island_profit_limit(),
                    notice=row.get('island_profit_notice',island_profit_state.WEEKLY_LIMIT_NOTICE))
            for grant in wallet_rewards:
                currency=grant['currency'];balance=proposed.wallets.get(currency,0)+grant['count']
                if balance>MAX_MONEY:raise PurchaseError('reward_balance_overflow')
                proposed.wallets[currency]=balance
            for currency,statistic in (('bound_silver',4294),('native_money_11',4290)):
                amount=sum(grant['count']for grant in wallet_rewards if grant['currency']==currency)
                if amount:
                    from weekly_calendar_events import prepare,record
                    from weekly_calendar_state import MAX_COUNTER
                    now=store.wall_clock()
                    if prepare(proposed,self.role['level'],now):
                        remaining=MAX_COUNTER-proposed.weekly_calendar['statistics'].get(str(statistic),0)
                        record(proposed,statistic,min(amount,remaining),self.role['level'],now)
            currency_firework_packets=[]
            if 'currency_firework'in row:
                from native_currency_fireworks import prepare as prepare_currency_firework
                currency_firework_packets=prepare_currency_firework(actor,row)
            # Commit before live-bag replacement or success packets. Failed IO,
            # capacity or validation retains the source untouched.
            from native_title_notice import publication as title_publication
            with gift_context_rules.team_guard(self,row),gift_finite_use_rules.team_guard(self,row),title_publication(self,row,proposed)as title_notice,(self.family_item_context.social.lock if any(k in row for k in ('family_contribution','family_wine_score')) else nullcontext()),transaction_lock(store):
                store.assert_current_save()
                if store.state is not before:
                    if token in store.state.receipts:
                        replay_previous=store.state.receipts[token]
                    else:
                        raise PurchaseError('礼包使用期间角色存档已更新。')
                if replay_previous is None:
                    use_at=store.wall_clock()
                    if 'medal' in row and (issue:=item_use_issue(source.template_id,use_at)):
                        raise PurchaseError(issue)
                    if issue:=stone_use_issue(source.template_id,use_at,store.state.travel):
                        raise PurchaseError(issue)
                    try:activate(source,use_at)
                    except ValueError as error:raise PurchaseError(str(error))from error
                    if 'context_checks'in row or row.get('context_use'):
                        gift_context_rules.check(self,row,store.state,request)
                    if 'finite_uses'in row:
                        consumed=gift_finite_use_rules.prepare(self,proposed,source,row)
                    if 'title' in row.get('charm_unlock',{}):
                        from charm_reward_items import unlock as unlock_charm_reward
                        unlock_charm_reward(proposed,row['charm_unlock'],store.wall_clock())
                    if 'head_print' in row:
                        from native_head_print import unlock
                        unlock(proposed,row['head_print'],store.wall_clock(),seconds=row.get('head_print_seconds'))
                    if 'card_background' in row:
                        from native_avatar_frame import unlock_background
                        unlock_background(proposed,store.wall_clock(),row['card_background'],
                                           row['card_background_seconds'],row['card_background_duplicate'])
                    if any(key in row for key in ('footprint','bliss_flower','timed_appearance')):
                        if self.timed_appearance is None:raise PurchaseError('装扮状态服务未就绪，道具未消耗。')
                        self.timed_appearance.apply(proposed,row)
                    if 'consumable_buffs' in row:
                        if self.consumable_buffs is None:raise PurchaseError('消耗品效果服务未就绪，道具未消耗。')
                        self.consumable_buffs.apply(proposed,row)
                        consumable_plan=True
                    if 'permanent_primary' in row:
                        from gift_attr_food_mobao_rules import apply_perm
                        apply_perm(proposed,row,batch)
                        if self.consumable_buffs is not None:consumable_plan=True
                    if 'social_item_skill'in row:
                        if self.region_context is None or self.region_context.social_item_effects is None:
                            raise PurchaseError('道具技能效果服务未就绪，道具未消耗。')
                        social=self.region_context.social_item_effects
                        social_visual=social.apply(proposed,row,token)
                        social_plan=social.prepare(proposed)
                    if 'family_gold_weekly' in row:
                        from family_gift_depot import open_gold
                        open_gold(proposed,store.wall_clock(),row['family_gold_weekly'])
                    for index,(grant,quantity) in enumerate(planned):
                        bound=grant['bound']
                        if is_select and type(bound)is not bool:raise PurchaseError('Unknown explicit selection binding')
                        if bound is None:bound=bool(source.flags&1) or row['binding'] in (1,2)
                        if grant['binding'] is None and not bound:raise PurchaseError('Unknown reward binding')
                        bound=bool(bound) or grant['binding']==2
                        offer=Offer(f'use.{source.template_id}.{source_bound}.{index}',grant['template_id'],grant['count'],'points',0,int(bound))
                        if 'story_quick' in row:
                            from native_story_quick import deliver_reward
                            deliver_reward(store,proposed,offer,quantity,source=f'item.{source.template_id}',now=int(store.wall_clock()))
                        elif 'quick_events' in row:
                            from native_quick_events import deliver_reward as deliver_quick_event_reward
                            deliver_quick_event_reward(store,proposed,offer,quantity,source.template_id,int(store.wall_clock()))
                        elif row.get('mode')=='native_cloud_city_bag':
                            from native_cloud_city_bag import deliver_reward as deliver_cloud_city_reward
                            deliver_cloud_city_reward(store,proposed,offer,quantity)
                        elif row.get('reward_container')==53 or grant.get('container')==53:
                            from native_rare_bag import deliver_reward as deliver_rare_reward
                            deliver_rare_reward(store,proposed,offer,quantity)
                        elif 'equipment_affixes' in grant:
                            store._offer(offer)
                            store._deliver(proposed,offer,quantity,equipment_affixes=grant['equipment_affixes'],
                                equipment_affix_additions=grant['equipment_affix_additions'],affix_reset_id=grant['affix_reset_id'])
                        else:
                            store._offer(offer);store._deliver(proposed,offer,quantity,fragment_reward=grant.get('fragment_reward'))
                        if row.get('lingshi_reward')==offer.template_id:
                            proposed.items[-1]=self._identified_lingshi(proposed.items[-1],secrets.token_bytes(32))
                        entries.append(dict(asdict(offer),quantity=quantity))
                    if 'offline_activity_stat' in row:
                        from gift_offline_activity_rules import record as record_activity_gift
                        record_activity_gift(proposed,row,request,self.region_context)
                    # Currency-only uses still need a durable source identity for retry.
                    marker=dict(asdict(Offer(f'use.{source.template_id}.{source_bound}.0',source.template_id,1,'points',0,source_bound)),quantity=batch)
                    proposed.receipts[token]={'lines':entries or [marker]}
                    now=self.clock()
                    proposed.gift_ready_at={tid:deadline for tid,deadline in proposed.gift_ready_at.items()if deadline>now}
                    if row['cooldown_ms']:
                        proposed.gift_ready_at.update(dict.fromkeys(gift_cooldowns.SHARED_SOURCES.get(source.template_id,(source.template_id,)),now+row['cooldown_ms']/1000))
                    if source.template_id==gift_cooldowns.VICTORY_BOX:
                        proposed.gift_ready_at[gift_cooldowns.VICTORY_GROUP_KEY]=now+gift_cooldowns.VICTORY_GROUP_SECONDS
                    if 'item_use_limit' in row:
                        import identity_vitality_items as counts
                        now_ms=int(store.wall_clock()*1000)
                        state=counts.validate_state(proposed.identity['activities'].get('vitality_items',{}))
                        if now_ms<state['last_ms']:
                            raise PurchaseError('gift_item_use_limit_clock_reversed')
                        limit=row['item_use_limit'];lid=str(limit['id'])
                        periods=counts.period_keys(now_ms//1000,limit)
                        entry=state['counts'].get(lid,dict(day_key='',week_key='',day_count=0,week_count=0))
                        for label in ('day','week'):
                            if entry[label+'_key']!=periods[label]:
                                entry[label+'_key']=periods[label];entry[label+'_count']=0
                            cap=limit[label+'_limit']
                            if cap>=0 and entry[label+'_count']+batch>cap:
                                raise PurchaseError('gift_item_use_'+label+'_limit')
                            entry[label+'_count']+=batch
                        state['counts'][lid]=entry;state['last_ms']=now_ms
                        proposed.identity['activities']['vitality_items']=counts.validate_state(state)
                    if 'family_contribution'in row:
                        from family_contribution_item import credit_reward
                        credit_reward(self.family_item_context,proposed,row['family_contribution'])
                    if 'family_wine_score'in row:
                        from gift_family_wine_rules import record as record_wine_score
                        record_wine_score(self.family_item_context,proposed,row)
                    if 'title_primary_skill'in row and self.child_profile_hooks is None:
                        raise PurchaseError('title_attribute_profile_hooks_missing')
                    if ('child_skill'in row or 'title_primary_skill'in row) and self.child_profile_hooks is not None:
                        child_profile,proposed.powers=self.child_profile_hooks[0](proposed)
                    if 'title_primary_skill'in row:
                        from progression_state import clamped_powers
                        proposed.powers=clamped_powers(self.mall.items.bag.effect_handler.powers,child_profile)
                    if 'item_skill'in row:
                        if self.region_skills is None:raise PurchaseError('region_item_skill_session_context_missing')
                        region_skill_reply=self.region_skills.prepare(proposed,row,request,batch,source_bound)
                    if 'achievement_item' in row:
                        from achievement_item_catalog import commit as commit_achievement
                        achievement_updates=commit_achievement(self,proposed,achievement_token)
                    else:
                        if 'quick_events' in row:
                            quick_event_packets.append(self.region_context.calendar.force_quick.snapshot(proposed))
                        if row.get('mode')=='offline_rare_merchant_box':
                            rare_box_packets=[*self.mall.snapshot_packets(proposed),build_used(source.template_id,batch,source_bound),
                                              build_result(request['action'],0,source.template_id,request['callback'])]
                        if consumable_plan is not None:
                            consumable_plan=self.consumable_buffs.prepare(proposed)
                        store._commit(proposed)
        except OSError as error:
            self.emit('gift_use_rejected',actor=actor,template_id=source.template_id,reason=str(error))
            return [build_result(request['action'],-120008,source.template_id,request['callback'])]
        except PurchaseError as error:
            self.emit('gift_use_rejected',actor=actor,template_id=source.template_id,reason=str(error))
            if source.template_id==BREAKTHROUGH_BOX and str(error)=='Insufficient exchange items':
                from native_system_chat import build_system_chat
                notice='开启四十级突破活动宝箱需要一把「江湖万象」活动钥匙，宝箱已保留。'
                return [build_system_chat(notice,server_time=int(store.wall_clock())),
                        build_result(request['action'],-120008,source.template_id,request['callback'])]
            if str(error)=='nonrepeat_fashions_exhausted':
                from native_system_chat import build_system_chat
                return [build_system_chat('你已获得本礼包的全部奖励，礼包未消耗。',server_time=int(store.wall_clock())),
                    build_result(request['action'],-120008,source.template_id,request['callback'])]
            if 'item_skill'in row or 'consumable_buffs'in row or 'permanent_primary' in row or any(key in row for key in ('avatar_frame','card_background','head_image','wallpaper','child_skill','medal','photo_weather','footprint','bliss_flower','timed_appearance','hair_palette','villa_template','villa_furniture','tie_dye_pattern','effigy')):
                from native_system_chat import build_system_chat
                return [build_system_chat(str(error),server_time=int(store.wall_clock())),
                        build_result(request['action'],-120008,source.template_id,request['callback'])]
            if (str(error)in tuple(row.get(key) for key in ('finite_cost_notice','finite_bag_notice','finite_team_notice'))
                or (row.get('family_xiuwei') and str(error) in ('不能在决斗中使用','不能在论剑和极限挑战中使用','不能在论剑或切磋时使用'))
                or ('identity_exp_amount' in row and str(error)=='历练已满，无法使用')
                or str(error) in (island_profit_state.BALANCE_LIMIT_NOTICE,island_profit_state.WEEKLY_LIMIT_NOTICE)
                or str(error)==row.get('island_profit_notice')
                or str(error)==row.get('theme_duplicate_notice')
                or str(error)==row.get('unlock_exhausted_notice')
                or str(error)==row.get('fashion_duplicate_notice')
                or str(error)==row.get('background_duplicate_notice')
                or str(error)==row.get('room_duplicate_notice')
                or str(error)==row.get('charm_unlock',{}).get('inactive_title_notice')
                or str(error)==row.get('bag_capacity_notice')
                or str(error) in (STONE_SEASON_NOTICE,STONE_PRACTICE_NOTICE)
                or 'quick_events' in row
                or any(c['notice']==str(error)for c in row.get('context_checks',[]))
                or any(check.get('notice')==str(error) for check in row.get('wallet_capacity_checks',[]))):
                from native_system_chat import build_system_chat
                return [build_system_chat(str(error),server_time=int(store.wall_clock())),
                    build_result(request['action'],-120008,source.template_id,request['callback'])]
            return [build_result(request['action'],-120008,source.template_id,request['callback'])]
        if replay_previous is not None:
            return self._receipt_reply(request,replay_previous)
        shared_packets=[]
        if source.template_id==gift_cooldowns.VICTORY_BOX:
            shared_packets=gift_cooldowns.victory_packets(self.ready_at,self.clock())
        if row.get('item_shared_groups'):
            deadline=self.ready_at[source.template_id]
            self.shared_cooldowns.restore(deadline)
            shared_packets=self.shared_cooldowns.packets(deadline)
        if region_skill_reply is not None:self.region_skills.restore()
        self.mall._restore()
        self.emit('gift_opened',actor=actor,template_id=source.template_id,source_guid=str(source.guid),
            consumed=consumed,remaining=source.count-consumed,remaining_uses=source.use_count-1 if 'finite_uses'in row else None,policy=row.get('mode','native_fixed'),
            selected_index=selections[0]['index'] if len(selections)==1 else None,
            selected_reward_id=selections[0]['reward_id'] if len(selections)==1 else None,
            wallet_rewards=wallet_rewards,weighted_draws=draw_results,
            binding_token_repair=row.get('binding_token_repair'),
            selections=[dict(index=c['index'],reward_id=c['reward_id'],quantity=c['quantity']) for c in selections],
            rewards=[{'template_id':e['template_id'],'count':e['pack_count']*e['quantity'],
                      'pack_count':e['pack_count'],'quantity':e['quantity'],'bound':e['flags']} for e in entries])
        if region_skill_reply is not None:return region_skill_reply
        extra=[*shared_packets,*([self.mall.money()]if wallet_rewards else[])]
        extra.extend(achievement_updates)
        if 'grant_notice' in row:
            from native_system_chat import build_system_chat
            extra.append(build_system_chat(row['grant_notice'],server_time=int(store.wall_clock())))
        if 'effigy' in row:
            from native_island_effigy import packets as effigy_packets
            extra.extend(effigy_packets(store.state,row['effigy'],store))
        if 'achievement_item' in row:
            from achievement_item_catalog import packets as achievement_packets
            extra.extend(achievement_packets(self,row['achievement_item'],before))
        if 'item_use_limit' in row:
            from native_identity_cook_boxes import shared_counter_packet
            extra.append(shared_counter_packet(store.state.identity,int(store.wall_clock())))
        if 'identity_exp_amount' in row:
            from gift_identity_exp_items import snapshot as identity_exp_snapshot
            extra.append(identity_exp_snapshot(self))
        if 'family_contribution'in row:
            from family_contribution_item import reward_snapshot
            extra.append(reward_snapshot(self.family_item_context))
        if 'family_wine_score'in row:
            from gift_family_wine_rules import snapshot as wine_score_snapshot
            extra.append(wine_score_snapshot(self.family_item_context))
        if 'charm_unlock' in row:
            from charm_reward_items import packets as charm_packets
            title=row['charm_unlock'].get('title')
            acquired=(before.achievements.get('titles',{}).get(str(title))!=store.state.achievements['titles'][str(title)]
                      if title is not None else not wallet_rewards)
            extra.extend(charm_packets(store.state,row['charm_unlock'],acquired=acquired,now=store.wall_clock()))
        if title_notice is not None:extra.append(title_notice)
        if pity:extra.append(gift_pity_rules.snapshot(store.state.gift_pity))
        if 'head_print' in row:
            from native_head_print import initial as head_print_sync
            from native_system_chat import build_system_chat
            now=store.wall_clock()
            extra.extend(head_print_sync(store.state,now))
            if row['head_print_notice']:
                extra.append(build_system_chat(row['head_print_notice'],server_time=int(now)))
        if 'avatar_frame' in row or 'card_background' in row or 'head_image' in row:
            from native_avatar_frame import initial as avatar_frame_sync
            from native_system_chat import build_system_chat
            now=store.wall_clock()
            extra.extend(avatar_frame_sync(store.state,now))
            notice = (row.get('head_image_notice') if 'head_image' in row
                      else row.get('card_background_notice') if 'card_background' in row
                      else row.get('avatar_frame_notice'))
            if notice:
                extra.append(build_system_chat(notice,server_time=int(now)))
        if consumable_plan is not None:
            extra.extend(self.consumable_buffs.install(consumable_plan))
        if social_plan is not None:
            extra.extend((social_visual,*social.install(social_plan)))
        if 'photo_weather' in row:
            from native_photo_weather import NOTICE, sync
            from native_system_chat import build_system_chat
            extra.extend((sync(store.state), build_system_chat(NOTICE, server_time=int(store.wall_clock()))))
        if any(key in row for key in ('footprint','bliss_flower','timed_appearance')):
            extra.extend(self.timed_appearance.sync())
        if 'hair_palette' in row:
            from native_hair_palette import added
            extra.append(added(palette_rid,row['hair_palette']))
        if 'tie_dye_pattern' in row:
            from native_fashion_tie_dye import pattern_sync
            from native_system_chat import build_system_chat
            extra.extend((pattern_sync(store.state),build_system_chat(row['pattern_notice'],server_time=int(store.wall_clock()))))
        if 'rare_collection_theme' in row:
            from rare_collection_protocol import theme_unlocked
            extra.append(theme_unlocked(row['rare_collection_theme']))
        if 'rare_background' in row:
            from rare_collection_protocol import background_unlocked
            extra.append(background_unlocked(row['rare_background']))
        if 'sumeru_gift' in row:
            from housing_sumeru_placement import warehouse_snapshot
            extra.append(warehouse_snapshot(store.state))
        if 'villa_template' in row:
            from housing_template_books import snapshot as villa_snapshot
            from native_system_chat import build_system_chat
            extra.extend((villa_snapshot(store.state),build_system_chat(row['villa_notice'],server_time=int(store.wall_clock()))))
        if 'villa_furniture' in row:
            from housing_villa_placement import warehouse_snapshot
            extra.append(warehouse_snapshot(store.state,updated=modified,store=store))
        if 'wallpaper' in row:
            from housing_wallpaper import notification
            extra.append(notification(store.state))
        if 'child_skill' in row:
            from child_protocol import build_skill_collection,build_skill_learn
            extra.extend((build_skill_learn(row['child_skill']),
                          build_skill_collection(store.state.children['skills']['collect_value'])))
        if child_profile is not None:
            extra.extend(self.child_profile_hooks[1](child_profile))
        if 'medal' in row:
            from native_medals import query_packet
            key=row['medal']['key']
            extra.append(query_packet(key,store.state.medals[key]))
        if any(g['currency']=='xiuwei'for g in row.get('wallet_grants',[])):
            from jingmai_protocol import build_xiuwei_sync
            extra.append(build_xiuwei_sync(store.state.wallets.get('xiuwei',0)))
        if source.template_id == TAMBOURINE_GIFT:
            from wardrobe_achievements import refresh_packets
            extra.extend(refresh_packets(store.state,self.role['career'],gift_used=source.template_id,now=store.wall_clock()))
        extra.extend(self._presentation_packets(row))
        extra.extend(currency_firework_packets)
        if 'story_quick' in row:
            from native_story_quick import item_packets
            extra.extend(item_packets(self,row,story_quick_plan))
        extra.extend(quick_event_packets)
        if rare_box_packets is not None:return rare_box_packets
        return [*self.mall.snapshot_packets(),*extra,build_used(source.template_id,batch,source_bound),
                build_result(request['action'],0,source.template_id,request['callback'])]
