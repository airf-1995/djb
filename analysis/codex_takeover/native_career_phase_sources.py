"""Original unconditional Logic delegation for an already issued Entry leaf.

The existing damage catalog is the source of literal CastSkill edges. Keeping
those functions when overlaying a projected row avoids replacing Lingse's
17106001 -> 17106501 with an empty root. This adds no learned permission and
does not treat declared variant siblings as simultaneous hits.
"""
import copy,pickle
from collections import OrderedDict
from native_dungeon_damage import catalog_from_profile,_profile_catalog,_raw_node,_resolve


def shangshan_pursuit_landed(motion):
    if motion is None or motion.proposal.job.action.get('feature')!='shangshan.pursuit':
        return False
    proposal=motion.proposal
    end=proposal.job.points[-1]
    return proposal.physical_path[-1][:2]==(end['x'],end['y'])


def shangshan_pursuit_row(row,motion):
    from native_player_combat_targets import PlayerTarget
    if not shangshan_pursuit_landed(motion) or type(motion.proposal.job.target) is PlayerTarget:
        return row
    return shangshan_pursuit_damage_row(row)


def shangshan_pursuit_damage_row(row):
    from native_career_counter_owner import _prefixes
    from native_zhenwu_mechanics import SHANGSHAN_PURSUIT_RANGE_CM
    source=18110201
    out=copy.deepcopy(row)
    out['words'][24:29]=_prefixes()[source]['words'][24:29]
    out['selection'].update(method=0,connectivity=2,modelType=1,distanceMax=SHANGSHAN_PURSUIT_RANGE_CM)
    out['_original_shangshan_pursuit_source']=dict(source_leaf=source,
        policy='original Shangshan pursuit damage fields after the bound target approach is confirmed')
    return out


def _special_catalog(controller,row):
    from native_career_sister_combat import source_catalog
    sister=source_catalog(controller,row)
    if sister is not None:return sister
    from native_xueyi_guard_channel import source_catalog as guard_catalog
    guard=guard_catalog(controller,row)
    if guard is not None:return guard
    return None


def _node(controller,row):
    node=_raw_node(row)
    if node is None:raise ValueError('Issued career row prefix unavailable')
    support=row.get('_career_current_support_root')
    if support in(11151101,11150901,14122001,15310001,15311001,15322441,15322450,17110001,11010000,19030001,19300001,11127001,11141068,11144068,11144070):
        if (controller.profile.get('_description_semantics_enabled')is not True
            or controller.profile['id']!={11151101:12,11150901:12,14122001:4,15310001:2,15311001:2,15322441:2,15322450:2,17110001:5,11010000:6,19030001:8,19300001:8,11127001:10,11141068:11,11144068:11,11144070:11}[support]
            or row['id']!=(17110101 if support==17110001 else support)
            or support not in controller.profile.get('skills',())):
            raise ValueError('Current utility coefficient override outside exact current support source')
        node.update(has_logic=False,functions={})
        node['fields']=dict(m_eLifeDamageType=0,m_nLifeDamageValue=0,m_fLifeDamageFactor=0.,
            m_fLifeDamageParam=0.,m_fGongLiDamageFactor=0.)
    return node


def _overlay(data,node):
    if node['has_logic']:node['functions']=copy.deepcopy(data['nodes'].get(str(node['id']),{}).get('functions',{}))
    data['nodes'][str(node['id'])]=node
    leaves,notes=_resolve(node['id'],data,None,False)
    return data,tuple(leaf['skill_id']for leaf in leaves),tuple(notes)


def catalog(controller,row):
    special=_special_catalog(controller,row)
    if special is not None:return special
    if controller.__dict__.get('_row_projection_scopes'):
        data=pickle.loads(_profile_catalog(profile_key(controller)))
    else:
        data=catalog_from_profile(controller.profile)
    return _overlay(data,_node(controller,row))


def profile_key(controller):
    import os
    if os.environ.get('TD_DEFERRED_SAVE') == '1':
        rev = controller._row_profile_revision
        ref = controller.profile
        cached = controller.__dict__.get('_phase_profile_pickle_cache')
        if cached is not None and cached[0] is ref and cached[1] == rev:
            return cached[2]
        data = pickle.dumps(ref, protocol=5)
        controller._phase_profile_pickle_cache = (ref, rev, data)
        return data
    scopes=controller.__dict__.get('_row_projection_scopes')
    if not scopes:return pickle.dumps(controller.profile,protocol=5)
    scope=scopes[-1]
    revision=controller._row_profile_revision
    if scope[0]!=revision:scope[0]=revision;scope[1]=None
    if scope[1] is None:scope[1]=pickle.dumps(controller.profile,protocol=5)
    return scope[1]


def resolution(controller,row):
    # Authority-bearing sources are checked on every call, including cache hits.
    special=_special_catalog(controller,row)
    if special is not None:return special[1:]
    node=_node(controller,row)
    # This projected row has no executable edges and resolution excludes variant siblings.
    if not node['has_logic']:
        return _overlay({'nodes':{}},node)[1:]
    key_data=profile_key(controller)
    cached=controller.__dict__.get('_career_damage_resolution_cache')
    if cached is None or cached[0]!=key_data:
        cached=(key_data,OrderedDict(),[None]);controller._career_damage_resolution_cache=cached
    rows=cached[1];base_holder=cached[2];key=pickle.dumps(node,protocol=5)
    if key not in rows:
        if base_holder[0] is None:base_holder[0]=pickle.loads(_profile_catalog(key_data))
        base=base_holder[0]
        # 复用已反序列化目录；nodes 浅拷贝保证基础目录不被本次 overlay 改写。
        _,leaves,notes=_overlay(dict(base,nodes=dict(base['nodes'])),node)
        rows[key]=(leaves,notes)
        if len(rows)>128:rows.popitem(last=False)
    else:rows.move_to_end(key)
    return rows[key]


def can_damage(controller,row):return bool(resolution(controller,row)[0])


def coefficient_policy(row):
    current=row.get('_current_xueyi_description')
    if current:return dict(policy=current['policy'],source_leaf=current['source_leaf'],original_callback_restored=False)
    yihua=row.get('_yihua_description_numeric_source')
    if yihua:return dict(policy=yihua['policy'],source_root=yihua['root'],source_leaf=yihua['skill'],original_callback_restored=False)
    current=row.get('_current_conglong_source')
    if current and 'source_leaf'in current:return dict(policy=current['policy'],source_leaf=current['source_leaf'],original_callback_restored=False)
    for marker in('_local_conglong_missing_source','_local_xueyi_dash_source','_local_yihua_missing_source','_local_wanxiang_missing_source','_local_support_damage_source','_original_liuyun_numeric_source','_original_wanxiang_core_form','_original_wanxiang_attack_form','_original_daquying_second_source','_original_shangshan_pursuit_source'):
        captured=row.get(marker)
        if captured:return dict(policy=captured['policy'],source_leaf=captured.get('source_leaf',captured.get('coefficient_source_leaf')),original_callback_restored=False)
    basic=row.get('_local_basic_attack_damage')
    if basic:return basic.get('policy','LOCAL basic attack coefficient')
    peer=row.get('_local_career_damage_source')
    if peer:return dict(policy=peer.get('local_yihua_policy',peer.get('policy')),source_root=peer['root'],source_leaf=peer['skill'],original_callback_restored=False)
    current=row.get('_current_jifeng_description')
    if current:return dict(policy=current['policy'],source='current original description KNIFE3/.143',original_callback_restored=False)
    return 'original-row'


def caster(controller,caster,row):
    from dataclasses import replace
    data,leaves,notes=catalog(controller,row)
    return replace(caster,learned_skills=tuple(dict.fromkeys((*caster.learned_skills,row['id']))),
        skill_catalog=data),leaves,notes
