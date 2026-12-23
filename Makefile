.PHONY: install agent api web worker test lint shot shot-stories shot-authed storybook types e2e e2e-jobs lhci agent-docker agent-docker-gpu

# One-time setup: Python venvs for apps/api + workers, npm install for apps/web.
# See scripts/install.sh (macOS/Linux) / scripts/install.ps1 (Windows).
install:
	bash scripts/install.sh

# Start the local agent (uvicorn). Port/storage dir are configurable via
# MF_AGENT_PORT / MF_STORAGE_ROOT env vars — see scripts/start-agent.sh.
agent:
	bash scripts/start-agent.sh

# Kept as an alias: some docs/habits still say "make api".
api: agent

web:
	npm run dev --prefix apps/web

worker:
	cd workers && python -m core.runner

# Run the agent in Docker instead of a host venv — see docker-compose.yml and
# apps/api/Dockerfile. CPU path verified end to end; GPU is config-validated only
# (no GPU here to run-test it).
agent-docker:
	docker compose up agent

agent-docker-gpu:
	docker compose --profile gpu up agent-gpu

test:
	cd packages/catalog && python -m pytest
	cd packages/db && python -m pytest
	cd apps/api && python -m pytest
	cd workers && python -m pytest
	npm run test --prefix apps/web

lint:
	cd packages/catalog && ruff check . && mypy src
	cd packages/db && ruff check . && mypy src
	cd apps/api && ruff check . && mypy app
	cd workers && ruff check . && mypy core ops
	npm run lint --prefix apps/web

types:
	cd packages/catalog && python -m modelforge_catalog.export ../../apps/web/src/features/catalog/generated
	npm run generate:types --prefix apps/web

storybook:
	npm run storybook --prefix apps/web

shot:
	npm run shot --prefix apps/web -- --page $(PAGE)

shot-stories:
	npm run shot-stories --prefix apps/web

shot-authed:
	node apps/web/scripts/shot-authed.mjs

e2e:
	npm run test:e2e --prefix apps/web

# Full local pipeline test: upload -> detect -> convert -> download against a real
# agent + worker subprocess, no AWS/LocalStack required any more.
e2e-jobs:
	cd workers && python -m pytest tests/test_e2e_quantize.py -v

lhci:
	npm run lhci --prefix apps/web
