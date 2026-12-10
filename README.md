# PROGRESS
Current phase: 0 (Done)
Deployed URL: (none)
Done:
- Installed Python 3.11+, VS Code, Git, Postman
- Created virtual environment and requirements.txt (fastapi, uvicorn, httpx, pytest)
- Created A5 folder structure and copied data/Night_Watch_Night_0.json
- Created .gitignore and initialized Git
Files finished: .gitignore, requirements.txt, PROGRESS.md
Known bugs: -
Assumptions in code: combine_matches = most severe wins; dup compare ignores received_at; uncompilable ruleset = 422 COMPILATION_FAILED
Next step: Phase 1

# PROGRESS
Current phase: 1 (Done)
Deployed URL: (paste your Render URL here)
Done:
- Phase 0: environment, folder structure, Git initialized
- Phase 1: /health, /decide, in-memory sessions, idempotency, basic money pipeline, deployed on Render
Files finished: .gitignore, requirements.txt, app/main.py, app/session.py, app/pipeline.py, PROGRESS.md
Known bugs: -
Assumptions in code: combine_matches = most severe wins; dup compare ignores received_at; uncompilable ruleset = 422 COMPILATION_FAILED
Next step: Phase 2

# PROGRESS
Current phase: 2 (Done)
Deployed URL: https://night-watch-ysub.onrender.com
Done:
- Phase 0: environment, folder structure, Git initialized
- Phase 1: /health, /decide, in-memory sessions, idempotency, basic money pipeline, deployed on Render
- Phase 2: per-session ordering queue, gap timeout, STALE_SEQ, concurrency lock, replay.py, pytest suite
Files finished: .gitignore, requirements.txt, app/main.py, app/session.py, app/pipeline.py, tests/replay.py, tests/test_engine.py, PROGRESS.md
Known bugs: -
Assumptions in code: combine_matches = most severe wins; dup compare ignores received_at; uncompilable ruleset = 422 COMPILATION_FAILED
Next step: Phase 3

# PROGRESS
Current phase: 4 (Done)
Deployed URL: https://night-watch-ysub.onrender.com
Done:
- Phase 0-3: setup, deployed skeleton, ordering/concurrency, validation
- Phase 4: full ledger (holds, Dhaka-hour capacity, LEGIT/FRAUD verdicts, INTERNAL transfers, freeze)
Files finished: .gitignore, requirements.txt, app/main.py, app/session.py, app/pipeline.py, app/validation.py, app/ledger.py, tests/replay.py, tests/test_engine.py, PROGRESS.md
Known bugs: -
Assumptions in code: combine_matches = most severe wins; dup compare ignores received_at; uncompilable ruleset = 422 COMPILATION_FAILED
Next step: Phase 5