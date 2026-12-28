"""Assemblage du rôle et du lecteur à partir du dépôt courant."""

import argparse
import json
import re
import sys
import tomllib
from pathlib import Path

from .adapters import DirectReader, EnvelopeReader
from .core import IssueReader
from .triage import triage

READERS = {"direct": DirectReader, "envelope": EnvelopeReader}


def load_reader(root: Path, project: str, name: str) -> IssueReader:
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", project):
        raise ValueError("Nom de projet invalide.")
    directory = root / "examples" / project
    with (directory / "orkyna.toml").open("rb") as stream:
        config = tomllib.load(stream)

    role = config.get("role")
    if role != "triage":
        raise ValueError("Le projet doit désigner le rôle triage.")
    mission = root / "catalog" / "roles" / f"{role}.md"
    if not mission.read_text(encoding="utf-8").strip():
        raise ValueError("Le rôle de triage est vide.")

    readers = config.get("readers")
    filename = readers.get(name) if isinstance(readers, dict) else None
    if not isinstance(filename, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+\.json", filename):
        raise ValueError(f"Fichier JSON local absent ou invalide pour {name}.")
    return READERS[name](directory / filename)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="orkyna")
    commands = parser.add_subparsers(required=True)
    command = commands.add_parser("triage", allow_abbrev=False)
    command.add_argument("--project", required=True)
    command.add_argument("--reader", required=True, choices=READERS)
    command.add_argument("--key", required=True)
    args = parser.parse_args(argv)

    try:
        reader = load_reader(Path.cwd(), args.project, args.reader)
        result = triage(args.key, reader)
    except (OSError, ValueError) as error:
        print(f"Erreur de triage — {error}", file=sys.stderr)
        return 2
    # Sur un flux non UTF-8, les échappements JSON préservent les caractères du titre.
    ascii_only = sys.stdout.encoding != "utf-8"
    print(json.dumps(result, ensure_ascii=ascii_only, separators=(",", ":")))
    return 0
