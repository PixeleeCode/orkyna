"""Atelier fictif F17 et fournisseur de démonstration sans programme externe."""

from orkyna.codemap import Declaration

FILES = {
    "core/rates.py": "def apply_rate(n):\n    return n + 1\n",
    "core/order.py": "from core.rates import apply_rate\ndef amount(n):\n    return apply_rate(n)\n",
    "api/rates.go": "package api\nfunc QuoteRate(n int) int { return n+1 }\n",
    "api/order.go": "package api\nfunc Amount(n int) int { return QuoteRate(n) }\n",
    "engine/lib.rs": "pub fn QuoteRate(n: i32) -> i32 { n + 1 }\n",
    "rules/seuil.qzx": "# 🧭 QuoteRate\r\nQuoteRatePlus _QuoteRate QuoteRate2\n",
    "rules/NOTICE": "QuoteRate\n",
    "ui/card.ts": 'export const label = "QuoteRate"; // SAMPLE_LITERAL_731\n',
    "ui/Card.vue": "<template><span>Carte</span></template>\n",
    "notes/aide.md": "Voir QuoteRate et QuoteRate.\n",
    "data/opaque.xyz": b"QuoteRate\x00",
    "data/corrupt.raw": b"\xffQuoteRate",
    "data/large.raw": b"QuoteRate" + b"x" * (512 * 1024),
}
EXCLUDED = {p: "QuoteRate MASKED_DATA_182\n" for p in
            (".env.local", "vendor/tiers.go", "private/hidden.zz", "skip.png")}
EXPECTED = [
    ("api/order.go", 2, 32), ("api/rates.go", 2, 5), ("engine/lib.rs", 1, 7),
    ("notes/aide.md", 1, 5), ("notes/aide.md", 1, 18), ("rules/NOTICE", 1, 0),
    ("rules/seuil.qzx", 1, 7), ("ui/card.ts", 1, 22),
]
QUERY = dict(symbol="QuoteRate", verify=True, candidates=True)


def atelier(root, extra=0):
    for path, data in (FILES | EXCLUDED).items():
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data if isinstance(data, bytes) else data.encode())
    if extra:
        (root / "lots").mkdir()
        for i in range(extra):
            (root / f"lots/item{i:03}.f{i:03}").write_bytes(f"note {i} · QuoteRate\n".encode())
    return root


class FixtureProvider:
    name = "fixture"
    version = "1.0"

    def __init__(self):
        self.calls = []
        self.facts = {
            "api/rates.go": [Declaration(2, "QuoteRate", "function", "Go")],
            "engine/lib.rs": [Declaration(1, "QuoteRate", "function", "Rust")],
        }

    def __call__(self, path, data):
        self.calls.append(path)
        return self.facts.get(path, [])
