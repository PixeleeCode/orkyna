"""Une instance Mentor pour une carte ou un espace explicitement choisi."""

import argparse
from importlib import metadata, util
import os
from pathlib import Path
import sys

from ..codemap import Access, LocalReader, MapError, Scope, WorkspaceReader
from ..codemap.files import locations, regular
from ..output import OutputError
from .tools import MapTools
from .workspace import WorkspaceTools


def _transport(*roots):
    # Comme pour les grammaires Map, refuser une substitution par le projet.
    for package in ("mcp", "mcp-types"):
        name = package.replace("-", "_")
        spec = util.find_spec(name)
        if not spec or not spec.origin:
            raise ImportError
        origin = Path(spec.origin).resolve()
        dist = metadata.distribution(package)
        if (dist.version != "2.4.1" or any(origin.is_relative_to(root) for root in roots)
                or origin != dist.locate_file(name + "/__init__.py").resolve()):
            raise ImportError
    from .stdio import serve
    return serve


def local_reader(scope, extractors, allow_verify, allow_candidates=False):
    if allow_candidates and (not allow_verify or extractors != "generic"):
        raise MapError("invalid_request", 2)
    identity, parent = locations(scope)
    try:
        regular(scope.index)
    except FileNotFoundError:
        pass  # Une publication extérieure pourra fournir la carte.

    def permit(current, operation):
        if current != scope:
            return False
        if operation == "read":
            actual, folder = locations(current)
            if identity != actual or not os.path.samestat(parent, folder):
                raise MapError("scope_mismatch", 2)
        return True

    grants = {"read", "verify"} if allow_verify else {"read"}
    if allow_candidates:
        grants.add("search")
    return LocalReader(Access(scope, frozenset(grants), permit=permit), extractors=extractors)


def main(argv):
    class Parser(argparse.ArgumentParser):
        def error(self, message):
            self.exit(2, "Arguments MCP invalides. Voir orkyna mcp serve --help.\n")

    parser = Parser(prog="orkyna mcp", allow_abbrev=False)
    command = parser.add_subparsers(required=True).add_parser(
        "serve", allow_abbrev=False, description="Lire un index Map existant sur stdio.")
    for name in ("project", "root", "index"):
        command.add_argument("--" + name)
    command.add_argument("--workspace", help="Fixer un manifeste de confiance au démarrage.")
    command.add_argument("--allow-contracts", action="store_true")
    command.add_argument("--extractors", choices=("python", "web", "generic"))
    command.add_argument("--exclude", action="append", default=[], metavar="NOM")
    command.add_argument("--allow-verify", action="store_true",
                         help="Permettre de relire et hacher les sources sur demande.")
    command.add_argument("--allow-candidates", action="store_true",
                         help="Permettre les occurrences en mode generic avec --allow-verify.")
    args = parser.parse_args(argv)
    try:
        if args.workspace is not None:
            if (any(v is not None for v in (args.project, args.root, args.index, args.extractors))
                    or args.exclude or args.allow_candidates or args.allow_contracts and not args.allow_verify):
                raise MapError("invalid_request", 2)
            workspace = WorkspaceReader.from_file(args.workspace, allow_verify=args.allow_verify,
                                                  allow_contracts=args.allow_contracts)
            workspace.pin()
            roots = [r.access.scope.root for r in workspace.readers.values()]
            tools = WorkspaceTools(workspace)
        else:
            if (not args.project or not (args.root or "").strip() or not (args.index or "").strip()
                    or args.allow_contracts):
                raise MapError("invalid_scope", 2)
            scope = Scope(args.project, Path(args.root).absolute(), Path(args.index).absolute(),
                          tuple(args.exclude))
            reader = local_reader(scope, args.extractors or "python", args.allow_verify, args.allow_candidates)
            roots = [scope.root]
            tools = MapTools(reader)
    except (OSError, OutputError, MapError, ValueError, RuntimeError) as error:
        print(error.reason if isinstance(error, MapError) else "unsafe_path", file=sys.stderr)
        return 2
    try:
        serve = _transport(*roots)
    except (ImportError, OSError, RuntimeError, ValueError):
        print("mcp_unavailable — vérifier l’installation isolée de orkyna[mcp].", file=sys.stderr)
        return 2
    try:
        serve(tools, sys.stdin.buffer, sys.stdout.buffer)
    except (BrokenPipeError, KeyboardInterrupt):
        pass
    except Exception:
        print("mcp_transport_error", file=sys.stderr)
        return 1
    return 0
