from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import joinedload

from .db import db_session
from .models import AuditFinding, AuditJob, AuditResult, BaselineResult, BaselineSnapshot, TestCase, UserEndpoint


def create_endpoint(session_key, base_url, encrypted_api_key, one_time_only=True):
    with db_session() as session:
        endpoint = UserEndpoint(
            session_key=session_key,
            base_url=base_url,
            encrypted_api_key=encrypted_api_key,
            one_time_only=one_time_only,
        )
        session.add(endpoint)
        session.flush()
        session.refresh(endpoint)
        return endpoint


def create_job(**kwargs):
    with db_session() as session:
        job = AuditJob(**kwargs)
        session.add(job)
        session.flush()
        session.refresh(job)
        return job


def save_job(job):
    with db_session() as session:
        merged = session.merge(job)
        session.flush()
        session.refresh(merged)
        return merged


def save_endpoint(endpoint):
    with db_session() as session:
        merged = session.merge(endpoint)
        session.flush()
        session.refresh(merged)
        return merged


def get_job(job_id):
    with db_session() as session:
        stmt = (
            select(AuditJob)
            .options(joinedload(AuditJob.endpoint), joinedload(AuditJob.baseline_snapshot))
            .where(AuditJob.id == job_id)
        )
        return session.execute(stmt).scalar_one_or_none()


def get_job_for_session(job_id, session_key):
    with db_session() as session:
        stmt = (
            select(AuditJob)
            .options(joinedload(AuditJob.endpoint), joinedload(AuditJob.baseline_snapshot))
            .where(AuditJob.id == job_id, AuditJob.session_key == session_key)
        )
        return session.execute(stmt).scalar_one_or_none()


def latest_job():
    with db_session() as session:
        stmt = select(AuditJob).order_by(AuditJob.id.desc())
        return session.execute(stmt).scalars().first()


def create_audit_result(**kwargs):
    with db_session() as session:
        result = AuditResult(**kwargs)
        session.add(result)
        session.flush()
        session.refresh(result)
        return result


def list_results_for_job(job_id):
    with db_session() as session:
        stmt = (
            select(AuditResult)
            .options(joinedload(AuditResult.test_case))
            .where(AuditResult.job_id == job_id)
        )
        return list(session.execute(stmt).scalars())


def count_results_for_job(job_id, test_case_id=None):
    with db_session() as session:
        stmt = select(func.count()).select_from(AuditResult).where(AuditResult.job_id == job_id)
        if test_case_id is not None:
            stmt = stmt.where(AuditResult.test_case_id == test_case_id)
        return session.execute(stmt).scalar_one()


def first_result_for_job(job_id, test_case_id=None):
    with db_session() as session:
        stmt = select(AuditResult).where(AuditResult.job_id == job_id)
        if test_case_id is not None:
            stmt = stmt.where(AuditResult.test_case_id == test_case_id)
        stmt = stmt.order_by(AuditResult.id)
        return session.execute(stmt).scalars().first()


def list_returned_models_for_job(job_id):
    with db_session() as session:
        stmt = select(AuditResult.model_returned).where(AuditResult.job_id == job_id)
        return sorted({value for value in session.execute(stmt).scalars() if value})


def list_findings_for_job(job_id):
    with db_session() as session:
        stmt = select(AuditFinding).where(AuditFinding.job_id == job_id).order_by(AuditFinding.confidence.desc(), AuditFinding.id)
        return list(session.execute(stmt).scalars())


def create_finding(**kwargs):
    with db_session() as session:
        finding = AuditFinding(**kwargs)
        session.add(finding)
        session.flush()
        session.refresh(finding)
        return finding


def finding_exists(job_id, finding_type):
    with db_session() as session:
        stmt = select(func.count()).select_from(AuditFinding).where(
            AuditFinding.job_id == job_id,
            AuditFinding.finding_type == finding_type,
        )
        return session.execute(stmt).scalar_one() > 0


def replace_non_manual_findings(job_id):
    with db_session() as session:
        manual_stmt = select(AuditFinding).where(
            AuditFinding.job_id == job_id,
            AuditFinding.finding_type.in_(["budget_limit_reached", "judge_unavailable"]),
        )
        manual = list(session.execute(manual_stmt).scalars())
        session.execute(
            delete(AuditFinding).where(
                AuditFinding.job_id == job_id,
                ~AuditFinding.finding_type.in_(["budget_limit_reached", "judge_unavailable"]),
            )
        )
        session.flush()
        return manual


def clone_manual_findings(job_id, findings):
    with db_session() as session:
        for finding in findings:
            session.add(
                AuditFinding(
                    job_id=job_id,
                    finding_type=finding.finding_type,
                    severity=finding.severity,
                    risk_type_hint=finding.risk_type_hint,
                    description=finding.description,
                    evidence=finding.evidence,
                    confidence=finding.confidence,
                )
            )


def active_test_cases():
    with db_session() as session:
        stmt = select(TestCase).where(TestCase.is_active.is_(True)).order_by(TestCase.id)
        return list(session.execute(stmt).scalars())


def active_test_case_count():
    with db_session() as session:
        stmt = select(func.count()).select_from(TestCase).where(TestCase.is_active.is_(True))
        return session.execute(stmt).scalar_one()


def upsert_test_case(name, defaults):
    with db_session() as session:
        stmt = select(TestCase).where(TestCase.name == name)
        case = session.execute(stmt).scalar_one_or_none()
        if case is None:
            case = TestCase(name=name, **defaults)
            session.add(case)
        else:
            for key, value in defaults.items():
                setattr(case, key, value)
        session.flush()
        session.refresh(case)
        return case


def deactivate_missing_test_cases(active_names):
    with db_session() as session:
        session.execute(update(TestCase).where(~TestCase.name.in_(active_names)).values(is_active=False))


def create_test_case(**kwargs):
    with db_session() as session:
        case = TestCase(**kwargs)
        session.add(case)
        session.flush()
        session.refresh(case)
        return case


def next_confirmed_job():
    with db_session() as session:
        stmt = (
            select(AuditJob)
            .options(joinedload(AuditJob.endpoint), joinedload(AuditJob.baseline_snapshot))
            .where(AuditJob.status == AuditJob.STATUS_AWAITING_CONFIRMATION, AuditJob.confirmed_at.is_not(None))
            .order_by(AuditJob.created_at)
        )
        return session.execute(stmt).scalars().first()


def create_baseline_snapshot(**kwargs):
    with db_session() as session:
        snapshot = BaselineSnapshot(**kwargs)
        session.add(snapshot)
        session.flush()
        session.refresh(snapshot)
        return snapshot


def create_baseline_result(**kwargs):
    with db_session() as session:
        result = BaselineResult(**kwargs)
        session.add(result)
        session.flush()
        session.refresh(result)
        return result


def count_baseline_snapshots():
    with db_session() as session:
        stmt = select(func.count()).select_from(BaselineSnapshot)
        return session.execute(stmt).scalar_one()


def list_baseline_snapshots(active_only=True):
    with db_session() as session:
        stmt = select(BaselineSnapshot).where(BaselineSnapshot.official_provider != "fixture")
        if active_only:
            stmt = stmt.where(BaselineSnapshot.is_active.is_(True))
        stmt = stmt.order_by(BaselineSnapshot.model_id, BaselineSnapshot.created_at.desc())
        return list(session.execute(stmt).scalars())


def delete_baseline_snapshot(snapshot_id):
    with db_session() as session:
        snapshot = session.get(BaselineSnapshot, snapshot_id)
        if snapshot is not None:
            session.delete(snapshot)


def list_baseline_results_for_snapshot(snapshot_id, test_case_id=None, params_hash=None):
    with db_session() as session:
        stmt = select(BaselineResult).options(joinedload(BaselineResult.test_case)).where(BaselineResult.snapshot_id == snapshot_id)
        if test_case_id is not None:
            stmt = stmt.where(BaselineResult.test_case_id == test_case_id)
        if params_hash is not None:
            stmt = stmt.where(BaselineResult.params_hash == params_hash)
        return list(session.execute(stmt).scalars())


def count_baseline_results_for_snapshot(snapshot_id, params_hash=None):
    with db_session() as session:
        stmt = select(func.count()).select_from(BaselineResult).where(BaselineResult.snapshot_id == snapshot_id)
        if params_hash is not None:
            stmt = stmt.where(BaselineResult.params_hash == params_hash)
        return session.execute(stmt).scalar_one()


def active_db_baseline_snapshot(model_id=None, runs_per_case=1, test_set_version=None):
    with db_session() as session:
        stmt = select(BaselineSnapshot).where(BaselineSnapshot.is_active.is_(True), BaselineSnapshot.runs_per_case >= runs_per_case)
        if model_id is not None:
            stmt = stmt.where(BaselineSnapshot.model_id == model_id)
        if test_set_version is not None:
            stmt = stmt.where(BaselineSnapshot.test_set_version == test_set_version)
        stmt = stmt.where(BaselineSnapshot.official_provider != "fixture").order_by(BaselineSnapshot.created_at.desc())
        return session.execute(stmt).scalars().first()


def list_active_db_baselines(runs_per_case=1, test_set_version=None):
    with db_session() as session:
        stmt = select(BaselineSnapshot).where(
            BaselineSnapshot.is_active.is_(True),
            BaselineSnapshot.runs_per_case >= runs_per_case,
            BaselineSnapshot.official_provider != "fixture",
        )
        if test_set_version is not None:
            stmt = stmt.where(BaselineSnapshot.test_set_version == test_set_version)
        stmt = stmt.order_by(BaselineSnapshot.model_id)
        return list(session.execute(stmt).scalars())
