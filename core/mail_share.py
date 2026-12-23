"""Envoi de motifs par e-mail (sans Qt) : messagerie choisie dans Réglages › Général › Partage, objet et texte du message.

Les messageries web ne peuvent pas recevoir de pièce jointe par un lien : le message s'ouvre dans le navigateur et
l'application montre les fichiers dans le Finder, à glisser dedans (voir ui/share.py)."""
from __future__ import annotations

from urllib.parse import urlencode

from core.i18n import tr, trn

KEY_MAIL_APP = "share_mail_app"
MAIL, DEFAULT, GMAIL, OUTLOOK = "mail", "default", "gmail", "outlook"
MAIL_APPS = (MAIL, DEFAULT, GMAIL, OUTLOOK)
WEBMAIL = {GMAIL: "https://mail.google.com/mail/?", OUTLOOK: "https://outlook.live.com/mail/0/deeplink/compose?"}


def mail_app_labels() -> dict[str, str]:
    return {MAIL: tr("App Mail"), DEFAULT: tr("Messagerie par défaut du Mac"),
            GMAIL: tr("Gmail (dans le navigateur)"), OUTLOOK: tr("Outlook.com (dans le navigateur)")}


def mail_app(settings) -> str:
    """Messagerie choisie ; App Mail par défaut, et pour une valeur inconnue (réglage abîmé) ou sans réglages."""
    v = settings.get(KEY_MAIL_APP, MAIL) if settings is not None else MAIL
    return v if v in MAIL_APPS else MAIL


def subject(title: str, n_motifs: int) -> str:
    return tr("Motif de broderie : {title}", title=title) if n_motifs == 1 and title else \
        trn(n_motifs, "{n} motif de broderie", "{n} motifs de broderie")


def body(title: str, n_motifs: int, exts: list[str]) -> str:
    """Texte du message ; `exts` = extensions des fichiers joints (« exp », « inf »…), citées pour la personne qui reçoit."""
    what = tr("le motif « {title} »", title=title) if n_motifs == 1 and title else \
        trn(n_motifs, "{n} motif", "{n} motifs")
    kinds = ", ".join(dict.fromkeys(e.upper().lstrip(".") for e in exts))
    return tr("Bonjour,\n\nVoici {what} pour machine à broder, en pièce jointe ({kinds}).\n", what=what, kinds=kinds)


def webmail_url(app: str, subj: str, text: str) -> str:
    """Lien de rédaction d'un nouveau message (objet et texte remplis) pour une messagerie web."""
    q = {"view": "cm", "fs": "1", "su": subj, "body": text} if app == GMAIL else {"subject": subj, "body": text}
    return WEBMAIL[app] + urlencode(q)
