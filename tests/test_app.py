import io
import json
import os
import subprocess
import unittest
import urllib.error
from unittest.mock import MagicMock, patch

from app import app, get_server_config, is_valid_http_url, launch_windows_app, open_browser_url, safe_calculate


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
        for header in ('X-Forwarded-For', 'X-Forwarded-Host', 'X-Real-IP', 'Forwarded'):
            response = self.client.post(
                '/execute',
                json={'command': 'hi'},
                environ_base={'REMOTE_ADDR': '127.0.0.1'},
                headers={'Host': '127.0.0.1:5000', header: '203.0.113.9'},
            )
            self.assertEqual(response.status_code, 403)

    def test_execute_rejects_non_object_json_payloads(self):
        for payload in (['hi'], 'hi', 42):
            response = self.client.post(
                '/execute',
                json=payload,
                environ_base={'REMOTE_ADDR': '127.0.0.1'},
                headers={'Host': '127.0.0.1:5000'},
            )
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.get_json()['error'], 'Request body must be a JSON object.')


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

    def test_large_int_and_deep_nesting_raise_value_error(self):
        with self.assertRaisesRegex(ValueError, 'The result is too large'):
            safe_calculate('10 ^ 400')
        with self.assertRaisesRegex(ValueError, 'The result is too large'):
            safe_calculate('(10 ^ 400) / 10')
        with self.assertRaisesRegex(ValueError, 'too long|too complex'):
            safe_calculate('(' * 200 + '1' + ')' * 200)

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

    @patch('urllib.request.urlopen')
    def test_ollama_timeout_returns_504(self, mock_urlopen):
        mock_urlopen.side_effect = TimeoutError('timed out')
        response = self.client.post(
            '/execute',
            json={'command': 'ask slow prompt'},
            environ_base={'REMOTE_ADDR': '127.0.0.1'},
        )
        self.assertEqual(response.status_code, 504)
        self.assertIn('timed out', response.get_json()['output'])

    @patch('urllib.request.urlopen')
    def test_ollama_json_error_field_is_surfaced(self, mock_urlopen):
        mock_urlopen.return_value = _FakeHttpResponse(json.dumps({'error': 'context length exceeded'}).encode('utf-8'))
        response = self.client.post(
            '/execute',
            json={'command': 'ask very long prompt'},
            environ_base={'REMOTE_ADDR': '127.0.0.1'},
        )
        self.assertEqual(response.status_code, 500)
        self.assertIn('context length exceeded', response.get_json()['output'])


class WebsiteAndBrowserTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_valid_http_url_rejects_unsafe_schemes(self):
        self.assertTrue(is_valid_http_url('https://music.apple.com'))
        self.assertTrue(is_valid_http_url('http://127.0.0.1:5000'))
        self.assertFalse(is_valid_http_url('javascript:alert(1)'))
        self.assertFalse(is_valid_http_url('file:///C:/Windows/System32/calc.exe'))
        self.assertFalse(is_valid_http_url('http://:80'))
        self.assertFalse(is_valid_http_url('https://user:@'))
        self.assertFalse(is_valid_http_url('https://example.com:99999'))
        self.assertFalse(is_valid_http_url('https://example.com\nfoo'))
        self.assertFalse(is_valid_http_url('not-a-url'))
        self.assertFalse(open_browser_url('javascript:alert(1)'))

    @patch('app.subprocess.Popen', side_effect=OSError('spawn failed'))
    @patch('app.shutil.which', return_value=r'C:\Fake\chrome.exe')
    @patch('app.Path.is_file', return_value=False)
    def test_open_browser_url_falls_back_cleanly_on_popen_oserror(self, _mock_is_file, _mock_which, _mock_popen):
        if hasattr(os, 'startfile'):
            with patch('app.os.startfile', side_effect=OSError('shell failed')):
                self.assertFalse(open_browser_url('https://example.com'))
        else:
            with patch('app.webbrowser.open', return_value=False):
                self.assertFalse(open_browser_url('https://example.com'))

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

    @patch('app.launch_windows_app')
    @patch('app.open_browser_url', return_value=True)
    def test_open_explicit_http_url_opens_directly_without_app_scan_or_search(self, mock_open_browser, mock_launch):
        response = self.client.post(
            '/execute',
            json={'command': 'visit https://docs.python.org/3/'},
            environ_base={'REMOTE_ADDR': '127.0.0.1'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['url'], 'https://docs.python.org/3/')
        mock_open_browser.assert_called_once_with('https://docs.python.org/3/')
        mock_launch.assert_not_called()

    @patch('app.open_browser_url', return_value=True)
    def test_polite_search_for_routes_to_google_search(self, mock_open_browser):
        response = self.client.post(
            '/execute',
            json={'command': 'can you search for Flask testing'},
            environ_base={'REMOTE_ADDR': '127.0.0.1'},
        )
        self.assertEqual(response.status_code, 200)
        expected = 'https://www.google.com/search?q=Flask+testing'
        self.assertEqual(response.get_json()['url'], expected)
        mock_open_browser.assert_called_once_with(expected)


class RoutingAndLauncherTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    @patch('app.subprocess.run')
    @patch('app.launch_windows_app')
    def test_shell_command_bypasses_fuzzy_app_launcher(self, mock_launch, mock_run):
        mock_run.return_value = MagicMock(stdout='Pinging host\n', stderr='', returncode=0)
        response = self.client.post(
            '/execute',
            json={'command': 'ping 127.0.0.1'},
            environ_base={'REMOTE_ADDR': '127.0.0.1'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['output'], 'Pinging host\n')
        mock_launch.assert_not_called()

    @patch('app.open_notepad_editor')
    @patch('app.launch_windows_app')
    def test_open_notepad_routes_to_editor_helper(self, mock_launch, mock_notepad):
        mock_notepad.return_value = ({'output': 'Opened Notepad\n'}, 200)
        response = self.client.post(
            '/execute',
            json={'command': 'open notepad'},
            environ_base={'REMOTE_ADDR': '127.0.0.1'},
        )
        self.assertEqual(response.status_code, 200)
        mock_notepad.assert_called_once()
        mock_launch.assert_not_called()

    @patch('app.ask_ollama', return_value='Use pip inside a venv.')
    def test_ai_question_about_install_is_not_blocked_by_shell_policy(self, mock_ollama):
        response = self.client.post(
            '/execute',
            json={'command': 'ask how do I install flask'},
            environ_base={'REMOTE_ADDR': '127.0.0.1'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn('venv', response.get_json()['output'])
        mock_ollama.assert_called_once_with('how do I install flask')

    def test_shell_install_command_remains_blocked(self):
        for cmd in ('pip install requests', 'ping 127.0.0.1;rm -rf /', 'echo ok&&del secret.txt', 'del/f secret.txt'):
            response = self.client.post(
                '/execute',
                json={'command': cmd},
                environ_base={'REMOTE_ADDR': '127.0.0.1'},
            )
            self.assertEqual(response.status_code, 403)
            self.assertIn('Permission denied', response.get_json()['output'])

    @patch('app.subprocess.run')
    @patch('app.ask_ollama', return_value='Yes, 5 is greater than 3.')
    def test_conversational_comparison_with_gt_or_amp_routes_to_ollama_not_shell(self, mock_ollama, mock_run):
        response = self.client.post(
            '/execute',
            json={'command': 'what is 5 > 3'},
            environ_base={'REMOTE_ADDR': '127.0.0.1'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn('5 is greater than 3', response.get_json()['output'])
        mock_ollama.assert_called_once_with('what is 5 > 3')
        mock_run.assert_not_called()

    @patch('app.subprocess.run')
    def test_timeout_expired_decodes_bytes_streams_safely(self, mock_run):
        mock_run.side_effect = subprocess.TimeoutExpired(
            cmd='ping 127.0.0.1',
            timeout=60,
            output=b'partial stdout\n',
            stderr=b'partial stderr\n',
        )
        response = self.client.post(
            '/execute',
            json={'command': 'ping 127.0.0.1'},
            environ_base={'REMOTE_ADDR': '127.0.0.1'},
        )
        self.assertEqual(response.status_code, 408)
        output = response.get_json()['output']
        self.assertIn('partial stdout', output)
        self.assertIn('partial stderr', output)
        self.assertIn('timed out', output)

    @patch('app.sys.platform', 'win32')
    @patch('app.subprocess.Popen')
    @patch('app.subprocess.run')
    @patch('app.shutil.which')
    def test_launch_windows_app_finds_path_executable_even_when_aliases_exist(self, mock_which, mock_run, mock_popen):
        def fake_which(name):
            if name == 'calc.exe':
                return r'C:\Windows\System32\calc.exe'
            if name in ('customtool', 'customtool.exe'):
                return r'C:\Tools\customtool.exe'
            return None

        mock_which.side_effect = fake_which
        mock_run.return_value = MagicMock(returncode=1, stdout='')
        launched = launch_windows_app('customtool')
        self.assertEqual(launched, r'C:\Tools\customtool.exe')
        mock_popen.assert_called_once_with([r'C:\Tools\customtool.exe'], close_fds=True)

    @patch('app.sys.platform', 'win32')
    @patch('app.subprocess.Popen')
    @patch('app.subprocess.run')
    @patch('app.shutil.which', return_value=None)
    def test_launch_windows_app_ignores_empty_normalized_labels_and_unset_env(self, _mock_which, mock_run, mock_popen):
        mock_run.return_value = MagicMock(
            returncode=0,
            stdout=json.dumps([{'Name': '---', 'AppID': 'Broken.App'}]),
        )
        with patch.dict(os.environ, {'APPDATA': '', 'PROGRAMDATA': ''}):
            with patch('app.Path.is_dir', return_value=False):
                self.assertIsNone(launch_windows_app('spotify'))
        mock_popen.assert_not_called()


class UiHealthAndConfigTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_health_endpoint_returns_json_status(self):
        response = self.client.get('/health')
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload['status'], 'ok')
        self.assertIn('model', payload)
        self.assertIn('platform', payload)

    def test_json_error_handlers_for_404_and_405(self):
        missing = self.client.get('/does-not-exist')
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.get_json()['error'], 'Resource not found.')

        wrong_method = self.client.get('/execute')
        self.assertEqual(wrong_method.status_code, 405)
        self.assertEqual(wrong_method.get_json()['error'], 'Method not allowed.')

    def test_ui_does_not_hijack_controller_tab_on_url_response(self):
        html = self.client.get('/').data.decode('utf-8')
        self.assertNotIn('window.location.href', html)
        self.assertIn('noConfirm', html)

    def test_get_server_config_defaults_and_port_validation(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('JAI_HOST', None)
            os.environ.pop('JAI_PORT', None)
            self.assertEqual(get_server_config(), ('127.0.0.1', 5000))

        with patch.dict(os.environ, {'JAI_HOST': 'localhost', 'JAI_PORT': '8080'}):
            self.assertEqual(get_server_config(), ('localhost', 8080))

        with patch.dict(os.environ, {'JAI_PORT': '99999'}):
            with self.assertRaises(ValueError):
                get_server_config()


if __name__ == '__main__':
    unittest.main()
