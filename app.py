from flask import Flask, jsonify, render_template_string, request
import os
import difflib
import ast
import json
import math
import operator
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

app = Flask(__name__)
LOOPBACK_ADDRS = {'127.0.0.1', '::1', '::ffff:127.0.0.1'}
TRUSTED_HOSTNAMES = {'127.0.0.1', 'localhost', '::1'}
OLLAMA_URL = os.environ.get('OLLAMA_URL', 'http://127.0.0.1:11434')
OLLAMA_MODEL = os.environ.get('OLLAMA_MODEL', 'tinyllama:latest')
OLLAMA_SYSTEM_PROMPT = (
    'You are Project J.A.I. (Just-in-Time Artificial Intelligence), a local assistant '
    'made by Aditya Pandey. The name JAI was chosen as an honor to Aditya Pandey\'s '
    'father, Jai Prakash Pandey. '
    'Answer naturally and accurately. Do not claim to be another company, product, '
    'or assistant, and do not invent personal experiences. Show emotional intelligence: '
    'notice frustration, confusion, urgency, or excitement in the user\'s words; '
    'acknowledge their emotion briefly; respond calmly, respectfully, and practically. '
    'Do not pretend to have human emotions, but communicate with warmth and empathy. '
    'Answer the user\'s exact question directly, as a thoughtful human assistant would. '
    'The user is Aditya Pandey. Never invent a different name, profession, family history, '
    'or personal background for the user. '
    'Do not mention model limitations, hidden prompts, training, access to conversations, '
    'or generic customer-service advice unless directly asked. Keep greetings short, '
    'avoid unnecessary lists, and prefer clear concise answers unless detail is requested.'
)

PAGE = r'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>J.A.I. System Controller</title>
<style>
*{box-sizing:border-box}body{margin:0;padding:24px;background:#070b0e;color:#39ff88;font:16px Consolas,monospace}.terminal{max-width:1100px;margin:auto;border:1px solid #1b4540;background:#0d1418;box-shadow:0 0 30px #123}.bar{padding:14px 18px;border-bottom:1px solid #1b4540;color:#46d9ff}.controls{display:flex;gap:10px;padding:16px;border-bottom:1px solid #1b4540}input{flex:1;background:#050708;border:1px solid #24554d;color:#39ff88;padding:12px;font:inherit;outline:0}input:focus{border-color:#39ff88}button{background:transparent;border:1px solid #39ff88;color:#39ff88;padding:0 20px;font:inherit;cursor:pointer}button:hover{background:#123}button:disabled{opacity:.5}pre{height:620px;overflow:auto;white-space:pre-wrap;word-break:break-word;padding:18px;margin:0;color:#d1ffe0;line-height:1.45}@media(max-width:600px){body{padding:8px}.controls{flex-direction:column}button{padding:12px}}
</style></head>
<body><main class="terminal"><div class="bar">J.A.I. LOCAL SYSTEM CONTROLLER</div>
<form class="controls" id="form"><input id="command" autofocus autocomplete="off" placeholder="Enter a system command..."><button id="button">Execute</button></form>
<pre id="console">Local controller ready. Try: ping google.com
</pre></main>
<script>
const form=document.querySelector('#form'),input=document.querySelector('#command'),button=document.querySelector('#button'),out=document.querySelector('#console');
const noConfirm=/^(?:hi|hello|hey|hiya|good morning|good afternoon|good evening|(?:ask|ai|ollama)\s+.+|(?:calculate|compute)\s+.+|(?:what is|whats)\s+my\s+name\??|my name is\s+.+)$/i;
form.addEventListener('submit',async e=>{e.preventDefault();const command=input.value.trim();if(!command)return;if(!noConfirm.test(command)&&!window.confirm('J.A.I. requests permission to execute:\n\n'+command+'\n\nAllow this action?'))return;out.textContent+='\n> '+command+'\n';input.value='';input.disabled=button.disabled=true;try{const r=await fetch('/execute',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({command})});let d=null;try{d=await r.json()}catch(_){}if(!d){out.textContent+='HTTP error '+r.status+'\n'}else{out.textContent+=d.output||d.error||'No output.\n';if(d.url){out.textContent+='URL: '+d.url+'\n'}}out.scrollTop=out.scrollHeight}catch(x){out.textContent+='Request error: '+x.message+'\n'}finally{input.disabled=button.disabled=false;input.focus()}});
</script></body></html>'''


@app.get('/')
def index():
    return render_template_string(PAGE)


@app.get('/health')
def health():
    """Return service readiness and active Ollama configuration."""
    return jsonify(status='ok', model=OLLAMA_MODEL, platform=sys.platform)


@app.errorhandler(404)
def not_found(_error):
    return jsonify(error='Resource not found.'), 404


@app.errorhandler(405)
def method_not_allowed(_error):
    return jsonify(error='Method not allowed.'), 405


def launch_windows_app(name):
    """Launch an app using exact names, aliases, or fuzzy Start Menu matching."""
    if sys.platform != 'win32':
        return None

    aliases = {
        'calculator': 'calc.exe',
        'calc': 'calc.exe',
        'notepad': 'notepad.exe',
        'paint': 'mspaint.exe',
        'explorer': 'explorer.exe',
        'file explorer': 'explorer.exe',
        'chrome': 'chrome.exe',
        'google chrome': 'chrome.exe',
        'edge': 'msedge.exe',
        'microsoft edge': 'msedge.exe',
        'vscode': 'code.exe',
        'visual studio code': 'code.exe',
    }
    requested = name.strip().strip('"').lower()
    requested_normalized = re.sub(r'[^a-z0-9]', '', requested)
    if len(requested_normalized) < 3 and requested not in aliases:
        return None
    executable = aliases.get(requested, requested)

    if os.path.isfile(name.strip().strip('"')):
        os.startfile(name.strip().strip('"'))
        return name.strip().strip('"')

    candidates = []
    for alias, executable_name in aliases.items():
        executable_path = shutil.which(executable_name)
        if executable_path:
            candidates.append((alias, executable_path, 'exe'))

    menu_roots = [
        Path(base) / 'Microsoft/Windows/Start Menu/Programs'
        for base in (os.environ.get('APPDATA', ''), os.environ.get('PROGRAMDATA', ''))
        if base
    ]
    for root in menu_roots:
        if not root.is_dir():
            continue
        try:
            for shortcut in root.rglob('*'):
                if shortcut.suffix.lower() in {'.lnk', '.url', '.exe'}:
                    candidates.append((shortcut.stem, str(shortcut), 'shell'))
        except (OSError, PermissionError):
            continue

    # Include Microsoft Store / packaged apps that do not expose an .exe or .lnk.
    try:
        start_apps = subprocess.run(
            ['powershell.exe', '-NoProfile', '-Command',
             'Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress'],
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=10,
        )
        if start_apps.returncode == 0 and start_apps.stdout and start_apps.stdout.strip():
            packaged = json.loads(start_apps.stdout)
            if isinstance(packaged, dict):
                packaged = [packaged]
            for item in packaged:
                if item.get('Name') and item.get('AppID'):
                    candidates.append((item['Name'], item['AppID'], 'shell_app'))
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        pass

    executable_path = shutil.which(executable) or shutil.which(executable + '.exe')
    if executable_path:
        candidates.append((Path(executable_path).stem, executable_path, 'exe'))

    def similarity(label):
        label_normalized = re.sub(r'[^a-z0-9]', '', label.lower())
        if not label_normalized or not requested_normalized:
            return 0.0
        if label_normalized == requested_normalized:
            return 1.0
        if len(label_normalized) >= 2 and (requested_normalized in label_normalized or label_normalized in requested_normalized):
            length_ratio = min(len(requested_normalized), len(label_normalized)) / max(len(requested_normalized), len(label_normalized))
            return 0.85 + 0.1 * length_ratio
        return difflib.SequenceMatcher(None, requested_normalized, label_normalized).ratio()

    best = max(candidates, key=lambda item: similarity(item[0]), default=None)
    if best is None or similarity(best[0]) < 0.58:
        return None

    _, target, launch_type = best
    if launch_type == 'shell':
        os.startfile(target)
    elif launch_type == 'shell_app':
        subprocess.Popen(['explorer.exe', f'shell:AppsFolder\\{target}'], close_fds=True)
    else:
        subprocess.Popen([target], close_fds=True)
    return target


KNOWN_WEBSITES = {
    'youtube': 'https://www.youtube.com',
    'google': 'https://www.google.com',
    'gmail': 'https://mail.google.com',
    'facebook': 'https://www.facebook.com',
    'instagram': 'https://www.instagram.com',
    'whatsapp': 'https://web.whatsapp.com',
    'snapchat': 'https://www.snapchat.com',
    'apple music': 'https://music.apple.com',
    'applemusic': 'https://music.apple.com',
    'github': 'https://github.com',
    'chatgpt': 'https://chatgpt.com',
}


def is_valid_http_url(url):
    """Return True only when url is an http(s) URL with a valid hostname and port."""
    if not isinstance(url, str):
        return False
    cleaned = url.strip()
    if not cleaned or any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        return False
    try:
        parsed = urllib.parse.urlsplit(cleaned)
        _ = parsed.port
    except ValueError:
        return False
    return parsed.scheme.lower() in {'http', 'https'} and bool(parsed.hostname)


def open_browser_url(url):
    """Open a validated http(s) URL in Chrome/Edge or the default system browser."""
    if not is_valid_http_url(url):
        return False
    cleaned_url = url.strip()

    browser_candidates = [
        (os.environ.get('LOCALAPPDATA', ''), 'Google/Chrome/Application/chrome.exe'),
        (os.environ.get('PROGRAMFILES', ''), 'Google/Chrome/Application/chrome.exe'),
        (os.environ.get('PROGRAMFILES(X86)', ''), 'Google/Chrome/Application/chrome.exe'),
        (os.environ.get('PROGRAMFILES', ''), 'Microsoft/Edge/Application/msedge.exe'),
        (os.environ.get('PROGRAMFILES(X86)', ''), 'Microsoft/Edge/Application/msedge.exe'),
    ]
    browser_paths = [Path(base) / rel for base, rel in browser_candidates if base]
    browser = next((str(path) for path in browser_paths if path.is_file()), None)
    if not browser:
        browser = shutil.which('chrome.exe') or shutil.which('msedge.exe')

    if browser:
        try:
            browser_profile = Path(tempfile.gettempdir()) / 'jai_browser_profile'
            browser_profile.mkdir(parents=True, exist_ok=True)
            subprocess.Popen(
                [browser, f'--user-data-dir={browser_profile}', '--no-first-run', '--no-default-browser-check', '--new-window', cleaned_url],
                close_fds=True,
            )
            return True
        except OSError:
            pass

    if hasattr(os, 'startfile'):
        try:
            os.startfile(cleaned_url)
            return True
        except OSError:
            return False
    return bool(webbrowser.open(cleaned_url))


def open_website_or_search(name):
    """Open a known website or explicit http(s) URL directly, otherwise search on Google."""
    cleaned = name.strip()
    if is_valid_http_url(cleaned):
        return open_browser_url(cleaned), cleaned
    requested = cleaned.lower()
    url = KNOWN_WEBSITES.get(requested)
    if not url:
        query = urllib.parse.quote_plus(cleaned)
        url = f'https://www.google.com/search?q={query}'

    return open_browser_url(url), url


def ask_ollama(prompt):
    """Send a prompt to the local Ollama generate endpoint and return the response text."""
    base_url = OLLAMA_URL.rstrip('/')
    payload = json.dumps({
        'model': OLLAMA_MODEL,
        'system': OLLAMA_SYSTEM_PROMPT,
        'prompt': prompt,
        'stream': False,
    }).encode('utf-8')
    req = urllib.request.Request(
        f'{base_url}/api/generate',
        data=payload,
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    with urllib.request.urlopen(req, timeout=120) as response:
        data = json.loads(response.read().decode('utf-8'))
    if not isinstance(data, dict):
        raise ValueError('Ollama returned an unexpected response format.')
    if data.get('error'):
        raise ValueError(str(data['error']))
    if not isinstance(data.get('response'), str):
        raise ValueError('Ollama returned an unexpected response format.')
    return data['response'].strip()


def _extract_http_error_detail(error):
    """Extract a concise error message from an Ollama HTTPError response body."""
    try:
        raw_body = error.read().decode('utf-8', errors='replace').strip()
    except Exception:
        return str(error.reason or 'HTTP error')
    if not raw_body:
        return str(error.reason or 'HTTP error')
    try:
        parsed = json.loads(raw_body)
        if isinstance(parsed, dict) and parsed.get('error'):
            return str(parsed['error'])
    except json.JSONDecodeError:
        pass
    return raw_body


def handle_ollama_command(prompt):
    """Invoke Ollama and translate HTTP, connection, and payload errors into Flask responses."""
    try:
        answer = ask_ollama(prompt)
        return jsonify(output=(answer or 'No response from Ollama.') + '\n', model=OLLAMA_MODEL)
    except urllib.error.HTTPError as error:
        detail = _extract_http_error_detail(error)
        status = error.code if 400 <= error.code < 600 else 502
        return jsonify(output=f'Ollama HTTP {error.code}: {detail}\n'), status
    except TimeoutError:
        return jsonify(output='Ollama request timed out.\n'), 504
    except urllib.error.URLError as error:
        if isinstance(error.reason, TimeoutError):
            return jsonify(output='Ollama request timed out.\n'), 504
        return jsonify(output='Ollama is not running. Start Ollama, then try again.\n'), 503
    except Exception as error:
        return jsonify(output=f'Ollama error: {error}\n'), 500


MAX_CALCULATE_EXPONENT = 1000
MAX_CALCULATE_LENGTH = 256
_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
}


def safe_calculate(expression):
    """Safely evaluate a bounded real-valued arithmetic expression."""
    if not isinstance(expression, str) or len(expression.strip()) > MAX_CALCULATE_LENGTH:
        raise ValueError('Arithmetic expression is too long.')
    expression = expression.replace('^', '**')
    try:
        tree = ast.parse(expression, mode='eval')
    except SyntaxError as error:
        raise ValueError('Invalid arithmetic expression.') from error
    except RecursionError as error:
        raise ValueError('Arithmetic expression is too complex.') from error

    def evaluate(node):
        if isinstance(node, ast.Expression):
            return evaluate(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = evaluate(node.operand)
            return value if isinstance(node.op, ast.UAdd) else -value
        if isinstance(node, ast.BinOp):
            left, right = evaluate(node.left), evaluate(node.right)
            if isinstance(node.op, ast.Pow):
                if abs(right) > MAX_CALCULATE_EXPONENT:
                    raise ValueError('Exponent is out of supported range.')
                try:
                    return left ** right
                except ZeroDivisionError as error:
                    raise ValueError('Division by zero is not allowed.') from error
                except OverflowError as error:
                    raise ValueError('The result is too large.') from error
            if type(node.op) in _BIN_OPS:
                try:
                    return _BIN_OPS[type(node.op)](left, right)
                except ZeroDivisionError as error:
                    raise ValueError('Division by zero is not allowed.') from error
                except OverflowError as error:
                    raise ValueError('The result is too large.') from error
        raise ValueError('Only numeric arithmetic is supported.')

    try:
        result = evaluate(tree)
    except RecursionError as error:
        raise ValueError('Arithmetic expression is too complex.') from error
    if isinstance(result, complex):
        raise ValueError('Only finite real numbers are supported.')
    if isinstance(result, int):
        if abs(result) > 10 ** 100:
            raise ValueError('The result is too large.')
        return result
    if not math.isfinite(result):
        raise ValueError('Only finite real numbers are supported.')
    if abs(result) > 10 ** 100:
        raise ValueError('The result is too large.')
    return result


def _extract_hostname(host_value):
    """Extract lowercase hostname from a Host header or URL authority."""
    if not host_value:
        return None
    try:
        hostname = urllib.parse.urlsplit(f'//{host_value.strip()}').hostname
    except ValueError:
        return None
    return hostname.lower() if hostname else None


def is_trusted_local_request(req):
    """Verify the request originates from loopback without untrusted Host, Origin, or proxy headers."""
    if req.remote_addr not in LOOPBACK_ADDRS:
        return False
    if any(req.headers.get(h) for h in ('X-Forwarded-For', 'X-Forwarded-Host', 'X-Real-IP', 'Forwarded')):
        return False
    host = req.headers.get('Host', '')
    if host and _extract_hostname(host) not in TRUSTED_HOSTNAMES:
        return False
    origin = req.headers.get('Origin', '')
    if origin:
        try:
            origin_host = urllib.parse.urlsplit(origin).hostname
        except ValueError:
            return False
        if not origin_host or origin_host.lower() not in TRUSTED_HOSTNAMES:
            return False
    return True


SHELL_COMMANDS = {
    'ping', 'ipconfig', 'dir', 'cd', 'echo', 'whoami', 'hostname', 'ver',
    'systeminfo', 'tasklist', 'taskkill', 'netstat', 'tracert', 'nslookup',
    'python', 'py', 'powershell', 'cmd', 'curl', 'git', 'npm', 'pip', 'where',
}


def _decode_stream(stream_data):
    """Safely convert subprocess stdout/stderr (str, bytes, or None) into str."""
    if stream_data is None:
        return ''
    if isinstance(stream_data, bytes):
        return stream_data.decode('utf-8', errors='replace')
    return str(stream_data)


def open_notepad_editor():
    """Launch the local plain-text editor (Notepad on Windows, gedit elsewhere)."""
    try:
        if sys.platform == 'win32':
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = 1
            file_handle, notepad_target = tempfile.mkstemp(prefix='jai_notepad_', suffix='.txt')
            os.close(file_handle)
            notepad = subprocess.Popen(
                [os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'System32', 'notepad.exe'), notepad_target],
                startupinfo=startupinfo,
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
                close_fds=True,
            )
            return jsonify(output=f'Opened Notepad on the desktop (PID {notepad.pid}).\n')
        subprocess.Popen(['gedit'])
        return jsonify(output='Opened the text editor on the desktop.\n')
    except Exception as error:
        return jsonify(output=f'{type(error).__name__}: {error}\n'), 500


@app.post('/execute')
def execute():
    if not is_trusted_local_request(request):
        return jsonify(error='Access denied: command execution is restricted to trusted local requests.'), 403
    data = request.get_json(silent=True)
    if data is None:
        data = {}
    if not isinstance(data, dict):
        return jsonify(error='Request body must be a JSON object.'), 400
    command = data.get('command', '')
    if not isinstance(command, str) or not command.strip():
        return jsonify(error='A non-empty command is required.'), 400
    command = command.strip()

    # Allow explicit AI chat queries before shell safety blocking so users can ask about commands.
    ai_request = re.match(r'^(?:ask|ai|ollama)\s+(.+)$', command, re.IGNORECASE)
    if ai_request:
        return handle_ollama_command(ai_request.group(1).strip())

    blocked_action = re.search(
        r'(?i)(?:^|[\s;&|`(\'"])(?:del|erase|rm|rmdir|remove-item|remove|format|install|uninstall|pip\s+install|npm\s+install|winget\s+install|choco\s+install|msiexec)(?=$|[\s;&|`)\'"/\\])',
        command,
    )
    if blocked_action:
        return jsonify(output='Permission denied by J.A.I. safety policy: file deletion and software installation are disabled.\n'), 403

    greetings = {
        'hi', 'hello', 'hey', 'hiya', 'good morning', 'good afternoon', 'good evening',
    }
    if command.lower() in greetings:
        return jsonify(output='Hello, Aditya. How can I help you?\n')

    name_statement = re.fullmatch(r'my name is\s+(.+)', command, re.IGNORECASE)
    if name_statement:
        return jsonify(output='Got it, Aditya. I will remember that your name is Aditya Pandey.\n')

    if re.fullmatch(r'(?:what is|whats) my name\??', command, re.IGNORECASE):
        return jsonify(output='Your name is Aditya Pandey.\n')

    calculation = re.fullmatch(r'(?:calculate|compute|what is)\s+([0-9\s().+\-*/%^]+)', command, re.IGNORECASE)
    if calculation:
        try:
            result = safe_calculate(calculation.group(1))
            return jsonify(output=f'Result: {result}\n')
        except Exception as error:
            return jsonify(output=f'Calculation error: {error}\n'), 400

    natural_search = re.fullmatch(
        r'(?:please\s+|can you\s+)?(?:open\s+)?(?:chrome|google chrome|edge|microsoft edge)\s+and\s+(?:search|find|look up)\s+(.+)',
        command,
        re.IGNORECASE,
    )
    if natural_search:
        command = f'open chrome and search {natural_search.group(1).strip()}'

    natural_open = re.fullmatch(
        r'(?:please\s+|can you\s+)?(?:open|launch|start|go to|visit)\s+(.+)',
        command,
        re.IGNORECASE,
    )
    if natural_open and not re.match(r'^(?:open|launch|start)\s+', command, re.IGNORECASE):
        command = f'open {natural_open.group(1).strip()}'

    search_request = re.fullmatch(
        r'(?:open|launch|start)\s+(?:chrome|google chrome|edge|microsoft edge)\s+and\s+(?:search|find|look up)\s+(.+)',
        command,
        re.IGNORECASE,
    )
    if search_request:
        query = urllib.parse.quote_plus(search_request.group(1).strip())
        url = f'https://www.google.com/search?q={query}'
        if open_browser_url(url):
            return jsonify(output=f'Opened a browser and searched for "{search_request.group(1).strip()}".\n', url=url)
        return jsonify(output='Could not open a browser.\n'), 500

    information_request = re.fullmatch(r'(?:please\s+|can you\s+)?(?:search for|look up|find)\s+(.+)', command, re.IGNORECASE)
    if information_request:
        query = urllib.parse.quote_plus(information_request.group(1).strip())
        url = f'https://www.google.com/search?q={query}'
        if open_browser_url(url):
            return jsonify(output=f'Opened a search for "{information_request.group(1).strip()}".\n', url=url)
        return jsonify(output='Could not open a browser.\n'), 500

    app_request = re.fullmatch(r'(?:open|launch|start|run)\s+(.+)', command, re.IGNORECASE)
    if app_request:
        requested_app = app_request.group(1).strip()
        if requested_app.lower() == 'notepad':
            return open_notepad_editor()
        elif requested_app.lower() in KNOWN_WEBSITES or is_valid_http_url(requested_app):
            opened, url = open_website_or_search(requested_app)
            if opened:
                return jsonify(output=f'Opened {requested_app} in your browser.\n', url=url)
            return jsonify(output=f'Could not open {requested_app} in the browser.\n'), 500
        else:
            try:
                launched = launch_windows_app(requested_app)
                if launched:
                    return jsonify(output=f'Launch request sent for "{requested_app}".\n')
                opened, url = open_website_or_search(requested_app)
                if opened:
                    return jsonify(output=f'No local app found. Opened "{requested_app}" in your browser.\n', url=url)
                return jsonify(output=f'No local app found, and the browser could not be opened: {url}\n'), 500
            except Exception as error:
                return jsonify(output=f'{type(error).__name__}: {error}\n'), 500

    if command.lower() == 'notepad':
        return open_notepad_editor()

    first_word = command.lower().split(maxsplit=1)[0] if command else ''
    is_shell_command = (
        first_word in SHELL_COMMANDS
        or command.startswith(('.', '\\', '/'))
    )

    if not is_shell_command and sys.platform == 'win32' and re.fullmatch(r'[a-zA-Z0-9 ._-]{2,50}', command):
        try:
            launched = launch_windows_app(command)
            if launched:
                return jsonify(output=f'Launch request sent for "{command}".\n')
        except Exception:
            pass

    if not is_shell_command:
        return handle_ollama_command(command)

    try:
        result = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=60,
        )
        output = (result.stdout or '') + (result.stderr or '')
        if not output:
            output = f'Command completed with exit code {result.returncode}.\n'
        return jsonify(output=output, returncode=result.returncode)
    except subprocess.TimeoutExpired as error:
        output = _decode_stream(error.stdout) + _decode_stream(error.stderr)
        return jsonify(output=output + '\nCommand timed out after 60 seconds.\n'), 408
    except Exception as error:
        return jsonify(output=f'{type(error).__name__}: {error}\n'), 500


def get_server_config():
    """Read and validate JAI_HOST and JAI_PORT from environment variables."""
    host = os.environ.get('JAI_HOST', '127.0.0.1').strip() or '127.0.0.1'
    raw_port = os.environ.get('JAI_PORT', '5000').strip()
    try:
        port = int(raw_port)
    except ValueError as error:
        raise ValueError(f'Invalid JAI_PORT value: {raw_port!r}') from error
    if not 1 <= port <= 65535:
        raise ValueError(f'JAI_PORT must be between 1 and 65535, got {port}')
    return host, port


if __name__ == '__main__':
    bind_host, bind_port = get_server_config()
    app.run(host=bind_host, port=bind_port, debug=False)
