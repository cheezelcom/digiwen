# Digiwen — catalogue

Pipeline de mise en vente d'objets pour des tiers : de la photo au smartphone jusqu'aux marketplaces.

```
[0] Capture & tri (Ben)  →  [1] Upload cloud  →  [2] Catalogue Airtable  →  [3] Export marketplaces  →  [4] Communication & ads
     S22 → Immich (piles)     catalogue.digiwen.com   fiches + prix (Ben)       Facebook d'abord             après validation
```

Ben intervient à la **capture** (une pile Immich par objet, étiquette incluse) et pour **compléter les fiches** (prix, état, statut). Tout le reste est automatisé.

## Briques

| Dossier | Rôle |
|---|---|
| `worker/` | Service sur paprika : lit un lot Immich, nettoie et publie les photos, crée/met à jour les fiches Airtable |
| `mcp/` | Serveur MCP pour piloter le pipeline depuis Claude |
| `exporters/` | Un module par sortie : marketplaces (`facebook/`), catalogue PDF, page véhicule (`vehicule/`) |
| `site/` | Générateur des pages statiques de `catalogue.digiwen.com` |
| `docs/` | Architecture, modèle de données, décisions |

## Références

- Immich : paprika (`http://10.0.0.1:2283`, VPN), clé API dans `/srv/paprika/private/immich/.api-key` (jamais dans le dépôt)
- Airtable : base `appuWEU2yLJFHtYC9` — tables `Propriétaires`, `Lots`, `Articles`, `Worksheet` (format Meta)
- Hébergement : Hostinger, `catalogue.digiwen.com` (offre `u823221420`)

Voir [`docs/architecture.md`](docs/architecture.md).
