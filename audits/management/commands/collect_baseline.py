import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError

from audits.adapter import OpenAIChatAdapter, ProviderError
from audits.features import extract_behavior_features
from audits.fixtures import MVP_TEST_SET_VERSION
from audits.models import BaselineResult, BaselineSnapshot, TestCase
from audits.params import DEFAULT_CALL_PARAMS, params_hash
from audits.scoring import score_assertion


class Command(BaseCommand):
    help = "Collect a baseline snapshot from an OpenAI-compatible official endpoint."

    def add_arguments(self, parser):
        parser.add_argument("--provider", default="openai")
        parser.add_argument("--model", default=settings.OFFICIAL_BASELINE_MODEL)
        parser.add_argument("--base-url", default=settings.OFFICIAL_BASELINE_BASE_URL)
        parser.add_argument("--api-key", default=settings.OFFICIAL_BASELINE_API_KEY)
        parser.add_argument("--runs-per-case", type=int, default=5)
        parser.add_argument("--timeout", type=int, default=120)
        parser.add_argument("--max-retries", type=int, default=2)
        parser.add_argument("--retry-delay", type=float, default=2.0)
        parser.add_argument("--resume", action="store_true")
        parser.add_argument("--concurrency", type=int, default=1)

    def handle(self, *args, **options):
        api_key = options["api_key"]
        if not api_key:
            raise CommandError("Missing --api-key or OFFICIAL_BASELINE_API_KEY.")
        if options["runs_per_case"] < 1:
            raise CommandError("--runs-per-case must be at least 1.")
        snapshot = self._snapshot_for_options(options)
        try:
            adapter = OpenAIChatAdapter(options["base_url"], api_key, timeout=options["timeout"])
            call_params = dict(DEFAULT_CALL_PARAMS)
            phash = params_hash(call_params)
            test_cases = list(TestCase.objects.filter(is_active=True).order_by("id"))
            tasks = self._pending_tasks(snapshot, test_cases, options["runs_per_case"], phash)
            self.stdout.write(f"Pending baseline calls: {len(tasks)}")
            if options["concurrency"] <= 1:
                for test_case, run_index in tasks:
                    self._collect_one(
                        snapshot,
                        adapter,
                        options["model"],
                        test_case,
                        run_index,
                        call_params,
                        phash,
                        options,
                    )
                    self._write_case_progress(snapshot, test_case, phash, options["runs_per_case"])
            else:
                completed_since_progress = 0
                with ThreadPoolExecutor(max_workers=options["concurrency"]) as executor:
                    futures = {
                        executor.submit(
                            self._collect_one,
                            snapshot,
                            adapter,
                            options["model"],
                            test_case,
                            run_index,
                            call_params,
                            phash,
                            options,
                        ): test_case
                        for test_case, run_index in tasks
                    }
                    for future in as_completed(futures):
                        test_case = futures[future]
                        future.result()
                        completed_since_progress += 1
                        if completed_since_progress >= options["concurrency"]:
                            completed_since_progress = 0
                            self._write_total_progress(snapshot, phash, len(test_cases) * options["runs_per_case"])
                        self._write_case_progress(snapshot, test_case, phash, options["runs_per_case"])
            expected = len(test_cases) * options["runs_per_case"]
            actual = BaselineResult.objects.filter(snapshot=snapshot).count()
            if actual != expected:
                raise CommandError(f"Baseline incomplete: collected {actual}/{expected}.")
        except Exception as exc:
            snapshot.is_active = False
            snapshot.save(update_fields=["is_active"])
            raise CommandError(f"Baseline collection failed; snapshot {snapshot.id} left inactive. {exc}") from exc
        BaselineSnapshot.objects.filter(
            official_provider=options["provider"],
            model_id=options["model"],
            test_set_version=MVP_TEST_SET_VERSION,
            is_active=True,
        ).exclude(id=snapshot.id).update(is_active=False)
        snapshot.is_active = True
        snapshot.save(update_fields=["is_active"])
        self.stdout.write(self.style.SUCCESS(f"Created baseline snapshot {snapshot.id}."))

    def _snapshot_for_options(self, options):
        if options["resume"]:
            snapshot = (
                BaselineSnapshot.objects.filter(
                    official_provider=options["provider"],
                    model_id=options["model"],
                    test_set_version=MVP_TEST_SET_VERSION,
                    runs_per_case=options["runs_per_case"],
                    is_active=False,
                )
                .order_by("-created_at")
                .first()
            )
            if snapshot:
                self.stdout.write(f"Resuming baseline snapshot {snapshot.id}.")
                return snapshot
        return BaselineSnapshot.objects.create(
            official_provider=options["provider"],
            model_id=options["model"],
            model_version_label=f"{options['provider']} {options['model']}",
            test_set_version=MVP_TEST_SET_VERSION,
            runs_per_case=options["runs_per_case"],
            is_active=False,
        )

    def _pending_tasks(self, snapshot, test_cases, runs_per_case, phash):
        tasks = []
        existing = set(
            BaselineResult.objects.filter(snapshot=snapshot, params_hash=phash).values_list("test_case_id", "run_index")
        )
        for test_case in test_cases:
            for run_index in range(runs_per_case):
                if (test_case.id, run_index) not in existing:
                    tasks.append((test_case, run_index))
        return tasks

    def _collect_one(self, snapshot, adapter, model, test_case, run_index, call_params, phash, options):
        response = self._chat_completion_with_retry(
            adapter,
            model,
            test_case.prompt_template,
            call_params,
            max_retries=options["max_retries"],
            retry_delay=options["retry_delay"],
        )
        try:
            BaselineResult.objects.create(
                snapshot=snapshot,
                test_case=test_case,
                run_index=run_index,
                params_hash=phash,
                response_text=response.response_text,
                raw_response=response.raw_response,
                usage=response.usage,
                ttft_ms=response.ttft_ms,
                tokens_per_second=response.tokens_per_second,
                behavior_features=extract_behavior_features(response.response_text),
                score=score_assertion(response.response_text, test_case.assertion_config),
            )
        except IntegrityError:
            pass

    def _write_case_progress(self, snapshot, test_case, phash, runs_per_case):
        case_count = BaselineResult.objects.filter(snapshot=snapshot, test_case=test_case, params_hash=phash).count()
        if case_count == runs_per_case:
            self.stdout.write(f"Collected {test_case.name} {case_count}/{runs_per_case}")

    def _write_total_progress(self, snapshot, phash, expected):
        actual = BaselineResult.objects.filter(snapshot=snapshot, params_hash=phash).count()
        self.stdout.write(f"Progress {actual}/{expected}")

    def _chat_completion_with_retry(self, adapter, model, prompt, call_params, max_retries, retry_delay):
        last_exc = None
        for attempt in range(max_retries + 1):
            try:
                return adapter.chat_completion(model, prompt, call_params)
            except ProviderError as exc:
                if self._is_non_retryable_provider_error(exc):
                    raise
                last_exc = exc
                if attempt >= max_retries:
                    break
                self.stdout.write(f"Provider error on attempt {attempt + 1}; retrying.")
                time.sleep(retry_delay * (attempt + 1))
        raise last_exc

    def _is_non_retryable_provider_error(self, exc):
        message = str(exc)
        non_retryable_markers = [
            "400 Bad Request",
            "401 Unauthorized",
            "402 Payment Required",
            "403 Forbidden",
            "404 Not Found",
        ]
        return any(marker in message for marker in non_retryable_markers)
