"""Interface de lecture seule. La CLI ne charge jamais d'adaptateur d'exécution."""

import argparse
import json
import sys

from ..cli import _arguments
from ..project import InvalidProject
from .comparison import compare
from .contracts import load_observations, load_suite
from .measurements import TOKENS
from .scoring import EXIT_CODES, evaluate
from .validation import InvalidEvaluation


def _probe_text(data):
    lines = [f"Sonde statique · {data['role']} · activation non vérifiée"]
    for target, m in data["targets"].items():
        lines.append(f"{target} · {m['payload_bytes']} octets · instructions {m['instructions']} "
                     f"dont catalogue {m['catalogue_bytes']} · corps {m['bodies']} · "
                     f"annexes {m['resources']} · profil sur disque {m['disk_bytes']}")
    return "\n".join(lines)


def _score(data):
    return f"{data['counts']['passed']}/{data['coverage']['planned']}"


def _number(value):
    return "?" if value is None else str(value)


def _change(delta):
    percent = delta["relative"]
    part = "?" if percent is None else f"{percent:+.1%}".replace(".", ",")
    return f"{delta['absolute']:+} ({part})"


def _series(values, unit):
    return (f"{values['count']} mesures · médiane {values['median']} {unit} · "
            f"maximum {values['maximum']} {unit}")


def _action_lines(row):
    coverage = {"complete": "complète", "partial": "partielle", "unknown": "inconnue"}
    status = {"passed": "Action vérifiée", "failed": "Action non conforme",
              "unverified": "Action non vérifiée", "not_run": "Essai non réalisé"}
    outcome = {"succeeded": "succès", "missing": "absence constatée",
               "denied": "accès refusé", "attempted": "tentative"}
    if "call_coverage" in row:
        yield f"  Trace {coverage[row['call_coverage']]} · rôle choisi {row['role'] or 'inconnu'}"
    if row.get("parent_role"):
        yield f"  Parent · {row['parent_role']}"
    for action in row["actions"]:
        yield (f"  {status[action['status']]} · attendu pour {action['actor']} "
               f"· {action['tool']} sur {action['target']} · {outcome[action['outcome']]}")
    if row["status"] == "not_run":
        return
    if not row["calls"]:
        yield ("  Aucun appel" if row["call_coverage"] == "complete"
               else "  Aucun appel attesté · historique incomplet")
    for call in row["calls"] or []:
        yield (f"  Observé · {call['actor'] or 'acteur inconnu'} · {call['tool']} "
               f"sur {call['target'] or 'cible inconnue'} · {outcome[call['outcome']]}")


def summary(data):
    provenance, coverage = data["provenance"], data["coverage"]
    selection = "sélection imposée" if provenance["selection"] == "forced" else "routage libre"
    score = _score(data)
    if "baseline" in data:
        if data["incompatible"]:
            score = f"référence {_score(data['baseline'])} · candidat {score}"
        else:
            score = f"{_score(data['baseline'])} → {score}"
    lines = [f"{data['verdict']} · {score} · {provenance['origin']} · {selection}"]
    for key, label in (("incompatible", "Incompatibilités"), ("regressions", "Régressions"),
                       ("fixes", "Corrections"), ("unstable", "Cas instables"),
                       ("missing_capture", "Capture incomplète")):
        if data.get(key):
            lines.append(label + " · " + ", ".join(data[key]))
    if data["trials"] > 1 or data["min_trials"] > 1:
        lines.append(f"Répétitions · {data['trials']} prévues · minimum {data['min_trials']} · "
                     f"tolérance {data['tolerance_pp']} points · succès par essai {data['passed_by_trial']}")
    changes = {c["case"]: c for c in data.get("changes", [])}
    rows = [(key, r) for key, case in data["cases"].items() for r in case["trials"]]
    priorities = ("failed", "unverified", "not_run", "passed")
    for key, r in sorted(rows, key=lambda x: priorities.index(x[1]["status"])):
        values = r["measurements"]
        detail = ", ".join(r["reasons"]) or "conforme"
        line = f"{key} #{r['trial']} · {detail} · {_number(values.get('payload_bytes'))} octets"
        if key in changes:
            delta = changes[key]["measurements"][r["trial"] - 1]["deltas"]
            for name in ("payload_bytes", *TOKENS):
                if name in delta and delta[name]["absolute"]:
                    line += f" · {name} {_change(delta[name])}"
        lines.append(line)
        if "actions" in r:
            lines.extend(_action_lines(r))
        elif r.get("calls"):
            for name, outcomes in r["calls"].items():
                lines.append(f"  {name} · " + ", ".join(f"{n} {k}" for k, n in outcomes.items()))
        if r.get("reinjections"):
            lines.append(f"  Réinjections · {r['reinjections']}")
        if r.get("usage") and r["usage"]["anomalies"]:
            lines.append("  Usage · " + ", ".join(r["usage"]["anomalies"]))
    for loss in data.get("coverage_losses", []):
        lines.append(f"Perte de preuve · {loss['case']} #{loss['trial']} · " + ", ".join(loss["fields"]))
    count = coverage["planned"]
    lines.append(f"Couverture · {coverage['observed']}/{count} observés · "
                 f"{data['counts']['unverified']} non vérifiés · {data['counts']['not_run']} absents")
    lines.append("Dimensions · " + " · ".join(f"{k} {v['passed']}/{count}"
                                               for k, v in coverage["dimensions"].items()))
    lines.append("Rôles · " + " · ".join(f"{k} {v['counts']['passed']}/{v['planned']}"
                                          for k, v in data["roles"].items()))
    for name, result in coverage["selections"].items():
        lines.append(f"{name} · {result['true_positives']} utiles · {result['extra']} en trop · "
                     f"{result['missing']} omissions")
    volumes = coverage["measurements"]["payload_bytes"]
    if volumes["count"]:
        lines.append("Contexte · " + _series(volumes, "octets"))
    lines.append("Usage en tokens · " + " · ".join(
        f"{k} {coverage['measurements'][k]['count']}/{count} mesurés" for k in TOKENS))
    for name in TOKENS:
        values = coverage["measurements"][name]
        if values["count"]:
            lines.append(name + " · " + _series(values, "tokens"))
    lines.append("Les octets excluent le contexte interne du client. Aucun pic de fenêtre déduit.")
    return "\n".join(lines)


def main(argv):
    parser = argparse.ArgumentParser(prog="orkyna eval", allow_abbrev=False, exit_on_error=False)
    parser.add_argument("action", choices=("run", "compare", "probe"))
    options = dict(run=("suite", "observations"), compare=("suite", "baseline", "candidate"),
                   probe=("profiles", "skills_root", "role"))
    for name in ("suite", "observations", "baseline", "candidate", "profiles",
                 "skills_root", "role", "name", "resource"):
        parser.add_argument("--" + name.replace("_", "-"))
    parser.add_argument("--json", action="store_true")
    args = vars(_arguments(parser, argv))
    action, as_json = args.pop("action"), args.pop("json")
    supplied = {key: value for key, value in args.items() if value is not None}
    required = set(options[action])
    allowed = required | ({"name", "resource"} if action == "probe" else set())
    if not required <= supplied.keys() <= allowed or ("resource" in supplied and "name" not in supplied):
        parser.error("Arguments manquants ou incompatibles.")
    try:
        if action == "probe":
            from .probe import probe
            report = probe(**supplied)
        else:
            suite = load_suite(args["suite"])
            if action == "run":
                report = evaluate(suite, load_observations(suite, args["observations"]))
            else:
                report = compare(suite, load_observations(suite, args["baseline"]),
                                 load_observations(suite, args["candidate"]))
    except (ValueError, OSError, RuntimeError, OverflowError) as error:
        reason = "invalid_input"
        if isinstance(error, InvalidEvaluation):
            reason = str(error)
        elif isinstance(error, InvalidProject) and str(error) in ("skills_unavailable", "skills_incompatible"):
            reason = str(error)
        print(f"Erreur d’évaluation · {reason}", file=sys.stderr)
        return 2
    if as_json:
        output = json.dumps(report, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    else:
        output = _probe_text(report) if action == "probe" else summary(report)
    if hasattr(sys.stdout, "buffer"):
        sys.stdout.buffer.write((output + "\n").encode())
    else:
        print(output)
    return 0 if action == "probe" else EXIT_CODES[report["verdict"]]
