from django.core.management.base import BaseCommand

from audits.baseline_store import export_snapshot_to_file
from audits.models import BaselineSnapshot


class Command(BaseCommand):
    help = "Export database baselines into per-model JSON files."

    def add_arguments(self, parser):
        parser.add_argument("--all", action="store_true", help="Export all snapshots, not only active ones.")
        parser.add_argument("--delete-db", action="store_true", help="Delete exported database snapshots after writing files.")

    def handle(self, *args, **options):
        snapshots = BaselineSnapshot.objects.exclude(official_provider="fixture").order_by("model_id", "-created_at")
        if not options["all"]:
            snapshots = snapshots.filter(is_active=True)

        seen_models = set()
        exported = 0
        for snapshot in snapshots:
            if snapshot.model_id in seen_models:
                continue
            seen_models.add(snapshot.model_id)
            path = export_snapshot_to_file(snapshot)
            exported += 1
            self.stdout.write(f"Exported {snapshot.model_id} -> {path}")
            if options["delete_db"]:
                snapshot.delete()

        self.stdout.write(self.style.SUCCESS(f"Exported {exported} baseline snapshot(s)."))
