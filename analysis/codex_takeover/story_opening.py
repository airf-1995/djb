"""离线角色进入原生剧情的两个起点及其桥段。"""
import copy
import hashlib
import json
from math import ceil, cos, prod, radians, sin, tau
from pathlib import Path
import re

from story_gathering import (GATHER_QUESTS,BAG_QUESTS,PICKING_QUESTS,WEAPON_DELIVERY,WORLD_DROP_FIELDS,
                             StoryGathering,bag_item_targets)
from story_places import (BY_QUEST,SCHOOL_SCENES,SHARED_SCENES,YANLAI_TOWN,PANG_DUEL,
                          SYSTEM_STORY_SCENES,SYSTEM_STORY_PARENTS)
from story_changsheng_dream import MAP as DREAM_MAP, STAGES as DREAM_STAGES, PATH as DREAM_PATH
from story_shaolin_abbot import HISTORY as ABBOT_HISTORY
from story_travel_aid import AIDS
import story_wanxiang_main
import story_meditation_branch
import story_modern_entry
import story_cloud_village
from identity_fishing_regions import contains_row
from identity_fishing_waters import catalog as area_catalog
import actor_experience_state
import quest_protocol as quest
from actor_experience_rewards import commit_reward, ExperienceDeliveryError
from native_system_chat import build_system_chat

# QuestTable_jiuhua1 / QuestTable_Quest_935。桥段继承原目标索引。
# 已进入九华的角色从茶寮开始，创角过图任务不写入完成掩码。
JIUHUA = (31, 32, 1, 2, 3, 4, 17, 18, 19, 20, 6, 7, 21, 22, 8, 9, 10)
CLOUD_BRIDGE = (16201,16202,16203,16204,16205,2701,16501,16502,2801,2802,2901,2902)
CLOUD_CITY = (2700, 16822, 2661, 2662, 16816, 16817, 2663, 16818, 16819, 2664, 3302, 2665, 2666,*CLOUD_BRIDGE)
STAGES = {1: (31, 32), 8: (21, 22), 6: (17, 18, 19, 20), 2661: (16822,), 2663: (16816, 16817), 2664: (16818, 16819)}
STAGES.update({2701:CLOUD_BRIDGE[:5],2801:(16501,16502)})
WAIT = {2700: 1, 16816: 10,16204:20,16205:6,35090:10}
LATE_POOL_STAGES = (9527,9528,9529,9012,9013,9530,9531,9532,9533,9534,9014,9015)
CHAPTER_REPORT_FIELDS = {28830:'gaibang_28830_reported',28821:'gaibang_28821_reported',28814:'gaibang_28814_reported',28828:'gaibang_28828_reported',28826:'gaibang_28826_reported',39620:'shendao_39620_reported',36020:'wudu_36020_reported',28823:'gaibang_28823_reported',36019:'wudu_36019_reported',27075:'tangmen_27075_reported',28815:'gaibang_28815_reported',36011:'wudu_36011_reported',39619:'shendao_39619_reported',27055:'tangmen_27055_reported',36015:'wudu_36015_reported',28811:'gaibang_28811_reported',39616:'shendao_39616_reported',36014:'wudu_36014_reported',27140:'tangmen_27140_reported',39625:'shendao_39625_reported',36024:'wudu_36024_reported',27100:'tangmen_27100_reported',36022:'wudu_36022_reported',27060:'tangmen_27060_reported',39615:'shendao_39615_reported',36013:'wudu_36013_reported',28820:'gaibang_28820_reported',27040:'tangmen_reported',27125:'qinglong_head_reported',27085:'tangmen_27085_reported',27070:'tangmen_27070_reported',39622:'shendao_39622_reported',9009:'rescue_reported',9011:'ferry_reported',9017:'manor_cleared',9103:'ambush_reported',9105:'disguise_ready',9109:'coast_reported'}
COUNCIL_GATES = (18399,18355)
# LevelSealTable 的固定解封时间使用北京时间。
LEVEL_SEAL_RELEASES = {1:1430791200,2:1431223200,3:1434160800,4:1435888800,5:1438480800,6:1445392800,7:1467338400}
GATHER_REPORTS = {14508:(14507,),14403:(14507,),14512:(14511,),14404:(14511,),14576:(14533,),14415:(14533,),
                       14556:(14555,),14422:(14555,),14581:(14561,),14425:(14561,),14427:(14568,),
                       14572:(14570,),14582:(14570,14571),14428:(14570,14571),19802:(20480,20481,20482),19808:(20410,),
                       20428:(20427,),20429:(20427,20428),19817:(20427,20428),20432:(20431,),19818:(20431,),
                       20473:(20472,),19832:(20472,),20455:(20454,),20456:(20454,),20474:(20454,),19833:(20454,),18321:(18320,),18012:(18320,)}
MAP_INDEPENDENT_STAGES = {25339,25331,25098,5646,7421,7645,10827,10831,10832,11074,12729,12730,14435,14436,19841,25099,25416,25417,25420,25580,25581,25550,26006,26007,2160,2053,2240,2241,2620,2621,2630,2631,16110,16101,2640,2641,2645,2646,3301,3430,3431,3432,3442,3443,3450,17959,17960,17961,17965,17966,17990,18505,18510,18020,18125,18151,18152,3475,3476}
# 原燕云末项只有交付。水龙卷末项的等级目标占用进度1，进度2记交付。
MAP_INDEPENDENT_STAGES.update((18399,18355))
TERMINAL_STAGES = {2240:1,3476:2,2902:1}
PUBLIC_EVENT_COMPLETION = {17970:2,17975:1,17980:1,17985:1,18140:1,18141:1,18142:1,18143:1,18144:1,18148:1,**dict.fromkeys(DREAM_STAGES,2)}
MEDITATION_STAGES = {1854,3949,20474,27170,28854,30607,32634,35010,36508,39710}
# 这些原表 acceptEvent 仅播放对白、教学、章节画面或场景演出。
PRESENTATION_ON_ACCEPT = {
    28841,
    28896,
    39721,
    39720,
    39725,
    19814,19819,19820,19827,19830,19831,19834,19835,19837,19838,19841,18300,18301,18303,18304,18305,18306,18310,18311,25580,25581,25552,20454,20455,20456,20466,20467,20468,20469,20470,20471,20474,20475,20477,20478,25405,25408,
    7242,7352,7254,7383,7452,7457,7469,7501,7502,7507,7508,7631,
    7222,7223,7225,7236,7366,7450,7500,7630,1909,1911,1941,1916,1918,1919,1920,1921,1925,1926,1927,1929,5412,5413,5647,7201,7210,5651,3625,3628,5401,3613,3616,3617,3948,3619,3621,3623,5453,5645,3606,3947,3608,3909,18,20,1805,1807,1832,1833,1905,3605,3633,3917,3927,3949,3953,3954,25199,25202,
    27020,27026,27027,27032,27042,27058,27059,27061,27062,27071,27085,27120,27127,27130,27155,27160,27171,9001,28801,28802,30601,30604,30607,31200,31204,31241,
    31243,35001,35003,35068,35075,35079,35080,35081,35082,35086,35029,36007,36010,36526,36527,36012,36016,36017,36021,36022,36023,36524,36025,5419,39602,39623,39627,39728,5607,5407,5618,5660,5601,16205,16502,2801,25339,25331,
    25212,25214,32600,32636,32639,32617,32619,32424,32425,9549,9502,9503,9504,9506,9004,9005,9006,9022,9007,9132,9514,9515,9516,9518,9010,9520,9523,9524,9525,9526,9527,9528,9529,9013,9530,9532,9015,9535,9017,9018,9541,9113,9114,9116,9117,9118,9119,9124,9107,9129,9133,9134,9136,9137,9142,10831,30606,30610,30611,30612,30613,31209,31211,30615,31235,31236,31213,31249,
    31215,31216,31217,31218,31222,31224,31225,31226,30624,31228,31231,30629,31232,31234,30630,28815,28819,28823,28829,5411,10832,11062,11034,11035,11066,11037,11039,11040,11042,
    10827,11074,12631,12635,12717,12716,12713,12642,12711,12645,12647,12714,12649,12606,12657,12722,12668,12669,12671,12675,12676,12677,12614,12724,12692,12693,12694,12696,12700,12616,12701,12702,12703,12705,12706,12727,12729,12730,14501,14502,14503,14504,14505,14403,14507,14509,14513,14517,14519,14520,14577,14578,14579,14410,14526,14527,14530,14531,14532,14591,14592,14575,14533,14576,14534,14536,14538,14539,14540,14541,14542,
    14548,14549,14550,14551,14552,14555,14556,14557,14558,14580,14560,14561,14581,14562,14564,14566,14567,14569,14571,
    2630,16101,17959,17960,17961,17965,17966,17990,18505,18020,18125,18151,18152,20402,20403,20479,20480,20481,20482,20483,20484,25420,25422,25423,20404,20405,20406,20408,20409,20411,20412,20414,
}
GROUPS = {31: 900001, 32: 900001, 1: 1, 2: 1, 2700: 935, 16822: 900935, 2661: 935}
GROUPS.update({3: 1, 4: 1, 6: 1, 7: 1, 8: 1, 9: 1, 10: 1, 21: 900001, 22: 900001, 17: 900001, 18: 900001, 19: 900001, 20: 900001, 2662: 935, 2663: 935, 2664: 935,
               16816: 900935, 16817: 900935, 16818: 900935, 16819: 900935, 3302: 936, 2665: 936, 2666: 936})
GROUPS.update({qid:927 if qid in (2701,2801,2802,2901,2902) else 900927 for qid in CLOUD_BRIDGE})
TALKS = {31: {0: (10101010, 927)}, 32: {1: (10101003, 136), 2: (10101025, 143)},
         2665: {0:(10160048,249)}, 22: {0: (10101028, 212)}, 18: {1: (10101022, 133)}, 20: {4: (10101023, 134)}, 3: {0: (10101027, 146)}, 2662: {0: (10160010, 45)}, 16817: {1: (10160010, 45)}}
REWARDS = {int(k): v for k, v in json.loads((Path(__file__).parent/'static/story_quest_rewards.json').read_text('utf8')).items()}
PAID = {qid for qid, reward in REWARDS.items() if reward['experience']}
# 事件奖励与主任务奖励分开配置，在对应桥段提交成功时一次入账。
EVENT_REWARDS = {
    2666: (18914,7800,1500,(8103952,)),
    17956: (18942,7800,1500,(8109288,10610070,10517320,10517300)),
    26005: (18586,0,0,(10610070,10517320,10517300)),
}
EVENT_END = {**{qid: spec.done for qid, (_,spec) in BY_QUEST.items() if spec.event}, 17: 1, 21: 1, 16818: 1, 16822: 3, 16819: 10, 3302: 1, PANG_DUEL.quest: PANG_DUEL.done}
# 雪衣开场 AreaCfg 帧70998592：梦境光圈与主阁后续区域均对齐第0层。
DREAM_AREAS = (
    dict(shape='AREA_SHAPE_CIRCLE', x=137237, y=273083, radius=200),
    dict(shape='AREA_SHAPE_CIRCLE', x=138010, y=273243, radius=200),
)
# 16818的QRT_ENTER_AREA引用80010；任务导航标记不是成功区域。
MASTER_ENTRY_AREA = dict(shape='AREA_SHAPE_CIRCLE', x=174770, y=283874, radius=150)
MASTER_AREAS = {
    3: dict(shape='AREA_SHAPE_CIRCLE', x=126241, y=278986, radius=200),
    6: dict(shape='AREA_SHAPE_CIRCLE', x=126652, y=278971, radius=200),
    7: dict(shape='AREA_SHAPE_CIRCLE', x=128693, y=281499, radius=900),
}
# 云城 AreaCfg 帧299936385：三处均对齐第0层，石壁另限高差上下各200。
CLOUD_AREAS = {
    16201: dict(shape='AREA_SHAPE_CIRCLE', x=274770, y=106959, radius=800),
    16202: dict(shape='AREA_SHAPE_CIRCLE', x=253793, y=113416, radius=1000),
    16203: dict(shape='AREA_SHAPE_CIRCLE', x=250656, y=118803, radius=1500),
}
EVENT_END.update(dict.fromkeys((*CLOUD_AREAS,16501,16502),1))
EVENT_END[2802] = story_cloud_village.DONE
AREAS = {17: 80025, 21: 80026}
SCHOOLS = {int(k): v for k,v in json.loads((Path(__file__).parent/'static/story_school_openings.json').read_text('utf8')).items()}
HANGZHOU = json.loads((Path(__file__).parent/'static/story_hangzhou.json').read_text('utf8'))
SHAOLIN = json.loads((Path(__file__).parent/'static/story_shaolin.json').read_text('utf8'))
JIANGNAN = json.loads((Path(__file__).parent/'static/story_jiangnan.json').read_text('utf8'))
SHARED_STAGES = HANGZHOU | SHAOLIN | JIANGNAN
SCHOOL_OF = {}
SCHOOL_MAPS = {}
SCHOOL_TARGETS = {}
SCHOOL_PATHS = {}
SCHOOL_RADICES = {}
SCHOOL_KILL_STAGES = set()
KILL_TARGETS = {'QRT_KILL_MONSTER','QRT_KILL_MONSTER_ASSOCIATION'}
for career, school in SCHOOLS.items():
    stages = school['stages']
    sequence = []
    hangzhou = school.get('hangzhou', ())
    shared_parents=(*hangzhou,*school.get('jiangnan',()),*school.get('shaolin',()))
    for parent in (school['quest'], school['first'], *school.get('following', ()), *shared_parents):
        if parent in shared_parents:
            stages[str(parent)] = SHARED_STAGES[str(parent)]
            for child in stages[str(parent)]['children']:
                stages[str(child)] = SHARED_STAGES[str(child)]
        group = stages[str(parent)].get('chapter',361) if parent in hangzhou else 1 if parent == school['quest'] else stages[str(parent)].get('chapter',school['chapter'])
        children = tuple(stages[str(parent)]['children'])
        if children:
            STAGES[parent] = children
        for stage in (*children,parent):
            GROUPS[stage] = group if stage==parent else 900000+group
            if parent not in shared_parents:
                SCHOOL_OF[stage] = career
            SCHOOL_MAPS[stage] = stages[str(stage)].get('map_id',school['destination']['map_id'])
            targets = stages[str(stage)]['targets']
            SCHOOL_TARGETS[stage] = targets
            SCHOOL_RADICES[stage] = tuple(t['second']+1 if t['kind'] in KILL_TARGETS
                                           or stage in WORLD_DROP_FIELDS or stage in GATHER_QUESTS and 'points' in t else 2 for t in targets)
            if targets and all(t['kind'] in KILL_TARGETS for t in targets):
                SCHOOL_KILL_STAGES.add(stage)
            talks = {t['index']:(t['target'],t['instance']) for t in targets if t['kind']=='QRT_NPC_TALK'}
            if talks:
                TALKS[stage] = talks
            sequence.append(stage)
    SCHOOL_PATHS[career] = (*JIUHUA,*sequence)


def story_path(qid, route=None, *, late_pool=False):
    if str(qid) in SHARED_STAGES:
        # 只有长生曾在旧存档中进入少林公共章节，当时尚无门派字段。
        if route is None and str(qid) in SHAOLIN:
            route=12
        if type(route) is not int or qid not in SCHOOL_PATHS.get(route, ()):
            raise ValueError('主线缺少对应门派前置')
        path = SCHOOL_PATHS[route]
        if late_pool:
            pool,magnet = path.index(9015),path.index(9014)
            return (*path[:pool],*path[pool+1:magnet+1],9015,*path[magnet+1:])
        return path
    if qid in CLOUD_CITY:
        return CLOUD_CITY
    return SCHOOL_PATHS[SCHOOL_OF[qid]] if qid in SCHOOL_OF else JIUHUA


def acceptance_presentations(stage):
    # 首个子桥段与主任务同时接取。走完最后一个子桥段时，主任务早已接取。
    newly_accepted = [parent for parent,children in STAGES.items() if children[0] == stage]
    if stage not in STAGES:
        newly_accepted.append(stage)
    return [quest.build_result(quest.ACCEPT_RSP,qid,0) for qid in newly_accepted if qid in PRESENTATION_ON_ACCEPT]

SNOW_START = dict(map_id=13950, x=137237, y=273083, z=69022, layer=0, direction=0.0)


def tutorial_base_profile(profile,state):
    travel=getattr(state,'travel',None)
    if travel is None:return profile
    location=travel['instance'] or travel['location']
    map_id=location['map_id'] if location else profile.get('_story_initial_map')
    if map_id!=13950:return profile
    # 原Map13950 Enter/Leave与Buff20210008/202101159，完整行见既有
    # story_xueyi_tutorial_buff_resolution.json。沿现有本地属性规则替换基础层，
    # 装备与成长附加随后计算；不持久化数值、不叠层、不把教程增益计入功力。
    from native_growth_profile import apply_sources
    result=apply_sources(profile,[dict(primary=[0,0,0,0,0,-profile['primary'][5]],fight=[0]*169)])
    values={0:10000,1:700,2:500,3:500,5:2000,7:1000,8:1000,10:2000,
            37:1000,38:0,39:200,40:0,41:500,42:0,43:0,44:0,45:0,47:0,48:0,
            49:100,50:100,82:0,96:0,97:0,100:0,101:160}
    for index,value in values.items():result['fight'][index]=value
    for index in range(132,150):result['fight'][index]=0
    result['fight'][102]-=1
    result['powers'][0:2]=result['fight'][0:2]
    result['_story_tutorial_buffs']=(202101159,20210008)
    return result


def riddle_gift(inst,req):
    from npc_protocol import build_npc_function_response,build_npc_leave_talk
    from native_purchase_store import Offer,PurchaseError
    mall=inst.mall
    state=mall.store.state
    npc,fn=req['npc'],req['function_id']
    stage,mid,template,slot,item={1012006520:(35058,10031,10120065,16,10120004),
                                 1012002503:(35060,10031,10120025,210,10120003),
                                 1011903107:(32605,10002,10119031,2383,10511006)}[fn]
    rejected=[build_npc_function_response(npc,fn,error=-1)]
    point=inst.npcs.interaction_point(npc)
    if (not inst.gameplay or req['params'] or inst.context or state.travel['pending'] or state.powers[0][0]<=0
            or state.story_opening.get('quest')!=stage or state.story_opening['bits'] or inst.npcs.map_id!=mid
            or inst.npcs.talking!=npc or not point or (point['template_id'],point['instance_id'])!=(template,slot)):
        return rejected
    # 阿七、雨妾、轩辕十四的末级选项分别执行原功能事件组424、417、405。
    updated=copy.deepcopy(state)
    if not any(i.template_id==item for i in updated.items):
        offer=Offer(f'story.{stage}',item,1,'points',0,0)
        try:
            mall.store._offer(offer)
            mall.store._deliver(updated,offer,1)
        except PurchaseError as error:
            return [*rejected,build_system_chat(str(error),server_time=int(mall.store.wall_clock()))]
    updated.story_opening['bits']=1
    try:
        mall.store._commit(updated)
    except OSError as error:
        return [*rejected,build_system_chat(str(error),server_time=int(mall.store.wall_clock()))]
    mall._restore()
    inst.npcs.talking=None
    return [build_npc_function_response(npc,fn,error=0),build_npc_leave_talk(npc),*mall.snapshot_packets(),
            quest.build_events([(1,(stage,0,1,None))])]


def add_school_points(catalog, school):
    scenes = dict(school.get('scene_npcs',{}))
    if '25266' in school['stages']:
        scenes['13827']=SHAOLIN['25266']['scene_npcs']
    for mid,spec in SHARED_SCENES.items():
        if str(spec.quest) in school['stages']:
            stage = SHARED_STAGES[str(spec.quest)]
            scenes[mid] = (stage['scene_variants'][str(mid)] if 'scene_variants' in stage
                           else stage['scene_npcs'])
    world_scenes = [(int(key),scene,SCHOOL_SCENES[int(key)].quest) for key,scene in scenes.items()]
    if '2639' in school['stages']:
        world_scenes.append((250020,SHARED_STAGES['2639']['scene_npcs'],2639))
    for mid,scene,stage in world_scenes:
        manifest,_ = catalog.setdefault(mid,(dict(map_id=mid,npcs=[],definitions={}),dict(npcs={})))
        manifest['definitions'].update(scene['definitions'])
        for point in scene['npcs']:
            stages = {'story_stages':list(DREAM_STAGES)} if mid==DREAM_MAP else {'story_stage':stage}
            manifest['npcs'].append(dict(point,heading=radians(point['direction']),**stages))
    by_map = {}
    for stage, definition in school['stages'].items():
        stage_map = definition.get('npc_map_id', SCHOOL_MAPS[int(stage)])
        catalog.setdefault(stage_map,(dict(map_id=stage_map,npcs=[],definitions={}),dict(npcs={})))
        people = [t for t in definition['targets'] if t['kind'] == 'QRT_NPC_TALK']
        people.extend(t['use_on'] for t in definition['targets'] if 'use_on' in t)
        guide = definition.get('guide')
        if isinstance(guide, dict):
            people.append(guide)
        people.extend(definition.get('transport_npcs',()))
        people.extend(dict(t,medicine_mark=1<<i) for i,t in enumerate(definition.get('rescue_npcs',())))
        for t in people:
            mid=t.get('map_id',stage_map)
            if mid not in by_map:
                manifest,_=catalog.setdefault(mid,(dict(map_id=mid,npcs=[],definitions={}),dict(npcs={})))
                by_map[mid]=manifest,{p['instance_id']:p for p in manifest['npcs']}
            manifest,slots=by_map[mid]
            instance, template = t['instance'], t['target']
            if instance in slots:
                point = slots[instance]
                if point['template_id'] != template:
                    raise ValueError(f'门派剧情点与地图人物冲突 {mid}/{instance}')
                if 'story_stages' in point and int(stage) not in point['story_stages']:
                    point['story_stages'].append(int(stage))
                    if 'direction' in t:
                        point.setdefault('heading',radians(t['direction']))
            else:
                point = dict(instance_id=instance,template_id=template,position=dict(x=t['x'],y=t['y']),
                             story_stages=[int(stage)],layer=t.get('layer', school['destination']['layer']))
                if 'direction' in t:
                    point['heading']=radians(t['direction'])
                manifest['npcs'].append(point)
                slots[instance] = point
                manifest['definitions'].setdefault(str(template),dict(id=template,name=t['name'],level=t['level'],
                                                                      avatar_id=t['avatar'],selectable=1,type=1))
            if 'medicine_mark' in t:
                point['medicine_mark'] = t['medicine_mark']
                point['story_stages'] = [12704]
            if t.get('fixed_height'):
                point['fixed_height'] = True
                point['position']['z'] = t['z']


def add_jiuhua_points(manifest):
    # 九华 DesignerStats 实例坐标与 NpcTable 原模板一一对应。
    for stage, instance, template, name, level, avatar, x, y in (
        (31, 927, 10101010, '明月心', 10, 90002125, 270714, 361611),
        (32, 136, 10101003, '南宫无灭', 10, 90001464, 271978, 363461),
        (32, 143, 10101025, '司徒振廷', 15, 90001463, 272857, 363283),
        (2, 117, 10101007, '卢铁涵', 5, 90001479, 277819, 358488),
        (22, 212, 10101028, '僧人', 10, 90000456, 307988, 294977),
        (10, 137, 10101015, '燕南飞', 120, 90000517, 295434, 263436),
        (18, 133, 10101022, '孟延贤', 5, 90002762, 289014, 309249),
        (20, 134, 10101023, '孟延信', 5, 90002762, 302562, 301701),
        (3, 146, 10101027, '凌沐阳', 5, 10000335, 268376, 339183),
    ):
        manifest['npcs'].append(dict(instance_id=instance, template_id=template,
                                     position=dict(x=x, y=y), story_stage=stage))
        manifest['definitions'][str(template)] = dict(id=template, name=name, type=1, level=level,
                                                      avatar_id=avatar, selectable=1,
                                                      hide_condition='return qs.IsQuestCommitted(23628)' if stage==31 else '')


STORY_MOBS = {
    10001: {100363:(20101023,294541,308985),100364:(20101024,294541,308985)},
    10003: {26:(20117001,142242,107731)},
    13950: {23:(10160019,126940,278939),22:(10160016,126797,278731)},
}
STORY_MOBS[story_cloud_village.MAP] = story_cloud_village.COMBAT_POINTS
SCHOOL_BATTLE_MAPS = {}
SCHOOL_BATTLE_MAPS[story_cloud_village.MAP] = 11
STORY_MOBS[10010] = {int(key):tuple(point) for stage in ('5613','5442','5644','5645')
                     for key,point in HANGZHOU[stage]['combat_points'].items()}
for career, school in SCHOOLS.items():
    for map_id, groups in school.get('combat_groups', {}).items():
        SCHOOL_BATTLE_MAPS[int(map_id)] = career
        STORY_MOBS.setdefault(int(map_id),{}).update((int(key),tuple(point)) for key,point in groups.items())
STORY_MOB_DIRECTIONS = {}
STORY_MOB_LAYERS = {}
# 原母图23处怪群，每处1高手、4弟子；保留原组供任务归因，子槽独立保存战斗与死亡代际。
JIUHUA_WORLD_GROUPS = json.loads((Path(__file__).parent/'static/story_jiuhua_world_groups.json').read_text('utf8'))['groups']
STORY_MOBS[10001] = {int(g['InstanceID']):(int(g['TypeID']),int(g['AreaPosX']),int(g['AreaPosY']))
                     for g in JIUHUA_WORLD_GROUPS}
for definition in (JIANGNAN | SHAOLIN).values():
    if definition.get('drop_sources') or any(t['kind'] in KILL_TARGETS for t in definition['targets']):
        points=STORY_MOBS.setdefault(definition['map_id'],{})
        points.update((int(key),tuple(point)) for key,point in definition['combat_points'].items())
        STORY_MOB_DIRECTIONS.update(((definition['map_id'],int(key)),direction)
                                    for key,direction in definition.get('combat_directions',{}).items())
        STORY_MOB_LAYERS.update(((definition['map_id'],int(key)),layer)
                                for key,layer in definition.get('combat_layers',{}).items())

# 巴蜀原怪群以圆形内的生成范围定义成员，离线固定展开，兼容现有逐个单位的地形和击杀事务。
SCHOOL_BATTLE_MAPS[10005] = 4
STORY_MOBS[10005] = {}
for group, template, x, y, count, radius, layer in SCHOOLS[4]['combat_flocks']:
    for member in range(count):
        point = group if member == 0 else group*10 + member
        angle = member*tau/count
        distance = radius/2 if count > 1 else 0
        STORY_MOBS[10005][point] = (template, x+round(distance*cos(angle)), y+round(distance*sin(angle)))
        if layer:
            STORY_MOB_LAYERS[10005,point] = layer


def school_counts(qid, bits):
    if qid==12704:
        return [bits.bit_count()]
    if qid == 25082:
        # 第一个目标在母图交谈后一直保留，第二个目标等待完整的位面流程。
        return [int(bits>0),int(bits==EVENT_END[qid])]
    if qid == 25084 and bits >= ABBOT_HISTORY:
        return [1,1,1,int(bits==EVENT_END[qid])]
    # 每个目标占一位，进位值为要求数量加一；普通目标保持旧存档的二进制布局。
    counts = []
    for radix in SCHOOL_RADICES[qid]:
        bits, count = divmod(bits, radix)
        counts.append(count)
    return counts


def objective_ready(qid, bits, target):
    prior = target.get('after')
    if not prior:
        return True
    counts = school_counts(qid,bits)
    return all(counts[i]==SCHOOL_RADICES[qid][i]-1 for i in prior)


def credit_school_kill(row, map_id, point, template):
    if row.get('quest')==story_cloud_village.QUEST:
        return story_cloud_village.credit_kill(row,map_id,point,template)
    qid = row.get('quest')
    if SCHOOL_MAPS.get(qid) != map_id or point not in active_story_groups(row, map_id):
        return
    if STORY_MOBS[map_id][point][0] != template:
        return
    for i, (target, count) in enumerate(zip(SCHOOL_TARGETS[qid],school_counts(qid,row['bits']),strict=True)):
        if (target['kind'] not in KILL_TARGETS or target['target'] != template or
                count >= target['second'] or not objective_ready(qid,row['bits'],target)):
            continue
        if target['kind'] == 'QRT_KILL_MONSTER_ASSOCIATION' and point not in target.get('instances',(target['instance'],)):
            continue
        row['bits'] += prod(SCHOOL_RADICES[qid][:i])
        return

def add_story_mobs(world):
    if world.map_id==story_cloud_village.MAP:
        return story_cloud_village.add_mobs(world)
    if world.map_id == 10003:
        point, = (p for p in world.resource['points'] if p['point_id'] == 26 and p['template_id'] == 20117001)
        definition = world.definitions[point['definition_key']]
        world.points['26'] = dict(point, definition_key='story.28802', story_group=True)
        world.definitions['story.28802'] = dict(definition, spawn_allowed=True)
    originals = json.loads((Path(__file__).parent/'static/jiuhua_story_npcs.json').read_text('utf8'))
    mobs = dict(STORY_MOBS[world.map_id])
    members = {}
    if world.map_id == 10001:
        for group in JIUHUA_WORLD_GROUPS:
            source_point, count = int(group['InstanceID']), int(group['Count'])
            for member in range(count):
                point = source_point if member == 0 else source_point*10 + member
                angle = member*tau/count
                distance = int(group['AreaParam1'])/2 if count > 1 else 0
                mobs[point] = (int(group['TypeID']), int(group['AreaPosX'])+round(distance*cos(angle)),
                               int(group['AreaPosY'])+round(distance*sin(angle)))
                members[point] = dict(source_point=source_point, flock_id=int(group['FlockID']), group_member=member)
                STORY_MOB_DIRECTIONS[10001,point] = int(group['Direction'])
                STORY_MOB_LAYERS[10001,point] = int(group['AlignedLayer'])
    for group, (template,x,y) in mobs.items():
        if world.map_id==10003 and group==26:
            continue
        key = str(group)
        attrs = originals[str(template)]
        layer = STORY_MOB_LAYERS.get((world.map_id,group),0)
        if key in world.points:
            public = world.points[key]
            if (public['template_id'], public['x'], public['y'], public['layer']) != (template, x, y, layer):
                raise ValueError(f'地图 {world.map_id} 的剧情战斗点 {group} 与公共刷怪配置不符')
            world.points[key] = dict(public, story_credit=True)
            continue
        # 云城切磋仅给交手的两个实例使用敌对阵营；同门交谈 NPC 始终保持原交互。
        camp = 9 if world.map_id==13950 else int(attrs['dwGang'])
        world.definitions[key] = dict(name=attrs['szName'], hp=int(attrs['nMAX_HP']), level=int(attrs['nLevel']),
                                     camp=camp, nature=int(attrs['dwAttitude']), attributes=attrs,
                                     original_definition=dict(attributes=attrs), native_verified=False, spawn_allowed=True)
        direction = STORY_MOB_DIRECTIONS.get((world.map_id,group),
                    {10003:269,10005:269,10013:270,10034:270}.get(world.map_id,0))
        world.points[key] = dict(point_id=group, template_id=template, definition_key=key, layer=layer, x=x,y=y,
                                 heading_radians=radians(direction),
                                 respawn_seconds=4 if world.map_id==10001 else None,story_group=True)
        if group in members:
            world.points[key].update(members[group])


def active_story_groups(row, map_id):
    if row.get('quest')==story_cloud_village.QUEST:
        return story_cloud_village.active_groups(row,map_id)
    if map_id==10001 and row.get('quest')==19:
        elite,novice=divmod(row['bits'],9)
        needed = {template for template,ready in ((20101023,elite<2),(20101024,novice<8)) if ready}
        return {point for point,(template,_,_) in STORY_MOBS[10001].items() if template in needed}
    if map_id==13950 and row.get('quest')==16819:
        return {4:{23},5:{22}}.get(row['bits'],set())
    if map_id == 10003 and row.get('quest') == 28802:
        return set() if row['bits'] & 2 else {26}
    qid = row.get('quest')
    if SCHOOL_MAPS.get(qid) == map_id:
        if qid in WORLD_DROP_FIELDS:
            definition = SHARED_STAGES[str(qid)]
            if row['bits']+row.get(WORLD_DROP_FIELDS[qid],0) < definition['targets'][0]['second']:
                return {int(slot) for slot in definition['combat_points']}
            return set()
        targets = [t for t,count in zip(SCHOOL_TARGETS[qid],school_counts(qid,row['bits']))
                   if t['kind'] in KILL_TARGETS and count < t['second'] and objective_ready(qid,row['bits'],t)]
        templates = {t['target'] for t in targets if t['kind']=='QRT_KILL_MONSTER'}
        fixed = {point for t in targets if t['kind']=='QRT_KILL_MONSTER_ASSOCIATION'
                 for point in t.get('instances',(t['instance'],))}
        return fixed | {key for key,(template,_,_) in STORY_MOBS.get(map_id,{}).items() if template in templates}
    return set()


def restore_saved_story(row):
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==28830
            and 'gaibang_28830_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or not 0<=bits<8 or 'gaibang_28830_carry' in row:
            return row
        # 原两子：江山、江匡辞行后去杭州；旧后段区域事实仅在辞行交付时消费。
        if bits==7:
            return dict(row,bits=0,gaibang_28830_reported=True)
        if bits&3==3:
            return dict(row,quest=28841,bits=bits//4)
        restored = dict(row,quest=28840,bits=bits&3)
        if bits//4:
            restored['gaibang_28830_carry'] = bits//4
        return restored
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==28821
            and 'gaibang_28821_reported' not in row):
        bits = row.get('bits')
        if (type(bits) is not int or not 0<=bits<32
                or 'gaibang_28821_carry' in row or 'gaibang_28821_picked' in row):
            return row
        if 'picked' in row and (type(row['picked']) is not dict or not row['picked'].keys()<={'40025'}
                or len(row['picked'])>bits//8%2
                or any(type(t) is not int or t<=0 for t in row['picked'].values())):
            return row
        # 原四子：到湖、问讯、鱼饵与茶炉同子、回复；后段旧事实随成功交子消费。
        for child,shift,radix in ((28891,0,2),(28892,1,2),(28848,2,4)):
            completed = bits//(2**shift)%radix
            if completed<radix-1:
                restored = dict(row,quest=child,bits=completed)
                tail = bits//(2**shift*radix)
                if tail:
                    restored['gaibang_28821_carry'] = tail
                if child!=28848 and 'picked' in restored:
                    restored['gaibang_28821_picked'] = restored.pop('picked')
                return restored
        restored = dict(row,quest=28849,bits=0) if bits<31 else dict(row,bits=0,gaibang_28821_reported=True)
        restored.pop('picked',None)
        return restored
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==28814
            and 'gaibang_28814_reported' not in row):
        bits = row.get('bits')
        if (type(bits) is not int or not 0<=bits<24
                or 'gaibang_28814_carry' in row or 'gaibang_28814_picked' in row):
            return row
        if 'picked' in row and (type(row['picked']) is not dict
                or not row['picked'].keys()<={str(p[0]) for p in SCHOOL_TARGETS[28846][0]['points']}
                or len(row['picked'])>bits//2%6
                or any(type(t) is not int or t<=0 for t in row['picked'].values())):
            return row
        # 无picked的4/5是更早的交谈位旧档；延续原兼容，不将末谈位误认作两株药草。
        if 'picked' not in row and bits in (4,5):
            bits &= 1
        # 原三子：会合、五株散瘀兰、送药；尚未轮到的旧事实随交子逐段消费。
        if not bits%2:
            restored = dict(row,quest=28845,bits=0)
            if bits//2:
                restored['gaibang_28814_carry'] = bits//2
            if 'picked' in restored:
                restored['gaibang_28814_picked'] = restored.pop('picked')
            return restored
        if bits//2%6<5:
            restored = dict(row,quest=28846,bits=bits//2%6)
            if bits//12:
                restored['gaibang_28814_carry'] = bits//12
            return restored
        restored = dict(row,quest=28847,bits=bits//12) if bits<23 else dict(row,bits=0,gaibang_28814_reported=True)
        restored.pop('picked',None)
        return restored
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==28828
            and 'gaibang_28828_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or not 0<=bits<3072 or 'gaibang_28828_carry' in row:
            return row
        # 原两子：先区域，后三类5/15/15击杀；后子旧计数仅在前子成功交付时消费。
        if bits==3071:
            return dict(row,bits=0,gaibang_28828_reported=True)
        if bits&1:
            return dict(row,quest=28898,bits=bits//2)
        restored = dict(row,quest=28897,bits=0)
        if bits//2:
            restored['gaibang_28828_carry'] = bits//2
        return restored
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==28826
            and 'gaibang_28826_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or not 0<=bits<512 or 'gaibang_28826_carry' in row:
            return row
        # 原两子：先区域，后两类15击杀；后子旧计数仅在前子成功交付时消费。
        if bits==511:
            return dict(row,bits=0,gaibang_28826_reported=True)
        if bits&1:
            return dict(row,quest=28896,bits=bits//2)
        restored = dict(row,quest=28895,bits=0)
        if bits//2:
            restored['gaibang_28826_carry'] = bits//2
        return restored
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==39620
            and 'shendao_39620_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or not 0<=bits<22500 or 'shendao_39620_carry' in row:
            return row
        # 原两子分别为索引0/1和2/3/4；完整保留后段旧击杀计数。
        first,last = bits%100,bits//100
        if first<99:
            restored = dict(row,quest=39721,bits=first)
            if last:
                restored['shendao_39620_carry'] = last
            return restored
        if last<224:
            return dict(row,quest=39722,bits=last)
        return dict(row,bits=0,shendao_39620_reported=True)
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==36020
            and 'wudu_36020_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or not 0<=bits<450 or 'wudu_36020_carry' in row:
            return row
        # 原子序先区域索引3、再三类击杀索引0/1/2；保留所有后段旧计数。
        kills,area = bits%225,bits//225
        if not area:
            restored = dict(row,quest=36520,bits=0)
            if kills:
                restored['wudu_36020_carry'] = kills
            return restored
        if kills<224:
            return dict(row,quest=36521,bits=kills)
        return dict(row,bits=0,wudu_36020_reported=True)
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==28823
            and 'gaibang_28823_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or bits not in (0,1,2,3) or 'gaibang_28894_legacy_done' in row:
            return row
        if bits==3:
            return dict(row,bits=0,gaibang_28823_reported=True)
        restored = dict(row,quest=28894 if bits==1 else 29983,bits=0)
        if bits==2:
            restored['gaibang_28894_legacy_done'] = True
        return restored
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==36019
            and 'wudu_36019_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or not 0<=bits<208 or 'wudu_36019_carry' in row:
            return row
        # 原序蒙天方、后寨区域、两类击杀；后段旧计数只在前子成功交付时消费。
        pending = bits
        for child,radix in zip((36517,36518,36519),(2,2,52)):
            pending,completed = divmod(pending,radix)
            if completed<radix-1:
                restored = dict(row,quest=child,bits=completed)
                if pending:
                    restored['wudu_36019_carry'] = pending
                return restored
        return dict(row,bits=0,wudu_36019_reported=True)
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==27075
            and 'tangmen_27075_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or not 0<=bits<32 or 'tangmen_27075_carry' in row:
            return row
        # 原序(0/1/2)、3、4；首组三对话无组内顺序，后段事实逐成功交子消费。
        pending = bits
        for child,radix in zip((27076,27077,27078),(8,2,2)):
            pending,completed = divmod(pending,radix)
            if completed<radix-1:
                restored = dict(row,quest=child,bits=completed)
                if pending:
                    restored['tangmen_27075_carry'] = pending
                return restored
        return dict(row,bits=0,tangmen_27075_reported=True)
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==36011
            and 'wudu_36011_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or not 0<=bits<170 or 'wudu_36011_carry' in row:
            return row
        # 原首子为index2交谈；旧版index0/1的击杀计数留待交谈子提交后消费。
        talk,kills = divmod(bits,85)
        if talk:
            return dict(row,bits=0,wudu_36011_reported=True) if kills==84 else dict(row,quest=36527,bits=kills)
        restored = dict(row,quest=36526,bits=0)
        if kills:
            restored['wudu_36011_carry'] = kills
        return restored
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==39619
            and 'shendao_39619_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or bits not in (0,1,2,3) or 'shendao_39720_legacy_done' in row:
            return row
        # 原位0为阿暖、位1为密道区域；后段事实在前子交付成功后消费。
        if bits==3:
            return dict(row,bits=0,shendao_39619_reported=True)
        restored = dict(row,quest=39720 if bits==1 else 39719,bits=0)
        if bits==2:
            restored['shendao_39720_legacy_done'] = True
        return restored
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==28815
            and 'gaibang_28815_reported' not in row):
        bits = row.get('bits')
        if (type(bits) is not int or not 0<=bits<1008
                or 'gaibang_28815_carry' in row or 'gaibang_28815_picked' in row):
            return row
        if 'picked' in row and (type(row['picked']) is not dict or not row['picked'].keys()<={'40026'}
                or len(row['picked'])>bits//504
                or any(type(t) is not int or t<=0 for t in row['picked'].values())):
            return row
        # 原两子：(5/20)击杀同子；区域、方必穹、酒坛旧事实整组保留。
        last,first = divmod(bits,126)
        if first<125:
            restored = dict(row,quest=28874,bits=first)
            if last:
                restored['gaibang_28815_carry'] = last
            if 'picked' in restored:
                restored['gaibang_28815_picked'] = restored.pop('picked')
            return restored
        if last<7:
            return dict(row,quest=28875,bits=last)
        restored = dict(row,bits=0,gaibang_28815_reported=True)
        restored.pop('picked',None)
        return restored
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==27055
            and 'tangmen_27055_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or not 0<=bits<8320 or 'tangmen_27055_carry' in row:
            return row
        # 原序1、0、(2/3/4)、6、5；三类击杀同子，后段事实逐成功交子消费。
        pending = (bits//2%2)+2*(bits%2)+4*(bits//4%520)+2080*(bits//4160)+4160*(bits//2080%2)
        for child,radix in zip((27056,27057,27058,27059,27063),(2,2,520,2,2)):
            pending,completed = divmod(pending,radix)
            if completed<radix-1:
                restored = dict(row,quest=child,bits=completed)
                if pending:
                    restored['tangmen_27055_carry'] = pending
                return restored
        return dict(row,bits=0,tangmen_27055_reported=True)
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==36015
            and 'wudu_36015_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or not 0<=bits<93600 or 'wudu_36015_carry' in row:
            return row
        # 原三子：三组击杀、红料交谈、两组击杀；保留所有旧版后段计数。
        first,talk,last = bits%225,bits//225%2,bits//450
        if first<224:
            restored = dict(row,quest=36514,bits=first)
            carry = bits//225
        elif not talk:
            restored = dict(row,quest=36515,bits=0)
            carry = last
        elif last<207:
            return dict(row,quest=36516,bits=last)
        else:
            return dict(row,bits=0,wudu_36015_reported=True)
        if carry:
            restored['wudu_36015_carry'] = carry
        return restored
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==28811
            and 'gaibang_28811_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or not 0<=bits<8 or 'gaibang_28811_carry' in row:
            return row
        # 原序龙头阁、守山弟子、江山；后段旧事实只在前子成功交付时消费。
        if not bits&1:
            restored = dict(row,quest=28871,bits=0)
            carry = bits//2
        elif not bits&2:
            restored = dict(row,quest=28872,bits=0)
            carry = bits//4
        elif not bits&4:
            return dict(row,quest=28873,bits=0)
        else:
            return dict(row,bits=0,gaibang_28811_reported=True)
        if carry:
            restored['gaibang_28811_carry'] = carry
        return restored
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==39616
            and 'shendao_39616_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or not 0<=bits<8 or 'shendao_39616_carry' in row:
            return row
        # 原子序为区域索引2、路小佳索引0、孙浩然索引1。
        if not bits&4:
            restored = dict(row,quest=39716,bits=0)
            carry = bits&3
        elif not bits&1:
            restored = dict(row,quest=39717,bits=0)
            carry = bits>>1&1
        elif not bits&2:
            return dict(row,quest=39718,bits=0)
        else:
            return dict(row,bits=0,shendao_39616_reported=True)
        if carry:
            restored['shendao_39616_carry'] = carry
        return restored
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==36014
            and 'wudu_36014_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or bits not in (0,1,2,3) or 'liufenglan_36014_legacy_done' in row:
            return row
        # 原子段先进入百草间，再与柳凤兰交谈；旧位1可能已完成，交第一子后消费该记录。
        if bits==3:
            return dict(row,bits=0,wudu_36014_reported=True)
        restored = dict(row,quest=36513 if bits==1 else 36512,bits=0)
        if bits==2:
            restored['liufenglan_36014_legacy_done'] = True
        return restored
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==27140
            and 'tangmen_27140_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or not 0<=bits<16 or 'tangmen_27140_carry' in row:
            return row
        # 原序索引3、1、0、2；后段旧事实只在前子成功交付时消费。
        counts = (bits>>3&1,bits>>1&1,bits&1,bits>>2&1)
        for index,child in enumerate((27141,27142,27143,27144)):
            if not counts[index]:
                restored = dict(row,quest=child,bits=0)
                carry = sum(count<<i for i,count in enumerate(counts[index+1:]))
                if carry:
                    restored['tangmen_27140_carry'] = carry
                return restored
        return dict(row,bits=0,tangmen_27140_reported=True)
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==39625
            and 'shendao_39625_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or bits not in (0,1,2,3) or 'shendao_39726_legacy_done' in row:
            return row
        # 旧父位0为阿暖、位1为路小佳；后段交谈事实只在前子交付成功时消费。
        if bits==3:
            return dict(row,bits=0,shendao_39625_reported=True)
        restored = dict(row,quest=39726 if bits==1 else 39725,bits=0)
        if bits==2:
            restored['shendao_39726_legacy_done'] = True
        return restored
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==36024
            and 'wudu_36024_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or bits not in (0,1,2,3) or 'fangyufeng_36024_legacy_done' in row:
            return row
        # 原子段先蓝奉月，再方玉蜂；旧位1可能已完成，交第一子后消费该记录。
        if bits==3:
            return dict(row,bits=0,wudu_36024_reported=True)
        restored = dict(row,quest=36525 if bits==1 else 36524,bits=0)
        if bits==2:
            restored['fangyufeng_36024_legacy_done'] = True
        return restored
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==27100
            and 'tangmen_27100_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or not 0<=bits<8 or 'tangmen_27100_carry' in row:
            return row
        # 原序唐端、追踪区域、唐翔；后段旧事实只在前子交付成功时消费。
        if not bits&1:
            restored = dict(row,quest=27101,bits=0)
            carry = bits//2
        elif not bits&2:
            restored = dict(row,quest=27102,bits=0)
            carry = bits//4
        elif not bits&4:
            return dict(row,quest=27103,bits=0)
        else:
            return dict(row,bits=0,tangmen_27100_reported=True)
        if carry:
            restored['tangmen_27100_carry'] = carry
        return restored
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==36022
            and 'wudu_36022_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or bits not in (0,1,2,3) or 'bailiyanyang_36022_legacy_done' in row:
            return row
        # 原子段先方玉蜂(索引1)，再百里研阳(索引0)；保留旧位0的后段交谈。
        if bits==3:
            return dict(row,bits=0,wudu_36022_reported=True)
        restored = dict(row,quest=36523 if bits==2 else 36522,bits=0)
        if bits==1:
            restored['bailiyanyang_36022_legacy_done'] = True
        return restored
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==27060
            and 'tangmen_27060_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or not 0<=bits<10400 or 'tangmen_27060_carry' in row:
            return row
        # 旧父依次编码两组击杀及唐倪交谈；后段进度留到前子交付时消费。
        first,second,last = bits%52,bits//52%100,bits//5200
        if first<51:
            restored = dict(row,quest=27061,bits=first)
            carry = bits//52
        elif second<99:
            restored = dict(row,quest=27062,bits=second)
            carry = last
        elif not last:
            return dict(row,quest=27066,bits=0)
        else:
            return dict(row,bits=0,tangmen_27060_reported=True)
        if carry:
            restored['tangmen_27060_carry'] = carry
        return restored
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==39615
            and 'shendao_39615_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or bits not in (0,1,2,3) or 'shendao_39715_legacy_done' in row:
            return row
        # 旧父位0为冷君怡、位1为冷皓轩；后段已交谈事实由carry保留。
        if bits==3:
            return dict(row,bits=0,shendao_39615_reported=True)
        restored = dict(row,quest=39715 if bits==1 else 39714,bits=0)
        if bits==2:
            restored['shendao_39715_legacy_done'] = True
        return restored
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==36013
            and 'wudu_36013_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or bits not in (0,1,2,3) or 'bailiyanyang_legacy_done' in row:
            return row
        # 原子段先鬼草婆，再百里研阳；旧位1可能已完成，交第一子后消费该记录。
        if bits==3:
            return dict(row,bits=0,wudu_36013_reported=True)
        restored = dict(row,quest=36511 if bits==1 else 36510,bits=0)
        if bits==2:
            restored['bailiyanyang_legacy_done'] = True
        return restored
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==28820
            and 'gaibang_28820_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or bits not in (0,1):
            return row
        # 旧父唯一目标为10198；保留已交谈进度，迁移不补发奖励。
        return dict(row,quest=10198) if bits==0 else dict(row,bits=0,gaibang_28820_reported=True)
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==27070
            and 'tangmen_27070_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or bits not in (0,1,2,3) or 'wangzhijun_legacy_done' in row:
            return row
        # 旧父位0为报信、位1为区域；原桥段先回傀儡室，再向王郅君报信。
        if bits==3:
            return dict(row,bits=0,tangmen_27070_reported=True)
        restored = dict(row,quest=27072 if bits==2 else 27071,bits=0)
        if bits==1:
            restored['wangzhijun_legacy_done'] = True
        return restored
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==39622
            and 'shendao_39622_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or not 0<=bits<8:
            return row
        return dict(row,quest=39724) if bits<7 else dict(row,bits=0,shendao_39622_reported=True)
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==27125
            and 'qinglong_head_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or bits not in (0,1):
            return row
        # 旧父唯一目标即27127；已击败只恢复父交付资格，不补发奖励。
        return dict(row,quest=27127) if bits==0 else dict(row,bits=0,qinglong_head_reported=True)
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==27085
            and 'tangmen_27085_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or bits not in (0,1):
            return row
        if bits==1:
            return dict(row,bits=0,tangmen_27085_reported=True)
        return dict(row,quest=27086,bits=0)
    if (type(row) is dict and type(row.get('quest')) is int and row['quest']==27040
            and 'tangmen_reported' not in row):
        bits = row.get('bits')
        if type(bits) is not int or bits not in (0,1,2,3) or 'tangni_legacy_done' in row:
            return row
        # 旧父位0为唐倪、位1为唐翔；恢复原桥段顺序为唐翔、唐倪。
        if bits==3:
            return dict(row,bits=0,tangmen_reported=True)
        restored = dict(row,quest=27042 if bits==2 else 27041,bits=0)
        if bits==1:
            restored['tangni_legacy_done'] = True
        return restored
    if type(row) is dict and type(row.get('bits')) is int and row['bits']==0:
        qid = row.get('quest')
        field = CHAPTER_REPORT_FIELDS.get(qid) if type(qid) is int else None
        if field and field not in row:
            # 旧存档停在主任务占位，尚未接取原首个桥段。
            return dict(row,quest=STAGES[qid][0])
    if type(row) is dict and type(row.get('quest')) is int and row['quest'] in LATE_POOL_STAGES and 'late_pool' not in row:
        # 已进入桃源至三清，或已接取旧版后排的9015时，按原保存进度补完青龙潭。
        qid = row['quest']
        previous = story_path(qid,row.get('route'),late_pool=True)
        tokens = reward_tokens(row)
        if type(tokens) is list and len(tokens)==len(set(previous[:previous.index(qid)]) & PAID):
            return dict(row,late_pool=True)
    if (type(row) is dict and type(row.get('quest')) is int and row['quest'] in GROUPS
            and 'council_legacy' not in row):
        qid = row['quest']
        path = story_path(qid,row.get('route'),late_pool=row.get('late_pool',False))
        past = set(path[:path.index(qid)])
        tokens = reward_tokens(row)
        if (set(COUNCIL_GATES)<=past and type(tokens) is list
                and len(tokens)==len(past & PAID)-len(COUNCIL_GATES)):
            # 旧版在议事后直接进入18029，没有这两项奖励回执；保留已过剧情且不补发奖励。
            return dict(row,council_legacy=True)
    return row


def reward_tokens(row):
    receipt = row.get('receipt', '')
    if isinstance(receipt, str):
        return [receipt] if receipt else []
    return receipt


def validate(row, *, quick_committed=()):
    if row == {}:
        return
    keys = {'quest', 'since', 'bits', 'receipt'}
    if type(row) is dict and 'skill_grants' in row:
        keys.add('skill_grants')
    if type(row) is dict and 'wanxiang' in row:
        keys.add('wanxiang')
        story_wanxiang_main.validate(row['wanxiang'])
    if type(row) is dict and story_meditation_branch.FIELD in row:
        keys.add(story_meditation_branch.FIELD)
        story_meditation_branch.validate(row[story_meditation_branch.FIELD])
    if type(row) is dict and story_modern_entry.FIELD in row:
        keys.add(story_modern_entry.FIELD)
        story_modern_entry.validate(row[story_modern_entry.FIELD])
    if type(row) is dict and 'council_legacy' in row:
        keys.add('council_legacy')
        if row['council_legacy'] is not True:
            raise ValueError('秦川旧版交付记录无效')
    if type(row) is dict:
        for chapter,field in CHAPTER_REPORT_FIELDS.items():
            if field in row:
                keys.add(field)
                if row.get('quest')!=chapter or row[field] is not True:
                    raise ValueError('桥段交付记录与当前任务不符')
    if type(row) is dict and 'shendao_39620_carry' in row:
        keys.add('shendao_39620_carry')
        carry = row['shendao_39620_carry']
        if row.get('quest')!=39721 or type(carry) is not int or not 0<carry<225:
            raise ValueError('出鞘之刀旧版后段计数与当前桥段不符')
    if type(row) is dict and 'shendao_39616_carry' in row:
        keys.add('shendao_39616_carry')
        carry = row['shendao_39616_carry']
        if (type(carry) is not int or carry not in
                ({39716:(1,2,3),39717:(1,)}.get(row.get('quest'),()))):
            raise ValueError('春风化雨旧版后段记录与当前桥段不符')
    if type(row) is dict and 'taibai_3949_finish_transfer' in row:
        keys.add('taibai_3949_finish_transfer')
        if row.get('quest')!=3951 or row['taibai_3949_finish_transfer'] is not True:
            raise ValueError('灵犀一动完成传送记录与当前桥段不符')
    if type(row) is dict and 'tangmen_27029_finish_transfer' in row:
        keys.add('tangmen_27029_finish_transfer')
        if row.get('quest')!=27036 or row['tangmen_27029_finish_transfer'] is not True:
            raise ValueError('如诗如雨完成传送记录与当前桥段不符')
    if type(row) is dict and 'shendao_39720_finish_transfer' in row:
        keys.add('shendao_39720_finish_transfer')
        if (row.get('quest')!=39619 or row['shendao_39720_finish_transfer'] is not True
                or row.get('shendao_39619_reported') is not True):
            raise ValueError('密道完成传送记录与当前桥段不符')
    if type(row) is dict and 'shendao_39720_legacy_done' in row:
        keys.add('shendao_39720_legacy_done')
        if row.get('quest')!=39719 or row['shendao_39720_legacy_done'] is not True:
            raise ValueError('密道旧版区域记录与当前桥段不符')
    if type(row) is dict and 'shendao_39726_legacy_done' in row:
        keys.add('shendao_39726_legacy_done')
        if row.get('quest')!=39725 or row['shendao_39726_legacy_done'] is not True:
            raise ValueError('路小佳旧版交谈记录与当前桥段不符')
    if type(row) is dict and 'shendao_39715_legacy_done' in row:
        keys.add('shendao_39715_legacy_done')
        if row.get('quest')!=39714 or row['shendao_39715_legacy_done'] is not True:
            raise ValueError('冷皓轩旧版交谈记录与当前桥段不符')
    if type(row) is dict and 'bailiyanyang_36022_legacy_done' in row:
        keys.add('bailiyanyang_36022_legacy_done')
        if row.get('quest')!=36522 or row['bailiyanyang_36022_legacy_done'] is not True:
            raise ValueError('百里研阳旧版交谈记录与当前桥段不符')
    if type(row) is dict and 'bailiyanyang_legacy_done' in row:
        keys.add('bailiyanyang_legacy_done')
        if row.get('quest')!=36510 or row['bailiyanyang_legacy_done'] is not True:
            raise ValueError('百里研阳旧版交谈记录与当前桥段不符')
    if type(row) is dict and 'gaibang_28830_carry' in row:
        keys.add('gaibang_28830_carry')
        carry = row['gaibang_28830_carry']
        if row.get('quest')!=28840 or type(carry) is not int or carry!=1:
            raise ValueError('辞别师门旧版杭州区域记录与当前桥段不符')
    if type(row) is dict and 'gaibang_28814_carry' in row:
        keys.add('gaibang_28814_carry')
        carry = row['gaibang_28814_carry']
        owner = row.get('quest')
        if (owner not in (28845,28846) or type(carry) is not int
                or not 0<carry<(12 if owner==28845 else 2)):
            raise ValueError('寻找江山旧版后段进度与当前桥段不符')
    if type(row) is dict and 'gaibang_28814_picked' in row:
        keys.add('gaibang_28814_picked')
        picked = row['gaibang_28814_picked']
        if (row.get('quest')!=28845 or type(picked) is not dict
                or not picked.keys()<={str(p[0]) for p in SCHOOL_TARGETS[28846][0]['points']}
                or len(picked)>row.get('gaibang_28814_carry',0)%6
                or any(type(t) is not int or t<=0 for t in picked.values())):
            raise ValueError('寻找江山旧版采集记录与后段进度不符')
    if type(row) is dict and 'gaibang_28821_carry' in row:
        keys.add('gaibang_28821_carry')
        carry = row['gaibang_28821_carry']
        owner = row.get('quest')
        if (owner not in (28891,28892,28848) or type(carry) is not int
                or not 0<carry<{28891:16,28892:8,28848:2}[owner]):
            raise ValueError('前往隐湖旧版后段进度与当前桥段不符')
    if type(row) is dict and 'gaibang_28821_picked' in row:
        keys.add('gaibang_28821_picked')
        picked = row['gaibang_28821_picked']
        owner = row.get('quest')
        if (owner not in (28891,28892) or type(picked) is not dict or not picked.keys()<={'40025'}
                or len(picked)>row.get('gaibang_28821_carry',0)//(4 if owner==28891 else 2)%2
                or any(type(t) is not int or t<=0 for t in picked.values())):
            raise ValueError('前往隐湖旧版茶炉记录与后段进度不符')
    if type(row) is dict and 'gaibang_28815_carry' in row:
        keys.add('gaibang_28815_carry')
        carry = row['gaibang_28815_carry']
        if row.get('quest')!=28874 or type(carry) is not int or not 0<carry<8:
            raise ValueError('夺青竹令旧版后段进度与当前桥段不符')
    if type(row) is dict and 'gaibang_28815_picked' in row:
        keys.add('gaibang_28815_picked')
        picked = row['gaibang_28815_picked']
        if (row.get('quest')!=28874 or type(picked) is not dict or not picked.keys()<={'40026'}
                or len(picked)>row.get('gaibang_28815_carry',0)//4
                or any(type(t) is not int or t<=0 for t in picked.values())):
            raise ValueError('夺青竹令旧版采集记录与后段进度不符')
    if type(row) is dict and 'gaibang_28894_legacy_done' in row:
        keys.add('gaibang_28894_legacy_done')
        if row.get('quest')!=29983 or row['gaibang_28894_legacy_done'] is not True:
            raise ValueError('莫奇师叔旧版交谈记录与当前桥段不符')
    if type(row) is dict and 'gaibang_28826_carry' in row:
        keys.add('gaibang_28826_carry')
        carry = row['gaibang_28826_carry']
        if row.get('quest')!=28895 or type(carry) is not int or not 0<carry<256:
            raise ValueError('红梅小筑旧版击杀进度与当前桥段不符')
    if type(row) is dict and 'gaibang_28828_carry' in row:
        keys.add('gaibang_28828_carry')
        carry = row['gaibang_28828_carry']
        if row.get('quest')!=28897 or type(carry) is not int or not 0<carry<1536:
            raise ValueError('赶赴祖祠旧版击杀进度与当前桥段不符')
    if type(row) is dict and 'gaibang_28811_carry' in row:
        keys.add('gaibang_28811_carry')
        carry = row['gaibang_28811_carry']
        if (row.get('quest') not in (28871,28872) or type(carry) is not int
                or not 0<carry<(4 if row['quest']==28871 else 2)):
            raise ValueError('打探消息旧版后段进度与当前桥段不符')
    if type(row) is dict and 'tangmen_27075_carry' in row:
        keys.add('tangmen_27075_carry')
        carry = row['tangmen_27075_carry']
        limits = {27076:4,27077:2}
        if (row.get('quest') not in limits or type(carry) is not int
                or not 0<carry<limits[row['quest']]):
            raise ValueError('危机四伏旧版后段进度与当前桥段不符')
    if type(row) is dict and 'tangmen_27055_carry' in row:
        keys.add('tangmen_27055_carry')
        carry = row['tangmen_27055_carry']
        limits = {27056:4160,27057:2080,27058:4,27059:2}
        if (row.get('quest') not in limits or type(carry) is not int
                or not 0<carry<limits[row['quest']]):
            raise ValueError('一线参天旧版后段进度与当前桥段不符')
    if type(row) is dict and 'tangmen_27140_carry' in row:
        keys.add('tangmen_27140_carry')
        carry = row['tangmen_27140_carry']
        if (row.get('quest') not in (27141,27142,27143) or type(carry) is not int
                or not 0<carry<(8 if row['quest']==27141 else 4 if row['quest']==27142 else 2)):
            raise ValueError('尘埃落定旧版后段进度与当前桥段不符')
    if type(row) is dict and 'tangmen_27100_carry' in row:
        keys.add('tangmen_27100_carry')
        carry = row['tangmen_27100_carry']
        if (row.get('quest') not in (27101,27102) or type(carry) is not int
                or not 0<carry<(4 if row['quest']==27101 else 2)):
            raise ValueError('穷追不舍旧版后段进度与当前桥段不符')
    if type(row) is dict and 'tangmen_27060_carry' in row:
        keys.add('tangmen_27060_carry')
        carry = row['tangmen_27060_carry']
        if (row.get('quest') not in (27061,27062) or type(carry) is not int
                or not 0<carry<(200 if row['quest']==27061 else 2)):
            raise ValueError('追魂索命旧版后段进度与当前桥段不符')
    if type(row) is dict and 'fangyufeng_36024_legacy_done' in row:
        keys.add('fangyufeng_36024_legacy_done')
        if row.get('quest')!=36524 or row['fangyufeng_36024_legacy_done'] is not True:
            raise ValueError('方玉蜂旧版交谈记录与当前桥段不符')
    if type(row) is dict and 'liufenglan_36014_legacy_done' in row:
        keys.add('liufenglan_36014_legacy_done')
        if row.get('quest')!=36512 or row['liufenglan_36014_legacy_done'] is not True:
            raise ValueError('柳凤兰旧版交谈记录与当前桥段不符')
    if type(row) is dict and 'wudu_36015_carry' in row:
        keys.add('wudu_36015_carry')
        carry = row['wudu_36015_carry']
        if (row.get('quest') not in (36514,36515) or type(carry) is not int
                or not 0<carry<(416 if row['quest']==36514 else 208)):
            raise ValueError('飞蛾赴火旧版后段进度与当前桥段不符')
    if type(row) is dict and 'wudu_36526_finish_transfer' in row:
        keys.add('wudu_36526_finish_transfer')
        if row.get('quest')!=36527 or row['wudu_36526_finish_transfer'] is not True:
            raise ValueError('研阳奉月完成传送记录与当前桥段不符')
    if type(row) is dict and 'wudu_36011_carry' in row:
        keys.add('wudu_36011_carry')
        carry = row['wudu_36011_carry']
        if row.get('quest')!=36526 or type(carry) is not int or not 0<carry<85:
            raise ValueError('虽远必诛旧版击杀进度与当前桥段不符')
    if type(row) is dict and 'wudu_36019_carry' in row:
        keys.add('wudu_36019_carry')
        carry = row['wudu_36019_carry']
        if (row.get('quest') not in (36517,36518) or type(carry) is not int
                or not 0<carry<(104 if row['quest']==36517 else 52)):
            raise ValueError('七巧化骨旧版后段进度与当前桥段不符')
    if type(row) is dict and 'wudu_36020_carry' in row:
        keys.add('wudu_36020_carry')
        carry = row['wudu_36020_carry']
        if row.get('quest')!=36520 or type(carry) is not int or not 0<carry<225:
            raise ValueError('血魂毒砂旧版击杀进度与当前桥段不符')
    if type(row) is dict and 'wangzhijun_legacy_done' in row:
        keys.add('wangzhijun_legacy_done')
        if row.get('quest')!=27071 or row['wangzhijun_legacy_done'] is not True:
            raise ValueError('王郅君旧版报信记录与当前桥段不符')
    if type(row) is dict and 'tangni_legacy_done' in row:
        keys.add('tangni_legacy_done')
        if row.get('quest')!=27041 or row['tangni_legacy_done'] is not True:
            raise ValueError('唐倪旧版交谈记录与当前桥段不符')
    if type(row) is dict and 'late_pool' in row:
        keys.add('late_pool')
        if row.get('quest') not in LATE_POOL_STAGES or row['late_pool'] is not True:
            raise ValueError('青龙潭补做记录与当前任务不符')
    if type(row) is dict and 'meridian_mail' in row:
        keys.add('meridian_mail')
    if type(row) is dict and 'crossing_at' in row:
        keys.add('crossing_at')
        if row.get('quest')!=7222 or type(row['crossing_at']) is not int or not 0<row['crossing_at']<2**42:
            raise ValueError('渡江助力记录与当前桥段不符')
    if type(row) is dict:
        for field,stages in (('tower_at',(7241,7242)),('flight_at',(7242,7243))):
            if field in row:
                keys.add(field)
                if (row.get('quest') not in stages or type(row[field]) is not int or not 0<row[field]<2**42
                        or 'tower_at' in row and 'flight_at' in row
                        or field=='flight_at' and row['quest']==7242 and row.get('bits')!=1):
                    raise ValueError('云碧塔轻功记录与当前桥段不符')
    if type(row) is dict:
        for field, stages in (('cliff_at',(27090,)),('suixing_return_at',(27141,27142,27143,27144,27140)),('tianjue_at',(11052,))):
            if field in row:
                keys.add(field)
                if row.get('quest') not in stages or type(row[field]) is not int or not 0<row[field]<2**42:
                    raise ValueError('轻功助力记录与当前桥段不符')
    if type(row) is dict and 'descent_at' in row:
        keys.add('descent_at')
        if (type(row['descent_at']) is not int or not 0<row['descent_at']<2**42 or
                not (row.get('quest')==3936 and row.get('bits')==1 or row.get('quest')==3937)):
            raise ValueError('太白下山助力记录与当前桥段不符')
    if type(row) is dict and row.get('quest') in PICKING_QUESTS and 'picked' in row:
        keys.add('picked')
        qid=row['quest']
        targets=SCHOOL_TARGETS[qid]
        slots={str(p[0]) for t in targets for p in t.get('points',())}
        picked=row['picked']
        if (type(picked) is not dict or not picked.keys()<=slots or type(row.get('bits')) is not int
                or (qid not in BAG_QUESTS and any(sum(str(p[0]) in picked for p in t.get('points',()))>count
                       for t,count in zip(targets,school_counts(qid,row['bits']))))
                or any(type(t) is not int or t<=0 for t in picked.values())):
            raise ValueError('剧情采集记录无效')
    if type(row) is dict:
        for stage,field in WORLD_DROP_FIELDS.items():
            if field in row:
                keys.add(field)
                if row.get('quest')!=stage or type(row[field]) is not int or not 1<=row[field]<=SCHOOL_TARGETS[stage][0]['second']:
                    raise ValueError(f'剧情任务 {stage} 的待领取掉落记录无效')
    if type(row) is dict and 'shortcut_at' in row:
        keys.add('shortcut_at')
        if row.get('quest')!=12701 or type(row['shortcut_at']) is not int or not 0<row['shortcut_at']<2**31:
            raise ValueError('血衣楼轻功助力记录无效')
    if type(row) is dict and (str(row.get('quest')) in HANGZHOU or str(row.get('quest')) in JIANGNAN or
                              str(row.get('quest')) in SHAOLIN and 'route' in row):
        keys.add('route')
    if (type(row) is not dict or set(row) != keys
            or type(row['quest']) is not int or row['quest'] not in GROUPS
            or type(row['since']) is not int or not 0 < row['since'] < 2**31
            or type(row['bits']) is not int):
        raise ValueError('无效的开场剧情进度')
    qid = row['quest']
    if qid==12704:
        limit = 1 << len(SHARED_STAGES['12704']['rescue_npcs'])
        if row['bits'].bit_count()>SCHOOL_TARGETS[qid][0]['second']:
            raise ValueError('解救人数超过原任务要求')
    elif qid in EVENT_END:
        limit = EVENT_END[qid] + 1
    elif qid in TERMINAL_STAGES:
        limit = TERMINAL_STAGES[qid] + 1
    elif qid in SCHOOL_RADICES:
        limit = prod(SCHOOL_RADICES[qid])
    elif qid==2901:
        limit = 8
    else:
        limit = 27 if qid == 19 else 1 << len(TALKS.get(qid, {}))
    if not 0 <= row['bits'] < limit:
        raise ValueError('开场剧情目标计数不符')
    tokens = reward_tokens(row)
    path = story_path(qid,row.get('route'),late_pool=row.get('late_pool',False))
    if 'meridian_mail' in row:
        from story_meridians import BOOKS
        mail=row['meridian_mail']
        if (not (qid==43436 and row['bits']==EVENT_END[qid] or 43436 in path[:path.index(qid)])
                or type(mail) is not dict or set(mail)!={'items','sent','read_at','claimed'}
                or type(mail['items']) is not list or not mail['items']
                or any(type(i) is not int or i not in BOOKS for i in mail['items'])
                or len(set(mail['items']))!=len(mail['items'])
                or type(mail['sent']) is not int or not 0<mail['sent']<2**31
                or type(mail['read_at']) is not int or mail['read_at']!=0 and not mail['sent']<=mail['read_at']<2**31
                or type(mail['claimed']) is not bool or mail['claimed'] and not mail['read_at']):
            raise ValueError('江湖助力的剧情道具邮件无效')
    past = path[:path.index(qid)]
    if 'skill_grants' in row:
        from story_skill_rewards import validate as validate_skill_grants
        validate_skill_grants(row, rows(row, 200, row['since'])[1] | set(quick_committed))
    if 'wanxiang' in row and 2646 not in past:
        raise ValueError('万象主线缺少侠客岛章末前置')
    if story_modern_entry.FIELD in row and story_modern_entry.DATA['entry']['prerequisite'] not in past:
        raise ValueError('巴蜀公共主线缺少2053交付前置')
    if story_meditation_branch.FIELD in row:
        branch = row[story_meditation_branch.FIELD]
        if story_meditation_branch.TASKS[branch['quest']]['prerequisite'] not in past:
            raise ValueError('门派修行缺少对应主线前置')
    paid = (set(past) & PAID) - set(quick_committed)
    if 'council_legacy' in row:
        if not set(COUNCIL_GATES)<=set(past):
            raise ValueError('秦川旧版交付记录缺少已过议事前置')
        paid.difference_update(COUNCIL_GATES)
    if type(tokens) is not list or len(tokens) != len(paid):
        raise ValueError('开场剧情奖励回执不符')
    if any(type(t) is not str or re.fullmatch(r'[0-9a-f]{32}\.[0-9a-f]{64}', t) is None for t in tokens) or len(set(tokens)) != len(tokens):
        raise ValueError('开场剧情奖励回执格式不符')


def rows(progress, level, now):
    if not progress:
        return [], set()
    qid = progress['quest']
    path = story_path(qid,progress.get('route'),late_pool=progress.get('late_pool',False))
    finished = set(path[:path.index(qid)])
    held = []
    if story_meditation_branch.FIELD in progress:
        held,branch_done = story_meditation_branch.snapshot(progress[story_meditation_branch.FIELD],level)
        finished.update(branch_done)
    if 'wanxiang' in progress:
        branch_held,branch_done = story_wanxiang_main.snapshot(progress['wanxiang'],level)
        held.extend(branch_held)
        finished.update(branch_done)
    if story_modern_entry.FIELD in progress:
        branch_held,branch_done = story_modern_entry.snapshot(progress[story_modern_entry.FIELD],level)
        held.extend(branch_held)
        finished.update(branch_done)
    if qid in TERMINAL_STAGES and progress['bits']==TERMINAL_STAGES[qid]:
        return held, finished | {qid}
    counters = [0] * 8
    def accepted(identity, values):
        return quest.AcceptedQuest(identity, GROUPS[identity], progress['since'], progress['since'],
                                   0, 1, tuple(values), level, 0, 0)
    for parent, children in STAGES.items():
        if qid == parent or qid in children:
            counters[:len(children)] = [int(n in finished) for n in children]
            held.append(accepted(parent, counters))
    if qid not in STAGES:
        counters = [0] * 8
        if qid in SCHOOL_TARGETS:
            counts = school_counts(qid, progress['bits'])
            counters[:len(counts)] = counts
        elif qid in TALKS:
            for i in range(len(TALKS[qid])):
                counters[i] = (progress['bits'] >> i) & 1
        elif qid==2901:
            counters[:3] = [(progress['bits']>>i)&1 for i in range(3)]
        if qid in WAIT:
            counters[0] = int(now >= progress['since'] + WAIT[qid])
        if qid in EVENT_END and qid not in (25082,25084):
            goal_count = PUBLIC_EVENT_COMPLETION.get(qid,1)
            counters[0] = goal_count * int(progress['bits'] == EVENT_END[qid])
        if qid == 19:
            counters[:2] = divmod(progress['bits'], 9)
        held.append(accepted(qid, counters))
    if qid==3454 or qid==18518 and progress['bits']:
        held.extend((accepted(3455,[0]*8),accepted(18519,[0]*8)))
    return held, finished


def quest_status(progress, level, now, *, xinfa=None):
    from story_wanxiang_main import TASKS
    from xinfa_tengxin_intro import QUEST,snapshot as intro_snapshot

    held, committed = rows(progress, level, now)
    intro_held,intro_done=intro_snapshot(xinfa or {},level)
    held.extend(intro_held);committed.update(intro_done)
    return dict(known=frozenset(GROUPS) | frozenset(TASKS) | frozenset(story_meditation_branch.TASKS) | frozenset(story_modern_entry.TASKS) | {QUEST}, accepted=frozenset(row.quest_id for row in held),
                committed=frozenset(committed))


class StoryOpening:
    def __init__(self, quick):
        from story_cloud_wake import SwampWake
        from story_cloud_glass import CloudGlass
        self.quick = quick
        self.quick_effects_plots = None
        from native_story_quick_buffs import StoryBuffs
        self.quick_buffs = StoryBuffs(self)
        self.swamp_wake = SwampWake(quick)
        self.cloud_village = story_cloud_village.CloudVillage(quick)
        self.cloud_glass = CloudGlass(quick)
        self.announced_wait = None
        self.dream_scene = None
        self.hillside_progress = None
        self.school_kill_notice = None
        self.master_scene = None
        self.meditation = None
        self.bridge_effect = None
        self.travel_aid_scene = None
        self.gathering = None
        self.hawk = None
        self.wanxiang = story_wanxiang_main.WanxiangMain(quick)
        self.meditation_branch = story_meditation_branch.MeditationBranch(quick)
        self.modern = story_modern_entry.ModernEntry(quick)

    def prepare(self, state):
        from native_story_quick import advance_ordinary
        advance_ordinary(state,self.quick.role,int(self.quick.clock()))
        if state.story_opening:
            self.wanxiang.prepare(state)
            self.meditation_branch.prepare(state)
            self.modern.prepare(state)
            return
        snow = self.quick.role['career'] == 11
        if self.quick.c.travel.location['map_id'] == (13950 if snow else 10001):
            state.story_opening = dict(quest=2700 if snow else 31, since=int(self.quick.clock()), bits=0, receipt='')

    @property
    def collectors(self):
        return tuple(node for node in (self.gathering,self.wanxiang.gathering) if node)

    def poll(self):
        from native_story_quick_effects import poll as poll_quick_effects
        quick_packets = poll_quick_effects(self)
        if quick_packets:
            return quick_packets
        from native_story_quick_scenes import owner as quick_scene_owner
        if quick_scene_owner(self.quick.mall.store.state.travel['instance']) is not None:
            return []
        return [*self.modern.poll(),*self.wanxiang.poll(),*self._poll_main()]

    def _poll_main(self):
        row = self.quick.mall.store.state.story_opening
        c = self.quick.c
        if self.hawk:
            scene,actor,until = self.hawk
            if c.npcs.scene != scene:
                self.hawk = None
            elif self.quick.clock() >= until:
                from entity_protocol import build_leave
                self.hawk = None
                return [build_leave(actor)]
        if row.get('quest')==16501 or self.swamp_wake.scene is not None:
            return self.swamp_wake.poll(row)
        if row.get('quest')==2802 or self.cloud_village.scene is not None:
            return self.cloud_village.poll(row)
        if row.get('quest')==2901 or self.cloud_glass.scene is not None:
            return self.cloud_glass.poll(row)
        if not row or not c.scene_ready or c.travel.location['map_id'] != c.npcs.map_id or self.quick.mall.store.state.travel['pending']:
            self.dream_scene = None
            if self.gathering:
                return self.gathering.cancel()
            return []
        qid = row['quest']
        if qid in TERMINAL_STAGES and row['bits']==TERMINAL_STAGES[qid]:
            return []
        if (('descent_at' in row and c.npcs.map_id==10009
                or any(k in row for k in ('cliff_at','suixing_return_at')) and c.npcs.map_id==10005
                or any(k in row for k in ('crossing_at','tower_at','flight_at')) and c.npcs.map_id==10011
                or 'tianjue_at' in row and c.npcs.map_id==10010)
                and not self.quick.mall.store.state.travel['instance']):
            from story_travel_aid import restore_travel_aid
            effects=restore_travel_aid(self,row)
            if effects:return effects
        if (qid in GATHER_QUESTS or qid in WEAPON_DELIVERY) and c.npcs.map_id==SCHOOL_MAPS[qid] and not self.quick.mall.store.state.travel['instance']:
            if self.gathering is None or self.gathering.scene!=c.npcs.scene or self.gathering.quest!=qid:
                if qid==5626 or qid in WEAPON_DELIVERY:
                    stage=HANGZHOU['5626']
                elif str(qid) in SHARED_STAGES:
                    stage=SHARED_STAGES[str(qid)]
                else:
                    stage=SCHOOLS[SCHOOL_OF[qid]]['stages'][str(qid)]
                self.gathering=StoryGathering(self.quick,qid,stage)
            if qid in GATHER_REPORTS or qid in GATHER_QUESTS and any('points' not in target for target in self.gathering.targets):
                packets = self.school_poll(row)
                if self.quick.mall.store.state.story_opening['quest'] != qid:
                    return packets
                return [*packets,*self.gathering.poll()]
            return self.gathering.poll()
        if self.gathering:
            previous=self.gathering
            self.gathering=None
            if previous.scene==c.npcs.scene and previous.visible:
                from entity_protocol import build_leave
                return [build_leave(rid) for rid in sorted(previous.visible)]
        if qid in (25075,39616,39716,39717,39718,12632,12641,12678,12726,12701) or 'shortcut_at' in row or self.bridge_effect and self.bridge_effect[1] in (25075,39616,12632,12641,12678,12726,12701):
            effects=self.bridge_effect_packets(row)
            if effects:return effects
        if qid == 19 and c.npcs.map_id == 10001 and self.hillside_progress != row['bits']:
            self.hillside_progress = row['bits']
            counts = divmod(row['bits'], 9)
            return [quest.build_events([(1, (19, i, count, None)) for i,count in enumerate(counts)])]
        if qid == 2665 and c.npcs.map_id == 13950:
            return c.travel.story_transfer(1305,dict(map_id=10038,x=321132,y=267435,z=0,layer=0,direction=0.))
        if qid==3302 and row['bits'] and self.announced_wait!=qid:
            self.announced_wait=qid
            return [quest.build_events([(1,(qid,0,1,None))])]
        source = {35021:(10031,1000414),35024:(10031,1000417),35086:(10031,1000417),32630:(10002,16239),
                  9013:(11111,16001)}.get(qid)
        travel = self.quick.mall.store.state.travel
        if (source and c.npcs.map_id==source[0] and not travel['instance']
                and travel['history'].get(self.transfer_token(row))!='complete'):
            from native_travel_catalog import tables,transfer_location
            transfer=source[1]
            return c.travel.story_transfer(transfer,transfer_location(tables()[1][transfer]),token=self.transfer_token(row))
        if (qid in (2632,16103) and not row['bits'] and not travel['instance']
                and self.quick.mall.store.state.powers[0][0]>0):
            token = self.transfer_token(row)
            if travel['history'].get(token)!='complete' and (qid==2632 or c.npcs.map_id!=10074):
                from native_travel_catalog import tables,transfer_location
                transfer = 2013131 if qid==2632 else 6051
                return c.travel.story_transfer(transfer,transfer_location(tables()[1][transfer]),token=token)
        if qid==YANLAI_TOWN.quest and travel['instance'] and c.npcs.map_id==YANLAI_TOWN.entrance:
            context = travel['instance']
            if context['plane_id']!=YANLAI_TOWN.plane:
                return []
            changed = self.kill_updates(row,school_counts(qid,row['bits']))
            packets = [quest.build_events(changed)] if changed else []
            if row['bits']==YANLAI_TOWN.done:
                if context['phase']=='active':
                    store = self.quick.mall.store
                    state = copy.deepcopy(store.state)
                    state.travel['instance']['phase'] = 'complete'
                    store._commit(state)
                packets.extend(c.instances._leave(f"yanlai:{context['id']}".encode()))
            return packets
        mid = c.npcs.map_id
        if mid in SYSTEM_STORY_PARENTS and travel['instance']:
            context = travel['instance']
            spec,stages = SYSTEM_STORY_SCENES[mid]
            if context['plane_id']==spec.plane:
                if qid==SYSTEM_STORY_PARENTS[mid] and context['phase']=='complete':
                    return c.instances._leave(f"system-story:{context['id']}".encode())
                if qid in stages:
                    changed = self.kill_updates(row,school_counts(qid,row['bits']))
                    return [quest.build_events(changed)] if changed else []
        if qid==PANG_DUEL.quest and row['bits'] and c.npcs.map_id==PANG_DUEL.world and not travel['instance']:
            from story_xuhai_tokens import claim_duel_token
            return claim_duel_token(self.quick.mall)
        if qid==25084 and row['bits']<ABBOT_HISTORY:
            return self.school_poll(row)
        if (qid in PUBLIC_EVENT_COMPLETION and row['bits']==EVENT_END[qid]
                and (c.npcs.map_id==BY_QUEST[qid][1].world and not travel['instance']
                     or qid in DREAM_STAGES and c.npcs.map_id==DREAM_MAP
                     and travel['instance'] and travel['instance']['plane_id']==620538)):
            if self.announced_wait==qid:
                return []
            self.announced_wait = qid
            return [quest.build_events([(1,(qid,0,PUBLIC_EVENT_COMPLETION[qid],None))])]
        if qid==18148 and c.npcs.map_id==10010 and not row['bits'] and not travel['instance']:
            if self.quick.mall.store.state.powers[0][0]>0:
                from story_dongyue_water_dragon import from_dream
                return from_dream(c.instances)
            return []
        if qid in BY_QUEST and qid not in (2,2639) and (qid,c.npcs.map_id)!=(1808,10329):
            return c.instances.enter_story_scene()
        if qid in SCHOOL_MAPS:
            return self.school_poll(row)
        if qid in CLOUD_BRIDGE:
            return [*self.bridge_effect_packets(row),*self.bridge_poll(row)]
        if qid in AREAS and c.npcs.map_id == 10001 and not row['bits']:
            sample = c.npcs._refresh_native_position()
            if sample and sample['position'][3] == 0 and area_catalog().contains(10001, AREAS[qid], sample['physical_position']):
                state = copy.deepcopy(self.quick.mall.store.state)
                state.story_opening['bits'] = 1
                self.quick.mall.store._commit(state)
                return [quest.build_events([(1, (qid, 0, 1, None))])]
        if qid in WAIT and c.npcs.map_id==(10031 if qid==35090 else 13950):
            if not self.quick.mall.store.state.travel['instance'] and self.announced_wait != qid and self.quick.clock() >= row['since'] + WAIT[qid]:
                self.announced_wait = qid
                return [quest.build_events([(1, (qid, 0, 1, None))])]
        if c.npcs.map_id != 13950:
            self.dream_scene = None
            return []
        if qid == 16818 and not row['bits']:
            sample = c.npcs._refresh_native_position()
            if (sample and sample['position'][3] == 0
                    and contains_row(MASTER_ENTRY_AREA, sample['physical_position'])):
                state = copy.deepcopy(self.quick.mall.store.state)
                state.story_opening['bits'] = 1
                self.quick.mall.store._commit(state)
                return [quest.build_events([(1, (qid, 0, 1, None))])]
        if qid == 16819:
            return self.master(row)
        if qid == 16822:
            return self.dream(row)
        return []

    def bridge_effect_packets(self,row):
        # 按原 finishEvent 时长下发；在紧随的桥段中重登时只补剩余时长。
        from native_buff_protocol import build_buff_add,build_buff_remove
        quick=self.quick
        scene=quick.c.npcs.scene
        now=quick.clock()
        packets=[]
        qid=39616 if row['quest'] in (39716,39717,39718) else row['quest']
        active=self.bridge_effect
        if active:
            old_scene,stage,buff,serial,until=active
            if (old_scene==scene and now<until
                    and (stage==qid or stage==25075 or buff==12006 and 'shortcut_at' in row)):
                return []
            if old_scene==scene:packets.append(build_buff_remove(quick.mall.actor,buff,serial))
            self.bridge_effect=None
        effect={(10046,16204):(18111,3),(10046,16205):(18110,6),(10034,25075):(18072,5),
                  (10013,39616):(18007,25),(10001,12632):(12001,8),(10001,12641):(12002,5),(10001,12678):(12005,35),(10001,12726):(12006,19)}.get((quick.c.npcs.map_id,qid))
        if quick.c.npcs.map_id==10001 and 'shortcut_at' in row:
            effect=12006,19
        if effect and not quick.mall.store.state.travel['instance']:
            buff,duration=effect
            until=row.get('shortcut_at',row['since'])+duration
            remaining=min(duration*1000,int((until-now)*1000))
            if remaining>0:
                entry=quick.c.active[0].entry_skills
                entry.serial=(entry.serial+1)&0xffffffff
                self.bridge_effect=(scene,qid,buff,entry.serial,until)
                packets.append(build_buff_add(quick.mall.actor,buff,quick.mall.actor,entry.serial,remaining))
        return packets

    def bridge_poll(self,row):
        quick=self.quick
        c=quick.c
        qid=row['quest']
        if quick.mall.store.state.travel['instance']:return []
        if (qid,c.npcs.map_id) in ((16201,10038),(2701,10046)):
            from native_travel_catalog import tables,transfer_location
            transfer=1046 if qid==16201 else 1054
            return c.travel.story_transfer(transfer,transfer_location(tables()[1][transfer]),token=self.transfer_token(row))
        if c.npcs.map_id!=10046:return []
        if qid in CLOUD_AREAS and not row['bits']:
            sample=c.npcs._refresh_native_position()
            if not sample or sample['position'][3] != 0:
                return []
            position = sample['physical_position']
            if not contains_row(CLOUD_AREAS[qid], position) or (qid == 16203 and abs(position[2] - 41962) > 200):
                return []
            state=copy.deepcopy(quick.mall.store.state)
            state.story_opening['bits']=1
            quick.mall.store._commit(state)
            return [quest.build_events([(1,(qid,0,1,None))])]
        if qid in WAIT and self.announced_wait!=qid and quick.clock()>=row['since']+WAIT[qid]:
            self.announced_wait=qid
            return [quest.build_events([(1,(qid,0,1,None))])]
        return []

    def use_disguise(self, inner):
        from native_items import build_result, decode_use

        request = decode_use(inner)
        if request is None:
            return None
        quick = self.quick
        mall = quick.mall
        store = mall.store
        state = store.state
        target, = SCHOOL_TARGETS[9122]
        item = next((i for i in state.items if (i.container,i.position)==(request['container'],request['position'])),None)
        if item is None or item.template_id!=target['target']:
            return None
        reject = [build_result(request['action'],-1,item.template_id,request['callback'])]
        world = quick.c.npcs
        selection = request['target_type'],int.from_bytes(request['target'],'big')
        if (int.from_bytes(inner[16:24],'big')!=mall.actor or not quick.c.scene_ready
                or request['action']!=3 or request['container']!=2 or request['batch'] not in (0,1)
                or request['slots'] or request['reward'] or selection not in ((0,0),(1,mall.actor))
                or state.travel['pending'] or state.travel['instance'] or state.powers[0][0]<=0
                or world.map_id!=SCHOOL_MAPS[9122] or quick.c.travel.location['map_id']!=world.map_id
                or state.story_opening['bits']):
            return reject
        sample = world._refresh_native_position()
        if (not sample or sample['position'][3]!=target['layer']
                or not contains_row(target['region'],sample['physical_position'])):
            return reject

        # 原父任务9105的takeItems在交付时扣除捕快服。
        updated = copy.deepcopy(state)
        updated.story_opening['bits'] = 1
        store._commit(updated)
        return [build_result(3,0,item.template_id,request['callback']),
                quest.build_events([(1,(9122,0,1,None))])]

    def use_quest_item(self, inner):
        from dataclasses import replace
        from native_items import build_result, build_used, decode_use

        request = decode_use(inner)
        if request is None:
            return None
        quick = self.quick
        mall,world = quick.mall,quick.c.npcs
        store = mall.store
        state = store.state
        row = state.story_opening
        qid = row['quest']
        (index,target), = ((i,t) for i,t in enumerate(SCHOOL_TARGETS[qid]) if t['kind']=='QRT_USE_ITEM')
        item = next((i for i in state.items if (i.container,i.position)==(request['container'],request['position'])),None)
        if item is None or item.template_id != target['target']:
            return None
        rejected = [build_result(request['action'],-1,item.template_id,request['callback'])]
        if (int.from_bytes(inner[16:24],'big') != mall.actor or not quick.c.scene_ready
                or request['action'] != 3 or request['container'] != 2 or request['batch'] not in (0,1)
                or request['slots'] or request['reward'] or state.travel['pending'] or state.travel['instance']
                or state.powers[0][0] <= 0 or ('region' in target or 'use_on' in target) and world.map_id != SCHOOL_MAPS[qid]
                or quick.c.travel.location['map_id'] != world.map_id
                or school_counts(qid,row['bits'])[index] or not objective_ready(qid,row['bits'],target)):
            return rejected
        selection = request['target_type'],int.from_bytes(request['target'],'big')
        consume = target.get('consume_on_use')
        if consume:
            npc = world.points[str(target['use_on']['instance'])]['actor']
            if selection not in ((0,0),(1,npc)) or not world.interaction_point(npc):
                return rejected
        elif 'region' in target:
            allowed = ((0,0),(1,mall.actor))
            if 'use_on' in target:
                npc = world.points[str(target['use_on']['instance'])]['actor']
                if world.interaction_point(npc):
                    allowed += ((1,npc),)
            sample = world._refresh_native_position()
            if (selection not in allowed or not sample
                    or sample['position'][3] != target['layer']
                    or not contains_row(target['region'],sample['physical_position'])):
                return rejected
            if target.get('requires_dry') and sample.get('native_status',{}).get('water',{}).get('value') is not False:
                return rejected
        elif selection not in ((0,0),(1,mall.actor)):
            return rejected
        updated = copy.deepcopy(state)
        updated.story_opening['bits'] += prod(SCHOOL_RADICES[qid][:index])
        packets = []
        if consume:
            updated.items.remove(item)
            if item.count > 1:
                updated.items.append(replace(item,count=item.count-1))
            updated.story_opening['since'] = ceil(quick.clock())
            packets.extend(mall.snapshot_packets(updated))
            packets.append(build_used(item.template_id,1,item.flags&1))
        store._commit(updated)
        if consume:
            mall._restore()
        return [*packets,build_result(3,0,item.template_id,request['callback']),
                quest.build_events([(1,(qid,index,1,None))])]

    def school_poll(self, row):
        qid = row['quest']
        c = self.quick.c
        career = row.get('route',12) if str(qid) in SHARED_STAGES else SCHOOL_OF[qid]
        school = SCHOOLS[career]
        if self.quick.mall.store.state.travel['instance']:
            return []
        if qid==3951 and row.get('taibai_3949_finish_transfer') and c.npcs.map_id==10009:
            from native_travel_catalog import tables,transfer_location
            token = self.transfer_token(dict(row,quest=3949))
            if self.quick.mall.store.state.travel['history'].get(token)!='complete':
                return c.travel.story_transfer(16226,transfer_location(tables()[1][16226]),token=token)
        if qid==39619 and row.get('shendao_39720_finish_transfer') and c.npcs.map_id==10013:
            from native_travel_catalog import tables,transfer_location
            token = self.transfer_token(dict(row,quest=39720))
            return c.travel.story_transfer(18007,transfer_location(tables()[1][18007]),token=token)
        if qid==36527 and row.get('wudu_36526_finish_transfer') and c.npcs.map_id==10006:
            from native_travel_catalog import tables,transfer_location
            token = self.transfer_token(dict(row,quest=36526))
            if self.quick.mall.store.state.travel['history'].get(token)!='complete':
                return c.travel.story_transfer(18107,transfer_location(tables()[1][18107]),token=token)
        if qid==27036 and row.get('tangmen_27029_finish_transfer') and c.npcs.map_id==10005:
            from native_travel_catalog import tables,transfer_location
            token = self.transfer_token(dict(row,quest=27029))
            if self.quick.mall.store.state.travel['history'].get(token)!='complete':
                return c.travel.story_transfer(16231,transfer_location(tables()[1][16231]),token=token)
        if qid==2032 and not row['bits']:
            token = self.transfer_token(row)
            if self.quick.mall.store.state.travel['history'].get(token)!='complete':
                if c.npcs.map_id!=10004 or self.quick.clock()<row['since']+SCHOOL_TARGETS[qid][0]['target']:
                    return []
                from native_travel_catalog import tables, transfer_location
                return c.travel.story_transfer(800001,transfer_location(tables()[1][800001]),token=token)
        if qid in (9528,9529) and c.npcs.map_id==10002:
            from native_travel_catalog import tables,transfer_location
            entry, = SCHOOL_TARGETS[9527]
            sample = c.npcs._refresh_native_position()
            if sample and sample['position'][3]==entry['layer'] and contains_row(entry['region'],sample['physical_position']):
                return c.travel.story_transfer(16037,transfer_location(tables()[1][16037]))
            return []
        if qid==28841:
            if c.npcs.map_id==10003:
                from native_travel_catalog import tables,transfer_location
                transfer = 1031
                return c.travel.story_transfer(transfer,transfer_location(tables()[1][transfer]),token=self.transfer_token(row))
        if qid==30626 and c.npcs.map_id==13707:
            from native_travel_catalog import tables,transfer_location
            return c.travel.story_transfer(5049,transfer_location(tables()[1][5049]))
        if (qid==31235 and c.npcs.map_id==10007) or (qid==31236 and c.npcs.map_id==13704):
            from native_travel_catalog import tables,transfer_location
            # 原退面脚本未指定落点，选母图原「真武——长生楼」传送点接续采药。
            transfer=16104 if qid==31235 else 16051
            return c.travel.story_transfer(transfer,transfer_location(tables()[1][transfer]))
        if qid in (9516,9008,9534,9014,9122,9105) or qid in (7215,7217,7506,7500,30615,31244) and not row['bits']:
            collect_stage={7215:7216,7217:7216,7506:7504,7500:7504,30615:31236,31244:31213,
                           9516:9515,9008:9515,9534:9533,9014:9533,9122:9121,9105:9121}[qid]
            required=SCHOOL_TARGETS[collect_stage][0]['second']
            held=sum(i.count for i in self.quick.mall.store.state.items if i.template_id==BAG_QUESTS[collect_stage])
            if held<required:
                state=copy.deepcopy(self.quick.mall.store.state)
                radices = SCHOOL_RADICES[collect_stage]
                bits = prod(radices)-radices[0]+held
                if qid==9105:
                    state.story_opening.pop('disguise_ready')
                state.story_opening.update(quest=collect_stage,bits=bits,since=int(self.quick.clock()))
                self.quick.mall.store._commit(state)
                return [self.quick.snapshot(state)]
        if qid in GATHER_REPORTS and c.npcs.map_id == SCHOOL_MAPS[qid]:
            for collect in GATHER_REPORTS[qid]:
                required = SCHOOL_TARGETS[collect]
                radices = SCHOOL_RADICES[collect]
                bits = 0
                for index,template in bag_item_targets(collect,required).items():
                    count = sum(i.count for i in self.quick.mall.store.state.items if i.template_id==template)
                    bits += min(count,required[index]['second'])*prod(radices[:index])
                if bits != prod(radices)-1:
                    state = copy.deepcopy(self.quick.mall.store.state)
                    state.story_opening.pop('picked',None)
                    state.story_opening.update(quest=collect,bits=bits,since=int(self.quick.clock()))
                    self.quick.mall.store._commit(state)
                    return [self.quick.snapshot(state)]
        if (qid,c.npcs.map_id) in ((25261,10034),(3940,10009),(3943,10009),(1920,10004),(1928,10004),(27031,10005),(27155,10005),(36522,10006)):
            from native_travel_catalog import tables,transfer_location
            if self.quick.mall.store.state.travel['history'].get(self.transfer_token(row))!='complete':
                transfer={36522:16240,1928:16241,1920:1004,25261:2013004,3940:16227,3943:16227,27031:16232,27155:16231}[qid]
                return c.travel.story_transfer(transfer,transfer_location(tables()[1][transfer]),token=self.transfer_token(row))
        if c.npcs.map_id != SCHOOL_MAPS[qid] and qid not in MAP_INDEPENDENT_STAGES:
            if (qid,c.npcs.map_id) in ((25340,10091),(25332,10038)):
                # 门派初次转入本章，按“赶赴少林”选用原少林默认落点；入寺区域另行判定。
                from native_travel_catalog import tables,transfer_location
                return c.travel.story_transfer(1034,transfer_location(tables()[1][1034]),token=self.transfer_token(row))
            if qid == SCHOOL_PATHS[career][len(JIUHUA)] and c.npcs.map_id == 10001:
                return c.travel.story_transfer(school['transfer'], school['destination'])
            if qid in (5414,39627) and c.npcs.map_id == school['destination']['map_id']:
                from native_travel_catalog import tables, transfer_location
                return c.travel.story_transfer(1031, transfer_location(tables()[1][1031]),token=self.transfer_token(row))
            if (c.npcs.map_id == 10004 and SCHOOL_MAPS[qid] == 10329) or (c.npcs.map_id == 10329 and qid == 1808):
                from native_travel_catalog import tables, transfer_location
                transfer = 16117 if c.npcs.map_id == 10004 else 5008
                return c.travel.story_transfer(transfer, transfer_location(tables()[1][transfer]))
            return []
        # 天风海路：寒山舟上为第一层，原传送点 1000418 抵达同图陆地的第零层。
        if qid == 35051 and not row['bits']:
            return c.travel.story_transfer(1000418, dict(map_id=10031, x=297725, y=236116, z=0, layer=0, direction=0.0),
                                           token=self.transfer_token(row))
        changed = []
        bits = row['bits']
        if qid==10177 and bits&4 and not bits&2:
            bits &= ~4
            changed.append((1,(qid,2,0,None)))
        if qid==28848:
            from story_gaibang import BAIT
            state = self.quick.mall.store.state
            has_bait = int(any(item.template_id==BAIT for item in state.items))
            if bits&1!=has_bait:
                bits = (bits&~1)|has_bait
                changed.append((1,(qid,0,has_bait,None)))
        targets = SCHOOL_TARGETS[qid]
        counts = school_counts(qid,bits)
        for i,(t,count) in enumerate(zip(targets,counts)):
            if count or not objective_ready(qid,bits,t):
                continue
            if t['kind'] == 'QRT_ENTER_AREA':
                if c.npcs.map_id != t['target']:
                    continue
                sample = c.npcs._refresh_native_position()
                if 'region' in t:
                    reached = sample and contains_row(t['region'],sample['physical_position'])
                else:
                    reached = sample and area_catalog().contains(t['target'], t['second'], sample['physical_position'])
                if reached and 'layer' in t:
                    reached=c.npcs.position[3]==t['layer']
                if reached and 'height_bounds' in t:
                    low, high = t['height_bounds']
                    reached = low <= sample['physical_position'][2] <= high
            elif qid in MEDITATION_STAGES and t['kind'] == 'QRT_WAIT':
                reached = self.meditated(row,t)
            elif t['kind'] == 'QRT_WAIT':
                reached = self.quick.clock() >= row['since']+t['target']
            elif t['kind'] == 'QRT_LEVEL_UP':
                reached = self.quick.role['level'] >= t['target']
            elif t['kind'] == 'QRT_JOIN_ALLIANCE':
                reached = bits&1 and self.quick.mall.store.state.social['alliance_id']
            elif t['kind'] == 'QRT_LIFT_LEVEL_SEAL':
                reached = self.quick.clock() >= LEVEL_SEAL_RELEASES[t['target']]
            else:
                continue
            if reached:
                bits += prod(SCHOOL_RADICES[qid][:i])
                changed.append((1,(qid,i,1,None)))
        if bits != row['bits']:
            state = copy.deepcopy(self.quick.mall.store.state)
            state.story_opening['bits'] = bits
            if qid == 26043:
                maximum = state.powers[0][1]
                state.powers[0] = maximum,maximum
            self.quick.mall.store._commit(state)
            if qid == 26043:
                from native_dungeon_packets import build_unit_powers
                self.quick.mall._restore()
                return [build_unit_powers(self.quick.mall.actor,hp=state.powers[0]),quest.build_events(changed)]
        if qid == 28802:
            if bits & 2 and self.school_kill_notice != (qid, row['since']):
                changed.append((1, (qid, 1, 1, None)))
                self.school_kill_notice = (qid, row['since'])
        else:
            changed.extend(self.kill_updates(row,counts))
        return [quest.build_events(changed)] if changed else []

    def kill_updates(self,row,counts):
        qid = row['quest']
        kills = tuple((i,count) for i,(target,count) in enumerate(zip(SCHOOL_TARGETS[qid],counts))
                      if target['kind'] in KILL_TARGETS)
        notice = (qid,row['since'],kills)
        if not kills or self.school_kill_notice==notice:
            return []
        self.school_kill_notice = notice
        return [(1,(qid,i,count,None)) for i,count in kills]

    def meditated(self,row,target,*,instance=0):
        c = self.quick.c
        entry = c.active[0].entry_skills
        scope = (self.quick.mall.actor,c.npcs.map_id,c.npcs.scene,instance)
        if c.movement.moving or entry is None or entry.scope != scope or entry.state is None:
            self.meditation = None
            return False
        now = entry.clock()
        buff = entry.state['buffs'].get(str(entry.actor),{}).get('1102')
        if not buff or buff['until'] <= now or self.quick.mall.store.state.powers[0][0] <= 0:
            self.meditation = None
            return False
        if row['quest'] in (28854,32634):
            # 君山同门和天香柳扶风的共修，都要求本人在师兄或师姐身边。
            guide = c.npcs.points['6' if row['quest']==28854 else '2400']
            if not c.npcs.interaction_point(guide['actor']):
                self.meditation = None
                return False
        if row['quest']==35010:
            sample=c.npcs._refresh_native_position()
            if not sample or sample['position'][3]!=0 or not area_catalog().contains(10031,80020,sample['physical_position']):
                self.meditation=None
                return False
        if 'region' in target:
            sample = c.npcs._refresh_native_position()
            if (not sample or sample['position'][3] != target['layer']
                    or not contains_row(target['region'],sample['physical_position'])):
                self.meditation = None
                return False
        key = (row['quest'],scope,buff['serial'])
        if self.meditation is None or self.meditation[0] != key:
            self.meditation = (key,now)
        return now-self.meditation[1] >= target['target']

    def transfer_token(self, row):
        return hashlib.sha256(f"story:{self.quick.mall.actor}:{row['quest']}:{row['since']}".encode()).hexdigest()

    def _snow_event_panel(self, row, *, join=False):
        from static.dungeons.designer_event_protocol import actor_membership, full_data, notify_section

        step = row['bits']
        actor = self.quick.mall.actor
        counts = [0] * 32
        actor_progress = None
        if row['quest'] == 16822:
            event = 18912
            section = (3, 1, 2, 2)[step]
            counts[3] = int(step >= 2)  # 起身醒神
            counts[4] = int(step >= 3)  # 喝药
        else:
            event = 18913
            section = (1, 2, 3, 4, 10, 11, 6, 7, 8, 8, 8)[step]
            # 玉蝴蝶与琉璃花依次使用第9槽，进入看花阶段时该目标仍未完成。
            for slot, completed_at in ((2, 1), (3, 2), (5, 3), (7, 4), (9, 7), (14, 8), (16, 10)):
                counts[slot - 1] = int(step >= completed_at)
            actor_slots = [0] * 40
            actor_slots[1] = int(step >= 5)  # 血玲珑切磋
            actor_progress = (actor, actor_slots)
        packets = [full_data(event, row['since'], actor_progress=actor_progress, event_ints=counts)]
        if join:
            packets.append(actor_membership(actor, event))
        packets.append(notify_section(section, row['since']))
        return packets

    def _master_status(self, row):
        scene = self.quick.c.npcs.scene
        step = row['bits']
        if self.master_scene == (scene, step):
            return []
        hints = ('与主阁的薛无眉交谈。','到帷幔旁拿起紫刃流萤。','返回薛无眉身边。','依指引前往花圃（1262，2790）。',
                 '与血玲珑切磋。','接着挑战玉蝴蝶。','上前细看琉璃花（1267，2790）。',
                 '回去收拾行装（1287，2815）。','向风妪道别（1319，2834）。','回到主阁辞别薛无眉。','已辞别楼主。')
        packets = self._snow_event_panel(row, join=self.master_scene is None or self.master_scene[0] != scene)
        self.master_scene = (scene, step)
        return [*packets, build_system_chat('【雪衣楼主】' + hints[step], server_time=int(self.quick.clock()))]

    def master(self, row):
        from intro_protocol import build_generic_event

        quick = self.quick
        world = quick.c.npcs
        step = row['bits']
        if step in (4,5,10):
            return self._master_status(row)
        if step in (0,2,8,9):
            person=world.interaction_point(world.talking) if world.talking else None
            if not person or person['template_id']!=(10160046 if step==8 else 10160035):
                return self._master_status(row)
        else:
            sample = world._refresh_native_position()
            if not sample:
                return self._master_status(row)
            position = sample['physical_position']
            if step == 1:
                if sum((a-b)**2 for a,b in zip(position, (176014,284162,85514))) > 300**2:
                    return self._master_status(row)
            elif sample['position'][3] != 0 or not contains_row(MASTER_AREAS[step], position):
                return self._master_status(row)
        proposed=copy.deepcopy(quick.mall.store.state)
        proposed.story_opening['bits']=step+1
        quick.mall.store._commit(proposed)
        packets = self._master_status(row)
        cue={0:693868,1:693880,2:694379,3:763288,6:762256,7:694681,8:762143,9:694736}[step]
        packets.append(build_generic_event(0,18913,cue))
        packets.extend(self._master_status(proposed.story_opening))
        if step==9:
            packets.append(quest.build_events([(1,(16819,0,1,None))]))
        return packets

    def dream(self, row):
        from intro_protocol import build_generic_event

        quick = self.quick
        world = quick.c.npcs
        progress = row['bits']
        packets = []
        if self.dream_scene != world.scene:
            packets = self._snow_event_panel(row, join=True)
            if progress == 1:
                packets.append(build_generic_event(0, 18912, 769233))
            elif progress == 2:
                packets.append(build_generic_event(0, 18912, 769238))
        if progress < 2:
            sample = world._refresh_native_position()
            ready = (sample and sample['position'][3] == 0
                     and contains_row(DREAM_AREAS[progress], sample['physical_position']))
            callbacks = (763147, 769233) if progress == 0 else (695172, 769238)
        elif progress == 2:
            point = world.interaction_point(world.talking) if world.talking else None
            ready = point and (point['instance_id'], point['template_id']) == (29, 10160034)
            callbacks = (694413, 694419)
        else:
            ready = False
        if not ready:
            self.dream_scene = world.scene
            return packets
        state = copy.deepcopy(quick.mall.store.state)
        state.story_opening['bits'] = progress + 1
        quick.mall.store._commit(state)
        self.dream_scene = world.scene
        packets.extend(build_generic_event(0, 18912, event) for event in callbacks)
        packets.extend(self._snow_event_panel(state.story_opening))
        if progress == 2:
            packets.append(quest.build_events([(1, (16822, 0, 1, None))]))
        return packets

    def accept_kite_quest(self,npc):
        quick = self.quick
        store = quick.mall.store
        state = store.state
        world = quick.c.npcs
        row = state.story_opening
        if (row.get('quest')!=18518 or not quick.c.scene_ready or world.map_id!=10010
                or state.travel['instance'] or state.travel['pending'] or state.powers[0][0]<=0
                or npc is None or world.talking!=npc):
            return []
        point = world.interaction_point(npc)
        if not point or (point['instance_id'],point['template_id'])!=(14451,10128106):
            return []
        packets = [quest.build_result(quest.ACCEPT_RSP,3455,0)]
        if not row['bits']:
            proposed = copy.deepcopy(state)
            proposed.story_opening['bits'] = 1
            store._commit(proposed)
            packets.append(quest.build_events([(1,(18518,0,1,None))]))
        return [*packets,quick.snapshot(store.state)]

    def handle(self, mid, inner):
        result = self.cloud_glass.handle(mid,inner)
        if result is not None:
            return result
        if mid==0x151a and int.from_bytes(inner[36:40],'big')==1012810604:
            from npc_protocol import build_npc_function_response, build_npc_leave_talk, decode_npc_function_request
            req = decode_npc_function_request(inner,self.quick.mall.actor)
            npc,fn = req['npc'],req['function_id']
            result = self.accept_kite_quest(npc) if not req['params'] else []
            if not result:
                return [build_npc_function_response(npc,fn,error=-1)]
            self.quick.c.npcs.talking = None
            return [build_npc_function_response(npc,fn,error=0),build_npc_leave_talk(npc),*result]
        if mid==0x151a and int.from_bytes(inner[36:40],'big') in AIDS:
            from npc_protocol import decode_npc_function_request
            from story_travel_aid import begin_travel_aid
            return begin_travel_aid(self,decode_npc_function_request(inner,self.quick.mall.actor))
        if mid not in (*quest.REQUEST_IDS, quest.NPC_TALK_REQ):
            return None
        from native_quick_events import completed_events, completed_quests
        if mid in quest.REQUEST_IDS and int.from_bytes(inner[28:32],'big') in completed_quests(self.quick.mall.store.state.quick_events):
            _, completed_qid, _, _ = quest.decode_request(inner,self.quick.mall.actor)
            rsp={quest.ACCEPT_REQ:quest.ACCEPT_RSP,quest.COMMIT_REQ:quest.COMMIT_RSP,quest.CANCEL_REQ:quest.CANCEL_RSP}[mid]
            return [quest.build_result(rsp,completed_qid,-1),self.quick.snapshot(self.quick.mall.store.state)]
        from native_story_quick import handle as handle_story_quick
        quick_result=handle_story_quick(self,mid,inner)
        if quick_result is not None:
            return quick_result
        # Other quest services own their IDs and validate their own envelopes.
        qid = int.from_bytes(inner[28:32], 'big')
        from xinfa_tengxin_intro import QUEST as INTRO_QUEST,handle as handle_tengxin_intro
        if qid==INTRO_QUEST:return handle_tengxin_intro(self.quick,mid,inner)
        if qid in story_wanxiang_main.TASKS:
            return self.wanxiang.handle(mid,inner,qid)
        if qid in story_meditation_branch.TASKS:
            return self.meditation_branch.handle(mid,inner,qid)
        if qid in story_modern_entry.TASKS:
            return self.modern.handle(mid,inner,qid)
        if qid not in GROUPS:
            return None
        quick = self.quick
        mall = quick.mall
        store = mall.store
        rsp = {quest.ACCEPT_REQ: quest.ACCEPT_RSP, quest.COMMIT_REQ: quest.COMMIT_RSP,
               quest.CANCEL_REQ: quest.CANCEL_RSP}.get(mid)
        try:
            if mid == quest.NPC_TALK_REQ:
                _, npc, index = quest.decode_talk(inner, mall.actor)
            else:
                _, _, entry, mask = quest.decode_request(inner, mall.actor)
            if mid==quest.ACCEPT_REQ and qid==3455:
                npc = quick.c.npcs.talking
                if entry not in ((0,()),(1,(npc,))):
                    raise ValueError('风筝之约的任务入口不符')
                accepted = self.accept_kite_quest(npc)
                if not accepted:
                    raise ValueError('请先与城郊少年交谈并解开谜题')
                return accepted
            live_state = store.state
            row = live_state.story_opening
            refresh_skills = False
            context = live_state.travel['instance']
            mid_context = context['map_id'] if context else None
            system = SYSTEM_STORY_SCENES[mid_context] if mid_context in SYSTEM_STORY_PARENTS else None
            dream_stage = mid_context==DREAM_MAP and qid in DREAM_PATH and context['plane_id']==620538
            plane_stage = context and context['phase']=='active' and (
                dream_stage or system and qid in system[1] and context['plane_id']==system[0].plane)
            if (not row or not quick.c.scene_ready or live_state.travel['pending'] or (context and not plane_stage)
                    or qid != row['quest']):
                # 客户端切门派/进图后会批量发送上万条非当前主线 ACCEPT_REQ(0x1b64)；
                # 避免深拷贝 3MB 存档并每条回发 9.3KB 快照灌爆 TCP 缓冲。
                if mid == quest.ACCEPT_REQ and rsp is not None:
                    return []
                if (qid == 3476 and row and row.get('quest') in TERMINAL_STAGES
                        and row.get('bits') == TERMINAL_STAGES[row['quest']] and rsp is not None):
                    return [
                        quest.build_result(rsp, qid, -1),
                        build_system_chat('当前主线剧情已全部完结，后续篇章敬请期待。', server_time=int(store.wall_clock())),
                    ]
                raise ValueError('请先完成当前主线桥段')
            state = copy.deepcopy(live_state)
            row = state.story_opening
            context = state.travel['instance']
            if qid in TERMINAL_STAGES and row['bits']==TERMINAL_STAGES[qid]:
                raise ValueError('当前主线已交付')
            map_id = SCHOOL_MAPS[qid] if qid in SCHOOL_MAPS else (10046 if qid in CLOUD_BRIDGE else 10038 if qid in (2665,2666) else 13950 if qid in CLOUD_CITY else 10001)
            if dream_stage:
                map_id = DREAM_MAP
            if qid==25595 and mid==quest.COMMIT_REQ:
                map_id = SHARED_STAGES['25595']['commit_map']
            if qid==YANLAI_TOWN.quest and mid==quest.COMMIT_REQ:
                map_id = YANLAI_TOWN.world
            if qid==2603 and mid==quest.COMMIT_REQ:
                map_id = 10038
            if mid==quest.NPC_TALK_REQ and qid in SCHOOL_TARGETS:
                map_id = next((t.get('map_id',map_id) for t in SCHOOL_TARGETS[qid] if t['index']==index),map_id)
            current_map = quick.c.travel.location['map_id']
            if (current_map != map_id and qid not in MAP_INDEPENDENT_STAGES
                    and (qid,current_map)!=(9012,10002)):
                raise ValueError('请返回当前剧情所在地图')
            packets = []
            if mid == quest.NPC_TALK_REQ:
                if qid==10177 and index==2 and row['bits']&3!=3:
                    raise ValueError('请先与离玉堂交谈并加入盟会。')
                if qid in (25261,3940,3943,1920,1928,27155,32630,36522) and state.travel['history'].get(self.transfer_token(row))!='complete':
                    raise ValueError('请先抵达下一处寻访地点。')
                if qid == 35051 and not row['bits'] and state.travel['history'].get(self.transfer_token(row)) != 'complete':
                    raise ValueError('请先乘舟抵达移花本岛')
                # 5651 的桥段引用索引 3，所属任务 5456 的唯一交谈目标编号为 0。
                if qid==5651 and index==3:index=0
                target = TALKS.get(qid, {}).get(index)
                world = quick.c.npcs
                point = world.interaction_point(npc)
                if not target or world.talking != npc or not point or target != (point['template_id'], point['instance_id']):
                    raise ValueError('请与当前剧情指定的人物交谈')
                if qid in SCHOOL_TARGETS:
                    local = [t['index'] for t in SCHOOL_TARGETS[qid]].index(index)
                    if not objective_ready(qid,row['bits'],SCHOOL_TARGETS[qid][local]):
                        raise ValueError('请先完成前面的剧情目标')
                    progress_bit = prod(SCHOOL_RADICES[qid][:local])
                    completed = school_counts(qid,row['bits'])[local]
                else:
                    local = list(TALKS[qid]).index(index)
                    progress_bit = 1 << local
                    completed = row['bits'] & progress_bit
                if not completed:
                    if qid == 5627:
                        held = sum(item.count for item in state.items if item.template_id == 10504004)
                        if held <= row['bits'].bit_count():
                            raise ValueError('请先到财神阁货堆补领兵器，再交给护卫队长。')
                    if qid == 10826:
                        held = sum(item.count for item in state.items if item.template_id == BAG_QUESTS[qid])
                        if held < SCHOOL_TARGETS[qid][0]['second']:
                            raise ValueError('请找齐散落的书籍，再交给史博科。')
                    row['bits'] += progress_bit
                    if (qid,index) in ((25084,1),(25091,0)):
                        row['since'] = ceil(quick.clock())
                    packets.append(quest.build_events([(1, (qid, local, 1, None))]))
            elif mid == quest.COMMIT_REQ:
                if qid==27036 and row.pop('tangmen_27029_finish_transfer',False):
                    token = self.transfer_token(dict(row,quest=27029))
                    if state.travel['history'].get(token)!='complete':
                        raise ValueError('请先完成如诗如雨传送并等待地图加载。')
                if qid==3951 and row.pop('taibai_3949_finish_transfer',False):
                    token = self.transfer_token(dict(row,quest=3949))
                    if state.travel['history'].get(token)!='complete':
                        raise ValueError('请先完成剑坪传送并等待地图加载。')
                if qid==39619 and row.pop('shendao_39720_finish_transfer',False):
                    token = self.transfer_token(dict(row,quest=39720))
                    if state.travel['history'].get(token)!='complete':
                        raise ValueError('请先完成密道出口传送并等待地图加载。')
                if qid==36527 and row.pop('wudu_36526_finish_transfer',False):
                    token = self.transfer_token(dict(row,quest=36526))
                    if state.travel['history'].get(token)!='complete':
                        raise ValueError('请先完成巫月传送并等待地图加载。')
                field = CHAPTER_REPORT_FIELDS.get(qid)
                if field and not row.pop(field,False):
                    raise ValueError('请先完成当前主任务的桥段。')
                if qid==36522 and state.travel['history'].get(self.transfer_token(row))!='complete':
                    raise ValueError('请先返回四遗堂。')
                if qid==2701 and state.travel['history'].get(self.transfer_token(row))!='complete':
                    raise ValueError('请先抵达黑水泽。')
                if entry != (0, ()) or mask:
                    raise ValueError('开场剧情提交入口错误')
                if qid in BAG_QUESTS and qid != 10814:
                    targets = SCHOOL_TARGETS[qid]
                    original = row['bits']
                    missing = False
                    for index,template in bag_item_targets(qid,targets).items():
                        held = sum(item.count for item in state.items if item.template_id == template)
                        required = targets[index]['second']
                        current = min(held,required)
                        previous = school_counts(qid,row['bits'])[index]
                        row['bits'] += (current-previous)*prod(SCHOOL_RADICES[qid][:index])
                        missing |= current < required
                    if missing and row['bits'] != original:
                        store._commit(state)
                if qid==28848:
                    from story_gaibang import BAIT
                    if not any(item.template_id==BAIT for item in state.items):
                        raise ValueError('请先向淘淘补领鱼饵。')
                if qid==12704:
                    if row['bits'].bit_count()!=SCHOOL_TARGETS[qid][0]['second']:
                        raise ValueError('还有被擒的高手尚未解救')
                elif qid in SCHOOL_TARGETS and qid not in EVENT_END and qid not in WAIT and row['bits'] != prod(SCHOOL_RADICES[qid]) - 1:
                    raise ValueError('当前门派剧情目标尚未完成')
                if qid in TALKS and qid not in SCHOOL_TARGETS and row['bits'] != (1 << len(TALKS[qid])) - 1:
                    raise ValueError('还有剧情人物尚未交谈')
                if qid in WAIT and quick.clock() < row['since'] + WAIT[qid]:
                    raise ValueError('请稍候再提交')
                if qid in EVENT_END and row['bits'] != EVENT_END[qid] or qid == 19 and row['bits'] != 26:
                    raise ValueError('尚未收到本段剧情场景的完成事件')
                if qid==2901 and row['bits']!=7:
                    raise ValueError('请跟随飘带并调查圣花附近的遗骸。')
                if qid==2603 and (state.travel['instance'] or state.travel['pending']):
                    raise ValueError('请先随秦拭雪登船，等幽夜城加载完成。')
                path = story_path(qid,row.get('route'),late_pool=row.get('late_pool',False))
                if qid == 10:
                    path = SCHOOL_PATHS[quick.role['career']]
                terminal = qid == path[-1]
                if terminal and qid not in TERMINAL_STAGES:
                    raise ValueError('后续剧情尚未接入')
                if qid==9122 and not any(i.template_id==BAG_QUESTS[9121] for i in state.items):
                    raise ValueError('请重新取得捕快服。')
                if qid in GATHER_QUESTS:row.pop('picked',None)
                if qid in WORLD_DROP_FIELDS:row.pop(WORLD_DROP_FIELDS[qid],None)
                if qid==12701:row.pop('shortcut_at',None)
                if qid==12726 and quick.clock()<row['since']+19:
                    row['shortcut_at'] = row['since']
                if qid==3937:row.pop('descent_at',None)
                if qid==7222:row.pop('crossing_at',None)
                if qid==7242:row.pop('tower_at',None)
                if qid==7243:row.pop('flight_at',None)
                if qid==27090:row.pop('cliff_at',None)
                if qid==27140:row.pop('suixing_return_at',None)
                if qid==11052:row.pop('tianjue_at',None)
                if qid==9015:
                    row.pop('late_pool',None)
                following = qid if terminal else path[path.index(qid)+1]
                if plane_stage and (qid==3473 if dream_stage else qid==system[1][-1]):
                    context['phase'] = 'complete'
                # 39615原提交buff贯穿39616原父；拆子不重置其25秒起点。
                since = row['since'] if qid in (39716,39717,39718) else quick.clock()
                completed = TERMINAL_STAGES[qid] if terminal else 0
                if qid==36520:
                    completed = row.pop('wudu_36020_carry',0)
                if qid==36517:
                    carry,completed = divmod(row.pop('wudu_36019_carry',0),2)
                    if carry:
                        row['wudu_36019_carry'] = carry
                if qid==36518:
                    completed = row.pop('wudu_36019_carry',0)
                if qid==39721:
                    completed = row.pop('shendao_39620_carry',0)
                if qid==39719 and row.pop('shendao_39720_legacy_done',False):
                    completed = 1
                if qid==36526:
                    completed = row.pop('wudu_36011_carry',0)
                if qid==39716:
                    carry,completed = divmod(row.pop('shendao_39616_carry',0),2)
                    if carry:
                        row['shendao_39616_carry'] = carry
                if qid==39717:
                    completed = row.pop('shendao_39616_carry',0)
                if qid==36512 and row.pop('liufenglan_36014_legacy_done',False):
                    completed = 1
                if qid==36514:
                    carry,completed = divmod(row.pop('wudu_36015_carry',0),2)
                    if carry:
                        row['wudu_36015_carry'] = carry
                if qid==36515:
                    completed = row.pop('wudu_36015_carry',0)
                if qid==39725 and row.pop('shendao_39726_legacy_done',False):
                    completed = 1
                if qid==36524 and row.pop('fangyufeng_36024_legacy_done',False):
                    completed = 1
                if qid==36522 and row.pop('bailiyanyang_36022_legacy_done',False):
                    completed = 1
                if qid==39714 and row.pop('shendao_39715_legacy_done',False):
                    completed = 1
                if qid==36510 and row.pop('bailiyanyang_legacy_done',False):
                    completed = 1
                if qid==28845:
                    carry,completed = divmod(row.pop('gaibang_28814_carry',0),6)
                    if carry:
                        row['gaibang_28814_carry'] = carry
                    if 'gaibang_28814_picked' in row:
                        row['picked'] = row.pop('gaibang_28814_picked')
                if qid==28846:
                    completed = row.pop('gaibang_28814_carry',0)
                if qid==28891:
                    carry,completed = divmod(row.pop('gaibang_28821_carry',0),2)
                    if carry:
                        row['gaibang_28821_carry'] = carry
                if qid==28892:
                    carry,completed = divmod(row.pop('gaibang_28821_carry',0),4)
                    if carry:
                        row['gaibang_28821_carry'] = carry
                    if 'gaibang_28821_picked' in row:
                        row['picked'] = row.pop('gaibang_28821_picked')
                if qid==28848:
                    completed = row.pop('gaibang_28821_carry',0)
                if qid==28874:
                    completed = row.pop('gaibang_28815_carry',0)
                    if 'gaibang_28815_picked' in row:
                        row['picked'] = row.pop('gaibang_28815_picked')
                if qid==29983 and row.pop('gaibang_28894_legacy_done',False):
                    completed = 1
                if qid==28840:
                    completed = row.pop('gaibang_28830_carry',0)
                if qid==28895:
                    completed = row.pop('gaibang_28826_carry',0)
                if qid==28897:
                    completed = row.pop('gaibang_28828_carry',0)
                if qid==28871:
                    carry,completed = divmod(row.pop('gaibang_28811_carry',0),2)
                    if carry:
                        row['gaibang_28811_carry'] = carry
                if qid==28872:
                    completed = row.pop('gaibang_28811_carry',0)
                if qid in (27076,27077):
                    carry,completed = divmod(row.pop('tangmen_27075_carry',0),2)
                    if carry:
                        row['tangmen_27075_carry'] = carry
                if qid in (27056,27057,27058,27059):
                    carry,completed = divmod(row.pop('tangmen_27055_carry',0),520 if qid==27057 else 2)
                    if carry:
                        row['tangmen_27055_carry'] = carry
                if qid in (27141,27142,27143):
                    carry,completed = divmod(row.pop('tangmen_27140_carry',0),2)
                    if carry:
                        row['tangmen_27140_carry'] = carry
                if qid==27101:
                    carry,completed = divmod(row.pop('tangmen_27100_carry',0),2)
                    if carry:
                        row['tangmen_27100_carry'] = carry
                if qid==27102:
                    completed = row.pop('tangmen_27100_carry',0)
                if qid==27061:
                    carry,completed = divmod(row.pop('tangmen_27060_carry',0),100)
                    if carry:
                        row['tangmen_27060_carry'] = carry
                if qid==27062:
                    completed = row.pop('tangmen_27060_carry',0)
                if qid==27041 and row.pop('tangni_legacy_done',False):
                    completed = 1
                if qid==27071 and row.pop('wangzhijun_legacy_done',False):
                    completed = 1
                row.update(quest=following, since=ceil(since) if following in (2014,2032,2072,2122,2203,2217,11066,12740,12678,12726,14583,20466,20477,25420,26006,26007,26037,26043,26044,16110,16101,16122,3301,17959,17960,17961,17965,17966,17990,18505,18510,18020,18125,18151,18152) else int(since), bits=completed)
                field = CHAPTER_REPORT_FIELDS.get(row['quest'])
                if field:
                    row[field] = True
                if qid==3949:
                    row['taibai_3949_finish_transfer'] = True
                if qid==27029:
                    row['tangmen_27029_finish_transfer'] = True
                if qid==39720:
                    row['shendao_39720_finish_transfer'] = True
                if qid==36526:
                    row['wudu_36526_finish_transfer'] = True
                if str(row['quest']) in SHARED_STAGES:
                    from career_transfer_story import story_career
                    row['route'] = story_career(store.state.story_opening, quick.role['career'])
                if following==12655:
                    from native_purchase_store import Offer
                    from story_fanghua_items import HAWK_FEATHER
                    offer = Offer('story.12606',HAWK_FEATHER,1,'points',0,1)
                    store._offer(offer)
                    store._deliver(state,offer,1)
                if following==20460:
                    from native_purchase_store import Offer
                    offer = Offer('story.19836',10512012,1,'points',0,1)
                    store._offer(offer)
                    store._deliver(state,offer,1)
                if qid in REWARDS:
                    from native_purchase_store import Offer
                    reward = REWARDS[qid]
                    if qid==12606:
                        from story_fanghua_items import HAWK_FEATHER
                        store._consume_exchange_items(state,HAWK_FEATHER,1)
                    if qid in (14403,14404,14415,14422,14425,14427,14428,19802,19817,19818,19832,19833):
                        for collect in GATHER_REPORTS[qid]:
                            targets = SCHOOL_TARGETS[collect]
                            for index,template in bag_item_targets(collect,targets).items():
                                store._consume_exchange_items(state,template,targets[index]['second'])
                    if qid==19809:
                        store._consume_exchange_items(state,10512008,1)
                    if qid==19813:
                        store._consume_exchange_items(state,10512009,1)
                    if qid==19836:
                        store._consume_exchange_items(state,10512012,1)
                    if qid==14415:
                        store._consume_exchange_items(state,10509007,1)
                    if qid==14420:
                        # 原表的药包回收项重复，磨药与补领各只交付一个药包。
                        for template in (10509008,10509009,10509010):
                            if any(item.template_id==template for item in state.items):
                                store._consume_exchange_items(state,template,1)
                    if qid==12609:
                        store._consume_exchange_items(state,10501022,1)
                    if qid==12610:
                        store._consume_exchange_items(state,10501012,5)
                    if qid==7500:
                        if not any(i.template_id==19000002 for i in state.items):
                            raise ValueError('请从暗器匣子取回火器，交给唐二。')
                        store._consume_exchange_items(state,19000002,1)
                    if qid==7215:
                        if sum(i.count for i in state.items if i.template_id==19000001)<3:
                            raise ValueError('请采齐三株盘龙七交给齐落梅。')
                        store._consume_exchange_items(state,19000001,3)
                    if qid==30615:
                        store._consume_exchange_items(state,10518004,5)
                    if qid==9008:
                        store._consume_exchange_items(state,10506001,3)
                    if qid==9014:
                        store._consume_exchange_items(state,10506003,1)
                    if qid==9105:
                        store._consume_exchange_items(state,BAG_QUESTS[9121],1)
                    if qid==10826:
                        store._consume_exchange_items(state,BAG_QUESTS[qid],SCHOOL_TARGETS[qid][0]['second'])
                    if qid==10828:
                        store._consume_exchange_items(state,BAG_QUESTS[qid],1)
                    if qid==28821:
                        from story_gaibang import BAIT
                        store._consume_exchange_items(state,BAIT,1)
                    if qid==5426:
                        if sum(i.count for i in state.items if i.template_id==10504004)<3:
                            raise ValueError('请到财神阁货堆补齐三份兵器，再回来交付。')
                        store._consume_exchange_items(state,10504004,3)
                    from story_skill_rewards import grant as grant_story_skills
                    refresh_skills = grant_story_skills(state, qid, quick.role['career'], quick.role['level'])
                    for good in reward['goods']:
                        if good['career'] not in (None, quick.role['career']):
                            continue
                        if good['kind'] == 'skill':
                            continue
                        else:
                            offer = Offer(f"story.{qid}", good['id'], good['count'], 'points', 0, int(good['bound']))
                            store._offer(offer)
                            store._deliver(state, offer, 1)
                    if reward['silver']:
                        state.wallets['bound_silver'] = state.wallets.get('bound_silver', 0) + reward['silver']
                    if reward.get('xiuwei'):
                        from jingmai_protocol import build_xiuwei_sync
                        state.wallets['xiuwei']=state.wallets.get('xiuwei',0)+reward['xiuwei']
                        packets.append(build_xiuwei_sync(state.wallets['xiuwei']))
                    if qid in PAID:
                        if not reward['exp_max_level'] or quick.role['level'] <= reward['exp_max_level']:
                            actor_experience_state.credit(state, quick.role, reward['experience'])
                        token = quick.nonce + '.' + hashlib.sha256(inner).hexdigest()
                        row['receipt'] = [*reward_tokens(row), token]
                if qid in (16819,16822):
                    from static.dungeons.designer_event_protocol import actor_membership
                    packets.append(actor_membership(mall.actor, 18912 if qid==16822 else 18913, leave=True))
                if qid in EVENT_REWARDS and EVENT_REWARDS[qid][0] not in completed_events(state.quick_events):
                    from native_purchase_store import Offer
                    from jingmai_protocol import build_xiuwei_sync
                    event,silver,xiuwei,items=EVENT_REWARDS[qid]
                    for item in items:
                        offer=Offer(f'story.{event}',item,1,'points',0,1)
                        store._offer(offer)
                        store._deliver(state,offer,1)
                    if silver:
                        state.wallets['bound_silver']=state.wallets.get('bound_silver',0)+silver
                    if xiuwei:
                        state.wallets['xiuwei']=state.wallets.get('xiuwei',0)+xiuwei
                        packets.append(build_xiuwei_sync(state.wallets['xiuwei']))
                packets.append(quest.build_result(rsp, qid, 0))
                if qid in (25090, 2601):
                    from native_school_events import START_QUEST, opening_packets
                    if START_QUEST.get(quick.role['career']) == qid:
                        packets.extend(opening_packets(state, quick.role['career']))
                if qid==2646 and self.wanxiang.prepare(state):
                    packets.append(quest.build_result(quest.ACCEPT_RSP,63012,0))
                if qid in (1928,27155) and self.meditation_branch.prepare(state):
                    packets.append(quest.build_result(quest.ACCEPT_RSP,state.story_opening[story_meditation_branch.FIELD]['quest'],0))
                if qid==2053 and self.modern.prepare(state):
                    packets.extend(story_modern_entry.acceptance_presentations(state.story_opening[story_modern_entry.FIELD]['quest']))
                presentation = [] if terminal else acceptance_presentations(row['quest'])
                if row['quest']==5414 and quick.c.npcs.map_id==10010:
                    presentation.append(quest.build_result(quest.ACCEPT_RSP,5414,0))
                packets.extend(presentation)
            else:
                raise ValueError('当前开场任务已自动接取')
            if state != store.state:
                if mid == quest.COMMIT_REQ:
                    from achievement_events import record
                    record(state,6,(qid,))
                    if qid == 17170:
                        record(state,9,(18748,))
                if mid == quest.COMMIT_REQ and qid in PAID:
                    packets.extend(commit_reward(mall, quick.role, state, 'story', token, quick.c.experience))
                    mall._restore()
                    packets.extend([*mall.snapshot_packets(), mall.money(), actor_experience_state.packet(store.state, quick.role)])
                else:
                    store._commit(state)
                    if mid==quest.COMMIT_REQ:
                        reward=REWARDS.get(qid,{})
                        if qid in EVENT_REWARDS or reward.get('goods'):
                            mall._restore()
                            packets.extend(mall.snapshot_packets())
                        if (qid in EVENT_REWARDS and EVENT_REWARDS[qid][1]) or reward.get('silver'):
                            packets.append(mall.money())
                    if mid==quest.COMMIT_REQ and qid in (16203,16204,16205,25216):
                        packets.extend(self.bridge_effect_packets(store.state.story_opening))
                if mid==quest.COMMIT_REQ and qid in (39615,12631,12640,12677,12700):
                    packets.extend(self.bridge_effect_packets(store.state.story_opening))
            if mid == quest.COMMIT_REQ and (refresh_skills or qid in (5421,9001) and {5421:1102090,9001:900006}[qid] not in quick.c.active[0].groups):
                profile,_=quick.c.prepare_identity_profile(store.state)
                packets.extend(quick.c.sync_shenbing_profile(profile))
                quick.c.active[1].profile = profile
            packets.append(quick.snapshot(store.state))
            if mid==quest.COMMIT_REQ and qid==3470:
                try:
                    packets.extend(quick.c.instances.enter_story_scene(dream_handoff=True))
                except (OSError, ValueError) as error:
                    text = f'进入长生幻境失败，请与杨绵绵交谈重试。{error}'
                    packets.append(build_system_chat(text, server_time=int(quick.clock())))
            if mid==quest.COMMIT_REQ and qid==3433:
                try:
                    packets.extend(quick.c.instances.enter_story_scene(lixian_handoff=True))
                except (OSError, ValueError) as error:
                    text = f'进入雪衣楼失败，请与风妪交谈重试。{error}'
                    packets.append(build_system_chat(text, server_time=int(quick.clock())))
            return packets
        except ExperienceDeliveryError as error:
            # 经验升级事务已落盘，同步工作由既有恢复队列继续。
            return [quest.build_result(rsp, qid, 0), *presentation, quick.snapshot(store.state),
                    build_system_chat(str(error), server_time=int(quick.clock()))]
        except (ValueError, OSError) as error:
            return ([quest.build_result(rsp, qid, -1)] if rsp else []) + [
                build_system_chat(str(error), server_time=int(quick.clock())), quick.snapshot(store.state)]
