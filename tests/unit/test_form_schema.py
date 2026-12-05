import pytest
from trust.modules.forms.schema import (
    MAX_EMAIL_LENGTH,
    MAX_FIELD_OPTIONS,
    MAX_PATTERN_INPUT_LENGTH,
    MAX_PATTERN_LENGTH,
    MAX_SCHEMA_FIELDS,
    MAX_SCHEMA_SECTIONS,
    MAX_TEXT_ANSWER_LENGTH,
    evaluate_condition,
    validate_schema,
    validate_submission_answers,
)
from trust.shared.errors import ValidationFailed

SAMPLE_SCHEMA = {
    "sections": [
        {
            "key": "company",
            "title": "Company Details",
            "fields": [
                {
                    "key": "legal_name",
                    "label": "Legal name",
                    "type": "text",
                    "required": True,
                    "constraints": {"min_length": 2, "max_length": 200},
                },
                {
                    "key": "country",
                    "label": "Country",
                    "type": "select",
                    "required": True,
                    "constraints": {"options": ["IN", "US", "GB"]},
                },
                {
                    "key": "gstin",
                    "label": "GSTIN",
                    "type": "text",
                    "required": False,
                    "constraints": {"pattern": r"^[0-9A-Z]{15}$"},
                    "visible_when": {"field": "country", "op": "eq", "value": "IN"},
                    "required_when": {"field": "country", "op": "eq", "value": "IN"},
                },
                {
                    "key": "annual_revenue",
                    "label": "Annual Revenue",
                    "type": "number",
                    "required": False,
                    "constraints": {"min_value": 0},
                },
                {
                    "key": "has_iso",
                    "label": "ISO Certified?",
                    "type": "boolean",
                    "required": False,
                },
                {
                    "key": "iso_cert",
                    "label": "ISO Certificate",
                    "type": "file",
                    "required": False,
                    "visible_when": {"field": "has_iso", "op": "eq", "value": True},
                    "required_when": {"field": "has_iso", "op": "eq", "value": True},
                },
            ],
        }
    ]
}


def test_schema_validation_accepts_valid_conditional_schema() -> None:
    norm = validate_schema(SAMPLE_SCHEMA)
    assert len(norm["sections"][0]["fields"]) == 6


def test_schema_rejects_self_reference_and_cycles() -> None:
    self_ref = {
        "sections": [
            {
                "key": "s1",
                "title": "S1",
                "fields": [
                    {
                        "key": "a",
                        "label": "A",
                        "type": "text",
                        "visible_when": {"field": "a", "op": "is_set"},
                    }
                ],
            }
        ]
    }
    with pytest.raises(ValidationFailed, match="cannot reference itself"):
        validate_schema(self_ref)

    cycle = {
        "sections": [
            {
                "key": "s1",
                "title": "S1",
                "fields": [
                    {
                        "key": "a",
                        "label": "A",
                        "type": "text",
                        "visible_when": {"field": "b", "op": "is_set"},
                    },
                    {
                        "key": "b",
                        "label": "B",
                        "type": "text",
                        "visible_when": {"field": "a", "op": "is_set"},
                    },
                ],
            }
        ]
    }
    with pytest.raises(ValidationFailed, match="cycle"):
        validate_schema(cycle)


def test_schema_rejects_unknown_fields_operators_and_adversarial_code() -> None:
    bad_op = {
        "sections": [
            {
                "key": "s1",
                "title": "S1",
                "fields": [
                    {"key": "a", "label": "A", "type": "text"},
                    {
                        "key": "b",
                        "label": "B",
                        "type": "text",
                        "visible_when": {"field": "a", "op": "eval"},
                    },
                ],
            }
        ]
    }
    with pytest.raises(ValidationFailed, match="unsupported operator"):
        validate_schema(bad_op)

    unknown_ref = {
        "sections": [
            {
                "key": "s1",
                "title": "S1",
                "fields": [
                    {
                        "key": "a",
                        "label": "A",
                        "type": "text",
                        "visible_when": {"field": "nonexistent", "op": "is_set"},
                    }
                ],
            }
        ]
    }
    with pytest.raises(ValidationFailed, match="unknown field"):
        validate_schema(unknown_ref)

    deep_ast: dict[str, object] = {"field": "a", "op": "is_set"}
    for _ in range(10):
        deep_ast = {"all": [deep_ast]}
    too_deep = {
        "sections": [
            {
                "key": "s1",
                "title": "S1",
                "fields": [
                    {"key": "a", "label": "A", "type": "text"},
                    {"key": "b", "label": "B", "type": "text", "visible_when": deep_ast},
                ],
            }
        ]
    }
    with pytest.raises(ValidationFailed, match="nesting depth"):
        validate_schema(too_deep)


def test_submission_validation_handles_conditional_required_and_structured_errors() -> None:
    schema = validate_schema(SAMPLE_SCHEMA)

    # US vendor does not need GSTIN; IN vendor requires valid 15-char GSTIN.
    ok_us = validate_submission_answers(
        schema, {"legal_name": "Acme Inc", "country": "US", "annual_revenue": 1000}
    )
    assert ok_us == {"legal_name": "Acme Inc", "country": "US", "annual_revenue": 1000}

    with pytest.raises(ValidationFailed) as exc_in:
        validate_submission_answers(schema, {"legal_name": "Globex", "country": "IN"})
    assert exc_in.value.extra["errors"] == [{"field": "gstin", "message": "this field is required"}]

    ok_in = validate_submission_answers(
        schema,
        {
            "legal_name": "Globex",
            "country": "IN",
            "gstin": "29ABCDE1234F1Z5",
            "has_iso": True,
        },
        attached_fields={"iso_cert"},
    )
    assert ok_in["gstin"] == "29ABCDE1234F1Z5"

    # Rejects unknown keys, bool as number, and bad pattern.
    with pytest.raises(ValidationFailed) as exc_bad:
        validate_submission_answers(
            schema,
            {
                "legal_name": "X",
                "country": "IN",
                "gstin": "bad",
                "annual_revenue": True,
                "injected_extra": "1",
            },
        )
    err_fields = {e["field"] for e in exc_bad.value.extra["errors"]}
    assert err_fields == {"legal_name", "gstin", "annual_revenue", "injected_extra"}


def test_condition_evaluator_supports_logical_combinators() -> None:
    cond = {
        "any": [
            {
                "all": [
                    {"field": "country", "op": "eq", "value": "IN"},
                    {"field": "a", "op": "is_set"},
                ]
            },
            {"field": "tags", "op": "contains", "value": "urgent"},
        ]
    }
    assert evaluate_condition(cond, {"country": "IN", "a": "ok"}) is True
    assert evaluate_condition(cond, {"country": "US", "tags": ["urgent"]}) is True
    assert evaluate_condition(cond, {"country": "US", "tags": []}) is False


def _single_field_schema(ftype: str, constraints: dict | None = None) -> dict:
    return {
        "sections": [
            {
                "key": "s1",
                "title": "S1",
                "fields": [
                    {
                        "key": "f1",
                        "label": "F1",
                        "type": ftype,
                        "required": False,
                        "constraints": constraints or {},
                    }
                ],
            }
        ]
    }


def test_schema_enforces_section_field_and_option_limits() -> None:
    ok_sections = {
        "sections": [
            {
                "key": f"s_{i}",
                "title": f"Section {i}",
                "fields": [{"key": f"f_{i}", "label": f"Field {i}", "type": "text"}],
            }
            for i in range(MAX_SCHEMA_SECTIONS)
        ]
    }
    assert len(validate_schema(ok_sections)["sections"]) == MAX_SCHEMA_SECTIONS

    too_many_sections = {
        "sections": ok_sections["sections"]
        + [
            {
                "key": "s_extra",
                "title": "Extra",
                "fields": [{"key": "f_extra", "label": "Extra", "type": "text"}],
            }
        ]
    }
    with pytest.raises(ValidationFailed, match="sections"):
        validate_schema(too_many_sections)

    ok_fields = {
        "sections": [
            {
                "key": "s1",
                "title": "S1",
                "fields": [
                    {"key": f"f_{i}", "label": f"Field {i}", "type": "text"}
                    for i in range(MAX_SCHEMA_FIELDS)
                ],
            }
        ]
    }
    assert len(validate_schema(ok_fields)["sections"][0]["fields"]) == MAX_SCHEMA_FIELDS

    too_many_fields = {
        "sections": [
            {
                "key": "s1",
                "title": "S1",
                "fields": ok_fields["sections"][0]["fields"]
                + [{"key": "f_extra", "label": "Extra", "type": "text"}],
            }
        ]
    }
    with pytest.raises(ValidationFailed, match="fields"):
        validate_schema(too_many_fields)

    ok_opts = [f"opt_{i}" for i in range(MAX_FIELD_OPTIONS)]
    assert (
        len(
            validate_schema(_single_field_schema("select", {"options": ok_opts}))["sections"][0][
                "fields"
            ][0]["constraints"]["options"]
        )
        == MAX_FIELD_OPTIONS
    )
    for ftype in ("select", "multiselect"):
        with pytest.raises(ValidationFailed, match="options"):
            validate_schema(
                _single_field_schema(ftype, {"options": ok_opts + ["opt_extra"]})
            )


@pytest.mark.parametrize(
    "pat",
    [
        r"^[A-Z]{2,5}-\d{4}$",
        r"^(US|EU|APAC)-\d{3,6}$",
        r"^[0-9]{4}(-[0-9]{2}){2}$",
        r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$",
        r"^a" + ("b" * (MAX_PATTERN_LENGTH - 2)),
    ],
)
def test_schema_accepts_safe_regex_patterns(pat: str) -> None:
    norm = validate_schema(_single_field_schema("text", {"pattern": pat}))
    assert norm["sections"][0]["fields"][0]["constraints"]["pattern"] == pat


@pytest.mark.parametrize(
    "pat",
    [
        r"^(a+)+$",
        r"^(a*)*$",
        r"^((ab)+)+$",
        r"^(a|ab)+$",
        r"^(a)\1$",
        r"^(?=a)a+$",
        r"^a++$",
        r"^a{1001}$",
        "a" * (MAX_PATTERN_LENGTH + 1),
    ],
)
def test_schema_rejects_unsafe_or_oversized_regex_patterns(pat: str) -> None:
    with pytest.raises(ValidationFailed):
        validate_schema(_single_field_schema("text", {"pattern": pat}))


def test_answers_enforce_default_text_pattern_and_email_length_bounds() -> None:
    text_schema = validate_schema(_single_field_schema("textarea"))
    ok_text = "x" * MAX_TEXT_ANSWER_LENGTH
    assert validate_submission_answers(text_schema, {"f1": ok_text})["f1"] == ok_text
    with pytest.raises(ValidationFailed) as exc_text:
        validate_submission_answers(text_schema, {"f1": "x" * (MAX_TEXT_ANSWER_LENGTH + 1)})
    assert exc_text.value.extra["errors"] == [
        {"field": "f1", "message": f"must be at most {MAX_TEXT_ANSWER_LENGTH} characters"}
    ]

    pat_schema = validate_schema(_single_field_schema("text", {"pattern": r"^[a-z]+$"}))
    ok_pat = "a" * MAX_PATTERN_INPUT_LENGTH
    assert validate_submission_answers(pat_schema, {"f1": ok_pat})["f1"] == ok_pat
    with pytest.raises(ValidationFailed) as exc_pat:
        validate_submission_answers(pat_schema, {"f1": "a" * (MAX_PATTERN_INPUT_LENGTH + 1)})
    assert exc_pat.value.extra["errors"] == [
        {"field": "f1", "message": f"must be at most {MAX_PATTERN_INPUT_LENGTH} characters"}
    ]

    email_schema = validate_schema(_single_field_schema("email"))
    long_local = "a" * (MAX_EMAIL_LENGTH - len("@example.com") + 1)
    with pytest.raises(ValidationFailed) as exc_email:
        validate_submission_answers(email_schema, {"f1": f"{long_local}@example.com"})
    assert exc_email.value.extra["errors"] == [
        {"field": "f1", "message": "must be a valid email address"}
    ]
