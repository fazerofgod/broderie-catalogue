"""Filtres d'événements installés sur toute l'application : tolérants aux objets Python périmés."""
from __future__ import annotations

import functools


def tolerant(fn):
    """Décorateur d'eventFilter global. PySide peut associer à un widget vu pendant sa construction (boutons et
    cadres internes d'un QWizard ou d'un QMessageBox…) un objet Python aussitôt invalide : tout appel lève
    RuntimeError « already deleted », et shiboken6.isValid() ne le détecte pas. L'événement est alors laissé à Qt."""
    @functools.wraps(fn)
    def wrapper(self, obj, e):
        try:
            return fn(self, obj, e)
        except RuntimeError as exc:
            if "already deleted" not in str(exc):
                raise
            return False
    return wrapper
