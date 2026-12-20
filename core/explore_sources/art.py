"""Sources de dessins de l'Explorer : registre des adresses (vérifiées le 2026-12-19), onglet de chaque site, clés d'API.
Données seules (aucun import de `core.explore`) : lu par `core.explore` à l'import et par `core.explore_art`."""
from __future__ import annotations

TAB_MOTIFS, TAB_ART, TAB_REF = "motifs", "art", "ref"
TABS = (TAB_MOTIFS, TAB_ART, TAB_REF)

# tab : onglet de l'Explorer ; needs_key : sans clé, la source n'est jamais interrogée.
ART_SOURCES: dict[str, dict] = {
    "commons": {"name": "Wikimedia Commons", "tab": TAB_ART, "hosts": ("wikimedia.org",), "needs_key": False,
                "search": "https://commons.wikimedia.org/w/api.php"},
    "openclipart": {"name": "Openclipart", "tab": TAB_ART, "hosts": ("openclipart.org",), "needs_key": False,
                    "search": "https://openclipart.org/search/feed.json",        # /search/json/ (API historique) : morte
                    "download": "https://openclipart.org/download/{id}", "thumb": "https://openclipart.org/image/400px/{id}",
                    "page": "https://openclipart.org/detail/{id}/{slug}"},
    "met": {"name": "The Met", "tab": TAB_REF, "hosts": ("metmuseum.org",), "needs_key": False,
            "search": "https://collectionapi.metmuseum.org/public/collection/v1.1/search",   # /v1/search retiré le 2026-10-01
            "object": "https://collectionapi.metmuseum.org/public/collection/v1/objects/{id}"},
    # Pixabay : doc lue le 2026-12-19 (https://pixabay.com/api/docs/) ; réponses réelles non vérifiées sans clé.
    # 100 requêtes/60 s par clé, résultats à garder 24 h (cache des recherches de l'Explorer), images téléchargées.
    "pixabay": {"name": "Pixabay", "tab": TAB_ART, "hosts": ("pixabay.com",), "needs_key": True,
                "search": "https://pixabay.com/api/"},
    "smithsonian": {"name": "Smithsonian", "tab": TAB_REF, "hosts": ("si.edu",), "needs_key": True,
                    "search": "https://api.si.edu/openaccess/api/v1.0/search"},
}
_OTHER_TABS = {"iconify": TAB_ART}                  # source de dessins plus ancienne, lue par core.explore

KEY_API_KEYS = "explore_api_keys"                   # réglage local (hors dépôt) : {id de source: clé}
API_KEYS: dict[str, str] = {}                       # rempli par l'interface au démarrage et à chaque modification


def tab_of(site_id: str) -> str:
    """Onglet d'un site : dessins, références, sinon motifs (sites intégrés de motifs, sites perso et listes)."""
    return ART_SOURCES[site_id]["tab"] if site_id in ART_SOURCES else _OTHER_TABS.get(site_id, TAB_MOTIFS)


def available(site_id: str) -> bool:
    """Source utilisable : pas de clé exigée, ou clé renseignée."""
    src = ART_SOURCES.get(site_id)
    return src is None or not src["needs_key"] or bool(API_KEYS.get(site_id, "").strip())


def set_keys(raw) -> None:
    API_KEYS.clear()
    if isinstance(raw, dict):
        API_KEYS.update({str(k): str(v).strip() for k, v in raw.items() if k in ART_SOURCES and str(v).strip()})
