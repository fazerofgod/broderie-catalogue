"""Rapport d'envoi lisible : statut de chaque fichier, explication humaine des erreurs, détail technique.

Sans interface : le dialogue d'envoi l'affiche, les tests le vérifient directement.
"""
from __future__ import annotations

from dataclasses import dataclass

from core import contract as c
from core import transfer as t
from core.i18n import tr, trn

OK, WARN, ERROR, NEUTRAL = "ok", "warn", "error", "neutral"          # tonalité d'affichage

# statut -> (libellé, symbole, tonalité)


def _status() -> dict:
    return {
        t.ST_OK: (tr("Envoyé"), "✓", OK),
        t.ST_FAILED: (tr("Échec"), "✕", ERROR),
        t.ST_REFUSED: (tr("Refusé"), "✕", ERROR),
        t.ST_UNKNOWN: (tr("Incertain"), "?", WARN),
        t.ST_CANCELLED: (tr("Annulé"), "–", NEUTRAL),
        t.ST_SKIPPED: (tr("Ignoré"), "–", NEUTRAL),
    }


def _request_refused() -> str:
    return tr("La clé a refusé la requête. Causes fréquentes : nom de fichier refusé (accents, espaces, plus "
                          "de 32 caractères), format autre que .EXP/.INF/.BMP, ou application et logiciel de la clé de "
                          "versions incompatibles (mettez l'application à jour ; au besoin, réinstallez le logiciel de "
                          "la clé avec « Configurer une nouvelle clé »).")

# code d'erreur -> explication et conseil (le message brut reste dans le détail technique)


def _explain() -> dict:
    return {
        c.E_BAD_REQUEST: _request_refused(),
        "http_400": _request_refused(),
        c.E_UNSUPPORTED: _request_refused(),
        c.E_LENGTH_REQUIRED: _request_refused(),
        c.E_INVALID_NAME: tr("Nom refusé par la clé : 1 à 32 caractères, lettres sans accents, chiffres, _ ou -, puis "
                              "« .EXP ». Corrigez-le dans la colonne « Nom sur la machine »."),
        c.E_EXISTS: tr("Un fichier de ce nom est déjà sur la clé : choisissez « Remplacer » ou « Renommer »."),
        c.E_USB_BUSY: tr("La machine lisait la clé à ce moment-là : attendez qu'elle ait fini, puis réessayez."),
        c.E_IN_PROGRESS: tr("Une autre opération était en cours sur la clé : réessayez dans quelques secondes."),
        c.E_INSUFFICIENT: tr("La carte SD de la clé est pleine : supprimez des fichiers (« Voir le contenu de la clé »)."),
        c.E_SD_UNAVAILABLE: tr("La carte SD est absente ou illisible : vérifiez qu'elle est bien insérée dans la clé "
                                "(FAT32), puis rebranchez la clé."),
        c.E_TOO_LARGE: tr("Fichier trop volumineux pour la clé (4 Mo au plus)."),
        c.E_INVALID_IMAGE: tr("La clé a refusé le logiciel : fichier incompatible ou incomplet. Réessayez."),
        c.E_CHECKSUM: tr("Le fichier est arrivé abîmé (Wi-Fi instable) : réessayez, la clé près de la box si possible."),
        c.E_TIMEOUT: tr("La clé a mis trop de temps à recevoir le fichier (Wi-Fi faible) : réessayez."),
        c.E_FORBIDDEN: tr("La clé a refusé la connexion : vérifiez l'adresse de la clé dans Réglages > Lien."),
        c.E_UNAUTHORIZED: tr("La clé a refusé la connexion : vérifiez l'adresse de la clé dans Réglages > Lien."),
        "not_received": tr("Aucune trace du fichier sur la clé : la connexion a sans doute été coupée pendant l'envoi. "
                            "Réessayez."),
        "ambiguous": tr("La clé n'a pas confirmé la réception : ouvrez « Voir le contenu de la clé » pour vérifier si "
                         "le fichier y est, sinon réessayez."),
    }


@dataclass(frozen=True)
class Row:
    title: str              # motif
    file: str               # nom sur la clé
    status: str             # libellé (« Envoyé »…)
    symbol: str
    tone: str
    explanation: str        # phrase pour l'utilisateur (vide si tout va bien)
    warnings: tuple[str, ...]


def explanation(res: t.TransferResult) -> str:
    if res.status == t.ST_OK:
        return ""
    known = _explain().get(res.code or "")
    if known:
        return known
    if (res.code or "").startswith("http_"):
        return tr("La clé a répondu par une erreur ({code}). {message}", code=res.code.replace("http_", "HTTP "),
                  message=res.message).strip()
    return res.message


def rows(rep: t.TransferReport) -> list[Row]:
    out = []
    for r in rep.results:
        label, symbol, tone = _status().get(r.status, (r.status, "?", WARN))
        if tone == OK and r.warnings:
            tone = WARN
        out.append(Row(r.source.title, r.machine_name, label, symbol, tone, explanation(r), tuple(r.warnings)))
    return out


def headline(rep: t.TransferReport) -> tuple[str, str]:
    """(titre du bandeau, tonalité)."""
    if rep.problems:
        return tr("Envoi impossible"), ERROR
    n, ok = len(rep.results), rep.ok
    sim = tr(" (simulation)") if rep.simulated else ""
    failed = sum(1 for r in rep.results if _status().get(r.status, ("", "", WARN))[2] in (ERROR, WARN))
    if rep.cancelled:
        return tr("Envoi annulé — {count}{sim}", count=trn(ok, "{n} motif envoyé", "{n} motifs envoyés"), sim=sim), WARN
    if n and ok == n:
        tone = WARN if rep.warning_count else OK
        return tr("{count} sur la clé{sim}", count=trn(ok, "{n} motif envoyé", "{n} motifs envoyés"), sim=sim), tone
    if ok == 0 and failed:
        return tr("Aucun motif envoyé{sim}", sim=sim), ERROR
    if failed:
        return tr("{ok} sur {n} motifs envoyés{sim}", ok=ok, n=n, sim=sim), WARN
    return tr("{count}{sim}", count=trn(ok, "{n} motif envoyé", "{n} motifs envoyés"), sim=sim), OK


def subline(rep: t.TransferReport) -> str:
    """Phrase sous le titre du bandeau : quoi faire maintenant."""
    if rep.problems:
        return " ".join(rep.problems)
    if retryable(rep):
        return tr("Le détail de chaque fichier est ci-dessous ; « Réessayer » renvoie seulement ceux qui ont échoué.")
    if not rep.ok:
        return tr("Aucun fichier n'a été envoyé.")
    tail = (tr(" Lisez les avertissements ci-dessous.") if rep.warning_count else "")
    if rep.simulated:
        return tr("Simulation : aucun fichier n'est parti vers une vraie clé.") + tail
    return tr("Sur la machine, ouvrez-les depuis la clé USB.") + tail


def technical(rep: t.TransferReport) -> str:
    """Détail technique (codes, messages bruts) : à joindre à une demande d'aide. Jamais de mot de passe."""
    lines = [rep.summary(), tr("Destination : {target}", target=rep.target or "—")]
    lines += [tr("Problème préalable : {problem}", problem=p) for p in rep.problems]
    for r in rep.results:
        lines.append(f"{r.machine_name} ({r.source.title}) : statut={r.status} code={r.code or '-'} "
                     f"message={r.message or '-'}")
        lines += [tr("    avertissement : {warning}", warning=w) for w in r.warnings]
    return "\n".join(lines)


def retryable(rep: t.TransferReport) -> list[t.TransferResult]:
    """Résultats à renvoyer avec « Réessayer » : échecs, incertains, annulés."""
    return [r for r in rep.results if r.status in (t.ST_FAILED, t.ST_UNKNOWN, t.ST_CANCELLED)]
