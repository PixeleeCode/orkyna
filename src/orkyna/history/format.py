"""Format local v1. Un seul objet publié par demande, octets bruts en fin de fichier."""

from dataclasses import asdict
from datetime import datetime
from hashlib import sha256
import json

from ..core import utc
from .model import (
    Checkpoint, File, HistoryError, Limits, Omission, Position, Request, Snapshot,
)


def encode(snapshot: Snapshot) -> tuple[Checkpoint, bytes]:
    snapshot.validate()
    manifest = {
        "version": 1,
        "request": asdict(snapshot.request),
        "phase": snapshot.request.phase,
        "tree": snapshot.tree,
        "created": utc(snapshot.created).isoformat(),
        "complete": True,
        "covered": snapshot.covered,
        "omissions": [asdict(item) for item in snapshot.omissions],
        "files": [
            {"path": path, "stamp": file.stamp,
             "state": asdict(file.state) if file.data is not None else None}
            for path, file in snapshot.files
        ],
    }
    header = json.dumps(manifest, separators=(",", ":"), sort_keys=True).encode("ascii")
    payload = b"".join(file.data or b"" for _, file in snapshot.files)
    body = header + b"\n" + payload
    digest = sha256(body).hexdigest()
    return Checkpoint(snapshot.request, digest), digest.encode("ascii") + b"\n" + body


def _request(fields: dict, *, nested=False) -> Request:
    fields["at"] = Position(**fields["at"])
    fields["limits"] = Limits(**fields["limits"])
    for key in ("required", "optional", "absent", "excluded"):
        fields[key] = tuple(fields[key])
    fields["renames"] = tuple(tuple(pair) for pair in fields["renames"])
    link = fields["before"]
    if link is not None:
        if nested:
            raise HistoryError("wrong_origin")
        fields["before"] = Checkpoint(_request(link["request"], nested=True), link["digest"])
    return Request(**fields)


def decode(raw: bytes) -> tuple[Checkpoint, Snapshot]:
    try:
        digest, header, payload = raw.split(b"\n", 2)
        doc = json.loads(header)
        if type(doc["version"]) is not int or doc["version"] != 1:
            raise HistoryError("unknown_version")
        if sha256(header + b"\n" + payload).hexdigest().encode("ascii") != digest:
            raise HistoryError("bad_digest")
        files = []
        offset = 0
        for item in doc["files"]:
            state = item["state"]
            if state is None:
                data, mode = None, None
            else:
                size, mode = state["size"], state["mode"]
                if type(size) is not int or not 0 <= size <= len(payload) - offset:
                    raise HistoryError("bad_size")
                data = payload[offset:offset + size]
                offset += size
            files.append((item["path"], File(data, mode, tuple(item["stamp"]))))
        snapshot = Snapshot(
            _request(doc["request"]), doc["tree"], datetime.fromisoformat(doc["created"]),
            tuple(files), tuple(Omission(**item) for item in doc["omissions"]),
        )
        # Reconstruire tous les champs dérivés, empreintes et couverture comprises.
        # L'égalité des octets refuse aussi doublons JSON et conversions implicites.
        point, canonical = encode(snapshot)
        if canonical != raw:
            raise HistoryError("bad_manifest")
        return point, snapshot
    except HistoryError:
        raise
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError) as error:
        raise HistoryError("bad_manifest") from error
