from audits.fixtures import MVP_TEST_CASES
from audits.store import deactivate_missing_test_cases, upsert_test_case


def load_alpha_fixtures():
    active_names = {case[0] for case in MVP_TEST_CASES}
    deactivate_missing_test_cases(active_names)
    for name, category, prompt, assertion_config, judge_config in MVP_TEST_CASES:
        upsert_test_case(
            name,
            {
                "category": category,
                "prompt_template": prompt,
                "assertion_config": assertion_config,
                "judge_config": judge_config,
                "is_hidden": True,
                "is_active": True,
            },
        )
    return len(MVP_TEST_CASES)
