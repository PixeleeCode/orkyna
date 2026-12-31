"""Entrée locale du diagnostic, de la lecture, des profils et du projet témoin."""

import argparse
from datetime import UTC, datetime
import json
from pathlib import Path
import sys

from .core import ReadError
from .diagnostics import MESSAGES, READ_ERRORS, human, observation_report, report
from .evidence import check_reader, inspect_issue
from .output import OutputError, deliver
from .policy import READ, Context
from .profiles import TARGETS, prepare
from .project import READERS, Inspection, InvalidProject, inspect_project
from .render import render_files
from .sample import export_sample
from .triage import KeyMismatch, triage


def _json(data: dict) -> str:
    # Sur un flux non UTF-8, les échappements préservent les caractères du titre.
    return json.dumps(data, ensure_ascii=sys.stdout.encoding != "utf-8", separators=(",", ":"))


def _error(message: str) -> int:
    print(f"Erreur de lecture — {message}", file=sys.stderr)
    return 2


def _run_read(inspection: Inspection, key: str, *, inspect_only: bool) -> int:
    decision = inspection.decision
    if not decision.allowed:
        return _error(f"{decision.reason} — {MESSAGES[decision.reason]}")
    context = decision.context
    try:
        if decision.operation != READ:
            raise ReadError("read_denied")
        reader = READERS[context.reader](
            inspection.response, project=context.project, clock=lambda: datetime.now(UTC),
            catalog={"T1": "Bug"} if context.project == "sample" else {},
        )
        if inspect_only:
            result = observation_report(inspect_issue(decision, key, reader))
        else:
            check_reader(decision, reader)
            result = triage(key, reader)
    except KeyMismatch as error:
        return _error(f"key_mismatch — {error}")
    except ReadError as error:
        reason = str(error)
        if reason in READ_ERRORS:
            return _error(f"{reason} — {READ_ERRORS[reason]}")
        return _error("invalid_response — Réponse de ticket invalide.")
    except (OSError, ValueError):
        return _error("invalid_response — Clé ou réponse de ticket invalide ou illisible.")
    print(_json(result))
    return 0


def run_triage(inspection: Inspection, key: str) -> int:
    return _run_read(inspection, key, inspect_only=False)


def run_render(project: str, target: str, out: str, check: bool) -> int:
    try:
        root = Path.cwd()
        profile, instructions, warnings = prepare(root, project)
        for warning in warnings:
            print(warning, file=sys.stderr)
        files = render_files(profile, instructions, target)
        changes = deliver(root, out, files, target, check)
    except (InvalidProject, OutputError) as error:
        print(f"Erreur de rendu ({target}) — {error}", file=sys.stderr)
        return 2
    except (OSError, RuntimeError, UnicodeError):
        print(f"Erreur de rendu ({target}) — accès au projet ou à --out impossible.", file=sys.stderr)
        return 2
    if changes:
        for change in changes:
            print(f"{target} — {change}", file=sys.stderr)
        return 1
    print(f"{target} OK - {', '.join(files)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "map":
        from .codemap.cli import main as map_main
        return map_main(argv[1:])
    if argv and argv[0] == "mcp":
        from .mcp_server.cli import main as mcp_main
        return mcp_main(argv[1:])
    parser = argparse.ArgumentParser(prog="orkyna")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("doctor", "inspect-issue", "triage"):
        command = commands.add_parser(name, allow_abbrev=False)
        command.add_argument("--project", required=True)
        command.add_argument("--reader", required=True)
        if name == "doctor":
            command.add_argument("--json", action="store_true")
        else:
            command.add_argument("--key", required=True)
    render = commands.add_parser("render", allow_abbrev=False)
    render.add_argument("--project", required=True)
    render.add_argument("--target", required=True, choices=(*TARGETS, "both"))
    render.add_argument("--out", required=True)
    render.add_argument("--check", action="store_true")
    sample = commands.add_parser("sample", allow_abbrev=False,
                                 help="Créer le projet fictif dans un nouveau dossier.")
    sample.add_argument("--out", required=True)
    commands.add_parser("map", help="Construire ou consulter une carte locale.")
    commands.add_parser("mcp", help="Servir une carte en lecture seule sur stdio.")
    args = parser.parse_args(argv)

    if args.command == "sample":
        try:
            export_sample(args.out)
        except OutputError as error:
            print(f"Erreur de création — {error}", file=sys.stderr)
            return 2
        except FileExistsError:
            print("Création refusée — collision dans la destination --out.", file=sys.stderr)
            return 2
        except (OSError, RuntimeError, ValueError, KeyboardInterrupt):
            print("Création interrompue. Vérifier la destination --out.", file=sys.stderr)
            return 2
        print("sample OK")
        return 0
    if args.command == "render":
        return run_render(args.project, args.target, args.out, args.check)
    inspection = inspect_project(Context(Path.cwd(), args.project, args.reader))
    if args.command == "doctor":
        data = report(inspection)
        output = _json(data) if args.json else human(data)
        try:
            print(output)
        except UnicodeEncodeError:
            print(output.encode("ascii", "backslashreplace").decode("ascii"))
        return 0 if inspection.decision.allowed else 2
    if args.command == "inspect-issue":
        return _run_read(inspection, args.key, inspect_only=True)
    return run_triage(inspection, args.key)
