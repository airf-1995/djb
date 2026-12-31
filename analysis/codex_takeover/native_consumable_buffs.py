"""糖果与节庆道具的绝对时效、原属性和提交后发布。"""
from copy import deepcopy
from decimal import Decimal
from native_purchase_store import PurchaseError
from native_buff_protocol import build_buff_add,build_buff_remove
from gift_consumable_rules import resources

SECTION='offline_consumable_buffs'
MARKERS={100021:20,240004:5,240006:11,240013:5}
CANDIES=frozenset(range(240163,240168))
PRIMES=('LiDao','GenGu','YuanQi','ShenFa','DongCha','RenJin')


def validate_state(value):
    if (type(value)is not dict or not {'last_ms','sweetness','candy','markers'}<=set(value)
            or not set(value)<={'last_ms','sweetness','candy','markers','food'}
            or type(value['last_ms'])is not int or not 0<=value['last_ms']<2**63-3600000
            or type(value['sweetness'])is not list or len(value['sweetness'])>30
            or any(type(t)is not int or not 0<t<=value['last_ms']+3600000 for t in value['sweetness'])
            or value['sweetness']!=sorted(value['sweetness'])
            or type(value['markers'])is not dict or not value['markers'].keys()<={str(b) for b in MARKERS}):
        raise ValueError('离线消耗品时效账本无效')
    for buff,until in value['markers'].items():
        if type(until)is not int or not 0<until<=value['last_ms']+MARKERS[int(buff)]*1000:
            raise ValueError('离线节庆Buff截止无效')
    candy=value['candy']
    if (type(candy)is not dict or candy and (set(candy)!={'buff','until'}
            or type(candy['buff'])is not int or candy['buff']not in CANDIES
            or type(candy['until'])is not int or not 0<candy['until']<=value['last_ms']+1800000)):
        raise ValueError('离线糖果属性截止无效')
    if 'food' in value:
        food=value['food']
        if type(food)is not dict or len(food)>16:raise ValueError('离线食物Buff账本无效')
        for bid,rec in food.items():
            if (type(bid)is not str or not bid.isdigit() or type(rec)is not dict
                    or set(rec)!={'until','group'} or type(rec['until'])is not int
                    or not 0<rec['until']<=value['last_ms']+3600000
                    or type(rec['group'])is not int or rec['group']<=0):
                raise ValueError('离线食物Buff账本无效')
    return value


def saved(state):
    value=state.identity['activities'].get(SECTION)
    if value is None:value=dict(last_ms=0,sweetness=[],candy={},markers={})
    value.setdefault('food',{})
    return validate_state(value)


def active_candy(state,now):
    candy=saved(state)['candy']
    return candy if candy and candy['until']>int(now*1000) else {}


def project(profile,state,now):
    candy=active_candy(state,now)
    if not candy:return profile
    from native_growth_profile import apply_sources
    fields=resources()['original_buffs']['rows'][str(candy['buff'])]['fields']
    action=fields['PersistFunc']['commands'][0]['mAction'][0]
    name,operation,ratio=[p['mValue'] for p in action['mParams']]
    if action['mName']!='ModifyPrimeProperty' or operation!='Mul' or ratio!='0.02':
        raise ValueError('原糖果属性合同变化')
    primary=[Decimal(0)]*6
    index=PRIMES.index(name)
    primary[index]=Decimal(profile['primary'][index])*Decimal(ratio)
    result=apply_sources(profile,[dict(primary=primary,fight=[0]*169)])
    result['_consumable_candy']=dict(candy)
    return result


def snapshot(state,now):
    value=saved(state);ms=int(now*1000)
    result={int(b):(t,1) for b,t in value['markers'].items() if t>ms}
    sweet=[t for t in value['sweetness'] if t>ms]
    if sweet:
        result[240161]=(min(sweet),len(sweet))
        if len(sweet)==30:result[240162]=(min(sweet),1)
    candy=active_candy(state,now)
    if candy:result[candy['buff']]=(candy['until'],1)
    from gift_attr_food_mobao_rules import active_food
    result.update({buff:(until,1) for buff,until in active_food(state,now).items()})
    return result


class ConsumableBuffs:
    def __init__(self,session):
        self.session=session
        self.published={}
        self.profile_candy=None

    def check_region(self,rule):
        from identity_fishing_regions import contains_row,plane_eligible
        c=self.session;travel=c.travel;region=rule['consumable_region']
        if (travel is None or travel.deadline is not None or travel.terrain is None
                or travel.location['map_id']!=region['map_id'] or not plane_eligible(0,c.instance_id)):
            raise PurchaseError(region['notice'])
        sample=travel.terrain.player_sample(c.npcs.scene,c.active[2].actor,region['map_id'])
        if sample is None or not any(contains_row(r,sample['position'][:2]) for r in region['areas']):
            raise PurchaseError(region['notice'])

    def apply(self,state,rule):
        c=self.session
        if not c.scene_ready or state.travel['pending'] or state.powers[0][0]<=0:
            raise PurchaseError('角色尚未进入可用场景，道具未消耗。')
        if 'consumable_region' in rule:self.check_region(rule)
        now=int(c.active[2].store.wall_clock()*1000)
        value=deepcopy(saved(state))
        if now<value['last_ms']:raise PurchaseError('消耗品时钟早于最近保存，道具未消耗。')
        value['sweetness']=[t for t in value['sweetness'] if t>now]
        value['markers']={b:t for b,t in value['markers'].items() if t>now}
        if value['candy'] and value['candy']['until']<=now:value['candy']={}
        if 'food_group' in rule:
            group=rule['food_group']
            value['food']={b:r for b,r in value['food'].items() if r['group']!=group and r['until']>now}
            for effect in rule['consumable_buffs']:
                value['food'][str(effect['buff'])]=dict(until=now+effect['seconds']*1000,group=group)
            value['last_ms']=now
            state.identity['activities'][SECTION]=validate_state(value)
            return
        entry=c.active[0].entry_skills
        groups={resources()['original_buffs']['rows'][str(e['buff'])]['fields']['Group']
                for e in rule['consumable_buffs']}
        if 'candy_notice' in rule:groups.add(240162)
        if entry.state is not None and any(b['group'] in groups and b['until']>entry.clock()
                for b in entry.state['buffs'].get(str(entry.actor),{}).values()):
            raise PurchaseError('已有其它来源的同组Buff，道具未消耗。')
        story=state.story_quick.get('effects',{}).get('buffs',{})
        if any(str(g) in story and story[str(g)]['until']*1000>now for g in groups):
            raise PurchaseError('已有剧情来源的同组Buff，道具未消耗。')
        if 'candy_notice' in rule:
            if len(value['sweetness'])>=30:raise PurchaseError(rule['candy_notice'])
            value['sweetness'].append(now+3600000)
            value['candy']=dict(buff=rule['consumable_buffs'][1]['buff'],until=now+1800000)
        else:
            for effect in rule['consumable_buffs']:
                buff=effect['buff']
                if str(buff) in value['markers']:raise PurchaseError('同组节庆效果尚未结束，道具未消耗。')
                value['markers'][str(buff)]=now+effect['seconds']*1000
        value['last_ms']=now
        state.identity['activities'][SECTION]=validate_state(value)

    def prepare(self,state):
        c=self.session;now=c.active[2].store.wall_clock();entry=c.active[0].entry_skills
        active=snapshot(state,now);published={};packets=[];serial=entry.serial
        for buff,(record,old_serial,old_entry) in sorted(self.published.items()):
            if active.get(buff)==record and old_entry is entry:published[buff]=(record,old_serial,entry)
            else:packets.append(build_buff_remove(old_entry.actor,buff,old_serial))
        for buff,record in sorted(active.items()):
            if buff in published:continue
            serial=(serial+1)&0xffffffff or 1
            until,layers=record
            packets.append(build_buff_add(entry.actor,buff,entry.actor,serial,until-int(now*1000),layers=layers))
            published[buff]=(record,serial,entry)
        profile,profile_packets=c.prepare_fybattle_profile(state)
        return dict(entry=entry,serial=serial,published=published,profile=profile,
                    candy=dict(active_candy(state,now)),packets=[*packets,*profile_packets])

    def install(self,plan):
        # All encoding and profile arithmetic completed before the durable write.
        self.session.install_fybattle_profile(plan['profile'])
        plan['entry'].serial=plan['serial']
        self.published=plan['published']
        self.profile_candy=plan['candy']
        return plan['packets']

    def sync(self):
        c=self.session
        if not c.scene_ready:return []
        state=c.active[2].store.state;now=c.active[2].store.wall_clock();entry=c.active[0].entry_skills
        active=snapshot(state,now)
        if (active=={b:r[0] for b,r in self.published.items()}
                and all(r[2] is entry for r in self.published.values())
                and self.session.profile.get('_consumable_candy',{})==active_candy(state,now)):
            return []
        return self.install(self.prepare(deepcopy(state)))

    def leave_scene(self):
        packets=[build_buff_remove(e.actor,b,serial) for b,(_,serial,e) in self.published.items()]
        self.published={}
        self.profile_candy=None
        return packets
