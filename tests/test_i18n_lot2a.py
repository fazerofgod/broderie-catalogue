"""Lot 2a : messages de core/ traduits à l'usage (fixture `lang_en`)."""
from __future__ import annotations

from core import contract, machine
from core.transfer import TransferReport, TransferResult, SendSource, ST_FAILED, ST_OK
# Imports au chargement (langue fr) : un premier import sous lang_en figerait les constantes de module en anglais.
from core import transfer


def test_contract_messages_english(lang_en):
    assert contract.validate_hostname("") == "Empty host name."
    assert contract.validate_config_fields({"brightness": 1000}) == "brightness must be an integer between 5 and 100."


def test_contract_messages_french_default():
    assert contract.validate_hostname("") == "Nom d'hôte vide."


def test_machine_issue_prefixes_stay_blocking(lang_en):
    rep = machine.check_exp(b"")
    assert rep.issues[0].startswith(transfer._blocking_issues())


def test_report_summary_english(lang_en):
    rep = TransferReport()
    src = SendSource.__new__(SendSource)
    rep.results = [TransferResult(src, "A.EXP", ST_OK), TransferResult(src, "B.EXP", ST_FAILED)]
    assert rep.summary() == "1 sent, 1 failure."
