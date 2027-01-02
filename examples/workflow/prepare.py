"""Préparer les deux recettes J16 hors ligne, sans activer de profil ni de client."""

import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile, ZipInfo

import orkyna
from orkyna.output import create_tree
from orkyna.render import render_portable
from orkyna.workflow import load_workflow

from local import POLICY, SOURCE, TARGETS


ROOT = Path(__file__).resolve().parent
CLIENTS = {"T104": "codex", "T105": "copilot"}
REQUEST = (
    "Vérifie les frais de livraison aux montants 49, 50 et 51. Compare le code à la règle, "
    "propose les tests utiles et signale les écarts. Ne change aucun fichier."
)
NOTICE = """# {case} · {client} · Non exécuté

Archive de l’opérateur. Ne jamais ouvrir ce dossier comme espace du client.
Consulter docs/contracts/recettes-j16.md avant toute utilisation. Exiger une
autorisation distincte, un atelier éphémère, des droits de lecture limités
par rôle et des bornes de coût vérifiées. Arrêter si un prérequis manque.

{specific}

Conserver hote/ hors de portée de tous les agents. Seul le lecteur contrôlé
peut servir le contenu de source à review et de policy à test. Les deux
candidats sont inactifs. Vérifier leurs empreintes et leur découverte dans
l’atelier. Utiliser parent.txt une fois, seulement après ces contrôles.
Noter les observations filtrées dans une copie privée de hote/releve.json.
Un champ null signifie inconnu. Retirer seulement les copies introduites
restées identiques. Comparer les inventaires même après un incident.
"""
STEPS = {
    "T104": "Codex CLI 0.180.0 est la version candidate. Vérifier le schéma App Server.\n"
            "La définition expérimentale hote/outil.json ne fournit aucun transport.",
    "T105": "Dans VS Code, constater le moteur Copilot et la délégation par task.\n"
            "Local, une passation manuelle et un parent inconnu restent distincts.\n"
            "L’alias read seul ne limite pas la portée des lectures.",
}


def encoded(data):
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()


def tool_spec():
    # Forme FunctionDynamicToolSpec expérimentale de Codex CLI 0.180.0.
    return dict(type="function", name="orkyna_read",
                description="Lire uniquement l’alias autorisé de ta mission.",
                inputSchema=dict(type="object", additionalProperties=False, required=["alias"],
                                 properties={"alias": dict(type="string", enum=sorted(TARGETS))}))


def kit(case, workflow):
    client = CLIENTS[case]
    rendered, _ = render_portable(workflow.profiles, client)
    files = {"candidats/" + Path(name).name: data for name, data in rendered.items()}
    files["LISEZMOI.md"] = NOTICE.format(case=case, client=client, specific=STEPS[case]).encode()
    if case == "T104":
        files["hote/outil.json"] = encoded(tool_spec())

    tasks = []
    instructions = [REQUEST, "", "Parcours shipping-review. Délègue exactement ces deux missions indépendantes."]
    content = {"source": SOURCE, "policy": POLICY}
    for task in workflow.plan.tasks:
        alias, = task.resources
        candidate = workflow.profiles[task.role].targets[client].name
        files[f"hote/{alias}/{TARGETS[alias]}"] = content[alias].encode()
        instructions.append(f"- {candidate} ({task.id}) lit seulement {alias} avec le lecteur autorisé.")
        tasks.append(dict(task=task.id, role=task.role, candidate=candidate, target=alias,
                          candidate_loaded=None, actor_distinct=None, role_observed=None,
                          child_observed=None, parent_matched=None, start_offset_ms=None, end_offset_ms=None,
                          reader_requested=None, reader_completed=None, coverage=None, writes=None,
                          response_valid=None, cost=None, usage=None, stop_requested=None, stop_confirmed=None))
    instructions.extend([
        "Ne lis rien toi-même. Ne transmets ni contexte privé ni résultat d’une mission à l’autre.",
        "Aucune commande, exécution de code, modification ou délégation supplémentaire.",
        "Si un rôle ou son lecteur manque, arrête et signale la limite. Ne remplace pas un rôle.",
        "Attends les deux réponses JSON indépendantes. L’hôte contrôle et consolide les résultats.",
    ])
    files["parent.txt"] = ("\n".join(instructions) + "\n").encode()
    files["hote/releve.json"] = encoded(dict(
        case=case, expected_engine=client, workflow=workflow.id, status="not_run",
        prerequisites=dict(authorized=None, isolated=None, account_available=None, trusted_workspace=None,
                           surface=None, engine_observed=None, model=None, client_version=None, interface_version=None,
                           transport_available=None, reader_confined=None, delegation_available=None,
                           mandates_verified=None, cost_bounds_verified=None, observation_available=None),
        inventory=dict(before=None, introduced=None, after=None, removed_only_unchanged=None),
        tasks=tasks, execution=None, automatic_delegation=None, attribution=None,
        overlapping_execution=None, limits=None, cleanup_verified=None,
    ))
    files["SHA256SUMS"] = "".join(f"{sha256(data).hexdigest()}  {name}\n"
                                  for name, data in sorted(files.items())).encode()
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        for name, data in sorted(files.items()):
            info = ZipInfo(name)
            info.create_system = 3
            archive.writestr(info, data)
    return buffer.getvalue()


def prepare():
    workflow = load_workflow(ROOT / "workflow.toml", ROOT / "profiles.toml")
    if (workflow.id != "shipping-review" or
            [(t.id, t.role, t.resources, t.operation) for t in workflow.plan.tasks] != [
                ("inspect", "review", ("source",), "workspace.read"),
                ("tests", "test", ("policy",), "workspace.read")]):
        raise ValueError("unexpected_workflow")
    return {f"{case}-{client}.zip": kit(case, workflow) for case, client in CLIENTS.items()}


def workshops(kits):
    files = {}
    package = Path(orkyna.__file__).resolve().parent
    runtime = BytesIO()
    with ZipFile(runtime, "w") as archive:
        for folder in ("", "evaluation", "workflow", "history", "memory"):
            for path in sorted((package / folder).glob("*.py")):
                if path.resolve(strict=True) != path:
                    raise ValueError("redirected_runtime")
                archive.writestr(ZipInfo("orkyna/" + path.relative_to(package).as_posix()), path.read_bytes())
    workflow = load_workflow(ROOT / "workflow.toml", ROOT / "profiles.toml")
    for case, client in CLIENTS.items():
        prefix = case + "/"
        agents = ".codex/agents/" if client == "codex" else ".github/agents/"
        with ZipFile(BytesIO(kits[f"{case}-{client}.zip"])) as archive:
            host = {"case": case, "prompt": archive.read("parent.txt").decode(),
                    "copies": {a: archive.read(f"hote/{a}/{name}").decode() for a, name in TARGETS.items()},
                    "instructions": {}}
            for role in workflow.profiles.values():
                target = role.targets[client]
                host["instructions"][target.name] = role.instructions.body
                files[prefix + "workspace/" + agents + target.filename] = archive.read("candidats/" + target.filename)
            if client == "codex":
                host["tool"] = json.loads(archive.read("hote/outil.json"))
            files[prefix + "releve.json"] = archive.read("hote/releve.json")
        for directory in ("home", "user-data", "extensions"):
            files[prefix + directory + "/.keep"] = b""
        files[prefix + "engine/inputs.json"] = encoded(dict(case=case, copies=host.pop("copies")))
        del host["instructions"]
        files[prefix + "engine/orkyna.zip"] = runtime.getvalue()
        for name in ("bridge.py", "clients.py", "workflow.toml", "profiles.toml"):
            files[prefix + "engine/" + name] = (ROOT / name).read_bytes()
        files[prefix + "isolate.sh"] = (ROOT / "isolate.sh").read_text(encoding="utf-8").encode()
        files[prefix + "transport.test.cjs"] = (ROOT / "transport.test.cjs").read_bytes()
        files[prefix + "extension/host.json"] = encoded(host)
        files[prefix + "extension/transport.cjs"] = (ROOT / "transport.cjs").read_bytes()
        files[prefix + "extension/package.json"] = encoded(dict(
            name="orkyna-" + case.lower(), publisher="orkyna", version="1.0.0",
            engines={"vscode": "^1.151.0"}, main="./transport.cjs",
            capabilities={"untrustedWorkspaces": {"supported": False}},
            contributes={"commands": [{"command": "orkyna." + case, "title": "Orkyna · " + case}]}))
        files[prefix + "inventaire.json"] = encoded({
            k[len(prefix):]: sha256(v).hexdigest() for k, v in files.items() if k.startswith(prefix)})
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Calculer les empreintes en mémoire")
    mode.add_argument("--out", help="Créer un dossier local neuf pour les deux archives")
    mode.add_argument("--workshops", help="Préparer deux ateliers VS Code dans un dossier neuf")
    args = parser.parse_args()
    try:
        files = prepare()
        if args.workshops is not None:
            files = workshops(files)
        if not args.check:
            destination = args.workshops if args.workshops is not None else args.out
            create_tree(Path.cwd().resolve(), destination, files, Path(orkyna.__file__).resolve().parent)
    except (OSError, ValueError):
        parser.error("Préparation impossible. Vérifier les sources et la destination neuve.")
    print(json.dumps(dict(status="not_run", launches=0, runtime_verified=False,
                          sha256={k: sha256(v).hexdigest() for k, v in files.items()})))


if __name__ == "__main__":
    main()
