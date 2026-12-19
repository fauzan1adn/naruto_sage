import base64
import json
import tempfile
import threading
import tkinter as tk
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import Mock, patch

from mission_app import MissionApp, xp_remaining
from sage_battle import plan_battle, simulate
import sage_runner
from sage_runner import MissionRunner, eudemon_auto, reset_date, run_loop


def fixture():
    profile = {'character_data': {'character_id': 1, 'character_level': 2, 'character_gender': 0},
               'character_sets': {'weapon': 'wpn_01', 'back_item': 'back_01', 'accessory': 'accessory_01',
                                  'clothing': 'set_01_0', 'hairstyle': 'hair_01_0', 'skills': 'skill_10'},
               'character_points': {f'atrrib_{k}': 2 if k == 'fire' else 0 for k in ('wind', 'fire', 'lightning', 'water', 'earth')}}
    mission = {'id': 'msn_1', 'name': 'Training', 'grade': 'c', 'level': 1, 'enemies': ['ene_01']}
    assets = {'weapon-effect': {}, 'set-effect': {'sets': []},
              'back_item-effect': {'back_01': {'effects': [{'effect': 'damage_reduce', 'calc_type': 'percent', 'amount': 5, 'passive': True, 'chance': 100}]}},
              'accessory-effect': {'accessory_01': {'effects': [{'effect': 'damage_increase', 'calc_type': 'percent', 'amount': 2, 'passive': True, 'chance': 100}]}},
              'library': {'wpn_01': {'damage': 7}}, 'skill-effect': {},
              'skills': {'skill_10': {'id': 'skill_10', 'type': '2', 'damage': 20, 'target': 'Single', 'cp_cost': 30, 'cooldown': 2}},
              'enemy': {'ene_01': {'id': 'ene_01', 'level': 1, 'hp': 50, 'agility': 8, 'critical': 5,
                                    'reactive': 5, 'attacks': [{'dmg': 1, 'cooldown': 0, 'effects': []}]}}}
    return profile, mission, assets


class CombatTest(unittest.TestCase):
    def test_fire_cooldown_weapon_fallback_and_overkill(self):
        profile, mission, assets = fixture()
        rng = Mock()
        rng.randint.return_value = 100
        battle = simulate(plan_battle(profile, mission, assets), rng)
        self.assertEqual(battle, {'damage': 54, 'turns': 6, 'hp': 100, 'cp': 94, 'lost': False})
        self.assertEqual(profile['character_data']['character_level'], 2)

    def test_highest_damage_ready_skill_rotates_and_respects_chakra(self):
        profile, mission, assets = fixture()
        profile['character_sets'].update(skills='skill_10,skill_11', accessory='')
        profile['character_points']['atrrib_fire'] = 0
        weak = assets['skills']['skill_10']
        weak['damage'] = 180
        assets['skills']['skill_11'] = dict(weak, id='skill_11', damage=200)
        plan = plan_battle(profile, mission, assets)
        rng = Mock()
        rng.randint.return_value = 100
        for hp, expected in ((190, 200), (201, 380), (381, 580)):
            with self.subTest(hp=hp):
                plan['enemies'][0]['hp'] = hp
                self.assertEqual(simulate(plan, rng)['damage'], expected)
        plan['enemies'][0]['hp'] = 180
        plan['skills'][1]['cp_cost'] = plan['player']['cp'] + 1
        self.assertEqual(simulate(plan, rng)['damage'], 180)

    def test_unknown_enemy_effect_is_ignored_but_level_still_rejected(self):
        profile, mission, assets = fixture()
        assets['enemy']['ene_01']['attacks'][0]['effects'] = [{'effect': 'stun'}]
        rng = Mock()
        rng.randint.return_value = 100
        self.assertEqual(simulate(plan_battle(profile, mission, assets), rng)['damage'], 54)
        mission['level'] = 3
        with self.assertRaisesRegex(ValueError, 'Butuh level'):
            plan_battle(profile, mission, assets)

    def test_any_library_weapon_without_effect_is_supported(self):
        profile, mission, assets = fixture()
        profile['character_sets']['weapon'] = 'wpn_03'
        assets['library']['wpn_03'] = {'damage': 10}
        self.assertEqual(plan_battle(profile, mission, assets)['player']['weapon'], 10)
        profile['character_sets']['weapon'] = 'wpn_99'
        self.assertEqual(plan_battle(profile, mission, assets)['player']['weapon'], 1)

    def test_blind_attack_and_enemy_cooldown_are_supported(self):
        p, m, a = fixture()
        a['enemy']['ene_01']['attacks'].append({'dmg': 1, 'cooldown': 2, 'effects': [
            {'effect': 'blind', 'target': 'enemy', 'calc_type': 'percent', 'amount': 25, 'duration': 2}]})
        plan = plan_battle(p, m, a)
        self.assertEqual(len(plan['enemies'][0]['attacks']), 2)
        rng = Mock()
        rng.randint.return_value = 100
        simulate(plan, rng)
        self.assertEqual(plan['player']['blinds'], [])

    def test_skill_effect_schema_is_not_silently_ignored(self):
        p, m, a = fixture()
        a['skill-effect']['skill_10'] = {'skill_id': 'skill_10', 'skill_effect': [{'effect': 'burn'}]}
        self.assertEqual(plan_battle(p, m, a)['skills'], [])

    def test_pet_talent_senjutsu_class_do_not_block_start(self):
        p, m, a = fixture()
        p.update(pet_data={'pet_id': 1})
        p['character_data'].update(character_talent_1='skill_5001', character_talent_2='skill_5002',
                                   character_senjutsu='skill_6001', character_class='skill_4002')
        self.assertEqual(plan_battle(p, m, a)['player']['level'], 2)

    def test_tp_and_premium_missions_are_no_longer_filtered(self):
        p, m, a = fixture()
        m['grade'] = 'tp'
        m['premium'] = True
        self.assertEqual(plan_battle(p, m, a)['player']['level'], 2)

    def test_lost_simulation_reports_flag_instead_of_blocking(self):
        p, m, a = fixture()
        plan = plan_battle(p, m, a)
        plan['player']['hp'] = 1
        rng = Mock()
        rng.randint.return_value = 100
        self.assertTrue(simulate(plan, rng)['lost'])


class XpTest(unittest.TestCase):
    def test_remaining_xp_uses_client_table(self):
        self.assertEqual(xp_remaining(1, 0), 15)
        self.assertEqual(xp_remaining(2, 71), 233)
        self.assertEqual(xp_remaining(2, 999), 0)
        self.assertIsNone(xp_remaining(85, 0))


class MissionPickerTest(unittest.TestCase):
    def test_level_gate_unlock_and_start_recheck(self):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk requires a desktop display')
        self.addCleanup(root.destroy)
        root.withdraw()
        profile, first, _ = fixture()
        profile['character_data']['character_level'] = 3
        second = dict(first, id='msn_2', name='Second Training', level=3)
        ready = dict(first, id='msn_3', grade='b')
        higher = dict(first, id='msn_4', name='Level 4 Training', level=4)
        app = MissionApp(root, loop_runner=Mock())
        later = dict(first, id='msn_5', name='Level 5 Training', level=5)
        app.game = Mock(missions=[first, second, ready, higher, later], usable=True, client=Mock(character=profile),
                        daily_done=lambda mission: False)
        reasons = {'msn_1': 'Perlengkapan wpn_03 belum didukung simulator', 'msn_2': 'Efek musuh belum didukung'}
        app.game.reason.side_effect = lambda mission: reasons.get(mission['id'], '')

        app.refresh_missions(prefer_ready=True)
        self.assertEqual(app.grade.get(), 'B')
        self.assertEqual(app.selected, ready)

        app.grade_choice.set('C')
        app.refresh_missions()
        menu = app.mission_menu
        self.assertEqual(str(app.mission_choice['state']), 'normal')
        self.assertEqual(menu.index('end'), 3)
        self.assertIn('Lv 4 · Level 4 Training', menu.entrycget(2, 'label'))
        self.assertIn(reasons['msn_1'], app.reason.get())
        self.assertIn('mulai Lv 4 belum terbuka', app.reason.get())
        self.assertEqual(menu.entrycget(2, 'state'), 'disabled')
        before = app.mission_text.get()
        menu.invoke(2)
        self.assertEqual(app.mission_text.get(), before)
        menu.invoke(1)
        self.assertIn(reasons['msn_2'], app.reason.get())
        self.assertEqual(str(app.start_button['state']), 'disabled')

        profile['character_data']['character_level'] = 4
        app.refresh_missions()
        self.assertEqual(menu.entrycget(2, 'state'), 'normal')
        self.assertEqual(menu.entrycget(3, 'state'), 'disabled')
        self.assertEqual(app.selected, higher)
        self.assertEqual(str(app.start_button['state']), 'normal')
        reasons['msn_4'] = 'Sesi perlu dimuat ulang'
        app.start_button.invoke()
        self.assertIn('Start dibatalkan: Sesi perlu dimuat ulang', app.status.get())
        self.assertEqual(str(app.start_button['state']), 'disabled')
        app.loop_runner.assert_not_called()

        del reasons['msn_4']
        app.refresh_missions()
        with patch.object(app, 'launch') as launch:
            app.start_button.invoke()
            operation, event = launch.call_args.args
            self.assertEqual(event, 'finished')
            operation()
        self.assertIn('Menyiapkan Level 4 Training', app.status.get())
        self.assertEqual(app.loop_runner.call_args.args[:3], (app.game, higher, 3))


class ExamUiTest(unittest.TestCase):
    def test_auto_exam_uses_selected_exam_and_stage(self):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk requires a desktop display')
        self.addCleanup(root.destroy)
        root.withdraw()
        app = MissionApp(root, exam_runner=Mock())
        app.game = Mock(client=Mock())
        app.game.client.character = {'character_data': {'character_id': 7}}
        app.exam_kind.set('Jounin')
        app.exam_stage.set('Stage 3')
        with patch.object(app, 'launch') as launch:
            app.auto_exam()
            operation, event = launch.call_args.args
            self.assertEqual(event, 'exam_done')
            operation()
        app.exam_runner.assert_called_once_with(app.game.client)
        self.assertEqual(app.exam_runner.return_value.run.call_args.args[:2], ('jounin', 3))


class LoopTest(unittest.TestCase):
    def setUp(self):
        patcher = patch('sage_runner.MISSION_GAP', 0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_three_and_ten(self):
        for count in (1, 3, 10):
            game = Mock()
            game.clear.side_effect = lambda mission: {'xpGained': 20}
            emit = Mock()
            result = run_loop(game, {}, count, threading.Event(), emit)
            self.assertEqual(result['completed'], count)
            self.assertEqual(game.clear.call_count, count)
            game.verify.assert_called_once()

    def test_stop_finishes_active_clear_and_verifies(self):
        game, stop, events = Mock(), threading.Event(), []
        def clear(mission):
            stop.set()
            return {'xpGained': 20}
        game.clear.side_effect = clear
        result = run_loop(game, {}, None, stop, lambda kind, data: events.append((kind, data)))
        self.assertEqual(result, {'completed': 1, 'stopped': True, 'exhausted': False})
        self.assertEqual(game.clear.call_count, 1)
        self.assertEqual(len([e for e in events if e[0] == 'clear']), 1)
        game.verify.assert_called_once()

    def test_unknown_result_is_not_retried(self):
        game = Mock()
        game.clear.side_effect = ValueError('hasil tidak pasti')
        with self.assertRaises(ValueError):
            run_loop(game, {}, 3, threading.Event(), Mock())
        self.assertEqual(game.clear.call_count, 1)
        game.verify.assert_not_called()

    def test_stop_before_start_does_nothing(self):
        game, stop = Mock(), threading.Event()
        stop.set()
        self.assertEqual(run_loop(game, {}, 3, stop, Mock())['completed'], 0)
        game.clear.assert_not_called()
        game.verify.assert_not_called()

    @patch('sage_runner.simulate', return_value={'damage': 54})
    @patch('sage_runner.call')
    def test_unconfirmed_mission_stops_without_retry(self, rpc, simulate):
        profile, mission, assets = fixture()
        profile['character_data'].update(character_gold=0, character_xp=0)

        def runner():
            item = MissionRunner.__new__(MissionRunner)
            item.client = Mock(character=profile, client_info={'size': 1, 'proof': 'fixture', 'seed': 1})
            item.client.load_character.return_value = {'character_data': dict(profile['character_data'])}
            item.assets = assets
            item._loaded_skills = Mock(return_value=[])
            item.usable = True
            return item

        cases = (([None], 'Server menolak masuk', True),
                 (['fixture000', None], 'Hasil misi belum terkonfirmasi', False),
                 ([ValueError('Respons tidak valid')], 'Respons tidak valid', False))
        for replies, message, reusable in cases:
            with self.subTest(message=message):
                item = runner()
                rpc.reset_mock()
                rpc.side_effect = replies
                with self.assertRaisesRegex(ValueError, message):
                    item.clear(mission)
                if reusable:
                    self.assertTrue(item.usable)
                    item.client.load_character.assert_called_once()
                else:
                    self.assertIn('Sesi misi terkunci', item.reason(mission))
                self.assertEqual(rpc.call_count, len(replies))

        item = runner()
        item.client.load_character.side_effect = ValueError('profil ditolak')
        rpc.reset_mock()
        rpc.side_effect = [None]
        with self.assertRaisesRegex(ValueError, 'Sesi tidak dapat diverifikasi'):
            item.clear(mission)
        self.assertFalse(item.usable)

        from sage_runner import MissionUnavailable
        item = runner()
        item.client.load_character.side_effect = ValueError('429 juga memblokir profil')
        rpc.reset_mock()
        rpc.side_effect = [{'status': 2, 'error': 429, 'result': 'you are being rate limit'}]
        with self.assertRaises(MissionUnavailable) as caught:
            item.clear(mission)
        self.assertTrue(caught.exception.rate_limited)
        self.assertTrue(item.usable)
        item.client.load_character.assert_not_called()

        # A throttled profile read is not a dead session: wait instead of re-login.
        from sage_api import RateLimited
        item = runner()
        item.client.load_character.side_effect = RateLimited('429')
        rpc.reset_mock()
        rpc.side_effect = [None]
        with self.assertRaises(MissionUnavailable) as caught:
            item.clear(mission)
        self.assertTrue(caught.exception.rate_limited)
        self.assertTrue(item.usable)

    def test_rejected_start_retries_then_rotates(self):
        from sage_runner import MissionUnavailable
        game, stop, events = Mock(), threading.Event(), []
        first, second = {'id': 'msn_1', 'name': 'One'}, {'id': 'msn_2', 'name': 'Two'}
        calls = []
        def clear(mission):
            calls.append(mission['id'])
            if mission is first:
                raise MissionUnavailable('Server menolak masuk msn_1')
            stop.set()
            return {'xpGained': 20}
        game.clear.side_effect = clear
        with patch('sage_runner.RETRY_DELAY', 0):
            result = run_loop(game, first, None, stop, lambda k, d: events.append((k, d)), missions=[first, second])
        self.assertEqual(calls, ['msn_1', 'msn_1', 'msn_1', 'msn_2'])
        self.assertTrue(result['exhausted'])
        self.assertEqual(result['completed'], 1)

    def test_tp_rejection_stops_without_retry(self):
        from sage_runner import MissionUnavailable
        game, stop, events = Mock(), threading.Event(), []
        tp = {'id': 'msn_tp', 'name': 'TP One', 'grade': 'tp'}
        other = {'id': 'msn_2', 'name': 'Two', 'grade': 'c'}
        calls = []
        def clear(mission):
            calls.append(mission['id'])
            raise MissionUnavailable('Server menolak masuk msn_tp')
        game.clear.side_effect = clear
        result = run_loop(game, tp, None, stop, lambda k, d: events.append((k, d)), missions=[tp, other])
        self.assertEqual(calls, ['msn_tp'])
        self.assertEqual(result['completed'], 0)
        game.verify.assert_not_called()

    def test_timeout_maps_to_request_timeout(self):
        from sage_api import RequestTimeout
        class Boom(Exception):
            pass
        response = Mock()
        with patch('sage_api.requests.post', side_effect=Boom('curl: (28) Operation timed out after 20002 milliseconds')):
            with self.assertRaises(RequestTimeout):
                sage_runner.call('x.y', [])

    def test_gap_grows_after_throttle(self):
        game = Mock()
        game.clear.side_effect = [sage_runner.RateLimited('429'), {'xpGained': 1}]
        stop, waits = Mock(), []
        stop.is_set.return_value = False
        stop.wait.side_effect = lambda seconds: waits.append(seconds) or False
        with patch('sage_runner.MISSION_GAP', 1), patch('sage_runner.RATE_LIMIT_DELAY', 0):
            run_loop(game, {}, 1, stop, Mock())
        self.assertIn(3, waits)

    def test_rate_limited_exception_waits_and_retries(self):
        game = Mock()
        game.clear.side_effect = [sage_runner.RateLimited('Server membatasi permintaan (429)'), {'xpGained': 1}]
        with patch('sage_runner.RATE_LIMIT_DELAY', 0):
            result = run_loop(game, {}, 1, threading.Event(), Mock())
        self.assertEqual(result['completed'], 1)

    def test_rate_limit_429_retries_same_mission_with_backoff(self):
        from sage_runner import MissionUnavailable
        game, stop, events = Mock(), threading.Event(), []
        mission, calls = {'id': 'msn_1', 'name': 'One'}, []
        def clear(item):
            calls.append(item['id'])
            if len(calls) < 3:
                raise MissionUnavailable('Server menolak masuk (respons: 429)', rate_limited=True)
            stop.set()
            return {'xpGained': 20}
        game.clear.side_effect = clear
        with patch('sage_runner.RATE_LIMIT_DELAY', 0), patch('sage_runner.RATE_LIMIT_MAX', 0):
            result = run_loop(game, mission, None, stop, lambda k, d: events.append((k, d)), missions=[mission])
        self.assertEqual(calls, ['msn_1'] * 3)
        self.assertEqual(result['completed'], 1)
        self.assertFalse(result['exhausted'])

    @patch('sage_runner.simulate', return_value={'damage': 54})
    @patch('sage_runner.call')
    def test_finish_must_match_profile_before_counting_clear(self, rpc, simulate):
        profile, mission, assets = fixture()
        profile['character_data'].update(character_gold=100, character_xp=11)
        runner = MissionRunner.__new__(MissionRunner)
        runner.client = Mock(character=profile, client_info={'size': 1, 'proof': 'fixture', 'seed': 1})
        runner.client.load_character.return_value = {'character_data': dict(profile['character_data'], character_gold=120, character_xp=31)}
        runner.usable, runner.assets = True, assets
        runner._loaded_skills = Mock(return_value=[{'_': 'skill_10', '__': 29029}])
        rpc.side_effect = ['fixture000', {'status': 1, 'result': [20, 20], 'xp': 31, 'level': 2}]
        result = runner.clear(mission)
        self.assertEqual(result['goldGained'], 20)
        self.assertTrue(runner.usable)
        args = rpc.call_args_list[0].args[1]
        self.assertEqual(args[2:5], ['ene_01', 'id:ene_01|hp:50|agility:8', 11])
        finish_args = rpc.call_args_list[1].args[1]
        self.assertEqual(finish_args[4], 54)
        self.assertEqual(json.loads(base64.b64decode(finish_args[6]))['____'], [{'_': 'skill_10', '__': 29029}])
        rpc.reset_mock()
        rpc.side_effect = ['fixture000', {'status': 1, 'result': [20, 20], 'xp': 999, 'level': 2}]
        with self.assertRaisesRegex(ValueError, 'Profil akhir'):
            runner.clear(mission)
        self.assertFalse(runner.usable)
        self.assertEqual(rpc.call_count, 2)

        runner.usable = True
        rpc.side_effect = ['fixture000', {'status': 1, 'result': [None, 20], 'xp': 31, 'level': 2}]
        with self.assertRaises(TypeError):
            runner.clear(mission)
        self.assertFalse(runner.usable)


class DailyResetTest(unittest.TestCase):
    def test_game_day_flips_at_reset_hour(self):
        self.assertEqual(reset_date(datetime(2026, 12, 15, 13, 59)), date(2026, 12, 14))
        self.assertEqual(reset_date(datetime(2026, 12, 15, 14, 0)), date(2026, 12, 15))
        self.assertEqual(reset_date(datetime(2026, 12, 16, 0, 30)), date(2026, 12, 15))

    def test_eudemon_pipeline_stops_at_level_cap(self):
        game = Mock()
        game.character = {'character_level': 80}
        game.eudemon_targets.return_value = [
            {'name': 'B50', 'level': 50, 'tries': 1, 'kind': 'eudemon', 'value': 1, 'enemies': ['e']},
            {'name': 'B90', 'level': 90, 'tries': 1, 'kind': 'eudemon', 'value': 2, 'enemies': ['e']},
        ]
        game.hunt.return_value = {'xpGained': 1, 'goldGained': 1}
        result = eudemon_auto(game, threading.Event(), Mock(), max_level=80, wait_reset=False)
        self.assertEqual(result['completed'], 1)
        self.assertEqual([c.args[0]['name'] for c in game.hunt.call_args_list], ['B50'])


class DailyLimitTest(unittest.TestCase):
    def test_tp_clear_is_greyed_until_tomorrow(self):
        profile, mission, _ = fixture()
        mission = dict(mission, grade='tp')
        with tempfile.TemporaryDirectory() as tmp, patch('sage_runner.CLEARS_PATH', Path(tmp) / 'daily.json'):
            runner = MissionRunner.__new__(MissionRunner)
            runner.client, runner.usable = Mock(character=profile), True
            self.assertFalse(runner.daily_done(mission))
            runner.mark_daily(mission)
            self.assertTrue(runner.daily_done(mission))
            self.assertIn('Sudah selesai hari ini', runner.reason(mission))
            del runner._daily_cache
            self.assertTrue(runner.daily_done(mission))

            normal = dict(mission, grade='c')
            runner.mark_daily(normal)
            self.assertFalse(runner.daily_done(normal))


class HuntTest(unittest.TestCase):
    def runner(self):
        profile, _, _ = fixture()
        profile['character_data'].update(character_gold=100, character_xp=11)
        item = MissionRunner.__new__(MissionRunner)
        item.client = Mock(character=profile, client_info={'size': 1, 'proof': 'fixture', 'seed': 1})
        item.client._session = 'session'
        item.client.load_character.return_value = {'character_data': dict(profile['character_data'], character_gold=190, character_xp=71)}
        item.usable = True
        item._loaded_skills = Mock(return_value=[])
        return item, profile

    @patch('sage_runner.call')
    def test_hunting_targets_use_zone_offset(self, rpc):
        item, _ = self.runner()
        rpc.side_effect = [{'status': 2}, {'status': 1, 'zones': [{'easyBoss': ['ene_81'], 'hardBoss': None},
                                                                 {'easyBoss': None, 'hardBoss': ['ene_84', 'ene_85']}],
                                         'bosses': {'ene_81': {'name': 'Ginkotsu'}, 'ene_84': {'name': 'Tengu'}, 'ene_85': {'name': 'Tengu 2'}}}]
        targets = item.hunting_targets()
        self.assertEqual([t['value'] for t in targets], [1, 2])
        self.assertIn('Ginkotsu', targets[0]['name'])
        self.assertIn('Tengu & Tengu 2', targets[1]['name'])
        self.assertEqual(rpc.call_args_list[0].args[1], ['session', 1])

    @patch('sage_runner.call')
    @patch('sage_runner.load_eudemon_bosses', return_value=[
        {'id': ['ene_460'], 'num': 0, 'name': 'Kamaitachi', 'lvl': '10'},
        {'id': ['ene_461'], 'num': 1, 'name': 'Hell Horse', 'lvl': '20'}])
    def test_eudemon_targets_show_remaining_tries(self, bosses, rpc):
        item, _ = self.runner()
        rpc.return_value = {'status': 1, 'data': '3,0'}
        targets = item.eudemon_targets()
        self.assertEqual([(t['value'], t['tries']) for t in targets], [(0, 3), (1, 0)])

    @patch('sage_runner.call')
    def test_hunt_verifies_hash_and_finishes(self, rpc):
        import hashlib
        item, profile = self.runner()
        code = 'battlecode1'
        rpc.side_effect = [{'status': 1, 'code': code, 'hash': hashlib.sha256(b'1' + str(profile['character_data']['character_id']).encode() + code.encode()).hexdigest().upper()},
                           {'status': 1, 'result': ['material_01']}]
        result = item.hunt({'kind': 'hunting', 'value': '1', 'name': 'Zone 1 Easy', 'enemies': ['ene_81']})
        self.assertEqual(result['gold'], 190)
        self.assertTrue(item.usable)
        finish_args = rpc.call_args_list[1].args[1]
        self.assertEqual(finish_args[:3], [1, '1', code])
        self.assertEqual(finish_args[3], hashlib.sha256(b'11' + code.encode()).hexdigest())

    @patch('sage_runner.call')
    def test_hunt_warns_on_unexpected_hash_but_still_finishes(self, rpc):
        item, _ = self.runner()
        rpc.side_effect = [{'status': 1, 'code': 'abc', 'hash': 'deadbeef'},
                           {'status': 1, 'result': ['material_01']}]
        events = []
        result = item.hunt({'kind': 'eudemon', 'value': 0, 'name': 'Kamaitachi', 'enemies': ['ene_460']},
                           lambda kind, data: events.append((kind, data)))
        self.assertEqual(result['name'], 'Kamaitachi')
        self.assertTrue(any('tidak cocok' in data for kind, data in events if kind == 'status'))
        self.assertEqual(rpc.call_count, 2)

    @patch('sage_runner.call')
    def test_eudemon_start_hash_uses_client_order(self, rpc):
        import hashlib
        item, profile = self.runner()
        identifier, code = profile['character_data']['character_id'], 'abc'
        rpc.side_effect = [{'status': 1, 'code': code,
                            'hash': hashlib.sha256(f'{identifier}{code}0'.encode()).hexdigest()},
                           {'status': 1, 'result': []}]
        item.hunt({'kind': 'eudemon', 'value': 0, 'name': 'Kamaitachi', 'enemies': ['ene_460']})
        self.assertEqual(rpc.call_args_list[1].args[1][3], hashlib.sha256(f'0{identifier}{code}'.encode()).hexdigest())

    def test_hunt_loop_decrements_remaining_tries(self):
        from sage_runner import hunt_loop
        game = Mock()
        game.hunt.side_effect = lambda target, emit=None: {'name': 'Kamaitachi', 'xpGained': 1, 'goldGained': 2}
        target = {'kind': 'eudemon', 'name': 'Kamaitachi', 'value': 0, 'tries': 3}
        events = []
        result = hunt_loop(game, target, threading.Event(), lambda kind, data: events.append((kind, data)))
        self.assertEqual(result['completed'], 3)
        self.assertEqual(result['xpGained'], 3)
        self.assertEqual([data['remaining'] for kind, data in events if kind == 'hunt'], [2, 1, 0])
        self.assertEqual(target['tries'], 0)

    def test_auto_eudemon_stops_at_level_gate(self):
        from sage_runner import eudemon_auto
        game = Mock(character={'character_level': 75})
        game.eudemon_targets.return_value = [
            {'kind': 'eudemon', 'name': 'Kamaitachi · Lv 10', 'level': 10, 'tries': 2, 'value': 0, 'enemies': ['ene_460']},
            {'kind': 'eudemon', 'name': 'Infernal Chimera · Lv 80', 'level': 80, 'tries': 3, 'value': 9, 'enemies': ['ene_470']}]
        game.hunt.side_effect = lambda target, emit=None: {'name': target['name'], 'xpGained': 10, 'goldGained': 20}
        events = []
        result = eudemon_auto(game, threading.Event(), lambda kind, data: events.append((kind, data)), poll_seconds=0)
        self.assertEqual(result['completed'], 2)
        self.assertIn('Level belum cukup', result['reason'])
        self.assertEqual(game.hunt.call_count, 2)
        self.assertEqual(events[0][0], 'auto_targets')
        self.assertEqual([data['remaining'] for kind, data in events if kind == 'hunt'], [1, 0])

    def test_auto_eudemon_waits_then_farms_again(self):
        from sage_runner import eudemon_auto
        stop = threading.Event()
        game = Mock(character={'character_level': 10})
        fresh = [{'kind': 'eudemon', 'name': 'Kamaitachi · Lv 10', 'level': 10, 'tries': 0, 'value': 0, 'enemies': ['ene_460']}]
        ready = [dict(fresh[0], tries=1)]
        game.eudemon_targets.side_effect = [fresh, ready, ready]
        game.hunt.side_effect = lambda target, emit=None: (stop.set() or {'name': target['name']})
        events = []
        result = eudemon_auto(game, stop, lambda kind, data: events.append((kind, data)), poll_seconds=0)
        self.assertEqual(result['completed'], 1)
        self.assertTrue(any(kind == 'status' and 'menunggu reset' in data for kind, data in events))

    @patch('sage_runner.RATE_LIMIT_DELAY', 0)
    def test_hunt_loop_waits_through_rate_limit(self):
        from sage_runner import MissionUnavailable, hunt_loop
        game = Mock()
        game.hunt.side_effect = [MissionUnavailable('429 rate limit', rate_limited=True),
                                 {'name': 'Zone 1 Easy', 'xpGained': 5, 'goldGained': 6}]
        target = {'kind': 'hunting', 'name': 'Zone 1 Easy', 'value': 1, 'material': 5, 'cost': 5}
        events = []
        result = hunt_loop(game, target, threading.Event(), lambda kind, data: events.append((kind, data)))
        self.assertEqual(result['completed'], 1)
        self.assertTrue(any(kind == 'status' and 'menunggu' in data for kind, data in events))

    @patch('sage_runner.RATE_LIMIT_DELAY', 0)
    def test_auto_eudemon_retries_rate_limited_start(self):
        from sage_runner import MissionUnavailable, eudemon_auto
        stop = threading.Event()
        game = Mock(character={'character_level': 10})
        game.eudemon_targets.return_value = [{'kind': 'eudemon', 'name': 'Kamaitachi · Lv 10', 'level': 10,
                                             'tries': 1, 'value': 0, 'enemies': ['ene_460']}]
        calls = {'n': 0}
        def hunt(target, emit=None):
            calls['n'] += 1
            if calls['n'] == 1:
                raise MissionUnavailable('429 rate limit', rate_limited=True)
            stop.set()
            return {'name': target['name']}
        game.hunt.side_effect = hunt
        events = []
        result = eudemon_auto(game, stop, lambda kind, data: events.append((kind, data)), poll_seconds=0)
        self.assertEqual(result['completed'], 1)
        self.assertEqual(result['reason'], '')
        self.assertTrue(any(kind == 'status' and 'menunggu' in data for kind, data in events))

    def test_hunt_loop_stops_when_server_refuses(self):
        from sage_runner import MissionUnavailable, hunt_loop
        game = Mock()
        game.hunt.side_effect = [{'name': 'X'}, MissionUnavailable('jatah habis')]
        events = []
        result = hunt_loop(game, {'name': 'X', 'tries': 0}, threading.Event(), lambda k, d: events.append(k))
        self.assertEqual(game.hunt.call_count, 0)
        result = hunt_loop(game, {'name': 'X'}, threading.Event(), lambda k, d: events.append(k))
        self.assertEqual(result['completed'], 1)
        self.assertEqual(events.count('hunt'), 1)


class HuntUiTest(unittest.TestCase):
    def test_hunt_targets_event_clears_busy_and_fills_choices(self):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk requires a desktop display')
        self.addCleanup(root.destroy)
        root.withdraw()
        app = MissionApp(root, loop_runner=Mock(), hunt_runner=Mock())
        app.game = Mock(usable=True)
        app.busy = True
        app.spinner.start(12)
        app.events.put(('hunt_targets', [{'kind': 'hunting', 'value': 1, 'name': 'Zone 1 Easy', 'enemies': ['ene_81']},
                                         {'kind': 'hunting', 'value': 2, 'name': 'Zone 2 Hard', 'enemies': ['ene_84', 'ene_85']}]))
        app.poll()
        self.assertFalse(app.busy)
        self.assertEqual(len(app.hunt_options), 2)
        self.assertEqual(app.hunt_target.get(), 'Zone 1 Easy')
        self.assertEqual(str(app.hunt_target_choice['state']), 'readonly')


class LogUiTest(unittest.TestCase):
    def app(self):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk requires a desktop display')
        self.addCleanup(root.destroy)
        root.withdraw()
        return MissionApp(root, loop_runner=Mock(), hunt_runner=Mock(), auto_runner=Mock())

    def test_status_log_is_readonly_and_selectable(self):
        app = self.app()
        app.status.set('Hunting selesai · 1 berburu')
        text = app.status_text.get('1.0', 'end')
        self.assertIn('Hunting selesai · 1 berburu', text)
        self.assertEqual(str(app.status_text['state']), 'disabled')

    def test_timeout_error_schedules_relogin(self):
        app = self.app()
        app._credentials = ('user', 'secret')
        app.game = Mock(usable=True)
        app.events.put(('error', 'Operasi gagal (Timeout): curl: (28) Operation timed out. Tidak dicoba ulang.'))
        app.poll()
        self.assertTrue(app._relogin_scheduled)
        self.assertIn('Login ulang otomatis', app.status.get())

    def test_session_lock_schedules_relogin(self):
        app = self.app()
        app._credentials = ('user', 'secret')
        app.game = Mock(usable=False)
        app.events.put(('error', 'Sesi tidak dapat diverifikasi setelah Start ditolak; login ulang'))
        app.poll()
        self.assertTrue(app._relogin_scheduled)
        self.assertIn('Login ulang otomatis dalam 10 detik', app.status.get())

    def test_auto_relogin_uses_stored_credentials(self):
        app = self.app()
        app._credentials = ('user', 'secret')
        app.connector = Mock(return_value='GAME')
        app.auto_relogin()
        self.assertEqual(app.connector.call_args.args, ('user', 'secret'))
        self.assertEqual(app._relogin_attempts, 1)

    def test_relogin_stops_after_five_attempts(self):
        app = self.app()
        app._credentials = ('user', 'secret')
        app.connector = Mock()
        app._relogin_attempts = 5
        app.auto_relogin()
        app.connector.assert_not_called()
        self.assertIn('gagal 5x', app.status.get())

    def pipeline_app(self, missions, done=lambda m: False, blocked=''):
        app = self.app()
        app.game = Mock(usable=True, missions=missions, reason=Mock(return_value=blocked), daily_done=done)
        app.game.character = {'character_level': 80, 'character_xp': 0, 'character_gold': 0, 'character_id': 1}
        app.game.client.character = {'character_data': app.game.character}
        app.game.client._characters = [{'id': 1, 'name': 'Main'}]
        return app

    def test_tp_sequence_skips_premium_slots(self):
        from mission_app import tp_missions
        missions = [{'id': i, 'grade': 'TP'} for i in range(1, 7)]
        self.assertEqual([m['id'] for m in tp_missions(missions, lambda m: False)], [1, 3, 4, 6])
        self.assertEqual([m['id'] for m in tp_missions(missions, lambda m: m['id'] == 1)], [3, 4, 6])

    def test_pipeline_runs_tp_then_eudemon_then_mission(self):
        missions = [{'id': i, 'name': f'TP{i}', 'grade': 'TP', 'level': 10} for i in range(1, 7)]
        missions.append({'id': 9, 'name': 'A-60 last', 'grade': 'A', 'level': 60})
        app = self.pipeline_app(missions)
        calls = []
        def fake_run(game, mission, count, stop, emit, missions=None):
            calls.append((mission['id'], count))
            return {'completed': 1}
        with patch('mission_app.run_loop', side_effect=fake_run),              patch('mission_app.eudemon_auto', return_value={'completed': 2}) as hunt:
            app.start_pipeline()
            while True:
                kind, data = app.events.get(timeout=5)
                if kind == 'pipeline_done':
                    break
        self.assertEqual(kind, 'pipeline_done')
        self.assertEqual(calls[:4], [(1, 1), (3, 1), (4, 1), (6, 1)])
        self.assertEqual(calls[4], (9, None))
        self.assertEqual(hunt.call_args.kwargs, {'max_level': 80, 'wait_reset': False})
        self.assertEqual(data, {'tp': 4, 'eudemon': 2, 'mission': 1, 'stopped': False})

    def test_pipeline_skips_tp_when_all_cleared(self):
        missions = [{'id': i, 'name': f'TP{i}', 'grade': 'TP', 'level': 10} for i in range(1, 7)]
        missions.append({'id': 9, 'name': 'A-60', 'grade': 'A', 'level': 60})
        app = self.pipeline_app(missions, done=lambda m: True)
        calls = []
        with patch('mission_app.run_loop', side_effect=lambda g, m, c, s, e, missions=None: calls.append((m['id'], c)) or {'completed': 1}),              patch('mission_app.eudemon_auto', return_value={'completed': 0}):
            app.start_pipeline()
            while app.events.get(timeout=5)[0] != 'pipeline_done':
                pass
        self.assertEqual(calls, [(9, None)])

    def test_pipeline_skips_blocked_a60(self):
        missions = [{'id': 9, 'name': 'A-60', 'grade': 'A', 'level': 60}]
        app = self.pipeline_app(missions, blocked='Terkunci')
        with patch('mission_app.run_loop') as loop, patch('mission_app.eudemon_auto', return_value={'completed': 0}):
            app.start_pipeline()
            while app.events.get(timeout=5)[0] != 'pipeline_done':
                pass
        loop.assert_not_called()

    def test_resume_launches_again_after_relogin(self):
        app = self.app()
        operation = Mock(return_value='done')
        app._resume = {'operation': operation, 'event': 'finished'}
        app.game = Mock(usable=True)
        app.resume_after_login()
        self.assertIsNone(app._resume)
        self.assertTrue(app.busy)
        self.assertEqual(app.events.get(timeout=3), ('finished', 'done'))


if __name__ == '__main__':
    unittest.main()
