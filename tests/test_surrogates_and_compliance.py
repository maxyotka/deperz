"""Тесты словаря замены (mode='surrogate'), Vault/AuditLog (Приказ РКН № 140) и новых детекторов."""

import json
import time

import pytest

from deperz import (
    AuditLog,
    Deperz,
    RKN140_METHOD_IDENTIFIERS,
    RKN140_METHOD_SURROGATES,
    Vault,
    VaultDecryptionError,
    VaultExpiredError,
)
from deperz.detectors import structural


def test_surrogate_mode_roundtrip_and_checksums():
    text = (
        "Договор с ООО «Ромашка» (ИНН 7707083893, ОГРН 1027700132195). "
        "Контакт: Ивану Петрову, тел. +7 916 000-11-22, email petrov@romashka.ru, "
        "СНИЛС 112-233-445 95, дата рождения: 14.03.1985, авто А123ВС77, "
        "адрес: 101000, г. Москва, ул. Ленина, д. 15, кв. 3."
    )
    d = Deperz(
        dictionary={"PER": ["Иван Петров"], "ORG": ["ООО «Ромашка»"]},
        mode="surrogate",
        seed=42,
    )
    anon, vault, _ = d.tokenize_vault(text)

    assert vault.method == RKN140_METHOD_SURROGATES
    # Ни одно исходное ПДн не утекло в обезличенный текст
    for secret in ("Ромашка", "7707083893", "1027700132195", "Ивану Петрову", "916 000-11-22", "petrov@romashka.ru", "112-233-445 95", "14.03.1985", "А123ВС77", "ул. Ленина"):
        assert secret not in anon

    # В сгенерированных суррогатах валидные контрольные суммы
    for replacement, etype in vault.entity_types.items():
        if etype == "INN":
            assert structural.is_valid_inn(replacement)
        elif etype == "OGRN":
            assert structural.is_valid_ogrn(replacement)
        elif etype == "SNILS":
            digits = "".join(c for c in replacement if c.isdigit())
            assert structural.is_valid_snils(digits)

    # Полная обратимость
    restored = d.detokenize(anon, vault)
    assert restored == text


def test_surrogate_custom_replacements():
    d = Deperz(
        dictionary={"ORG": ["ООО Ромашка"], "PER": ["Мария Соколова"]},
        mode="surrogate",
        custom_replacements={"ООО Ромашка": "ООО Альфа-Тест", "Мария Соколова": "Елена Орлова"},
        seed=1,
    )
    text = "Мария Соколова представляет ООО Ромашка."
    anon, vault = d.tokenize(text)
    assert "Елена Орлова" in anon
    assert "ООО Альфа-Тест" in anon
    assert d.detokenize(anon, vault) == text


def test_vault_encrypt_decrypt_and_tamper():
    v = Vault(mapping={"[PER_1]": "Иван Петров"}, entity_types={"[PER_1]": "PER"})
    blob = v.encrypt("strong-secret-key")
    assert "Иван".encode("utf-8") not in blob
    restored = Vault.decrypt(blob, "strong-secret-key")
    assert restored.mapping == v.mapping
    assert restored.vault_id == v.vault_id

    with pytest.raises(VaultDecryptionError):
        Vault.decrypt(blob, "wrong-key")

    tampered = blob[:-4] + b"AAAA"
    with pytest.raises(VaultDecryptionError):
        Vault.decrypt(tampered, "strong-secret-key")


def test_vault_ttl_expiration():
    d = Deperz(dictionary={"PER": ["Иван Петров"]}, ttl_seconds=1)
    anon, vault, _ = d.tokenize_vault("Привет, Иван Петров!")
    assert not vault.is_expired()
    time.sleep(1.1)
    assert vault.is_expired()
    with pytest.raises(VaultExpiredError):
        d.detokenize(anon, vault)


def test_rkn140_audit_log_no_raw_pii(tmp_path):
    log_file = tmp_path / "audit.jsonl"
    audit = AuditLog(path=log_file)
    d = Deperz(
        dictionary={"PER": ["Иван Сергеевич Петров"]},
        mode="id",
        audit_log=audit,
        policy_id="rkn140-prod-v1",
    )
    raw_text = "Сотрудник Иван Сергеевич Петров, тел. +7 916 111-22-33."
    anon, vault, rec = d.tokenize_vault(raw_text)
    assert rec is not None
    assert rec.operation == "tokenize"
    assert rec.policy_id == "rkn140-prod-v1"
    assert rec.rkn140_method == RKN140_METHOD_IDENTIFIERS
    assert rec.entity_counts["PER"] == 1
    assert rec.entity_counts["PHONE"] == 1

    _ = d.detokenize(anon, vault)
    assert len(audit.records) == 2

    lines = log_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    for line in lines:
        assert "Иван" not in line
        assert "Петров" not in line
        assert "111-22-33" not in line
        parsed = json.loads(line)
        assert parsed["vault_id"] == vault.vault_id


def test_new_structural_detectors_and_partial_per():
    d = Deperz(dictionary={"PER": ["Иван Сергеевич Петров"]})
    text = (
        "Договор от 15.05.2026: согласовано с И. С. Петровым (14.03.1985 г.р.), "
        "авто А123ВС77, проживает по адресу г. Москва, ул. Тверская, д. 10, кв. 5."
    )
    anon, vault = d.tokenize(text)
    # Обычная дата договора НЕ должна быть замаскирована
    assert "15.05.2026" in anon
    # А дата рождения, частичное ФИО, авто и адрес — ДОЛЖНЫ
    assert "14.03.1985" not in anon
    assert "Петровым" not in anon
    assert "А123ВС77" not in anon
    assert "Тверская" not in anon
    assert d.detokenize(anon, vault) == text


def test_surrogate_female_gender_and_money_spacing():
    d = Deperz(dictionary={"PER": ["Мария Андреевна Соколова"]}, mode="surrogate", seed=202)
    text = "От кого: Мария Андреевна Соколова. Сумма 180 000 руб."
    anon, vault = d.tokenize(text)
    # Пробел перед «руб.» должен сохраняться
    assert " руб." in anon
    assert "0руб." not in anon
    # Суррогат для женского ФИО обязан быть женского рода (отчество на -на)
    per_surrogate = [k for k, v in vault.items() if "Мария" in v][0]
    assert per_surrogate.split()[1].endswith("на"), f"Expected female patronymic, got {per_surrogate}"
    assert d.detokenize(anon, vault) == text
