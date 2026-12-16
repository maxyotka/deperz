"""NER-детектор на Natasha.

Импорт natasha — ЛЕНИВЫЙ (только внутри __init__), чтобы deperz.core работал и без
установленной natasha (она тяжёлая: тянет модели эмбеддингов). Устанавливается опционально:
`pip install deperz[ner]`.

Пост-фильтр (R3-харденинг, research/R3_findings.md): Natasha систематически метит номера
норм/госаббревиатуры как ORG/LOC, а командные глаголы в начале предложения — как PER
(«Подготовь письмо» -> PER «Подготовь»). structural/dictionary у этой проблемы не было (0
ложных на трудных негативах R3) — фильтруем только выход NER, здесь же.
"""

import re

from ..spans import Span

# Приоритет NER-спанов — самый низкий: structural (с чек-суммой/меткой) и dictionary
# (известные значения) при пересечении всегда перекрывают догадку модели.
PRIORITY_NER = 10

_INSTALL_HINT = "Natasha не установлена. Установите дополнительную зависимость: pip install deperz[ner]"

# Natasha PER/ORG/LOC -> наши entity_type (совпадают по имени, маппинг для явности/защиты
# от появления новых типов у Natasha, которые мы сознательно не поддерживаем).
_TYPE_MAP = {"PER": "PER", "ORG": "ORG", "LOC": "LOC"}

# ── 1. Safe-zones номеров нормативных документов/пунктов ──────────────────────────────────
# НЕ детекторы ПДн — это НЕ маскируется. Единственная роль: любой NER-спан, пересекающийся с
# такой зоной, отбрасывается (номер СП/ФЗ/ГОСТ/Приказа — не организация и не адрес).
_NORM_LABEL = (
    r"(?:СП|СНиП|СанПиН|ГОСТ(?:\s*Р)?|ТР\s*ТС|ФЗ|ПП|"
    r"Приказ[а-я]*|Постановлени[а-я]*|Федеральны[а-я]+\s+закон[а-я]*)"
)
NORM_ZONE_RE = re.compile(
    _NORM_LABEL
    + r"(?:\s+(?:РФ|России|СССР))?"  # опц. «РФ»/«России» сразу после метки (ПП РФ)
    + r"(?:\s+[А-Я]{2,10})?"  # опц. ведомство после «Приказ» (Приказ МЧС)
    + r"[\s№.:-]*\d[\dА-Яа-я./\-]*",  # сам номер: цифры + точки/дефисы/буквы (Р 12.1.004-91)
    re.IGNORECASE,
)
# Пункты/таблицы («п.4.2.1», «таблица 5.3») — метки-организации нет, отдельный паттерн.
NORM_CLAUSE_RE = re.compile(
    r"\bп\.?\s*\d+(?:\.\d+)*\b|\bтабл(?:ица|\.)\s*\d+(?:\.\d+)?\b", re.IGNORECASE
)

# ── 2. Денилист одиночных гос/норм-аббревиатур ────────────────────────────────────────────
# Одно слово из списка, размеченное NER как ORG/LOC/PER — почти всегда не ПДн, а аббревиатура
# нормативки/госоргана вне контекста, который поймала бы safe-zone выше (например «ЕГРЮЛ» без
# последующего номера). Список сознательно короткий (минимализм) — расширять по находкам R3
# и по живым срабатываниям (ниже — деловые/проектные/строительные сокращения документов и
# инженерных систем/разделов; это НЕ названия организаций, поэтому в денилисте безопасны).
_ABBREV_DENYLIST = {
    "сп", "фз", "гост", "снип", "санпин", "пп", "рф", "мчс", "мвд", "гк", "нк", "ук",
    "коап", "ркн", "фстэк", "фсб", "минцифры", "роскомнадзор", "окпд2", "пб",
    "тр", "тс", "егрюл", "егрип",
    # документы (КП/ТЗ/ТКП — коммерческие/технические; РД/ПД/ПСД/ИД/ИРД — проектная и
    # исполнительная документация; СТУ — спецтехусловия):
    "кп", "тз", "ткп", "рд", "пд", "псд", "ид", "ирд", "сту",
    # виды работ (СМР — строительно-монтажные, ПНР — пусконаладочные):
    "смр", "пнр",
    # инженерные разделы/системы (ОВ — отопление и вентиляция, ВК — водопровод и
    # канализация, ЭОМ — электрооборудование и освещение, АУПС/СОУЭ/АПС — пожарная
    # автоматика):
    "ов", "вк", "эом", "аупс", "соуэ", "апс",
}

# ── 3. Императивы, ошибочно принятые за PER ────────────────────────────────────────────────
# Одиночный PER в начале предложения, совпадающий с командным глаголом — почти наверняка
# инструкция («Подготовь письмо»), а не имя. Стоплист — основной механизм (см. R3 ТЗ: не
# тянуть pymorphy в NER жёстко ради опциональной проверки части речи).
_IMPERATIVE_STOPLIST = {
    "подготовь", "составь", "напиши", "проверь", "свяжись", "отправь", "уточни",
    "согласуй", "позвони", "перезвони", "оформи", "заполни", "подпиши", "передай",
    "организуй", "запланируй", "назначь", "утверди", "исправь", "добавь", "удали", "обнови",
    "оцени", "сравни", "проанализируй", "выпиши",
}


def _is_sentence_start(text: str, pos: int) -> bool:
    prefix = text[:pos].rstrip()
    return prefix == "" or prefix[-1] in ".!?\n]:—–-"


def _filter_ner_spans(text: str, spans: list[Span]) -> list[Span]:
    zones = [(m.start(), m.end()) for m in NORM_ZONE_RE.finditer(text)]
    zones += [(m.start(), m.end()) for m in NORM_CLAUSE_RE.finditer(text)]

    result = []
    for span in spans:
        if any(span.start < z_end and z_start < span.end for z_start, z_end in zones):
            continue  # 1. попал в safe-zone номера нормы/пункта

        word = span.value.strip().lower()
        is_single_word = " " not in span.value.strip()

        if is_single_word and word in _ABBREV_DENYLIST:
            continue  # 2. одиночная гос/норм-аббревиатура

        if (
            span.entity_type == "PER"
            and is_single_word
            and word in _IMPERATIVE_STOPLIST
            and _is_sentence_start(text, span.start)
        ):
            continue  # 3. командный глагол в начале предложения, размеченный как PER

        result.append(span)
    return result


def _ensure_pkg_resources_shim() -> None:
    """Совместимость pymorphy2 (внутри natasha) с setuptools>=81, где удалён pkg_resources."""
    import importlib.metadata
    import sys
    import types

    if "pkg_resources" in sys.modules:
        return
    try:
        import pkg_resources  # noqa: F401
        return
    except ImportError:
        pass

    shim = types.ModuleType("pkg_resources")

    def iter_entry_points(group: str, name: str | None = None):
        eps = importlib.metadata.entry_points()
        selected = eps.select(group=group) if hasattr(eps, "select") else eps.get(group, ())
        for ep in selected:
            if name is None or ep.name == name:
                yield ep

    class WorkingSet:
        def iter_entry_points(self, group: str, name: str | None = None):
            return iter_entry_points(group, name)

    shim.iter_entry_points = iter_entry_points  # type: ignore[attr-defined]
    shim.WorkingSet = WorkingSet  # type: ignore[attr-defined]
    sys.modules["pkg_resources"] = shim


class NatashaDetector:
    """Обёртка над Natasha NER. Тяжёлые модели инициализируются только здесь, в конструкторе."""

    def __init__(self) -> None:
        _ensure_pkg_resources_shim()
        try:
            from natasha import Doc, MorphVocab, NewsEmbedding, NewsNERTagger, Segmenter
        except ImportError as exc:
            raise ImportError(_INSTALL_HINT) from exc

        self._doc_cls = Doc
        self._segmenter = Segmenter()
        self._morph_vocab = MorphVocab()
        embedding = NewsEmbedding()
        self._ner_tagger = NewsNERTagger(embedding)

    def detect(self, text: str) -> list[Span]:
        doc = self._doc_cls(text)
        doc.segment(self._segmenter)
        doc.tag_ner(self._ner_tagger)

        spans: list[Span] = []
        for span in doc.spans:
            entity_type = _TYPE_MAP.get(span.type)
            if entity_type is None:
                continue
            value = text[span.start : span.stop]
            spans.append(Span(span.start, span.stop, entity_type, value, PRIORITY_NER))
        return _filter_ner_spans(text, spans)
