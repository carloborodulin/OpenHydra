"""Check that the FBI CDE routes the extract depends on still answer as expected.

Two requests: the national Use-of-Force summary (/uof with location US) and one
national summarized series. Exit 1 on a change. Error messages never hold the
API key.

The FBI removed the national UoF participation route in November 2026. A
question group that changes its kind of value (percent or rank) fails the parse,
so this check reports it too.

Usage: uv run python scripts/contract_check.py
"""

from __future__ import annotations

import sys

from cdeclient import BULK, UOF_QUESTION_GROUPS, CdeClient, CdeError


def main() -> int:
    problems = []
    with CdeClient(policy=BULK) as client:
        try:
            u = client.uof_summary(2022)
            if u.participation is None or u.participation.participation_percent is None:
                problems.append("UoF 2022: no national participation")
            missing = sorted(set(UOF_QUESTION_GROUPS) - set(u.questions))
            if missing:
                problems.append(f"UoF 2022: no question group {', '.join(missing)}")
        except CdeError as exc:
            problems.append(f"UoF 2022: {exc}")
        try:
            s = client.summarized_national("homicide", "01-2023", "12-2023")
            if not s.offenses.actuals:
                problems.append("summarized national homicide 2023: no actual counts")
        except CdeError as exc:
            problems.append(f"summarized national homicide 2023: {exc}")
    for line in problems:
        print(f"FAIL {line}")
    if not problems:
        print("The FBI routes answer as expected.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
