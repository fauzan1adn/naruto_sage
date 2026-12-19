import unittest
from unittest.mock import Mock, patch

from sage_exam import CHUNIN_QUESTIONS, ExamRunner, stage_arguments


def client():
    item = Mock()
    item._session = 'session'
    item.character = {'character_data': {'character_id': 7}}
    return item


def rows(*statuses, claimed='1'):
    return [{'status': str(status), 'claimed': claimed if i == 0 else '1'} for i, status in enumerate(statuses)]


class ExamArgumentTest(unittest.TestCase):
    def test_stage_arguments_match_inspected_client(self):
        self.assertEqual(stage_arguments('chunin', 1),
                         [True, CHUNIN_QUESTIONS, [2, 3, 1, 1, 1]])
        self.assertEqual(stage_arguments('chunin', 2), [True, True, 2])
        self.assertEqual(stage_arguments('chunin', 3), [0, ['ene_65', 'ene_63', 'ene_64']])
        self.assertEqual(stage_arguments('chunin', 4), [['ene_68', 'ene_67', 'ene_66']])
        self.assertEqual(stage_arguments('chunin', 5), [['ene_45', 'ene_59']])
        self.assertEqual(stage_arguments('jounin', 1), [True, 7])
        self.assertEqual(stage_arguments('jounin', 2), [True, True, True, True])
        self.assertEqual(stage_arguments('jounin', 3), [4])
        self.assertEqual(stage_arguments('jounin', 4), [['ene_45', 'ene_59']])
        self.assertEqual(stage_arguments('jounin', 5), [['ene_45', 'ene_59']])
        self.assertEqual(stage_arguments('special', 1), [])
        self.assertEqual(stage_arguments('special', 13), [])


class ExamRunTest(unittest.TestCase):
    @patch('sage_exam.call')
    def test_run_one_chunin_stage(self, rpc):
        rpc.side_effect = [
            {'status': 1, 'data': rows(1, 0, 0, 0, 0)},
            {'status': 1, 'result': 'start_stage_1', 'hash': 'h'},
            {'status': 1},
            {'status': 1, 'data': rows(2, 1, 0, 0, 0)},
        ]
        events = []
        runner = ExamRunner(client())
        result = runner.run('chunin', 1, lambda kind, data: events.append((kind, data)))
        self.assertEqual(result, {'exam': 'chunin', 'stage': 1, 'completed': [1], 'promoted': False, 'statuses': [2, 1, 0, 0, 0]})
        self.assertEqual(rpc.call_args_list[1].args, ('ChuninExam.startStage', ['session', 7, 1]))
        finish = rpc.call_args_list[2].args[1]
        self.assertEqual(finish[:3], ['session', 7, 1])
        self.assertTrue(finish[3])
        self.assertEqual(finish[5], [2, 3, 1, 1, 1])

    @patch('sage_exam.call')
    def test_promote_when_all_stages_done(self, rpc):
        rpc.side_effect = [
            {'status': 1, 'data': rows(2, 2, 2, 2, 2, claimed='0')},
            {'status': 1},
        ]
        runner = ExamRunner(client())
        result = runner.run('jounin', 5, Mock())
        self.assertEqual(result, {'exam': 'jounin', 'stage': 5, 'completed': [], 'promoted': True, 'statuses': [2, 2, 2, 2, 2]})
        self.assertEqual(rpc.call_args_list[1].args, ('JouninExam.promoteToJounin', ['session', 7]))

    @patch('sage_exam.call')
    def test_special_jounin_promotes_with_class_skill(self, rpc):
        def item():
            client_item = client()
            return client_item
        data13 = rows(*([2] * 13), claimed='1')
        rpc.side_effect = [
            {'status': 1, 'data': data13},
            {'status': 1},
        ]
        result = ExamRunner(item()).run('special', 13, Mock(), class_skill='skill_4000')
        self.assertTrue(result['promoted'])
        self.assertEqual(rpc.call_args_list[1].args, ('SpecialJouninExam.promoteToSpecialJounin', ['session', 7, 'skill_4000']))

    @patch('sage_exam.call')
    def test_special_jounin_uses_chapter_offset_and_empty_finish_args(self, rpc):
        rpc.side_effect = [
            {'status': 1, 'data': rows(1, *([0] * 12))},
            {'status': 1, 'result': 'start_stage_11'},
            {'status': 1},
            {'status': 1, 'data': rows(2, 1, *([0] * 11))},
        ]
        result = ExamRunner(client()).run('special', 1, Mock())
        self.assertEqual(result['completed'], [1])
        self.assertEqual(rpc.call_args_list[1].args, ('SpecialJouninExam.startStage', ['session', 7, 11]))
        self.assertEqual(rpc.call_args_list[2].args, ('SpecialJouninExam.finishStage', ['session', 7, 11, []]))

    @patch('sage_exam.call')
    def test_special_jounin_requires_class_for_promotion(self, rpc):
        rpc.side_effect = [{'status': 1, 'data': rows(*([2] * 13))}]
        with self.assertRaisesRegex(ValueError, 'Pilih class'):
            ExamRunner(client()).run('special', 13, Mock())

    @patch('sage_exam.call')
    def test_special_jounin_skips_promotion_when_class_already_set(self, rpc):
        rpc.side_effect = [{'status': 1, 'data': rows(*([2] * 13))}]
        client_item = client()
        client_item.character['character_data']['character_class'] = 'skill_4002'
        result = ExamRunner(client_item).run('special', 13, Mock())
        self.assertFalse(result['promoted'])
        self.assertEqual(rpc.call_count, 1)

    @patch('sage_exam.call')
    def test_locked_stage_is_rejected(self, rpc):
        rpc.side_effect = [{'status': 1, 'data': rows(2, 0, 0, 0, 0)}]
        with self.assertRaisesRegex(ValueError, 'stage 2 masih terkunci'):
            ExamRunner(client()).run('chunin', 2, Mock())
        self.assertEqual(rpc.call_count, 1)


if __name__ == '__main__':
    unittest.main()


class SeniorTutorExamTest(unittest.TestCase):
    @staticmethod
    def chapters(*statuses):
        return [{'id': 24 + i, 'status': str(status)} for i, status in enumerate(statuses)]

    @patch('sage_exam.call')
    def test_tutor_stage_uses_chapter_ids(self, rpc):
        data = self.chapters(0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
        rpc.side_effect = [
            {'status': 1, 'data': data},
            {'status': 1, 'result': 'start_stage'},
            {'status': 1},
            {'status': 1, 'data': self.chapters(0, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)},
        ]
        runner = ExamRunner(client())
        result = runner.run('tutor', 1, lambda kind, data: None)
        self.assertEqual(rpc.call_args_list[0].args, ('NinjaTutorExam.getData', [7, 'session']))
        self.assertEqual(rpc.call_args_list[1].args, ('NinjaTutorExam.startStage', [7, 'session', 24]))
        self.assertEqual(rpc.call_args_list[2].args, ('NinjaTutorExam.finishStage', [7, 'session', 25, []]))
        self.assertEqual(result['completed'], [1])
        self.assertFalse(result['promoted'])

    @patch('sage_exam.call')
    def test_tutor_promotes_after_last_stage(self, rpc):
        done = [2] * 11 + [1, 0]
        rpc.side_effect = [
            {'status': 1, 'data': self.chapters(*done)},
            {'status': 1, 'result': 'start_stage'},
            {'status': 1},
            {'status': 1, 'data': self.chapters(*([2] * 13))},
            {'status': 1},
        ]
        runner = ExamRunner(client())
        result = runner.run('tutor', 6, lambda kind, data: None)
        self.assertEqual(rpc.call_args_list[1].args, ('NinjaTutorExam.startStage', [7, 'session', 34]))
        self.assertEqual(rpc.call_args_list[2].args, ('NinjaTutorExam.finishStage', [7, 'session', 35, []]))
        self.assertEqual(rpc.call_args_list[4].args, ('NinjaTutorExam.promoteToNinjaTutor', [7, 'session']))
        self.assertTrue(result['promoted'])
