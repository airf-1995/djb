"""Original shared Buff definitions/group membership; no state/packet executor."""
from pathlib import Path
from functools import lru_cache
import copy,hashlib,json
from native_career_state_patch import clone_plain
CORE=Path(__file__).resolve().parent;PATH=CORE/'static/combat/shared_buff_resources.json'
_extra_overlay=None

@lru_cache(maxsize=1)
def resources():
    d=json.loads(PATH.read_bytes())
    if d.get('schema')!='original-shared-buff-materials-v1'or d.get('read_only')is not True or d['counts']['membership']!=23697:raise ValueError('Canonical original Buff material required')
    return d

def sources():
    out=clone_plain(resources()['sources'])
    if _extra_overlay is not None:
        ref=_extra_overlay.source;out[ref['path']]=dict(bytes=ref['bytes'],sha256=ref['sha256'])
    return out

def bind_extra_categories(overlay):
    """Explicit owner activation/startup binding; no discovery or hot reload.

    Rebinding the exact same path/content is idempotent across role activation.
    A different source requires a fresh server process,not a live replacement.
    """
    global _extra_overlay
    from native_buff_extra_categories import ExtraCategories
    if type(overlay)is not ExtraCategories:raise ValueError('Validated exact ExtraCategories instance required')
    if _extra_overlay is not None:
        if _extra_overlay.source!=overlay.source:raise ValueError('Extra category source already bound; live replacement refused')
        return clone_plain(_extra_overlay.source)
    _extra_overlay=copy.deepcopy(overlay)
    return clone_plain(_extra_overlay.source)

def source_check():
    for path,stamp in sources().items():
        raw=(CORE/path).read_bytes()
        if len(raw)!=stamp['bytes']or hashlib.sha256(raw).hexdigest()!=stamp['sha256']:raise ValueError('Original shared Buff source changed '+path)
    return True

def _id(n):
    if type(n)is not int or not 0<n<2**31:raise ValueError('Exact original positive Buff ID/group required')
    return str(n)

def definition(buff_id):
    """None means uncaptured definition,not original native nullptr."""
    row=clone_plain(resources()['definitions'].get(_id(buff_id)))
    from fashion_paired_flight import FLIGHT_BUFFS,MODE,buff_definitions as paired_flight_buffs
    if buff_id in FLIGHT_BUFFS:
        row=clone_plain(paired_flight_buffs()[buff_id])
    elif buff_id==MODE:
        from literal_skill_books import buff_material as literal_book_buffs
        captured=literal_book_buffs()[MODE]
        row.update({key:clone_plain(captured[key])
                    for key in ('all_categories','extra_categories','extra_categories_captured')})
    if buff_id==160030:
        from native_taibai_current_source import input_buff_definition
        original=input_buff_definition(buff_id)
        row.update({k:original[k] for k in ('all_categories','extra_categories','extra_categories_captured')})
    if row is None and buff_id in (1011,1054,1129,160031,161090,161300):
        from native_taibai_current_source import input_buff_definition
        row=input_buff_definition(buff_id)
    if row is None and buff_id==1050:
        from native_taibai_current_source import feiyan_related_definition
        row=feiyan_related_definition()
    if row is None and buff_id==1059:
        # Current BuffLogicalGEN packed row 25748:25874 (翻滚状态中).
        row=dict(id=1059,group=1059,behavior=0,param=0,categories=[0,0,0,0],functions={},
            raw_sha256='7ef45016eb2d7b3a94d5b2cbe269d37444491999015ea2ec1021ae4352d0e5bc')
    if row is None and buff_id==1066:
        # 原BuffLogicalGEN。1066与1024的原BuffIn相同，1066没有SkillOut。
        row=dict(id=buff_id,group=buff_id,behavior=0,param=0,level=1,max_stack=0,show=False,
            categories=[0,0,0,0],all_categories=[0],extra_categories=[],extra_categories_captured=True,
            functions=dict(BuffInFunc=definition(1024)['functions']['BuffInFunc']),
            raw_sha256='4712d1e35379b8ca1e822dca6dc676b18cc1993223d44bee6743fe716e762999')
    if row is None and buff_id==161025:
        # Current BuffLogicalHS. BuffBehavior 161025 replaces the Wuhen action while this Buff persists.
        row=dict(id=161025,group=161025,behavior=161025,param=0,categories=[0,0,0,0],all_categories=[0],
            level=1,max_stack=0,name='无痕二段',show=True,functions={},
            raw_sha256='3e172bdc04370809c5631bf0528f0aa07b2622686dab39d87ff7b6d818f222de')
    if row is None and buff_id==161060:
        from native_taibai_current_source import feiyan_protection_definition
        row=feiyan_protection_definition()
    if row is None and buff_id==161064:
        from native_taibai_current_source import feiyan_buff_definition
        row=feiyan_buff_definition()
    if row is None and buff_id==2200:
        from native_dungeon_heart_sword_control import definition as heart_sword_bind
        row=heart_sword_bind()
    if row is None:
        from native_zhenwu_visual_resources import buff_definition
        row=buff_definition(buff_id)
    if row is None:
        from native_equipment_effects import resources as weapon_resources
        row=clone_plain(weapon_resources()['buffs'].get(str(buff_id)))
    if row is None:
        from literal_skill_books import buff_material as literal_book_buffs
        row=clone_plain(literal_book_buffs().get(buff_id))
    if row is None:
        from native_mount_flight import buff_definition as mount_flight_buff
        row=mount_flight_buff(buff_id)
    if row is None and buff_id in (11110,19019):
        # Career flight stage-4 lock (11110) and Taibai sword-flight timer (19019);
        # zero categories so active flight buffs never poison Category IsHaveBuff checks.
        row=dict(id=buff_id,group=buff_id,behavior=0,param=0,level=1,max_stack=0,show=False,
            categories=[0,0,0,0],all_categories=[0],extra_categories=[],extra_categories_captured=True,
            functions={})
    if row is None and buff_id in (11009,11012,11013):
        from native_special_jump import alternate_resources
        row=clone_plain(alternate_resources()[1][buff_id])
    return _extra_overlay.augment(row)if _extra_overlay is not None else row

def members(group):return clone_plain(resources()['group_members'].get(_id(group),[]))

def material(buff_id):
    key=_id(buff_id);d=resources();row=definition(buff_id)
    actual=next((r['group']for r in d['membership_index']if r['id']==buff_id),None)
    return dict(id=buff_id,definition=row,definition_captured=row is not None,actual_group=actual,
        native_id_present=actual is not None,original_addbuff_calls=clone_plain(d['addbuff_literals'].get(key,[])),
        lifetime_seconds=None,lifetime_unit_proved=False,duration=clone_plain(d['duration']))
