"""Deux racines temporaires, deux cartes et un trajet, sans dépendance optionnelle."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
import tomllib

FILES = {
    "front": {
        "edge.py": "from transport import send\ndef get_total():\n    return send('GET', '/api/total')\n",
        "view.py": "from edge import get_total\ndef render_total():\n    return get_total()\n",
        "guide.txt": "get_total compute_total GET /api/total\n",
    },
    "back": {
        "edge.py": "from pricing import compute_total\ndef get_total():\n    return compute_total()\n",
        "pricing.py": "def compute_total():\n    return 40 + 2\n",
        "openapi.json": '{"openapi":"3.1.1","paths":{"/api/total":{"get":{"operationId":"readTotal"}}}}',
    },
}


def prepare(base, contract=False):
    (base / "maps").mkdir()
    config = base / "workspace.toml"
    doc = Path(__file__).with_name(config.name).read_text(encoding="utf-8")
    if contract:
        doc = doc.replace('"declared"', '"openapi"') + '''
contract = "openapi.json"
operation_id = "readTotal"
method = "GET"
path = "/api/total"
'''
    config.write_bytes(doc.encode())
    for project in tomllib.loads(doc)["projects"]:
        root = base / project["root"]
        root.mkdir(parents=True)
        for name, body in FILES[project["id"]].items():
            (root / name).write_bytes(body.encode())
    return config


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, help="Exécutable installé à essayer.")
    parser.add_argument("--contract", action="store_true")
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    command = [args.cli.resolve(strict=True)] if args.cli else [sys.executable, "-B", "-m", "orkyna"]
    with TemporaryDirectory(prefix="orkyna-workspace-") as directory:
        base = Path(directory).resolve()
        config = prepare(base, args.contract)
        for project in tomllib.loads(config.read_text(encoding="utf-8"))["projects"]:
            subprocess.run([*command, "map", "build", "--project", project["id"],
                            "--extractors", project["extractors"], "--root", base / project["root"],
                            "--index", base / project["index"], "--write-index", "--json"],
                           check=True, stdout=subprocess.PIPE)
        start = perf_counter()
        raw = subprocess.check_output([*command, "map", "workspace", "workset", "--workspace", config,
                                       "--project", "back", "--symbol", "pricing.compute_total",
                                       "--verify", "--json", *(["--allow-contracts"] if args.contract else [])])
        if args.measure:
            print(json.dumps(dict(elapsed_ms=round((perf_counter() - start) * 1000, 2),
                                  response_bytes=len(raw), **json.loads(raw)["metrics"])), file=sys.stderr)
        sys.stdout.buffer.write(raw)


if __name__ == "__main__":
    main()
