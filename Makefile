# PATH (AIVU) quality gates. `make check` is what CI runs; run it before you push.
#
#   make setup   create backend/.venv (Python 3.12 via uv), its Chromium, and frontend deps
#   make check   lint + tests + shellcheck + frontend check/build + secret scan
#   make test    backend tests only (starts a throwaway Postgres in Docker)
#   make installer  installer golden transcripts, flag table, services library (no root, no network)
#   make lint    ruff + shellcheck
#   make docs    docs lint: links, anchors, commands and flags in the user docs (scripts/doc_check.py)
#   make fmt     format the backend with ruff
#
# Tests never touch your dev or live database: they use a scratch Postgres on a
# random loopback port (or AIVU_TEST_DATABASE_URL if you point one at a server).

PY      := backend/.venv/bin/python
RUFF    := backend/.venv/bin/ruff
SHELLS  := deploy.sh manage.sh verify.sh preflight.sh setup deps.sh scripts/incus-matrix.sh install.sh install/tests/run.sh install/tests/flags.sh install/tests/deps.sh install/tests/services.sh frontend/tests/proxy-check.sh scripts/occ-card.sh scripts/desktop-entry.sh install/lib/ai.sh install/tests/ai.sh scripts/incus-services.sh install/tests/narration.sh install/tests/verify.sh install/tests/demo.sh install/lib/lifecycle.sh install/tests/lifecycle.sh install/tests/sync.sh scripts/incus-lifecycle.sh scripts/incus-docs.sh scripts/ci-install.sh scripts/ci-posture.sh install/lib/location.sh install/tests/location.sh scripts/incus-stranger.sh

.PHONY: setup check test test-live lint fmt shellcheck frontend secrets installer docs

setup:
	uv venv --python 3.12 backend/.venv
	uv pip install -p $(PY) -r backend/requirements-dev.txt
	PLAYWRIGHT_BROWSERS_PATH=0 backend/.venv/bin/playwright install chromium
	cd frontend && npm ci

check: lint docs installer frontend test secrets

lint: shellcheck
	cd backend && ../$(RUFF) check .
	cd backend && ../$(RUFF) format --check .

shellcheck:
	shellcheck -x -S warning $(SHELLS)
	shellcheck -x -S warning -e SC2034 install/tests/mock-steps.sh

docs:
	python3 scripts/doc_check.py

installer:
	install/tests/flags.sh
	install/tests/deps.sh
	install/tests/ai.sh
	install/tests/services.sh
	install/tests/narration.sh
	install/tests/verify.sh
	install/tests/demo.sh
	install/tests/lifecycle.sh
	install/tests/sync.sh
	install/tests/location.sh
	install/tests/run.sh

# The theme/accessibility tests (tests/test_a11y.py) serve frontend/build, so build it first
# (`make frontend` does; `make check` runs it before this).
test:
	cd backend && ../$(PY) -m pytest

test-live:
	cd backend && ../$(PY) -m pytest -m live

fmt:
	cd backend && ../$(RUFF) check --fix . && ../$(RUFF) format .

frontend:
	cd frontend && npm run check && npm run build && tests/proxy-check.sh

secrets:
	gitleaks detect --source . --no-banner --redact
