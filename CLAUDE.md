# ModelForge

## Product

Local-first web app. Visit the public site, no account needed. Upload an ML model
(or point at a Hugging Face repo id). Compress it — quantization, pruning,
knowledge distillation, low-rank factorization — or convert it between formats
(ONNX, TFLite, TorchScript, SavedModel, safetensors, GGUF, OpenVINO, TensorRT,
Core ML). All of that runs on the user's own machine via a local agent the frontend
pairs with; watch progress live, see accuracy before/after, download result,
browse history (persisted locally in SQLite).

`docs/ui-prototype.html` is the source of truth for UX and the operation catalog
(TECHS, METHODS, CONVERTS, availability rules, param types, size-estimate formulas,
progress stages, result panel). When UI or catalog behavior is unclear, defer to it
over this file.

## Stack

- `apps/web`: React + Vite + TypeScript frontend, deployed as a static site on
  Vercel.
- `apps/api`: the local agent. FastAPI run via plain `uvicorn` (see
  `apps/api/run_agent.py`) — no Mangum/Lambda wrapper. SQLite for job/model/upload
  persistence (`packages/db`). A local filesystem storage root fronted by an
  in-process S3-compatible HTTP shim (`app/local_s3.py`) so worker code's existing
  `boto3` call sites keep working unmodified.
- `workers/`: Python workers that do the actual model compression/conversion, run
  as local subprocesses dispatched by the agent (`app/dispatch.py`) on the user's
  own CPU/GPU — never in a cloud function.
- `packages/catalog`: shared Python catalog of operations, used by both the agent
  and workers. Zero AWS dependency, untouched by the local-first migration.
- `packages/db`: SQLite-backed repositories (jobs, models, uploads, users,
  job_events).

An AWS-hosted deployment path's *code* still exists in a few unmounted places
(Cognito auth in `app/auth.py`, a billing router, `app/aws.py`'s AWS credential
path) — kept rather than deleted per the migration's no-blind-deletion rule, but not
wired into `create_app()`. `docs/MIGRATION_PROGRESS.md` has the full history if
you're touching that code.

## Repo layout

```
modelforge/
├── CLAUDE.md
├── docs/
│   ├── ui-prototype.html
│   ├── ARCHITECTURE.md
│   ├── LOCAL_SETUP.md
│   ├── LOCAL_AGENT_SECURITY.md
│   ├── SUPPORTED_OPERATIONS.md
│   ├── VERCEL_DEPLOYMENT.md
│   ├── TROUBLESHOOTING.md
│   └── MIGRATION_PROGRESS.md
├── packages/
│   ├── catalog/
│   └── db/
├── apps/
│   ├── web/
│   │   ├── src/
│   │   │   ├── styles/
│   │   │   ├── ui/
│   │   │   ├── agent/           # local-agent pairing/connection
│   │   │   ├── features/
│   │   │   │   ├── model/
│   │   │   │   ├── catalog/
│   │   │   │   ├── job/
│   │   │   │   └── dashboard/
│   │   │   ├── api/
│   │   │   ├── mocks/
│   │   │   └── routes/
│   │   └── e2e/
│   └── api/
│       ├── app/                 # the local agent
│       └── run_agent.py         # entrypoint: prints pairing token, runs uvicorn
├── workers/
│   ├── core/
│   ├── ops/
│   └── images/
├── scripts/
│   ├── install.sh / install.ps1
│   └── start-agent.sh / start-agent.ps1
├── vercel.json
└── .github/workflows/
```

## Commands

- `make agent` (or `bash scripts/start-agent.sh` / `.\scripts\start-agent.ps1`):
  start the local agent.
- `make web`: run the Vite dev server for `apps/web`.
- `make worker`: run the workers placeholder runner module.
- `make test`: run catalog + api + workers pytest suites and the web Vitest suite.
- `make lint`: ruff + mypy for the Python packages, eslint for `apps/web`.
- `bash scripts/install.sh` / `.\scripts\install.ps1`: one-time setup — Python
  venvs per package, `npm install` for `apps/web`.

## Rules

- `docs/ui-prototype.html` is the source of truth for UX and the operation catalog.
  Match it exactly unless told otherwise.
- Frontend: CSS Modules plus design tokens (`tokens.css`). No UI framework, no
  Tailwind. Every component gets a Storybook story and a test. No hardcoded
  colors, spacing, or font sizes outside `tokens.css`.
- Never load a user's model file inside the agent process. Only workers open model
  files.
- No AWS account, AWS credentials, or paid cloud resources required to run or
  deploy this. The agent binds to `127.0.0.1` by default — see
  `docs/LOCAL_AGENT_SECURITY.md` before changing that.
- Every operation is declared once in `packages/catalog` and used by both the
  agent and workers.
- No secrets in code.
- Don't blindly delete code that might still be load-bearing for the AWS path —
  confirm nothing imports it first (see `docs/MIGRATION_PROGRESS.md`'s removal
  table for what's already been checked and removed).
