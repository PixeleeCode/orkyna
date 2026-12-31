"""Export explicite du projet fictif fourni par la distribution."""

from importlib import resources
import json
from pathlib import Path

from .output import OutputError, create_tree
from .profiles import parse_profiles
from .project import parse_config


FILES = (
    "catalog/roles/triage.md",
    "examples/sample/orkyna.toml",
    "examples/sample/profiles.toml",
    "examples/sample/direct.json",
    "examples/sample/envelope.json",
    "examples/sample/direct-id.json",
    "examples/sample/envelope-v2.json",
)


def export_sample(out: str) -> None:
    package = resources.files("orkyna")
    bundle = package.joinpath("_sample")
    files = {}
    try:
        for name in FILES:
            resource = bundle.joinpath(*name.split("/"))
            if not resource.is_file() or (
                isinstance(resource, Path) and resource.resolve(strict=True) != resource
            ):
                raise ValueError
            content = resource.read_bytes()
            text = content.decode("utf-8")
            if not text.strip():
                raise ValueError
            if name.endswith("/orkyna.toml"):
                parse_config(text)
            elif name.endswith("/profiles.toml"):
                parse_profiles(text, "triage")
            elif name.endswith(".json"):
                ticket = json.loads(text)
                if not isinstance(ticket, dict) or not ticket:
                    raise ValueError
            files[name] = content
    except (OSError, ValueError, RuntimeError) as error:
        raise OutputError("Ressource absente ou invalide. Réinstaller la wheel locale.") from error
    create_tree(Path.cwd(), out, files, package if isinstance(package, Path) else None)
