"""Form schema validation, safe conditional-logic AST, and server-side answer validation.

Conditional logic uses a strictly bounded JSON AST (`all` / `any` / leaf `{field, op, value}`).
No JavaScript, Python expressions, `eval`, or dynamic code execution is ever permitted.
"""

from __future__ import annotations

import ast
import re
from datetime import date, datetime, time
from typing import Any

from trust.shared.errors import ValidationFailed

FIELD_TYPES = frozenset(
    {
        "text",
        "textarea",
        "number",
        "date",
        "time",
        "datetime",
        "boolean",
        "select",
        "radio",
        "multiselect",
        "email",
        "phone",
        "url",
        "address",
        "rating",
        "signature",
        "file",
        "heading",
        "divider",
        "page_break",
        "formula",
        "office_use",
    }
)
LAYOUT_ONLY_FIELD_TYPES = frozenset({"heading", "divider", "page_break"})
_PHONE_RE = re.compile(r"^\+?[0-9\s\-().]{7,20}$")
_URL_RE = re.compile(r"^https?://[^\s/$.?#].[^\s]*$", re.IGNORECASE)
CONDITION_OPS = frozenset({"eq", "neq", "in", "not_in", "contains", "is_set", "is_empty"})
_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_MAX_CONDITION_DEPTH = 6
MAX_SCHEMA_SECTIONS = 20
MAX_SCHEMA_FIELDS = 100
MAX_FIELD_OPTIONS = 100
MAX_PATTERN_LENGTH = 200
MAX_TEXT_ANSWER_LENGTH = 10_000
MAX_PATTERN_INPUT_LENGTH = 1_000
MAX_EMAIL_LENGTH = 320
_MAX_QUANTIFIER_REPEAT = 1_000
_BRACE_QUANT_RE = re.compile(r"^\{(\d+)(?:,(\d*))?\}")


def _validate_safe_regex(pat: str, key: str) -> None:
    """Enforce a conservative ReDoS-safe regex subset for field patterns."""
    if len(pat) > MAX_PATTERN_LENGTH:
        raise ValidationFailed(
            f"pattern for '{key}' exceeds maximum length of {MAX_PATTERN_LENGTH} characters"
        )
    try:
        re.compile(pat)
    except re.error as exc:
        raise ValidationFailed(f"invalid regex pattern for '{key}': {exc}") from exc

    # Track per-group state: [has_quantifier, has_alternation, has_inner_group]
    group_stack: list[list[bool]] = []
    in_char_class = False
    i = 0
    n = len(pat)
    last_atom_quantified = False

    def mark_quantifier() -> None:
        if group_stack:
            group_stack[-1][0] = True

    while i < n:
        ch = pat[i]
        if ch == "\\":
            if i + 1 >= n:
                raise ValidationFailed(f"invalid regex pattern for '{key}': trailing escape")
            nxt = pat[i + 1]
            if not in_char_class and nxt.isdigit() and nxt != "0":
                raise ValidationFailed(
                    f"pattern for '{key}' uses unsupported backreference '\\{nxt}'"
                )
            last_atom_quantified = False
            i += 2
            continue

        if in_char_class:
            if ch == "]":
                in_char_class = False
                last_atom_quantified = False
            i += 1
            continue

        if ch == "[":
            in_char_class = True
            last_atom_quantified = False
            i += 1
            if i < n and pat[i] == "^":
                i += 1
            if i < n and pat[i] == "]":
                i += 1
            continue

        if ch == "(":
            if pat[i : i + 2] == "(?" and pat[i : i + 3] != "(?:":
                raise ValidationFailed(
                    f"pattern for '{key}' uses unsupported regex group extension"
                )
            if group_stack:
                group_stack[-1][2] = True
            group_stack.append([False, False, False])
            last_atom_quantified = False
            i += 3 if pat[i : i + 3] == "(?:" else 1
            continue

        if ch == ")":
            if not group_stack:
                raise ValidationFailed(f"invalid regex pattern for '{key}': unmatched ')'")
            has_q, has_alt, has_inner = group_stack.pop()
            # Check if this group is followed by a variable-length quantifier.
            j = i + 1
            group_quantified = False
            if j < n and pat[j] in ("*", "+", "?"):
                group_quantified = True
            elif j < n and pat[j] == "{":
                bm = _BRACE_QUANT_RE.match(pat[j:])
                if bm:
                    b_low = int(bm.group(1))
                    b_high_s = bm.group(2)
                    b_high = b_low if b_high_s is None else (int(b_high_s) if b_high_s else None)
                    if b_high is None or b_high != b_low:
                        group_quantified = True
            if group_quantified and (has_q or has_alt or has_inner):
                raise ValidationFailed(
                    f"pattern for '{key}' cannot apply a quantifier to a group containing quantifiers, alternations, or nested groups"
                )
            last_atom_quantified = False
            i += 1
            continue

        if ch == "|":
            if group_stack:
                group_stack[-1][1] = True
            last_atom_quantified = False
            i += 1
            continue

        if ch in ("*", "+", "?"):
            if last_atom_quantified:
                if ch == "?":
                    # Single lazy modifier (e.g. *?, +?) is permitted; disallow further chaining.
                    i += 1
                    continue
                raise ValidationFailed(
                    f"pattern for '{key}' uses unsupported consecutive quantifiers"
                )
            mark_quantifier()
            last_atom_quantified = True
            i += 1
            continue

        if ch == "{":
            m = _BRACE_QUANT_RE.match(pat[i:])
            if m:
                if last_atom_quantified:
                    raise ValidationFailed(
                        f"pattern for '{key}' uses unsupported consecutive quantifiers"
                    )
                low = int(m.group(1))
                high_s = m.group(2)
                high = low if high_s is None else (int(high_s) if high_s else None)
                if low > _MAX_QUANTIFIER_REPEAT or (
                    high is not None and high > _MAX_QUANTIFIER_REPEAT
                ):
                    raise ValidationFailed(
                        f"pattern for '{key}' quantifier repeat exceeds {_MAX_QUANTIFIER_REPEAT}"
                    )
                if high is None or high != low:
                    mark_quantifier()
                last_atom_quantified = True
                i += m.end()
                continue

        last_atom_quantified = False
        i += 1


def _extract_condition_refs(
    node: Any,
    all_fields: set[str],
    *,
    path: str,
    depth: int = 0,
) -> set[str]:
    if depth > _MAX_CONDITION_DEPTH:
        raise ValidationFailed(f"conditional rule at {path} exceeds max nesting depth")
    if not isinstance(node, dict):
        raise ValidationFailed(f"conditional rule at {path} must be an object")

    if "all" in node or "any" in node:
        if set(node) - {"all", "any"} or len(node) != 1:
            raise ValidationFailed(f"logical condition at {path} must contain only 'all' or 'any'")
        key = "all" if "all" in node else "any"
        children = node[key]
        if not isinstance(children, list) or not children:
            raise ValidationFailed(f"'{key}' at {path} must be a non-empty list")
        refs: set[str] = set()
        for idx, child in enumerate(children):
            refs |= _extract_condition_refs(
                child, all_fields, path=f"{path}.{key}[{idx}]", depth=depth + 1
            )
        return refs

    allowed_leaf = {"field", "op", "value"}
    if not set(node) <= allowed_leaf or "field" not in node or "op" not in node:
        raise ValidationFailed(f"condition leaf at {path} must specify 'field' and 'op'")
    target = node["field"]
    op = node["op"]
    if not isinstance(target, str) or target not in all_fields:
        raise ValidationFailed(f"condition at {path} references unknown field '{target}'")
    if not isinstance(op, str) or op not in CONDITION_OPS:
        raise ValidationFailed(f"condition at {path} has unsupported operator '{op}'")
    if op in ("is_set", "is_empty"):
        if "value" in node and node["value"] is not None:
            raise ValidationFailed(f"operator '{op}' at {path} must not take a value")
    else:
        if "value" not in node:
            raise ValidationFailed(f"operator '{op}' at {path} requires a 'value'")
        if op in ("in", "not_in") and not isinstance(node["value"], list):
            raise ValidationFailed(f"operator '{op}' at {path} requires a list 'value'")
    return {target}


def _detect_cycles(deps: dict[str, set[str]]) -> None:
    state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=visited

    def visit(node: str) -> None:
        st = state.get(node, 0)
        if st == 1:
            raise ValidationFailed(f"conditional dependency cycle involving field '{node}'")
        if st == 2:
            return
        state[node] = 1
        for dep in deps.get(node, ()):
            if dep == node:
                raise ValidationFailed(f"field '{node}' cannot reference itself in a condition")
            visit(dep)
        state[node] = 2

    for field_key in deps:
        if state.get(field_key, 0) == 0:
            visit(field_key)


def _validate_constraints(ftype: str, constraints: Any, key: str) -> dict[str, Any]:
    if constraints is None:
        constraints = {}
    if not isinstance(constraints, dict):
        raise ValidationFailed(f"constraints for '{key}' must be an object")
    if ftype in ("select", "multiselect", "radio"):
        opts = constraints.get("options")
        if (
            not isinstance(opts, list)
            or not opts
            or not all(isinstance(o, str) and o.strip() for o in opts)
        ):
            raise ValidationFailed(
                f"field '{key}' ({ftype}) requires a non-empty string options list"
            )
        if len(opts) > MAX_FIELD_OPTIONS:
            raise ValidationFailed(
                f"field '{key}' ({ftype}) cannot exceed {MAX_FIELD_OPTIONS} options"
            )
    if ftype in ("text", "textarea", "office_use"):
        if "pattern" in constraints and constraints["pattern"] is not None:
            pat = constraints["pattern"]
            if not isinstance(pat, str):
                raise ValidationFailed(f"pattern for '{key}' must be a string")
            _validate_safe_regex(pat, key)
        min_l = constraints.get("min_length")
        max_l = constraints.get("max_length")
        if min_l is not None and (
            not isinstance(min_l, int) or isinstance(min_l, bool) or min_l < 0
        ):
            raise ValidationFailed(f"min_length for '{key}' must be a non-negative integer")
        if max_l is not None and (
            not isinstance(max_l, int) or isinstance(max_l, bool) or max_l < 1
        ):
            raise ValidationFailed(f"max_length for '{key}' must be a positive integer")
        if max_l is not None and max_l > MAX_TEXT_ANSWER_LENGTH:
            raise ValidationFailed(f"max_length for '{key}' cannot exceed {MAX_TEXT_ANSWER_LENGTH}")
        if min_l is not None and max_l is not None and min_l > max_l:
            raise ValidationFailed(f"min_length cannot exceed max_length for '{key}'")
    if ftype == "number":
        min_v = constraints.get("min_value")
        max_v = constraints.get("max_value")
        if min_v is not None and (not isinstance(min_v, (int, float)) or isinstance(min_v, bool)):
            raise ValidationFailed(f"min_value for '{key}' must be numeric")
        if max_v is not None and (not isinstance(max_v, (int, float)) or isinstance(max_v, bool)):
            raise ValidationFailed(f"max_value for '{key}' must be numeric")
        if min_v is not None and max_v is not None and min_v > max_v:
            raise ValidationFailed(f"min_value cannot exceed max_value for '{key}'")
    if ftype == "rating":
        max_r = constraints.get("max_rating", 5)
        if not isinstance(max_r, int) or isinstance(max_r, bool) or max_r < 2 or max_r > 10:
            raise ValidationFailed(f"max_rating for '{key}' must be an integer between 2 and 10")
    return dict(constraints)


def validate_schema(raw: Any) -> dict[str, Any]:
    """Validate and normalize a form schema definition before saving or publishing."""
    if not isinstance(raw, dict):
        raise ValidationFailed("form schema must be an object")
    sections = raw.get("sections")
    if not isinstance(sections, list) or not sections:
        raise ValidationFailed("schema must contain at least one section")
    if len(sections) > MAX_SCHEMA_SECTIONS:
        raise ValidationFailed(f"schema cannot exceed {MAX_SCHEMA_SECTIONS} sections")

    seen_sections: set[str] = set()
    field_keys: set[str] = set()
    normalized_sections: list[dict[str, Any]] = []
    total_fields = 0

    # Pass 1: validate structure, keys, types, and constraints; collect all field keys.
    for s_idx, sec in enumerate(sections):
        if not isinstance(sec, dict):
            raise ValidationFailed(f"section[{s_idx}] must be an object")
        s_key = sec.get("key")
        s_title = sec.get("title")
        if not isinstance(s_key, str) or not _KEY_RE.match(s_key):
            raise ValidationFailed(f"invalid section key '{s_key}'")
        if s_key in seen_sections:
            raise ValidationFailed(f"duplicate section key '{s_key}'")
        seen_sections.add(s_key)
        if not isinstance(s_title, str) or not s_title.strip():
            raise ValidationFailed(f"section '{s_key}' requires a non-empty title")
        fields = sec.get("fields")
        if not isinstance(fields, list) or not fields:
            raise ValidationFailed(f"section '{s_key}' must contain at least one field")
        total_fields += len(fields)
        if total_fields > MAX_SCHEMA_FIELDS:
            raise ValidationFailed(f"schema cannot exceed {MAX_SCHEMA_FIELDS} fields")

        norm_fields: list[dict[str, Any]] = []
        for f_idx, fld in enumerate(fields):
            if not isinstance(fld, dict):
                raise ValidationFailed(f"field[{f_idx}] in section '{s_key}' must be an object")
            f_key = fld.get("key")
            f_label = fld.get("label")
            f_type = fld.get("type")
            if not isinstance(f_key, str) or not _KEY_RE.match(f_key):
                raise ValidationFailed(f"invalid field key '{f_key}'")
            if f_key in field_keys:
                raise ValidationFailed(f"duplicate field key '{f_key}'")
            field_keys.add(f_key)
            if not isinstance(f_label, str) or not f_label.strip():
                raise ValidationFailed(f"field '{f_key}' requires a non-empty label")
            if not isinstance(f_type, str) or f_type not in FIELD_TYPES:
                raise ValidationFailed(f"field '{f_key}' has unsupported type '{f_type}'")
            constraints = _validate_constraints(f_type, fld.get("constraints"), f_key)
            norm_fld: dict[str, Any] = {
                "key": f_key,
                "label": f_label.strip(),
                "type": f_type,
                "required": bool(fld.get("required", False)),
                "sensitive": bool(fld.get("sensitive", False)),
                "constraints": constraints,
            }
            if fld.get("help_text"):
                norm_fld["help_text"] = str(fld["help_text"])[:300]
            if fld.get("placeholder"):
                norm_fld["placeholder"] = str(fld["placeholder"])[:200]
            if fld.get("alias"):
                norm_fld["alias"] = str(fld["alias"])[:80]
            if "default_value" in fld and fld["default_value"] is not None:
                norm_fld["default_value"] = fld["default_value"]
            if fld.get("custom_error"):
                norm_fld["custom_error"] = str(fld["custom_error"])[:200]
            if fld.get("formula_expr"):
                norm_fld["formula_expr"] = str(fld["formula_expr"])[:200]
            if fld.get("visible_when") is not None:
                norm_fld["visible_when"] = fld["visible_when"]
            if fld.get("required_when") is not None:
                norm_fld["required_when"] = fld["required_when"]
            if isinstance(fld.get("quiz"), dict):
                norm_fld["quiz"] = dict(fld["quiz"])
            norm_fields.append(norm_fld)

        sec_out: dict[str, Any] = {
            "key": s_key,
            "title": s_title.strip(),
            "fields": norm_fields,
        }
        if "page_no" in sec and isinstance(sec["page_no"], int) and sec["page_no"] >= 1:
            sec_out["page_no"] = sec["page_no"]
        normalized_sections.append(sec_out)

    # Pass 2: validate conditional AST references and detect self-references / cycles.
    deps: dict[str, set[str]] = {}
    for sec in normalized_sections:
        for fld in sec["fields"]:
            f_key = fld["key"]
            refs: set[str] = set()
            if "visible_when" in fld:
                refs |= _extract_condition_refs(
                    fld["visible_when"], field_keys, path=f"{f_key}.visible_when"
                )
            if "required_when" in fld:
                refs |= _extract_condition_refs(
                    fld["required_when"], field_keys, path=f"{f_key}.required_when"
                )
            if refs:
                deps[f_key] = refs
    _detect_cycles(deps)

    out_schema: dict[str, Any] = {"sections": normalized_sections}
    if isinstance(raw.get("page_rules"), list):
        out_schema["page_rules"] = raw["page_rules"][:50]
    return out_schema


def _is_empty_val(val: Any) -> bool:
    if val is None:
        return True
    if isinstance(val, str):
        return not val.strip()
    if isinstance(val, (list, dict)):
        return len(val) == 0
    return False


def evaluate_condition(node: dict[str, Any], answers: dict[str, Any]) -> bool:
    """Deterministically evaluate a validated conditional AST against `answers`."""
    if "all" in node:
        return all(evaluate_condition(c, answers) for c in node["all"])
    if "any" in node:
        return any(evaluate_condition(c, answers) for c in node["any"])

    actual = answers.get(node["field"])
    op = node["op"]
    expected = node.get("value")

    if op == "is_set":
        return not _is_empty_val(actual)
    if op == "is_empty":
        return _is_empty_val(actual)
    if op == "eq":
        return bool(actual == expected)
    if op == "neq":
        return bool(actual != expected)
    if op == "in":
        if not isinstance(expected, list):
            return False
        if isinstance(actual, list):
            return any(item in expected for item in actual)
        return actual in expected
    if op == "not_in":
        if not isinstance(expected, list):
            return False
        if isinstance(actual, list):
            return all(item not in expected for item in actual)
        return actual not in expected
    if op == "contains":
        if isinstance(actual, str) and isinstance(expected, str):
            return expected.lower() in actual.lower()
        if isinstance(actual, list):
            return expected in actual
        return False
    return False


def _validate_field_value(
    fld: dict[str, Any],
    val: Any,
    attached_fields: set[str],
) -> str | None:
    ftype = fld["type"]
    c = fld.get("constraints", {})
    if ftype == "file":
        if fld["key"] not in attached_fields and _is_empty_val(val):
            return "file attachment is required"
        return None
    if ftype in ("text", "textarea", "office_use"):
        if not isinstance(val, str):
            return "must be text"
        s = val.strip()
        if "min_length" in c and c["min_length"] is not None and len(s) < c["min_length"]:
            return f"must be at least {c['min_length']} characters"
        effective_max = (
            c["max_length"]
            if "max_length" in c and c["max_length"] is not None
            else MAX_TEXT_ANSWER_LENGTH
        )
        if len(s) > effective_max:
            return f"must be at most {effective_max} characters"
        if "pattern" in c and c["pattern"] is not None:
            if len(s) > MAX_PATTERN_INPUT_LENGTH:
                return f"must be at most {MAX_PATTERN_INPUT_LENGTH} characters"
            if not re.match(c["pattern"], s):
                return "does not match required format"
        return None
    if ftype == "email":
        if (
            not isinstance(val, str)
            or len(val.strip()) > MAX_EMAIL_LENGTH
            or not _EMAIL_RE.match(val.strip())
        ):
            return "must be a valid email address"
        return None
    if ftype == "number":
        if not isinstance(val, (int, float)) or isinstance(val, bool):
            return "must be a number"
        if "min_value" in c and c["min_value"] is not None and val < c["min_value"]:
            return f"must be at least {c['min_value']}"
        if "max_value" in c and c["max_value"] is not None and val > c["max_value"]:
            return f"must be at most {c['max_value']}"
        return None
    if ftype == "date":
        if not isinstance(val, str):
            return "must be an ISO date (YYYY-MM-DD)"
        try:
            date.fromisoformat(val)
        except ValueError:
            return "must be a valid ISO date (YYYY-MM-DD)"
        return None
    if ftype == "boolean":
        if not isinstance(val, bool):
            return "must be a boolean"
        return None
    if ftype == "phone":
        if not isinstance(val, str) or not _PHONE_RE.match(val.strip()):
            return "must be a valid phone number"
        return None
    if ftype == "url":
        if not isinstance(val, str) or len(val.strip()) > 2048 or not _URL_RE.match(val.strip()):
            return "must be a valid http(s) URL"
        return None
    if ftype == "time":
        if not isinstance(val, str):
            return "must be a valid ISO time (HH:MM)"
        try:
            time.fromisoformat(val)
        except ValueError:
            return "must be a valid ISO time (HH:MM)"
        return None
    if ftype == "datetime":
        if not isinstance(val, str):
            return "must be a valid ISO datetime"
        try:
            datetime.fromisoformat(val)
        except ValueError:
            return "must be a valid ISO datetime"
        return None
    if ftype == "address":
        if not isinstance(val, dict) or not str(val.get("line1") or "").strip():
            return "address requires at least line1"
        return None
    if ftype == "rating":
        max_r = int(c.get("max_rating", 5))
        if not isinstance(val, int) or isinstance(val, bool) or val < 1 or val > max_r:
            return f"must be an integer between 1 and {max_r}"
        return None
    if ftype == "signature":
        if not isinstance(val, str) or not val.strip():
            return "signature is required"
        return None
    if ftype in ("select", "radio"):
        opts = c.get("options", [])
        if not isinstance(val, str) or val not in opts:
            return f"must be one of: {', '.join(opts)}"
        return None
    if ftype == "multiselect":
        opts = set(c.get("options", []))
        if not isinstance(val, list) or not all(isinstance(x, str) and x in opts for x in val):
            return f"items must be chosen from: {', '.join(sorted(opts))}"
        return None
    return None


def validate_submission_answers(
    schema: dict[str, Any],
    answers: Any,
    *,
    attached_fields: set[str] | None = None,
) -> dict[str, Any]:
    """Validate submission `answers` against `schema`; return normalized answers or raise 422."""
    if not isinstance(answers, dict):
        raise ValidationFailed("answers must be an object")

    attached = attached_fields or set()
    fields_by_key: dict[str, dict[str, Any]] = {}
    ordered_fields: list[dict[str, Any]] = []
    for sec in schema.get("sections", []):
        for fld in sec.get("fields", []):
            fields_by_key[fld["key"]] = fld
            ordered_fields.append(fld)

    errors: list[dict[str, str]] = []
    for k in sorted(answers):
        if k not in fields_by_key:
            errors.append({"field": k, "message": "unknown field"})

    cleaned: dict[str, Any] = {}
    for fld in ordered_fields:
        key = fld["key"]
        if fld["type"] in LAYOUT_ONLY_FIELD_TYPES:
            continue
        if fld["type"] == "formula":
            expr = fld.get("formula_expr") or ""
            computed = _eval_formula(str(expr), answers)
            if computed is not None:
                cleaned[key] = computed
            continue
        vis_rule = fld.get("visible_when")
        visible = True if vis_rule is None else evaluate_condition(vis_rule, answers)
        if not visible:
            continue

        req_rule = fld.get("required_when")
        is_required = bool(fld.get("required", False)) or (
            req_rule is not None and evaluate_condition(req_rule, answers)
        )
        val = answers.get(key)
        has_file = fld["type"] == "file" and key in attached
        if _is_empty_val(val) and not has_file:
            if is_required:
                errors.append({"field": key, "message": "this field is required"})
            continue

        err = _validate_field_value(fld, val, attached)
        if err is not None:
            errors.append({"field": key, "message": fld.get("custom_error") or err})
        elif not _is_empty_val(val):
            cleaned[key] = val.strip() if isinstance(val, str) else val

    if errors:
        raise ValidationFailed("submission validation failed", errors=errors)
    return cleaned


def _eval_formula(expr: str, answers: dict[str, Any]) -> float | None:
    """Safely evaluate a bounded arithmetic formula (+, -, *, /) over numeric answer keys."""
    if not expr or not expr.strip():
        return None
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except SyntaxError:
        return None

    def _eval_node(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _eval_node(node.body)
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, (int, float))
            and not isinstance(node.value, bool)
        ):
            return float(node.value)
        if isinstance(node, ast.Name):
            raw = answers.get(node.id, 0)
            return (
                float(raw) if isinstance(raw, (int, float)) and not isinstance(raw, bool) else 0.0
            )
        if isinstance(node, ast.UnaryOp):
            v = _eval_node(node.operand)
            if isinstance(node.op, ast.UAdd):
                return v
            if isinstance(node.op, ast.USub):
                return -v
        if isinstance(node, ast.BinOp):
            left = _eval_node(node.left)
            right = _eval_node(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                return left / right if right != 0 else 0.0
        raise ValueError("unsupported formula node")

    try:
        return round(_eval_node(tree), 4)
    except ValueError:
        return None
