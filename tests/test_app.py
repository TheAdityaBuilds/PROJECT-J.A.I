import unittest

from app import app


class TrustedLocalAccessTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_index_renders_controller_page(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'J.A.I. LOCAL SYSTEM CONTROLLER', response.data)

    def test_execute_allows_loopback_request(self):
        response = self.client.post(
            '/execute',
            json={'command': 'hi'},
            environ_base={'REMOTE_ADDR': '127.0.0.1'},
            headers={'Host': '127.0.0.1:5000'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn('Hello, Aditya', response.get_json()['output'])

    def test_execute_rejects_non_loopback_remote_addr(self):
        response = self.client.post(
            '/execute',
            json={'command': 'hi'},
            environ_base={'REMOTE_ADDR': '192.168.1.50'},
            headers={'Host': '127.0.0.1:5000'},
        )
        self.assertEqual(response.status_code, 403)
        self.assertIn('trusted local requests', response.get_json()['error'])

    def test_execute_rejects_untrusted_host_header(self):
        response = self.client.post(
            '/execute',
            json={'command': 'hi'},
            environ_base={'REMOTE_ADDR': '127.0.0.1'},
            headers={'Host': 'evil.example:5000'},
        )
        self.assertEqual(response.status_code, 403)

    def test_execute_rejects_untrusted_origin_header(self):
        response = self.client.post(
            '/execute',
            json={'command': 'hi'},
            environ_base={'REMOTE_ADDR': '127.0.0.1'},
            headers={'Host': '127.0.0.1:5000', 'Origin': 'https://evil.example'},
        )
        self.assertEqual(response.status_code, 403)

    def test_execute_rejects_forwarded_requests(self):
        response = self.client.post(
            '/execute',
            json={'command': 'hi'},
            environ_base={'REMOTE_ADDR': '127.0.0.1'},
            headers={'Host': '127.0.0.1:5000', 'X-Forwarded-For': '203.0.113.9'},
        )
        self.assertEqual(response.status_code, 403)


if __name__ == '__main__':
    unittest.main()
