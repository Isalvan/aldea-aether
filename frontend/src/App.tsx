import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  BookOpen,
  ChevronDown,
  ChevronUp,
  Landmark,
  ScrollText,
  UsersRound,
} from 'lucide-react';
import {
  useAdmin,
  worldApi,
  WorldSocketClient,
  type WSConnectionState,
} from './api/client';
import { AdminModal } from './components/AdminModal';
import { DailySummariesPanel } from './components/DailySummariesPanel';
import { GuidePanel } from './components/GuidePanel';
import { MetricsPanel } from './components/MetricsPanel';
import { PoliticsPanel } from './components/PoliticsPanel';
import { SavesModal, type SavesModalTab } from './components/SavesModal';
import { TimelinePanel } from './components/TimelinePanel';
import { TopBar } from './components/TopBar';
import { VillagerPanel } from './components/VillagerPanel';
import type {
  Animal,
  DailySummary,
  EnvironmentState,
  InferenceMetrics,
  InferenceMode,
  PoliticsState,
  Relationship,
  ResourceNode,
  ResourceType,
  SocietyState,
  Villager,
  VillagerDetail,
  WorldClock,
  WorldEvent,
  WorldMap,
  WorldState,
  WSMessage,
} from './types/world';
import { MapHud } from './world/MapHud';
import { WorldCanvas } from './world/WorldCanvas';

type SidebarTab = 'villager' | 'politics' | 'timeline' | 'summaries' | 'metrics';

function mergeSummaries(existing: DailySummary[], incoming: DailySummary[]): DailySummary[] {
  if (incoming.length === 0) return existing;
  const map = new Map<number, DailySummary>();
  for (const s of existing) map.set(s.day, s);
  for (const s of incoming) map.set(s.day, s);
  return Array.from(map.values()).sort((a, b) => b.day - a.day);
}

function mergeEvents(existing: WorldEvent[], incoming: WorldEvent[]): WorldEvent[] {
  if (incoming.length === 0) return existing;
  const map = new Map<string, WorldEvent>();
  for (const ev of existing) map.set(ev.id, ev);
  for (const ev of incoming) map.set(ev.id, ev);
  return Array.from(map.values())
    .sort((a, b) => b.tick - a.tick)
    .slice(0, 120);
}

export function App() {
  const [world, setWorld] = useState<WorldState | null>(null);
  const [wsStatus, setWsStatus] = useState<WSConnectionState>('connecting');
  const [loadError, setLoadError] = useState<string | null>(null);
  const [controlError, setControlError] = useState<string | null>(null);
  const [selectedVillagerId, setSelectedVillagerId] = useState<string | null>(null);
  const [followSelected, setFollowSelected] = useState(false);
  const [focusRequestNonce, setFocusRequestNonce] = useState(0);
  const [showRelationships, setShowRelationships] = useState(false);
  const [allRelationships, setAllRelationships] = useState<Relationship[]>([]);
  const [villagerDetail, setVillagerDetail] = useState<VillagerDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState(false);
  const [activeTab, setActiveTab] = useState<SidebarTab>('villager');
  const [mobileExpanded, setMobileExpanded] = useState(false);
  const [wideMap, setWideMap] = useState(false);
  const admin = useAdmin();
  const [controlBusy, setControlBusy] = useState(false);
  const [savesModalOpen, setSavesModalOpen] = useState(false);
  const [savesModalTab, setSavesModalTab] = useState<SavesModalTab>('saves');
  const [adminModalOpen, setAdminModalOpen] = useState(false);

  const panelBodyRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    panelBodyRef.current?.scrollTo(0, 0);
  }, [activeTab, selectedVillagerId]);

  const selectedIdRef = useRef<string | null>(null);
  selectedIdRef.current = selectedVillagerId;

  const hydrateWorld = useCallback(async () => {
    try {
      const state = await worldApi.getWorld();
      setWorld(state);
      setLoadError(null);
    } catch (err) {
      setLoadError(
        err instanceof Error
          ? err.message
          : 'No se pudo conectar con el servidor de simulación.'
      );
    }
  }, []);

  const fetchVillagerDetail = useCallback(async (id: string) => {
    setDetailLoading(true);
    try {
      const detail = await worldApi.getVillagerDetail(id);
      if (selectedIdRef.current === id) {
        setVillagerDetail(detail);
        setDetailError(false);
      }
    } catch {
      if (selectedIdRef.current === id) setDetailError(true);
    } finally {
      setDetailLoading(false);
    }
  }, []);

  const handleWSMessage = useCallback((msg: WSMessage) => {
    const payload = msg.payload ?? {};

    if (msg.type === 'world_snapshot') {
      const snapshot = (payload.world ?? payload) as unknown as WorldState;
      if (snapshot && snapshot.world_map && snapshot.clock) {
        setWorld(snapshot);
        setLoadError(null);
      }
      return;
    }

    if (msg.type === 'tick_update') {
      setLoadError(null);
      setWorld((prev) => {
        // Si el backend envía el WorldState completo (no un tick_update parcial con world_map)
        if (
          payload.world_map &&
          payload.clock &&
          typeof payload.world_id === 'string' &&
          Array.isArray(payload.recent_events)
        ) {
          return payload as unknown as WorldState;
        }
        if (payload.world && typeof payload.world === 'object') {
          const w = payload.world as unknown as WorldState;
          if (w.world_map && w.clock) return w;
        }
        if (!prev) return prev;

        const nextClock = (payload.clock as WorldClock | undefined) ?? prev.clock;
        const nextVillagers =
          (payload.villagers as Villager[] | undefined) ?? prev.villagers;
        const nextResources =
          (payload.global_resources as Partial<Record<ResourceType, number>> | undefined) ??
          prev.global_resources;
        const nextMetrics =
          (payload.inference_metrics as InferenceMetrics | undefined) ??
          prev.inference_metrics;
        const nextNodes = payload.resource_nodes as ResourceNode[] | undefined;
        const incomingEvents =
          (payload.new_events as WorldEvent[] | undefined) ??
          (payload.events as WorldEvent[] | undefined) ??
          (payload.recent_events as WorldEvent[] | undefined) ??
          [];

        const incomingSummaries =
          (payload.daily_summaries as DailySummary[] | undefined) ?? [];
        const nextEnvironment =
          (payload.environment as EnvironmentState | undefined) ?? prev.environment;
        const nextPolitics =
          (payload.politics as PoliticsState | undefined) ?? prev.politics;
        const nextSociety =
          (payload.society as SocietyState | undefined) ?? prev.society;
        const nextAnimals = (payload.animals as Animal[] | undefined) ?? prev.animals;
        const nextMarketPrices =
          (payload.market_prices as Record<string, number> | undefined) ?? prev.market_prices;
        const nextFullMap =
          (payload.map as WorldMap | undefined) ??
          (payload.world_map as WorldMap | undefined);

        const resolvedMap = nextFullMap
          ? nextNodes
            ? { ...nextFullMap, resource_nodes: nextNodes }
            : nextFullMap
          : nextNodes
          ? { ...prev.world_map, resource_nodes: nextNodes }
          : prev.world_map;

        return {
          ...prev,
          clock: nextClock,
          villagers: nextVillagers,
          global_resources: nextResources,
          environment: nextEnvironment,
          politics: nextPolitics,
          society: nextSociety,
          animals: nextAnimals,
          market_prices: nextMarketPrices,
          inference_metrics: nextMetrics,
          world_map: resolvedMap,
          recent_events: mergeEvents(prev.recent_events, incomingEvents),
          daily_summaries:
            incomingSummaries.length > 0
              ? mergeSummaries(prev.daily_summaries ?? [], incomingSummaries)
              : prev.daily_summaries,
        };
      });
      return;
    }

    if (msg.type === 'daily_summary') {
      const summary = (payload.summary ?? payload) as unknown as DailySummary;
      if (summary && typeof summary.day === 'number') {
        setWorld((prev) =>
          prev
            ? {
                ...prev,
                daily_summaries: mergeSummaries(prev.daily_summaries ?? [], [summary]),
              }
            : prev
        );
      }
      return;
    }

    if (msg.type === 'event') {
      const ev = (payload.event ?? payload) as unknown as WorldEvent;
      if (ev && ev.id) {
        setWorld((prev) =>
          prev
            ? { ...prev, recent_events: mergeEvents(prev.recent_events, [ev]) }
            : prev
        );
      }
      return;
    }

    if (msg.type === 'metrics') {
      const metrics = (payload.metrics ?? payload) as unknown as InferenceMetrics;
      if (metrics && typeof metrics.model === 'string') {
        setWorld((prev) => (prev ? { ...prev, inference_metrics: metrics } : prev));
      }
      return;
    }

    if (msg.type === 'control_ack') {
      const clock = payload.clock as WorldClock | undefined;
      const metrics = payload.inference_metrics as InferenceMetrics | undefined;
      if (clock || metrics) {
        setWorld((prev) =>
          prev
            ? {
                ...prev,
                clock: clock ?? prev.clock,
                inference_metrics: metrics ?? prev.inference_metrics,
              }
            : prev
        );
      }
    }
  }, []);

  useEffect(() => {
    const socket = new WorldSocketClient({
      onMessage: handleWSMessage,
      onStatusChange: (status) => {
        setWsStatus(status);
        if (status === 'connected') {
          void hydrateWorld();
        }
      },
    });
    // Skip the discarded development mount before opening a real WebSocket.
    const start = window.setTimeout(() => {
      void hydrateWorld();
      socket.connect();
    }, 0);

    return () => {
      window.clearTimeout(start);
      socket.disconnect();
    };
  }, [handleWSMessage, hydrateWorld]);

  useEffect(() => {
    if (!controlError) return;
    const timer = window.setTimeout(() => setControlError(null), 6000);
    return () => window.clearTimeout(timer);
  }, [controlError]);

  useEffect(() => {
    setDetailError(false);
    if (!selectedVillagerId) {
      setVillagerDetail(null);
      setFollowSelected(false);
      return;
    }
    void fetchVillagerDetail(selectedVillagerId);
    const interval = window.setInterval(() => {
      if (selectedIdRef.current) {
        void fetchVillagerDetail(selectedIdRef.current);
      }
    }, 3500);
    return () => window.clearInterval(interval);
  }, [selectedVillagerId, fetchVillagerDetail]);

  const fetchAllRelationships = useCallback(async (villagers: Villager[]) => {
    if (villagers.length === 0) return;
    try {
      const results = await Promise.allSettled(
        villagers.map((v) => worldApi.getVillagerDetail(v.id))
      );
      const merged: Relationship[] = [];
      for (const r of results) {
        if (r.status === 'fulfilled') {
          merged.push(...r.value.relationships);
        }
      }
      setAllRelationships(merged);
    } catch {
      // ignorar
    }
  }, []);

  useEffect(() => {
    if (!showRelationships || !world?.villagers.length) return;
    void fetchAllRelationships(world.villagers);
    const timer = window.setInterval(() => {
      void fetchAllRelationships(world.villagers);
    }, 6000);
    return () => window.clearInterval(timer);
  }, [showRelationships, world?.villagers.length, fetchAllRelationships]);

  useEffect(() => {
    document.title = 'Aldea Aether';
  }, []);

  useEffect(() => {
    if (!wideMap) return;
    const exitWideMap = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setWideMap(false);
    };
    window.addEventListener('keydown', exitWideMap);
    return () => window.removeEventListener('keydown', exitWideMap);
  }, [wideMap]);

  const handleSelectVillager = useCallback((id: string | null) => {
    setSelectedVillagerId(id);
    if (!id) setFollowSelected(false);
    if (id) {
      setWideMap(false);
      setActiveTab('villager');
      setMobileExpanded(true);
    }
  }, []);

  const handleFocusVillager = useCallback((id: string) => {
    setSelectedVillagerId(id);
    setFocusRequestNonce((n) => n + 1);
    if (window.innerWidth <= 900) {
      setMobileExpanded(false);
    }
  }, []);

  const sendControl = useCallback(
    async (
      action: 'pause' | 'resume' | 'set_speed' | 'set_inference_mode',
      extra?: { speed?: number; inference_mode?: InferenceMode }
    ) => {
      setControlBusy(true);
      setControlError(null);
      try {
        await worldApi.sendControl({
          action,
          speed: extra?.speed,
          inference_mode: extra?.inference_mode,
        });
        await hydrateWorld();
      } catch (err) {
        setControlError(
          err instanceof Error ? err.message : 'Error al enviar comando de control.'
        );
      } finally {
        setControlBusy(false);
      }
    },
    [hydrateWorld]
  );

  const handleTogglePause = useCallback(() => {
    if (!world) return;
    void sendControl(world.clock.paused ? 'resume' : 'pause');
  }, [world, sendControl]);

  const handleSetSpeed = useCallback(
    (speed: number) => {
      void sendControl('set_speed', { speed });
    },
    [sendControl]
  );

  const handleSetInferenceMode = useCallback(
    (mode: InferenceMode) => {
      void sendControl('set_inference_mode', { inference_mode: mode });
    },
    [sendControl]
  );

  const handleRefreshMetrics = useCallback(async () => {
    try {
      const metrics = await worldApi.getMetrics();
      setWorld((prev) => (prev ? { ...prev, inference_metrics: metrics } : prev));
    } catch {
      // ignorar
    }
  }, []);

  const handleRefreshSummaries = useCallback(async () => {
    try {
      const summaries = await worldApi.getSummaries();
      setWorld((prev) =>
        prev
          ? { ...prev, daily_summaries: mergeSummaries(prev.daily_summaries ?? [], summaries) }
          : prev
      );
    } catch {
      // ignorar si el endpoint aún no responde
    }
  }, []);

  const handleWorldReplaced = useCallback(async () => {
    setSelectedVillagerId(null);
    setVillagerDetail(null);
    setFollowSelected(false);
    await hydrateWorld();
  }, [hydrateWorld]);

  const handleTabClick = (tab: SidebarTab) => {
    if (activeTab === tab && window.innerWidth <= 900) {
      setMobileExpanded((prev) => !prev);
    } else {
      setActiveTab(tab);
      setMobileExpanded(true);
    }
  };

  const bannerError = controlError ?? loadError;

  return (
    <div className="app-shell">
      <TopBar
        world={world}
        wsStatus={wsStatus}
        controlBusy={controlBusy}
        onOpenMetrics={() => {
          setWideMap(false);
          setActiveTab('metrics');
          setMobileExpanded(true);
        }}
        onOpenSaves={() => {
          setSavesModalTab('saves');
          setSavesModalOpen(true);
        }}
        onOpenReset={() => {
          setSavesModalTab('reset');
          setSavesModalOpen(true);
        }}
        onOpenAdmin={() => setAdminModalOpen(true)}
      />

      <main className={`workspace ${wideMap ? 'wide-map' : ''}`}>
        <WorldCanvas
          world={world}
          selectedVillagerId={selectedVillagerId}
          followSelected={followSelected}
          focusRequestNonce={focusRequestNonce}
          showRelationships={showRelationships}
          relationships={allRelationships}
          onSelectVillager={handleSelectVillager}
          onFollowChanged={setFollowSelected}
          onToggleFollow={() => setFollowSelected((prev) => !prev)}
          onToggleRelationships={() => setShowRelationships((prev) => !prev)}
          wideMap={wideMap}
          onToggleWideMap={() => setWideMap(prev => !prev)}
        >
          {world && (
            <MapHud world={world} controlBusy={controlBusy}
              onTogglePause={handleTogglePause} onSetSpeed={handleSetSpeed} />
          )}

          {world?.environment?.active_banner && !bannerError && (
            <div className="banner-world" role="status">
              <span>{world.environment.active_banner}</span>
            </div>
          )}

          {bannerError && (
            <div className="banner-warning" role="alert">
              <AlertTriangle size={15} />
              <span>{bannerError}</span>
            </div>
          )}

          <GuidePanel onSelectVillager={handleSelectVillager} />
        </WorldCanvas>

        <aside className={`side-panel ${mobileExpanded ? 'expanded' : 'collapsed'}`}>
          <button
            type="button"
            className="mobile-sheet-toggle"
            aria-expanded={mobileExpanded}
            onClick={() => setMobileExpanded((prev) => !prev)}
            aria-label={mobileExpanded ? 'Contraer panel' : 'Expandir panel'}
          >
            <span className="sheet-handle" />
            <span style={{ position: 'absolute', right: 14, color: 'var(--text-muted)' }}>
              {mobileExpanded ? <ChevronDown size={16} /> : <ChevronUp size={16} />}
            </span>
          </button>

          <nav className="panel-tabs" aria-label="Paneles de inspección">
            <button
              type="button"
              aria-pressed={activeTab === 'villager'}
              className={`panel-tab ${activeTab === 'villager' ? 'active' : ''}`}
              onClick={() => handleTabClick('villager')}
            >
              <UsersRound size={18} />
              <span>Población</span>
            </button>
            <button
              type="button"
              aria-pressed={activeTab === 'politics'}
              className={`panel-tab ${activeTab === 'politics' ? 'active' : ''}`}
              onClick={() => handleTabClick('politics')}
            >
              <Landmark size={16} />
              <span>Política</span>
            </button>
            <button
              type="button"
              aria-pressed={activeTab === 'timeline'}
              className={`panel-tab ${activeTab === 'timeline' ? 'active' : ''}`}
              onClick={() => handleTabClick('timeline')}
            >
              <ScrollText size={14} />
              <span>Cronología</span>
            </button>
            <button
              type="button"
              aria-pressed={activeTab === 'summaries'}
              className={`panel-tab ${activeTab === 'summaries' ? 'active' : ''}`}
              onClick={() => {
                handleTabClick('summaries');
                void handleRefreshSummaries();
              }}
            >
              <BookOpen size={14} />
              <span>Diario</span>
            </button>
            <button
              type="button"
              aria-pressed={activeTab === 'metrics'}
              className={`panel-tab ${activeTab === 'metrics' ? 'active' : ''}`}
              onClick={() => handleTabClick('metrics')}
            >
              <Activity size={14} />
              <span>Inferencia</span>
            </button>
          </nav>

          <div className="panel-body" ref={panelBodyRef}>
            {activeTab === 'villager' && (
              <VillagerPanel
                villagers={world?.villagers ?? []}
                selectedVillagerId={selectedVillagerId}
                followSelected={followSelected}
                politics={world?.politics}
                society={world?.society}
                animals={world?.animals}
                tick={world?.clock.tick ?? 0}
                detail={villagerDetail}
                detailLoading={detailLoading}
                detailError={detailError}
                onRetryDetail={() => {
                  if (selectedVillagerId) void fetchVillagerDetail(selectedVillagerId);
                }}
                onSelectVillager={handleSelectVillager}
                onFocusVillager={handleFocusVillager}
                onToggleFollow={() => setFollowSelected((prev) => !prev)}
              />
            )}

            {activeTab === 'politics' && (
              <PoliticsPanel
                politics={world?.politics}
                society={world?.society}
                marketPrices={world?.market_prices}
                villagers={world?.villagers ?? []}
                currentDay={world?.clock.day ?? 1}
                onSelectVillager={(id) => {
                  setSelectedVillagerId(id);
                  setActiveTab('villager');
                }}
              />
            )}

            {activeTab === 'timeline' && (
              <TimelinePanel
                events={world?.recent_events ?? []}
                villagers={world?.villagers ?? []}
                onSelectVillager={(id) => {
                  setSelectedVillagerId(id);
                  setActiveTab('villager');
                }}
              />
            )}

            {activeTab === 'summaries' && (
              <DailySummariesPanel
                summaries={world?.daily_summaries ?? []}
                currentDay={world?.clock.day ?? 1}
                onRefresh={() => {
                  void handleRefreshSummaries();
                }}
              />
            )}

            {activeTab === 'metrics' && (
              <MetricsPanel
                metrics={world?.inference_metrics ?? null}
                controlBusy={controlBusy || !admin}
                onSetInferenceMode={handleSetInferenceMode}
                onRefreshMetrics={handleRefreshMetrics}
              />
            )}
          </div>
        </aside>
      </main>

      <SavesModal
        open={admin && savesModalOpen}
        initialTab={savesModalTab}
        world={world}
        onClose={() => setSavesModalOpen(false)}
        onWorldReplaced={handleWorldReplaced}
      />

      <AdminModal
        open={admin && adminModalOpen}
        villagers={world?.villagers ?? []}
        selectedVillagerId={selectedVillagerId}
        onClose={() => setAdminModalOpen(false)}
        onAfterIntervention={hydrateWorld}
      />
    </div>
  );
}
