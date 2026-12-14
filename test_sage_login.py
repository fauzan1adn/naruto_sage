import base64
import hashlib
import unittest
from unittest.mock import patch

from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad

from sage_login import SageClient, login_arguments


class LoginTest(unittest.TestCase):
    challenge = {'status': 1, '_': 1700000000123, '__': '0123456789abcdef'}

    def test_arguments_match_actionscript_number_and_utf16_rules(self):
        args = login_arguments('example', 'pass😀', self.challenge, 15431011, (0, 0, 40))
        seed = '1700000000123'
        self.assertEqual(args[6], seed + hashlib.sha256(b'1297').hexdigest() + seed * 4)
        self.assertEqual(args[7], '94378827893537160412102523881894264379')
        self.assertEqual(args[8], 6)
        iv = seed.encode() + b'\x03' * 3
        raw = AES.new(b'0123456789abcdef', AES.MODE_CBC, iv).decrypt(base64.b64decode(args[1]))
        self.assertEqual(unpad(raw, 16).decode(), 'pass😀')

    @patch('sage_login.client_size', return_value=15431011)
    @patch('sage_login.load_library', return_value=[])
    @patch('sage_login.call')
    def test_login_then_read_characters(self, call, library, size):
        call.side_effect = [self.challenge, {'status': 1, '__': self.challenge['__'], 'uid': 1, 'sessionkey': 'fixture-session'},
                            {'status': 1, 'account_data': [{'char_id': 2, 'character_name': 'Example', 'character_level': 1}]}]
        client = SageClient()
        client.login('example', 'fixture-password')
        self.assertEqual(client.characters(), [{'id': 2, 'name': 'Example', 'level': 1}])
        self.assertEqual(call.call_count, 3)

    @patch('sage_login.client_size', return_value=15431011)
    @patch('sage_login.load_library', return_value=[])
    @patch('sage_login.call')
    def test_rejection_does_not_retry(self, call, library, size):
        call.side_effect = [self.challenge, {'status': -1}]
        client = SageClient()
        with self.assertRaisesRegex(ValueError, 'Integritas'):
            client.login('example', 'fixture-password')
        self.assertEqual(call.call_count, 2)
        with self.assertRaisesRegex(ValueError, 'Belum login'):
            client.characters()

    def test_bad_challenge_is_rejected(self):
        with self.assertRaises(ValueError):
            login_arguments('example', 'fixture', {'_': float('nan'), '__': 'x'}, 15431011, (0, 0, 40))


if __name__ == '__main__':
    unittest.main()
