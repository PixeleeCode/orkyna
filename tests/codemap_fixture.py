"""Jeu synthétique F09 partagé par les tests, la recette et les mesures."""

PRICE = "boutique.prix.Tarif.valider"
PORT = "boutique.port.Tarif.valider"
CALLERS = ["boutique.devis.preparer", "boutique.commande.finaliser", "tests.test_commande.test_total"]
FILES = {
    "boutique/__init__.py": "",
    "boutique/prix.py": """class Tarif:
    @staticmethod
    def valider(montant):
        return montant >= 0
""",
    "boutique/port.py": """class Tarif:
    @staticmethod
    def valider(poids):
        return poids > 0
""",
    "boutique/devis.py": """from boutique.prix import Tarif as Prix

def preparer(montant):
    return Prix.valider(montant)
""",
    "boutique/commande.py": """from boutique.devis import preparer

def finaliser(montant):
    return preparer(montant)
""",
    "boutique/dynamique.py": """def executer(objet, action, valeur):
    return getattr(objet, action)(valeur)
""",
    "tests/test_commande.py": """from boutique.commande import finaliser

def test_total():
    assert finaliser(19)
""",
    "ne_pas_importer.py": 'raise RuntimeError("Ce fichier ne doit jamais être exécuté")\n',
    "interface.vue": "<template>Exemple</template>\n",
    ".env": "SENTINELLE_F09_EXCLUE=1\n",
}


def boutique(root, extra=0):
    root.mkdir()
    for name, data in FILES.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode())
    for i in range(extra):
        (root / f"independant_{i}.py").write_bytes(
            f"def calcul_{i}(n):\n    return n + {i}\n".encode()
        )
    return root


def switch(root):
    path = root / "boutique/devis.py"
    path.write_bytes(FILES["boutique/devis.py"].replace("boutique.prix", "boutique.port").encode())
