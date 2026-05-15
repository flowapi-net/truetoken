import json
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from audits.fixtures import MVP_TEST_SET_VERSION
from audits.models import BaselineResult, BaselineSnapshot


class Command(BaseCommand):
    help = "Collect standard baselines for multiple models from an OpenAI-compatible endpoint."

    def add_arguments(self, parser):
        parser.add_argument("--models-file", required=True)
        parser.add_argument("--provider", default="openrouter")
        parser.add_argument("--base-url", default=settings.OFFICIAL_BASELINE_BASE_URL)
        parser.add_argument("--api-key", default=settings.OFFICIAL_BASELINE_API_KEY)
        parser.add_argument("--runs-per-case", type=int, default=5)
        parser.add_argument("--timeout", type=int, default=120)
        parser.add_argument("--max-retries", type=int, default=2)
        parser.add_argument("--retry-delay", type=float, default=2.0)
        parser.add_argument("--resume", action="store_true")
        parser.add_argument("--concurrency", type=int, default=1)
        parser.add_argument("--skip-existing", action="store_true", default=True)
        parser.add_argument("--recollect-existing", action="store_true")

    def handle(self, *args, **options):
        api_key = options["api_key"]
        if not api_key:
            raise CommandError("Missing --api-key or OFFICIAL_BASELINE_API_KEY.")
        models = self._load_models(options["models_file"])
        if options["recollect_existing"]:
            options["skip_existing"] = False

        successes = []
        failures = []
        for model_id in models:
            if options["skip_existing"] and self._has_active_baseline(model_id, options["runs_per_case"]):
                self.stdout.write(f"SKIP {model_id}: active baseline already exists.")
                continue
            self.stdout.write(self.style.NOTICE(f"Collecting {model_id} ({options['runs_per_case']} runs/case)..."))
            try:
                call_command(
                    "collect_baseline",
                    provider=options["provider"],
                    model=model_id,
                    base_url=options["base_url"],
                    api_key=api_key,
                    runs_per_case=options["runs_per_case"],
                    timeout=options["timeout"],
                    max_retries=options["max_retries"],
                    retry_delay=options["retry_delay"],
                    resume=options["resume"],
                    concurrency=options["concurrency"],
                )
                successes.append(model_id)
            except Exception as exc:
                failures.append({"model": model_id, "error": str(exc)})
                self.stderr.write(self.style.ERROR(f"FAILED {model_id}: {exc}"))

        self.stdout.write(self.style.SUCCESS(f"Baseline batch complete. successes={len(successes)} failures={len(failures)}"))
        if successes:
            self.stdout.write("SUCCESS_MODELS")
            for model_id in successes:
                self.stdout.write(model_id)
        if failures:
            self.stdout.write("FAILED_MODELS")
            for failure in failures:
                self.stdout.write(f"{failure['model']}: {failure['error']}")

    def _load_models(self, models_file):
        path = Path(models_file)
        with path.open() as file:
            payload = json.load(file)
        if not isinstance(payload, list):
            raise CommandError("--models-file must contain a JSON list.")
        models = []
        for item in payload:
            if isinstance(item, str):
                models.append(item)
            elif isinstance(item, dict) and item.get("model"):
                models.append(item["model"])
            elif isinstance(item, dict) and item.get("model_id"):
                models.append(item["model_id"])
        seen = set()
        deduped = []
        for model_id in models:
            if model_id not in seen:
                seen.add(model_id)
                deduped.append(model_id)
        if not deduped:
            raise CommandError("--models-file did not contain any model ids.")
        return deduped

    def _has_active_baseline(self, model_id, runs_per_case):
        snapshot = (
            BaselineSnapshot.objects.filter(
                model_id=model_id,
                test_set_version=MVP_TEST_SET_VERSION,
                runs_per_case__gte=runs_per_case,
                is_active=True,
            )
            .exclude(official_provider="fixture")
            .order_by("-created_at")
            .first()
        )
        if not snapshot:
            return False
        return BaselineResult.objects.filter(snapshot=snapshot).count() >= 48 * runs_per_case
