import re
from pathlib import Path

CONTRACT = Path(__file__).resolve().parent.parent / "docs" / "api-contract.md"


def test_every_api_route_is_in_the_contract(app):
    doc = CONTRACT.read_text(encoding="utf-8")
    missing = []
    for rule in app.url_map.iter_rules():
        if not rule.rule.startswith("/api"):
            continue
        path = re.sub(r"<[^:>]+:", "<", rule.rule)  # /api/movies/<int:tmdb_id> -> /api/movies/<tmdb_id>
        for method in sorted(rule.methods - {"HEAD", "OPTIONS"}):
            if f"{method} {path}" not in doc:
                missing.append(f"{method} {path}")
    assert missing == [], "Add these to docs/api-contract.md: " + ", ".join(missing)