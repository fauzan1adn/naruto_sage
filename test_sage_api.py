import base64
import json
import unittest
import zlib
from unittest.mock import patch

from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad
import pyamf
from pyamf import remoting

import sage_api


class VersionCheckTest(unittest.TestCase):
    def test_invalid_response_is_not_printed_or_retried(self):
        class Response:
            content = b'invalid-sensitive-fixture'

            def raise_for_status(self):
                pass

        with patch('sage_api.requests.post', return_value=Response()) as post:
            with self.assertRaisesRegex(ValueError, '^Respons AMF tidak dapat diverifikasi; tidak dicoba ulang$'):
                sage_api.check_version()
        self.assertEqual(post.call_count, 1)

    def test_password_encryption(self):
        key = '0123456789abcdef'
        seed = '1234567890'
        encrypted = sage_api.encrypt_password('example', key, seed)
        iv = seed.encode() + bytes([6]) * 6
        decrypted = AES.new(key.encode(), AES.MODE_CBC, iv).decrypt(base64.b64decode(encrypted))
        self.assertEqual(unpad(decrypted, 16), b'example')
        with self.assertRaises(ValueError):
            sage_api.encrypt_password('example', 'short', seed)

    def test_mission_catalog_filters_hidden_entries(self):
        class Response:
            content = zlib.compress(json.dumps([
                {'id': 'msn_1', 'name': 'Ninja', 'visible': True},
                {'id': 'msn_2', 'name': 'Hidden', 'visible': False},
            ]).encode())

            def raise_for_status(self):
                pass

        with patch('sage_api.requests.get', return_value=Response()):
            self.assertEqual([m['id'] for m in sage_api.load_missions()], ['msn_1'])

    def test_version_request_and_response(self):
        envelope = remoting.Envelope(amfVersion=pyamf.AMF3)
        envelope['/1'] = remoting.Response({'status': 1})

        class Response:
            content = remoting.encode(envelope).getvalue()

            def raise_for_status(self):
                pass

        with patch('sage_api.requests.post', return_value=Response()) as post:
            self.assertEqual(sage_api.check_version(), 1)
        request = remoting.decode(post.call_args.kwargs['data'])['/1']
        self.assertEqual(request.target, sage_api.VERSION_METHOD)
        self.assertEqual(request.body, [[sage_api.CLIENT_VERSION]])


if __name__ == '__main__':
    unittest.main()
