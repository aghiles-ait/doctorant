"""Ajout manuel d'une publication depuis un PDF : identification, doublons, journal, texte intégral."""

from datetime import UTC, date, datetime

import httpx
import pytest
import respx
from conftest import make_pdf

from research_lab.config import load_settings
from research_lab.corpus import check_corpus, merge_hits
from research_lab.manual import (
    MANUAL_QUERY_PREFIX,
    ManualAddError,
    ProviderResolver,
    add_pdf,
    find_identifiers,
    title_in_pages,
)
from research_lab.providers.base import ProviderError
from research_lab.schemas.evidence import FulltextStatus
from research_lab.schemas.paper import PaperMetadata, PaperStatus, Source, SourceHit
from research_lab.schemas.search import SearchExecution, SearchQuery, SearchStatus
from research_lab.storage.database import Database
from research_lab.storage.repositories import ProjectRepository, load_all_papers, load_fulltext, read_pages
from research_lab.workflow.state import ResearchState

T0 = datetime(2026, 11, 3, tzinfo=UTC)
TITLE = "Verifiable Inference with Confidential GPUs"
BODY = "We measure the overhead of remote attestation for large language model inference on confidential GPUs."
PDF_WITH_DOI = make_pdf([f"{TITLE}\nAlice Martin, Bob Chen\nhttps://doi.org/10.1145/3658644.3670001.\n{BODY}",
                         "Results\nAttestation adds four percent latency."])
PDF_WITHOUT_ID = make_pdf([f"{TITLE}\nAlice Martin\n{BODY}", "Results\nAttestation adds four percent latency."])
HIT = SourceHit(source=Source.OPENALEX, source_id="W42", metadata=PaperMetadata(
    title=TITLE, doi="10.1145/3658644.3670001", openalex_id="W42", abstract="Overhead of attestation.",
    published=date(2024, 10, 1)))


class FakeResolver:
    def __init__(self, hits: dict[str, SourceHit] | None = None, fail: bool = False) -> None:
        self.hits = hits or {}
        self.fail = fail
        self.calls: list[str] = []

    def _lookup(self, value: str) -> tuple[SourceHit | None, str]:
        self.calls.append(value)
        if self.fail:
            raise ProviderError("HTTP 503")
        return self.hits.get(value), f"lookup:{value}"

    lookup_doi = _lookup
    lookup_arxiv = _lookup


@pytest.fixture
def settings(lab_root):
    return load_settings(lab_root)


def _project(settings, project_id: str, state: ResearchState = ResearchState.LITERATURE_SEARCH) -> ProjectRepository:
    repo = ProjectRepository(Database(settings.db_path), settings.projects_dir, project_id, settings.papers_dir)
    repo.create("Verifiable LLM inference", actor="alice")
    policy = settings.policy.model_copy(update={"min_corpus_size": 0})
    repo.transition(ResearchState.SCOPING, actor="alice", policy=policy)
    repo.scope_file.write_text("# Scope\n\n## 1. Question\nInférence vérifiable.\n")
    repo.transition(ResearchState.LITERATURE_SEARCH, actor="alice", policy=policy)
    if state == ResearchState.LITERATURE_REVIEW:
        repo.transition(ResearchState.LITERATURE_REVIEW, actor="alice", policy=policy, force=True)
    return repo


def _search(repo: ProjectRepository, search_id: str, hits: list[SourceHit]) -> None:
    papers = load_all_papers(repo.db)
    report = merge_hits(papers, hits, search_id, "q", T0)
    repo.record_search(
        SearchExecution(search_id=search_id, project_id=repo.project_id, query=SearchQuery(text="q"),
                        sources=[Source.OPENALEX], started_at=T0, finished_at=T0, status=SearchStatus.COMPLETED,
                        results=[], tool_version="0", config_hash="h"),
        [p for p in papers if p.paper_id in report.touched_paper_ids],
    )


@pytest.fixture
def repo(settings):
    return _project(settings, "alpha")


# --- Identification ----------------------------------------------------------------


def test_identifiers_are_read_on_the_first_pages_only():
    pages = ["Title\narXiv:2401.01234v2 [cs.CR] 3 Jan 2024\ndoi: 10.1000/ABC.123,", "x", "References\n10.9999/cited.1"]
    found = [(i.kind, i.value) for i in find_identifiers(pages)]
    assert found == [("doi", "10.1000/abc.123"), ("arxiv", "2401.01234")]


def test_arxiv_doi_is_an_arxiv_identifier():
    assert [(i.kind, i.value) for i in find_identifiers(["https://doi.org/10.48550/arXiv.2401.01234"])] == [
        ("arxiv", "2401.01234")]


def test_title_must_appear_in_the_pdf():
    assert title_in_pages(TITLE, [f"VERIFIABLE INFERENCE WITH CONFI-\nDENTIAL GPUS\n{BODY}"])
    assert not title_in_pages("Byzantine consensus for federated learning", [BODY])


# --- Nouvelle publication ------------------------------------------------------------


def test_new_paper_is_added_to_sort_with_its_full_text_and_logged_as_a_search(repo, settings):
    resolver = FakeResolver({"10.1145/3658644.3670001": HIT})
    result = add_pdf(repo, settings, PDF_WITH_DOI, "/tmp/downloads/martin2024.pdf", resolver)

    assert (result.paper_id, result.outcome, result.status, result.fulltext) == (
        "PAPER-001", "new", PaperStatus.CANDIDATE, "saved")
    paper = repo.get_paper("PAPER-001")
    assert (paper.title, paper.openalex_id, paper.abstract) == (TITLE, "W42", "Overhead of attestation.")

    [search] = repo.load_search_log()
    assert search.search_id == result.search_id
    assert search.query.text == f"{MANUAL_QUERY_PREFIX}martin2024.pdf (DOI 10.1145/3658644.3670001)"
    assert search.new_paper_ids == ["PAPER-001"]
    assert search.results[0].provider_query == "lookup:10.1145/3658644.3670001"
    assert "martin2024.pdf" in search.results[0].warnings[0]
    assert paper.provenance[0].search_id == search.search_id
    assert check_corpus(repo.load_papers(), repo.load_search_log(), 0).errors == []

    record = load_fulltext(repo.db, "PAPER-001")
    assert (record.status, record.page_count, record.pdf_url) == (
        FulltextStatus.AVAILABLE, 2, "dépôt manuel : martin2024.pdf")
    pages, _ = read_pages(repo.db, settings.papers_dir, "PAPER-001")
    assert "four percent" in pages[1]


def test_given_doi_replaces_the_search_in_the_pdf(repo, settings):
    resolver = FakeResolver({"10.1145/3658644.3670001": HIT})
    result = add_pdf(repo, settings, PDF_WITHOUT_ID, "a.pdf", resolver, doi="https://doi.org/10.1145/3658644.3670001")
    assert result.outcome == "new"
    assert resolver.calls == ["10.1145/3658644.3670001"]


def test_pdf_without_identifier_is_refused(repo, settings):
    with pytest.raises(ManualAddError, match="--doi ou --arxiv"):
        add_pdf(repo, settings, PDF_WITHOUT_ID, "a.pdf", FakeResolver())
    assert repo.load_papers() == [] and repo.load_search_log() == []


def test_identifier_of_another_paper_is_refused(repo, settings):
    other = HIT.model_copy(update={"metadata": HIT.metadata.model_copy(update={"title": "Byzantine consensus at scale"})})
    with pytest.raises(ManualAddError, match="titre absent du PDF"):
        add_pdf(repo, settings, PDF_WITH_DOI, "a.pdf", FakeResolver({"10.1145/3658644.3670001": other}))
    assert repo.load_papers() == [] and repo.load_search_log() == []


def test_unknown_identifier_and_source_failure_are_refused(repo, settings):
    with pytest.raises(ManualAddError, match="inconnu de OpenAlex"):
        add_pdf(repo, settings, PDF_WITH_DOI, "a.pdf", FakeResolver())
    with pytest.raises(ManualAddError, match="n'a pas répondu"):
        add_pdf(repo, settings, PDF_WITH_DOI, "a.pdf", FakeResolver(fail=True))
    assert repo.load_search_log() == []


def test_not_a_pdf_or_scanned_pdf_is_refused(repo, settings):
    with pytest.raises(ManualAddError, match="pas un PDF"):
        add_pdf(repo, settings, b"<html>", "a.pdf", FakeResolver())
    with pytest.raises(ManualAddError, match="non extractible"):
        add_pdf(repo, settings, make_pdf(["10.1145/3658644.3670001"]), "a.pdf", FakeResolver())


# --- Doublons -------------------------------------------------------------------------


def test_paper_already_in_the_project_only_gets_its_full_text(repo, settings):
    _search(repo, "SEARCH-001", [HIT])
    resolver = FakeResolver()
    result = add_pdf(repo, settings, PDF_WITH_DOI, "a.pdf", resolver)
    assert (result.paper_id, result.outcome, result.search_id, result.fulltext) == ("PAPER-001", "in_project", None, "saved")
    assert resolver.calls == []  # reconnu dans la base, sans appel d'API
    assert len(repo.load_search_log()) == 1

    again = add_pdf(repo, settings, PDF_WITH_DOI, "b.pdf", resolver)
    assert again.fulltext == "already_available"
    assert load_fulltext(repo.db, "PAPER-001").pdf_url == "dépôt manuel : a.pdf"


def test_paper_known_from_another_project_keeps_its_identifier(repo, settings):
    _search(repo, "SEARCH-001", [HIT])
    beta = _project(settings, "beta")
    result = add_pdf(beta, settings, PDF_WITH_DOI, "a.pdf", FakeResolver())
    assert (result.paper_id, result.outcome) == ("PAPER-001", "added")
    [search] = beta.load_search_log()
    assert search.new_paper_ids == ["PAPER-001"] and search.results[0].provider_query == "base locale"
    assert [p.paper_id for p in beta.load_papers()] == ["PAPER-001"]
    assert check_corpus(beta.load_papers(), beta.load_search_log(), 0).errors == []


def test_matching_title_from_another_source_is_not_duplicated(repo, settings):
    preprint = SourceHit(source=Source.ARXIV, source_id="2401.01234", metadata=PaperMetadata(
        title=TITLE, arxiv_id="2401.01234", published=date(2024, 1, 3)))
    _search(repo, "SEARCH-001", [preprint])
    result = add_pdf(repo, settings, PDF_WITH_DOI, "a.pdf", FakeResolver({"10.1145/3658644.3670001": HIT}))
    assert (result.paper_id, result.outcome) == ("PAPER-001", "in_project")
    assert repo.get_paper("PAPER-001").doi == "10.1145/3658644.3670001"  # complétée, provenance journalisée
    assert repo.load_search_log()[-1].matched_paper_ids == ["PAPER-001"]


# --- États du workflow ------------------------------------------------------------------


def test_new_paper_needs_literature_search(settings):
    review = _project(settings, "gamma", ResearchState.LITERATURE_REVIEW)
    with pytest.raises(ManualAddError, match="LITERATURE_SEARCH"):
        add_pdf(review, settings, PDF_WITH_DOI, "a.pdf", FakeResolver({"10.1145/3658644.3670001": HIT}))


def test_full_text_of_a_project_paper_can_be_attached_after_the_search(settings):
    review = _project(settings, "gamma")
    _search(review, "SEARCH-001", [HIT])
    review.transition(ResearchState.LITERATURE_REVIEW, actor="alice",
                      policy=settings.policy.model_copy(update={"min_corpus_size": 0}), force=True)
    assert add_pdf(review, settings, PDF_WITH_DOI, "a.pdf", FakeResolver()).outcome == "in_project"


# --- Connecteurs --------------------------------------------------------------------------


def test_provider_resolver_reads_openalex_and_arxiv(settings):
    resolver = ProviderResolver(settings)
    work = {"id": "https://openalex.org/W42", "doi": "https://doi.org/10.1145/3658644.3670001", "display_name": TITLE,
            "publication_date": "2024-10-01", "authorships": [], "type": "article"}
    feed = ("<feed xmlns='http://www.w3.org/2005/Atom'><entry><id>http://arxiv.org/abs/2401.01234v2</id>"
            f"<title>{TITLE}</title><published>2024-01-03T00:00:00Z</published></entry></feed>")
    with respx.mock:
        respx.get("https://api.openalex.org/works/doi:10.1145/3658644.3670001").mock(
            return_value=httpx.Response(200, json=work))
        respx.get("https://api.openalex.org/works/doi:10.1/missing").mock(return_value=httpx.Response(404))
        respx.get(url__startswith="https://export.arxiv.org/api/query").mock(return_value=httpx.Response(200, text=feed))
        hit, query = resolver.lookup_doi("10.1145/3658644.3670001")
        assert (hit.source, hit.metadata.openalex_id, hit.metadata.title) == (Source.OPENALEX, "W42", TITLE)
        assert query.endswith("/works/doi:10.1145/3658644.3670001")
        assert resolver.lookup_doi("10.1/missing")[0] is None
        hit, query = resolver.lookup_arxiv("2401.01234")
        assert (hit.source, hit.metadata.arxiv_id, query) == (Source.ARXIV, "2401.01234", "id_list=2401.01234")


# --- « Trier maintenant » -------------------------------------------------------------------


def _fake_claude(tmp_path, monkeypatch, body: str):
    from research_lab.screening_jobs import CLAUDE_ENV
    script = tmp_path / "fake-claude"
    script.write_text(f"#!/bin/sh\n{body}\n")
    script.chmod(0o755)
    monkeypatch.setenv(CLAUDE_ENV, str(script))


def test_screen_now_launches_the_screener_agent_on_a_candidate(repo, settings, tmp_path, monkeypatch):
    from research_lab.screening_jobs import ScreeningJobError, ScreeningJobs
    add_pdf(repo, settings, PDF_WITH_DOI, "a.pdf", FakeResolver({"10.1145/3658644.3670001": HIT}))
    _fake_claude(tmp_path, monkeypatch, 'echo "$@"; sleep 2')
    jobs = ScreeningJobs()
    job = jobs.start(repo, settings, "PAPER-001")
    assert job.running
    with pytest.raises(ScreeningJobError, match="déjà en cours"):
        jobs.start(repo, settings, "PAPER-001")
    job.process.wait(timeout=10)
    output = job.log.read_text()
    assert "-p --agent paper-screener --allowedTools Read" in output and "PAPER-001 du projet alpha" in output
    assert job.log.parent == repo.dir / "runs"
    assert [j.paper_id for j in jobs.for_project("alpha")] == ["PAPER-001"]
    with pytest.raises(ScreeningJobError, match="n'appartient pas"):
        jobs.start(repo, settings, "PAPER-404")


def test_screen_now_refuses_a_sorted_paper_or_a_missing_claude(repo, settings, tmp_path, monkeypatch):
    from research_lab.review import decide
    from research_lab.screening_jobs import CLAUDE_ENV, ScreeningJobError, ScreeningJobs
    add_pdf(repo, settings, PDF_WITH_DOI, "a.pdf", FakeResolver({"10.1145/3658644.3670001": HIT}))
    monkeypatch.setenv(CLAUDE_ENV, str(tmp_path / "absent"))
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    with pytest.raises(ScreeningJobError, match="introuvable"):
        ScreeningJobs().start(repo, settings, "PAPER-001")
    decide(repo, "PAPER-001", PaperStatus.INCLUDED, "§1 — inférence vérifiable sur GPU confidentiels", "alice")
    with pytest.raises(ScreeningJobError, match="déjà trié"):
        ScreeningJobs().start(repo, settings, "PAPER-001")
