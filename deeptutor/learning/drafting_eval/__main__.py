"""Command line: ``python -m deeptutor.learning.drafting_eval run|course|summarize``.

run --generator fake --out DIR
course --out DIR                       # course outline/lesson, deterministic and offline
run --generator replay --responses DIR/responses.json --out DIR2
run --generator approved --out DIR     # only after owner approval (see the guide)
summarize --run DIR --scorecards DIR/scorecard.csv [more.csv ...]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from deeptutor.learning.drafting_eval import runner, scorecard
from deeptutor.learning.drafting_eval.corpus import load_corpus


def _cases(languages: str, docs: str):
    wanted_languages = {x.strip() for x in languages.split(",") if x.strip()}
    wanted_docs = {x.strip() for x in docs.split(",") if x.strip()}
    return [
        case
        for case in load_corpus().cases
        if (not wanted_languages or case.question_language in wanted_languages)
        and (not wanted_docs or case.doc_id in wanted_docs)
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m deeptutor.learning.drafting_eval")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="generate (or replay) and check the corpus")
    run.add_argument("--generator", choices=("fake", "replay", "approved"), required=True)
    run.add_argument("--responses", type=Path, help="responses.json of an earlier run (replay)")
    run.add_argument("--out", type=Path, required=True, help="new, empty output directory")
    run.add_argument("--languages", default="", help="comma-separated subset, e.g. en,de-AT")
    run.add_argument("--docs", default="", help="comma-separated document ids")
    course_cmd = commands.add_parser("course", help="evaluate course outline and lesson generation")
    course_cmd.add_argument("--out", type=Path, required=True, help="new, empty output directory")
    summarize = commands.add_parser("summarize", help="judge filled reviewer scorecards")
    summarize.add_argument("--run", type=Path, required=True)
    summarize.add_argument("--scorecards", type=Path, nargs="+", required=True)
    args = parser.parse_args(argv)

    if args.command == "course":
        from deeptutor.learning.drafting_eval import course

        try:
            report = course.run_course_evaluation(args.out)
        except FileExistsError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(
            json.dumps(
                {
                    "out": str(args.out),
                    "cases": report["cases"],
                    "passed": report["passed"],
                    "automated_gate": report["automated_gate"],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0 if report["automated_gate"] == "pass" else 1

    if args.command == "summarize":
        report = json.loads((args.run / "report.json").read_text(encoding="utf-8"))
        rows = scorecard.read_scorecards(args.scorecards)
        print(
            json.dumps(scorecard.summarize_scorecards(report, rows), ensure_ascii=False, indent=2)
        )
        return 0

    if args.generator == "fake":
        info, respond = runner.fake_generator()
    elif args.generator == "replay":
        if not args.responses:
            parser.error("--generator replay needs --responses")
        recorded = json.loads(args.responses.read_text(encoding="utf-8"))
        info, respond = runner.replay_generator(recorded["responses"], recorded["generator"])
    else:
        try:
            info, respond = runner.approved_generator()
        except runner.EvaluationRefused as exc:
            print(str(exc), file=sys.stderr)
            return 2
    report = runner.run_evaluation(info, respond, args.out, cases=_cases(args.languages, args.docs))
    summary = {
        language: {
            "questions": row["questions"],
            "code_passed": row["code_passed"],
            "automated_gate": row["automated_gate"],
        }
        for language, row in report["languages"].items()
    }
    print(json.dumps({"out": str(args.out), "languages": summary}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
