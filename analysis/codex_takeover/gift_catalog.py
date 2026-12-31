"""Compile fixed AddGoods sequences without running Lua or display text."""
import hashlib,json,os,pickle,re,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent
_GIFT_CACHE_PATH = ROOT / 'static/gifts/.compiled_gift_catalog_cache.pkl'
_GIFT_CACHE_SCHEMA = 'compiled-gift-catalog-v1'
_SKIP_STATIC_DIRS = frozenset(('dungeons', 'combat', '__pycache__'))


def _gift_cache_fingerprint():
    h = hashlib.sha256()
    h.update(f'{_GIFT_CACHE_SCHEMA}:{sys.version_info[0]}.{sys.version_info[1]}\n'.encode('ascii'))
    py_entries = []
    try:
        with os.scandir(ROOT) as it:
            for e in it:
                if e.is_file() and e.name.endswith('.py'):
                    st = e.stat()
                    py_entries.append((e.name, st.st_mtime_ns, st.st_size))
    except OSError:
        return None
    py_entries.sort()
    for name, mtime, size in py_entries:
        h.update(f'p:{name}:{mtime}:{size}\n'.encode('utf-8'))
    static_root = ROOT / 'static'
    json_entries = []
    try:
        for dirpath, dirnames, filenames in os.walk(static_root):
            dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_STATIC_DIRS)
            for fn in filenames:
                if fn.endswith('.json'):
                    full = os.path.join(dirpath, fn)
                    st = os.stat(full)
                    rel = os.path.relpath(full, static_root)
                    json_entries.append((rel, st.st_mtime_ns, st.st_size))
    except OSError:
        return None
    json_entries.sort()
    for rel, mtime, size in json_entries:
        h.update(f'j:{rel}:{mtime}:{size}\n'.encode('utf-8'))
    return h.hexdigest()


def _try_load_gift_cache(fingerprint):
    if not fingerprint or not _GIFT_CACHE_PATH.exists():
        return None
    try:
        cached_fp, doc = pickle.loads(_GIFT_CACHE_PATH.read_bytes())
        if cached_fp == fingerprint and type(doc) is dict and doc.get('schema') == 'tianya-fixed-gifts':
            return doc
    except Exception:
        return None
    return None


def _save_gift_cache(fingerprint, doc):
    if not fingerprint:
        return
    try:
        _GIFT_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = _GIFT_CACHE_PATH.with_suffix(f'.{os.getpid()}.tmp')
        tmp.write_bytes(pickle.dumps((fingerprint, doc), protocol=5))
        os.replace(tmp, _GIFT_CACHE_PATH)
    except OSError:
        pass
CALL=re.compile(r'\s*AddGoods\(\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*(true|false)\s*)?\)\s*;?\s*')

def level_rule(row,level):
    return next(v['rule'] for v in row['level_variants'] if v['min_level'] <= level <= v['max_level'])

def reward_grants(row):
    if 'script_leaves' in row:
        return [grant for leaf in row['script_leaves'] for grant in reward_grants(leaf)]
    if variants:=row.get('source_bound_variants'):
        return [grant for variant in variants for grant in reward_grants(variant)]
    if variants:=row.get('power_variants'):
        return [grant for variant in variants for grant in reward_grants(variant)]
    if variants:=row.get('level_variants'):
        return [grant for variant in variants for grant in reward_grants(variant['rule'])]
    if variants:=row.get('career_variants'):
        return [grant for variant in variants for grant in reward_grants(variant['rule'])]
    grants=[*row.get('grants',[])]
    if first:=row.get('first_wardrobe_bonus'):grants.append(first['grant'])
    for choice in row.get('choices',[]):grants.extend(choice['grants'])
    if row.get('mode')=='native_key_box':
        for key in row['keys']:grants.extend(key['choices'])
    for group in row.get('random_choices',[]):grants.extend(group)
    for choice in row.get('equipment_affix_choices',[]):grants.extend(choice['grants'])
    for key in ('career_grants','gender_grants'):
        for group in row.get(key,{}).values():grants.extend(group)
    for draw in row.get('weighted_draws',[]):
        for choice in draw['choices']:grants.extend(choice['grants'])
    for choice in row.get('progressive_choices',[]):grants.extend(choice['grants'])
    for pool in row.get('cached_pools',[]):
        for group in pool['groups']:
            for choice in group['choices']:grants.extend(choice['grants'])
    return grants

def parse_fixed(script):
    if type(script) is not str or not script.strip():raise ValueError('no_fixed_item_script')
    offset=0;grants=[]
    while offset<len(script):
        match=CALL.match(script,offset)
        if match is None:raise ValueError('script_requires_server_logic')
        tid,count,bound=match.groups();tid=int(tid);count=int(count)
        if not 0<tid<2**32 or not 0<count<=65535:raise ValueError('reward_count_out_of_bounds')
        grants.append({'template_id':tid,'count':count,'bound':None if bound is None else bound=='true'})
        if len(grants)>350:raise ValueError('too_many_reward_lines')
        offset=match.end()
    return grants

def compile_row(row,items,bindings):
    grants=parse_fixed(row['other_effect'])
    if row['use_num']!=1:raise ValueError('unsupported_consumption_count')
    if row['condition'] or row['other_batch_effect'] or row['client_effect']:raise ValueError('additional_script_or_condition')
    if row['skill'] or row['quest'] or row['preprocess']:raise ValueError('additional_gameplay_effect')
    if row['gift_drop_ctrl'] or row['reward_id'] or row['use_rewards'] or row['multi_select'] or row['choose_num']:
        raise ValueError('additional_random_or_choice_reward')
    if row['cost_item'] or row['cost_item_id'] or row['cost_item_counts']:raise ValueError('additional_item_cost')
    if row['sex']!=[1,2,3] or row['careers']!=[-1]:raise ValueError('restricted_body_or_career')
    if row['extra_type'] not in (0,1) or (row['extra_type']==1 and row['extra_param'] not in {g['template_id'] for g in grants}):
        raise ValueError('unsupported_extra_effect')
    source=items.get(str(row['id']))
    if source is None or source['kind']!='normal':raise ValueError('unsupported_source_kind')
    if bindings.get(row['id']) not in (0,1,2):raise ValueError('unknown_source_binding')
    for grant in grants:
        target=items.get(str(grant['template_id']))
        if target is None or target['kind'] not in ('normal','equipment'):raise ValueError('unsupported_reward_kind')
        binding=bindings.get(grant['template_id'])
        if binding not in (0,1,2):
            # Equipment snapshots did not read enumBinding. Only accept when
            # the existing use-binding policy already guarantees a bound item;
            # never invent the unknown target template's binding enum.
            guaranteed=grant['bound'] is True or (grant['bound'] is None and bindings[row['id']] in (1,2))
            if target['kind']!='equipment' or not guaranteed:raise ValueError('unknown_reward_binding')
            binding=None
        grant['binding']=binding
    return dict(id=row['id'],name=row['name'],min_level=row['min_level'],max_level=row['max_level'],
        binding=bindings[row['id']],cooldown_ms=max(0,round(row['cooldown'])),
        script=row['other_effect'],grants=grants)

def compile_equal_choice(row,choices,items,bindings):
    """User-authorized offline uniform choice, never an original Lua evaluator.

    Every choice is exactly one physical item/count/binding tuple. Reuse all
    fixed-box restrictions; only the matched pure random script/control is
    substituted. Mixed scripts, costs and other rewards remain rejected.
    """
    script=row['other_effect']
    random_call=re.fullmatch(r'\s*LuaActorUseRandomBox\(\s*(\d+)\s*\)\s*;?\s*',script)
    drop_call=re.fullmatch(r'\s*ItemGiftDropReward\(\s*(\d+)\s*\)\s*;?\s*',script)
    if random_call is None and drop_call is None:raise ValueError('not_a_pure_random_box')
    if row['gift_drop_ctrl'] and (drop_call is None or row['gift_drop_ctrl']!=int(drop_call[1])):
        raise ValueError('conflicting_gift_control')
    if not 2<=len(choices)<=128:raise ValueError('choice_count_out_of_bounds')
    virtual=[]
    for grant in choices:
        tid,count,bound=grant['template_id'],grant['count'],grant['bound']
        if type(tid) is not int or type(count) is not int or (bound is not None and type(bound) is not bool):
            raise ValueError('invalid_offline_choice')
        flag='' if bound is None else ',true' if bound else ',false'
        virtual.append(f'AddGoods({tid},{count}{flag})')
    candidate=dict(row,other_effect=';'.join(virtual),gift_drop_ctrl=0)
    result=compile_row(candidate,items,bindings)
    unique=[]
    for grant in result.pop('grants'):
        if grant not in unique:unique.append(grant)
    if len(unique)<2:raise ValueError('not_distinct_choices')
    result.update(script=script,mode='offline_equal_choice',random_choices=[[g] for g in unique],
        policy='User-approved offline uniform choice with replacement; original probability/pity behavior is not reproduced.')
    return result

def load_catalog(path=None):
    fingerprint = None
    if path is None and os.environ.get('TD_NO_GIFT_CACHE') != '1':
        fingerprint = _gift_cache_fingerprint()
        cached = _try_load_gift_cache(fingerprint)
        if cached is not None:
            return cached
    doc=json.loads(Path(path or ROOT/'static/gifts/fixed_gift_catalog.json').read_text(encoding='utf-8'))
    if doc.get('schema')!='tianya-fixed-gifts' or doc.get('version')!=1:raise ValueError('unsupported gift catalog')
    if path is None:
        from gift_offline_rules import apply_offline_rules
        apply_offline_rules(doc)
        from select_gift_catalog import load_catalog as load_select_catalog
        for key,row in load_select_catalog()['items'].items():
            doc['items'][key]=row
            doc['unsupported'].pop(key,None)
        from gift_guaranteed_rules import apply_guaranteed_rules
        apply_guaranteed_rules(doc)
        from gift_career_rules import apply_career_rules
        apply_career_rules(doc)
        from gift_simple_rules import apply_simple_rules
        apply_simple_rules(doc)
        from gift_targeted_npc_rules import apply_rules as apply_targeted_npc_gifts
        apply_targeted_npc_gifts(doc)
        from gift_fitting_rules import apply_fitting_rules
        apply_fitting_rules(doc)
        from gift_gender_rules import apply_gender_rules
        apply_gender_rules(doc)
        from gift_equipment_rules import apply_equipment_rules,apply_original_binding_rules
        apply_equipment_rules(doc)
        from gift_weighted_rules import apply_weighted_rules
        apply_weighted_rules(doc)
        from gift_literal_random_rules import apply_rules as apply_literal_random
        apply_literal_random(doc)
        from gift_pity_rules import apply_pity_rules
        apply_pity_rules(doc)
        from gift_generic_rules import apply_rules as apply_generic_rules
        apply_generic_rules(doc)
        from gift_cached_random_rules import apply_cached_rules
        apply_cached_rules(doc)
        from gift_partition_rules import apply_rules as apply_partition_rules
        apply_partition_rules(doc)
        from gift_hunyuan_box_rules import apply_rules as apply_hunyuan_box_rules
        apply_hunyuan_box_rules(doc)
        from gift_parcel_choice_rules import apply_rules as apply_parcel_choice_rules
        apply_parcel_choice_rules(doc)
        from gift_farm_rules import apply_rules as apply_farm_rules
        apply_farm_rules(doc)
        # Newly reachable ordinary rewards can themselves be fixed boxes or
        # currency items; resolve their complete literal scripts as well.
        apply_simple_rules(doc)
        from gift_guarded_reward_rules import apply_rules as apply_guarded_rewards
        apply_guarded_rewards(doc)
        from gift_welfare_rules import apply_welfare_rules
        apply_welfare_rules(doc)
        from gift_daily_rules import apply_daily_rules
        apply_daily_rules(doc)
        from gift_reusable_rules import apply_reusable_rules
        apply_reusable_rules(doc)
        from gift_nonrepeat_rules import apply_nonrepeat_rules
        apply_nonrepeat_rules(doc)
        from native_head_print import apply_gift_rule as apply_head_print_gift
        apply_head_print_gift(doc)
        from native_avatar_frame import apply_background_gift_rule, apply_gift_rule as apply_avatar_frame_gift
        apply_avatar_frame_gift(doc)
        apply_background_gift_rule(doc)
        from native_avatar_frame import apply_head_image_gift_rules
        apply_head_image_gift_rules(doc)
        from housing_wallpaper import apply_gift_rules as apply_wallpaper_gifts
        apply_wallpaper_gifts(doc)
        from child_skill_books import apply_gift_rules as apply_child_skill_books
        apply_child_skill_books(doc)
        from native_medals import apply_gift_rules as apply_medal_gifts
        apply_medal_gifts(doc)
        from native_photo_weather import apply_gift_rule as apply_photo_weather_gift
        apply_photo_weather_gift(doc)
        from native_footprints import apply_gift_rules as apply_footprint_gifts
        apply_footprint_gifts(doc)
        from native_bliss_flower import apply_gift_rule as apply_bliss_flower
        apply_bliss_flower(doc)
        from native_firework_ashes import apply_gift_rules as apply_firework_ashes
        apply_firework_ashes(doc)
        from native_hair_palette import apply_gift_rules as apply_palette_gifts
        apply_palette_gifts(doc)
        from native_fashion_tie_dye import apply_gift_rules as apply_tie_dye_gifts
        apply_tie_dye_gifts(doc)
        from fashion_advance_catalog import apply_gift_rules as apply_fashion_advance_gifts
        apply_fashion_advance_gifts(doc)
        from housing_template_books import apply_gift_rules as apply_villa_books
        apply_villa_books(doc)
        from housing_deed_exchange import apply_gift_rules as apply_house_deed_gifts
        apply_house_deed_gifts(doc)
        from gift_xinfa_trade_rules import apply_xinfa_trade_rules
        apply_xinfa_trade_rules(doc)
        from family_wine_rewards import apply_gift_rules
        apply_gift_rules(doc)
        from family_league_rewards import apply_league_gifts
        apply_league_gifts(doc)
        from gift_shenbing_redleaf_rules import apply_rules as apply_redleaf_gift
        apply_redleaf_gift(doc)
        from niuyin_exchange import apply_gift_rules as apply_niuyin_gifts
        apply_niuyin_gifts(doc)
        from charm_reward_items import apply_rules as apply_charm_rewards
        apply_charm_rewards(doc)
        from gift_offline_special_rules import apply_rules as apply_offline_special
        from gift_offline_zanhua_rules import apply_rules as apply_offline_zanhua
        apply_offline_special(doc)
        apply_offline_zanhua(doc)
        from gift_offline_stone_rules import apply_rules as apply_offline_stones
        apply_offline_stones(doc)
        from gift_offline_welcome_rules import apply_rules as apply_offline_welcome
        apply_offline_welcome(doc)
        apply_original_binding_rules(doc)
        from gift_gender_rules import apply_original_gender_rules
        apply_original_gender_rules(doc)
        from gift_date_fixed_rules import apply_rules as apply_date_fixed_rules
        apply_date_fixed_rules(doc)
        from gift_date_reward_rules import apply_rules as apply_date_reward_rules
        apply_date_reward_rules(doc)
        from gift_inventory_rules import apply_rules as apply_inventory_rules
        apply_inventory_rules(doc)
        from achievement_item_catalog import apply_rules as apply_achievement_items
        apply_achievement_items(doc)
        from title_item_catalog import apply_rules as apply_title_items
        apply_title_items(doc)
        from currency_consumer_catalog import apply_rules as apply_currency_consumers
        apply_currency_consumers(doc)
        from native_island_effigy import apply_rules as apply_effigy_items
        apply_effigy_items(doc)
        from gift_local_control_rules import apply_rules as apply_local_controls
        apply_local_controls(doc)
        from native_story_quick import apply_rules as apply_story_quick
        apply_story_quick(doc)
        from gift_common_reward_rules import apply_rules as apply_common_reward_items
        apply_common_reward_items(doc)
        from gift_cached_batch_rules import apply_rules as apply_cached_batch
        apply_cached_batch(doc)
        from gift_level_pool_rules import apply_rules as apply_level_pools
        apply_level_pools(doc)
        from gift_weighted_pity_bridge import apply_rules as apply_weighted_pity_bridge
        apply_weighted_pity_bridge(doc)
        from gift_region_skills import apply_rules as apply_region_item_skills
        apply_region_item_skills(doc)
        from gift_identity_exp_items import apply_rules as apply_identity_exp_items
        apply_identity_exp_items(doc)
        from gift_offline_policy_fixed_rules import apply_rules as apply_offline_fixed_policy_rules
        apply_offline_fixed_policy_rules(doc)
        from gift_offline_activity_rules import apply_rules as apply_offline_activity_rules
        apply_offline_activity_rules(doc)
        from gift_offline_recovered_rules import apply_rules as apply_offline_recovered_rules
        apply_offline_recovered_rules(doc)
        from gift_offline_drop_rules import apply_rules as apply_offline_drop_rules
        apply_offline_drop_rules(doc)
        from gift_family_wine_rules import apply_rules as apply_family_score_wines
        apply_family_score_wines(doc)
        from gift_personal_distribution_rules import apply_rules as apply_personal_distribution
        apply_personal_distribution(doc)
        from gift_offline_combined_random_rules import apply_rules as apply_combined_random
        apply_combined_random(doc)
        from gift_reward_program_rules import apply_rules as apply_reward_program
        apply_reward_program(doc)
        from gift_offline_dynamic_pool_rules import apply_rules as apply_dynamic_pool
        apply_dynamic_pool(doc)
        from gift_lifetime_limit_followup import apply_rules as apply_lifetime_limit_followup
        apply_lifetime_limit_followup(doc)
        from gift_offline_practice_rules import apply_rules as apply_practice_gifts
        apply_practice_gifts(doc)
        from gift_offline_restored_pool_rules import apply_rules as apply_restored_pools
        apply_restored_pools(doc)
        from gift_equipped_reward_rules import apply_rules as apply_equipped_rewards
        apply_equipped_rewards(doc)
        from native_quick_events import apply_rules as apply_quick_events
        apply_quick_events(doc)
        from native_rare_bag import apply_rules as apply_rare_bag
        apply_rare_bag(doc)
        from native_cloud_city_bag import apply_rules as apply_cloud_city_bag
        apply_cloud_city_bag(doc)
        from rare_collection_state import apply_theme_gifts
        apply_theme_gifts(doc)
        from rare_merchant_rules import apply_rules as apply_rare_merchant_boxes
        apply_rare_merchant_boxes(doc)
        from gift_consumable_rules import apply_rules as apply_consumable_rules
        apply_consumable_rules(doc)
        from gift_remaining_consumers_rules import apply_rules as apply_remaining_consumers
        apply_remaining_consumers(doc)
        from gift_finite_use_rules import apply_rules as apply_finite_uses
        apply_finite_uses(doc)
        from gift_legacy_tool_rules import apply_rules as apply_legacy_tool_gifts
        apply_legacy_tool_gifts(doc)
        from gift_context_rules import apply_rules as apply_context_gifts
        apply_context_gifts(doc)
        from gift_friendship_rules import apply_rules as apply_friendship_gifts
        apply_friendship_gifts(doc)
        from gift_social_skill_rules import apply_rules as apply_social_skill_gifts
        apply_social_skill_gifts(doc)
        from native_item_lifetime import registered_source_lifetimes
        from native_identity_cook_boxes import resources as shared_count_resources
        for key,limit in registered_source_lifetimes()['item_use_limits'].items():
            if limit!=shared_count_resources()['limits'][str(limit['id'])]:
                raise ValueError('Original registered source count limit changed:'+key)
            doc['items'][key]['item_use_limit']=limit
    if path is None:
        from gift_equipment_affix_rules import apply_rules as apply_equipment_affixes
        apply_equipment_affixes(doc)
        from gift_composite_use_rules import apply_rules as apply_composite_uses
        apply_composite_uses(doc)
        from gift_simple_rules import apply_conditional_xiuwei_rules
        apply_conditional_xiuwei_rules(doc)
        act_path = ROOT / 'static/activities_1228.json'
        if act_path.is_file():
            act_doc = json.loads(act_path.read_bytes())
            for key, g in act_doc.get('fixed_gifts', {}).items():
                grants = [
                    dict(template_id=int(gr['template_id']), count=int(gr['count']),
                         bound=bool(gr.get('bound', 1)), binding=1 if gr.get('bound', 1) else 0)
                    for gr in g['grants']
                ]
                script = ';'.join(
                    f"AddGoods({gr['template_id']},{gr['count']},{'true' if gr['bound'] else 'false'})"
                    for gr in grants
                )
                doc['items'][str(key)] = dict(
                    id=int(g['id']), name=g['name'], min_level=1, max_level=255,
                    binding=1, cooldown_ms=0, script=script, grants=grants,
                )
                doc['unsupported'].pop(str(key), None)
        from gift_attr_food_mobao_rules import apply_rules as apply_attr_food_mobao_rules
        apply_attr_food_mobao_rules(doc)
        if fingerprint is not None:
            _save_gift_cache(fingerprint, doc)
    return doc
