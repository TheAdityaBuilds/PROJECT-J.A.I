import io
import json
import unittest
import urllib.error
from unittest.mock import patch

from app import app, is_valid_http_url, open_browser_url, safe_calculate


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


class SafeCalculateTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_addition_and_multiplication_with_zero_rhs(self):
        # Regression: eager dict evaluation previously triggered ZeroDivisionError for rhs == 0
        self.assertEqual(safe_calculate('5 + 0'), 5)
        self.assertEqual(safe_calculate('7 * 0'), 0)

    def test_exponent_bounds_prevent_dos(self):
        self.assertEqual(safe_calculate('2 ^ 10'), 1024)
        with self.assertRaisesRegex(ValueError, 'Exponent is out of supported range'):
            safe_calculate('9 ^ 9999999')

    def test_rejects_complex_boolean_syntax_and_zero_division(self):
        with self.assertRaisesRegex(ValueError, 'finite real'):
            safe_calculate('(-1) ^ 0.5')
        with self.assertRaisesRegex(ValueError, 'Only numeric arithmetic'):
            safe_calculate('True + 1')
        with self.assertRaisesRegex(ValueError, 'Invalid arithmetic expression'):
            safe_calculate('2 + * 3')
        with self.assertRaisesRegex(ValueError, 'Division by zero'):
            safe_calculate('10 / 0')

    def test_execute_calculation_endpoint_returns_clean_error(self):
        response = self.client.post(
            '/execute',
            json={'command': 'calculate 5 + 0'},
            environ_base={'REMOTE_ADDR': '127.0.0.1'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['output'], 'Result: 5\n')

        bad = self.client.post(
            '/execute',
            json={'command': 'calculate 10 / 0'},
            environ_base={'REMOTE_ADDR': '127.0.0.1'},
        )
        self.assertEqual(bad.status_code, 400)
        self.assertIn('Division by zero', bad.get_json()['output'])


class _FakeHttpResponse:
    def __init__(self, payload_bytes):
        self._payload = payload_bytes

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class OllamaHandlingTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    @patch('urllib.request.urlopen')
    def test_ask_ollama_success_and_url_normalization(self, mock_urlopen):
        mock_urlopen.return_value = _FakeHttpResponse(json.dumps({'response': 'Ready to help.'}).encode('utf-8'))
        with patch('app.OLLAMA_URL', 'http://127.0.0.1:11434/'):
            response = self.client.post(
                '/execute',
                json={'command': 'ask status check'},
                environ_base={'REMOTE_ADDR': '127.0.0.1'},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['output'], 'Ready to help.\n')
        called_req = mock_urlopen.call_args[0][0]
        self.assertEqual(called_req.full_url, 'http://127.0.0.1:11434/api/generate')

    @patch('urllib.request.urlopen')
    def test_ollama_http_error_not_misreported_as_offline(self, mock_urlopen):
        err_body = io.BytesIO(json.dumps({'error': "model 'tinyllama:latest' not found"}).encode('utf-8'))
        mock_urlopen.side_effect = urllib.error.HTTPError(
            url='http://127.0.0.1:11434/api/generate',
            code=404,
            msg='Not Found',
            hdrs=None,
            fp=err_body,
        )
        response = self.client.post(
            '/execute',
            json={'command': 'ask hello'},
            environ_base={'REMOTE_ADDR': '127.0.0.1'},
        )
        self.assertEqual(response.status_code, 404)
        output = response.get_json()['output']
        self.assertIn('Ollama HTTP 404', output)
        self.assertIn("model 'tinyllama:latest' not found", output)
        self.assertNotIn('not running', output)

    @patch('urllib.request.urlopen')
    def test_ollama_url_error_reports_offline(self, mock_urlopen):
        mock_urlopen.side_effect = urllib.error.URLError('Connection refused')
        response = self.client.post(
            '/execute',
            json={'command': 'ai ping check'},
            environ_base={'REMOTE_ADDR': '127.0.0.1'},
        )
        self.assertEqual(response.status_code, 503)
        self.assertIn('Ollama is not running', response.get_json()['output'])

    @patch('urllib.request.urlopen')
    def test_ollama_invalid_payload_returns_500(self, mock_urlopen):
        mock_urlopen.return_value = _FakeHttpResponse(b'{not-json')
        response = self.client.post(
            '/execute',
            json={'command': 'ollama summarize'},
            environ_base={'REMOTE_ADDR': '127.0.0.1'},
        )
        self.assertEqual(response.status_code, 500)
        self.assertIn('Ollama error:', response.get_json()['output'])


class WebsiteAndBrowserTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_valid_http_url_rejects_unsafe_schemes(self):
        self.assertTrue(is_valid_http_url('https://music.apple.com'))
        self.assertTrue(is_valid_http_url('http://127.0.0.1:5000'))
        self.assertFalse(is_valid_http_url('javascript:alert(1)'))
        self.assertFalse(is_valid_http_url('file:///C:/Windows/System32/calc.exe'))
        self.assertFalse(is_valid_http_url('not-a-url'))
        self.assertFalse(open_browser_url('javascript:alert(1)'))

    @patch('app.open_browser_url', return_value=True)
    def test_open_apple_music_uses_known_website_directly(self, mock_open_browser):
        response = self.client.post(
            '/execute',
            json={'command': 'open apple music'},
            environ_base={'REMOTE_ADDR': '127.0.0.1'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['url'], 'https://music.apple.com')
        mock_open_browser.assert_called_once_with('https://music.apple.com')

    @patch('app.open_browser_url', return_value=False)
    def test_open_known_website_failure_reports_requested_site(self, mock_open_browser):
        response = self.client.post(
            '/execute',
            json={'command': 'open github'},
            environ_base={'REMOTE_ADDR': '127.0.0.1'},
        )
        self.assertEqual(response.status_code, 500)
        output = response.get_json()['output']
        self.assertIn('github', output)
        self.assertNotIn('YouTube', output)


if __name__ == '__main__':
    unittest.main()
