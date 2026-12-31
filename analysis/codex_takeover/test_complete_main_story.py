"""Unit and integration tests for one-click main storyline completion (all 14 careers + real saves)."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import tempfile
import unittest
import uuid

import actor_experience_rewards as aer
import gm_core
from native_mall_catalog import MallCatalog
from native_purchase_store import PurchaseStore, State
import story_complete_all as sca
import story_meditation_branch
import story_modern_entry
import story_opening
import story_wanxiang_main


class FakeMall:
    def __init__(self, store, catalog):
        self.store = store
        self.catalog = catalog
        self.actor = store.actor
        self.items = type('Items', (), {
            'profile': None,
            'bag': type('Bag', (), {'effect_handler': type('Eff', (), {'powers': {}})()})(),
        })()

    def _restore(self):
        pass


class TestCompleteMainStory(unittest.TestCase):
    def test_all_14_careers_complete_cleanly_and_are_idempotent(self):
        now = 1798600000
        for career in range(14):
            state = State([], {}, {}, {}, {})
            role = {'actor_id': 281475032260700 + career, 'career': career, 'level': 150}
            info = sca.complete_main_story(state, role, now=now)
            self.assertEqual(info['route'], career)
            self.assertGreater(info['completed_quests'], 20)

            story_opening.validate(state.story_opening)
            held, committed = story_opening.rows(state.story_opening, role['level'], now)
            self.assertEqual(held, [], f'Career {career} still has active quests: {held}')
            self.assertIn(info['terminal_quest'], committed)

            summary = sca.story_summary(state, role)
            self.assertTrue(summary['completed'], f'Career {career} summary not completed: {summary}')
            self.assertEqual(summary['done'], summary['total'])

            # Idempotency: calling a second time must keep state valid & preserve receipts
            before_receipts = list(state.story_opening['receipt'])
            info2 = sca.complete_main_story(state, role, now=now + 60)
            self.assertEqual(info2['completed_quests'], info['completed_quests'])
            self.assertEqual(state.story_opening['receipt'], before_receipts)
            story_opening.validate(state.story_opening)

    def test_preserves_existing_story_xp_journal_receipts(self):
        now = 1798600000
        actor = 281475032260660
        old_token = 'a' * 32 + '.' + 'b' * 64
        state = State([], {}, {}, {}, {})
        state.story_opening = {'quest': 2, 'since': now - 100, 'bits': 0, 'receipt': [old_token]}
        jkey = aer.journal_key(actor, 'story', old_token)
        state.gm_history[jkey] = {
            'command': {'action': 'experience_reward', 'source': 'story', 'token': old_token},
            'result': {'_kind': aer.KIND, '_pending_role_write': False, 'previous_level': 1, 'level': 2, 'career': 1},
        }
        role = {'actor_id': actor, 'career': 1, 'level': 150}
        sca.complete_main_story(state, role, now=now)
        self.assertIn(old_token, state.story_opening['receipt'])
        aer.validate_journals(state, actor)

    def test_low_level_character_skips_high_level_story_skills_without_error(self):
        now = 1798600000
        state = State([], {}, {}, {}, {})
        role = {'actor_id': 281475032260888, 'career': 0, 'level': 5}
        info = sca.complete_main_story(state, role, now=now)
        self.assertGreater(info['completed_quests'], 800)
        story_opening.validate(state.story_opening)

    def test_real_local_saves_execute_gm_command_and_reload_cleanly(self):
        here = Path(__file__).resolve().parent
        roles_file = here / 'offline_roles.json'
        if not roles_file.is_file():
            self.skipTest('No offline_roles.json in workspace')
        roles = json.loads(roles_file.read_text(encoding='utf-8')).get('roles', [])
        cat = MallCatalog()
        tested = 0
        with tempfile.TemporaryDirectory(prefix='story_gm_test_') as td:
            tmp = Path(td)
            for role in roles:
                actor = int(role['actor_id'])
                src = here / f'role_inventory_{actor}.mall.json'
                if not src.is_file():
                    continue
                dst = tmp / src.name
                shutil.copy2(src, dst)
                store = PurchaseStore(dst, actor, cat.policies)
                mall = FakeMall(store, cat)
                req_id = uuid.uuid4().hex
                result, packets = gm_core.execute(
                    mall,
                    {'action': 'complete_main_story'},
                    req_id,
                    role=role,
                )
                self.assertIn('已一键完成全部主线任务', result['message'])
                self.assertEqual(packets, [])  # offline mode returns empty sync packets

                # Reload from disk using a fresh PurchaseStore to guarantee 100% persistence validity
                reloaded = PurchaseStore(dst, actor, cat.policies)
                held, committed = story_opening.rows(reloaded.state.story_opening, role['level'], int(reloaded.wall_clock()))
                self.assertEqual(held, [])
                self.assertGreater(len(committed), 20)

                # Verify sub-branch prepare() does NOT respawn any lingering main quest on next login
                fake_quick = type('Q', (), {'role': role, 'clock': lambda self: reloaded.wall_clock()})()
                wx = story_wanxiang_main.WanxiangMain(fake_quick)
                mod = story_modern_entry.ModernEntry(fake_quick)
                med = story_meditation_branch.MeditationBranch(fake_quick)
                draft = deepcopy(reloaded.state)
                self.assertFalse(wx.prepare(draft))
                self.assertFalse(mod.prepare(draft))
                self.assertFalse(med.prepare(draft))
                tested += 1
        self.assertGreaterEqual(tested, 1)


if __name__ == '__main__':
    unittest.main()
