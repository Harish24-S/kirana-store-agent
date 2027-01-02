# Putting Kirana Saathi on a public link

One process serves the page, the API and the voice brain. Build and start it with `make run`.

## Render, free plan

1. New > Web Service, this repository, branch `main`. Render finds the `Dockerfile`.
2. Language Docker, region Singapore, instance type Free. Under Advanced, health check path `/healthz`.
3. Add only these environment variables. Everything else has a default in the `Dockerfile`.

| Variable | Value |
|---|---|
| `VOQALIZE_AGENT_ID`, `VOQALIZE_AGENT_SECRET`, `VOQALIZE_CORTEX_URL` | from the `kirana-live` agent, never the one a laptop uses: two brains on one agent answer each other's calls |
| `OPENAI_API_KEY` | the Groq key |
| `FALLBACK_API_KEY` | the Gemini key, optional |
| `DEMO_KEY` | your own long text, for the reset in the gear menu |

4. When it is live: `uv run python scripts/live_check.py https://your-app.onrender.com`.

Measured at the free plan's size (512 MB, 0.1 CPU) without a call: 47 s to start, 260 MB in use, the demo order in about 1 s.
The service sleeps after 15 minutes without visitors and then needs about a minute, so open the link a little early. Every start brings fresh demo data.

## Settings

Copy `.env.example` and change these. Keys go into the host's own settings, never into the repository.

| Variable | Value for a public link | Why |
|---|---|---|
| `NEW_CUSTOMERS` | `private` | A new customer's name is shown only in the browser that added it. Strangers do not see each other's names. |
| `HOST` | `0.0.0.0` | Listen outside the container. |
| `PORT` | given by the host | |
| `BEHIND_PROXY` | `1` on most hosts | The number of proxies in front, for the limits per address. |
| `DEMO_KEY` | a long random text | Needed to reset the demo data from the gear menu. Empty: nobody can. |
| `RESET_ON_START` | `1` | Fresh demo data at every start, so names do not pile up. `0` keeps them. |
| `DB_PATH` | a folder that can be written to | |
| `VOQALIZE_AGENT_ID`, `VOQALIZE_AGENT_SECRET`, `VOQALIZE_CORTEX_URL` | from the Voqalize console | Without them the page works by typing. |

## Rules

- Run **one process and one instance** only. Open bills, sessions, limits and the voice connection are in its memory.
- `/healthz` answers `{ok, voice}` and is the address for the host's health check.
- The page needs HTTPS, or browsers will not open the microphone.

## What `NEW_CUSTOMERS` does

- `shared` (the default): everybody at this counter sees new names. Right for a shop's own device.
- `private`: the page keeps a random token in the browser and sends it with its requests. The database stores a hash of it with the name. Another browser gets no card for that name, cannot open it by its number, and is not told "Ek Suresh pehle aa chuke hain".
- Any other value counts as `private`.

The demo customers (Rohan, Priya and the others) are seen by everybody. A customer who clears the browser's data, or comes back with another browser, is new again. The token keeps names apart; it is not a login.
