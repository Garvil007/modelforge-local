# ModelForge local agent image: apps/api (FastAPI agent, run via uvicorn — no Mangum,
# no Lambda) + workers (the real conversion/compression ops) + packages/catalog +
# packages/db, all in one Python environment, so a conversion job's worker subprocess
# (app/dispatch.py::LocalDispatcher) can just exec this same interpreter.
#
# Installs from workers/images/cpu-convert/requirements.lock.txt — the project's own
# pinned, actually-resolved dependency set (torch + TensorFlow + ONNX/OpenVINO/CoreML
# conversion stack; see that file's header for exactly how it was generated) — instead
# of resolving workers/pyproject.toml's optional-dependency extras fresh. Resolving
# torch-ops + convert-ops + llm-ops + gpu-ops together from scratch hits a real,
# unresolvable pip conflict (optimum[onnxruntime] vs. the gpu-ops extra's pins) and,
# even restricted to torch-ops + convert-ops + llm-ops, pulls torch's full CUDA-bundled
# wheel (1GB+) by default since no CPU wheel index was given — both confirmed by an
# actual `docker build` in this environment. Using the pre-resolved lock file sidesteps
# both problems and matches how `workers/images/*/Dockerfile` already build these same
# deps for the (currently AWS Batch-oriented) per-queue worker images.
#
# This covers quantization (q_fp16/q_bf16/q_int8_dyn) and every Convert-tab op except
# TensorRT and the GGUF/GPTQ/AWQ/NF4 LLM ops — those need workers/images/cpu-llm or
# gpu-base/tensorrt's own (separately built, and for cpu-llm/gpu-base not yet
# pip-verified — see their lock files' own header comments) dependency sets, which
# aren't combined in here. See docs/LOCAL_SETUP.md's Docker section for the full
# breakdown of what this image can and can't run.
#
# GPU: the TORCH_INDEX build arg switches the one package that's actually CUDA/CPU-
# specific. There is nothing else to change — torch auto-detects a GPU at runtime
# (torch.cuda.is_available()), and whether the container gets GPU access at all is a
# `docker run`/compose concern (`--gpus all`, or docker-compose.yml's
# `deploy.resources.reservations.devices` block), not an image concern. This has less
# real-world mileage than workers/images/gpu-base's own nvidia/cuda-based image (see
# that Dockerfile's comments on Triton needing a C compiler at runtime) — treat GPU
# support here as "should work for inference", not as proven as the CPU path.
#
# Build from the repo root (needs packages/catalog, packages/db, workers, apps/api):
#   docker build -f apps/api/Dockerfile -t modelforge-agent .
#   docker build -f apps/api/Dockerfile --build-arg TORCH_INDEX=https://download.pytorch.org/whl/cu124 -t modelforge-agent:gpu .
FROM python:3.12-slim AS builder

ARG LOCK_FILE=workers/images/cpu-convert/requirements.lock.txt
ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY ${LOCK_FILE} ./requirements.lock.txt
RUN pip install --upgrade pip \
    && pip install -r requirements.lock.txt --extra-index-url ${TORCH_INDEX}

COPY packages/catalog ./packages/catalog
COPY packages/db ./packages/db
COPY workers ./workers
COPY apps/api ./apps/api

# --no-deps: the lock file above already pins every transitive dependency these three
# packages need (boto3, onnx, torch, etc.) — a normal (non---no-deps) install would let
# pip "helpfully" re-resolve and potentially drift off those exact pins.
RUN pip install --no-deps -e ./packages/catalog -e ./packages/db -e ./workers \
    # packages/db's own direct deps (cryptography) and apps/api's (fastapi,
    # pydantic-settings, PyJWT, jsonschema, psutil) aren't in the workers-focused lock
    # file — these are small, framework-agnostic packages with no CUDA/TF coupling, so
    # a normal resolve for just this short list is safe. uvicorn itself is only listed
    # under apps/api/pyproject.toml's `dev` extra (confirmed live: the base-deps-only
    # install crashes on startup with "ModuleNotFoundError: No module named 'uvicorn'")
    # even though run_agent.py needs it unconditionally — install it explicitly here
    # rather than pull in dev's test tooling (pytest/httpx/ruff/mypy) just for this.
    && pip install cryptography fastapi pydantic-settings "PyJWT[crypto]" jsonschema psutil "uvicorn[standard]" \
    && pip install --no-deps -e ./apps/api


FROM python:3.12-slim AS final

RUN groupadd --system modelforge && useradd --system --gid modelforge --create-home modelforge

COPY --from=builder /opt/venv /opt/venv
COPY --from=builder /app/packages /app/packages
COPY --from=builder /app/workers /app/workers
COPY --from=builder /app/apps/api /app/apps/api

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    MF_AGENT_HOST=0.0.0.0 \
    MF_AGENT_PORT=8420 \
    MF_STORAGE_ROOT=/data

RUN mkdir -p /data && chown modelforge:modelforge /data
VOLUME ["/data"]
EXPOSE 8420

WORKDIR /app/apps/api
USER modelforge
CMD ["python", "-u", "run_agent.py"]
