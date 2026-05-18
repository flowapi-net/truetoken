from audits.baseline_store import export_snapshot_to_file
from audits.store import delete_baseline_snapshot, list_baseline_snapshots


def export_baselines(include_all=False, delete_db=False):
    exported = []
    seen_models = set()
    for snapshot in list_baseline_snapshots(active_only=not include_all):
        if snapshot.model_id in seen_models:
            continue
        seen_models.add(snapshot.model_id)
        path = export_snapshot_to_file(snapshot)
        exported.append({"model_id": snapshot.model_id, "path": str(path)})
        if delete_db:
            delete_baseline_snapshot(snapshot.id)
    return exported
