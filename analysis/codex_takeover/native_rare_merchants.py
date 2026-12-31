"""赠礼扣物、好感、周计数、回礼及回执使用角色同档事务。"""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import secrets

from cultivation_state import MAX_HISTORY, prune_history
from native_purchase_store import Offer,PurchaseError,transaction_lock
from native_rare_bag import snapshot
from rare_collection_state import catalog
import rare_merchant_rules as rules
import rare_merchant_protocol as wire


def handle(service,mid,inner,*,randbelow=secrets.randbelow):
    c = service.c
    mall = c.active[2]
    store = mall.store
    try:
        args = wire.decode(mid,inner,mall.actor)
    except ValueError as error:
        service.emit('rare_merchant_rejected',actor=mall.actor,reason=str(error))
        return []
    try:
        with transaction_lock(store):
            store.assert_current_save()
            now = int(store.wall_clock())
            if not 1 <= now <= 2**31-1:
                raise PurchaseError('奇珍商人时间超出原协议')
            if mid == wire.DATA:
                return [wire.info(store.state,now)]
            if mid == wire.WILD:
                return [wire.locations()]
            npc,position = args
            command = dict(operation='rare_merchant_gift',npc=npc,position=position)
            token = 'cv_'+sha256(mall.nonce.encode()+bytes(1)+b'equipment'+bytes(1)+bytes(inner)).hexdigest()
            previous = store.state.cultivation_history.get(token)
            if previous is not None:
                if previous['system'] != 'equipment' or previous['command'] != command:
                    raise PurchaseError('奇珍商人赠礼回执冲突')
                return [*mall.snapshot_packets(),*(snapshot(store.state) if not store.state.rare_items else []),wire.info(store.state,now),
                        *map(bytes.fromhex,previous['response'])]
            point = c.npcs.interaction_point(c.npcs.talking) if c.npcs.talking else None
            if (not c.scene_ready or store.state.travel['pending'] or store.state.powers[0][0] <= 0
                    or point is None or point['template_id'] != npc):
                raise PurchaseError('请在对应奇珍商人身旁交谈赠礼')
            row = rules.view(store.state.rare_merchants,npc,now)
            if row['gifts'] >= int(rules.resources()['common']['iWeekGiftMaxCnt']):
                raise PurchaseError('本周已达到该商人赠礼次数上限')
            source = next((item for item in store.state.rare_items if item.position==position),None)
            if source is None or source.template_id not in catalog()[1]:
                raise PurchaseError('赠礼奇珍缺少原卡片阶段')
            cid,stage = catalog()[1][source.template_id]
            if not store.state.rare_collection.get(str(cid),[0,0,0])[stage]:
                raise PurchaseError('需先收藏对应奇珍阶段才能赠礼')
            proposed = deepcopy(store.state)
            merchant = rules.merchants()[npc]
            preferred = source.template_id in set(map(int,merchant['iFavorGift'].split(';')))
            gain = int(rules.resources()['common']['iFavorItemAddFavorVal' if preferred else 'iNormalItemAddFavorVal'])
            offer = Offer(f'rare.merchant.{npc}',int(merchant['iFavorBoxId']),1,'points',0,1)
            store._offer(offer)
            store._deliver(deepcopy(proposed),offer,1)
            awarded = randbelow(100) < rules.probability(row['favor'])
            proposed.rare_items.remove(source)
            if source.count>1:
                proposed.rare_items.append(replace(source,count=source.count-1))
            row.update(favor=min(rules.favor_cap(),row['favor']+gain),gifts=row['gifts']+1,last_time=now)
            proposed.rare_merchants[str(npc)] = row
            if awarded:
                store._deliver(proposed,offer,1)
            reply = wire.result(0,npc,position)
            prune_history(proposed.cultivation_history)
            proposed.cultivation_history[token] = dict(system='equipment',command=command,response=[reply.hex()])
            packets = [*mall.snapshot_packets(proposed),*(snapshot(proposed) if not proposed.rare_items else []),
                       wire.info(proposed,now),wire.favor(npc,row['favor']),reply]
            store._commit(proposed)
            mall._restore()
        service.emit('rare_merchant_gift_saved',actor=mall.actor,npc=npc,favor=row['favor'],
                     gifts=row['gifts'],return_box=awarded)
        return packets
    except (PurchaseError,OSError) as error:
        service.emit('rare_merchant_rejected',actor=mall.actor,reason=str(error))
        return [wire.result(-120008,*args)] if mid==wire.GIFT else []
