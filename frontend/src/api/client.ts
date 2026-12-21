import { useSyncExternalStore } from 'react';
import type {
  AdminInterventionRequest,
  ControlCommand,
  DailySummary,
  InferenceMetrics,
  InterviewResponse,
  SaveSlot,
  VillagerDetail,
  WorldEvent,
  WorldState,
  WSMessage,
} from '../types/world';

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '');

function apiUrl(path: string): string {
  return `${API_BASE}${path}`;
}

export function getWebSocketUrl(): string {
  if (import.meta.env.VITE_WS_URL) {
    return import.meta.env.VITE_WS_URL;
  }
  if (API_BASE) {
    return `${API_BASE.replace(/^http/, 'ws')}/ws`;
  }
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${protocol}//${window.location.host}/ws`;
}

let adminToken = '';
const listeners = new Set<() => void>();

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export function useAdmin() {
  return useSyncExternalStore(subscribe, () => Boolean(adminToken));
}

function setToken(token: string) {
  adminToken = token;
  listeners.forEach(listener => listener());
}

export async function login(token: string) {
  await fetchJson('/api/admin/session', { headers: { Authorization: 'Bearer ' + token } });
  setToken(token);
}

export function logout() {
  setToken('');
}

export async function fetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  if (init?.body) headers.set('Content-Type', 'application/json');
  if (adminToken && (init?.method || path === '/api/saves')) {
    headers.set('Authorization', 'Bearer ' + adminToken);
  }
  const response = await fetch(apiUrl(path), { ...init, headers });
  if (response.status === 401 || response.status === 403) {
    logout();
    throw new Error(response.status === 401 ? 'Clave incorrecta o caducada.' :
      'Solo lectura. Configura ADMIN_TOKEN en el servidor para habilitar el acceso.');
  }
  if (!response.ok) {
    const text = await response.text().catch(() => '');
    throw new Error(`Error HTTP ${response.status}: ${text || response.statusText}`);
  }
  return (await response.json()) as T;
}

export const worldApi = {
  getHealth(): Promise<Record<string, unknown>> {
    return fetchJson<Record<string, unknown>>('/api/health');
  },

  getWorld(): Promise<WorldState> {
    return fetchJson<WorldState>('/api/world');
  },

  getVillagerDetail(villagerId: string): Promise<VillagerDetail> {
    return fetchJson<VillagerDetail>(`/api/villagers/${encodeURIComponent(villagerId)}`);
  },

  getEvents(limit = 80): Promise<WorldEvent[]> {
    return fetchJson<WorldEvent[]>(`/api/events?limit=${limit}`);
  },

  getSummaries(): Promise<DailySummary[]> {
    return fetchJson<DailySummary[]>('/api/summaries');
  },

  getMetrics(): Promise<InferenceMetrics> {
    return fetchJson<InferenceMetrics>('/api/metrics');
  },

  listSaves(): Promise<SaveSlot[]> {
    return fetchJson<SaveSlot[]>('/api/saves');
  },

  createSave(name: string): Promise<SaveSlot> {
    return fetchJson<SaveSlot>('/api/saves', {
      method: 'POST',
      body: JSON.stringify({ name }),
    });
  },

  loadSave(saveId: string): Promise<Record<string, unknown>> {
    return fetchJson<Record<string, unknown>>(
      `/api/saves/${encodeURIComponent(saveId)}/load`,
      { method: 'POST' }
    );
  },

  deleteSave(saveId: string): Promise<Record<string, unknown>> {
    return fetchJson<Record<string, unknown>>(
      `/api/saves/${encodeURIComponent(saveId)}`,
      { method: 'DELETE' }
    );
  },

  sendControl(command: ControlCommand): Promise<Record<string, unknown>> {
    return fetchJson<Record<string, unknown>>('/api/control', {
      method: 'POST',
      body: JSON.stringify(command),
    });
  },

  sendAdminIntervention(request: AdminInterventionRequest): Promise<Record<string, unknown>> {
    return fetchJson<Record<string, unknown>>('/api/admin/intervene', {
      method: 'POST',
      body: JSON.stringify(request),
    });
  },

  interviewVillager(villagerId: string, question: string): Promise<InterviewResponse> {
    return fetchJson<InterviewResponse>(
      `/api/villagers/${encodeURIComponent(villagerId)}/interview`,
      {
        method: 'POST',
        body: JSON.stringify({ question }),
      }
    );
  },
};

export type WSConnectionState = 'connecting' | 'connected' | 'reconnecting' | 'offline';

export interface WorldSocketHandlers {
  onMessage: (msg: WSMessage) => void;
  onStatusChange: (status: WSConnectionState) => void;
  /** El servidor no admite más espectadores. */
  onFull: (full: boolean) => void;
}

/**
 * Cliente WebSocket con reconexión automática con backoff exponencial.
 */
export class WorldSocketClient {
  private ws: WebSocket | null = null;
  private reconnectTimer: number | null = null;
  private attempts = 0;
  private closedByUser = false;
  private readonly handlers: WorldSocketHandlers;

  constructor(handlers: WorldSocketHandlers) {
    this.handlers = handlers;
  }

  connect(): void {
    this.closedByUser = false;
    this.openSocket();
  }

  disconnect(): void {
    this.closedByUser = true;
    if (this.reconnectTimer !== null) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.ws) {
      this.ws.onopen = null;
      this.ws.onmessage = null;
      this.ws.onerror = null;
      this.ws.onclose = null;
      this.ws.close();
      this.ws = null;
    }
    this.handlers.onStatusChange('offline');
  }

  private openSocket(): void {
    if (this.closedByUser) return;
    this.handlers.onStatusChange(this.attempts === 0 ? 'connecting' : 'reconnecting');

    try {
      const ws = new WebSocket(getWebSocketUrl());
      this.ws = ws;
      // Se da por conectado con el primer mensaje: una aldea llena abre y cierra sin enviar nada
      let live = false;

      ws.onmessage = (event) => {
        try {
          const parsed = JSON.parse(String(event.data)) as WSMessage;
          if (parsed && typeof parsed.type === 'string') {
            if (!live) {
              live = true;
              this.attempts = 0;
              this.handlers.onFull(false);
              this.handlers.onStatusChange('connected');
            }
            this.handlers.onMessage(parsed);
          }
        } catch {
          // Ignorar mensajes malformados
        }
      };

      ws.onerror = () => {
        // El cierre activará el reintento
      };

      ws.onclose = (event) => {
        this.ws = null;
        if (this.closedByUser) return;
        const full = event.code === 1013;
        this.handlers.onFull(full);
        this.scheduleReconnect(full ? 30000 : undefined);
      };
    } catch {
      this.scheduleReconnect();
    }
  }

  private scheduleReconnect(fixedDelayMs?: number): void {
    this.attempts += 1;
    this.handlers.onStatusChange('reconnecting');
    const delayMs =
      fixedDelayMs ?? Math.min(8000, 600 * Math.pow(1.6, Math.min(this.attempts, 6)));
    this.reconnectTimer = window.setTimeout(() => {
      this.reconnectTimer = null;
      this.openSocket();
    }, delayMs);
  }
}
