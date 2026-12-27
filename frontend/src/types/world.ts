// Contratos TypeScript sincronizados con backend/app/schemas.py

export type TileType =
  | 'grass'
  | 'path'
  | 'water'
  | 'tree'
  | 'rock'
  | 'house'
  | 'work_zone'
  | 'plaza'
  | 'fountain'
  | 'farm'
  | 'forest_resource'
  | 'construction'
  | CommunityBuilding;

export type CommunityBuilding = 'tavern' | 'granary' | 'town_hall' | 'watchtower';

export type BuildingType = CommunityBuilding | 'house' | 'work_zone';

export type RegimeType = 'democracy' | 'oligarchy' | 'dictatorship' | 'anarchy';

export type LawKind =
  | 'tax'
  | 'rationing'
  | 'construction'
  | 'regime_change'
  | 'welfare'
  | 'security'
  | 'custom'
  | 'norm';

export type ConversationType = 'one_on_one' | 'group';

export type ZoneType =
  | 'house'
  | 'work_zone'
  | 'plaza'
  | 'food_source'
  | 'resource_source'
  | CommunityBuilding;

export type ResourceType = 'food' | 'wood' | 'stone' | 'herbs' | 'craft'
  | 'bread' | 'remedy' | 'tools' | 'weapons';

export type ActionType =
  | 'walk'
  | 'eat'
  | 'sleep'
  | 'work'
  | 'gather'
  | 'talk'
  | 'trade'
  | 'wait'
  | 'build'
  | 'run_for_mayor'
  | 'vote'
  | 'propose_law'
  | 'decree'
  | 'give'
  | 'ask'
  | 'promise'
  | 'take'
  | 'teach'
  | 'follow'
  | 'refuse'
  | 'found_group'
  | 'join_group'
  | 'leave_group'
  | 'invent'
  | 'attack'
  | 'hunt'
  | 'heal'
  | 'court'
  | 'break_up'
  | 'fell_tree'
  | 'demolish';

export type ActionStatus =
  | 'idle'
  | 'in_progress'
  | 'completed'
  | 'cancelled'
  | 'failed';

export type DecisionSource = 'ollama' | 'rules_demo' | 'engine_fallback' | 'plan';

export type EventType =
  | 'action'
  | 'conversation'
  | 'trade'
  | 'decision'
  | 'system'
  | 'social'
  | 'world';

export type DayPhase = 'dawn' | 'morning' | 'afternoon' | 'evening' | 'night';

export type WeatherType = 'sunny' | 'cloudy' | 'rain' | 'storm' | 'heatwave';

export type SeasonType = 'spring' | 'summer' | 'autumn' | 'winter';

export type ScarcityLevel = 'normal' | 'low' | 'scarce';

export type AdminInterventionKind =
  | 'festival'
  | 'merchant_visit'
  | 'storm'
  | 'bountiful_harvest'
  | 'whisper'
  | 'announcement'
  | 'trigger_election';

export type InferenceStatus = 'connected' | 'unavailable' | 'demo_mode';

export type InferenceMode = 'ollama' | 'demo';

export type ControlAction =
  | 'pause'
  | 'resume'
  | 'set_speed'
  | 'reset_world'
  | 'set_inference_mode';

export type WSMessageType =
  | 'world_snapshot'
  | 'tick_update'
  | 'event'
  | 'metrics'
  | 'daily_summary'
  | 'control_ack'
  | 'error';

export interface Position {
  x: number;
  y: number;
}

export interface MapZone {
  id: string;
  name: string;
  zone_type: ZoneType;
  x: number;
  y: number;
  width: number;
  height: number;
  owner_id: string | null;
  /** Golpes ya dados para derribarlo. */
  demolition_work: number;
  demolition_workers: string[];
}

export interface ResourceNode {
  id: string;
  name: string;
  resource_type: ResourceType;
  position: Position;
  amount: number;
  max_amount: number;
  regen_rate: number;
}

export interface WorldMap {
  width: number;
  height: number;
  seed: number;
  tiles: TileType[][];
  zones: MapZone[];
  resource_nodes: ResourceNode[];
  /** Sube con cada cambio de casillas o zonas. */
  revision: number;
  /** Árboles talados, como [x, y]. */
  cleared: [number, number][];
  initial_trees: number;
  felled_day: number;
  felled_today: number;
}

export type AnimalSpecies = 'rabbit' | 'pheasant' | 'fox' | 'goat' | 'deer' | 'boar' | 'wolf' | 'bear';

export interface Animal {
  id: string;
  species: AnimalSpecies;
  position: Position;
  health: number;
  max_health: number;
  state: 'wandering' | 'fleeing' | 'hunting';
  /** Vecino al que persigue. */
  target_id: string | null;
  leaves_tick: number;
  /** Daño hecho por cada vecino. */
  hunters: Record<string, number>;
}

export interface VillagerAppearance {
  skin_tone: string;
  hair_color: string;
  shirt_color: string;
  pants_color: string;
  accessory: string | null;
}

export interface VillagerNeeds {
  /** 0 (crítico) a 100 (plenamente satisfecho) */
  hunger: number;
  energy: number;
  social: number;
}

export type StepKind = 'go' | 'gather' | 'craft' | 'build' | 'talk' | 'give' | 'ask' | 'promise'
  | 'take' | 'teach' | 'follow' | 'refuse' | 'found_group' | 'join_group' | 'leave_group'
  | 'propose_norm' | 'run_for_mayor' | 'attack' | 'hunt' | 'heal' | 'court' | 'break_up'
  | 'fell_tree' | 'demolish';

export type SkillType = 'gathering' | 'crafting' | 'baking' | 'healing' | 'smithing';

export type GroupKind = 'guild' | 'family' | 'faction' | 'business';

export type RefusalKind = 'work' | 'tax' | 'trade';

export type NormTrigger = 'steal' | 'break_promise' | 'refuse_help' | 'refuse_work'
  | 'carry_weapons' | 'help' | 'assault' | 'vandalism';

export type NormEffect = 'fine' | 'compensate' | 'shame' | 'expel' | 'reward';

export type MemoryKind = 'fact' | 'rumor' | 'opinion' | 'reflection';

export interface NormRule {
  trigger: NormTrigger;
  effect: NormEffect;
  amount: number;
  scope_group_id: string | null;
}

/** Parámetros comunes a acciones en curso y pasos de un plan. */
export interface PrimitiveParams {
  resource: ResourceType | null;
  amount: number;
  coins: number;
  due_days: number;
  skill: SkillType | null;
  group_name: string | null;
  group_kind: GroupKind | null;
  refuse_what: RefusalKind | null;
  norm: NormRule | null;
}

export interface PlanStep extends PrimitiveParams {
  id: string;
  kind: StepKind;
  description: string;
  target_id: string | null;
  building_type: BuildingType | null;
  status: 'pending' | 'done' | 'failed';
  progress: number;
  attempts: number;
  spent: number;
  is_alternative: boolean;
}

export interface Goal {
  id: string;
  title: string;
  reason: string;
  origin: 'rules' | 'ollama' | 'invented';
  status: 'active' | 'completed' | 'abandoned';
  created_day: number;
  closed_day: number | null;
  steps: PlanStep[];
  setbacks: string[];
}

export interface Opinion {
  target_id: string;
  text: string;
  stance: number;
  day: number;
}

export interface Refusal {
  what: RefusalKind;
  target_id: string | null;
  until_day: number;
  reason: string;
}

export interface SocialRequest {
  id: string;
  from_id: string;
  to_id: string;
  resource: ResourceType | null;
  amount: number;
  coins: number;
  skill: SkillType | null;
  group_id: string | null;
  repay_days: number;
  text: string;
  created_day: number;
  status: 'open' | 'accepted' | 'refused' | 'expired';
}

export interface SocialPromise {
  id: string;
  from_id: string;
  to_id: string;
  resource: ResourceType | null;
  amount: number;
  coins: number;
  due_day: number;
  text: string;
  status: 'open' | 'kept' | 'broken';
}

export interface Group {
  id: string;
  name: string;
  kind: GroupKind;
  purpose: string;
  resource: ResourceType | null;
  founder_id: string;
  members: string[];
  treasury: number;
  founded_day: number;
  active: boolean;
}

export interface Incident {
  id: string;
  day: number;
  time_str: string;
  trigger: NormTrigger;
  actor_id: string;
  victim_id: string | null;
  witnesses: string[];
  norm_id: string | null;
  outcome: string;
}

export interface SocietyState {
  groups: Group[];
  requests: SocialRequest[];
  promises: SocialPromise[];
  incidents: Incident[];
  treasury: number;
  rewarded_today: string[];
}

export interface ActiveAction extends PrimitiveParams {
  action: ActionType;
  status: ActionStatus;
  target_id: string | null;
  target_position: Position | null;
  path: Position[];
  started_tick: number;
  duration_ticks: number;
  remaining_ticks: number;
  speech: string | null;
  intention: string | null;
  trade_give_resource: ResourceType | null;
  trade_give_amount: number;
  trade_receive_resource: ResourceType | null;
  trade_receive_amount: number;
  trade_coins?: number;
  building_type?: BuildingType | null;
  law_title?: string | null;
  law_kind?: LawKind | null;
  support: boolean;
  attempt: string | null;
  invented_steps: PlanStep[];
  plan_id: string | null;
  step_id: string | null;
  chases: number;
  source: DecisionSource;
}

export interface Relationship {
  villager_id: string;
  target_id: string;
  affinity: number;
  trust: number;
  interactions_count: number;
  last_interaction_tick: number;
  summary: string;
}

export interface Memory {
  id: string;
  owner_id: string;
  tick: number;
  day: number;
  time_str: string;
  participants: string[];
  importance: number;
  description: string;
  is_private: boolean;
  kind: MemoryKind;
  about_id: string | null;
  valence: number;
  source_id: string | null;
  origin_id: string | null;
}

export interface Villager {
  id: string;
  name: string;
  role: string;
  personality: string[];
  backstory: string;
  appearance: VillagerAppearance;
  position: Position;
  home_id: string;
  home_position: Position;
  needs: VillagerNeeds;
  /** 0 a 100; un servidor antiguo no lo envía (se asume 100). */
  health?: number;
  /** Tick en que termina la recuperación en casa; null si está bien. */
  recovering_until_tick?: number | null;
  partner_id?: string | null;
  partner_since_day?: number | null;
  inventory: Partial<Record<ResourceType, number>>;
  coins?: number;
  mood?: number;
  mood_label?: string;
  dynamic_traits?: string[];
  goals: string[];
  preferences: string[];
  current_activity: string;
  current_action: ActiveAction | null;
  last_decision_tick: number;
  next_decision_tick: number;
  last_intention: string;
  last_speech: string;
  decision_source: DecisionSource;
  pending_decision: boolean;
  active_conversation_with?: string | null;
  conversation_type?: ConversationType | null;
  conversation_participants?: string[];
  conversation_turns_left?: number;
  last_heard_speech?: string | null;
  current_goal: Goal | null;
  side_plan: Goal | null;
  past_goals: Goal[];
  opinions: Opinion[];
  refusals: Refusal[];
  skills: Partial<Record<SkillType, number>>;
  last_reflection: string;
  last_reflection_day: number;
  last_reflection_tick: number;
  needs_reflection: boolean;
  pressure?: number;
  mania?: { text: string; since_day: number; until_day: number } | null;
}

export interface ConstructionProject {
  id: string;
  building_type: BuildingType;
  name: string;
  x: number;
  y: number;
  width: number;
  height: number;
  wood_needed: number;
  wood_have: number;
  stone_needed: number;
  stone_have: number;
  completed: boolean;
  started_by?: string | null;
  demolition_work: number;
  demolition_workers: string[];
}

export interface Law {
  id: string;
  title: string;
  description: string;
  kind: LawKind;
  enacted_day: number;
  enacted_by?: string | null;
  active: boolean;
  norm: NormRule | null;
  /** Edificio que la ley permite derribar. */
  demolish_id: string | null;
}

export interface Proposal {
  id: string;
  title: string;
  description: string;
  kind: LawKind;
  author_id: string;
  author_name: string;
  created_day: number;
  votes_for: string[];
  votes_against: string[];
  status: 'open' | 'passed' | 'rejected';
  norm: NormRule | null;
  demolish_id: string | null;
}

export interface PoliticsState {
  regime: RegimeType;
  mayor_id: string | null;
  mayor_name: string | null;
  next_election_day: number | null;
  election_active: boolean;
  candidates: string[];
  votes: Record<string, string>;
  laws: Law[];
  proposals: Proposal[];
  active_construction: ConstructionProject | null;
  tax_rate: number;
  rationing_active: boolean;
}

export interface InterviewResponse {
  villager_id: string;
  villager_name: string;
  question: string;
  answer: string;
  mood: number;
  mood_label: string;
  source: DecisionSource;
}

export interface EnvironmentState {
  weather: WeatherType;
  season: SeasonType;
  temperature_c: number;
  scarcity_level: ScarcityLevel;
  active_banner: string | null;
}

export interface AdminInterventionRequest {
  kind: AdminInterventionKind;
  target_villager_id?: string | null;
  message?: string | null;
}

export interface WorldClock {
  tick: number;
  day: number;
  hour: number;
  minute: number;
  time_str: string;
  day_phase: DayPhase;
  paused: boolean;
  /** En pausa porque falta el modelo; sigue sola cuando vuelve. */
  waiting_for_ai: boolean;
  speed: number;
}

export interface WorldEvent {
  id: string;
  tick: number;
  day: number;
  time_str: string;
  event_type: EventType;
  actor_id: string | null;
  target_id: string | null;
  description: string;
  speech: string | null;
  metadata: Record<string, unknown>;
}

export interface InferenceMetrics {
  status: InferenceStatus;
  model: string;
  mode: InferenceMode;
  total_requests: number;
  successful_requests: number;
  failed_requests: number;
  fallback_decisions: number;
  pending_decisions: number;
  avg_latency_ms: number;
  last_latency_ms: number;
  total_prompt_tokens: number;
  total_completion_tokens: number;
  error_rate: number;
  last_error: string | null;
}

export interface DailySummary {
  day: number;
  tick: number;
  headline: string;
  summary: string;
  highlights: string[];
  stats: Record<string, number>;
  source: DecisionSource;
}

export interface SaveSlot {
  id: string;
  name: string;
  world_name: string;
  seed: number;
  day: number;
  time_str: string;
  tick: number;
  population: number;
  saved_at: string;
  size_bytes: number;
}

export interface WorldState {
  world_id: string;
  name: string;
  seed: number;
  clock: WorldClock;
  world_map: WorldMap;
  villagers: Villager[];
  global_resources: Partial<Record<ResourceType, number>>;
  market_prices?: Record<string, number>;
  politics?: PoliticsState;
  society?: SocietyState;
  animals?: Animal[];
  recent_events: WorldEvent[];
  daily_summaries?: DailySummary[];
  environment?: EnvironmentState;
  inference_metrics: InferenceMetrics;
}

export interface VillagerDetail {
  villager: Villager;
  relationships: Relationship[];
  memories: Memory[];
  recent_events: WorldEvent[];
}

export interface ControlCommand {
  action: ControlAction;
  speed?: number | null;
  seed?: number | null;
  inference_mode?: InferenceMode | null;
}

/** Delta de `tick_update`: solo `clock` y `new_events` van siempre. */
export interface TickUpdatePayload
  extends Partial<
    Pick<
      WorldState,
      | 'environment'
      | 'politics'
      | 'society'
      | 'market_prices'
      | 'global_resources'
      | 'animals'
      | 'inference_metrics'
      | 'world_map'
    >
  > {
  clock: WorldClock;
  new_events: WorldEvent[];
  /** Parciales con lo que cambió; la lista completa si `villagers_full`. */
  villagers?: (Pick<Villager, 'id'> & Partial<Villager>)[];
  villagers_full?: boolean;
  resource_nodes?: ResourceNode[];
}

export interface WSMessage {
  type: WSMessageType;
  payload: Record<string, unknown>;
}

export const RESOURCE_LABELS: Record<ResourceType, { label: string; emoji: string }> = {
  food: { label: 'Alimento', emoji: '🍎' },
  wood: { label: 'Madera', emoji: '🪵' },
  stone: { label: 'Piedra', emoji: '🪨' },
  herbs: { label: 'Hierbas', emoji: '🌿' },
  craft: { label: 'Artesanía', emoji: '⚒️' },
  bread: { label: 'Pan', emoji: '🍞' },
  remedy: { label: 'Remedios', emoji: '🧪' },
  tools: { label: 'Herramientas', emoji: '🔧' },
  weapons: { label: 'Armas', emoji: '⚔️' },
};

export const ACTION_LABELS: Record<ActionType, { label: string; icon: string }> = {
  walk: { label: 'Caminando', icon: '👣' },
  eat: { label: 'Comiendo', icon: '🍽️' },
  sleep: { label: 'Durmiendo', icon: '💤' },
  work: { label: 'Trabajando', icon: '⚒️' },
  gather: { label: 'Recolectando', icon: '🧺' },
  talk: { label: 'Conversando', icon: '💬' },
  trade: { label: 'Intercambiando', icon: '🤝' },
  wait: { label: 'Esperando', icon: '⏳' },
  build: { label: 'Construyendo', icon: '🔨' },
  run_for_mayor: { label: 'En campaña', icon: '📣' },
  vote: { label: 'Votando', icon: '🗳️' },
  propose_law: { label: 'Proponiendo ley', icon: '📜' },
  decree: { label: 'Decretando', icon: '📜' },
  give: { label: 'Dando', icon: '🎁' },
  ask: { label: 'Pidiendo', icon: '🙏' },
  promise: { label: 'Prometiendo', icon: '🤞' },
  take: { label: 'Robando', icon: '🫳' },
  teach: { label: 'Enseñando', icon: '📖' },
  follow: { label: 'Siguiendo', icon: '👀' },
  refuse: { label: 'Negándose', icon: '✋' },
  found_group: { label: 'Fundando', icon: '🚩' },
  join_group: { label: 'Uniéndose', icon: '🚩' },
  leave_group: { label: 'Marchándose', icon: '🚪' },
  invent: { label: 'Inventando', icon: '💡' },
  attack: { label: 'Peleando', icon: '⚔️' },
  hunt: { label: 'Cazando', icon: '🏹' },
  heal: { label: 'Curando', icon: '🩹' },
  court: { label: 'Cortejando', icon: '💐' },
  break_up: { label: 'Rompiendo', icon: '💔' },
  fell_tree: { label: 'Talando', icon: '🪓' },
  demolish: { label: 'Derribando', icon: '🧨' },
};

export const SPECIES_LABELS: Record<AnimalSpecies, string> = {
  rabbit: 'Conejo',
  pheasant: 'Faisán',
  fox: 'Zorro',
  goat: 'Cabra montesa',
  deer: 'Ciervo',
  boar: 'Jabalí',
  wolf: 'Lobo',
  bear: 'Oso',
};

export const SKILL_LABELS: Record<SkillType, string> = {
  gathering: 'Recolectar',
  crafting: 'Artesanía',
  baking: 'Hornear',
  healing: 'Remedios',
  smithing: 'Forja',
};

export const GROUP_KIND_LABELS: Record<GroupKind, string> = {
  guild: 'Gremio',
  family: 'Familia',
  faction: 'Facción',
  business: 'Negocio',
};

export const TRIGGER_LABELS: Record<NormTrigger, string> = {
  steal: 'robó',
  break_promise: 'rompió una promesa',
  refuse_help: 'negó un favor',
  refuse_work: 'se negó a trabajar',
  carry_weapons: 'llevaba armas',
  help: 'ayudó',
  assault: 'pegó a alguien',
  vandalism: 'derribó sin permiso',
};

export const MEMORY_KIND_LABELS: Record<MemoryKind, string> = {
  fact: '',
  rumor: 'De oídas',
  opinion: 'Opinión',
  reflection: 'Reflexión',
};

export const DAY_PHASE_LABELS: Record<DayPhase, string> = {
  dawn: 'Amanecer',
  morning: 'Mañana',
  afternoon: 'Tarde',
  evening: 'Atardecer',
  night: 'Noche',
};

export const EVENT_TYPE_LABELS: Record<EventType, string> = {
  conversation: 'Conversación',
  decision: 'Decisión',
  trade: 'Intercambio',
  action: 'Acción',
  social: 'Social',
  world: 'Mundo',
  system: 'Sistema',
};

export const DECISION_SOURCE_LABELS: Record<DecisionSource, string> = {
  ollama: 'Ollama LLM',
  rules_demo: 'Rutina por reglas',
  engine_fallback: 'Respaldo Motor',
  plan: 'Siguiendo su plan',
};

export const WEATHER_LABELS: Record<WeatherType, string> = {
  sunny: 'Soleado',
  cloudy: 'Nublado',
  rain: 'Lluvia',
  storm: 'Tormenta',
  heatwave: 'Ola de calor',
};

export const SEASON_LABELS: Record<SeasonType, string> = {
  spring: 'Primavera',
  summer: 'Verano',
  autumn: 'Otoño',
  winter: 'Invierno',
};

export const SCARCITY_LABELS: Record<ScarcityLevel, string> = {
  normal: 'Normal',
  low: 'Reservas bajas',
  scarce: 'Escasez',
};

export const REGIME_LABELS: Record<RegimeType, string> = {
  democracy: 'Democracia',
  oligarchy: 'Oligarquía',
  dictatorship: 'Dictadura',
  anarchy: 'Anarquía',
};

export const BUILDING_LABELS: Record<BuildingType, string> = {
  tavern: 'Taberna',
  granary: 'Granero',
  town_hall: 'Ayuntamiento',
  watchtower: 'Atalaya',
  house: 'Casa',
  work_zone: 'Taller',
};
