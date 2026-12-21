import unittest

from app import app, safe_calculate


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


if __name__ == '__main__':
    unittest.main()
