"""Paramètres › Stockage : cache de vignettes (taille, emplacement, limite, vidage hors thread UI)."""
from __future__ import annotations

from PySide6.QtWidgets import (QComboBox, QFormLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget)

from core import cache
from core.i18n import tr, trn
from core.preview.store import ThumbStore
from ui import style


class StorageWidget(QWidget):
    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.store: ThumbStore = ctx.thumb_store or ThumbStore(max_bytes=ctx.cache_limit_bytes())
        self.size_label = QLabel(tr("Calcul…"))
        self.path_label = QLabel(str(self.store.root))
        self.path_label.setWordWrap(True)
        self.path_label.setTextInteractionFlags(self.path_label.textInteractionFlags().TextSelectableByMouse)
        style.name(self.size_label, tr("Taille du cache de vignettes"))
        style.name(self.path_label, tr("Emplacement du cache de vignettes"))
        self.limit_box = QComboBox()
        for mb in cache.LIMITS_MB:
            self.limit_box.addItem(tr("{v} Mo", v=mb) if mb < 1024 else tr("{v} Go", v=mb // 1024), mb)
        cur = cache.normalize_limit(ctx.settings.get(cache.KEY_LIMIT, cache.DEFAULT_LIMIT_MB))
        self.limit_box.setCurrentIndex(self.limit_box.findData(cur))
        style.name(self.limit_box, tr("Limite du cache de vignettes"))
        self.limit_box.currentIndexChanged.connect(self._limit_changed)
        self.clear_btn = QPushButton(tr("Vider le cache"))
        self.clear_btn.clicked.connect(self.clear_cache)
        self.reload_btn = QPushButton(tr("Vider le cache et recharger"))
        self.reload_btn.setToolTip(tr("Vide le cache de la bibliothèque ouverte et redemande aussitôt les vignettes affichées"))
        self.reload_btn.clicked.connect(self.empty_and_reload)
        ctx.library_changed.connect(self.follow_library)
        self.status = style.secondary_label("")
        form = QFormLayout()
        form.addRow(tr("Taille du cache :"), self.size_label)
        form.addRow(tr("Emplacement :"), self.path_label)
        form.addRow(tr("Limite :"), self.limit_box)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(style.secondary_label(tr(
            "Les vignettes sont stockées dans le dossier de cache de l'application, hors de vos données. "
            "Elles se reconstruisent automatiquement. Vider le cache ne touche ni vos tags, ni vos "
            "notes, ni vos favoris, ni vos dossiers sources.")))
        lay.addLayout(form)
        buttons = QHBoxLayout()
        buttons.addWidget(self.clear_btn)
        buttons.addWidget(self.reload_btn)
        buttons.addStretch(1)
        lay.addLayout(buttons)
        lay.addWidget(self.status)
        self.refresh()

    def follow_library(self, *_a) -> None:
        """Autre bibliothèque ouverte : son cache de vignettes (dossier, taille) remplace l'ancien."""
        self.store = self._ctx.thumb_store or ThumbStore(max_bytes=self._ctx.cache_limit_bytes())
        self.path_label.setText(str(self.store.root))
        self.status.setText("")
        self.refresh()

    def empty_and_reload(self) -> None:
        self.reload_btn.setEnabled(False)
        self.status.setText(tr("Nettoyage et rechargement…"))
        ctx = self._ctx
        ctx.thumbs_reset.connect(self._reloaded)
        ctx.empty_cache_and_reload(background=True)

    def _reloaded(self) -> None:
        self._ctx.thumbs_reset.disconnect(self._reloaded)
        self.status.setText(tr("Cache vidé, vignettes rechargées."))
        self.reload_btn.setEnabled(True)
        self.refresh()

    def refresh(self) -> None:
        store = self.store
        self._ctx.runner.submit(lambda _c: store.total_size(), key="cache-size",
                                on_result=lambda n: self.size_label.setText(cache.human_size(n)),
                                on_error=lambda m: self.size_label.setText(tr("indisponible")))

    def _limit_changed(self) -> None:
        mb = self.limit_box.currentData()
        store, ctx = self.store, self._ctx
        ctx.set_cache_limit_mb(mb, None)

        def job(_c):
            store.set_max_bytes(mb * cache.MB)       # éviction LRU immédiate, hors thread UI

        ctx.runner.submit(job, key="cache-limit", on_finished=self.refresh)

    def clear_cache(self) -> None:
        self.clear_btn.setEnabled(False)
        self.status.setText(tr("Nettoyage…"))
        store = self.store

        def done(res) -> None:
            n, size = res
            self.status.setText(tr("{count} ({size}).", count=trn(n, "{n} vignette supprimée", "{n} vignettes supprimées"), size=cache.human_size(size)))

        self._ctx.runner.submit(lambda _c: store.clear(), key="cache-clear", on_result=done,
                                on_error=lambda m: self.status.setText(tr("Échec : {err}", err=m)),
                                on_finished=lambda: (self.clear_btn.setEnabled(True), self.refresh()))
