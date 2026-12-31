"""Native child queries and verified child mutations."""

import copy
import hashlib
import struct
from dataclasses import asdict, replace
from secrets import randbelow

import child_protocol
import child_lessons
import child_fashion
import child_adoption
import child_care
from native_child_catalog import TRAINING_BOOKS, common as child_common, index as child_table, training_cap
from native_items import NormalItem
from native_purchase_store import MAX_RECEIPTS, Offer, PurchaseError, transaction_lock
from native_system_chat import build_system_chat


POCKET_MONEY = 1090114
TOUR_INVITATION = 1090111
TOY = 1090113
FACE_RESET_PILL = 150400
TRUST_POWER = 10
TRUST_GAIN = 20
TOY_TRUST_GAIN = 10
TRUST_FULL_NOTICE = '师妹信任度已达到上限，无法再增加'
TOUR_LIMIT_GROUP = 3
TOUR_LIMIT_NOTICE = '本周师妹额外游历次数已达21次，无法再外出游历'
TOY_LIMIT_GROUP = 4
TOY_LIMIT_NOTICE = '本周的师妹信任度玩具赠送次数已达5次，无法再赠送'
TRAINING_GRADUATION_NOTICE = '待师妹出师后方可赠送'


def _count_weekly_gift(child, group, now, limit_notice):
    rule = child_table('limits')[group]
    limit = int(rule['m_iDailyLimit'])
    records = child['limits']
    record = next((r for r in records if r[2] == group), None)
    if record is None:
        if len(records) >= 20:
            raise PurchaseError('师妹的限次记录已经满了')
        record = [now, 0, group]
        records.append(record)
    elif child_care.week(now) > child_care.week(record[0]):
        record[:2] = [now, 0]
    if record[1] >= limit:
        raise PurchaseError(limit_notice)
    record[1] += 1


class NativeChildren:
    def __init__(self, mall, role, emit, *, prepare_profile=None, post_commit=None, world=None):
        self.mall, self.actor, self.emit = mall, role['actor_id'], emit
        self.role = role
        self.prepare_profile, self.post_commit = prepare_profile, post_commit
        self.lock = transaction_lock(mall.store)
        self.lesson_retry_at = 0
        self.quest_retry_at = 0
        self.care_retry_at = 0
        self._background_pending = None
        self.combined_combat_requests = {}
        self.combined_combat_ready_at = 0
        self.combined_combat_stage = None
        self.world = world

    def adoption_available(self):
        try:
            child_adoption.next_slot(self.mall.store.state.children, self.role['level'])
        except PurchaseError:
            return False
        return True

    def _adopt(self, command, inner):
        from achievement_events import record
        store = self.mall.store
        token = 'child.adopt.' + hashlib.sha256(inner).hexdigest()
        with self.lock:
            try:
                self._current_save()
                if token in store.state.receipts:
                    return [*self.mall.snapshot_packets(), self.initial(), child_protocol.build_adopt(0)]
                if not self._name_available(command['name']):
                    raise PurchaseError('师妹名称不可用。')
                proposed = copy.deepcopy(store.state)
                proposed.children['unlocked'] = max(int(proposed.children.get('unlocked', 3)), 3)
                slot = child_adoption.next_slot(proposed.children, self.role['level'])
                if len(store.state.receipts) >= MAX_RECEIPTS:
                    raise PurchaseError('师妹领养记录已满。')
                now = int(store.wall_clock())
                rid = randbelow(2**63 - 1) + 1
                while any(row['rid'] == rid for row in proposed.children['children']):
                    rid = randbelow(2**63 - 1) + 1
                child = child_adoption.new_child(command, slot=slot, rid=rid, now=now, career=self.role['career'])
                cfg = child_common()
                proposed.children['children'].append(child)
                child['flavor'] = child_care.new_flavor(now)
                proposed.children.setdefault('care_updated', {})[str(rid)] = child_care.daily_boundary(now)
                record(proposed, 264)
                marker = Offer(f'child.adopt.{rid}', int(cfg['iAdoptItemId']), 1, 'points', 0)
                proposed.receipts[token] = dict(lines=[dict(asdict(marker), quantity=1)])
                full = child_protocol.build_full(child_fashion.project(proposed, store.wall_clock()))
                store._commit(proposed)
            except (PurchaseError, OSError) as error:
                message = '师妹领养暂时无法保存。' if isinstance(error, OSError) else str(error)
                self.emit('child_adoption_rejected', actor=self.actor, reason=message)
                return [child_protocol.build_adopt(-120008), build_system_chat(message, server_time=int(store.wall_clock()))]
            self.mall._restore()
            self.emit('child_adopted', actor=self.actor, index=slot, rid=rid)
            return [*self.mall.snapshot_packets(), full, child_protocol.build_adopt(0)]

    def initial(self):
        return child_protocol.build_full(child_fashion.project(self.mall.store.state, self.mall.store.wall_clock()))

    def _single(self, row, *, now=None):
        store = self.mall.store
        return child_protocol.build_single(0, child_fashion.project_child(
            row, store.state.fashion_owned, store.wall_clock() if now is None else now))

    def _abandon(self, command, inner):
        from achievement_events import record
        store = self.mall.store
        token = 'child.abandon.' + hashlib.sha256(inner).hexdigest()
        with self.lock:
            try:
                self._current_save()
                if token in store.state.receipts:
                    return [self.initial(), child_protocol.build_abandon(0)]
                row = self._row(command['index'])
                if row is None:
                    raise PurchaseError('该师妹未领养。')
                now = int(store.wall_clock())
                last = store.state.children['last_abandon']
                if last and now < last + int(child_common()['iAbandonMinTime']):
                    raise PurchaseError('两次放弃师妹需间隔48小时。')
                if len(store.state.receipts) >= MAX_RECEIPTS:
                    raise PurchaseError('师妹操作记录已满。')
                proposed = copy.deepcopy(store.state)
                children = proposed.children
                children['children'] = [r for r in children['children'] if r['rid'] != row['rid']]
                children['last_abandon'] = now
                if children['practice'] == row['index']:
                    children['practice'] = 0
                for page in children['skills']['pages']:
                    if page['practice'] == row['index']:
                        page['practice'] = 0
                    for entry in page['children']:
                        if entry['index'] == row['index']:
                            entry.update(index=0, combine=[0, 0], passive=[0] * 5)
                for key in ('lesson_progress', 'tour_progress', 'pending_chats', 'care_updated'):
                    if key in children:
                        children[key].pop(str(row['rid']), None)
                        if not children[key]:
                            del children[key]
                for card in children['cards']['entries']:
                    card['sources'] = [source for source in card['sources'] if source[0] != row['index']]
                profile = None
                if self.prepare_profile is not None:
                    profile, proposed.powers = self.prepare_profile(proposed)
                marker = Offer(f'child.abandon.{row["rid"]}', int(child_common()['iAdoptItemId']), 1, 'points', 0)
                proposed.receipts[token] = dict(lines=[dict(asdict(marker), quantity=1)])
                record(proposed, 266)
                packet = child_protocol.build_full(child_fashion.project(proposed, store.wall_clock()))
                store._commit(proposed)
            except (PurchaseError, OSError) as error:
                self.emit('child_abandon_rejected', actor=self.actor, reason=str(error))
                return [child_protocol.build_abandon(-120008), build_system_chat(str(error), server_time=int(store.wall_clock()))]
            self.mall._restore()
            return [packet, child_protocol.build_abandon(0),
                    *(self.post_commit(profile) if profile is not None and self.post_commit is not None else ())]

    def _current_save(self):
        store = self.mall.store
        try:
            raw = store.path.read_bytes()
        except FileNotFoundError:
            current = None
        else:
            current = hashlib.sha256(raw).hexdigest()
        if current != store.persisted_sha256:
            raise PurchaseError('角色存档已在其他会话更新，请重新登录后操作师妹')

    def poll_care(self, *, action=None):
        store = self.mall.store
        prepared = None
        if action is None:
            now = int(store.wall_clock())
        else:
            from native_children_background_action import wall_at, retry, prepare, commit, complete
            now = int(wall_at(action))
            prepared = retry(self, action, 'care')
        if store.mono_clock() < self.care_retry_at or not child_care.due(store.state.children, now):
            return [] if action is None else ([], None)
        with self.lock:
            try:
                self._current_save()
                if prepared is None:
                    proposed = copy.deepcopy(store.state)
                    changed = child_care.settle(proposed.children, now)
                    profile = None
                    if self.prepare_profile and any(row['index'] == proposed.children['practice'] and before != after
                                                    for row, before, after in changed):
                        profile, proposed.powers = self.prepare_profile(proposed)
                    if action is not None:
                        prepared = prepare(self, action, 'care', proposed, changed, now, profile)
                else:
                    proposed, changed = copy.deepcopy((prepared.proposal, prepared.result))
                    profile = prepared.profile
                if action is None:
                    store._commit(proposed)
                else:
                    committed, change = commit(prepared, action)
            except (PurchaseError, OSError) as error:
                if action is not None:
                    if isinstance(error, OSError):
                        raise
                    self._background_pending = None
                self.care_retry_at = store.mono_clock() + 5
                self.emit('child_care_settlement_rejected', actor=self.actor, reason=str(error))
                return [] if action is None else ([], None)
            self.mall._restore()
            packets = [self._single(row, now=now if action is not None else None) for row, _, _ in changed]
            packets.extend(child_protocol.build_power_change(row['index'], TRUST_POWER, before, after)
                           for row, before, after in changed if before != after)
            if profile is not None and self.post_commit is not None:
                packets.extend(self.post_commit(profile) if action is None else change.install(action))
            return packets if action is None else (packets, complete(prepared, action, packets, committed, change))

    def _name_available(self, name, *, exclude=None):
        return bool(name.strip()) and all(
            row['name'] != name or row['index'] == exclude
            for row in self.mall.store.state.children['children'])

    def _adventure(self, mid, command, inner):
        import child_adventures as adventures
        store = self.mall.store
        index = command.get('index', 0)
        token = 'child.adventure.' + hashlib.sha256(inner).hexdigest()
        def reply(result, state):
            child = next((r for r in state['children'] if r['index'] == index), None)
            journey = state.get('tour_progress', {}).get(str(child['rid']), {}) if child else {}
            tree, node = journey.get('tree', 0), journey.get('node', 0)
            if mid == child_protocol.TREE_INFO_REQ:
                return child_protocol.build_tree_info(index, journey.get('active', 0), tree, node)
            if mid == child_protocol.TREE_GROUP_REQ:
                return child_protocol.build_tree_group(result, index, command['group'], tree, node)
            if mid == child_protocol.TREE_SELECT_REQ:
                return child_protocol.build_tree_select(result, index, command['tree'], command['node'], command['choice'], tree, node)
            if mid == child_protocol.TREE_AUTO_REQ:
                return child_protocol.build_tree_auto(result, index, journey)
            if mid == child_protocol.CHAT_REQ:
                return child_protocol.build_chat(index, state.get('pending_chats', {}).get(str(child['rid']), 0) if child else 0)
            if mid == child_protocol.CHAT_OPTION_REQ:
                return child_protocol.build_chat_option(result, index, command['chat'], command['option'])
            if mid == child_protocol.CARD_COLLECT_REQ:
                return child_protocol.build_card_collect(result)
            if mid == child_protocol.TREND_REQ:
                return child_protocol.response(child_protocol.TREND_RSP, struct.pack('>3i', result, index, command['trend']))
            quest = child['quest'] if child else dict(updated=0, entries=[], exclusive_count=0)
            return child_protocol.build_quest(result, index, quest)
        with self.lock:
            try:
                self._current_save()
                if mid != child_protocol.CARD_COLLECT_REQ and self._row(index) is None:
                    raise PurchaseError('该师妹未领养。')
                current = self._row(index)
                journey = store.state.children.get('tour_progress', {}).get(str(current['rid']), {}) if current else {}
                graduation = (mid == child_protocol.TREE_INFO_REQ and current['growth'][0] == 2
                              and not journey.get('active') and 6004 not in journey.get('completed', ()))
                receipt = store.state.receipts.get(token)
                if receipt is not None:
                    expected = 'child.adventure.' + str(current['rid'] if current else 0)
                    if store._receipt_lines(receipt)[0]['product_id'] != expected:
                        raise PurchaseError('原师妹请求已属于其他师妹。')
                if (mid in (child_protocol.TREE_INFO_REQ, child_protocol.CHAT_REQ) and not graduation) or receipt is not None:
                    return [reply(0, store.state.children), self.initial()]
                if mid == child_protocol.TREND_REQ:
                    if command['trend'] not in child_table('trends'):
                        raise PurchaseError('师妹培养方向无效。')
                    if str(current['rid']) in store.state.children.get('lesson_progress', {}) or current['tour'][1]:
                        raise PurchaseError('课程或游历完成后可调整培养方向。')
                    if current['trend'] == command['trend']:
                        return [reply(0, store.state.children), self.initial()]
                if len(store.state.receipts) >= MAX_RECEIPTS:
                    raise PurchaseError('师妹操作记录已满。')
                proposed = copy.deepcopy(store.state)
                child = next((r for r in proposed.children['children'] if r['index'] == index), None)
                if graduation:
                    adventures.start(store, proposed, child, 6, self.role['career'])
                elif mid == child_protocol.TREE_GROUP_REQ:
                    adventures.start(store, proposed, child, command['group'], self.role['career'])
                elif mid == child_protocol.TREE_SELECT_REQ:
                    adventures.select(store, proposed, child, command, self.role['career'])
                elif mid == child_protocol.TREE_AUTO_REQ:
                    adventures.auto_select(store, proposed, child, self.role['career'])
                elif mid == child_protocol.CHAT_OPTION_REQ:
                    adventures.answer_chat(proposed, child, command['chat'], command['option'])
                elif mid == child_protocol.CARD_COLLECT_REQ:
                    adventures.collect_cards(store, proposed, command['count'])
                elif mid == child_protocol.TREND_REQ:
                    child['trend'] = command['trend']
                    child['trend_changed'] = int(store.wall_clock())
                else:
                    adventures.accept_quests(child, command['quests'], int(store.wall_clock()), proposed.children)
                marker = Offer('child.adventure.' + str(child['rid'] if child else 0), int(child_common()['iAdoptItemId']), 1, 'points', 0)
                proposed.receipts[token] = dict(lines=[dict(asdict(marker), quantity=1)])
                packet = reply(0, proposed.children)
                full = child_protocol.build_full(child_fashion.project(proposed, store.wall_clock()))
                profile = None
                if self.prepare_profile is not None:
                    profile, proposed.powers = self.prepare_profile(proposed)
                store._commit(proposed)
            except (PurchaseError, OSError) as error:
                self.emit('child_adventure_rejected', actor=self.actor, reason=str(error))
                return [reply(-120008, store.state.children), build_system_chat(str(error), server_time=int(store.wall_clock()))]
            self.mall._restore()
            notifications = []
            if child:
                chat = proposed.children.get('pending_chats', {}).get(str(child['rid']), 0)
                if chat or mid == child_protocol.CHAT_OPTION_REQ:
                    notifications.append(child_protocol.build_chat(index, chat, notify=True))
            elif mid == child_protocol.CARD_COLLECT_REQ:
                notifications.append(child_protocol.build_card_collect(proposed.children['cards']['collect_value'], notify=True))
            return [*self.mall.snapshot_packets(), packet, full,
                    *notifications,
                    *(self.post_commit(profile) if profile is not None and self.post_commit is not None else ())]

    def poll_quests(self, *, action=None):
        import child_adventures as adventures
        store = self.mall.store
        prepared = None
        reward_store = store
        if action is None:
            now = int(store.wall_clock())
        else:
            from native_children_background_action import wall_at, retry, prepare, commit, complete, preparation_store
            now = int(wall_at(action))
            prepared = retry(self, action, 'quests')
            reward_store = preparation_store(store, action)
        if not any(not entry[3] for child in store.state.children['children'] for entry in child['quest']['entries']):
            return [] if action is None else ([], None)
        if store.mono_clock() < self.quest_retry_at:
            return [] if action is None else ([], None)
        due = []
        for child in store.state.children['children']:
            deadline = child['quest']['updated']
            for entry in child['quest']['entries']:
                deadline += int(child_table('quests')[entry[0]]['nQuestTime'])
                if not entry[3] and now >= deadline:
                    due.append(child['rid'])
                    break
        if not due:
            return [] if action is None else ([], None)
        with self.lock:
            try:
                self._current_save()
                if prepared is None:
                    proposed = copy.deepcopy(store.state)
                    changed = [row for row in proposed.children['children'] if row['rid'] in due]
                    for child in changed:
                        adventures.settle_quests(reward_store, proposed, child, now)
                    packets = [self._single(row, now=now if action is not None else None) for row in changed]
                    if action is not None:
                        prepared = prepare(self, action, 'quests', proposed, packets, now)
                else:
                    proposed, packets = copy.deepcopy((prepared.proposal, prepared.result))
                if action is None:
                    store._commit(proposed)
                else:
                    committed, change = commit(prepared, action)
            except (PurchaseError, OSError) as error:
                if action is not None:
                    if isinstance(error, OSError):
                        raise
                    self._background_pending = None
                self.quest_retry_at = store.mono_clock() + 5
                self.emit('child_quest_settlement_rejected', actor=self.actor, reason=str(error))
                return [] if action is None else ([], None)
            self.mall._restore()
            replies = [*self.mall.snapshot_packets(), *packets]
            return replies if action is None else (replies, complete(prepared, action, replies, committed, change))

    def _row(self, index):
        return next((row for row in self.mall.store.state.children['children']
                     if row['index'] == index), None)

    def _rename(self, index, name, inner):
        with self.lock:
            self._current_save()
            row = self._row(index)
            if row is None:
                raise PurchaseError('unknown child index: ' + str(index))
            store = self.mall.store
            token = 'child.rename.' + hashlib.sha256(inner).hexdigest()
            replay = store.state.receipts.get(token)
            if replay is not None:
                marker, = store._receipt_lines(replay)
                if marker['product_id'] != f'child.rename.{row["rid"]}':
                    raise PurchaseError('原改名请求已属于其他师妹。')
                return
            if len(store.state.receipts) >= MAX_RECEIPTS:
                raise PurchaseError('师妹操作记录已满。')
            if not self._name_available(name, exclude=index):
                raise PurchaseError('师妹名称不可用')
            proposed = copy.deepcopy(store.state)
            changed = name != row['name']
            if changed:
                if store.state.wallets.get('bound_silver', 0) < 1000:
                    raise PurchaseError('师妹改名需要1000绑银')
                available = sum(item.count for item in store._exchange_candidates(store.state, 10101077))
                if available < 1:
                    raise PurchaseError('师妹改名需要青梅·易名帖1个')
                store._consume_exchange_items(proposed, 10101077, 1)
                proposed.wallets['bound_silver'] -= 1000
                target = next(item for item in proposed.children['children']
                              if item['rid'] == row['rid'])
                target['name'] = name
            marker = Offer(f'child.rename.{row["rid"]}', 10101077, 1, 'points', 0)
            proposed.receipts[token] = dict(lines=[dict(asdict(marker), quantity=1)])
            store._commit(proposed)
            if changed:
                self.mall._restore()
                self.emit('child_name_changed', actor=self.actor, index=index)

    def _set_owner_nickname(self, index, nickname, inner):
        if not nickname.strip():
            raise PurchaseError('师妹称呼不可为空')
        child_protocol._text(nickname)
        with self.lock:
            self._current_save()
            store = self.mall.store
            row = self._row(index)
            if row is None:
                raise PurchaseError('该师妹未领养。')
            token = 'child.nickname.' + hashlib.sha256(inner).hexdigest()
            replay = store.state.receipts.get(token)
            if replay is not None:
                marker, = store._receipt_lines(replay)
                if marker['product_id'] != f'child.nickname.{row["rid"]}':
                    raise PurchaseError('原称呼请求已属于其他师妹。')
                return
            if len(store.state.receipts) >= MAX_RECEIPTS:
                raise PurchaseError('师妹操作记录已满。')
            proposed = copy.deepcopy(store.state)
            target = next(item for item in proposed.children['children']
                          if item['rid'] == row['rid'])
            target['nickname'] = nickname
            marker = Offer(f'child.nickname.{row["rid"]}',
                           int(child_common()['iAdoptItemId']), 1, 'points', 0)
            proposed.receipts[token] = dict(lines=[dict(asdict(marker), quantity=1)])
            store._commit(proposed)
            self.mall._restore()
            self.emit('child_owner_nickname_changed', actor=self.actor, index=index)

    def _check_name(self, name):
        return child_protocol.build_check_name(
            0 if self._name_available(name) else -120008, name)

    def _schedule_lessons(self, row, command, inner):
        store = self.mall.store
        index = row['index']
        with self.lock:
            try:
                selection = child_lessons.validate_selection(command)
                self._current_save()
                row = self._row(index)
                rid = str(row['rid'])
                marker_id = 'child.lesson.' + rid
                token = 'child.lesson.' + hashlib.sha256(inner).hexdigest()
                replay = store.state.receipts.get(token)
                if replay is not None:
                    if store._receipt_lines(replay)[0]['product_id'] != marker_id:
                        raise PurchaseError('原排课对象已变更。')
                    return [*self.mall.snapshot_packets(), child_protocol.build_lesson(0, index, row['lesson'])]
                now = int(store.wall_clock())
                duration, interval = child_lessons.timing()
                if rid in store.state.children.get('lesson_progress', {}) or (
                        row['lesson']['start'] > 0 and now <= row['lesson']['start'] + 5 * interval + duration):
                    raise PurchaseError('师妹正在上课。')
                if len(store.state.receipts) >= MAX_RECEIPTS:
                    raise PurchaseError('师妹排课记录已满。')
                schedule, costs = child_lessons.plan(row, command, selection, now, randbelow)
                proposed = copy.deepcopy(store.state)
                target = next(child for child in proposed.children['children'] if child['rid'] == row['rid'])
                for item, count in costs.items():
                    store._consume_exchange_items(proposed, item, count)
                target['lesson'] = schedule
                target['growth'][2] -= 1
                target['growth'][3] -= 1
                proposed.children.setdefault('lesson_progress', {})[rid] = 0
                marker = Offer(marker_id, next(iter(costs), 1090135), 1, 'points', 0)
                proposed.receipts[token] = dict(lines=[dict(asdict(marker), quantity=1)])
                from achievement_events import record
                masters = sum(bool(lesson.master_item) for group in selection.values() for lesson in group)
                if masters:
                    record(proposed, 269, amount=masters)
                store._commit(proposed)
            except (PurchaseError, OSError) as error:
                message = '师妹排课暂时无法保存。' if isinstance(error, OSError) else str(error)
                if message == 'Insufficient exchange items':
                    message = '缺少名师帖，无法请名师上课。'
                self.emit('child_lesson_rejected', actor=self.actor, index=index, reason=message)
                return [child_protocol.build_lesson(-120008, index, row['lesson']),
                        build_system_chat(message, server_time=int(store.wall_clock()))]
            self.mall._restore()
            self.emit('child_lesson_scheduled', actor=self.actor, index=index, costs=dict(costs))
            return [*self.mall.snapshot_packets(), child_protocol.build_lesson(0, index, schedule),
                    self._single(target)]

    def poll_lessons(self, *, action=None):
        store = self.mall.store
        prepared = None
        reward_store = store
        if action is not None:
            from native_children_background_action import wall_at, retry, prepare, commit, complete, preparation_store
            prepared = retry(self, action, 'lessons')
            reward_store = preparation_store(store, action)
        with self.lock:
            care_packets = self.poll_care() if action is None else []
            if not store.state.children.get('lesson_progress') or store.mono_clock() < self.lesson_retry_at:
                return care_packets if action is None else ([], None)
            care_now = int(store.wall_clock()) if action is None else int(wall_at(action))
            if child_care.due(store.state.children, care_now):
                return care_packets if action is None else ([], None)
            before = store.state
            progress = before.children.get('lesson_progress', {})
            now = int(store.wall_clock()) if action is None else int(wall_at(action))
            due = {row['rid']:slots for row in before.children['children']
                   if str(row['rid']) in progress and
                   (slots := child_lessons.due_slots(row, now)) > progress[str(row['rid'])]}
            if not due:
                return care_packets if action is None else ([], None)
            try:
                self._current_save()
                if prepared is None:
                    proposed = copy.deepcopy(before)
                    changed = []
                    cursor = proposed.children['lesson_progress']
                    for row in proposed.children['children']:
                        if row['rid'] not in due:
                            continue
                        rid = str(row['rid'])
                        end = due[row['rid']]
                        courses = row['lesson']['cy'] + row['lesson']['wy']
                        for result in courses[cursor[rid]:end]:
                            fatigue = row['powers'][child_lessons.FATIGUE][0]
                            child_lessons.apply_result(row, result, self.role['career'])
                            from achievement_events import record
                            record(proposed, 271, (result['id'],))
                            if fatigue < row['powers'][child_lessons.FATIGUE][0] == int(
                                    child_table('powers')[child_lessons.FATIGUE + 1]['iUpperBound']):
                                record(proposed, 272)
                        if end == len(courses):
                            row['tour'][0] += int(child_common()['iDailyTourCount'])
                            row['growth'][1] += 1
                            row['powers'][TRUST_POWER][0] = min(int(child_table('powers')[TRUST_POWER + 1]['iUpperBound']),
                                row['powers'][TRUST_POWER][0] + int(child_common()['iLessonEndQingmi']))
                            import child_adventures
                            if rid not in proposed.children.get('pending_chats', {}):
                                chat = next(rule for rule in child_table('chats').values()
                                            if rule.get('m_iGroupId') == child_common()['iLessonEndChatId']
                                            and child_adventures.condition(rule.get('m_sCondition', ''), row, {}))
                                proposed.children.setdefault('pending_chats', {})[rid] = int(chat['m_iChatId'])
                            if row['growth'][1] >= int(child_common()['iGrowthDay']):
                                row['growth'][0] = 2
                                row['growth'][2:] = [0, 0]
                                record(proposed, 265)
                                if not row['tour'][1]:
                                    import child_adventures
                                    child_adventures.start(reward_store, proposed, row, 6, self.role['career'])
                            else:
                                row['growth'][2:] = [max(1, value) for value in row['growth'][2:]]
                            del cursor[rid]
                        else:
                            cursor[rid] = end
                        changed.append(row)
                    if not cursor:
                        del proposed.children['lesson_progress']
                    profile = None
                    if self.prepare_profile and any(row['index'] == proposed.children['practice'] for row in changed):
                        profile, proposed.powers = self.prepare_profile(proposed)
                    if action is not None:
                        prepared = prepare(self, action, 'lessons', proposed, changed, now, profile)
                else:
                    proposed, changed = copy.deepcopy((prepared.proposal, prepared.result))
                    profile = prepared.profile
                if action is None:
                    store._commit(proposed)
                else:
                    committed, change = commit(prepared, action)
            except (PurchaseError, OSError) as error:
                if action is not None:
                    if isinstance(error, OSError):
                        raise
                    self._background_pending = None
                self.lesson_retry_at = store.mono_clock() + 1
                self.emit('child_lesson_settlement_failed', actor=self.actor, reason=str(error))
                return care_packets if action is None else ([], None)
            self.mall._restore()
            self.emit('child_lesson_settled', actor=self.actor, count=len(changed))
            replies = [*care_packets, *(self._single(row, now=now if action is not None else None) for row in changed)]
            for row in changed:
                chat = proposed.children.get('pending_chats', {}).get(str(row['rid']))
                if chat:
                    replies.append(child_protocol.build_chat(row['index'], chat, notify=True))
                journey = proposed.children.get('tour_progress', {}).get(str(row['rid']))
                if journey and journey['tree'] == 6004:
                    replies.append(child_protocol.build_tree_info(row['index'], journey['active'], journey['tree'], journey['node']))
            if profile is not None and self.post_commit is not None:
                replies.extend(self.post_commit(profile) if action is None else change.install(action))
            return replies if action is None else (replies, complete(prepared, action, replies, committed, change))

    def _reset_model(self, command, inner):
        index = command['index']
        store = self.mall.store
        token = 'child.face.' + hashlib.sha256(inner).hexdigest()
        with self.lock:
            try:
                store.assert_current_save()
                row = self._row(index)
                if row is None:
                    raise PurchaseError('选择的师妹不存在。')
                current = bytes.fromhex(row['model'])
                model = command['model']
                if command['item'] != FACE_RESET_PILL or model[:4] != current[:4]:
                    raise PurchaseError('请选择青梅·洗颜丸，并保留师妹的原体型。')
                marker_id = f"child.face.{row['rid']}"
                receipt = store.state.receipts.get(token)
                if receipt is not None:
                    if store._receipt_lines(receipt)[0]['product_id'] != marker_id:
                        raise PurchaseError('原捏脸对象已变更。')
                    return [*self.mall.snapshot_packets(), child_protocol.build_model_sync(row),
                            child_protocol.build_reset_model(index, 0)]
                if len(store.state.receipts) >= MAX_RECEIPTS:
                    raise PurchaseError('道具使用记录已满。')
                proposed = copy.deepcopy(store.state)
                store._consume_exchange_items(proposed, FACE_RESET_PILL, 1)
                target = next(child for child in proposed.children['children'] if child['index'] == index)
                target['model'] = model.hex()
                marker = Offer(marker_id, FACE_RESET_PILL, 1, 'points', 0)
                proposed.receipts[token] = dict(lines=[dict(asdict(marker), quantity=1)])
                store._commit(proposed)
            except (ValueError, OSError) as error:
                message = '师妹捏脸暂时无法保存。' if isinstance(error, OSError) else str(error)
                if message == 'Insufficient exchange items':
                    message = '背包中没有青梅·洗颜丸。'
                self.emit('child_face_reset_rejected', actor=self.actor, index=index, reason=message)
                return [child_protocol.build_reset_model(index, -120008),
                        build_system_chat(message, server_time=int(store.wall_clock()))]
            self.mall._restore()
            self.emit('child_face_reset', actor=self.actor, index=index)
            return [*self.mall.snapshot_packets(), child_protocol.build_model_sync(target),
                    child_protocol.build_reset_model(index, 0)]

    def _raised_packets(self, index, container, position, template, child, previous, current):
        if template == TOUR_INVITATION:
            changes = [child_protocol.build_tour_change(index, previous, current)]
        elif training := TRAINING_BOOKS.get(template):
            group, slot, _ = training
            changes = ([child_protocol.build_power_change(index, slot, previous, current)]
                       if group == 2 else [])
        else:
            changes = [child_protocol.build_power_change(index, TRUST_POWER, previous, current)]
        return [*self.mall.snapshot_packets(), self._single(child), *changes,
                child_protocol.build_raise(0, index, container, position, template)]

    def _raise_gift(self, command, inner):
        index, container, position = command['index'], command['container'], command['position']
        store = self.mall.store
        token = 'child.raise.' + hashlib.sha256(inner).hexdigest()
        template = 0
        profile = None
        notice = None
        with self.lock:
            try:
                store.assert_current_save()
                child = self._row(index)
                if child is None or container != 2:
                    raise PurchaseError('选择的师妹或背包位置无效')
                replay = store.state.receipts.get(token)
                if replay is not None:
                    marker = store._receipt_lines(replay)[0]
                    template = marker['template_id']
                    product = marker['product_id'].split('.')
                    if product[2] == 'v2' and product[3] != str(child['rid']):
                        raise PurchaseError('原师妹赠礼请求已属于其他师妹。')
                    proposed = copy.deepcopy(store.state)
                    care_changes = child_care.settle(proposed.children, int(store.wall_clock()))
                    target = next(row for row in proposed.children['children'] if row['rid'] == child['rid'])
                    if training := TRAINING_BOOKS.get(template):
                        group, slot, _ = training
                        current = target['prime'][slot] if group == 1 else target['powers'][slot][0]
                    else:
                        current = target['tour'][0] if template == TOUR_INVITATION else target['powers'][TRUST_POWER][0]
                    if proposed.children != store.state.children:
                        if self.prepare_profile is not None and any(
                                row['index'] == proposed.children['practice'] and before != after
                                for row, before, after in care_changes):
                            profile, proposed.powers = self.prepare_profile(proposed)
                        store._commit(proposed)
                        self.mall._restore()
                        care_packets = [self._single(row) for row, _, _ in care_changes
                                        if row['rid'] != target['rid']]
                        care_packets.extend(child_protocol.build_power_change(
                            row['index'], TRUST_POWER, before, after)
                            for row, before, after in care_changes if before != after)
                        return [*self._raised_packets(index, container, position, template,
                                                      target, current, current),
                                *care_packets,
                                *(self.post_commit(profile) if profile is not None and
                                  self.post_commit is not None else ())]
                    return self._raised_packets(index, container, position, template, target, current, current)
                item = next((i for i in store.state.items if i.position == position), None)
                if type(item) is not NormalItem or item.container != container or item.subtype != 0:
                    raise PurchaseError('背包中没有选择的礼物')
                template = item.template_id
                now = int(store.wall_clock())
                if item.expire_time and item.expire_time <= now:
                    raise PurchaseError('该师妹礼物已到期')
                training = TRAINING_BOOKS.get(template)
                if training is None and template not in (POCKET_MONEY, TOUR_INVITATION, TOY):
                    raise PurchaseError('该师妹礼物的使用规则尚未验证')
                if len(store.state.receipts) >= MAX_RECEIPTS:
                    raise PurchaseError('师妹赠送记录已满')
                proposed = copy.deepcopy(store.state)
                care_changes = child_care.settle(proposed.children, now)
                target = next(row for row in proposed.children['children'] if row['index'] == index)
                if training is not None:
                    group, slot, name = training
                    if child['growth'][0] != 2:
                        notice = TRAINING_GRADUATION_NOTICE
                        raise PurchaseError(notice)
                    previous = child['prime'][slot] if group == 1 else child['powers'][slot][0]
                    upper = training_cap(self.role['career'], child, group, slot)
                    if previous >= upper:
                        notice = f'师妹{name}已达到上限，无法再增加'
                        raise PurchaseError(notice)
                    kind = '属性' if group == 1 else '才艺'
                    limit = child_table('limits')[group]['m_iDailyLimit']
                    notice = f'本周师妹的{kind}书赠送次数已达{limit}次，无法再赠送'
                    _count_weekly_gift(target, group, now, notice)
                    current = min(previous + 25, upper)
                    if group == 1:
                        target['prime'][slot] = current
                    else:
                        target['powers'][slot][0] = current
                    from achievement_events import record
                    record(proposed, 278)
                    message = f'师妹增加{name}属性{current - previous}'
                elif template == TOUR_INVITATION:
                    _count_weekly_gift(target, TOUR_LIMIT_GROUP, now, TOUR_LIMIT_NOTICE)
                    previous = target['tour'][0]
                    current = previous + 1
                    target['tour'][0] = current
                    message = '师妹增加游历次数+1'
                else:
                    previous, upper = target['powers'][TRUST_POWER]
                    if previous >= upper:
                        raise PurchaseError(TRUST_FULL_NOTICE)
                    gain = TRUST_GAIN
                    if template == TOY:
                        _count_weekly_gift(target, TOY_LIMIT_GROUP, now, TOY_LIMIT_NOTICE)
                        gain = TOY_TRUST_GAIN
                    current = min(previous + gain, upper)
                    target['powers'][TRUST_POWER][0] = current
                    message = f'师妹的信任度增加{current - previous}'
                proposed.items.remove(item)
                if item.count > 1:
                    proposed.items.append(replace(item, count=item.count - 1))
                marker = Offer(f'child.raise.v2.{target["rid"]}.{template}', template, 1, 'points', 0, item.flags)
                proposed.receipts[token] = dict(lines=[dict(asdict(marker), quantity=1)])
                if self.prepare_profile is not None and (
                        (template != TOUR_INVITATION and proposed.children['practice'] == index) or any(
                            row['index'] == proposed.children['practice'] and before != after
                            for row, before, after in care_changes)):
                    profile, proposed.powers = self.prepare_profile(proposed)
                store._commit(proposed)
            except (PurchaseError, OSError) as error:
                self.emit('child_gift_rejected', actor=self.actor, index=index, reason=str(error))
                replies = [child_protocol.build_raise(-120008, index, container, position, template)]
                if str(error) in (notice, TRUST_FULL_NOTICE, TOUR_LIMIT_NOTICE, TOY_LIMIT_NOTICE):
                    replies.append(build_system_chat(str(error), server_time=int(store.wall_clock())))
                return replies
            self.mall._restore()
            self.emit('child_gift_used', actor=self.actor, index=index, template_id=template,
                      previous=previous, current=current)
            care_packets = [self._single(row) for row, _, _ in care_changes
                            if row['rid'] != target['rid']]
            care_packets.extend(child_protocol.build_power_change(row['index'], TRUST_POWER, before, after)
                               for row, before, after in care_changes
                               if row['rid'] != target['rid'] and before != after)
            return [*self._raised_packets(index, container, position, template, target, previous, current),
                    *care_packets,
                    *(self.post_commit(profile) if profile is not None and self.post_commit is not None else ()),
                    build_system_chat(message, server_time=now)]

    def _configure_skills(self, mid, command, inner):
        from child_skill_books import combined_groups, learned_combined, learned_passive, passive_ranks

        if mid == child_protocol.SKILL_PAGE_NAME_REQ:
            page_number = command['page']
            reply = lambda result: child_protocol.response(child_protocol.SKILL_PAGE_NAME_RSP,
                struct.pack('>iB', result, page_number) + child_protocol._text(command['name']))
        elif mid == child_protocol.SKILL_PAGE_SELECT_REQ:
            page_number = command['page']
            reply = lambda result: child_protocol.build_skill_page_select(result, page_number)
        elif mid == child_protocol.PRACTICE_REQ:
            index = command['index']
            reply = lambda result: child_protocol.build_practice(result, index)
        else:
            index, kind, slot = command['index'], command['kind'], command['slot']
            load = mid == child_protocol.SKILL_LOAD_REQ
            if load:
                skill = command['skill']
                reply = lambda result: child_protocol.build_skill_load(result, index, kind, slot, skill)
            else:
                build_reply = (child_protocol.build_skill_unlock if mid == child_protocol.SKILL_UNLOCK_REQ
                               else child_protocol.build_skill_unload)
                reply = lambda result: build_reply(result, index, kind, slot)
        store = self.mall.store
        request_id = hashlib.sha256(inner).hexdigest()
        with self.lock:
            try:
                self._current_save()
                request_ids = store.state.children['skills'].get('request_ids', [])
                if request_id in request_ids:
                    # A delta from the old request could change the client's current page.
                    return [self.initial()]
                if len(request_ids) >= MAX_RECEIPTS:
                    raise PurchaseError('师妹技能请求记录已满')
                proposed = copy.deepcopy(store.state)
                children = proposed.children
                skills = children['skills']
                owners = {row['index']: row for row in children['children'] if row['index'] > 0}
                if mid == child_protocol.SKILL_PAGE_NAME_REQ:
                    if not 0 <= page_number < len(skills['pages']):
                        raise PurchaseError('无效的师妹技能配置页')
                    skills['pages'][page_number]['name'] = command['name']
                elif mid == child_protocol.SKILL_PAGE_SELECT_REQ:
                    if not 0 <= page_number < len(skills['pages']):
                        raise PurchaseError('无效的师妹技能配置页')
                    skills['selected'] = page_number
                    practice = skills['pages'][page_number]['practice']
                    children['practice'] = practice if practice in owners else 0
                elif mid == child_protocol.PRACTICE_REQ:
                    if index and index not in owners:
                        raise PurchaseError('该师妹未领养')
                    skills['pages'][skills['selected']]['practice'] = children['practice'] = index
                else:
                    from native_child_catalog import rows
                    if index not in owners or kind not in (0, 1):
                        raise PurchaseError('无效的师妹技能栏位')
                    slot_type = 'combine' if kind == 0 else 'passive'
                    rule = next((row for row in rows('skill_unlocks')
                                 if row['mSkillType'] == ('ESMST_COMBINE' if kind == 0 else 'ESMST_PASSIVE')
                                 and int(row['iSlotIndex']) == slot), None)
                    if rule is None:
                        raise PurchaseError('无效的师妹技能栏位')
                    owner = owners[index]
                    if mid == child_protocol.SKILL_UNLOCK_REQ:
                        if owner['growth'][1] < int(rule['iGrowthDay']):
                            raise PurchaseError('师妹成长进度不足')
                        owner[slot_type + '_slots'][slot] = 1
                    elif not owner[slot_type + '_slots'][slot]:
                        raise PurchaseError('师妹技能栏位未解锁')
                    else:
                        page = skills['pages'][skills['selected']]['children']
                        entry = next((row for row in page if row['index'] == index), None)
                        if load:
                            learned = learned_combined if kind == 0 else learned_passive
                            current = learned(skills, skill)
                            if current is None:
                                raise PurchaseError('尚未学会该师妹技能')
                            if kind == 0:
                                from child_skill_progression import rules
                                group = rules()[0][current][1]
                                if any(value < minimum for value, minimum in
                                       zip(owner['prime'], combined_groups()[group]['required_primary'])):
                                    raise PurchaseError('师妹属性未达到合击技能要求')
                            else:
                                group = passive_ranks()[current][0]
                            if skill not in (current, group):
                                raise PurchaseError('该师妹技能等级已变更')
                            if entry is None:
                                entry = next((row for row in page if row['index'] == 0
                                              and not any(row['combine']) and not any(row['passive'])), None)
                                if entry is None:
                                    raise PurchaseError('师妹技能配置页已满')
                                entry['index'] = index
                            if any(i != slot and learned(skills, equipped) == current
                                   for i, equipped in enumerate(entry[slot_type])):
                                raise PurchaseError('该师妹技能已配置')
                            skill = current
                        if entry is not None:
                            entry[slot_type][slot] = skill if load else 0
                changed = children != store.state.children
                if changed and self.prepare_profile is not None:
                    profile, proposed.powers = self.prepare_profile(proposed)
                proposed.children['skills']['request_ids'] = request_ids + [request_id]
                if changed or proposed.children['skills']['request_ids'] != request_ids:
                    store._commit(proposed)
            except (PurchaseError, OSError) as error:
                self.emit('child_skill_configuration_rejected', actor=self.actor, reason=str(error))
                return [reply(-120008)]
            if not changed:
                return [reply(0)]
            self.mall._restore()
            return [reply(0), *(self.post_commit(profile) if self.post_commit is not None else ())]

    def _feed(self, command, inner):
        from native_child_catalog import food_trust
        store = self.mall.store
        index, container, position = command['index'], command['container'], command['position']
        token = 'child.feed.' + hashlib.sha256(inner).hexdigest()
        tid, gain, matched, kind, tour = 0, 0, 0, 2, 0
        def reply(error=0):
            result = struct.pack('>i', error) if error else (
                struct.pack('>i', tour) if kind == 3 else struct.pack('>ii', TRUST_POWER, gain))
            return child_protocol.response(child_protocol.FEED_RSP,
                struct.pack('>4iBB', index, container, position, tid, matched, 0 if error else kind) + result)
        with self.lock:
            try:
                store.assert_current_save()
                receipt = store.state.receipts.get(token)
                child = self._row(index)
                if receipt is not None:
                    marker, = store._receipt_lines(receipt)
                    tid = marker['template_id']
                    fields = marker['product_id'].split('.')
                    if child is None:
                        raise PurchaseError('该师妹未领养。')
                    if fields[2] == 'v2':
                        if fields[3] != str(child['rid']):
                            raise PurchaseError('原料理请求已属于其他师妹。')
                        matched, kind, gain, tour = map(int, fields[4:])
                    else:
                        if fields[2] != str(child['rid']):
                            raise PurchaseError('原料理请求已属于其他师妹。')
                        gain = int(fields[-1])
                    proposed = copy.deepcopy(store.state)
                    care_changes = child_care.settle(proposed.children, int(store.wall_clock()))
                    target = next(row for row in proposed.children['children'] if row['rid'] == child['rid'])
                    profile = None
                    if proposed.children != store.state.children:
                        if self.prepare_profile is not None and any(
                                row['index'] == proposed.children['practice'] and before != after
                                for row, before, after in care_changes):
                            profile, proposed.powers = self.prepare_profile(proposed)
                        store._commit(proposed)
                        self.mall._restore()
                        care_packets = [self._single(row) for row, _, _ in care_changes
                                        if row['rid'] != target['rid']]
                        care_packets.extend(child_protocol.build_power_change(
                            row['index'], TRUST_POWER, before, after)
                            for row, before, after in care_changes if before != after)
                        return [*self.mall.snapshot_packets(), self.initial(), reply(), *care_packets,
                                *(self.post_commit(profile) if profile is not None and
                                  self.post_commit is not None else ())]
                    return [*self.mall.snapshot_packets(), self.initial(), reply()]
                if child is None:
                    raise PurchaseError('该师妹未领养。')
                item = next((item for item in store.state.items if (item.container, item.position) == (container, position)), None)
                if container != 2 or type(item) is not NormalItem or item.subtype or item.template_id not in food_trust():
                    raise PurchaseError('请选择原菜谱支持赠送师妹的料理。')
                tid = item.template_id
                if item.expire_time and item.expire_time <= store.wall_clock():
                    raise PurchaseError('这份料理已到期。')
                if len(store.state.receipts) >= MAX_RECEIPTS:
                    raise PurchaseError('师妹操作记录已满。')
                proposed = copy.deepcopy(store.state)
                care_changes = child_care.settle(proposed.children, int(store.wall_clock()))
                target = next(row for row in proposed.children['children'] if row['rid'] == child['rid'])
                current = target['powers'][TRUST_POWER][0]
                capacity = int(child_table('powers')[TRUST_POWER + 1]['iUpperBound']) - current
                if capacity <= 0:
                    raise PurchaseError(TRUST_FULL_NOTICE)
                if target['flavor'][1] >= target['flavor'][2]:
                    raise PurchaseError('本周师妹料理赠送次数已用完，下周一恢复。')
                matched, kind, bonus = child_care.food_reward(tid, target['flavor'][0])
                gain = min(food_trust()[tid] + (bonus if kind == 2 else 0), capacity)
                tour = bonus if kind == 3 else 0
                target['powers'][TRUST_POWER][0] += gain
                target['tour'][0] += tour
                target['flavor'][1] += 1
                slot = proposed.items.index(item)
                if item.count == 1:
                    del proposed.items[slot]
                else:
                    proposed.items[slot] = replace(item, count=item.count - 1)
                marker = Offer(f'child.feed.v2.{child["rid"]}.{matched}.{kind}.{gain}.{tour}', tid, 1, 'points', 0, item.flags)
                proposed.receipts[token] = dict(lines=[dict(asdict(marker), quantity=1)])
                profile = None
                if self.prepare_profile is not None and (proposed.children['practice'] == index or any(
                        row['index'] == proposed.children['practice'] and before != after for row, before, after in care_changes)):
                    profile, proposed.powers = self.prepare_profile(proposed)
                packet = reply()
                store._commit(proposed)
            except (PurchaseError, OSError) as error:
                self.emit('child_feed_rejected', actor=self.actor, reason=str(error))
                return [reply(-120008), build_system_chat(str(error), server_time=int(store.wall_clock()))]
            self.mall._restore()
            return [*self.mall.snapshot_packets(), packet, self._single(target),
                    *(self._single(row) for row, _, _ in care_changes if row['rid'] != target['rid']),
                    child_protocol.build_power_change(index, TRUST_POWER, current, current + gain),
                    *(child_protocol.build_power_change(row['index'], TRUST_POWER, before, after)
                      for row, before, after in care_changes if row['rid'] != target['rid'] and before != after),
                    *(self.post_commit(profile) if profile is not None and self.post_commit is not None else ())]

    def _progress_skill(self, mid, command, inner):
        from child_skill_progression import SKILL_ERROR, breakthrough, upgrade

        skill = command['skill']
        is_break = mid == child_protocol.SKILL_BREAK_REQ
        def reply(result, outcomes=()):
            if is_break:
                return child_protocol.build_skill_break(result, skill)
            return child_protocol.build_skill_upgrade(result, outcomes)

        store = self.mall.store
        token = 'child.skill.' + hashlib.sha256(inner).hexdigest()
        with self.lock:
            try:
                store.assert_current_save()
                if token in store.state.receipts:
                    return [*self.mall.snapshot_packets(), self.mall.money(), self.initial(), reply(0)]
                if len(store.state.receipts) >= MAX_RECEIPTS:
                    raise PurchaseError('师妹心法操作记录已满')
                proposed = copy.deepcopy(store.state)
                original_collection = proposed.children['skills']['collect_value']
                profile = None
                outcomes, failure = (), None
                if is_break:
                    lines = breakthrough(store, proposed, skill)
                else:
                    outcomes, lines, failure = upgrade(store, proposed, skill, command['attempts'], randbelow)
                    if outcomes[-1][3] != skill:
                        from achievement_events import record_child_skill
                        record_child_skill(proposed,outcomes[-1][3],previous=skill)
                    if outcomes[-1][3] != skill and self.prepare_profile is not None:
                        profile, proposed.powers = self.prepare_profile(proposed)
                proposed.receipts[token] = dict(lines=lines)
                store._commit(proposed)
            except (PurchaseError, OSError) as error:
                self.emit('child_skill_progress_rejected', actor=self.actor, skill=skill, reason=str(error))
                return [reply(SKILL_ERROR), build_system_chat(str(error), server_time=int(store.wall_clock()))]

            self.mall._restore()
            replies = [*self.mall.snapshot_packets(), self.mall.money(), reply(0, outcomes)]
            collection = proposed.children['skills']['collect_value']
            if collection != original_collection:
                replies.append(child_protocol.build_skill_collection(collection))
            if profile is not None and self.post_commit is not None:
                replies.extend(self.post_commit(profile))
            if failure:
                replies.append(build_system_chat(failure, server_time=int(store.wall_clock())))
            return replies

    def handle_request(self, mid, inner):
        with self.lock:
            return self._handle_request(mid, inner)

    def _handle_request(self, mid, inner):
        if mid not in (*child_fashion.REQUESTS, child_protocol.FEED_REQ, child_protocol.TREND_REQ, child_protocol.SKILL_PAGE_NAME_REQ,
                       child_protocol.FULL_REQ, child_protocol.SINGLE_REQ,
                       child_protocol.CHECK_NAME_REQ, child_protocol.NAME_REQ,
                       child_protocol.NICKNAME_REQ, child_protocol.ADOPT_REQ,
                       child_protocol.ABANDON_REQ, child_protocol.PRACTICE_REQ,
                       child_protocol.RESET_MODEL_REQ,
                       child_protocol.LESSON_REQ, child_protocol.RAISE_REQ,
                       child_protocol.SKILL_LOAD_REQ, child_protocol.SKILL_UNLOAD_REQ,
                       child_protocol.SKILL_PAGE_SELECT_REQ, child_protocol.SKILL_UNLOCK_REQ,
                       child_protocol.SKILL_UPGRADE_REQ, child_protocol.SKILL_BREAK_REQ,
                       child_protocol.TREE_INFO_REQ, child_protocol.TREE_GROUP_REQ,
                       child_protocol.TREE_SELECT_REQ, child_protocol.QUEST_REQ, child_protocol.TREE_AUTO_REQ,
                       child_protocol.CHAT_REQ, child_protocol.CHAT_OPTION_REQ, child_protocol.CARD_COLLECT_REQ):
            return None
        try:
            command = child_protocol.decode_request(mid, inner, self.actor)
        except ValueError as error:
            self.emit('child_request_rejected', actor=self.actor, reason=str(error))
            return []
        if mid in child_fashion.REQUESTS:
            return child_fashion.handle(self, mid, command, inner)
        if mid == child_protocol.FEED_REQ:
            return self._feed(command, inner)
        if mid == child_protocol.FULL_REQ:
            return [*self.poll_lessons(), *self.poll_quests(), self.initial()]
        if mid in (child_protocol.TREND_REQ, child_protocol.TREE_INFO_REQ, child_protocol.TREE_GROUP_REQ,
                   child_protocol.TREE_SELECT_REQ, child_protocol.QUEST_REQ, child_protocol.TREE_AUTO_REQ,
                   child_protocol.CHAT_REQ, child_protocol.CHAT_OPTION_REQ, child_protocol.CARD_COLLECT_REQ):
            return [*self.poll_quests(), *self._adventure(mid, command, inner)]
        if mid == child_protocol.CHECK_NAME_REQ:
            return [self._check_name(command['name'])]
        if mid == child_protocol.ADOPT_REQ:
            return self._adopt(command, inner)
        if mid == child_protocol.ABANDON_REQ:
            return self._abandon(command, inner)
        if mid == child_protocol.RAISE_REQ:
            return self._raise_gift(command, inner)
        if mid == child_protocol.RESET_MODEL_REQ:
            return self._reset_model(command, inner)
        if mid in (child_protocol.SKILL_UPGRADE_REQ, child_protocol.SKILL_BREAK_REQ):
            return self._progress_skill(mid, command, inner)
        if mid in (child_protocol.SKILL_PAGE_NAME_REQ,child_protocol.SKILL_LOAD_REQ,child_protocol.SKILL_UNLOAD_REQ,
                   child_protocol.SKILL_PAGE_SELECT_REQ,child_protocol.SKILL_UNLOCK_REQ,child_protocol.PRACTICE_REQ):
            return self._configure_skills(mid,command,inner)
        index = command['index']
        row = self._row(index)
        if row is None:
            self.emit('child_request_rejected', actor=self.actor,
                      reason='unknown child index: ' + str(index))
            return []
        if mid == child_protocol.LESSON_REQ:
            return [*self.poll_lessons(), *self._schedule_lessons(row, command, inner)]
        if mid in (child_protocol.NAME_REQ, child_protocol.NICKNAME_REQ):
            with self.lock:
                try:
                    if mid == child_protocol.NAME_REQ:
                        self._rename(index, command['name'], inner)
                        field = 'name'
                    else:
                        self._set_owner_nickname(index, command['name'], inner)
                        field = 'nickname'
                except (PurchaseError, ValueError, OSError) as error:
                    self.emit('child_request_failed', actor=self.actor, reason=str(error))
                    field = 'name' if mid == child_protocol.NAME_REQ else 'nickname'
                    current = self._row(index)
                    return [child_protocol.build_name(-120008, index, current[field] if current else '',
                                                      nickname=mid == child_protocol.NICKNAME_REQ)]
                row = self._row(index)
                snapshots = self.mall.snapshot_packets() if mid == child_protocol.NAME_REQ else []
                return [*snapshots, child_protocol.build_name(0, index, row[field],
                                                  nickname=mid == child_protocol.NICKNAME_REQ)]
        replies = self.poll_lessons()
        response = self._single(self._row(index))
        return replies if response in replies else [*replies, response]
