"""B2 same-screen career skill showcase peer (zero new roles, zero save writes).

Spawns a live visible player-type peer actor right beside the player's current
character using native 0x579 (build_enter), cycles through every active skill of
the chosen career via 0x15f (build_cast_visual_probe), and cleans up via 0x583
(build_leave) on stop or map change.
"""
from __future__ import annotations

from functools import lru_cache
import json
import math
from pathlib import Path
import time

from career_profiles import load_profiles
from career_transfer_rules import transfer_genders
from native_raid_actor_protocol import build_enter, build_leave
from native_system_chat import build_system_chat
from skill_protocol import build_cast_visual_probe

HERE = Path(__file__).resolve().parent
PEER_RID_BASE = (1 << 48) | 0x034FA900


@lru_cache(maxsize=1)
def _active_skills_by_career() -> dict[int, list[tuple[int, str]]]:
    path = HERE / 'static' / 'careers' / 'career_skill_profiles.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    out: dict[int, list[tuple[int, str]]] = {}
    for row in data.get('careers', []):
        cid = int(row['career_id'])
        seen: set[int] = set()
        skills: list[tuple[int, str]] = []
        for bucket in ('principal_skills', 'supplementary_skills'):
            for sk in row.get(bucket, []) or []:
                if not isinstance(sk, dict):
                    continue
                if sk.get('passive_symbol') is True or sk.get('cast_support') == 'passive_not_active':
                    continue
                sid = sk.get('skill_id') or sk.get('id')
                if not sid or int(sid) in seen:
                    continue
                seen.add(int(sid))
                name = str(sk.get('name') or sk.get('display_name') or sid)
                skills.append((int(sid), name))
        out[cid] = skills
    return out


def _peer_equipment_51(profile_equipment) -> list[int]:
    slots = [0] * 51
    if isinstance(profile_equipment, list):
        for item in profile_equipment:
            if isinstance(item, dict):
                pos = item.get('position')
                tid = item.get('template_id') or item.get('id')
                if isinstance(pos, int) and 0 <= pos < 51 and isinstance(tid, int):
                    slots[pos] = tid
    elif isinstance(profile_equipment, dict):
        for k, v in profile_equipment.items():
            try:
                pos = int(k)
            except (TypeError, ValueError):
                continue
            tid = v.get('template_id') if isinstance(v, dict) else v
            if 0 <= pos < 51 and isinstance(tid, int):
                slots[pos] = tid
    return slots


def _compatible_model_hex(base_model_hex: str, career_id: int) -> str:
    raw = bytearray(bytes.fromhex(base_model_hex))
    allowed = transfer_genders().get(career_id, frozenset((0, 1, 2)))
    cur_gender = int.from_bytes(raw[:4], 'big') if len(raw) >= 4 else 0
    if cur_gender not in allowed and allowed:
        raw[:4] = int(min(allowed)).to_bytes(4, 'big')
    return raw.hex()


class B2Showcase:
    def __init__(self, coordinator, *, clock=time.monotonic, wall_clock=time.time):
        self.c = coordinator
        self.clock = clock
        self.wall_clock = wall_clock
        self.active = False
        self.peer_actor = 0
        self.career_id = -1
        self.career_name = ''
        self.map_id = 0
        self.facing = math.pi
        self.flow = 1000
        self.queue: list[tuple[int, str]] = []
        self.total_skills = 0
        self.interval = 2.2
        self.next_at = 0.0

    def _player_pose(self) -> tuple[int, int, int, int]:
        c = self.c
        loc = getattr(getattr(c, 'travel', None), 'location', None) or {}
        terrain = getattr(getattr(c, 'fashion_summons', None), 'terrain', None)
        npcs = getattr(c, 'npcs', None)
        if terrain is not None and npcs is not None and c.role is not None:
            map_id = int(loc.get('map_id', getattr(npcs, 'map_id', 0)))
            sample = terrain.player_sample(npcs.scene, c.role['actor_id'], map_id, fresh=False)
            pos = sample.get('position') if isinstance(sample, dict) else None
            if pos and len(pos) >= 3:
                return (
                    int(round(pos[0])),
                    int(round(pos[1])),
                    int(round(pos[2])),
                    int(pos[3]) if len(pos) >= 4 else int(loc.get('layer', 0)),
                )
        mov = getattr(c, 'movement', None)
        pos = getattr(mov, 'position', None) if mov is not None else None
        if pos and len(pos) >= 3:
            x, y, z = int(round(pos[0])), int(round(pos[1])), int(round(pos[2]))
            layer = int(pos[3]) if len(pos) >= 4 else int(loc.get('layer', 0))
            return x, y, z, layer
        return (
            int(loc.get('x', 269200)),
            int(loc.get('y', 362800)),
            int(loc.get('z', 500)),
            int(loc.get('layer', 0)),
        )

    def start(self, career_id: int, *, interval: float = 2.2) -> list[bytes]:
        c = self.c
        if not c.scene_ready or c.role is None or c.travel is None:
            raise ValueError('需先启动游戏并进入角色场景后，才能召唤同屏演武伙伴')
        if not isinstance(career_id, int) or not 0 <= career_id <= 13:
            raise ValueError('无效的门派编号（须为 0–13）')

        packets: list[bytes] = []
        if self.active and self.peer_actor:
            packets.extend(self.stop(silent=True))

        profile = load_profiles(70, career_id=career_id)[career_id]
        cname = str(profile['name'])
        skills = list(_active_skills_by_career().get(career_id, []))
        if not skills:
            skills = [(int(s), str(s)) for s in profile['skills']]

        px, py, pz, layer = self._player_pose()
        peer_pos = (px + 280, py, pz, layer)
        peer_actor = PEER_RID_BASE + career_id
        if peer_actor == c.role['actor_id']:
            peer_actor += 100

        model_hex = _compatible_model_hex(c.role['model'], career_id)
        peer_role = {
            'actor_id': peer_actor,
            'name': f'演武·{cname}',
            'model': model_hex,
            'career': career_id,
            'level': max(70, int(c.role.get('level', 70))),
        }
        hp_max = max(50000, int(profile['powers'][0]))
        enter_pkt = build_enter(
            peer_role,
            peer_pos,
            direction=math.pi,
            speed_info=(500, 500, 500, 500, 0),
            powers={0: (hp_max, hp_max), 1: (1000, 1000)},
            equipment=_peer_equipment_51(profile.get('equipment')),
        )

        self.active = True
        self.peer_actor = peer_actor
        self.career_id = career_id
        self.career_name = cname
        self.map_id = int(c.travel.location.get('map_id', 10001))
        self.facing = math.pi
        self.flow = 1000
        self.queue = skills
        self.total_skills = len(skills)
        self.interval = max(0.8, min(10.0, float(interval)))
        self.next_at = self.clock() + 1.0

        now = int(self.wall_clock())
        packets.append(enter_pkt)
        packets.append(build_system_chat(
            f'[同屏演武] 已在你身旁召唤「演武·{cname}」（不占角色槽、不改存档），即将依次演示 {self.total_skills} 个主动技能…',
            server_time=now,
        ))
        return packets

    def poll(self) -> list[bytes]:
        if not self.active or not self.peer_actor:
            return []
        c = self.c
        cur_map = int(c.travel.location.get('map_id', 0)) if (c.travel and c.travel.location) else 0
        if not c.scene_ready or cur_map != self.map_id:
            return self.stop(silent=True)
        if not self.queue:
            return []
        now_m = self.clock()
        if now_m < self.next_at:
            return []
        sid, sname = self.queue.pop(0)
        self.flow = (self.flow + 1) & 0xFFFF or 1001
        self.next_at = now_m + self.interval
        now_w = int(self.wall_clock())
        done_idx = self.total_skills - len(self.queue)
        packets = [
            build_cast_visual_probe(
                sid, self.peer_actor, self.flow,
                routine=0x101, caster_direction=self.facing,
            ),
            build_system_chat(
                f'[同屏演武 {done_idx}/{self.total_skills}] 演武·{self.career_name} 施放：{sname} ({sid})',
                server_time=now_w,
            ),
        ]
        if not self.queue:
            packets.append(build_system_chat(
                f'[同屏演武] 「演武·{self.career_name}」已完成全部 {self.total_skills} 个主动技能演示！可在总控台切换门派或点「收起伙伴」。',
                server_time=now_w,
            ))
        return packets

    def stop(self, *, silent: bool = False) -> list[bytes]:
        if not self.active or not self.peer_actor:
            self.active = False
            self.peer_actor = 0
            self.queue = []
            return []
        actor = self.peer_actor
        cname = self.career_name
        self.active = False
        self.peer_actor = 0
        self.queue = []
        packets = [build_leave(actor)]
        if not silent:
            packets.append(build_system_chat(
                f'[同屏演武] 已收起「演武·{cname}」。',
                server_time=int(self.wall_clock()),
            ))
        return packets
