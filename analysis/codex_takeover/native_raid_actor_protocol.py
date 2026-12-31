"""原其他玩家579入场、583离场、7移动；不创建假成员或重置本人。

只编码调用方已确认的真实角色与场景状态。成员资格、位置权威、广播及
存档均由场景所有者负责；这里不选坐标、不替换RID类型、不写状态。
"""
from pathlib import Path
from functools import lru_cache
import hashlib,math,os,struct
from build_create_role_probe import Reader,cs
from native_items import response
from native_item_effects import build_power_sync
from native_dungeon_packets import _compact_position

ENTER=0x579;LEAVE=0x583;MOVE=7
ENTER_ENCODER=0x3ac63c0;ENTER_DECODER=0x3ac6c70
LEAVE_DECODER=0x38e8430;MOVE_DECODER=0x393ec40
ZERO_PATH=Path(__file__).resolve().parent/'static/tianfeng/peer_actor_enter_zero.bin'
ZERO_SHA256='8b2d27002e6923f8f6be099dd9f15a05da0135a38492761d8f646ad5471fdaac'


def _integer(value,low,high,label):
    if type(value)is not int or not low<=value<=high:raise ValueError(label)
    return value


def _player(actor):
    _integer(actor,1,2**64-1,'真实玩家RID范围')
    if(actor>>48)&15!=1:raise ValueError('必须使用原真实玩家RID类型1')
    return actor


def _direction(value):
    if type(value)not in(int,float)or not math.isfinite(value):raise ValueError('角色方向必须为有限弧度')
    return value


@lru_cache(maxsize=1)
def _zero():
    body=ZERO_PATH.read_bytes()
    if len(body)!=1456 or hashlib.sha256(body).hexdigest()!=ZERO_SHA256:raise ValueError('原579零可选字段骨架校验失败')
    return body


def build_enter(role,position,*,direction,speed_info,powers,equipment,maincity_protect=0,social=None,title_info=None):
    """原579/version1的静止入场快照，随后可广播原7路径。

    role使用现角色actor_id/name/model/career/level；model为原3931930完整
    模型wire（可含0..30脸型项），不是固定长度截断。equipment为已解析的
    51个装备模板ID。speed_info为原四个u16速度/加速度及一个u8同步类型。
    powers为当前真实资源(index -> current,max)，必须含生命0。
    social 为同一个角色的帮派、联盟与盟会原生结构。
    """
    actor=_player(role['actor_id'])
    name=role['name'].encode('utf8')if type(role['name'])is str else role['name']
    if type(name)is not bytes or not 1<=len(name)<=31 or b'\0'in name:raise ValueError('原玩家名称1..31B及终止符')
    model=bytes.fromhex(role['model'])if type(role['model'])is str else role['model']
    if type(model)is not bytes:raise ValueError('原玩家完整模型wire')
    reader=Reader(model);reader.model();reader.end()
    career=_integer(role['career'],0,127,'原职业字节');level=_integer(role['level'],1,255,'原等级字节')
    if len(position)!=4:raise ValueError('原XYZ/layer四字段')
    for value in position[:3]:_integer(value,-2**31,2**31-1,'原有符号32位坐标')
    _integer(position[3],0,255,'原场景层字节');_direction(direction)
    if len(speed_info)!=5:raise ValueError('原速度信息4H+B')
    for value in speed_info[:4]:_integer(value,0,65535,'原速度/加速度u16')
    _integer(speed_info[4],0,255,'原速度同步字节')
    if len(equipment)!=51:raise ValueError('原玩家装备固定51项')
    for value in equipment:_integer(value,-2**31,2**31-1,'原装备模板i32')
    for index,pair in powers.items():
        _integer(index,0,14,'原资源索引')
        if len(pair)!=2:raise ValueError('原当前/最大资源对')
        _integer(pair[1],0,2**31-1,'原资源上限');_integer(pair[0],0,pair[1],'原当前资源')
    alive=int(powers[0][0]>0)
    # 复用已核验的396BE40 mask/count/packed pairs；不包含DA3外壳。
    power=build_power_sync(actor,powers)[23:]
    zero=_zero();prefix=bytearray(zero[:0x2a]);tail=bytearray(zero[0x150:])
    struct.pack_into('>4HB',prefix,4,*speed_info)
    struct.pack_into('>iiiB',prefix,0xd,*position)
    struct.pack_into('>Q',prefix,0x22,actor)
    # 原固定装备51项位于native87F；wire骨架1A3，动态拼接前修改。
    struct.pack_into('>51i',tail,0x1a3-0x150,*equipment)
    # 0x3ac72ce decodes stPk_info from skeleton+0x344 into native+0x57a0.
    tail[0x34e-0x150]=_integer(maincity_protect,0,1,'原主城保护位')
    struct.pack_into('>f',tail,0x394-0x150,direction)
    if social is not None:
        # 3AC6F9D / 3AC6FB4 / 3AC77A4 consume these groups in the zero skeleton.
        tail = (social.family + social.union + tail[0x1a3-0x150:0x3e0-0x150]
                + social.alliance + tail[0x3f0-0x150:])
    if title_info is not None:
        from title_actor_protocol import decode
        decode(title_info)
        # 原579零骨架885..905由3ac75cf消费；家族/联盟变长在其之前。
        offset=885-0x150
        if social is not None:offset+=len(social.family)+len(social.union)-(0x1a3-0x150)
        tail=tail[:offset]+title_info+tail[offset+21:]
    used_name=bytes(8)+cs(name)+bytes(4)
    # WeGame 12-29 0x579 解码器 0x147ae1d 在 szFake_actor_name 后新增 1B bSkill_skin_num (u8=0)；
    # 实时模式补齐该字节，避免客户端因缓冲不足静默丢包；离线契约模式保持原 10-26 骨架长度。
    skill_skin_tail=b'\x00' if os.environ.get('TD_FAST_MOVEMENT')=='1' else b''
    body=bytes(prefix)+cs(name)+model+used_name+bytes((career,level,alive))+power+bytes(tail)+skill_skin_tail
    return response(ENTER,body)


def build_leave(actor):
    """原583仅u64玩家RID；不是含observer的584，更不是本人场景3FD。"""
    return response(LEAVE,struct.pack('>Q',_player(actor)))


def build_move(actor,positions,direction,*,speed,acceleration=0,behavior_param=0,air=None):
    """原BC_MOVE7，1..20个原压缩坐标，按目标RID寻角色。"""
    _player(actor);_direction(direction);positions=tuple(positions)
    if not 1<=len(positions)<=20:raise ValueError('原BC_MOVE路径数量1..20')
    _integer(speed,0,65535,'原路径速度u16');_integer(acceleration,-32768,32767,'原路径加速度i16')
    _integer(behavior_param,0,255,'原路径行为参数')
    if air is None:
        mode, horizontal, vertical, terminal, gravity = 0, speed, 0, 0, 0
    else:
        mode,horizontal,vertical,terminal,gravity=air
        if mode not in (1,4) or len(positions)<2:
            raise ValueError('Original airborne move requires a takeoff or descent and two points')
    body=struct.pack('>Q4HhB',actor,horizontal,vertical,terminal,gravity,acceleration,len(positions))
    body+=b''.join(_compact_position(point)for point in positions)
    body+=struct.pack('>bbfB',mode,1,direction,behavior_param)
    return response(MOVE,body)


def build_stop(actor,position,direction):
    """原7单点退化路径触发目标角色Stop；opcodeD只影响本人，不用于同伴。"""
    return build_move(actor,(position,),direction,speed=0)
