"""Pure Longzhu resource references; no persistence, packets or game access.

Heart records: position,current,exp. Defaults are the original level0 rows.
Quotes cover audited complete level0-to-level1 activation only.
"""
import copy,json
from pathlib import Path

PATH=Path(__file__).resolve().parent/'static/longzhu/catalog.json'
class LongzhuError(ValueError):pass
def integer(v,lo,hi,label):
    if type(v)is not int or not lo<=v<=hi:raise LongzhuError('Invalid '+label)
    return v

class LongzhuCatalog:
    def __init__(self,path=PATH):
        doc=json.loads(Path(path).read_text(encoding='utf-8'))
        if doc.get('schema')!='original-longzhu-resources'or doc.get('version')!=1:raise LongzhuError('Unsupported Longzhu catalog')
        self.source_sha256=doc['source_sha256'];self.tables=doc['tables']
        cfg_path=Path(path).with_name('commcfg.json')
        cfg=json.loads(cfg_path.read_text(encoding='utf-8'))
        if cfg.get('schema')!='original-longzhu-commcfg' or cfg.get('version')!=1:raise LongzhuError('Unsupported Longzhu material config')
        self.comm=cfg['fields']
        self.teji={r['iId']:r for r in self.tables['EquipTeJiTable']}
        self.deco={r['mID']:r for r in self.tables['EquipTeJiBehaviorDecoTable']}
        self.materials={r['iItem_id']:r for r in self.tables['TeJiItemTable']}
        self.by_level={}
        for row in self.teji.values():
            key=(row['iGroup_id'],row['iLevel'])
            if key in self.by_level:raise LongzhuError('Duplicate Longzhu group level')
            self.by_level[key]=row
        if len(self.teji)!=len(self.tables['EquipTeJiTable'])or len(self.deco)!=len(self.tables['EquipTeJiBehaviorDecoTable']):raise LongzhuError('Duplicate Longzhu ID')
    def row(self,teji_id):
        result=self.teji.get(integer(teji_id,1,2**31-1,'Longzhu ID'))
        if result is None:raise LongzhuError('Unknown Longzhu ID')
        return copy.deepcopy(result)
    def slots(self,career):
        integer(career,0,13,'career')
        result=[r for r in self.tables['EquipPosTeJiLevelTable']if r['eCareer']==career]
        if len(result)!=8 or len({r['nPosition']for r in result})!=8:raise LongzhuError('Incomplete career Longzhu slots')
        return copy.deepcopy(sorted(result,key=lambda r:r['nPosition']))
    def defaults(self,career):
        return [dict(position=r['nPosition'],current=r['iInitialTeJiID'],exp=0)for r in self.slots(career)]
    def normalize(self,records,career):
        if type(records)is not list or len(records)>8:raise LongzhuError('Invalid Longzhu record list')
        slots={r['nPosition']:r for r in self.slots(career)};out={r['position']:r for r in self.defaults(career)};seen=set()
        for record in records:
            if type(record)is not dict or set(record)!={'position','current','exp'}:raise LongzhuError('Invalid Longzhu record')
            pos=integer(record['position'],0,255,'Longzhu position')
            if pos not in slots or pos in seen:raise LongzhuError('Unknown or duplicate Longzhu position')
            seen.add(pos);row=self.row(record['current']);initial=self.row(slots[pos]['iInitialTeJiID'])
            if not row['bNewTeJi']or row['iGroup_id']!=initial['iGroup_id']or row['nCareer']!=career or row['nEquipPos']!=pos:raise LongzhuError('Longzhu career/position/group mismatch')
            exp=integer(record['exp'],0,2**31-1,'Longzhu experience')
            # Resource0 threshold means terminal state for these audited hearts.
            if exp>row['iExp']:raise LongzhuError('Longzhu experience above current resource threshold')
            out[pos]=dict(position=pos,current=row['iId'],exp=exp)
        return [out[k]for k in sorted(out)]
    def next_row(self,current):
        row=self.row(current);target=self.by_level.get((row['iGroup_id'],row['iLevel']+1))
        return copy.deepcopy(target)if target else None
    def effects(self,records,career):
        out=[]
        for record in self.normalize(records,career):
            row=self.row(record['current'])
            if row['iLevel']==0:continue
            decos=[]
            for did in row['iBehaviorDecoIDArray']:
                if did not in self.deco:raise LongzhuError('Missing Longzhu decorator')
                decos.append(copy.deepcopy(self.deco[did]))
            out.append(dict(position=record['position'],current=row['iId'],level=row['iLevel'],
               attr_ids=list(row['iAttrIDArray']),deco_ids=list(row['iDecoIDArray']),behavior_decorators=decos,
               skill_group_ids=[i for i in (row['decorateSkillGroupId'],row['decorateSkillGroupId2'])if i]))
        return out
    def upgrade_requirements(self,current):
        row=self.row(current);target=self.next_row(current)
        if target is None:raise LongzhuError('Longzhu group is complete')
        feed=self.row(self.comm['iTejiMaterialItemTeji1ID'])
        return dict(current=row,target=target,current_cost=dict(exp=row['iExp'],money=row['iCost_money']),
          material_template=self.comm['iTejiMaterialItemId'],feed=feed,
          count=(row['iExp']+feed['iFeedExp']-1)//feed['iFeedExp'] if feed['iFeedExp']>0 else None)
    def quote_upgrade(self,role,records,command,now=None):
        """Pure plan; never select another stack or debit resources here.

        294D855/294D867 use the current row's money; 294DAF0 uses its
        experience and CommCfg+70 feed row. Partial/legacy feed transactions
        have not been reconstructed and are deliberately outside this API.
        """
        if type(role)is not dict or type(command)is not dict or command.get('action')!='upgrade':raise LongzhuError('Invalid Longzhu activation request')
        career=integer(role.get('career'),0,13,'career')
        out=self.normalize(records,career)
        pos=integer(command.get('slot'),0,12,'Longzhu position')
        matches=[r for r in out if r['position']==pos]
        if len(matches)!=1:raise LongzhuError('此部位没有原始珑铸心元')
        record=matches[0];row=self.row(record['current']);target=self.next_row(record['current'])
        if row['iLevel']!=0 or target is None or target['iLevel']!=1 or not target['bNewTeJi']:raise LongzhuError('该心元已激活或不支持此升级')
        # iDecoIDArray entries are original stSkillDecoTable rows and are
        # delivered to the client by 1B8; no separate combat callback is needed.
        if record['exp']!=0:raise LongzhuError('心元部分经验的原始扣费规则尚未确认')
        level=integer(role.get('level'),1,255,'role level')
        if level<target['iUnlockActorLevel']:raise LongzhuError('角色等级不足以激活此心元')
        requirement=self.upgrade_requirements(row['iId']);feed=requirement['feed']
        # Retain the resource's explicit applicability list. Its missing
        # career13 groups are not silently added as an offline invention.
        if row['iGroup_id'] not in feed['iFilterGroupIDArray']:raise LongzhuError('原材料适用组未包含此职业心元，暂不扣款')
        if not feed['iFeedLevelMin']<=row['iLevel']<feed['iFeedLevel'] or feed['iFeedExp']<=0:raise LongzhuError('原材料不适用于当前心元等级')
        needed=requirement['count'];count=integer(command.get('count'),1,65535,'Longzhu material count')
        if needed is None or needed<=0 or count!=needed:raise LongzhuError('心元须按原始材料数量完整激活')
        container=integer(command.get('material_container'),0,255,'material container')
        position=integer(command.get('material_position'),0,65535,'material position')
        if container!=2:raise LongzhuError('珑铸材料须在普通背包')
        inventory=role.get('inventory')
        if type(inventory)is not list:raise LongzhuError('Missing authoritative Longzhu inventory')
        def valid_material(r):
            return (type(r)is dict and r.get('container')==container
                    and r.get('template_id')==requirement['material_template']
                    and type(r.get('subtype'))is int and r.get('subtype')==0
                    and type(r.get('flags'))is int and r.get('flags') in (0,1))
        stack=[r for r in inventory if valid_material(r) and r.get('position')==position]
        if not stack:
            # 客户端0x433a携带的背包位置可能是上次选中材料的缓存位置；
            # 仅在同一容器内按原材料模板与数量精确定位，不凭空发放材料。
            stack=sorted((r for r in inventory if valid_material(r)),key=lambda r:int(r.get('position',0)))
        if len(stack)!=1:raise LongzhuError('请使用原始材料玲珑炉·劫火')
        item=stack[0]
        available=integer(item.get('count'),1,65535,'material stack count')
        if available<count:raise LongzhuError('玲珑炉·劫火数量不足')
        guid=integer(item.get('guid'),1,2**64-1,'material GUID')
        record.update(current=target['iId'],exp=0)
        return dict(records=self.normalize(out,career),costs={'silver_total':row['iCost_money']},
          consumes=[dict(guid=guid,count=count)],materials=[])
