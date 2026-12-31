"""统一商城存档中的成员身份；帮派目录由真实角色记录汇总。"""
import copy
from collections import Counter
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import threading
import time
import uuid

import family_donation
import family_dkp
import family_drunk_state
import family_economy
import family_tech
import family_tour
import family_farm as farm
import family_free_war as free_war
import family_union_war
import family_free_war_aid as free_war_aid
import family_union
import family_free_war_report as free_war_report
import family_friendship as friendship
import family_gift_depot
import family_haihe as haihe
import family_health
import family_manor
import family_manor_battle as manor_battle
import family_manor_bids as manor_bids
import family_manor_buildings as manor_build
import family_manor_guards as manor_guards
import family_manor_production as manor_production
import family_manor_quests as manor_quest
import family_manor_raid as manor_raid
import family_manor_treasure as manor_treasure
import family_rebate as rebate
import family_resource_donation as resources
import family_league as league
import family_league_playoffs as playoffs
import family_league_rewards as league_rewards
import family_league_schedule as league_schedule
import family_commission
import family_warehouse
import family_xiaoye as xiaoye
import family_xiaoye_mail as xiaoye_mail
import social_state
from actor_activity_state import DAY, day_start
from native_inventory_store import SCHEMA as INVENTORY_SCHEMA, decode as decode_inventory_save, no_duplicate_keys
from native_items import NormalItem
from native_role_store import load_roles
from weekly_calendar_state import week_start


class SocialError(ValueError):
    pass


# 原 FamilyTable 的 iResetNameItem / iResetNameCdTime。
FAMILY_RENAME_ITEM = 2490107
FAMILY_RENAME_COOLDOWN = 1296000


def _family_renames(actors):
    return [(key, receipt) for social in actors.values() for key, receipt in social['operations'].items()
            if receipt['action'] == 'rename']


def _family_used_names(family, renames):
    changes = sorted((row for _, row in renames if row['family_id'] == family['id']), key=lambda row: row['at'])
    if not changes:
        return 0, (), family['name']
    initial = changes[0]['old_name']
    previous = tuple(row['old_name'] for row in reversed(changes[1:][-2:]))
    return changes[-1]['at'], previous, initial


_locks = {}
_locks_guard = threading.Lock()


def social_lock(root):
    with _locks_guard:
        return _locks.setdefault(str(Path(root).resolve()), threading.RLock())


def _path(root, actor):
    from role_appearance_store import store_path
    return store_path(root, actor)


def _decode_document(raw, actor, *, allow_inventory_save=False):
    from native_purchase_store import MAX_BYTES, VERSION

    if raw is None:
        return None
    if len(raw) > MAX_BYTES:
        raise ValueError('社交来源存档超过容量')
    doc = json.loads(raw.decode('utf-8'), object_pairs_hook=no_duplicate_keys)
    if allow_inventory_save and type(doc) is dict and doc.get('schema') == INVENTORY_SCHEMA:
        decode_inventory_save(doc, actor, time.time(), time.monotonic())
        return None
    if (type(doc) is not dict or doc.get('schema') != 'tianya-offline-purchases'
            or type(doc.get('version')) is not int or not 2 <= doc['version'] <= VERSION
            or doc.get('actor_id') != actor):
        raise ValueError('社交来源存档的版本或角色不符')
    if doc['version'] < 50 and 'social' in doc:
        raise ValueError('旧版角色存档不能包含社交字段')
    return doc


try:
    from td_native_rs import clone_plain as _rs_clone_plain
except ImportError:
    _rs_clone_plain = None

_SOCIAL_READ_CACHE = {}
_SOCIAL_READ_LOCK = threading.Lock()


def _read_document(root, actor):
    from native_purchase_store import read_purchase_save

    return _decode_document(read_purchase_save(_path(root, actor)), actor)


def _social_progress(doc, actor):
    if doc is None:
        return social_state.initial()
    progress = social_state.load(doc.get('social'), version=doc['version'])
    return social_state.validate(progress, actor=actor)


def _read(root, actor):
    from native_purchase_store import _FAMILY_JOURNAL, disk_write_seq
    path = _path(root, actor)
    has_journal = (path.parent / _FAMILY_JOURNAL).exists()
    stat_sig = None
    if not has_journal:
        try:
            st = path.stat()
            stat_sig = (st.st_mtime_ns, st.st_size, disk_write_seq(path))
        except OSError:
            stat_sig = None
    if stat_sig is not None:
        cache_key = (str(path), actor)
        with _SOCIAL_READ_LOCK:
            hit = _SOCIAL_READ_CACHE.get(cache_key)
        if hit is not None and hit[0] == stat_sig:
            return _rs_clone_plain(hit[1]) if _rs_clone_plain is not None else copy.deepcopy(hit[1])
    progress = _social_progress(_read_document(root, actor), actor)
    try:
        st2 = path.stat()
        stat_sig2 = (st2.st_mtime_ns, st2.st_size, disk_write_seq(path))
    except OSError:
        stat_sig2 = None
    if stat_sig2 is not None and not (path.parent / _FAMILY_JOURNAL).exists():
        cached = _rs_clone_plain(progress) if _rs_clone_plain is not None else copy.deepcopy(progress)
        with _SOCIAL_READ_LOCK:
            if len(_SOCIAL_READ_CACHE) > 64:
                _SOCIAL_READ_CACHE.clear()
            _SOCIAL_READ_CACHE[(str(path), actor)] = (stat_sig2, cached)
    return progress


def _review(progress, families, actor, entry):
    family = families.get(entry['family_id'])
    if family is not None:
        review = progress[family['leader']]['reviews'].get(f'{actor:016x}')
        if review is not None and review['token'] == entry['token']:
            return review
    return None


def _membership_key(social, family, joined):
    # A character can leave and rejoin in the same wall-clock second.
    exits = sum(row['action'] in ('leave', 'expelled') and row['family_id'] == family
                for row in social['operations'].values())
    return [joined, exits]


def _union_roster(actors, record, members):
    people = {member['id']: (family, member) for family in members for member in family['members']}
    duties = {family['leader']: family_union.LEADER if index == 0 else family_union.VICE
              for index, family in enumerate(members)}
    settings = record.get('governance', {})

    def valid(actor, binding, *, elite):
        if actor not in people:
            return False
        family, member = people[actor]
        return (binding == [family['id'], *_membership_key(actors[actor], family['id'], member['joined_at'])]
                and (not elite or actor in family['elites']))

    for key, row in settings.get('duties', {}).items():
        actor = int(key, 16)
        if actor not in duties and valid(actor, row[:3], elite=row[3] == family_union.ELDER):
            duties[actor] = row[3]
    elites = {rid for key, row in settings.get('elites', {}).items()
              if valid(rid := int(key, 16), row, elite=True)}
    admins = {rid for key, row in settings.get('dkp_admins', {}).items()
              if valid(rid := int(key, 16), row, elite=False)}
    return people, duties, elites, admins


def free_war_combat_sides(root, source, target, map_id, wall_clock):
    from native_purchase_store import purchase_save_guard

    with purchase_save_guard:
        actors, families = _world(root)
        participants = {
            member['id']: (family['id'], *_membership_key(actors[member['id']], family['id'], member['joined_at']))
            for family in families.values() for member in family['members'] if member['id'] in (source, target)
        }
        if len(participants) != 2 or participants[source][0] == participants[target][0]:
            return None
        now = wall_clock()
        if free_war.active_ward(actors[target], map_id, int(now*1000)):
            return None
        source_guild, target_guild = participants[source][0], participants[target][0]
        for war_id, attacker, row in sorted(free_war.active_wars(actors, families, int(now))):
            attack, defence = free_war.camps(attacker, row)
            if (not row['maps'] or map_id in row['maps']) and (
                    source_guild in attack and target_guild in defence
                    or source_guild in defence and target_guild in attack):
                return tuple(free_war.CombatSide(war_id, *participants[actor]) for actor in (source, target))
        return None


def _league_base_destroyed(root, instance, progress):
    from family_league_siege import NEUTRAL, load as load_siege
    from family_league_towers import base_fallen_at

    key = str(instance)
    capture = None
    for social in progress:
        rows = social['league_towers'].get(key, {})
        if base_fallen_at(rows):
            return True
        defeated = rows.get(NEUTRAL, (0, 0, 0))[2]
        if defeated:
            capture = social['league_hits'][key]['side'], defeated
    if capture is None:
        return False
    assault = load_siege(root, instance)
    if assault is None:
        return False
    if (assault.side, assault.captured) != capture:
        raise ValueError('破城之影攻城存档与击败归属不符。')
    return bool(base_fallen_at(assault.damage))


def _xiaoye_participant(actor, battle, week, now, actors, families, roles, moon):
    family = next((f for f in families.values() if any(m['id'] == actor for m in f['members'])), None)
    joined = False
    if family is not None:
        if battle == xiaoye.PRIOR:
            joined = xiaoye.prior_opened(actors[family['leader']]['xiaoye_prior_open'], now)
        elif moon and actor in family['elites'] and xiaoye.stage(battle, now):
            prior = xiaoye.area_results(actors, families, roles, week, family['alliance'], now)
            joined = any(row.owner is not None and row.owner.guild == family['id'] for row in prior.values())
    return family, joined


def _manor_hit_target(root, actors, sides, now, progress, families):
    if not sides[0].open_at(now):
        return None
    side = sides[0]
    if side.raid:
        from native_purchase_store import read_purchase_save

        raw = read_purchase_save(root / family_manor.DISTRIBUTION_FILE)
        if raw is None:
            return None
        world = family_manor.decode_world(raw)
        match = world['raids'].get(str(side.instance))
        if (match is None or match['closed'] or tuple(match['pair']) != side.pair
                or manor_raid.shortage_result(match, now) is not None
                or not all(side.guild in families and progress[actor]['family_id'] == side.guild
                           and str(side.instance) in progress[actor]['manor_combat']
                           for actor, side in zip(actors, sides))):
            return None
        return families[sides[1].guild]
    winner = families.get(side.pair[0])
    bid = winner.get('manor_bids', {}).get(str(side.day)) if winner is not None else None
    if (bid is None or bid['status'] != 'winner' or bid['site'] != side.site or bid['target'] != side.pair[1]
            or manor_battle.result(side.day, side.site, side.pair[0], bid, progress, now) is not None):
        return None
    if all(side.guild in families and actor in families[side.guild]['elites'] for actor, side in zip(actors, sides)):
        return families[sides[1].guild]
    return None


def structured_battlefield_memberships(root, participants, sides, now):
    """从已提交数据复核活动及双方成员代次，不创建或结算世界。"""
    from native_purchase_store import purchase_save_guard

    with purchase_save_guard:
        actors, families, roles = _world(root, include_roles=True)
        members = {member['id']: (family, member) for family in families.values()
                   for member in family['members'] if member['id'] in participants}
        if len(members) != 2:
            return None
        side, other = sides
        if isinstance(side, league.CombatSide):
            if (not isinstance(other, league.CombatSide)
                    or (side.instance, side.week, side.pair, side.round_no, side.playoff)
                    != (other.instance, other.week, other.pair, other.round_no, other.playoff)
                    or side.side == other.side or league.round_phase(side.week, now, side.round_no) != 2
                    or _league_base_destroyed(root, side.instance, actors.values())):
                return None
            guilds = tuple(s.guild for s in sides)
            if any(members[actor][0]['alliance'] != s.alliance for actor, s in zip(participants, sides)):
                return None
        elif isinstance(side, manor_battle.CombatSide):
            if (not isinstance(other, manor_battle.CombatSide) or side.instance != other.instance
                    or side.pair != other.pair or side.side == other.side
                    or _manor_hit_target(root, participants, sides, now, actors, families) is None):
                return None
            guilds = tuple(s.guild for s in sides)
        else:
            map_id, week, _, alliance = side
            if (side[:2] != other[:2] or alliance == other[3] or alliance not in (5, 6)
                    or other[3] not in (5, 6) or map_id not in xiaoye.routes(xiaoye.FINAL)[0]
                    or not xiaoye.in_combat(xiaoye.FINAL, week, now)):
                return None
            moon = xiaoye.battle_moon_maps(actors, week, xiaoye.FINAL)
            if map_id not in moon:
                return None
            roles = {role['actor_id']: role for role in roles}
            guilds = tuple(s[2] for s in sides)
            for actor, s in zip(participants, sides):
                family, joined = _xiaoye_participant(actor, xiaoye.FINAL, week, now, actors, families, roles, moon)
                if not joined or family['id'] != s[2] or family['alliance'] != s[3]:
                    return None
        if any(members[actor][0]['id'] != guild for actor, guild in zip(participants, guilds)):
            return None
        return tuple((guild, *_membership_key(actors[actor], guild, members[actor][1]['joined_at']))
                     for actor, guild in zip(participants, guilds))


def _remove_family_membership(social):
    social.update(family_id=0, joined_at=0, owned_family=None, applications=[], reviews={},
                  family_economy=family_economy.initial(), haihe=None, feitian=social_state.feitian_initial(),
                  family_elites={}, family_commanders={}, family_duties={}, xiaoye_prior_open=0, xiaoye_focus=[],
                  family_league={})
    social['commission'].update(projects={}, order=None, field=None)
    social['warehouse']['auth'].clear()
    social['warehouse']['reward_rates'].clear()
    social['family_invitations']['pending'].clear()
    social['family_free_war'] = free_war.initial()
    social['free_war_aid'] = free_war_aid.initial()
    social['family_friendship'] = friendship.initial()


def _member_departure(social, family=None):
    return next((row for row in reversed(social['operations'].values())
                 if row['action'] in ('leave', 'expelled') and (family is None or row['family_id'] == family)), None)


def _active_invitation(sender, family, inviter, target, now):
    from family_protocol import INVITE_DUTIES, INVITE_SECONDS

    row = sender['family_invitations']['pending'].get(f'{target:016x}')
    if row is None or row['family_id'] != family['id'] or not row['at'] <= now < row['at'] + INVITE_SECONDS:
        return None
    member = next((member for member in family['members'] if member['id'] == inviter), None)
    if (member is None or member['duty'] not in INVITE_DUTIES
            or row['membership'] != _membership_key(sender, family['id'], member['joined_at'])):
        return None
    return row, member


def _world(root, *, current_role=None, current_social=None, include_roles=False, ranking_week=None, now=None):
    from family_protocol import DUTY_MEMBER

    roles = load_roles(Path(root) / 'offline_roles.json') or []
    if current_role is not None:
        roles = [r for r in roles if r['actor_id'] != current_role['actor_id']] + [current_role]
    progress = {r['actor_id']: (current_social if current_role is not None and r['actor_id'] == current_role['actor_id']
                               else _read(root, r['actor_id'])) for r in roles}
    families = {}
    resource_week = week_start(now) if now is not None else None
    rebate_open = now is not None and rebate.active(now)
    for role in roles:
        owned = progress[role['actor_id']]['owned_family']
        if owned is not None:
            if owned['id'] in families:
                raise ValueError('帮派编号在角色存档中重复')
            families[owned['id']] = dict(copy.deepcopy(owned), members=[], treasury=0,
                                         xiaoye_focus=tuple(progress[role['actor_id']]['xiaoye_focus']))
    for role in roles:
        actor = role['actor_id']
        social = progress[actor]
        family_id, joined_at = social['family_id'], social['joined_at']
        if not family_id:
            for entry in social['applications']:
                review = _review(progress, families, actor, entry)
                if review is not None and review['accepted']:
                    family_id, joined_at = entry['family_id'], review['at']
                    break
        for key, amount in social['family_funds'].items():
            credited = families.get(int(key, 16))
            if credited is not None:
                credited['money'] += amount
        donations = social['donation']['families']
        for key, row in donations.items():
            credited = families.get(int(key, 16))
            if credited is not None:
                credited['treasury'] += row['treasury']
        for credits in (social['salary_jade'], social['commission']['jade']):
            for key, amount in credits.items():
                credited = families.get(int(key, 16))
                if credited is not None:
                    credited['jade'] += amount
        for key, (_, jade) in social['resource_donation']['families'].items():
            credited = families.get(int(key, 16))
            if credited is not None:
                credited['jade'] += jade
        if not family_id:
            continue
        family = families.get(family_id)
        if family is None or family['alliance'] != social['alliance_id']:
            raise ValueError('成员引用的帮派不存在或盟会不一致')
        key = f'{family_id:016x}'
        donation = donations.get(key)
        duty = 1 if actor == family['leader'] else DUTY_MEMBER
        appointment = progress[family['leader']]['family_duties'].get(f'{actor:016x}')
        if appointment is not None and appointment[1:] == _membership_key(social, family_id, joined_at):
            duty = appointment[0]
        money_donated, jade_donated = resources.member_totals(social['resource_donation'], key, resource_week)
        family['members'].append(dict(id=actor, name=role['name'], level=role['level'],
                                      school=role['career'], sex=int.from_bytes(bytes.fromhex(role['model'])[:4], 'big'),
                                      joined_at=joined_at, duty=duty,
                                      donation=donation['amount'] if donation else 0,
                                      contribution=_family_contribution(social, key),
                                      resource_money=money_donated, resource_jade=jade_donated,
                                      rebate_points=rebate.member_points(social, key) if rebate_open else 0,
                                      online=current_role is not None and actor == current_role['actor_id']))
    for key, award in family_gift_depot.weekly_awards(progress).items():
        credited = families.get(int(key[:16], 16))
        if credited is not None:
            credited['jade'] += award['jade']
    for family in families.values():
        elite_history = progress[family['leader']]['family_elites']
        family['elites'] = tuple(sorted(member['id'] for member in family['members']
                                        if elite_history.get(f"{member['id']:016x}") == member['joined_at']))
        commander_history = progress[family['leader']]['family_commanders']
        family['commanders'] = tuple(sorted(member['id'] for member in family['members']
            if (appointment := commander_history.get(f"{member['id']:016x}")) is not None
            and appointment == _membership_key(progress[member['id']], family['id'], member['joined_at'])))
        family['money'] -= progress[family['leader']]['family_economy']['member_spent']
        if not 0 <= family['money'] <= 2**63 - 1:
            raise ValueError('帮派资金明细与已支出额度不一致')
        family['jade'] -= progress[family['leader']]['family_economy'].get('jade_spent', 0)
        if not 0 <= family['jade'] < 2**31:
            raise ValueError('帮派玉石余额超出原生范围')
        family['warehouse_capacity'], family['warehouse_auth'] = family_warehouse.rules_for(progress, family)
        if now is not None:
            owner = progress[family['leader']]['family_free_war']
            family['power'] = free_war.accounting(owner, family['created_at'], now)[1]
            manor = family.get('manor')
            if manor is not None and manor['day'] == day_start(now):
                family['manor_purchases'] = tuple(manor['purchases'])
    if now is not None and any('tour' in family for family in families.values()):
        family_tour.project(families, day_start(now))
    unions, belonging = family_union.project(progress, families)
    for social in progress.values():
        for union in social['family_union']['owned'].values():
            if family_dkp.UNION_RULE_PERIODS not in union:
                continue
            log = union[family_dkp.RULE_LOG]
            for key, intervals in union[family_dkp.UNION_RULE_PERIODS].items():
                family = families.get(int(key, 16))
                if family is not None:
                    family.setdefault('dkp_union_rates', []).extend((start, end, log) for start, end in intervals)
    for family in families.values():
        union_id = belonging.get(family['id'], 0)
        family['union_id'] = union_id
        family['auto_war'] = family_union_war.auto(progress, family)
        if union_id:
            _, union, members = unions[union_id]
            family.update(union_name=union['name'], union_count=len(members))
    if ranking_week is not None:
        scores = []
        for family in families.values():
            if family['created_at'] >= ranking_week:
                continue
            owner = progress[family['leader']]
            snapshot = owner['feitian']['last_prosperity']
            if snapshot is not None and snapshot[0] == ranking_week:
                scores.append((snapshot[1], family['id']))
            elif owner['family_economy']['day'] < ranking_week:
                scores.append((family['exp'], family['id']))
        scores.sort(key=lambda row: (-row[0], row[1]))
        for rank, (_, family_id) in enumerate(scores, 1):
            families[family_id]['last_week_rank'] = rank
    if include_roles:
        return progress, families, roles
    return progress, families


def _family_contribution(social, key):
    donated = social['donation']['families'].get(key)
    raid = haihe.contributions(social['haihe_rewards']).get(key, 0)
    return ((donated['contribution'] if donated else 0) + social['salary_contributions'].get(key, 0)
            + raid + social['item_contributions'].get(key, 0))


def role_fields(root, role, *, now=None):
    from family_protocol import DISPLAY_FAMILY, DISPLAY_UNION

    with social_lock(root):
        social = _read(root, role['actor_id'])
        result = dict(family_id=0, family_name=b'', family_leader_name=b'', family_duty=0,
                      family_logo=0, family_word=b'', alliance_id=social['alliance_id'], badge_display=DISPLAY_UNION,
                      alliance_duty=4 if social['alliance_id'] else 0)
        if social['family_id'] or social['applications']:
            actors, families = _world(root, current_role=role, current_social=social)
            family = next((family for family in families.values()
                           if any(member['id'] == role['actor_id'] for member in family['members'])), None)
        else:
            family = None
        if family is not None:
            leader = next(member for member in family['members'] if member['id'] == family['leader'])
            member = next(member for member in family['members'] if member['id'] == role['actor_id'])
            result.update(family_id=family['id'], family_name=family['name'].encode('utf-8'),
                          family_leader_name=leader['name'].encode('utf-8'),
                          family_duty=member['duty'],
                          family_logo=family['logo'], family_word=family['word'].encode('utf-8'),
                          badge_display=DISPLAY_FAMILY,
                          family_salary_claimed=int(social['salary_day'] >= day_start(time.time() if now is None else now)))
            union_id = family['union_id']
            if union_id:
                unions, _ = family_union.project(actors, families)
                _, union, members = unions[union_id]
                _, duties, _, _ = _union_roster(actors, union, members)
                result.update(union_id=union_id, union_name=union['name'], union_word=union['word'],
                              union_duty=duties.get(role['actor_id'], family_union.NO_DUTY))
                if union['word']:
                    result['badge_display'] = social['badge_display']
        return result


def manor_commander_ranks(root, role, state, now, *, actors=None):
    side = family_tech.active_command_battle(state, now)
    if side is None:
        return ()
    if actors is None:
        actors, _ = _world(root, current_role=role, current_social=state.social)
    owner = next((progress for progress in actors.values() if progress['owned_family'] is not None
                  and progress['owned_family']['id'] == side.guild), None)
    if owner is None:
        return ()
    actor = role['actor_id']
    assigned = owner['family_commanders'].get(f'{actor:016x}')
    if assigned != _membership_key(state.social, side.guild, state.social['joined_at']):
        return ()
    tech = owner['owned_family'].get('tech', {})
    ranks = tuple(tech.get(branch, (0,))[0] for branch in family_tech.COMMANDER_BRANCHES)
    return ranks if any(ranks) else ()


def credit_family_funds(root, role, social, amount, *, now):
    if not amount or not (social['family_id'] or social['applications']):
        return amount
    actor = role['actor_id']
    _, families = _world(root, current_role=role, current_social=social)
    family = next((row for row in families.values() if any(member['id'] == actor for member in row['members'])), None)
    if family is None:
        return amount
    amount = _credit_to_family(social, family, amount)
    family_health.record(social, family['id'], family_health.FORCE, amount, now)
    return 0


def _credit_to_family(social, family, amount):
    amount = family_tech.scale_economy(family, 'money', amount)
    if not amount:
        return 0
    if not 0 <= family['money'] + amount <= 2**63 - 1:
        raise SocialError('帮派资金溢出')
    owned = social['owned_family']
    if owned is not None:
        owned['money'] += amount
    else:
        key = f"{family['id']:016x}"
        funds = social['family_funds']
        funds[key] = funds.get(key, 0) + amount
    return amount


class NativeSocial:
    def __init__(self, mall, role, emit, *, team_registry=None):
        self.mall, self.role, self.emit = mall, role, emit
        self.actor = role['actor_id']
        self.root = mall.store.path.parent
        self.team_registry = team_registry
        self.lock = social_lock(self.root)
        self.auto_research_maintenance_checked = None
        self.tour_checked = None
        self.drunk_guild_checked = {}
        self.xiaoye_guild_checked = {}
        self.xiaoye_mail_checked = None
        self.league_mail_checked = set()

    def _owner(self, actor):
        if actor != self.actor:
            raise SocialError('不能修改其他角色的成员身份')

    def _current_save(self):
        from native_purchase_store import PurchaseError

        try:
            self.mall.store.assert_current_save()
        except PurchaseError as error:
            raise SocialError(str(error)) from error

    def recover_combat_achievements(self):
        from native_purchase_store import _read_purchase_bytes, purchase_save_guard

        store = self.mall.store
        actor_key = str(store.actor)
        kills = Counter()
        with purchase_save_guard:
            store.assert_current_save()
            for role in load_roles(self.root / 'offline_roles.json') or ():
                victim = role['actor_id']
                if victim == store.actor:
                    continue
                try:
                    raw = _read_purchase_bytes(_path(self.root, victim))
                    doc = _decode_document(raw, victim, allow_inventory_save=True)
                    progress = _social_progress(doc, victim)
                except (OSError, ValueError) as error:
                    self.emit('achievement_manor_history_source_rejected', actor=store.actor,
                              victim=victim, reason=str(error))
                    continue
                for row in progress['manor_combat'].values():
                    count = row.get('killers', {}).get(actor_key, 0)
                    if count:
                        kills[manor_battle.KILL_ACHIEVEMENT_EVENTS[row.get('raid', False)]] += count
            store.recover_duel_victories(manor_kill_counts=kills)

    def membership(self, actor):
        with self.lock:
            progress = self.mall.store.state.social if actor == self.actor else _read(self.root, actor)
            family_id = progress['family_id']
            if not family_id and progress['applications']:
                family = self.family_for(actor)
                family_id = family['id'] if family is not None else 0
            return dict(alliance_id=progress['alliance_id'], family_id=family_id, divination=progress['divination'])

    def brewing_rotation(self, family, week, now_ms):
        from family_brewing_state import rotation
        with self.lock:
            progress, _ = _world(self.root, current_role=self.role, current_social=self.mall.store.state.social)
            return rotation(family, week, now_ms, (social['brewing'] for social in progress.values()))

    def wine_scores(self, family, *, current_social=None):
        key = f'{family:016x}'
        with self.lock:
            if current_social is None:
                current_social = self.mall.store.state.social
            progress, _ = _world(self.root, current_role=self.role, current_social=current_social)
            return {actor: score for actor, social in progress.items() if (score := social['wine_scores'].get(key, 0))}

    def donation_today(self):
        store = self.mall.store
        return family_donation.today(store.state.social['donation'], store.wall_clock())

    def manage_family_crop(self, guild, home, mid, args, position, rating, token):
        from dataclasses import replace
        from achievement_events import record
        from native_purchase_store import MAX_MONEY, Offer, PurchaseStore, commit_family_saves, purchase_save_guard
        import family_wish as wish

        store = self.mall.store
        care_event = farm.CARE_REQUESTS.get(mid)
        helping = mid == farm.HARVEST_REQ and args[0] == 1
        stealing = mid == farm.STEAL_REQ
        blessing = mid == wish.BLESS_REQ
        wishing = mid == wish.WISH_REQ
        if care_event:
            action = farm.HELP_CARE_ACTION if args[0] else farm.CARE_ACTION
        elif blessing or wishing:
            action = wish.BLESS_ACTION if blessing else wish.WISH_ACTION
        else:
            action = farm.HELP_HARVEST_ACTION if helping else farm.ACTIONS[mid]
        with self.lock, purchase_save_guard:
            self._current_save()
            now = int(store.wall_clock())
            family = self.farm_family(guild, home)
            if family is None:
                raise SocialError('当前角色无权访问此驻地的作物。')
            if self.role['level'] < 31 or rating < 1000:
                raise SocialError('操作此类作物需要达到31级和1000战力。')
            self.settle_wish_tree(family, now)
            recorded = family.get(farm.LEDGER, {})
            crops = farm.active_crops(family, now)
            if mid in (farm.PLANT_REQ, farm.REMOVE_REQ):
                if home != guild:
                    raise SocialError('请在本帮驻地播种或移除作物。')
                land, belonger, plot, slot = args[:4]
                if (belonger != farm.FAMILY or slot not in (0, 1)
                        or plot not in farm.open_plots(family) or land != farm.farm_rid(guild, plot)):
                    raise SocialError('当前地块或种植位置不可用。')
                if mid == farm.PLANT_REQ and farm.plots()[plot][0] == wish.KIND:
                    action = wish.PLANT_ACTION
                rid = f'{(farm.crop_rid(token) if mid == farm.PLANT_REQ else args[4]):016x}'
                crop = crops.get(rid)
            else:
                native_rid, seed, belonger = args[-3:]
                rid = f'{native_rid:016x}'
                crop = crops.get(rid)
                if belonger != farm.FAMILY or crop is None or crop['seed'] != seed:
                    raise SocialError('当前驻地没有此作物。')
                own = crop['owner'] == self.actor
                if blessing or wishing:
                    if seed != wish.SEED:
                        raise SocialError('该作物不是帮派许愿树。')
                elif seed == wish.SEED:
                    raise SocialError('帮派许愿树只能祝福和许愿。')
                elif stealing:
                    if own or home == guild:
                        raise SocialError('帮众的作物可协助采集。')
                elif args[0] != int(not own):
                    raise SocialError('作物操作请求和归属不符。')
                if helping and (home != guild or not any(member['id'] == crop['owner'] for member in family['members'])):
                    raise SocialError('只能协助当前帮众采集作物。')
                plot = crop['plot']
            x, y = farm.plots()[plot][4:6]
            if (x - position['x'])**2 + (y - position['y'])**2 > farm.INTERACTION_RANGE**2:
                raise SocialError('请靠近农田后操作。')
            social = store.state.social
            previous = social['operations'].get(token)
            if previous is not None:
                if previous['action'] != action or previous['family_id'] != guild:
                    raise SocialError('该作物操作已处理。')
                if mid != farm.REMOVE_REQ and crop is None:
                    raise SocialError('该作物已移除。')
                packets = [self.mall.money()] if care_event or blessing else self.mall.snapshot_packets()
                return rid, None if mid == farm.REMOVE_REQ else crop, now, packets
            if len(social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满。')

            leader = family['leader']
            holder = store if leader == self.actor else PurchaseStore(
                _path(self.root, leader), leader, store.policies, wall_clock=store.wall_clock, mono_clock=store.mono_clock)
            owner_state = copy.deepcopy(holder.state)
            player_state = owner_state if holder is store else copy.deepcopy(store.state)
            changes = {leader: (holder, owner_state), self.actor: (store, player_state)}
            if mid == farm.PLANT_REQ:
                if any((crop['plot'], crop['slot']) == (plot, slot) for crop in crops.values()):
                    raise SocialError('该位置已有作物。')
                if sum(crop['owner'] == self.actor for crop in crops.values()) >= farm.LIST_LIMIT:
                    raise SocialError('已达到个人驻地作物上限。')
            if mid == farm.REMOVE_REQ and (crop is None or crop['owner'] != self.actor
                                          or (crop['plot'], crop['slot']) != (plot, slot)):
                raise SocialError('只能移除自己在本帮驻地种植的作物。')
            if mid in (farm.PLANT_REQ, farm.REMOVE_REQ):
                bag, bag_slot = args[-2:]
                selected = next(((idx, item) for idx, item in enumerate(player_state.items)
                                 if type(item) is NormalItem and item.container == bag == 2
                                 and item.position == bag_slot and item.subtype == 0), None)
                if selected is None:
                    raise SocialError('背包指定格没有可用的道具。')
                idx, item = selected
                if mid == farm.PLANT_REQ:
                    seed = item.template_id
                    kind = farm.plots()[plot][0]
                    if farm.seed_kind(seed) != kind:
                        raise SocialError('该种子与地块类型不符。')
                    if seed == wish.SEED:
                        if any(crop['seed'] == wish.SEED for crop in crops.values()):
                            raise SocialError('驻地已有帮派许愿树。')
                        if wish.reached_group_limit(social['operations'], action, now):
                            raise SocialError('本周期的帮派许愿树种植次数已用完。')
                    elif any(crop['owner'] == self.actor and farm.seed_kind(crop['seed']) == kind for crop in crops.values()):
                        raise SocialError('驻地中每种地块类型只能同时种植一株作物。')
                    crop = dict(seed=seed, owner=self.actor, plot=plot, slot=slot, planted=now, gathered=0)
                    if seed == wish.SEED:
                        crop['wish'] = dict(blessed={}, wished=[])
                    crops[rid] = crop
                else:
                    if crop['seed'] == wish.SEED:
                        raise SocialError('帮派许愿树将在许愿期结束后自动清地。')
                    if item.template_id != farm.SHOVEL:
                        raise SocialError('移除作物需要铁铲。')
                    del crops[rid]
                    crop = None
                if item.count == 1:
                    del player_state.items[idx]
                else:
                    player_state.items[idx] = replace(item, count=item.count - 1)
            elif blessing or wishing:
                _, _, event = wish.stage(crop, now)
                state = crop['wish']
                actor_key = f'{self.actor:016x}'
                if blessing:
                    if event != wish.BLESS or actor_key in state['blessed']:
                        raise SocialError('当前无法重复祝福或许愿树已进入许愿期。')
                    if home != guild and wish.BLESS_LIMIT - len(state['blessed']) <= wish.RESERVED:
                        raise SocialError('当前祝福名额仅向本帮成员开放。')
                    if wish.reached_group_limit(social['operations'], action, now):
                        raise SocialError('本周期的帮派许愿树祝福次数已用完。')
                    balance = player_state.wallets.get('tiankui', 0) + wish.BLESS_COINS
                    if balance > MAX_MONEY:
                        raise SocialError('天魁币余额已满。')
                    player_state.wallets['tiankui'] = balance
                    state = dict(state, blessed={**state['blessed'], actor_key: now})
                else:
                    if (event != wish.WISH or actor_key not in state['blessed'] or actor_key in state['wished']
                            or len(state['wished']) >= wish.WISH_LIMIT):
                        raise SocialError('请在许愿期为已祝福的许愿树许愿一次。')
                    color = wish.color(crop)
                    reward = (40303 if own else 40306) + color
                    store._deliver(player_state, Offer(f'family-wish.{reward}', wish.WISH_ITEM, color+1, 'points', 0), 1)
                    state = dict(state, wished=[*state['wished'], actor_key])
                crop = dict(crop, wish=state)
                crops[rid] = crop
            elif care_event:
                _, active = farm.care_state(rid, crop, now)
                if active is None or active[1] != care_event:
                    raise SocialError('此作物当前无需该项照料。')
                if not own and farm.help_count(social['operations'], action, day_start(now), now) >= farm.HELP_CARE_LIMIT:
                    raise SocialError('今日协助照料的次数已用完。')
                balance = player_state.wallets.get('bound_silver', 0) + farm.CARE_REWARD
                if balance > MAX_MONEY:
                    raise SocialError('碎银余额已满。')
                player_state.wallets['bound_silver'] = balance
                crop = dict(crop, care=[*crop.get('care', ()), active[0]])
                crops[rid] = crop
                record(player_state, 208)
            else:
                health, _ = farm.care_state(rid, crop, now)
                color = farm.quality(health)
                if farm.stage(crop, now, color)[2] != farm.PICK:
                    raise SocialError('此作物当前无法采集。')
                if helping and farm.help_count(social['operations'], action, day_start(now), now) >= farm.HELP_HARVEST_LIMIT:
                    raise SocialError('今日协助采集的次数已用完。')
                if stealing:
                    if self.actor in crop.get('thieves', ()):
                        raise SocialError('同一角色只能私摘同一株作物一次。')
                    maximum = farm.GATHER_LIMITS[color]
                    if color == 0 or 2 * (maximum - crop['gathered']) <= maximum:
                        raise SocialError('此作物当前受系统保护。')
                reward, items = farm.harvest_reward(seed, color, helper=helping or stealing, stolen=stealing)
                for tid, count in items:
                    store._deliver(player_state, Offer(f'family-farm.{reward}', tid, count, 'points', 0), 1)
                crop = dict(crop, gathered=crop['gathered'] + 1)
                if helping:
                    crop['helpers'] = list(dict.fromkeys((*crop.get('helpers', ()), self.actor)))
                if stealing:
                    crop['thieves'] = [*crop.get('thieves', ()), self.actor]
                crops[rid] = crop
                if not stealing:
                    record(player_state, 209)
            if helping or stealing or (care_event and not own):
                recipient = crop['owner']
                if recipient not in changes:
                    recipient_store = PurchaseStore(_path(self.root, recipient), recipient, store.policies,
                        wall_clock=store.wall_clock, mono_clock=store.mono_clock)
                    changes[recipient] = (recipient_store, copy.deepcopy(recipient_store.state))
                mail_state = changes[recipient][1]
                mail_state.social[farm.MAIL] = farm.add_mail(mail_state.social[farm.MAIL], token, self.role['name'],
                    now, harvest=[seed, color] if helping or stealing else None, stolen=stealing)
            self._stage_crop_timeouts({key: row for key, row in recorded.items() if key not in crops}, now, changes)
            owner_state.social['owned_family'][farm.LEDGER] = crops
            player_state.social['operations'][token] = dict(action=action, family_id=guild, at=now)
            packets = [] if care_event or blessing else self.mall.snapshot_packets(player_state)
            saved = store.persisted_sha256
            try:
                commit_family_saves(self.root, list(changes.values()))
            except OSError:
                if store.persisted_sha256 == saved:
                    raise
            self.mall._restore()
            if care_event or blessing:
                packets.append(self.mall.money())
            self.emit('family_crop_saved', actor=self.actor, family=guild, mid=mid, crop=int(rid, 16))
            return rid, crop, now, packets

    def _stage_crop_timeouts(self, crops, now, changes):
        from native_purchase_store import PurchaseStore

        by_owner = {}
        for actor, event in farm.care_timeouts(crops, now):
            by_owner.setdefault(actor, []).append(event)
        store = self.mall.store
        for actor, events in by_owner.items():
            if actor in changes:
                social = changes[actor][1].social
                social[farm.MAIL] = farm.add_timeout_mail(social[farm.MAIL], events, now)
                continue
            path = _path(self.root, actor)
            if not path.is_file():
                continue
            holder = PurchaseStore(path, actor, store.policies, wall_clock=store.wall_clock, mono_clock=store.mono_clock)
            inbox = holder.state.social[farm.MAIL]
            updated = farm.add_timeout_mail(inbox, events, now)
            if updated is not inbox:
                proposed = copy.deepcopy(holder.state)
                proposed.social[farm.MAIL] = updated
                changes[actor] = (holder, proposed)

    def settle_wish_tree(self, family, now):
        from native_purchase_store import PurchaseStore, commit_family_saves, purchase_save_guard
        import family_wish as wish

        if family is None or not any(crop['seed'] == wish.SEED and now >= wish.expires_at(crop)
                                     for crop in family.get(farm.LEDGER, {}).values()):
            return False
        store = self.mall.store
        with self.lock, purchase_save_guard:
            actors, families = _world(self.root, current_role=self.role, current_social=store.state.social, now=now)
            guild = family['id']
            current = families.get(guild)
            if current is None:
                return False
            ended = [(rid, crop) for rid, crop in current.get(farm.LEDGER, {}).items()
                     if crop['seed'] == wish.SEED and now >= wish.expires_at(crop)]
            if not ended:
                return False
            (rid, crop), = ended
            leader = current['leader']
            holder = store if leader == self.actor else PurchaseStore(
                _path(self.root, leader), leader, store.policies, wall_clock=store.wall_clock, mono_clock=store.mono_clock)
            proposed = copy.deepcopy(holder.state)
            owned = proposed.social['owned_family']
            stock, _ = family_gift_depot.snapshot(actors, f'{guild:016x}', now)
            capacity = family_gift_depot.rules()['gift_limits'][str(wish.GIFT_TEMPLATE)][0] - stock.get(wish.GIFT_TEMPLATE, 0)
            boxes = min(capacity, wish.GIFT_COUNTS[wish.color(crop)])
            owned[wish.GIFT_TOTAL] = owned.get(wish.GIFT_TOTAL, 0) + boxes
            del owned[farm.LEDGER][rid]
            commit_family_saves(self.root, [(holder, proposed)])
            family[farm.LEDGER] = copy.deepcopy(owned[farm.LEDGER])
            family[wish.GIFT_TOTAL] = owned[wish.GIFT_TOTAL]
            return True

    def submit_resources(self, kind, position, request_key):
        from dataclasses import replace
        from native_items import NormalItem
        from native_purchase_store import MAX_MONEY, commit_family_saves, purchase_save_guard, transaction_lock
        from weekly_calendar_events import record as record_weekly

        mall = self.mall
        store = mall.store
        with self.lock, transaction_lock(store), purchase_save_guard:
            self._current_save()
            now = int(store.wall_clock())
            family, member, _ = self._activity_context(now=now)
            if family is None:
                raise SocialError('请先加入帮派，再上交资源。')
            guild = family['id']
            key = f'{guild:016x}'
            social = store.state.social
            previous = social['operations'].get(request_key)
            if previous is not None:
                if previous['action'] != resources.ACTION or previous['family_id'] != guild:
                    raise SocialError('该资源上交请求已在原帮派处理。')
                return mall.snapshot_packets(), family, _family_contribution(social, key)

            world = None
            if kind == resources.NPC_PERSONAL and any(item.template_id in manor_treasure.ITEMS for item in store.state.items):
                actors, families = _world(self.root, current_role=self.role, current_social=social)
                world, _ = self._settle_manor_bids(actors, families, now)
                family = families[guild]
                member = next(member for member in family['members'] if member['id'] == self.actor)
                social = store.state.social
            items = sorted((item for item in store.state.items
                            if type(item) is NormalItem and item.container == 2 and item.subtype == 0
                            and item.template_id in resources.ITEM_KINDS), key=lambda item: item.position)
            if kind == resources.BAG:
                items = [item for item in items if item.position == position]
                if not items:
                    raise SocialError('该背包位置没有可上交的帮派资源。')
            else:
                personal = kind == resources.NPC_PERSONAL
                items = [item for item in items if (item.template_id in resources.PERSONAL) == personal]
            day = day_start(now)
            week = week_start(now)
            proposed = copy.deepcopy(store.state)
            gem = manor_treasure.deposit(world, proposed, family, self.actor) if world is not None else False
            book = proposed.social['resource_donation']
            if book['day'] != day:
                book.update(day=day, spent=[0, 0])
            weekly = book['weeks'].setdefault(key, {})
            for old in tuple(weekly):
                if int(old) not in (week, week - 7 * DAY):
                    del weekly[old]
            credited = {}
            personal_items = contribution = 0
            for category, field, dkp_kind in ((resources.MONEY, 'money', family_dkp.MONEY),
                                              (resources.JADE, 'jade', family_dkp.JADE)):
                unit = resources.UNIT[category]
                limit, capacity, contribution_rate = resources.rules()[category]
                credited_unit = family_tech.scale_economy(family, 'money', unit) if category == resources.MONEY else unit
                remaining = min(limit - book['spent'][category - 1], (capacity - family[field]) // credited_unit)
                if remaining <= 0:
                    continue
                accepted = personal = 0
                for item in items:
                    if resources.ITEM_KINDS[item.template_id] != category:
                        continue
                    count = min(item.count, remaining - accepted)
                    proposed.items.remove(item)
                    if count < item.count:
                        proposed.items.append(replace(item, count=item.count - count))
                    if item.template_id in resources.PERSONAL:
                        personal += count
                    accepted += count
                    if accepted == remaining:
                        break
                if not accepted:
                    continue
                amount = accepted * unit
                book['spent'][category - 1] += accepted
                book['families'].setdefault(key, [0, 0])[category - 1] += amount
                weekly.setdefault(str(week), [0, 0])[category - 1] += amount
                credited_amount = amount
                if category == resources.MONEY:
                    credited_amount = _credit_to_family(proposed.social, family, amount)
                    family_health.record(proposed.social, guild, family_health.RESOURCE_DONATION, credited_amount, now)
                family_dkp.record(proposed.social, guild, dkp_kind, amount, now, family=family)
                credited[field] = credited_amount
                personal_items += personal
                contribution += int(personal * contribution_rate)

            if not credited and gem is not True:
                if gem:
                    raise SocialError(gem)
                raise SocialError('无可上交的道具、今日上交已达上限或帮派资源已满。')
            session = hashlib.sha256(mall.nonce.encode()).hexdigest()
            operations = {token: receipt for token, receipt in social['operations'].items()
                          if receipt['action'] != resources.ACTION or receipt['session'] == session}
            if len(operations) == 4096:
                raise SocialError('帮派操作记录已达上限。')
            total = _family_contribution(social, key) + contribution
            if total >= 2**31:
                raise SocialError('个人帮派贡献已达存档上限。')
            if contribution:
                contributions = proposed.social['item_contributions']
                contributions[key] = contributions.get(key, 0) + contribution
            if personal_items:
                reward = personal_items * resources.SILVER_PER_PERSONAL_ITEM
                silver = proposed.wallets.get('bound_silver', 0) + reward
                if silver > MAX_MONEY:
                    raise SocialError('碎银余额已满。')
                proposed.wallets['bound_silver'] = silver
                record_weekly(proposed, 4294, reward, self.role['level'], now)
            operations[request_key] = dict(action=resources.ACTION, family_id=guild, at=now, session=session)
            proposed.social['operations'] = operations
            packets = mall.snapshot_packets(proposed)
            if gem is True:
                saved = store.persisted_sha256
                try:
                    commit_family_saves(self.root, [(store, proposed)], manor_state=world)
                except OSError as error:
                    if store.persisted_sha256 == saved:
                        raise
                    self.emit('family_manor_treasure_journal_pending', actor=self.actor, reason=str(error))
            else:
                store._commit(proposed)
            mall._restore()
            for field, amount in credited.items():
                family[field] += amount
            member['resource_money'], member['resource_jade'] = resources.member_totals(book, key, week)
            member['contribution'] = total
            self.emit('family_resources_submitted', actor=self.actor, family=guild, resources=credited,
                      personal_items=personal_items)
            return packets, family, total

    def rebate_status(self):
        with self.lock:
            if rebate.active(self.mall.store.wall_clock()):
                family, _, actors = self._activity_context()
                if family is not None:
                    return rebate.status(actors, family)
            return 0, ()

    def claim_rebate(self, tier):
        from native_purchase_store import Offer, transaction_lock

        mall = self.mall
        store = mall.store
        with self.lock, transaction_lock(store):
            self._current_save()
            if not rebate.active(store.wall_clock()):
                raise SocialError('当前不在帮主返利活动期间。')
            if tier not in rebate.TIERS:
                raise SocialError('帮主返利档位不存在。')
            family, _, actors = self._activity_context()
            if family is None or family['leader'] != self.actor:
                raise SocialError('只有本帮帮主可以领取返利。')
            points, claimed = rebate.status(actors, family)
            if tier in claimed:
                raise SocialError('该档位的帮主返利已领取。')
            threshold, reward, level = rebate.TIERS[tier]
            if family['level'] < level or points < threshold:
                raise SocialError('帮派等级或成员点券贡献未达到该档位要求。')
            proposed = copy.deepcopy(store.state)
            for template, quantity, binding in rebate.packages()[reward]:
                offer = Offer(f'family.rebate.{tier}.{template}', template, quantity, 'points', 0, binding)
                store._deliver(proposed, offer, 1)
            book = proposed.social['owned_family'].setdefault(rebate.CLAIMS, {})
            book[rebate.SEASON] = sorted([*claimed, tier])
            packets = mall.snapshot_packets(proposed)
            store._commit(proposed)
            mall._restore()
        self.emit('family_rebate_claimed', actor=self.actor, family_id=family['id'], tier=tier)
        return packets

    def salary_claimed(self):
        store = self.mall.store
        return store.state.social['salary_day'] >= day_start(store.wall_clock())

    def _activity_context(self, *, now=None):
        progress = self.mall.store.state.social
        if not (progress['family_id'] or progress['applications']):
            return None, None, {}
        actors, families = _world(self.root, current_role=self.role, current_social=progress, now=now)
        for family in families.values():
            member = next((row for row in family['members'] if row['id'] == self.actor), None)
            if member is not None:
                return family, member, actors
        return None, None, actors

    def activity_statuses(self):
        from family_feitian import week_progress, window_ended

        with self.lock:
            family, _, actors = self._activity_context()
            now = int(self.mall.store.wall_clock())
            if family is None:
                return haihe.status(None, now), False, None, 0
            leader = actors[family['leader']]
            week = week_start(now)
            _, _, finished = week_progress(actors, family['id'], week)
            opened = leader['feitian']['open_week'] == week and not window_ended(finished, now)
            return haihe.status(leader['haihe'], now), opened, family, finished

    def set_family_duty(self, members, duty, request_key):
        from family_protocol import DUTY_LIMITS, DUTY_MEMBER, DUTY_NAMES
        from native_purchase_store import transaction_lock

        store = self.mall.store
        with self.lock, transaction_lock(store):
            self._current_save()
            social = store.state.social
            owned = social['owned_family']
            if owned is None:
                raise SocialError('只有帮主可以任免本帮职务。')
            guild = owned['id']
            actors, families = _world(self.root, current_role=self.role, current_social=social)
            family = families[guild]
            if not members:
                return family
            receipt = social['operations'].get(request_key)
            if receipt is not None:
                if receipt['action'] != 'duty' or receipt['family_id'] != guild:
                    raise SocialError('该职务任免请求已在原帮派处理。')
                return family
            roster = {row['id']: row for row in family['members']}
            targets = set(members)
            if self.actor in targets or not targets <= roster.keys():
                raise SocialError('只能任免本帮其他成员的职务。')
            if duty in DUTY_LIMITS:
                retained = sum(row['duty'] == duty for rid, row in roster.items() if rid not in targets)
                if retained + len(members) > DUTY_LIMITS[duty]:
                    raise SocialError(f'{DUTY_NAMES[duty]}最多可任命{DUTY_LIMITS[duty]}人。')
            if len(social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满。')
            duties = {f'{rid:016x}': social['family_duties'][f'{rid:016x}'] for rid, row in roster.items()
                      if rid not in targets and row['duty'] in DUTY_LIMITS}
            if duty != DUTY_MEMBER:
                duties.update({f'{rid:016x}': [duty, *_membership_key(actors[rid], guild, roster[rid]['joined_at'])]
                               for rid in members})
            proposed = copy.deepcopy(store.state)
            proposed.social['family_duties'] = duties
            proposed.social['operations'][request_key] = dict(action='duty', family_id=guild, at=int(store.wall_clock()))
            store._commit(proposed)
            for rid in members:
                roster[rid]['duty'] = duty
            return family

    def transfer_family_leadership(self, target, request_key):
        from native_purchase_store import PurchaseStore, commit_family_saves, purchase_save_guard

        store = self.mall.store
        with self.lock, purchase_save_guard:
            self._current_save()
            social = store.state.social
            receipt = social['operations'].get(request_key)
            if receipt is not None:
                if receipt['action'] != 'transfer' or receipt['target'] != target:
                    raise SocialError('该帮主移交请求已处理。')
                return self.family_for(self.actor)
            owned = social['owned_family']
            if owned is None:
                raise SocialError('只有帮主可以移交本帮。')
            guild = owned['id']
            actors, families = _world(self.root, current_role=self.role, current_social=social)
            family = families[guild]
            member = next((row for row in family['members'] if row['id'] == target), None)
            if target == self.actor or member is None:
                raise SocialError('只能将帮主移交给本帮其他成员。')
            if len(social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满。')
            successor = PurchaseStore(_path(self.root, target), target, store.policies,
                                      wall_clock=store.wall_clock, mono_clock=store.mono_clock)
            former_state, successor_state = copy.deepcopy(store.state), copy.deepcopy(successor.state)
            former, new = former_state.social, successor_state.social
            # Guild records are held by the current leader. Member ledgers stay with their actors.
            defaults = social_state.initial()
            for key in ('owned_family', 'reviews', 'family_economy', 'family_elites', 'family_commanders',
                        'family_duties', 'haihe', 'feitian', 'xiaoye_prior_open', 'xiaoye_focus', 'family_league',
                        'family_free_war', 'family_friendship', 'free_war_aid'):
                new[key], former[key] = former[key], defaults[key]
            for section, keys in (('commission', ('projects',)), ('warehouse', ('auth', 'reward_rates'))):
                for key in keys:
                    new[section][key], former[section][key] = former[section][key], defaults[section][key]
            summon = former['drunk_challenge']['summon']
            new['drunk_challenge']['summon'] = None
            if summon is not None and summon['family'] == guild:
                new['drunk_challenge']['summon'] = summon
                former['drunk_challenge']['summon'] = None
            new['owned_family']['leader'] = target
            new['family_duties'].pop(f'{target:016x}', None)
            new.update(family_id=guild, joined_at=member['joined_at'], applications=[])
            former['operations'][request_key] = dict(action='transfer', family_id=guild, target=target,
                                                     at=int(store.wall_clock()))
            changes = [(store, former_state), (successor, successor_state)]
            if family['union_id']:
                unions, _ = family_union.project(actors, families)
                holder, record, _ = unions[family['union_id']]
                keys = (f'{self.actor:016x}', f'{target:016x}')
                if any(key in record.get('governance', {}).get('duties', {}) for key in keys):
                    if holder == self.actor:
                        state = former
                    elif holder == target:
                        state = new
                    else:
                        peer = PurchaseStore(_path(self.root, holder), holder, store.policies,
                                             wall_clock=store.wall_clock, mono_clock=store.mono_clock)
                        proposal = copy.deepcopy(peer.state)
                        changes.append((peer, proposal))
                        state = proposal.social
                    duties = state['family_union']['owned'][f"{family['union_id']:016x}"]['governance']['duties']
                    for key in keys:
                        duties.pop(key, None)
            commit_family_saves(self.root, changes)
            self.emit('social_family_leadership_transferred', actor=self.actor, family_id=guild, target=target)
            return self.family_for(self.actor)

    def expel_family_members(self, targets, request_key):
        from family_protocol import KICK_DUTIES
        from native_purchase_store import PurchaseStore, commit_family_saves, purchase_save_guard

        store = self.mall.store
        with self.lock, purchase_save_guard:
            self._current_save()
            social = store.state.social
            family = self.family_for(self.actor)
            receipt = social['operations'].get(request_key)
            if receipt is not None:
                if receipt['action'] != 'expel':
                    raise SocialError('该逐出成员请求已处理。')
                return family, ()
            if family is None:
                raise SocialError('只有拥有逐出权限的帮派职务可以处理。')
            members = {member['id']: member for member in family['members']}
            if members[self.actor]['duty'] not in KICK_DUTIES:
                raise SocialError('只有拥有逐出权限的帮派职务可以处理。')
            if not set(targets) <= members.keys() - {self.actor, family['leader']}:
                raise SocialError('只能逐出本帮中除自己和帮主以外的成员。')
            if len(social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满。')
            guild, leader = family['id'], family['leader']
            now = int(store.wall_clock())
            operator_state = copy.deepcopy(store.state)
            operator_state.social['operations'][request_key] = dict(action='expel', family_id=guild, at=now)
            changes = [(store, operator_state)]
            if leader == self.actor:
                owner = operator_state.social
            else:
                owner_store = PurchaseStore(_path(self.root, leader), leader, store.policies,
                                            wall_clock=store.wall_clock, mono_clock=store.mono_clock)
                owner_state = copy.deepcopy(owner_store.state)
                owner = owner_state.social
                changes.append((owner_store, owner_state))
            departure = dict(action='expelled', family_id=guild, at=now, family_name=family['name'],
                             operator=self.actor, operator_name=self.role['name'])
            for actor in targets:
                target = PurchaseStore(_path(self.root, actor), actor, store.policies,
                                       wall_clock=store.wall_clock, mono_clock=store.mono_clock)
                proposed = copy.deepcopy(target.state)
                operations = proposed.social['operations']
                if len(operations) >= 4096:
                    raise SocialError('被逐出成员的帮派操作记录已满。')
                _remove_family_membership(proposed.social)
                operations[request_key] = departure
                changes.append((target, proposed))
                key = f'{actor:016x}'
                for field in ('reviews', 'family_duties', 'family_commanders', 'family_elites'):
                    owner[field].pop(key, None)
            commit_family_saves(self.root, changes)
            self.emit('social_family_members_expelled', actor=self.actor, family_id=guild, targets=targets)
            return self.family_for(self.actor), [(actor, departure) for actor in targets]

    def expulsion_notices(self, members, *, family=None):
        with self.lock:
            records = []
            for actor in members:
                social = self.mall.store.state.social if actor == self.actor else _read(self.root, actor)
                departure = _member_departure(social, family)
                if departure is not None and departure['action'] == 'expelled':
                    records.append((actor, departure))
            return records

    def set_family_commanders(self, members, request_key):
        from native_purchase_store import transaction_lock

        store = self.mall.store
        with self.lock, transaction_lock(store):
            self._current_save()
            social = store.state.social
            owned = social['owned_family']
            if owned is None:
                raise SocialError('只有帮主可以任免本帮指挥官。')
            guild = owned['id']
            actors, families = _world(self.root, current_role=self.role, current_social=social)
            family = families[guild]
            receipt = social['operations'].get(request_key)
            if receipt is not None:
                if receipt['action'] != 'commanders' or receipt['family_id'] != guild:
                    raise SocialError('该指挥官任免请求已在原帮派处理。')
                return family
            joined = {row['id']: row['joined_at'] for row in family['members']}
            if any(rid not in joined for rid in members):
                raise SocialError('指挥官名单只能包含本帮成员。')
            if len(social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满。')
            proposed = copy.deepcopy(store.state)
            proposed.social['family_commanders'] = {
                f'{rid:016x}': _membership_key(actors[rid], guild, joined[rid]) for rid in members}
            proposed.social['operations'][request_key] = dict(action='commanders', family_id=guild,
                                                               at=int(store.wall_clock()))
            store._commit(proposed)
            family['commanders'] = tuple(sorted(members))
            self.emit('social_family_commanders_set', actor=self.actor, family_id=guild, commanders=family['commanders'])
            return family

    def edit_family_elites(self, members, *, grant, request_key):
        from family_protocol import LOCAL_REJECT, MAX_ELITES
        from native_purchase_store import PurchaseStore, commit_family_saves, purchase_save_guard, transaction_lock

        store = self.mall.store
        with self.lock, transaction_lock(store), purchase_save_guard:
            self._current_save()
            social = store.state.social
            owned = social['owned_family']
            if owned is None:
                raise SocialError('只有拥有战队管理权限的帮主可以任免帮派精英。')
            family = self.family_for(self.actor)
            receipt = social['operations'].get(request_key)
            if receipt is not None:
                if receipt['family_id'] != owned['id']:
                    raise SocialError('该精英管理请求已在原帮派处理。')
                return receipt['results'], family
            joined = {row['id']: row['joined_at'] for row in family['members']}
            roster = {f'{rid:016x}': joined[rid] for rid in family['elites']}
            now = int(store.wall_clock())
            results = []
            for rid in members:
                key = f'{rid:016x}'
                if grant and key not in roster:
                    if rid not in joined or now - joined[rid] < 7*DAY or len(roster) >= MAX_ELITES:
                        results.append([rid, LOCAL_REJECT])
                        continue
                    roster[key] = joined[rid]
                if not grant:
                    roster.pop(key, None)
                results.append([rid, 0])
            if any(error == 0 for _, error in results):
                if len(social['operations']) >= 4096:
                    raise SocialError('帮派操作记录已满。')
                proposed = copy.deepcopy(store.state)
                proposed.social['family_elites'] = roster
                proposed.social['operations'][request_key] = dict(action='elite', family_id=owned['id'], at=now, results=results)
                changes = [(store, proposed)]
                removed = {f'{rid:016x}' for rid in family['elites']} - roster.keys()
                if removed and family['union_id']:
                    actors, families = _world(self.root, current_role=self.role, current_social=social)
                    unions, _ = family_union.project(actors, families)
                    union_id = family['union_id']
                    holder, record, _ = unions[union_id]
                    settings = record.get('governance')
                    if settings is not None:
                        elder_keys = {key for key in removed & settings['duties'].keys()
                                      if settings['duties'][key][3] == family_union.ELDER}
                        elite_keys = removed & settings['elites'].keys()
                        if elder_keys or elite_keys:
                            if holder == self.actor:
                                union_store = proposed
                            else:
                                peer = PurchaseStore(_path(self.root, holder), holder, store.policies,
                                                     wall_clock=store.wall_clock, mono_clock=store.mono_clock)
                                union_store = copy.deepcopy(peer.state)
                                changes.append((peer, union_store))
                            data = union_store.social['family_union']['owned'][f'{union_id:016x}']['governance']
                            for key in elder_keys:
                                del data['duties'][key]
                            for key in elite_keys:
                                del data['elites'][key]
                if len(changes) == 1:
                    store._commit(proposed)
                else:
                    commit_family_saves(self.root, changes)
                family['elites'] = tuple(sorted(int(rid, 16) for rid in roster))
            return results, family

    def _feitian_view(self, now):
        from family_feitian import week_progress, window_ended

        family, _, actors = self._activity_context()
        if family is None:
            return None, None, {}, None, actors
        week = week_start(now)
        record = actors[family['leader']]['feitian']
        instance, totals, finished = week_progress(actors, family['id'], week)
        ended = window_ended(finished, now)
        opening = (instance, record['opened_at']) if record['open_week'] == week and not ended else None
        return opening, instance if ended else None, totals, family, actors

    def feitian_entry_status(self):
        with self.lock:
            return self._feitian_view(int(self.mall.store.wall_clock()))[:2]

    def feitian_battle(self, scope, now):
        with self.lock:
            opening, _, totals, family, actors = self._feitian_view(now)
            return (totals, family, actors) if opening == scope else None

    def set_feitian_open(self, opened, request_key):
        from family_feitian import week_progress, window_ended
        from native_purchase_store import transaction_lock

        store = self.mall.store
        with self.lock, transaction_lock(store):
            self._current_save()
            social = store.state.social
            owned = social['owned_family']
            if owned is None:
                raise SocialError('只有帮主可以开启或暂停非天之境。')
            now = int(store.wall_clock())
            week = week_start(now)
            current = social['feitian']['open_week'] == week
            ranking = week if opened and not current else None
            actors, families = _world(self.root, current_role=self.role, current_social=social, ranking_week=ranking)
            _, _, finished = week_progress(actors, owned['id'], week)
            ended = window_ended(finished, now)
            current = current and not ended
            receipt = social['operations'].get(request_key)
            if receipt is not None:
                if receipt['family_id'] != owned['id']:
                    raise SocialError('该非天之境请求已在原帮派处理。')
                return current, False
            if opened and ended:
                raise SocialError('本帮本周已通关非天之境，活动已结束。')
            if opened and not current:
                family = families[owned['id']]
                if not 1 <= family.get('last_week_rank', 0) <= 24:
                    raise SocialError('上周帮派繁荣度排名前24名的帮派可以开启非天之境。')
            if len(social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满。')
            proposed = copy.deepcopy(store.state)
            activity = proposed.social['feitian']
            activity['open_week'] = week if opened else 0
            if opened and not current:
                activity['opened_at'] = max(now, activity['opened_at'] + 1)
            proposed.social['operations'][request_key] = dict(action='feitian', family_id=owned['id'], at=now)
            store._commit(proposed)
            self.emit('family_feitian_state_saved', actor=self.actor, family=owned['id'], opened=opened)
            return opened, opened != current

    def xiaoye_status(self, battle):
        with self.lock:
            now = int(self.mall.store.wall_clock())
            if xiaoye.stage(battle, now):
                family, joined, _, _, _, moon = self._xiaoye_world(battle, week_start(now), now)
                return now, family if joined else None, moon
            return now, None, {}

    def _xiaoye_world(self, battle, week, now):
        progress = self.mall.store.state.social
        actors, families, roles = _world(self.root, current_role=self.role, current_social=progress, include_roles=True)
        roles = {role['actor_id']: role for role in roles}
        moon = xiaoye.battle_moon_maps(actors, week, battle)
        family, joined = _xiaoye_participant(self.actor, battle, week, now, actors, families, roles, moon)
        return family, joined, actors, families, roles, moon

    def xiaoye_report(self, battle):
        with self.lock:
            progress = self.mall.store.state.social
            now = int(self.mall.store.wall_clock())
            week = xiaoye.report_week(battle, now)
            if battle == xiaoye.PRIOR and not (progress['family_id'] or progress['applications']):
                return xiaoye.BattleReport(now, week, None, False, {})
            family, joined, actors, families, roles, moon = self._xiaoye_world(battle, week, now)
            if family is None:
                return xiaoye.BattleReport(now, week, None, False, {}, moon)
            active = xiaoye.stage(battle, now)
            if active and not joined:
                return xiaoye.BattleReport(now, week, family, False, {}, moon)
            ranks = xiaoye.area_results(actors, families, roles, week, family['alliance'], now, battle=battle)
            if battle == xiaoye.FINAL and moon:
                routes = xiaoye.routes(battle)[0]
                ranks = {area: ranks[area] for mid in moon for area in routes[mid]['areas']}
            elif not active and not any(area.damage for area in ranks.values()):
                ranks = {}
            return xiaoye.BattleReport(now, week, family, joined, ranks, moon)

    def xiaoye_final_rank(self):
        with self.lock:
            store = self.mall.store
            now = int(store.wall_clock())
            actors, families, roles = _world(self.root, current_role=self.role, current_social=store.state.social,
                                             include_roles=True)
            return xiaoye.final_rank(actors, families, {r['actor_id']: r for r in roles}, now)

    def set_xiaoye_focus(self, battle, slots):
        from native_purchase_store import transaction_lock

        store = self.mall.store
        with self.lock, transaction_lock(store):
            self._current_save()
            family = store.state.social['owned_family']
            if family is None:
                raise SocialError('只有帮主可以设置枭野据点标记。')
            areas = [area for area in slots if area]
            allowed = xiaoye.battle_areas(battle, family['alliance'])
            if len(areas) != len(set(areas)) or not allowed.issuperset(areas):
                raise SocialError('请选择该战场中互不重复的有效据点。')
            if areas != store.state.social['xiaoye_focus']:
                proposed = copy.deepcopy(store.state)
                proposed.social['xiaoye_focus'] = areas
                store._commit(proposed)
            return tuple(areas)

    def xiaoye_battle(self, scope):
        snapshot = self.xiaoye_damage_snapshot(scope)
        return snapshot[2] if snapshot is not None else None

    def xiaoye_damage_snapshot(self, scope):
        map_id, week, guild = scope
        battle = xiaoye.battle_for_map(map_id)
        with self.lock:
            now = int(self.mall.store.wall_clock())
            if not xiaoye.in_combat(battle, week, now):
                return None
            family, joined, actors, families, _, moon = self._xiaoye_world(battle, week, now)
            if (not joined or family['id'] != guild
                    or battle == xiaoye.PRIOR and family['alliance'] != xiaoye.routes()[0][map_id]['alliance']
                    or battle == xiaoye.FINAL and map_id not in moon):
                return None
            return now, actors, xiaoye.damage_totals(actors, week, map_id), families

    def league_pvp_stats(self, instance):
        return self.league_battle(instance)[0]

    def league_battle(self, instance):
        return self.league_combat_state(instance)[0]

    def league_combat_state(self, instance):
        return self.league_snapshot(instance)[:2]

    def league_snapshot(self, instance):
        from family_league_shades import WAVES
        import family_league_siege as siege
        import family_league_towers as towers

        with self.lock:
            roles = load_roles(self.root / 'offline_roles.json') or []
            key = str(instance)
            records = {}
            damage = {}
            for role in roles:
                actor = role['actor_id']
                progress = self.mall.store.state.social if actor == self.actor else _read(self.root, actor)
                row = progress['league_hits'].get(key)
                if row is not None:
                    records[actor] = role['career'], row
                if key in progress['league_towers']:
                    damage[actor] = progress['league_towers'][key]
            stats = league.combat_stats(records)
            gongli = [0, 0]
            for _, row in records.values():
                gongli[row['side'] - 1] += row.get('gongli', 0)
            shade_winners = {}
            captured = 0
            for actor, rows in damage.items():
                for point, (_, _, defeated) in rows.items():
                    if defeated and (point in WAVES or point == siege.NEUTRAL):
                        shade_winners[point] = records[actor][1]['side']
                        if point == siege.NEUTRAL:
                            captured = defeated
                            stats[1][actor][7] += 10
            assault = siege.load(self.root, instance) if captured else None
            if assault is not None and (assault.side, assault.captured) != (shade_winners[siege.NEUTRAL], captured):
                raise ValueError('破城之影攻城存档与击败归属不符。')
            all_damage = damage.values() if assault is None else (*damage.values(), assault.damage)
            totals = towers.totals(all_damage)
            for actor, rows in damage.items():
                slots = stats[1][actor]
                for point, (hp, _, defeated) in rows.items():
                    honor = towers.HONOR[towers.TARGETS[point].kind]
                    if hp and honor and totals[point][2]:
                        slots[3 if defeated else 4] += 1
                        slots[7] += honor
            return (stats, totals, tuple(gongli)), shade_winners, assault

    def league_base_destroyed(self, instance):
        # 真人事务也会在玩家关系锁内复核。角色文件的原子替换提供只读快照。
        progress = (self.mall.store.state.social if role['actor_id'] == self.actor
                    else _read(self.root, role['actor_id'])
                    for role in load_roles(self.root / 'offline_roles.json') or [])
        return _league_base_destroyed(self.root, instance, progress)

    def league_status(self):
        with self.lock:
            store = self.mall.store
            now = int(store.wall_clock())
            season = league.season_at(now)
            if season is None:
                return False, False, False, 0
            actors, families = _world(self.root, current_role=self.role, current_social=store.state.social)
            family = next((f for f in families.values() if any(m['id'] == self.actor for m in f['members'])), None)
            key = str(season.id)
            registrations = {f['id']: actors[f['leader']]['family_league'].get(key, {}) for f in families.values()}
            record = registrations[family['id']] if family else {}
            full = sum(bool(row.get('applied_at')) for row in registrations.values()) >= league.MAX_APPLICATIONS
            return bool(record.get('applied_at')), full, now >= season.playoff_starts, record.get('tendency', 0)

    def league_draw(self):
        from career_profiles import load_profiles
        from native_growth_profile import compose_profile
        from native_items import EquipmentItem
        from native_purchase_store import PurchaseStore

        with self.lock:
            store = self.mall.store
            now = int(store.wall_clock())
            season = league.season_at(now)
            if season is None:
                return 0, (), None
            actors, families, roles = _world(self.root, current_role=self.role, current_social=store.state.social,
                                             include_roles=True)
            family = next((f for f in families.values() if any(m['id'] == self.actor for m in f['members'])), None)
            postseason = now >= season.playoff_starts
            cutoff = week_start(season.regular_ends)
            week = week_start(now) if postseason else week_start(min(now, season.regular_ends))
            if now < week + league.DRAW_OFFSET:
                week -= 7 * DAY
            if postseason and cutoff < week < season.playoff_starts:
                week = cutoff
            if week + league.DRAW_OFFSET < season.starts:
                return 0, (), None
            qualified = {row['id'] for group in self.league_playoff_groups(season) for row in group} if postseason else set()
            path = league_schedule.path_for(self.root, week)
            groups = league_schedule.load(path, season.id, week)
            if groups is None:
                if week != week_start(now) or not season.regular_week(now):
                    return 0, (), None
                self._current_save()
                roles_by_id = {role['actor_id']: role for role in roles}
                profiles = {}
                candidates = []
                for guild in families.values():
                    if guild['id'] in qualified:
                        continue
                    record = actors[guild['leader']]['family_league'].get(str(season.id))
                    if record is None or not 0 < record['applied_at'] < week + league.DRAW_OFFSET:
                        continue
                    powers = []
                    for member in guild['members']:
                        actor = member['id']
                        role = roles_by_id[actor]
                        if role['level'] not in profiles:
                            profiles[role['level']] = load_profiles(role['level'])
                        base = dict(profiles[role['level']][role['career']], _role_gender=member['sex'])
                        equipped = [EquipmentItem(row['template_id'], 0x7000000000001001 + i, row['position'],
                                                  row['durability'], container=1)
                                    for i, row in enumerate(base['equipment'])]
                        state = PurchaseStore(_path(self.root, actor), actor, store.policies,
                                              initial_equipped=equipped, wall_clock=store.wall_clock).state
                        powers.append(compose_profile(base, state, fashion_now=now)['_ratings']['gongli'])
                    candidates.append(dict(id=guild['id'], name=guild['name'], word=guild['word'], logo=guild['logo'],
                                           tendency=record['tendency'], top_power=sum(sorted(powers, reverse=True)[:80]),
                                           total_power=sum(powers), members=len(powers)))
                previous_week, previous_groups = self._league_previous_draw(season, week - 7 * DAY)
                if previous_groups:
                    table = league_schedule.standings(previous_groups, self.league_rounds(previous_week, previous_groups))
                    groups = league_schedule.next_groups(candidates, previous_groups, table)
                else:
                    groups = league_schedule.seed_groups(candidates)
                if not groups:
                    return 0, (), None
                league_schedule.save(path, season.id, week, groups)
            own = (next((group for group in groups if any(row['id'] == family['id'] for row in group['guilds'])), None)
                   if family is not None and family['id'] not in qualified else None)
            return week, groups, own

    def _league_previous_draw(self, season, week):
        while week >= week_start(season.starts):
            groups = league_schedule.load(league_schedule.path_for(self.root, week), season.id, week)
            if groups:
                return week, groups
            week -= 7 * DAY
        return 0, ()

    def league_playoff_groups(self, season):
        with self.lock:
            _, last = self._league_previous_draw(season, week_start(season.regular_ends))
            return playoffs.groups_from(last)

    def league_playoff_panel(self):
        now = int(self.mall.store.wall_clock())
        season = league.season_at(now)
        week = week_start(now)
        index = (week - season.playoff_starts) // (7 * DAY)
        with self.lock:
            guild = self.membership(self.actor)['family_id']
            groups = self.league_playoff_groups(season)
            schedules = [[] for _ in groups]
            qualified = any(row['id'] == guild for group in groups for row in group)
            for week_index in range(min(8, (season.ends - season.playoff_starts) // (7 * DAY) + 1)):
                start = season.playoff_starts + week_index * 7 * DAY
                weeks = [[] for _ in groups]
                for round_no, (_, _, _, ends, _) in enumerate(league.ROUND_WINDOWS, 1):
                    fixtures = [playoffs.fixtures(group, 2 * week_index + round_no - 1) for group in groups]
                    if not any(fixtures):
                        break
                    matches = (self._league_round_results(start, round_no, fixtures, playoff=True)
                               if now >= start + ends else
                               [tuple((*pair, 0, None) for pair in rows) for rows in fixtures])
                    for planned, rows in zip(weeks, matches, strict=True):
                        if rows:
                            planned.append(rows)
                for schedule, rounds in zip(schedules, weeks, strict=True):
                    if rounds:
                        schedule.append((week_index + 1, start, rounds))
            table = league_schedule.standings([dict(guilds=guilds) for guilds in groups],
                                              [[matches for _, _, rounds in weeks for matches in rounds]
                                               for weeks in schedules])
            return qualified, playoffs.build_sync(groups, schedules, table, qualified=qualified, week_index=index + 1, week=week)

    def league_rounds(self, week, groups):
        if not groups:
            return ()
        with self.lock:
            elapsed = int(self.mall.store.wall_clock()) - week
            if elapsed < league.FIRST_END:
                return ((),) * len(groups)
            first = self._league_round_results(week, 1, [league_schedule.first_pairs(group['guilds']) for group in groups])
            second_pairs = [league_schedule.second_pairs(matches) for matches in first]
            second = (self._league_round_results(week, 2, second_pairs) if elapsed >= league.SECOND_END
                      else [tuple((*pair, 0, None) for pair in matches) for matches in second_pairs])
            return tuple(zip(first, second, strict=True))

    def _league_round_results(self, week, round_no, fixtures, *, playoff=False):
        path = league_schedule.results_path(self.root, week, round_no, playoff=playoff)
        results = league_schedule.load_results(path, week, round_no, fixtures)
        if results is not None and all(row[3] is not None for matches in results for row in matches):
            return results

        if results is None:
            results = [tuple((*pair, None, None) for pair in group) for group in fixtures]
        settled = []
        for group in results:
            rows = []
            for blue, red, code, margin in group:
                if margin is None:
                    measured, margin = (league.battle_result(self.league_battle(
                        league.round_id(week, (blue, red), round_no, playoff=playoff)))
                                        if blue and red else (0, 0))
                    if code is None:
                        code = measured
                    if not league_schedule.valid_margin(code, margin):
                        raise ValueError('旧版天地风云联赛赛果与建筑净胜分不符。')
                rows.append((blue, red, code, margin))
            settled.append(tuple(rows))
        league_schedule.save_results(path, week, round_no, settled)
        return settled

    def enter_league_registration(self, *, tendency=None):
        from native_purchase_store import transaction_lock

        store = self.mall.store
        with self.lock, transaction_lock(store):
            self._current_save()
            social = store.state.social
            owned = social['owned_family']
            if owned is None:
                raise SocialError('只有帮主可以报名天地风云联赛或选择赛区。')
            now = int(store.wall_clock())
            season = league.season_at(now)
            if season is None:
                raise SocialError('天地风云联赛当前没有开放的赛季。')
            key = str(season.id)
            before = social['family_league'].get(key, dict(tendency=0, applied_at=0))
            if tendency is None and before['applied_at']:
                return before['tendency']
            if (tendency is None and not season.applying(now)
                    or tendency is not None and not season.selecting(now)):
                raise SocialError('当前不在天地风云联赛报名或赛区选择时间内。')
            if self.role['level'] < league.MIN_LEVEL:
                raise SocialError('帮主需要达到105级才可报名天地风云联赛。')
            if owned['level'] < league.MIN_GUILD_LEVEL or owned['health'] < league.MIN_HEALTH:
                raise SocialError('帮派需要达到6级和8000健康度才可报名天地风云联赛。')
            if tendency is None:
                _, full, _, _ = self.league_status()
                if full:
                    raise SocialError('天地风云联赛报名帮派已满。')
                after = dict(before, applied_at=now)
            else:
                after = dict(before, tendency=tendency)
            if after != before:
                proposed = copy.deepcopy(store.state)
                if after['applied_at'] or after['tendency']:
                    proposed.social['family_league'][key] = after
                else:
                    del proposed.social['family_league'][key]
                store._commit(proposed)
            return after['tendency']

    def _dkp_scope(self, actors, families):
        own = next((f for f in families.values() if any(m['id'] == self.actor for m in f['members'])), None)
        if own is None:
            return None, {}, False
        if own['union_id']:
            unions, _ = family_union.project(actors, families)
            _, record, group = unions[own['union_id']]
            _, _, _, admins = _union_roster(actors, record, group)
            return own, {f['id']: f for f in group}, self.actor == group[0]['leader'] or self.actor in admins
        duty = next(m['duty'] for m in own['members'] if m['id'] == self.actor)
        return own, {own['id']: own}, duty in family_dkp.ADMIN_DUTIES

    def dkp(self, *, actor=None, guild=None):
        with self.lock:
            store = self.mall.store
            now = int(store.wall_clock())
            actors, families = _world(self.root, current_role=self.role, current_social=store.state.social)
            own, scope, _ = self._dkp_scope(actors, families)
            if guild is not None:
                member_family = scope.get(guild)
            elif actor is not None:
                member_family = next((f for f in scope.values() if any(m['id'] == actor for m in f['members'])), None)
            else:
                member_family = own
            if member_family is None:
                return now, 0, {}
            members = [row['id'] for row in member_family['members'] if actor is None or row['id'] == actor]
            family = member_family['id']
            return now, family, family_dkp.records_for(actors, member_family, members, now)

    def dkp_rule_state(self, guild=0, *, union=False):
        store = self.mall.store
        with self.lock:
            now = int(store.wall_clock())
            social = store.state.social
            actors, families = _world(self.root, current_role=self.role, current_social=social)
            own, scope, _ = self._dkp_scope(actors, families)
            week = week_start(now)
            used = sum(row['action'] in (family_dkp.RULE_ACTION, family_dkp.UNION_RULE_ACTION) and week <= row['at'] <= now
                       for row in social['operations'].values())
            if union:
                if own is None or not guild or own['union_id'] != guild:
                    return None, used
                unions, _ = family_union.project(actors, families)
                return dict(unions[guild][1], id=guild), used
            return scope.get(guild) if guild else own, used

    def set_dkp_rules(self, guild, reason, changes, request_key, *, union=False):
        from native_purchase_store import PurchaseStore, commit_family_saves, purchase_save_guard, transaction_lock

        store = self.mall.store
        with self.lock, transaction_lock(store), purchase_save_guard:
            self._current_save()
            now = int(store.wall_clock())
            social = store.state.social
            actors, families = _world(self.root, current_role=self.role, current_social=social)
            own, scope, admin = self._dkp_scope(actors, families)
            if union:
                if not admin or not guild or own['union_id'] != guild:
                    raise SocialError('当前职位无权修改该联盟的DKP规则。')
                unions, _ = family_union.project(actors, families)
                holder, target, _ = unions[guild]
                action = family_dkp.UNION_RULE_ACTION
                balance = target.get('money', 0)
            else:
                if not admin or guild not in scope:
                    raise SocialError('当前职位无权修改该帮派的DKP规则。')
                target = scope[guild]
                holder, action, balance = target['leader'], family_dkp.RULE_ACTION, target['money']
            operations = social['operations']
            previous = operations.get(request_key)
            if previous is not None:
                if (previous['action'], previous['family_id']) != (action, guild):
                    raise SocialError('该DKP规则请求已处理。')
                return
            if not union and any(not end for _, end, _ in target.get('dkp_union_rates', ())):
                raise SocialError('本帮采用联盟统一计分规则，请在联盟面板修改。')
            if not reason.strip():
                raise SocialError('请填写DKP规则修改原因。')
            log = target.get(family_dkp.RULE_LOG, ())
            if log and now < log[-1][0]:
                raise SocialError('DKP规则修改时间早于上次记录。')
            if len(operations) >= 4096:
                raise SocialError('帮派操作记录已满。')
            week = week_start(now)
            used = sum(row['action'] in (family_dkp.RULE_ACTION, family_dkp.UNION_RULE_ACTION) and week <= row['at'] <= now
                       for row in operations.values())
            if used >= family_dkp.RULE_WEEK_LIMIT:
                raise SocialError('本周DKP规则修改次数已用完。')
            entries = [[index, old, score] for index, score in sorted(changes.items())
                       if score != (old := family_dkp.rule_score(target, index))]
            if not entries:
                raise SocialError('DKP计分规则没有变化。')
            if balance < family_dkp.RULE_COST:
                raise SocialError(f'{"联盟" if union else "帮派"}资金不足，无法修改DKP规则。')
            payer = store if holder == self.actor else PurchaseStore(
                _path(self.root, holder), holder, store.policies, wall_clock=store.wall_clock, mono_clock=store.mono_clock)
            payer_state = copy.deepcopy(payer.state)
            operator = payer_state if payer is store else copy.deepcopy(store.state)
            if union:
                updated = payer_state.social['family_union']['owned'][f'{guild:016x}']
                if family_dkp.UNION_RULE_PERIODS not in updated:
                    updated[family_dkp.UNION_RULE_PERIODS] = {f'{member:016x}': [[now, 0]] for member in updated['members']}
                updated['money'] -= family_dkp.RULE_COST
            else:
                updated = payer_state.social['owned_family']
                self._spend_family_resources(payer_state.social, target, family_dkp.RULE_COST, 0)
            updated.setdefault(family_dkp.RULE_LOG, []).append([now, self.actor, reason, entries])
            operator.social['operations'][request_key] = dict(action=action, family_id=guild, at=now)
            if payer is store:
                store._commit(operator)
            else:
                try:
                    saved = store.persisted_sha256
                    commit_family_saves(self.root, [(store, operator), (payer, payer_state)])
                except OSError:
                    if store.persisted_sha256 == saved:
                        raise

    def adjust_dkp(self, play, delta, reason, members, request_key, *, by_team=False):
        from native_purchase_store import PurchaseStore, commit_family_saves, purchase_save_guard, transaction_lock

        store = self.mall.store
        with self.lock, transaction_lock(store), purchase_save_guard:
            self._current_save()
            now = int(store.wall_clock())
            social = store.state.social
            actors, families = _world(self.root, current_role=self.role, current_social=social, now=now)
            family, scope, admin = self._dkp_scope(actors, families)
            if not admin:
                raise SocialError('当前帮派职位没有修改DKP的权限。')
            guild = family['id']
            roster = {row['id']: f['id'] for f in scope.values() for row in f['members']}
            operations = social['operations']
            previous = operations.get(request_key)
            if previous is not None:
                if previous['action'] != family_dkp.ADJUST_ACTION or previous['family_id'] != guild:
                    raise SocialError('该帮派DKP调整请求已在原帮派处理。')
                return
            if by_team:
                members = tuple(actor for actor in members if actor != self.actor and actor in roster)
                if not members:
                    raise SocialError('所选队伍已解散或没有可调整的成员。')
            elif not roster.keys() >= set(members):
                raise SocialError('只能修改本帮或本联盟成员的DKP。')
            if len(operations) >= 4096:
                raise SocialError('帮派操作记录已满。')
            records = {actor: rows for target in {roster[actor] for actor in members}
                       for actor, rows in family_dkp.records_for(
                           actors, scope[target], [member for member in members if roster[member] == target], now).items()}
            for actor in members:
                earned, spent = family_dkp.score_periods(records[actor][play], now)
                if earned[0] - spent[0] + delta < 0:
                    raise SocialError('所选成员的DKP余额不足，未调整任何成员。')
                if max(earned[0] + max(delta, 0), spent[0] - min(delta, 0)) > family_dkp.MAX_SCORE:
                    raise SocialError('所选成员的DKP账目超过上限。')
            operator = copy.deepcopy(store.state)
            operator.social['operations'][request_key] = dict(action=family_dkp.ADJUST_ACTION, family_id=guild, at=now)
            changes = [(store, operator)]
            for actor in members:
                if actor == self.actor:
                    draft = operator
                else:
                    peer = PurchaseStore(_path(self.root, actor), actor, store.policies,
                                         wall_clock=store.wall_clock, mono_clock=store.mono_clock)
                    draft = copy.deepcopy(peer.state)
                    changes.append((peer, draft))
                ledger = draft.social['family_dkp'].setdefault(f'{roster[actor]:016x}', dict(commissions=0, records=[]))
                ledger.setdefault('adjustments', []).append([now, play, delta, self.actor, reason])
            saved = store.persisted_sha256
            try:
                commit_family_saves(self.root, changes)
            except OSError:
                if store.persisted_sha256 == saved:
                    raise

    def xiaoye_population(self, alliance, present):
        if not present:
            return []
        with self.lock:
            _, families = _world(self.root, current_role=self.role, current_social=self.mall.store.state.social)
            rows = []
            for family in families.values():
                if alliance is not None and family['alliance'] != alliance:
                    continue
                count = sum(member['id'] in present for member in family['members'])
                if count:
                    rows.append((family['id'], family['name'], count, family['alliance']))
            return sorted(rows, key=lambda row: (-row[2], row[0]))

    def open_xiaoye_prior(self):
        from native_purchase_store import transaction_lock

        store = self.mall.store
        with self.lock, transaction_lock(store):
            self._current_save()
            family, member, _ = self._activity_context()
            if family is None or member['duty'] != 1:
                raise SocialError('只有帮主可以开启枭野争锋。')
            if self.role['level'] < xiaoye.MIN_LEVEL:
                raise SocialError('达到70级后可开启枭野争锋。')
            now = int(store.wall_clock())
            if not xiaoye.stage(xiaoye.PRIOR, now):
                raise SocialError('枭野争锋可在周三20:25至20:51前开启。')
            if xiaoye.prior_opened(store.state.social['xiaoye_prior_open'], now):
                return
            proposed = copy.deepcopy(store.state)
            proposed.social['xiaoye_prior_open'] = now
            store._commit(proposed)
            self.emit('family_xiaoye_prior_opened', actor=self.actor, family=family['id'], opened=now)

    def start_haihe(self, request):
        from native_purchase_store import transaction_lock

        store = self.mall.store
        with self.lock, transaction_lock(store):
            self._current_save()
            family, _, actors = self._activity_context()
            if family is None or family['leader'] != self.actor:
                raise SocialError('只有帮主可以开启血战海河洲。')
            previous = actors[self.actor]['haihe']
            now = int(store.wall_clock())
            if previous is not None and previous['request'] == request:
                return haihe.status(previous, now)
            rule = haihe.rules()['definition']
            if family['level'] < int(rule['iFamilyLevel']) or self.role['level'] < int(rule['iActorLevel']):
                raise SocialError('帮派或帮主等级未达到血战海河洲要求。')
            if not haihe.scheduled(now):
                raise SocialError('血战海河洲可于周六12:00至周日23:59开启。')
            if previous is not None and week_start(previous['opened']) == week_start(now):
                raise SocialError('本帮本周已经开启过血战海河洲。')
            proposed = copy.deepcopy(store.state)
            proposed.social['haihe'] = dict(opened=now, request=request, level=self.role['level'])
            store._commit(proposed)
            self.emit('family_haihe_opened', actor=self.actor, family=family['id'], opened=now)
            return True, now, 1

    def join_haihe(self):
        with self.lock:
            family, member, actors = self._activity_context()
            now = int(self.mall.store.wall_clock())
            if family is None:
                raise SocialError('请先加入帮派。')
            if self.role['level'] < int(haihe.rules()['definition']['iActorLevel']):
                raise SocialError('达到41级后可参加血战海河洲。')
            if now - member['joined_at'] < haihe.rules()['joined_days'] * DAY:
                raise SocialError('入帮满七天后可参加血战海河洲。')
            record = actors[family['leader']]['haihe']
            if not haihe.active(record, now):
                raise SocialError('本帮的血战海河洲当前未开放。')
            return family['id'], record['opened']

    def haihe_battle(self, instance):
        with self.lock:
            family, _, actors = self._activity_context()
            now = self.mall.store.wall_clock()
            if family is None:
                return None
            record = actors[family['leader']]['haihe']
            if not haihe.active(record, now) or haihe.instance_id(family['id'], record['opened']) != instance:
                return None
            key = f'{instance:016x}'
            return record['level'], haihe.damage_totals(actors, key)

    def record_instance_entry(self, proposed, *, gongli):
        scene = proposed.travel['instance']
        if 'manor_match' in scene:
            side = manor_battle.CombatSide.from_context(scene)
            record = manor_battle.record_entry(proposed.social, side)
            if side.raid:
                record.setdefault('reward_level', self.role['level'])
            return
        if 'league_match' in scene:
            side = league.CombatSide.from_context(scene, proposed.social['alliance_id'])
            league.participant(proposed.social, side, gongli=gongli, level=self.role['level'])
            return
        if (scene['plane_id'], scene['map_id']) != (haihe.PLANE, haihe.MAP):
            return
        rewards = proposed.social['haihe_rewards']
        key = f"{scene['id']:016x}"
        if key in rewards:
            return
        with self.lock:
            family, member, actors = self._activity_context()
            now = int(self.mall.store.wall_clock())
            if family is None:
                return
            record = actors[family['leader']]['haihe']
            if (not haihe.active(record, now) or haihe.instance_id(family['id'], record['opened']) != scene['id']
                    or now - member['joined_at'] < haihe.rules()['joined_days'] * DAY
                    or self.role['level'] < int(haihe.rules()['definition']['iActorLevel'])):
                return
            if key not in proposed.social['haihe_damage'] and haihe.cleared(record['level'], key, haihe.damage_totals(actors, key)):
                return
            gift = haihe.clear_gift(self.role['level'], family['level'])
            rewards[key] = dict(family=family['id'], opened=record['opened'], level=record['level'], gift=gift,
                                settled=0, read=0, claimed=False)

    def settle_haihe(self):
        from native_purchase_store import transaction_lock

        store = self.mall.store
        if not any(not row['settled'] for row in store.state.social['haihe_rewards'].values()):
            return []
        with self.lock, transaction_lock(store):
            self._current_save()
            current = store.state
            roles = load_roles(self.root / 'offline_roles.json') or []
            actors = {role['actor_id']: _read(self.root, role['actor_id'])
                      for role in roles if role['actor_id'] != self.actor}
            actors[self.actor] = current.social
            now = int(store.wall_clock())
            proposed = copy.deepcopy(current)
            records = proposed.social['haihe_rewards']
            settled = []
            for key, row in current.social['haihe_rewards'].items():
                if row['settled']:
                    continue
                if haihe.cleared(row['level'], key, haihe.damage_totals(actors, key)):
                    family_key = f"{row['family']:016x}"
                    if _family_contribution(proposed.social, family_key) + haihe.CLEAR_CONTRIBUTION > 2**31 - 1:
                        raise SocialError('个人帮派贡献已达存档上限。')
                    records[key]['settled'] = now
                    settled.append(family_key)
                elif now >= row['opened'] + haihe.DURATION:
                    del records[key]
            if proposed != current:
                store._commit(proposed)
            return [(_family_contribution(proposed.social, key), key) for key in dict.fromkeys(settled)]

    def commission_view(self):
        store = self.mall.store
        with self.lock:
            social = store.state.social
            actors, families = _world(self.root, current_role=self.role, current_social=social)
            family = families.get(social['family_id'])
            if family is None:
                return 0, {}, None
            day = day_start(store.wall_clock())
            projects = family_commission.status(actors, family, day)
            order = social['commission']['order']
            if order and (day_start(order[5]) != day or projects[order[1]][:2] != (order[2], 1)):
                order = None
            field = family_commission.active_field(social, store.wall_clock())
            if field:
                order = [field['family'], field['kind'], field['level'], field['row'], 0, field['at']]
            return family['id'], projects, order

    def _grant_commission(self, proposed, row, family, now, repeats):
        from native_purchase_store import Offer
        from family_salary_rewards import xiuwei_max
        from weekly_calendar_events import record
        from achievement_events import record as record_achievement
        from achievement_events import restore_family_events

        day = day_start(now)
        state = proposed.social['commission']
        count = state['count'] if state['day'] == day else 0
        bonus = family_commission.bonus(self.role['level'])
        bonus_count = min(repeats, max(0, bonus['iEffectTimesPerDay'] - count)) if bonus else 0
        units = repeats + (bonus['iEffectTimes'] - 1) * bonus_count if bonus else repeats
        xiuwei = proposed.wallets.get('xiuwei', 0) + row['iAddXiuwei'] * units
        if xiuwei > xiuwei_max(self.role['level']):
            raise SocialError('修为存储空间不足。')
        proposed.wallets['xiuwei'] = xiuwei
        awards = [[template, quantity * bonus_count] for template, quantity in row['bonus_items']] if bonus_count else []
        store = self.mall.store
        for template, quantity in awards:
            offer = Offer(f'family.commission.{template}', template, quantity, 'points', 0, 1)
            store._offer(offer)
            store._deliver(proposed, offer, 1)
        for stat in family_commission.WEEKLY_STATS:
            record(proposed, stat, repeats, self.role['level'], day)
        family_dkp.record(proposed.social, family['id'], family_dkp.COMMISSION, repeats, now, family=family)
        state.update(day=day, count=count + repeats)
        restore_family_events(proposed, self.mall.store.state.social)
        record_achievement(proposed, 157, amount=repeats)
        return units, awards

    def advance_field_commission(self, field, point):
        from native_purchase_store import transaction_lock

        store = self.mall.store
        with self.lock, transaction_lock(store):
            self._current_save()
            now = int(store.wall_clock())
            if family_commission.active_field(store.state.social, now) != field:
                raise SocialError('出行委任已变更或结束。')
            proposed = copy.deepcopy(store.state)
            state = proposed.social['commission']
            quest = family_commission.field_resources()['quests'][str(field['quest'])]
            completed = None
            if len(quest['targets']) == 1 or field['point']:
                row = family_commission.quests_by_id()[field['row']]
                actors, families = _world(self.root, current_role=self.role, current_social=store.state.social)
                family = families.get(store.state.social['family_id'])
                if family is None:
                    raise SocialError('加入帮派后才可参与内廷委任。')
                _, awards = self._grant_commission(proposed, row, family, now, 1)
                prizes = family_warehouse.draw_activity_rewards(proposed, actors, family,
                    family_warehouse.COMMISSION_ACTIVITY, 1, self.role['name'], now, store.policies)
                completed = awards, prizes
                state['field'] = None
            else:
                state['field']['point'] = point
            store._commit(proposed)
            return completed

    def commission_action(self, action, request, token):
        from native_purchase_store import PurchaseError, transaction_lock

        store = self.mall.store
        with self.lock, transaction_lock(store):
            self._current_save()
            social = store.state.social
            actors, families = _world(self.root, current_role=self.role, current_social=social)
            family = families.get(social['family_id'])
            if family is None:
                raise SocialError('加入帮派后才可参与内廷委任。')
            proposed = copy.deepcopy(store.state)
            state = proposed.social['commission']
            nonce = hashlib.sha256(self.mall.nonce.encode()).hexdigest()
            if state['session'] != nonce:
                state.update(session=nonce, receipts={})
            if token in state['receipts']:
                return state['receipts'][token], ()
            if len(state['receipts']) == 4096:
                raise SocialError('本次登录的帮派委任操作记录已满。')
            now = int(store.wall_clock())
            day = day_start(now)
            key = f"{family['id']:016x}"
            projects = family_commission.status(actors, family, day)
            order = state['order']
            valid_order = order and day_start(order[5]) == day and projects[order[1]][:2] == (order[2], 1)
            field = family_commission.active_field(social, now)
            awards = []
            prizes = ()
            if action in ('start', 'pause'):
                if family['leader'] != self.actor:
                    raise SocialError('当前只有帮主可管理建筑。')
                kind = str(request['kind'])
                if kind not in projects:
                    raise SocialError('该帮派建筑不可建造。')
                level, running, _, _ = projects[kind]
                family_commission.progress(state['projects'], projects, 0)
                if action == 'pause' and request['flag'] == 0:
                    if running != 1:
                        raise SocialError('该建筑当前未在施工。')
                    state['projects'][kind][1] = 2
                else:
                    if running == 1 or (action == 'pause' and running != 2):
                        raise SocialError('该建筑当前无法开始施工。')
                    capacity = family_economy.levels()[family['level']].parallel_buildings
                    if sum(row[1] == 1 for row in projects.values()) >= capacity:
                        raise SocialError('帮派同时施工的建筑数量已满。')
                    if running == 2:
                        state['projects'][kind][1] = 1
                    else:
                        maximum = family_commission.rules()['building_types'][kind]['maximum']
                        if level == maximum:
                            raise SocialError('该建筑已经满级。')
                        target = family_commission.profile(kind, level + 1)
                        if family['level'] < target['iFamilyLevel']:
                            raise SocialError('帮派等级不足。')
                        if target['iHaveManor']:
                            raise SocialError('该级建筑需要先取得地盘。')
                        prerequisite = target.get('uPreBuildingType', 0)
                        if prerequisite and projects[str(prerequisite)][0] < target['uPreBuildingLevel']:
                            raise SocialError('前置建筑等级不足。')
                        cost = target['iCostFamilyMoney']
                        if family['money'] < max(cost, target['iHaveFamilyMoney']):
                            raise SocialError('帮派资金不足。')
                        family_economy.debit(proposed.social, cost)
                        state['projects'][kind] = [level, 1, 0]
            elif action == 'cancel':
                if field and request['quest'] in (field['row'], field['quest']):
                    state['field'] = None
                elif order is not None and order[3] == request['quest']:
                    state['order'] = None
                else:
                    raise SocialError('该委任已结束。')
            else:
                kind, level = str(request['kind']), request['level']
                working = kind in projects and projects[kind][:2] == (level, 1)
                count = state['count'] if state['day'] == day else 0
                if action == 'accept':
                    if valid_order or field:
                        raise SocialError('请先完成或放弃已接取的委任。')
                    sequence = self.actor + day // DAY + count
                    if working:
                        candidates = family_commission.quests(self.role['level'], level)
                        if not candidates:
                            raise SocialError('当前等级暂无可接取的材料委任。')
                        quest = candidates[sequence % len(candidates)]
                        material = family_commission.rules()['recycle'][str(quest['iRecycleID'])]['items']
                        state.update(order=[family['id'], kind, level, quest['iQuestID'], material[sequence % len(material)], now],
                                     field=None)
                    else:
                        candidates = family_commission.field_options(self.role['level'], level)
                        if (kind != '0' and (kind not in projects or projects[kind][0] != level or projects[kind][1] == 1)
                                or not candidates):
                            raise SocialError('该建筑当前没有可接取的委任。')
                        row = candidates[sequence % len(candidates)]
                        qid = row['iAcceptQuestId']
                        if not qid:
                            group = [int(q) for q, quest in family_commission.field_resources()['quests'].items()
                                     if quest['group'] == row['iAcceptQuestGroupId']]
                            qid = group[sequence % len(group)]
                        state.update(order=None, field=dict(family=family['id'], kind=int(kind), level=level, row=row['iQuestID'],
                                                           quest=qid, at=now, point=0, token=token))
                else:
                    if not working or not valid_order or order[1:3] != [kind, level]:
                        raise SocialError('请先接取与当前建筑对应的委任。')
                    repeats = request['count'] or 1
                    quests_done = sum(job[2] for progress in actors.values()
                                      for job in progress['commission']['work'].get(key, {}).values() if job[1] == day)
                    building = family_commission.profile(kind, level + 1)
                    expiry = family_commission.profile(kind, level)['iNeedExp'] - projects[kind][2]
                    row = family_commission.quests_by_id()[order[3]]
                    if (quests_done + repeats > family_economy.levels()[family['level']].commission_limit
                            or projects[kind][3] + repeats > building['iQuestNum']
                            or (repeats - 1) * row['iAddBuildExp'] >= expiry):
                        raise SocialError('交付次数超过当前建筑剩余委任数量。')
                    try:
                        store._consume_exchange_items(proposed, order[4], row['iRecycleNum'] * repeats)
                    except PurchaseError as error:
                        raise SocialError('交付委任所需的制造材料不足。') from error
                    units, awards = self._grant_commission(proposed, row, family, now, repeats)
                    funds, jade = row['iExtraAddMoney'] * units, row['iExtraAddJade'] * units
                    funds = _credit_to_family(proposed.social, family, funds)
                    family_health.record(proposed.social, family['id'], family_health.COMMISSION, funds, now)
                    if family['jade'] + jade >= 2**31:
                        raise SocialError('帮派玉石已达存档上限。')
                    state['jade'][key] = state['jade'].get(key, 0) + jade
                    jobs = state['work'].setdefault(key, {})
                    job = jobs.setdefault(f'{kind}:{level}', [0, day, 0])
                    job[0] += row['iAddBuildExp'] * repeats
                    job[2] = (job[2] if job[1] == day else 0) + repeats
                    job[1] = day
                    state['order'] = None
                    prizes = family_warehouse.draw_activity_rewards(proposed, actors, family,
                        family_warehouse.COMMISSION_ACTIVITY, repeats, self.role['name'], now, store.policies)
            state['receipts'][token] = awards
            store._commit(proposed)
            self.emit('family_commission_saved', actor=self.actor, family=family['id'], action=action)
            return awards, prizes

    def health_data(self):
        store = self.mall.store
        with self.lock:
            actors, families = _world(self.root, current_role=self.role, current_social=store.state.social)
            family = next((row for row in families.values() if any(m['id'] == self.actor for m in row['members'])), None)
            if family is None:
                return 0, {}, 0, 0, 0
            today = family_health.income(actors, family['id'], day_start(store.wall_clock()))
            health = family['health']
            record = actors[family['leader']]['family_economy']
            last = record['last_health'] if record['day'] else health
            projected = family_health.change(health, today, family_economy.levels()[family['level']])
            return family['id'], today, projected, health, last

    def claim_salary(self):
        from achievement_events import record, restore_family_events
        from family_salary_rewards import salary, xiuwei_max
        from native_purchase_store import Offer, purchase_save_guard, transaction_lock

        store = self.mall.store
        with self.lock, transaction_lock(store), purchase_save_guard:
            self._current_save()
            family = self.family_for(self.actor)
            if family is None:
                raise SocialError('请加入帮派后领取帮派俸禄。')
            config = salary(self.role['level'])
            if 'nItemID3' not in config:
                raise SocialError('达到30级后可领取帮派俸禄。')
            now = int(store.wall_clock())
            day = day_start(now)
            if store.state.social['salary_day'] >= day:
                raise SocialError('今日已领取帮派俸禄。')
            funds = store.state.wallets.get('bound_silver', 0)
            cost = config['nCostMoney']
            if funds < cost:
                raise SocialError('领取帮派俸禄所需碎银不足。')
            treasure_reward = None
            if (self.root / family_manor.DISTRIBUTION_FILE).is_file():
                actors, families = _world(self.root, current_role=self.role, current_social=store.state.social)
                world, _ = self._settle_manor_bids(actors, families, now)
                family = families[family['id']]
                if any(guild == family['id'] and manor_treasure.at_site(world, site)[0] == manor_treasure.SALARY_KIND
                       and family_manor.owner_camp(site, family) for site, guild in world['owners'].items()):
                    treasure_reward = manor_treasure.SALARY_REWARD
            proposed = copy.deepcopy(store.state)
            if cost:
                proposed.wallets['bound_silver'] = funds - cost
            key = f"{family['id']:016x}"
            contribution = config['nSalaryCont']
            total = _family_contribution(proposed.social, key) + contribution
            if total >= 2**31:
                raise SocialError('个人帮派贡献已达存档上限。')
            received = proposed.social['salary_contributions']
            received[key] = received.get(key, 0) + contribution
            proposed.social['salary_day'] = day
            charm = config['nSalaryBeautyCharm']
            proposed.wallets['family_salary_charm'] = proposed.wallets.get('family_salary_charm', 0) + charm
            health = family_health.tier(family['health'])
            tier, rate = health['level'], Fraction(health['salary_rate'])
            xiuwei = None
            if tier >= config['nXiuweiHealthLevel']:
                xiuwei = proposed.wallets.get('xiuwei', 0) + int(config['nSalaryXiuwei'] * rate)
                if xiuwei > xiuwei_max(self.role['level']):
                    raise SocialError('修为存储空间不足，消耗后可领取帮派俸禄。')
                proposed.wallets['xiuwei'] = xiuwei
            if tier >= config['nFamilyMoneyHealthLevel']:
                _credit_to_family(proposed.social, family, int(config['llSalaryFamilyMoney'] * rate))
            if tier >= config['nFamilyJadeHealthLevel']:
                jade = int(config['nSalaryFamilyJade'] * rate)
                if family['jade'] + jade >= 2**31:
                    raise SocialError('帮派玉石已达存档上限。')
                credits = proposed.social['salary_jade']
                credits[key] = credits.get(key, 0) + jade
            awards = [(config['nItemID3'], config['nItemNum3'], config['nItemBand3']),
                      *((template, quantity, 1) for template, quantity in health['salary_items'])]
            if treasure_reward is not None:
                awards.append(treasure_reward)
            if tier >= config['nHealthRewardItemHealthLevel']:
                awards.append((config['nHealthRewardItemID'], config['nHealthRewardItemNum'], config['nHealthRewardItemBand']))
            for template, quantity, binding in awards:
                offer = Offer(f'family.salary.{template}', template, quantity, 'points', 0, binding)
                store._offer(offer)
                store._deliver(proposed, offer, 1)
            restore_family_events(proposed, store.state.social)
            record(proposed, 77)
            packets = self.mall.snapshot_packets(proposed)
            store._commit(proposed)
            self.emit('family_salary_saved', actor=self.actor, family=family['id'], tier=tier, contribution=contribution)
            return packets, total, charm, xiuwei

    def maintain_family(self, *, ensure_daily=False):
        from native_purchase_store import PurchaseStore, purchase_save_guard, read_purchase_save, transaction_lock

        try:
            tours = self.settle_family_tours()
        except (OSError, ValueError) as error:
            self.emit('family_tour_settlement_failed', actor=self.actor, reason=str(error))
            tours = None
        store = self.mall.store
        with self.lock, transaction_lock(store), purchase_save_guard:
            weekly_award = self.settle_drunk_guild() or tours
            self.settle_xiaoye_guild()
            if store.state.social['owned_family'] and store.state.social['owned_family'].get(farm.LEDGER):
                self.settle_wish_tree(store.state.social['owned_family'], int(store.wall_clock()))
            social = store.state.social
            owned = social['owned_family']
            now = int(store.wall_clock())
            day = day_start(now)
            guild = social['family_id']
            if owned is not None and day <= max(day_start(owned['created_at']), social['family_economy']['day']):
                return weekly_award
            if owned is None and (not guild or
                                  (not ensure_daily and self.auto_research_maintenance_checked == (guild, day))):
                return weekly_award
            week = week_start(day)
            actors, families = _world(self.root, current_role=self.role, current_social=social,
                                      ranking_week=week, now=day)
            family = families[guild]
            leader = family['leader']
            holder = store
            if owned is None:
                last_day = actors[leader]['family_economy']['day']
                if (day <= max(day_start(family['created_at']), last_day)
                        or not (ensure_daily or family.get('tech_auto', False))):
                    self.auto_research_maintenance_checked = (guild, day)
                    return weekly_award
                holder = PurchaseStore(_path(self.root, leader), leader, store.policies,
                                       wall_clock=store.wall_clock, mono_clock=store.mono_clock)
                owned = holder.state.social['owned_family']
            else:
                self._current_save()
            level = family_economy.levels()[owned['level']]
            proposed = copy.deepcopy(holder.state)
            updated = proposed.social['owned_family']
            maintenance = proposed.social['family_economy']
            if owned['created_at'] < week and maintenance['day'] < week:
                proposed.social['feitian']['last_prosperity'] = [week, owned['exp']]
            maintenance['day'] = day
            previous = family_health.income(actors, family['id'], day - DAY)
            maintenance['last_health'] = owned['health']
            updated['health'] += family_health.change(owned['health'], previous, level)
            projects = proposed.social['commission']['projects']
            construction = family_commission.status(actors, family, day) if projects else {}
            buildings = [family_commission.profile(kind, row[0]) for kind, row in construction.items() if row[0]]
            maintenance_money = level.maintenance_money + sum(row['iMaintainCostMoney'] for row in buildings)
            jade_rate = (100 + sum(row.get('iIncMaintainPercent', 0) for row in buildings)
                         + family_tech.economy_rate(family, 'maintenance_jade'))
            maintenance_jade = level.jade * jade_rate // 100
            building_exp = family_tech.scale_economy(family, 'building_exp', level.building_exp)
            tech_exp = family_tech.scale_economy(family, 'tech_exp', level.tech_exp)
            funded = family['money'] >= maintenance_money
            if funded:
                family_economy.debit(proposed.social, maintenance_money)
                family['money'] -= maintenance_money
                prosperity = level.active_exp + sum(row['iMaintainGetExp'] for row in buildings)
                updated['exp'] += family_tech.scale_economy(family, 'prosperity', prosperity)
                updated['jade'] += maintenance_jade
                maintenance['building_exp'] += building_exp
                maintenance['tech_exp'] += tech_exp
                if 'tech' in updated:
                    family_tech.advance(updated['tech'], tech_exp)
            else:
                updated['exp'] = max(0, updated['exp'] - level.maintenance_loss)
            if projects:
                family_commission.progress(projects, construction, building_exp if funded else 0)
            if max(updated['exp'], family['jade'] + (maintenance_jade if funded else 0),
                   maintenance['building_exp'], maintenance['tech_exp']) >= 2**31:
                raise SocialError('帮派维护资源已达存档上限。')
            if funded:
                family['jade'] += maintenance_jade
                if updated.get('tech_auto', False):
                    actors[leader] = proposed.social
                    construction = family_commission.status(actors, family, day)
                    raw = read_purchase_save(self.root / family_manor.DISTRIBUTION_FILE)
                    world = family_manor.decode_world(raw) if raw is not None else None
                    if world is not None:
                        manor_treasure.settle(world, family_manor.sites(), families, now)
                    limits = self._family_tech_limits(family, world, now)
                    costs = family_tech.fill_queue(updated['tech'], family, construction, *limits)
                    self._spend_family_resources(proposed.social, family, *costs)
            from native_career_motion_maintenance import commit as commit_maintenance
            commit_maintenance(self, holder, proposed)
            if holder is not store:
                self.auto_research_maintenance_checked = (guild, day)
            self.emit('family_maintained', actor=self.actor, family=family['id'], day=day, funded=funded)
            if 'tech' in updated:
                family['tech'] = updated['tech']
            if projects:
                actors[leader] = proposed.social
                family['construction'] = family_commission.status(actors, family, day)
            return dict(family, exp=updated['exp'], health=updated['health'])

    def family_tech_info(self, guild):
        with self.lock:
            if guild in (0, 2**64-1):
                return self.family_for(self.actor)
            return next((family for family in self.families() if family['id'] == guild), None)

    def _tour_draft(self, changes, actor):
        from native_purchase_store import PurchaseStore

        if actor not in changes:
            store = self.mall.store
            holder = store if actor == self.actor else PurchaseStore(
                _path(self.root, actor), actor, store.policies, wall_clock=store.wall_clock, mono_clock=store.mono_clock)
            changes[actor] = (holder, copy.deepcopy(holder.state))
        return changes[actor][1].social

    def _pay_family_tour(self, changes, payer, host, kind, price):
        payer_progress = self._tour_draft(changes, payer['leader'])
        owned = self._tour_draft(changes, host['leader'])['owned_family']
        if kind == family_tour.MONEY:
            if payer['money'] < price or max(owned['money'], host['money']) + price >= 2**63:
                return False
            self._spend_family_resources(payer_progress, payer, price, 0)
            owned['money'] += price
            host['money'] += price
        else:
            spent = payer_progress['family_economy'].get('jade_spent', 0)
            if payer['jade'] < price or max(owned['jade'], host['jade'], spent) + price >= 2**31:
                return False
            self._spend_family_resources(payer_progress, payer, 0, price)
            owned['jade'] += price
            host['jade'] += price
        return True

    def settle_family_tours(self):
        from native_purchase_store import commit_family_saves, purchase_save_guard

        store = self.mall.store
        with self.lock, purchase_save_guard:
            social = store.state.social
            guild = social['family_id']
            now = int(store.wall_clock())
            day = day_start(now)
            if not guild or self.tour_checked == (guild, day):
                return None
            _, families = _world(self.root, current_role=self.role, current_social=social, now=now)
            changes, pending, expired = {}, [], []
            for payer in families.values():
                for key, (kind, price, start, paid) in payer.get('tour', {}).get('visits', {}).items():
                    host = families.get(int(key, 16))
                    if (host is None or payer['alliance'] != host['alliance']
                            or paid < day and family_tour.blocks(host, payer)):
                        expired.append((payer['id'], key))
                        continue
                    end = start + family_tour.days()*DAY
                    pending.extend((due, payer['id'], host['id'], key, kind, price)
                                   for due in range(paid+DAY, min(day+DAY, end), DAY))
                    if end <= day:
                        expired.append((payer['id'], key))
            for due, payer_id, host_id, key, kind, price in sorted(pending):
                payer, host = families[payer_id], families[host_id]
                visits = self._tour_draft(changes, payer['leader'])['owned_family']['tour']['visits']
                if key not in visits:
                    continue
                if self._pay_family_tour(changes, payer, host, kind, price):
                    visits[key][3] = due
                else:
                    del visits[key]
            for payer_id, key in expired:
                payer = families[payer_id]
                visits = self._tour_draft(changes, payer['leader'])['owned_family']['tour']['visits']
                visits.pop(key, None)
            modified = [(holder, draft) for holder, draft in changes.values() if draft.social != holder.state.social]
            if modified:
                commit_family_saves(self.root, modified)
            self.tour_checked = (guild, day)
            if any(holder.actor == families[guild]['leader'] for holder, _ in modified):
                return self.family_for(self.actor)
            return None

    def family_tour_directory(self, alliance):
        with self.lock:
            self.settle_family_tours()
            families = self.families()
            own = next((family for family in families if any(member['id'] == self.actor for member in family['members'])), None)
            if own is None or alliance != own['alliance']:
                raise SocialError('只能查询本盟会开放游学的帮派。')
            return tuple(family for family in families if family_tour.accepts(family, own))[:family_tour.LIST_LIMIT]

    @staticmethod
    def _tour_black_list_candidate(own, candidate):
        return (candidate['id'] != own['id'] and candidate['alliance'] == own['alliance']
                and candidate['level'] >= free_war.rules()[0]['iTourBlackListFamilyLevel'])

    def family_tour_black_list(self):
        with self.lock:
            families = self.families()
            own, member = next(((family, member) for family in families for member in family['members']
                                if member['id'] == self.actor), (None, None))
            if member is None or member['duty'] not in family_tech.rules()['duties']:
                raise SocialError('当前帮派职务没有游学管理权限。')
            candidates = [family for family in families if self._tour_black_list_candidate(own, family)]
            return candidates[:512], own.get('tour', {}).get('blacklist', ())

    def manage_family_tour(self, mid, token, *, price=0, kind=0, reserved=0, targets=()):
        from native_purchase_store import commit_family_saves, purchase_save_guard

        store = self.mall.store
        with self.lock, purchase_save_guard:
            self.settle_family_tours()
            self._current_save()
            now = int(store.wall_clock())
            social = store.state.social
            _, families = _world(self.root, current_role=self.role, current_social=social, now=now)
            family, member = next(((guild, member) for guild in families.values() for member in guild['members']
                                   if member['id'] == self.actor), (None, None))
            if member is None or member['duty'] not in family_tech.rules()['duties']:
                raise SocialError('当前帮派职务没有游学管理权限。')
            guild = family['id']
            action = family_tour.ACTIONS[mid][0]
            host = families.get(targets[0]) if mid == family_tour.JOIN_REQ else None
            previous = social['operations'].get(token)
            if previous is not None:
                if previous['action'] != action or previous['family_id'] != guild:
                    raise SocialError('该帮派游学请求已处理。')
                return family, host
            if len(social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满。')
            changes = {}
            progress = self._tour_draft(changes, family['leader'])
            tour = progress['owned_family'].setdefault('tour', family_tour.initial())
            config, _ = free_war.rules()
            if mid == family_tour.SET_BLACK_LIST_REQ:
                if any(target not in families or not self._tour_black_list_candidate(family, families[target])
                       for target in targets):
                    raise SocialError('游学黑名单中有无效帮派。')
                tour['blacklist'] = sorted(targets)
            elif mid in (family_tour.OPEN_REQ, family_tour.PRICE_REQ, family_tour.STOP_REQ):
                if mid == family_tour.OPEN_REQ:
                    if tour['offer'] is not None or family['level'] < config['nOpenTourFamilyLevel']:
                        raise SocialError('当前帮派无法开放游学。')
                    cost = config['nOpenTourPower']
                else:
                    if tour['offer'] is None:
                        raise SocialError('本帮尚未开放游学。')
                    cost = config['nChngTourPricePower'] if mid == family_tour.PRICE_REQ else 0
                if cost:
                    ledger = progress['family_free_war']
                    day, power, _ = free_war.accounting(ledger, family['created_at'], now)
                    if power < cost or day < ledger['day']:
                        raise SocialError('帮派行动力不足或当前账期无效。')
                    ledger.update(day=day, power=power-cost)
                tour['offer'] = None if mid == family_tour.STOP_REQ else [kind, price]
            else:
                old = tour['visits']
                if mid == family_tour.JOIN_REQ:
                    key = f'{targets[0]:016x}'
                    if key in old:
                        raise SocialError('本帮已向该帮派游学。')
                    targets = tuple(int(key, 16) for key in old) + targets
                if len(targets) > family_tour.VISIT_LIMIT:
                    raise SocialError('本帮游学名额已满。')
                day = day_start(now)
                visits = {}
                for target in targets:
                    key = f'{target:016x}'
                    if key in old:
                        visits[key] = old[key]
                        continue
                    teacher = families.get(target)
                    if teacher is None or not family_tour.accepts(teacher, family):
                        raise SocialError('目标帮派当前不可游学。')
                    currency, amount = teacher['tour']['offer']
                    if not self._pay_family_tour(changes, family, teacher, currency, amount):
                        raise SocialError('帮派游学所需帮资或玉石不足，或对方账目已达上限。')
                    visits[key] = [currency, amount, day, day]
                tour['visits'] = visits
            player = self._tour_draft(changes, self.actor)
            player['operations'][token] = dict(action=action, family_id=guild, at=now)
            commit_family_saves(self.root, list(changes.values()))
            self.emit('family_tour_saved', actor=self.actor, family=guild, mid=mid)
            return self.family_for(self.actor), host

    @staticmethod
    def _family_tech_limits(family, world, now):
        estate, extra = None, False
        if world is not None:
            site = next((site for site, owner in world['owners'].items()
                         if owner == family['id'] and family_manor.owner_camp(site, family)), None)
            if site is not None:
                estate = manor_build.project(family_manor.sites()[site], family.get('manor'), now)
                extra = manor_treasure.at_site(world, site)[0] == family_tech.TREASURE_KIND
        return family_tech.limits(family_economy.levels()[family['level']].parallel_tech, estate, extra)

    @staticmethod
    def _spend_family_resources(progress, family, cost, jade):
        if cost:
            family_economy.debit(progress, cost)
            family['money'] -= cost
        if jade:
            economy = progress['family_economy']
            economy['jade_spent'] = economy.get('jade_spent', 0)+jade
            family['jade'] -= jade

    def manage_family_tech(self, mid, flag, token, tech=0):
        from native_purchase_store import PurchaseStore, commit_family_saves, purchase_save_guard

        store = self.mall.store
        with self.lock, purchase_save_guard:
            self._current_save()
            now = int(store.wall_clock())
            social = store.state.social
            actors, families = _world(self.root, current_role=self.role, current_social=social, now=now)
            family, member = next(((guild, member) for guild in families.values() for member in guild['members']
                                   if member['id'] == self.actor), (None, None))
            if member is None or member['duty'] not in family_tech.rules()['duties']:
                raise SocialError('当前帮派职务没有科技研究权限。')
            guild = family['id']
            action = family_tech.ACTIONS[mid]
            previous = social['operations'].get(token)
            if previous is not None:
                if previous['action'] != action or previous['family_id'] != guild:
                    raise SocialError('该帮派科技研究请求已经处理。')
                return family
            if len(social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满。')
            world = None
            disabling = mid == family_tech.AUTO_REQ and flag == 1
            if not disabling and (self.root / family_manor.DISTRIBUTION_FILE).is_file():
                world, _ = self._settle_manor_bids(actors, families, now)
            leader = family['leader']
            holder = store if leader == self.actor else PurchaseStore(
                _path(self.root, leader), leader, store.policies, wall_clock=store.wall_clock, mono_clock=store.mono_clock)
            leader_state = copy.deepcopy(holder.state)
            player_state = leader_state if holder is store else copy.deepcopy(store.state)
            progress = leader_state.social
            owned = progress['owned_family']
            if mid == family_tech.AUTO_REQ:
                owned['tech_auto'] = family['tech_auto'] = not disabling
            if not disabling:
                research = owned.setdefault('tech', {})
                construction = family_commission.status(actors, family, day_start(now))
                limits = self._family_tech_limits(family, world, now)
                if mid == family_tech.AUTO_REQ:
                    costs = family_tech.fill_queue(research, family, construction, *limits)
                else:
                    costs = family_tech.apply(research, mid, tech, flag, family, construction, *limits)
                self._spend_family_resources(progress, family, *costs)
                family['tech'] = research
            player_state.social['operations'][token] = dict(action=action, family_id=guild, at=now)
            changes = [(holder, leader_state)]
            if holder is not store:
                changes.append((store, player_state))
            commit_family_saves(self.root, changes)
            self.emit('family_tech_saved', actor=self.actor, family=guild, mid=mid, tech=tech, flag=flag)
            return family

    def upgrade_family(self, request_key):
        from native_purchase_store import transaction_lock

        store = self.mall.store
        with self.lock, transaction_lock(store):
            self._current_save()
            social = store.state.social
            owned = social['owned_family']
            if owned is None:
                raise SocialError('只有帮主可以升级帮派。')
            family = self.family_for(self.actor)
            receipt = social['operations'].get(request_key)
            if receipt is not None:
                if receipt['family_id'] != family['id']:
                    raise SocialError('该升级请求已在原帮派处理。')
                return family
            levels = family_economy.levels()
            if owned['level'] + 1 not in levels:
                raise SocialError('帮派已达到最高等级。')
            level = levels[owned['level']]
            if owned['exp'] < level.upgrade_exp:
                raise SocialError(f'升级需要{level.upgrade_exp}点活跃繁荣度。')
            if family['money'] < level.upgrade_money:
                raise SocialError(f'升级需要{level.upgrade_money // 10000}金帮派资金。')
            if len(social['operations']) == 4096:
                raise SocialError('帮派操作记录已达上限。')

            proposed = copy.deepcopy(store.state)
            family_economy.debit(proposed.social, level.upgrade_money)
            new_level = owned['level'] + 1
            proposed.social['owned_family']['level'] = new_level
            proposed.social['operations'][request_key] = dict(action='upgrade', family_id=family['id'],
                                                              at=int(store.wall_clock()))
            store._commit(proposed)
            self.emit('family_upgraded', actor=self.actor, family=family['id'], level=new_level)
            return dict(family, level=new_level, money=family['money'] - level.upgrade_money)

    def donate(self, amount, request_key):
        from native_purchase_store import transaction_lock

        store = self.mall.store
        with self.lock, transaction_lock(store):
            self._current_save()
            social = store.state.social
            family = self.family_for(self.actor)
            if family is None:
                raise SocialError('请先加入帮派，再捐献流通金。')
            key = f"{family['id']:016x}"
            now = int(store.wall_clock())
            today = family_donation.today(social['donation'], now)
            receipt = social['operations'].get(request_key)
            if receipt is not None:
                if receipt['family_id'] != family['id']:
                    raise SocialError('该捐献已在原帮派处理。')
                total = _family_contribution(social, key)
                return receipt['amount'], receipt['contribution'], today, total
            if amount < family_donation.MIN_DONATION:
                raise SocialError('单次捐献至少需要1金流通金。')
            if amount > family_donation.DAILY_LIMIT - today:
                raise SocialError('每天最多捐献2000金流通金。')
            silver = store.state.wallets.get('silver', 0)
            if amount > silver:
                raise SocialError('流通金不足。')
            session = hashlib.sha256(self.mall.nonce.encode()).hexdigest()
            # 请求凭据已绑定登录会话。换会话后旧捐献凭据无法再次匹配。
            operations = {key: row for key, row in social['operations'].items()
                          if row['action'] != 'donate' or row['session'] == session}
            if len(operations) == 4096:
                raise SocialError('帮派操作记录已达上限。')

            contribution = family_donation.contribution(today, amount)
            treasury = amount // 2
            if family['treasury'] + treasury > 2**63 - 1:
                raise SocialError('帮派激励金库资金溢出。')
            proposed = copy.deepcopy(store.state)
            proposed.wallets['silver'] = silver - amount
            credited = 3 * (amount - treasury)
            credited = _credit_to_family(proposed.social, family, credited)
            family_health.record(proposed.social, family['id'], family_health.DONATION, credited, now)
            donations = proposed.social['donation']
            donations.update(day=family_donation.day_start(now), spent=today + amount)
            row = donations['families'].setdefault(key, dict(amount=0, treasury=0, contribution=0))
            row['amount'] += amount
            row['treasury'] += treasury
            row['contribution'] += contribution
            total = _family_contribution(proposed.social, key)
            if row['amount'] > 2**63 - 1 or total > 2**31 - 1:
                raise SocialError('个人帮派捐献记录溢出。')
            operations[request_key] = dict(action='donate', family_id=family['id'], at=now,
                                           amount=amount, contribution=contribution, session=session)
            proposed.social['operations'] = operations
            store._commit(proposed)
            self.emit('family_donation_saved', actor=self.actor, family=family['id'], amount=amount,
                      contribution=contribution)
            return amount, contribution, donations['spent'], total

    @staticmethod
    def _drunk_encounter(actors, family):
        from family_drunk_state import token

        summon = actors[family['leader']]['drunk_challenge']['summon']
        if summon is None or summon['family'] != family['id']:
            return None, {}
        key = token(summon)
        damage = {}
        for actor, view in actors.items():
            progress = view['drunk_challenge']
            hp, dingli = progress['damage'].get(key, (0, 0))
            for visit in progress['visits'].values():
                if visit['encounter'] == key:
                    hp += visit['damage'][0]
                    dingli += visit['damage'][1]
            if hp or dingli:
                damage[actor] = (hp, dingli)
        return summon, damage

    def drunk_encounter(self, family):
        with self.lock:
            actors, families = _world(self.root, current_role=self.role, current_social=self.mall.store.state.social)
            info = families.get(family)
            return (None, {}) if info is None else self._drunk_encounter(actors, info)

    def drunk_party_progress(self, family, members):
        with self.lock:
            actors, families = _world(self.root, current_role=self.role, current_social=self.mall.store.state.social)
            info = families.get(family)
            if info is None or not set(members).issubset(member['id'] for member in info['members']):
                return None
            return tuple(actors[actor]['drunk_challenge'] for actor in members)

    def drunk_party_reserved(self, party, encounter, tokens):
        from family_drunk_state import pending_party, validate_travel_receipts, visit_encounter
        from travel_state import validate

        for actor, token in tokens.items():
            doc = _read_document(self.root, actor)
            if doc is None or doc['version'] < 85:
                return False
            travel = doc.get('travel')
            validate(travel, actor=actor, source_version=doc['version'])
            scene = travel.get('instance')
            if (pending_party(travel) != party or scene['admission'] != token
                    or scene['phase'] != 'loading' or visit_encounter(scene) != encounter):
                return False
            social = social_state.load(doc.get('social'), version=doc['version'])
            social_state.validate(social, actor=actor)
            if self.membership(actor)['family_id'] != scene['drunk_visit']['home']:
                return False
            validate_travel_receipts(social['drunk_challenge'], travel)
        return True

    def drunk_challenge_targets(self, own_family, now, selected=0):
        from family_drunk_state import open_encounter

        with self.lock:
            actors, families = _world(self.root, current_role=self.role, current_social=self.mall.store.state.social)
            own = families.get(own_family)
            if own is None or all(member['id'] != self.actor for member in own['members']):
                return None
            candidates = []
            for family_id, info in sorted(families.items()):
                if family_id == own_family or selected and family_id != selected:
                    continue
                summon, damage = self._drunk_encounter(actors, info)
                if open_encounter(summon, damage, now):
                    candidates.append((family_id, info['level'], info['name']))
            return candidates[:200], families[selected]['name'] if selected in families else ''

    def drunk_damage_board(self, requested_family, now, visiting=None):
        from family_drunk_state import display_score, token

        with self.lock:
            actors, families, roles = _world(self.root, current_role=self.role,
                                             current_social=self.mall.store.state.social, include_roles=True)
            info = next((info for info in families.values()
                         if any(member['id'] == self.actor for member in info['members'])), None)
            if visiting is not None and requested_family == visiting['id']:
                info = families.get(requested_family)
            if info is None or requested_family not in (0, info['id']):
                return None
            family = info['id']
            summon = actors[info['leader']]['drunk_challenge']['summon']
            current_key = (token(summon) if summon is not None and summon['family'] == family
                           and summon['started'] <= now else '')
            prefix = f'{family:016x}.'
            rows = []
            outside = []
            visitor = None
            for role in roles:
                actor = role['actor_id']
                progress = actors[actor]['drunk_challenge']
                damage = {key: display_score(progress, key, hp, int(key[17:]), now)
                          for key, (hp, _) in progress['damage'].items() if key.startswith(prefix) and hp}
                best = max((score[1] for score in damage.values()), default=0)
                current, _, refreshed, started = damage.get(current_key, (0, 0, 0, 0))
                if current or best:
                    rows.append((actor, role['name'], current, best, refreshed, started))
                visits = [(visit, display_score(progress, key, visit['damage'][0], visit['at'], now))
                          for key, visit in progress['visits'].items()
                          if visit['at'] <= now and visit['encounter'].startswith(prefix)]
                best_pair = max(visits, key=lambda pair: (pair[1][1], -pair[0]['at']), default=None)
                best = best_pair[1][1] if best_pair else 0
                if best:
                    best_home = best_pair[0]['home']
                    home = families.get(best_home)
                    current, _, refreshed, started = max(
                        (pair for pair in visits if pair[0]['encounter'] == current_key),
                        key=lambda pair: pair[0]['at'], default=(None, (0, 0, 0, 0)))[1]
                    outside.append((actor, role['name'], best_home, home['name'] if home else '',
                                    current, best, refreshed, started))
                if visiting is not None and actor == self.actor and visiting['id'] == family:
                    key = visiting['admission']
                    visit = progress['visits'][key]
                    home = families.get(visit['home'])
                    current, _, refreshed, started = display_score(progress, key, visit['damage'][0], visit['at'], now)
                    visitor = (actor, role['name'], visit['home'], home['name'] if home else '',
                               current, best, refreshed, started)
            rows.sort(key=lambda row: (-row[3], row[0]))
            outside.sort(key=lambda row: (-row[5], row[0]))
            outside = outside[:3]
            return family, info['name'], rows[:185 - len(outside)], outside, visitor

    def drunk_weekly_ranks(self, weeks):
        from family_drunk_state import RANK_BOUNDS, best_rank_score

        with self.lock:
            actors, _ = _world(self.root, current_role=self.role, current_social=self.mall.store.state.social)
            result = {}
            for week in weeks:
                residents = {}
                outsiders = {}
                for actor, social in actors.items():
                    progress = social['drunk_challenge']
                    for key, windows in progress['rank_windows'].items():
                        score = best_rank_score(windows, week)
                        if not score:
                            continue
                        visit = progress['visits'].get(key)
                        family = int((visit['encounter'] if visit else key)[:16], 16)
                        board = (outsiders if visit else residents).setdefault(family, {})
                        board[actor] = max(board.get(actor, 0), score)
                ranks = []
                for family in residents.keys() | outsiders.keys():
                    scores = dict(residents.get(family, {}))
                    visitors = outsiders.get(family, {})
                    for actor in sorted(visitors, key=lambda actor: (-visitors[actor], actor))[:3]:
                        scores[actor] = max(scores.get(actor, 0), visitors[actor])
                    order = sorted(scores, key=lambda actor: (-scores[actor], actor))[:RANK_BOUNDS[-1]]
                    if self.actor in order:
                        ranks.append(order.index(self.actor) + 1)
                if ranks:
                    result[week] = min(ranks)
            return result

    def drunk_prizes(self, keys):
        with self.lock:
            actors, families = _world(self.root, current_role=self.role, current_social=self.mall.store.state.social)
            progress = {actor: row['drunk_challenge'] for actor, row in actors.items()}
            results = {}
            for key in keys:
                rows = [row['contributions'][key] for row in progress.values() if key in row['contributions']]
                if not rows:
                    continue
                tier, maximum, _ = rows[0]
                if any((t, hp) != (tier, maximum) for t, hp, _ in rows):
                    raise ValueError('醉侠挑战结算来源不一致')
                scores = {actor: hits for actor, row in progress.items() if (hits := row['damage'].get(key, (0, 0))[0])}
                visitors = [(visit, row['rank_windows'].get(token, ()))
                            for row in progress.values() for token, visit in row['visits'].items()
                            if visit['encounter'] == key]
                if sum(scores.values()) + sum(visit['damage'][0] for visit, _ in visitors) >= maximum:
                    order = sorted(scores, key=lambda actor: (-scores[actor], actor))
                    early = sum(early for _, _, early in rows) + sum(visit['early'] for visit, _ in visitors)
                    times = [window[1] for row in progress.values() for window in row['rank_windows'].get(key, ())]
                    times.extend(window[1] for _, windows in visitors for window in windows)
                    ended = max(times, default=int(key[17:]))
                    results[key] = (tier, early >= maximum, order, ended, families.get(int(key[:16], 16)))
            return results

    def settle_drunk_guild(self):
        from native_purchase_store import transaction_lock

        store = self.mall.store
        with self.lock, transaction_lock(store):
            social = store.state.social
            family_id = social['family_id']
            if not family_id:
                return None
            now = int(store.wall_clock())
            latest = week_start(now)
            if now < family_drunk_state.rank_cutoff(latest):
                latest -= 7 * DAY
            if latest <= self.drunk_guild_checked.get(family_id, 0):
                return None
            actors, families = _world(self.root, current_role=self.role, current_social=social,
                                      ranking_week=week_start(now))
            family = families[family_id]
            guild = f'{family_id:016x}'
            prefix = guild + '.'
            weeks = set()
            for actor in actors.values():
                progress = actor['drunk_challenge']
                for key, windows in progress['rank_windows'].items():
                    visit = progress['visits'].get(key)
                    encounter = visit['encounter'] if visit is not None else key
                    if encounter.startswith(prefix):
                        weeks.update(week_start(start) for start, _, _, eligible in windows if eligible)
            settled = family_gift_depot.weekly_awards(actors)
            pending = sorted(week for week in weeks if week <= latest and f'{prefix}{week}' not in settled)
            if not pending:
                self.drunk_guild_checked[family_id] = latest
                return family if f'{prefix}{latest}' in settled else None
            self._current_save()
            draft = copy.deepcopy(store.state)
            config = family_gift_depot.rules()
            tid = config['drunk_template']
            stock, _ = family_gift_depot.snapshot(actors, guild, now)
            capacity = config['gift_limits'][str(tid)][0] - stock.get(tid, 0)
            receipts = draft.social['gift_depot']['drunk_weeks']
            jade = family['jade']
            for week in pending:
                award = family_gift_depot.drunk_week_award(actors, family, week, capacity)
                receipts[f'{prefix}{week}'] = award
                capacity -= award['boxes']
                jade += award['jade']
            if jade >= 2**31:
                raise SocialError('醉侠帮派周奖玉石超出原生范围。')
            store._commit(draft)
            self.drunk_guild_checked[family_id] = latest
            self.emit('family_drunk_guild_awarded', actor=self.actor, family=family_id, weeks=pending)
            return dict(family, jade=jade)

    def settle_xiaoye_guild(self):
        from native_purchase_store import transaction_lock

        store = self.mall.store
        with self.lock, transaction_lock(store):
            social = store.state.social
            family_id = social['family_id']
            if not family_id:
                return
            now = int(store.wall_clock())
            latest = week_start(now)
            if now < latest + 2 * DAY + xiaoye.WINDOWS[xiaoye.PRIOR][2]:
                latest -= 7 * DAY
            if latest <= self.xiaoye_guild_checked.get(family_id, 0):
                return
            actors, families, roles = _world(self.root, current_role=self.role, current_social=social, include_roles=True)
            family = families[family_id]
            guild = f'{family_id:016x}'
            settled = family_gift_depot.xiaoye_awards(actors, guild)
            prior_areas = {str(area) for area in xiaoye.battle_areas(xiaoye.PRIOR, family['alliance'])}
            pending = set()
            for progress in actors.values():
                for period, by_guild in progress['xiaoye_damage'].items():
                    week = int(period)
                    if week <= latest and week not in settled and any(
                            hp for area, (hp, _) in by_guild.get(guild, {}).items() if area in prior_areas):
                        pending.add(week)
            if pending:
                self._current_save()
                draft = copy.deepcopy(store.state)
                receipts = draft.social['xiaoye_gifts']
                limits = family_gift_depot.rules()['gift_limits']
                stock, _ = family_gift_depot.snapshot(actors, guild, now)
                role_index = {role['actor_id']: role for role in roles}
                for week in sorted(pending):
                    areas = xiaoye.area_results(actors, families, role_index, week, family['alliance'], now)
                    counts = xiaoye.prior_gift_counts(areas, family_id)
                    if not any(counts.values()):
                        continue
                    for tid, count in counts.items():
                        item = int(tid)
                        counts[tid] = min(count, limits[tid][0] - stock.get(item, 0))
                        stock[item] = stock.get(item, 0) + counts[tid]
                    receipts[f'{guild}.{week}'] = counts
                if receipts != social['xiaoye_gifts']:
                    store._commit(draft)
            self.xiaoye_guild_checked[family_id] = latest

    def settle_xiaoye_mail(self, now):
        from native_purchase_store import transaction_lock
        from native_career_motion_maintenance import commit as commit_background

        store = self.mall.store
        periods = tuple(xiaoye_mail.latest_closed(battle, now) for battle in (xiaoye.PRIOR, xiaoye.FINAL))
        with self.lock, transaction_lock(store):
            social = store.state.social
            if not social['alliance_id'] or periods == self.xiaoye_mail_checked:
                return False
            actors, families, roles = _world(self.root, current_role=self.role, current_social=social, include_roles=True)
            rewards = xiaoye_mail.awards(actors, families, {role['actor_id']: role for role in roles},
                                        self.actor, now, periods[1])
            if rewards:
                store.assert_current_save()
                draft = copy.deepcopy(store.state)
                draft.social['xiaoye_rewards'].update(rewards)
                commit_background(self, store, draft)
            self.xiaoye_mail_checked = periods
            return bool(rewards)

    def settle_league_mail(self, now):
        from native_purchase_store import transaction_lock

        store = self.mall.store
        with self.lock, transaction_lock(store):
            social = store.state.social
            rewards, checked = {}, set()
            for instance, match in social['league_hits'].items():
                if instance in social['league_rewards'] or instance in self.league_mail_checked:
                    continue
                week = match['week']
                _, _, starts, ends, _ = league.ROUND_WINDOWS[match.get('round', 1) - 1]
                if not week + starts <= now < week + ends + league_rewards.EXPIRE_SECONDS:
                    continue
                if now < week + ends and match['pair'][1] and not self.league_base_destroyed(instance):
                    continue
                battle = self.league_battle(instance)
                sent = league_rewards.settled_at(match, battle[1])
                if not sent <= now < sent + league_rewards.EXPIRE_SECONDS:
                    continue
                code = league_rewards.outcome(self.actor, match, battle)
                if code is None:
                    checked.add(instance)
                    continue
                stage = self._league_reward_stage(match)
                if stage is not None:
                    rewards[instance] = dict(sent=sent, stage=stage, code=code, read_at=0, claimed=False,
                                             level=match.get('level', self.role['level']))
            if rewards:
                store.assert_current_save()
                draft = copy.deepcopy(store.state)
                draft.social['league_rewards'].update(rewards)
                store._commit(draft)
            self.league_mail_checked.update(checked)
            return bool(rewards)

    def settle_manor_raid_rewards(self, now):
        from achievement_events import record
        from native_purchase_store import purchase_save_guard, transaction_lock
        import renown_state

        store = self.mall.store
        with self.lock, transaction_lock(store), purchase_save_guard:
            records = [(key, row) for key, row in store.state.social['manor_combat'].items()
                       if row.get('raid') and not row.get('rewarded')
                       and row['day'] + manor_raid.FIGHT_START + manor_raid.ELITE_SECONDS <= now]
            if not records:
                return []
            store.assert_current_save()
            world = family_manor.world(self.root, {}, now)
            matches = world['raids']
            progress = None
            if any(key in matches and (matches[key]['closed'] and 'ranking' not in matches[key]
                       or not matches[key]['closed'] and (manor_raid.shortage_result(matches[key], now) is not None
                              or matches[key]['day'] + manor_raid.FIGHT_END <= now)) for key, _ in records):
                progress, families = _world(self.root, current_role=self.role, current_social=store.state.social)
                world, _ = self._settle_manor_bids(progress, families, now)
                matches = world['raids']

            draft = copy.deepcopy(store.state)
            results = []
            changed = False
            for key, row in records:
                match = matches.get(key)
                if match is None or not match['closed'] or match['pair'] != row['pair']:
                    continue
                ranked = match['ranking'] if 'ranking' in match else manor_raid.ranking(match, progress)
                place, honor = next(((place, honor) for place, (actor, side, _, honor, _) in enumerate(ranked, 1)
                                     if actor == self.actor and side == row['side']), (0, 0))
                fame, tokens, contribution = manor_raid.reward(row.get('reward_level', self.role['level']), place, honor,
                                                               row['side'] == match['winner'])
                draft.social['manor_combat'][key]['rewarded'] = True
                record(draft, 218, (1,))
                changed = True
                guild = row['pair'][row['side']-1]
                if fame:
                    if progress is None:
                        progress, families = _world(self.root, current_role=self.role, current_social=store.state.social)
                    family_dkp.record_pvp_activity(draft.social, guild, family_dkp.PLUNDER, match['closed'],
                                                   family=families.get(guild))
                if fame and draft.renown['bFame_exceed_daily_limit'] != 1:
                    renown_state.credit(draft, fame)
                if tokens:
                    balance = draft.wallets.get('native_money_6', 0)
                    draft.wallets['native_money_6'] = balance + tokens
                if contribution:
                    credit_key = f'{guild:016x}'
                    ledger = draft.social['item_contributions']
                    ledger[credit_key] = ledger.get(credit_key, 0) + contribution
                    total = _family_contribution(draft.social, credit_key) if draft.social['family_id'] == guild else None
                else:
                    total = None
                results.append((honor, total, bool(tokens)))
            if changed:
                store._commit(draft)
            return results

    def _league_reward_stage(self, match):
        if match.get('playoff'):
            return 0
        week = match['week']
        starts = week + league.ROUND_WINDOWS[match.get('round', 1) - 1][2]
        season = league.season_at(starts) or next(s for s in league.LEGACY_SEASONS.values()
                                                 if s.starts <= starts <= s.regular_ends)
        groups = league_schedule.load(league_schedule.path_for(self.root, week), season.id, week)
        pair = set(match['pair']) - {0}
        return next((group['stage'] for group in groups or ()
                     if pair <= {guild['id'] for guild in group['guilds']}), None)

    def gift_inbox(self, now):
        from family_auction import incoming as auction_mail
        from native_purchase_store import purchase_save_guard, transaction_lock

        store = self.mall.store
        with self.lock, transaction_lock(store), purchase_save_guard:
            social = store.state.social
            roles = load_roles(Path(self.root) / 'offline_roles.json') or []
            actors = {role['actor_id']: _read(self.root, role['actor_id'])
                      for role in roles if role['actor_id'] != self.actor}
            actors[self.actor] = social
            crops = {key: crop for progress in actors.values() if (owned := progress['owned_family']) is not None
                     for key, crop in owned.get(farm.LEDGER, {}).items() if crop['owner'] == self.actor}
            inbox = social[farm.MAIL]
            updated = farm.add_timeout_mail(inbox, (event for _, event in farm.care_timeouts(crops, now)), now)
            if updated is not inbox:
                store.assert_current_save()
                proposed = copy.deepcopy(store.state)
                proposed.social[farm.MAIL] = updated
                store._commit(proposed)
            mailbox = social['gift_depot']['mailbox']
            notices = []
            for key, row in _family_renames(actors):
                expires = min(row['at'] + 365 * DAY, 2**31 - 1)
                if self.actor not in row['recipients'] or now >= expires:
                    continue
                digest = hashlib.sha256(f'family-rename:{key}:{self.actor}'.encode()).digest()
                mail_id = (1 << 48) | int.from_bytes(digest[:6], 'big')
                read_at, _ = mailbox.get(f'{mail_id:016x}', (0, True))
                notices.append(dict(id=mail_id, sender='帮派', title='帮派改名通知',
                                    text=f"帮派名称从【{row['old_name']}】修改为【{row['name']}】。",
                                    sent=row['at'], expires=expires, read_at=read_at, claimed=True, family_rename=True))
            return [*family_gift_depot.incoming(actors, self.actor, mailbox, now),
                    *auction_mail(actors, self.actor, now), *notices]

    def divination(self, actor):
        return self.membership(actor)['divination']

    def set_divination(self, actor, alliance_id):
        self._owner(actor)
        if alliance_id not in (5, 6):
            raise SocialError('卦象必须对应天峰盟或青龙会')
        with self.lock:
            store = self.mall.store
            self._current_save()
            if store.state.social['divination']:
                return store.state.social['divination']
            proposed = copy.deepcopy(store.state)
            proposed.social['divination'] = alliance_id
            store._commit(proposed)
            self.emit('social_divination_saved', actor=actor, alliance_id=alliance_id)
            return alliance_id

    def join_alliance(self, actor, alliance_id):
        self._owner(actor)
        if alliance_id not in (5, 6):
            raise SocialError('请选择天峰盟或青龙会')
        if self.role['level'] < 30:
            raise SocialError('达到30级后才可加入盟会')
        with self.lock:
            store = self.mall.store
            self._current_save()
            previous = store.state.social['alliance_id']
            if previous == alliance_id:
                return self.membership(actor)
            if previous:
                raise SocialError('当前已加入盟会，暂不支持转盟')
            proposed = copy.deepcopy(store.state)
            proposed.social['alliance_id'] = alliance_id
            proposed.social['alliance_joined_at'] = int(store.wall_clock())
            store._commit(proposed)
            self.emit('social_alliance_joined', actor=actor, alliance_id=alliance_id)
            return self.membership(actor)

    def families(self):
        from native_purchase_store import purchase_save_guard

        with self.lock, purchase_save_guard:
            _, families, _ = self._family_directory(int(self.mall.store.wall_clock()))
            return sorted(families.values(), key=lambda row: row['id'])

    def _family_directory(self, now):
        actors, families = _world(self.root, current_role=self.role, current_social=self.mall.store.state.social,
                                  ranking_week=week_start(now), now=now)
        manor = None
        if any(bid['status'] in ('pending', 'winner') and bid['end'] <= now
               for family in families.values()
               for field in ('manor_bids', manor_raid.LEDGER)
               for bid in family.get(field, {}).values()):
            manor, _ = self._settle_manor_bids(actors, families, now)
        return actors, families, manor

    def achievement_family_context(self):
        from native_purchase_store import purchase_save_guard

        store = self.mall.store
        with self.lock, purchase_save_guard:
            social = store.state.social
            if not (social['family_id'] or social['applications']):
                return 0, (False, False)
            now = int(store.wall_clock())
            actors, families, manor = self._family_directory(now)
            family = next((family for family in families.values()
                           if any(member['id'] == self.actor for member in family['members'])), None)
            if family is None:
                return 0, (False, False)
            union_id = family['union_id']
            if not union_id:
                return family['level'], (False, False)
            unions, _ = family_union.project(actors, families)
            _, record, members = unions[union_id]
            _, duties, _, _ = _union_roster(actors, record, members)
            if manor is None:
                manor = family_manor.world(self.root, families, now)
            guilds = {member['id'] for member in members}
            occupies_manor = not guilds.isdisjoint(manor['owners'].values())
            is_leader = duties.get(self.actor) == family_union.LEADER
            return family['level'], (occupies_manor, is_leader)

    def family_for(self, actor):
        with self.lock:
            progress = self.mall.store.state.social if actor == self.actor else _read(self.root, actor)
            if not (progress['family_id'] or progress['applications']):
                return None
            return next((family for family in self.families()
                         if any(member['id'] == actor for member in family['members'])), None)

    def farm_family(self, guild, home):
        families = {family['id']: family for family in self.families()}
        own = families.get(home)
        if own is not None and any(member['id'] == self.actor for member in own['members']):
            return families.get(guild)
        return None

    def family_union_view(self, *, notifications=False):
        from native_purchase_store import purchase_save_guard

        store = self.mall.store
        with self.lock, purchase_save_guard:
            now = int(store.wall_clock())
            social = store.state.social
            actors, families = _world(self.root, current_role=self.role, current_social=social, now=now)
            records, belonging = family_union.project(actors, families)
            guild = next((family['id'] for family in families.values()
                          if any(member['id'] == self.actor for member in family['members'])), 0)
            union_id = belonging.get(guild)
            if union_id is not None:
                owner, record, members = records[union_id]
                records[union_id] = owner, self._settle_manor_production(union_id, owner, record, now), members
            views = {}
            for key, (_, record, members) in records.items():
                _, duties, elites, admins = _union_roster(actors, record, members)
                views[key] = family_union.view(key, record, members, now=now, duties=duties, elites=elites,
                                              dkp_admins=admins)
            own = views.get(union_id)
            invites, result = [], None
            member_invites, notices = [], ()
            if notifications:
                for founder, state in actors.items():
                    row = state['family_union']['pending']
                    if row is None or not row['at'] <= now < row['at'] + family_union.CREATION_SECONDS:
                        continue
                    if (self.actor != founder and self.actor in row['agreed']
                            or not any(actor == self.actor and fid == guild for actor, fid in row['leaders'])
                            or any(fid not in families or families[fid]['leader'] != actor or fid in belonging
                                   for actor, fid in row['leaders'])):
                        continue
                    invites.append((row['id'], family_union.view(0, row,
                                                                [families[fid] for _, fid in row['leaders']], now=now)))
                if own is not None:
                    _, record, _ = records[own['id']]
                    duty = own['duties'].get(self.actor, family_union.NO_DUTY)
                    if family_union.permits(record, duty, 'bApprove'):
                        for key, inquiry in record.get('requests', {}).items():
                            candidate = int(key, 16)
                            if (inquiry['kind'] == family_union.APPLICATION and candidate in families
                                    and candidate not in belonging
                                    and family_union.active_inquiry(record, candidate, now) is not None):
                                member_invites.append((inquiry['token'],
                                                       family_union.build_application(candidate, families[candidate]['name'])))
                elif guild and families[guild]['leader'] == self.actor:
                    for union_id, (_, record, members) in records.items():
                        inquiry = family_union.active_inquiry(record, guild, now)
                        if inquiry is not None and inquiry['kind'] == family_union.INVITATION:
                            issuer = inquiry.get('by', members[0]['leader'])
                            duty = views[union_id]['duties'].get(issuer, family_union.NO_DUTY)
                            if family_union.permits(record, duty, 'bInvite'):
                                member_invites.append((inquiry['token'], family_union.build_join_invite(views[union_id])))
                own_state = social['family_union']
                notices = tuple(own_state.get('notices', {}).values())
                result = own_state['result']
                pending = own_state['pending']
                expired = pending is not None and now >= pending['at'] + family_union.CREATION_SECONDS
                if result is not None or expired or notices:
                    self._current_save()
                    proposed = copy.deepcopy(store.state)
                    proposed.social['family_union']['result'] = None
                    proposed.social['family_union'].pop('notices', None)
                    if expired:
                        proposed.social['family_union']['pending'] = None
                        result = [pending['id'], False]
                    store._commit(proposed)
            return (sorted(views.values(), key=lambda row: (row['name'], row['id'])), own, invites, result,
                    member_invites, notices)

    def manage_family_union_creation(self, mid, request, request_key, team):
        from family_protocol import valid_badge_word
        from native_purchase_store import PurchaseStore, commit_family_saves, purchase_save_guard

        store = self.mall.store
        creating = mid == family_union.CREATE_REQ
        action = family_union.CREATION[mid]
        with self.lock, purchase_save_guard:
            self._current_save()
            social = store.state.social
            receipt = social['operations'].get(request_key)
            if receipt is not None:
                if receipt['action'] != action:
                    raise SocialError('该帮派联盟请求已处理。')
                return
            if len(social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满。')
            now = int(store.wall_clock())
            actors, families = _world(self.root, current_role=self.role, current_social=social, now=now)
            active = {
                row['id']: (actor, row) for actor, state in actors.items()
                if (row := state['family_union']['pending']) is not None
                and row['at'] <= now < row['at'] + family_union.CREATION_SECONDS
            }
            if creating:
                founder, row = self.actor, request
                if not family_union.valid_name(row['name']):
                    raise SocialError('帮派联盟名称须为汉字，最长31字节。')
                unions, _ = family_union.project(actors, families)
                if (any(record['name'] == row['name'] for _, record, _ in unions.values())
                        or any(pending['name'] == row['name'] for _, pending in active.values())):
                    raise SocialError('该帮派联盟名称已被使用。')
            else:
                match = active.get(request['session'])
                if match is None:
                    raise SocialError('该帮派联盟创建确认已失效。')
                founder, row = match
                if not any(actor == self.actor for actor, _ in row['leaders']):
                    raise SocialError('你不属于这次帮派联盟创建队伍。')
                if request['agree'] and self.actor in row['agreed']:
                    return
            if creating or request['agree']:
                families_in_team = family_union.formation(team, families, founder, family_union.cooldowns(actors, now))
                roster = [[family['leader'], family['id']] for family in families_in_team]
                if creating:
                    proposed_guilds = {fid for _, fid in roster}
                    if any(proposed_guilds.intersection(fid for _, fid in pending['leaders'])
                           for _, pending in active.values()):
                        raise SocialError('队伍中有帮派正在确认其他联盟创建。')
                elif roster != row['leaders'] or team['team_id'] != row['team']:
                    raise SocialError('联盟创建的队伍或帮主已变化，请重新发起。')
            else:
                roster = row['leaders']

            participants = dict(roster)
            changes = {self.actor: (store, copy.deepcopy(store.state))}
            loaded = {self.actor: store}

            def holder(actor):
                if actor not in loaded:
                    loaded[actor] = PurchaseStore(_path(self.root, actor), actor, store.policies,
                                                  wall_clock=store.wall_clock, mono_clock=store.mono_clock)
                return loaded[actor]

            def draft(actor):
                if actor not in changes:
                    target = holder(actor)
                    changes[actor] = target, copy.deepcopy(target.state)
                return changes[actor][1]

            leader_state = draft(founder).social['family_union']
            finished = not creating and request['agree'] and len(row['agreed'])+1 == len(roster)
            if creating or finished:
                word = row['word']
                if word:
                    if not valid_badge_word(word):
                        raise SocialError('联盟徽字须为一至两个汉字。')
                    if not creating:
                        unions, _ = family_union.project(actors, families)
                    if family_union.badge_taken(unions, (pending for _, pending in active.values() if pending is not row),
                                                word):
                        raise SocialError('该联盟徽字已被使用。')
                cfg = family_union.rules()
                guild_fee, personal_fee = cfg['nFamilyMoneyCost'], cfg['nActorMoneyCost']
                for actor, fid in roster:
                    if families[fid]['money'] < guild_fee:
                        raise SocialError(f"{families[fid]['name']}须准备{guild_fee}帮派资金。")
                    if holder(actor).state.wallets.get('bound_silver', 0) < personal_fee:
                        raise SocialError(f"{families[fid]['name']}帮主须准备{personal_fee}碎银。")
            if creating:
                if len(leader_state['owned']) >= 4096:
                    raise SocialError('帮派联盟存档记录已满。')
                session = int.from_bytes(hashlib.sha256(founder.to_bytes(8, 'big') +
                                                       bytes.fromhex(request_key)).digest()[:8], 'big') or 1
                leader_state['pending'] = dict(id=session, at=now, name=row['name'], word=row['word'],
                                               team=team['team_id'], leaders=roster, agreed=[founder])
                leader_state['result'] = None
            elif not request['agree']:
                leader_state.update(pending=None, result=[row['id'], False])
            elif finished:
                key = f"{row['id']:016x}"
                union = dict(name=row['name'], word=row['word'], created_at=now, members=[fid for _, fid in roster])
                founding_guild = families[participants[founder]]
                founder_name = next(member['name'] for member in founding_guild['members'] if member['id'] == founder)
                family_union.record_event(union, 'create', now, founder_name, founding_guild['name'])
                leader_state['owned'][key] = union
                leader_state.update(pending=None, result=[row['id'], True])
                for actor, _ in roster:
                    payer = draft(actor)
                    family_economy.debit(payer.social, guild_fee)
                    payer.wallets['bound_silver'] -= personal_fee
            else:
                leader_state['pending']['agreed'].append(self.actor)
            draft(self.actor).social['operations'][request_key] = dict(action=action, family_id=participants[self.actor],
                                                                       at=now)
            if len(changes) == 1:
                store._commit(changes[self.actor][1])
            else:
                commit_family_saves(self.root, list(changes.values()))
            self.emit('social_family_union_creation_changed', actor=self.actor, action=action, completed=finished)

    def manage_family_union_membership(self, mid, request, request_key):
        from native_purchase_store import PurchaseStore, commit_family_saves, purchase_save_guard

        store = self.mall.store
        action = family_union.MEMBERSHIP[mid]
        with self.lock, purchase_save_guard:
            self._current_save()
            social = store.state.social
            receipt = social['operations'].get(request_key)
            if receipt is not None:
                if receipt['action'] != action:
                    raise SocialError('该帮派联盟操作已处理。')
                return
            if len(social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满。')
            now = int(store.wall_clock())
            actors, families = _world(self.root, current_role=self.role, current_social=social)
            own = next((family for family in families.values()
                        if any(member['id'] == self.actor for member in family['members'])), None)
            if own is None:
                raise SocialError('当前尚未加入帮派。')
            guild = own['id']
            unions, belonging = family_union.project(actors, families)
            incoming = mid in (family_union.APPLY_REQ, family_union.INVITE_ANSWER)
            if (incoming or mid == family_union.EXIT_REQ) and own['leader'] != self.actor:
                raise SocialError('只有帮主可以代表本帮申请、受邀或退出联盟。')
            union_id = request['target'] if incoming else belonging.get(guild)
            if union_id not in unions:
                raise SocialError('目标帮派联盟已不存在。' if incoming else '本帮派当前没有加入帮派联盟。')
            owner, record, members = unions[union_id]
            people, duties, _, _ = _union_roster(actors, record, members)
            flag = {family_union.INVITE_REQ: 'bInvite', family_union.APPLY_ANSWER: 'bApprove',
                    family_union.KICK_REQ: 'bKick'}.get(mid)
            if flag and not family_union.permits(record, duties.get(self.actor, family_union.NO_DUTY), flag):
                raise SocialError('当前联盟职务没有执行此操作的权限。')
            if mid in (family_union.INVITE_REQ, family_union.KICK_REQ):
                candidate = next((family for family in families.values() if family['name'] == request['name']), None)
                if candidate is None or request['target'] not in (0, candidate['id']):
                    raise SocialError('找不到所选帮派。')
            elif mid == family_union.APPLY_ANSWER:
                candidate = families.get(request['target'])
                if candidate is None:
                    raise SocialError('申请帮派已不存在。')
            else:
                candidate = own
            target = candidate['id']
            removing = mid in (family_union.EXIT_REQ, family_union.KICK_REQ)
            opening = mid in (family_union.APPLY_REQ, family_union.INVITE_REQ)
            kind = (family_union.APPLICATION if mid in (family_union.APPLY_REQ, family_union.APPLY_ANSWER)
                    else family_union.INVITATION)
            if removing:
                if (belonging.get(target) != union_id
                        or mid == family_union.KICK_REQ and target in (guild, members[0]['id'])):
                    raise SocialError('请选择联盟中可踢出的其他帮派。')
            else:
                inquiry = family_union.active_inquiry(record, target, now)
                if opening and inquiry is not None:
                    raise SocialError('该帮派已有待答复的加入申请或邀请。')
                if not opening and (inquiry is None or inquiry['kind'] != kind):
                    raise SocialError('这条帮派联盟申请或邀请已失效。')
                if mid == family_union.INVITE_ANSWER and request['agree']:
                    issuer = inquiry.get('by', members[0]['leader'])
                    if not family_union.permits(record, duties.get(issuer, family_union.NO_DUTY), 'bInvite'):
                        raise SocialError('发出该邀请的联盟成员已失去邀请权限。')
                if opening or request['agree']:
                    if target in belonging:
                        raise SocialError('目标帮派已加入帮派联盟。')
                    if target in family_union.cooldowns(actors, now):
                        raise SocialError('目标帮派尚在退出联盟后的3天冷却期。')
                    cfg = family_union.rules()
                    if candidate['alliance'] != members[0]['alliance']:
                        raise SocialError('只有同盟会的帮派可以加入此联盟。')
                    minimum = 3 if kind == family_union.APPLICATION else cfg['nFamilyLevel']
                    if candidate['level'] < minimum:
                        raise SocialError(f'该帮派须达到{minimum}级。')
                    if len(members) >= cfg['nFamilyUnionMaxCount']:
                        raise SocialError('该帮派联盟的成员名额已满。')

            changes = {self.actor: (store, copy.deepcopy(store.state))}

            def draft(actor):
                if actor not in changes:
                    holder = PurchaseStore(_path(self.root, actor), actor, store.policies,
                                           wall_clock=store.wall_clock, mono_clock=store.mono_clock)
                    changes[actor] = holder, copy.deepcopy(holder.state)
                return changes[actor][1].social

            changed = draft(owner)['family_union']['owned'][f'{union_id:016x}']
            target_key = f'{target:016x}'
            if removing:
                family_union.remove_member(changed, members, target, now)
                if mid == family_union.KICK_REQ:
                    family_union.record_event(changed, 'kick', now, self.role['name'], candidate['name'])
                else:
                    family_union.record_event(changed, 'leave', now, candidate['name'])
            elif opening:
                requests = {key: row for key, row in changed.get('requests', {}).items()
                            if int(key, 16) in families and int(key, 16) not in belonging
                            and now < row['at']+family_union.INQUIRY_SECONDS}
                if len(requests) >= 4096:
                    raise SocialError('该帮派联盟的待答复记录已满。')
                requests[target_key] = dict(kind=kind, at=now, token=request_key)
                if mid == family_union.INVITE_REQ:
                    requests[target_key]['by'] = self.actor
                changed['requests'] = requests
            else:
                del changed['requests'][target_key]
                if request['agree']:
                    changed['members'] = [family['id'] for family in members] + [target]
                    if family_dkp.UNION_RULE_PERIODS in changed:
                        changed[family_dkp.UNION_RULE_PERIODS].setdefault(target_key, []).append([now, 0])
                    chief = next(member['name'] for member in candidate['members'] if member['id'] == candidate['leader'])
                    family_union.record_event(changed, 'join', now, candidate['name'], chief)
                recipient = candidate['leader']
                if kind == family_union.INVITATION:
                    issuer = inquiry.get('by', members[0]['leader'])
                    recipient = issuer if issuer in people else members[0]['leader']
                notifications = draft(recipient)['family_union'].setdefault('notices', {})
                if len(notifications) >= 4096:
                    raise SocialError('帮派联盟的待发送通知已满。')
                notifications[request_key] = [kind, request['agree'], candidate['name']]
            draft(self.actor)['operations'][request_key] = dict(action=action, family_id=guild, at=now)
            if len(changes) == 1:
                store._commit(changes[self.actor][1])
            else:
                commit_family_saves(self.root, list(changes.values()))
            self.emit('social_family_union_membership_changed', actor=self.actor, action=action, union_id=union_id,
                      family_id=target)

    def manor_entrant(self, site, kind, now, *, closing=False):
        from native_purchase_store import purchase_save_guard

        territory = family_manor.sites().get(site)
        if territory is None or kind not in (manor_raid.KIND, manor_bids.SITE_TYPES[territory['kind']]):
            return None
        if kind == manor_raid.KIND:
            day = day_start(now)
            open_now = day + manor_raid.FIGHT_START <= now < day + manor_raid.FIGHT_END
            if not open_now and not closing:
                return None
            store = self.mall.store
            with self.lock, purchase_save_guard:
                progress, families = _world(self.root, current_role=self.role, current_social=store.state.social)
                world, _ = self._settle_manor_bids(progress, families, now)
                if not open_now or self.role['level'] < manor_raid.MIN_PLAYER_LEVEL:
                    return None
                match = world['raids'].get(str(manor_raid.instance_id(day, site)))
                guild = progress[self.actor]['family_id']
                if match is None or match['closed'] or guild not in match['pair']:
                    return None
                if (now < day + manor_raid.FIGHT_START + manor_raid.ELITE_SECONDS
                        and self.actor not in families[guild]['elites']):
                    return None
                pair = tuple(match['pair'])
                gem = manor_treasure.at_raid(world, manor_raid.instance_id(day, site))
                return manor_battle.CombatSide(day, site, pair, pair.index(guild)+1, raid=True), progress, dict(match, gem=gem)
        day = day_start(now) - DAY
        if not closing and (not manor_battle.fight_open(day, now) or self.role['level'] < manor_battle.MIN_LEVEL[kind]):
            return None
        store = self.mall.store
        with self.lock, purchase_save_guard:
            progress, families = _world(self.root, current_role=self.role, current_social=store.state.social)
            world, groups = self._settle_manor_bids(progress, families, now)
            guild = progress[self.actor]['family_id']
            family = families.get(guild)
            if (not manor_battle.fight_open(day, now) or family is None or self.actor not in family['elites']
                    or self.role['level'] < manor_battle.MIN_LEVEL[kind]):
                return None
            rows = groups.get((day, site))
            if rows is None:
                return None
            attacker, bid = rows[0]
            pair = attacker, bid['target']
            if bid['status'] != 'winner' or guild not in pair:
                return None
            side = manor_battle.CombatSide(day, site, pair, pair.index(guild)+1)
            played = store.state.social['manor_combat'].get(str(side.instance))
            if played is not None:
                if tuple(played['pair']) != pair or played['side'] != side.side:
                    return None
                if not manor_battle.personal_morale(played) and (
                        not closing or not played.get('losses') or now >= played['losses'][-1] + 3):
                    return None
            roster = world['guards'].get(site, {}) if world['owners'].get(site) == pair[1] else {}
            return side, progress, roster

    def manor_hit_target(self, actors, sides, now):
        if not sides[0].open_at(now):
            return None
        store = self.mall.store
        progress, families = _world(self.root, current_role=self.role, current_social=store.state.social)
        return _manor_hit_target(self.root, actors, sides, now, progress, families)

    def _settle_manor_bids(self, progress, families, now):
        from native_purchase_store import PurchaseStore, commit_family_saves

        store = self.mall.store
        world = family_manor.world(self.root, families, now)
        old_owners = world['owners'].copy()
        groups = manor_bids.bid_rows(families)
        changes = {}
        old_penalties = {guild: family.get('manor_penalty') for guild, family in families.items()}
        old_results = set(world['results'])
        world_changed = manor_treasure.settle(world, family_manor.sites(), families, now)
        world_changed |= manor_battle.settle(world, groups, progress, families, now)

        def actor_draft(actor):
            if actor not in changes:
                holder = store if actor == self.actor else PurchaseStore(
                    _path(self.root, actor), actor, store.policies,
                    wall_clock=store.wall_clock, mono_clock=store.mono_clock)
                changes[actor] = (holder, copy.deepcopy(holder.state))
            return changes[actor][1].social

        def draft(guild):
            return actor_draft(families[guild]['leader'])

        closed = world['results'].keys() - old_results
        if closed:
            rule = family_dkp.ACTIVITY_RULES[family_dkp.MANOR_CHALLENGE]
            for actor, saved in progress.items():
                for key in sorted(closed & saved['manor_combat'].keys(), key=int):
                    joined = saved['manor_combat'][key]
                    result = world['results'][key]
                    if joined['pair'] != result['pair']:
                        continue
                    guild = joined['pair'][joined['side'] - 1]
                    family = families[guild]
                    if family_dkp.rule_score(family, rule, at=result['ended']):
                        family_dkp.record_pvp_activity(actor_draft(actor), guild, family_dkp.MANOR_CHALLENGE,
                                                       result['ended'], family=family)

        for (day, site), rows in groups.items():
            if now < max(bid['end'] for _, bid in rows):
                continue
            resolved = world['results'].get(str(manor_battle.instance_id(day, site)))
            target = old_owners.get(site)
            for index, (guild, bid) in enumerate(rows):
                status = bid['status']
                if status == 'pending':
                    status = ('played' if resolved is not None else 'winner') if (
                        index == 0 and bid['target'] in families and (target == bid['target'] or resolved is not None)
                    ) else 'refunded'
                elif status == 'winner':
                    if resolved is not None:
                        status = 'played'
                    elif bid['target'] not in families:
                        status = 'expired'
                if status == bid['status']:
                    continue
                family = families[guild]
                social = draft(guild)
                social['owned_family']['manor_bids'][str(day)]['status'] = status
                if status in ('refunded', 'expired'):
                    refund = bid.get('paid', bid['price'])
                    family_economy.refund(social, refund)
                    family['money'] += refund
                bid['status'] = status
        if world_changed:
            for guild, old in old_penalties.items():
                family = families[guild]
                updated = family.get('manor_penalty')
                if updated != old:
                    owned = draft(guild)['owned_family']
                    if updated is None:
                        owned.pop('manor_penalty')
                    else:
                        owned['manor_penalty'] = updated
            new_owners = world['owners']
            sites = {site for site in old_owners.keys() | new_owners.keys() if old_owners.get(site) != new_owners.get(site)}
            estates = world['vacant'].copy()
            for site in sorted(sites):
                guild = old_owners.get(site)
                if guild in families:
                    estate = families[guild].pop('manor', None)
                    families[guild].pop('manor_purchases', None)
                    if estate is not None:
                        if estate['site'] != site:
                            raise SocialError('领地归属与施工账目不一致。')
                        estates[site] = estate
                        draft(guild)['owned_family'].pop('manor')
            for site in sorted(sites):
                guild = new_owners.get(site)
                if guild in families and site in estates:
                    estate = estates.pop(site)
                    families[guild]['manor'] = estate
                    if estate['day'] == day_start(now):
                        families[guild]['manor_purchases'] = tuple(estate['purchases'])
                    draft(guild)['owned_family']['manor'] = estate
            world['vacant'] = estates
            while len(world['results']) > manor_battle.RESULT_LIMIT:
                del world['results'][min(world['results'], key=int)]
        world_changed |= self._settle_manor_raids(world, old_owners, progress, families, now, draft)
        if changes or world_changed:
            commit_family_saves(self.root, list(changes.values()), manor_state=world if world_changed else None)
        return world, groups

    def _settle_manor_raids(self, world, owners, progress, families, now, draft):
        from native_purchase_store import read_purchase_save

        matches = world['raids']
        groups = manor_bids.bid_rows(families, manor_raid.LEDGER)
        changed = False

        def status(guild, bid, day, result):
            bid['status'] = result
            draft(guild)['owned_family'][manor_raid.LEDGER][f"{day}:{bid['site']}"]['status'] = result

        def observe(match):
            start = match['day'] + manor_raid.FIGHT_START + manor_raid.ELITE_SECONDS
            if self.team_registry is None or not start <= now < match['day'] + manor_raid.FIGHT_END:
                return False
            route = manor_battle.routes()[match['site']]
            present = self.team_registry.scene_actors(route['map'], manor_raid.instance_id(match['day'], match['site']),
                                                      match['day'])
            return manor_raid.observe_attendance(match, manor_raid.attendance(match, present, progress), now)

        def close(key, match, ended, winner=0):
            match['closed'] = ended
            match['ranking'] = manor_raid.ranking(match, progress)
            for _, side, _, honor, _ in match['ranking']:
                match['honor'][side-1] += honor
            match['winner'] = winner or (1 if match['honor'][0] > match['honor'][1] else 2)
            manor_treasure.finish_raid(world, key, match)
            attacker, defender = match['pair']
            if defender in families:
                vault = draft(defender)
                money, jade = manor_raid.unclaimed_resources(match)
                family_economy.refund(vault, money)
                families[defender]['money'] += money
                families[defender]['jade'] += jade
                if jade:
                    economy = vault['family_economy']
                    remaining = economy['jade_spent'] - jade
                    if remaining:
                        economy['jade_spent'] = remaining
                    else:
                        economy.pop('jade_spent')
            book = families[attacker].get(manor_raid.LEDGER, {}) if attacker in families else {}
            bid = book.get(f"{match['day']}:{match['site']}")
            if bid is not None:
                status(attacker, bid, match['day'], 'played')

        for key, match in matches.items():
            if match['closed']:
                continue
            gem = manor_treasure.at_raid(world, key)
            if gem is not None and gem[2]:
                raw = read_purchase_save(_path(self.root, gem[2]))
                if raw is None or not any((item['guid'], item['template_id']) == (gem[3], manor_treasure.ITEM_BASE+gem[0])
                                          for item in json.loads(raw)['items']):
                    gem[2:] = [0, 0]
                    changed = True
            ends = match['day'] + manor_raid.FIGHT_END
            changed |= observe(match)
            shortage = manor_raid.shortage_result(match, now)
            if shortage is not None or now >= ends:
                close(key, match, *(shortage or (ends,)))
                changed = True
            else:
                changed |= manor_treasure.release(world, key, match, progress)

        for (day, site), rows in sorted(groups.items()):
            _, cutoff = manor_raid.auction_time(day, rows)
            if now < cutoff:
                continue
            key = str(manor_raid.instance_id(day, site))
            guild, offer = rows[0]
            target, source = offer['target'], offer['source']
            if (key not in matches and offer['status'] in ('pending', 'winner')
                    and manor_raid.participants_match(owners, families, source, site, guild, target)):
                week = week_start(day)
                prior = sum(match['site'] == site and week <= match['day'] < day for match in matches.values())
                payer = draft(guild)['family_free_war']
                accounting_day, available, _ = free_war.accounting(payer, families[guild]['created_at'],
                                                                  max(cutoff, payer['day']))
                if prior < len(manor_raid.ATTACK_POWER) and available >= manor_raid.ATTACK_POWER[prior]:
                    payer.update(day=accounting_day, power=available-manor_raid.ATTACK_POWER[prior])
                    if 'power' in families[guild]:
                        families[guild]['power'] = free_war.accounting(payer, families[guild]['created_at'], now)[1]
                    vault = draft(target)
                    money, jade = reserve = manor_raid.resources(families[target])
                    family_economy.debit(vault, money)
                    if jade:
                        economy = vault['family_economy']
                        economy['jade_spent'] = economy.get('jade_spent', 0) + jade
                    families[target]['money'] -= money
                    families[target]['jade'] -= jade
                    match = matches[key] = dict(day=day, site=site, source=source, pair=[guild, target],
                                                names=[families[guild]['name'], families[target]['name']],
                                                reserve=reserve, closed=0, honor=[0, 0], winner=0)
                    status(guild, offer, day, 'winner')
                    if now >= day + manor_raid.FIGHT_END:
                        close(key, match, day + manor_raid.FIGHT_END)
                    else:
                        observe(match)
                    changed = True
            for bidder, bid in rows:
                if bid['status'] == 'pending' or bid['status'] == 'winner' and key not in matches:
                    status(bidder, bid, day, 'refunded')
                    family_economy.refund(draft(bidder), bid['price'])
                    families[bidder]['money'] += bid['price']
        while len(matches) > 512:
            del matches[min(matches, key=int)]
        return changed

    def manage_manor_bids(self, mid, request, token):
        from native_purchase_store import purchase_save_guard

        store = self.mall.store
        kind, site = request['kind'], request['site']
        territory = family_manor.sites().get(site)
        if territory is None or kind not in (manor_raid.KIND, manor_bids.SITE_TYPES[territory['kind']]):
            raise SocialError('请选择对应类型的挑战领地。')
        with self.lock, purchase_save_guard:
            self._current_save()
            now = int(store.wall_clock())
            actors, families = _world(self.root, current_role=self.role, current_social=store.state.social,
                                      ranking_week=week_start(now) if mid == manor_bids.BID_REQ and kind else None, now=now)
            world, groups = self._settle_manor_bids(actors, families, now)
            seats = world['owners']
            if kind == manor_raid.KIND:
                return self._manage_manor_raid(mid, request, token, now, actors, families, seats)
            if mid == manor_bids.TOP_REQ:
                _, rows = manor_bids.displayed(groups, site, kind, now)
                return [manor_bids.top_reply(**request, rows=() if request['defend'] else rows)]

            from family_protocol import build_family_simple

            social = store.state.social
            family = social['owned_family']
            if family is None:
                raise SocialError('需要帮主发起领地竞标。')
            guild = family['id']
            family = families[guild]
            reply = manor_bids.bid_reply(site=site, kind=kind)
            previous = social['operations'].get(token)
            if previous is not None:
                if previous['action'] != manor_bids.BID_ACTION or previous['family_id'] != guild:
                    raise SocialError('该竞标请求已经处理。')
                return [reply, build_family_simple(family, now=now)]
            if len(social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满。')
            if family['level'] < manor_bids.LEVEL[kind] or not 1 <= family.get('last_week_rank', 0) <= manor_bids.RANK_LIMIT:
                raise SocialError('帮派等级或上周繁荣度排名未达到竞标要求。')
            target = seats.get(site)
            defender = families.get(target)
            if defender is None or target == guild:
                raise SocialError('只能对其他帮派占领的领地竞标。')
            if site in world['forts'] and now < world['forts'][site]['protect']:
                raise SocialError('该总舵仍处于休战保护期。')
            if site not in manor_bids.NEUTRAL_SITES and defender['alliance'] != family['alliance']:
                raise SocialError('挑战据点须与本帮同属一个盟会。')
            source = next((place for place, owner in seats.items() if owner == guild), None)
            tier = family_manor.sites()[source]['kind'] if source is not None else 4
            if territory['kind'] not in manor_bids.TARGET_TIERS[tier]:
                raise SocialError('本帮当前占领的据点等级不符合挑战要求。')
            day = day_start(now)
            rows = groups.get((day, site), ())
            opens, base_end = manor_bids.window(day, kind)
            ends = max((bid['end'] for _, bid in rows), default=base_end)
            if not opens <= now < ends:
                raise SocialError('当前不在该据点的竞标时间内。')
            date = str(day)
            target_bid = defender.get('manor_bids', {}).get(date)
            if target_bid and target_bid['status'] == 'winner' and family_manor.sites()[target_bid['site']]['kind'] < territory['kind']:
                raise SocialError('占领帮派已取得更高等级据点的挑战资格。')
            own = family.get('manor_bids', {}).get(date)
            if own is not None and own['site'] != site:
                raise SocialError('本帮今天已经参与其他据点的竞标。')
            if rows and rows[0][0] == guild:
                raise SocialError('本帮已是当前最高出价。')
            price, group = request['price'], request['group']
            required = manor_bids.minimum(kind, rows[0][1]['price'] if rows else 0)
            nominal = own['price'] if own is not None else 0
            layers, _ = manor_bids.penalty_at(family.get('manor_penalty'), now)
            coefficient = manor_bids.PENALTY_PRICES[layers] if kind == manor_bids.SITE_TYPES[1] else 1
            delta = (price - nominal) * coefficient
            paid = (own.get('paid', nominal) if own is not None else 0) + delta
            if group != 0 or price < required or delta > family['money'] or paid >= 2**63:
                raise SocialError('竞标金额、帮派资金或竞标类别不符合要求。')
            if now >= ends - manor_bids.MINUTE:
                ends = min(base_end + manor_bids.MAX_EXTENSION, ends + manor_bids.MINUTE)
            proposed = copy.deepcopy(store.state)
            book = proposed.social['owned_family'].get('manor_bids', {})
            book = {key: bid for key, bid in book.items() if int(key) >= day - DAY or bid['status'] == 'winner'}
            book[date] = dict(site=site, source=source or 0, kind=kind, target=target, price=price, at=now,
                              end=ends, name=family['name'], status='pending')
            if paid != price:
                book[date]['paid'] = paid
            proposed.social['owned_family']['manor_bids'] = book
            family_economy.debit(proposed.social, delta)
            proposed.social['operations'][token] = dict(action=manor_bids.BID_ACTION, family_id=guild, at=now)
            store._commit(proposed)
            family['money'] -= delta
            family['manor_bids'] = book
            rows = manor_bids.bid_rows(families)[(day, site)]
            return [reply, build_family_simple(family, now=now), manor_bids.top_reply(site=site, kind=kind, rows=rows)]

    def _manage_manor_raid(self, mid, request, token, now, actors, families, seats):
        from family_protocol import build_family_simple
        from native_purchase_store import PurchaseStore, commit_family_saves

        site = request['site']
        day = manor_raid.auction_day(now)
        groups = manor_bids.bid_rows(families, manor_raid.LEDGER)
        rows = groups.get((day, site), ())
        if mid == manor_bids.TOP_REQ:
            return [manor_bids.top_reply(**request, rows=() if request['defend'] else rows)]

        store = self.mall.store
        social = store.state.social
        guild = actors[self.actor]['family_id']
        family = families.get(guild)
        member = next((member for member in family['members'] if member['id'] == self.actor), None) if family else None
        if member is None or member['duty'] not in manor_raid.DUTIES:
            raise SocialError('领地掠夺竞拍需要帮主或军师权限。')
        reply = manor_bids.bid_reply(site=site)
        previous = social['operations'].get(token)
        if previous is not None:
            if previous['action'] != manor_raid.ACTION or previous['family_id'] != guild:
                raise SocialError('该掠夺竞拍请求已经处理。')
            return [reply, build_family_simple(family, now=now)]
        if len(social['operations']) >= 4096:
            raise SocialError('帮派操作记录已满。')

        opens, closes = manor_raid.auction_time(day, rows)
        if not opens <= now < closes:
            raise SocialError('当前不在地盘掠夺的竞拍时间内。')
        target = seats.get(site)
        source = next((place for place, owner in seats.items() if owner == guild), 0)
        if not manor_raid.participants_match(seats, families, source, site, guild, target):
            raise SocialError('5级及以上帮派可从本帮地盘向其他盟会已占领的地盘发起掠夺。')
        prior = manor_raid.weekly_count(groups, site, now)
        if prior >= len(manor_raid.ATTACK_POWER):
            raise SocialError('该地盘本周的掠夺次数已满。')
        if family['power'] < manor_raid.ATTACK_POWER[prior]:
            raise SocialError('帮派行动力不足。')
        key = f'{day}:{site}'
        book = family.get(manor_raid.LEDGER, {})
        own = book.get(key)
        if own is not None and (own['target'] != target or own['source'] != source):
            raise SocialError('领地权属已变更。')
        if rows and rows[0][0] == guild:
            raise SocialError('本帮已是当前最高出价。')
        if any(date == day and other != site and bids[0][0] == guild and bids[0][1]['status'] != 'refunded'
               for (date, other), bids in groups.items()):
            raise SocialError('本帮已在另一场掠夺竞拍中领先或中标。')
        price = request['price']
        required = manor_raid.minimum(rows[0][1]['price'] if rows else 0)
        delta = price - (own['price'] if own is not None else 0)
        if (request['group'] != 0 or not required <= price <= manor_raid.MAX_PRICE
                or delta > family['money']):
            raise SocialError('掠夺竞拍金额、帮派资金或竞拍组别不符合要求。')
        if now >= closes - manor_raid.EXTENSION:
            closes = min(day + manor_raid.CLOSE + manor_raid.MAX_EXTENSION, closes + manor_raid.EXTENSION)

        proposed = copy.deepcopy(store.state)
        leader = family['leader']
        if leader == self.actor:
            holder, payer = store, proposed
        else:
            holder = PurchaseStore(_path(self.root, leader), leader, store.policies,
                                   wall_clock=store.wall_clock, mono_clock=store.mono_clock)
            payer = copy.deepcopy(holder.state)
        book = {entry: bid for entry, bid in book.items() if int(entry.partition(':')[0]) >= day - 7*DAY}
        book[key] = dict(site=site, source=source, target=target, price=price, at=now, end=closes,
                         name=family['name'], status='pending')
        payer.social['owned_family'][manor_raid.LEDGER] = book
        family_economy.debit(payer.social, delta)
        proposed.social['operations'][token] = dict(action=manor_raid.ACTION, family_id=guild, at=now)
        if leader == self.actor:
            store._commit(proposed)
        else:
            commit_family_saves(self.root, [(store, proposed), (holder, payer)])
        family['money'] -= delta
        family[manor_raid.LEDGER] = book
        rows = manor_bids.bid_rows(families, manor_raid.LEDGER)[(day, site)]
        return [reply, build_family_simple(family, now=now), manor_bids.top_reply(site=site, rows=rows)]

    def rename_manor(self, name, token):
        from native_purchase_store import commit_family_saves, purchase_save_guard

        if not family_manor.valid_name_prefix(name):
            raise SocialError('领地名称须为一至三个汉字。')
        store = self.mall.store
        with self.lock, purchase_save_guard:
            self._current_save()
            social = store.state.social
            previous = social['operations'].get(token)
            if previous is not None:
                if previous['action'] != family_manor.RENAME_ACTION:
                    raise SocialError('该领地改名请求已经处理。')
                return
            owned = social['owned_family']
            if owned is None:
                raise SocialError('只有帮主可以为本帮领地改名。')
            now = int(store.wall_clock())
            guild = owned['id']
            actors, families = _world(self.root, current_role=self.role, current_social=social, now=now)
            world, _ = self._settle_manor_bids(actors, families, now)
            territory = next((site for site, owner in world['owners'].items()
                              if owner == guild and family_manor.owner_camp(site, families[guild])), None)
            if territory is None or family_manor.sites()[territory]['kind'] not in (1, 2):
                raise SocialError('本帮须占领总舵或分舵才能改名。')
            _, last = world['names'].get(territory, ('', 0))
            if now < last + family_manor.RENAME_COOLDOWN:
                raise SocialError('同一领地七天内只能改名一次。')
            proposed = copy.deepcopy(store.state)
            operations = proposed.social['operations']
            if len(operations) >= 4096:
                raise SocialError('帮派操作记录已满。')
            operations[token] = dict(action=family_manor.RENAME_ACTION, family_id=guild, at=now)
            world['names'][territory] = [name, now]
            commit_family_saves(self.root, [(store, proposed)], manor_state=world)
            self.emit('family_manor_renamed', actor=self.actor, site=territory, name=name)

    def repair_manor(self, token):
        from native_purchase_store import PurchaseStore, commit_family_saves, purchase_save_guard

        store = self.mall.store
        with self.lock, purchase_save_guard:
            self._current_save()
            now = int(store.wall_clock())
            actors, families = _world(self.root, current_role=self.role, current_social=store.state.social)
            family, member = next(((guild, member) for guild in families.values() for member in guild['members']
                                   if member['id'] == self.actor), (None, None))
            if member is None or member['duty'] not in manor_build.rules()['duties']:
                raise SocialError('总舵守备维修需要帮主或军师权限。')
            world, _ = self._settle_manor_bids(actors, families, now)
            social = store.state.social
            guild = family['id']
            previous = social['operations'].get(token)
            if previous is not None:
                if previous['action'] != manor_battle.REPAIR_ACTION or previous['family_id'] != guild:
                    raise SocialError('该守备维修请求已经处理。')
                return tuple(previous['repair'])
            site = next((site for site, owner in world['owners'].items() if owner == guild
                         and family_manor.sites()[site]['kind'] == 1 and family_manor.owner_camp(site, family)), None)
            if site is None:
                raise SocialError('仅能维修本帮占领的总舵。')
            fort = world['forts'].get(site)
            if fort is None or fort['hp'] == manor_battle.MORALE:
                raise SocialError('当前守备值已满。')
            day = day_start(now)
            if 'repair' in fort and fort['repair'][0] > day:
                raise SocialError('当前时间早于总舵维修账期。')
            count = manor_battle.repair_count(fort, now)
            if count == len(manor_battle.REPAIR_COST):
                raise SocialError('本日守备维修次数已用完。')
            fee = manor_battle.REPAIR_COST[count]
            if family['money'] < fee:
                raise SocialError('帮派资金不足。')
            if len(social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满。')

            leader = family['leader']
            proposed = copy.deepcopy(store.state)
            changes = [(store, proposed)]
            if leader == self.actor:
                payer = proposed
            else:
                holder = PurchaseStore(_path(self.root, leader), leader, store.policies,
                                       wall_clock=store.wall_clock, mono_clock=store.mono_clock)
                payer = copy.deepcopy(holder.state)
                changes.append((holder, payer))
            family_economy.debit(payer.social, fee)
            fort['hp'] = min(manor_battle.MORALE, fort['hp'] + manor_battle.REPAIR_HP[count])
            fort['repair'] = [day, count+1]
            proposed.social['operations'][token] = dict(action=manor_battle.REPAIR_ACTION, family_id=guild, at=now,
                                                        repair=[site, count+1])
            commit_family_saves(self.root, changes, manor_state=world)
            return site, count+1

    def hire_manor_guards(self, site, level, orders, map_id, token):
        from native_purchase_store import PurchaseStore, commit_family_saves, purchase_save_guard

        store = self.mall.store
        with self.lock, purchase_save_guard:
            self._current_save()
            social = store.state.social
            guild = social['family_id']
            previous = social['operations'].get(token)
            if previous is not None:
                if previous['action'] != manor_guards.HIRE_ACTION or previous['family_id'] != guild:
                    raise SocialError('该守卫雇佣请求已经在原帮派处理。')
                return
            travel = store.state.travel
            if map_id != manor_guards.rules()['sites'][str(site)]['map'] or travel['pending'] or travel['instance']:
                raise SocialError('请在领地所在的公开地图雇佣守卫。')
            now = int(store.wall_clock())
            actors, families = _world(self.root, current_role=self.role, current_social=social)
            family = families.get(guild)
            world, groups = self._settle_manor_bids(actors, families, now)
            if family is None or world['owners'].get(site) != guild or not family_manor.owner_camp(site, family):
                raise SocialError('仅可为本帮占领的领地雇佣守卫。')
            fight_day = day_start(now)-DAY
            contenders = groups.get((fight_day, site))
            if (contenders and manor_battle.fight_open(fight_day, now)
                    and contenders[0][1]['status'] == 'winner'):
                raise SocialError('领地挑战进行期间暂不能补招守卫。')
            estate = manor_build.project(family_manor.sites()[site], family.get('manor'), now)
            building = next((row for _, row in sorted(estate['buildings'].items(), key=lambda slot: int(slot[0]))
                             if row['kind'] == manor_guards.BUILDING_KIND), None)
            if building is None or building['level'] != level:
                raise SocialError('守卫建筑尚未完成或等级已变化。')

            roster, silver, funds = manor_guards.hire(site, level, world['guards'].get(site, {}), orders)
            balance = store.state.wallets.get('silver', 0)
            if balance < silver or family['money'] < funds:
                raise SocialError('雇佣所需的个人银两或帮派资金不足。')
            if len(store.state.social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满。')
            proposed = copy.deepcopy(store.state)
            changes = {self.actor: (store, proposed)}

            def draft(actor):
                if actor not in changes:
                    holder = PurchaseStore(_path(self.root, actor), actor, store.policies,
                                           wall_clock=store.wall_clock, mono_clock=store.mono_clock)
                    changes[actor] = holder, copy.deepcopy(holder.state)
                return changes[actor][1]

            family_economy.debit(draft(family['leader']).social, funds)
            proposed.wallets['silver'] = balance-silver
            proposed.social['operations'][token] = dict(action=manor_guards.HIRE_ACTION, family_id=guild, at=now)
            if union_id := family['union_id']:
                unions, _ = family_union.project(actors, families)
                owner, _, _ = unions[union_id]
                record = draft(owner).social['family_union']['owned'][f'{union_id:016x}']
                family_union.record_event(record, 'hire', now, site, family['name'], self.role['name'],
                                          [list(row) for row in orders])
            world['guards'][site] = roster
            commit_family_saves(self.root, list(changes.values()), manor_state=world)
            self.emit('family_manor_guards_hired', actor=self.actor, site=site, orders=orders, silver=silver, funds=funds)

    def family_manor_info(self, mid, *, site=0):
        from native_purchase_store import purchase_save_guard

        store = self.mall.store
        with self.lock, purchase_save_guard:
            now = int(store.wall_clock())
            actors, families = _world(self.root, current_role=self.role, current_social=store.state.social)
            world, groups = self._settle_manor_bids(actors, families, now)
            if mid in (manor_battle.HISTORY_REQ, manor_battle.RECORD_REQ):
                return family_manor.reply(mid, site=site, world=world)
            unions, _ = family_union.project(actors, families)
            owners = {}
            for territory, guild_id in world['owners'].items():
                guild = families.get(guild_id)
                if guild is None or not family_manor.owner_camp(territory, guild):
                    continue
                union_id = guild['union_id']
                group = None
                if union_id:
                    _, record, members = unions[union_id]
                    group = (union_id, record, members[0])
                owners[territory] = (guild, group)
            battles = {}
            contributions = {}
            if mid in (family_manor.LIST_REQ, family_manor.INFO_REQ):
                raids = manor_bids.bid_rows(families, manor_raid.LEDGER)
                union_names = {family['id']: (family['union_id'], family['union_name'])
                               for family in families.values() if family['union_id']}
                for territory in (owners if mid == family_manor.LIST_REQ else (site,)):
                    if territory not in owners:
                        continue
                    kind = manor_bids.SITE_TYPES[family_manor.sites()[territory]['kind']]
                    day, rows = manor_bids.displayed(groups, territory, kind, now)
                    challenge = manor_bids.encode_battle(kind, day, rows, now, union_names)
                    battles[territory] = (manor_raid.encode(territory, raids, now, union_names, world['raids']), *challenge[1:])
                    if territory in world['forts']:
                        contributions[territory] = manor_battle.contribution_rows(world['forts'][territory], families)
            if mid == family_manor.INFO_REQ and site in world['guards']:
                from family_manor_guards import living, totals

                date = day_start(now)-DAY
                challengers = groups.get((date, site))
                if challengers and manor_battle.fight_open(date, now):
                    attacker, bid = challengers[0]
                    if bid['status'] == 'winner' and bid['target'] == world['owners'][site]:
                        damage = totals(manor_battle.instance_id(date, site), (attacker, bid['target']), actors)
                        world['guards'][site] = living(world['guards'][site], damage)
            return family_manor.reply(mid, site=site, distributed_at=world['distributed_at'], owners=owners,
                                      battles=battles, contributions=contributions, now=now, world=world)

    def manage_manor_building(self, mid, request, token):
        from native_purchase_store import PurchaseStore, commit_family_saves, purchase_save_guard

        store = self.mall.store
        with self.lock, purchase_save_guard:
            self._current_save()
            now = int(store.wall_clock())
            social = store.state.social
            actors, families = _world(self.root, current_role=self.role, current_social=social, now=now)
            family, member = next(((family, member) for family in families.values() for member in family['members']
                                   if member['id'] == self.actor), (None, None))
            if member is None or member['duty'] not in manor_build.rules()['duties']:
                raise SocialError('需要本帮帮主或军师权限。')
            world, _ = self._settle_manor_bids(actors, families, now)
            social = store.state.social
            site = next((site for site, guild in world['owners'].items() if guild == family['id']
                         and family_manor.owner_camp(site, family)), None)
            if site is None:
                raise SocialError('本帮尚未占领领地。')
            action = manor_build.ACTIONS[mid]
            previous = social['operations'].get(token)
            if previous is not None:
                if previous['action'] != action or previous['family_id'] != family['id']:
                    raise SocialError('该领地请求已经处理。')
                return site, *previous['building']
            if len(social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满。')
            state = manor_build.project(family_manor.sites()[site], family.get('manor'), now)
            if mid == manor_build.RUIN_REQ and family['union_id']:
                unions, _ = family_union.project(actors, families)
                record = unions[family['union_id']][1]
                ledger = record.get('production')
                entry = ledger['buildings'].get(manor_production.key(site, request['slot'])) if ledger else None
                if entry is not None and any(job[2] > now for job in entry['queue']):
                    raise SocialError('歃血堂还有未完成的生产订单。')
            fee, power, level = manor_build.apply(state, mid, request, now, family['money'], family['power'])
            structure = state['buildings'].get(str(request.get('slot')))
            kind = structure['kind'] if structure is not None else 0
            proposed = copy.deepcopy(store.state)
            leader = family['leader']
            if leader == self.actor:
                holder, owner_state = store, proposed
            else:
                holder = PurchaseStore(_path(self.root, leader), leader, store.policies,
                                       wall_clock=store.wall_clock, mono_clock=store.mono_clock)
                owner_state = copy.deepcopy(holder.state)
            if fee:
                family_economy.debit(owner_state.social, fee)
            if power:
                ledger = owner_state.social['family_free_war']
                day = day_start(now)
                if ledger['day'] > day:
                    raise SocialError('当前时间早于行动力账期。')
                ledger.update(day=day, power=family['power']-power)
            owner_state.social['owned_family']['manor'] = state
            proposed.social['operations'][token] = dict(action=action, family_id=family['id'], at=now,
                                                        building=[kind, level])
            if leader == self.actor:
                store._commit(proposed)
            else:
                commit_family_saves(self.root, [(store, proposed), (holder, owner_state)])
            return site, kind, level

    def _settle_manor_production(self, union_id, owner, record, now):
        from native_purchase_store import PurchaseStore, commit_family_saves

        ledger = record.get('production')
        if ledger is None or not manor_production.due(ledger, now):
            return record
        store = self.mall.store
        holder = (store if owner == self.actor else PurchaseStore(_path(self.root, owner), owner, store.policies,
                                                                   wall_clock=store.wall_clock, mono_clock=store.mono_clock))
        proposed = copy.deepcopy(holder.state)
        updated = proposed.social['family_union']['owned'][f'{union_id:016x}']
        manor_production.settle(updated['production'], now)
        commit_family_saves(self.root, [(holder, proposed)])
        return updated

    def manage_manor_production(self, mid, request, token):
        from native_purchase_store import PurchaseStore, commit_family_saves, purchase_save_guard

        store = self.mall.store
        with self.lock, purchase_save_guard:
            now = int(store.wall_clock())
            social = store.state.social
            actors, families = _world(self.root, current_role=self.role, current_social=social)
            own = next((family for family in families.values()
                        if any(member['id'] == self.actor for member in family['members'])), None)
            if own is None or not own['union_id']:
                raise SocialError('加入帮派联盟后才能使用歃血堂与联盟礼盒仓库。')
            union_id = own['union_id']
            unions, _ = family_union.project(actors, families)
            owner, record, members = unions[union_id]
            if mid == manor_production.STOCK_REQ:
                record = self._settle_manor_production(union_id, owner, record, now)
                return [manor_production.stock(record.get('production', manor_production.initial())['stock'])]

            self._current_save()
            if mid in manor_production.ACTIONS:
                world, _ = self._settle_manor_bids(actors, families, now)
            union_key = f'{union_id:016x}'
            proposed = copy.deepcopy(store.state)
            holder = (store if owner == self.actor else PurchaseStore(_path(self.root, owner), owner, store.policies,
                                                                       wall_clock=store.wall_clock, mono_clock=store.mono_clock))
            union_state = proposed if owner == self.actor else copy.deepcopy(holder.state)
            updated = union_state.social['family_union']['owned'][union_key]
            ledger = updated.setdefault('production', manor_production.initial())
            manor_production.settle(ledger, now)

            if mid == manor_production.GIVE_REQ:
                people, duties, _, _ = _union_roster(actors, record, members)
                if not family_union.permits(record, duties.get(self.actor, family_union.NO_DUTY), 'bDist'):
                    raise SocialError('当前联盟职位没有礼盒分配权限。')
                sent = proposed.social['gift_depot']['sent']
                if token in sent:
                    return [manor_production.given(**request),
                            manor_production.stock(record.get('production', manor_production.initial())['stock'])]
                recipient, item, count, reason = (request[name] for name in ('recipient', 'item', 'count', 'reason'))
                if recipient not in people:
                    raise SocialError('只能向当前联盟成员分配礼盒。')
                if item != manor_production.ITEM or not 1 <= count <= ledger['stock']:
                    raise SocialError('联盟礼盒数量不足或物品无效。')
                week = week_start(now)
                given = sum(amount for actor in actors.values() for batch in actor['gift_depot']['sent'].values()
                            if week <= batch['at'] <= now for rid, tid, amount, _ in batch['rows']
                            if rid == recipient and tid == item)
                if given+count > family_gift_depot.rules()['gift_limits'][str(item)][1]:
                    raise SocialError('成员的礼盒领取次数将超出本周上限。')
                sent[token] = dict(family=f"{own['id']:016x}", union=union_key, at=now,
                                   rows=[[recipient, item, count, reason]])
                ledger['stock'] -= count
                family_union.record_event(updated, 'gift', now, self.actor, people[recipient][0]['name'], item, count, reason)
                packets = [manor_production.given(**request), manor_production.stock(ledger['stock'])]
            else:
                member = next(row for row in own['members'] if row['id'] == self.actor)
                if member['duty'] not in manor_production.DUTIES:
                    raise SocialError('当前帮派职位没有歃血堂生产权限。')
                action = manor_production.ACTIONS[mid]
                operations = proposed.social['operations']
                if token in operations:
                    return [manor_production.result(mid)]
                if len(operations) >= 4096:
                    raise SocialError('帮派操作记录已满。')
                site = next((site for site, guild in world['owners'].items() if guild == own['id']
                             and family_manor.owner_camp(site, own)), None)
                if site is None:
                    raise SocialError('本帮尚未占领地盘。')
                manor = manor_build.project(family_manor.sites()[site], own.get('manor'), now)
                slot = request['slot']
                building = manor['buildings'].get(str(slot))
                if building is None or building['kind'] != manor_production.KIND or not building['level']:
                    raise SocialError('该槽位没有建成的歃血堂。')
                balance = updated.get('money', 0)
                if mid == manor_production.START_REQ:
                    balance = manor_production.start(ledger, site, slot, own['id'], building['level'], now,
                                                     balance, request['item'], request['count'])
                else:
                    balance = manor_production.cancel(ledger, site, slot, own['id'], now, balance)
                updated['money'] = balance
                operations[token] = dict(action=action, family_id=own['id'], at=now)
                packets = [manor_production.result(mid), family_manor.reply(family_manor.BUILDINGS_REQ, site=site,
                           owners={site: (own, (union_id, updated, members[0]))}, now=now)]
            if owner == self.actor:
                store._commit(proposed)
            else:
                commit_family_saves(self.root, [(store, proposed), (holder, union_state)])
            return packets

    def manage_manor_quest(self, mid, *, slot=0, quest=0, field_goal=None):
        from native_purchase_store import PurchaseError, PurchaseStore, commit_family_saves, purchase_save_guard

        store = self.mall.store
        querying = mid == manor_quest.INFO_REQ
        with self.lock, purchase_save_guard:
            if not querying:
                self._current_save()
            now = int(store.wall_clock())
            social = store.state.social
            actors, families = _world(self.root, current_role=self.role, current_social=social)
            family, member = next(((family, member) for family in families.values() for member in family['members']
                                   if member['id'] == self.actor), (None, None))
            family_id = family['id'] if family is not None else 0
            site = None
            if family is not None and now >= manor_quest.UNLOCK_AT:
                world, _ = self._settle_manor_bids(actors, families, now)
                social = store.state.social
                site = next((territory for territory, guild in world['owners'].items() if guild == family_id
                             and family_manor.owner_camp(territory, family)), None)
            membership = _membership_key(social, family_id, member['joined_at']) if member is not None else None
            state = manor_quest.state(social['manor_quest'], now, family_id, membership)
            active = state['active']
            if active is not None and active['site'] != site:
                active = state['active'] = None
            if querying and active is None:
                return [manor_quest.info(state, now)]
            if site is None:
                raise SocialError('地盘委任开放后须由占领领地的帮派成员接取。')

            config = manor_build.rules()
            manor = manor_build.project(family_manor.sites()[site], family.get('manor'), now)
            slots = config['slots'][str(site)]
            union_id = family['union_id']
            if querying:
                rewards = manor_quest.rewards_for(active, manor, state, bool(union_id))[-1]
                return [manor_quest.info(state, now, rewards)]

            changes = {self.actor: (store, copy.deepcopy(store.state))}

            def draft(actor):
                if actor not in changes:
                    peer = PurchaseStore(_path(self.root, actor), actor, store.policies,
                                         wall_clock=store.wall_clock, mono_clock=store.mono_clock)
                    changes[actor] = peer, copy.deepcopy(peer.state)
                return changes[actor][1]

            proposal = draft(self.actor)
            proposal.social['manor_quest'] = state
            if mid == manor_quest.ACCEPT_REQ:
                if active is not None:
                    if active['slot'] != slot:
                        raise SocialError('请先提交或放弃当前地盘委任。')
                    rewards = manor_quest.rewards_for(active, manor, state, bool(union_id))[-1]
                    return [manor_quest.result(mid, slot, active=active, rewards=rewards)]
                if manor_quest.cooldown(state, now)[1]:
                    raise SocialError('地盘委任冷却已满，请稍后领取。')
                key = str(slot)
                if key not in slots:
                    raise SocialError('该委任槽位不属于本帮领地。')
                spec = slots[key]
                main = max((row['level'] for k, row in manor['buildings'].items() if not slots[k]['main']), default=0)
                if main < spec['main'] or manor_build.manor_level(manor) < spec['manor']:
                    raise SocialError('该地盘建筑槽位尚未解锁。')
                primary = not spec['main']
                if primary and social['family_id'] != family_id:
                    raise SocialError('请先确认当前帮派成员身份。')
                level = manor['buildings'].get(key, {}).get('level', 0)
                state['active'] = active = manor_quest.assign(
                    state, actor=self.actor, level=self.role['level'], family=family_id,
                    membership=membership, site=site, slot=slot, building_level=level, now=now,
                    primary=primary)
                rewards = manor_quest.rewards_for(active, manor, state, bool(union_id))[-1]
                responses = [manor_quest.result(mid, slot, active=active, rewards=rewards),
                             manor_quest.info(state, now, rewards)]
            else:
                if active is None or active['slot'] != slot or mid == manor_quest.SUBMIT_REQ and active['quest'] != quest:
                    raise SocialError('没有可操作的对应地盘委任。')
                state['active'] = None
                if mid == manor_quest.DISCARD_REQ:
                    responses = [manor_quest.result(mid, slot), manor_quest.info(state, now)]
                else:
                    rules = manor_quest.rules()
                    row, common = rules['quests'][str(quest)], rules['common']
                    if 'related' in active:
                        if field_goal is None or field_goal[0] != active:
                            raise SocialError('请先完成主建筑委任的外出目标。')
                        point = field_goal[1]
                        linked = rules['linked'][str(active['related'])]
                        if len(linked['targets']) == 2 and not active['point']:
                            state['active'] = dict(active, point=point)
                            store._commit(proposal)
                            return []
                        if point != active['point']:
                            raise SocialError('请在原采集点拾取委任材料。')
                    else:
                        try:
                            store._consume_exchange_items(proposal, active['item'], row['quantity'])
                        except PurchaseError as error:
                            raise SocialError('背包中没有足够的委任材料。') from error
                    contribution, exp, cost, extra, fund, _ = manor_quest.rewards_for(active, manor, state, bool(union_id))
                    key = f'{family_id:016x}'
                    contributions = proposal.social['item_contributions']
                    contributions[key] = contributions.get(key, 0) + contribution
                    multiple = manor_quest.multiplier(state)
                    state['completed'] += 1
                    state['cooldown'] = min(now+common['max_cd'], max(now, state['cooldown'])+common['step'])
                    if cost:
                        state['build'] += 1
                        manor['exp'] += exp
                        manor['build_points'] -= cost
                        draft(family['leader']).social['owned_family']['manor'] = manor
                    if extra:
                        state['extra'] += 1
                    if fund[0]:
                        unions, _ = family_union.project(actors, families)
                        owner = unions[union_id][0]
                        record = draft(owner).social['family_union']['owned'][f'{union_id:016x}']
                        for field, amount in zip(family_union.TREASURY_FIELDS, fund):
                            record[field] = record.get(field, 0) + amount
                    expires, full = manor_quest.cooldown(state, now)
                    responses = [manor_quest.result(mid, slot, quest, expires=expires, full=full, multiple=multiple),
                                 manor_quest.info(state, now)]
                    if cost:
                        responses.append(manor_quest.build_reward(quest, slot, exp, cost))
                    if 'item' in active:
                        responses.extend(self.mall.snapshot_packets(proposal))
            if len(changes) == 1:
                store._commit(proposal)
            else:
                commit_family_saves(self.root, list(changes.values()))
            return responses

    def family_union_events(self, category, cursor, count):
        from family_protocol import LOCAL_REJECT
        from native_purchase_store import purchase_save_guard

        with self.lock, purchase_save_guard:
            family, _, actors = self._activity_context()
            if family is None or not family['union_id']:
                return family_union.build_events(category, error=LOCAL_REJECT)
            key = f"{family['union_id']:016x}"
            records = (social['family_union']['owned'] for social in actors.values())
            record = next(owned[key] for owned in records if key in owned)
            return family_union.event_page(record, category, cursor, count)

    def family_union_roster(self, mid, request):
        from family_protocol import LOCAL_REJECT
        from native_purchase_store import purchase_save_guard

        store = self.mall.store
        with self.lock, purchase_save_guard:
            actors, families = _world(self.root, current_role=self.role, current_social=store.state.social)
            unions, _ = family_union.project(actors, families)
            for union_id, (_, record, members) in unions.items():
                people, _, elites, admins = _union_roster(actors, record, members)
                if self.actor not in people:
                    continue
                if mid == family_union.ELITES_REQ:
                    return family_union.build_elites(tuple(sorted(elites)))
                if request['target'] != union_id:
                    break
                if mid == family_union.DKP_ADMINS_REQ:
                    return family_union.build_dkp_admins(tuple(sorted(admins)))
                rows = [(rid, member['name'], family['id'], rid in elites)
                        for rid, (family, member) in sorted(people.items())
                        if mid == family_union.ACTORS_REQ or rid in family['elites']]
                return family_union.build_roster(mid, union_id, rows)
            if mid == family_union.ELITES_REQ:
                return family_union.build_elites((), LOCAL_REJECT)
            if mid == family_union.DKP_ADMINS_REQ:
                return family_union.build_dkp_admins((), LOCAL_REJECT)
            return family_union.build_roster(mid, request['target'], (), LOCAL_REJECT)

    def manage_family_union_economy(self, mid, request, request_key):
        from family_protocol import valid_badge_word
        from native_purchase_store import PurchaseStore, commit_family_saves, purchase_save_guard

        store = self.mall.store
        checking = mid in family_union.CHECKS
        distributing = mid in family_union.DISTRIBUTIONS
        with self.lock, purchase_save_guard:
            self._current_save()
            social = store.state.social
            if not checking:
                action = family_union.MUTATIONS[mid]
                receipt = social['operations'].get(request_key)
                if receipt is not None:
                    if receipt['action'] != action:
                        raise SocialError('该帮派联盟请求已处理。')
                    return
                if len(social['operations']) >= 4096:
                    raise SocialError('帮派操作记录已满。')
            now = int(store.wall_clock())
            actors, families = _world(self.root, current_role=self.role, current_social=social)
            own, operator = next(((family, member) for family in families.values() for member in family['members']
                                  if member['id'] == self.actor), (None, None))
            if own is None or not own['union_id']:
                raise SocialError('当前角色未加入帮派联盟。')
            unions, _ = family_union.project(actors, families)
            union_id = own['union_id']
            owner, record, members = unions[union_id]
            cfg = family_union.rules()
            money = record.get('money', 0)
            updates = {}
            if distributing:
                currency, flag, treasury, limit = (
                    ('money', 'bDistMoney', 'treasury_money', 2**63-1) if mid == family_union.DIST_MONEY_REQ else
                    ('jade', 'bDistJade', 'treasury_jade', 2**31-1))
                _, duties, _, _ = _union_roster(actors, record, members)
                if not family_union.permits(record, duties.get(self.actor, family_union.NO_DUTY), flag):
                    raise SocialError('当前联盟职务没有分配这项激励金库资源的权限。')
                recipients = {family['id']: family for family in members}
                shares = request['shares']
                if not shares.keys() <= recipients.keys():
                    raise SocialError('只能向当前联盟的成员帮派分配资源。')
                total = sum(shares.values())
                balance = record.get(treasury, 0)
                if total > balance:
                    raise SocialError('帮派联盟激励金库资金不足。' if currency == 'money' else '帮派联盟激励金库玉石不足。')
                if any(recipients[guild][currency]+amount > limit for guild, amount in shares.items()):
                    raise SocialError('分配后有帮派的资源将超出上限。')
                updates[treasury] = balance-total
            elif mid == family_union.PAYUP_REQ:
                if operator['duty'] not in family_union.PAYUP_DUTIES:
                    raise SocialError('只有帮主和军师可以向联盟上缴帮派资金。')
                amount = request['amount']
                if amount <= 0 or amount > own['money'] or money+amount > 2**63-1:
                    raise SocialError('本帮可用资金不足或联盟资金将超出上限。')
                updates['money'] = money+amount
            elif mid == family_union.BUY_POWER_REQ:
                if self.actor not in {family['leader'] for family in members}:
                    raise SocialError('联盟行动力由龙首或副龙首购买。')
                day, balance, bought = family_union.power_account(record, now)
                if day < record.get('power_account', (day_start(record['created_at']),))[0]:
                    raise SocialError('当前时间早于联盟行动力账期。')
                if bought >= cfg['iPowerBuyLimit']:
                    raise SocialError('今日联盟行动力购买次数已用完。')
                if balance+cfg['iPowerBuyCount'] > cfg['iPowerMax']:
                    raise SocialError('购买后将超出联盟行动力上限。')
                fee = family_union.power_prices()[bought]
                if money < fee:
                    raise SocialError(f'联盟资金不足，购买行动力需要{fee}资金。')
                updates.update(money=money-fee, power_account=[day, balance+cfg['iPowerBuyCount'], bought+1])
            elif mid in (family_union.SET_BADGE_REQ, family_union.CHECK_BADGE_REQ):
                _, duties, _, _ = _union_roster(actors, record, members)
                duty = duties.get(self.actor, family_union.NO_DUTY)
                if not family_union.permits(record, duty, 'bBadge'):
                    raise SocialError('当前联盟职务没有修改联盟徽字的权限。')
                word = request['word']
                if not valid_badge_word(word):
                    raise SocialError('联盟徽字须为一至两个汉字。')
                if word == record['word']:
                    raise SocialError('本联盟已使用该徽字。')
                pending = (row for state in actors.values()
                           if (row := state['family_union']['pending']) is not None
                           and row['at'] <= now < row['at']+family_union.CREATION_SECONDS)
                if family_union.badge_taken(unions, pending, word):
                    raise SocialError('该联盟徽字已被使用。')
                if checking:
                    return
                fee = cfg['iSetBadgeMoney']
                if money < fee:
                    raise SocialError(f'联盟资金不足，修改徽字需要{fee}资金。')
                updates.update(word=word, money=money-fee)
            else:
                if members[0]['leader'] != self.actor:
                    raise SocialError('只有龙首可以修改帮派联盟名称。')
                name = request['name']
                if not family_union.valid_name(name):
                    raise SocialError('帮派联盟名称须为汉字，最长31字节。')
                if (any(current['name'] == name for _, current, _ in unions.values())
                        or any((pending := state['family_union']['pending']) is not None and pending['name'] == name
                               and pending['at'] <= now < pending['at']+family_union.CREATION_SECONDS
                               for state in actors.values())):
                    raise SocialError('该帮派联盟名称已被使用。')
                if checking:
                    return
                fee = cfg['iSetNameMoney']
                if money < fee:
                    raise SocialError(f'联盟资金不足，改名需要{fee}资金。')
                updates.update(name=name, money=money-fee)

            changes = {self.actor: (store, copy.deepcopy(store.state))}

            def draft(actor):
                if actor not in changes:
                    peer = PurchaseStore(_path(self.root, actor), actor, store.policies,
                                         wall_clock=store.wall_clock, mono_clock=store.mono_clock)
                    changes[actor] = peer, copy.deepcopy(peer.state)
                return changes[actor][1].social

            changed = draft(owner)['family_union']['owned'][f'{union_id:016x}']
            changed.update(updates)
            if distributing:
                for guild, amount in shares.items():
                    if amount:
                        recipient = recipients[guild]
                        draft(recipient['leader'])['owned_family'][currency] += amount
                        money, jade = (amount, 0) if currency == 'money' else (0, amount)
                        family_union.record_event(changed, 'distribute', now, self.role['name'], recipient['name'],
                                                  money, jade)
            elif mid == family_union.PAYUP_REQ:
                family_economy.debit(draft(own['leader']), amount)
                family_union.record_event(changed, 'payup', now, own['name'], amount)
            draft(self.actor)['operations'][request_key] = dict(action=action, family_id=own['id'], at=now)
            if len(changes) == 1:
                store._commit(changes[self.actor][1])
            else:
                commit_family_saves(self.root, list(changes.values()))
            self.emit('social_family_union_economy_changed', actor=self.actor, action=action, union_id=union_id)

    def manage_family_union_governance(self, mid, request, request_key, *, online=()):
        from native_purchase_store import PurchaseStore, commit_family_saves, purchase_save_guard

        store = self.mall.store
        action = family_union.GOVERNANCE[mid]
        with self.lock, purchase_save_guard:
            self._current_save()
            social = store.state.social
            receipt = social['operations'].get(request_key)
            if receipt is not None:
                if receipt['action'] != action:
                    raise SocialError('该帮派联盟操作已处理。')
                return
            if len(social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满。')
            actors, families = _world(self.root, current_role=self.role, current_social=social)
            own = next((family for family in families.values()
                        if any(member['id'] == self.actor for member in family['members'])), None)
            if own is None or not own['union_id']:
                raise SocialError('当前角色未加入帮派联盟。')
            union_id = own['union_id']
            active, _ = family_union.project(actors, families)
            owner, record, members = active[union_id]
            people, duties, elites, admins = _union_roster(actors, record, members)
            duty = duties.get(self.actor, family_union.NO_DUTY)
            dkp_admin_change = mid in family_union.DKP_ADMIN_ACTIONS
            if mid == family_union.TRANSFER_REQ:
                target = request['target']
                if duty != family_union.LEADER or duties.get(target) != family_union.VICE:
                    raise SocialError('龙首只能将职位移交给本联盟的副龙首。')
                if target not in online:
                    raise SocialError('该副龙首当前不在线。')
            elif dkp_admin_change:
                if duty != family_union.LEADER:
                    raise SocialError('只有龙首可以任免联盟DKP管理员。')
            else:
                flag = {family_union.DUTY_REQ: 'bDuty', family_union.AUTH_REQ: 'bAuth'}.get(mid, 'bElite')
                if not family_union.permits(record, duty, flag):
                    raise SocialError('当前联盟职务没有执行此操作的权限。')

            changes = {self.actor: (store, copy.deepcopy(store.state))}

            def draft(actor):
                if actor not in changes:
                    holder = PurchaseStore(_path(self.root, actor), actor, store.policies,
                                           wall_clock=store.wall_clock, mono_clock=store.mono_clock)
                    changes[actor] = holder, copy.deepcopy(holder.state)
                return changes[actor][1].social

            def binding(actor):
                family, member = people[actor]
                return [family['id'], *_membership_key(actors[actor], family['id'], member['joined_at'])]

            roster = draft(owner)['family_union']['owned'][f'{union_id:016x}']
            now = int(store.wall_clock())
            if mid == family_union.TRANSFER_REQ:
                new_home = people[target][0]['id']
                roster['members'] = [new_home, *(family['id'] for family in members if family['id'] != new_home)]
                family_union.record_event(roster, 'transfer', now, self.role['name'], people[target][1]['name'], duty)
            else:
                settings = roster.setdefault('governance', dict(duties={}, elites={}, auth={}))
                if mid == family_union.AUTH_REQ:
                    destination = request['duty']
                    if destination <= duty:
                        raise SocialError('只能修改比自己低的联盟职务权限。')
                    settings['auth'][str(destination)] = request['mask']
                else:
                    targets = set(request['actors'])
                    if not targets <= people.keys():
                        raise SocialError('请选择本联盟的角色。')
                    if mid == family_union.DUTY_REQ:
                        destination = request['duty']
                        if destination <= duty or any(duties.get(rid, family_union.NO_DUTY) <= duty
                                                      or duties.get(rid) in (family_union.LEADER, family_union.VICE)
                                                      for rid in targets):
                            raise SocialError('只能任免比自己低的联盟职务。')
                        if destination == family_union.ELDER and any(rid not in people[rid][0]['elites'] for rid in targets):
                            raise SocialError('联盟长老必须是现任帮派精英。')
                        appointed = {rid: role for rid, role in duties.items()
                                     if role in (family_union.ELDER, family_union.SPECIAL) and rid not in targets}
                        if destination != family_union.NO_DUTY:
                            appointed.update((rid, destination) for rid in targets)
                            if sum(role == destination for role in appointed.values()) > family_union.duty_rules()[destination][0]:
                                raise SocialError('该联盟职务没有足够的空缺。')
                        settings['duties'] = {f'{rid:016x}': [*binding(rid), role] for rid, role in sorted(appointed.items())}
                        for rid in sorted(targets):
                            previous = duties.get(rid, family_union.NO_DUTY)
                            if previous != destination:
                                family_union.record_event(roster, 'duty', now, self.role['name'], people[rid][1]['name'],
                                                          previous, destination)
                    else:
                        if dkp_admin_change:
                            grant = mid == family_union.SET_DKP_ADMINS_REQ
                            if grant and self.actor in targets:
                                raise SocialError('龙首已拥有联盟DKP管理权限。')
                            current, field, notice = admins, 'dkp_admins', family_union.DKP_ADMIN_NFY
                            limit, label = family_union.MAX_DKP_ADMINS, '联盟DKP管理员'
                        else:
                            grant = mid == family_union.GRANT_ELITES_REQ
                            if grant and any(rid not in people[rid][0]['elites'] for rid in targets):
                                raise SocialError('联盟精英必须是现任帮派精英。')
                            current, field, notice = elites, 'elites', family_union.ELITE_NFY
                            limit, label = family_union.MAX_ELITES, '联盟精英'
                        appointed = (current | targets) if grant else (current - targets)
                        if len(appointed) > limit:
                            raise SocialError(f'{label}名额已满。')
                        settings[field] = {f'{rid:016x}': binding(rid) for rid in sorted(appointed)}
                        operator = people[self.actor][1]['name']
                        for rid in sorted(current ^ appointed):
                            notices = draft(rid)['family_union'].setdefault('notices', {})
                            if len(notices) >= 4096:
                                raise SocialError('帮派联盟的待发送通知已满。')
                            notices[request_key] = [notice, grant, operator]
            draft(self.actor)['operations'][request_key] = dict(action=action, family_id=own['id'], at=now)
            if len(changes) == 1:
                store._commit(changes[self.actor][1])
            else:
                commit_family_saves(self.root, list(changes.values()))
            self.emit('social_family_union_governance_changed', actor=self.actor, action=action, union_id=union_id)

    def friendship_view(self, *, notifications=False, include_aid=False):
        from native_purchase_store import purchase_save_guard

        store = self.mall.store
        with self.lock, purchase_save_guard:
            social = store.state.social
            friends, inquiries = (), []
            aiding, aided, aid_inquiries = [], [], []
            if social['family_id'] or social['applications']:
                actors, families = _world(self.root, current_role=self.role, current_social=social)
                own, member = next(((family, member) for family in families.values() for member in family['members']
                                    if member['id'] == self.actor), (None, None))
                if own is not None:
                    guild = own['id']
                    related = friendship.links(actors, families, guild)
                    friends = tuple(families[peer] for peer in sorted(related))
                    now = int(store.wall_clock())
                    if include_aid:
                        wars = list(free_war.active_wars(actors, families, now))
                        supporting, helpers = free_war_aid.relations(wars, families, guild)
                        aiding = [(families[peer], free_war.view(actors, families, peer, now, wars=supporting[peer]))
                                  for peer in sorted(supporting)]
                        aided = [families[peer] for peer in sorted(helpers)]
                    if notifications and member['duty'] in friendship.DUTIES:
                        for peer, sender in sorted(families.items()):
                            if peer != guild and peer not in related:
                                row = friendship.active_inquiry(actors, sender, guild, now)
                                if row is not None:
                                    inquiries.append((row['token'], peer, sender['name']))
                        if include_aid:
                            active_ids = {war_id for war_id, _, _ in wars}
                            for peer in sorted(related):
                                sender = families[peer]
                                row = free_war_aid.active_inquiry(actors, sender, guild, now)
                                if row is not None and active_ids.issuperset(row['wars']):
                                    aid_inquiries.append((row['token'], peer, sender['name'], any(row['fee'])))
            results = tuple(social['family_friend_results'].values()) if notifications else ()
            if results:
                self._current_save()
                proposed = copy.deepcopy(store.state)
                proposed.social['family_friend_results'].clear()
                store._commit(proposed)
            view = friends, inquiries, results
            return (*view, aiding, aided, aid_inquiries) if include_aid else view

    def manage_friendship(self, mid, request, request_key):
        from native_purchase_store import PurchaseStore, commit_family_saves, purchase_save_guard

        store = self.mall.store
        action = friendship.MUTATIONS[mid]
        with self.lock, purchase_save_guard:
            self._current_save()
            social = store.state.social
            receipt = social['operations'].get(request_key)
            if receipt is not None:
                if receipt['action'] != action:
                    raise SocialError('该友好帮派请求已处理。')
                return
            actors, families = _world(self.root, current_role=self.role, current_social=social)
            family = next((row for row in families.values()
                           if any(member['id'] == self.actor and member['duty'] in friendship.DUTIES
                                  for member in row['members'])), None)
            if family is None:
                raise SocialError('当前职务没有管理友好帮派的权限。')
            guild = family['id']
            if mid == friendship.ADD_REQ:
                peer = next((row for row in families.values() if row['name'] == request['name']), None)
            else:
                peer = families.get(request['target'])
            if peer is None or peer['id'] == guild:
                raise SocialError('请选择其他现存的帮派。')
            target = peer['id']
            if len(social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满。')
            now = int(store.wall_clock())
            related = friendship.links(actors, families, guild)
            if mid == friendship.ADD_REQ or mid == friendship.ANSWER_REQ and request['agree']:
                if target in related:
                    raise SocialError('双方已经是友好帮派。')
                if any({attacker, row['target']} == {guild, target}
                       for _, attacker, row in free_war.active_wars(actors, families, now)):
                    raise SocialError('双方正在自由宣战。')
                if len(related) >= friendship.LIMIT or len(friendship.links(actors, families, target)) >= friendship.LIMIT:
                    raise SocialError('双方至少有一帮的友好帮派名额已满。')

            changes = {self.actor: (store, copy.deepcopy(store.state))}

            def draft(actor):
                if actor not in changes:
                    holder = PurchaseStore(_path(self.root, actor), actor, store.policies,
                                           wall_clock=store.wall_clock, mono_clock=store.mono_clock)
                    changes[actor] = holder, copy.deepcopy(holder.state)
                return changes[actor][1].social

            if mid == friendship.ADD_REQ:
                if (friendship.active_inquiry(actors, family, target, now) is not None
                        or friendship.active_inquiry(actors, peer, guild, now) is not None):
                    raise SocialError('双方已有待答的友好帮派申请。')
                record = draft(family['leader'])['family_friendship']
                record['pending'] = {key: row for key, row in record['pending'].items()
                                     if int(key, 16) in families and now < row['at']+friendship.INQUIRY_SECONDS}
                record['pending'][f'{target:016x}'] = dict(actor=self.actor, at=now, token=request_key)
            elif mid == friendship.ANSWER_REQ:
                row = friendship.active_inquiry(actors, peer, guild, now)
                if row is None:
                    raise SocialError('这条友好帮派申请已失效。')
                record = draft(peer['leader'])['family_friendship']
                del record['pending'][f'{guild:016x}']
                agree = request['agree']
                if agree:
                    record['links'] = sorted([guild, *(fid for fid in record['links'] if fid in families)])
                if row['actor'] in actors:
                    draft(row['actor'])['family_friend_results'][row['token']] = agree
            else:
                holder = related.get(target)
                if holder is None:
                    raise SocialError('目标不是本帮的友好帮派。')
                linked = target if holder == family['leader'] else guild
                draft(holder)['family_friendship']['links'].remove(linked)
                for sender, recipient in ((family, target), (peer, guild)):
                    if f'{recipient:016x}' in actors[sender['leader']]['free_war_aid']['pending']:
                        del draft(sender['leader'])['free_war_aid']['pending'][f'{recipient:016x}']
            draft(self.actor)['operations'][request_key] = dict(action=action, family_id=guild, at=now)
            if len(changes) == 1:
                store._commit(changes[self.actor][1])
            else:
                commit_family_saves(self.root, list(changes.values()))
            self.emit('social_family_friendship_changed', actor=self.actor, family_id=guild, target=target, action=action)

    def family_free_war_view(self, *, include_aiding=False, include_union=False):
        with self.lock:
            store = self.mall.store
            social = store.state.social
            empty = ((), (), 0, 0, ()) if include_aiding else ((), (), 0, 0)
            if not social['family_id'] and not social['applications']:
                return (empty, None, ()) if include_union else empty
            actors, families = _world(self.root, current_role=self.role, current_social=social)
            family = next((row for row in families.values()
                           if any(member['id'] == self.actor for member in row['members'])), None)
            if family is None:
                return (empty, None, ()) if include_union else empty
            now = int(store.wall_clock())
            wars = list(free_war.active_wars(actors, families, now)) if include_union else None
            view = free_war.view(actors, families, family['id'], now, wars=wars)
            view = view if include_aiding else view[:4]
            if not include_union:
                return view
            offers = []
            if family['union_id'] and any(member['id'] == self.actor and member['duty'] in free_war.DUTIES
                                          for member in family['members']):
                for war_id, attacker, row in wars:
                    if families[attacker]['union_id'] == family['union_id']:
                        fee = family_union_war.active_offer(row, family, now)
                        if fee is not None:
                            offers.append((war_id, families[attacker], families[row['target']], fee))
            return view, family, offers

    def manage_family_union_war(self, mid, request, request_key):
        from native_purchase_store import PurchaseStore, commit_family_saves, purchase_save_guard

        store = self.mall.store
        with self.lock, purchase_save_guard:
            self._current_save()
            social = store.state.social
            actors, families = _world(self.root, current_role=self.role, current_social=social)
            family = next((row for row in families.values()
                           if any(member['id'] == self.actor and member['duty'] in free_war.DUTIES
                                  for member in row['members'])), None)
            if family is None:
                raise SocialError('当前职务没有管理帮派协战的权限。')
            guild, owner = family['id'], family['leader']
            changes = {self.actor: (store, copy.deepcopy(store.state))}

            def draft(actor):
                if actor not in changes:
                    peer = PurchaseStore(_path(self.root, actor), actor, store.policies,
                                         wall_clock=store.wall_clock, mono_clock=store.mono_clock)
                    changes[actor] = peer, copy.deepcopy(peer.state)
                return changes[actor][1].social

            if mid == family_union_war.AUTO_REQ:
                enabled = request['enabled']
                if enabled != family['auto_war']:
                    ledger = draft(owner)['family_free_war']
                    if enabled:
                        del ledger['auto']
                    else:
                        ledger['auto'] = False
                    if owner == self.actor:
                        store._commit(changes[self.actor][1])
                    else:
                        commit_family_saves(self.root, [changes[owner]])
                return enabled

            action = family_union_war.ANSWER_ACTION
            receipt = social['operations'].get(request_key)
            enter = request['enter']
            if receipt is not None:
                if receipt['action'] != action or receipt['family_id'] != guild:
                    raise SocialError('该协战请求已处理。')
                return self.family_for(self.actor) if enter else None
            if len(social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满。')
            now = int(store.wall_clock())
            wars = list(free_war.active_wars(actors, families, now))
            war_id = request['war_id']
            match = next((entry for entry in wars if entry[0] == war_id and entry[2]['target'] == request['target']), None)
            if match is None or families[match[1]]['union_id'] != family['union_id']:
                raise SocialError('这条联盟协战邀请已失效。')
            _, attacker, row = match
            quoted = family_union_war.active_offer(row, family, now)
            if quoted is None:
                raise SocialError('这条联盟协战邀请已失效。')

            key, declaring_leader = f'{war_id:016x}', families[attacker]['leader']
            active = draft(declaring_leader)['family_free_war']['records'][key]
            if enter:
                attack, defence = free_war.camps(attacker, row)
                if (guild in attack | defence or len(attack) > friendship.LIMIT
                        or free_war.aiding_count(wars, guild) >= free_war.AIDING_LIST_LIMIT
                        or family_union_war.overlaps((entry for entry in wars if entry[0] != war_id), {guild}, defence)):
                    raise SocialError('当前阵营无法接纳本帮协战。')
                state = actors[owner]
                ledger = state['family_free_war']
                payments = state['free_war_aid']['paid']
                day, power, count = free_war.accounting(ledger, family['created_at'], now, aid_payments=payments.values())
                cfg, costs = free_war.rules()
                if (len(payments) >= 4096 or family['level'] not in costs or count >= cfg['iDeclaredWartimes']
                        or list(free_war.paid_aid_cost(family['level'], count)) != quoted
                        or day < ledger['day'] or now < max(family['created_at'], ledger['last_declare'])):
                    raise SocialError('本帮的协战资格或费用已变化。')
                fee_power, fee_money = quoted
                if power < fee_power or family['money'] < fee_money:
                    raise SocialError(f'协战需要{fee_power}点行动力和{fee_money}帮派资金。')
                payer = draft(owner)
                family_economy.debit(payer, fee_money)
                payer['family_free_war'].update(day=day, power=power-fee_power, declared=count+1)
                payer['free_war_aid']['paid'][request_key] = now
                allies = active.setdefault('allies', dict(attack=[], defence=[]))
                allies['attack'] = sorted([*allies['attack'], guild])
                report_owner = next((actor for actor, state in actors.items() if key in state['free_war_reports']),
                                    declaring_leader)
                reports = draft(report_owner)['free_war_reports']
                if key not in reports:
                    reports[key] = free_war_report.record(families[attacker], families[row['target']], row['maps'],
                                                          row['starts'], row['ends'], aids=row.get('aids'))
                reports[key]['allies'] = copy.deepcopy(allies)
            fees = active['union_offer']['fees']
            del fees[f'{guild:016x}']
            if not fees:
                del active['union_offer']
            draft(self.actor)['operations'][request_key] = dict(action=action, family_id=guild, at=now)
            commit_family_saves(self.root, list(changes.values()))
            self.emit('social_family_union_war_answer', actor=self.actor, family_id=guild, war_id=war_id, entered=enter)
            return self.family_for(self.actor) if enter else None

    def manage_free_war_aid(self, mid, request, request_key):
        from native_purchase_store import PurchaseStore, commit_family_saves, purchase_save_guard

        store = self.mall.store
        action = free_war_aid.MUTATIONS[mid]
        with self.lock, purchase_save_guard:
            self._current_save()
            social = store.state.social
            receipt = social['operations'].get(request_key)
            if receipt is not None:
                if receipt['action'] != action:
                    raise SocialError('该帮派援助请求已处理。')
                return
            if len(social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满。')
            actors, families = _world(self.root, current_role=self.role, current_social=social)
            family = next((row for row in families.values()
                           if any(member['id'] == self.actor and member['duty'] in friendship.DUTIES
                                  for member in row['members'])), None)
            if family is None:
                raise SocialError('当前职务没有管理帮派援助的权限。')
            guild, peer = family['id'], request['target']
            if peer not in friendship.links(actors, families, guild):
                raise SocialError('只能与现有友好帮派互相援助。')
            sending = mid == free_war_aid.REQUEST
            requester, helper = (guild, peer) if sending else (peer, guild)
            sender, receiver = families[requester], families[helper]
            now = int(store.wall_clock())
            invitation = free_war_aid.active_inquiry(actors, sender, helper, now)
            if sending and invitation is not None:
                raise SocialError('已有待答的帮派援助邀请。')
            if not sending and invitation is None:
                raise SocialError('这条帮派援助邀请已失效。')

            if sending or request['agree']:
                wars = list(free_war.active_wars(actors, families, now))
                selected = free_war_aid.offer(wars, families, requester, helper)
                ids = [war_id for war_id, _, _ in selected]
                receiver_state = actors[receiver['leader']]
                ledger = receiver_state['family_free_war']
                day, power, count, fees = free_war_aid.cost(
                    receiver, ledger, receiver_state['free_war_aid']['paid'].values(), requester, selected, now)
                fee_power, fee_money = fees
                if not sending:
                    if ids != invitation['wars'] or list(fees) != invitation['fee']:
                        raise SocialError('援助场次或费用已变化，请重新邀请。')
                    if day < ledger['day'] or now < max(receiver['created_at'], ledger['last_declare']):
                        raise SocialError('当前时间早于援助帮派行动力账期。')
                    if power < fee_power or receiver['money'] < fee_money:
                        raise SocialError(f'援助需要{fee_power}点行动力和{fee_money}帮派资金。')

            changes = {self.actor: (store, copy.deepcopy(store.state))}

            def draft(actor):
                if actor not in changes:
                    holder = PurchaseStore(_path(self.root, actor), actor, store.policies,
                                           wall_clock=store.wall_clock, mono_clock=store.mono_clock)
                    changes[actor] = holder, copy.deepcopy(holder.state)
                return changes[actor][1].social

            pending = draft(sender['leader'])['free_war_aid']['pending']
            helper_key = f'{helper:016x}'
            if sending:
                related = friendship.links(actors, families, requester)
                for key, row in tuple(pending.items()):
                    if int(key, 16) not in related or now >= row['at'] + friendship.INQUIRY_SECONDS:
                        del pending[key]
                pending[helper_key] = dict(token=request_key, at=now, wars=ids, fee=list(fees))
            else:
                del pending[helper_key]
                if request['agree']:
                    for war_id, attacker, row in selected:
                        key = f'{war_id:016x}'
                        owner = families[attacker]['leader']
                        active = draft(owner)['family_free_war']['records'][key]
                        aides = active.setdefault('aids', dict(attack=[], defence=[]))
                        side = 'attack' if requester == attacker else 'defence'
                        aides[side] = sorted([*aides[side], helper])
                        report_owner = next((actor for actor, state in actors.items() if key in state['free_war_reports']),
                                            owner)
                        reports = draft(report_owner)['free_war_reports']
                        if key not in reports:
                            reports[key] = free_war_report.record(families[attacker], families[row['target']],
                                                                  row['maps'], row['starts'], row['ends'],
                                                                  allies=row.get('allies'))
                        reports[key]['aids'] = copy.deepcopy(aides)
                    if any(fees):
                        payer = draft(receiver['leader'])
                        family_economy.debit(payer, fee_money)
                        payer['free_war_aid']['paid'][invitation['token']] = now
                        payer['family_free_war'].update(day=day, power=power-fee_power, declared=count+1)
            draft(self.actor)['operations'][request_key] = dict(action=action, family_id=guild, at=now)
            if len(changes) == 1:
                store._commit(changes[self.actor][1])
            else:
                commit_family_saves(self.root, list(changes.values()))
            self.emit('social_family_free_war_aid_changed', actor=self.actor, family_id=guild, target=peer,
                      action=action)

    def manage_family_free_war(self, target, maps, request_key, *, finish):
        from native_purchase_store import PurchaseStore, commit_family_saves, purchase_save_guard

        store = self.mall.store
        with self.lock, purchase_save_guard:
            self._current_save()
            social = store.state.social
            action = 'free_war_finish' if finish else 'free_war_declare'
            receipt = social['operations'].get(request_key)
            if receipt is not None:
                if receipt['action'] != action:
                    raise SocialError('该自由宣战请求已处理。')
                return self.family_for(self.actor)
            actors, families = _world(self.root, current_role=self.role, current_social=social)
            family, operator = next(((row, member) for row in families.values() for member in row['members']
                                     if member['id'] == self.actor), (None, None))
            if operator is None or operator['duty'] not in free_war.DUTIES:
                raise SocialError('当前职务没有帮派宣战权限。')
            guild = family['id']
            opponent = families.get(target)
            if target == guild or opponent is None:
                raise SocialError('请选择其他现存的帮派。')
            if len(social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满。')
            config, costs = free_war.rules()
            now = int(store.wall_clock())
            owner = family['leader']
            ledger = actors[owner]['family_free_war']
            day, power, count = free_war.accounting(ledger, family['created_at'], now,
                                                    aid_payments=actors[owner]['free_war_aid']['paid'].values())
            if day < ledger['day'] or now < max(family['created_at'], ledger['last_declare']):
                raise SocialError('当前时间早于帮派行动力账期。')
            wars = list(free_war.active_wars(actors, families, now))
            pair = next((entry for entry in wars if {entry[1], entry[2]['target']} == {guild, target}), None)
            if finish:
                if pair is None:
                    raise SocialError('双方当前没有进行中的自由宣战。')
                if pair[2]['target'] != guild:
                    raise SocialError('只有被宣战帮派可以申请免战。')
                if now < pair[2]['starts'] + config['nAvoidStartTime']*60:
                    raise SocialError('宣战满30分钟后可提前停战。')
                if now >= pair[2]['ends'] - config['nAvoidEndTime']*60:
                    raise SocialError('宣战将于五分钟内结束，无需再次停战。')
                fee_power, fee_money = config['iFinishFreeWarPowerCost'], config['iFinishFreeWarMoneyCost']
            else:
                if family['level'] not in costs or opponent['level'] not in costs:
                    raise SocialError('自由宣战要求双方帮派至少达到5级。')
                if target in friendship.links(actors, families, guild):
                    raise SocialError('不能向友好帮派发起自由宣战。')
                if pair is not None:
                    raise SocialError('双方已经处于自由宣战中。')
                if len(ledger['records']) >= 4096 or count >= config['iDeclaredWartimes']:
                    raise SocialError('本帮已达到自由宣战次数上限。')
                if (sum(attacker == guild for _, attacker, _ in wars) >= free_war.LIST_LIMIT
                        or sum(row['target'] == target for _, _, row in wars) >= config['iDeclaredByFamilyMax']):
                    raise SocialError('当前自由宣战名单已满。')
                if ledger['last_declare'] and now < ledger['last_declare'] + free_war.DECLARE_DELAY:
                    raise SocialError('两次宣战应间隔至少五秒。')
                if maps and not set(maps) <= free_war.public_maps():
                    raise SocialError('所选地图未开放帮派自由宣战。')
                fee_power, fee_money = free_war.declaration_cost(family['level'], count, maps,
                                                                 family['alliance'] == opponent['alliance'])
                multiplier, extras = family_union_war.plan(actors, families, family, opponent, now)
                attack, defence = free_war.camps(guild, dict(target=target, **extras))
                if family_union_war.overlaps(wars, attack, defence):
                    raise SocialError('双方存在已经进行中的帮派自由宣战。')
                if any(free_war.aiding_count(wars, peer) >= free_war.AIDING_LIST_LIMIT
                       for peer in (attack | defence) - {guild, target}):
                    raise SocialError('联盟帮派的协战名单已满。')
                fee_power *= multiplier
                fee_money *= multiplier
            if power < fee_power or family['money'] < fee_money:
                raise SocialError(f'本帮需有{fee_power}点行动力和{fee_money}帮派资金。')

            changes = {self.actor: (store, copy.deepcopy(store.state))}

            def draft(actor):
                if actor not in changes:
                    peer = PurchaseStore(_path(self.root, actor), actor, store.policies,
                                         wall_clock=store.wall_clock, mono_clock=store.mono_clock)
                    changes[actor] = peer, copy.deepcopy(peer.state)
                return changes[actor][1].social

            payer = draft(owner)
            family_economy.debit(payer, fee_money)
            record = payer['family_free_war']
            record.update(day=day, power=power-fee_power, declared=count)
            draft(self.actor)['operations'][request_key] = dict(action=action, family_id=guild, at=now)
            if finish:
                war_id, attacker, _ = pair
                key = f'{war_id:016x}'
                declaring_leader = families[attacker]['leader']
                history = draft(declaring_leader)['family_free_war']['records'][key]
                history['ends'] = now + config['nAvoidEndTime']*60
                report_owner = next((actor for actor, state in actors.items() if key in state['free_war_reports']),
                                    declaring_leader)
                reports = draft(report_owner)['free_war_reports']
                if key not in reports:
                    reports[key] = free_war_report.record(families[attacker], families[history['target']],
                                                          history['maps'], history['starts'], history['ends'],
                                                          stopped_by=guild, aids=history.get('aids'),
                                                          allies=history.get('allies'))
                reports[key]['ends'] = history['ends']
                reports[key]['stopped_by'] = guild
            else:
                war_id = int.from_bytes(hashlib.sha256(guild.to_bytes(8, 'big') +
                                                      bytes.fromhex(request_key)).digest()[:8], 'big') or 1
                key = f'{war_id:016x}'
                ends = now + free_war.DURATION
                record['records'][key] = dict(target=target, maps=list(maps), starts=now, ends=ends, **extras)
                payer['free_war_reports'][key] = free_war_report.record(family, opponent, maps, now, ends,
                                                                       allies=extras.get('allies'))
                record.update(declared=count+1, last_declare=now)
            if len(changes) == 1:
                store._commit(changes[self.actor][1])
            else:
                commit_family_saves(self.root, list(changes.values()))
            self.emit('social_family_free_war_finished' if finish else 'social_family_free_war_declared',
                      actor=self.actor, family_id=guild, target=target, war_id=war_id, power=fee_power, money=fee_money)
            return self.family_for(self.actor)

    def family_free_war_report(self, mid, request):
        from family_protocol import LOCAL_REJECT
        from native_purchase_store import purchase_save_guard

        report = free_war_report
        with self.lock, purchase_save_guard:
            store = self.mall.store
            actors, families = _world(self.root, current_role=self.role, current_social=store.state.social)
            own = next((family['id'] for family in families.values()
                        if any(member['id'] == self.actor for member in family['members'])), 0)
            now = int(store.wall_clock())
            current = {}
            for war, attacker, row in free_war.active_wars(actors, families, now):
                attack, defence = free_war.camps(attacker, row)
                if own in attack:
                    current[war] = row['target']
                elif own in defence:
                    current[war] = attacker
            if mid == report.CURRENT_REQ:
                return report.build_current(sorted(current.items()))

            rows = {int(key, 16): row for social in actors.values() for key, row in social['free_war_reports'].items()
                    if own in report.participants(row)}
            # Older ledgers keep both guild identities while those guilds exist.
            for family in families.values():
                for key, row in actors[family['leader']]['family_free_war']['records'].items():
                    war = int(key, 16)
                    if war not in rows and own in set.union(*free_war.camps(family['id'], row)) and row['target'] in families:
                        rows[war] = report.record(family, families[row['target']], row['maps'], row['starts'], row['ends'],
                                                  aids=row.get('aids'), allies=row.get('allies'))
            for war, row in tuple(rows.items()):
                missing = {row['attack']['id'], row['defence']['id']} - families.keys()
                if missing and row['ends'] > now:
                    departed = max((operation['at'] for social in actors.values()
                                    for operation in social['operations'].values()
                                    if operation['action'] == 'leave' and operation['family_id'] in missing
                                    and row['starts'] <= operation['at'] <= now), default=row['starts'])
                    rows[war] = dict(row, ends=departed)

            def details(war, row):
                friendly, enemy = row['attack'], row['defence']
                if own not in (friendly['id'], *free_war.aides(row, 'attack')):
                    friendly, enemy = enemy, friendly
                score, members = report.tally(actors, war, row)
                return friendly, enemy, (score[friendly['id']], score[enemy['id']]), members

            if mid == report.HISTORY_REQ:
                completed = sorted(((war, row) for war, row in rows.items() if row['ends'] <= now),
                                   key=lambda item: (item[1]['ends'], item[0]), reverse=True)
                size = request['size']
                last_page = max(0, (len(completed)-1)//size)
                page = min(request['page'], last_page)
                visible = []
                for war, row in completed[page*size:(page+1)*size]:
                    friendly, enemy, score, _ = details(war, row)
                    visible.append((war, row, friendly, enemy, score))
                return report.build_history(page, last_page, visible)

            war = request['war']
            row = rows.get(war)
            eligible = war in current if mid == report.CURRENT_DETAIL_REQ else row is not None and row['ends'] <= now
            if row is None or not eligible:
                return report.build_detail(mid, war, error=LOCAL_REJECT)
            friendly, enemy, score, members = details(war, row)
            result = report.result_for(row, friendly['id'], score) if mid == report.HISTORY_DETAIL_REQ else report.NO_RESULT
            return report.build_detail(mid, war, friendly, enemy, score, members, result=result)

    def create_family(self, actor, request, *, request_key):
        from family_protocol import valid_badge_word

        self._owner(actor)
        if self.role['level'] < 30:
            raise SocialError('达到30级后才可创建帮派')
        name, word, logo = request['name'], request['word'], request['logo']
        try:
            social_state._text(name, 31, 'family.name')
            social_state._text(word, 6, 'family.word', empty=True)
            social_state._integer(logo, 0, 2**31 - 1, 'family.logo')
        except ValueError as error:
            raise SocialError(str(error)) from error
        if not name.strip():
            raise SocialError('帮派名称不能为空白')
        if word and not valid_badge_word(word):
            raise SocialError('帮派徽字须为一至两个汉字。')
        from native_purchase_store import purchase_save_guard

        with self.lock, purchase_save_guard:
            store = self.mall.store
            self._current_save()
            social = store.state.social
            if request_key in social['operations']:
                return dict(duplicate=True, family=self.family_for(actor))
            if len(social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满')
            if not social['alliance_id']:
                raise SocialError('请先加入盟会，再创建帮派')
            current = self.family_for(actor)
            if current is not None:
                if current['leader'] == actor and (current['name'], current['word'], current['logo']) == (name, word, logo):
                    raise SocialError('当前已创建该帮派')
                raise SocialError('当前已加入帮派')
            actors, families = _world(self.root, current_role=self.role, current_social=social)
            if any(family['name'] == name for family in families.values()):
                raise SocialError('本地已有同名帮派')
            if word and any(family['word'] == word for family in families.values()):
                raise SocialError('该帮派徽字已被使用。')
            if any(name in (row['old_name'], row['name']) for _, row in _family_renames(actors)):
                raise SocialError('该帮派名称已使用过')
            if sum(item.count for item in store.state.items
                   if type(item) is NormalItem and item.template_id == 2002063 and item.subtype == 0) < 1:
                raise SocialError('创建帮派需要建帮道具2002063一个')
            bound, silver = store.state.wallets.get('bound_silver', 0), store.state.wallets.get('silver', 0)
            if bound + silver < 150000:
                raise SocialError('创建帮派需要资金150000')
            family_id = uuid.uuid4().int & ((1 << 63) - 1)
            while not family_id or family_id in families:
                family_id = uuid.uuid4().int & ((1 << 63) - 1)
            now = int(store.wall_clock())
            family = dict(id=family_id, name=name, leader=actor, alliance=social['alliance_id'], logo=logo,
                          word=word, created_at=now, level=1, exp=0, money=0, jade=0,
                          health=family_health.rules()['default'], member_max=150)
            proposed = copy.deepcopy(store.state)
            store._consume_exchange_items(proposed, 2002063, 1)
            # 原条件检查两种银币合计；离线支付优先使用绑定银币。
            from_bound = min(bound, 150000)
            if from_bound:
                proposed.wallets['bound_silver'] = bound - from_bound
            if from_bound < 150000:
                proposed.wallets['silver'] = silver - (150000 - from_bound)
            proposed.social.update(family_id=family_id, joined_at=now, owned_family=family, applications=[])
            proposed.social['operations'][request_key] = dict(action='create', family_id=family_id, at=now)
            _, projected = _world(self.root, current_role=self.role, current_social=proposed.social)
            result = projected[family_id]
            store._commit(proposed)
            self.emit('social_family_created', actor=actor, family_id=family_id)
            return dict(duplicate=False, family=result)

    def badge_profile(self):
        return role_fields(self.root, self.role, now=self.mall.store.wall_clock())

    def set_badge_display(self, choice):
        from family_protocol import DISPLAY_UNION
        from native_purchase_store import purchase_save_guard

        store = self.mall.store
        with self.lock, purchase_save_guard:
            self._current_save()
            profile = self.badge_profile()
            if not profile['family_id']:
                raise SocialError('加入帮派后可切换徽章展示。')
            if choice == DISPLAY_UNION and not profile.get('union_word'):
                raise SocialError('当前没有可展示的联盟徽章。')
            if store.state.social['badge_display'] != choice:
                proposed = copy.deepcopy(store.state)
                proposed.social['badge_display'] = choice
                store._commit(proposed)
                self.emit('social_family_badge_display_changed', actor=self.actor, choice=choice)
            return dict(profile, badge_display=choice)

    def change_family_badge(self, logo, word, request_key):
        from family_protocol import SET_LOGO_ACTION, SET_LOGO_DUTIES, valid_badge_word
        from native_purchase_store import PurchaseStore, commit_family_saves, purchase_save_guard

        if not valid_badge_word(word):
            raise SocialError('帮派徽字须为一至两个汉字。')
        store = self.mall.store
        with self.lock, purchase_save_guard:
            self._current_save()
            social = store.state.social
            _, families = _world(self.root, current_role=self.role, current_social=social)
            family, member = next(((row, member) for row in families.values() for member in row['members']
                                   if member['id'] == self.actor), (None, None))
            if family is None:
                raise SocialError('当前角色未加入帮派。')
            guild = family['id']
            receipt = social['operations'].get(request_key)
            if receipt is not None:
                if receipt['action'] != SET_LOGO_ACTION or receipt['family_id'] != guild:
                    raise SocialError('该帮派徽字请求已处理。')
                return family
            if member['duty'] not in SET_LOGO_DUTIES:
                raise SocialError('当前帮派职务没有修改帮派徽字的权限。')
            if logo != family['logo']:
                raise SocialError('帮派徽标已变化，请重新打开修改界面。')
            if word == family['word']:
                raise SocialError('本帮已使用该徽字。')
            if any(other['word'] == word for other in families.values()):
                raise SocialError('该帮派徽字已被使用。')
            fee = free_war.rules()[0]['iSetLogoMoney']
            if family['money'] < fee:
                raise SocialError(f'帮派资金不足，修改徽字需要{fee}资金。')
            if len(social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满。')

            proposed = copy.deepcopy(store.state)
            leader = family['leader']
            owner = store if leader == self.actor else PurchaseStore(
                _path(self.root, leader), leader, store.policies, wall_clock=store.wall_clock, mono_clock=store.mono_clock)
            payer = proposed if owner is store else copy.deepcopy(owner.state)
            family_economy.debit(payer.social, fee)
            payer.social['owned_family']['word'] = word
            proposed.social['operations'][request_key] = dict(action=SET_LOGO_ACTION, family_id=guild,
                                                              at=int(store.wall_clock()))
            if owner is store:
                store._commit(proposed)
            else:
                commit_family_saves(self.root, [(store, proposed), (owner, payer)])
            self.emit('social_family_badge_changed', actor=self.actor, family_id=guild, word=word)
            return self.family_for(self.actor)

    def family_used_names(self, guilds):
        with self.lock:
            actors, families = _world(self.root, current_role=self.role, current_social=self.mall.store.state.social)
            renames = _family_renames(actors)
            return [(guild, _family_used_names(families[guild], renames)) for guild in guilds if guild in families]

    def family_rename_events(self, category, cursor, count):
        from family_protocol import LOCAL_REJECT, build_rename_events

        with self.lock:
            family, _, actors = self._activity_context()
            if family is None:
                return build_rename_events(category, cursor, error=LOCAL_REJECT)
            # Rename events are ordinary guild history. The other native
            # streams have their own cursors and do not duplicate the events.
            events = (sorted((row for _, row in _family_renames(actors) if row['family_id'] == family['id']),
                             key=lambda row: row['at']) if category == 0 else ())
            return build_rename_events(category, cursor, events[cursor:cursor+count])

    def rename_family(self, name, request_key):
        from native_purchase_store import PurchaseError, transaction_lock

        social_state._text(name, 31, 'family.name')
        if not name.strip() or not name.isprintable():
            raise SocialError('请输入有效的帮派名称。')
        store = self.mall.store
        with self.lock, transaction_lock(store):
            self._current_save()
            social = store.state.social
            actors, families = _world(self.root, current_role=self.role, current_social=social)
            renames = _family_renames(actors)
            previous = social['operations'].get(request_key)
            if previous is not None:
                if (previous['action'] != 'rename' or previous['name'] != name
                        or previous['family_id'] != social['family_id'] or previous['family_id'] not in families):
                    raise SocialError('该帮派改名请求已处理。')
                family = families[previous['family_id']]
                return family, _family_used_names(family, renames)
            if self.role['level'] < 30:
                raise SocialError('达到30级才可使用帮派改名符。')
            owned = social['owned_family']
            if owned is None:
                raise SocialError('只有帮主可以使用帮派改名符。')
            family = families[owned['id']]
            now = int(store.wall_clock())
            last, _, _ = _family_used_names(family, renames)
            if last and now < last + FAMILY_RENAME_COOLDOWN:
                raise SocialError('帮派改名后15天内无法再次改名。')
            if (any(row['name'] == name for row in families.values())
                    or any(name in (row['old_name'], row['name']) for _, row in renames)):
                raise SocialError('该帮派名称已使用过。')
            if len(social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满。')
            proposed = copy.deepcopy(store.state)
            try:
                store._consume_exchange_items(proposed, FAMILY_RENAME_ITEM, 1)
            except PurchaseError as error:
                raise SocialError('缺少帮派改名符。') from error
            receipt = dict(action='rename', family_id=family['id'], at=now, old_name=family['name'],
                           name=name, recipients=sorted(row['id'] for row in family['members']))
            proposed.social['owned_family']['name'] = name
            proposed.social['operations'][request_key] = receipt
            store._commit(proposed)
            family['name'] = name
            self.emit('social_family_renamed', actor=self.actor, family_id=family['id'], name=name)
            return family, _family_used_names(family, [*renames, (request_key, receipt)])

    def invite_to_family(self, target, request_key):
        from family_protocol import INVITE_DUTIES, INVITE_SECONDS
        from native_purchase_store import transaction_lock

        store = self.mall.store
        with self.lock, transaction_lock(store):
            self._current_save()
            social = store.state.social
            receipt = social['operations'].get(request_key)
            if receipt is not None:
                if receipt['action'] != 'invite':
                    raise SocialError('该帮派邀请请求已处理。')
                return
            actors, families, roles = _world(self.root, current_role=self.role, current_social=social, include_roles=True)
            memberships = {member['id']: (family, member)
                           for family in families.values() for member in family['members']}
            if self.actor not in memberships or memberships[self.actor][1]['duty'] not in INVITE_DUTIES:
                raise SocialError('当前帮派职务没有邀请权限。')
            family, member = memberships[self.actor]
            target_field = 'actor_id' if type(target) is int else 'name'
            profile = next((role for role in roles if role[target_field] == target), None)
            if profile is None or profile['actor_id'] == self.actor:
                raise SocialError('请选择本地世界中的其他角色。')
            actor = profile['actor_id']
            if actor in memberships:
                raise SocialError('该角色已加入帮派。')
            if profile['level'] < 30 or actors[actor]['alliance_id'] != family['alliance']:
                raise SocialError('对方须达到30级并加入本帮所属盟会。')
            if len(family['members']) >= family['member_max']:
                raise SocialError('该帮派人数已满。')
            if len(social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满。')
            now, guild = int(store.wall_clock()), family['id']
            proposed = copy.deepcopy(store.state)
            invitations = proposed.social['family_invitations']
            invitations['pending'] = {key: row for key, row in invitations['pending'].items()
                                      if now < row['at'] + INVITE_SECONDS}
            if _active_invitation(social, family, self.actor, actor, now) is None:
                invitations['pending'][f'{actor:016x}'] = dict(family_id=guild, at=now, token=request_key,
                    membership=_membership_key(social, guild, member['joined_at']))
            proposed.social['operations'][request_key] = dict(action='invite', family_id=guild, at=now)
            store._commit(proposed)
            self.emit('social_family_invited', actor=self.actor, target=actor, family_id=guild)

    def answer_family_invitation(self, inviter, guild, agree, request_key):
        from native_purchase_store import PurchaseStore, commit_family_saves, purchase_save_guard

        store = self.mall.store
        with self.lock, purchase_save_guard:
            self._current_save()
            social = store.state.social
            receipt = social['operations'].get(request_key)
            if receipt is not None:
                if (receipt['action'], receipt['family_id'], receipt.get('inviter'), receipt.get('accepted')) != (
                        'answer_invite', guild, inviter, agree):
                    raise SocialError('该帮派邀请应答已处理。')
                return self.family_for(self.actor) if agree and social['family_id'] == guild else None
            actors, families = _world(self.root, current_role=self.role, current_social=social)
            family = families.get(guild)
            now = int(store.wall_clock())
            if inviter not in actors or family is None:
                raise SocialError('这条帮派邀请已失效。')
            active = _active_invitation(actors[inviter], family, inviter, self.actor, now)
            if active is None:
                raise SocialError('这条帮派邀请已失效。')
            if agree:
                if any(member['id'] == self.actor for row in families.values() for member in row['members']):
                    raise SocialError('当前已加入帮派。')
                if self.role['level'] < 30 or social['alliance_id'] != family['alliance']:
                    raise SocialError('请达到30级并加入该帮派所属盟会。')
                if len(family['members']) >= family['member_max']:
                    raise SocialError('该帮派人数已满。')
            if len(social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满。')
            sender = PurchaseStore(_path(self.root, inviter), inviter, store.policies,
                                   wall_clock=store.wall_clock, mono_clock=store.mono_clock)
            sender_state, proposed = copy.deepcopy(sender.state), copy.deepcopy(store.state)
            invitations = sender_state.social['family_invitations']
            del invitations['pending'][f'{self.actor:016x}']
            invitations['results'][active[0]['token']] = dict(actor=self.actor, name=self.role['name'], accepted=agree)
            proposed.social['operations'][request_key] = dict(action='answer_invite', family_id=guild, at=now,
                                                              inviter=inviter, accepted=agree)
            if agree:
                proposed.social.update(family_id=guild, joined_at=now, applications=[])
            commit_family_saves(self.root, [(sender, sender_state), (store, proposed)])
            self.emit('social_family_invite_answered', actor=self.actor, inviter=inviter, family_id=guild, accepted=agree)
            return self.family_for(self.actor) if agree else None

    def invitation_updates(self):
        from native_purchase_store import transaction_lock

        store = self.mall.store
        with self.lock, transaction_lock(store):
            social = store.state.social
            incoming = []
            if not social['family_id'] and social['alliance_id'] and self.role['level'] >= 30:
                actors, families = _world(self.root, current_role=self.role, current_social=social)
                if not any(member['id'] == self.actor for row in families.values() for member in row['members']):
                    now = int(store.wall_clock())
                    target = f'{self.actor:016x}'
                    for inviter, progress in actors.items():
                        row = progress['family_invitations']['pending'].get(target)
                        if row is None:
                            continue
                        family = families.get(row['family_id'])
                        if family is None or family['alliance'] != social['alliance_id']:
                            continue
                        active = _active_invitation(progress, family, inviter, self.actor, now)
                        if active is not None:
                            incoming.append((row['token'], inviter, active[1]['name'], family['id'], family['name']))
            results = list(social['family_invitations']['results'].values())
            if results:
                self._current_save()
                proposed = copy.deepcopy(store.state)
                proposed.social['family_invitations']['results'].clear()
                store._commit(proposed)
            return incoming, results

    def join_family(self, actor, family_id, reason):
        self._owner(actor)
        if self.role['level'] < 30:
            raise SocialError('达到30级后才可申请加入帮派')
        try:
            social_state._text(reason, 63, 'application.reason', empty=True)
        except ValueError as error:
            raise SocialError(str(error)) from error
        with self.lock:
            store = self.mall.store
            self._current_save()
            social = store.state.social
            progress, families = _world(self.root, current_role=self.role, current_social=social)
            if any(member['id'] == actor for row in families.values() for member in row['members']):
                raise SocialError('当前已加入帮派')
            family = families.get(family_id)
            if family is None:
                raise SocialError('没有找到该帮派')
            if family['alliance'] != social['alliance_id']:
                raise SocialError('请先加入该帮派所属盟会')
            if len(family['members']) >= family['member_max']:
                raise SocialError('该帮派人数已满')
            pending = [entry for entry in social['applications'] if entry['family_id'] in families
                       and _review(progress, families, actor, entry) is None]
            if not any(entry['family_id'] == family_id for entry in pending):
                if len(pending) >= 10:
                    raise SocialError('当前帮派申请数量已达上限')
                proposed = copy.deepcopy(store.state)
                proposed.social['applications'] = [*pending, dict(family_id=family_id, reason=reason,
                    created_at=int(store.wall_clock()), token=uuid.uuid4().hex)]
                store._commit(proposed)
            return dict(pending=True, family=family)

    def join_list(self, actor, *, applicant_ids=None, agree=False, request_key=None):
        self._owner(actor)
        with self.lock:
            store = self.mall.store
            social = store.state.social
            self._current_save()
            if request_key in social['operations']:
                return
            owned = social['owned_family']
            if owned is None:
                raise SocialError('只有帮主可以查看和审核入帮申请')
            progress, families, roles = _world(self.root, current_role=self.role, current_social=social, include_roles=True)
            family = families[owned['id']]
            members = {member['id'] for row in families.values() for member in row['members']}
            pending = {}
            active_reviews = {}
            for role in roles:
                rid = role['actor_id']
                entry = next((entry for entry in progress[rid]['applications'] if entry['family_id'] == family['id']), None)
                if entry is None:
                    continue
                review = _review(progress, families, rid, entry)
                if review is not None:
                    active_reviews[f'{rid:016x}'] = review
                elif rid not in members and role['level'] >= 30 and progress[rid]['alliance_id'] == family['alliance']:
                    pending[rid] = dict(entry, actor=rid, level=role['level'], career=role['career'])
            if applicant_ids is None:
                return sorted(pending.values(), key=lambda entry: (entry['created_at'], entry['actor']))
            if any(rid not in pending for rid in applicant_ids):
                raise SocialError('申请名单已变化，请刷新后审核')
            if agree and len(family['members']) + len(applicant_ids) > family['member_max']:
                raise SocialError('帮派剩余名额不足')
            if len(social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满')
            now = int(store.wall_clock())
            for rid in applicant_ids:
                active_reviews[f'{rid:016x}'] = dict(token=pending[rid]['token'], accepted=agree, at=now)
            proposed = copy.deepcopy(store.state)
            proposed.social['reviews'] = active_reviews
            proposed.social['operations'][request_key] = dict(action='review', family_id=family['id'], at=now)
            store._commit(proposed)
            self.emit('social_family_reviewed', actor=actor, family_id=family['id'], applicants=applicant_ids, accepted=agree)

    def receive_reviews(self):
        with self.lock:
            store = self.mall.store
            social = store.state.social
            if not social['applications']:
                return None, 0
            progress, families = _world(self.root, current_role=self.role, current_social=social,
                                        ranking_week=week_start(store.wall_clock()))
            accepted, rejected = None, set()
            for entry in social['applications']:
                review = _review(progress, families, self.actor, entry)
                if review is None:
                    continue
                if review['accepted']:
                    accepted = (families[entry['family_id']], review['at'])
                    break
                rejected.add(entry['family_id'])
            if accepted is None and not rejected:
                return None, 0
            self._current_save()
            proposed = copy.deepcopy(store.state)
            if accepted is not None:
                family, joined_at = accepted
                proposed.social.update(family_id=family['id'], joined_at=joined_at, applications=[])
            else:
                family = None
                proposed.social['applications'] = [entry for entry in proposed.social['applications']
                                                   if entry['family_id'] not in rejected]
            store._commit(proposed)
            return family, len(rejected)

    def leave_family(self, actor, *, request_key):
        from native_purchase_store import PurchaseStore, commit_family_saves, purchase_save_guard

        self._owner(actor)
        with self.lock, purchase_save_guard:
            store = self.mall.store
            self._current_save()
            if request_key in store.state.social['operations']:
                return dict(duplicate=True, family=self.family_for(actor))
            if len(store.state.social['operations']) >= 4096:
                raise SocialError('帮派操作记录已满')
            family = self.family_for(actor)
            if family is None:
                raise SocialError('当前尚未加入帮派')
            if family['leader'] == actor and len(family['members']) > 1:
                raise SocialError('帮派仍有其他成员，请先移交帮主')
            union_id = 0
            if family['leader'] == actor:
                actors, families = _world(self.root, current_role=self.role, current_social=store.state.social)
                if any(entry[1] is not None for entry in family_warehouse.slot_changes(actors, f"{family['id']:016x}").values()):
                    raise SocialError('请取出帮派仓库的物品后再解散帮派。')
                if any(bid['status'] in ('pending', 'winner') for bid in family.get('manor_bids', {}).values()):
                    raise SocialError('本帮仍有未结算的领地竞标。')
                if any(bid['status'] in ('pending', 'winner') for bid in family.get(manor_raid.LEDGER, {}).values()):
                    raise SocialError('本帮仍有未结算的领地掠夺竞拍。')
                if (self.root / family_manor.DISTRIBUTION_FILE).is_file():
                    world = family_manor.world(self.root, families, int(store.wall_clock()))
                    if any(not match['closed'] and family['id'] in match['pair'] for match in world['raids'].values()):
                        raise SocialError('本帮仍有未结算的地盘掠夺战。')
                union_id = family['union_id']
            proposed = copy.deepcopy(store.state)
            _remove_family_membership(proposed.social)
            now = int(store.wall_clock())
            proposed.social['operations'][request_key] = dict(action='leave', family_id=family['id'], at=now)
            changes = {actor: (store, proposed)}
            if union_id:
                unions, _ = family_union.project(actors, families)
                holder, _, members = unions[union_id]
                if holder == actor:
                    other = proposed
                else:
                    peer = PurchaseStore(_path(self.root, holder), holder, store.policies,
                                         wall_clock=store.wall_clock, mono_clock=store.mono_clock)
                    other = copy.deepcopy(peer.state)
                    changes[holder] = (peer, other)
                record = other.social['family_union']['owned'][f'{union_id:016x}']
                family_union.remove_member(record, members, family['id'], now)
                family_union.record_event(record, 'leave', now, family['name'])
            if family['leader'] == actor:
                self._stage_crop_timeouts(family.get(farm.LEDGER, {}), now, changes)
            if len(changes) == 1:
                store._commit(proposed)
            else:
                commit_family_saves(self.root, list(changes.values()))
            self.emit('social_family_left', actor=actor, family_id=family['id'])
            return dict(duplicate=False, family=family)
