"""Adaptateur de la CLI autonome. Aucun rôle, projet de tickets ou profil requis."""

import argparse
import json
from pathlib import Path
import sys

from .api import Access, READS, Scope, WRITES, response
from .local import LocalBuilder, LocalReader
from .registry import WEB_RESPONSE


def main(argv):
    class Parser(argparse.ArgumentParser):
        def error(self, message):
            if "--json" in argv:
                raise argparse.ArgumentError(None, "invalid_arguments")
            super().error(message)

    parser = Parser(prog="orkyna map", allow_abbrev=False)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in (*WRITES, *READS):
        command = commands.add_parser(action, allow_abbrev=False)
        for name in ("project", "root", "index"):
            command.add_argument("--" + name, required=True)
        command.add_argument("--mode", choices=("local", "mentor"), default="local")
        command.add_argument("--extractors", choices=("python", "web"), default="python")
        command.add_argument("--exclude", action="append", default=[], metavar="NAME")
        command.add_argument("--json", action="store_true")
        if action in WRITES:
            command.add_argument("--write-index", action="store_true")
            continue
        command.add_argument("--verify", action="store_true")
        command.add_argument("--limit", type=int, default=10)
        if action != "status":
            command.add_argument("--symbol", required=True)
        if action in ("impact", "workset"):
            command.add_argument("--include-related", action="store_true")
            command.add_argument("--depth", type=int, default=3)
            command.add_argument("--budget", type=int, default=1000)
    try:
        args = parser.parse_args(argv)
    except argparse.ArgumentError:
        action = argv[0] if argv and argv[0] in (*READS, *WRITES) else "map"
        answer = response(action, "invalid_arguments", 2)
        if ("--extractors=web" in argv or any(k == "--extractors" and value == "web"
                                             for k, value in zip(argv, argv[1:]))):
            answer["schema_version"] = WEB_RESPONSE
        print(json.dumps(answer))
        return 2
    return run(args)


def _human(answer):
    result, coverage = answer["results"], answer["coverage"]
    lines = [f"Map {answer['operation']} — {answer['reason']} ({answer['freshness']})"]
    if coverage:
        lines.append(f"{coverage['analyzed']}/{coverage['inspected']} fichiers analysés, "
                     f"{coverage['excluded']} exclus, {coverage['errors']} en erreur.")
        for language, counts in sorted(coverage.get("by_language", {}).items()):
            lines.append(f"  {language} · {counts['analyzed']} analysés, {counts['partial']} partiels, "
                         f"{counts['ignored']} ignorés, {counts['unsupported']} sans extracteur, "
                         f"{counts['errors']} en erreur")
    if "published" in result:
        lines.append("Index publié." if result["published"] else "Index inchangé.")
    if "definition" in result:
        d = result["definition"]
        lines.append(f"{d['name']} — {d['path']}:{d['line']}")
    for item in result.get("matches", result.get("files", result.get("callers", []))):
        if "symbol" in item:
            s = item["symbol"]
            reason = "test candidat" if item["test"] else "appelant"
            lines.append(f"  {item['distance']} · {reason} {s['name']} — {s['path']}:{s['line']}")
        elif "line" in item:
            lines.append(f"  {item['name']} — {item['path']}:{item['line']}")
        else:
            lines.append(f"  {item['path']} — {item['state']}")
            for diag in item.get("diagnostics", []):
                lines.append(f"    {diag['reason']} · {diag['line']}:{diag['column']}")
    for hit in result.get("related", []):
        symbol = hit["symbol"]
        label = "hypothèse HTTP" if hit["certainty"] == "hypothesis" else "relation statique"
        lines.append(f"  {hit['distance']} · {label} · {symbol['name']} — "
                     f"{symbol['path']}:{symbol['line']}")
        for edge in hit["proof"]:
            proof = f"    {edge['kind']} · {edge['path']}:{edge['line']}"
            if edge.get("import_line"):
                proof += f" (import ligne {edge['import_line']})"
            if "route" in edge:
                route = edge["route"]
                proof += f" · {edge['endpoint']} ↔ {route['path']}:{route['line']}"
            lines.append(proof)
    if answer["reason"] in ("web_unavailable", "web_incompatible"):
        lines.append("Installer les versions attendues avec l’extra orkyna[web].")
    if answer["reason"] == "rebuild_required":
        lines.append("Construire explicitement un nouvel index dans une autre destination.")
    if answer["uncertain"]:
        lines.append(f"{answer['metrics']['unresolved']} cible(s) incertaine(s).")
    if answer["truncated"]:
        lines.append("Réponse limitée (" + ", ".join(answer["limits"]) + ").")
    if coverage:
        lines.append("Analyse statique. Un résultat vide ne garantit pas l’absence d’impact.")
    return "\n".join(lines)


def run(args):
    op = args.action
    if not args.root.strip() or not args.index.strip():
        answer = response(op, "invalid_scope", 2)
        if args.extractors == "web":
            answer["schema_version"] = WEB_RESPONSE
    else:
        scope = Scope(args.project, Path(args.root).absolute(), Path(args.index).absolute(),
                      tuple(args.exclude))
        access = Access(scope, frozenset({"read", "verify", *WRITES}), args.mode)
        if op in WRITES:
            answer = LocalBuilder(access, extractors=args.extractors).write(op, write_index=args.write_index)
        else:
            options = {k: v for k, v in vars(args).items()
                       if k in ("symbol", "verify", "depth", "budget", "limit", "include_related")}
            answer = LocalReader(access, extractors=args.extractors).query(op, **options)
    encoding = sys.stdout.encoding or "utf-8"
    if args.json:
        print(json.dumps(answer, ensure_ascii=encoding != "utf-8", separators=(",", ":")))
    else:
        print(_human(answer).encode(encoding, "backslashreplace").decode(encoding))
    return answer["code"]
