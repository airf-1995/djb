"""GM commands run on the game's owning thread, or under its offline lock.

The command receipt is committed in the same JSON transaction as the mutation.
SQLite is transport/status only; retry after a crash cannot grant twice.
"""
import copy
from contextlib import contextmanager, nullcontext
from dataclasses import asdict,replace
import json
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time
import uuid

from native_purchase_store import Offer, PurchaseError, integer, MAX_MONEY, purchase_save_guard, transaction_lock
import native_cloud_city_bag as cloud_city
from native_role_store import load_roles
from mentor_gift import KEY as MENTOR_KEY, set_master
from native_items import NormalItem
from original_bag_layout import allocation_slots,SPECIAL_SLOTS
from native_bag_expansion import INSTALLED_SLOTS

HERE=Path(__file__).resolve().parent
GM_VERSION=12
WALLETS={'points':'点券','bound_points':'绑定点券','score':'积分','silver':'银两','bound_silver':'碎银','tiankui':'天魁币','shenbing_soul':'神魄','xiuwei':'修为','qingmei_tokens':'青梅令','langwen_smelt_points':'琅纹熔炼值'}
# Original MoneyLimitInfo +C8/+E8, identical at levels 1–200.
WALLET_LIMITS={'qingmei_tokens':1000000,'langwen_smelt_points':10000000}
POWER_LABELS={0:'气血',1:'内息',3:'定力',4:'杀意',9:'职业资源1',10:'职业资源2',11:'职业资源3',12:'职业资源4'}
ACTIONS={'longzhu_select','longzhu_feed','grant','grant_batch','wallet','restore','restore_resources','clear_item_cooldowns','set_skill_cd','b2_showcase','training_dummy','sort_bag','clear_bag','max_base_xinfa','max_xinfa_yanxi','max_identity_exp','max_shenbing','max_child_skills','max_fashion_collect','fix_xinfa_slot_growth','complete_main_story','complete_child_growth','dungeon_control','resync_skills','set_level','set_mentor','cloud_city_exchange','open_zongxiang','complete_partner_story','yulingong_fire','yulingong_smelter','yulingong_season','yulingong_final','yulingong_growth','yulingong_gear','yulingong_plans','yulingong_hunyuan','yulingong_team'}

def validate_grant(row,policies):
    if type(row) is not dict or set(row)!={'template_id','count','bound'}:raise ValueError('批量道具字段错误')
    tid=integer(row['template_id'],1,2**32-1,'道具编号')
    if tid not in policies:raise ValueError('道具类型尚未支持')
    integer(row['count'],1,65535,'发放数量');integer(row['bound'],0,1,'绑定标记')
    from native_lingshi_catalog import tables as _lingshi_tables
    if tid in {int(_r['iItemId']) for _r in _lingshi_tables()['LingshiTable']}:
        raise ValueError('灵势道具不能由GM直接发放（会缺少灵势实例数据）；请通过游戏内化灵/引灵获得')


def validate_item_guid(guid):
    if (type(guid) is not str or not re.fullmatch('[1-9][0-9]{0,19}',guid)
            or int(guid)>2**64-1):raise ValueError('真实物品编号须为规范 uint64 十进制字符串')

def validate_command(command,policies):
    if type(command) is not dict:raise ValueError('命令格式错误')
    action=command.get('action')
    fields={'longzhu_select':{'action','slot','mode'},
            'longzhu_feed':{'action','slot','count','material_position','item_guid'},'grant':{'action','template_id','count','bound'},
            'grant_batch':{'action','items'},'set_level':{'action','level'},
            'set_mentor':{'action','master_name','master_id'},
            'cloud_city_exchange':{'action'},
            'open_zongxiang':{'action','item_guid'},
            'restore_resources':{'action','scope'},'sort_bag':{'action'},'clear_bag':{'action'},'max_base_xinfa':{'action'},'max_xinfa_yanxi':{'action'},'complete_main_story':{'action'},'complete_child_growth':{'action'},'max_identity_exp':{'action'},'max_shenbing':{'action'},'max_child_skills':{'action'},'max_fashion_collect':{'action'},'fix_xinfa_slot_growth':{'action','slot','growth'},'resync_skills':{'action'},
            'dungeon_control':{'action','operation'} | (
                {'difficulty'} if command.get('operation')=='set_difficulty' else
                {'stage'} if command.get('operation')=='jump_stage' else set()),
            'wallet':{'action','currency','amount'},'restore':{'action'},
            'clear_item_cooldowns':{'action'},'set_skill_cd':{'action','target','seconds'},
            'b2_showcase':{'action','operation'} | ({'career'} if command.get('operation')=='start' else set()),
            'training_dummy':{'action','operation'} | ({'mode'} if command.get('operation')=='spawn' else set()),
            'complete_partner_story':{'action','partner_id'},
            'yulingong_fire':{'action','operation','instance_id'},
            'yulingong_hunyuan':{'action','operation'} | (
                {'layer','drop_index'} if command.get('operation')=='challenge' else
                {'layer'} if command.get('operation')=='claim' else set()),
            'yulingong_team':{'action','operation'} | (
                {'level','camp_pos','node_pos','double_drop','training'} if command.get('operation')=='start' else
                {'token','accepted'} if command.get('operation')=='answer' else
                {'token','team_action'} if command.get('operation')=='act' else
                {'token'} if command.get('operation') in ('status','prepare','admit','claim','abort','exit') else set()),
            'yulingong_season':{'action','operation','season_id'},
            'yulingong_final':{'action','operation','route_id','node_id','affix_ids','boss_value'},
            'yulingong_growth':{'action','operation','talent_id'},
            'yulingong_gear':{'action','operation'} | (
                {'kind','count'} if command.get('operation')=='exchange' else
                {'items'} if command.get('operation')=='fuse' else
                {'item_guid','bag_pos','material_count'} if command.get('operation')=='polish' else
                {'item_guid','bag_pos'}),
            'yulingong_plans':{'action','operation','plan_slot'} | (
                {'slots','name'} if command.get('operation')=='save' else
                {'name'} if command.get('operation')=='rename' else set()),
            'yulingong_smelter':{'action','operation','item_guid','bag_pos'}
                | ({'forge_type','target_attr'} if command.get('operation')=='smelt' else set())}
    if action not in ACTIONS or set(command)!=fields[action]:raise ValueError('不支持的 GM 命令')
    if action=='open_zongxiang':
        validate_item_guid(command['item_guid'])
    if action in ('longzhu_select','longzhu_feed'):
        integer(command['slot'],0,12,'珑铸部位')
        if action=='longzhu_select':
            if command['mode']not in ('legacy','heart'):raise ValueError('珑铸选择须为旧珑铸或新心元')
        else:
            integer(command['count'],1,65535,'珑铸材料数量')
            integer(command['material_position'],0,65535,'珑铸材料背包位置')
            validate_item_guid(command['item_guid'])
    if action=='grant':
        validate_grant({k:v for k,v in command.items() if k!='action'},policies)
    if action=='grant_batch':
        if type(command['items']) is not list or not 1<=len(command['items'])<=20:raise ValueError('一次批量发放支持1–20行')
        for row in command['items']:validate_grant(row,policies)
    if action=='set_level':integer(command['level'],1,200,'原始等级范围1–200')
    if action=='dungeon_control':
        op=command.get('operation')
        if op not in ('set_difficulty','reset_boss','jump_stage','force_leave'):raise ValueError('不支持的副本控制动作')
        if op=='set_difficulty':
            from dungeon_difficulty import DIFFICULTIES
            if command.get('difficulty') not in DIFFICULTIES:raise ValueError('无效的副本难度档位')
        elif op=='jump_stage':
            integer(command['stage'],1,20,'副本阶段')
    if action=='set_skill_cd':
        if command.get('target') not in ('peacock','dabei','zhenpai','all'):raise ValueError('无效的技能冷却目标')
        sec=command.get('seconds')
        if sec is not None and (type(sec) is not int or not 0<=sec<=3600):raise ValueError('技能冷却秒数须为0–3600的整数或空（恢复正常）')
    if action=='b2_showcase':
        op=command.get('operation')
        if op not in ('start','stop'):raise ValueError('无效的同屏演武指令')
        if op=='start':integer(command.get('career'),0,13,'门派编号须为0–13')
    if action=='training_dummy':
        op=command.get('operation')
        if op not in ('spawn','remove'):raise ValueError('无效的木桩操作指令')
        if op=='spawn' and command.get('mode') not in ('normal','boss'):
            raise ValueError('木桩类型须为 normal 或 boss')
    if action=='set_mentor':
        name,rid=command['master_name'],command['master_id']
        if type(name) is not str or not name.strip() or '\0' in name or len(name.encode('utf-8'))>31:
            raise ValueError('师父角色名无效')
        if type(rid) is not str or not re.fullmatch('[1-9][0-9]{0,19}',rid) or int(rid)>=2**64:
            raise ValueError('师父角色编号无效')
    if action=='yulingong_fire':
        from yulingong_fire import OPERATIONS
        if type(command['operation']) is not str or command['operation'] not in OPERATIONS:raise ValueError('离火动作无效')
        instance_id=command['instance_id']
        if (type(instance_id) is not str or not re.fullmatch('[1-9][0-9]{0,19}',instance_id)
                or int(instance_id)>2**64-1):raise ValueError('离火实例编号无效')
    if action=='yulingong_final':
        if command['operation']!='configure':raise ValueError('本地终局动作无效')
        for key in ('route_id','node_id'):
            if type(command[key]) is not int or command[key]<=0:raise ValueError('本地终局路线和节点须为正整数')
        affixes=command['affix_ids']
        if (type(affixes) is not list or len(affixes)>40
                or any(type(value) is not int or value<=0 for value in affixes)
                or len(affixes)!=len(set(affixes))):raise ValueError('本地终局词缀须为至多40项不重复正整数列表')
        integer(command['boss_value'],0,100,'本地终局首领气血增幅')
    if action=='yulingong_hunyuan':
        if command['operation'] not in ('query','challenge','claim','quit'):raise ValueError('本地魂渊动作无效')
        if command['operation'] in ('challenge','claim'):integer(command['layer'],1,999,'本地魂渊层号')
        if command['operation']=='challenge':integer(command['drop_index'],0,3,'本地魂渊掉落档位')
    if action=='yulingong_team':
        operation=command['operation']
        if operation not in ('start','answer','status','prepare','admit','act','claim','abort','exit'):
            raise ValueError('本地羽林宫多人动作无效')
        if operation=='start':
            integer(command['level'],1,2**31-1,'羽林宫路线')
            integer(command['camp_pos'],1,6,'羽林宫营地')
            integer(command['node_pos'],1,5,'羽林宫节点')
            integer(command['double_drop'],0,1,'羽林宫双倍掉落')
            if type(command['training']) is not bool or command['training'] and command['double_drop']:
                raise ValueError('羽林宫训练与双倍组合错误')
        elif operation=='answer':
            if type(command['accepted']) is not bool:raise ValueError('羽林宫确认必须明确同意或拒绝')
            if type(command['token']) is not str or not re.fullmatch('[0-9a-f]{32}',command['token']):raise ValueError('羽林宫确认编号无效')
        elif operation in ('status','prepare','admit','claim','act','abort','exit'):
            if type(command['token']) is not str or not re.fullmatch('[0-9a-f]{32}',command['token']):raise ValueError('羽林宫确认编号无效')
            if operation=='act' and type(command['team_action']) is not dict:raise ValueError('羽林宫共享动作格式错误')
    if action=='yulingong_growth':
        if command['operation'] not in ('unlock','upgrade'):raise ValueError('本地成长动作无效')
        if type(command['talent_id']) is not int or command['talent_id']<=0:raise ValueError('本地成长天赋编号须为正整数')
    if action=='yulingong_season':
        if command['operation'] not in ('settle','claim','inherit'):raise ValueError('本地赛季动作无效')
        if type(command['season_id']) is not int or command['season_id']<=0:raise ValueError('本地赛季编号须为正整数')
    if action=='yulingong_smelter':
        if command['operation'] not in ('smelt','keep','discard'):raise ValueError('冶炼动作无效')
        guid=command['item_guid']
        if (type(guid) is not str or not re.fullmatch('[1-9][0-9]{0,19}',guid)
                or int(guid)>2**64-1):raise ValueError('战牌编号无效')
        integer(command['bag_pos'],0,65535,'战牌背包位置')
        if command['operation']=='smelt':
            if type(command['forge_type']) is not int or command['forge_type'] not in (1,2,3,4,5):raise ValueError('冶炼类型无效')
            integer(command['target_attr'],0,2**31-1,'冶炼属性编号')
    if action=='yulingong_gear':
        operation=command['operation']
        if operation not in ('exchange','open','initialize','polish','quench','decompose','fuse'):raise ValueError('本地装备动作无效')
        if operation=='exchange':
            kind=command['kind']
            if type(kind) is not str or kind not in ('card','active','exclusive','common','19000','19699'):raise ValueError('本地兑换品类无效')
            integer(command['count'],1,9999 if kind in ('19000','19699') else 1,'本地兑换数量')
        else:
            targets=command['items'] if operation=='fuse' else [command]
            if type(targets) is not list or len(targets)!=(4 if operation=='fuse' else 1):raise ValueError('四符合成须提供四个真实物品')
            for row in targets:
                if operation=='fuse' and (type(row) is not dict or set(row)!={'item_guid','bag_pos'}):raise ValueError('四符合成定位字段错误')
                validate_item_guid(row['item_guid'])
                integer(row['bag_pos'],0,65535,'本地装备背包位置')
            if operation=='fuse' and len({row['item_guid'] for row in targets})!=4:raise ValueError('四符合成 GUID 不可重复')
            if operation=='polish':integer(command['material_count'],1,9999,'打磨材料数量')
    if action=='yulingong_plans':
        operation=command['operation']
        if operation not in ('save','load','rename','delete','share'):raise ValueError('本地方案动作无效')
        integer(command['plan_slot'],1,3,'本地方案编号')
        if operation in ('save','rename'):
            name=command['name']
            if not (operation=='save' and name is None):
                if type(name) is not str or not 1<=len(name)<=32 or name!=name.strip() or not name.isprintable():raise ValueError('方案名称须为1至32个可显示字符且首尾无空白')
        if operation=='save' and command['slots'] is not None:
            from yulingong_plans import SLOTS
            slots=command['slots']
            if type(slots) is not dict or slots.keys()-set(SLOTS):raise ValueError('本地方案装备位错误')
            for guid in slots.values():validate_item_guid(guid)
            if len(slots.values())!=len(set(slots.values())):raise ValueError('方案 GUID 不可重复引用')
    if action=='complete_partner_story':
        from partner_state import PROMOTION_EVENTS
        if integer(command['partner_id'],1,11,'伙伴编号') not in PROMOTION_EVENTS:
            raise ValueError('该伙伴没有晋升剧情。')
    if action=='restore_resources' and command['scope'] not in ('dingli','career','kill_intent','all'):raise ValueError('资源类型错误')
    if action=='wallet':
        if command['currency'] not in WALLETS:raise ValueError('不支持的货币')
        integer(command['amount'],1,MAX_MONEY,'增加金额')
    return command

def resolve_mentor(roles,actor,command):
    if not any(r['actor_id']==actor for r in roles):
        raise ValueError('徒弟角色不在本机角色名单中')
    master=next((r for r in roles if r['name']==command['master_name']),None)
    if master is None or str(master['actor_id'])!=command['master_id']:
        raise ValueError('师父角色不存在或已改名，请重新选择')
    if master['actor_id']==actor:
        raise ValueError('不能将自己登记为师父')
    return master['actor_id']

def backup_store(store,request_id):
    if store.path.exists():
        folder=store.path.parent/'gm_backups';folder.mkdir(exist_ok=True)
        backup=folder/f'{store.actor}_{request_id}.json'
        if not backup.exists():
            with backup.open('xb') as stream:
                stream.write(store.path.read_bytes());stream.flush()
                import os
                os.fsync(stream.fileno())

def sorted_bag(items,policies,bag_slots=32):
    groups={};result=[]
    for item in sorted(items,key=lambda i:i.position):
        if type(item) is NormalItem and item.subtype==0:
            groups.setdefault((item.template_id,item.flags,item.fish_weight,item.use_count,item.expire_time,item.expire_duration,item.furniture_fs),[]).append(item)
        else:result.append(item)
    for key,rows in groups.items():
        remaining=sum(i.count for i in rows);limit=policies[key[0]].stack_limit
        for item in rows:
            if not remaining:break
            count=min(remaining,limit);result.append(replace(item,count=count));remaining-=count
    result.sort(key=lambda i:(i.template_id,-i.flags,i.guid))
    placed=[];occupied=set()
    for item in result:
        position=next((n for n in allocation_slots(item,bag_slots) if n not in occupied),None)
        if position is None:raise ValueError('对应背包分区已满')
        occupied.add(position);placed.append(replace(item,position=position))
    return placed

def execute(mall,command,request_id,*,profile=None,role=None,coordinator=None):
    validate_command(command,mall.catalog.policies)
    if command['action'] in ('cloud_city_exchange','open_zongxiang'):
        if role is None or role['actor_id']!=mall.actor:
            if command['action']=='open_zongxiang':
                raise ValueError('请先选择要开启粽飘香礼盒的角色。')
            raise ValueError('请先选择要兑换时光·云舒的角色。')
        with transaction_lock(mall.store):
            mall.store.assert_current_save()
            return _execute(mall,command,request_id,profile,role,coordinator)
    # 名单核对到徒弟存档提交期间，不能并发改名或替换角色。
    with purchase_save_guard if command['action']=='set_mentor' else nullcontext():
        return _execute(mall,command,request_id,profile,role,coordinator)

def _execute(mall,command,request_id,profile,role,coordinator=None):
    if command['action']in ('longzhu_select','longzhu_feed'):raise ValueError('珑铸本地操作必须由在线养成处理器执行')
    if command['action']=='yulingong_fire':raise ValueError('离火动作必须由在线挑战处理器执行')
    if command['action']=='yulingong_smelter':raise ValueError('战牌冶炼必须由在线羽林宫处理器执行')
    if command['action']=='yulingong_season':raise ValueError('本地赛季必须由在线羽林宫处理器执行')
    if command['action']=='yulingong_hunyuan':raise ValueError('本地魂渊必须由在线魂渊处理器执行')
    if command['action'] in ('yulingong_final','yulingong_growth','yulingong_gear','yulingong_plans','yulingong_team'):raise ValueError('本地终局、成长、装备、方案与组队操作必须由在线羽林宫处理器执行')
    if command['action']=='set_level':raise ValueError('等级只能由离线命令处理器执行')
    if not re.fullmatch('[0-9a-f]{32}',request_id):raise ValueError('无效请求编号')
    store=mall.store
    old=store.state.gm_history.get(request_id)
    if old is not None:
        if old['command']!=command:raise ValueError('请求编号已用于其他操作')
        mall._restore()
        if command['action']=='cloud_city_exchange' and coordinator is not None:
            profile=coordinator.compose_live_profile(store.state)
        return old['result'],sync_packets(mall,command,profile=profile,coordinator=coordinator)
    if len(store.state.gm_history)>=4096:raise ValueError('GM 操作记录已满，请保留存档并联系维护')
    proposed=copy.deepcopy(store.state);extras={}
    action=command['action']
    if action=='set_mentor':
        if role is not None and role['actor_id']!=mall.actor:
            raise ValueError('徒弟角色与当前存档不符')
        master_id=resolve_mentor(load_roles(store.path.parent/'offline_roles.json') or (),mall.actor,command)
        set_master(proposed,master_id)
        result={'message':f"已登记{command['master_name']}为内门师父",'master_id':str(master_id)}
    elif action=='cloud_city_exchange':
        result=cloud_city.exchange(proposed)
    elif action=='open_zongxiang':
        from gift_inventory_rules import ZONGXIANG
        from gift_catalog import level_rule
        from gift_cached_random_rules import draw_cached
        from native_gifts import runtime_catalog
        from native_item_lifetime import activate
        box = next((i for i in proposed.items if i.guid == int(command['item_guid'])), None)
        if type(box) is not NormalItem or box.template_id != ZONGXIANG or box.container != 2 or box.subtype:
            raise ValueError('所选角色背包中已没有这份粽飘香礼盒。')
        rule = level_rule(runtime_catalog()['items'][str(ZONGXIANG)], role['level'])
        if role['level'] < rule['min_level']:
            raise ValueError('达到三十级才能开启粽飘香礼盒。')
        activate(box,store.wall_clock())
        proposed.items.remove(box)
        planned, _ = draw_cached(rule, secrets.randbelow)
        rewards = []
        for grant, quantity in planned:
            tid = grant['template_id']
            offer = Offer(f'gm.{tid}',tid,grant['count'],'points',0,int(grant['bound']))
            store._offer(offer)
            try:
                store._deliver(proposed,offer,quantity)
            except PurchaseError as error:
                if str(error) != 'Bag is full':
                    raise
                raise PurchaseError('背包空间不足，粽飘香礼盒未消耗。') from error
            rewards.append(dict(name=mall.catalog.items[str(tid)]['name'],count=grant['count']*quantity))
        counts = '零一二三四五六七八九十'
        notice = '、'.join(f"「{r['name']}」{counts[r['count']]}份" for r in rewards)
        result = dict(message='粽飘香礼盒已开启，获得'+notice+'。', rewards=rewards)
    elif action=='complete_partner_story':
        if role is None or role['actor_id']!=mall.actor:
            raise ValueError('缺少当前角色的晋升操作上下文。')
        from partner_promotion_quests import mark_offline_event, PROMOTION_EVENTS
        event_id,map_id=PROMOTION_EVENTS[command['partner_id']]
        mark_offline_event(proposed,event_id,map_id,role_level=role['level'])
        result={'message':'已登记离线晋升剧情完成，请返回游戏提交第三段任务领取奖励。',
                'partner_id':command['partner_id'],'event_id':event_id}
    elif action=='grant' or action=='grant_batch':
        rows=command['items'] if action=='grant_batch' else [{k:v for k,v in command.items() if k!='action'}]
        for row in rows:
            offer=Offer('gm.'+str(row['template_id']),row['template_id'],1,'points',0,row['bound'])
            store._deliver(proposed,offer,row['count'])
        result={'message':f"已发放{len(rows)}行道具，共{sum(r['count'] for r in rows)}个"}
    elif action=='wallet':
        currency=command['currency'];before=proposed.wallets.get(currency,0)
        after=integer(before+command['amount'],0,WALLET_LIMITS.get(currency,MAX_MONEY),WALLETS[currency]+'余额')
        proposed.wallets[currency]=after
        result={'message':'货币已增加','before':str(before),'after':str(after)}
    elif action=='restore':
        # This UI command explicitly says HP/MP. A newly persisted XP pool is
        # not permission to refill it through ordinary health restoration.
        for i in(0,1):
            maximum=proposed.powers[i][1];proposed.powers[i]=(maximum,maximum)
        result={'message':'气血与内息已恢复'}
    elif action=='restore_resources':
        scope=command['scope'];effect=mall.items.bag.effect_handler
        wanted=(3,) if scope=='dingli' else (4,) if scope=='kill_intent' else (9,10,11,12) if scope=='career' else (3,4,9,10,11,12)
        extras={i:(effect.powers[i][1],effect.powers[i][1]) for i in wanted if i in effect.powers and effect.powers[i][1]>0}
        if scope=='all':proposed.powers={i:(maximum,maximum) for i,(_,maximum) in proposed.powers.items()}
        elif scope=='kill_intent':
            if 4 not in proposed.powers:raise ValueError('该角色尚未初始化杀意')
            maximum=proposed.powers[4][1];proposed.powers[4]=(maximum,maximum)
        elif not extras:raise ValueError('该角色当前没有可恢复的对应资源')
        result={'message':{'dingli':'定力已补满','career':'职业资源已补满','kill_intent':'杀意已补满',
            'all':'气血、内息、杀意、定力及职业资源已补满'if 4 in proposed.powers else'气血、内息、定力及职业资源已补满'}[scope]}
    elif action=='sort_bag':
        if proposed.cultivation['lingshi'].get('pending_refine'):raise ValueError('请先保留或放弃待确认的淬灵结果，再整理背包')
        before=len(proposed.items);proposed.items=sorted_bag(proposed.items,store.policies,proposed.bag_slots)
        ordinary=sum(i.position<proposed.bag_slots for i in proposed.items);special=len(proposed.items)-ordinary
        result={'message':f'背包已按编号整理，普通区{ordinary}/{proposed.bag_slots}格，食物作物区{special}/300格（原{before}组）'}
    elif action=='clear_bag':
        if proposed.cultivation['lingshi'].get('pending_refine'):raise ValueError('请先保留或放弃待确认的淬灵结果，再清空背包')
        import native_partner_catalog as _partner_catalog
        _owned_partners=proposed.partners.get('owned',{})
        _keep_tids={int(r['nCostItemId']) for r in _partner_catalog.tables()['promote']
                    if not _owned_partners.get(str(int(r['nPartnerId'])),{}).get('advanced')}
        kept=[i for i in proposed.items if i.template_id in _keep_tids]
        removed=len(proposed.items)-len(kept)
        proposed.items=kept
        kept_note=f'、{len(kept)}组未破壁伙伴藏心录' if kept else ''
        result={'message':f'背包已清空，共删除{removed}组物品（已保留当前装备、扩展背包、货币{kept_note}，执行前已自动备份）'}
    elif action=='max_base_xinfa':
        updated_books,maxed_nodes,maxed_skills=_max_base_xinfa(proposed.cultivation['xinfa'],role['level'] if role else 200)
        result={'message':f'已将{updated_books}本非衍心基础心法点满至最高重数（最高九重）、穴位{maxed_nodes}个、心法技能{maxed_skills}项（未改动衍心新心法，执行前已自动备份）'}
    elif action=='max_identity_exp':
        from identity_catalog import IdentityCatalog
        import identity_core
        catalog=IdentityCatalog()
        level=role['level'] if role else 170
        if level not in catalog.exp:raise ValueError(f'等级 {level} 缺少原身份历练配置')
        core=proposed.identity.get('core')
        if not core:
            gender='SEX_MALE'
            if role and role.get('model'):
                gender={0:'SEX_MALE',1:'SEX_FEMALE',2:'SEX_LOLI'}.get(int.from_bytes(bytes.fromhex(role['model'])[:4],'big'),'SEX_MALE')
            core=identity_core.initial_core(level,gender,int(store.wall_clock()),catalog)
            proposed.identity['core']=core
        exp_row=catalog.exp[level]
        exp=core['talent_exp']
        exp['max_exp']=int(exp_row['iExpMax'])
        exp['max_cost_exp']=int(exp_row['iCostMax'])
        before=exp['exp']
        exp['exp']=exp['max_exp']
        identity_core.validate_core(core,catalog)
        result={'message':f'身份历练已补满至上限 {exp["max_exp"]:,}（原 {before:,}）'}
    elif action=='max_shenbing':
        result=_max_all_shenbing(store,proposed,role)
    elif action=='max_child_skills':
        result=_max_all_child_skills(proposed)
    elif action=='max_fashion_collect':
        result=_max_all_fashion(proposed,store.wall_clock())
    elif action=='fix_xinfa_slot_growth':
        result=_fix_xinfa_slot_growth(proposed,command)
    elif action=='max_xinfa_yanxi':
        result=_max_equipped_xinfa_yanxi(proposed.cultivation['xinfa'])
    elif action=='complete_main_story':
        if role is None:raise ValueError('缺少当前角色上下文，无法完成主线')
        from story_complete_all import complete_main_story
        info=complete_main_story(proposed,role,int(store.wall_clock()))
        branch_txt=f'、同步完成支线（{"/".join(info["branches"])}）' if info['branches'] else ''
        skill_txt=f'、解锁剧情技能 {info["granted_skills"]} 项' if info['granted_skills'] else ''
        result={'message':f'已一键完成全部主线任务（共 {info["completed_quests"]} 项{branch_txt}{skill_txt}，执行前已自动备份）',**info}
    elif action=='complete_child_growth':
        from gm_story_child import complete_child_growth
        result=complete_child_growth(store,proposed,role)
    elif action=='b2_showcase':
        if coordinator is None or getattr(coordinator,'b2_showcase',None) is None or not coordinator.scene_ready:
            raise ValueError('同屏演武仅在游戏在线并进入场景后可用')
        op=command['operation']
        if op=='start':
            from career_profiles import load_profiles
            cname=load_profiles(70,career_id=command['career'])[command['career']]['name']
            result={'message':f'已在角色身旁召唤「演武·{cname}」，开始依次演示全部主动技能（不占角色槽、不改存档）'}
        else:
            result={'message':'已收起同屏演武伙伴'}
    elif action=='training_dummy':
        if coordinator is None or getattr(coordinator,'world_mobs',None) is None or not coordinator.scene_ready:
            raise ValueError('召唤木桩仅在游戏在线并进入大世界场景后可用')
        if command['operation']=='spawn':
            if not coordinator.world_mobs.active():
                raise ValueError('当前处于话本或未激活大世界场景，请回到大世界后再召唤木桩')
            if coordinator.world_mobs._sample() is None and (
                    coordinator.world_mobs.terrain is None
                    or coordinator.world_mobs.terrain.player_sample(
                        coordinator.world_mobs.scene,mall.actor,coordinator.world_mobs.map_id,fresh=False) is None):
                raise ValueError('当前未能读取角色实时坐标，请稍微移动一下再试')
            label='高防木桩·傀儡御高级（5000万血/高定力）' if command['mode']=='boss' else '练功木桩·傀儡御初级（3000万血/可破定）'
            result={'message':f'已在角色身前 3.5 米召唤「{label}」，绝不还手，可直接测连招与伤害'}
        else:
            result={'message':'已移除身前的练功木桩'}
    elif action=='dungeon_control':
        op=command['operation']
        if op=='set_difficulty':
            from dungeon_difficulty import LABELS
            diff=command['difficulty']
            proposed.travel['dungeon_difficulty']=diff
            result={'message':f'副本难度已切换为「{LABELS[diff]}」'}
        elif op=='reset_boss':
            if coordinator is None or getattr(coordinator,'dungeon',None) is None or not coordinator.dungeon.active():
                raise ValueError('仅在线且处于副本中时可重置首领')
            result={'message':'已重置当前副本首领并回到检查点（含5秒复活保护）'}
        elif op=='jump_stage':
            if coordinator is None or getattr(coordinator,'dungeon',None) is None or not coordinator.dungeon.active():
                raise ValueError('仅在线且处于副本中时可跳关')
            total=len(coordinator.dungeon.rows)
            if not 1<=command['stage']<=total:raise ValueError(f'当前副本阶段范围为 1–{total}')
            result={'message':f'已跳至第 {command["stage"]} 王'}
        elif op=='force_leave':
            inst=proposed.travel.get('instance')
            if inst is None:raise ValueError('当前不在副本中')
            for idx in (0,1):proposed.powers[idx]=(proposed.powers[idx][1],proposed.powers[idx][1])
            if coordinator is None:
                proposed.travel['location']=copy.deepcopy(inst['origin'])
                proposed.travel['instance']=None
                proposed.travel['pending']=None
                result={'message':'已离线强制离开副本并恢复满状态，下次上线直接回到进本前位置'}
            else:
                result={'message':'已强制离开副本并恢复满状态'}
    elif action=='resync_skills':
        if not profile:raise ValueError('缺少角色职业配置')
        result={'message':f'已同步本职业{len(profile["skills"])}项已配置技能，保留快捷栏'}
    elif action=='clear_item_cooldowns':
        proposed.ready_at={}
        result={'message':'已清除已支持的道具冷却'}
    elif action=='set_skill_cd':
        target=command['target'];sec=command['seconds']
        ov=dict(proposed.travel.get('skill_cd_overrides') or {})
        keys=('peacock','dabei','zhenpai') if target=='all' else (target,)
        for k in keys:
            if sec is None:ov.pop(k,None)
            else:ov[k]=sec
        if ov:proposed.travel['skill_cd_overrides']=ov
        else:proposed.travel.pop('skill_cd_overrides',None)
        names={'peacock':'孔雀翎','dabei':'大悲赋','zhenpai':'镇派技能','all':'孔雀翎 / 大悲赋 / 镇派技能'}
        desc='恢复正常冷却' if sec is None else ('设为无冷却（0秒）' if sec==0 else f'设为 {sec} 秒')
        result={'message':f'{names[target]}冷却已{desc}'}
    proposed.gm_history[request_id]={'command':copy.deepcopy(command),'result':result}
    if action in ('cloud_city_exchange','max_base_xinfa','max_xinfa_yanxi','max_shenbing','max_child_skills','max_fashion_collect','fix_xinfa_slot_growth','complete_child_growth'):
        if coordinator is None:
            from career_profiles import load_profiles
            from native_growth_profile import compose_profile
            from progression_state import scaled_powers
            base=load_profiles(role['level'],career_id=role['career'])[role['career']]
            try:
                profile=compose_profile(base,proposed,fashion_now=store.wall_clock())
                proposed.powers=scaled_powers(proposed.powers,profile)
            except Exception:
                if action not in ('complete_main_story','complete_child_growth'):raise
        else:
            from native_career_description_wire import ids_for_sync
            profile,proposed.powers=coordinator.prepare_identity_profile(proposed)
            ids_for_sync(profile)
    elif action=='complete_main_story' and coordinator is not None:
        try:
            from native_career_description_wire import ids_for_sync
            profile,proposed.powers=coordinator.prepare_identity_profile(proposed)
            ids_for_sync(profile)
        except Exception:
            profile=None
    store._validate(proposed)
    backup_store(store,request_id)
    store._commit(proposed)
    mall._restore()
    mall.items.bag.effect_handler.powers.update(extras)
    return result,sync_packets(mall,command,profile=profile,coordinator=coordinator)

def _max_base_xinfa(progress,actor_level):
    from xinfa_catalog import rows,integer,cycle_row
    from xinfa_nodes import topology,selected_topology
    from jingmai_catalog import node_tables
    from xinfa_skills import metadata,cost_rows
    bag=progress.get('bag',{})
    if not bag:raise ValueError('角色心法背包中还没有非衍心基础心法')
    levels=node_tables()[0]
    topo=topology()
    meta=metadata()
    costs=cost_rows()
    awake_rows=rows('XinFaAwakeTable')
    skill_rows=rows('XinFaSkillTable')
    max_level_by_group={}
    for g,lv in levels:
        if lv>max_level_by_group.get(g,0):max_level_by_group[g]=lv
    nodes_by_tid={}
    for (t,node),place in topo.items():
        if place.get('m_eTopologyType')=='AcupointTopology_Normal':
            nodes_by_tid.setdefault(t,[]).append((node,place))
    updated_books=0;maxed_nodes=0;maxed_skills=0
    for pos_key,row in sorted(bag.items(),key=lambda kv:int(kv[0])):
        pos=int(pos_key);xfid=row['id']
        max_cycle=row.get('cycle',0)
        for c in range(max_cycle,10):
            try:
                cycle_row(xfid,c)
                max_cycle=c
            except ValueError:
                break
        row['cycle']=max_cycle
        row['is_awake']=0
        aw_lv=row.get('awake_level',0)
        for aw in awake_rows:
            if integer(aw,'m_nXinFaID')==xfid and integer(aw,'m_nCycle')<=max_cycle:
                aw_lv=max(aw_lv,integer(aw,'m_nAwakeLevel'))
        row['awake_level']=aw_lv
        tid=selected_topology(row)
        saved=row.setdefault('node_levels',{})
        for node,place in nodes_by_tid.get(tid,()):
            group=integer(place,'m_nAcupointGroup')
            mx=max_level_by_group.get(group,0)
            if mx>0:
                saved[f'{tid}:{node}']=mx
                maxed_nodes+=1
        row['active']=[{'channel':pos,'position':int(k.split(':')[1]),'level':v}
            for k,v in sorted(saved.items()) if int(k.split(':')[0])==tid and v]
        best_by_group={}
        for sid in row.get('skills',[]):
            ent=meta.get(sid)
            if ent is not None:
                prev=best_by_group.get(ent.group_id)
                if prev is None or ent.level>prev[0]:best_by_group[ent.group_id]=(ent.level,sid)
        for sr in skill_rows:
            if integer(sr,'m_nXinFaID')!=xfid:continue
            sid=integer(sr,'m_nSkillID')
            if integer(sr,'m_nXinFaCycle')>max_cycle or integer(sr,'m_nAwakeLevel')>aw_lv:continue
            ent=meta.get(sid);cinfo=costs.get(sid)
            if ent is None or cinfo is None:continue
            if actor_level<cinfo['required_actor_level']:continue
            prev=best_by_group.get(ent.group_id)
            if prev is None or ent.level>prev[0]:best_by_group[ent.group_id]=(ent.level,sid)
        row['skills']=[sid for _,(_,sid) in sorted(best_by_group.items())][:5]
        maxed_skills+=len(row['skills'])
        updated_books+=1
    return updated_books,maxed_nodes,maxed_skills

def _max_equipped_xinfa_yanxi(xf):
    from xinfa_catalog import rows,integer,yanxi_rows
    page=str(xf.get('page',0))
    attached=xf.get('pages_new',{}).get(page,{}) or {}
    nb=xf.get('new_bag',{}) or {}
    positions=sorted({int(p) for p in attached.values()})
    targets=[]
    for pos in positions:
        row=nb.get(str(pos))
        if row is not None:targets.append(row)
    if not targets:raise ValueError('当前心法页没有已装用的誊心/无象衍心（新）心法，无法点研习枢机点')
    total_nodes=0
    max_cycles=set()
    for row in targets:
        sid=row['id']
        cycs=[integer(r,'m_nCycle') for r in rows('XinFa2YanxiTable') if integer(r,'m_nXinfa2ID')==sid]
        if not cycs:raise ValueError(f'新心法 {sid} 没有研习枢机配置')
        mc=max(cycs)
        opts=yanxi_rows(sid,mc)
        bm=[0]*(max(opts)+1)
        for idx in opts:bm[idx]=1
        row['cycle']=mc;row['bitmap']=bm
        total_nodes+=len(opts);max_cycles.add(mc)
    mc_txt='/'.join(str(x) for x in sorted(max_cycles))
    return {'message':f'已将装备中的 {len(targets)} 本新心法研习点满至第 {mc_txt} 重，并点满本重全部枢机点（共 {total_nodes} 个枢机点；未消耗材料，执行前已自动备份）'}


def _fix_xinfa_slot_growth(proposed,command):
    from xinfa_slot_growth import normalize_slot_growth,slot_growths,_base_percents,MAX_EFFICIENCY
    xf=proposed.cultivation['xinfa']
    jm=proposed.cultivation.get('jingmai')
    slot=command.get('slot')
    growth=command.get('growth')
    if slot is None or growth is None:
        xf,changed=normalize_slot_growth(xf,jm)
        bases=_base_percents(jm,xf)
        effs=[bases[i]+slot_growths(xf)[i] for i in range(5)]
        return {'message':f'已按各槽上限 {list(MAX_EFFICIENCY[1:])}% 归一化心法槽位参悟进度（变更={changed}），当前二至五号位效率：{effs[1:]}%'}
    slot=int(slot);growth=int(growth)
    if slot not in (1,2,3,4) or growth<0:
        raise ValueError('参悟校准槽位或数值无效（槽位1..4对应二至五号位）')
    bases=_base_percents(jm,xf)
    if bases[slot]+growth>MAX_EFFICIENCY[slot]:
        raise ValueError(f'目标效率超出第{slot+1}号槽上限（{MAX_EFFICIENCY[slot]}%）')
    growths=slot_growths(xf)
    old=growths[slot]
    growths[slot]=growth
    xf['slot_growth']=growths
    effs=[bases[i]+growths[i] for i in range(5)]
    return {'message':f'第{slot+1}号心法槽参悟 growth 已从 {old} 校准为 {growth}，当前二至五号位效率分别为 {effs[1]}%/{effs[2]}%/{effs[3]}%/{effs[4]}%'}

def _max_all_shenbing(store,proposed,role):
    """一键激活并点满全部神兵与注解，开启神鉴（铸魂 zhuhun）并拉满神鉴后 17–32 级。

    不扣材料/银两/神魄；对本次新跨越等级的里程碑奖励（16/32 级装备）走原生奖励发放。
    背包已满只跳过对应奖励，不回滚神兵等级本身；整个事务仍由 GM 统一提交与备份。
    """
    from native_shenbing_catalog import default_catalog
    from shenbing_state import validate_progress
    from native_shenbing_rewards import ShenbingRewards
    cat=default_catalog()
    max_lv={};max_clv={}
    for sid,lv in cat.levels:max_lv[sid]=max(max_lv.get(sid,0),lv)
    for zid,lv in cat.child_levels:max_clv[zid]=max(max_clv.get(zid,0),lv)
    target=copy.deepcopy(proposed.shenbing)
    rows=target['rows']
    unlocked_new=0;zhuhun_count=0;maxed_zhiliao=0;reward_ids=[]
    for sid,srow in sorted(cat.shenbing.items()):
        top=max_lv.get(sid,0)
        if top<=0:continue
        old=rows.get(sid)
        old_lv=old['level'] if old else 0
        if old is None:unlocked_new+=1
        zhuhun=1 if (sid,17) in cat.levels and top>16 else (old['zhuhun'] if old else 0)
        if zhuhun:zhuhun_count+=1
        zl={}
        for zid in srow['m_nZhiliaoIdArray']:
            clv=max_clv.get(zid,0)
            if clv<=0:continue
            old_clv=old['zhiliao'].get(zid,{}).get('level',0) if old else 0
            ts=old['zhiliao'][zid]['timestamp'] if old and zid in old['zhiliao'] and old_clv>=clv else 0
            zl[zid]={'level':clv,'timestamp':ts}
            maxed_zhiliao+=1
        for zid,zr in (old['zhiliao'] if old else {}).items():
            if zid not in zl:zl[zid]=copy.deepcopy(zr)
        for lv in range(old_lv+1,top+1):
            rid=int(cat.levels[sid,lv].get('m_nRewardId') or 0)
            if rid:reward_ids.append(rid)
        rows[sid]={'level':top,'zhiliao':zl,'zhuhun':zhuhun}
    validate_progress(target)
    cat._validate_known_progress(target)
    proposed.shenbing=target
    rewards=ShenbingRewards()
    delivered=0;skipped=0
    for rid in reward_ids:
        try:
            rewards.deliver(store,proposed,rid);delivered+=1
        except PurchaseError as error:
            if str(error)!='Bag is full':raise
            skipped+=1
    msg=(f'已一键点满全部 {len(rows)} 件神兵（含开启神鉴/铸魂 {zhuhun_count} 件并拉满神鉴后 32 级），'
         f'满级注解 {maxed_zhiliao} 项；新激活 {unlocked_new} 件，补发里程碑装备奖励 {delivered} 件')
    if skipped:msg+=f'（另有 {skipped} 件奖励因背包已满未发放）'
    msg+='；未扣材料与银两，执行前已自动备份，属性/技能/功力已同步。'
    return {'message':msg}

def _max_all_child_skills(proposed):
    """学会全部 15 组被动与 14 组合击技能并拉满等级（含突破），解锁师妹技能栏位。

    收集值严格按原表「学习初始 collection + 每次升阶 row[6]」累加口径重算，
    与逐级学习/突破/升阶到满级后的结果完全一致；不扣材料与碎银。
    """
    import child_state
    from child_skill_progression import rules
    children=proposed.children
    if not children.get('children'):
        raise ValueError('请先领养师妹后再点满师妹技能')
    ranks,_=rules()
    groups={}
    for rid,row in ranks.items():groups.setdefault(row[1],[]).append(rid)
    for g in groups:groups[g].sort()
    skills=children['skills']
    existing_by_group={}
    for entry in skills['entries']:
        if entry[0] in ranks:existing_by_group.setdefault(ranks[entry[0]][1],entry)
    repl={};computed_collect=0;newly=0;maxed_existing=0
    new_entries=[]
    for g in sorted(groups):
        rids=groups[g];top=rids[-1]
        computed_collect+=sum(int(ranks[r][6]) for r in rids)
        for r in rids:repl[r]=top
        old=existing_by_group.get(g)
        if old is None:
            new_entries.append([top,0,0]);newly+=1
        else:
            if old[0]!=top:maxed_existing+=1
            old[:]=[top,0,0];new_entries.append(old)
    skills['entries']=new_entries
    before_collect=int(skills.get('collect_value',0))
    skills['collect_value']=max(before_collect,computed_collect)
    for page in skills['pages']:
        for child in page['children']:
            child['combine'][:]=[repl.get(v,v) for v in child['combine']]
            child['passive'][:]=[repl.get(v,v) for v in child['passive']]
    for child in children['children']:
        child['combine_slots']=[1,1]
        child['passive_slots']=[1,1,1,1,1]
    child_state.validate(children)
    passive_groups=sum(1 for g in groups if g>=20000)
    combined_groups=len(groups)-passive_groups
    return {'message':(f'已一键点满全部小师妹技能：{len(groups)} 个技能组（{passive_groups} 组被动 + {combined_groups} 组全门派合击）'
                       f'全部学会并满级（新学 {newly} 组、升满已有 {maxed_existing} 组），收集值 {before_collect} → {skills["collect_value"]}，'
                       f'已领养师妹的合击/被动技能栏位已全部解锁；未扣材料与碎银，执行前已自动备份，属性与功力已同步。')}

def _max_all_fashion(proposed,now):
    """一键永久收藏衣柜目录内全部时装（含坐骑外观与师妹时装），不改动当前穿戴搭配与背包。

    expiry=0 为原生永久拥有标记；同时通过 child_fashion.project 刷新师妹衣柜位图。
    集齐 MOUNTS 6416–6420 后由原版规则自动解锁衣柜称号 TITLE=997（一致性由 store._validate 保证）。
    """
    from native_fashion import load_fashion_catalog
    import child_fashion,wardrobe_title
    cat=load_fashion_catalog()
    owned=dict(proposed.fashion_owned)
    before=len(owned);added=0
    for fid_s in cat['fashions']:
        fid=int(fid_s)
        if not 0<fid<10000:continue
        if fid not in owned:added+=1
        owned[fid]=0
    proposed.fashion_owned=owned
    proposed.children=child_fashion.project(proposed,now)
    title_gain=wardrobe_title.owns_title(owned)
    return {'message':(f'已一键永久收藏全部衣柜时装：新增 {added} 件，衣柜共收藏 {len(owned)} 件（目录 {len(cat["fashions"])} 件全部收录为永久），'
                       f'当前穿戴与搭配方案保持不变'+(f'，并已达成衣柜坐骑称号（{wardrobe_title.TITLE}）解锁条件' if title_gain else '')+
                       f'；衣柜收藏成就进度已同步刷新，执行前已自动备份。')}

def sync_packets(mall,command,*,profile=None,coordinator=None):
    action=command['action']
    if action=='cloud_city_exchange':
        updates=[cloud_city.exchange_update(mall.store.state)]
        if profile is not None:mall.items.profile=profile
        if coordinator is not None:updates.extend(coordinator.sync_shenbing_profile(profile))
        return updates
    if action=='max_base_xinfa':
        from xinfa_protocol import info as xinfa_info
        updates=[xinfa_info(mall.store.state.cultivation['xinfa'])]
        if profile is not None:mall.items.profile=profile
        if coordinator is not None:updates.extend(coordinator.sync_shenbing_profile(profile))
        return updates
    if action=='complete_main_story':
        updates=[]
        if coordinator is not None:
            cal=getattr(coordinator,'calendar',None)
            fq=getattr(cal,'force_quick',None) if cal is not None else None
            if fq is not None:
                updates.append(fq.snapshot(mall.store.state))
            try:
                from native_quick_events import projection as quick_events_projection
                updates.extend(quick_events_projection(mall.store.state))
            except Exception:
                pass
            if profile is not None:
                mall.items.profile=profile
                updates.extend(coordinator.sync_shenbing_profile(profile))
                from skill_protocol import SkillEntry,build_learn_all
                from native_career_max_ranks import upgrade_entries
                entries=([SkillEntry(**row) for row in profile['skill_entries']] if 'skill_entries' in profile
                         else [SkillEntry(s,1,s) for s in profile['skills']])
                updates.append(build_learn_all(mall.actor,upgrade_entries(entries)))
        return updates
    if action=='complete_child_growth':
        import child_protocol,child_fashion
        state=mall.store.state
        updates=[child_protocol.build_full(child_fashion.project(state,mall.store.wall_clock()))]
        if profile is not None:mall.items.profile=profile
        if coordinator is not None:updates.extend(coordinator.sync_shenbing_profile(profile))
        return updates
    if action=='max_xinfa_yanxi':
        from xinfa_protocol import info as xinfa_info
        from xinfa_slot_growth import info_response
        state=mall.store.state;xf=state.cultivation['xinfa']
        updates=[xinfa_info(xf),info_response(xf,state.cultivation.get('jingmai'))]
        if profile is not None:mall.items.profile=profile
        if coordinator is not None:updates.extend(coordinator.sync_shenbing_profile(profile))
        return updates
    if action=='fix_xinfa_slot_growth':
        from xinfa_protocol import info as xinfa_info
        from xinfa_slot_growth import info_response
        state=mall.store.state
        xf=state.cultivation['xinfa']
        jm=state.cultivation.get('jingmai')
        updates=[xinfa_info(xf),info_response(xf,jm)]
        if profile is not None:mall.items.profile=profile
        if coordinator is not None:updates.extend(coordinator.sync_shenbing_profile(profile))
        return updates
    if action=='max_shenbing':
        from native_shenbing_catalog import default_catalog
        from shenbing_protocol import build_shenbing_data
        progress=mall.store.state.shenbing
        updates=[build_shenbing_data(mall.actor,default_catalog().snapshot_rows(progress),
                                     qls_enabled=progress['qls_enabled'],
                                     last_toggle_time=progress['last_toggle'])]
        if profile is not None:mall.items.profile=profile
        if coordinator is not None:updates.extend(coordinator.sync_shenbing_profile(profile))
        return updates
    if action=='max_child_skills':
        import child_protocol,child_fashion
        state=mall.store.state
        updates=[child_protocol.build_full(child_fashion.project(state,mall.store.wall_clock())),
                 child_protocol.build_skill_collection(state.children['skills']['collect_value'])]
        if profile is not None:mall.items.profile=profile
        if coordinator is not None:updates.extend(coordinator.sync_shenbing_profile(profile))
        return updates
    if action=='max_fashion_collect':
        from fashion_protocol import build_wardrobe_info
        from fashion_expiry import effective_set_wire
        import wardrobe_achievements,wardrobe_title
        state=mall.store.state;now=mall.store.wall_clock()
        owned=state.fashion_owned
        updates=[build_wardrobe_info(owned.items(),
            sets={i:effective_set_wire(bytes.fromhex(v),owned,now) for i,v in state.fashion_sets.items()},
            selected=state.fashion_active,
            locked=tuple(0 if i==1 or i in state.fashion_sets else 1 for i in range(1,31)),
            dyes=state.fashion_dyes,tie_dyes=state.fashion_tie_dyes)]
        # 衣柜坐骑称号/称号列表同步与衣柜收藏成就进度刷新。
        updates.extend(wardrobe_title.initial(state,now=now))
        updates.extend(wardrobe_title.actor_sync(state,mall.actor,now=now))
        if wardrobe_title.owns_title(owned):updates.append(wardrobe_title.acquired())
        role=next((r for r in load_roles(HERE/'offline_roles.json') if r['actor_id']==mall.actor),None)
        if role is not None:
            updates.extend(wardrobe_achievements.refresh_packets(state,role['career'],now=now))
        if profile is not None:mall.items.profile=profile
        if coordinator is not None:updates.extend(coordinator.sync_shenbing_profile(profile))
        return updates
    if action=='max_identity_exp':
        core=mall.store.state.identity.get('core')
        if not core:return []
        from identity_protocol import initial as identity_initial
        return [identity_initial(**core)]
    if action=='dungeon_control':
        op=command['operation']
        if op=='set_difficulty':
            if coordinator is not None and getattr(coordinator,'dungeon',None) is not None:
                return coordinator.dungeon.gm_rescale_active_boss()
            return []
        if op=='reset_boss':
            return coordinator.dungeon.gm_reset_boss() if coordinator and getattr(coordinator,'dungeon',None) else []
        if op=='jump_stage':
            return coordinator.dungeon.gm_jump_stage(command['stage']) if coordinator and getattr(coordinator,'dungeon',None) else []
        if op=='force_leave':
            if coordinator is not None and getattr(coordinator,'instances',None) is not None and coordinator.instances.context is not None:
                return coordinator.instances._leave(b'gm-force-leave:'+str(time.time_ns()).encode('ascii'),voluntary=True)
            return []
    if action=='b2_showcase':
        if coordinator is None or getattr(coordinator,'b2_showcase',None) is None:return []
        if command['operation']=='start':
            return coordinator.b2_showcase.start(command['career'])
        return coordinator.b2_showcase.stop()
    if action=='training_dummy':
        if coordinator is None or getattr(coordinator,'world_mobs',None) is None:return []
        if command['operation']=='spawn':
            return coordinator.world_mobs.spawn_training_dummy(command['mode'])
        return coordinator.world_mobs.remove_training_dummy()
    if action=='set_skill_cd':
        if coordinator is None:return []
        target=command['target']
        updates=[]
        if target in ('peacock','all') and getattr(coordinator,'shenbing_ground',None) is not None:
            updates.extend(coordinator.shenbing_ground.apply_cd_override(mall.actor))
        if target in ('dabei','all') and getattr(coordinator,'shenbing_dabei',None) is not None:
            updates.extend(coordinator.shenbing_dabei.apply_cd_override(mall.actor))
        if target in ('zhenpai','all'):
            from native_zhenpai_recast import apply_cd_override as apply_zhenpai_cd
            updates.extend(apply_zhenpai_cd(coordinator))
        return updates
    if action in ('complete_partner_story','set_mentor'):return []
    if action in ('grant','grant_batch','sort_bag','clear_bag','open_zongxiang'):return mall.snapshot_packets()
    if action=='wallet':
        if command['currency']=='xiuwei':
            from jingmai_protocol import build_xiuwei_sync
            return [build_xiuwei_sync(mall.store.state.wallets.get('xiuwei',0))]
        return [mall.money(),mall.account()]
    if action in ('restore','restore_resources'):return [mall.items.bag.effect_handler.sync()]
    if action=='resync_skills':
        from skill_protocol import SkillEntry,build_learn_all
        from native_career_max_ranks import upgrade_entries
        entries=([SkillEntry(**row) for row in profile['skill_entries']] if 'skill_entries' in profile
                 else [SkillEntry(s,1,s) for s in profile['skills']])
        return [build_learn_all(mall.actor,upgrade_entries(entries))]
    from native_item_cooldowns import ITEM_CD,build_item_cooldown
    return [packet for tid in ITEM_CD for packet in build_item_cooldown(tid,0)]

def snapshot(mall,role,profile,online=False):
    from gm_features import item_catalog,supplement
    catalog=item_catalog(mall.catalog);state=mall.store.state
    extra=supplement(mall,role,profile)
    def preset(rows):return [dict(r,name=catalog.get(str(r['template_id']),{}).get('name',str(r['template_id']))) for r in rows]
    def item_row(item):
        row=asdict(item);row['guid']=str(row['guid'])
        row['count']=getattr(item,'count',1)
        row['name']=catalog.get(str(item.template_id),{}).get('name',str(item.template_id))
        row['kind']=mall.catalog.policies[item.template_id].kind
        return row
    master=state.identity['activities'].get(MENTOR_KEY,{}).get('master')
    result=dict(actor_id=str(role['actor_id']),name=role['name'],career=profile['name'],
        master_id=str(master) if master else '',
        cloud_city=cloud_city.balance(state),
        level=role['level'],online=online,updated_at=time.time(),
        bag_slots=state.bag_slots,special_bag_slots=SPECIAL_SLOTS,installed_bag_slots=INSTALLED_SLOTS,
        installed_bags=[item_row(i) for i in sorted(state.installed_bags,key=lambda i:i.position)],
        items=[item_row(i) for i in sorted(state.items,key=lambda i:i.position)],
        equipment=[item_row(i) for i in state.equipped],
        wallets={k:str(v) for k,v in state.wallets.items()},
        powers={str(k):list(v) for k,v in mall.items.bag.effect_handler.powers.items() if k in POWER_LABELS},
        power_labels={str(k):v for k,v in POWER_LABELS.items()},gm_version=GM_VERSION,
        presets={'medicine':preset([{'template_id':tid,'count':5,'bound':0} for tid in (2220250,2002018)]),
                 'starter_gear':preset([{'template_id':r['template_id'],'count':1,'bound':1} for r in profile.get('equipment',[])])},
        skills=[{'id':s,'name':profile.get('skill_names',{}).get(str(s),str(s))} for s in profile['skills']],
        cooldowns={str(k):max(0,round(v-store_clock(mall))) for k,v in state.ready_at.items() if v>store_clock(mall)})
    result['presets'].update(extra.pop('presets'));result.update(extra)
    context=state.travel.get('instance')
    fire=context.get('yulingong',{}).get('fire') if context else None
    if fire:
        from yulingong_fire import TIME_LIMITS
        remaining=(max(0, TIME_LIMITS[fire['plane_id']]-int(mall.store.wall_clock()-fire['started_at']))
                   if fire['started_at'] is not None else None)
        result['yulingong_fire']=dict(fire,instance_id=str(context['id']),instance_phase=context['phase'],remaining=remaining)
    else:result['yulingong_fire']=None
    from yulingong_smelter import panel_snapshot
    result['yulingong_smelter']=panel_snapshot(state)
    from yulingong_season import panel_snapshot as season_panel_snapshot
    result['yulingong_season']=season_panel_snapshot(state)
    from yulingong_final import panel_snapshot as final_panel_snapshot
    from yulingong_growth import panel_snapshot as growth_panel_snapshot
    result['yulingong_final']=final_panel_snapshot(state)
    result['yulingong_growth']=growth_panel_snapshot(state)
    from yulingong_history import panel_snapshot as history_panel_snapshot
    result['yulingong_history']=history_panel_snapshot(state)
    from yulingong_gear import panel_snapshot as gear_panel_snapshot
    from yulingong_plans import panel_snapshot as plans_panel_snapshot,referenced_guids
    result['yulingong_gear']=gear_panel_snapshot(state,protected_guids=referenced_guids(state.travel))
    result['yulingong_plans']=plans_panel_snapshot(state,profile)
    from dungeon_difficulty import LABELS as DUNGEON_DIFF_LABELS
    _inst=state.travel.get('instance')
    _diff=state.travel.get('dungeon_difficulty','original')
    result['dungeon']={
        'in_dungeon':bool(_inst),
        'map_id':_inst['map_id'] if _inst else 0,
        'phase':_inst['phase'] if _inst else '',
        'dead_count':len(_inst.get('dead',[])) if _inst else 0,
        'difficulty':_diff,
        'difficulty_label':DUNGEON_DIFF_LABELS.get(_diff,_diff),
    }
    _ov=state.travel.get('skill_cd_overrides') or {}
    result['skill_cd_overrides']={
        'peacock':_ov.get('peacock'),
        'dabei':_ov.get('dabei'),
        'zhenpai':_ov.get('zhenpai'),
    }
    _te=(state.identity.get('core') or {}).get('talent_exp') or {}
    result['identity_exp']={'exp':_te.get('exp',0),'max_exp':_te.get('max_exp',0),'cost_exp':_te.get('cost_exp',0)}
    from story_complete_all import story_summary
    result['main_story']=story_summary(state,role)
    result['yulingong_hunyuan']=None
    return result

def store_clock(mall):return mall.store.mono_clock()

class CommandBus:
    def __init__(self,path=None):
        self.path=Path(path or HERE/'gm_commands.sqlite3')
        with self.connect() as db:
            try:
                db.execute('PRAGMA journal_mode=WAL')
                db.execute('PRAGMA synchronous=NORMAL')
            except sqlite3.Error:
                pass
            db.executescript('''
            CREATE TABLE IF NOT EXISTS commands (
              id TEXT PRIMARY KEY, actor TEXT NOT NULL, command TEXT NOT NULL,
              created REAL NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
              result TEXT, finished REAL);
            CREATE TABLE IF NOT EXISTS snapshots (
              actor TEXT PRIMARY KEY, updated REAL NOT NULL, data TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS gm_pending ON commands(state,actor);
            ''')
    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.path,timeout=3);db.row_factory=sqlite3.Row
        try:
            with db:yield db
        finally:db.close()
    def submit(self,actor,command,request_id=None):
        request_id=request_id or uuid.uuid4().hex
        if not re.fullmatch('[0-9a-f]{32}',request_id):raise ValueError('无效请求编号')
        actor=str(integer(actor,1,2**64-1,'角色编号'))
        encoded=json.dumps(command,sort_keys=True,ensure_ascii=False)
        with self.connect() as db:
            old=db.execute('SELECT actor,command FROM commands WHERE id=?',(request_id,)).fetchone()
            if old:
                if (old['actor'],old['command'])!=(actor,encoded):raise ValueError('重复请求内容不一致')
            else:
                if command.get('action')=='set_level' and db.execute("SELECT 1 FROM commands WHERE actor=? AND state='pending' AND json_extract(command,'$.action')='set_level'",(actor,)).fetchone():
                    raise ValueError('该角色已有等待执行的等级变更，请先等待完成或取消')
                if db.execute("SELECT count(*) FROM commands WHERE state='pending'").fetchone()[0]>=256:raise ValueError('等待中的命令过多')
                db.execute('INSERT INTO commands(id,actor,command,created) VALUES(?,?,?,?)',(request_id,actor,encoded,time.time()))
        return request_id
    def pending(self,actor=None):
        with self.connect() as db:
            sql="SELECT * FROM commands WHERE state='pending'";args=[]
            if actor is not None:sql+=' AND actor=?';args.append(str(actor))
            return [dict(r) for r in db.execute(sql+' ORDER BY created LIMIT 16',args)]
    def finish(self,request_id,state,result):
        with self.connect() as db:
            db.execute("UPDATE commands SET state=?,result=?,finished=? WHERE id=? AND state='pending'",
                (state,json.dumps(result,ensure_ascii=False),time.time(),request_id))
    def note(self,request_id,result):
        with self.connect() as db:db.execute("UPDATE commands SET result=? WHERE id=? AND state='pending'",(json.dumps(result,ensure_ascii=False),request_id))
    def publish(self,data):
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO snapshots VALUES(?,?,?)',(data['actor_id'],time.time(),json.dumps(data,ensure_ascii=False)))
    def touch_snapshot(self,actor):
        with self.connect() as db:
            cur=db.execute('UPDATE snapshots SET updated=? WHERE actor=?',(time.time(),str(actor)))
            return cur.rowcount>0
    def read_snapshot(self,actor):
        with self.connect() as db:row=db.execute('SELECT data FROM snapshots WHERE actor=?',(str(actor),)).fetchone()
        return json.loads(row['data']) if row else None
    def active_actor(self):
        with self.connect() as db:rows=db.execute('SELECT actor,updated,data FROM snapshots ORDER BY updated DESC LIMIT 10').fetchall()
        for row in rows:
            if time.time()-row['updated']<6 and json.loads(row['data']).get('online'):return row['actor']
        return None
    def history(self):
        with self.connect() as db:rows=db.execute('SELECT * FROM commands ORDER BY created DESC LIMIT 100').fetchall()
        return [dict(r,command=json.loads(r['command']),result=json.loads(r['result']) if r['result'] else None) for r in rows]
    def get(self,request_id):
        with self.connect() as db:row=db.execute('SELECT * FROM commands WHERE id=?',(request_id,)).fetchone()
        return dict(row,command=json.loads(row['command'])) if row else None
    def process(self,mall,role,profile,online,*,level_handler=None,yulingong_handler=None,snapshot_handler=None,longzhu_handler=None,coordinator=None):
        packets=[]
        for row in self.pending(role['actor_id']):
            command=json.loads(row['command'])
            if command['action']=='set_level' and online and level_handler is None:continue
            try:
                if command['action'] in ('yulingong_fire','yulingong_smelter','yulingong_season','yulingong_final','yulingong_growth','yulingong_gear','yulingong_plans','yulingong_hunyuan','yulingong_team'):
                    if not online or yulingong_handler is None:
                        raise ValueError('羽林宫本地操作需要角色在线并已加载场景')
                    result,updates=yulingong_handler(command,row['id'])
                elif command['action']in ('longzhu_select','longzhu_feed'):
                    if not online or longzhu_handler is None:raise ValueError('珑铸本地操作需要当前角色在线')
                    result,updates=longzhu_handler(command,row['id'])
                elif command['action']=='set_level':
                    from gm_levels import execute_level
                    result,updates=(level_handler(mall,role,command,row['id']) if online else execute_level(mall,role,command,row['id']))
                elif command['action']=='cloud_city_exchange':
                    if online and coordinator is None:
                        raise ValueError('请使用新版在线 GM 或退出游戏后兑换。')
                    result,updates=execute(mall,command,row['id'],profile=profile,role=role,coordinator=coordinator)
                    profile=mall.items.profile
                else:result,updates=execute(mall,command,row['id'],profile=profile,role=role,coordinator=coordinator)
                # Save is already committed, even if status update is interrupted.
                self.finish(row['id'],'applied',dict(result,delivery='online' if online else 'offline'))
                packets.extend(updates)
                if command['action']=='set_level':return packets  # next pass reloads the changed role/profile
            except (OSError,ValueError) as error:
                from gm_online_level import LevelDeliveryError
                if isinstance(error,LevelDeliveryError):
                    self.note(row['id'],{'message':'等级已保存，在线同步尚未完成，将自动重试：'+str(error)});return packets
                receipt=mall.store.state.gm_history.get(row['id'],{})
                if command['action']=='open_zongxiang' and receipt.get('command')==command:
                    self.note(row['id'],{'message':'礼盒已开启，正在重新同步背包。'});return packets
                if command['action']=='cloud_city_exchange' and receipt.get('command')==command:
                    self.note(row['id'],{'message':'兑换已保存，正在重新同步行囊和属性。'});return packets
                if command['action']=='set_level' and receipt.get('result',{}).get('_pending_role_write'):
                    message='等级写入未完成' if isinstance(error,OSError) else '等级事务尚未完成'
                    self.note(row['id'],{'message':message+'，将自动重试：'+str(error)});return packets
                self.finish(row['id'],'error',{'message':str(error)})
        self.publish(snapshot_handler() if snapshot_handler is not None else snapshot(mall,role,profile,online))
        return packets

class LiveGM:
    def __init__(self,mall,role,profile,emit,*,coordinator=None):
        self.coordinator=coordinator
        self.bus=CommandBus(mall.store.path.parent/'gm_commands.sqlite3');self.mall=mall;self.role=role;self.profile=profile;self.emit=emit
        self.next_poll=0;self.last_publish=0
        self._pub_lock=threading.Lock()
        self._pub_pending=None
        self._pub_worker=None
        self._snap_cache=None
        from gm_online_level import OnlineLevel
        self.level_handler=OnlineLevel(coordinator,emit) if coordinator is not None else None
    def _static_snap_key(self):
        st=self.mall.store.state
        return (
            id(st.items),id(st.equipped),id(st.installed_bags),id(st.cultivation),
            id(st.travel),id(st.identity),id(st.social),id(st.story_opening),
            id(st.wallets),id(st.shenbing),id(st.fashion_owned),id(st.ready_at),
            self.role.get('level'),id(self.profile),
            id(getattr(self.coordinator,'dungeon',None)),
            id(getattr(self.coordinator,'team',None)),
        )
    def _enqueue_publish(self,data):
        with self._pub_lock:
            self._pub_pending=data
            if self._pub_worker is not None and self._pub_worker.is_alive():
                return
            def _run():
                while True:
                    with self._pub_lock:
                        payload=self._pub_pending
                        self._pub_pending=None
                    if payload is None:
                        return
                    try:
                        if payload=='__touch__':
                            self.bus.touch_snapshot(self.role['actor_id'])
                        else:
                            self.bus.publish(payload)
                    except Exception:
                        pass
            t=threading.Thread(target=_run,daemon=True,name='gm-snapshot-pub')
            self._pub_worker=t
            t.start()
    def snapshot(self, *, allow_cache=False):
        if allow_cache:
            key=self._static_snap_key()
            cached=self._snap_cache
            if cached is not None and cached[0]==key:
                res=dict(cached[1])
                res['updated_at']=time.time()
                res['powers']={str(k):list(v) for k,v in self.mall.items.bag.effect_handler.powers.items() if k in POWER_LABELS}
                return res
        result=snapshot(self.mall,self.role,self.profile,True)
        if self.coordinator is not None:
            if getattr(self.coordinator,'dungeon',None) is not None:
                from dungeon_difficulty import LABELS as DUNGEON_DIFF_LABELS
                live_d=self.coordinator.dungeon.gm_snapshot()
                live_d['difficulty_label']=DUNGEON_DIFF_LABELS.get(live_d.get('difficulty','original'),live_d.get('difficulty','original'))
                result['dungeon'].update(live_d)
            result['yulingong_hunyuan']=self.coordinator.hunyuan.query()
            from native_raid_team import RaidTeam
            team=self.coordinator.team
            if type(team) is RaidTeam:
                registry=team.registry
                confirmations=registry.yulingong_host.poll(self.coordinator)
                room=registry.room_snapshot(team.team_id)
                runs=[]
                for token in registry.yulingong_runs.binding(self.coordinator):
                    view=registry.yulingong_runs.poll(self.coordinator,token)
                    context=view['context']
                    if context and 'yulingong' in context:
                        from native_dungeon_runtime import actor_id
                        from native_yulingong import battle_rows
                        view['targets']=[dict(boss_id=row['boss_id'],wave=row['wave'],
                            template_id=row['template_id'],hp=context['hp'].get(
                                str(actor_id(context['id'],row['boss_id'])),[row['max_hp'],row['max_hp']])[0],
                            max_hp=row['max_hp']) for row in battle_rows(context)
                            if row['wave']==context['yulingong']['wave']]
                    runs.append(view)
                result['yulingong_team']=dict(local_rules=True,team_id=team.team_id,
                    leader=room['leader'] if room else 0,members=room['members'] if room else (),
                    confirmations=confirmations,runs=runs)
            else:result['yulingong_team']=None
        return result
    def longzhu_action(self,command,request_id):
        validate_command(command,{})
        if not re.fullmatch('[0-9a-f]{32}',request_id):raise ValueError('无效请求编号')
        if command['action']=='longzhu_select':
            native=dict(action='select',slot=command['slot'],mode=command['mode'])
        else:native=dict(action='upgrade',slot=command['slot'],count=command['count'],material_container=2,material_position=command['material_position'],material_guid=command['item_guid'])
        cultivation=self.coordinator.cultivation
        from native_purchase_store import transaction_lock
        with transaction_lock(self.mall.store):
            self.mall.store.assert_current_save()
            updates=cultivation.execute('longzhu',native,b'local-longzhu:'+request_id.encode('ascii'),cultivation.adapters['longzhu'].quote)
        return dict(message='珑铸本地操作已保存，旧珑铸与新心元独立保留进度。',local_rules=True),updates
    def yulingong_action(self,command,request_id):
        if command['action']=='yulingong_team':
            validate_command(command,{})
            c=self.coordinator
            registry=c.team.registry
            operation=command['operation']
            if operation=='start':
                import yulingong_protocol as wire
                raw=wire.challenge_request(c.role['actor_id'],command['level'],command['camp_pos'],
                    command['node_pos'],command['double_drop'],command['training'])
                result=registry.yulingong_host.command(c,dict(operation='start',request_id=request_id,raw=raw))
            elif operation in ('answer','status'):
                result=registry.yulingong_host.command(c,{key:value for key,value in command.items() if key!='action'})
            elif operation=='act':
                result=registry.yulingong_runs.command(c,dict(operation='act',token=command['token'],
                    action=command['team_action'],request_id=request_id))
            else:
                result=registry.yulingong_runs.command(c,{key:value for key,value in command.items() if key!='action'})
            updates=[]
            if operation=='exit':updates.extend(c.sync_yulingong_team_scene(force=True))
            return dict(message='羽林宫多人本地操作已处理。共享战斗命令属于本地宿主规则。',
                        team_result=result,local_rules=True),updates
        if command['action']=='yulingong_hunyuan':
            validate_command(command,{})
            host=self.coordinator.hunyuan
            operation=command['operation']
            if operation=='query':return {'message':'已查询本地魂渊十波规则与当前状态。','panel':host.query(),'local_rules':True},[]
            if operation=='challenge':return host.challenge(command['layer'],command['drop_index'],request_id=request_id)
            if operation=='claim':return host.claim(command['layer'],request_id=request_id)
            return host.quit(request_id=request_id)
        if command['action']=='yulingong_gear':
            return self.coordinator.yulingong.gm_gear(command,request_id)
        if command['action']=='yulingong_plans':
            return self.coordinator.yulingong.gm_plans(command,request_id)
        if command['action']=='yulingong_final':
            return self.coordinator.yulingong.gm_final(command,request_id)
        if command['action']=='yulingong_growth':
            return self.coordinator.yulingong.gm_growth(command,request_id)
        if command['action']=='yulingong_season':
            return self.coordinator.yulingong.gm_season(command,request_id)
        if command['action']=='yulingong_smelter':
            return self.coordinator.yulingong.gm_smelter(command,request_id)
        runtime=self.coordinator.yulingong_dungeon
        packets=runtime.fire_action(command['operation'],request_id=request_id,
                                    expected_instance=int(command['instance_id']))
        return {'message':'本地离火操作已保存，请查看游戏内提示与炉温品质。'},packets
    def poll(self):
        now=time.monotonic()
        if now<self.next_poll:return []
        self.next_poll=now+.3
        try:
            pending_rows=self.bus.pending(self.role['actor_id'])
            level_ready=self.level_handler and self.level_handler.ready()
            if pending_rows and any(json.loads(row['command'])['action']!='set_level' or level_ready for row in pending_rows):
                promotion_pending=any(json.loads(row['command'])['action']=='complete_partner_story'
                                      for row in pending_rows)
                packets=self.bus.process(self.mall,self.role,self.profile,True,
                    coordinator=self.coordinator,
                    level_handler=self.level_handler if level_ready else None,
                    yulingong_handler=self.yulingong_action if self.coordinator is not None else None,
                    snapshot_handler=self.snapshot,
                    longzhu_handler=self.longzhu_action if self.coordinator is not None else None)
                if promotion_pending and self.coordinator is not None and self.coordinator.calendar:
                    packets.append(self.coordinator.calendar.force_quick.snapshot(self.mall.store.state))
                self.emit('gm_commands_processed',actor=self.role['actor_id'],packets=len(packets))
                self._last_pub_sig=None
                self._snap_cache=None
                self.last_publish=now
                return packets
            if now-self.last_publish>=2:
                st=self.mall.store.state
                powers=self.mall.items.bag.effect_handler.powers
                pub_sig=(id(st),self.role.get('level'),tuple(sorted((k,v) for k,v in powers.items() if k in POWER_LABELS)))
                if getattr(self,'_last_pub_sig',None)==pub_sig:
                    self._enqueue_publish('__touch__')
                    self.last_publish=now
                else:
                    snap=self.snapshot(allow_cache=True)
                    self._snap_cache=(self._static_snap_key(),snap)
                    self._enqueue_publish(snap)
                    self._last_pub_sig=pub_sig
                    self.last_publish=now
        except Exception as error:
            # GM transport trouble must not disconnect the game.
            self.next_poll=now+5;self.emit('gm_bridge_error',error=str(error))
        return []
