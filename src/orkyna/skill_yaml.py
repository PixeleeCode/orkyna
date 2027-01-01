"""Adaptateur YAML strict pour les seules fiches Agent Skills."""

from importlib import import_module, metadata, util
from pathlib import Path
import sysconfig

from .project import InvalidProject


VERSION = "6.0.3"
FIELDS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}


def _parser():
    # Contrôler le module avant tout import, même si le projet fournit aussi
    # de fausses métadonnées de distribution dans le répertoire courant.
    try:
        spec = util.find_spec("yaml")
        if not spec:
            raise InvalidProject("skills_unavailable")
        dist = metadata.distribution("PyYAML")
        origin = Path(spec.origin).resolve(strict=True)
        installed = {Path(sysconfig.get_path(key)).resolve() / "yaml" / "__init__.py"
                     for key in ("purelib", "platlib")}
        if (dist.version != VERSION or origin not in installed
                or origin != dist.locate_file("yaml/__init__.py").resolve(strict=True)):
            raise InvalidProject("skills_incompatible")
        yaml = import_module("yaml")
        if yaml.__version__ != VERSION:
            raise InvalidProject("skills_incompatible")
        return yaml
    except InvalidProject:
        raise
    except metadata.PackageNotFoundError:
        raise InvalidProject("skills_unavailable") from None
    except (ImportError, OSError, TypeError, AttributeError, RuntimeError, ValueError):
        raise InvalidProject("skills_incompatible") from None


def parse_header(header: bytes) -> tuple[str, str]:
    yaml = _parser()

    class Loader(yaml.SafeLoader):
        depth = nodes = 0

        def compose_node(self, parent, index):
            event = self.peek_event()
            self.nodes += 1
            if (self.depth >= 3 or self.nodes > 256
                    or not isinstance(event, (yaml.ScalarEvent, yaml.MappingStartEvent))
                    or event.anchor is not None or event.tag is not None):
                raise InvalidProject("invalid_skill_header")
            self.depth += 1
            node = super().compose_node(parent, index)
            self.depth -= 1
            return node

        def construct_mapping(self, node, deep=False):
            values = {}
            for key, value in node.value:
                name = self.construct_object(key)
                if not isinstance(name, str) or name in values:
                    raise InvalidProject("invalid_skill_header")
                values[name] = self.construct_object(value)
            return values

    try:
        data = yaml.load(header.decode("utf-8"), Loader=Loader)
        if not isinstance(data, dict):
            raise InvalidProject("invalid_skill_header")
        if "disable-model-invocation" in data or "user-invocable" in data:
            raise InvalidProject("unsupported_invocation_policy")
        if data.keys() - FIELDS:
            raise InvalidProject("unsupported_skill_field")
        meta = data.get("metadata", {})
        if (not isinstance(meta, dict) or not all(isinstance(s, str) for s in meta.values())
                or not all(isinstance(v, str) for k, v in data.items() if k != "metadata")):
            raise InvalidProject("invalid_skill_header")
        description = data.get("description", "")
        compatibility = data.get("compatibility", "-")
        if (not data.get("name") or not description.strip() or len(description) > 1024
                or not compatibility.strip() or len(compatibility) > 500):
            raise InvalidProject("invalid_skill_header")
        # Un échappement YAML peut produire un substitut Unicode isolé.
        for value in (*meta, *meta.values(), *(v for k, v in data.items() if k != "metadata")):
            value.encode("utf-8")
        return data["name"], description
    except InvalidProject:
        raise
    except (yaml.YAMLError, ValueError, OverflowError, TypeError, RecursionError):
        raise InvalidProject("invalid_skill_header") from None
