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
from .portable import load_portable
from .profiles import TARGETS, prepare
from .project import READERS, Inspection, InvalidProject, inspect_project
from .render import render_files, render_portable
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


def run_render(
    project: str | None, target: str, out: str | None, check: bool, *,
    profiles: str | None = None, role: str | None = None, explain: bool = False,
) -> int:
    try:
        root = Path.cwd()
        if profiles is None:
            profile, instructions, warnings = prepare(root, project)
            files = render_files(profile, instructions, target)
        else:
            files, rows = render_portable(load_portable(profiles), target, role)
            if explain:
                print(json.dumps({"schema_version": "orkyna.profiles.explain/1", "profiles": rows},
                                 separators=(",", ":")))
                return 0
            warnings = []
            for client in sorted({row["target"] for row in rows}):
                checks = dict.fromkeys(reason for row in rows if row["target"] == client
                                       for reason in row["requires_host"])
                warnings.append(f"{client} — session non vérifiée — {' '.join(checks)}")
        for warning in warnings:
            print(warning, file=sys.stderr)
        changes = deliver(root, out, files, target, check, portable=profiles is not None)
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


def _render_command(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="orkyna render", allow_abbrev=False, exit_on_error=False,
        description="Construire des candidats hors ligne, sans installer ni lancer les clients.",
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--project", help="Projet de triage v1.")
    source.add_argument("--profiles", metavar="CHEMIN", help="Fichier TOML autonome v2.")
    parser.add_argument("--target", required=True, choices=(*TARGETS, "both"))
    parser.add_argument("--role", metavar="ID", help="Un seul rôle v2 après validation complète.")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--out", metavar="DOSSIER", help="Lot dédié à cette sélection.")
    action.add_argument("--explain", action="store_true", help="Décrire le lot v2 en JSON sans écrire.")
    parser.add_argument("--check", action="store_true", help="Comparer --out sans écrire (écart = 1).")
    # Ne pas réimprimer une valeur brute ou un chemin transmis par erreur.
    try:
        args, extra = parser.parse_known_args(argv)
    except argparse.ArgumentError as error:
        parser.error(f"{error.argument_name or 'render'} — argument invalide ou incompatible.")
    if extra:
        parser.error("Option ou argument inattendu.")
    options = [arg.partition("=")[0] for arg in argv]
    for option in ("--profiles", "--project", "--role", "--target", "--out"):
        if options.count(option) > 1:
            parser.error(f"{option} — argument répété.")
    if args.project is not None and (args.role is not None or args.explain):
        parser.error("--role et --explain nécessitent --profiles.")
    if args.check and args.explain:
        parser.error("--check nécessite --out.")
    return run_render(**vars(args))


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "render":
        return _render_command(argv[1:])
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
    commands.add_parser("render", help="Construire ou vérifier des profils v1 ou v2.")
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
