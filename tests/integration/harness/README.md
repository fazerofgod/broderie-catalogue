# Harnais d'intégration (avant chaque release)

Smoke + chemins critiques, hors suite pytest (aucun fichier `test_*.py` ; `pytest --collect-only tests/integration` = 0 test).

    .venv/bin/python -m tests.integration.harness [--strict] [--live] [--only NOM[,NOM]] [--timeout S]

- Un sous-processus par scénario (timeout dur, 60 s par défaut : un blocage = `FAIL timeout`).
- Environnement jetable : `BRODERIE_DATA_DIR`, `BRODERIE_CACHE_DIR`, `HOME`, `QT_QPA_PLATFORM=offscreen`, tout supprimé à la fin (échec ou Ctrl-C compris).
- Réseau coupé hors loopback (sauf `live_nas` avec `--live`). Pas de Trousseau, de Wi-Fi macOS, de vraie clé ni de SSH.
- Sortie : `PASS|FAIL|SKIP  nom  durée  raison`, puis un total. Code 1 si un FAIL ; avec `--strict`, un SKIP échoue aussi.

| Scénario | Vérifie | Nature |
|---|---|---|
| db_migrations | schéma à jour, migration idempotente, integrity_check | Réel (SQLite temporaire) |
| indexer | dossier temp (NFD, vide, corrompu), rescan sans hash, sources intactes | Réel |
| convert_exp | PES/DST/JEF -> EXP, `verify_conversion`, relecture | Réel |
| export_trio | EXP+INF+BMP (BMP 11078 o), INF relu | Réel |
| nas_gateway | recherche, vignette, quota fichier, manifest 401/200, settings 404, POST 405 | Simulé (passerelle locale 127.0.0.1) |
| nas_client | recherche en ligne, fetch + empreinte, sync avec jeton, recherche locale | Simulé (passerelle locale) |
| key_send | envoi 1 puis 3 motifs, INF/BMP, renvoi sans doublon | Simulé (clé émulée `emulation_key`) |
| task_runner | succès, erreur, annulation, is_running, arrêt du pool | Réel (QCoreApplication offscreen) |
| explore_offline | recherche Explorer sans réseau : aucune exception | Mocké (session qui lève) |
| live_nas | `/api/search?q=rose` 200, manifest 401 (2 requêtes) | Réel, `--live` seulement, sinon SKIP |
