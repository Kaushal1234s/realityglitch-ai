# RealityGlitch AI

**Repair the impossible — together.** An original, asymmetric-information cooperative browser puzzle for 2–4 friends. Players inhabit the same broken fictional reality, each with different evidence. The team must infer the dependencies and agree on the smallest repair set.

## Play

1. Register with an email identifier and a unique password. This prototype does not verify email ownership or provide password recovery.
2. Create a private room or join with its eight-character room code. Copy a link, open a draft email, or share via WhatsApp. No SMS or email delivery service is used.
3. The host starts when 2–4 players join. Four lenses (Historian, Futurist, Investigator, Hacker) are distributed among them.
4. Read private clues, publish evidence, discuss through live chat, select two patches and vote.
5. Once everyone votes for the same repair pair, the host applies it. The engine reveals the outcome, graph and minimum solution.
6. Optional Groq-generated narration and hints bring the world to life. The deterministic puzzle remains playable without AI or API credits.

## Architecture

```mermaid
flowchart LR
  A[Browser A] <-->|WebSocket| S[FastAPI room server]
  B[Browser B] <-->|WebSocket| S
  A -->|Authenticated REST actions| S
  B -->|Authenticated REST actions| S
  S --> D[(SQLite accounts and rooms)]
  S --> C[Seeded causal graph + exhaustive solver]
  S -->|Public puzzle and published clues only| G[Optional Groq GPT-OSS 20B]
```

- **Game intelligence:** causal DAG of Boolean dependencies, generated worlds from four authored themes, exact minimum-patch search and uniqueness assertion. 500 seeds tested; these are variations on four puzzle templates, not 500 distinct narrative designs.
- **Asymmetric multiplayer:** server filters private clues by role; clients receive role-filtered snapshots over WebSockets. Actions require membership. Host can only resolve unanimous votes.
- **Generative AI:** strict-schema narration/hints via Groq GPT-OSS 20B. No model can change the authoritative state or determine victory. Generated text is untrusted commentary, not evidence. No names, emails, private clues or chat are sent.
- **Security:** scrypt password hashes with unique salts, hash-only opaque session storage, HTTP-only SameSite cookies, origin checks, member/host checks, bounded inputs, rate limits, optional TLS-only cookies. This is not a production authentication system.
- **Cost:** maximum two AI attempts per room, 20 per UTC day by default (configurable up to 50). Attempts counted even on failure. No charged AI provider required; quota shared with any apps in same Groq organization. Free hosting is subject to quotas.

## Local setup (Python 3.11+)

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app:app --reload
```

Open http://localhost:8000 in two separate browser profiles to play. For other devices on a trusted LAN, bind to 0.0.0.0 and use the host's LAN address; do not expose a local unencrypted login to the public internet.

Optional AI (macOS zsh):
```bash
read -s "GROQ_API_KEY?Enter Groq key: "
echo
export GROQ_API_KEY
uvicorn app:app
```
Keep secrets out of Git and rotate any exposed key. On Render set GROQ_API_KEY privately and RG_SECURE_COOKIE=1. Start with only the free instance. No AI key is necessary for core multiplayer. Use a separate browser session for every player.

## Verification

```bash
python -m unittest discover -v
pip install playwright
python -m playwright install chromium
python browser_smoke.py
```
CI includes unit/API tests and a real two-context Chromium walkthrough. Live provider test requires valid Groq credentials; mocked tests do not establish live inference.

## Scope and limitations

Prototype, single process, not a scalable commercial game; one room is cooperative, no competition mode or timed leaderboard. No React, Supabase, paid SMS, separate embedding service or LangGraph dependency in this minimal release; the causal engine and state transitions are implemented directly. No identity verification, reset or account recovery. Use fictional email addresses/testing credentials; don't collect sensitive information. Free Render filesystem is ephemeral: players, rooms and daily quota counters may disappear on restart. A public launch would require durable hosted storage, verified accounts, moderation and distributed limits. No paid upgrades configured. AWS not deployed. The model's narrative text is not guaranteed factually consistent; logic remains deterministic.
