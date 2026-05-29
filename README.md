# TrueToken Audit MVP

Lightweight FastAPI service for OpenAI-compatible LLM API integrity audits.

## Setup

```bash
uv sync
uv run truetoken load-alpha-fixtures
```

`load-alpha-fixtures` creates the local SQLite tables if needed and loads the 48-case MVP audit set. It does not create a formal baseline.

## Collect a Real Baseline

Audits require an active real baseline whose `model_id` exactly matches the claimed model entered in the form. Formal baselines are stored as per-model JSON files under `baselines/`.

```bash
uv run truetoken collect-baseline \
  --provider openai \
  --model gpt-4o-mini \
  --base-url https://api.openai.com/v1 \
  --api-key "$OFFICIAL_BASELINE_API_KEY" \
  --runs-per-case 5
```

Use `--runs-per-case 1` for Quick-only local testing. Standard Audit requires at least 5 baseline runs per case.

Export old database baselines into JSON files:

```bash
uv run truetoken export-baselines
```

## Run

Start the web service:

```bash
uv run uvicorn truetoken.asgi:app --host 127.0.0.1 --port 8002 --reload
```

Start the audit worker in another terminal:

```bash
uv run truetoken run-audit-worker
```

Open `http://127.0.0.1:8002/`.

The audit form requires both model fields:

- `Detection target model (claimed by provider)`: used to select baseline and score expected behavior.
- `Model sent in API request`: the exact model id sent to the endpoint for this run.

## Substitution Experiments

Run one experiment:

```bash
uv run truetoken run-substitution-experiment \
  --claimed-model openai/gpt-5.5 \
  --request-model z-ai/glm-5.1 \
  --base-url https://openrouter.ai/api/v1 \
  --api-key "$OFFICIAL_BASELINE_API_KEY" \
  --mode standard
```

Run a matrix:

```bash
uv run truetoken run-substitution-experiment \
  --matrix-file experiments/matrix.json \
  --base-url https://openrouter.ai/api/v1 \
  --api-key "$OFFICIAL_BASELINE_API_KEY" \
  --mode standard
```

## Optional Judge

Set these in `.env` or `truetoken/local_settings.py` to enable LLM-as-judge for coding, reasoning, and instruction tasks:

```bash
JUDGE_BASE_URL=https://api.openai.com/v1
JUDGE_API_KEY=...
JUDGE_MODEL=gpt-4o-mini
```
