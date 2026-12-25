# Project J.A.I.

Project J.A.I. (*Just-in-Time Artificial Intelligence*) is a local Flask-based system controller with an optional [Ollama](https://ollama.com/) chat backend. It exposes a dark terminal web UI and JSON API for launching local applications, opening websites or web searches, evaluating bounded arithmetic expressions, executing allowed shell commands, and chatting with a local LLM.

## Features

- **Local Web Terminal (`GET /`)**: Single-page terminal interface with action confirmation prompts for system/shell commands and non-blocking execution for greetings, math, and AI prompts.
- **Application Launcher**: Launches Windows applications by alias (`calc`, `notepad`, `chrome`, `edge`, `vscode`), `PATH` executable lookup, Start Menu shortcut scanning, or `Get-StartApps` packaged-app fuzzy matching.
- **Website & Search Routing**: Opens recognized sites (`youtube`, `google`, `gmail`, `github`, `chatgpt`, `apple music`, and more) and explicit `http`/`https` URLs directly in Chrome/Edge, or falls back to Google search.
- **Bounded Arithmetic Evaluator**: Evaluates safe numeric AST expressions (`+`, `-`, `*`, `/`, `%`, `^` / `**`) with expression length, exponent (`<= 1000`), and magnitude bounds and rejection of non-real/complex or oversized results.
- **Local LLM Chat via Ollama**: Routes `ask <prompt>`, `ai <prompt>`, `ollama <prompt>`, and non-shell conversational inputs to Ollama's `/api/generate` endpoint, distinguishing HTTP errors (e.g., missing model `404`), timeouts (`504`), and offline connection errors (`503`).
- **Trusted Local Access Controls**: Restricts `POST /execute` to loopback clients (`127.0.0.1`, `::1`) with trusted `Host`/`Origin` headers and rejects forwarded proxy headers.

## Prerequisites

- Python 3.11+ (compatible with Python 3.9+)
- `Flask>=3.0,<4.0` (listed in `requirements.txt`)
- [Ollama](https://ollama.com/) running locally (optional, required only for AI chat prompts)

## Installation & Running Locally

```sh
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Or run via Flask CLI:

```sh
python -m flask --app app run --host 127.0.0.1 --port 5000
```

Then open <http://127.0.0.1:5000>.

## Configuration

| Environment Variable | Default | Description |
| --- | --- | --- |
| `JAI_HOST` | `127.0.0.1` | Bind host used when running `python app.py` |
| `JAI_PORT` | `5000` | Bind port (`1`–`65535`) used when running `python app.py` |
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Base URL for the local Ollama API |
| `OLLAMA_MODEL` | `tinyllama:latest` | Ollama model name passed to `/api/generate` |

## Supported Commands

- **Greetings & Identity**: `hi`, `hello`, `what is my name?`
- **Calculations**: `calculate (12 + 8) * 3`, `compute 2 ^ 10`, `what is 15 / 3`
- **AI Chat**: `ask explain Python virtual environments`, `ai summarize HTTP 404`, `ollama hello`
- **Browser & Search**: `open github`, `open apple music`, `visit https://docs.python.org`, `open chrome and search Flask testing`, `can you search for Python unittest`
- **Local Apps**: `open notepad`, `open calculator`, `launch vscode`
- **Shell Commands**: `ping 127.0.0.1`, `ipconfig`, `dir`, `whoami`, `git status` (with a 60-second execution timeout)

## API Reference

### `GET /`
Returns the web terminal HTML interface.

### `GET /health`
Returns service readiness and active Ollama model configuration:

```json
{
  "status": "ok",
  "model": "tinyllama:latest",
  "platform": "win32"
}
```

### `POST /execute`
Executes a command from a trusted loopback client.

Request body:

```json
{
  "command": "calculate 6 * 7"
}
```

Response (`200 OK`):

```json
{
  "output": "Result: 42\n"
}
```

Errors return structured JSON (`400` non-object/empty input or calculation error, `403` untrusted client or blocked shell action, `404`/`405` invalid route or method, `408` shell command timeout, `503` Ollama offline, `504` Ollama request timeout).

## Security Model

- **Server-Side Loopback Enforcement**: `POST /execute` verifies that `remote_addr` is loopback (`127.0.0.1`, `::1`, `::ffff:127.0.0.1`), `Host` and optional `Origin` match `127.0.0.1` / `localhost` / `::1`, and `X-Forwarded-For`, `X-Forwarded-Host`, `X-Real-IP`, and `Forwarded` headers are absent.
- **Destructive Action Policy**: Shell commands containing deletion or package-installation verbs (`del`, `erase`, `rm`, `rmdir`, `remove-item`, `format`, `install`, `uninstall`, `msiexec`, etc., including chained or slash-delimited forms) are blocked with HTTP `403`, while explicit `ask`/`ai`/`ollama` questions remain allowed.
- **Local-Only Deployment**: Do not expose this service to untrusted networks or behind a reverse proxy without adding full authentication.

## Running Tests

```sh
python -m unittest discover -s tests -v
```

GitHub Actions CI (`.github/workflows/ci.yml`) runs the full `unittest` suite across Ubuntu and Windows on pushes and pull requests to `main`.
