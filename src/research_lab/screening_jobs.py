"""« Trier maintenant » : tri d'une publication par l'agent `paper-screener`, lancé en arrière-plan.

L'interface web ne fait que des opérations déterministes, sauf ce bouton : il lance une session Claude Code
non interactive (`claude -p --agent paper-screener`) pour une seule publication candidate. La décision passe
par `corpus decide`, avec les mêmes contrôles qu'à la main ; la consommation est lue par `costs sync` et
attribuée au projet (agent de recherche). Une seule session à la fois par publication ; la sortie de la
session est gardée dans `research/projects/<id>/runs/`.
"""

import os
import shutil
import subprocess
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from research_lab.config import Settings
from research_lab.review import _SCREENING_STATES
from research_lab.schemas.paper import PaperStatus
from research_lab.storage.repositories import ProjectRepository, now

AGENT = "paper-screener"
# Autorisations de la session, données sur la ligne de commande : elles ne dépendent ni de .claude/settings.json
# ni de la confiance accordée au dossier, et se limitent à ce que le tri demande (les règles `deny` s'appliquent).
ALLOWED_TOOLS = ("Read", "Bash(.venv/bin/research-lab corpus show *)", "Bash(.venv/bin/research-lab corpus decide *)")
# Variable d'environnement : chemin de la commande `claude`, si elle n'est pas dans le PATH.
CLAUDE_ENV = "RESEARCH_LAB_CLAUDE"


class ScreeningJobError(Exception):
    pass


@dataclass
class ScreeningJob:
    project_id: str
    paper_id: str
    started_at: datetime
    log: Path
    process: subprocess.Popen

    @property
    def running(self) -> bool:
        return self.process.poll() is None

    def as_dict(self) -> dict:
        code = self.process.poll()
        return {
            "project_id": self.project_id, "paper_id": self.paper_id, "started_at": self.started_at.isoformat(),
            "running": code is None, "exit_code": code, "log": str(self.log),
        }


def claude_command() -> str:
    """La commande `claude` : $RESEARCH_LAB_CLAUDE, sinon le PATH, sinon l'installation par défaut."""
    candidates = [os.environ.get(CLAUDE_ENV), shutil.which("claude"), str(Path.home() / ".local/bin/claude")]
    for candidate in candidates:
        if candidate and Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return candidate
    raise ScreeningJobError(
        f"Commande `claude` introuvable : l'installer (Claude Code) ou donner son chemin dans {CLAUDE_ENV}"
    )


def prompt(project_id: str, paper_id: str) -> str:
    return f"Trie la publication {paper_id} du projet {project_id} : incluse ou exclue, sur son titre et son résumé."


class ScreeningJobs:
    """Sessions de tri lancées depuis l'interface, suivies tant que le serveur tourne."""

    def __init__(self) -> None:
        self._jobs: dict[tuple[str, str], ScreeningJob] = {}
        self._lock = threading.Lock()

    def start(self, repo: ProjectRepository, settings: Settings, paper_id: str) -> ScreeningJob:
        project = repo.load_project()
        if project.state not in _SCREENING_STATES:
            raise ScreeningJobError(f"Le projet est à l'état {project.state} : le tri se fait en "
                                    f"{' ou '.join(_SCREENING_STATES)}")
        paper = repo.get_paper(paper_id)
        if paper is None:
            raise ScreeningJobError(f"{paper_id} n'appartient pas au corpus du projet {repo.project_id}")
        if paper.status != PaperStatus.CANDIDATE:
            raise ScreeningJobError(f"{paper_id} est déjà trié ({paper.status})")
        key = (repo.project_id, paper_id)
        with self._lock:
            if (job := self._jobs.get(key)) is not None and job.running:
                raise ScreeningJobError(f"Tri de {paper_id} déjà en cours (depuis {job.started_at:%H:%M:%S})")
            command = claude_command()
            started_at = now()
            log = repo.dir / "runs" / f"screen-{paper_id}-{started_at:%Y%m%dT%H%M%S}.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            # Session non interactive : les commandes permises sont celles de .claude/settings.json.
            # Serveur lancé depuis Claude Code : la session lancée remet elle-même CLAUDECODE dans ses commandes,
            # ce qui garde les gates hors de sa portée.
            env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
            with log.open("wb") as out:
                process = subprocess.Popen(
                    [command, "-p", "--agent", AGENT, "--allowedTools", *ALLOWED_TOOLS, "--",
                     prompt(repo.project_id, paper_id)],
                    cwd=settings.root, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env,
                )
            job = ScreeningJob(repo.project_id, paper_id, started_at, log, process)
            self._jobs[key] = job
            return job

    def for_project(self, project_id: str) -> list[ScreeningJob]:
        with self._lock:
            return [j for (pid, _), j in self._jobs.items() if pid == project_id]
