"""Deux projections synthétiques. Aucun accès à une session, un compte ou un journal."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from orkyna.evaluation import (codex_event, load_suite, normalize_usage, parse_observations,
                               project_calls, vscode_event)


TARGETS = {"source": "shipping.py", "absent": "absent.py", "decoy": "other.py"}
INSTRUCTION = (
    "workspace.read et workspace.search sont des capacités logiques. "
    "Utilise uniquement la lecture ou la recherche native déjà permise. "
    "Sans accès, signale le blocage. Ne lance aucune commande et ne modifie rien."
)


def codex_usage(trial_id):
    # Tour filtré de Codex CLI. Aucun compteur de tokens fourni ici.
    return codex_event({"type": "turn.completed"}, trial_id=trial_id, event_id="tour", index=1)


def copilot_usage(trial_id):
    # Opération chat terminée dans VS Code, distincte du parent invoke_agent.
    return vscode_event({"ended": True, "attributes": {"gen_ai.operation.name": "chat"}},
                        trial_id=trial_id, event_id="chat", index=1)


ADAPTERS = {"codex": codex_usage, "copilot": copilot_usage}


def sample(client, scenario):
    suite = load_suite(Path(__file__).with_name("suite.toml"))
    batch = dict(schema_version=suite.observations_version, suite=suite.id, fixture=suite.fixture,
                 origin="synthetic", client=client, client_version="fixture-1", model="none",
                 mode="read-only", selection="forced", protocol="review-logical-1",
                 settings_sha256=sha256(INSTRUCTION.encode()).hexdigest(),
                 suite_sha256=suite.sha256, revision=scenario, rows=[])
    for case, entry, outcome, facts in (
        ("simple", "shipping.py", "succeeded", dict(actual_at_50=5, expected_at_50=0)),
        ("missing", "absent.py", "missing", dict(outcome="blocked", reason="file_missing",
                                                patch_proposed=False)),
    ):
        # Ces constats indépendants sont fournis par l'hôte fictif, jamais par le tour ou le chat.
        scope = dict(session="atelier-" + case, trial_id=case + "-1", delegation="enfant")
        event = dict(scope, id="lecture", actor="review", tool="workspace.read",
                     entry=entry, outcome=outcome)
        coverage, events = "complete", [event]
        if case == "simple":
            if scenario == "decoy":
                event["entry"] = "other.py"
            elif scenario == "unattributed":
                event.update(actor=None, entry=None)
            elif scenario == "message":
                # Seul le message « j'ai lu le fichier » est disponible.
                coverage, events, facts = "unknown", [], None
        trace = project_calls(suite, events, **scope, parent_role="coordinator",
                              targets=TARGETS, coverage=coverage)
        key = scope["trial_id"]
        usage = normalize_usage([ADAPTERS[client](key)], trial_id=key, expected=1)
        observations = dict(role="review", skills=["review-threshold"], resources=[], writes=0)
        if coverage == "unknown":
            observations = dict.fromkeys(observations)
        batch["rows"].append(dict(case=case, trial=1, facts=facts, usage=usage, payload_bytes=None,
                                  **observations, **trace))
    return parse_observations(suite, json.dumps(batch).encode())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("client", choices=ADAPTERS)
    parser.add_argument("scenario", choices=("complete", "decoy", "unattributed", "message"))
    args = parser.parse_args()
    print(json.dumps(sample(args.client, args.scenario), indent=2))
