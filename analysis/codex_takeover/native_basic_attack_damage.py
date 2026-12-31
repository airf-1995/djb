"""Approved local damage coefficients for three original zero-damage basics.

This pure row projection precedes enhance_entry_leaf. It grants no input, hit,
Buff, packet, cost or damage authority, and never changes original raw source.
Actual attack, defense, critical rolls and settlement belong to the existing
shared quote/commit path, using the real Shaolin child skill ID.
"""
from pathlib import Path
from functools import lru_cache
import hashlib,json,struct
from native_career_state_patch import clone_plain

HERE=Path(__file__).resolve().parent
PATH=HERE/'static/combat/basic_attack_damage_policy.json'
POLICY='approved-offline-shaolin-basic-damage-template-v1'
ROOT=11001001
PAIRS={11001101:13118101,11001201:13118401,11001301:13118501}
MARKER='_local_basic_attack_damage'
PROFILE_SOURCE='static/careers/career_runtime_profiles.json'
DONOR_SOURCE='static/combat/f885eed33a044a09b05394f800e79e86_basic_legacy_basics.json'
CHILD_SOURCE='static/combat/65b19ffb1e734b85860f414ad20e25c2_entry_conditions_batch4.json'

def _digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()

def source_check(data=None):
    data=resources()if data is None else data
    for ref in data['sources']:
        path=(HERE/ref['path']).resolve()
        if not path.is_relative_to((HERE/'static').resolve()):raise ValueError('Local basic damage source outside retained static files')
        if hashlib.sha256(path.read_bytes()).hexdigest()!=ref['sha256']:
            raise ValueError('Original local basic damage source changed '+ref['path'])
    return True

@lru_cache(maxsize=1)
def resources():
    raw=PATH.read_bytes();data=json.loads(raw)
    if data.get('schema')!='approved-local-basic-attack-damage-policy-v1'or data.get('policy')!=POLICY:
        raise ValueError('Approved local basic damage policy schema')
    if set(data.get('rows',{}))!={str(s)for s in PAIRS}:raise ValueError('Exact three local Shaolin child rows required')
    if data.get('approval',{}).get('choice')!='采用少林本地伤害模板恢复可玩':raise ValueError('Explicit local damage approval metadata required')
    if len(data.get('sources',()))!=3 or {r['path']for r in data['sources']}!={PROFILE_SOURCE,DONOR_SOURCE,CHILD_SOURCE}:
        raise ValueError('Exact local Shaolin original source scope')
    source_check(data)
    profile=json.loads((HERE/PROFILE_SOURCE).read_bytes())['profiles']['6']
    original={r['id']:r for r in profile['resources']['rows']}
    captured={}
    for path in(DONOR_SOURCE,CHILD_SOURCE):
        observation=json.loads((HERE/path).read_bytes())
        if not observation['capture_complete']or not observation['conditions'].get('stable',True):
            raise ValueError('Original local damage capture incomplete')
        captured[path]={r['id']:r for r in observation['conditions']['rows']}
    for sid,donor in PAIRS.items():
        row=data['rows'][str(sid)];coeff=row['coefficient_source'];kind=row['damage_type_source']
        if (row['id']!=sid or row['root']!=ROOT or row['career']!=6 or row['original_words24_29']!=[0]*5
            or coeff['skill_id']!=donor or coeff['word_indexes']!=[25,26,27,28]
            or kind['career']!=6 or kind['skill_id']!=11003101 or kind['word_index']!=24 or kind['value']!=12
            or row['projected_words24_29']!=[12,*coeff['words']]):
            raise ValueError('Original Shaolin local damage source scope')
        dst=captured[CHILD_SOURCE][sid];src=captured[DONOR_SOURCE][donor]
        if (kind['source']!=PROFILE_SOURCE or row['destination_source']!=CHILD_SOURCE or coeff['source']!=DONOR_SOURCE
            or original[11003101]['words'][24]!=kind['value']or original[sid]['words'][24:29]!=[0]*5
            or dst['words'][24:29]!=[0]*5 or row['original_raw_sha256']!=dst['raw_sha256']
            or row['original_raw_size']!=len(bytes.fromhex(dst['raw_hex']))or row['original_functions_sha256']!=_digest(dst['functions'])
            or coeff['words']!=src['words'][25:29]or coeff['words']!=original[donor]['words'][25:29]
            or coeff['raw_sha256']!=src['raw_sha256']):
            raise ValueError('Local template literals differ from immutable original rows')
    data['_policy_sha256']=hashlib.sha256(raw).hexdigest()
    return data

def project(profile,root,row):
    """Return a detached row with approved local coefficients, at most once."""
    out=clone_plain(row)
    if (type(profile.get('id'))is not int or profile['id']!=6 or type(root)is not int or root!=ROOT
        or type(row.get('id'))is not int or row['id']not in PAIRS):return out
    if ROOT not in profile.get('skills',()):raise ValueError('Learned Shaolin basic root required for local damage projection')
    data=resources();meta=data['rows'][str(row['id'])]
    raw=bytes.fromhex(row.get('raw_hex',''))
    if (len(raw)!=meta['original_raw_size']or hashlib.sha256(raw).hexdigest()!=meta['original_raw_sha256']
        or row.get('raw_sha256')!=meta['original_raw_sha256']or struct.unpack_from('<I',raw)[0]!=row['id']
        or list(struct.unpack_from('<5I',raw,0x60))!=[0]*5
        or _digest(row.get('functions'))!=meta['original_functions_sha256']):
        raise ValueError('Original zero-damage Shaolin source row changed')
    marker=dict(policy=POLICY,policy_source='static/combat/basic_attack_damage_policy.json',
        policy_sha256=data['_policy_sha256'],career=6,root=ROOT,skill_id=row['id'],
        original_words24_29=clone_plain(meta['original_words24_29']),
        projected_words24_29=clone_plain(meta['projected_words24_29']),
        coefficient_source=clone_plain(meta['coefficient_source']),damage_type_source=clone_plain(meta['damage_type_source']),
        approval=clone_plain(data['approval']),original_server_coefficients_recovered=False)
    if MARKER in out:
        if out[MARKER]!=marker or out['words'][24:29]!=meta['projected_words24_29']:
            raise ValueError('Local Shaolin damage projection changed after application')
        return out
    if out.get('words',[])[24:29]!=[0]*5:
        raise ValueError('Nonzero proposed Shaolin coefficients cannot be replaced by local template')
    out['words'][24:29]=clone_plain(meta['projected_words24_29']);out[MARKER]=marker
    return out
