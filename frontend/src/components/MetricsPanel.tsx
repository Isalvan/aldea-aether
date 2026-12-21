import { AlertTriangle, CheckCircle2, Cpu, RefreshCw } from 'lucide-react';
import type { InferenceMetrics, InferenceMode } from '../types/world';

interface MetricsPanelProps {
  metrics: InferenceMetrics | null;
  controlBusy: boolean;
  onSetInferenceMode: (mode: InferenceMode) => void;
  onRefreshMetrics: () => void;
}

export function MetricsPanel({
  metrics,
  controlBusy,
  onSetInferenceMode,
  onRefreshMetrics,
}: MetricsPanelProps) {
  if (!metrics) {
    return (
      <div className="empty-state">
        Cargando métricas de inferencia del servidor...
      </div>
    );
  }

  const isOllamaAvailable = metrics.status === 'connected';
  const isDemoMode = metrics.mode === 'demo' || metrics.status === 'demo_mode';
  const errorPct = `${(metrics.error_rate * 100).toFixed(1)}%`;

  return (
    <>
      <div className="card">
        <div className="card-title">
          <span>Estado del modelo local</span>
          <button
            type="button"
            className="ctrl-btn"
            onClick={onRefreshMetrics}
            style={{ height: 22, padding: '0 6px' }}
            title="Actualizar métricas"
          >
            <RefreshCw size={12} />
          </button>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          {isOllamaAvailable ? (
            <CheckCircle2 size={18} color="#58c07a" />
          ) : (
            <AlertTriangle size={18} color="#f0b24b" />
          )}
          <div>
            <div style={{ fontWeight: 600, fontSize: '13px' }}>
              {isOllamaAvailable
                ? 'Ollama conectado'
                : isDemoMode
                ? 'Modo Demo / Reglas activo'
                : 'Ollama no disponible — usando respaldo de reglas'}
            </div>
            <div style={{ fontSize: '11.5px', color: 'var(--text-secondary)' }}>
              Modelo configurado:{' '}
              <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-primary)' }}>
                {metrics.model}
              </span>
            </div>
          </div>
        </div>

        <div className="mode-switch-row">
          <button
            type="button"
            className={`ctrl-btn ${metrics.mode === 'ollama' ? 'active' : ''}`}
            onClick={() => onSetInferenceMode('ollama')}
            disabled={controlBusy}
          >
            <Cpu size={13} />
            <span>Ollama local</span>
          </button>
          <button
            type="button"
            className={`ctrl-btn ${metrics.mode === 'demo' ? 'active' : ''}`}
            onClick={() => onSetInferenceMode('demo')}
            disabled={controlBusy}
          >
            <span>Modo Demo / Reglas</span>
          </button>
        </div>

        {metrics.last_error && (
          <div
            style={{
              padding: '7px 9px',
              borderRadius: '6px',
              background: 'var(--accent-red-soft)',
              border: '1px solid rgba(229, 107, 111, 0.3)',
              fontSize: '11.5px',
              color: '#f8a4a7',
              wordBreak: 'break-word',
            }}
          >
            Último aviso: {metrics.last_error}
          </div>
        )}
      </div>

      <div className="metrics-grid">
        <div className="metric-box">
          <span className="metric-label">Solicitudes LLM</span>
          <span className="metric-value">{metrics.total_requests}</span>
          <span className="metric-sub">
            {metrics.successful_requests} ok · {metrics.failed_requests} error
          </span>
        </div>

        <div className="metric-box">
          <span className="metric-label">Latencia media</span>
          <span className="metric-value">{Math.round(metrics.avg_latency_ms)} ms</span>
          <span className="metric-sub">
            Última: {Math.round(metrics.last_latency_ms)} ms
          </span>
        </div>

        <div className="metric-box">
          <span className="metric-label">Tasa de error</span>
          <span className="metric-value">{errorPct}</span>
          <span className="metric-sub">
            Respaldo reglas: {metrics.fallback_decisions}
          </span>
        </div>

        <div className="metric-box">
          <span className="metric-label">Cola pendiente</span>
          <span className="metric-value">{metrics.pending_decisions}</span>
          <span className="metric-sub">Decisiones en curso</span>
        </div>

        <div className="metric-box">
          <span className="metric-label">Tokens entrada</span>
          <span className="metric-value">
            {metrics.total_prompt_tokens.toLocaleString('es-ES')}
          </span>
          <span className="metric-sub">Prompt acumulados</span>
        </div>

        <div className="metric-box">
          <span className="metric-label">Tokens salida</span>
          <span className="metric-value">
            {metrics.total_completion_tokens.toLocaleString('es-ES')}
          </span>
          <span className="metric-sub">Respuesta acumulados</span>
        </div>
      </div>
    </>
  );
}
