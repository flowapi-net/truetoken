# TrueToken Audit MVP

Local Django app for OpenAI-compatible LLM API integrity audits.

## Setup

```bash
uv run python manage.py migrate
uv run python manage.py load_alpha_fixtures
```

`load_alpha_fixtures` loads the 48-case MVP test set only. It does not create a formal baseline.

## Collect a Real Baseline

Audits require an active real baseline whose `model_id` exactly matches the model entered in the form.
Formal baselines are stored as per-model JSON files under `baselines/`, not in the application database.

```bash
uv run python manage.py collect_baseline \
  --provider openai \
  --model gpt-4o-mini \
  --base-url https://api.openai.com/v1 \
  --api-key "$OFFICIAL_BASELINE_API_KEY" \
  --runs-per-case 5
```

Use `--runs-per-case 1` for Quick-only local testing. Standard Audit requires at least 5 baseline runs per case.

Export existing database baselines into JSON files:

```bash
uv run python manage.py export_baselines
```

## Run

Terminal 1:

```bash
uv run python manage.py runserver 127.0.0.1:8002
```

Terminal 2:

```bash
uv run python manage.py run_audit_worker
```

Open `http://127.0.0.1:8002/`, start a Quick or Standard audit, confirm the estimate, and keep the worker running until the report is complete.

The audit form has two model fields:

- `Model`: the claimed model used to select the baseline.
- `Request model`: optional model actually sent to the endpoint. Leave blank to use the claimed model.

## Substitution Experiments

Run one experiment:

```bash
uv run python manage.py run_substitution_experiment \
  --claimed-model openai/gpt-5.5 \
  --request-model z-ai/glm-5.1 \
  --base-url https://openrouter.ai/api/v1 \
  --mode standard
```

Run the planned matrix:

```bash
uv run python manage.py run_substitution_experiment \
  --matrix-file experiments/matrix.json \
  --base-url https://openrouter.ai/api/v1 \
  --mode standard
```

The command uses `OFFICIAL_BASELINE_API_KEY` from local settings or `.env` and does not print the key.

## Optional Judge

Set these in `.env` to enable LLM-as-judge for coding, reasoning, and instruction tasks:

```bash
JUDGE_BASE_URL=https://api.openai.com/v1
JUDGE_API_KEY=...
JUDGE_MODEL=gpt-4o-mini
```
