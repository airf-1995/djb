"""Immutable disjoint transient-state patches for one owner transaction.

Example: a Bianfu break removes its recovery Buff while a career counter
updates its own namespace. Both validate against the same pre-Store snapshot;
after the single write their disjoint changes merge without restoring that
removed Buff. Conflicting writes fail explicitly. No disk/native operations.
"""
from dataclasses import dataclass
import copy,hashlib,marshal,math,os

try:
    from td_native_rs import clone_plain as _rs_clone_plain, hash_py_graph as _rs_hash_py_graph
except ImportError:
    _rs_clone_plain = None
    _rs_hash_py_graph = None

_MISSING=object()
_PLAIN_SCALARS=(str,int,bool,type(None))

def clone_plain(value):
    return _rs_clone_plain(value) if _rs_clone_plain is not None else copy.deepcopy(value)

def _serialized_hash(value):
    if _rs_hash_py_graph is not None:
        return _rs_hash_py_graph(value)
    # Version 2 represents values independently of shared object references.
    return hashlib.sha256(marshal.dumps(value,2)).digest()


def _freeze(value):
    if value is _MISSING:return ('missing',)
    kind=type(value)
    if value is None or kind in(str,int,bool):return ('scalar',value)
    if kind is dict:
        strings=True
        for k in value:
            if type(k)not in(str,int):raise ValueError('State patch dictionary key unsupported')
            if strings and type(k)is not str:strings=False
        items=sorted(value.items())if strings else sorted(value.items(),key=lambda x:(type(x[0]).__name__,repr(x[0])))
        return ('dict',tuple([(('scalar',k),_freeze(v))for k,v in items]))
    if kind is list:return ('list',tuple([_freeze(v)for v in value]))
    if kind is tuple:return ('tuple',tuple([_freeze(v)for v in value]))
    if kind is float and not math.isnan(value):return ('scalar',value)
    raise ValueError('State patch value unsupported or NaN')


def _thaw(value):
    kind=value[0]
    if kind=='scalar':return value[1]
    if kind=='missing':return _MISSING
    payload=value[1]
    if kind=='dict':return{(k[1]if k[0]=='scalar'else _thaw(k)):(v[1]if v[0]=='scalar'else _thaw(v))for k,v in payload}
    if kind=='list':return[v[1]if v[0]=='scalar'else _thaw(v)for v in payload]
    if kind=='tuple':return tuple([v[1]if v[0]=='scalar'else _thaw(v)for v in payload])
    raise ValueError('Invalid frozen state patch')


@dataclass(frozen=True)
class Operation:
    path:tuple
    before:tuple
    after:tuple
    ensure_dictionary:bool=False


@dataclass(frozen=True)
class StatePatch:
    operations:tuple
    root_created:bool=False


def _is_plain_scalar_seq(seq):
    for x in seq:
        t=type(x)
        if t not in _PLAIN_SCALARS and not(t is float and not math.isnan(x)):
            return False
    return True


def make(before,after):
    if type(after)is not dict or before is not None and type(before)is not dict:
        raise ValueError('Transient state patch requires dictionary states')
    fast_eq=os.environ.get('TD_DEFERRED_SAVE')=='1'
    ops=[]
    def walk(old,new,path):
        if old is _MISSING and type(new)is dict:
            ops.append(Operation(path,_freeze(_MISSING),_freeze({}),True))
            old={}
        to=type(old);tn=type(new)
        if fast_eq and old is not _MISSING and new is not _MISSING:
            if old is new or (to is tn and old==new):
                return
        if to is dict and tn is dict:
            if not old and not new:return
            keys=set(old)|set(new);strings=True
            for key in keys:
                if type(key)is not str:strings=False;break
            keys=sorted(keys)if strings else sorted(keys,key=lambda k:(type(k).__name__,repr(k)))
            for key in keys:
                walk(old.get(key,_MISSING),new.get(key,_MISSING),(*path,key))
        else:
            if to is tn:
                if to in _PLAIN_SCALARS and old==new:return
                if to is float and not math.isnan(old) and old==new:return
                if to in(list,tuple) and old==new and _is_plain_scalar_seq(old):return
            frozen_old=_freeze(old);frozen_new=_freeze(new)
            if frozen_old!=frozen_new:ops.append(Operation(path,frozen_old,frozen_new))
    walk({}if before is None else before,after,())
    return StatePatch(tuple(ops),before is None)


def apply(current,patch):
    if type(patch)is not StatePatch:raise ValueError('Immutable transient state patch required')
    if not patch.operations and current is not None and type(current)is dict:return clone_plain(current)
    if current is None and patch.root_created:current={}
    if type(current)is not dict:raise ValueError('Current transient state must be dictionary')
    out=_rs_clone_plain(current) if _rs_clone_plain is not None else copy.deepcopy(current)
    for op in patch.operations:
        if type(op)is not Operation or not op.path:raise ValueError('Invalid state patch operation')
        parent=out
        for key in op.path[:-1]:
            if key not in parent:raise ValueError('State patch parent missing '+repr(op.path))
            parent=parent[key]
            if type(parent)is not dict:raise ValueError('State patch parent changed '+repr(op.path))
        key=op.path[-1];actual=parent.get(key,_MISSING)
        if op.ensure_dictionary:
            if actual is _MISSING:parent[key]={}
            elif type(actual)is not dict:raise ValueError('State patch mapping conflict '+repr(op.path))
            continue
        frozen=_freeze(actual)
        if frozen==op.after:continue
        if frozen!=op.before:raise ValueError('State patch write conflict '+repr(op.path))
        value=_thaw(op.after)
        if value is _MISSING:parent.pop(key,None)
        else:parent[key]=value
    return out


def compose(before,states):
    """Quote the exact post-Store state before allowing the durable write."""
    result=(_rs_clone_plain(before) if _rs_clone_plain is not None else copy.deepcopy(before))if before is not None else {}
    for state in states:result=apply(result,make(before,state))
    return result


def validate_native_instances(state,source_actor):
    """Independent clone allocators cannot silently reuse native instances."""
    seen={}
    for actor,rows in state.get('buffs',{}).items():
        for buff,row in rows.items():
            if row.get('native')is not True or row.get('source')!=source_actor:continue
            serial=row.get('serial')
            if type(serial)is not int or not 0<serial<2**32:raise ValueError('Invalid composed native Buff instance')
            key=(source_actor,serial);identity=(str(actor),str(buff))
            if key in seen and seen[key]!=identity:raise ValueError('Independent native Buff allocators collided')
            seen[key]=identity
    return True
