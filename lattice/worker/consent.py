from __future__ import annotations

from pathlib import Path


def ensure_consent(auto: bool = False, consent_path: Path | None = None) -> bool:
    if auto:
        print("[worker] auto-consent enabled")
        return True
    path = consent_path or Path("consent/consent_form.md")
    if path.is_file():
        print("--- Consent ---")
        print(path.read_text(encoding="utf-8")[:1200])
        print("---------------")
    ans = input("Type YES to donate CPU under these terms: ").strip().upper()
    return ans == "YES"
