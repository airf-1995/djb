"""在薛无泪处修习辅门派、扩位和切换。切换沿用选角重新加载整套门派技能。"""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import os

from career_transfer_protocol import decode_dual_career_request, dual_career_result
from career_transfer_rules import TRANSFER_REJECTED, qualification_issue, transfer_genders
from dual_career_rules import rules, select_blockers, clear_blockers, switch_blockers, unlock_blockers
from dual_career_state import initial, switch_cost, switch_proposal, weekly_count
from native_purchase_store import commit_role_edit, purchase_save_guard, transaction_lock, RoleEditPending
from native_role_store import load_roles, encode_roles
from native_system_chat import build_system_chat
from yanwu_protocol import build_dual_career_sync

SELECT, SWITCH, EXPAND = 0x78bb, 0x78be, 0x78c1
# 离线重选使用空位标记，其他未识别的门派值不得触发扣丹。
CLEAR = 0xff
ISSUES = {
    'level_too_low':'衍武需要达到八十一级。本次未消耗道具。',
    'career_limit':'已解锁所有辅修位。',
    'no_free_slot':'没有空余的辅修位，可用一枚衍武丹扩充。',
    'missing_target':'请选择需要修习或切换的门派。',
    'already_learned':'已经修习过这个门派。',
    'not_learned':'请先修习该门派。',
    'body_mismatch':'当前体型不支持切换到这个门派。',
    'no_secondary':'尚未修习辅门派。',
    'not_in_main':'请先切回主门派。',
    'switch_cd':'切换门派尚在调息，暂时无法切换或清除。',
    'reselect_cd':'修习后需等待三十分钟才能清除辅门派。',
    'switch_busy':'请先脱离战斗并结束当前技能，再切换门派。',
    'contest_queue':'赛事匹配中无法切换门派。',
    'money_shortage':'碎银和银两不足，未切换门派。',
    'pill_shortage':'背包中没有有效的衍武丹。',
}


RELAXED_CD_SECONDS = 5


def _offline_relaxed():
    return os.environ.get('TD_FAST_MOVEMENT') == '1'


def _projected_cd_timestamp(ts, raw_cd, now):
    if not _offline_relaxed() or not ts:
        return ts
    if now < ts + RELAXED_CD_SECONDS:
        return max(0, ts + RELAXED_CD_SECONDS - raw_cd)
    return max(0, now - raw_cd - 1)


def snapshot(role, state, now):
    data = state.dual_career or initial(role['career'])
    cfg = rules()
    projected = dict(
        data,
        switches=weekly_count(data, now),
        switch_at=_projected_cd_timestamp(data['switch_at'], cfg.switch_cd_raw, now),
        selected_at=_projected_cd_timestamp(data['selected_at'], cfg.reselect_cd_raw, now),
    )
    # 经脉、诀要由各自的同步包下发。没有来源的附加记录保留为空。
    return build_dual_career_sync(projected,
        field_04=0,rows_0c=(),pairs_6738=(),pairs_19fbc=(),bytes_1a218=b'',
        jingmai=(0,dict(page=0,pages=[],selections=[],nodes=[])),
        knack=(0,dict(active=0,pages=[])),knack_records=())


def _at_teacher(session):
    world = session.npcs
    if not session.scene_ready or not world:
        return False
    if _offline_relaxed():
        return True
    if world.map_id not in (10010,10012):
        return False
    if session.travel.location['map_id'] != world.map_id:
        return False
    return any(world.interaction_point(actor) is not None for actor,point in world.by_actor.items()
               if point['template_id']==rules().npc_id)


def _busy(session):
    from native_career_public_combat import value as public_combat

    skills = session.active[0]
    entry = skills.entry_skills
    scope = (session.role['actor_id'],session.npcs.map_id,session.npcs.scene,session.instance_id)
    return bool(skills.pending or entry is not None and
                (entry.pending is not None or public_combat(entry,scope,entry.clock()) is True)
                or session.world_mobs and session.world_mobs.active()
                and any(mob.get('aggro') for mob in session.world_mobs.state['mobs'].values()))


def _check(issues):
    if issues:
        code = issues[0]
        if _offline_relaxed() and code == 'switch_cd':
            raise ValueError('切换门派尚在 5 秒调息中，请稍后再试。')
        if _offline_relaxed() and code == 'reselect_cd':
            raise ValueError('修习后需等待 5 秒才能清除辅门派，请稍后再试。')
        raise ValueError(ISSUES[code])


def _switch(session,store,role,roles,target,now,base_profile_for):
    from native_career_description_wire import ids_for_sync
    from native_growth_profile import compose_profile
    from role_fashion_projection import encode_role_avatar, project_role_appearance

    draft = switch_proposal(store.state,target,now)
    changed = dict(role,career=target)
    profile = compose_profile(base_profile_for(changed),draft,fashion_now=now)
    ids_for_sync(profile)
    encode_role_avatar(project_role_appearance(changed,draft,now=now))
    encoded = encode_roles([changed if row['actor_id']==role['actor_id'] else row for row in roles])
    commit_role_edit(store,draft,encoded)
    session.role.update(career=target)


def apply(session,mid,inner,choice,now,base_profile_for):
    mall = session.active[2]
    store = mall.store
    state = store.state
    roles = load_roles(session.roles.store) or []
    role = next((r for r in roles if r['actor_id']==store.actor),None)
    if role is None or {k:v for k,v in role.items() if k!='last_login'}!={k:v for k,v in session.role.items() if k!='last_login'}:
        raise ValueError('角色资料已变更，请重新登录。')
    if 'last_login' in role:
        session.role['last_login'] = role['last_login']
    cfg = rules()
    level = role['level']
    if level<cfg.level:
        raise ValueError(ISSUES['level_too_low'])
    if not _at_teacher(session):
        raise ValueError('请前往开封或杭州，在薛无泪身边办理衍武。')
    if state.career_transfer.get('pending') or state.travel.get('pending') or state.travel.get('instance'):
        raise ValueError('请先完成转职或场景切换。')
    data = state.dual_career or initial(role['career'])
    active,main,learned = data['active'],data['main'],data['learned']
    if active!=role['career']:
        raise ValueError('当前门派与衍武记录不符，请重新登录。')
    digest = sha256(inner).hexdigest()
    clearing = mid==SELECT and choice==CLEAR
    if (mid==EXPAND and digest in data['unlocks']) or (clearing and digest==data.get('last_clear')):
        return False
    # 离线衍武跳过原门派前置任务与见闻资格门槛（保留上方 81 级等级与下方衍武丹消耗校验）。
    slots = len(data['unlocks'])+1
    cooldown = (bool(data['switch_at']) and now<data['switch_at']+RELAXED_CD_SECONDS) if _offline_relaxed() else now<data['switch_at']+cfg.switch_cd_raw
    target = choice if choice in transfer_genders() else None
    if mid==SWITCH:
        if target==active:
            raise ValueError('当前已经是该门派。')
        fee = switch_cost(data,now)
        funds = state.wallets.get('bound_silver',0)+state.wallets.get('silver',0)
        _check(switch_blockers(cfg,level=level,main=main,learned=learned,target=target,
            body_supported=target is not None and int(role['model'][:8],16) in transfer_genders()[target],
            switch_cd_active=cooldown,busy=_busy(session),in_contest_queue=False,money_insufficient=fee>funds))
        _switch(session,store,role,roles,target,now,base_profile_for)
        return True
    if clearing or mid==EXPAND:
        valid = [item for item in store._exchange_candidates(state,cfg.pill_id)
                 if item.container==2 and item.expire_time>now]
        pills = sum(item.count for item in valid)
        if clearing:
            reselect_cd = (bool(data['selected_at']) and now<data['selected_at']+RELAXED_CD_SECONDS) if _offline_relaxed() else now<data['selected_at']+cfg.reselect_cd_raw
            _check(clear_blockers(cfg,level=level,main=main,active=active,learned=learned,
                switch_cd_active=cooldown,reselect_cd_active=reselect_cd,
                usable_pills=pills))
        else:
            _check(unlock_blockers(cfg,level=level,at_career_limit=slots>=len(transfer_genders())-1,usable_pills=pills))
    else:
        _check(select_blockers(cfg,level=level,main=main,learned=learned,target=target,
                               has_free_slot=len(learned)<slots))
    draft = deepcopy(state)
    if not draft.dual_career:
        draft.dual_career = initial(main)
    changed = draft.dual_career
    if clearing or mid==EXPAND:
        pill = min(valid,key=lambda item:(not item.flags&1,item.position))
        draft.items.remove(pill)
        if pill.count>cfg.unlock_or_clear_count:
            draft.items.append(replace(pill,count=pill.count-cfg.unlock_or_clear_count))
    if mid==EXPAND:
        changed['unlocks'].append(digest)
    elif clearing:
        changed.update(learned=[],selected_at=0,last_clear=digest)
    else:
        changed['learned'].append(target)
        changed['selected_at'] = now
    store._commit(draft)
    mall._restore()
    return False


def handle(session,mid,inner,base_profile_for):
    if session.role is None or int.from_bytes(inner[16:24],'big')!=session.role['actor_id']:
        return []
    try:
        actor,*arguments = decode_dual_career_request(mid,inner)
    except ValueError:
        return []
    if actor!=session.role['actor_id'] and not (_offline_relaxed() and actor==0):
        teacher = session.npcs.by_actor.get(actor) if session.npcs else None
        if not teacher or teacher['template_id']!=rules().npc_id:
            return []
    mall = session.active[2]
    store = mall.store
    now = int(store.wall_clock())
    try:
        with transaction_lock(store),purchase_save_guard:
            store.assert_current_save()
            switched = apply(session,mid,inner,arguments[0] if arguments else None,now,base_profile_for)
    except RoleEditPending:
        message = '衍武切换已登记，请重新登录恢复，无需再次切换。'
    except OSError:
        message = '暂时无法保存衍武进度，本次未扣费。'
    except ValueError as error:
        message = str(error)
    else:
        response = [dual_career_result(mid,0),snapshot(session.role,store.state,now)]
        if switched:
            return [*response,mall.money(),*session._leave_for_role_list()]
        if mid==EXPAND or mid==SELECT and arguments[0]==CLEAR:
            response.extend(mall.snapshot_packets())
        return response
    return [dual_career_result(mid,TRANSFER_REJECTED),build_system_chat(message,server_time=now)]
