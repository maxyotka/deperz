"""Ядро deperz: сборка детекторов, токенизация текста и обратная детокенизация."""

import re

from .detectors import structural
from .detectors.dictionary import DictionaryDetector
from .spans import Span, resolve_overlaps

_PLACEHOLDER_RE = re.compile(r"\{type\}|\{n\}")


def _build_token_pattern(token_format: str) -> re.Pattern:
    """Регекс, матчащий ЛЮБУЮ строку синтаксически вида token_format (R4-фикс #1).

    Нужен, чтобы найти в исходном тексте литералы, УЖЕ похожие на токен (например,
    пользователь цитирует пример «[PER_1]» или чужой промпт), и не выдать реальной сущности
    тот же номер — иначе detokenize испортит и этот пред-существующий литерал тоже.
    Экранируем только литеральные куски шаблона; {type} -> \\w+, {n} -> \\d+.
    """
    parts: list[str] = []
    last = 0
    for m in _PLACEHOLDER_RE.finditer(token_format):
        parts.append(re.escape(token_format[last : m.start()]))
        parts.append(r"\w+" if m.group() == "{type}" else r"\d+")
        last = m.end()
    parts.append(re.escape(token_format[last:]))
    return re.compile("".join(parts))


class Deperz:
    """Обратимая псевдонимизация: детекторы -> спаны -> уникальные стабильные токены -> vault.

    Свойства:
      - консистентность: одно и то же значение в пределах одного tokenize() всегда получает
        один и тот же токен;
      - обратимость: detokenize(tokenize(text)[0], vault) восстанавливает исходный text;
      - нумерация токенов сквозная per entity_type (PER_1, PER_2, ...).
    """

    def __init__(
        self,
        dictionary: dict[str, list[str]] | None = None,
        use_ner: bool = False,
        token_format: str = "[{type}_{n}]",
    ) -> None:
        self._token_format = token_format
        self._token_pattern = _build_token_pattern(token_format)
        self._use_ner = use_ner
        # NatashaDetector — тяжёлая (модели эмбеддингов), поэтому создаётся лениво при первом
        # tokenize(), а не здесь: конструктор Deperz должен оставаться дешёвым.
        self._ner_detector = None
        self._dictionary_detector = DictionaryDetector(dictionary) if dictionary else None

    def _detectors(self) -> list:
        dets: list = [structural]
        if self._dictionary_detector is not None:
            dets.append(self._dictionary_detector)
        if self._use_ner:
            if self._ner_detector is None:
                # Ленивый импорт: модуль ner.py сам ленив насчёт natasha, но откладываем и
                # создание экземпляра до первого реального использования.
                from .detectors.ner import NatashaDetector

                self._ner_detector = NatashaDetector()
            dets.append(self._ner_detector)
        return dets

    def _next_token(self, entity_type: str, counters: dict[str, int], reserved: set[str]) -> str:
        """Следующий свободный номер токена для entity_type, пропуская зарезервированные
        (R4-фикс #1) — литералы вида «[PER_3]», уже присутствующие в исходном тексте."""
        n = counters.get(entity_type, 0)
        while True:
            n += 1
            candidate = self._token_format.format(type=entity_type, n=n)
            if candidate not in reserved:
                counters[entity_type] = n
                return candidate

    def tokenize(self, text: str) -> tuple[str, dict[str, str]]:
        """Заменить найденные ПДн на токены. Возвращает (текст с токенами, vault)."""
        spans: list[Span] = []
        for detector in self._detectors():
            spans.extend(detector.detect(text))
        spans = resolve_overlaps(spans)

        # R4-фикс #1: литералы, уже похожие на токен, зарезервированы — генератор новых
        # номеров их обходит, чтобы detokenize потом не задел пред-существующий текст.
        reserved = {m.group() for m in self._token_pattern.finditer(text)}

        vault: dict[str, str] = {}
        # Консистентность: одинаковая ТОЧНАЯ поверхностная форма значения (per entity_type)
        # -> один и тот же токен. R4-фикс #2: ключ — точное написание span.value (без lower()) —
        # иначе «иван петров» и «Иван Петров» схлопывались бы в один токен и восстановление
        # тихо портило регистр второго вхождения. Сама ДЕТЕКЦИЯ (словарь/NER) при этом
        # остаётся регистронезависимой — это дело детекторов, не ключа консистентности здесь.
        value_to_token: dict[tuple[str, str], str] = {}
        counters: dict[str, int] = {}

        out_parts: list[str] = []
        cursor = 0
        for span in spans:
            out_parts.append(text[cursor : span.start])

            key = (span.entity_type, span.value.strip())
            token = value_to_token.get(key)
            if token is None:
                token = self._next_token(span.entity_type, counters, reserved)
                value_to_token[key] = token
                vault[token] = span.value

            out_parts.append(token)
            cursor = span.end

        out_parts.append(text[cursor:])
        return "".join(out_parts), vault

    def detokenize(self, text: str, vault: dict[str, str], morph: bool = False) -> str:
        """Заменить токены обратно на исходные значения.

        Токены заменяются в порядке убывания длины (защита от префиксных коллизий). Токен,
        которого нет в тексте (LLM могла вернуть не все токены), просто пропускается.

        morph=True (опционально, требует `pip install deperz[morph]`): перед подстановкой
        пытается определить падеж слота по предлогу перед токеном и склонить значение
        (см. deperz/morph.py, research/R2_findings.md). Покрывает только простое предложное
        управление — частичная, консервативная полировка, а не полное решение (см. findings).
        При morph=False поведение не меняется (наивная подстановка, как раньше).
        """
        if not morph:
            out = text
            for token in sorted(vault, key=len, reverse=True):
                out = out.replace(token, vault[token])
            return out

        from .morph import detect_case, inflect_name

        # Разные вхождения одного токена могут требовать разных падежей — обрабатываем
        # позиционно (все вхождения всех токенов, отсортированные по месту в тексте), а не
        # глобальным replace.
        occurrences: list[tuple[int, int, str]] = []
        for token in sorted(vault, key=len, reverse=True):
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
                continue  # защита от пересечения вхождений разных токенов
            out_parts.append(text[cursor:start])
            value = vault[token]
            case = detect_case(text, start)
            out_parts.append(inflect_name(value, case) if case else value)
            cursor = end
        out_parts.append(text[cursor:])
        return "".join(out_parts)
