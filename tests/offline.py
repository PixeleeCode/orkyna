"""Garde-fou chargé aussi comme sitecustomize dans les processus de test."""

import os
import sys


def deny_network(event, args):
    if event.startswith("socket."):
        raise AssertionError(f"Réseau interdit ({event})")


def check_read_only(event, args):
    if event == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
        raise AssertionError("Ouverture en écriture interdite")
    if event == "open" and os.environ.get("ORKYNA_TEST_NO_TICKET") == "1":
        if isinstance(args[0], str) and args[0].lower().endswith(".json"):
            raise AssertionError("Ouverture de ticket interdite")
    if event in {"os.mkdir", "os.remove", "os.rmdir", "os.rename", "os.system", "subprocess.Popen"}:
        raise AssertionError(f"Opération interdite pendant le triage ({event})")


sys.addaudithook(deny_network)
if __name__ == "sitecustomize":
    # Seul le processus de test parent prépare et supprime les copies temporaires.
    sys.addaudithook(check_read_only)
