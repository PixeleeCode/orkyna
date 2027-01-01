"""Sonde statique des textes effectivement produits par F12/F13."""

import tomllib

from .. import skills
from ..portable import load_portable, select_roles
from ..render import render_portable
from .validation import require


def probe(profiles, skills_root, role, name=None, resource=None):
    require(name is not None or resource is None, "skill_required")
    roles = select_roles(load_portable(profiles), role)
    current = roles[role]
    require(current.schema_version == 3, "profiles_v3_required")
    catalogues = skills.catalogues(roles, skills.LocalSkills(skills_root))
    files, rows = render_portable(roles, "both", catalogues=catalogues)
    catalogue = catalogues[role]
    bodies = resources = 0
    args = profiles, role, skills_root, name
    if name is not None:
        bodies = len(skills.load(*args, catalogue=catalogue).body.encode())
    if resource is not None:
        resources = len(skills.resource(*args, resource, catalogue=catalogue).content.encode())
    targets = {}
    for row in rows:
        disk = files[row["file"]]
        text = disk.decode()
        if row["target"] == "codex":
            text = tomllib.loads(text)["developer_instructions"]
        else:
            text = text.partition("\n---\n")[2]
        instructions = len(text.encode())
        targets[row["target"]] = dict(disk_bytes=len(disk), instructions=instructions,
                                      catalogue_bytes=instructions - len(current.instructions.body.encode()),
                                      bodies=bodies, resources=resources,
                                      payload_bytes=instructions + bodies + resources)
    return dict(schema_version="orkyna.eval.probe/1", source="static", runtime_verified=False,
                role=role, unit="bytes", targets=targets)
