import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from audits.crypto import encrypt_api_key
from audits.models import AuditFinding, AuditJob, AuditResult, UserEndpoint
from audits.runner import estimate_job, run_job


class Command(BaseCommand):
    help = "Run one or more model substitution audit experiments."

    def add_arguments(self, parser):
        parser.add_argument("--claimed-model")
        parser.add_argument("--request-model")
        parser.add_argument("--base-url", default=settings.OFFICIAL_BASELINE_BASE_URL)
        parser.add_argument("--api-key", default=settings.OFFICIAL_BASELINE_API_KEY)
        parser.add_argument("--mode", default="standard", choices=["quick", "standard"])
        parser.add_argument("--matrix-file")
        parser.add_argument("--session-key", default="substitution-experiment")

    def handle(self, *args, **options):
        api_key = options["api_key"]
        if not api_key:
            raise CommandError("Missing --api-key or OFFICIAL_BASELINE_API_KEY.")

        experiments = self.load_experiments(options)
        summaries = []
        for experiment in experiments:
            try:
                summaries.append(self.run_experiment(experiment, options))
            except Exception as exc:
                self.stderr.write(self.style.ERROR(f"FAILED {experiment.get('name') or experiment.get('claimed_model')}: {exc}"))
                summaries.append(
                    {
                        "name": experiment.get("name", ""),
                        "claimed_model": experiment.get("claimed_model", ""),
                        "request_model": experiment.get("request_model", ""),
                        "status": "failed",
                        "error": str(exc),
                    }
                )
        self.stdout.write(json.dumps(summaries, indent=2, ensure_ascii=False))

    def load_experiments(self, options):
        if options["matrix_file"]:
            path = Path(options["matrix_file"])
            data = json.loads(path.read_text())
            if not isinstance(data, list):
                raise CommandError("--matrix-file must contain a JSON list.")
            return data
        if not options["claimed_model"]:
            raise CommandError("Provide --claimed-model or --matrix-file.")
        return [
            {
                "name": f"{options['claimed_model']} vs {options['request_model'] or options['claimed_model']}",
                "claimed_model": options["claimed_model"],
                "request_model": options["request_model"] or options["claimed_model"],
            }
        ]

    def run_experiment(self, experiment, options):
        claimed_model = experiment["claimed_model"]
        request_model = experiment.get("request_model") or claimed_model
        endpoint = UserEndpoint.objects.create(
            session_key=options["session_key"],
            base_url=options["base_url"],
            encrypted_api_key=encrypt_api_key(options["api_key"]),
        )
        job = AuditJob.objects.create(
            session_key=options["session_key"],
            endpoint=endpoint,
            claimed_model=claimed_model,
            request_model=request_model,
            audit_mode=options["mode"],
            status=AuditJob.STATUS_PENDING,
        )
        estimate_job(job)
        job.refresh_from_db()
        if not job.baseline_snapshot:
            raise CommandError(job.error_message)
        job.status = AuditJob.STATUS_RUNNING
        job.confirmed_at = timezone.now()
        job.save(update_fields=["status", "confirmed_at"])
        run_job(job.id)
        job.refresh_from_db()
        findings = list(
            AuditFinding.objects.filter(job=job)
            .order_by("-confidence")
            .values("finding_type", "severity", "risk_type_hint", "evidence")[:5]
        )
        returned_models = sorted(
            {
                model
                for model in AuditResult.objects.filter(job=job).values_list("model_returned", flat=True)
                if model
            }
        )
        summary = {
            "name": experiment.get("name", ""),
            "job_id": job.id,
            "status": job.status,
            "claimed_model": job.claimed_model,
            "request_model": job.effective_request_model,
            "returned_models": returned_models,
            "score": job.final_score,
            "risk": job.risk_level,
            "risk_type": job.suspected_risk_type,
            "dimensions": {
                "capability": job.capability_score,
                "behavioral": job.behavioral_score,
                "long_context": job.long_context_score,
                "json": job.json_score,
                "consistency": job.consistency_score,
                "latency": job.latency_score,
                "metadata": job.metadata_score,
            },
            "nearest_candidate": (job.similarity_summary or {}).get("nearest_model"),
            "nearest_gap": (job.similarity_summary or {}).get("nearest_gap"),
            "findings": findings,
        }
        self.stdout.write(
            self.style.SUCCESS(
                f"DONE {summary['name'] or summary['claimed_model']} job={job.id} score={job.final_score} risk={job.risk_level}"
            )
        )
        return summary
