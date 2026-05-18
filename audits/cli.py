import argparse
import json
import sys
import time

from audits.collectors import collect_baseline, collect_baseline_batch
from audits.db import init_db
from audits.fixtures_loader import load_alpha_fixtures
from audits.runner import run_next_job
from audits.substitution import run_substitution_experiment
from audits.exporter import export_baselines


def main(argv=None):
    parser = argparse.ArgumentParser(prog="truetoken")
    subparsers = parser.add_subparsers(dest="command", required=True)

    load_parser = subparsers.add_parser("load-alpha-fixtures")
    load_parser.set_defaults(func=cmd_load_alpha_fixtures)

    collect_parser = subparsers.add_parser("collect-baseline")
    collect_parser.add_argument("--provider", default="openai")
    collect_parser.add_argument("--model", required=True)
    collect_parser.add_argument("--base-url", required=True)
    collect_parser.add_argument("--api-key", required=True)
    collect_parser.add_argument("--runs-per-case", type=int, default=5)
    collect_parser.add_argument("--timeout", type=int, default=120)
    collect_parser.add_argument("--max-retries", type=int, default=2)
    collect_parser.add_argument("--retry-delay", type=float, default=2.0)
    collect_parser.add_argument("--resume", action="store_true")
    collect_parser.add_argument("--concurrency", type=int, default=1)
    collect_parser.set_defaults(func=cmd_collect_baseline)

    batch_parser = subparsers.add_parser("collect-baseline-batch")
    batch_parser.add_argument("--models-file", required=True)
    batch_parser.add_argument("--provider", default="openrouter")
    batch_parser.add_argument("--base-url", required=True)
    batch_parser.add_argument("--api-key", required=True)
    batch_parser.add_argument("--runs-per-case", type=int, default=5)
    batch_parser.add_argument("--timeout", type=int, default=120)
    batch_parser.add_argument("--max-retries", type=int, default=2)
    batch_parser.add_argument("--retry-delay", type=float, default=2.0)
    batch_parser.add_argument("--resume", action="store_true")
    batch_parser.add_argument("--concurrency", type=int, default=1)
    batch_parser.add_argument("--skip-existing", action="store_true", default=True)
    batch_parser.add_argument("--recollect-existing", action="store_true")
    batch_parser.set_defaults(func=cmd_collect_baseline_batch)

    worker_parser = subparsers.add_parser("run-audit-worker")
    worker_parser.add_argument("--once", action="store_true")
    worker_parser.add_argument("--sleep", type=float, default=2.0)
    worker_parser.set_defaults(func=cmd_run_audit_worker)

    export_parser = subparsers.add_parser("export-baselines")
    export_parser.add_argument("--all", action="store_true")
    export_parser.add_argument("--delete-db", action="store_true")
    export_parser.set_defaults(func=cmd_export_baselines)

    substitution_parser = subparsers.add_parser("run-substitution-experiment")
    substitution_parser.add_argument("--claimed-model")
    substitution_parser.add_argument("--request-model")
    substitution_parser.add_argument("--base-url", required=True)
    substitution_parser.add_argument("--api-key", required=True)
    substitution_parser.add_argument("--mode", default="standard", choices=["quick", "standard"])
    substitution_parser.add_argument("--matrix-file")
    substitution_parser.add_argument("--session-key", default="substitution-experiment")
    substitution_parser.set_defaults(func=cmd_run_substitution_experiment)

    args = parser.parse_args(argv)
    init_db()
    return args.func(args)


def cmd_load_alpha_fixtures(_args):
    count = load_alpha_fixtures()
    print(f"Loaded {count} MVP test cases.")
    return 0


def cmd_collect_baseline(args):
    collect_baseline(vars(args))
    return 0


def cmd_collect_baseline_batch(args):
    summary = collect_baseline_batch(vars(args))
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


def cmd_run_audit_worker(args):
    while True:
        job = run_next_job()
        if job:
            print(f"Processed audit job {job.id}")
        elif args.once:
            print("No confirmed jobs found.")
            return 0
        if args.once:
            return 0
        time.sleep(args.sleep)


def cmd_export_baselines(args):
    exported = export_baselines(include_all=args.all, delete_db=args.delete_db)
    print(json.dumps(exported, indent=2, ensure_ascii=False))
    return 0


def cmd_run_substitution_experiment(args):
    summaries = run_substitution_experiment(vars(args))
    print(json.dumps(summaries, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
