"""Compliance-модуль для 152-ФЗ и Приказа Роскомнадзора от 19.06.2025 № 140.

Реализует два технических требования Приказа РКН № 140 (вступил в силу 01.09.2025):
  1. Раздельное хранение ключа соответствий (Vault) от обезличенного текста
     (п. 3 Приложения № 2 и п. 1 пп. 6 Приложения № 1) с опциональным TTL и
     аутентифицированным шифрованием (PBKDF2-HMAC-SHA256 + SHA-256 CTR + HMAC-SHA256).
  2. Учёт операций обезличивания и восстановления (AuditLog / AuditRecord) в формате JSONL
     без сохранения сырых ПДн (п. 1 пп. 7 Приложения № 1).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Идентификаторы законных методов по Приложению № 2 к Приказу Роскомнадзора № 140 от 19.06.2025
RKN140_METHOD_IDENTIFIERS = "rkn140_app2_p2_identifiers"
RKN140_METHOD_SURROGATES = "rkn140_app2_p9_3_semantic_surrogates"

_ENVELOPE_MAGIC = b"DPZV1"
_PBKDF2_ITERS = 200_000


class VaultExpiredError(RuntimeError):
    """Срок жизни ключа соответствий (TTL) истёк — восстановление ПДн запрещено."""


class VaultDecryptionError(ValueError):
    """Ошибка расшифровки или проверки целостности (MAC) зашифрованного Vault."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    """Поток байтов на базе SHA-256(enc_key || nonce || counter)."""
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hashlib.sha256(enc_key + nonce + counter.to_bytes(4, "big")).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def _xor_bytes(a: bytes, b: bytes) -> bytes:
    return bytes(x ^ y for x, y in zip(a, b))


@dataclass
class Vault:
    """Изолированный ключ соответствий «замена -> исходное значение ПДн».

    По п. 3 Приложения № 2 к Приказу РКН № 140 хранится оператором отдельно от
    обезличенного массива и не передаётся третьим лицам (в т.ч. внешним LLM-провайдерам).
    """

    mapping: dict[str, str]
    entity_types: dict[str, str] = field(default_factory=dict)
    method: str = RKN140_METHOD_IDENTIFIERS
    vault_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    created_at: str = field(default_factory=lambda: _utc_now().isoformat())
    ttl_seconds: int | None = None

    def is_expired(self, now: datetime | None = None) -> bool:
        if self.ttl_seconds is None:
            return False
        created = datetime.fromisoformat(self.created_at)
        current = now or _utc_now()
        return current >= created + timedelta(seconds=self.ttl_seconds)

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, sort_keys=True)

    @classmethod
    def from_json(cls, payload: str) -> "Vault":
        data = json.loads(payload)
        return cls(**data)

    def encrypt(self, passphrase: str) -> bytes:
        """Аутентифицированное шифрование Vault (Encrypt-then-MAC, только stdlib)."""
        if not passphrase:
            raise ValueError("Passphrase must be non-empty")
        salt = secrets.token_bytes(16)
        nonce = secrets.token_bytes(16)
        derived = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, _PBKDF2_ITERS, dklen=64)
        enc_key, mac_key = derived[:32], derived[32:]
        plaintext = self.to_json().encode("utf-8")
        ciphertext = _xor_bytes(plaintext, _keystream(enc_key, nonce, len(plaintext)))
        header = _ENVELOPE_MAGIC + salt + nonce
        tag = hmac.new(mac_key, header + ciphertext, hashlib.sha256).digest()
        return base64.urlsafe_b64encode(header + tag + ciphertext)

    @classmethod
    def decrypt(cls, blob: bytes, passphrase: str) -> "Vault":
        """Проверка MAC и расшифровка Vault."""
        try:
            raw = base64.urlsafe_b64decode(blob)
        except Exception as exc:
            raise VaultDecryptionError("Invalid base64 vault envelope") from exc
        min_len = len(_ENVELOPE_MAGIC) + 16 + 16 + 32
        if len(raw) < min_len or not raw.startswith(_ENVELOPE_MAGIC):
            raise VaultDecryptionError("Corrupted vault header")
        offset = len(_ENVELOPE_MAGIC)
        salt = raw[offset : offset + 16]
        nonce = raw[offset + 16 : offset + 32]
        tag = raw[offset + 32 : offset + 64]
        ciphertext = raw[offset + 64 :]
        derived = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, _PBKDF2_ITERS, dklen=64)
        enc_key, mac_key = derived[:32], derived[32:]
        expected_tag = hmac.new(mac_key, raw[: offset + 32] + ciphertext, hashlib.sha256).digest()
        if not hmac.compare_digest(tag, expected_tag):
            raise VaultDecryptionError("Vault authentication failed (wrong passphrase or tampered data)")
        plaintext = _xor_bytes(ciphertext, _keystream(enc_key, nonce, len(ciphertext)))
        try:
            return cls.from_json(plaintext.decode("utf-8"))
        except Exception as exc:
            raise VaultDecryptionError("Invalid decrypted vault payload") from exc


@dataclass(frozen=True)
class AuditRecord:
    """Запись журнала учёта операций обезличивания (п. 1 пп. 7 Приложения № 1 Приказа РКН № 140).

    Инвариант безопасности: запись НЕ содержит сырых ПДн и значений из Vault —
    только криптографические хэши входа/выхода, идентификатор политики, метод и счётчики категорий.
    """

    event_id: str
    timestamp_utc: str
    operation: str  # "tokenize" | "detokenize"
    policy_id: str
    rkn140_method: str
    vault_id: str
    input_sha256: str
    output_sha256: str
    entity_counts: dict[str, int]

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, sort_keys=True)


class AuditLog:
    """Журнал учёта операций обезличивания (в памяти и/или append-only JSONL-файл)."""

    def __init__(self, path: str | Path | None = None) -> None:
        self._path = Path(path) if path is not None else None
        self._records: list[AuditRecord] = []

    @property
    def records(self) -> list[AuditRecord]:
        return list(self._records)

    def record(
        self,
        *,
        operation: str,
        policy_id: str,
        rkn140_method: str,
        vault_id: str,
        input_text: str,
        output_text: str,
        entity_counts: dict[str, int],
    ) -> AuditRecord:
        entry = AuditRecord(
            event_id=str(uuid.uuid4()),
            timestamp_utc=_utc_now().isoformat(),
            operation=operation,
            policy_id=policy_id,
            rkn140_method=rkn140_method,
            vault_id=vault_id,
            input_sha256=_sha256_text(input_text),
            output_sha256=_sha256_text(output_text),
            entity_counts=dict(sorted(entity_counts.items())),
        )
        self._records.append(entry)
        if self._path is not None:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8") as fh:
                fh.write(entry.to_json() + "\n")
        return entry
