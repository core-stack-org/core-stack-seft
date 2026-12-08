"""Run SEFT on one micro-watershed and save its output. A temporary helper, not part of the API.

Usage:
    uv run python -m scripts.seft_smoke
    uv run python -m scripts.seft_smoke --answer QUESTION_ID=OPTION_ID
"""

import argparse
import json
from pathlib import Path
from typing import Any

from core_seft import CacheMiss, Session

from app.config import get_settings

OUT_DIR = Path("out")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", default="Jharkhand")
    parser.add_argument("--district", default="Godda")
    parser.add_argument("--tehsil", default="Basantrai", help="KYL calls this the block")
    parser.add_argument("--uid", default="12_313813", help="MWS id")
    parser.add_argument("--answer", action="append", default=[], metavar="QUESTION=OPTION")
    parser.add_argument("--download", action="store_true", help="retry the tehsil download")
    return parser.parse_args()


def save(result: dict[str, Any], name: str) -> None:
    OUT_DIR.mkdir(exist_ok=True)
    path = OUT_DIR / f"{name}.json"
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved {path}")


def show(result: dict[str, Any]) -> None:
    print(f"\nlibrary {result['library_version']}, knowledge {result['knowledge_version']}")
    print("Top-level keys:", ", ".join(result))

    print("\nPatterns (SEFT 'pathways'), highest confidence first")
    patterns = sorted(result.get("pathways", []), key=lambda p: -(p["posterior"] or 0))
    for p in patterns:
        print(f"  {p['id']:45} {p['status']:18} {p['posterior']}  {p['band']}")

    print("\nStress groups (SEFT 'observed_stresses')")
    for group in result.get("observed_stresses", []):
        print(f"  {group['id']:45} {group['posterior']}  <- {group['positive']}")

    questions = [q for q in result["questions"] if q["applies"]]
    print(f"\nQuestions that apply: {len(questions)}. First five:")
    for q in questions[:5]:
        options = ", ".join(option["id"] for option in q["options"])
        print(f"  {q['id']}  [options: {options}]")
        print(f"    affects: {', '.join(q['affects_stresses']) or '-'}")

    print(f"\nInterventions: {len(result['interventions'])}   Schemes: {len(result['schemes'])}")


def show_changes(before: dict[str, Any], after: dict[str, Any]) -> None:
    old = {p["id"]: p for p in before.get("pathways", [])}
    new = {p["id"]: p for p in after.get("pathways", [])}
    print("\nPatterns changed by the answers")
    changed = 0
    for pattern_id in sorted(old.keys() | new.keys()):
        a, b = old.get(pattern_id, {}), new.get(pattern_id, {})
        left = (a.get("status"), a.get("posterior"), a.get("band"))
        right = (b.get("status"), b.get("posterior"), b.get("band"))
        if left != right:
            changed += 1
            print(f"  {pattern_id}: {left} -> {right}")
    if not changed:
        print("  none")


def main() -> None:
    args = parse_args()
    settings = get_settings()
    key = settings.core_stack_api_key
    if key is None:
        raise SystemExit("Set CORE_STACK_API_KEY in .env first.")
    session = Session(
        data_dir=settings.core_seft_data,
        api_key=key.get_secret_value(),
    )

    def analyse(answers: dict[str, str] | None = None) -> dict[str, Any]:
        result = session.analyse(
            "mws",
            state=args.state,
            district=args.district,
            tehsil=args.tehsil,
            uid=args.uid,
            answers=answers,
            fetch=False,
        )
        return dict(result.to_dict())

    if args.download:
        session.fetch_tehsils(args.state, args.district, [args.tehsil])

    try:
        base = analyse()
    except CacheMiss:
        print(f"{args.tehsil} is not downloaded yet. Downloading...")
        session.fetch_tehsils(args.state, args.district, [args.tehsil])
        base = analyse()

    show(base)
    save(base, args.uid)

    if args.answer:
        answers = dict(item.split("=", 1) for item in args.answer)
        answered = analyse(answers)
        show_changes(base, answered)
        save(answered, f"{args.uid}-answered")


if __name__ == "__main__":
    main()
