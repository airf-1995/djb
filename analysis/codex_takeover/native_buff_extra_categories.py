"""Explicit startup-only original CategoryArray overlay; no hot reload/state."""
from pathlib import Path
import hashlib,json,struct
from native_career_state_patch import clone_plain
from static.combat.extra_buff_category_reader import SOURCE_SHA,load_source

class ExtraCategories:
    def __init__(self,capture_path):
        p=Path(capture_path);raw=p.read_bytes()
        if len(raw)>2*1024*1024:raise ValueError('Bounded original extra-category capture required')
        d=json.loads(raw);c=d.get('conditions',{});original=load_source();expected=sorted(int(i)for i in original['definitions'])
        if (d.get('schema')!='owned-fixed215-extra-buff-categories-v1'or d.get('read_only')is not True or d.get('capture_complete')is not True or
            d.get('native_calls')is not False or d.get('process_writes')is not False or d.get('max_rpm_bytes')!=512*1024 or d.get('max_rpm_seconds')!=10 or
            type(d.get('bytes_read'))is not int or not 0<d['bytes_read']<=512*1024 or c.get('read_only')is not True or c.get('stable')is not True or
            c.get('truncated')is not False or c.get('missing')!=[]or c.get('requested')!=expected or c.get('source',{}).get('sha256')!=SOURCE_SHA or
            len(c.get('rows',[]))!=215 or sorted(r['id']for r in c['rows'])!=expected):raise ValueError('Complete stable source-bound215 extra categories required')
        self.rows={};self.source=dict(path=str(p.resolve()),bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
        for r in c['rows']:
            sid=r['id'];old=original['definitions'][str(sid)];prefix=bytes.fromhex(r['raw_hex']);v=r['vector'];values=r['extra_categories'];vraw=bytes.fromhex(v['raw_hex'])
            if (len(prefix)!=0xC0 or hashlib.sha256(prefix).hexdigest()!=r['raw_sha256']or int.from_bytes(prefix[:4],'little')!=sid or
                r['group']!=old['group']or struct.unpack_from('<i',prefix,0x70)[0]!=r['group']or r['fixed_categories']!=old['categories']or list(struct.unpack_from('<4i',prefix,0x7C))!=r['fixed_categories']or
                not 0<=len(values)<=64 or len(vraw)!=len(values)*4 or list(struct.unpack('<'+str(len(values))+'i',vraw))!=values or v['count']!=len(values)or
                r['all_categories']!=sorted(set(r['fixed_categories']+values))or r['original_source_raw_sha256']!=old['raw_sha256']):raise ValueError('Original CategoryArray row binding mismatch')
            b,e,cap=tuple(int(v[k],16)for k in('begin','end','capacity'))
            if struct.unpack_from('<QQQ',prefix,0x90)!=(b,e,cap)or e-b!=len(values)*4 or cap<e or cap-b>1024:raise ValueError('CategoryArray pointer header mismatch')
            self.rows[sid]=clone_plain(r)
    def categories(self,buff_id):
        row=self.rows.get(buff_id);return clone_plain(row['all_categories'])if row is not None else None
    def augment(self,definition):
        """None/uncaptured ID stays unknown; original fixed columns are retained."""
        if definition is None:return None
        out=clone_plain(definition);r=self.rows.get(out['id'])
        if r is None:return out
        if out['group']!=r['group']or out['categories']!=r['fixed_categories']:raise ValueError('Overlay original definition scope mismatch')
        out['fixed_categories']=clone_plain(out['categories']);out['extra_categories']=clone_plain(r['extra_categories'])
        out['extra_categories_captured']=True;out['all_categories']=clone_plain(r['all_categories']);out['category_array_source']=clone_plain(self.source)
        out['category_array_raw']=clone_plain(r['vector']);return out
