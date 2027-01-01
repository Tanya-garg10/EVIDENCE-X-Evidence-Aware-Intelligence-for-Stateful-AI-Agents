"""Run the end-to-end evidence drift scenario against a running API."""
import json
import os
import urllib.error
import urllib.request
from datetime import datetime

BASE = os.getenv("EVIDENCEX_API", "http://localhost:8000/api")


def call(path, method="GET", body=None):
    request = urllib.request.Request(
        BASE + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"{method} {path}: {exc.code} {exc.read().decode()}") from exc


def main():
    tag = datetime.now().strftime("%H%M%S")
    first_text = "The product supports 10 integrations."
    new_text = "The product supports 15 integrations."
    alternate_text = "The product supports 12 integrations."

    source = call("/sources", "POST", {"name": f"Product guide {tag}", "content": first_text})
    original = call("/claims", "POST", {
        "subject": f"Product integration count {tag}",
        "statement": first_text,
        "evidence": [{"source_id": source["id"], "quote": first_text, "location": "Integrations"}],
    })
    original = call(f"/claims/{original['id']}/verify", "POST")
    print(f"1. Initial claim: {original['status']} ({original['history'][-1]['detail']})")

    other_source = call("/sources", "POST", {"name": f"Partner catalog {tag}", "content": alternate_text})
    other = call("/claims", "POST", {
        "subject": original["subject"],
        "statement": alternate_text,
        "evidence": [{"source_id": other_source["id"], "quote": alternate_text, "location": "Catalog"}],
    })
    other = call(f"/claims/{other['id']}/verify", "POST")
    found = call("/contradictions")
    print(f"2. Cross-source conflict: {found[0]['certainty']} — {found[0]['explanation']}")
    print(f"   Claim statuses: {call(f'/claims/{original["id"]}')['status']} / {other['status']}")

    changed = call(f"/sources/{source['id']}", "PUT", {"content": new_text})
    stale = call(f"/claims/{original['id']}")
    print(f"3. Source hash changed to {changed['content_hash'][:12]}… (revision {changed['revision']}); old claim is {stale['status']}.")

    result = call(f"/sources/{source['id']}/revalidate", "POST", {
        "quotes": {original["id"]: new_text},
    })
    refreshed = next(c for c in result["revalidated"] if c["id"] == original["id"])
    print(f"4. Revalidated old claim: {refreshed['status']} — {refreshed['history'][-1]['detail']}")

    updated_claim = call("/claims", "POST", {
        "subject": original["subject"],
        "statement": new_text,
        "evidence": [{"source_id": source["id"], "quote": new_text, "location": "Integrations"}],
    })
    updated_claim = call(f"/claims/{updated_claim['id']}/verify", "POST")
    print(f"5. New 15-integration claim: {updated_claim['status']}; review current-source evidence and history in the dashboard.")
    print(f"   Dashboard should show {len(call('/claims'))} persisted claims and {len(call('/contradictions'))} conflict record(s).")


if __name__ == "__main__":
    main()
