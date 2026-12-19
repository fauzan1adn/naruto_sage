"""Chunin/Jounin/Special Jounin exam progression using the inspected client's AMF methods.

Exam battles are client-side; the server only records the stage result sent by
finishStage. This runner reports the same result the client would send after
finishing each stage, without replaying the quiz/map/battle content.
"""

import time

from sage_api import call

EXAMS = {
    'chunin': {'get': 'ChuninExam.getData', 'start': 'ChuninExam.startStage',
               'finish': 'ChuninExam.finishStage', 'promote': 'ChuninExam.promoteToChunin',
               'base': 0, 'stages': 5},
    'jounin': {'get': 'JouninExam.getData', 'start': 'JouninExam.startStage',
               'finish': 'JouninExam.finishStage', 'promote': 'JouninExam.promoteToJounin',
               'base': 5, 'stages': 5},
    'special': {'get': 'SpecialJouninExam.getData', 'start': 'SpecialJouninExam.startStage',
                'finish': 'SpecialJouninExam.finishStage',
                'promote': 'SpecialJouninExam.promoteToSpecialJounin',
                'base': 10, 'stages': 13},
    # Senior Ninja Tutor Exam: 6 stages, 13 chapters; each stage ends on its second
    # chapter (finishStage ids 25,27,29,31,33,35) and rows[11].status == 2 means passed.
    'tutor': {'get': 'NinjaTutorExam.getData', 'start': 'NinjaTutorExam.startStage',
              'finish': 'NinjaTutorExam.finishStage',
              'promote': 'NinjaTutorExam.promoteToNinjaTutor',
              'base': 0, 'stages': 6, 'chapters': 13},
}

# Special Jounin promotion needs the class skill; order follows the client's CLASS_NAME_ARR.
SPECIAL_CLASSES = {
    'Intelligence Class': 'skill_4002',
    'Surprise Attack Class': 'skill_4004',
    'Sensor Class': 'skill_4001',
    'Heavy Attack Class': 'skill_4003',
    'Medical Class': 'skill_4000',
}

# Mission_55_MC questions; "a" is the 0-based correct answer.
CHUNIN_QUESTIONS = [
    {'q': 'What was the first weapon that Shin gave you?', 'a': 2,
     'c': ['Axe', 'Claw', 'Kunai', 'Sword', 'I cannot remember'], 'id': 1},
    {'q': 'Which action allows you to gain Chakra in battle?', 'a': 3,
     'c': ['Dance', 'Run', 'Eat', 'Charge', 'Sleep'], 'id': 2},
    {'q': 'Which technique is specialized in illusions and transformations?', 'a': 1,
     'c': ['Taijutsu (Body Techniques)', 'Genjutsu (Illusionary Techniques)', 'Kenjutsu (Sword Technique)',
           'Kinjutsu (Forbidden Techniques)', 'Fuinjutsu (Sealing Techniques)'], 'id': 3},
    {'q': 'How many friends can you recruit to join your party for missions?', 'a': 1,
     'c': ['1', '2', '3', '4', 'I cannot recruit friends to do missions'], 'id': 4},
    {'q': 'Which item allows the character to recover HP?', 'a': 1,
     'c': ['Chakra Scroll', 'HP Healing Scroll', 'Smoke Bomb', 'Rations Pills', 'Magic Potion'], 'id': 5},
]

CHUNIN_STAGE3 = ['ene_65', 'ene_63', 'ene_64']
CHUNIN_STAGE4 = ['ene_68', 'ene_67', 'ene_66']
STAGE5_ENEMIES = ['ene_45', 'ene_59']


def stage_arguments(exam, stage):
    """Extra finishStage arguments after [session, char_id, stage_number]."""
    if exam == 'chunin':
        return {
            1: [True, CHUNIN_QUESTIONS, [row['a'] for row in CHUNIN_QUESTIONS]],
            2: [True, True, 2],
            3: [0, CHUNIN_STAGE3],
            4: [CHUNIN_STAGE4],
            5: [STAGE5_ENEMIES],
        }[stage]
    if exam == 'special':
        return []
    return {
        1: [True, 7],
        2: [True, True, True, True],
        3: [4],
        4: [STAGE5_ENEMIES],
        5: [STAGE5_ENEMIES],
    }[stage]


class ExamRunner:
    def __init__(self, client):
        if client.character is None:
            raise ValueError('Pilih karakter terlebih dahulu')
        self.client = client

    @property
    def identifier(self):
        return self.client.character['character_data']['character_id']

    def _service(self, method, arguments):
        result = call(method, arguments)
        if not isinstance(result, dict):
            raise ValueError('Respons exam tidak valid')
        return result

    def data(self, exam):
        config = EXAMS[exam]
        arguments = [self.identifier, self.client._session] if exam == 'tutor' else [self.client._session, self.identifier]
        result = self._service(config['get'], arguments)
        rows = result.get('data')
        if isinstance(rows, dict):
            try:
                rows = [rows[key] for key in sorted(rows, key=int)]
            except (TypeError, ValueError):
                rows = list(rows.values())
        expected = config.get('chapters', config['stages'])
        if result.get('status') != 1 or not isinstance(rows, list) or len(rows) != expected:
            detail = result.get('result') or result.get('error') or result.get('status')
            raise ValueError(f'Baca data exam ditolak server: {detail}')
        self._rows = rows
        return rows

    def _row_index(self, exam, stage):
        """Senior Ninja Tutor has 13 chapter rows; a stage ends on its second chapter."""
        return 2 * stage - 1 if exam == 'tutor' else stage - 1

    def start(self, exam, stage):
        config = EXAMS[exam]
        if exam == 'tutor':
            chapter = (getattr(self, '_rows', None) or [{}] * 13)[2 * (stage - 1)].get('id')
            if chapter is None:
                raise ValueError('Data chapter Senior Ninja Tutor tidak lengkap')
            result = self._service(config['start'], [self.identifier, self.client._session, chapter])
        else:
            result = self._service(config['start'], [self.client._session, self.identifier, stage + config['base']])
        if result.get('status') != 1:
            detail = result.get('result') or result.get('error') or result.get('status')
            raise ValueError(f'Stage {stage} tidak dapat dimulai: {detail}')
        if exam != 'tutor' and not str(result.get('result', '')).startswith('start_stage_'):
            detail = result.get('result') or result.get('error') or result.get('status')
            raise ValueError(f'Stage {stage} tidak dapat dimulai: {detail}')
        return result

    def finish(self, exam, stage):
        config = EXAMS[exam]
        if exam == 'tutor':
            # client: [char_id, session, chapterId, []]
            arguments = [self.identifier, self.client._session, 23 + 2 * stage, []]
        else:
            arguments = [self.client._session, self.identifier, stage + config['base']] + stage_arguments(exam, stage)
            if exam == 'special':
                arguments.append([])  # client sends an empty array as the payload
        result = self._service(config['finish'], arguments)
        if result.get('status', 0) <= 0:
            detail = result.get('result') or result.get('error') or result.get('status')
            raise ValueError(f'Hasil stage {stage} ditolak server: {detail}')
        return result

    def promote(self, exam, class_skill=None):
        config = EXAMS[exam]
        arguments = [self.client._session, self.identifier]
        if exam == 'tutor':
            arguments = [self.identifier, self.client._session]
        if exam == 'special':
            if class_skill not in SPECIAL_CLASSES.values():
                raise ValueError('Pilih class Special Jounin terlebih dahulu')
            arguments.append(class_skill)
        result = self._service(config['promote'], arguments)
        if result.get('status') != 1:
            raise ValueError(result.get('result') or 'Promosi ditolak server')
        return result

    def run(self, exam, upto, emit, class_skill=None):
        if exam not in EXAMS or not 1 <= int(upto) <= EXAMS[exam]['stages']:
            raise ValueError('Pilih exam dan stage yang valid')
        emit('status', f'Membaca status {exam.title()}...')
        rows = self.data(exam)
        emit('status', f'Status {exam.title()}: ' + ', '.join(f"S{i + 1}:{row.get('status')}" for i, row in enumerate(rows)))
        done = []
        for stage in range(1, int(upto) + 1):
            status = int(rows[self._row_index(exam, stage)].get('status', 0))
            emit('status', f'{exam.title()} stage {stage}: status server {status}.')
            if status == 2:
                emit('status', f'{exam.title()} stage {stage} sudah selesai.')
                continue
            if status != 1:
                raise ValueError(f'{exam.title()} stage {stage} masih terkunci di server')
            emit('status', f'Menjalankan {exam.title()} stage {stage}...')
            self.start(exam, stage)
            emit('status', f'{exam.title()} stage {stage}: stage dimulai, mengirim hasil...')
            finish_result = self.finish(exam, stage)
            emit('status', f"{exam.title()} stage {stage}: hasil dikirim (server status {finish_result.get('status')}, result {finish_result.get('result')!r}), membaca ulang status...")
            for attempt in range(3):
                rows = self.data(exam)
                if int(rows[self._row_index(exam, stage)].get('status', 0)) == 2:
                    break
                time.sleep(1)
            if int(rows[self._row_index(exam, stage)].get('status', 0)) != 2:
                statuses = ', '.join(str(row.get('status')) for row in rows)
                raise ValueError(f"{exam.title()} stage {stage} belum terkonfirmasi selesai (status server: {statuses}; jawaban finish: status {finish_result.get('status')}, result {finish_result.get('result')!r})")
            done.append(stage)
            emit('exam_stage', {'exam': exam, 'stage': stage})
            emit('status', f'{exam.title()} stage {stage} selesai.')
        promoted = False
        if exam == 'tutor':
            all_done = int(rows[11].get('status', 0)) == 2
            claimed = int(str(self.client.character['character_data'].get('character_rank') or 0)) >= 9
        else:
            all_done = all(int(row.get('status', 0)) == 2 for row in rows)
            if exam == 'special':
                claimed = bool(self.client.character['character_data'].get('character_class'))
            else:
                claimed = str(rows[0].get('claimed')) != '0'
        if int(upto) == EXAMS[exam]['stages'] and all_done and not claimed:
            emit('status', f'Mengambil gelar {exam.title()}...')
            self.promote(exam, class_skill)
            promoted = True
        statuses = ([2] * EXAMS[exam]['stages'] if promoted
                    else [int(rows[self._row_index(exam, stage)].get('status', 0))
                          for stage in range(1, EXAMS[exam]['stages'] + 1)])
        return {'exam': exam, 'stage': int(upto), 'completed': done, 'promoted': promoted, 'statuses': statuses}
