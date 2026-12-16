"""Ядро deperz: сборка детекторов, токенизация (идентификаторы или словарь замены),
изолированный Vault, аудит по Приказу РКН № 140 и обратное восстановление."""

from __future__ import annotations

from collections import Counter
import re

from .compliance import (
    RKN140_METHOD_IDENTIFIERS,
    RKN140_METHOD_SURROGATES,
    AuditLog,
    AuditRecord,
    Vault,
    VaultExpiredError,
)
from .detectors import structural
from .detectors.dictionary import DictionaryDetector
from .spans import Span, resolve_overlaps
from .surrogates import SurrogateGenerator

_PLACEHOLDER_RE = re.compile(r"\{type\}|\{n\}")


def _build_token_pattern(token_format: str) -> re.Pattern:
    """Регекс, матчащий ЛЮБУЮ строку синтаксически вида token_format (R4-фикс #1)."""
    parts: list[str] = []
    last = 0
    for m in _PLACEHOLDER_RE.finditer(token_format):
        parts.append(re.escape(token_format[last : m.start()]))
        parts.append(r"\w+" if m.group() == "{type}" else r"\d+")
        last = m.end()
    parts.append(re.escape(token_format[last:]))
    return re.compile("".join(parts))


class Deperz:
    """Обратимая псевдонимизация: детекторы -> спаны -> замена -> Vault -> AuditLog.

    Режимы (соответствуют Приложению № 2 к Приказу Роскомнадзора от 19.06.2025 № 140):
      - mode="id" (по умолчанию): метод введения идентификаторов (`[PER_1]`, `[ORG_1]`, ...),
        п. 2–3 Приложения № 2.
      - mode="surrogate": метод изменения семантики — реалистичный словарь замены (суррогаты
        ФИО с сохранением пола и падежа, валидные по контрольным суммам синтетические ИНН/ОГРН/
        СНИЛС/карты + опциональный пользовательский словарь `custom_replacements`), п. 9 пп. 3
        Приложения № 2.
    """

    def __init__(
        self,
        dictionary: dict[str, list[str]] | None = None,
        use_ner: bool = False,
        token_format: str = "[{type}_{n}]",
        mode: str = "id",
        custom_replacements: dict[str, str] | None = None,
        seed: int | None = None,
        audit_log: AuditLog | None = None,
        policy_id: str = "default",
        ttl_seconds: int | None = None,
        match_partials: bool = True,
    ) -> None:
        if mode not in ("id", "surrogate"):
            raise ValueError(f"Unsupported mode {mode!r}; expected 'id' or 'surrogate'")
        self._mode = mode
        self._token_format = token_format
        self._token_pattern = _build_token_pattern(token_format)
        self._use_ner = use_ner
        self._ner_detector = None
        self._dictionary_detector = (
            DictionaryDetector(dictionary, match_partials=match_partials) if dictionary else None
        )
        self._surrogates = (
            SurrogateGenerator(seed=seed, custom_replacements=custom_replacements)
            if mode == "surrogate"
            else None
        )
        self._audit_log = audit_log
        self._policy_id = policy_id
        self._ttl_seconds = ttl_seconds

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def rkn140_method(self) -> str:
        return RKN140_METHOD_SURROGATES if self._mode == "surrogate" else RKN140_METHOD_IDENTIFIERS

    def _detectors(self) -> list:
        dets: list = [structural]
        if self._dictionary_detector is not None:
            dets.append(self._dictionary_detector)
        if self._use_ner:
            if self._ner_detector is None:
                from .detectors.ner import NatashaDetector

                self._ner_detector = NatashaDetector()
            dets.append(self._ner_detector)
        return dets

    def _next_id_token(self, entity_type: str, counters: dict[str, int], reserved: set[str]) -> str:
        """Следующий свободный номер токена для entity_type, пропуская зарезервированные."""
        n = counters.get(entity_type, 0)
        while True:
            n += 1
            candidate = self._token_format.format(type=entity_type, n=n)
            if candidate not in reserved:
                counters[entity_type] = n
                return candidate

    def _next_replacement(
        self,
        entity_type: str,
        original: str,
        counters: dict[str, int],
        reserved: set[str],
        source_text: str,
    ) -> str:
        if self._mode == "id":
            return self._next_id_token(entity_type, counters, reserved)

        assert self._surrogates is not None
        n = counters.get(entity_type, 0) + 1
        counters[entity_type] = n
        for offset in range(40):
            candidate = self._surrogates.generate(entity_type, original, reserved, n + offset)
            if candidate not in reserved and candidate not in source_text:
                reserved.add(candidate)
                return candidate
        return self._next_id_token(entity_type, counters, reserved)

    def tokenize_vault(self, text: str) -> tuple[str, Vault, AuditRecord | None]:
        """Обезличить текст и вернуть `(обезличенный_текст, Vault, AuditRecord | None)`.

        Соответствует требованиям Приказа РКН № 140: ключ (`Vault`) возвращается отдельно от
        обезличенного текста; при подключённом `audit_log` фиксируется запись учёта без сырых ПДн.
        """
        spans: list[Span] = []
        for detector in self._detectors():
            spans.extend(detector.detect(text))
        spans = resolve_overlaps(spans)

        reserved = {m.group() for m in self._token_pattern.finditer(text)}
        mapping: dict[str, str] = {}
        entity_types: dict[str, str] = {}
        value_to_token: dict[tuple[str, str], str] = {}
        counters: dict[str, int] = {}
        counts: Counter[str] = Counter()

        out_parts: list[str] = []
        cursor = 0
        for span in spans:
            out_parts.append(text[cursor : span.start])
            counts[span.entity_type] += 1

            key = (span.entity_type, span.value.strip())
            token = value_to_token.get(key)
            if token is None:
                token = self._next_replacement(span.entity_type, span.value, counters, reserved, text)
                value_to_token[key] = token
                mapping[token] = span.value
                entity_types[token] = span.entity_type

            out_parts.append(token)
            cursor = span.end

        out_parts.append(text[cursor:])
        output_text = "".join(out_parts)

        vault = Vault(
            mapping=mapping,
            entity_types=entity_types,
            method=self.rkn140_method,
            ttl_seconds=self._ttl_seconds,
        )
        audit_entry: AuditRecord | None = None
        if self._audit_log is not None:
            audit_entry = self._audit_log.record(
                operation="tokenize",
                policy_id=self._policy_id,
                rkn140_method=self.rkn140_method,
                vault_id=vault.vault_id,
                input_text=text,
                output_text=output_text,
                entity_counts=dict(counts),
            )
        return output_text, vault, audit_entry

    def tokenize(self, text: str) -> tuple[str, dict[str, str]]:
        """Заменить найденные ПДн на токены или суррогаты. Возвращает `(текст, vault_dict)`."""
        output_text, vault, _ = self.tokenize_vault(text)
        return output_text, vault.mapping

    def detokenize(
        self,
        text: str,
        vault: dict[str, str] | Vault,
        morph: bool = False,
    ) -> str:
        """Восстановить исходные значения из токенов/суррогатов.

        Принимает либо `dict[str, str]`, либо объект `Vault` (с проверкой TTL).
        """
        if isinstance(vault, Vault):
            if vault.is_expired():
                raise VaultExpiredError(f"Vault {vault.vault_id} has expired (ttl={vault.ttl_seconds}s)")
            mapping = vault.mapping
            vault_id = vault.vault_id
            method = vault.method
        else:
            mapping = vault
            vault_id = "dict"
            method = self.rkn140_method

        if not morph:
            out = text
            for token in sorted(mapping, key=len, reverse=True):
                out = out.replace(token, mapping[token])
        else:
            from .morph import detect_case, inflect_name

            occurrences: list[tuple[int, int, str]] = []
            for token in sorted(mapping, key=len, reverse=True):
                start = 0
                while True:
                    idx = text.find(token, start)
                    if idx == -1:
                        break
                    occurrences.append((idx, idx + len(token), token))
                    start = idx + len(token)
            occurrences.sort(key=lambda o: o[0])

            out_parts: list[str] = []
            cursor = 0
            for start, end, token in occurrences:
                if start < cursor:
                    continue
                out_parts.append(text[cursor:start])
                value = mapping[token]
                case = detect_case(text, start)
                out_parts.append(inflect_name(value, case) if case else value)
                cursor = end
            out_parts.append(text[cursor:])
            out = "".join(out_parts)

        if self._audit_log is not None:
            self._audit_log.record(
                operation="detokenize",
                policy_id=self._policy_id,
                rkn140_method=method,
                vault_id=vault_id,
                input_text=text,
                output_text=out,
                entity_counts={"RESTORED_KEYS": len(mapping)},
            )
        return out
