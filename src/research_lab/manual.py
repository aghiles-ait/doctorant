"""Ajout manuel d'une publication à partir d'un PDF déposé par le chercheur.

Le PDF ne sert pas de source de métadonnées : le code y cherche un identifiant (DOI ou arXiv) en
première ou deuxième page, ou le reçoit du chercheur, puis prend les métadonnées officielles chez
OpenAlex (DOI) ou arXiv. Le titre officiel doit figurer dans les deux premières pages du PDF : un DOI
cité en bas de page ou mal recopié ne peut pas rattacher le texte d'un autre papier. Sans identifiant
vérifiable, l'ajout est refusé : une publication de la base a toujours un identifiant externe.

- Publication déjà dans le projet : seul le texte intégral est rattaché (à tout état du workflow).
- Sinon (état LITERATURE_SEARCH seulement) : l'ajout est journalisé comme une recherche (SEARCH-xxx,
  requête « ajout manuel : <fichier> »), la publication arrive « à trier » avec son texte intégral, et
  la déduplication sur toute la base est celle des recherches.
"""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from research_lab import __version__
from research_lab.config import Settings
from research_lab.corpus import merge_hits
from research_lab.fulltext import EXTRACTOR, extract_pages, pages_bytes
from research_lab.providers.arxiv import ArxivProvider
from research_lab.providers.base import ProviderError
from research_lab.providers.openalex import OpenAlexProvider
from research_lab.schemas.evidence import FulltextRecord, FulltextStatus
from research_lab.schemas.paper import Paper, PaperMetadata, PaperStatus, Source, SourceHit
from research_lab.schemas.search import SearchExecution, SearchQuery, SearchStatus, SourceResult, SourceStatus
from research_lab.storage.repositories import (
    ProjectRepository,
    highest_id,
    load_all_papers,
    load_fulltext,
    next_search_id,
    now,
    save_fulltext,
    sha256,
)
from research_lab.validation.evidence import match_key
from research_lab.validation.references import arxiv_id_from_doi, normalize_arxiv_id, normalize_doi
from research_lab.workflow.state import ResearchState

MANUAL_QUERY_PREFIX = "ajout manuel : "
# Pages où chercher l'identifiant et le titre : au-delà, ce sont surtout des références citées.
IDENTITY_PAGES = 2
# Part des mots du titre officiel (3 lettres ou plus) qui doivent figurer dans ces pages.
TITLE_MATCH_RATIO = 0.8
# Identifiants trouvés essayés au plus (chaque essai inconnu de la base coûte un appel d'API).
MAX_CANDIDATES = 3

_DOI_RE = re.compile(r"\b10\.\d{4,9}/[^\s\"<>]+")
_ARXIV_RE = re.compile(r"arXiv\s*:\s*([a-z.-]*/?\d{4}\.?\d{3,5}(?:v\d+)?)|arxiv\.org/(?:abs|pdf)/([^\s?#]+)", re.IGNORECASE)


class ManualAddError(Exception):
    pass


class Resolver(Protocol):
    def lookup_doi(self, doi: str) -> tuple[SourceHit | None, str]: ...

    def lookup_arxiv(self, arxiv_id: str) -> tuple[SourceHit | None, str]: ...


class ProviderResolver:
    """Métadonnées officielles : OpenAlex pour un DOI, arXiv pour un identifiant arXiv."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _config(self, source: Source):
        config = self._settings.sources.providers.get(source)
        if config is None or not config.enabled:
            raise ManualAddError(f"Source {source} désactivée ou absente de config/academic-sources.yaml")
        return config

    def lookup_doi(self, doi: str) -> tuple[SourceHit | None, str]:
        provider = OpenAlexProvider(self._config(Source.OPENALEX), self._settings.sources.retry)
        return provider.lookup_doi(doi)

    def lookup_arxiv(self, arxiv_id: str) -> tuple[SourceHit | None, str]:
        provider = ArxivProvider(self._config(Source.ARXIV), self._settings.sources.retry)
        return provider.lookup(arxiv_id)


@dataclass
class Identifier:
    kind: str  # "doi" ou "arxiv"
    value: str

    def __str__(self) -> str:
        return f"{'DOI' if self.kind == 'doi' else 'arXiv'} {self.value}"


@dataclass
class ManualAddResult:
    paper_id: str
    title: str
    identifier: str
    outcome: str  # "new" (nouvelle publication), "added" (connue de la base, ajoutée au projet), "in_project"
    status: PaperStatus
    search_id: str | None
    fulltext: str  # "saved", "already_available"

    def as_dict(self) -> dict:
        return {**self.__dict__, "status": str(self.status)}


def find_identifiers(pages: list[str]) -> list[Identifier]:
    """DOI puis identifiants arXiv trouvés dans les premières pages, sans doublon, dans l'ordre du texte."""
    text = "\n".join(pages[:IDENTITY_PAGES])
    found: list[Identifier] = []

    def add(identifier: Identifier) -> None:
        if all(identifier.value != f.value for f in found):
            found.append(identifier)

    arxiv: list[Identifier] = []
    for match in _DOI_RE.finditer(text):
        doi = normalize_doi(match.group(0).rstrip(".,;:)]}'"))
        if doi is None:
            continue
        if arxiv_id := arxiv_id_from_doi(doi):
            arxiv.append(Identifier("arxiv", arxiv_id))
        else:
            add(Identifier("doi", doi))
    for match in _ARXIV_RE.finditer(text):
        if arxiv_id := normalize_arxiv_id(match.group(1) or match.group(2)):
            arxiv.append(Identifier("arxiv", arxiv_id))
    for identifier in arxiv:
        add(identifier)
    return found


def given_identifier(doi: str | None, arxiv_id: str | None) -> Identifier | None:
    if doi and arxiv_id:
        raise ManualAddError("Donner --doi ou --arxiv, pas les deux")
    if doi:
        normalized = normalize_doi(doi)
        if normalized is None:
            raise ManualAddError(f"DOI invalide : {doi!r} (forme attendue : 10.xxxx/…)")
        if from_doi := arxiv_id_from_doi(normalized):
            return Identifier("arxiv", from_doi)
        return Identifier("doi", normalized)
    if arxiv_id:
        normalized = normalize_arxiv_id(arxiv_id)
        if normalized is None:
            raise ManualAddError(f"Identifiant arXiv invalide : {arxiv_id!r} (forme attendue : 2401.01234)")
        return Identifier("arxiv", normalized)
    return None


def title_in_pages(title: str, pages: list[str]) -> bool:
    """Le titre officiel figure-t-il dans les premières pages du PDF (mots de 3 lettres ou plus) ?"""
    words = [key for w in title.split() if len(key := match_key(w)) >= 3]
    if not words:
        return False
    text = match_key("".join(pages[:IDENTITY_PAGES]))
    return sum(w in text for w in words) / len(words) >= TITLE_MATCH_RATIO


def _local(papers: list[Paper], identifier: Identifier) -> Paper | None:
    field = "doi" if identifier.kind == "doi" else "arxiv_id"
    return next((p for p in papers if getattr(p, field) == identifier.value), None)


def _extract(pdf: bytes, settings: Settings) -> list[str]:
    config = settings.sources.fulltext
    if not pdf.startswith(b"%PDF-"):
        raise ManualAddError("Ce fichier n'est pas un PDF")
    if len(pdf) > config.max_pdf_mb * 1024 * 1024:
        raise ManualAddError(f"PDF de plus de {config.max_pdf_mb} Mo (sources.fulltext.max_pdf_mb)")
    try:
        pages = extract_pages(pdf)
    except Exception as exc:  # PDF non fiable : toute erreur de lecture est un refus
        raise ManualAddError(f"Extraction du texte impossible ({type(exc).__name__}: {exc})") from exc
    if sum(len(p.strip()) for p in pages) < config.min_extracted_chars:
        raise ManualAddError("Texte non extractible (PDF scanné ?) : rien à lire ni à citer")
    return pages


def add_pdf(
    repo: ProjectRepository,
    settings: Settings,
    pdf: bytes,
    filename: str,
    resolver: Resolver,
    doi: str | None = None,
    arxiv_id: str | None = None,
) -> ManualAddResult:
    """Identifie la publication d'un PDF déposé, l'ajoute au projet si besoin et rattache son texte intégral."""
    project = repo.load_project()
    filename = Path(filename).name or "document.pdf"
    pages = _extract(pdf, settings)
    given = given_identifier(doi, arxiv_id)
    candidates = [given] if given else find_identifiers(pages)[:MAX_CANDIDATES]
    if not candidates:
        raise ManualAddError(
            "Aucun DOI ni identifiant arXiv dans les deux premières pages du PDF : le donner avec --doi ou --arxiv. "
            "Une publication sans identifiant externe n'est pas acceptée."
        )

    papers = load_all_papers(repo.db)
    in_project = repo.paper_ids()
    tried: list[str] = []
    paper: Paper | None = None
    hit: SourceHit | None = None
    provider_query = ""
    identifier = candidates[0]
    for identifier in candidates:
        if (known := _local(papers, identifier)) is not None:
            if title_in_pages(known.title, pages):
                paper = known
                break
            tried.append(f"{identifier} : {known.paper_id} « {known.title} », titre absent du PDF")
            continue
        if project.state != ResearchState.LITERATURE_SEARCH:
            tried.append(f"{identifier} : pas dans la base")
            continue
        try:
            if identifier.kind == "doi":
                found, provider_query = resolver.lookup_doi(identifier.value)
            else:
                found, provider_query = resolver.lookup_arxiv(identifier.value)
        except ProviderError as exc:
            raise ManualAddError(f"{identifier} : la source n'a pas répondu ({exc}) ; réessayer plus tard") from exc
        if found is None:
            tried.append(f"{identifier} : inconnu de {'OpenAlex' if identifier.kind == 'doi' else 'arXiv'}")
        elif not title_in_pages(found.metadata.title, pages):
            tried.append(f"{identifier} : « {found.metadata.title} », titre absent du PDF")
        else:
            hit = found
            break

    if paper is None and hit is None:
        hint = "vérifier l'identifiant" if given else "donner le bon identifiant avec --doi ou --arxiv"
        state_hint = ""
        if project.state != ResearchState.LITERATURE_SEARCH:
            state_hint = (f" Une nouvelle publication s'ajoute à l'état {ResearchState.LITERATURE_SEARCH} "
                          f"(projet à l'état {project.state}).")
        raise ManualAddError(f"Publication non identifiée ({'; '.join(tried)}) : {hint}.{state_hint}")

    search_id: str | None = None
    outcome = "in_project"
    if paper is None or paper.paper_id not in in_project:
        if project.state != ResearchState.LITERATURE_SEARCH:
            raise ManualAddError(
                f"{paper.paper_id if paper else identifier} n'est pas dans le projet : une nouvelle publication "
                f"s'ajoute à l'état {ResearchState.LITERATURE_SEARCH} (projet à l'état {project.state})"
            )
        if hit is None:  # connue d'un autre projet : rattachée avec sa provenance d'origine
            assert paper is not None
            source = paper.provenance[0].source
            metadata = PaperMetadata.model_validate(paper.model_dump(include=set(PaperMetadata.model_fields)))
            hit = SourceHit(source=source, source_id=paper.provenance[0].source_id, metadata=metadata)
            provider_query = "base locale"
        search_id, paper, outcome = _record_addition(repo, settings, papers, hit, filename, identifier, provider_query, pdf)
    assert paper is not None

    fulltext = _attach_fulltext(repo, settings, paper.paper_id, pdf, pages, filename)
    repo.export()
    status = next(p.status for p in repo.load_papers() if p.paper_id == paper.paper_id)
    return ManualAddResult(
        paper_id=paper.paper_id, title=paper.title, identifier=str(identifier), outcome=outcome, status=status,
        search_id=search_id, fulltext=fulltext,
    )


def _record_addition(
    repo: ProjectRepository,
    settings: Settings,
    papers: list[Paper],
    hit: SourceHit,
    filename: str,
    identifier: Identifier,
    provider_query: str,
    pdf: bytes,
) -> tuple[str, Paper, str]:
    """Journalise l'ajout comme une recherche et rattache la publication au projet, à trier."""
    in_project = repo.paper_ids()
    search_id = next_search_id(repo.db)
    started_at = now()
    query = SearchQuery(text=f"{MANUAL_QUERY_PREFIX}{filename} ({identifier})", max_results=1)
    report = merge_hits(papers, [hit], search_id, query.text, started_at, highest_id(repo.db, "PAPER"))
    paper_id = report.touched_paper_ids[0]
    paper = next(p for p in papers if p.paper_id == paper_id)
    execution = SearchExecution(
        search_id=search_id,
        project_id=repo.project_id,
        query=query,
        sources=[hit.source],
        started_at=started_at,
        finished_at=now(),
        status=SearchStatus.COMPLETED,
        results=[SourceResult(
            source=hit.source, status=SourceStatus.OK, provider_query=provider_query, total_available=1, hits=1,
            warnings=[f"PDF déposé à la main : {filename} (sha256 {sha256(pdf)})"],
        )],
        new_paper_ids=[] if paper_id in in_project else [paper_id],
        matched_paper_ids=[paper_id] if paper_id in in_project else [],
        merge_warnings=report.warnings,
        tool_version=__version__,
        config_hash=settings.config_hash(),
    )
    repo.record_search(execution, [paper])
    outcome = "new" if report.new_paper_ids else "in_project" if paper_id in in_project else "added"
    return search_id, paper, outcome


def _attach_fulltext(
    repo: ProjectRepository, settings: Settings, paper_id: str, pdf: bytes, pages: list[str], filename: str
) -> str:
    existing = load_fulltext(repo.db, paper_id)
    if existing and existing.status == FulltextStatus.AVAILABLE:
        return "already_available"  # un texte disponible ne change plus : des preuves y renvoient
    record = FulltextRecord(
        paper_id=paper_id,
        status=FulltextStatus.AVAILABLE,
        pdf_url=f"dépôt manuel : {filename}",
        pdf_sha256=sha256(pdf),
        text_sha256=sha256(pages_bytes(pages)),
        page_count=len(pages),
        extractor=EXTRACTOR,
        fetched_at=now(),
    )
    save_fulltext(repo.db, settings.papers_dir, record, pdf, pages_bytes(pages))
    return "saved"
