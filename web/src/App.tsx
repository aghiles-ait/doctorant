import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { DeleteProjectDialog, SyncCostsButton } from "./components/actions";
import { ConfigPage } from "./components/ConfigPage";
import { DocumentDialog } from "./components/DocumentDialog";
import { NextStep } from "./components/NextStep";
import { ProjectList } from "./components/ProjectList";
import { StateDetail } from "./components/StateDetail";
import { StateDiagram } from "./components/StateDiagram";
import { CostsPanel, HistoryTable, QualityTable } from "./components/tables";
import type { ProjectSummary, ProjectView, State, Workflow } from "./types";
import { STATES, fmtDate } from "./workflow";

const CONFIG = "parametres";

// Adresse : #/<projet>/<état sélectionné>, ou #/parametres
function readHash(): { id?: string; state?: State; config?: boolean } {
  const [id, state] = decodeURIComponent(location.hash.replace(/^#\/?/, "")).split("/");
  if (id === CONFIG) return { config: true };
  return { id: id || undefined, state: state in STATES ? (state as State) : undefined };
}

export function App() {
  const [workflow, setWorkflow] = useState<Workflow>();
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [project, setProject] = useState<ProjectView>();
  const [selected, setSelected] = useState(readHash);
  const [document, setDocument] = useState<{ name: string; text: string | null }>();
  const [updatedAt, setUpdatedAt] = useState<Date>();
  const [error, setError] = useState<string>();
  const [deleting, setDeleting] = useState(false);

  const projectId = selected.id ?? projects[0]?.id;
  const state = selected.state ?? project?.state;

  // Données lues dans la base à l'ouverture de la page et à chaque changement de projet.
  const load = useCallback(async () => {
    try {
      const [wf, list] = await Promise.all([workflow ? Promise.resolve(workflow) : api.workflow(), api.projects()]);
      setWorkflow(wf);
      setProjects(list);
      const id = list.some((p) => p.id === projectId) ? projectId : list[0]?.id;
      setProject(id ? await api.project(id) : undefined);
      setUpdatedAt(new Date());
      setError(undefined);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [projectId, workflow]);

  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    if (selected.config) history.replaceState(null, "", `#/${CONFIG}`);
    else if (projectId) history.replaceState(null, "", `#/${projectId}/${state ?? ""}`);
  }, [selected.config, projectId, state]);

  const openDocument = async (name: string) => {
    if (!project) return;
    setDocument({ name, text: null });
    setDocument({ name, text: await api.document(project.id, name) });
  };

  const waiting = projects.filter((p) => p.waiting_for_human).length;
  const scrollTo = (id: string) => window.document.getElementById(id)?.scrollIntoView({ behavior: "smooth" });

  return (
    <div className="shell">
      <aside className="side">
        <div className="brand">
          <span className="logo">D</span>
          <div><b>Laboratoire<i>.doctorant</i></b><span className="mono">research-lab · gates</span></div>
        </div>
        <section>
          <div className="label">Espace</div>
          <nav className="nav">
            <button className={selected.config ? "" : "on"} onClick={() => setSelected({ id: projectId })}>
              Projets <span className="mono">{String(projects.length).padStart(2, "0")}</span></button>
            <button className={selected.config ? "on" : ""} onClick={() => setSelected({ config: true })}>
              Paramètres <span className="mono">config/</span></button>
          </nav>
        </section>
        <section>
          <div className="label">Dossiers de recherche {waiting > 0 && <em>{waiting} à décider</em>}</div>
          {workflow && <ProjectList projects={projects} states={workflow.states} selected={selected.config ? undefined : projectId}
            onSelect={(id) => { setSelected({ id }); if (id !== project?.id) setProject(undefined); }} />}
        </section>
        <div className="telemetry">
          <div className="t"><span className={`live ${error ? "off" : ""}`} />{error ? "Serveur injoignable" : "Base synchronisée"}</div>
          <div className="sub">{error ?? "Données lues dans la base à l'ouverture et après chaque action. "
            + "Recharger la page pour voir le travail de l'agent."}</div>
          <div className="foot"><span>{updatedAt ? updatedAt.toLocaleTimeString("fr-FR") : "—"}</span>
            <span>{projects.length} projet{projects.length > 1 ? "s" : ""}</span></div>
        </div>
      </aside>

      <div className="stage">
        <header className="topbar">
          <span className="chip">{selected.config ? "Paramètres · config/" : project ? `Dossier #${project.id}` : "Laboratoire"}</span>
          <span className="grow" />
          {waiting > 0 && <span className="pill gate">À toi de décider · {waiting} gate{waiting > 1 ? "s" : ""}</span>}
          {error && <span className="pill err">Serveur injoignable</span>}
        </header>
        <main>
          {selected.config ? <ConfigPage /> : !project || !workflow || !state ? <p className="empty">{error ? "" : "Chargement…"}</p> : (
            <>
              <div className="hero">
                <div className="eyebrow">
                  <span className="tag">Dossier de recherche · {project.created_at.slice(0, 7).replace("-", ".")}</span>
                  <span className="sep">•</span><span>{STATES[project.state].label}</span>
                </div>
                <h1 className={project.topic.length > 90 ? "long" : ""}>{project.topic}</h1>
                <div className="meta"><code>{project.id}</code>
                  <span>{STATES[project.state].label} depuis le {fmtDate(project.history.at(-1)?.at)}</span>
                  <span>créé le {fmtDate(project.created_at)}</span>
                  <button className="act small danger" onClick={() => setDeleting(true)}>Supprimer</button></div>
                <nav className="jump">
                  {[["diagramme", "Diagramme d'état"], ["detail", STATES[state].label], ["historique", "Historique"],
                    ["qualite", "Qualité"], ["couts", "Coûts"]].map(([id, text], i) => (
                    <a key={id} className={i === 0 ? "on" : ""} href={`#/${project.id}/${state}`}
                      onClick={(e) => { e.preventDefault(); scrollTo(id); }}>{text}</a>
                  ))}
                </nav>
              </div>
              <NextStep project={project} onChanged={load} />
              <div className="card diagram" id="diagramme">
                <h3>Diagramme d'état <span className="sub">— cliquer sur un état pour voir ses livrables</span></h3>
                <StateDiagram project={project} states={workflow.states} selected={state}
                  onSelect={(s) => { setSelected({ id: project.id, state: s }); scrollTo("detail"); }} />
                <div className="legend">
                  <span className="l-cur">état actuel</span><span className="l-done">franchi</span>
                  <span className="l-gate">gate franchie</span><span>à venir</span>
                  <span className="l-ai"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#ai" /></svg>menée par un agent IA</span>
                  <span className="l-note">N× : nombre de passages · pointillés : retours en arrière</span>
                </div>
              </div>
              <StateDetail project={project} workflow={workflow} state={state} onOpenDocument={openDocument}
                onChanged={load} />
              <div className="grid2">
                <div className="card" id="historique"><h3>Historique</h3><HistoryTable project={project} /></div>
                <div>
                  <div className="card" id="qualite"><h3>Qualité <span className="sub">— indicateurs calculés</span></h3>
                    <QualityTable project={project} /></div>
                  <div className="card" id="couts"><h3>Coûts <SyncCostsButton onChanged={load} /></h3><CostsPanel project={project} /></div>
                </div>
              </div>
            </>
          )}
        </main>
        <footer className="statusbar">
          <span><span className={`live ${error ? "off" : ""}`} />API locale [{error ? "hors ligne" : "en ligne"}]</span>
          {project && !selected.config && <span>État : {project.state} · étape {workflow ? workflow.states.indexOf(project.state) + 1 : "?"}/{workflow?.states.length ?? "?"}</span>}
          <span>Gates : décision humaine, dans le terminal</span>
          <span className="sign">Laboratoire doctorant</span>
        </footer>
      </div>
      {deleting && project && <DeleteProjectDialog project={project} onClose={() => setDeleting(false)}
        onDeleted={() => { setProject(undefined); setSelected({}); load(); }} />}
      {document && project && <DocumentDialog title={`${project.id} / ${document.name}`} text={document.text}
        onClose={() => setDocument(undefined)} />}
    </div>
  );
}
