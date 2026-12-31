"""Offline auto-learn projection for lightness ultimates and child combined combat.

Pure profile projection: no store mutation, no fabricated book receipts. Runs at
the end of compose_profile so every existing role on login and every newly created
role immediately receives these skills in 0x187 learn-all.
"""
from copy import deepcopy
from dataclasses import asdict
from functools import lru_cache

from skill_protocol import SkillEntry


# Internal directional sub-variants of 微风拂柳 handled as intrinsic children.
_INTERNAL_DIRECTION_VARIANTS = frozenset((1107001, 1107003, 1107004))


@lru_cache(maxsize=16)
def qinggong_ids_for_career(career):
    from native_offline_learning import catalog
    from skill_book_state import SPECIAL

    rows = catalog()['rows']
    out = []
    for sid, item in sorted(rows.items()):
        cat = item.get('original_category') or {}
        if cat.get('iTabIdx1') != '2':
            continue
        if not (item['resource_present'] and item['rank_one_root']):
            continue
        if item.get('career_id') not in (None, career):
            continue
        if sid in _INTERNAL_DIRECTION_VARIANTS:
            continue
        out.append(sid)
    # Explicit guarantees for the three named lightness ultimates of this school.
    for sid in (1101000, 1105001, 1200000, SPECIAL.get(career)):
        if sid and sid not in out:
            out.append(sid)
    return tuple(out)


@lru_cache(maxsize=1)
def _actor_group_map():
    from native_offline_learning import read

    rows = read('static/feature_resources/runtime_20261029_082307/skills.json')['rows']
    return {int(r['id']): (int(r['group_at8']), int(r.get('byte_at28') or 1))
            for r in rows if 'id' in r and 'group_at8' in r}


@lru_cache(maxsize=14)
def _career_combined_maps(career):
    from child_combined_combat import entrances
    from child_skill_books import combined_book, combined_groups

    group = combined_book()['book']['career_skills'][str(career)]
    ents = entrances()
    rank_to_actor = {rk: aid for aid, (rk, g, _lv) in ents.items() if g == group}
    actor_level1 = next((aid for aid, (rk, g, _lv) in sorted(ents.items())
                         if g == group and _lv == 1), None)
    name = combined_groups()[group]['name']
    return group, rank_to_actor, actor_level1, name


def _equipped_or_learned_combined_rank(children_state, career):
    from child_skill_progression import rules as progression_rules

    ranks_table = progression_rules()[0]
    skill_state = children_state.get('skills', {}) or {}
    entries = skill_state.get('entries') or []
    learned = {row[0] for row in entries}
    group = _career_combined_maps(career)[0]

    pages = skill_state.get('pages') or []
    selected = skill_state.get('selected', 0)
    practice = children_state.get('practice')
    child = next((row for row in children_state.get('children', ())
                  if row.get('index') == practice), None)
    slot_unlocked = False
    equipped_rank = 0
    if child is not None:
        slot_unlocked = bool((child.get('combine_slots') or [0])[0])
        if 0 <= selected < len(pages):
            page_row = next((row for row in pages[selected].get('children', ())
                             if row.get('index') == child['index']), None)
            if page_row and page_row.get('combine'):
                equipped_rank = page_row['combine'][0] or 0

    candidates = [equipped_rank] if equipped_rank else []
    learned_group_ranks = sorted(
        (rk for rk in learned
         if isinstance(rk, int) and rk in ranks_table and ranks_table[rk][1] == group),
        reverse=True,
    )
    candidates.extend(learned_group_ranks)
    for rk in candidates:
        if rk and rk in learned:
            return rk
    return None


def apply_profile_extras(profile, children_state=None):
    career = profile.get('id')
    if type(career) is not int:
        return profile

    from native_offline_learning import catalog

    cat = catalog()
    skills = list(profile.get('skills', []))
    skill_set = set(skills)
    entries = {int(e['group_id']): dict(e) for e in profile.get('skill_entries', [])}
    order = [int(e['group_id']) for e in profile.get('skill_entries', [])]
    resources = {int(r['id']): r for r in profile.get('resources', {}).get('rows', [])}
    res_order = [int(r['id']) for r in profile.get('resources', {}).get('rows', [])]
    names = dict(profile.get('skill_names', {}))

    def put_entry(entry_dict):
        gid = int(entry_dict['group_id'])
        old = entries.get(gid)
        if old is not None and old.get('skill_id') != entry_dict['skill_id'] and old.get('level', 1) > entry_dict['level']:
            return
        if gid not in entries:
            order.append(gid)
        entries[gid] = entry_dict

    def put_resource(row):
        rid = int(row['id'])
        if rid not in resources:
            res_order.append(rid)
        resources[rid] = row

    # 1) Lightness ultimates (all 轻功绝学 roots of common + current school).
    qg_rows = cat['resources']
    qg_meta = cat['rows']
    for sid in qinggong_ids_for_career(career):
        row = qg_rows.get(sid)
        if row is None:
            continue
        gid = int(row.get('group_at8') or sid)
        lv = int(row.get('byte_at28') or 1)
        put_entry(asdict(SkillEntry(gid, lv, sid, 0)))
        if sid not in skill_set:
            skill_set.add(sid)
            skills.append(sid)
        put_resource(deepcopy(row))
        if qg_meta.get(sid, {}).get('name'):
            names[str(sid)] = qg_meta[sid]['name']

    # 2) Child skills: 师妹·携手 summon skill + current school's combined attack.
    if children_state and children_state.get('children'):
        import literal_skill_books as lsb
        from native_skill_entries import entry_from_resource

        summon_row = lsb.material()['rows'][90029]
        put_resource(deepcopy(summon_row))
        put_entry(asdict(entry_from_resource(summon_row)))
        if 90029 not in skill_set:
            skill_set.add(90029)
            skills.append(90029)
        literal = list(dict.fromkeys([*profile.get('_literal_book_skills', ()), 90029]))
        profile['_literal_book_skills'] = literal
        names[str(90029)] = '呼唤师妹'

        group, rank_to_actor, actor_lv1, cname = _career_combined_maps(career)
        rank = _equipped_or_learned_combined_rank(children_state, career)
        if rank in rank_to_actor:
            actor_skill = rank_to_actor[rank]
            from child_combined_combat import entrances
            lv = int(entrances()[actor_skill][2])
            group_id = _actor_group_map().get(actor_skill, (actor_lv1 or actor_skill, lv))[0]
            put_entry(asdict(SkillEntry(group_id, lv, actor_skill, 0)))
            if actor_skill not in skill_set:
                skill_set.add(actor_skill)
                skills.append(actor_skill)
            names[str(actor_skill)] = cname

    profile['skills'] = skills
    profile['skill_entries'] = [entries[g] for g in order]
    profile['skill_names'] = names
    profile['resources'] = dict(profile.get('resources', {}),
                                rows=[resources[i] for i in res_order])
    return profile
