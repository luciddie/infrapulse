import React, { useEffect, useState } from 'react';
import { Columns, Download, FileText, GitCompare, RefreshCw } from 'lucide-react';

type ConfigSnapshot = {
  id: number;
  site_id: number | null;
  device_id: number;
  adapter: string;
  source: string;
  sha256: string;
  version_number: number;
  sections: string[];
  line_count: number;
  captured_at: string | null;
};

type ParallelRow = {
  type: 'unchanged' | 'added' | 'removed' | 'modified';
  left_line: number | null;
  right_line: number | null;
  left: string | null;
  right: string | null;
};

type CompareResult = {
  left: ConfigSnapshot;
  right: ConfigSnapshot;
  section: string;
  available_sections: string[];
  summary: { added: number; removed: number; modified: number; unchanged: number };
  unified: string[];
  parallel: ParallelRow[];
};

export function ConfigV2Panel({
  apiKey,
  revision,
}: {
  apiKey: string;
  revision: number;
}) {
  const [snapshots, setSnapshots] = useState<ConfigSnapshot[]>([]);
  const [leftId, setLeftId] = useState<number | null>(null);
  const [rightId, setRightId] = useState<number | null>(null);
  const [section, setSection] = useState<string>('all');
  const [viewMode, setViewMode] = useState<'parallel' | 'unified'>('parallel');
  const [diff, setDiff] = useState<CompareResult | null>(null);
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading');
  const [tick, setTick] = useState(0);

  const headers: Record<string, string> = apiKey ? { 'X-API-Key': apiKey } : {};

  useEffect(() => {
    const controller = new AbortController();
    setState('loading');
    fetch('/api/config-v2/snapshots?limit=50', {
      signal: controller.signal,
      headers,
      cache: 'no-store',
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((res) => {
        if (controller.signal.aborted) return;
        if (res && Array.isArray(res.snapshots)) {
          const list = res.snapshots as ConfigSnapshot[];
          setSnapshots(list);
          if (list.length >= 2) {
            setRightId((prev) => prev ?? list[0].id);
            setLeftId((prev) => prev ?? list[1].id);
          } else if (list.length === 1) {
            setRightId((prev) => prev ?? list[0].id);
            setLeftId((prev) => prev ?? list[0].id);
          }
          setState('ready');
        } else {
          setState('error');
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setState('error');
      });
    return () => controller.abort();
  }, [apiKey, revision, tick]);

  useEffect(() => {
    if (!leftId || !rightId) {
      setDiff(null);
      return;
    }
    const controller = new AbortController();
    const qs = new URLSearchParams({
      left_id: String(leftId),
      right_id: String(rightId),
    });
    if (section && section !== 'all') qs.set('section', section);
    fetch(`/api/config-v2/compare?${qs.toString()}`, {
      signal: controller.signal,
      headers,
      cache: 'no-store',
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((res) => {
        if (!controller.signal.aborted && res && res.summary) {
          setDiff(res as CompareResult);
        }
      })
      .catch(() => undefined);
    return () => controller.abort();
  }, [leftId, rightId, section, apiKey, tick]);

  function exportReport() {
    if (!diff) return;
    const text = [
      '# InfraPulse Configuration Diff Report (Secrets Redacted)',
      `# Left: v${diff.left.version_number} (${diff.left.sha256})`,
      `# Right: v${diff.right.version_number} (${diff.right.sha256})`,
      `# Section: ${diff.section}`,
      `# Summary: +${diff.summary.added} -${diff.summary.removed} ~${diff.summary.modified}`,
      '',
      ...diff.unified,
    ].join('\n');
    const blob = new Blob([text], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `config-diff-v${diff.left.version_number}-vs-v${diff.right.version_number}.md`;
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <section className="panel workspace-table" aria-label="Configuration Management v2" style={{ marginBottom: 18 }}>
      <div className="panel-head">
        <div>
          <h2>Configuration Management v2</h2>
          <p>SHA-256 deduplicated snapshots, secret redaction, side-by-side &amp; unified comparison</p>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button type="button" onClick={() => setViewMode('parallel')} className={viewMode === 'parallel' ? 'active' : ''}>
            <Columns size={14} /> Side-by-Side
          </button>
          <button type="button" onClick={() => setViewMode('unified')} className={viewMode === 'unified' ? 'active' : ''}>
            <FileText size={14} /> Unified
          </button>
          <button type="button" onClick={exportReport} disabled={!diff}>
            <Download size={14} /> Export Report
          </button>
          <button type="button" onClick={() => setTick((n) => n + 1)}>
            <RefreshCw size={14} /> Refresh
          </button>
        </div>
      </div>

      {state === 'loading' && <p className="muted">Loading Configuration v2 snapshots…</p>}
      {state === 'error' && <p role="alert" className="notice">Configuration v2 snapshots unavailable.</p>}

      {state === 'ready' && snapshots.length === 0 && (
        <p className="muted">No Configuration v2 snapshots recorded yet.</p>
      )}

      {state === 'ready' && snapshots.length > 0 && (
        <>
          <div className="monitoring-fields-grid intelligence-filter-grid" style={{ marginBottom: 12 }}>
            <label>
              Left Snapshot (Baseline)
              <select
                aria-label="Left Snapshot"
                value={leftId ?? ''}
                onChange={(e) => setLeftId(Number(e.target.value))}
              >
                {snapshots.map((s) => (
                  <option key={s.id} value={s.id}>
                    v{s.version_number} · {s.adapter} · {s.sha256.slice(0, 8)} · {s.source}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Right Snapshot (Target)
              <select
                aria-label="Right Snapshot"
                value={rightId ?? ''}
                onChange={(e) => setRightId(Number(e.target.value))}
              >
                {snapshots.map((s) => (
                  <option key={s.id} value={s.id}>
                    v{s.version_number} · {s.adapter} · {s.sha256.slice(0, 8)} · {s.source}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Section Filter
              <select
                aria-label="Section Filter"
                value={section}
                onChange={(e) => setSection(e.target.value)}
              >
                <option value="all">All sections</option>
                {(diff?.available_sections ?? []).map((sec) => (
                  <option key={sec} value={sec}>
                    {sec}
                  </option>
                ))}
              </select>
            </label>
          </div>

          {diff && (
            <>
              <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginBottom: 10, fontSize: '0.88rem' }}>
                <span className="pill" style={{ color: '#4ade80' }}>+{diff.summary.added} added</span>
                <span className="pill" style={{ color: '#f87171' }}>-{diff.summary.removed} removed</span>
                <span className="pill" style={{ color: '#fbbf24' }}>~{diff.summary.modified} modified</span>
                <span className="pill">{diff.summary.unchanged} unchanged</span>
              </div>

              {viewMode === 'parallel' ? (
                <div className="table-scroll" style={{ maxHeight: 360, border: '1px solid rgba(255,255,255,0.12)', borderRadius: 10 }}>
                  <table>
                    <thead>
                      <tr>
                        <th style={{ width: 52 }}>L#</th>
                        <th>Baseline (v{diff.left.version_number})</th>
                        <th style={{ width: 52 }}>R#</th>
                        <th>Target (v{diff.right.version_number})</th>
                      </tr>
                    </thead>
                    <tbody>
                      {diff.parallel.map((row, idx) => {
                        const bg =
                          row.type === 'added'
                            ? 'rgba(34,197,94,0.12)'
                            : row.type === 'removed'
                              ? 'rgba(239,68,68,0.12)'
                              : row.type === 'modified'
                                ? 'rgba(245,158,11,0.12)'
                                : undefined;
                        return (
                          <tr key={idx} style={{ background: bg, fontFamily: 'monospace', fontSize: '0.84rem' }}>
                            <td className="muted">{row.left_line ?? ''}</td>
                            <td style={{ whiteSpace: 'pre-wrap' }}>{row.left ?? ''}</td>
                            <td className="muted">{row.right_line ?? ''}</td>
                            <td style={{ whiteSpace: 'pre-wrap' }}>{row.right ?? ''}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              ) : (
                <pre
                  style={{
                    maxHeight: 360,
                    overflow: 'auto',
                    padding: 12,
                    borderRadius: 10,
                    background: '#09090b',
                    border: '1px solid rgba(255,255,255,0.12)',
                    fontSize: '0.84rem',
                    margin: 0,
                  }}
                >
                  {diff.unified.length > 0 ? diff.unified.join('\n') : 'No differences in selected section.'}
                </pre>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}
