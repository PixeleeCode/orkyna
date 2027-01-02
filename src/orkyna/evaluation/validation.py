"""Primitives de validation communes aux fichiers et aux projections en mémoire."""

import math
import re


MAX_ITEMS = 128
MAX_TRIALS = 512
MAX_NUMBER = 2**53 - 1


class InvalidEvaluation(ValueError):
    """Code public constant, jamais la valeur rejetée."""


def require(condition, reason="invalid_evaluation"):
    if not condition:
        raise InvalidEvaluation(reason)


def fields(obj, required, optional=()):
    require(type(obj) is dict and set(required) <= obj.keys() <= set(required) | set(optional),
            "invalid_fields")


def identifier(value):
    require(type(value) is str and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", value),
            "invalid_identifier")
    return value


def alias(value):
    """Un nom public court, sans chemin ni extension de fichier."""
    require(type(value) is str and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", value),
            "invalid_target")
    return value


def number(value, lower=0, upper=MAX_NUMBER):
    require(type(value) is int and lower <= value <= upper, "invalid_number")
    return value


def items(values, limit=MAX_ITEMS):
    require(type(values) is list and len(values) <= limit, "invalid_collection")
    return values


def unique(values, validate=identifier):
    for value in items(values):
        validate(value)
    require(len(values) == len(set(values)), "duplicate_item")


def bounded(value, depth=0, *, signed=False):
    """Limiter aussi les tables de faits imbriquées et les valeurs TOML non JSON."""
    require(depth <= 12, "depth_limit")
    if type(value) is dict:
        require(len(value) <= MAX_ITEMS, "collection_limit")
        for key, child in value.items():
            require(type(key) is str and 0 < len(key) <= 128 and key.isprintable(), "invalid_key")
            bounded(child, depth + 1, signed=signed)
    elif type(value) is list:
        for child in items(value, MAX_TRIALS if depth == 1 else MAX_ITEMS):
            bounded(child, depth + 1, signed=signed)
    elif type(value) is str:
        require(len(value.encode("utf-8")) <= 16384, "string_limit")
    elif type(value) is int:
        number(value, -MAX_NUMBER if signed else 0)
    elif type(value) is float:
        require(math.isfinite(value) and 0 <= value <= MAX_NUMBER, "invalid_number")
    else:
        require(value is None or type(value) is bool, "invalid_type")
