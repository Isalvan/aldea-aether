import { useMemo, useState } from 'react';
import { BookOpen, RefreshCw, Search, Sparkles, X } from 'lucide-react';
import {
  DECISION_SOURCE_LABELS,
  type DailySummary,
} from '../types/world';

interface DailySummariesPanelProps {
  summaries: DailySummary[];
  currentDay: number;
  onRefresh: () => void;
}

const STAT_LABELS: { key: string; label: string }[] = [
  { key: 'conversations', label: 'Charlas' },
  { key: 'trades', label: 'Trueques' },
  { key: 'actions', label: 'Acciones' },
  { key: 'events', label: 'Sucesos' },
];

export function DailySummariesPanel({
  summaries,
  currentDay,
  onRefresh,
}: DailySummariesPanelProps) {
  const [query, setQuery] = useState('');

  const ordered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return [...summaries]
      .sort((a, b) => b.day - a.day)
      .filter((item) => {
        if (!q) return true;
        const haystack = `día ${item.day} dia ${item.day} ${item.headline} ${item.summary} ${item.highlights.join(' ')}`.toLowerCase();
        return haystack.includes(q);
      });
  }, [summaries, query]);

  return (
    <>
      <div className="card" style={{ padding: '9px 11px' }}>
        <div className="card-title">
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
            <BookOpen size={13} />
            Crónica diaria ({summaries.length})
          </span>
          <button
            type="button"
            className="ctrl-btn"
            onClick={onRefresh}
            style={{ height: 22, padding: '0 6px' }}
            title="Actualizar resúmenes diarios"
          >
            <RefreshCw size={12} />
          </button>
        </div>
        <div style={{ fontSize: '11.5px', color: 'var(--text-secondary)' }}>
          Día en curso: <strong style={{ color: 'var(--text-primary)' }}>Día {currentDay}</strong>.
          Al cerrar cada jornada se genera un resumen persistente de lo ocurrido en la aldea.
        </div>
      </div>

      {summaries.length > 0 && (
        <div className="search-input-wrap">
          <Search size={13} color="var(--text-muted)" />
          <input
            type="text"
            className="search-input"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Buscar en el diario (día, nombre, hito)..."
            aria-label="Buscar en diario"
          />
          {query && (
            <button
              type="button"
              className="search-clear"
              onClick={() => setQuery('')}
              aria-label="Limpiar búsqueda"
            >
              <X size={12} />
            </button>
          )}
        </div>
      )}

      {ordered.length === 0 ? (
        <div className="empty-state">
          {query
            ? 'No se encontraron crónicas que coincidan con tu búsqueda.'
            : `Todavía no se ha cerrado ningún día completo. Cuando termine el Día ${currentDay}, aparecerá aquí la primera crónica de la aldea.`}
        </div>
      ) : (
        <div className="timeline-list">
          {ordered.map((item) => {
            const isLlm = item.source === 'ollama';
            const visibleStats = STAT_LABELS.filter(
              ({ key }) => typeof item.stats?.[key] === 'number'
            );

            return (
              <article key={item.day} className="card summary-card">
                <div className="summary-header">
                  <span className="summary-day-pill">Día {item.day}</span>
                  <span className={`tag ${isLlm ? 'accent' : ''}`}>
                    {isLlm && <Sparkles size={11} style={{ marginRight: 4 }} />}
                    {DECISION_SOURCE_LABELS[item.source] ?? item.source}
                  </span>
                </div>

                <h3 className="summary-headline">{item.headline}</h3>
                <p className="summary-text">{item.summary}</p>

                {item.highlights.length > 0 && (
                  <ul className="summary-highlights">
                    {item.highlights.map((h, idx) => (
                      <li key={idx}>{h}</li>
                    ))}
                  </ul>
                )}

                {visibleStats.length > 0 && (
                  <div className="summary-stats">
                    {visibleStats.map(({ key, label }) => (
                      <span key={key} className="resource-chip">
                        <span>{label}</span>
                        <strong>{item.stats[key]}</strong>
                      </span>
                    ))}
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
    </>
  );
}
