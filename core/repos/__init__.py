"""Dépôts de données du catalogue (motifs, étiquettes)."""
from core.repos.motifs import MotifRepo, TRIS
from core.repos.inf import InfRepo
from core.repos.spool_map import Orientation, SpoolMapRepo
from core.repos.history import HistoryRepo, SendRecord
from core.repos.collections import Collection, CollectionRepo
from core.repos.embroidery_log import EmbroideryEntry, EmbroideryLogRepo
from core.repos.merges import MergeRecord, MergeRepo
from core.repos.work_queue import WorkQueueRepo
from core.repos.tags import TagError, TagExists, TagRepo

__all__ = ["MotifRepo", "TRIS", "TagRepo", "HistoryRepo", "InfRepo", "SpoolMapRepo", "Orientation", "SendRecord", "TagError", "TagExists",
           "Collection", "CollectionRepo", "EmbroideryEntry", "EmbroideryLogRepo", "MergeRecord", "MergeRepo",
           "WorkQueueRepo"]
