"""2053之后的原巴蜀公共主线；与旧职业游标及奖励回执分别保存。"""
from copy import deepcopy
import hashlib
import json
from math import ceil, radians
from pathlib import Path
import re

import actor_experience_state
from actor_experience_rewards import commit_reward, ExperienceDeliveryError
from identity_fishing_regions import contains_row
from native_system_chat import build_system_chat
import quest_protocol as quest
from story_modern_shuangyue import QUEST as SHUANGYUE_QUEST, STAGE as SHUANGYUE_STAGE


DATA = json.loads((Path(__file__).parent/'static/story_modern_entry.json').read_text('utf8'))
FIELD = 'modern'
TASKS = {int(qid): definition for qid, definition in DATA['tasks'].items()}
TASKS[SHUANGYUE_QUEST] = {**TASKS[SHUANGYUE_QUEST], **SHUANGYUE_STAGE}
PARENTS = {child: qid for qid, definition in TASKS.items() for child in definition['children']}
PATH = tuple(stage for qid in DATA['parents'] for stage in (*TASKS[qid]['children'], qid))
PAID = tuple(qid for qid in PATH if 'reward' in TASKS[qid] and 'blocked' not in TASKS[qid])
RSP = {quest.ACCEPT_REQ: quest.ACCEPT_RSP, quest.CANCEL_REQ: quest.CANCEL_RSP,
       quest.COMMIT_REQ: quest.COMMIT_RSP}


def completion_bits(definition):
    return definition.get('scene_done', (1 << len(definition['targets'])) - 1)


def validate(row):
    allowed = {'quest', 'since', 'bits', 'receipt'}
    if type(row) is dict and 'completed' in row:
        allowed.add('completed')
        if row['completed'] is not True or row.get('quest') != PATH[-1]:
            raise ValueError('巴蜀公共主线完成标记无效')
    if (type(row) is not dict or set(row) != allowed
            or type(row['quest']) is not int or row['quest'] not in TASKS
            or type(row['since']) is not int or not 0 < row['since'] < 2**31
            or type(row['bits']) is not int
            or not 0 <= row['bits'] <= TASKS[row['quest']].get('scene_max',
                0 if 'blocked' in TASKS[row['quest']] else completion_bits(TASKS[row['quest']]))
            or type(row['receipt']) is not list
            or len(row['receipt']) != len(set(PATH[:PATH.index(row['quest'])]) & set(PAID))
            or any(type(token) is not str or re.fullmatch(r'[0-9a-f]{32}\.[0-9a-f]{64}', token) is None
                   for token in row['receipt'])
            or len(set(row['receipt'])) != len(row['receipt'])):
        raise ValueError('巴蜀公共主线进度或独立奖励回执无效')


def reward_tokens(primary):
    return primary[FIELD]['receipt'] if FIELD in primary else ()


def snapshot(row, level):
    qid = row['quest']
    finished = set(PATH[:PATH.index(qid)])
    if row.get('completed'):
        return [], finished | {qid}
    held = []
    parent = PARENTS.get(qid)
    if parent:
        counters = [int(child in finished) for child in TASKS[parent]['children']]
        held.append(quest.AcceptedQuest(parent, TASKS[parent]['chapter'], row['since'], row['since'],
                    0, 1, tuple(counters+[0]*(8-len(counters))), level, 0, 0))
    definition = TASKS[qid]
    counters = ([int(row['bits'] == definition['scene_done'])] if 'scene_done' in definition else
                [1]*len(definition['children']) if definition['children'] else
                [(row['bits'] >> i) & 1 for i in range(len(definition['targets']))])
    held.append(quest.AcceptedQuest(qid, definition['chapter'], row['since'], row['since'],
                0, 1, tuple(counters+[0]*(8-len(counters))), level, 0, 0))
    return held, finished


def acceptance_presentations(qid):
    parent = PARENTS.get(qid)
    packets = []
    if parent and TASKS[parent]['children'][0] == qid:
        packets.append(quest.build_result(quest.ACCEPT_RSP, parent, 0))
    if not TASKS[qid]['children']:
        packets.append(quest.build_result(quest.ACCEPT_RSP, qid, 0))
    return packets


def add_npcs(catalog):
    for qid, definition in TASKS.items():
        mid = definition['map_id']
        for target in definition['targets']:
            if target['kind'] != 'QRT_NPC_TALK':
                continue
            manifest, _ = catalog.setdefault(mid, (dict(map_id=mid, npcs=[], definitions={}), dict(npcs={})))
            instance, template = target['instance'], target['target']
            point = next((p for p in manifest['npcs'] if p['instance_id'] == instance), None)
            if point is None:
                point = dict(instance_id=instance, template_id=template, position=dict(target['position']),
                             layer=target['layer'], heading=radians(target['direction']), fixed_height=True,
                             modern_stages=[])
                manifest['npcs'].append(point)
                manifest['definitions'].setdefault(str(template), dict(id=template, name=target['name'], type=1,
                    level=target['level'], avatar_id=target['avatar'], selectable=1))
            elif point['template_id'] != template:
                raise ValueError(f'巴蜀剧情人物与地图实例冲突 {mid}/{instance}')
            elif 'modern_stages' not in point:
                continue
            if qid not in point['modern_stages']:
                point['modern_stages'].append(qid)
    for qid, definition in TASKS.items():
        if 'scene_npcs' not in definition:
            continue
        mid = definition['scene_map']
        scene = definition['scene_npcs']
        manifest, _ = catalog.setdefault(mid, (dict(map_id=mid, npcs=[], definitions={}), dict(npcs={})))
        manifest['definitions'].update(scene['definitions'])
        for point in scene['npcs']:
            if any(p['instance_id'] == point['instance_id'] for p in manifest['npcs']):
                continue
            manifest['npcs'].append(dict(point, heading=radians(point['direction']), modern_stages=[qid]))


class ModernEntry:
    def __init__(self, quick):
        self.quick = quick

    def current(self):
        return self.quick.mall.store.state.story_opening.get(FIELD)

    def prepare(self, state):
        from story_opening import story_path

        primary = state.story_opening
        if not primary or FIELD in primary:
            return False
        path = story_path(primary['quest'], primary.get('route'), late_pool=primary.get('late_pool', False))
        if (DATA['entry']['prerequisite'] not in path[:path.index(primary['quest'])]
                or any(qid in path for qid in DATA['entry']['skip_if_route_contains'])):
            return False
        primary[FIELD] = dict(quest=DATA['entry']['first_stage'], since=ceil(self.quick.clock()), bits=0, receipt=[])
        return True

    def _reject(self, rsp, qid, error):
        quick = self.quick
        return ([quest.build_result(rsp, qid, -1)] if rsp else []) + [
            build_system_chat(str(error), server_time=int(quick.clock())), quick.snapshot(quick.mall.store.state)]

    def poll(self):
        quick = self.quick
        store = quick.mall.store
        row = self.current()
        if not row or row.get('completed') or not quick.c.scene_ready or store.state.travel['pending'] or store.state.travel['instance']:
            return []
        qid = row['quest']
        definition = TASKS[qid]
        if quick.c.npcs.map_id != definition['map_id']:
            return []
        if 'entry_region' in definition:
            if store.state.powers[0][0] <= 0:
                return []
            world = quick.c.npcs
            sample = world._refresh_native_position()
            area = definition['entry_region']
            if sample is None:
                return []
            instances = quick.c.instances
            if sample['position'][3] != area['layer'] or not contains_row(area, sample['physical_position']):
                if instances.exited_tour_area == qid:
                    instances.exited_tour_area = None
                return []
            if instances.exited_tour_area == qid:
                return []
            from uuid import uuid4
            from native_travel_catalog import tables, transfer_location
            from story_modern_shuangyue import reentry
            from story_places import SCENES

            spec = SCENES[definition['scene_map']]
            target = transfer_location(tables()[1][spec.entrance])
            point = reentry(row['bits'])
            # 与普通副本一致，零值只用于原生装载；落地由NativeTravel实测保存。
            target.update(x=point['x'], y=point['y'], layer=point['layer'], z=0)
            instances.travel.location.update(zip(('x', 'y', 'z', 'layer'), world.position))
            token, context = instances._reservation(spec.plane, target, uuid4().bytes)
            return instances.travel.change_instance(target, context, token)
        if 'blocked' in definition:
            return []
        areas = [(i, target) for i, target in enumerate(definition['targets'])
                 if target['kind'] == 'QRT_ENTER_AREA' and not row['bits'] & (1 << i)]
        if not areas:
            return []
        sample = quick.c.npcs._refresh_native_position()
        if sample is None:
            return []
        changed = [(1, (qid, i, 1, None)) for i, target in areas
                   if sample['position'][3] == target['layer'] and contains_row(target['region'], sample['physical_position'])]
        if not changed:
            return []
        state = deepcopy(store.state)
        state.story_opening[FIELD]['bits'] |= sum(1 << delta[1][1] for delta in changed)
        try:
            store._commit(state)
        except OSError as error:
            return self._reject(None, qid, error)
        return [quest.build_events(changed)]

    def handle(self, mid, inner, qid):
        if qid not in TASKS:
            return None
        quick = self.quick
        mall = quick.mall
        store = mall.store
        rsp = RSP.get(mid)
        try:
            request = (quest.decode_talk(inner, mall.actor) if mid == quest.NPC_TALK_REQ
                       else quest.decode_request(inner, mall.actor))
        except ValueError as error:
            return self._reject(rsp, qid, error)
        state = deepcopy(store.state)
        row = state.story_opening.get(FIELD)
        if not row or row['quest'] != qid or not quick.c.scene_ready or state.travel['pending']:
            return self._reject(rsp, qid, '请先完成当前巴蜀公共主线桥段。')
        definition = TASKS[qid]
        if 'blocked' in definition:
            return self._reject(rsp, qid, definition['blocked'])
        if mid == quest.NPC_TALK_REQ:
            requested, actor, index = request
            world = quick.c.npcs
            target = next(((i, t) for i, t in enumerate(definition['targets'])
                           if t['kind'] == 'QRT_NPC_TALK' and t['index'] == index), None)
            point = world.interaction_point(actor)
            if (requested != qid or not target or world.talking != actor or not point
                    or world.map_id != definition['map_id'] or state.travel['instance']
                    or (point['template_id'], point['instance_id']) != (target[1]['target'], target[1]['instance'])):
                return self._reject(rsp, qid, '请走近当前巴蜀任务指定的人物并与其交谈。')
            local = target[0]
            if row['bits'] & (1 << local):
                return [quick.snapshot(store.state)]
            row['bits'] |= 1 << local
            try:
                store._commit(state)
            except OSError as error:
                return self._reject(rsp, qid, error)
            return [quest.build_events([(1, (qid, local, 1, None))])]
        decoded_mid, requested, entry, mask = request
        if (mid != quest.COMMIT_REQ or decoded_mid != mid or requested != qid or entry != (0, ()) or mask
                or row['bits'] != completion_bits(definition)):
            return self._reject(rsp, qid, '当前巴蜀主线会自动接取，请先完成原任务目标。')
        following = PATH[PATH.index(qid)+1]
        row.update(quest=following, since=ceil(quick.clock()), bits=0)
        reward = definition.get('reward')
        try:
            if reward:
                token = quick.nonce + '.' + hashlib.sha256(inner).hexdigest()
                row['receipt'].append(token)
                state.wallets['bound_silver'] = state.wallets.get('bound_silver', 0) + reward['silver']
                state.wallets['xiuwei'] = state.wallets.get('xiuwei', 0) + reward['xiuwei']
                if not reward['exp_max_level'] or quick.role['level'] <= reward['exp_max_level']:
                    actor_experience_state.credit(state, quick.role, reward['experience'])
                packets = commit_reward(mall, quick.role, state, 'story', token, quick.c.experience)
            else:
                store._commit(state)
                packets = []
        except ExperienceDeliveryError as error:
            return [quest.build_result(rsp, qid, 0), *acceptance_presentations(following), quick.snapshot(store.state),
                    build_system_chat(str(error), server_time=int(quick.clock()))]
        except (ValueError, OSError) as error:
            return self._reject(rsp, qid, error)
        if reward:
            from jingmai_protocol import build_xiuwei_sync
            mall._restore()
            packets.extend((mall.money(), build_xiuwei_sync(store.state.wallets['xiuwei']),
                            actor_experience_state.packet(store.state, quick.role)))
        return [quest.build_result(rsp, qid, 0), *packets, *acceptance_presentations(following), quick.snapshot(store.state)]
