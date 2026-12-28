"""Entrée locale commune au diagnostic et au triage."""

import argparse
import json
from pathlib import Path
import sys

from .diagnostics import MESSAGES, human, report
from .policy import Context
from .project import READERS, Inspection, inspect_project
from .triage import KeyMismatch, triage


def _json(data: dict) -> str:
    # Sur un flux non UTF-8, les échappements préservent les caractères du titre.
    return json.dumps(data, ensure_ascii=sys.stdout.encoding != "utf-8", separators=(",", ":"))


def _error(message: str) -> int:
    print(f"Erreur de triage — {message}", file=sys.stderr)
    return 2


def run_triage(inspection: Inspection, key: str) -> int:
    decision = inspection.decision
    if not decision.allowed:
        return _error(f"{decision.reason} — {MESSAGES[decision.reason]}")
    try:
        reader = READERS[decision.context.reader](inspection.response)
        result = triage(key, reader)
    except KeyMismatch as error:
        return _error(str(error))
    except (OSError, ValueError):
        return _error("Clé ou réponse de ticket invalide ou illisible.")
    print(_json(result))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="orkyna")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("doctor", "triage"):
        command = commands.add_parser(name, allow_abbrev=False)
        command.add_argument("--project", required=True)
        command.add_argument("--reader", required=True)
        if name == "doctor":
            command.add_argument("--json", action="store_true")
        else:
            command.add_argument("--key", required=True)
    args = parser.parse_args(argv)

    inspection = inspect_project(Context(Path.cwd(), args.project, args.reader))
    if args.command == "doctor":
        data = report(inspection)
        output = _json(data) if args.json else human(data)
        try:
            print(output)
        except UnicodeEncodeError:
            print(output.encode("ascii", "backslashreplace").decode("ascii"))
        return 0 if inspection.decision.allowed else 2
    return run_triage(inspection, args.key)
