"""All-14-career regression tests for unified basic-attack GCDs and CustomResourceRestore."""
import os
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from career_profiles import load_profiles
import native_basic_attacks as nba
from native_entry_runtime import shared_entry_binding, check_shared_entry, checked_snapshot
from native_entry_skills import EntrySkills
from native_mana_restore import CustomResourceRestore, AUTO_CUSTOM0_CAREERS
from native_skill_cooldowns import binding as cd_binding


class _Clock:
    def __init__(self, t=1000.0):
        self.t = float(t)

    def __call__(self):
        return self.t

    def advance(self, dt):
        self.t += float(dt)


class _DummySummons:
    def __init__(self, clock):
        self.clock = clock
        self.cooldowns = {}
        self.performance_gcd_records = {}
        self.shared_group_records = {}
        self.shared_group_sources = {}

    def install(self, actor, binding, now):
        for g in binding['groups']:
            ms = int(g['duration_ms'])
            if ms <= 0:
                continue
            until = now + ms / 1000.0
            self.cooldowns[(actor, g['id'])] = until
            if g['id'] == 0:
                self.performance_gcd_records[actor] = (until, ms)
            else:
                self.shared_group_records[(actor, g['id'])] = (until, ms)
            self.shared_group_sources[(actor, g['id'])] = (binding['id'], until, ms)


class AllCareersBasicGcdAndResourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profiles = load_profiles(130)

    def test_1_all_14_careers_basic_attack_live_gcd_per_stage_and_spam_block(self):
        expected_first_g0 = {
            0: 700, 1: 600, 2: 430, 3: 340, 4: 300, 5: 256, 6: 533,
            7: 633, 8: 500, 9: 400, 10: 350, 11: 300, 12: 450, 13: 400,
        }
        for cid in range(14):
            prof = dict(self.profiles[cid], _description_semantics_enabled=True)
            root = nba.ROOTS.get(cid) or nba.DIRECT_ONLY[cid]
            clk = _Clock(500.0)
            entry = EntrySkills(0x10000034fa000 + cid, prof, clock=clk)
            scope = (entry.actor, 10010, 'a' * 32, 0)
            entry.scope = scope
            entry.state = entry.fresh_state(scope)
            summons = _DummySummons(clk)
            owner = types.SimpleNamespace(c=types.SimpleNamespace(fashion_summons=summons))
            ctx = dict(scope=scope)

            # Offline default (TD_FAST_MOVEMENT unset) keeps original root_gcd unchanged
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop('TD_FAST_MOVEMENT', None)
                b_off = shared_entry_binding(owner, entry, cd_binding(root), ctx)
                if cid != 4:
                    g0_off = [g['duration_ms'] for g in b_off['groups'] if g['id'] == 0]
                    self.assertEqual(g0_off, [0.0], f'career={cid} offline g0 changed: {g0_off}')

            # Live mode returns positive per-stage GCD & blocks premature spam even during own_repeat!
            with patch.dict(os.environ, {'TD_FAST_MOVEMENT': '1'}):
                b1 = shared_entry_binding(owner, entry, cd_binding(root), ctx)
                g0 = next((g for g in b1['groups'] if g['id'] == 0), None)
                self.assertIsNotNone(g0, f'career={cid} missing group 0')
                self.assertEqual(int(g0['duration_ms']), expected_first_g0[cid], f'career={cid}')
                self.assertEqual(g0['factor'], 1.0, f'career={cid} group 0 factor must be 1.0')

                # Install GCD, mark pending as own_repeat (simulating rapid spam click!)
                summons.install(entry.actor, b1, clk())
                entry.pending = dict(plan=dict(spell=root))
                req = dict(spell=root, flow=101, target=0)
                clk.advance(0.05)  # 50ms later -> MUST reject!
                with self.assertRaises(ValueError):
                    checked_snapshot(owner, entry, req, lambda o, r: ctx, True)

                # Advance past all active GCD groups -> MUST accept!
                max_active_ms = max(g['duration_ms'] for g in b1['groups'] if g['factor'] > 0)
                clk.advance(max_active_ms / 1000.0 + 0.05)
                _, accepted_bind = checked_snapshot(owner, entry, req, lambda o, r: ctx, True)
                self.assertIsNotNone(accepted_bind)

                # Verify finisher stage also resolves distinct non-zero GCD for multi-stage basics
                if cid in nba.ROOTS and cid != 2:
                    n_groups = len(entry.data['entries'][root]['input_groups'])
                    entry.state['combos'][str(root)] = dict(index=n_groups - 1, until=clk() + 5.0)
                    b_last = shared_entry_binding(owner, entry, cd_binding(root), ctx)
                    g0_last = next(g for g in b_last['groups'] if g['id'] == 0)
                    self.assertGreaterEqual(g0_last['duration_ms'], 500.0, f'career={cid} finisher g0 too small')

    def test_2_all_14_careers_custom_resource_restore(self):
        expected_in = {0: 10, 2: 246, 4: 25, 5: 3898 // 20, 7: 2, 8: 0, 9: 3, 10: 0, 13: 2}
        expected_out = {0: 10, 2: 246, 4: 25, 5: 3898 // 10, 7: 10, 8: 10, 9: 10, 10: 10, 13: 10}

        for cid in range(14):
            prof = self.profiles[cid]
            max_p9 = prof['powers'][9]
            clk = _Clock(2000.0)
            actor = 0x10000034fa100 + cid
            store = types.SimpleNamespace(actor=actor, state=types.SimpleNamespace(powers={0: (10000, 10000)}))
            effect = types.SimpleNamespace(powers={9: (0, max_p9)})
            entry = types.SimpleNamespace(state={'career_semantics': {}})
            combat = [True]
            scope_dict = dict(actor=actor, map_id=10010, scene='b' * 32, instance=0)
            restorer = CustomResourceRestore(
                store, effect, lambda p=prof: p, lambda s=scope_dict: s,
                lambda e=entry: e, lambda c=combat: c[0], lambda *a, **k: None, clock=clk,
            )

            # Offline mode (TD_FAST_MOVEMENT unset) must do nothing
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop('TD_FAST_MOVEMENT', None)
                restorer.poll()
                clk.advance(1.0)
                self.assertEqual(restorer.poll(), [])
                self.assertEqual(effect.powers[9][0], 0)

            with patch.dict(os.environ, {'TD_FAST_MOVEMENT': '1'}):
                # 1) In combat
                restorer.poll()
                clk.advance(1.0)
                restorer.poll()
                if cid in AUTO_CUSTOM0_CAREERS:
                    self.assertEqual(effect.powers[9][0], expected_in[cid], f'career={cid} in_combat')
                else:
                    self.assertEqual(effect.powers[9][0], 0, f'career={cid} should not auto-fill')

                # 2) Out of combat
                effect.powers[9] = (0, max_p9)
                combat[0] = False
                restorer.poll()
                clk.advance(1.0)
                restorer.poll()
                if cid in AUTO_CUSTOM0_CAREERS:
                    self.assertEqual(effect.powers[9][0], expected_out[cid], f'career={cid} out_of_combat')
                else:
                    self.assertEqual(effect.powers[9][0], 0, f'career={cid} should not auto-fill')

        # 3) Shenwei backwater pauses Baqi restore
        prof2 = self.profiles[2]
        clk = _Clock(3000.0)
        actor = 0x10000034fa202
        store = types.SimpleNamespace(actor=actor, state=types.SimpleNamespace(powers={0: (10000, 10000)}))
        effect = types.SimpleNamespace(powers={9: (1000, prof2['powers'][9])})
        entry = types.SimpleNamespace(state={'career_semantics': {'2': {'statuses': {'backwater': {'until': 3020.0}}}}})
        scope_dict = dict(actor=actor, map_id=10010, scene='c' * 32, instance=0)
        restorer = CustomResourceRestore(
            store, effect, lambda: prof2, lambda: scope_dict, lambda: entry,
            lambda: True, lambda *a, **k: None, clock=clk,
        )
        with patch.dict(os.environ, {'TD_FAST_MOVEMENT': '1'}):
            restorer.poll()
            clk.advance(1.0)
            self.assertEqual(restorer.poll(), [])
            self.assertEqual(effect.powers[9][0], 1000)

    def test_3_roll_live_gcd_700ms_and_group9_respect(self):
        prof = dict(self.profiles[1], _description_semantics_enabled=True)
        clk = _Clock(4000.0)
        entry = EntrySkills(0x10000034fa301, prof, clock=clk)
        scope = (entry.actor, 10010, 'd' * 32, 0)
        entry.scope = scope
        entry.state = entry.fresh_state(scope)
        summons = _DummySummons(clk)
        owner = types.SimpleNamespace(c=types.SimpleNamespace(fashion_summons=summons))
        ctx = dict(scope=scope)

        # Offline mode keeps roll binding as None
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('TD_FAST_MOVEMENT', None)
            _, b_off = checked_snapshot(owner, entry, dict(spell=1107002, flow=1, target=0), lambda o, r: ctx, True)
            self.assertIsNone(b_off)

        with patch.dict(os.environ, {'TD_FAST_MOVEMENT': '1'}):
            _, roll_b = checked_snapshot(owner, entry, dict(spell=1107002, flow=2, target=0), lambda o, r: ctx, True)
            self.assertIsNotNone(roll_b)
            by_id = {g['id']: (int(g['duration_ms']), g['factor']) for g in roll_b['groups']}
            self.assertEqual(by_id, {0: (500, 0.0), 9: (500, 1.0), 10: (700, 1.0)})
            summons.install(entry.actor, roll_b, clk())

            # Roll -> Roll rejected at 650ms (< 700ms - 30ms), accepted at 700ms
            clk.advance(0.65)
            with self.assertRaises(ValueError):
                checked_snapshot(owner, entry, dict(spell=1107003, flow=3, target=0), lambda o, r: ctx, True)
            clk.advance(0.05)
            _, roll_b2 = checked_snapshot(owner, entry, dict(spell=1107003, flow=4, target=0), lambda o, r: ctx, True)
            self.assertIsNotNone(roll_b2)
            summons.install(entry.actor, roll_b2, clk())

            # Roll -> Skill rejected at 400ms (< 500ms - 30ms), accepted at 500ms
            clk.advance(0.40)
            with self.assertRaises(ValueError):
                checked_snapshot(owner, entry, dict(spell=16105001, flow=5, target=0), lambda o, r: ctx, True)
            clk.advance(0.10)
            _, sk_b = checked_snapshot(owner, entry, dict(spell=16105001, flow=6, target=0), lambda o, r: ctx, True)
            self.assertIsNotNone(sk_b)

            # Skill with g0=1000ms & g9=300ms: roll blocked at 200ms (g9), allowed at 350ms (ignores g0!)
            clk.advance(2.0)
            summons.install(entry.actor, dict(id=16103001, groups=[
                dict(id=0, duration_ms=1000, factor=1.0),
                dict(id=9, duration_ms=300, factor=1.0),
            ]), clk())
            clk.advance(0.20)
            with self.assertRaises(ValueError):
                checked_snapshot(owner, entry, dict(spell=1107001, flow=7, target=0), lambda o, r: ctx, True)
            clk.advance(0.15)
            _, roll_cancel = checked_snapshot(owner, entry, dict(spell=1107001, flow=8, target=0), lambda o, r: ctx, True)
            self.assertIsNotNone(roll_cancel)

    def test_4_wegame_1229_actor_enter_skill_skin_tail_and_b2_live_pose(self):
        import json
        from native_raid_actor_protocol import build_enter
        from native_b2_showcase import B2Showcase

        data = json.loads((HERE / 'offline_roles.json').read_text(encoding='utf-8'))
        roles = data.get('roles', data) if isinstance(data, dict) else data
        if isinstance(roles, dict):
            roles = list(roles.values())
        role = next(r for r in roles if isinstance(r, dict) and 'model' in r)

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('TD_FAST_MOVEMENT', None)
            p_off = build_enter(
                role, (1000, 2000, 500, 0), direction=0.0,
                speed_info=(500, 500, 500, 500, 0), powers={0: (10000, 10000)}, equipment=[0] * 51,
            )
        with patch.dict(os.environ, {'TD_FAST_MOVEMENT': '1'}):
            p_live = build_enter(
                role, (1000, 2000, 500, 0), direction=0.0,
                speed_info=(500, 500, 500, 500, 0), powers={0: (10000, 10000)}, equipment=[0] * 51,
            )
            self.assertEqual(len(p_live), len(p_off) + 1)
            self.assertEqual(p_off[-5:], b'\x00\x00\x00\x01\x00')
            self.assertEqual(p_live[-6:], b'\x00\x00\x00\x01\x00\x00')

            fake_terrain = types.SimpleNamespace(
                player_sample=lambda scene, actor, mid, fresh=False: {'position': (123456, 234567, 4732, 1)}
            )
            fake_c = types.SimpleNamespace(
                scene_ready=True, role=role,
                travel=types.SimpleNamespace(location={'map_id': 10010, 'x': 1, 'y': 2, 'z': 3, 'layer': 0}),
                npcs=types.SimpleNamespace(scene='s' * 32, map_id=10010),
                fashion_summons=types.SimpleNamespace(terrain=fake_terrain),
                movement=None,
            )
            b2 = B2Showcase(fake_c)
            self.assertEqual(b2._player_pose(), (123456, 234567, 4732, 1))
            pkts = b2.start(1)
            self.assertEqual(len(pkts), 2)
            self.assertEqual(int.from_bytes(pkts[0][4:8], 'big'), 0x579)
            self.assertEqual(pkts[0][-6:], b'\x00\x00\x00\x01\x00\x00')


if __name__ == '__main__':
    unittest.main(verbosity=2)
