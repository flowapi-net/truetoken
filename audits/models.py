from django.db import models
from django.utils import timezone


class UserEndpoint(models.Model):
    name = models.CharField(max_length=128, default="One-time endpoint")
    session_key = models.CharField(max_length=64, db_index=True)
    base_url = models.URLField()
    api_format = models.CharField(max_length=32, default="openai")
    encrypted_api_key = models.TextField(null=True, blank=True)
    key_destroyed_at = models.DateTimeField(null=True, blank=True)
    one_time_only = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def destroy_key(self):
        self.encrypted_api_key = ""
        self.key_destroyed_at = timezone.now()
        self.save(update_fields=["encrypted_api_key", "key_destroyed_at", "updated_at"])


class BaselineSnapshot(models.Model):
    official_provider = models.CharField(max_length=64)
    model_id = models.CharField(max_length=128)
    model_version_label = models.CharField(max_length=128)
    test_set_version = models.CharField(max_length=64, default="alpha-20")
    runs_per_case = models.IntegerField(default=1)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["official_provider", "model_id", "is_active"]),
        ]

    def __str__(self):
        return f"{self.official_provider}/{self.model_id} {self.test_set_version}"


class AuditJob(models.Model):
    STATUS_PENDING = "pending"
    STATUS_ESTIMATING = "estimating"
    STATUS_AWAITING_CONFIRMATION = "awaiting_user_confirmation"
    STATUS_RUNNING = "running"
    STATUS_SCORING = "scoring"
    STATUS_COMPLETED = "completed"
    STATUS_FAILED = "failed"
    STATUS_CANCELLED = "cancelled"

    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending"),
        (STATUS_ESTIMATING, "Estimating"),
        (STATUS_AWAITING_CONFIRMATION, "Awaiting user confirmation"),
        (STATUS_RUNNING, "Running"),
        (STATUS_SCORING, "Scoring"),
        (STATUS_COMPLETED, "Completed"),
        (STATUS_FAILED, "Failed"),
        (STATUS_CANCELLED, "Cancelled"),
    ]

    VALID_TRANSITIONS = {
        STATUS_PENDING: {STATUS_ESTIMATING, STATUS_CANCELLED},
        STATUS_ESTIMATING: {STATUS_AWAITING_CONFIRMATION, STATUS_FAILED, STATUS_CANCELLED},
        STATUS_AWAITING_CONFIRMATION: {STATUS_RUNNING, STATUS_CANCELLED},
        STATUS_RUNNING: {STATUS_SCORING, STATUS_FAILED, STATUS_CANCELLED},
        STATUS_SCORING: {STATUS_COMPLETED, STATUS_FAILED},
        STATUS_COMPLETED: set(),
        STATUS_FAILED: set(),
        STATUS_CANCELLED: set(),
    }

    session_key = models.CharField(max_length=64, db_index=True)
    endpoint = models.ForeignKey(UserEndpoint, on_delete=models.SET_NULL, null=True)
    claimed_model = models.CharField(max_length=128)
    request_model = models.CharField(max_length=128, blank=True, default="")
    audit_mode = models.CharField(max_length=32, default="quick")
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default=STATUS_PENDING)
    confirmed_at = models.DateTimeField(null=True, blank=True)

    request_budget = models.IntegerField(null=True, blank=True)
    token_budget = models.IntegerField(null=True, blank=True)
    cost_budget_usd = models.DecimalField(max_digits=10, decimal_places=4, null=True, blank=True)
    estimated_cost_usd = models.DecimalField(max_digits=10, decimal_places=4, null=True, blank=True)
    actual_cost_usd = models.DecimalField(max_digits=10, decimal_places=4, null=True, blank=True)

    total_tests = models.IntegerField(default=0)
    completed_tests = models.IntegerField(default=0)
    failed_tests = models.IntegerField(default=0)

    final_score = models.FloatField(null=True, blank=True)
    capability_score = models.FloatField(null=True, blank=True)
    behavioral_score = models.FloatField(null=True, blank=True)
    long_context_score = models.FloatField(null=True, blank=True)
    json_score = models.FloatField(null=True, blank=True)
    consistency_score = models.FloatField(null=True, blank=True)
    latency_score = models.FloatField(null=True, blank=True)
    metadata_score = models.FloatField(null=True, blank=True)
    confidence = models.CharField(max_length=32, null=True, blank=True)
    risk_level = models.CharField(max_length=32, null=True, blank=True)
    suspected_risk_type = models.CharField(max_length=16, null=True, blank=True)
    baseline_snapshot = models.ForeignKey(BaselineSnapshot, on_delete=models.SET_NULL, null=True)
    baseline_metadata = models.JSONField(default=dict, blank=True)
    similarity_summary = models.JSONField(default=dict)
    judge_enabled = models.BooleanField(default=False)
    judge_unavailable = models.BooleanField(default=False)
    runs_per_case = models.IntegerField(default=1)
    test_set_version = models.CharField(max_length=64, default="mvp-48")

    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    error_message = models.TextField(null=True, blank=True)

    def transition_to(self, new_status):
        if new_status not in self.VALID_TRANSITIONS[self.status]:
            raise ValueError(f"Invalid status transition: {self.status} -> {new_status}")
        self.status = new_status
        self.save(update_fields=["status"])

    @property
    def effective_request_model(self):
        return self.request_model or self.claimed_model

    @property
    def has_baseline(self):
        return bool(self.baseline_metadata) or self.baseline_snapshot_id is not None


class TestCase(models.Model):
    name = models.CharField(max_length=128)
    category = models.CharField(max_length=64)
    prompt_template = models.TextField()
    expected_behavior = models.TextField(null=True, blank=True)
    assertion_config = models.JSONField(default=dict)
    judge_config = models.JSONField(default=dict)
    difficulty = models.IntegerField(default=1)
    discrimination_score = models.FloatField(null=True, blank=True)
    is_hidden = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    suspected_leaked = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return self.name


class BaselineResult(models.Model):
    snapshot = models.ForeignKey(BaselineSnapshot, on_delete=models.CASCADE)
    test_case = models.ForeignKey(TestCase, on_delete=models.CASCADE)
    run_index = models.IntegerField(default=0)
    params_hash = models.CharField(max_length=128)
    response_text = models.TextField()
    raw_response = models.JSONField(default=dict)
    usage = models.JSONField(default=dict)
    ttft_ms = models.IntegerField(null=True, blank=True)
    tokens_per_second = models.FloatField(null=True, blank=True)
    behavior_features = models.JSONField(default=dict)
    score = models.FloatField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("snapshot", "test_case", "run_index", "params_hash")]


class AuditResult(models.Model):
    job = models.ForeignKey(AuditJob, on_delete=models.CASCADE)
    test_case = models.ForeignKey(TestCase, on_delete=models.CASCADE)
    run_index = models.IntegerField(default=0)
    prompt_rendered = models.TextField()
    params_hash = models.CharField(max_length=128)

    response_text = models.TextField(null=True, blank=True)
    raw_response = models.JSONField(default=dict)
    usage = models.JSONField(default=dict)
    ttft_ms = models.IntegerField(null=True, blank=True)
    tokens_per_second = models.FloatField(null=True, blank=True)
    inter_token_times = models.JSONField(default=list)
    finish_reason = models.CharField(max_length=64, null=True, blank=True)
    model_returned = models.CharField(max_length=128, null=True, blank=True)

    assertion_score = models.FloatField(null=True, blank=True)
    judge_score = models.FloatField(null=True, blank=True)
    behavior_features = models.JSONField(default=dict)
    error_message = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class AuditFinding(models.Model):
    job = models.ForeignKey(AuditJob, on_delete=models.CASCADE)
    finding_type = models.CharField(max_length=64)
    severity = models.CharField(max_length=16)
    risk_type_hint = models.CharField(max_length=16, null=True, blank=True)
    description = models.TextField()
    evidence = models.JSONField(default=dict)
    confidence = models.FloatField(default=0.0)
    created_at = models.DateTimeField(auto_now_add=True)
