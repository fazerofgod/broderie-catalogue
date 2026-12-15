"""Liste de courses de fils pour un ensemble de motifs : manquants en tête, fils « à choisir » à part."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QGuiApplication, QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from core.i18n import tr
from core import shopping, spools
from core.i18n import language, tr, trn
from ui import popin
from ui import dialogs, printing, style
from ui.theme import tokens as tk
from ui.widgets.color_model import tokens_for

def _headers() -> list:
    return [tr("Fil"), tr("Besoin"), tr("En stock"), tr("Manque"), tr("Bobines à acheter"), tr("Motifs")]


def choose_help() -> str:
    return tr("Ces fils n'ont pas de bobine attribuée : attribuez une bobine pour connaître le stock.")


def empty_text() -> str:
    return tr("Tout est en stock")


def _m(x: float | None) -> str:
    if x is None:
        return "—"
    s = f"{x:.1f}"
    return (s.replace(".", ",") if language() == "fr" else s) + " m"


def thread(r: dict) -> str:
    return printing.thread_label(r["brand"], r["ref"], r["name"], r["rgb"])


def _to_buy(r: dict) -> bool:
    return not r["to_choose"] and r["missing_m"] > 0


def summary(rows: list[dict], n_patterns: int) -> str:
    buy = [r for r in rows if _to_buy(r)]
    choose = [r for r in rows if r["to_choose"]]
    bits = []
    if buy:
        bits.append(tr("{threads} à acheter ({spools})", threads=trn(len(buy), "{n} fil", "{n} fils"),
                       spools=trn(sum(r['spools_to_buy'] for r in buy), "{n} bobine", "{n} bobines")))
    if choose:
        bits.append(tr("{threads} à choisir", threads=trn(len(choose), "{n} fil", "{n} fils")))
    return tr("{what} pour {patterns}", what=tr(" et ").join(bits) or empty_text(),
              patterns=trn(n_patterns, "{n} motif", "{n} motifs"))


def cells(r: dict) -> list[str]:
    ch = r["to_choose"]
    return [thread(r), _m(r["needed_m"]), tr("inconnu") if ch else _m(r["available_m"]), "—" if ch else _m(r["missing_m"]),
            "" if ch else str(r["spools_to_buy"]), ", ".join(r["patterns"])]


def to_text(rows: list[dict], n_patterns: int) -> str:
    out = [summary(rows, n_patterns)]
    for r in rows:
        c = cells(r)
        tail = (tr("bobine à choisir") if r["to_choose"] else
                tr("en stock {stock}, manque {missing}", stock=c[2], missing=c[3]) +
                (tr(", {spools} à acheter", spools=trn(r['spools_to_buy'], "{n} bobine", "{n} bobines"))
                 if r["spools_to_buy"] else ""))
        out.append(tr("- {thread} : besoin {need}, {tail} ({patterns})", thread=c[0], need=c[1], tail=tail, patterns=c[5]))
    return "\n".join(out)


def _swatch(rgb: int) -> QIcon:
    pm = QPixmap(16, 16)
    pm.fill(QColor.fromRgb(rgb))
    return QIcon(pm)


class _Table(QTableWidget):
    def __init__(self) -> None:
        super().__init__(0, len(_headers()))
        self.setHorizontalHeaderLabels(_headers())
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.verticalHeader().hide()
        self.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.horizontalHeader().setStretchLastSection(True)

    def fill(self, rows: list[dict], t: tk.Tokens) -> None:
        self.setRowCount(len(rows))
        for i, r in enumerate(rows):
            tone = t.warning if r["to_choose"] else t.danger if _to_buy(r) else None
            for j, text in enumerate(cells(r)):
                it = QTableWidgetItem(text)
                if j == 0:
                    it.setIcon(_swatch(r["rgb"]))
                elif j in (1, 2, 3, 4):
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if tone and j in (0, 3, 4):
                    it.setForeground(QBrush(tk.qcolor(tone)))
                self.setItem(i, j, it)
        self.resizeColumnsToContents()
        self.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)


class ShoppingDialog(QDialog):
    def __init__(self, ctx, pattern_ids, parent=None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._ids = list(dict.fromkeys(pattern_ids))
        self.rows: list[dict] = []
        self.setWindowTitle(tr("Liste de courses"))
        self.setMinimumSize(720, 460)
        self.summary_lbl = QLabel(tr("Calcul en cours…"))
        self.summary_lbl.setProperty("role", "title")
        self.summary_lbl.setWordWrap(True)
        self.table = _Table()
        self.choose_lbl = style.secondary_label(choose_help())
        self.choose_table = _Table()
        self.status = style.secondary_label("")
        self.csv_btn = QPushButton(tr("Exporter CSV…"))
        self.pdf_btn = QPushButton(tr("Exporter PDF…"))
        self.copy_btn = QPushButton(tr("Copier"))
        self.close_btn = QPushButton(tr("Fermer"))
        for b in (self.csv_btn, self.pdf_btn, self.copy_btn):
            b.setEnabled(False)
        self.csv_btn.clicked.connect(lambda: self.export_csv())
        self.pdf_btn.clicked.connect(lambda: self.export_pdf())
        self.copy_btn.clicked.connect(self.copy_text)
        self.close_btn.clicked.connect(self.accept)
        bar = QHBoxLayout()
        for b in (self.csv_btn, self.pdf_btn, self.copy_btn):
            bar.addWidget(b)
        bar.addStretch(1)
        bar.addWidget(self.close_btn)
        lay = QVBoxLayout(self)
        for w in (self.summary_lbl, self.table, self.choose_lbl, self.choose_table, self.status):
            lay.addWidget(w)
        lay.addLayout(bar)
        for w in (self.table, self.choose_lbl, self.choose_table):
            w.hide()
        self._worker = ctx.runner.submit(lambda tc: shopping.shopping_list(ctx.db, spools.get_store(), self._ids),
                                         on_result=self._loaded,
                                         on_error=lambda m: self.summary_lbl.setText(tr("Calcul impossible : {error}", error=m)))
        popin.embed(self)

    def _loaded(self, rows: list[dict]) -> None:
        self.rows = rows
        t = tokens_for(self)
        main, choose = [r for r in rows if not r["to_choose"]], [r for r in rows if r["to_choose"]]
        self.table.fill(main, t)
        self.choose_table.fill(choose, t)
        self.table.setVisible(bool(main))
        self.choose_lbl.setVisible(bool(choose))
        self.choose_table.setVisible(bool(choose))
        self.summary_lbl.setText(summary(rows, len(self._ids)))
        for b in (self.csv_btn, self.pdf_btn, self.copy_btn):
            b.setEnabled(bool(rows))

    def copy_text(self) -> None:
        QGuiApplication.clipboard().setText(to_text(self.rows, len(self._ids)))
        self.status.setText(tr("Liste copiée dans le presse-papier."))

    def _target(self, path: str | None, default: str, filt: str, suffix: str) -> str | None:
        path = path or dialogs.pick_save_file(self, tr("Exporter la liste de courses"), default, filt, suffix)
        if path and not path.lower().endswith("." + suffix):
            path += "." + suffix
        return path or None

    def _done(self, err: str | None, path: str) -> bool:
        if err:
            dialogs.notify(self, tr("Export impossible"), err)
        else:
            self.status.setText(tr("Enregistré : {path}", path=path))
        return err is None

    def export_csv(self, path: str | None = None) -> bool:
        path = self._target(path, "liste_de_courses.csv", tr("Fichiers CSV (*.csv)"), "csv")
        if not path:
            return False
        text = shopping.to_csv(self.rows)

        def write(tmp: str) -> None:
            with open(tmp, "w", encoding="utf-8", newline="") as f:      # le BOM est déjà dans `text`
                f.write(text)
        return self._done(printing.write_atomic(path, write), path)

    def export_pdf(self, path: str | None = None) -> bool:
        path = self._target(path, "liste_de_courses.pdf", tr("Documents PDF (*.pdf)"), "pdf")
        if not path:
            return False
        rows = [(r["rgb"], tuple(cells(r))) for r in self.rows]
        return self._done(printing.write_table_pdf(path, tr("Liste de courses"), _headers(), rows,
                                                   [3.5, 1, 1, 1, 1.3, 3], right=(1, 2, 3, 4)), path)
