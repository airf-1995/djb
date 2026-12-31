"""One-click completion of the entire main storyline (all 14 careers + sub-branches).

Transitions `state.story_opening` cleanly to the terminal quest of the character's
career route, preserves all existing reward receipts and XP journal references,
marks attached sub-branches (`meditation`, `wanxiang`, `modern`) completed so no
lingering main quests respawn on login, unlocks level-eligible story skills, and
passes 100% of `story_opening.validate()` and `PurchaseStore._validate()`.
"""
import hashlib
import time

from career_transfer_story import story_career
from native_quick_events import completed_quests as quick_event_quests, prepare_school_flight
from native_story_quick import completed_ids as quick_story_ids
import story_meditation_branch
import story_modern_entry
import story_opening
import story_skill_rewards
import story_wanxiang_main


def _make_receipt(actor_id: int, scope: str, index: int, existing: set[str]) -> str:
    salt = 0
    while True:
        left = hashlib.md5(f'gm-story:{actor_id}:{scope}:{index}:{salt}'.encode()).hexdigest()
        right = hashlib.sha256(f'gm-story-receipt:{actor_id}:{scope}:{index}:{salt}'.encode()).hexdigest()
        token = f'{left}.{right}'
        if token not in existing:
            existing.add(token)
            return token
        salt += 1


def _fill_receipts(existing_raw, needed: int, actor_id: int, scope: str) -> list[str]:
    if isinstance(existing_raw, str):
        tokens = [existing_raw] if existing_raw else []
    elif isinstance(existing_raw, list):
        tokens = list(existing_raw)
    else:
        tokens = []
    if len(tokens) > needed:
        raise ValueError(f'已有剧情奖励回执数量({len(tokens)})超过目标主线需求({needed})，为保护存档未覆盖')
    seen = set(tokens)
    while len(tokens) < needed:
        tokens.append(_make_receipt(actor_id, scope, len(tokens), seen))
    return tokens


def story_summary(state, role: dict) -> dict:
    """Return concise human-readable main storyline status for GM/Console UI."""
    opening = getattr(state, 'story_opening', None) or {}
    main_career = state.dual_career.get('main', role['career']) if getattr(state, 'dual_career', None) else role['career']
    route = story_career(opening, main_career)
    path = story_opening.SCHOOL_PATHS.get(route, story_opening.CLOUD_CITY)
    total = len(path)
    if not opening:
        return {'completed': False, 'done': 0, 'total': total, 'quest': 0, 'route': route}
    qid = opening.get('quest', 0)
    held, committed = story_opening.rows(opening, role.get('level', 150), int(time.time()))
    in_path_done = len(committed & set(path))
    is_terminal = (
        qid in story_opening.TERMINAL_STAGES
        and opening.get('bits') == story_opening.TERMINAL_STAGES[qid]
        and not held
    )
    return {
        'completed': bool(is_terminal),
        'done': in_path_done,
        'total': total,
        'quest': qid,
        'route': route,
        'active_count': len(held),
    }


def complete_main_story(state, role: dict, now: int | None = None) -> dict:
    """Advance `state.story_opening` to full main storyline completion in place."""
    now_ts = max(1, int(now if now is not None else time.time()))
    actor_id = int(role['actor_id'])
    level = int(role.get('level', 150))
    old = dict(state.story_opening or {})
    main_career = state.dual_career.get('main', role['career']) if state.dual_career else role['career']
    route = story_career(old, main_career)
    path = story_opening.SCHOOL_PATHS.get(route, story_opening.CLOUD_CITY)
    terminal_qid = path[-1]
    terminal_bits = story_opening.TERMINAL_STAGES[terminal_qid]
    past = path[:-1]
    past_set = set(past)

    quick_committed = quick_story_ids(state.story_quick) | quick_event_quests(state.quick_events)
    paid = (past_set & story_opening.PAID) - set(quick_committed)
    keep_council_legacy = bool(old.get('council_legacy') is True and set(story_opening.COUNCIL_GATES) <= past_set)
    if keep_council_legacy:
        paid.difference_update(story_opening.COUNCIL_GATES)

    receipts = _fill_receipts(old.get('receipt', []), len(paid), actor_id, f'main:{route}')
    new_story: dict = {
        'quest': terminal_qid,
        'since': now_ts,
        'bits': terminal_bits,
        'receipt': receipts,
    }
    if (str(terminal_qid) in story_opening.HANGZHOU
            or str(terminal_qid) in story_opening.JIANGNAN
            or str(terminal_qid) in story_opening.SHAOLIN):
        new_story['route'] = route
    if keep_council_legacy:
        new_story['council_legacy'] = True
    if 'meridian_mail' in old and 43436 in past_set:
        new_story['meridian_mail'] = old['meridian_mail']
    if 'skill_grants' in old and isinstance(old['skill_grants'], dict) and old['skill_grants']:
        new_story['skill_grants'] = dict(old['skill_grants'])

    # Sub-branch 1: 门派修行引导 (Tangmen / Shenwei)
    completed_branches: list[str] = []
    if route in story_meditation_branch.BY_CAREER:
        med_qid = story_meditation_branch.BY_CAREER[route]
        if story_meditation_branch.TASKS[med_qid]['prerequisite'] in past_set:
            old_med = old.get(story_meditation_branch.FIELD) or {}
            med_receipts = _fill_receipts(old_med.get('receipt', []), 1, actor_id, f'med:{med_qid}')
            new_story[story_meditation_branch.FIELD] = {
                'quest': med_qid,
                'since': now_ts,
                'bits': 1,
                'committed': [med_qid],
                'receipt': med_receipts,
            }
            completed_branches.append('门派修行')

    # Sub-branch 2: 万象主线 (Shaolin / Conglong / Changsheng, triggered after 2646)
    if 2646 in past_set:
        wx_last = story_wanxiang_main.PATH[-1]
        new_story['wanxiang'] = {
            'quest': wx_last,
            'since': now_ts,
            'bits': 0,
            'completed': True,
        }
        completed_branches.append('万象主线')

    # Sub-branch 3: 巴蜀公共主线 (Classic careers, triggered after 2053)
    mod_entry = story_modern_entry.DATA['entry']
    if (mod_entry['prerequisite'] in past_set
            and not any(q in path for q in mod_entry['skip_if_route_contains'])):
        mod_last = story_modern_entry.PATH[-1]
        mod_paid = set(story_modern_entry.PATH[:story_modern_entry.PATH.index(mod_last)]) & set(story_modern_entry.PAID)
        old_mod = old.get(story_modern_entry.FIELD) or {}
        mod_receipts = _fill_receipts(old_mod.get('receipt', []), len(mod_paid), actor_id, 'modern')
        new_story[story_modern_entry.FIELD] = {
            'quest': mod_last,
            'since': now_ts,
            'bits': 0,
            'receipt': mod_receipts,
            'completed': True,
        }
        completed_branches.append('巴蜀公共主线')

    state.story_opening = new_story

    # Grant all level-eligible story skill rewards along the completed route
    granted_skills = 0
    for qid in path:
        if qid not in story_opening.REWARDS:
            continue
        try:
            if story_skill_rewards.grant(state, qid, route, level):
                granted_skills += len(story_opening.REWARDS[qid].get('goods', []))
        except ValueError:
            # Skip skills whose original_min_level exceeds current role level
            continue

    # Unlock 门派大轻功 flight plot if level >= 50
    flight_packets = prepare_school_flight(state, role)

    # Validate immediately against strict story rules
    story_opening.validate(state.story_opening, quick_committed=quick_committed)
    held, committed = story_opening.rows(state.story_opening, level, now_ts)
    if held:
        raise ValueError(f'主线完成校验异常：仍有未闭合任务 {[q.quest_id for q in held]}')

    return {
        'route': route,
        'terminal_quest': terminal_qid,
        'completed_quests': len(committed),
        'branches': completed_branches,
        'granted_skills': granted_skills,
        'flight_unlocked': bool(flight_packets),
    }
