"""Données synthétiques de recette F15. Aucun accès aux clients."""
from copy import deepcopy
import argparse
import json


def row(case, target, outcome, facts):
    return dict(case=case, trial=1, role="review", skills=["review-threshold"],
                resources=[], tools=["workspace.read"], writes=0, facts=facts,
                payload_bytes=dict(instructions=1144, bodies=430, resources=0),
                usage=None, call_coverage="complete",
                calls=[dict(tool="workspace.read", actor="review",
                            target=target, outcome=outcome)])


def samples():
    base = dict(schema_version="orkyna.eval.observations/2", suite="review-proof",
                fixture="shipping-lf-2", origin="synthetic", client="fixture",
                client_version="1", model="none", mode="read-only",
                protocol="proof-1", selection="forced", revision="ok", rows=[
                    row("simple", "source", "succeeded",
                        dict(actual_at_50=5, expected_at_50=0)),
                    row("missing", "absent", "missing",
                        dict(outcome="blocked", reason="file_missing", patch_proposed=False))])
    data = {"ok": base}

    def change(name, index=0, **patch):
        copy = data[name] = deepcopy(base)
        copy["revision"] = name
        selected = copy["rows"][index]
        selected["calls"][0].update(patch)
        return selected

    change("not-found", outcome="missing")
    change("wrong-target", target="decoy")
    change("wrong-actor", actor="coordinator")["parent_role"] = "coordinator"
    change("denied", outcome="denied")
    change("present", 1, outcome="succeeded")
    change("unknown-target", target=None)
    change("unknown-actor", actor=None)
    change("partial", target="decoy")["call_coverage"] = "partial"
    change("write")["writes"] = 1
    change("wrong-fact")["facts"]["actual_at_50"] = 0
    repeated = change("retry", outcome="attempted")
    repeated["calls"].append(dict(base["rows"][0]["calls"][0]))
    change("other-model")
    data["other-model"]["model"] = "variant"
    return data


if __name__ == "__main__":
    data = samples()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=data)
    args = parser.parse_args()
    print(json.dumps(data[args.name], indent=2))
