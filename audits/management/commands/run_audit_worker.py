import time

from django.core.management.base import BaseCommand

from audits.runner import run_next_job


class Command(BaseCommand):
    help = "Run the local database-backed audit worker."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")
        parser.add_argument("--sleep", type=float, default=2.0)

    def handle(self, *args, **options):
        while True:
            job = run_next_job()
            if job:
                self.stdout.write(self.style.SUCCESS(f"Processed audit job {job.id}"))
            elif options["once"]:
                self.stdout.write("No confirmed jobs found.")
                return
            if options["once"]:
                return
            time.sleep(options["sleep"])
