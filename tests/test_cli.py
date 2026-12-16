"""Тесты CLI-интерфейса `deperz` (tokenize/detokenize, encrypted Vault, AuditLog)."""

import json

from deperz.cli import main


def test_cli_roundtrip_surrogate_encrypted_audit(tmp_path):
    src = tmp_path / "in.txt"
    anon = tmp_path / "anon.txt"
    restored = tmp_path / "out.txt"
    vault_file = tmp_path / "vault.dpzv"
    audit_file = tmp_path / "audit.jsonl"
    dict_file = tmp_path / "dict.json"

    raw = "Контакт: Иван Петров, ИНН 7707083893, тел. +7 916 123-45-67."
    src.write_text(raw, encoding="utf-8")
    dict_file.write_text(json.dumps({"PER": ["Иван Петров"]}, ensure_ascii=False), encoding="utf-8")

    rc = main([
        "tokenize",
        "-i", str(src),
        "-o", str(anon),
        "--vault", str(vault_file),
        "--mode", "surrogate",
        "--dict", str(dict_file),
        "--seed", "7",
        "--passphrase", "secret-pass",
        "--audit-log", str(audit_file),
    ])
    assert rc == 0
    anon_text = anon.read_text(encoding="utf-8")
    assert "Иван Петров" not in anon_text
    assert "7707083893" not in anon_text
    assert "Иван".encode("utf-8") not in vault_file.read_bytes()

    rc2 = main([
        "detokenize",
        "-i", str(anon),
        "-o", str(restored),
        "--vault", str(vault_file),
        "--passphrase", "secret-pass",
        "--audit-log", str(audit_file),
    ])
    assert rc2 == 0
    assert restored.read_text(encoding="utf-8") == raw

    lines = audit_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    assert "Иван" not in audit_file.read_text(encoding="utf-8")
