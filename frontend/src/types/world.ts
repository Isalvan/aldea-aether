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
  | 'custom';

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
  | 'decree';

export type ActionStatus =
  | 'idle'
  | 'in_progress'
  | 'completed'
  | 'cancelled'
  | 'failed';

export type DecisionSource = 'ollama' | 'rules_demo' | 'engine_fallback';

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

export interface ActiveAction {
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
}

export interface Law {
  id: string;
  title: string;
  description: string;
  kind: LawKind;
  enacted_day: number;
  enacted_by?: string | null;
  active: boolean;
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
  rules_demo: 'Modo Demo / Reglas',
  engine_fallback: 'Respaldo Motor',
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
