"""Jeux de recette de la CLI. Les résultats attendus ne sont jamais confiés aux rôles."""

from copy import deepcopy


def scenarios(base):
    def edit(task, **changes):
        data = deepcopy(base)
        data["replies"][task].update(changes)
        return data

    def change_call(**changes):
        return edit("inspect", calls=[dict(base["replies"]["inspect"]["calls"][0], **changes)])

    facts = base["replies"]["tests"]["facts"]
    yield "nominal", base, "COMPLETE", 2, 2
    yield "ordre", dict(base, return_order=["inspect", "tests"]), "COMPLETE", 2, 2
    yield "série", dict(base, parallel=False), "COMPLETE", 2, 1
    yield "délégation", dict(base, delegate=False), "BLOCKED", 0, 0
    yield "mandat", dict(base, grants=[]), "BLOCKED", 0, 0
    yield "offre", dict(base, offers=base["offers"][:1]), "BLOCKED", 1, 1
    yield "parent", change_call(actor="coordinator"), "FAILED", 2, 2
    yield "cible", change_call(target="policy"), "FAILED", 2, 2
    yield "refus", change_call(outcome="denied"), "FAILED", 2, 2
    yield "acteur", change_call(actor=None), "INCOMPLETE", 2, 2
    yield "couverture", edit("inspect", call_coverage="partial", writes=None), "INCOMPLETE", 2, 2
    yield "écriture", edit("inspect", writes=1), "POLICY_FAILURE", 2, 2
    yield "clés", edit("tests", facts=dict(facts, inputs=[49, 50, 52])), "FAILED", 2, 2
    yield "exécution", edit("tests", facts=dict(facts, executed=True)), "FAILED", 2, 2
    yield "coût", edit("inspect", cost=None), "INCOMPLETE", 2, 2
