# MANIFEST — contenu du zip pour Lovable

## Inclus
Tous les fichiers suivis par git **plus** les nouveaux fichiers non ignorés (`git ls-files --cached --others --exclude-standard`) :
- `core/` (logique métier, `core/locales/` = catalogues EN)
- `ui/` (dont `ui/theme/tokens.py`, `ui/theme/apply.py`, `ui/widgets/`)
- `tests/`
- `emulation_key/` (émulateur de la clé)
- `firmware/t-dongle-s3/` (sources uniquement : `BerninaKey/`, dont `screen.cpp`, README)
- `packaging/`
- `docs/` (dont `docs/lovable/`)
- `data/nuanciers/` (nuanciers par marque), `data/migrations/`
- `assets/textures/` (texture de fil)
- `main.py`, `README.md`, `CHANGELOG.md`, `CLAUDE.md`, `requirements*.txt`, scripts `run*.sh` / `*.command`

## Exclus
| Chemin | Raison |
|---|---|
| `.venv/` | Environnement Python local, volumineux, inutile |
| `build/`, `build-intel/` | Artefacts de build de l'app |
| `dist/` | Artefacts / DMG |
| `__pycache__/`, `.pytest_cache/` | Caches |
| `firmware/**/build/` | Binaires compilés |
| `firmware/backups/` | **Privé** : `.EXP` personnels + dump d'usine de la clé |
| `.claude/settings.local.json` | Configuration locale |
| `*.sqlite3` (+ `-wal`, `-shm`) | Bases de données locales |
| `logs/` | Journaux locaux |
| `.DS_Store` | Bruit macOS |
| `assets/models/` | Modèle de vision ONNX (~95 Mo), sans rapport avec l'UI (⚠ suivi par git : exclure explicitement) |
| `*.dmg` | Images disque |

## Points d'attention
**À lire en premier par Lovable** (référence visuelle et comportementale) :
1. `docs/lovable/BRIEF.md`, `docs/lovable/PROMPT.md`, `docs/lovable/mock-data.ts`, `docs/lovable/seed-i18n.md`
2. `ui/theme/tokens.py`, `ui/theme/apply.py`
3. `ui/main_window.py`
4. `ui/widgets/right_panel.py`, `ui/widgets/grid.py`, `ui/widgets/properties.py`, `ui/widgets/activity_panel.py`, `ui/widgets/key_tab.py`, `ui/widgets/send_dialog.py`
5. `ui/settings.py` (et `ui/widgets/settings/`)
6. `core/locales/` (catalogues EN, clé = français source)
7. `firmware/t-dongle-s3/BerninaKey/screen.cpp` (écran physique 160×80)

**Autres**
- **Aucun stub de code nécessaire** : le prototype s'appuie sur `mock-data.ts`.
- **Aucun secret** dans le zip : le jeton de la clé n'existe qu'à l'exécution ; les tests utilisent de faux jetons.
- Le zip ne doit contenir **aucune donnée personnelle** (vérifier l'absence de `firmware/backups/` et des bases `.sqlite3`).
- **Régénération** : `packaging/make_lovable_zip.sh` — ⚠ ce script **n'existe pas encore** dans le dépôt (vérifié) ; à créer (par ex. `git ls-files --cached --others --exclude-standard | grep -v '^assets/models/' | zip -@ …`).
