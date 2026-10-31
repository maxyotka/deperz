"""Спаны — фрагменты текста, найденные детекторами.

Каждый детектор (structural/dictionary/ner) возвращает список Span. Ядро (core.Deperz)
собирает спаны от всех детекторов, разруливает пересечения через resolve_overlaps и только
затем заменяет их на токены.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Span:
    """Найденный фрагмент текста с типом сущности.

    priority: чем больше — тем важнее при разрешении пересечений. Структурные детекторы
    с явной меткой реквизита или валидной контрольной суммой получают высокий priority,
    словарные (известные ФИО/названия) — средний, NER (Natasha) — низкий.
    """

    start: int
    end: int
    entity_type: str
    value: str
    priority: int


def resolve_overlaps(spans: list[Span]) -> list[Span]:
    """Убрать пересекающиеся спаны.

    При пересечении побеждает спан с большим priority; при равном priority — более широкий
    (длинный) спан. Возвращает непересекающийся список, отсортированный по start.
    """
    ordered = sorted(spans, key=lambda s: (-s.priority, -(s.end - s.start)))
    chosen: list[Span] = []
    for span in ordered:
        if any(span.start < c.end and c.start < span.end for c in chosen):
            continue
        chosen.append(span)
    return sorted(chosen, key=lambda s: s.start)
