"""Couverture de lecture du texte intégral : quelles pages ont été affichées par `fulltext show`.

Leçon de l'agent researcher (2026-11-23) : contrôler que les extraits cités existent ne dit pas ce qui a été
lu. L'état de l'art du projet decentralized-ai-governance annonçait 53 publications « lues en texte
intégral » alors que seuls le résumé, l'introduction, la conclusion et les limites l'avaient été. Chaque page
affichée est donc enregistrée, et le texte principal (jusqu'au début des références) doit l'avoir été en
entier. Une page affichée n'est pas la preuve qu'elle a été comprise : c'est le minimum vérifiable.

Leçon de la même veille (2026-11-30) : chaque appel au modèle renvoie toute la conversation, donc chaque
lecture coûte plus que la précédente ; le researcher a épuisé son quota à la 8e lecture sur 10. Ne sont donc
plus exigées : les pages entièrement occupées par l'état de l'art du papier (related work, prior work,
literature review, state of the art), qui résume d'autres publications, et la lecture complète d'un texte
trop long (rapport de 203 pages, 615 000 caractères), qui se cite sur son résumé ou sur les pages lues.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

# Titre de bibliographie seul sur sa ligne, éventuellement numéroté (« 7 References », « VIII. REFERENCES »).
_REFERENCES_RE = re.compile(
    r"^[ \t]*(?:[0-9]+\.?|[IVXL]+\.)?[ \t]*(references|bibliography|références|bibliographie|literature cited)"
    r"[ \t]*:?[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)

# Section d'état de l'art du papier : titre numéroté (« 2 Related Work », « II. RELATED WORK », titres mixtes
# comme « Background and Related Work »), jusqu'au titre numéroté suivant. Même liste que paper_sections.py
# du researcher (iexec-openclaw).
_RELATED_RE = re.compile(r"related\s+works?|prior\s+work|previous\s+work|literature\s+review|state\s+of\s+the\s+art",
                         re.IGNORECASE)
_HEADING_RE = re.compile(r"^[ \t]*([0-9]{1,2}|[IVX]{1,5})\.?[ \t]+([A-Z][^\n]{2,80}?)[ \t]*$", re.MULTILINE)
_ROMAN = {"I": 1, "V": 5, "X": 10}

# Au-delà, la lecture complète n'est pas exigée (texte principal hors pages facultatives). Les papiers lus par
# le researcher gardent 40 000 à 60 000 caractères ; le rapport juridique écarté le 2026-11-30 en avait 615 000.
MAX_FULL_READING_PAGES = 60
MAX_FULL_READING_CHARS = 120_000


def _heading_number(label: str) -> int:
    if label.isdigit():
        return int(label)
    values = [_ROMAN[c] for c in label]
    return sum(-v if i + 1 < len(values) and v < values[i + 1] else v for i, v in enumerate(values))


def related_work_pages(pages: list[str], main_end: int) -> set[int]:
    """Pages du texte principal entièrement comprises dans la section d'état de l'art du papier.

    La page où commence la section et celle où commence la suivante restent à lire (elles portent aussi
    d'autre texte). Sans titre numéroté suivant, rien n'est retiré : mieux vaut lire trop que perdre du texte.
    """
    starts, text = [], ""
    for page in pages[:main_end]:
        starts.append(len(text))
        text += page + "\n"
    headings = list(_HEADING_RE.finditer(text))
    optional: set[int] = set()
    for i, heading in enumerate(headings):
        if not _RELATED_RE.search(heading.group(2)):
            continue
        number = _heading_number(heading.group(1))
        following = next((h for h in headings[i + 1:] if _heading_number(h.group(1)) == number + 1), None)
        if following is None:
            continue
        begin, end = heading.start(), following.start()
        for index, start in enumerate(starts):
            stop = starts[index + 1] if index + 1 < len(starts) else len(text)
            if start > begin and stop <= end:
                optional.add(index + 1)
    return optional


def references_start(pages: list[str]) -> int | None:
    """Page (numérotée à partir de 1) où commence la bibliographie, ou None si elle n'est pas repérée.

    Le titre n'est cherché qu'à partir de la deuxième page et après le premier tiers du texte, pour ne pas
    prendre une table des matières pour la bibliographie.
    """
    first = max(2, len(pages) // 3 + 1)
    for number in range(first, len(pages) + 1):
        if _REFERENCES_RE.search(pages[number - 1]):
            return number
    return None


def format_ranges(numbers: Iterable[int]) -> str:
    """[1, 2, 3, 5, 7, 8] -> « 1-3, 5, 7-8 »."""
    ranges: list[str] = []
    ordered = sorted(set(numbers))
    i = 0
    while i < len(ordered):
        j = i
        while j + 1 < len(ordered) and ordered[j + 1] == ordered[j] + 1:
            j += 1
        ranges.append(str(ordered[i]) if i == j else f"{ordered[i]}-{ordered[j]}")
        i = j + 1
    return ", ".join(ranges)


@dataclass
class Coverage:
    paper_id: str
    page_count: int
    # Dernière page du texte principal : la page où commencent les références (elle porte souvent la fin
    # de la conclusion), ou la dernière page si les références ne sont pas repérées.
    main_end: int
    references_from: int | None
    read: set[int] = field(default_factory=set)
    # Pages de l'état de l'art du papier : lecture facultative.
    optional: set[int] = field(default_factory=set)
    # Caractères des pages à lire (texte principal sans les pages facultatives).
    required_chars: int = 0

    @property
    def required(self) -> list[int]:
        return [n for n in range(1, self.main_end + 1) if n not in self.optional]

    @property
    def unread_main(self) -> list[int]:
        return [n for n in self.required if n not in self.read]

    @property
    def complete(self) -> bool:
        return not self.unread_main

    @property
    def too_long(self) -> bool:
        """Texte trop long : lecture complète non exigée, la publication se cite sur son résumé ou les pages lues."""
        return len(self.required) > MAX_FULL_READING_PAGES or self.required_chars > MAX_FULL_READING_CHARS

    def summary(self) -> str:
        required = len(self.required)
        text = f"{required - len(self.unread_main)}/{required} pages du texte principal lues"
        if self.unread_main:
            text += f" (non lues : {format_ranges(self.unread_main)})"
        if self.optional:
            text += f" ; état de l'art du papier, facultatif : {format_ranges(self.optional)}"
        if self.references_from:
            text += f" ; références à partir de la page {self.references_from}"
        if self.too_long and not self.complete:
            text += (f" ; trop long ({required} pages, {self.required_chars} caractères) : lecture complète "
                     "non exigée")
        return text

    def as_dict(self, detailed: bool = False) -> dict:
        """Couverture exportée (matrice de preuves). `detailed` ajoute les pages facultatives et le plafond :
        hors des exports, dont le format est figé (instantanés de non-régression)."""
        result = {
            "page_count": self.page_count,
            "main_pages": self.main_end,
            "references_from": self.references_from,
            "pages_read": sorted(self.read),
            "unread_main_pages": self.unread_main,
            "complete": self.complete,
        }
        if detailed:
            result |= {"optional_pages": sorted(self.optional), "too_long": self.too_long}
        return result


def coverage(paper_id: str, pages: list[str], read: set[int]) -> Coverage:
    start = references_start(pages)
    main_end = start or len(pages)
    optional = related_work_pages(pages, main_end)
    return Coverage(
        paper_id=paper_id,
        page_count=len(pages),
        main_end=main_end,
        references_from=start,
        read={n for n in read if 1 <= n <= len(pages)},
        optional=optional,
        required_chars=sum(len(pages[n - 1]) for n in range(1, main_end + 1) if n not in optional),
    )


def check_reading(coverages: Iterable[Coverage], project_id: str) -> list[str]:
    """Erreurs : publications incluses dont le texte intégral est disponible mais pas lu en entier.

    Un texte trop long (`too_long`) n'en fait pas partie : voir `long_papers`.
    """
    errors = []
    for c in coverages:
        if not c.complete and not c.too_long:
            unread = c.unread_main
            errors.append(
                f"{c.paper_id} : texte intégral disponible, pages du texte principal jamais affichées : "
                f"{format_ranges(unread)} (`fulltext show {project_id} {c.paper_id} --pages {unread[0]}-{c.main_end}`)"
            )
    return errors


def long_papers(coverages: Iterable[Coverage]) -> list[str]:
    """Avertissements : textes trop longs, pas lus en entier, à signaler dans les limites de l'état de l'art."""
    return [
        f"{c.paper_id} : texte trop long ({len(c.required)} pages, {c.required_chars} caractères ; plafonds "
        f"{MAX_FULL_READING_PAGES} pages, {MAX_FULL_READING_CHARS} caractères), pas lu en entier : le citer sur son "
        "résumé ou sur les pages lues, et le signaler dans les Limites"
        for c in coverages if c.too_long and not c.complete
    ]


def outline(pages: list[str], read: set[int], width: int = 90) -> list[dict]:
    """Plan du texte : pour chaque page, sa taille, son statut de lecture et sa première ligne."""
    start = references_start(pages)
    optional = related_work_pages(pages, start or len(pages))
    rows = []
    for number, text in enumerate(pages, start=1):
        first_line = next((line.strip() for line in text.splitlines() if line.strip()), "")
        rows.append({
            "page": number,
            "chars": len(text),
            "read": number in read,
            "references": start is not None and number >= start,
            "optional": number in optional,
            "first_line": first_line[:width],
        })
    return rows


def select_pages(pages: list[str], first: int, last: int, max_chars: int) -> list[int]:
    """Pages de `first` à `last` à afficher sans dépasser `max_chars` ; la première est toujours affichée."""
    selected: list[int] = []
    total = 0
    for number in range(first, last + 1):
        size = len(pages[number - 1])
        if selected and total + size > max_chars:
            break
        selected.append(number)
        total += size
    return selected


def parse_page_range(value: str, page_count: int) -> tuple[int, int]:
    """« 3 » ou « 3-7 » -> (3, 7), borné au nombre de pages."""
    match = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+)\s*)?", value)
    if not match:
        raise ValueError(f"plage de pages invalide : {value!r} (attendu N ou N-M)")
    first = int(match.group(1))
    last = int(match.group(2) or first)
    if not 1 <= first <= last:
        raise ValueError(f"plage de pages invalide : {value!r}")
    if first > page_count:
        raise ValueError(f"le texte a {page_count} pages")
    return first, min(last, page_count)
