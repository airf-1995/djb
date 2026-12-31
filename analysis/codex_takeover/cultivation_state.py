"""Bounded JSON-only progress and atomic cultivation receipts."""
import re

LEGACY_SYSTEMS=('xinfa','jingmai','lingshi','jingwei')
V10_SYSTEMS=(*LEGACY_SYSTEMS,'longzhu')
V11_SYSTEMS=(*V10_SYSTEMS,'knack')
V18_SYSTEMS=(*V11_SYSTEMS,'equipment')
V23_SYSTEMS=(*V18_SYSTEMS,'fusion')
V35_SYSTEMS=(*V23_SYSTEMS,'zhenpai')
SYSTEMS=(*V35_SYSTEMS,'affix')
MAX_HISTORY=4096

def default_progress():return {key:{} for key in SYSTEMS}

def _restore_jingmai_selections(progress):
    jingmai=progress['jingmai']
    if 'selections' in jingmai or 'gems' not in jingmai:
        return progress
    from jingmai_catalog import node_tables
    from jingmai_gems import row_for
    pages=jingmai.get('pages',['经脉一'])
    if type(pages) is not list or not 1<=len(pages)<=10:
        raise ValueError('Invalid saved jingmai pages')
    current=jingmai.get('page',0)
    if type(current) is not int or not 0<=current<len(pages):
        raise ValueError('Invalid saved jingmai current page')
    topology=node_tables()[1]
    selections=[[] for _ in pages]
    seen=[set() for _ in pages]
    gems=jingmai['gems']
    if type(gems) is not list or len(gems)>350:
        raise ValueError('Invalid saved jingmai gem bag')
    for gem in gems:
        if type(gem) is not dict or type(gem.get('group')) is not int or not 0<=gem['group']<2**16:
            raise ValueError('Invalid saved jingmai gem')
        attachments=gem.get('attachments',[[0,0] for _ in range(10)])
        if type(attachments) is not list or len(attachments)!=10 or any(type(pair) is not list or len(pair)!=2 for pair in attachments):
            raise ValueError('Invalid saved gem attachments')
        for page,pair in enumerate(attachments):
            channel,position=pair
            if any(type(value) is not int or not 0<=value<256 for value in pair):
                raise ValueError('Invalid saved gem attachment value')
            if (channel,position)==(0,0):
                continue
            if page>=len(pages):
                raise ValueError('Invalid saved gem attachment page')
            place=topology.get((channel,position))
            if place is None or place.get('m_eTopologyType')!='AcupointTopology_Gem':
                raise ValueError('Invalid saved gem attachment position')
            if 'level' not in gem:
                raise ValueError('Invalid saved jingmai gem level')
            row_for(gem)
            key=(channel,position)
            if key in seen[page]:
                raise ValueError('Duplicate saved gem attachment position')
            seen[page].add(key)
            selections[page].append(dict(channel=channel,position=position,group=gem['group']))
    for selected in selections:
        selected.sort(key=lambda row:(row['channel'],row['position']))
    return dict(progress,jingmai=dict(jingmai,selections=selections))

def migrate_progress(progress,version):
    """Add only empty new systems to their exact known older schemas.

    This is an in-memory migration. Opening a save never writes it, and unknown
    fields must still be rejected instead of silently discarding progress.
    """
    if type(progress)is dict and type(progress.get('longzhu'))is dict and 'legacy'in progress['longzhu']:
        from legacy_longzhu import SAVE_VERSION
        if version<SAVE_VERSION:raise ValueError('Legacy Longzhu progress requires purchase schema283')
    if type(progress)is dict and version<=37 and type(progress.get('affix'))is dict and 'luck'in progress['affix']:
        raise ValueError('Affix luck requires purchase schema38')
    if type(progress)is dict and version<=65 and type(progress.get('affix'))is dict and 'repeated'in progress['affix']:
        raise ValueError('Batch refine requires purchase schema66')
    if type(progress) is dict and version<=18 and 'fusion' in progress:
        raise ValueError('Fusion progress requires purchase schema19')
    if type(progress) is dict and version<294 and 'skill_layouts' in progress:
        raise ValueError('旧版存档中出现了转职武学方案。')
    if type(progress) is dict and version<=77 and type(progress.get('fusion')) is dict and 'loadout' in progress['fusion']:
        raise ValueError('Wenxin plans require purchase schema78')
    if type(progress) is dict and version<=79 and type(progress.get('fusion')) is dict and 'fixed_identify_seen' in progress['fusion']:
        raise ValueError('Fixed Wenxin identification history requires purchase schema80')
    if type(progress) is dict and version<=81 and type(progress.get('fusion')) is dict and 'training' in progress['fusion']:
        raise ValueError('Wenxin training requires purchase schema82')
    if type(progress) is dict and version<=82 and type(progress.get('fusion')) is dict:
        training=progress['fusion'].get('training')
        if type(training) is dict and 'breakthroughs' in training:
            raise ValueError('Wenxin breakthroughs require purchase schema83')
    if type(progress) is dict and version<=23 and 'zhenpai' in progress:
        raise ValueError('Zhenpai progress requires purchase schema24')
    if type(progress) is dict and version<=35 and 'affix' in progress:
        raise ValueError('Affix progress requires purchase schema36')
    if type(progress) is dict and version<=9 and set(progress)==set(LEGACY_SYSTEMS):
        progress=dict(progress,longzhu={})
    if type(progress) is dict and version<=10 and set(progress)==set(V10_SYSTEMS):
        progress=dict(progress,knack={})
    if type(progress) is dict and version<=11 and set(progress)==set(V11_SYSTEMS):
        progress=dict(progress,equipment={})
    if type(progress) is dict and version<=18 and set(progress)==set(V18_SYSTEMS):
        progress=dict(progress,fusion={})
    if type(progress) is dict and version<=23 and set(progress)==set(V23_SYSTEMS):
        progress=dict(progress,zhenpai={})
    if type(progress) is dict and version<=35 and set(progress)==set(V35_SYSTEMS):
        progress=dict(progress,affix={})
    validate_progress(progress)
    return _restore_jingmai_selections(progress)

try:
    from td_native_rs import validate_json_value as _rs_validate_json
except ImportError:
    _rs_validate_json = None

def validate_json(value,*,depth=0,budget=None):
    if depth==0 and budget is None and _rs_validate_json is not None:
        _rs_validate_json(value)
        return
    if budget is None:budget=[100000]
    budget[0]-=1
    if budget[0]<0 or depth>14:raise ValueError('Cultivation state exceeds bounds')
    if value is None or type(value) is bool:return
    if type(value) is int:
        if not -(2**63)<=value<2**64:raise ValueError('Cultivation integer outside bounds')
        return
    if type(value) is str:
        if len(value)>8192 or '\0' in value:raise ValueError('Invalid cultivation text')
        return
    if type(value) is list:
        if len(value)>20000:raise ValueError('Cultivation array bound')
        for entry in value:validate_json(entry,depth=depth+1,budget=budget)
        return
    if type(value) is dict:
        if len(value)>20000:raise ValueError('Cultivation map bound')
        for key,entry in value.items():
            if type(key) is not str or not 1<=len(key)<=128 or '\0' in key:raise ValueError('Cultivation keys must be bounded strings')
            validate_json(entry,depth=depth+1,budget=budget)
        return
    raise ValueError('Cultivation values must be canonical JSON without floats')

def validate_progress(progress):
    if type(progress) is not dict or set(progress)-{'skill_layouts'}!=set(SYSTEMS) or any(type(v) is not dict for v in progress.values()):
        raise ValueError('Invalid cultivation systems')
    validate_json(progress)
    if 'skill_layouts' in progress:
        from career_transfer_skills import validate_skill_layouts
        validate_skill_layouts(progress['skill_layouts'])
    if 'legacy'in progress['longzhu']:
        from legacy_longzhu import normalize as normalize_legacy
        normalize_legacy(progress['longzhu']['legacy'])
    from xinfa_tengxin_intro import FIELD,validate as validate_tengxin_intro
    if FIELD in progress['xinfa']:validate_tengxin_intro(progress['xinfa'][FIELD])
    if 'pending_mix' in progress['lingshi']:
        from native_lingshi_mix import validate_pending
        validate_pending(progress['lingshi']['pending_mix'])
    from equipment_state import active_container
    active_container(progress['equipment'])
    from native_fusion import validate_saved
    validate_saved(progress['fusion'])
    from native_zhenpai import validate_saved as validate_zhenpai
    validate_zhenpai(progress['zhenpai'])
    from native_affix import validate_saved as validate_affix
    validate_affix(progress['affix'])

def prune_history(history, *, reserve=1, target=None):
    """Evict oldest insertion-ordered receipts to keep bounded replay capacity."""
    limit = MAX_HISTORY - 256 if target is None else min(target, MAX_HISTORY - reserve)
    limit = max(0, limit)
    removed = 0
    while len(history) > limit:
        oldest = next(iter(history))
        del history[oldest]
        removed += 1
    return removed

def validate_history(history):
    if type(history) is not dict or len(history)>MAX_HISTORY:raise ValueError('Cultivation history capacity exceeded')
    for key,row in history.items():
        if type(key) is not str or re.fullmatch('cv_[0-9a-f]{64}',key) is None:raise ValueError('Invalid cultivation receipt ID')
        if type(row) is not dict or set(row)!={'system','command','response'} or row['system'] not in SYSTEMS:raise ValueError('Invalid cultivation receipt')
        validate_json(row['command'])
        response=row['response']
        if type(response) is not list or len(response)>8:raise ValueError('Cultivation response bound')
        for raw in response:
            if type(raw) is not str or len(raw)>131072 or len(raw)%2 or re.fullmatch('[0-9a-f]+',raw) is None:
                raise ValueError('Invalid cultivation native receipt')
            packet=bytes.fromhex(raw)
            if len(packet)<12 or int.from_bytes(packet[:4],'big')!=len(packet):raise ValueError('Cultivation receipt packet length')
