from django.core.management.base import BaseCommand

from audits.fixtures import MVP_TEST_CASES, MVP_TEST_SET_VERSION
from audits.models import BaselineSnapshot, TestCase


class Command(BaseCommand):
    help = "Load the 48-case MVP audit test set. This does not create a formal baseline."

    def handle(self, *args, **options):
        active_names = {case[0] for case in MVP_TEST_CASES}
        TestCase.objects.exclude(name__in=active_names).update(is_active=False)
        BaselineSnapshot.objects.filter(official_provider="fixture").update(is_active=False)
        for name, category, prompt, assertion_config, judge_config in MVP_TEST_CASES:
            TestCase.objects.update_or_create(
                name=name,
                defaults={
                    "category": category,
                    "prompt_template": prompt,
                    "assertion_config": assertion_config,
                    "judge_config": judge_config,
                    "is_hidden": True,
                    "is_active": True,
                },
            )
        self.stdout.write(self.style.SUCCESS(f"Loaded {len(MVP_TEST_CASES)} {MVP_TEST_SET_VERSION} test cases."))
