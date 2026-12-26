"""Validate the generated n8n workflow files without needing an n8n instance.

Checks that every workflow is structurally importable and that no secret is
embedded in it:

* valid JSON with the required top-level keys
* ``active`` is false, so nothing schedules until an operator opts in
* every connection endpoint names a node that exists
* node names and ids are unique
* every HTTP node sends an Authorization header sourced from the environment
* no token, bearer literal or API-key-looking string appears in the file

Run:  python scripts/validate_workflows.py
Exit code 0 means every workflow passed.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

WORKFLOW_DIR = Path(__file__).resolve().parents[1] / "automation"
REQUIRED_KEYS = {"name", "nodes", "connections", "active", "settings"}

# n8n evaluates an expression only when the entire value starts with "=".
# "Bearer ={{ ... }}" is therefore sent literally, which the API rejects.
MISPLACED_EXPRESSION = re.compile(r'"value"\s*:\s*"[^"]*[^=]\s*=\{\{')
# A bearer value should come from an expression, never be a literal token.
LITERAL_BEARER = re.compile(r"Bearer\s+[A-Za-z0-9_\-\.]{20,}")
SECRET_HINTS = ("sk-", "api_key", "apikey", "secret_key")


def check(path: Path) -> list[str]:
    problems: list[str] = []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        return [f"invalid JSON: {exc}"]

    missing = REQUIRED_KEYS - data.keys()
    if missing:
        problems.append(f"missing keys: {sorted(missing)}")

    if data.get("active") is not False:
        problems.append("active must be false so nothing schedules by default")

    nodes = data.get("nodes") or []
    names = [n.get("name") for n in nodes]
    ids = [n.get("id") for n in nodes]
    if len(set(names)) != len(names):
        problems.append("duplicate node names")
    if len(set(ids)) != len(ids):
        problems.append("duplicate node ids")

    name_set = set(names)
    for source, spec in (data.get("connections") or {}).items():
        if source not in name_set:
            problems.append(f"connection from unknown node '{source}'")
        for branch in spec.get("main", []):
            for target in branch:
                if target.get("node") not in name_set:
                    problems.append(f"connection to unknown node '{target.get('node')}'")

    for node in nodes:
        kind = node.get("type", "")
        if not kind.startswith("n8n-nodes-base."):
            problems.append(f"unexpected node type '{kind}'")
        if kind == "n8n-nodes-base.httpRequest":
            params = node.get("parameters", {})
            headers = json.dumps(params.get("headerParameters", {}))
            if "Authorization" not in headers:
                problems.append(f"HTTP node '{node.get('name')}' has no Authorization header")
            if "STUDIO_API_TOKEN" not in headers:
                problems.append(f"HTTP node '{node.get('name')}' does not read the token from env")
            body = json.dumps(params.get("jsonBody", ""))
            if "STUDIO_API_TOKEN" in body:
                problems.append(f"HTTP node '{node.get('name')}' puts the token in the body")

    raw = path.read_text(encoding="utf-8")
    if LITERAL_BEARER.search(raw):
        problems.append("contains a literal bearer token")
    if MISPLACED_EXPRESSION.search(raw):
        problems.append(
            "expression does not start the value (n8n would send it literally); "
            "build the prefix inside the expression instead"
        )
    lowered = raw.lower()
    for hint in SECRET_HINTS:
        if hint in lowered:
            problems.append(f"contains a secret-like string '{hint}'")

    return problems


def main() -> int:
    files = sorted(WORKFLOW_DIR.glob("n8n-*.json"))
    if not files:
        print("no workflow files found", file=sys.stderr)
        return 1

    failed = 0
    for path in files:
        problems = check(path)
        data = json.loads(path.read_text(encoding="utf-8"))
        if problems:
            failed += 1
            print(f"[FAIL] {path.name}")
            for problem in problems:
                print(f"       - {problem}")
        else:
            print(f"[PASS] {path.name} ({len(data['nodes'])} nodes, active={data['active']})")

    print(f"\n{len(files) - failed}/{len(files)} workflows valid")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
