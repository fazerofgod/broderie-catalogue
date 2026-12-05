"""Dépôts de données du catalogue (motifs, étiquettes)."""
from core.repos.motifs import MotifRepo, TRIS
from core.repos.inf import InfRepo
from core.repos.spool_map import Orientation, SpoolMapRepo
from core.repos.history import HistoryRepo, SendRecord
from core.repos.tags import TagError, TagExists, TagRepo

__all__ = ["MotifRepo", "TRIS", "TagRepo", "HistoryRepo", "InfRepo", "SpoolMapRepo", "Orientation", "SendRecord", "TagError", "TagExists"]
