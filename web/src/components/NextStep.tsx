import type { ProjectView } from "../types";
import { label } from "../workflow";
import { RepairButton, Transitions } from "./actions";

export function NextStep({ project, onChanged }: { project: ProjectView; onChanged: () => void }) {
  const r = project.resume;
  const blockers = Object.entries(r.next_steps);
  return (
    <div className={`card next ${r.waiting_for_human ? "human" : ""}`}>
      <div className="bar-top">
        <span className="engine"><span className="lam">λ</span>
          {r.waiting_for_human ? "À toi de décider" : "Prochaine étape"}</span>
        <span className="mono">{r.step}</span>
      </div>
      <div className="body">
        <p className="lead">{r.action}</p>
        {r.human_instructions && <p className="sub">Dernière décision humaine : {r.human_instructions}</p>}
        {blockers.length > 0 && (
          <ul>
            {blockers.map(([target, problems]) => (
              <li key={target}><b>{label(target)}</b> : {problems.length ? problems.join(" ; ") : <span className="badge ok">possible</span>}</li>
            ))}
          </ul>
        )}
        {r.stale_exports.length > 0 && (
          <p className="sub">⚠ Exports périmés : {r.stale_exports.join(", ")}{" "}
            <RepairButton project={project} onChanged={onChanged} /></p>
        )}
      </div>
      <div className="foot"><Transitions project={project} onChanged={onChanged} /></div>
    </div>
  );
}
