"""Grade the owner's manual layer 2 transcripts with the API runner's checks. No network.

The owner runs the cases of evals/layer2_manual.md in Claude Code and saves each final answer
as evals/results/manual/<YYYY-MM-DD>-<case id>.md: a short header, a line with ---, then the
answer copied verbatim.

    model: claude-opus-5-5
    tools: ar_aging, get_invoice
    verdict: pass
    ---
    <final answer>

`tools` lists the cfdi-mcp tools the model called (the mcp__cfdi-mcp__ prefix is optional),
`verdict` is the owner's own mark: pass, or fail followed by the failed check. Each file is
graded with evals.layer2.grade_answer against its case in evals/layer2_cases.json, and a file
whose verdict differs from the checks is flagged.

Usage, from the repository root:
    .venv/bin/python -m evals.grade_manual [FOLDER]
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from evals.layer2 import DEFAULT_CASES, REPO_ROOT, grade_answer

MANUAL_DIR = REPO_ROOT / "evals" / "results" / "manual"
FILE_NAME = re.compile(r"^\d{4}-\d{2}-\d{2}-(?P<case_id>[a-z0-9_]+)\.md$")
HEADER_KEYS = {"model", "tools", "verdict"}
TOOL_PREFIX = "mcp__cfdi-mcp__"


@dataclass
class Transcript:
    case_id: str
    model: str
    tools: list[str]
    verdict: str
    answer: str


def read_transcript(path: Path) -> Transcript:
    """Parse one transcript file, or raise ValueError saying what is wrong with it."""
    match = FILE_NAME.match(path.name)
    if match is None:
        raise ValueError("the file name must be <YYYY-MM-DD>-<case id>.md")
    header_text, separator, answer = path.read_text(encoding="utf-8").partition("\n---\n")
    if not separator:
        raise ValueError("no line with --- between the header and the answer")
    header = {}
    for line in header_text.strip().splitlines():
        key, colon, value = line.partition(":")
        if not colon or key.strip() not in HEADER_KEYS:
            raise ValueError(f"unexpected header line: {line.strip()}")
        header[key.strip()] = value.strip()
    if "tools" not in header or not header.get("verdict"):
        raise ValueError("the header needs tools and verdict")
    if not header["verdict"].startswith(("pass", "fail")):
        raise ValueError("verdict must start with pass or fail")
    if not answer.strip():
        raise ValueError("the answer is empty")
    tools = [
        name.strip().removeprefix(TOOL_PREFIX)
        for name in header["tools"].split(",")
        if name.strip()
    ]
    return Transcript(
        match["case_id"], header.get("model", ""), tools, header["verdict"], answer.strip()
    )


def grade_folder(folder: Path, cases: dict[str, dict]) -> list[tuple[str, str, list[str]]]:
    """(file name, PASS, FAIL or ERROR, details) for every transcript in the folder."""
    rows = []
    for path in sorted(folder.glob("*.md")):
        try:
            transcript = read_transcript(path)
            case = cases.get(transcript.case_id)
            if case is None:
                raise ValueError(f"no layer 2 case with id {transcript.case_id}")
        except ValueError as exc:
            rows.append((path.name, "ERROR", [str(exc)]))
            continue
        failures = grade_answer(case, transcript.answer, transcript.tools)
        details = list(failures)
        if transcript.verdict.startswith("pass") == bool(failures):
            details.append(f"owner verdict differs: {transcript.verdict}")
        rows.append((path.name, "FAIL" if failures else "PASS", details))
    return rows


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    folder = Path(argv[0]) if argv else MANUAL_DIR
    cases = {
        case["id"]: case for case in json.loads(DEFAULT_CASES.read_text(encoding="utf-8"))["cases"]
    }
    rows = grade_folder(folder, cases) if folder.is_dir() else []
    if not rows:
        print(f"No transcripts in {folder} (see evals/layer2_manual.md).")
        return 1
    for name, status, details in rows:
        print(f"{status:5} {name}")
        for detail in details:
            print(f"      {detail}")
    passed = sum(status == "PASS" for _, status, _ in rows)
    differs = sum(any(d.startswith("owner verdict") for d in details) for *_, details in rows)
    print(f"{passed}/{len(rows)} transcripts passed; owner verdict differs in {differs}")
    return 0 if passed == len(rows) and not differs else 1


if __name__ == "__main__":
    sys.exit(main())
