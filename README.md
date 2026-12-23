# ModelForge

A free, open-source tool for compressing and converting ML models — quantization,
pruning, knowledge distillation, low-rank factorization, and format conversion
(ONNX, TFLite, TorchScript, SavedModel, safetensors, GGUF, OpenVINO, TensorRT,
Core ML). Upload a model (or point at a Hugging Face repo id), configure a
conversion, watch progress live, compare accuracy before/after, and download the
result.

**Everything that touches your model runs on your own computer.** The public
website is just a frontend — no account, no cloud upload, no AWS account required
to use it.

## Architecture

```
  public website (Vercel)              your computer
┌───────────────────────┐         ┌──────────────────────────┐
│  React + Vite + TS     │  pairing │  Local agent (FastAPI)   │
│  catalog, docs, upload  │◄───────►│  SQLite job/model history │
│  UI work from a static │  token + │  local filesystem storage │
│  catalog snapshot even │  signed  │  worker subprocess(es)    │
│  with no agent paired  │  URLs    │  (torch/tensorflow/etc.)  │
└───────────────────────┘         └──────────────────────────┘
```

The frontend and the local agent talk directly, browser-to-`127.0.0.1`, once
paired with a token the agent prints on first run. See
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the full design and
[`docs/LOCAL_AGENT_SECURITY.md`](docs/LOCAL_AGENT_SECURITY.md) for how that
connection is secured.

`docs/ui-prototype.html` is the source of truth for UX and the operation catalog
(techs, methods, converts, availability rules, param types, size-estimate formulas,
progress stages, result panel). Defer to it over this README when behavior is
unclear.

## Stack

- `apps/web` — React + Vite + TypeScript frontend, deployed to Vercel
- `apps/api` — the local agent: FastAPI run via `uvicorn`, SQLite for persistence,
  local filesystem for model/result storage
- `workers/` — Python workers that do the actual model compression/conversion, run
  as local subprocesses on your own CPU/GPU
- `packages/catalog` — shared Python catalog of operations, used by both the agent
  and the workers
- `packages/db` — SQLite-backed repositories for jobs/models/uploads/users

No AWS, no cloud account required. Docker is optional — a convenience for running the
agent without installing Python, not a requirement. (An AWS-hosted deployment path still
exists in some unused code paths — e.g. Cognito auth, a billing router — kept but
unmounted; see `docs/MIGRATION_PROGRESS.md` if you're curious about that history.)

## Supported formats and operations

See [`docs/SUPPORTED_OPERATIONS.md`](docs/SUPPORTED_OPERATIONS.md) for the full
list and verification status.

## Getting started

### Install

**macOS/Linux:**
```bash
git clone https://github.com/Garvil007/Model-Forge.git modelforge
cd modelforge
bash scripts/install.sh
```

**Windows (PowerShell):**
```powershell
git clone https://github.com/Garvil007/Model-Forge.git modelforge
cd modelforge
.\scripts\install.ps1
```

Requires Python 3.11+ and Node 20+.

### Run

```bash
make agent     # starts the local agent — prints a pairing token on first run
make web       # starts the frontend dev server at http://localhost:5173
```

Open the frontend, go to **Settings**, paste the pairing token, connect. Full
walkthrough: [`docs/LOCAL_SETUP.md`](docs/LOCAL_SETUP.md).

**Or run the agent in Docker instead** (no Python install needed):

```bash
docker compose up agent               # CPU
docker compose --profile gpu up agent-gpu   # GPU — needs an NVIDIA driver + the
                                              # NVIDIA Container Toolkit on the host
```

Both build `apps/api/Dockerfile` from the project's own pinned `cpu-convert` worker
lock file — verified end to end (upload → detect → quantize → download) for CPU;
the GPU variant is config-validated only, no GPU available to run-test it here. See
`apps/api/Dockerfile`'s header comment and `docs/LOCAL_SETUP.md` section 1b for the
full explanation and what this image does and doesn't cover.

### Deploy the frontend to Vercel

See [`docs/VERCEL_DEPLOYMENT.md`](docs/VERCEL_DEPLOYMENT.md) — one `vercel.json` at
the repo root, no environment variables or secrets required.

## How conversion works

Upload → the agent detects the model's format → you pick a compatible output
format or compression technique from the catalog → the agent dispatches a real
worker subprocess on your machine → you watch live progress → compare before/after
size and accuracy metrics → download the result. Conversion history persists in
SQLite under your configured storage directory; restarting the agent doesn't lose
it.

## Commands

| Command | Purpose |
|---|---|
| `make agent` | start the local agent |
| `make web` | run the frontend dev server |
| `make worker` | run the workers placeholder runner module |
| `make test` | catalog + api + workers pytest suites, web Vitest suite |
| `make lint` | ruff + mypy for the Python packages, eslint for `apps/web` |

## Hardware requirements

CPU-only operations work on any reasonably modern machine. GPU-accelerated
operations (GPTQ/AWQ/NF4 quantization, TensorRT conversion) need a compatible GPU
and its runtime installed — the agent's hardware panel (`/settings`) reports what
your machine actually has, and the catalog grays out operations it can't run.

## Troubleshooting

See [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md).

## Contributing

Issues and PRs welcome. Before opening a PR: `make test` and `make lint` should
pass, and `npm run build --prefix apps/web` should exit 0. If you're touching
`packages/catalog`, remember it's the single source of truth both the agent and
workers depend on — don't duplicate an operation's definition elsewhere.

## Conventions

- Frontend: CSS Modules + design tokens (`tokens.css`). No UI framework, no
  Tailwind. Every component gets a Storybook story and a test. No hardcoded
  colors/spacing/font sizes outside `tokens.css`.
- Never load a user's model file inside the agent process — only workers open
  model files.
- Every operation is declared once in `packages/catalog` and used by both the agent
  and the workers.
- No secrets in code.
