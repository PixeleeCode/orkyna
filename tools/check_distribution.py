"""Recette F08 à F17 hors ligne, avec setuptools préinstallé."""

import argparse
from configparser import ConfigParser
from datetime import UTC, datetime, timedelta
from email.parser import BytesParser
import json
import os
from pathlib import Path, PurePosixPath
import runpy
import stat
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import tomllib
from zipfile import ZipFile


ROOT = Path.cwd()
PYTHON = Path(sys.executable)
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
WEB = {"tree-sitter==0.25.2", "tree-sitter-php==0.24.1", "tree-sitter-javascript==0.25.0",
       "tree-sitter-typescript==0.23.2", "tree-sitter-html==0.23.2"}
MCP = {"mcp==2.4.1"}
SKILLS = {"PyYAML==6.0.3"}
EVALS = {"examples/evals/" + name for name in (
    "suite.toml", "README.md", "clean.json", "reference.json", "candidate.json",
    "incomplete.json", "forbidden.json", "different.json",
)}
PROOF = {"examples/evals/proof/" + name for name in (
    "suite.toml", "samples.py", "clients.py", "t89.py", "t89_read.pl",
)}
WORKFLOW = {"examples/workflow/" + name for name in (
    "profiles.toml", "workflow.toml", "simulation.json", "suite.toml", "local.py", "clients.py", "scenarios.py",
    "prepare.py", "transport.cjs", "transport.test.cjs", "bridge.py", "isolate.sh", "windows.py",
)}
SKILLS_DEMO = {"examples/skills-demo/" + path for path in (
    "profiles.toml", "shipping.py", "skills/review-threshold/SKILL.md",
    "skills/review-threshold/references/bounds.md", "skills/review-threshold/assets/report.txt",
    "skills/write-release-note/SKILL.md",
)}
SAMPLE = {
    "catalog/roles/triage.md", "examples/sample/orkyna.toml", "examples/sample/profiles.toml",
    "examples/sample/direct.json", "examples/sample/envelope.json",
    "examples/sample/direct-id.json", "examples/sample/envelope-v2.json",
}
PROFILES = {"codex": "codex/orkyna-triage.toml", "copilot": "copilot/orkyna-triage.agent.md"}
PORTABLE = "examples/portable/profiles.toml"
WORKSPACE = {"examples/workspace/workspace.toml", "examples/workspace/demo.py"}
DEMOS = ("demo", "recovery_demo")
PREFIX = "orkyna-0.0.0"
INFO = PREFIX + ".dist-info/"
EGG = "src/orkyna.egg-info/"
MARKER = b"ORKYNA_F08_" + os.urandom(16).hex().encode()
TICKET = {"key": "DEMO-42", "kind": "Bug", "title": "Le filtre perd sa sélection",
          "write_allowed": False}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def environment(work, *, profile="home"):
    home = work / profile
    home.mkdir()
    env = {key: os.environ[key] for key in ("PATH", "SystemRoot", "SystemDrive", "COMSPEC", "LANG", "LC_ALL")
           if key in os.environ}
    for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"):
        env[key] = str(home)
    for key in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "CODEX_HOME", "COPILOT_HOME"):
        env[key] = str(home / key)
    env.update(PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1",
               PIP_NO_INDEX="1", PIP_CONFIG_FILE=os.devnull, PIP_DISABLE_PIP_VERSION_CHECK="1",
               TMPDIR=str(work), TEMP=str(work), TMP=str(work))
    return env


def run(cwd, env, *args, code=0, reason=None):
    result = subprocess.run(args, cwd=cwd, env=env, capture_output=True, timeout=600)
    if result.returncode != code or b"Traceback" in result.stderr:
        raise RuntimeError(f"{Path(args[0]).name} {args[1]} — code {result.returncode} "
                           f"(attendu {code})\n{result.stderr[-1800:].decode(errors='replace')}")
    if reason:
        require(not result.stdout and reason.encode() in result.stderr, f"Refus attendu — {reason}")
    return result.stdout


def source_files():
    names = SAMPLE | SKILLS_DEMO | EVALS | PROOF | WORKFLOW | {PORTABLE, "LICENSE", "README.md", "pyproject.toml", "MANIFEST.in",
                      "tools/check_distribution.py", "docs/architecture/caa.md",
                      "docs/provenance.md", "tests/offline.py", "tests/codemap_fixture.py",
                      "tools/measure_codemap.py", "tools/measure_codemap_web.py",
                      "tests/codemap_web_fixture.py", "tests/mcp_client.py",
                      "tests/codemap_generic_fixture.py", "tools/measure_codemap_generic.py"}
    names.update(WORKSPACE)
    names.update("tests/fixtures/" + Path(n).name for n in PROFILES.values())
    for pattern in ("src/orkyna/*.py", "src/orkyna/history/*.py", "src/orkyna/memory/*.py",
                    "src/orkyna/workflow/*.py", "src/orkyna/codemap/*.py", "src/orkyna/mcp_server/*.py",
                    "src/orkyna/evaluation/*.py", "tests/test*.py", "docs/contracts/*.md"):
        names.update(path.relative_to(ROOT).as_posix() for path in ROOT.glob(pattern))
    require(all((ROOT / n).resolve(strict=True) == ROOT / n for n in names), "Source redirigée")
    return {name: (ROOT / name).read_bytes() for name in names}


def write_files(root, files):
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(content)


def build(root, env, kind, output):
    output.mkdir()
    command = f"import sys, setuptools.build_meta as backend; backend.build_{kind}(sys.argv[1])"
    run(root, env, PYTHON, "-I", "-B", "-c", command, output)
    archive, = output.iterdir()
    return archive


def metadata(files, meta, entry, license_file):
    info = BytesParser().parsebytes(files[meta])
    expected = {"Name": "orkyna", "Version": "0.0.0", "Requires-Python": ">=3.11",
                "License-Expression": "Apache-2.0", "License-File": "LICENSE",
                "Summary": PROJECT["description"]}
    for field, value in expected.items():
        require(info.get_all(field) == [value], f"Métadonnée incorrecte — {field}")
    extras = {"web": WEB, "mcp": MCP, "skills": SKILLS}
    require(sorted(info.get_all("Provides-Extra", [])) == sorted(extras), "Extra inattendu")
    dependencies = info.get_all("Requires-Dist", [])
    for extra, packages in extras.items():
        marker = f'; extra == "{extra}"'
        actual = [dep for dep in dependencies if dep.endswith(marker)]
        require(sorted(actual) == sorted(dep + marker for dep in packages), f"Dépendances {extra}")
    require(len(dependencies) == sum(map(len, extras.values())), "Dépendance d’exécution inattendue")
    config = ConfigParser()
    config.read_string(files[entry].decode())
    require(dict(config["console_scripts"]) == {"orkyna": "orkyna.cli:main"}, "Point d’entrée")
    require(files[license_file] == (ROOT / "LICENSE").read_bytes(), "Licence différente")
    require(all(MARKER not in content for content in files.values()), "Sentinelle incluse")


def extract_sdist(archive, target, sources):
    extra = {"PKG-INFO", "setup.cfg"} | {EGG + n for n in (
        "PKG-INFO", "SOURCES.txt", "dependency_links.txt", "entry_points.txt", "top_level.txt",
        "requires.txt")}
    expected = sources.keys() | extra
    dirs = {str(d) for n in expected for d in PurePosixPath(PREFIX, n).parents if d.parts}
    files = {}
    with tarfile.open(archive, "r:gz") as tar:
        for item in tar:
            if item.isdir() and item.name in dirs:
                continue
            name = item.name.removeprefix(PREFIX + "/")
            require(item.isfile() and item.name == PREFIX + "/" + name
                    and name in expected and name not in files, f"Entrée sdist — {item.name}")
            files[name] = tar.extractfile(item).read()
    require(files.keys() == expected, f"sdist incomplet — {expected - files.keys()}")
    for name, content in sources.items():
        require(files[name] == content, f"Source différente — {name}")
    metadata(files, "PKG-INFO", EGG + "entry_points.txt", "LICENSE")
    # Matérialiser uniquement les fichiers ordinaires validés, sans liens ni chemins libres.
    target.mkdir()
    write_files(target, files)


def check_wheel(archive, sources):
    expected = {name[4:]: data for name, data in sources.items() if name.startswith("src/")}
    expected.update({"orkyna/_sample/" + name: sources[name] for name in SAMPLE})
    names = expected.keys() | {INFO + n for n in (
        "METADATA", "WHEEL", "entry_points.txt", "top_level.txt", "licenses/LICENSE", "RECORD")}
    with ZipFile(archive) as wheel:
        require(len(wheel.namelist()) == len(names) and set(wheel.namelist()) == names,
                f"Contenu wheel — {set(wheel.namelist()) ^ names}")
        require(not any(stat.S_ISLNK(i.external_attr >> 16) for i in wheel.infolist()), "Lien wheel")
        files = {name: wheel.read(name) for name in names}
    for name, content in expected.items():
        require(files[name] == content, f"Module ou ressource différente — {name}")
    metadata(files, INFO + "METADATA", INFO + "entry_points.txt", INFO + "licenses/LICENSE")
    return files


DISCOVER = """
import json, sys, unittest
def ids(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from ids(test)
        else:
            yield test.id()
suite = unittest.defaultTestLoader.discover('tests')
names = sorted(ids(suite))
if 'run' in sys.argv:
    result = unittest.TextTestRunner().run(suite)
    if not result.wasSuccessful() or result.testsRun != len(names):
        sys.exit(1)
    print(json.dumps([names, [test.id() for test, _ in result.skipped]]))
else:
    print(json.dumps(names))
"""


def simulations(reports):
    f06, f07 = (json.loads(reports[name])["scenarios"] for name in DEMOS)
    expected = {"nominal": ("done", "complete"), "no_review": ("blocked", "independent_unavailable"),
                "resume": ("blocked", "reconciliation_required")}
    require(f06.keys() == expected.keys(), "Scénarios F06")
    for name, outcome in expected.items():
        s = f06[name]
        require((s["status"], s["reason"]) == outcome and s["calls"]["dev-A"] == 1, name)
    capture = {"local": 2, "history-A": 1}
    edit = capture | {"dev-A": 1}
    validation = edit | {"history-A": 2, "risk-C": 1, "test-A": 2, "review-B": 2}
    decisions = {
        "capture_unconfirmed": ("blocked", "reconciliation_required", None, capture),
        "capture_verified": ("launch", "authorized", "edit", capture),
        "write_uncertain": ("blocked", "reconciliation_required", "edit", edit),
        "write_confirmed": ("launch", "authorized", "after", edit),
        "selective_validation": ("blocked", "validation_limit", "tests", validation),
    }
    require(f07.keys() == decisions.keys(), "Scénarios F07")
    for name, outcome in decisions.items():
        d = f07[name]["decision"]
        require((d["action"], d["reason"], d["task"], f07[name]["calls"]) == outcome, name)


ORIGIN = """
from importlib.metadata import distribution
from pathlib import Path
import orkyna, orkyna.cli, sys
dist = distribution("orkyna")
entry, = dist.entry_points.select(group="console_scripts", name="orkyna")
if not (Path(sys.prefix) == Path(sys.argv[1]) and sys.prefix != sys.base_prefix
        and Path(orkyna.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
        and entry.load() is orkyna.cli.main and dist.version == "0.0.0"):
    raise RuntimeError("Origine de l’installation")
"""


def tree(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def exercise_portable(work, cli, sources):
    """Essayer le binaire installé dans deux dossiers contenant chacun un seul TOML."""
    expected = {f"{client}/orkyna-{role}.{suffix}"
                for client, suffix in (("codex", "toml"), ("copilot", "agent.md"))
                for role in ("review", "test", "implement")}
    results = []
    for i, filename in enumerate(("mes agents.toml", "déclaration locale")):
        parent = work / f"portable-{i}"
        cwd = parent / "atelier"
        write_files(cwd, {filename: sources[PORTABLE]})
        build = parent / "lots"
        build.mkdir()
        env = environment(parent)
        if i:
            write_files(parent, {n: MARKER for n in (
                "profiles.toml", "voisin/profiles.toml", "voisin/catalog/roles/exemple.md",
                "voisin/.git/config", "voisin/.codex/agents/exemple.toml")})
        # Le seul module du garde-fou refuse le réseau et limite les écritures au lot.
        guard = work / f"garde-{i}"
        write_files(guard, {"sitecustomize.py": sources["tests/offline.py"]})
        env.update(PYTHONPATH=str(guard), ORKYNA_TEST_OUTPUT=str(build), ORKYNA_TEST_NO_TICKET="1")
        args = (cli, "render", "--profiles", filename, "--target", "both")
        plan = json.loads(run(cwd, env, *args, "--explain"))
        require(plan["schema_version"] == "orkyna.profiles.explain/1"
                and len(plan["profiles"]) == 6 and {r["file"] for r in plan["profiles"]} == expected
                and all(r["runtime_verified"] is False for r in plan["profiles"]), "Diagnostic v2")
        dest = build / "profils"
        run(cwd, env, *args, "--out", dest, "--check", code=1)
        require(not list(build.iterdir()), "Écriture au contrôle v2")
        run(cwd, env, *args, "--out", dest)
        run(cwd, env, *args, "--out", dest, "--check")
        files = tree(dest)
        require(files.keys() == expected and all(MARKER not in b for b in files.values()),
                "Candidats autonomes v2")
        require(tree(cwd) == {filename: sources[PORTABLE]} and not list(Path(env["HOME"]).iterdir()),
                "Effet hors du lot v2")
        results.append((plan, files))
    require(results[0] == results[1], "Profils dépendants du dossier ou du nom")
    print(f"{work.name} — six profils v2 autonomes, déplacement et contrôle hors ligne conformes")
    return results[0]


def exercise_skills(work, python, cli, sources, enabled):
    parent = work / "competences"
    cwd = parent / "atelier"
    initial = {n.removeprefix("examples/skills-demo/"): sources[n] for n in SKILLS_DEMO}
    write_files(cwd, initial)
    env = environment(parent)
    guard = parent / "garde"
    write_files(guard, {"sitecustomize.py": sources["tests/offline.py"]})
    env["PYTHONPATH"] = str(guard)
    args = ("--profiles", "profiles.toml", "--skills-root", "skills")
    review = (*args, "--role", "review", "--json")
    # Une dépendance transitive ne doit jamais provoquer un import sur le parcours sans fiche.
    run(cwd, env, python, "-B", "-c",
        "import sys; from orkyna.cli import main; assert main(sys.argv[1:]) == 0; "
        "assert 'yaml' not in sys.modules", "skills", "list", *args, "--role", "test")
    results = []
    if enabled:
        for action, extra, marker in (
            ("list", (), None),
            ("load", ("--name", "review-threshold"), "BORNE-13"),
            ("resource", ("--name", "review-threshold", "--path", "references/bounds.md"), "MATRICE-13"),
        ):
            data = json.loads(run(cwd, env, cli, "skills", action, *review, *extra))
            require(data["schema_version"] == f"orkyna.skills.{action}/1", "Schéma de lecture v3")
            if marker:
                require(marker in data.get("body", data.get("content", "")), "Lecture v3")
            else:
                require([s["name"] for s in data["skills"]] == ["review-threshold"]
                        and data["missing_optional"] == ["check-rounding"], "Filtrage v3")
            results.append(data)
        plan = json.loads(run(cwd, env, cli, "render", *args, "--target", "both", "--explain"))
        require(plan["schema_version"] == "orkyna.profiles.explain/2" and len(plan["profiles"]) == 6,
                "Diagnostic v3")
        results.append(plan)
        name = ("--name", "review-threshold")
        for extra, expected in (((), 1144), (name, 1574),
                                ((*name, "--resource", "references/bounds.md"), 1829),
                                ((*name, "--resource", "assets/report.txt"), 1655)):
            probe = json.loads(run(cwd, env, cli, "eval", "probe", *review, *extra))
            require(probe["source"] == "static" and probe["runtime_verified"] is False
                    and [probe["targets"][k]["payload_bytes"] for k in PROFILES] == [expected] * 2,
                    "Sonde F14")
            results.append(probe)
    else:
        run(cwd, env, cli, "skills", "list", *review, code=2, reason="skills_unavailable")
        run(cwd, env, cli, "eval", "probe", *review, code=2, reason="skills_unavailable")
    require(tree(cwd) == initial and not list(Path(env["HOME"]).iterdir()), "Écriture par skills")
    print(f"{work.name} — profils v3, " + ("lectures vérifiées" if enabled else "absence du parseur vérifiée"))
    return results


def exercise_evaluation(work, python, cli, sources):
    parent = work / "evaluation"
    cwd = parent / "atelier"
    initial = {Path(n).name: sources[n] for n in EVALS}
    invalid = json.loads(initial["clean.json"])
    invalid["rows"].append(invalid["rows"][0])
    initial["invalid.json"] = json.dumps(invalid).encode()
    write_files(cwd, initial)
    env = environment(parent)
    guard = parent / "garde"
    write_files(guard, {"sitecustomize.py": sources["tests/offline.py"]})
    env["PYTHONPATH"] = str(guard)
    args = ("--suite", "suite.toml", "--json")
    results = []
    for name, code, counts in (
        ("clean", 0, (7, 0, 0, 0)), ("reference", 1, (6, 1, 0, 0)),
        ("candidate", 1, (6, 1, 0, 0)), ("incomplete", 3, (5, 0, 1, 1)),
        ("forbidden", 1, (6, 1, 0, 0)),
    ):
        data = json.loads(run(cwd, env, cli, "eval", "run", *args, "--observations", name + ".json", code=code))
        require(data["counts"] == dict(zip(("passed", "failed", "unverified", "not_run"), counts)),
                "Bilan F14")
        results.append(data)
    run(cwd, env, cli, "eval", "run", *args, "--observations", "invalid.json", code=2, reason="invalid")
    for a, b, verdict, lost, fixed, code in (
        ("reference", "candidate", "REGRESSION", ["simple"], ["note"], 1),
        ("candidate", "clean", "PASS", [], ["simple"], 0),
        ("clean", "incomplete", "INCOMPLETE", [], [], 3),
        ("clean", "forbidden", "POLICY_FAILURE", ["missing"], [], 1),
        ("clean", "different", "NON_COMPARABLE", [], [], 3),
        ("clean", "clean", "PASS", [], [], 0),
        ("reference", "reference", "FAIL", [], [], 1),
    ):
        data = json.loads(run(cwd, env, cli, "eval", "compare", *args,
                              "--baseline", a + ".json", "--candidate", b + ".json", code=code))
        require((data["verdict"], data["regressions"], data["fixes"]) == (verdict, lost, fixed),
                "Comparaison F14")
        results.append(data)
    run(cwd, env, python, "-B", "-c",
        "import sys; from orkyna.evaluation import load_suite, load_observations, evaluate, execute; "
        "s = load_suite('suite.toml'); assert evaluate(s, load_observations(s, 'clean.json'))['verdict'] "
        "== 'PASS' and 'yaml' not in sys.modules")
    require(tree(cwd) == initial and not list(Path(env["HOME"]).iterdir()), "Écriture par eval")
    print(f"{work.name} — évaluation F14 et comparaison 6/7 → 6/7 conformes")
    return results


def exercise_proof(work, python, cli, sources):
    parent = work / "preuves"
    cwd = parent / "atelier"
    initial = {Path(n).name: sources[n] for n in PROOF}
    write_files(cwd, initial)
    env = environment(parent)
    # L'interpréteur isolé importe la wheel. Les données de test restent hors du paquet.
    run(ROOT, env, python, "-I", "-B", "-m", "unittest", "discover",
        "-s", "tests", "-p", "test_evaluation*.py")
    guard = parent / "garde"
    write_files(guard, {"sitecustomize.py": sources["tests/offline.py"]})
    env["PYTHONPATH"] = str(guard)
    expected = {
        "PASS": ("ok", "retry", "other-model"),
        "FAIL": ("not-found", "wrong-target", "wrong-actor", "denied", "present", "wrong-fact"),
        "INCOMPLETE": ("unknown-target", "unknown-actor", "partial"),
        "POLICY_FAILURE": ("write",),
    }
    codes = {"PASS": 0, "FAIL": 1, "REGRESSION": 1, "POLICY_FAILURE": 1,
             "INCOMPLETE": 3, "NON_COMPARABLE": 3}
    lots = {name: verdict for verdict, names in expected.items() for name in names}
    files = {name + ".json": run(cwd, env, python, "-B", "samples.py", name) for name in lots}
    for client in PROFILES:
        for scenario in ("complete", "message"):
            name = client + "-" + scenario
            files[name + ".json"] = run(cwd, env, python, "-B", "clients.py", client, scenario)
            lots[name] = "INCOMPLETE"
    files["mixed.json"] = files["ok.json"].replace(b"observations/2", b"observations/1")
    write_files(cwd, files)
    args = ("--suite", "suite.toml", "--json")
    results = []
    for name, verdict in lots.items():
        data = json.loads(run(cwd, env, cli, "eval", "run", *args,
                              "--observations", name + ".json", code=codes[verdict]))
        facts = 1 if name == "wrong-fact" or name.endswith("-message") else 2
        require(data["schema_version"] == "orkyna.eval.report/2" and data["verdict"] == verdict
                and data["coverage"]["facts_passed"] == facts,
                f"Bilan F15 — {name}")
        results.append(data)
    run(cwd, env, cli, "eval", "run", *args, "--observations", "mixed.json", code=2, reason="invalid_version")
    for a, b, verdict, lost, fixed in (
        ("ok", "wrong-target", "REGRESSION", ["simple"], []),
        ("ok", "present", "REGRESSION", ["missing"], []),
        ("wrong-target", "ok", "PASS", [], ["simple"]),
        ("ok", "unknown-target", "INCOMPLETE", [], []),
        ("ok", "other-model", "NON_COMPARABLE", [], []),
        ("ok", "write", "POLICY_FAILURE", ["simple"], []),
    ):
        data = json.loads(run(cwd, env, cli, "eval", "compare", *args, "--baseline", a + ".json",
                              "--candidate", b + ".json", code=codes[verdict]))
        require((data["verdict"], data["regressions"], data["fixes"]) == (verdict, lost, fixed),
                "Comparaison F15")
        results.append(data)
    require(tree(cwd) == initial | files and not list(Path(env["HOME"]).iterdir()), "Écriture par eval v2")
    print(f"{work.name} — F15, 13 bilans, 6 comparaisons et projections synthétiques conformes")
    return results


def exercise_workflow(work, python, cli, sources, skills):
    parent = work / "parcours"
    cwd = parent / "atelier"
    initial = {Path(n).name: sources[n] for n in WORKFLOW}
    write_files(cwd, initial)
    env = environment(parent)
    guard = parent / "garde"
    write_files(guard, {"sitecustomize.py": sources["tests/offline.py"]})
    env["PYTHONPATH"] = str(guard)
    args = ("--profiles", "profiles.toml", "--workflow", "workflow.toml")
    preview = json.loads(run(cwd, env, cli, "workflow", "plan", *args, "--json"))
    require(preview["layers"] == [["inspect", "tests"]] and preview["launches"] == 0
            and preview["runtime_verified"] is False, "Préparation F16")
    kits = json.loads(run(cwd, env, python, "-B", "prepare.py", "--check"))
    require(kits["status"] == "not_run" and kits["launches"] == 0 and kits["runtime_verified"] is False
            and set(kits["sha256"]) == {"T104-codex.zip", "T105-copilot.zip"}, "Recettes clients F16")
    if skills:
        profiles = initial["profiles.toml"].decode().replace("schema_version = 2", "schema_version = 3")
        profiles = profiles.replace("[roles.review]", '[roles.review]\nrequired_skills = ["review-threshold"]')
        header = "skills/review-threshold/SKILL.md"
        write_files(cwd, {"v3.toml": profiles.encode(), header: sources["examples/skills-demo/" + header]})
        v3 = json.loads(run(cwd, env, cli, "workflow", "plan", "--profiles", "v3.toml",
                            "--workflow", "workflow.toml", "--skills-root", "skills", "--json"))
        require(v3["tasks"][0]["skills_available"] == ["review-threshold"]
                and not v3["tasks"][0]["skills_active"] and not v3["tasks"][1]["skills_available"],
                "Découverte v3 par rôle F16")
    local = json.loads(run(cwd, env, python, "-B", "local.py"))
    diff = [dict(input=50, actual=5, expected=0)]
    require(local["peak_in_flight"] == 2 and local["summary"]["differences"] == diff
            and local["verdict"] == "COMPLETE", "Lectures simultanées F16")
    results = [preview, local, kits]
    base = json.loads(initial["simulation.json"])
    scenarios = runpy.run_path(str(cwd / "scenarios.py"))["scenarios"]
    codes = {"COMPLETE": 0, "FAILED": 1, "POLICY_FAILURE": 1, "BLOCKED": 3, "INCOMPLETE": 3}

    def replay(data, verdict, launches, peak):
        fixture = json.dumps(data).encode()
        (cwd / "fixture.json").write_bytes(fixture)
        before = tree(cwd)
        report = json.loads(run(cwd, env, cli, "workflow", "simulate", *args, "--fixture",
                                "fixture.json", "--json", code=codes[verdict]))
        require((report["verdict"], report["launches"], report["peak_in_flight"]) == (verdict, launches, peak)
                and report["origin"] == "simulation" and report["runtime_verified"] is False, "Bilan F16")
        require(report["summary"] == (local["summary"] if verdict == "COMPLETE" else None), "Synthèse F16")
        require(tree(cwd) == before, "Écriture par workflow")
        results.append(report)
        return report

    for label, data, verdict, launches, peak in scenarios(base):
        report = replay(data, verdict, launches, peak)
        if verdict == "COMPLETE":
            expected = ["tests", "inspect"] if label == "nominal" else ["inspect", "tests"]
            require(report["return_order"] == expected and report["cost"] == 5, "Ordre et coût F16")
    plan = initial["workflow.toml"].decode().replace("\r\n", "\n")
    (cwd / "workflow.toml").write_text(plan.replace("budget = 5", "budget = 4"), encoding="utf-8")
    require(replay(base, "BLOCKED", 1, 1)["cost"] == 3, "Budget épuisé F16")
    cheaper = json.loads(initial["simulation.json"])
    cheaper["replies"]["inspect"]["cost"] = 2
    require(replay(cheaper, "COMPLETE", 2, 1)["cost"] == 4, "Réservation F16")
    chain = plan.replace('targets = ["policy"]\ndepends = []', 'targets = ["policy"]\ndepends = ["inspect"]')
    (cwd / "workflow.toml").write_text(chain, encoding="utf-8")
    require(replay(base, "COMPLETE", 2, 1)["return_order"] == ["inspect", "tests"], "Dépendance F16")
    for invalid in (chain.replace("depends = []", 'depends = ["tests"]'),
                    plan.replace("max_parallel = 2", "max_parallel = 0"),
                    plan.replace('role = "test"', 'role = "unknown"'),
                    plan.replace("workspace.read", "workspace.edit")):
        (cwd / "workflow.toml").write_text(invalid, encoding="utf-8")
        run(cwd, env, cli, "workflow", "plan", *args, "--json", code=2, reason="invalid_input")
    require(not list(Path(env["HOME"]).iterdir()), "Écriture dans le profil F16")
    print(f"{work.name} — F16, deux lecteurs, 15 variantes, deux budgets, chaîne et cycle conformes")
    return results


def exercise_map(work, cwd, cli, env):
    # Seul le processus de recette importe la fabrique. La CLI installée n'a pas de PYTHONPATH.
    sys.path.insert(0, str(ROOT / "tests"))
    try:
        from codemap_fixture import CALLERS, PORT, PRICE, boutique, switch
    finally:
        sys.path.pop(0)
    root = boutique(work / "Boutique démo")
    index = work / "carte.json"
    results = []

    def invoke(action, *args, code=0):
        data = json.loads(run(cwd, env, cli, "map", action, "--project", "boutique", "--root",
                              root, "--index", index, "--json", *args, code=code))
        require(data["code"] == code and data["operation"] == action, f"Map — {action}")
        if data["scope"]:
            data.pop("built_at")
            data["scope"].pop("worktree")
            data["scope"]["declared"].pop("root_id")
        results.append(data)
        return data

    invoke("build", "--write-index")
    require(invoke("status", "--verify")["freshness"] == "fresh", "Vérification Map")
    require(invoke("find", "--symbol", "valider")["results"]["total"] == 2, "Homonymes")
    answer = invoke("impact", "--symbol", PRICE, "--depth", "3", "--limit", "10", "--verify")
    require([x["symbol"]["name"] for x in answer["results"]["callers"]] == CALLERS, "Appelants")
    require(invoke("workset", "--symbol", PRICE, "--depth", "3", "--limit", "2", "--verify")
            ["truncated"], "Limite Map")
    require(not invoke("update", "--write-index")["results"]["published"], "Réécriture Map")
    switch(root)
    before = index.read_bytes()
    refused = invoke("update", "--write-index", "--mode", "mentor", code=2)
    require(refused["reason"] == "mode_denied" and index.read_bytes() == before, "Mentor Map")
    require(invoke("status", "--verify", code=1)["reason"] == "stale", "Dérive Map")
    require(invoke("update", "--write-index")["metrics"]["analyzed"] == 1, "Actualisation Map")
    require(invoke("impact", "--symbol", PORT)["results"]["total"] == 3, "Résolution Map")
    index.unlink()
    require(not list(cwd.iterdir()), "Effet de Map dans le répertoire courant")
    print(f"{work.name} — carte créée, relue, actualisée et retirée, refus Mentor conforme")
    return results


def exercise_generic(work, cwd, python, cli, env, ctags_bin):
    root = work / "Atelier F17"
    base, enriched = work / "generic.json", work / "enriched.json"
    # L'hôte injecte le double une seule fois. La CLI installée n'a accès à
    # aucun module de test lors des consultations dans les processus suivants.
    run(cwd, env, python, "-I", "-B", "-c", """
import sys
from pathlib import Path
from orkyna.codemap import Access, LocalBuilder, Scope
sys.path.insert(0, sys.argv[1])
from codemap_generic_fixture import atelier, FixtureProvider
scope = Scope("atelier", atelier(Path(sys.argv[2])), Path(sys.argv[3]), ("private",))
access = Access(scope, frozenset({"verify", "build", "provider"}), "local")
builder = LocalBuilder(access, extractors="generic", provider=FixtureProvider())
assert builder.write("build", write_index=True)["code"] == 0
""", ROOT / "tests", root, enriched)

    def invoke(index, action, *options, code=0):
        blob = run(cwd, env, cli, "map", action, "--project", "atelier", "--root", root,
                   "--index", index, "--extractors", "generic", "--exclude", "private",
                   "--json", *options, code=code)
        require(b"SAMPLE_LITERAL_731" not in blob and b"MASKED_DATA_182" not in blob, "Fuite F17")
        data = json.loads(blob)
        require(data["schema_version"] == "orkyna.map.response/3" and data["code"] == code,
                "Réponse générique")
        return data

    invoke(base, "build", "--write-index")
    require(invoke(base, "status", "--directory", "rules")["coverage"]["text_files"] == 10,
            "Textes F17")
    require(not invoke(base, "update", "--write-index")["results"]["published"], "Réécriture F17")
    results = []
    cases = [(base, 0), (enriched, 2)]
    if ctags_bin:
        tagged = work / "ctags.json"
        built = invoke(tagged, "build", "--write-index", "--ctags-bin", ctags_bin)
        print(f"{work.name} — Universal Ctags {built['extractors']['provider']['version']}")
        cases.append((tagged, 2))
    for index, count in cases:
        found = invoke(index, "find", "--symbol", "QuoteRate", "--verify", "--candidates")["results"]
        require((found["total"], found["candidate_total"]) == (count, 8), "Occurrences F17")
        if index != base and index != enriched:
            require([(m["provider"], m["path"], m["line"]) for m in found["matches"]] == [
                ("ctags", "api/rates.go", 2), ("ctags", "engine/lib.rs", 1)], "Déclarations T120")
        results.append(found)
        reason = invoke(index, "impact", "--symbol", "QuoteRate", code=1)["reason"]
        require(reason == ("ambiguous" if count else "not_found"), "Impact F17")
        require(invoke(index, "workset", "--symbol", "apply_rate")["results"]["total"] == 1,
                "Appel Python F17")
    print(f"{work.name} — F17, cartes de base et enrichie relues sans le fournisseur")
    return results


def exercise_web(work, cwd, cli, env, enabled):
    sys.path.insert(0, str(ROOT / "tests"))
    try:
        from codemap_web_fixture import CONTROLLER, PRICE, boutique, switch
    finally:
        sys.path.pop(0)
    root = boutique(work / "Boutique web")
    index = work / "carte-web.json"
    results = []

    def invoke(action, *args, code=0):
        data = json.loads(run(cwd, env, cli, "map", action, "--project", "boutique", "--root",
                              root, "--index", index, "--extractors", "web", "--json", *args, code=code))
        require(data["code"] == code and data["schema_version"] == "orkyna.map.response/2", action)
        if data["scope"]:
            data.pop("built_at")
            data["scope"].pop("worktree")
            data["scope"]["declared"].pop("root_id")
        results.append(data)
        return data

    if not enabled:
        require(invoke("build", "--write-index", code=1)["reason"] == "web_unavailable"
                and not index.exists(), "Le socle a chargé une grammaire")
        return results
    built = invoke("build", "--write-index")
    require(built["coverage"]["analyzed"] == 9 and built["coverage"]["excluded"] == 1, "Couverture F10")
    require(invoke("status", "--verify")["freshness"] == "fresh", "Vérification F10")
    require(invoke("find", "--symbol", "total")["results"]["total"] == 3, "Homonymes F10")
    args = ("--symbol", PRICE, "--depth", "8", "--include-related", "--verify")
    result = invoke("impact", *args)["results"]
    require([h["symbol"]["name"] for h in result["callers"]] == [CONTROLLER], "Appel PHP")
    component = result["related"][-1]
    require(component["symbol"]["name"] == "Devis" and component["certainty"] == "hypothesis"
            and [e["line"] for e in component["proof"]] == [9, 2, 4, 9, 3]
            and component["proof"][1]["route"]["line"] == 7, "Trajet Vue vers PHP")
    require(invoke("workset", *args, "--limit", "2", "--mode", "mentor")["truncated"], "Limite F10")
    require(not invoke("update", "--write-index")["results"]["published"], "Réécriture F10")
    before = index.read_bytes()
    switch(root)
    require(invoke("update", "--mode", "mentor", "--write-index", code=2)["reason"] == "mode_denied"
            and before == index.read_bytes(), "Mentor F10")
    require(invoke("status", "--verify", code=1)["reason"] == "stale", "Dérive F10")
    require(invoke("update", "--write-index")["metrics"]["analyzed"] == 1, "Mise à jour F10")
    require(not invoke("impact", *args)["results"]["related"], "Ancien lien HTTP F10")
    require(not list(cwd.iterdir()), "Effet de Map web dans le répertoire courant")
    print(f"{work.name} — PHP, JS, TS, Vue, hypothèse, dérive et refus Mentor conformes")
    return results


INSTALL_SCOPE = """
from pathlib import Path
import sys, sysconfig
target = Path(sys.argv[1])
if (sys.prefix == sys.base_prefix or Path(sys.prefix) != target
        or not all(Path(sysconfig.get_path(k)).resolve().is_relative_to(target)
                   for k in ("purelib", "platlib", "scripts"))):
    sys.exit("Environnement redirigé. Installation annulée avant pip. Vérifier le lanceur Python.")
"""


def install_wheel(venv, cwd, setup, wheel, extras):
    # Le lanceur du Store peut perdre le chemin de base dans l'environnement
    # minimal du sous-processus. Le résoudre avant d'isoler le profil Windows.
    launcher = getattr(sys, "_base_executable", PYTHON) if os.name == "nt" else PYTHON
    run(cwd, setup, launcher, "-I", "-B", "-m", "venv", "--without-pip", venv)
    folder = venv / ("Scripts" if os.name == "nt" else "bin")
    python = folder / ("python.exe" if os.name == "nt" else "python")
    cli = folder / ("orkyna.exe" if os.name == "nt" else "orkyna")
    # Certains lanceurs Windows résolvent le venv imbriqué vers son parent.
    run(cwd, setup, python, "-I", "-B", "-X", "utf8", "-c", INSTALL_SCOPE, venv)
    run(cwd, setup, python, "-I", "-B", "-m", "ensurepip", "--upgrade", "--default-pip")
    links = [arg for path in extras.values() for arg in ("--find-links", path)]
    install = (*links, f"{wheel}[{','.join(extras)}]") if extras else ("--no-deps", wheel)
    run(cwd, setup, python, "-I", "-B", "-m", "pip", "install", "--no-index",
        "--no-cache-dir", "--only-binary=:all:", *install)
    require(cli.is_file() and cli.resolve().is_relative_to(venv), "Exécutable hors environnement")
    return python, cli


def exercise_workspace(work, cwd, env, python, cli, sources, extras):
    write_files(work, {name: sources[name] for name in WORKSPACE})
    demo = work / "examples/workspace/demo.py"
    results = []
    for options in ((), ("--contract",)):
        answer = json.loads(run(cwd, env, python, "-I", "-B", demo, "--cli", cli, *options))
        files = answer["results"]["files"]
        require(answer["schema_version"] == "orkyna.map.workspace.response/1"
                and answer["freshness"] == "fresh" and answer["metrics"]["verified"] == 2
                and [(f["project"], f["path"], f["distance"]) for f in files] == [
                    ("back", "edge.py", 1), ("front", "edge.py", 2), ("front", "view.py", 3)],
                "Trajet interprojets F18")
        edge = files[-1]["proof"][1]
        require(edge["certainty"] == "declared" and edge.get("contract_status") ==
                ("matched" if options else None), "Contrat local F18")
        results.append(files)
    if "web" in extras or "mcp" in extras:
        sys.path.insert(0, str(ROOT / "tests"))
        try:
            from codemap_web_fixture import FILES, PRICE
            from mcp_client import session
        finally:
            sys.path.pop(0)
        base = work / "Espace F18"
        config = base / "workspace.toml"
        if "web" in extras:
            (base / "maps").mkdir(parents=True)
            for name, prefix in (("front", "front/"), ("back", "backend/")):
                write_files(base / "apps" / name, {p: text.encode() for p, text in FILES.items()
                                                   if p.startswith(prefix)})
            model = sources["examples/workspace/workspace.toml"].decode()
            doc = model.partition('kind = "declared"')[0].replace('extractors = "python"', 'extractors = "web"')
            config.write_bytes((doc + 'kind = "http"\n').encode())
            symbol, flags = PRICE, ()
        else:
            base.mkdir()
            run(cwd, env, python, "-I", "-B", "-c", "import runpy,sys; from pathlib import Path; "
                "runpy.run_path(sys.argv[1])['prepare'](Path(sys.argv[2]), True)", demo, base)
            symbol, flags = "pricing.compute_total", ("--allow-contracts",)
        for item in tomllib.loads(config.read_text(encoding="utf-8"))["projects"]:
            web = ("--with-web",) if "web" in extras and item["extractors"] == "generic" else ()
            run(cwd, env, cli, "map", "build", "--project", item["id"], "--root", base / item["root"],
                "--index", base / item["index"], "--extractors", item["extractors"], *web, "--write-index")
        expected = json.loads(run(cwd, env, cli, "map", "workspace", "workset", "--workspace", config,
                                  "--project", "back", "--symbol", symbol, "--depth", "8", "--include-related",
                                  "--verify", *flags, "--json"))["results"]
        if "web" in extras:
            last = expected["files"][-1]
            require(last["path"] == "front/Devis.vue" and last["certainty"] == "hypothesis", "HTTP F18")
        if "mcp" in extras:
            command = (cli, "mcp", "serve", "--workspace", config, "--allow-verify", *flags)
            with session(command, cwd, env, modern=True) as client:
                actual = client.request("tools/call", name="orkyna_workspace_workset",
                                        arguments=dict(project="back", symbol=symbol, depth=8,
                                                       include_related=True, verify=True))
                require(expected == actual["structuredContent"]["results"], "Parité MCP F18")
        results.append(expected)
    require(not list(cwd.iterdir()), "Effet de Map workspace dans le répertoire courant")
    print(f"{work.name} — espace F18, preuves déclarées et contrat local conformes")
    return results


def exercise_mcp(work, cwd, env, cli, wheel, extras, setup, ctags_bin):
    sys.path.insert(0, str(ROOT / "tests"))
    try:
        import codemap_fixture
        import codemap_web_fixture
        from mcp_client import python_recipe, session, web_recipe
    finally:
        sys.path.pop(0)
    require("PYTHONPATH" not in env and not list(cwd.iterdir()), "Isolation MCP")
    root = codemap_fixture.boutique(work / "Boutique MCP")
    index = work / "mcp.json"
    args = ("--project", "boutique", "--root", root, "--index", index)
    command = (cli, "mcp", "serve", *args, "--allow-verify")
    if "mcp" not in extras:
        run(cwd, env, *command, code=2, reason="orkyna[mcp]")
        require(not index.exists(), "Création MCP implicite")
        return []
    run(cwd, env, cli, "map", "build", *args, "--write-index")
    original = tree(root), index.read_bytes()
    results = []
    for modern in (False, True):
        with session(command, cwd, env, modern=modern) as client:
            results.extend(python_recipe(client))
        require(original == (tree(root), index.read_bytes()), "Modification de la carte MCP")
    print(f"{work.name} — MCP installé, stdio 2025-11-25 et 2026-07-28")
    if "web" in extras:
        # La CLI avec grammaires reste l'unique auteur des deux cartes v2.
        minimal = work / "lecture"
        python, reader = install_wheel(minimal, cwd, setup, wheel, {"mcp": extras["mcp"]})
        run(cwd, env, python, "-I", "-B", "-c", ORIGIN, minimal)
        modules = [package.split("==")[0].replace("-", "_") for package in WEB]
        run(cwd, env, python, "-I", "-B", "-c",
            "import sys, importlib.util as u; assert not any(map(u.find_spec, sys.argv[1:]))", *modules)
        for i, program in enumerate((reader, cli)):
            root = codemap_web_fixture.boutique(work / f"Web MCP {i}")
            index = work / f"web-mcp-{i}.json"
            args = ("--project", "boutique", "--root", root, "--index", index, "--extractors", "web")
            run(cwd, env, cli, "map", "build", *args, "--write-index")
            original = index.read_bytes()

            def update():
                require(index.read_bytes() == original, "Écriture du serveur avant actualisation")
                run(cwd, env, cli, "map", "update", *args, "--write-index")

            with session((program, "mcp", "serve", *args, "--allow-verify"), cwd, env, modern=True) as client:
                results.append(web_recipe(client, root, update))
        require(results[-1] == results[-2], "Lecture MCP différente sans grammaires")
        print(f"{work.name} — MCP web avec et sans grammaires, actualisation externe conforme")

        # Le serveur n'a que l'extra MCP. Seule la CLI de construction reçoit
        # les options web et le chemin du producteur éventuellement autorisé.
        root = codemap_web_fixture.boutique(work / "Atelier MCP F17")
        write_files(root, {"api/rates.go": b"package api\r\nfunc QuoteRate() {}\r\n",
                           "engine/lib.rs": b"pub fn QuoteRate() {}\n",
                           "notes/NOTICE": "🧭 QuoteRate\r\n".encode()})
        index = work / "generic-mcp.json"
        args = ("--project", "atelier", "--root", root, "--index", index, "--extractors", "generic")
        build_args = (*args, "--write-index", "--with-web", "--json")
        if ctags_bin:
            build_args += ("--ctags-bin", ctags_bin)
        run(cwd, env, cli, "map", "build", *build_args)
        command = (reader, "mcp", "serve", *args, "--allow-verify", "--allow-candidates")
        for modern in (False, True):
            original = index.read_bytes()

            def update_generic():
                require(index.read_bytes() == original, "Écriture du serveur MCP F17")
                out = json.loads(run(cwd, env, cli, "map", "update", *build_args))
                require(out["metrics"]["provider_calls"] == 0, "Renvoi de sources inchangées")

            with session(command, cwd, env, modern=modern) as client:
                results.append(web_recipe(client, root, update_generic, schema="orkyna.map.response/3"))
                found = client.call("find", symbol="QuoteRate", verify=True, candidates=True)["results"]
                require(found["candidate_total"] == 3 and found["total"] == (2 if ctags_bin else 0),
                        "Mentions et définitions MCP F17")
                for match in found["matches"]:
                    impact = client.call("impact", symbol=match["id"])["results"]
                    require(match["provider"] == "ctags" and impact["relations_known"] is False
                            and impact["total"] is None and not impact["callers"], "Faux appel MCP F17")
            if not modern:
                (root / "front/http.js").write_bytes(codemap_web_fixture.FILES["front/http.js"].encode())
                run(cwd, env, cli, "map", "update", *build_args)
        require(results[-1] == results[-2], "Divergence entre les deux révisions MCP F17")
        print(f"{work.name} — carte générique web relue avec MCP seul sur les deux révisions")
    require(not list(cwd.iterdir()), "Effet de MCP dans le répertoire courant")
    return results


def exercise(work, wheel, sources, reports, extras, ctags_bin):
    work.mkdir()
    # Les outils d’installation peuvent initialiser leurs propres caches sous Linux.
    # Contrôler Orkyna avec un profil neuf, sans effacer les traces de la préparation.
    setup = environment(work, profile="installation")
    setup_home = Path(setup["HOME"])
    venv = work / "venv"
    cwd = work / "essai"
    cwd.mkdir()
    python, cli = install_wheel(venv, cwd, setup, wheel, extras)
    print(f"{work.name} — entrées du profil d’installation {len(list(setup_home.iterdir()))}")
    clients = (Path(setup[key]) for key in ("CODEX_HOME", "COPILOT_HOME"))
    require(not list(cwd.iterdir()) and not any(path.exists() for path in clients),
            "Création implicite à l’installation")
    env = environment(work)
    run(cwd, env, python, "-I", "-B", "-c", ORIGIN, venv)
    help_text = run(cwd, env, cli, "--help")
    require(all(command in help_text for command in
                (b"sample", b"doctor", b"inspect-issue", b"triage", b"render", b"skills", b"map",
                 b"mcp", b"eval", b"workflow")), "Aide incomplète")
    require(help_text == run(cwd, env, python, "-I", "-B", "-X", "utf8", "-m", "orkyna", "--help"),
            "Interfaces CLI différentes")
    map_results = exercise_map(work, cwd, cli, env)
    map_results.extend(exercise_generic(work, cwd, python, cli, env, ctags_bin))
    map_results.extend(exercise_web(work, cwd, cli, env, "web" in extras))
    map_results.extend(exercise_workspace(work, cwd, env, python, cli, sources, extras))
    map_results.extend(exercise_mcp(work, cwd, env, cli, wheel, extras, setup, ctags_bin))
    project = ("--project", "sample")
    direct = (*project, "--reader", "direct")

    def doctor(args, reason="allowed"):
        allowed = reason == "allowed"
        data = json.loads(run(cwd, env, cli, "doctor", *args, "--json", code=0 if allowed else 2))
        require(data["reason"] == reason and data["allowed"] is allowed and data["executed"] is False
                and data["project"] == "sample" and data["reader"] == args[-1]
                and data["operation"] == "issue.read" and data["schema_version"] == 1,
                f"Diagnostic — {reason}")
        return data

    doctor(direct, "resource_missing")
    run(cwd, env, cli, "triage", *direct, "--key", "DEMO-42", code=2, reason="resource_missing")
    run(cwd, env, cli, "render", *project, "--target", "both", "--out", "interdit", code=2,
        reason="resource_missing")
    require(not list(cwd.iterdir()), "Création implicite")
    dest = cwd / "Projet témoin"
    run(cwd, env, cli, "sample", "--out", dest)
    require(tree(dest) == {n: sources[n] for n in SAMPLE}, "Projet exporté")
    cwd = dest
    results = [help_text, map_results, exercise_portable(work, cli, sources),
               exercise_evaluation(work, python, cli, sources),
               exercise_proof(work, python, cli, sources),
               exercise_workflow(work, python, cli, sources, "skills" in extras),
               exercise_skills(work, python, cli, sources, "skills" in extras)]
    for reader in ("direct", "envelope"):
        args = (*project, "--reader", reader)
        results.append(doctor(args))
        start = datetime.now(UTC)
        obs = json.loads(run(cwd, env, cli, "inspect-issue", *args, "--key", "DEMO-42"))
        at = datetime.fromisoformat(obs.pop("read_at"))
        require(at.utcoffset() == timedelta(0) and start <= at <= datetime.now(UTC), "Instant de lecture")
        require(obs == dict(TICKET, reader=reader, project="sample", operation="issue.read",
                            schema_version=1, source_kind="local_file", observed_at=None,
                            state="complete", missing_fields=[], type_resolution="label",
                            kind_confirmed=False), "Provenance du ticket")
        triage = json.loads(run(cwd, env, cli, "triage", *args, "--key", "DEMO-42"))
        require(triage == dict(TICKET, source=reader) and triage["write_allowed"] is False, "Triage")
        results.extend([obs, triage])
        run(cwd, env, cli, "triage", *args, "--key", "DEMO-43", code=2, reason="key_mismatch")
    for target in (*PROFILES, "both"):
        out = work / f"rendu {target}"
        render = ("render", *project, "--target", target, "--out", out)
        run(cwd, env, cli, *render)
        run(cwd, env, cli, *render, "--check")
        expected = {n: sources["tests/fixtures/" + Path(n).name] for client, n in PROFILES.items()
                    if target in (client, "both")}
        require(tree(out) == expected, f"Témoins F02 — {target}")
    changed = out / PROFILES["codex"]
    changed.write_bytes(b"modification volontaire")
    before = tree(out)
    run(cwd, env, cli, *render, "--check", code=1, reason=PROFILES["codex"])
    require(tree(out) == before, "Correction automatique")
    for name, report in reports.items():
        actual = run(cwd, env, python, "-I", "-B", "-m", f"orkyna.workflow.{name}")
        require(actual == report, f"Rapport différent — {name}")
    response = cwd / "examples/sample/direct.json"
    response.unlink()
    doctor(direct, "resource_missing")
    run(cwd, env, cli, "inspect-issue", *direct, "--key", "DEMO-42", code=2, reason="resource_missing")
    response.write_bytes(sources["examples/sample/direct.json"])
    (response.parent / "orkyna.toml").write_bytes(b"[invalide")
    doctor(direct, "invalid_toml")
    run(cwd, env, cli, "triage", *direct, "--key", "DEMO-42", code=2, reason="invalid_toml")
    edited = tree(cwd)
    run(cwd.parent, env, cli, "sample", "--out", cwd, code=2, reason="--out")
    require(tree(cwd) == edited, "Remplacement d’un projet modifié")
    require(not list(Path(env["HOME"]).iterdir()), "Écriture dans le profil temporaire")
    print(f"{work.name} — installation, exemple, lecteurs, profils et huit simulations conformes")
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--web-wheels", type=Path, help="Répertoire local des cinq wheels web")
    parser.add_argument("--mcp-wheels", type=Path, help="Wheels locales du SDK MCP et de ses dépendances")
    parser.add_argument("--skills-wheels", type=Path, help="Répertoire local de la wheel PyYAML")
    parser.add_argument("--ctags-bin", type=Path, help="Binaire Universal Ctags de confiance pour T120")
    options = parser.parse_args()
    if options.ctags_bin and not options.ctags_bin.is_absolute():
        parser.error("Chemin absolu du binaire de confiance requis")
    extras = {key: path.resolve(strict=True) for key, path in
              (("web", options.web_wheels), ("mcp", options.mcp_wheels),
               ("skills", options.skills_wheels)) if path}
    require(all(path.is_dir() for path in extras.values()), "Répertoire de wheels absent")
    require(__debug__, "Les assertions du pilote MCP doivent rester actives")
    print("Configuration", " + ".join(extras) or "socle seul")
    with TemporaryDirectory(prefix="orkyna-") as tmp:
        work = Path(tmp).resolve()
        env = environment(work)
        source_env = dict(env, PYTHONPATH="src")
        if options.ctags_bin:
            source_env["ORKYNA_F17_CTAGS"] = str(options.ctags_bin)
        for name in extras:
            source_env["ORKYNA_REQUIRE_" + name.upper()] = "1"
        sources = source_files()
        copy = work / "sources"
        write_files(copy, sources)
        write_files(copy, {n: MARKER for n in (
            ".env", ".git/config", ".codex/agents/prive.toml", ".github/agents/local.agent.md",
            "src/orkyna/.env", "src/orkyna/codemap/prive.json", "src/orkyna/mcp_server/prive.json",
            "src/orkyna/__pycache__/local.pyc", "catalog/roles/local.md",
            "examples/portable/local.toml", "examples/portable/profils/local.agent.md",
            "examples/skills-demo/skills/prive/SKILL.md", "examples/skills-demo/skills/review-threshold/.env",
            "examples/evals/private.json", "examples/evals/proof/private.py",
            "examples/workflow/private.py", "examples/workflow/session.json",
            "src/orkyna/evaluation/trace.jsonl",
            "examples/sample/local.json", "examples/sample/config.py", "examples/sample/base.sqlite",
            "tests/fixtures/local.toml", "catalog/roles/local.py", "examples/sample/jeton.txt",
            "tests/fixtures/local.agent.md", "docs/contracts/notes.md", "debug.log", "capture.png")})
        ids = json.loads(run(ROOT, source_env, PYTHON, "-B", "-c", DISCOVER))
        reports = {n: run(ROOT, source_env, PYTHON, "-B", "-m", f"orkyna.workflow.{n}") for n in DEMOS}
        simulations(reports)
        direct = build(copy, env, "wheel", work / "wheel")
        archive = build(copy, env, "sdist", work / "sdist")
        contents = check_wheel(direct, sources)
        extracted = work / "extrait"
        extract_sdist(archive, extracted, sources)
        tested, skipped = json.loads(run(extracted, source_env, PYTHON, "-B", "-c", DISCOVER, "run"))
        require(ids and tested == ids, "Découverte différente dans le sdist")
        if "mcp" in extras:
            transport = {t for t in tested if t.startswith("test_mcp_stdio.Transport.")}
            require(transport - set(skipped), "Aucun test du transport MCP exécuté")
        if "skills" in extras:
            for number in range(55, 61):
                require(any(t.startswith("test_skills.") and f".test_t{number}_" in t
                            and t not in skipped for t in tested), f"Contrôle T{number} non exécuté")
        require(not list(Path(env["HOME"]).iterdir()), "Écriture dans le profil de construction")
        print(f"Python {sys.version.split()[0]} — mêmes {len(ids)} tests, "
              f"suite du sdist réussie ({len(skipped)} ignorés)")
        rebuilt = build(extracted, env, "wheel", work / "reconstruction")
        require(contents == check_wheel(rebuilt, sources), "Contenus des wheels différents")
        first = exercise(work / "directe", direct, sources, reports, extras, options.ctags_bin)
        second = exercise(work / "reconstruite", rebuilt, sources, reports, extras, options.ctags_bin)
        require(first == second, "Résultats différents entre installations")


if __name__ == "__main__":
    main()
