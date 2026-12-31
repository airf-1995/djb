"""势力减负：实际分配、完整个人奖励、原日轮与扣件回执同次提交。"""
import copy
from dataclasses import replace
import hashlib
import time

import actor_activity_state
import partner_promotion_quests
from actor_activity_protocol import build_sync as active_sync
from daily_calendar_state import DAY_SECONDS, day_start
from family_commission import field_snapshot
from family_manor_quests import field_snapshot as manor_snapshot
from force_calendar_protocol import build_tasks, build_info
import force_calendar_state
import force_completion_state as completion
import force_ordinary_state as ordinary
import force_reputation
from native_items import NormalItem, decode_use, build_result, build_used
from native_purchase_store import Offer, PurchaseError, MAX_MONEY, transaction_lock
from native_social import social_lock, credit_family_funds
from native_system_chat import build_system_chat
from quest_protocol import AcceptedQuest, build_snapshot
from native_sailing_quests import SailingQuests, discovery_rows, snapshot_rows as sailing_rows
import renown_state
from renown_protocol import build_sync as renown_sync
import weekly_calendar_events
from weekly_calendar_state import week_start
from calendar_statistic_protocol import weekly_statistic_packets

MONEY = {0: 'silver', 1: 'bound_silver', 6: 'native_money_6', 9: 'tiankui', 11: 'native_money_11'}
HAIZHENG_QUESTS = (44001, 44007, 44008, 44005)


class ForceQuick:
    def __init__(self, coordinator, mall, role, nonce, emit, *, clock=time.time):
        self.c, self.mall, self.role, self.nonce, self.emit, self.clock = coordinator, mall, role, nonce, emit, clock
        self.catalog = completion.catalog()
        self.next_poll = 0
        self.story = None
        self.sailing = SailingQuests(self)

    def prepare(self, proposed):
        force_calendar_state.prepare(proposed, self.mall.actor, self.role['level'], self.clock())
        actor_activity_state.prepare(proposed, self.role['level'], self.clock())
        weekly_calendar_events.prepare(proposed, self.role['level'], self.clock())
        ordinary.prepare(proposed)
        from xinfa_tengxin_intro import prepare as prepare_tengxin_intro
        intro_changed=prepare_tengxin_intro(proposed,self.role,self.clock())
        return completion.prepare(proposed, self.role['level'], self.clock()) or intro_changed

    def snapshot(self, proposed):
        progress = proposed.force_completion
        committed = set().union(*(ordinary.committed_ids(row['quest_id']) for row in progress['finished'].values()))
        accepted, ordinary_committed = ordinary.snapshot_rows(proposed)
        committed.update(ordinary_committed)
        from xinfa_tengxin_intro import snapshot as tengxin_intro_snapshot
        intro_rows,intro_done=tengxin_intro_snapshot(proposed.cultivation['xinfa'],self.role['level'])
        accepted.extend(intro_rows)
        committed.update(intro_done)
        now = self.mall.store.wall_clock()
        accepted.extend(field_snapshot(proposed.social, self.role['level'], now))
        accepted.extend(manor_snapshot(proposed.social, self.role['level'], now))
        story_terminal_idle = False
        if proposed.story_opening:
            from story_opening import TERMINAL_STAGES, rows
            story_rows, story_done = rows(proposed.story_opening, self.role['level'], int(self.clock()))
            accepted.extend(story_rows)
            committed.update(story_done)
            sqid = proposed.story_opening.get('quest')
            story_terminal_idle = (
                not story_rows
                and sqid in TERMINAL_STAGES
                and proposed.story_opening.get('bits') == TERMINAL_STAGES[sqid]
                and self.role['level'] < 200
            )
        sailing_accepted, sailing_done = sailing_rows(proposed.sailing_quests, self.role['level'])
        accepted.extend(sailing_accepted)
        committed.update(sailing_done)
        discovery_accepted, discovery_done = discovery_rows(proposed.sailing_discoveries, self.role['level'])
        accepted.extend(discovery_accepted)
        committed.update(discovery_done)
        promotion_accepted, promotion_done = partner_promotion_quests.snapshot_rows(
            self.mall, proposed, self.role['level'], int(now))
        accepted.extend(promotion_accepted)
        committed.update(promotion_done)
        groups = []
        if self.role['level'] >= 71:
            qid, _ = completion.daily_quest(self.role['level'])
            holding = int(progress['rounds'] < 3)
            remaining = 3 - progress['rounds'] - holding
            if holding:
                accepted.append(AcceptedQuest(qid, 1811, progress['accepted_at'], progress['rounds'] + 1,
                    0, 1, (progress['count'], 0, 0, 0, 0, 0, 0, 0), self.role['level'], 0, 0))
            else:
                committed.add(qid)
            # 本地机会银行投影：已完成+当前持有+仍可接取恒为原当日三轮，不挪用地图任务数。
            random = dict(last_peek=progress['day'], period_end=progress['day'] + DAY_SECONDS,
                uncommit_count=holding, inherit_count=remaining, max_acceptable=remaining,
                last_replace=0, replaced_count=0, cur_committed=progress['rounds'], play_type=0,
                total_committed=sum(receipt['rounds'] for receipt in progress['history'].values())
                    + sum(receipt['rounds'] for receipt in proposed.force_ordinary['history'].values()))
            groups.append((1811, 1, (qid,) if holding else (), (qid,) if not holding else (), random))
        from native_story_quick import snapshot as story_quick_snapshot, managed_ids
        quick_rows,quick_done,quick_gid,quick_quests=story_quick_snapshot(proposed,self.role['career'],self.role['level'],int(now))
        from native_quick_events import completed_quests
        quick_done.update(completed_quests(proposed.quick_events))
        managed=managed_ids(proposed.story_quick)
        accepted=[row for row in accepted if row.quest_id not in managed and row.quest_id not in quick_done]
        committed.update(quick_done)
        accepted.extend(row for row in quick_rows if row.quest_id not in committed)
        if story_terminal_idle and 3476 not in managed and 3476 not in quick_done and not any(row.quest_id == 3476 for row in accepted):
            # 主线全部完结后，右侧「剧情」栏保留原版终章占位任务「天涯未远」(3476，目标200级)，
            # 防止剧情追踪区彻底清空。
            committed.discard(3476)
            since = int(proposed.story_opening.get('since') or self.clock())
            accepted.append(AcceptedQuest(
                3476, 962, since, since, 0, 1,
                (self.role['level'], 0, 0, 0, 0, 0, 0, 0), self.role['level'], 0, 0,
            ))
        packet = build_snapshot(self.mall.actor, int(self.clock()), accepted=accepted, committed=committed, groups=groups,
                                quick_group_id=quick_gid,quick_quests=quick_quests)
        from native_story_quick import available
        from quest_protocol import build_events
        extra = [(8, (qid,)) for qid in available(proposed,self.role['career'],self.role['level'],int(now))
                 if qid not in quick_quests]
        return packet + b''.join(build_events(extra[index:index+10]) for index in range(0,len(extra),10))

    def initial(self):
        store = self.mall.store
        try:
            with transaction_lock(store):
                proposed = copy.deepcopy(store.state)
                self.prepare(proposed)
                flight_packets = []
                if self.story:
                    from native_quick_events import prepare_school_flight
                    self.story.prepare(proposed)
                    flight_packets = prepare_school_flight(proposed, self.role)
                self.sailing.prepare(proposed)
                packet = self.snapshot(proposed)
                if (proposed.force_calendar != store.state.force_calendar or proposed.force_completion != store.state.force_completion
                        or proposed.actor_activity != store.state.actor_activity or proposed.weekly_calendar != store.state.weekly_calendar
                        or proposed.force_ordinary != store.state.force_ordinary or proposed.story_opening != store.state.story_opening
                        or proposed.quick_events != store.state.quick_events
                        or proposed.cultivation != store.state.cultivation
                        or proposed.sailing_quests != store.state.sailing_quests
                        or proposed.sailing_achievements != store.state.sailing_achievements):
                    store.assert_current_save()
                    store._commit(proposed)
        except OSError as error:
            self.next_poll = self.clock() + 1
            self.emit('force_completion_save_failed', actor=self.mall.actor, reason=str(error))
            return [build_system_chat('势力日常进度保存失败，等待刷新。', server_time=int(self.clock()))]
        self.next_poll = 0
        return [packet, *flight_packets]

    def poll_replies(self):
        if self.clock() < self.next_poll:
            return []
        progress = self.mall.store.state.force_completion
        if progress['level'] != self.role['level'] or progress['day'] != day_start(self.clock()):
            return self.initial()
        return []

    def eligible(self, proposed):
        data = force_calendar_state.catalog()
        # 盟会身份与登录、详情共享统一成员存档；普通到场条件不限制远程减负。
        return [key for key in proposed.force_calendar['tasks'] if data['tasks'][key]['quick']
                and not self.catalog['tasks'][key]['unresolved']
                and (proposed.social['alliance_id'] != 0 or data['tasks'][key]['quest_type'] != 'RES_FORCE_TASK_ALLIANCE')]

    def grant(self, proposed, rewards, label):
        if rewards['experience'] or rewards['xiuwei']:
            raise PurchaseError('该势力任务还有奖励暂不能结算')
        store = self.mall.store
        unallocated = credit_family_funds(store.path.parent, self.role, proposed.social, rewards['family_money'],
                                          now=store.wall_clock())
        for item in rewards['items']:
            offer = Offer('force.' + label, item['id'], item['count'], 'points', 0, int(item['bound']))
            self.mall.store._offer(offer)
            self.mall.store._deliver(proposed, offer, 1)
        for kind, amount in rewards['money'].items():
            if int(kind) not in MONEY or amount < 0:
                raise PurchaseError('该势力任务的原生货币尚未接通')
            key = MONEY[int(kind)]
            total = proposed.wallets.get(key, 0) + amount
            if not 0 <= total <= MAX_MONEY:
                raise PurchaseError('势力奖励余额溢出')
            proposed.wallets[key] = total
            # 明示本地奖励收入规则：只记录这笔原奖励的个人碎银，不看钱包正差。
            if int(kind) == 1 and amount:
                weekly_calendar_events.record(proposed, 4294, amount, self.role['level'], self.clock())
        for kind, amount in rewards['force_points'].items():
            force_reputation.credit(proposed, int(kind), amount)
        if rewards['activity']:
            actor_activity_state.credit(proposed, self.role['level'], rewards['activity'], self.clock())
        if rewards['jianghu_fame']:
            renown_state.credit(proposed, rewards['jianghu_fame'])
        return unallocated

    def finish(self, proposed, key, token):
        task = self.catalog['tasks'][key]
        if task['unresolved']:
            raise PurchaseError(task['raw']['taskName'] + '暂不能完整结算，减负令未消耗')
        self.grant(proposed, task['rewards'], key)
        assignment = proposed.force_calendar['tasks'].pop(key)
        proposed.force_ordinary['accepted'].pop(key, None)
        progress = proposed.force_completion
        progress['finished'][key] = dict(**assignment, quest_id=task['quest_id'], token=token)
        if task['quest_id'] in HAIZHENG_QUESTS:
            for statistic in (4158, 4180):
                weekly_calendar_events.record(proposed, statistic, 1, self.role['level'], self.clock())
        rounds, guild_unallocated = self.complete_round(proposed)
        return dict(id=int(key), period=assignment['period']), rounds, guild_unallocated

    def complete_round(self, proposed):
        progress = proposed.force_completion
        rounds, guild_unallocated = 0, 0
        if progress['rounds'] < 3:
            progress['count'] += 1
            if progress['count'] == 2:
                qid, daily = completion.daily_quest(self.role['level'])
                guild_unallocated = self.grant(proposed, daily['rewards'], str(qid))
                progress['rounds'] += 1
                progress['count'] = 0
                progress['accepted_at'] = int(self.clock()) if progress['rounds'] < 3 else 0
                rounds = 1
        return rounds, guild_unallocated

    def progress_packets(self, proposed):
        assignments = proposed.force_calendar
        rows = sorted((int(key), row['expires']) for key, row in assignments['tasks'].items())
        active = proposed.actor_activity
        return [build_tasks(assignments['day'] + DAY_SECONDS, rows),
                build_info(force_reputation.rows(proposed.wallets), assignments['day'] + DAY_SECONDS, updated=True,
                           refreshed_at=assignments['day'], tasks=[(tid, 1, expires) for tid, expires in rows]),
                active_sync(active['active'], active['daily'], active['updated_at']), self.snapshot(proposed),
                renown_sync(proposed.renown),
                *weekly_statistic_packets(proposed.weekly_calendar['statistics']
                    if proposed.weekly_calendar['week'] == week_start(self.clock()) else {})]

    def responses(self, receipt):
        return [*self.mall.snapshot_packets(), self.mall.money(), *self.progress_packets(self.mall.store.state),
                build_used(completion.ITEM, 1, receipt['bound']), bytes.fromhex(receipt['result_hex'])]

    def handle_request(self, mid, inner):
        if mid != 0x3e80 or len(inner) < 29 or inner[28] != 3:
            return None
        try:
            request = decode_use(inner)
        except ValueError as error:
            self.emit('force_quick_request_rejected', reason=str(error))
            return []
        if int.from_bytes(inner[16:24], 'big') != self.mall.actor:
            return []
        token = self.nonce + '.' + hashlib.sha256(inner).hexdigest()
        store = self.mall.store
        with social_lock(store.path.parent), transaction_lock(store):
            return self._use(store, request, token)

    def _use(self, store, request, token):
        # 每日令回执优先交回原消费者，原槽位可能已被新买的势力令复用。
        if token in store.state.daily_calendar['history']:
            return None
        previous = store.state.force_completion['history'].get(token)
        if previous is not None:
            proposed = copy.deepcopy(store.state)
            try:
                store.assert_current_save()
                self.prepare(proposed)
                if (proposed.force_calendar != store.state.force_calendar or proposed.force_completion != store.state.force_completion
                        or proposed.actor_activity != store.state.actor_activity or proposed.weekly_calendar != store.state.weekly_calendar
                        or proposed.force_ordinary != store.state.force_ordinary):
                    store._commit(proposed)
            except (ValueError, OSError) as error:
                return [build_system_chat('已完成的势力事务等待进度同步：' + str(error), server_time=int(self.clock()))]
            return self.responses(previous)
        source = next((item for item in store.state.items if (item.container, item.position) ==
                       (request['container'], request['position'])), None)
        if type(source) is not NormalItem or source.template_id != completion.ITEM:
            return None
        proposed = copy.deepcopy(store.state)
        try:
            store.assert_current_save()
            if (request['container'] != 2 or request['batch'] not in (0, 1) or request['target_type'] != 0
                    or any(request['target']) or request['reward'] or request['slots'] or request['amounts']):
                raise PurchaseError('势力减负令仅支持背包内单次自身使用')
            if not self.c.scene_ready:
                raise PurchaseError('场景尚未加载完成')
            if self.c.travel.location['map_id'] == 260003:
                raise PurchaseError('该物品无法在潜龙之渊战场使用')
            cfg = self.catalog['item']
            if self.role['level'] < cfg['min_level'] or cfg['max_level'] and self.role['level'] > cfg['max_level']:
                raise PurchaseError('未达到势力减负令的原使用等级')
            progress = self.prepare(proposed)
            now_ms = int(self.clock() * 1000)
            if now_ms < progress['ready_at']:
                raise PurchaseError('势力减负令尚在冷却中')
            if len(progress['history']) >= 4096:
                raise PurchaseError('势力减负事务记录已满')
            candidates = self.eligible(proposed)
            candidates.sort(key=lambda key: hashlib.sha256((token + ':' + key + ':' +
                             str(proposed.force_calendar['tasks'][key]['period'])).encode('ascii')).digest())
            selected = candidates[:2]
            if not selected:
                if ('4' in proposed.force_calendar['tasks'] and proposed.social['alliance_id']
                        and self.catalog['tasks']['4']['unresolved']):
                    raise PurchaseError('剩余的盟会日常暂不能用减负令完成，减负令未消耗。')
                raise PurchaseError('当前已分配的个人势力任务已全部完成')
            tasks, rounds, guild = [], 0, 0
            # 先释放实际消耗的格子再发奖励；整笔失败时原提案丢弃。
            proposed.items.remove(source)
            if source.count > 1:
                proposed.items.append(replace(source, count=source.count - 1))
            for key in selected:
                task, count, unallocated = self.finish(proposed, key, token)
                tasks.append(task)
                rounds += count
                guild += unallocated
            receipt = dict(tasks=tasks, rounds=rounds, guild_no_recipient=guild, bound=int(bool(source.flags & 1)),
                           completed_at=int(self.clock()), result_hex=build_result(3, 0, completion.ITEM, request['callback']).hex())
            progress['history'][token] = receipt
            progress['ready_at'] = now_ms + cfg['cooldown']
            self.progress_packets(proposed)  # 原消息先编码验证，再提交业务状态。
            store._commit(proposed)
        except (ValueError, OSError) as error:
            self.emit('force_quick_rejected', actor=self.mall.actor, reason=str(error))
            return [build_result(3, -120008, completion.ITEM, request['callback']),
                    build_system_chat('保存失败，势力减负令未消耗。' if isinstance(error, OSError) else str(error), server_time=int(self.clock()))]
        self.mall._restore()
        self.emit('force_quick_committed', actor=self.mall.actor, tasks=[row['id'] for row in tasks], rounds=rounds,
                  guild_no_recipient=guild, policy='offline-original-force-quick-atomic-v1')
        packets = self.responses(receipt)
        if guild:
            packets.append(build_system_chat('本轮个人奖励已到账；你尚未加入帮派，帮派资金没有接收帮派。', server_time=int(self.clock())))
        return packets
