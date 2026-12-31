"""Pure, source-bound Knack tail decoder and selected effective-row overlay.

The shipped binary row layout follows saved stSkillDeco reflection field order.
Every parsed row must exhaust its retained bytes; both split-resource copies
must agree on all operands and callbacks. GameObj serializer flags are retained
as provenance only. This module has no game/process/Store/timer side effects.

Arithmetic and priority order follow the existing declared offline scalar
policy; they are not represented as the recovered authoritative server formula.
Only real serialized callbacks are overlaid. DF_PENETRATION/ONCAST/POSTCAST
payloads absent from these original client rows remain explicitly unsupported.
"""
from __future__ import annotations

from functools import lru_cache
from native_career_state_patch import clone_plain
import hashlib
import json
import math
from pathlib import Path
import struct

ROOT = Path(__file__).resolve().parent
POLICY = 'offline-selected-knack-tail-overlay-v1'
FUNCTION_FIELDS = {55: 'NeedsCostExtraFunc', 62: 'NeedsStatusFunc',
                   68: 'PreCastFunc', 71: 'LogicFunc'}
SCALAR_FIELDS = {57: ('needs_distance_max', 'distanceMax'), 64: ('cd_length', 'cdLength')}
EXISTING_FIELDS = {1, 4, 5, 6, 23, 30, 36}
GCD_FIELDS = {65: 'gcd_groups', 66: 'gcd_lengths', 67: 'gcd_factors'}


class DecodeError(ValueError):
    pass


class Reader:
    def __init__(self, raw, offset=0):
        self.raw = raw
        self.offset = offset

    def take(self, count):
        if type(count) is not int or count < 0 or self.offset + count > len(self.raw):
            raise DecodeError('truncated original decorator tail')
        result = self.raw[self.offset:self.offset + count]
        self.offset += count
        return result

    def expect(self, raw):
        if self.take(len(raw)) != raw:
            raise DecodeError('unexpected original decorator object/tag')

    def integer(self):
        return struct.unpack('<i', self.take(4))[0]

    def number(self):
        value = struct.unpack('<f', self.take(4))[0]
        if not math.isfinite(value):
            raise DecodeError('nonfinite original decorator operand')
        return value

    def count(self, maximum=1024):
        value = self.integer()
        if not 0 <= value <= maximum:
            raise DecodeError('original decorator vector bound')
        return value

    def string(self):
        tag = self.take(1)[0]
        # Retained compact string lengths: top bits encode byte width. The
        # low six length bits precede the following little-endian length bytes.
        mode = tag >> 6
        if mode == 3:
            length = tag & 63
        elif mode == 2:
            length = (tag & 63) | (self.take(1)[0] << 6)
        else:
            raise DecodeError('uncaptured original string-length width')
        if length > 4096:
            raise DecodeError('original decorator string bound')
        return self.take(length).decode('utf8', 'strict')

    def term(self):
        self.expect(b'\x03\x00')
        name = self.string()
        reserved = self.integer()
        if reserved != 0:
            raise DecodeError('unrecognized original statement reserved field')
        arguments = []
        for _ in range(self.count(64)):
            self.expect(b'\x02\x00')
            flag = self.integer()
            value = self.string()
            arguments.append(dict(flag=flag, value=value))
        return dict(operation_name=name, arguments=arguments)

    def expression(self):
        start = self.offset
        kind = self.string()
        if kind == 'None':
            return dict(null=True, frames=[])
        if kind != 'EmbeddedObj' or self.string() != 'QSCompiledExpression':
            raise DecodeError('unsupported original expression object')
        self.expect(b'\x14QSCompiledExpression\x14QSCompiledExpression\x01\x00')
        frames = []
        for index in range(self.count(64)):
            self.expect(b'\x02\x00')
            conditions = [self.term() for _ in range(self.count(256))]
            operations = [self.term() for _ in range(self.count(256))]
            frames.append(dict(index=index, conditions=conditions, operations=operations))
        self.expect(b'\x07GameObj\x02\x00')
        if self.string() != 'None':
            raise DecodeError('unsupported original GameObj parent')
        flags = self.take(4)
        return dict(null=False, frames=frames,
                    serialized_span=[start, self.offset], gameobj_flags=flags.hex())


def decode_tail(raw, prefix_length, *, split_resource=None):
    reader = Reader(raw, prefix_length)
    out = dict(functions={})
    out['functions']['NeedsCostExtraFunc'] = reader.expression()
    for key in ('needs_distance_min', 'needs_distance_max', 'cooperator_distance_max'):
        out[key] = reader.integer()
    out['functions']['NeedsStatusFunc'] = reader.expression()
    out['cd_length'] = reader.number()
    out['sing_length'] = reader.number()
    for key, method in (('gcd_groups', reader.integer), ('gcd_lengths', reader.number),
                        ('gcd_factors', reader.number)):
        out[key] = [method() for _ in range(reader.count())]
    out['functions']['PreCastFunc'] = reader.expression()
    out['functions']['LogicFunc'] = reader.expression()
    out['tips'] = reader.string()
    out['categories'] = [reader.integer() for _ in range(reader.count())]
    if reader.offset != len(raw):
        # The existing inventory's final physical row span includes the
        # original split table's trailing base-class/name anchor. Verify it
        # exactly rather than treating arbitrary trailing data as harmless.
        if split_resource is None:
            raise DecodeError('unconsumed original decorator row bytes at %d/%d' % (reader.offset, len(raw)))
        reader.expect(b'\x10QSSplitTableBase\x01\x00\x00\x00\x00\x00\x07GameObj\x02\x00')
        if reader.string() != split_resource:
            raise DecodeError('original split-table footer name mismatch')
        reader.expect(b'\x00')
        if reader.offset != len(raw):
            raise DecodeError('unconsumed original split-table footer bytes')
    return out


def _semantic(value):
    """Only serializer bookkeeping is excluded from split-copy comparison."""
    if isinstance(value, dict):
        return {k: _semantic(v) for k, v in value.items()
                if k not in ('serialized_span', 'gameobj_flags')}
    if isinstance(value, list):
        return [_semantic(v) for v in value]
    return value


@lru_cache(maxsize=1)
def resources():
    path = ROOT / 'static/knack/deco_groups.json'
    catalog = json.loads(path.read_bytes())
    if catalog.get('schema') != 'original-knack-deco-group-expansion' or len(catalog['definitions']) != 369:
        raise DecodeError('unexpected original Knack catalog')
    blobs = {}
    tails = {}
    for did, definition in catalog['definitions'].items():
        copies = []
        for source in definition['sources']:
            name = source['slice']
            if name not in blobs:
                blobs[name] = (ROOT / 'static/shenbing' / name).read_bytes()
            begin = source['slice_offset']
            raw = blobs[name][begin:begin + source['row_length']]
            if hashlib.sha256(raw).hexdigest() != source['row_sha256']:
                raise DecodeError('original decorator row hash mismatch')
            if struct.unpack_from('<ii', raw) != (int(did), definition['group_id']):
                raise DecodeError('original decorator row identity mismatch')
            try:
                copies.append(decode_tail(raw, source['prefix_length'], split_resource=source['source_resource']))
            except (DecodeError, UnicodeError, struct.error) as error:
                raise DecodeError('physical row ' + did + ': ' + str(error)) from error
        if len(copies) != 2 or _semantic(copies[0]) != _semantic(copies[1]):
            raise DecodeError('original decorator tail split-copy mismatch ' + did)
        tails[did] = _semantic(copies[0])
    return dict(catalog=catalog, tails=tails,
                source_sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def selected(profile, row):
    """Exact selected physical rows affecting this original group, no grants."""
    data = resources()
    catalog = data['catalog']
    groups = profile.get('_knack_deco_groups', ())
    if not isinstance(groups, (list, tuple)) or len(groups) != len(set(groups)):
        raise ValueError('invalid committed Knack selection')
    committed = set(profile.get('deco_ids', ()))
    group = str(row['group_at8'])
    output = []
    for gid in groups:
        if type(gid) is not int or str(gid) not in catalog['groups']:
            raise ValueError('unknown selected Knack group')
        meta = catalog['server_meta'][str(gid)]
        if meta['career'] != profile['id']:
            raise ValueError('selected Knack belongs to another career')
        ids = catalog['groups'][str(gid)]
        if not set(ids) <= committed:
            raise ValueError('incomplete committed Knack physical IDs')
        for did in ids:
            definition = catalog['definitions'][str(did)]
            if definition['scope'] == 0 and group in definition['level_group_ids']:
                output.append((definition, data['tails'][str(did)]))
    from legacy_longzhu_effects import selected as legacy_selected
    output.extend(legacy_selected(profile,row))
    return sorted(output, key=lambda r: (r[0]['priority'], r[0]['id']))


def _scalar(base, operand, kind):
    from native_career_enhancements import apply_scalar
    if kind not in (0, 1, 2):
        raise ValueError('original scalar decorator operation unsupported')
    return apply_scalar(base, [dict(field=0, operation=('add', 'multiply', 'replace')[kind],
                                    value=operand)], 0)


def overlay(profile, row):
    """Return an idempotent detached row with sourced CD/gates/logic applied.

    Existing damage/cast/range scalar composition remains untouched. Call this
    before runtime guard/planning uses the row, after that scalar composition.
    The complete diagnostic list must remain visible to the feature audit.
    """
    return _overlay_owned(profile, clone_plain(row))


def _overlay_owned(profile, out):
    """仅消费本模块刚创建的独立副本；公开入口仍隔离调用方行。"""
    previous = out.pop('_knack_semantics', None)
    if previous:
        out = clone_plain(previous['original_row'])
    base = clone_plain(out)
    applied = []
    unsupported = []
    gcd = clone_plain(out.get('effective_knack_gcd', {}))
    for definition, tail in selected(profile, out):
        kind = definition['type']
        did = definition['id']
        for field in definition['fields']:
            if field in EXISTING_FIELDS:
                continue
            if field in SCALAR_FIELDS:
                tail_key, target = SCALAR_FIELDS[field]
                if kind not in (0, 1, 2):
                    unsupported.append(dict(row_id=did, field=field, reason='scalar append has no captured numeric interpretation'))
                    continue
                if target == 'distanceMax':
                    out['selection'][target] = _scalar(out['selection'].get(target, 0), tail[tail_key], kind)
                else:
                    # Match the existing authoritative Entry metadata view:
                    # finite nonnegative, int31-bounded integer milliseconds.
                    # Truncation is explicit offline policy, not recovered
                    # official rounding. Generic skill_metadata requires int.
                    out[target] = int(min(2**31 - 1, _scalar(out.get(target, 0), tail[tail_key], kind)))
                applied.append(dict(row_id=did, field=field, operation=kind, operand=tail[tail_key]))
            elif field in FUNCTION_FIELDS:
                function = FUNCTION_FIELDS[field]
                if kind not in (2, 3):
                    unsupported.append(dict(row_id=did, field=field, reason='callback numeric add/mul not interpreted'))
                    continue
                current = out.setdefault('functions', {}).setdefault(function, dict(null=True, frames=[]))
                incoming = clone_plain(tail['functions'][function])
                for frame in incoming['frames']:
                    frame['_knack_source'] = dict(row_id=did, group_id=definition['group_id'],
                                                 field=field, frame_index=frame['index'])
                if kind == 2:
                    out['functions'][function] = incoming
                elif incoming['frames']:
                    current['frames'] = current.get('frames', []) + incoming['frames']
                    current['null'] = False
                applied.append(dict(row_id=did, field=field, operation=kind, function=function,
                                    appended_frames=len(incoming['frames'])))
            elif field in GCD_FIELDS:
                key = GCD_FIELDS[field]
                # Preserve exact operands in a dedicated view. The current
                # native cooldown encoder only supports captured type1 CD, so
                # this module does not invent a GCD wire or group remapping.
                gcd[key] = dict(row_id=did, operation=kind, operands=clone_plain(tail[key]))
                unsupported.append(dict(row_id=did, field=field,
                    reason='GCD operands decoded; authoritative shared GCD guard/wire consumption still required'))
            else:
                unsupported.append(dict(row_id=did, field=field,
                    reason='no captured matching executable payload in stSkillDeco tail schema'))
    if gcd:
        out['effective_knack_gcd'] = gcd
    if applied or unsupported:
        out['_knack_semantics'] = dict(policy=POLICY, original_row=base,
                                      applied=applied, unsupported=unsupported,
                                      source_sha256=resources()['source_sha256'])
    return out


def unsupported_callbacks(row, *, conditions, operations):
    """List overlaid cells that a caller's actual interpreter cannot execute.

    An unsupported callback must not be reported as functionally restored.
    The caller decides whether its dedicated effect handler owns the cell or
    rejects/defers the branch; this pure helper never silently executes it.
    """
    out = []
    for name, function in row.get('functions', {}).items():
        for frame in function.get('frames', ()):
            source = frame.get('_knack_source')
            if not source:
                continue
            for label, allowed in (('conditions', conditions), ('operations', operations)):
                for index, cell in enumerate(frame.get(label, ())):
                    if cell['operation_name'] not in allowed:
                        out.append(dict(function=name, source=clone_plain(source),
                                        cell_kind=label, cell_index=index,
                                        cell=clone_plain(cell)))
    return out


def runtime_row_overlay(profile, out, current_profile_row=None):
    """Overlay one complete runtime row without double-applying profile ADD.

    EntrySkills starts with the captured full callbacks and copies composed
    scalar fields from a profile row. That profile may already have this tail
    overlay. Restore ONLY tail-owned scalar baselines from its original row;
    retain current damage/cast/range words and the full runtime callbacks.
    Neither argument is mutated. Repeating this helper is also idempotent.
    """
    runtime = clone_plain(out)
    prior = runtime.pop('_knack_semantics', None)
    if prior:
        # A row returned by this helper retained its complete callback base.
        runtime = clone_plain(prior['original_row'])
    current = current_profile_row or {}
    original = current.get('_knack_semantics', {}).get('original_row')
    if original is not None:
        if original.get('id') != runtime.get('id'):
            raise ValueError('runtime and composed Knack row identity mismatch')
        if 'cdLength' in original:
            runtime['cdLength'] = clone_plain(original['cdLength'])
        else:
            runtime.pop('cdLength', None)
        selection = runtime.setdefault('selection', {})
        if 'distanceMax' in original.get('selection', {}):
            selection['distanceMax'] = clone_plain(original['selection']['distanceMax'])
        else:
            selection.pop('distanceMax', None)
        if 'effective_knack_gcd' in original:
            runtime['effective_knack_gcd'] = clone_plain(original['effective_knack_gcd'])
        else:
            runtime.pop('effective_knack_gcd', None)
    return _overlay_owned(profile, runtime)
