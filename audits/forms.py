from django import forms


class AuditStartForm(forms.Form):
    base_url = forms.URLField(
        assume_scheme="https",
        initial="https://api.openai.com/v1",
        help_text="OpenAI-compatible base URL, for example https://api.example.com/v1",
    )
    api_key = forms.CharField(widget=forms.PasswordInput(render_value=False))
    model = forms.CharField(max_length=128, initial="gpt-4o-mini")
    request_model = forms.CharField(
        max_length=128,
        required=False,
        help_text="Optional. Leave blank to send the same model as the claimed baseline model.",
    )
    audit_mode = forms.ChoiceField(
        choices=[("quick", "Quick Check"), ("standard", "Standard Audit")],
        initial="quick",
    )
