"""Boutique web commune aux tests, mesures et installations F10."""

PRICE = r"App\Facturation\Tarif::total"
CONTROLLER = r"App\DevisController::lire"

FILES = {
    "backend/Facturation/Tarif.php": r"""<?php
namespace App\Facturation;
final class Tarif {
    public static function total(int $base): int { return $base + 2; }
}
""",
    "backend/Port/Tarif.php": r"""<?php
namespace App\Port;
final class Tarif {
    public static function total(int $base): int { return $base + 5; }
}
""",
    "backend/DevisController.php": r"""<?php
namespace App;
use App\Facturation\Tarif as Prix;
use Symfony\Component\Routing\Attribute\Route;
use Symfony\Component\HttpFoundation\JsonResponse;
final class DevisController {
    #[Route('/api/total', methods: ['GET'])]
    public function lire(): JsonResponse {
        return new JsonResponse(['total' => Prix::total(10)]);
    }
}
""",
    "front/http.js": """export function requete() {
  return fetch('/api/total', { method: 'GET' });
}
""",
    "front/types.ts": """export interface Montant { total: number }
""",
    "front/devis.ts": """import type { Montant } from './types';
import { requete as lire } from './http.js';
export async function chargerTotal(): Promise<Montant> {
  const reponse = await lire();
  return reponse.json();
}
""",
    "front/LignePrix.vue": """<template><span>Prix</span></template>
""",
    "front/Devis.vue": """<template>
  <LignePrix />
  <button @click="charger">Calculer</button>
</template>
<script setup lang="ts">
import LignePrix from './LignePrix.vue';
import { chargerTotal } from './devis';
async function charger() {
  await chargerTotal();
}
</script>
""",
    "temoin.py": "def total():\n    return 0\n",
    ".env": "SENTINELLE_F10=EXCLUE\n",
}


def boutique(root):
    root.mkdir()
    for name, data in FILES.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode())
    return root


def switch(root, name="front/http.js"):
    path = root / name
    path.write_bytes(path.read_bytes().replace(b"/api/total", b"/api/solde"))
