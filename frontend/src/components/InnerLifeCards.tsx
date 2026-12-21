import { Brain, Check, Circle, Handshake, Lightbulb, Target, X } from 'lucide-react';
import {
  GROUP_KIND_LABELS,
  RESOURCE_LABELS,
  SKILL_LABELS,
  type Goal,
  type ResourceType,
  type SkillType,
  type SocialPromise,
  type SocietyState,
  type Villager,
} from '../types/world';

interface InnerLifeCardsProps {
  villager: Villager;
  villagers: Villager[];
  society?: SocietyState;
  onSelectVillager: (villagerId: string) => void;
}

function goodsText(resource: ResourceType | null, amount: number, coins: number): string {
  const parts: string[] = [];
  if (resource && amount > 0) parts.push(`${amount} de ${RESOURCE_LABELS[resource].label.toLowerCase()}`);
  if (coins > 0) parts.push(`${coins} ${coins === 1 ? 'moneda' : 'monedas'}`);
  return parts.join(' y ') || 'un favor';
}

function PlanSteps({ goal }: { goal: Goal }) {
  const current = goal.steps.findIndex((s) => s.status === 'pending');
  return (
    <ol className="plan-steps">
      {goal.steps.map((step, index) => {
        const state = index === current ? 'current' : step.status;
        const label = { current: 'En marcha', done: 'Hecho', failed: 'No salió', pending: 'Pendiente' }[state];
        const Icon = step.status === 'done' ? Check : step.status === 'failed' ? X : Circle;
        return (
          <li key={step.id} className={`plan-step ${state}`}>
            <Icon size={12} role="img" aria-label={label} />
            <span>{step.description}</span>
          </li>
        );
      })}
    </ol>
  );
}

export function InnerLifeCards({
  villager,
  villagers,
  society,
  onSelectVillager,
}: InnerLifeCardsProps) {
  const nameOf = (id: string) => villagers.find((v) => v.id === id)?.name ?? id;
  const goal = villager.current_goal;
  const idea = villager.side_plan;
  const past = [...(villager.past_goals ?? [])].reverse().slice(0, 4);
  const opinions = [...(villager.opinions ?? [])].reverse();
  const skills = (Object.entries(villager.skills ?? {}) as [SkillType, number][]).filter(([, n]) => n > 0);
  const refusals = villager.refusals ?? [];
  const groups = (society?.groups ?? []).filter((g) => g.active && g.members.includes(villager.id));
  const promises = (society?.promises ?? []).filter(
    (p) => p.status === 'open' && (p.from_id === villager.id || p.to_id === villager.id)
  );
  const promiseText = (p: SocialPromise) => {
    const goods = goodsText(p.resource, p.amount, p.coins);
    return p.from_id === villager.id
      ? `Debe ${goods} a ${nameOf(p.to_id)}`
      : `${nameOf(p.from_id)} le debe ${goods}`;
  };

  return (
    <>
      <div className="card">
        <div className="card-title">
          <span className="card-title-label"><Target size={12} />Su meta</span>
          {goal && <span>Desde el día {goal.created_day}</span>}
        </div>
        {goal ? (
          <>
            <strong className="goal-title">{goal.title}</strong>
            {goal.reason && <p className="goal-reason">“{goal.reason}”</p>}
            <PlanSteps goal={goal} />
          </>
        ) : (
          <div className="card-empty">Aún no se ha propuesto nada.</div>
        )}
        {idea && (
          <div className="goal-idea">
            <span className="card-title-label"><Lightbulb size={12} />Se le ha ocurrido</span>
            <strong className="goal-title">{idea.title}</strong>
            <PlanSteps goal={idea} />
          </div>
        )}
        {past.length > 0 && (
          <div className="past-goals">
            {past.map((g) => (
              <div key={g.id}>
                <span>{g.title}</span>
                <span className={g.status === 'completed' ? 'rel-score pos' : 'rel-score neg'}>
                  {g.status === 'completed' ? 'Lograda' : 'Abandonada'}
                </span>
              </div>
            ))}
          </div>
        )}
      </div>

      {(opinions.length > 0 || villager.last_reflection) && (
        <div className="card">
          <div className="card-title">
            <span className="card-title-label"><Brain size={12} />Lo que piensa</span>
          </div>
          {villager.last_reflection && <p className="goal-reason">“{villager.last_reflection}”</p>}
          {opinions.length > 0 && (
            <div className="rel-list">
              {opinions.map((o) => (
                <div key={o.target_id} className="rel-row">
                  <div>
                    <button type="button" className="link-btn" onClick={() => onSelectVillager(o.target_id)}>
                      {nameOf(o.target_id)}
                    </button>
                    <div className="opinion-text">{o.text}</div>
                  </div>
                  <span className={o.stance >= 0 ? 'rel-score pos' : 'rel-score neg'}>
                    {o.stance >= 0 ? 'Bien' : 'Mal'}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {(skills.length > 0 || groups.length > 0 || promises.length > 0 || refusals.length > 0) && (
        <div className="card">
          <div className="card-title">
            <span className="card-title-label"><Handshake size={12} />Oficio y compromisos</span>
          </div>
          <div className="tag-list">
            {skills.map(([skill, level]) => (
              <span key={skill} className="tag" title={`Nivel ${level} de 3`}>
                {SKILL_LABELS[skill]} {level}/3
              </span>
            ))}
            {groups.map((g) => (
              <span key={g.id} className="tag accent" title={GROUP_KIND_LABELS[g.kind]}>{g.name}</span>
            ))}
            {refusals.map((r) => (
              <span key={`${r.what}-${r.target_id}`} className="tag refusal">
                {r.what === 'work' ? 'No trabaja' : r.what === 'tax' ? 'No paga impuestos'
                  : `No comercia con ${r.target_id ? nameOf(r.target_id) : 'nadie'}`}
              </span>
            ))}
          </div>
          {promises.map((p) => (
            <div key={p.id} className="politics-row">
              <span>{promiseText(p)}</span>
              <span className="politics-label">Día {p.due_day}</span>
            </div>
          ))}
        </div>
      )}
    </>
  );
}
