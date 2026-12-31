"""第59回通往万象的任务使用独立进度，和当前主线同次保存。"""
from copy import deepcopy
from hashlib import sha256
import json
from math import ceil, radians
from pathlib import Path

from identity_fishing_regions import contains_row
from native_system_chat import build_system_chat
import quest_protocol as quest


DATA = json.loads((Path(__file__).parent/'static/story_wanxiang_main.json').read_text('utf8'))
TASKS = {int(qid):definition for qid,definition in DATA.items()}
PARENTS = {child:qid for qid,definition in TASKS.items() for child in definition['children']}
PATH = tuple(stage for qid in (63012,3490,3491,3492,3493,3494,3495,3496,3497,3498,3499,3500,9200,9201,9202,9203,9204,9205,9901,41601,41602,41603,41604,41605,41701,41702) for stage in (*TASKS[qid]['children'],qid))
RSP = {quest.ACCEPT_REQ:quest.ACCEPT_RSP,quest.CANCEL_REQ:quest.CANCEL_RSP,
       quest.COMMIT_REQ:quest.COMMIT_RSP}


def validate(row):
    allowed = {'quest', 'since', 'bits'}
    if type(row) is dict and 'completed' in row:
        allowed.add('completed')
        if row['completed'] is not True or row.get('quest') != PATH[-1]:
            raise ValueError('万象主线完成标记无效')
    if (type(row) is not dict or set(row) != allowed
            or type(row['quest']) is not int or row['quest'] not in TASKS
            or type(row['since']) is not int or not 0<row['since']<2**31
            or type(row['bits']) is not int or not 0<=row['bits']<=TASKS[row['quest']].get('terminal_done',completion_bits(TASKS[row['quest']]))):
        raise ValueError('万象主线进度无效')


def completion_bits(definition):
    return definition.get('scene_done',(1<<len(definition['targets']))-1)


def snapshot(row,level):
    qid = row['quest']
    finished = set(PATH[:PATH.index(qid)])
    if row.get('completed') or row['bits']==TASKS[qid].get('terminal_done',-1):
        return [],finished | {qid}
    parent = PARENTS.get(qid)
    held = []
    if parent:
        definition = TASKS[parent]
        counters = [int(stage in finished) for stage in definition['children']]
        held.append(quest.AcceptedQuest(parent,definition['chapter'],row['since'],row['since'],0,1,
                                      tuple(counters+[0]*(8-len(counters))),level,0,0))
    definition = TASKS[qid]
    members = definition['children']
    if 'scene_done' in definition:
        counters = [int(row['bits']==definition['scene_done'])]
    else:
        counters = ([1]*len(members) if members else
                    [(row['bits']>>i)&1 for i in range(len(definition['targets']))])
    held.append(quest.AcceptedQuest(qid,definition['chapter'],row['since'],row['since'],0,1,
                                  tuple(counters+[0]*(8-len(counters))),level,0,0))
    return held,finished


def add_npcs(catalog):
    for qid,definition in TASKS.items():
        mid = definition['map_id']
        people = [target for target in definition['targets'] if target['kind']=='QRT_NPC_TALK']
        if 'guide' in definition:
            people.append(definition['guide'])
        for target in people:
            manifest,_ = catalog.setdefault(mid,(dict(map_id=mid,npcs=[],definitions={}),dict(npcs={})))
            slot,tid = target['instance'],target['target']
            point = next((p for p in manifest['npcs'] if p['instance_id']==slot),None)
            if point is None:
                point = dict(instance_id=slot,template_id=tid,position={k:target[k] for k in ('x','y','z')},
                             fixed_height=True,heading=radians(target['direction']),layer=target['layer'],
                             wanxiang_stages=[])
                manifest['npcs'].append(point)
                manifest['definitions'].setdefault(str(tid),dict(id=tid,name=target['name'],type=1,
                                                      level=target['level'],avatar_id=target['avatar'],selectable=1))
            elif point['template_id']!=tid:
                raise ValueError(f'万象任务人物与地图实例冲突 {mid}/{slot}')
            elif 'wanxiang_stages' not in point:
                continue
            point['wanxiang_stages'].append(qid)
    for qid,definition in TASKS.items():
        if 'scene_npcs' not in definition:
            continue
        mid = definition['scene_map']
        scene = definition['scene_npcs']
        manifest,_ = catalog.setdefault(mid,(dict(map_id=mid,npcs=[],definitions={}),dict(npcs={})))
        manifest['definitions'].update(scene['definitions'])
        manifest['npcs'].extend(dict(point,heading=radians(point['direction']),wanxiang_stages=[qid])
                                for point in scene['npcs'])


class WanxiangMain:
    def __init__(self,quick):
        self.quick = quick
        self.gathering = None
        self.announced_visit = None

    def current(self):
        return self.quick.mall.store.state.story_opening.get('wanxiang')

    def prepare(self,state):
        from story_opening import story_path

        primary = state.story_opening
        if 'wanxiang' in primary:
            row = primary['wanxiang']
            if (row['quest'],row['bits'])==(9205,2):
                row.update(quest=17255,since=ceil(self.quick.clock()),bits=0)
                return True
            return False
        path = story_path(primary['quest'],primary.get('route'),late_pool=primary.get('late_pool',False))
        if 2646 not in path[:path.index(primary['quest'])]:
            return False
        primary['wanxiang'] = dict(quest=63012,since=ceil(self.quick.clock()),bits=0)
        return True

    def poll(self):
        quick = self.quick
        store = quick.mall.store
        row = self.current()
        if not row or not quick.c.scene_ready or store.state.travel['pending']:
            return self.gathering.cancel() if self.gathering else []
        qid = row['quest']
        definition = TASKS[qid]
        if row.get('completed') or row['bits']==definition.get('terminal_done',-1):
            return []
        world = quick.c.npcs
        if 'accept_transfer' in definition and not store.state.travel['instance']:
            from native_travel_catalog import tables, transfer_location
            transfer = definition['accept_transfer']
            token = sha256(f'wanxiang:{store.actor}:{qid}:{row["since"]}:transfer'.encode()).hexdigest()
            if store.state.travel['history'].get(token)!='complete':
                target = transfer_location(tables()[1][transfer['id']])
                target['layer'] = transfer['layer']
                return quick.c.travel.story_transfer(transfer['id'],target,token=token)
        if 'collect_skill' in definition and world.map_id==definition['map_id'] and not store.state.travel['instance']:
            from story_gathering import StoryGathering
            if self.gathering is None or (self.gathering.scene,self.gathering.quest)!=(world.scene,qid):
                self.gathering = StoryGathering(quick,qid,definition,branch='wanxiang')
            return self.gathering.poll()
        if self.gathering:
            from entity_protocol import build_leave
            previous,self.gathering = self.gathering,None
            if previous.scene==world.scene:
                return [*previous.cancel(),*(build_leave(actor) for actor in sorted(previous.visible))]
        if ('entry_region' in definition and row['bits']!=definition['scene_done']
                and world.map_id==definition['map_id'] and not store.state.travel['instance']
                and store.state.powers[0][0]>0):
            sample = world._refresh_native_position()
            area = definition['entry_region']
            if sample and sample['position'][3]==area['layer'] and contains_row(area,sample['physical_position']):
                from uuid import uuid4
                from native_travel_catalog import tables, transfer_location
                instances = quick.c.instances
                instances.travel.location.update(zip(('x','y','z','layer'),world.position))
                target = transfer_location(tables()[1][definition['scene_map']])
                if qid==64016:
                    from story_wanxiang_cloudsea import entry_location
                    target = entry_location(row['bits'])
                token,context = instances._reservation(definition['scene_map'],target,uuid4().bytes)
                return instances.travel.change_instance(target,context,token,[])
        if ('scene_done' in definition and row['bits']==definition['scene_done']
                and world.map_id==definition['map_id'] and not store.state.travel['instance']):
            if self.announced_visit==(qid,row['since']):
                return []
            self.announced_visit = qid,row['since']
            return [quest.build_events([(1,(qid,0,1,None))])]
        changed = []
        for i,t in enumerate(definition['targets']):
            if row['bits'] & (1<<i):
                continue
            if t['kind']=='QRT_LEVEL_UP':
                reached = quick.role['level']>=t['target']
            elif t['kind']=='QRT_LIFT_LEVEL_SEAL':
                from story_opening import LEVEL_SEAL_RELEASES
                reached = quick.clock()>=LEVEL_SEAL_RELEASES[t['target']]
            elif t['kind']=='QRT_WAIT':
                reached = quick.clock()>=row['since']+t['target']
            elif t['kind']=='QRT_ENTER_AREA' and world.map_id==definition['map_id'] and not store.state.travel['instance']:
                sample = world._refresh_native_position()
                reached = (sample and sample['position'][3]==t['layer']
                           and contains_row(t['region'],sample['physical_position']))
            else:
                continue
            if reached:
                changed.append((1,(qid,i,1,None)))
        if not changed:
            return []
        state = deepcopy(store.state)
        state.story_opening['wanxiang']['bits'] |= sum(1<<delta[1][1] for delta in changed)
        store._commit(state)
        return [quest.build_events(changed)]

    def handle(self,mid,inner,qid):
        quick = self.quick
        mall = quick.mall
        store = mall.store
        rsp = RSP.get(mid)
        try:
            state = deepcopy(store.state)
            row = state.story_opening.get('wanxiang')
            if not row or row['quest']!=qid or not quick.c.scene_ready or state.travel['pending']:
                raise ValueError('请先完成当前万象剧情桥段。')
            definition = TASKS[qid]
            if row['bits']==definition.get('terminal_done',-1):
                raise ValueError('当前万象主线已交付。')
            targets = definition['targets']
            world = quick.c.npcs
            if mid==quest.NPC_TALK_REQ:
                _,actor,index = quest.decode_talk(inner,mall.actor)
                point = world.interaction_point(actor)
                target = next(((i,t) for i,t in enumerate(targets)
                              if t['kind']=='QRT_NPC_TALK' and t['index']==index),None)
                if (not target or world.talking!=actor or not point or world.map_id!=definition['map_id']
                        or state.travel['instance'] or (point['template_id'],point['instance_id'])!=
                        (target[1]['target'],target[1]['instance'])):
                    raise ValueError('请与当前万象任务指定的人物交谈。')
                local = target[0]
                if row['bits'] & 1<<local:
                    return [quick.snapshot(store.state)]
                row['bits'] |= 1<<local
                store._commit(state)
                return [quest.build_events([(1,(qid,local,1,None))])]
            _,_,entry,mask = quest.decode_request(inner,mall.actor)
            if mid!=quest.COMMIT_REQ:
                raise ValueError('当前万象任务会自动接取。')
            if qid==41605:
                raise ValueError('活动2854原成功条件尚未闭合。')
            if (entry!=(0,()) or mask or row['bits']!=completion_bits(definition)
                    or 'scene_done' in definition and (state.travel['instance'] or world.map_id!=definition['map_id'])):
                raise ValueError('当前万象目标尚未完成。')
            terminal = qid==PATH[-1]
            if terminal and 'terminal_done' not in definition:
                raise ValueError('后续万象剧情尚未接入。')
            following = qid if terminal else PATH[PATH.index(qid)+1]
            row.update(quest=following,since=ceil(quick.clock()),bits=definition['terminal_done'] if terminal else 0)
            reward = definition.get('reward')
            if reward:
                state.wallets['bound_silver'] = state.wallets.get('bound_silver',0)+reward['silver']
                state.wallets['xiuwei'] = state.wallets.get('xiuwei',0)+reward['xiuwei']
                if reward.get('goods'):
                    from native_purchase_store import Offer
                    for item in reward['goods']:
                        offer = Offer(f'story.{qid}',item['id'],item['count'],'points',0,int(item['bound']))
                        store._offer(offer)
                        store._deliver(state,offer,1)
            store._commit(state)
            packets = [quest.build_result(rsp,qid,0)]
            parent = PARENTS.get(following)
            if parent and TASKS[parent]['children'][0]==following:
                packets.append(quest.build_result(quest.ACCEPT_RSP,parent,0))
            if not terminal and not TASKS[following]['children']:
                packets.append(quest.build_result(quest.ACCEPT_RSP,following,0))
            if reward:
                from jingmai_protocol import build_xiuwei_sync
                mall._restore()
                if reward.get('goods'):
                    packets.extend(mall.snapshot_packets())
                packets.extend((mall.money(),build_xiuwei_sync(state.wallets['xiuwei'])))
            packets.append(quick.snapshot(state))
            return packets
        except (ValueError,OSError) as error:
            return ([quest.build_result(rsp,qid,-1)] if rsp else []) + [
                build_system_chat(str(error),server_time=int(quick.clock())),quick.snapshot(store.state)]
