from dataclasses import dataclass, field
from urllib.parse import urlparse


@dataclass
class AuditStartForm:
    data: dict | None = None
    cleaned_data: dict = field(default_factory=dict)
    errors: dict = field(default_factory=dict)
    non_field_errors: list[str] = field(default_factory=list)

    def __post_init__(self):
        self.data = self.data or {}

    def full_clean(self):
        self.cleaned_data = {}
        self.errors = {}
        self.non_field_errors = []

        base_url = (self.data.get("base_url") or "").strip()
        api_key = (self.data.get("api_key") or "").strip()
        model = (self.data.get("model") or "").strip()
        request_model = (self.data.get("request_model") or "").strip()
        audit_mode = (self.data.get("audit_mode") or "quick").strip()

        if not base_url:
            self.errors["base_url"] = ["This field is required."]
        elif not _is_valid_url(base_url):
            self.errors["base_url"] = ["Enter a valid URL."]
        else:
            self.cleaned_data["base_url"] = base_url

        if not api_key:
            self.errors["api_key"] = ["This field is required."]
        else:
            self.cleaned_data["api_key"] = api_key

        if not model:
            self.errors["model"] = ["This field is required."]
        else:
            self.cleaned_data["model"] = model[:128]

        if not request_model:
            self.errors["request_model"] = ["This field is required."]
        else:
            self.cleaned_data["request_model"] = request_model[:128]

        if audit_mode not in {"quick", "standard"}:
            self.errors["audit_mode"] = ["Select a valid choice."]
        else:
            self.cleaned_data["audit_mode"] = audit_mode

    def is_valid(self):
        self.full_clean()
        return not self.errors and not self.non_field_errors


def _is_valid_url(value):
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)
