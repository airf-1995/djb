"""总控台一键功能：主线（门派路线+公共主线）结算、小师妹 30 天排课阶段毕业。

约束：
- 主线只推进所选角色 story_opening 主游标到门派路线终点（公共巴蜀主线同步结算至已开放末段），
  不改 travel（不移动角色/不传送），不改支线进度（门派修行 meditation、万象分支、见闻、快捷剧情均不动）。
- 阅历、碎银、修为、技能按原任务奖励表结算；物品奖励按每封最多 14 件分批投递至角色邮箱。
"""
from collections import OrderedDict
import copy
import hashlib
import re

import native_story_quick
import native_story_quick as _nsq
from native_purchase_store import MAX_MONEY, Offer


def _token_bytes(seed):
    return (hashlib.md5(seed.encode('utf-8')).hexdigest() + '.' +
            hashlib.sha256(seed.encode('utf-8')).hexdigest())


def _make_tokens(count, seed_tag):
    out, used, i = [], set(), 0
    while len(out) < count:
        tok = _token_bytes(f'{seed_tag}:{i}')
        i += 1
        if tok not in used:
            used.add(tok)
            out.append(tok)
    return out


def _add_receipts(old_tokens, needed, seed_tag):
    tokens = list(dict.fromkeys(old_tokens or []))
    if len(tokens) > needed:
        tokens = tokens[:needed]
    tokens.extend(_make_tokens(needed - len(tokens), seed_tag))
    return tokens


def _skill_min_level(qid, career):
    from story_opening import REWARDS
    from story_skill_rewards import definitions
    data = definitions()['rows']
    mins = [data[good['id']]['original_min_level'] or 1
            for good in REWARDS.get(qid, {}).get('goods', ())
            if good['kind'] == 'skill' and good['career'] in (None, career)]
    return max(mins, default=1)


def _stage_items(target, items_iter):
    """Aggregate (template_id, flags) -> total count preserving order."""
    for tid, count, flags in items_iter:
        key = (int(tid), int(flags))
        target[key] = target.get(key, 0) + int(count)




def _write_mails(store, proposed, aggregated, now, request_id, text):
    """Pack aggregated (tid, flags)->count into <=14-attachment story_quick system mails."""
    if not aggregated:
        return 0, 0
    from native_story_quick import resources as sq_resources, validate as validate_quick
    sq = (copy.deepcopy(proposed.story_quick) if proposed.story_quick
          else native_story_quick.initial())
    mailbox = sq.setdefault('mail', {})
    source = f"item.{min(int(k) for k in sq_resources()['items'])}"
    used_low = {int(k[:12], 16) & ~15 for k in mailbox}
    parts = []
    for (tid, flags), total in aggregated.items():
        policy = store.policies.get(tid)
        if policy is None or flags not in policy.allowed_flags:
            raise ValueError(f'主线奖励道具 {tid} 不受当前物品策略支持，未执行')
        stack = max(1, min(65535, int(getattr(policy, 'stack_limit', 1) or 1)))
        remaining = total
        while remaining > 0:
            amount = min(stack, remaining, 65535)
            # Pre-check Offer compatibility with native store rules.
            store._offer(Offer(f'gm.story.{tid}', tid, amount, 'points', 0, flags))
            parts.append([tid, amount, flags])
            remaining -= amount
    chunks = [parts[i:i + 14] for i in range(0, len(parts), 14)]
    total_batches = len(chunks)
    seq = 0
    for batch_no, chunk in enumerate(chunks, 1):
        while True:
            digest = hashlib.sha256(f'{request_id}:mainline-mail:{seq}'.encode('ascii')).hexdigest()
            seq += 1
            low = int(digest[:12], 16) & ~15
            if low not in used_low and digest[:32] not in mailbox:
                used_low.add(low)
                key = digest[:32]
                break
        mailbox[key] = dict(
            source=source, sent=now, read_at=0, items=chunk, taken=0, claimed=False,
            title=f'主线奖励（第 {batch_no}/{total_batches} 批）',
            text=text,
        )
    validate_quick(sq)
    proposed.story_quick = sq
    return total_batches, sum(len(c) for c in chunks)


def complete_main_story(store, proposed, role, request_id):
    import actor_experience_state
    from gm_online_level import xp_thresholds
    from story_opening import (PAID, COUNCIL_GATES, EVENT_REWARDS, REWARDS, SCHOOL_PATHS,
                               TERMINAL_STAGES, reward_tokens, rows as story_rows, story_path)
    import story_opening as so
    import story_meditation_branch as smb
    import story_modern_entry as sme
    from story_skill_rewards import FIELD as SKILL_FIELD, grant as grant_skill
    from native_story_quick import completed_ids as sq_completed
    from native_quick_events import completed_events as qe_events, completed_quests as qe_quests
    from achievement_events import record

    if role is None or role.get('actor_id') != store.actor:
        raise ValueError('目标角色信息不一致，未执行主线结算')
    career = int(role['career'])
    level = int(role['level'])
    if career not in SCHOOL_PATHS:
        raise ValueError(f'角色门派编号 {career} 没有门派主线配置')
    now = int(store.wall_clock())
    old = copy.deepcopy(proposed.story_opening or {})
    old_row_for_rows = old
    old_finished = set(story_rows(old_row_for_rows, level, now)[1]) if old else set()
    quick_done = set(sq_completed(proposed.story_quick)) | set(qe_quests(proposed.quick_events))

    terminals = [q for q in sorted(TERMINAL_STAGES) if q in SCHOOL_PATHS[career]]
    if not terminals:
        raise ValueError('所选角色门派路线缺少终章任务')
    terminal_qid = terminals[0]
    full_path = story_path(terminal_qid, route=career)
    past = full_path[:full_path.index(terminal_qid)]
    already_done = old_finished | quick_done
    to_settle = [q for q in full_path if q not in already_done]
    to_settle_set = set(to_settle)

    # Compute item goods and currency/exp rewards from newly settled quests only.
    aggregated = {}
    silver_gain = xiuwei_gain = exp_total = 0
    for q in to_settle:
        reward = REWARDS.get(q)
        if reward:
            silver_gain += int(reward.get('silver') or 0)
            xiuwei_gain += int(reward.get('xiuwei') or 0)
            if reward.get('experience') and (not reward.get('exp_max_level') or level <= reward['exp_max_level']):
                exp_total += int(reward['experience'])
            for good in reward.get('goods', ()):
                if good['career'] not in (None, career) or good['kind'] == 'skill':
                    continue
                flags = int(good['bound']) & 1
                _stage_items(aggregated, [(good['id'], int(good['count']), flags)])

    completed_events_now = set(qe_events(proposed.quick_events, old))
    for q in to_settle:
        if q in EVENT_REWARDS:
            event, ev_silver, ev_xiuwei, ev_items = EVENT_REWARDS[q]
            if event not in completed_events_now:
                silver_gain += int(ev_silver)
                xiuwei_gain += int(ev_xiuwei)
                for tid in ev_items:
                    _stage_items(aggregated, [(tid, 1, 1)])

    # 巴蜀公共主线（2053 之后）：结算到已开放末端（最后一项为官方未开放阻塞任务，保持当前接取态）。
    modern_settled = []
    modern_terminal = sme.PATH[-1]
    old_modern = old.get(sme.FIELD)
    modern_applicable = (old_modern is not None or (
        sme.DATA['entry']['prerequisite'] in past and
        not any(q in full_path for q in sme.DATA['entry']['skip_if_route_contains'])))
    new_modern = None
    if modern_applicable:
        m_targets = list(sme.PATH[:sme.PATH.index(modern_terminal)])
        if old_modern:
            m_old_done = set(sme.PATH[:sme.PATH.index(old_modern['quest'])])
            m_old_tokens = list(old_modern['receipt'])
        else:
            m_old_done, m_old_tokens = set(), []
        modern_settled = [q for q in m_targets if q not in m_old_done]
        for q in modern_settled:
            reward = sme.TASKS[q].get('reward')
            if not reward:
                continue
            silver_gain += int(reward.get('silver') or 0)
            xiuwei_gain += int(reward.get('xiuwei') or 0)
            if reward.get('experience') and (not reward.get('exp_max_level') or level <= reward['exp_max_level']):
                exp_total += int(reward['experience'])
            for good in reward.get('goods', ()):
                if good.get('career', career) not in (None, career) or good.get('kind') == 'skill':
                    continue
                _stage_items(aggregated, [(good['id'], int(good['count']), int(good.get('bound', 0)) & 1)])
        m_needed = len(set(m_targets) & set(sme.PAID))
        new_modern = dict(quest=modern_terminal, since=now, bits=0,
                          receipt=_add_receipts(m_old_tokens, m_needed, f'{request_id}:modern'))

    # Build fresh primary story_opening row.
    primary_paid = (set(past) & PAID) - set(quick_done)
    new_primary = dict(quest=terminal_qid, since=now,
                       bits=TERMINAL_STAGES[terminal_qid], route=career, receipt=[])
    if old.get('council_legacy') is True:
        new_primary['council_legacy'] = True
        primary_paid.difference_update(COUNCIL_GATES)
    if 'meridian_mail' in old:
        new_primary['meridian_mail'] = copy.deepcopy(old['meridian_mail'])
    if smb.FIELD in old:
        new_primary[smb.FIELD] = copy.deepcopy(old[smb.FIELD])
    if 'wanxiang' in old:
        new_primary['wanxiang'] = copy.deepcopy(old['wanxiang'])
    if old.get(SKILL_FIELD):
        new_primary[SKILL_FIELD] = copy.deepcopy(old[SKILL_FIELD])
    new_primary['receipt'] = _add_receipts(reward_tokens(old), len(primary_paid), f'{request_id}:primary')
    if new_modern is not None:
        new_primary[sme.FIELD] = new_modern

    # Grant story skills via native grant helper (validates metadata & levels).
    old_skill_grants = dict(old.get(SKILL_FIELD, {}))
    proposed.story_opening = new_primary
    for q in to_settle:
        if q not in REWARDS:
            continue
        lv = level
        try:
            grant_skill(proposed, q, career, lv)
        except ValueError as error:
            minimum = _skill_min_level(q, career)
            if minimum <= lv:
                raise
            grant_skill(proposed, q, career, minimum)
    if not proposed.story_opening.get(SKILL_FIELD):
        proposed.story_opening.pop(SKILL_FIELD, None)

    # Apply wallets and bounded experience (never desync actor_experience level from role level).
    if silver_gain or xiuwei_gain:
        b_silver = proposed.wallets.get('bound_silver', 0) + silver_gain
        xiuwei = proposed.wallets.get('xiuwei', 0) + xiuwei_gain
        if b_silver > MAX_MONEY or xiuwei > MAX_MONEY:
            raise ValueError('碎银或修为余额将超过上限，本次未结算')
        proposed.wallets['bound_silver'] = b_silver
        proposed.wallets['xiuwei'] = xiuwei

    exp_applied = 0
    if exp_total > 0:
        view = dict(actor_experience_state.view(proposed, role))
        threshold = xp_thresholds()[(career, level)]
        room = max(0, threshold - view['current'] - 1)
        exp_applied = min(exp_total, room)
        if exp_applied > 0:
            view['current'] += exp_applied
            actor_experience_state.validate(view)
            proposed.actor_experience = view

    # Main quest completion achievement counters for newly settled main route quests.
    for q in to_settle:
        record(proposed, 6, (q,))
        if q == 17170:
            record(proposed, 9, (18748,))

    batches, item_entries = _write_mails(
        store, proposed, aggregated, now, request_id,
        '主线一键结算物品奖励：按原任务奖励表每批最多14个附件发放，请查收附件。')

    # Self-validate the new story structures before caller Store._validate.
    so.validate(proposed.story_opening, quick_committed=quick_done)

    new_skill_entries = len(proposed.story_opening.get(SKILL_FIELD, {})) - len(old_skill_grants)
    new_skill_count = sum(
        len(v['skills']) for k, v in proposed.story_opening.get(SKILL_FIELD, {}).items()
        if k not in old_skill_grants)
    msg = (f'已完成主线一键结算（角色等级 {level}，路线 {career}）：本次新结算 {len(to_settle)} 个主线节点'
           f'（原已完成/已快捷结算的不重复发奖），主线游标已推进至 {terminal_qid} 终章；'
           f'碎银 +{silver_gain:,}、修为 +{xiuwei_gain:,}、阅历按原表入账 {exp_applied:,}')
    if exp_total > exp_applied:
        msg += f'（另有 {exp_total - exp_applied:,} 阅历受当前等级阅历条容量限制未计入，避免跨级不同步）'
    msg += f'；新授予主线技能 {max(0, new_skill_count)} 项（来源 {max(0, new_skill_entries)} 个任务）'
    if modern_applicable:
        msg += f'，巴蜀公共主线同步结算 {len(modern_settled)} 个节点至已开放末端'
    msg += (f'；物品奖励已按每封最多14件分批发放至角色邮箱，共 {batches} 封（{item_entries} 组附件），请前往邮箱领取。'
            '未移动角色坐标、未传送、未改动支线进度，背包内任务道具也未被回收；执行前已自动备份。')
    return dict(message=msg, settled_quests=len(to_settle), terminal_quest=terminal_qid,
                silver=silver_gain, xiuwei=xiuwei_gain, experience=exp_applied,
                skill_entries_added=max(0, new_skill_entries), mail_batches=batches)


def complete_child_growth(store, proposed, role):
    from achievement_events import record
    import child_state
    from native_child_catalog import common, index, training_cap

    rows_c = (proposed.children or {}).get('children') or []
    if not rows_c:
        raise ValueError('尚未领养小师妹，无法执行 30 天排课结算')
    career = int(role['career']) if role else 1
    cfg = common()
    day_target = int(cfg['iGrowthDay'])  # 原表 30 天
    tour_per_day = int(cfg['iDailyTourCount'])
    trust_per_day = int(cfg['iLessonEndQingmi'])
    trust_upper = int(index('powers')[11]['iUpperBound'])
    fatigue_slot = 9

    parts = []
    total_tour_gain = 0
    for child in rows_c:
        old_growth = list(child['growth'])
        old_day = int(old_growth[1]) if len(old_growth) > 1 else 0
        was_training = old_growth[0] == 1
        if old_growth[0] == 2:
            rem_days = 0
        else:
            rem_days = max(0, day_target - max(0, old_day))

        child['growth'] = [2, day_target, 0, 0]
        child['tour'][0] = max(0, int(child['tour'][0])) + rem_days * tour_per_day
        total_tour_gain += rem_days * tour_per_day
        p_trust = child['powers'][10]
        p_trust[0] = min(trust_upper, max(0, p_trust[0]) + rem_days * trust_per_day)
        child['powers'][fatigue_slot][0] = 0

        # Clear active lesson schedule so client no longer shows an in-progress lesson.
        child['lesson']['start'] = 0
        child['lesson']['cy'] = []
        child['lesson']['wy'] = []

        # 才艺（5 项才艺数值，原表 iUpperBound=1000）
        caiyi_vals = []
        for slot in range(5):
            cap = training_cap(career, child, 2, slot)
            child['powers'][slot][0] = cap
            caiyi_vals.append(cap)
        # 武艺（武艺课训练的五维主属性，按当前等级/倾向原表 training_cap 上限）
        wuyi_vals = []
        for slot in range(5):
            cap = training_cap(career, child, 1, slot)
            child['prime'][slot] = max(int(child['prime'][slot]), cap)
            wuyi_vals.append(int(child['prime'][slot]))

        rid = str(child['rid'])
        if 'lesson_progress' in proposed.children:
            proposed.children['lesson_progress'].pop(rid, None)
            if not proposed.children['lesson_progress']:
                del proposed.children['lesson_progress']

        if was_training:
            record(proposed, 265)
        parts.append(f'「{child["name"]}」排课 {old_day}→{day_target} 天毕业（第2阶段）'
                     f'，才艺 5 项全满 {caiyi_vals[0]}，武艺五维满 {"/".join(map(str, wuyi_vals))}')

    child_state.validate(proposed.children)
    return dict(message='小师妹 30 天排课阶段已全部完成：' + '；'.join(parts) +
                f'。另按剩余天数补发游历次数共 +{total_tour_gain} 次及课堂亲密加成；'
                '已清除进行中排课队列，未改支线任务。执行前已自动备份。')
