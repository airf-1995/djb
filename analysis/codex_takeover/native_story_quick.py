"""获批离线剧情快捷资格；原任务来源及奖励与快捷提交记录分别保存。"""
from functools import lru_cache
import copy
import hashlib
import json
from pathlib import Path
import re

FIELD = 'story_quick'
SAVE_VERSION = 282
MODE = 'local_story_quick_eligibility'
RESOURCE_PATH = Path(__file__).parent / 'static/gifts/story66_resources_20261205.json'
RESOURCE_SHA256 = 'd1c42fd363308dfc7368d690cd9ca9aadcab9a24f2147c57952fc790aa83df4c'


@lru_cache(maxsize=1)
def resources():
    raw = RESOURCE_PATH.read_bytes()
    if hashlib.sha256(raw).hexdigest() != RESOURCE_SHA256:
        raise ValueError('剧情快捷原资源SHA不符')
    return json.loads(raw)


def initial():
    return dict(groups={}, quests={}, branch=0)


def completed_ids(progress):
    """只读取已通过Store验证的快捷进度；不导入ordinary story或递归校验。"""
    if not progress:
        return frozenset()
    result = {int(qid) for qid, row in progress['quests'].items() if 'committed' in row}
    for qid in tuple(result):
        result.update(int(s['attributes']['nID']) for s in resources()['tasks'][str(qid)]['stages'])
    return frozenset(result)


completed_quests = completed_ids


def reward_tokens(progress):
    """经验账本使用同一次快捷提交的真实回执，不生成ordinary回执。"""
    if not progress:
        return frozenset()
    return frozenset(row['receipt'] for row in progress['quests'].values()
                     if 'committed' in row)


@lru_cache(maxsize=1)
def counter_source_ids():
    raw = (Path(__file__).parent / 'static/gifts/story_quick_counter_sources_20261206.json').read_bytes()
    if hashlib.sha256(raw).hexdigest() != 'fa77f2c2aa0729b7a71cbd56ebf07652524648f251fd55d7da5f0f8371e62594':
        raise ValueError('剧情桥段计数来源SHA不符')
    data = json.loads(raw)
    if data['original_resource_sha256'] != RESOURCE_SHA256:
        raise ValueError('剧情桥段计数来源与原任务版本不符')
    for source in data['supported_source_ids']:
        gid = resources()['items'][str(source)]['group_id']
        if (gid != data['groups'][str(source)]
                or resources()['groups'][str(gid)]['task_ids'] != data['task_ids'][str(source)]):
            raise ValueError('剧情桥段计数来源组发生变化')
    return frozenset(data['supported_source_ids'])


@lru_cache(maxsize=1)
def supported_source_ids():
    sources = (frozenset(map(int, resources()['supported_source_ids'])) | counter_source_ids()
               | {10610001,10610004,10610007,10610010,10610013,10610016,10610019,10610022,10610028}
               | {10610033,10610050,10610052,10610053,10610054})
    return frozenset(source for source in sources if not source_blockers(source))


@lru_cache(maxsize=1)
def blocked_source_ids():
    return frozenset(int(k) for k in resources()['items']) - supported_source_ids()


@lru_cache(maxsize=None)
def source_blockers(source):
    from native_story_quick_effects import blockers
    entry = resources()['items'][str(source)]
    tasks = ([entry['branch_quest']] if entry['branch_quest'] is not None else
             resources()['groups'][str(entry['group_id'])]['task_ids'])
    result = []
    for qid in tasks:
        result.extend((qid, reason) for reason in blockers(qid))
    return tuple(result)


def validate(progress):
    if progress == {}:
        return
    if (type(progress) is not dict or not {'groups', 'quests', 'branch'} <= set(progress)
            or set(progress) - {'groups', 'quests', 'branch', 'effects', 'mail'}
            or type(progress['groups']) is not dict or type(progress['quests']) is not dict
            or type(progress['branch']) is not int or progress['branch'] not in (0, 27601, 27801)):
        raise ValueError('剧情快捷进度结构无效')
    data = resources()
    if not progress['groups'].keys() <= data['groups'].keys():
        raise ValueError('剧情快捷资格组未知')
    for gid, grant in progress['groups'].items():
        if (type(grant) is not dict or set(grant) != {'source', 'at'}
                or type(grant['source']) is not int or str(grant['source']) not in data['items']
                or data['items'][str(grant['source'])]['group_id'] != int(gid)
                or type(grant['at']) is not int or not 0 < grant['at'] < 2**31):
            raise ValueError('剧情快捷资格缺少准确道具来源')
    if not progress['quests'].keys() <= data['tasks'].keys():
        raise ValueError('剧情快捷任务来源未知')
    for qid, row in progress['quests'].items():
        if (type(row) is not dict or set(row) not in
                ({'accepted', 'level', 'career'}, {'accepted', 'finished', 'level', 'career'},
                 {'accepted', 'finished', 'committed', 'level', 'career', 'receipt'},
                 {'accepted', 'finished', 'committed', 'level', 'career', 'receipt', 'take_items'})
                or type(row['level']) is not int or not 1 <= row['level'] <= 200
                or type(row['career']) is not int or not 0 <= row['career'] < 14
                or (str(data['tasks'][qid]['group_id']) not in progress['groups']
                    and int(qid) != progress['branch'])
                or type(row['accepted']) is not int or not 0 < row['accepted'] < 2**31):
            raise ValueError('剧情快捷任务缺少有效资格或接取记录')
        if 'finished' in row and (type(row['finished']) is not int
                or not row['accepted'] <= row['finished'] < 2**31):
            raise ValueError('剧情快捷任务完成时间无效')
        if 'committed' in row and (type(row['committed']) is not int
                or not row['finished'] <= row['committed'] < 2**31
                or type(row['receipt']) is not str
                or re.fullmatch(r'[0-9a-f]{32}\.[0-9a-f]{64}', row['receipt']) is None):
            raise ValueError('剧情快捷任务缺少准确提交回执')
        expected_take = take_requirements(data['tasks'][qid], row['career'])
        if 'committed' in row and expected_take:
            settlements = row.get('take_items')
            if type(settlements) is not list or len(settlements) != len(expected_take):
                raise ValueError('剧情快捷提交缺少原回收物品结清凭据')
            for actual, required in zip(settlements, expected_take):
                if (type(actual) is not dict or set(actual) != set(required) | {'consumed', 'process_supplied'}
                        or any(type(actual[k]) is not int for k in ('template_id','required','consumed','process_supplied'))
                        or any(actual[k] != v for k, v in required.items())
                        or not 0 <= actual['consumed'] <= required['required']
                        or actual['process_supplied'] != required['required'] - actual['consumed']
                        or actual['process_supplied'] and not required['request_indices']):
                    raise ValueError('剧情快捷过程交付凭据与原目标不符')
        elif 'take_items' in row:
            raise ValueError('无原回收项的任务不能伪造过程交付凭据')
    receipts = [r['receipt'] for r in progress['quests'].values() if 'committed' in r]
    if len(receipts) != len(set(receipts)):
        raise ValueError('剧情快捷任务提交回执重复')
    for qid, row in progress['quests'].items():
        if not task_allowed(data['tasks'][qid],row['career'],row['level']):
            raise ValueError('剧情快捷任务的原职业或等级不符')
        gid = str(data['tasks'][qid]['group_id'])
        if gid in progress['groups'] and row['accepted'] < progress['groups'][gid]['at']:
            # 分支任务由原分支道具先接取，后续章节书才授予该组资格。
            if int(qid) != progress['branch']:
                raise ValueError('剧情快捷任务早于资格授予')
    if progress['branch'] and str(progress['branch']) not in progress['quests']:
        raise ValueError('剧情快捷分支没有原接取记录')
    if 'effects' in progress:
        from native_story_quick_effects import validate as validate_effects
        validate_effects(progress['effects'])
        applied = {(r['quest'], r['phase']): r['at'] for r in progress['effects']['applied']}
    else:
        applied = {}
    expected_applied = {}
    for qid, row in progress['quests'].items():
        expected_applied[int(qid), 'accept'] = row['accepted']
        if 'finished' in row:
            expected_applied[int(qid), 'complete'] = row['finished']
    if applied != expected_applied:
        raise ValueError('剧情快捷脚本阶段与任务接取/完成时刻不符')
    if 'mail' in progress:
        validate_mail(progress)


def _ordinary(state, level, now):
    from story_opening import rows
    held, done = rows(state.story_opening, level, now)
    from native_quick_events import completed_quests
    return {row.quest_id for row in held}, set(done)|set(completed_quests(state.quick_events))


def all_completed(state, level, now):
    return _ordinary(state, level, now)[1] | set(completed_ids(state.story_quick))


def _matches_career(row, career):
    wanted = resources()['career_ids'][row]
    return wanted is None or wanted == career


def task_allowed(task, career, level):
    a = task['attributes']
    return (_matches_career(a['enCareer'], career)
            and level >= int(a['nLevel'])
            and (not int(a['nMaxLevel']) or level <= int(a['nMaxLevel'])))


def _prerequisites(task, done, accepted):
    p = task['prerequisites']
    checks = []
    for key, values in p.items():
        if not values:
            continue
        if key == 'dwForwardQuestsIdArray':
            checks.append(set(values) <= done)
        elif key == 'dwAnyForwardQuestsIdArray':
            checks.append(bool(set(values) & done))
        elif key == 'dwForwardAcceptQuestsIdArray':
            checks.append(set(values) <= accepted | done)
        elif key == 'dwForwardUnAcceptQuestsIdArray':
            checks.append(not set(values) & (accepted | done))
        elif key == 'dwForwardAcceptNoCommitQuestsIdArray':
            checks.append(set(values) <= accepted and not set(values) & done)
    ready = (any(checks) if task['attributes']['bValidOr'] == 'true' else all(checks)) if checks else True
    condition = task['attributes']['otherCondition']
    if condition:
        match = re.fullmatch(r'\s*return\s+IsQuestNotAccepted\((\d+)\)\s*', condition)
        if match is None:
            raise ValueError('未接通的原任务附加条件')
        ready = ready and int(match[1]) not in accepted
    return ready


def available(state, career, level, now):
    progress = state.story_quick
    if not progress:
        return ()
    accepted, done = _ordinary(state, level, now)
    done.update(completed_ids(progress))
    accepted.update(int(qid) for qid, row in progress['quests'].items() if 'committed' not in row)
    return tuple(int(qid) for qid, task in resources()['tasks'].items()
                 if str(task['group_id']) in progress['groups'] and int(qid) not in done
                 and task_allowed(task, career, level) and _prerequisites(task, done, accepted))


def _in_region(context, actor):
    from identity_fishing_regions import contains_row, plane_eligible
    if context is None or not context.scene_ready:
        return False
    travel = context.travel
    if travel.deadline is not None or travel.terrain is None:
        return False
    if travel.location['map_id'] != 10001 or not plane_eligible(0, context.instance_id):
        return False
    sample = travel.terrain.player_sample(context.npcs.scene, actor, 10001)
    return sample is not None and contains_row(resources()['region']['derived_row'],
                                               tuple(int(v) for v in sample['position'][:2]))


def apply_rules(catalog):
    """完整保留原源字段；本地资格不是原客户端getter的服务端等价声明。"""
    current = json.loads((Path(__file__).parent/'static/gifts/item_gift_rows.json').read_bytes())['items']
    for source in sorted(supported_source_ids()):
        key = str(source)
        entry = resources()['items'][key]
        item, policy = entry['item'], entry['policy']
        if current[key] != item or len(entry['item233']) != 233:
            raise ValueError('剧情快捷原道具字段发生变化：' + key)
        if (item['use_num'] != 1 or item['batch_max'] != 1 or item['cooldown'] != 200
                or item['skill'] or item['preprocess'] or item['quest'] or item['other_batch_effect']
                or policy['binding'] != 2 or policy['expire_type'] or policy['expire_type2']):
            raise ValueError('剧情快捷源控制不符合已冻结原记录：' + key)
        grants = []
        for call in entry['item_program']:
            if call['function'] == 'AddGoods':
                tid, count, bound = call['arguments']
                if bound is not True:
                    raise ValueError('剧情后继书绑定发生变化')
                grants.append(dict(template_id=tid, count=count, bound=True, binding=2))
        rule = dict(id=item['id'], name=item['name'], min_level=item['min_level'],
                    max_level=item['max_level'], binding=2, cooldown_ms=200,
                    script=item['other_effect'], condition=item['condition'],
                    mode=MODE, story_quick=item['id'], grants=grants,
                    local_policy=resources()['local_policy']['policy'])
        if key in catalog['items']:
            raise ValueError('剧情快捷来源已有其它完整消费者：' + key)
        catalog['items'][key] = rule
        catalog['unsupported'].pop(key, None)


def prepare_item(gifts, proposed, rule):
    from native_purchase_store import PurchaseError
    entry = resources()['items'][str(rule['story_quick'])]
    if rule['story_quick'] not in supported_source_ids():
        raise PurchaseError('本章节原Buff用途尚未完整恢复，道具未消耗。')
    now = int(gifts.mall.store.wall_clock())
    if not _in_region(gifts.region_context, gifts.mall.actor):
        raise PurchaseError('请前往九华藏锋谷【2714，3614】使用道具！')
    held, done = _ordinary(proposed, gifts.role['level'], now)
    done.update(completed_ids(proposed.story_quick))
    progress = proposed.story_quick or initial()
    if entry['branch_quest'] is not None:
        branch = entry['branch_quest']
        other = 27801 if branch == 27601 else 27601
        if progress['branch'] or branch in held | done or other in held | done:
            raise PurchaseError('已经选择剧情分支，道具未消耗。')
        if 27508 not in done:
            raise PurchaseError('前一章节未完成')
        progress['branch'] = branch
        progress['quests'][str(branch)] = dict(accepted=now, level=gifts.role['level'],career=gifts.role['career'])
        proposed.story_quick = progress
        from native_story_quick_effects import prepare
        return prepare(gifts.region_context.calendar.story, proposed, branch, 'accept', now)
    gid = str(entry['group_id'])
    if gid in progress['groups']:
        raise PurchaseError('已经持有本章节永久快捷资格，道具未消耗。')
    tasks = resources()['groups'][gid]['task_ids']
    applicable = [qid for qid in tasks if _matches_career(resources()['tasks'][str(qid)]['attributes']['enCareer'],
                                                        gifts.role['career'])]
    if not applicable or set(applicable) <= done:
        raise PurchaseError('本章节已经全部完成，道具未消耗。')
    group_accepted = any(resources()['tasks'].get(str(qid), {}).get('group_id') == int(gid)
                         for qid in held)
    if not group_accepted and not set(entry['prerequisite_any']) & done:
        raise PurchaseError('当前剧情章节未接取')
    progress['groups'][gid] = dict(source=rule['story_quick'], at=now)
    proposed.story_quick = progress
    return None


def item_packets(gifts, rule, plan):
    from native_story_quick_effects import publish
    from native_system_chat import build_system_chat
    story = gifts.region_context.calendar.story
    result = publish(story, plan) if plan is not None else []
    branch = resources()['items'][str(rule['story_quick'])]['branch_quest']
    if branch is not None:
        result.extend(accept_packets(branch))
    for call in resources()['items'][str(rule['story_quick'])]['item_program']:
        if call['function'] == 'LuaSendNotice':
            result.append(build_system_chat(call['arguments'][0],server_time=int(gifts.mall.store.wall_clock())))
    result.append(story.quick.snapshot(gifts.mall.store.state))
    return result


def advance_ordinary(state, role, now):
    """只越过已真实快捷提交的节点，不制造普通任务回执或清空旁支。"""
    from story_opening import story_path, TERMINAL_STAGES
    from story_meditation_branch import FIELD as MEDITATION_FIELD
    progress = state.story_opening
    if not progress or not (state.story_quick or state.quick_events):
        return
    from native_quick_events import completed_quests
    done = completed_ids(state.story_quick)|completed_quests(state.quick_events)
    qid = progress['quest']
    if qid not in done:
        return
    path = story_path(qid, progress.get('route'), late_pool=progress.get('late_pool', False))
    following = next((n for n in path[path.index(qid)+1:] if n not in done), None)
    if following is None:
        if path[-1] in TERMINAL_STAGES:
            progress['quest'], progress['bits'] = path[-1], TERMINAL_STAGES[path[-1]]
        return
    # 当前节点专用桥段字段只在越过其已提交父时移除；保留所有独立旁支/邮件/技能记录。
    base = {'quest', 'since', 'bits', 'receipt', 'route', 'wanxiang', 'modern',
            MEDITATION_FIELD, 'skill_grants', 'meridian_mail', 'council_legacy','late_pool'}
    for key in set(progress) - base:
        del progress[key]
    progress.update(quest=following, since=now, bits=0)


def snapshot(state, career, level, now):
    from quest_protocol import AcceptedQuest
    progress = state.story_quick
    if not progress:
        return [], set(), 0, ()
    done = set(completed_ids(progress))
    ordinary_done = _ordinary(state,level,now)[1]
    held = []
    for qid, row in progress['quests'].items():
        if 'committed' in row or int(qid) in ordinary_done:
            continue
        task = resources()['tasks'][qid]
        held.append(AcceptedQuest(int(qid), task['group_id'], row['accepted'], row['accepted'],
                                  0, 1, (0,)*8, row['level'], 0, 0))
        if task['stages']:
            stage_id = int(task['stages'][0]['attributes']['nID'])
            held.append(AcceptedQuest(stage_id, 900000+task['group_id'], row['accepted'], row['accepted'],
                                      0, 1, (0,)*8, row['level'], 0, 0))
    frontier = available(state, career, level, now)
    active_groups = {resources()['tasks'][str(q)]['group_id'] for q in frontier}
    gid = next((int(k) for k, v in sorted(progress['groups'].items(), key=lambda kv:(kv[1]['at'],int(kv[0])))
                if int(k) in active_groups), 0)
    return held, done, gid, tuple(q for q in frontier if resources()['tasks'][str(q)]['group_id'] == gid)[:4]


def managed_ids(progress):
    if not progress:
        return frozenset()
    result = set()
    for qid in progress['quests']:
        result.add(int(qid))
        result.update(int(s['attributes']['nID']) for s in resources()['tasks'][qid]['stages'])
    return frozenset(result)


def deliver_reward(store, proposed, offer, quantity=1, *, source, now):
    """背包先分配；满时将未分配整份奖励存入同事务系统邮件。"""
    from native_purchase_store import PurchaseError
    store._offer(offer)
    items, guid = list(proposed.items), proposed.next_guid
    try:
        store._deliver(proposed, offer, quantity)
        return
    except PurchaseError as error:
        if str(error) != 'Bag is full':
            raise
    proposed.items, proposed.next_guid = items, guid
    progress = proposed.story_quick
    mailbox = progress.setdefault('mail', {})
    key = hashlib.sha256(f'{source}:{offer.product_id}:{offer.template_id}:{len(mailbox)}'.encode()).hexdigest()[:32]
    if key in mailbox:
        raise PurchaseError('剧情奖励邮件来源冲突')
    policy = store.policies[offer.template_id]
    remaining = offer.pack_count * quantity
    parts = []
    while remaining:
        amount = min(remaining, policy.stack_limit)
        parts.append([offer.template_id, amount, offer.flags])
        remaining -= amount
    for offset in range(0, len(parts), 14):
        chunk = parts[offset:offset+14]
        mid = hashlib.sha256(f'{key}:{offset}'.encode()).hexdigest()[:32]
        mailbox[mid] = dict(source=source, sent=now, read_at=0, items=chunk, taken=0, claimed=False)


def validate_mail(progress):
    mail = progress['mail']
    if type(mail) is not dict:
        raise ValueError('剧情奖励邮件结构无效')
    allowed_keys = {'source','sent','read_at','items','taken','claimed'}
    for key, row in mail.items():
        if (type(key) is not str or re.fullmatch('[0-9a-f]{32}', key) is None
                or type(row) is not dict or not allowed_keys <= set(row) <= allowed_keys | {'title', 'text'}
                or any(type(row.get(k)) is not str or len(row[k].encode('utf-8')) > limit
                       for k, limit in (('title', 63), ('text', 1023)) if k in row)
                or type(row['source']) is not str or re.fullmatch(r'(item|quest)\.\d+', row['source']) is None
                or type(row['sent']) is not int or not 0 < row['sent'] < 2**31
                or type(row['read_at']) is not int or row['read_at'] and not row['sent'] <= row['read_at'] < 2**31
                or type(row['items']) is not list or not 1 <= len(row['items']) <= 14
                or type(row['taken']) is not int or not 0 <= row['taken'] < 1 << len(row['items'])
                or type(row['claimed']) is not bool or row['claimed'] != (row['taken'] == (1 << len(row['items']))-1)):
            raise ValueError('剧情奖励邮件来源或领取状态无效')
        kind, source = row['source'].split('.')
        if kind == 'quest' and source not in progress['quests']:
            raise ValueError('剧情邮件缺少对应任务')
        if kind == 'item' and source not in resources()['items']:
            raise ValueError('剧情邮件缺少对应道具')
        for item in row['items']:
            if (type(item) is not list or len(item) != 3 or any(type(n) is not int for n in item)
                    or not 0 < item[0] < 2**32 or not 0 < item[1] <= 65535 or item[2] not in (0,1)):
                raise ValueError('剧情邮件附件字段无效')


def mail_rows(store):
    from native_items import NormalItem, EquipmentItem
    from native_item_lifetime import initial_fields
    for key, record in store.state.story_quick.get('mail', {}).items():
        mid = (0x76 << 48) | (int(key[:12], 16) & ~15)
        attachments = []
        for i, (tid, count, flags) in enumerate(record['items']):
            p = store.policies[tid]
            expiry, duration = initial_fields(tid, record['sent'])
            item = (NormalItem(tid, mid+i, count, i, flags=flags, expire_time=expiry, expire_duration=duration)
                    if p.kind == 'normal' else EquipmentItem(tid, mid+i, i, p.durability, flags=flags,
                                                            expire_time=expiry, expire_duration=duration))
            attachments.append(None if record['taken'] & (1 << i) else item)
        yield dict(record, id=mid, sender='剧情奖励', title=record.get('title', '章节任务奖励'),
                   text=record.get('text', '背包空间不足，原章节奖励已随本次任务提交保存，请领取附件。'),
                   expires=2**31-1, story_quick_mail=key, exact_attachments=tuple(attachments),
                   attachments=tuple((tid, count) for tid, count, flags in record['items']))


def update_mail(store, proposed, row, now, claim, slot):
    from native_purchase_store import Offer
    record = proposed.story_quick['mail'][row['story_quick_mail']]
    selected = ((1 << len(record['items']))-1 if slot is None else 1 << slot) & ~record['taken'] if claim else 0
    for i, (tid, count, flags) in enumerate(record['items']):
        if selected & (1 << i):
            offer = Offer('story.mail.' + row['story_quick_mail'], tid, count, 'points', 0, flags)
            store._offer(offer)
            store._deliver(proposed, offer, 1, mail_sent=record['sent'])
    record['taken'] |= selected
    record['claimed'] = record['taken'] == (1 << len(record['items']))-1
    record['read_at'] = record['read_at'] or max(now, record['sent'])
    return record, bool(selected)


def _item_rows(task, block, career):
    for row in task['blocks'][block]:
        if (int(row['dwItemReward']) > 0 and int(row['nItemRewardCount']) > 0
                and _matches_career(row['nCareer'], career)):
            yield row


def take_requirements(task, career):
    required = []
    seen = set()
    qid = int(task['attributes']['dwQuestID'])
    for row in _item_rows(task, 'takeItems', career):
        identity = tuple(sorted(row.items()))
        # 与普通14420原生产一致：重复的磨药石回收项只交一件。
        if qid == 14420 and identity in seen:
            continue
        seen.add(identity)
        tid, count = int(row['dwItemReward']), int(row['nItemRewardCount'])
        indices = [int(o['attributes']['requestIndex']) for o in task['objectives']
                   if o['attributes']['enumGoal'] in ('QRT_GET_ITEM', 'QRT_USE_ITEM')
                   and int(o['attributes']['dwGoalParam1']) == tid
                   and int(o['attributes']['nGoalParam2']) >= count]
        required.append(dict(template_id=tid, required=count, request_indices=indices))
    return required


def settle_take_items(store, state, task, career):
    from native_purchase_store import PurchaseError
    result = []
    for row in take_requirements(task, career):
        available_count = sum(i.count for i in store._exchange_candidates(state, row['template_id']))
        consumed = min(row['required'], available_count)
        supplied = row['required'] - consumed
        if supplied and not row['request_indices']:
            raise PurchaseError('缺少原任务回收物品：' + str(row['template_id']))
        if consumed:
            store._consume_exchange_items(state, row['template_id'], consumed)
        result.append(dict(row, consumed=consumed, process_supplied=supplied))
    return result


def _grant_items(story, state, qid, blocks, now):
    from native_purchase_store import Offer
    for block in blocks:
        for row in _item_rows(resources()['tasks'][str(qid)], block, story.quick.role['career']):
            if row['enumItemType'] == 'QUEST_REWARD_ITEM_SKILL':
                continue
            offer = Offer(f'story.quick.{qid}.{block}', int(row['dwItemReward']),
                          int(row['nItemRewardCount']), 'points', 0, int(row['bBinding'] == 'true'))
            deliver_reward(story.quick.mall.store, state, offer, source=f'quest.{qid}', now=now)


def stage_requests(task, stage):
    if (int(task['attributes']['dwQuestID']), int(stage['attributes']['nID'])) == (5456, 5651):
        # 原stage残留引用3；已实装普通story_hangzhou将唯一谈话目标投影为0。
        original = json.loads((Path(__file__).parent/'static/story_hangzhou.json').read_bytes())
        targets = original['5651']['targets']
        if (stage['request_indices'] != [3] or len(targets) != 1
                or (targets[0]['index'],targets[0]['kind'],targets[0]['target']) != (0,'QRT_NPC_TALK',10104102)
                or len(task['objectives']) != 1
                or task['objectives'][0]['attributes']['requestIndex'] != '0'
                or task['objectives'][0]['attributes']['dwGoalParam1'] != '10104102'):
            raise ValueError('5456原桥段与现有普通投影不一致')
        return (0,)
    return tuple(stage['request_indices'])


def counter_blockers(task):
    # 编译后的child runtime按桥段内ordinal计数；原索引只用于查原目标/脚本。
    if task['stages']:
        sizes = [len(task['stages']), *(len(stage_requests(task, stage)) for stage in task['stages'])]
    else:
        sizes = [len(task['objectives'])]
    return ('compiled_objectives_exceed_original_8_counters',) if any(size > 8 for size in sizes) else ()


def accept_packets(qid):
    import quest_protocol as quest
    task = resources()['tasks'][str(qid)]
    packets = [quest.build_result(quest.ACCEPT_RSP, qid, 0)]
    if task['stages']:
        packets.append(quest.build_result(quest.ACCEPT_RSP, int(task['stages'][0]['attributes']['nID']), 0))
    return packets


def complete_packets(qid):
    import quest_protocol as quest
    task = resources()['tasks'][str(qid)]
    goals = {int(o['attributes']['requestIndex']): o['attributes'] for o in task['objectives']}
    packets = []
    stages = task['stages']
    for index, stage in enumerate(stages):
        identity = int(stage['attributes']['nID'])
        if index:
            packets.append(quest.build_result(quest.ACCEPT_RSP, identity, 0))
        events = []
        for counter, request in enumerate(stage_requests(task, stage)):
            goal = goals[request]
            if goal['enumGoal'] == 'QRT_NONE':
                continue
            amount = (max(1, int(goal['nGoalParam2'])) if goal['enumGoal'] in
                      ('QRT_KILL_MONSTER','QRT_KILL_MONSTER_ASSOCIATION','QRT_GET_ITEM','QRT_USE_ITEM','QRT_TRIG_ENTITY') else 1)
            events.append((1, (identity, counter, amount, None)))
        if events:
            packets.append(quest.build_events(events))
        packets.append(quest.build_events([(2, (identity, 8))]))
        # 原桥段finishEvent编译为子任务commitEvent；只沿原成功回执派发一次。
        packets.append(quest.build_result(quest.COMMIT_RSP, identity, 0))
        packets.append(quest.build_events([(1, (qid, index, 1, None))]))
    if not stages:
        events = []
        for counter, goal in enumerate(goals.values()):
            if goal['enumGoal'] == 'QRT_NONE':
                continue
            amount = (max(1, int(goal['nGoalParam2'])) if goal['enumGoal'] in
                      ('QRT_KILL_MONSTER','QRT_KILL_MONSTER_ASSOCIATION','QRT_GET_ITEM','QRT_USE_ITEM','QRT_TRIG_ENTITY') else 1)
            events.append((1, (qid, counter, amount, None)))
        if events:
            packets.append(quest.build_events(events))
    packets.append(quest.build_events([(2, (qid, 8))]))
    packets.append(quest.build_result(quest.COMMIT_RSP, qid, 0))
    return packets


def handle(story, mid, inner):
    import quest_protocol as quest
    from actor_experience_rewards import commit_reward, ExperienceDeliveryError
    from native_purchase_store import PurchaseError, transaction_lock
    from native_system_chat import build_system_chat
    from native_story_quick_effects import prepare, publish
    if mid not in quest.REQUEST_IDS:
        return None
    quick = story.quick
    store = quick.mall.store
    if not store.state.story_quick:
        return None
    qid = int.from_bytes(inner[28:32], 'big')
    task = resources()['tasks'].get(str(qid))
    if task is None and qid in managed_ids(store.state.story_quick):
        # 父任务已由快捷链管理时，普通拆桥段入口不能再结算同一份奖励。
        rsp = {quest.ACCEPT_REQ:quest.ACCEPT_RSP,quest.COMMIT_REQ:quest.COMMIT_RSP,
               quest.CANCEL_REQ:quest.CANCEL_RSP}[mid]
        quest.decode_request(inner,quick.mall.actor)
        return [quest.build_result(rsp,qid,-1),quick.snapshot(store.state)]
    if task is None or (str(task['group_id']) not in store.state.story_quick['groups']
                        and qid != store.state.story_quick['branch']):
        return None
    rsp = {quest.ACCEPT_REQ:quest.ACCEPT_RSP, quest.COMMIT_REQ:quest.COMMIT_RSP,
           quest.CANCEL_REQ:quest.CANCEL_RSP}[mid]
    try:
        decoded_mid, decoded_qid, entry, mask = quest.decode_request(inner, quick.mall.actor)
        if decoded_mid != mid or decoded_qid != qid:
            raise PurchaseError('剧情快捷请求身份不符')
        if mid == quest.CANCEL_REQ:
            raise PurchaseError('永久快捷资格及已接取任务不能取消或重置')
        if not quick.c.scene_ready or store.state.travel['pending']:
            raise PurchaseError('请等待当前场景加载完成')
        if entry not in ((0,()),(4,()),(5,())) or mask:
            raise PurchaseError('剧情快捷入口或奖励选择不符')
        now = int(store.wall_clock())
        token = quick.nonce + '.' + hashlib.sha256(inner).hexdigest()
        with transaction_lock(store):
            store.assert_current_save()
            state = copy.deepcopy(store.state)
            progress = state.story_quick
            saved = progress['quests'].get(str(qid))
            if saved is not None and 'committed' in saved:
                return [quest.build_result(rsp,qid,-1),quick.snapshot(store.state)]
            if not task_allowed(task,quick.role['career'],quick.role['level']):
                raise PurchaseError('当前职业或等级不符合原剧情任务门槛')
            refresh = False
            if mid == quest.ACCEPT_REQ:
                if saved is not None:
                    return [quest.build_result(rsp,qid,-1),quick.snapshot(store.state)]
                if entry == (0,()) or qid not in available(state,quick.role['career'],quick.role['level'],now):
                    raise PurchaseError('请按原章节前置顺序接取快捷任务')
                progress['quests'][str(qid)] = dict(accepted=now,level=quick.role['level'],career=quick.role['career'])
                _grant_items(story,state,qid,('giveItems','giveQuestItems'),now)
                plan = prepare(story,state,qid,'accept',now)
                lifecycle = accept_packets(qid)
                quick.snapshot(state)
                store._commit(state)
                packets = []
            else:
                if saved is None:
                    raise PurchaseError('请先接取本章节快捷任务')
                if qid in _ordinary(state,quick.role['level'],now)[1]:
                    raise PurchaseError('本任务已通过普通剧情交付，不能重复结算')
                saved.update(finished=now,committed=now,receipt=token)
                settlement = settle_take_items(store,state,task,quick.role['career'])
                if settlement:
                    saved['take_items'] = settlement
                plan = prepare(story,state,qid,'complete',now)
                _grant_items(story,state,qid,('regularItemReward',),now)
                a = task['attributes']
                for field, wallet in (('nMoneyReward','bound_silver'),('nXiuweiReward','xiuwei')):
                    amount = int(a[field])
                    if amount:
                        state.wallets[wallet] = state.wallets.get(wallet,0) + amount
                if any(r['enumItemType']=='QUEST_REWARD_ITEM_SKILL' and int(r['dwItemReward'])>0
                       for r in task['blocks']['regularItemReward']):
                    from story_skill_rewards import grant
                    refresh = grant(state,qid,quick.role['career'],quick.role['level'])
                from achievement_events import record
                record(state,6,(qid,))
                amount = int(a['nExpReward'])
                maximum = int(a['nExpMaxLevel'])
                if amount and (not maximum or quick.role['level'] <= maximum):
                    import actor_experience_state
                    actor_experience_state.credit(state,quick.role,amount)
                advance_ordinary(state,quick.role,now)
                lifecycle = complete_packets(qid)
                quick.snapshot(state)
                packets = commit_reward(quick.mall,quick.role,state,'story',token,quick.c.experience)
            quick.mall._restore()
        packets = [*lifecycle, *packets]
        packets.extend(publish(story,plan))
        packets.extend(quick.mall.snapshot_packets())
        if mid == quest.COMMIT_REQ:
            import actor_experience_state
            from jingmai_protocol import build_xiuwei_sync
            packets.extend((quick.mall.money(),actor_experience_state.packet(store.state,quick.role),
                            build_xiuwei_sync(store.state.wallets.get('xiuwei',0))))
            if refresh or qid in (5421,9001):
                profile,_ = quick.c.prepare_identity_profile(store.state)
                packets.extend(quick.c.sync_shenbing_profile(profile))
                quick.c.active[1].profile = profile
        return [*packets,quick.snapshot(store.state)]
    except ExperienceDeliveryError as error:
        quick.mall._restore()
        return [quest.build_result(rsp,qid,0),quick.snapshot(store.state),
                build_system_chat(str(error),server_time=int(store.wall_clock()))]
    except (ValueError,OSError) as error:
        return [quest.build_result(rsp,qid,-1),build_system_chat(str(error),server_time=int(store.wall_clock())),
                quick.snapshot(store.state)]
