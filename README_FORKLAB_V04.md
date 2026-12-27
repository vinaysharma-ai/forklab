# ForkLab v0.4 — one-request Adaption probe

This patch adds a minimal Adaption Chat Completions adapter and a `llm-probe`
command. It sends exactly **one** model request when explicitly run. Importing
ForkLab and running unit tests make no network calls.

## Install

Extract/merge this patch into `D:\Projects\forklab`. Allow `forklab\__main__.py`
to be replaced. New files:

- `forklab\adaption.py`
- `tests\test_adaption.py`
- updated `forklab\__main__.py`

## Run tests first (no API calls)

```powershell
cd D:\Projects\forklab
python -m unittest discover -s tests -v
```

## Send one real request

The adapter reads `ADAPTION_API_KEY` from the process environment first, then
from the optional `.env` path. It never prints or saves the key.

```powershell
python -m forklab llm-probe `
  --model glm-5.3-flash `
  --env-file .env `
  --output runs\adaption-probe\probe.json
```

If your successful previous smoke test used a Windows user/environment variable,
this command should find it too. The command sends one short request with JSON
output mode, validates the returned action locally, prints model fingerprint and
token usage, and saves a sanitized result. It does not mutate the schedule or run
four agents.

Supported actions are `assign`, `message`, and `pass`. The scheduling environment
still validates assignments independently. The adapter uses the Chat Completions
endpoint documented by Adaption: `POST /api/v1/chat/completions`.

This probe only validates provider integration and structured action parsing. It
is not evidence about spontaneous creativity, praise effects, or the intervention
hypothesis. No main study should begin from this result alone.
