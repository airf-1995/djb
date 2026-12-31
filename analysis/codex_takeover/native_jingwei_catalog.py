"""Deterministic chess operations after caller normalizes audited UI fields.

This module takes named requests; the caller must establish numeric packet-field
semantics separately. It never interprets generic decoder's unrelated labels.
"""
from pathlib import Path
from functools import lru_cache
import copy,json
from collections import Counter
from skill_protocol import response
from jingwei_protocol import i32,text
@lru_cache(maxsize=1)
def tables():return json.loads((Path(__file__).resolve().parent/'static/ling_jingwei/catalog.json').read_text(encoding='utf-8'))['tables']
def ensure_open_boards(role,progress):
    """Original level/lock gated empty board instances; never create pieces."""
    out=copy.deepcopy(progress);boards=out.setdefault('boards',[])
    definitions={int(r['iId']):r for r in tables()['ChessBoardCfgTable']}
    seen=set()
    for board in boards:
        key=board['id']
        if type(key) is not int or key not in definitions or key in seen:raise ValueError('经纬存档包含不存在或重复棋盘')
        seen.add(key)
        if type(board['slots']) is not list or len(board['slots'])>25:raise ValueError('经纬存档棋盘格数无效')
        board['slots']=[*board['slots'],*([0]*(25-len(board['slots'])))]
    for key,row in sorted(definitions.items()):
        if key not in seen and not int(row.get('iLocked','0')) and role['level']>=int(row['iOpenLv']):
            boards.append({'id':key,'slots':[0]*25})
    return out

def _integer(value,lo=0,hi=2**31-1):
    if type(value) is not int or not lo<=value<=hi:raise ValueError('经纬参数超出范围')
    return value
def _piece(key):
    row=next((r for r in tables()['ChessPieceCfgTable'] if int(r['iID'])==key),None)
    if row is None:raise ValueError('未知经纬棋子')
    return row
def _slot(role,board_id,col,row):
    board=next((r for r in tables()['ChessBoardCfgTable'] if int(r['iId'])==board_id),None)
    if not board or int(board.get('iLocked','0')) or role['level']<int(board['iOpenLv']):raise ValueError('棋盘尚未开放')
    slot=next((r for r in tables()['ChessBoardSlotCfgTable'] if int(r['iBoardId'])==board_id and int(r['iCol'])==col+1 and int(r['iRow'])==row+1),None)
    if not slot or int(slot.get('iLocked','0')) or role['level']<int(slot['iOpenLv']):raise ValueError('经纬位置尚未开放')
    return slot
def _board(progress,key):
    row=next((r for r in progress.setdefault('boards',[]) if r['id']==key),None)
    if row is None:row={'id':key,'slots':[0]*25};progress['boards'].append(row)
    row['slots']=[*row['slots'],*([0]*(25-len(row['slots'])))];return row
def _bag_add(progress,key,count):
    bag=progress.setdefault('bag',{});key=str(key);value=bag.get(key,0)+count
    if not 0<=value<=65535:raise ValueError('经纬棋子数量不足或超出容量')
    if value:bag[key]=value
    else:bag.pop(key,None)
    if len(bag)>450:raise ValueError('经纬棋子背包已满')
def base_skills(progress):
    # Repeat per occupied square: server attribute composition must count each
    # equipped piece, while any learned-skill display may deduplicate IDs.
    return sorted(int(_piece(s)['iBaseAttrID']) for b in progress.get('boards',[]) for s in b['slots'] if s)


_QUALITY_RANK={'GREEN':0,'BLUE':1,'PURPLE':2,'GOLD':3,'ORANGE':4}


def quality_rank(value):
    text=str(value)
    if text.startswith('CHESS_QUALITY_'):text=text[len('CHESS_QUALITY_'):]
    if text in _QUALITY_RANK:return _QUALITY_RANK[text]
    if text.isdigit():return int(text)
    raise ValueError('未知经纬棋子品质 '+str(value))


def _scaled_source(base,scale_id,source_key):
    from additional_attributes import definitions,f32
    from langwen_advanced import tables as langwen_tables
    scale=langwen_tables()['scales'][int(scale_id)]
    categories=scale['m_nAttribCategoryId'].split(';')
    factors=scale['m_fScaleFactor'].split(';')
    if len(categories)!=len(factors):raise ValueError('经纬缩放分类与系数数量不符')
    defs=definitions();out=[]
    for category_id,factor in zip(categories,factors):
        category=langwen_tables()['categories'][int(category_id)]
        coefficient=f32(float(factor))
        row=dict(source_key=source_key+':scale:'+category_id,source_kind='jingwei_addit',
                 primary=[0]*6,fight=[0]*169,explicit_rating=0,explicit_pve_rating=0,unresolved_nonzero=[])
        for i,flag in enumerate(('bLiDao','bGenGu','bYuanQi','bShenFa','bDongCha','bRenJin')):
            if category.get(flag)=='TRUE':row['primary'][i]=f32(f32(sum(r['primary'][i] for r in base))*coefficient)
        for enum in filter(None,category.get('eCommonAttr','').split(';')):
            i=int(defs[enum]['Id'])-1
            row['fight'][i]=f32(f32(sum(r['fight'][i] for r in base))*coefficient)
        if category.get('bGongLi')=='TRUE':row['explicit_rating']=f32(sum(r['explicit_rating'] for r in base)*coefficient)
        out.append(row)
    return out


def attribute_sources(progress):
    """经纬棋子基础属性、连携、通盘与境界属性（全部在功力来源之前并入）。"""
    from additional_attributes import normalize,f32
    t=tables()
    pieces={int(r['iID']):r for r in t['ChessPieceCfgTable']}
    boards_cfg={int(r['iId']):r for r in t['ChessBoardCfgTable']}
    slots_cfg={(int(r['iBoardId']),int(r['iRow'])-1,int(r['iCol'])-1):r for r in t['ChessBoardSlotCfgTable']}
    comm=t['ChessCommCfgTable'][0]
    result=[]
    total_gold=0
    for board in progress.get('boards',[]):
        board_id=board['id'];cells=board.get('slots',[])
        if len(cells)<25:cells=[*cells,*([0]*(25-len(cells)))]
        grid={}
        for index,key in enumerate(cells):
            if key:grid[(index//5,index%5)]=int(key)
        activated=0
        for (r,c),key in sorted(grid.items()):
            piece=pieces.get(key)
            if piece is None:continue
            individual=normalize(int(piece['iBaseAttrID']),source_kind='jingwei_piece')
            slot=slots_cfg.get((board_id,r,c))
            if slot and slot.get('eSlotType')=='CHESS_SLOT_TYPE_CENTER' and slot.get('iAdditionRate'):
                rate=f32(float(slot['iAdditionRate']))
                individual['primary']=[f32(f32(v)*rate) for v in individual['primary']]
                individual['fight']=[int(f32(f32(v)*rate)) for v in individual['fight']]
                individual['explicit_rating']=f32(f32(individual.get('explicit_rating',0))*rate)
                individual['source_key']+=':center:'+str(rate)
            result.append(individual)
            if quality_rank(piece['eChessQuality'])>=int(comm['iTotalChessDecoQuality']):total_gold+=1
            qualities=[q.strip() for q in str(piece.get('eAdditQuality','')).split(';') if q.strip()]
            counts=[int(v) for v in str(piece.get('iAdditNum','')).split(';') if v.strip()]
            scales=[int(v) for v in str(piece.get('iAdditScaleID','')).split(';') if v.strip()]
            for tier,(need,required_quality,scale_id) in enumerate(zip(counts,qualities,scales)):
                threshold=quality_rank(required_quality)
                neighbors=sum(1 for dr,dc in ((-1,0),(1,0),(0,-1),(0,1))
                              if (r+dr,c+dc) in grid and quality_rank(pieces[grid[(r+dr,c+dc)]]['eChessQuality'])>=threshold)
                if neighbors>=need:
                    result.extend(_scaled_source([individual],scale_id,f'jingwei_addit:{board_id}:{r}:{c}:{key}:{tier}'))
                    activated+=1
        cfg=boards_cfg.get(board_id)
        if cfg:
            thresholds=[int(v) for v in cfg.get('iAdditNum','').split(';') if v.strip()]
            effects=[int(v) for v in cfg.get('iAdditEffect','').split(';') if v.strip()]
            for threshold,effect_id in zip(thresholds,effects):
                if activated>=threshold:
                    result.append(normalize(effect_id,source_kind='jingwei_tongpan'))
    thresholds=[int(v) for v in comm.get('iTotalChessCnt','').split(';') if v.strip()]
    effects=[int(v) for v in comm.get('iTotalChessDecoEffect','').split(';') if v.strip()]
    for threshold,effect_id in zip(thresholds,effects):
        if total_gold>=threshold:
            result.append(normalize(effect_id,source_kind='jingwei_jingjie'))
    return result
def validate_scheme_ownership(progress):
    owned=Counter({int(k):v for k,v in progress.get('bag',{}).items()})
    owned.update(k for b in progress.get('boards',[]) for k in b['slots'] if k)
    for scheme in progress.get('schemes',[]):
        requested=Counter(k for b in scheme.get('boards',[]) for k in b['slots'] if k)
        if any(n>owned[k] for k,n in requested.items()):raise ValueError('其他方案仍使用该棋子，请先调整方案后再升级或分解')

def quote(role,progress,request,wall_now):
    if role['level']<130:raise ValueError('经纬需要角色130级')
    action=request['action'];out=ensure_open_boards(role,progress);costs={};materials=[];grants=[];wallet_grants={};mid=None
    if action=='upgrade':
        target=_piece(_integer(request['target_id'],1));count=_integer(request.get('count',1),1,9999)
        level=int(target['iChessLevel']);group=target['iGroupID']
        if level<=1:raise ValueError('初始棋子须使用普通棋子物品导入，不能通过升级创建')
        previous=next((r for r in tables()['ChessPieceCfgTable'] if r['iGroupID']==group and int(r['iChessLevel'])==level-1),None)
        if previous is None:raise ValueError('经纬升级前级数据缺失')
        _bag_add(out,int(previous['iID']),-count)
        _bag_add(out,int(target['iID']),count)
        #336F061 queries the CURRENT group/level before336DC50 sends upgrade.
        # Original breakdown refunds equal cumulative current-row costs, too.
        costs={'bound_silver':int(previous.get('iCostSuiYinNum','0'))*count}
        materials=[{'template_id':int(previous['iCostItemID']),'count':int(previous['iCostItemNum'])*count}]
        mid=0x19fe
    elif action=='upgrade_on_board':
        board_id=_integer(request['board'],1);col=_integer(request['col'],0,4);row=_integer(request['row'],0,4)
        _slot(role,board_id,col,row);board=_board(out,board_id);index=row*5+col
        if not board['slots'][index]:raise ValueError('经纬位置为空')
        current=_piece(board['slots'][index])
        target=next((r for r in tables()['ChessPieceCfgTable'] if r['iGroupID']==current['iGroupID'] and int(r['iChessLevel'])==int(current['iChessLevel'])+1),None)
        if target is None:raise ValueError('此经纬棋子已达最高级')
        board['slots'][index]=int(target['iID'])
        costs={'bound_silver':int(current['iCostSuiYinNum'])}
        materials=[{'template_id':int(current['iCostItemID']),'count':int(current['iCostItemNum'])}]
        mid=0x1a0a
    elif action=='breakdown':
        selected=request['pieces']
        if type(selected) is not list or not selected or len(selected)>30:raise ValueError('经纬分解数量无效')
        seen=set();totals={};silver=0
        for selected_piece in selected:
            key=_integer(selected_piece['piece'],1);count=_integer(selected_piece['count'],1,65535)
            if key in seen:raise ValueError('经纬分解棋子重复')
            seen.add(key);piece=_piece(key);_bag_add(out,key,-count)
            tid=int(piece['iBreakDownItemID']);amount=int(piece['iBreakDownItemNum'])*count
            if amount:totals[tid]=totals.get(tid,0)+amount
            silver+=int(piece.get('iBreakDownSuiYinNum','0'))*count
        # These fields are rewards; no cost fields participate in breakdown.
        grants=[{'template_id':tid,'count':amount,'flags':1} for tid,amount in sorted(totals.items())]
        wallet_grants={'bound_silver':silver} if silver else {}
        mid=0x1a04
    elif action in ('mount','unmount'):
        board_id=_integer(request['board'],1);col=_integer(request['col'],0,4);row=_integer(request['row'],0,4)
        slot=_slot(role,board_id,col,row);board=_board(out,board_id);index=row*5+col
        if action=='mount':
            key=_integer(request['piece'],1);piece=_piece(key)
            expected={'CHESS_SLOT_TYPE_ATTACK':'CHESS_TYPE_ATTACK','CHESS_SLOT_TYPE_DEFEND':'CHESS_TYPE_DEFEND','CHESS_SLOT_TYPE_CENTER':'CHESS_TYPE_XINGYUAN'}[slot['eSlotType']]
            if piece['eChessType']!=expected:raise ValueError('经纬棋子类型不符')
            if board['slots'][index]:raise ValueError('经纬位置已占用，请先卸下')
            _bag_add(out,key,-1);board['slots'][index]=key;mid=0x1a00
        else:
            key=board['slots'][index]
            if not key:raise ValueError('经纬位置为空')
            _bag_add(out,key,1);board['slots'][index]=0;mid=0x1a02
    elif action in ('scheme_create','scheme_rename','scheme_delete','scheme_switch'):
        schemes=out.setdefault('schemes',[])
        if action=='scheme_create':
            if len(schemes)>=10:raise ValueError('经纬方案已达上限')
            name=request['name'];text(name)
            if not name.strip():raise ValueError('经纬方案名称不能为空')
            schemes.append({'name':name,'boards':copy.deepcopy(out.get('boards',[]))})
            index=len(schemes)-1;out['active_scheme']=index;mid=0x8a1c
            ack=i32(0)+i32(index)+text(name)
        else:
            index=_integer(request['index'],0,len(schemes)-1)
            if action=='scheme_rename':
                name=request['name'];text(name)
                if not name.strip():raise ValueError('经纬方案名称不能为空')
                schemes[index]['name']=name;mid=0x8a1e
                ack=i32(0)+i32(index)+text(name)
            elif action=='scheme_delete':
                if len(schemes)<=1:raise ValueError('需保留至少一个经纬方案')
                if index==out.get('active_scheme',0):raise ValueError('请先切换其他方案再删除当前方案')
                schemes.pop(index);mid=0x8a20;ack=i32(0)
                active=out.get('active_scheme',0)
                out['active_scheme']=max(0,active-1) if active>=index else active
            else:
                # A saved plan is a layout, not another set of owned pieces.
                # Return all equipped pieces before mounting the target layout.
                old_boards=copy.deepcopy(out.get('boards',[]))
                for b in old_boards:
                    for key in b['slots']:
                        if key:_bag_add(out,key,1)
                wanted=copy.deepcopy(schemes[index].get('boards',[]))
                seen=set()
                for b in wanted:
                    if b['id'] in seen or len(b['slots'])!=25:raise ValueError('经纬方案棋盘无效')
                    seen.add(b['id'])
                    for pos,key in enumerate(b['slots']):
                        if not key:continue
                        slot=_slot(role,b['id'],pos%5,pos//5);piece=_piece(key)
                        expected={'CHESS_SLOT_TYPE_ATTACK':'CHESS_TYPE_ATTACK','CHESS_SLOT_TYPE_DEFEND':'CHESS_TYPE_DEFEND','CHESS_SLOT_TYPE_CENTER':'CHESS_TYPE_XINGYUAN'}[slot['eSlotType']]
                        if piece['eChessType']!=expected:raise ValueError('经纬方案棋子类型不符')
                        _bag_add(out,key,-1)
                out['boards']=wanted;out['active_scheme']=index;mid=0x8a1a;ack=i32(0)+i32(index)
    else:raise ValueError('经纬操作尚未核验')
    if action in ('mount','unmount','upgrade_on_board'):
        active=out.get('active_scheme',0);schemes=out.get('schemes',[])
        if type(active) is int and 0<=active<len(schemes):schemes[active]['boards']=copy.deepcopy(out.get('boards',[]))
    if action in ('upgrade','upgrade_on_board','breakdown'):validate_scheme_ownership(out)
    return dict(progress=out,costs=costs,materials=materials,grants=grants,wallet_grants=wallet_grants,skills=base_skills(out),response=response(mid,ack if action.startswith('scheme_') else i32(0)))
