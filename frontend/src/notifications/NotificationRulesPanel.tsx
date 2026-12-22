import { useEffect, useState } from 'react';
import { Bell, Plus, RefreshCw, Send, Trash2 } from 'lucide-react';

type ChannelItem = {
  id: number;
  site_id: number | null;
  name: string;
  channel_type: 'telegram' | 'email' | 'webhook';
  enabled: boolean;
  config: Record<string, unknown>;
  has_secrets: boolean;
  last_tested_at: string | null;
  last_error: string | null;
};

type RuleItem = {
  id: number;
  site_id: number | null;
  name: string;
  enabled: boolean;
  device_id: number | null;
  device_group_id: number | null;
  event_types: string[];
  min_severity: 'info' | 'warning' | 'critical';
  conditions: Record<string, unknown>;
  cooldown_seconds: number;
  channel_ids: number[];
};

type DeliveryItem = {
  id: number;
  outbox_id: number;
  channel_id: number;
  attempt_number: number;
  status: string;
  response_code: number | null;
  error_message: string | null;
  attempted_at: string | null;
};

const EVENT_TYPE_OPTIONS = [
  'DEVICE_OFFLINE',
  'DEVICE_ONLINE',
  'IP_CONFLICT',
  'FLAPPING_DETECTED',
  'LINK_DISAPPEARED',
  'LINK_APPEARED',
  'CONFIG_DRIFT',
  'INCIDENT_OPENED',
];

export function NotificationRulesPanel({
  apiKey,
  revision,
  siteId = null,
}: {
  apiKey: string;
  revision: number;
  siteId?: number | null;
}) {
  const [channels, setChannels] = useState<ChannelItem[]>([]);
  const [rules, setRules] = useState<RuleItem[]>([]);
  const [history, setHistory] = useState<DeliveryItem[]>([]);
  const [error, setError] = useState('');
  const [msg, setMsg] = useState('');
  const [localRev, setLocalRev] = useState(0);

  // Channel creation state
  const [showAddCh, setShowAddCh] = useState(false);
  const [chName, setChName] = useState('');
  const [chType, setChType] = useState<'telegram' | 'email' | 'webhook'>('webhook');
  const [chTarget, setChTarget] = useState('');
  const [chSecret, setChSecret] = useState('');

  // Rule builder state
  const [showAddRule, setShowAddRule] = useState(false);
  const [ruleName, setRuleName] = useState('');
  const [ruleSeverity, setRuleSeverity] = useState<'info' | 'warning' | 'critical'>('warning');
  const [ruleEventType, setRuleEventType] = useState('DEVICE_OFFLINE');
  const [ruleCooldown, setRuleCooldown] = useState('300');
  const [ruleChannelId, setRuleChannelId] = useState('');

  useEffect(() => {
    const c = new AbortController();
    const sq = siteId !== null ? `?site_id=${siteId}` : '';
    const hdrs: Record<string, string> = apiKey ? { 'X-API-Key': apiKey } : {};
    Promise.all([
      fetch('/api/notification-engine/channels' + sq, { signal: c.signal, headers: hdrs, cache: 'no-store' }).then((r) => (r.ok ? r.json() : { channels: [] })),
      fetch('/api/notification-engine/rules' + sq, { signal: c.signal, headers: hdrs, cache: 'no-store' }).then((r) => (r.ok ? r.json() : { rules: [] })),
      fetch('/api/notification-engine/delivery-history' + sq, { signal: c.signal, headers: hdrs, cache: 'no-store' }).then((r) => (r.ok ? r.json() : { history: [] })),
    ])
      .then(([chRes, rRes, hRes]) => {
        if (!c.signal.aborted) {
          setChannels(chRes.channels ?? []);
          setRules(rRes.rules ?? []);
          setHistory(hRes.history ?? []);
          setError('');
        }
      })
      .catch((e) => {
        if (!c.signal.aborted) setError(e instanceof Error ? e.message : 'Notification Engine unavailable');
      });
    return () => c.abort();
  }, [apiKey, revision, siteId, localRev]);

  async function createChannel(e: React.FormEvent) {
    e.preventDefault();
    setError('');
    setMsg('');
    const config: Record<string, unknown> = {};
    const secrets: Record<string, unknown> = {};
    if (chType === 'webhook') {
      config.webhook_url = chTarget.trim();
      if (chSecret.trim()) secrets.webhook_secret = chSecret.trim();
    } else if (chType === 'telegram') {
      config.chat_id = chTarget.trim();
      if (chSecret.trim()) secrets.bot_token = chSecret.trim();
    } else {
      config.smtp_host = chTarget.trim();
      config.smtp_port = 587;
      config.from_addr = 'noc@infrapulse.local';
      config.to_addrs = ['ops@infrapulse.local'];
      if (chSecret.trim()) secrets.smtp_password = chSecret.trim();
    }
    const resp = await fetch('/api/notification-engine/channels', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...(apiKey ? { 'X-API-Key': apiKey } : {}) },
      body: JSON.stringify({
        name: chName.trim(),
        channel_type: chType,
        site_id: siteId,
        config,
        secrets,
      }),
    });
    if (!resp.ok) {
      const body = await resp.json().catch(() => ({}));
      setError(body.detail || `Channel create failed (${resp.status})`);
      return;
    }
    setChName('');
    setChTarget('');
    setChSecret('');
    setShowAddCh(false);
    setMsg('Notification channel created.');
    setLocalRev((n) => n + 1);
  }

  async function testChannel(id: number) {
    setError('');
    setMsg('');
    const resp = await fetch(`/api/notification-engine/channels/${id}/test`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...(apiKey ? { 'X-API-Key': apiKey } : {}) },
      body: JSON.stringify({ dry_run: true }),
    });
    if (!resp.ok) {
      setError(`Channel test failed (${resp.status})`);
      return;
    }
    setMsg(`Channel #${id} dry-run test verified.`);
    setLocalRev((n) => n + 1);
  }

  async function createRule(e: React.FormEvent) {
    e.preventDefault();
    setError('');
    setMsg('');
    const cid = Number(ruleChannelId);
    const resp = await fetch('/api/notification-engine/rules', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...(apiKey ? { 'X-API-Key': apiKey } : {}) },
      body: JSON.stringify({
        name: ruleName.trim(),
        site_id: siteId,
        event_types: ruleEventType ? [ruleEventType] : [],
        min_severity: ruleSeverity,
        cooldown_seconds: Number(ruleCooldown) || 300,
        channel_ids: cid > 0 ? [cid] : [],
        conditions: { respect_maintenance: true },
      }),
    });
    if (!resp.ok) {
      const body = await resp.json().catch(() => ({}));
      setError(body.detail || `Rule create failed (${resp.status})`);
      return;
    }
    setRuleName('');
    setShowAddRule(false);
    setMsg('Notification rule created.');
    setLocalRev((n) => n + 1);
  }

  async function deleteRule(id: number) {
    const resp = await fetch(`/api/notification-engine/rules/${id}`, {
      method: 'DELETE',
      headers: apiKey ? { 'X-API-Key': apiKey } : {},
    });
    if (resp.ok) setLocalRev((n) => n + 1);
  }

  return (
    <section className="panel workspace-table" aria-label="Notification Rule Engine">
      <div className="panel-head">
        <div>
          <h2>
            <Bell size={18} /> Notification Rule Engine
          </h2>
          <p>Persistent channels (Telegram, Email SMTP, HMAC Webhook), deduplication, cooldowns, and delivery history.</p>
        </div>
        <div className="actions">
          <button type="button" onClick={() => setShowAddCh((v) => !v)}>
            <Plus size={15} /> {showAddCh ? 'Close channel' : 'Add channel'}
          </button>
          <button type="button" onClick={() => setShowAddRule((v) => !v)}>
            <Plus size={15} /> {showAddRule ? 'Close rule' : 'Add rule'}
          </button>
          <button type="button" onClick={() => setLocalRev((n) => n + 1)}>
            <RefreshCw size={15} /> Refresh
          </button>
        </div>
      </div>

      {error && <p role="alert" className="notice">{error}</p>}
      {msg && <p role="status" className="auth-success">{msg}</p>}

      {showAddCh && (
        <form className="monitoring-form-grid" onSubmit={(e) => void createChannel(e)}>
          <h3>Create Notification Channel</h3>
          <div className="monitoring-fields-grid">
            <label>
              Channel name
              <input required placeholder="NOC Webhook" value={chName} onChange={(e) => setChName(e.target.value)} />
            </label>
            <label>
              Type
              <select aria-label="Channel type" value={chType} onChange={(e) => setChType(e.target.value as 'telegram' | 'email' | 'webhook')}>
                <option value="webhook">Webhook (HTTPS + HMAC)</option>
                <option value="telegram">Telegram</option>
                <option value="email">Email (SMTP)</option>
              </select>
            </label>
            <label>
              {chType === 'webhook' ? 'Webhook URL' : chType === 'telegram' ? 'Chat ID' : 'SMTP Host'}
              <input required placeholder={chType === 'webhook' ? 'https://hooks.example.invalid/alert' : chType === 'telegram' ? '-100123456' : 'smtp.example.invalid'} value={chTarget} onChange={(e) => setChTarget(e.target.value)} />
            </label>
            <label>
              Secret / Token / Password (write-only)
              <input type="password" value={chSecret} onChange={(e) => setChSecret(e.target.value)} />
            </label>
          </div>
          <div className="actions" style={{ marginTop: 12 }}>
            <button type="submit">Save channel</button>
          </div>
        </form>
      )}

      {showAddRule && (
        <form className="monitoring-form-grid" onSubmit={(e) => void createRule(e)}>
          <h3>Rule Builder</h3>
          <div className="monitoring-fields-grid">
            <label>
              Rule name
              <input required placeholder="Critical Outages" value={ruleName} onChange={(e) => setRuleName(e.target.value)} />
            </label>
            <label>
              Event type
              <select aria-label="Rule event type" value={ruleEventType} onChange={(e) => setRuleEventType(e.target.value)}>
                <option value="">All events</option>
                {EVENT_TYPE_OPTIONS.map((ev) => (
                  <option key={ev} value={ev}>{ev}</option>
                ))}
              </select>
            </label>
            <label>
              Min severity
              <select aria-label="Rule min severity" value={ruleSeverity} onChange={(e) => setRuleSeverity(e.target.value as 'info' | 'warning' | 'critical')}>
                <option value="info">Info</option>
                <option value="warning">Warning</option>
                <option value="critical">Critical</option>
              </select>
            </label>
            <label>
              Cooldown (seconds)
              <input type="number" min={0} max={86400} value={ruleCooldown} onChange={(e) => setRuleCooldown(e.target.value)} />
            </label>
            <label>
              Target channel
              <select aria-label="Rule target channel" value={ruleChannelId} onChange={(e) => setRuleChannelId(e.target.value)}>
                <option value="">Select channel</option>
                {channels.map((c) => (
                  <option key={c.id} value={c.id}>{c.name} ({c.channel_type})</option>
                ))}
              </select>
            </label>
          </div>
          <div className="actions" style={{ marginTop: 12 }}>
            <button type="submit">Create rule</button>
          </div>
        </form>
      )}

      <div className="table-scroll" style={{ marginTop: 14 }}>
        <table className="data-table">
          <thead>
            <tr>
              <th>Channel</th>
              <th>Type</th>
              <th>Status</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {channels.length === 0 ? (
              <tr><td colSpan={4} className="muted">No persistent channels configured.</td></tr>
            ) : (
              channels.map((c) => (
                <tr key={c.id}>
                  <td>{c.name}</td>
                  <td>{c.channel_type}</td>
                  <td><span className={`status-pill ${c.enabled ? 'online' : 'offline'}`}>{c.enabled ? 'Enabled' : 'Disabled'}</span></td>
                  <td>
                    <button type="button" className="btn-compact" onClick={() => void testChannel(c.id)}>
                      <Send size={13} /> Test
                    </button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      <div className="table-scroll" style={{ marginTop: 14 }}>
        <table className="data-table">
          <thead>
            <tr>
              <th>Rule</th>
              <th>Min Severity</th>
              <th>Events</th>
              <th>Cooldown</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {rules.length === 0 ? (
              <tr><td colSpan={5} className="muted">No notification rules configured.</td></tr>
            ) : (
              rules.map((r) => (
                <tr key={r.id}>
                  <td>{r.name}</td>
                  <td>{r.min_severity}</td>
                  <td>{r.event_types.length ? r.event_types.join(', ') : 'All'}</td>
                  <td>{r.cooldown_seconds}s</td>
                  <td>
                    <button type="button" className="btn-compact" onClick={() => void deleteRule(r.id)} aria-label={`Delete rule ${r.name}`}>
                      <Trash2 size={13} />
                    </button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {history.length > 0 && (
        <p className="muted" style={{ marginTop: 10 }}>
          Recent delivery attempts: {history.length} (latest status: {history[0].status})
        </p>
      )}
    </section>
  );
}
