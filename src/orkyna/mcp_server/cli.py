"""Une instance locale, un mandat Mentor et une seule destination d'index."""

import argparse
from importlib import metadata, util
import os
from pathlib import Path
import sys

from ..codemap import Access, LocalReader, MapError, Scope
from ..codemap.files import locations, regular
from ..output import OutputError
from .tools import MapTools


def _transport(root):
    # Comme pour les grammaires Map, refuser une substitution par le projet.
    for package in ("mcp", "mcp-types"):
        name = package.replace("-", "_")
        spec = util.find_spec(name)
        if not spec or not spec.origin:
            raise ImportError
        origin = Path(spec.origin).resolve()
        dist = metadata.distribution(package)
        if (dist.version != "2.4.1" or origin.is_relative_to(root)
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
        command.add_argument("--" + name, required=True)
    command.add_argument("--extractors", choices=("python", "web", "generic"), default="python")
    command.add_argument("--exclude", action="append", default=[], metavar="NOM")
    command.add_argument("--allow-verify", action="store_true",
                         help="Permettre de relire et hacher les sources sur demande.")
    command.add_argument("--allow-candidates", action="store_true",
                         help="Permettre les occurrences en mode generic avec --allow-verify.")
    args = parser.parse_args(argv)
    try:
        if not args.root.strip() or not args.index.strip():
            raise MapError("invalid_scope", 2)
        scope = Scope(args.project, Path(args.root).absolute(), Path(args.index).absolute(),
                      tuple(args.exclude))
        reader = local_reader(scope, args.extractors, args.allow_verify, args.allow_candidates)
    except (OSError, OutputError, MapError, ValueError, RuntimeError) as error:
        print(error.reason if isinstance(error, MapError) else "unsafe_path", file=sys.stderr)
        return 2
    try:
        serve = _transport(scope.root)
    except (ImportError, OSError, RuntimeError, ValueError):
        print("mcp_unavailable — vérifier l’installation isolée de orkyna[mcp].", file=sys.stderr)
        return 2
    try:
        serve(MapTools(reader), sys.stdin.buffer, sys.stdout.buffer)
    except (BrokenPipeError, KeyboardInterrupt):
        pass
    except Exception:
        print("mcp_transport_error", file=sys.stderr)
        return 1
    return 0
