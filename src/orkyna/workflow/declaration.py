"""Plan F16 sans autorité. Les ressources sont encore des alias publics."""

from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from ..evaluation.validation import alias, bounded, fields, items, number, require, unique
from ..portable import PortableRole, _read, load_portable
from ..project import parse_toml, valid_name
from ..skill_files import LocalSkills, _safe
from ..skills import Catalogue, catalogues
from .model import Plan, Task


MAX_TASKS = 64
MAX_LAUNCHES = 128
OPERATIONS = ("workspace.read", "workspace.search")


@dataclass(frozen=True)
class Workflow:
    id: str
    mode: str
    plan: Plan
    profiles: Mapping[str, PortableRole]
    catalogues: Mapping[str, Catalogue]
    max_parallel: int
    max_launches: int
    distinct_actors: bool
    budget: int | None
    comparison: tuple[str, str] | None
    shared_results: Mapping[str, tuple[str, ...]]

    @property
    def targets(self):
        return sorted({n for t in self.plan.tasks for n in t.resources})

    @property
    def required(self):
        required = {t.id for t in self.plan.tasks if t.required}
        for task in reversed(self.plan.tasks):
            if task.id in required:
                required.update(task.depends)
        return required

    def inspect(self):
        layers, levels, tasks = [], {}, []
        for task in self.plan.tasks:
            level = 1 + max((levels[n] for n in task.depends), default=-1)
            levels[task.id] = level
            if len(layers) == level:
                layers.append([])
            layers[level].append(task.id)
            catalogue = self.catalogues[task.role]
            tasks.append(dict(id=task.id, role=task.role, operation=task.operation,
                              targets=list(task.resources), depends=list(task.depends),
                              shared_results=list(self.shared_results[task.id]), deliverable=task.request_id,
                              required=task.id in self.required, independent=task.independent,
                              distinct_from=list(task.distinct_from), problem=task.problem,
                              cycle=task.cycle, criterion=task.criterion,
                              skills_required=[c.name for c in catalogue.skills if c.required],
                              skills_available=[c.name for c in catalogue.skills],
                              skills_missing=list(catalogue.missing_optional), skills_active=[]))
        return dict(schema_version="orkyna.workflow.plan/1", id=self.id, mode=self.mode,
                    launches=0, runtime_verified=False, layers=layers, tasks=tasks,
                    aliases=dict(self.plan.aliases), max_parallel=self.max_parallel,
                    distinct_actors=self.distinct_actors, budget=self.budget,
                    max_launches=self.max_launches, effects=["read"],
                    summary=(dict(kind="compare_series", actual=self.comparison[0],
                                  expected=self.comparison[1]) if self.comparison else dict(kind="collect")),
                    needs=["delegate", "mandates", "offers", "versions", "observer"]
                    + (["cost_bounds"] if self.budget is not None else [])
                    + (["parallel_for_overlap"] if self.max_parallel == 2 else []))


def checked_path(value):
    path = Path(value)
    require(path.name and all(_safe(s) for s in path.parts if s != path.anchor), "invalid_path")
    return value


def _name(value):
    require(valid_name(alias(value)), "invalid_name")
    return value


def _unambiguous(names):
    seen = {}
    for name in names:
        require(seen.setdefault(name.casefold(), name) == name, "ambiguous_identifier")


def _flag(row, key, default=False):
    value = row.get(key, default)
    require(type(value) is bool, "invalid_flag")
    return value


def _task(row, roles, mode):
    fields(row, ("id", "role", "operation", "targets", "criterion"),
           ("depends", "required", "independent", "distinct_from", "problem", "cycle",
            "deliverable", "fields"))
    name, role = _name(row["id"]), _name(row["role"])
    op = row["operation"]
    require(role in roles and roles[role].mode == mode and roles[role].permissions == ("read",)
            and op in OPERATIONS and op in roles[role].tools, "incompatible_role")
    for key in ("targets", "depends", "distinct_from", "fields"):
        unique(row.get(key, []), _name)
    require(row["targets"], "empty_targets")
    for key in ("problem", "deliverable"):
        if key in row:
            _name(row[key])
    criterion = row["criterion"]
    if criterion == "facts":
        require(row.get("fields") and len(row["fields"]) <= 16, "missing_fields")
        _unambiguous(row["fields"])
        # La liste des champs fait partie du livrable et de l'identité F06.
        criterion += ":" + ",".join(sorted(row["fields"]))
    else:
        require(criterion == "series" and "fields" not in row, "invalid_criterion")
    return Task(name, op, role, tuple(row["targets"]), ("read",), criterion,
                depends=tuple(row.get("depends", [])), required=_flag(row, "required", True),
                independent=_flag(row, "independent"), distinct_from=tuple(row.get("distinct_from", [])),
                problem=row.get("problem"), cycle=row.get("cycle"), request_id=row.get("deliverable"))


def _compile(data, profiles, root):
    bounded(data)
    fields(data, ("schema_version", "id", "mode", "tasks", "summary"),
           ("max_parallel", "max_launches", "budget", "distinct_actors"))
    require(data["schema_version"] == "orkyna.workflow/1", "invalid_version")
    mode = data["mode"]
    require(mode in ("collaborative", "autonomous"), "invalid_mode")
    tasks = [_task(row, profiles, mode) for row in items(data["tasks"], MAX_TASKS)]
    require(tasks and any(t.required for t in tasks), "empty_workflow")
    require(len({t.id.lower() for t in tasks}) == len(tasks), "ambiguous_task")
    _unambiguous(t.problem for t in tasks if t.problem)
    _unambiguous(t.request_id for t in tasks if t.request_id)
    targets = {n for t in tasks for n in t.resources}
    require(len({n.lower() for n in targets}) == len(targets) <= 128, "ambiguous_target")
    plan = Plan(tuple(tasks))
    aliases = dict(plan.aliases)
    # F06 ajoute les arêtes distinct_from. Seules les données explicitement
    # demandées dans depends doivent traverser le port de délégation.
    shared = {t.id: set() for t in plan.tasks}
    for row in data["tasks"]:
        name = aliases.get(row["id"], row["id"])
        shared[name].update(aliases.get(n, n) for n in row.get("depends", []))
    summary = data["summary"]
    fields(summary, ("kind",), ("actual", "expected"))
    comparison = None
    if summary["kind"] == "compare_series":
        fields(summary, ("kind", "actual", "expected"))
        comparison = tuple(aliases.get(_name(summary[k]), summary[k]) for k in ("actual", "expected"))
        series = {t.id for t in plan.tasks if t.required and t.criterion == "series"}
        require(len(set(comparison)) == 2 and set(comparison) <= series, "invalid_comparison")
    else:
        require(summary == {"kind": "collect"}, "invalid_summary")
    selected = {t.role: profiles[t.role] for t in plan.tasks}
    require(root is None or all(r.schema_version == 3 for r in selected.values()), "skills_require_v3")
    cards = catalogues(selected, LocalSkills(checked_path(root) if root is not None else None))
    return Workflow(_name(data["id"]), mode, plan, MappingProxyType(selected), MappingProxyType(cards),
                    number(data.get("max_parallel", 1), 1, 2),
                    number(data.get("max_launches", len(plan.tasks)), 1, MAX_LAUNCHES),
                    _flag(data, "distinct_actors"), number(data["budget"]) if "budget" in data else None,
                    comparison, MappingProxyType({k: tuple(sorted(v)) for k, v in shared.items()}))


def load_workflow(workflow, profiles, skills_root=None) -> Workflow:
    try:
        data = parse_toml(_read(checked_path(workflow)).decode("utf-8"))
        return _compile(data, load_portable(checked_path(profiles)), skills_root)
    except (ValueError, TypeError, OSError, RuntimeError, OverflowError):
        # Ni chemins, ni extraits du TOML ou valeurs fournis par un profil.
        raise ValueError("invalid_workflow") from None
