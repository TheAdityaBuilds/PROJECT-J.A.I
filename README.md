# Project J.A.I.

J.A.I. is a local Flask-based system controller with an optional Ollama chat
backend. The web interface can launch applications, open websites, run selected
system commands, and send prompts to Ollama.

## Requirements

- Python 3.9 or newer
- Flask (`python -m pip install Flask`)
- Ollama running locally for AI chat (optional)

## Run locally

From the repository directory, start Flask bound to the loopback interface:

```sh
python -m flask --app app run --host 127.0.0.1 --port 5000
```

Then open <http://127.0.0.1:5000>.

Set `OLLAMA_URL` to change the Ollama server URL and `OLLAMA_MODEL` to select
the model. Defaults are `http://127.0.0.1:11434` and `tinyllama:latest`.

## Safety

The `/execute` endpoint can execute shell commands on the host. The browser
confirmation prompt is only a user-interface safeguard, not server-side
authentication. Run this app only on a trusted local machine and do not expose
it to a network; the endpoint needs server-side access controls before remote
use.
