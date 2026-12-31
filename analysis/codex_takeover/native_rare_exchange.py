"""真实本地角色奇珍互赠及原累计奖励，复用跨角色journal提交。"""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import struct

from cultivation_state import MAX_HISTORY, prune_history
from native_purchase_store import (FamilySavePending,MAX_MONEY,Offer,PurchaseError,PurchaseStore,
    commit_family_saves,purchase_save_guard,transaction_lock)
from native_rare_bag import deliver_reward,snapshot
from native_role_store import load_roles
from role_appearance_store import store_path
from rare_collection_state import catalog
from rare_wish_state import week
import rare_collection_protocol
import rare_exchange_protocol as wire
import rare_exchange_state as rules
import rare_merchant_protocol


def handle(service,mid,inner):
    mall = service.c.active[2]
    store = mall.store
    try:
        args = wire.decode(mid,inner,mall.actor)
    except ValueError as error:
        service.emit('rare_exchange_rejected',actor=mall.actor,reason=str(error))
        return []
    try:
        with transaction_lock(store),purchase_save_guard:
            store.assert_current_save()
            now = int(store.wall_clock())
            if not 1<=now<=2**31-1:
                raise PurchaseError('奇珍互赠时间超出原协议')
            command = dict(operation='rare_player_send' if mid==wire.SEND else 'rare_send_reward',args=list(args))
            token = 'cv_'+sha256(mall.nonce.encode()+bytes(1)+b'equipment'+bytes(1)+bytes(inner)).hexdigest()
            previous = store.state.cultivation_history.get(token)
            if previous is not None:
                if previous['system']!='equipment' or previous['command']!=command:
                    raise PurchaseError('奇珍互赠回执冲突')
                return [*mall.snapshot_packets(),*(snapshot(store.state) if not store.state.rare_items else []),
                    mall.money(),rare_merchant_protocol.info(store.state,now),
                    rare_collection_protocol.state_info(store.state),
                    *map(bytes.fromhex,previous['response'])]
            draft = deepcopy(store.state)
            row = rules.view(draft.rare_exchange,now)
            if mid==wire.SEND:
                peer_id,cid,tid = args
                if peer_id==mall.actor or tid not in catalog()[1] or catalog()[1][tid][0]!=cid:
                    raise PurchaseError('奇珍互赠目标或原卡片阶段错误')
                if len(row['sent'])>=rules.limit() or row['total']==2**32-1:
                    raise PurchaseError('奇珍互赠达到原周次数或累计次数上限')
                roles = load_roles(store.path.parent/'offline_roles.json') or ()
                if not any(role['actor_id']==peer_id for role in roles):
                    raise PurchaseError('奇珍接收角色不存在')
                path = store_path(store.path.parent,peer_id)
                if not path.is_file():
                    raise PurchaseError('奇珍接收角色尚无可用存档')
                peer = PurchaseStore(path,peer_id,store.policies,
                    wall_clock=store.wall_clock,mono_clock=store.mono_clock)
                peer_draft = deepcopy(peer.state)
                peer_row = rules.view(peer_draft.rare_exchange,now)
                wishes = peer_draft.rare_wishes
                if week(wishes)!=row['week'] or now<wishes['updated'] or [cid,tid] not in wishes['rows']:
                    raise PurchaseError('接收角色本周未设置对应奇珍心愿')
                if any(record[1:]==[cid,tid] for record in peer_row['received']):
                    raise PurchaseError('接收角色本周已收到此奇珍心愿')
                if len(peer_row['received'])>=20:
                    raise PurchaseError('接收角色达到原奇珍收取记录容量')
                source = next((item for item in sorted(draft.rare_items,key=lambda item:item.position)
                               if item.template_id==tid),None)
                if source is None:
                    raise PurchaseError('奇珍背包没有对应阶段物品')
                draft.rare_items.remove(source)
                if source.count>1:
                    draft.rare_items.append(replace(source,count=source.count-1))
                deliver_reward(peer,peer_draft,Offer(f'rare.send.{tid}',tid,1,'points',0,source.flags),1)
                row['sent'].append([peer_id,cid,tid])
                row['total'] += 1
                peer_row['received'].append([mall.actor,cid,tid])
                peer_row['last_time'] = now
                peer_draft.rare_exchange = peer_row
                reply = wire.sent(0,*args)
            else:
                condition, = args
                if condition not in rules.rewards():
                    raise PurchaseError('原奇珍赠送奖励条件不存在')
                reward = rules.rewards()[condition]
                if row['total']<int(reward['condition']['iReqVal']):
                    raise PurchaseError('奇珍累计赠送次数不足')
                if condition in row['claimed']:
                    raise PurchaseError('此奇珍累计赠送奖励已经领取')
                reward = reward['reward']
                for tid,amount,flags in zip(reward['m_nItemIdArray'],reward['m_nItemNumArray'],
                                            reward['m_nItemBindArray'],strict=True):
                    offer = Offer(f'rare.send.reward.{condition}.{tid}',tid,amount,'points',0,flags)
                    store._offer(offer)
                    store._deliver(draft,offer,1)
                for kind,amount in zip(reward['m_nMoneyTypeArray'],reward['m_nMoneyNumArray'],strict=True):
                    key = {1:'silver',2:'bound_points'}[kind]
                    value = draft.wallets.get(key,0)+amount
                    if value>MAX_MONEY:
                        raise PurchaseError('奇珍赠送奖励超过钱包上限')
                    draft.wallets[key] = value
                row['claimed'].append(condition)
                reply = wire.reward(0,condition)
            row['last_time'] = now
            draft.rare_exchange = row
            prune_history(draft.cultivation_history)
            draft.cultivation_history[token] = dict(system='equipment',command=command,response=[reply.hex()])
            money = bytearray(mall.money())
            for key,index in (('silver',0),('bound_points',2)):
                struct.pack_into('>Q',money,20+index*8,draft.wallets.get(key,0))
            packets = [*mall.snapshot_packets(draft),*(snapshot(draft) if not draft.rare_items else []),
                bytes(money),rare_merchant_protocol.info(draft,now),
                rare_collection_protocol.state_info(draft),reply]
            if mid==wire.SEND:
                try:
                    commit_family_saves(store.path.parent,[(store,draft),(peer,peer_draft)])
                except FamilySavePending:
                    service.emit('rare_exchange_recovery_pending',actor=mall.actor,peer=peer_id)
            else:
                store._commit(draft)
            mall._restore()
        service.emit('rare_exchange_saved',actor=mall.actor,operation=command['operation'],args=args)
        return packets
    except (ValueError,OSError) as error:
        service.emit('rare_exchange_rejected',actor=mall.actor,reason=str(error))
        return [wire.sent(-120008,*args)] if mid==wire.SEND else [wire.reward(-120008,*args)]
