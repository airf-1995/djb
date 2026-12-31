"""原资源约束下的离线领养初始化。费用和成长约定见离线规则说明。"""
from functools import cache
import json

from native_child_catalog import RESOURCE_DIR, common, index
from native_purchase_store import PurchaseError

NPC_TEMPLATE = 20300025
ADOPT_MENU = 2030002500


@cache
def default_model():
    return json.loads((RESOURCE_DIR / 'offline_child_model.json').read_text(encoding='utf-8'))['model']


def next_slot(state, level=None):
    cfg = common()
    occupied = {row['index'] for row in state['children']}
    if len(occupied) >= min(state['unlocked'], int(cfg['iChildNumMax'])):
        raise PurchaseError('最多可领养三位师妹。')
    return next(i for i in range(1, state['unlocked'] + 1) if i not in occupied)


# 原生 0x7b0d 的 powers 字段是 E_CPT_* 0-based 枚举值（比原表 iId 小 1）：
# HaoShuang=5, XiZhi=6（第一性格轴）；JinQu=7, YinYi=8（第二性格轴）。
# 存档 child['powers'] 列表同样按 0-based 枚举下标排列（见 child_lessons.py）。
PERSONALITY_POWER_INC = {
    5: 'iAdoptIncHaoShuang',
    6: 'iAdoptIncXiZhi',
    7: 'iAdoptIncJinQu',
    8: 'iAdoptIncYinyi',
}


def new_child(command, *, slot, rid, now, career):
    p1, p2 = command['powers']
    if command['trend'] not in index('trends') or p1 not in (5, 6) or p2 not in (7, 8):
        raise PurchaseError('请选择有效的师妹属性倾向和性格。')
    nickname = command['nickname'].strip()
    if nickname.lower() in ('null', 'none', 'nil'):
        nickname = '师父'
    if not nickname:
        raise PurchaseError('师妹称呼不可为空。')
    cfg = common()
    powers = [[int(row['iInitValue']), int(row['iUpperBound'])] for _, row in sorted(index('powers').items())]
    for chosen in (p1, p2):
        powers[chosen][0] += int(cfg[PERSONALITY_POWER_INC[chosen]])
    attrs = index('attributes')[career]
    return dict(rid=rid, index=slot, created=now, name=command['name'], nickname=nickname,
                trend=command['trend'], trend_changed=now, powers=powers,
                prime=[int(attrs['i' + name + 'Init']) for name in ('Lidao', 'Gengu', 'Yuanqi', 'Shenfa', 'Dongcha')] + [0]*3,
                fashion=dict(changed=0, selected=0, sets=[[0]*35 for _ in range(30)]),
                model=default_model(), growth=[1, 0, 1, 1],
                lesson=dict(start=0, cy=[], wy=[], cy_master=0, wy_master=0),
                tour=[int(cfg['iDailyTourCount']), 0], combine_slots=[0, 0], passive_slots=[0]*5,
                limits=[], level=1, exp=0, flavor=[0]*4,
                quest=dict(updated=now, entries=[], exclusive_count=0))
