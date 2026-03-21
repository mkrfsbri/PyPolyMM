/**
 * Polymarket MM Bot — React Monitoring Dashboard
 * Single-file component. Uses React + Tailwind CDN + Recharts CDN.
 *
 * Usage:
 *   Open dashboard/index.html in a browser while the bot is running.
 *   API server must be running on localhost:8080 (configure below).
 */

const API_BASE = "http://localhost:8080";
const WS_URL = "ws://localhost:8080/ws";
const POLL_INTERVAL_MS = 2000;

// ─────────────────────────────────────────────────────────────────────────────
// Helpers
// ─────────────────────────────────────────────────────────────────────────────

function fmt(n, decimals = 2) {
  if (n == null) return "—";
  return Number(n).toFixed(decimals);
}

function fmtPnl(n) {
  if (n == null) return "—";
  const v = Number(n);
  return (v >= 0 ? "+" : "") + v.toFixed(2);
}

function fmtPct(n) {
  if (n == null) return "—";
  return (Number(n) * 100).toFixed(1) + "%";
}

function fmtUptime(secs) {
  if (!secs) return "0s";
  const h = Math.floor(secs / 3600);
  const m = Math.floor((secs % 3600) / 60);
  const s = Math.floor(secs % 60);
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m}m ${s}s`;
  return `${s}s`;
}

function pnlColor(n) {
  return Number(n) >= 0 ? "text-emerald-400" : "text-red-400";
}

function phaseColor(phase) {
  return {
    PHASE_A: "bg-blue-500",
    PHASE_B: "bg-yellow-500",
    PHASE_C: "bg-orange-500",
    PHASE_D: "bg-red-600",
    IDLE: "bg-slate-500",
  }[phase] || "bg-slate-500";
}

function regimeBadge(regime) {
  return {
    LOW: "bg-emerald-700 text-emerald-200",
    MEDIUM: "bg-yellow-700 text-yellow-200",
    HIGH: "bg-red-700 text-red-200",
  }[regime] || "bg-slate-700 text-slate-200";
}

// ─────────────────────────────────────────────────────────────────────────────
// Hook: fetch metrics via REST + WS
// ─────────────────────────────────────────────────────────────────────────────

function useMetrics() {
  const [metrics, setMetrics] = React.useState(null);
  const [wsStatus, setWsStatus] = React.useState("disconnected");
  const wsRef = React.useRef(null);

  // Polling fallback
  React.useEffect(() => {
    const poll = async () => {
      try {
        const r = await fetch(`${API_BASE}/api/metrics`);
        if (r.ok) setMetrics(await r.json());
      } catch (_) {}
    };
    poll();
    const id = setInterval(poll, POLL_INTERVAL_MS);
    return () => clearInterval(id);
  }, []);

  // WebSocket primary
  React.useEffect(() => {
    let reconnectTimeout;
    function connect() {
      try {
        const ws = new WebSocket(WS_URL);
        wsRef.current = ws;
        ws.onopen = () => setWsStatus("connected");
        ws.onclose = () => {
          setWsStatus("disconnected");
          reconnectTimeout = setTimeout(connect, 3000);
        };
        ws.onerror = () => setWsStatus("error");
        ws.onmessage = (e) => {
          try {
            const msg = JSON.parse(
              e.data instanceof Blob ? "" : e.data
            );
            if (msg.type === "metrics") setMetrics(msg.data);
          } catch (_) {}
        };
        // Handle binary (orjson bytes)
        ws.binaryType = "arraybuffer";
        ws.onmessage = (e) => {
          try {
            let raw = e.data;
            if (raw instanceof ArrayBuffer) {
              raw = new TextDecoder().decode(raw);
            }
            const msg = JSON.parse(raw);
            if (msg.type === "metrics") setMetrics(msg.data);
          } catch (_) {}
        };
      } catch (_) {
        setWsStatus("error");
        reconnectTimeout = setTimeout(connect, 3000);
      }
    }
    connect();
    return () => {
      clearTimeout(reconnectTimeout);
      wsRef.current?.close();
    };
  }, []);

  return { metrics, wsStatus };
}

function useApiData(path, intervalMs = 5000) {
  const [data, setData] = React.useState(null);
  React.useEffect(() => {
    const load = async () => {
      try {
        const r = await fetch(`${API_BASE}${path}`);
        if (r.ok) setData(await r.json());
      } catch (_) {}
    };
    load();
    const id = setInterval(load, intervalMs);
    return () => clearInterval(id);
  }, [path, intervalMs]);
  return data;
}

// ─────────────────────────────────────────────────────────────────────────────
// UI Components
// ─────────────────────────────────────────────────────────────────────────────

function Card({ title, children, className = "" }) {
  return (
    <div className={`bg-[#111827] border border-[#1e293b] rounded-xl p-4 ${className}`}>
      {title && (
        <h3 className="text-xs font-semibold text-[#64748b] uppercase tracking-widest mb-3">
          {title}
        </h3>
      )}
      {children}
    </div>
  );
}

function Badge({ label, className = "" }) {
  return (
    <span className={`inline-block px-2 py-0.5 rounded text-xs font-mono font-semibold ${className}`}>
      {label}
    </span>
  );
}

function StatusDot({ connected, label }) {
  return (
    <div className="flex items-center gap-1.5">
      <span
        className={`w-2 h-2 rounded-full ${connected ? "bg-emerald-400" : "bg-red-500"}`}
      />
      <span className="text-xs text-[#64748b] font-mono">{label}</span>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Header
// ─────────────────────────────────────────────────────────────────────────────

function Header({ metrics, wsStatus, onPause, onResume }) {
  const isPaused = metrics?.is_paused;
  return (
    <div className="flex items-center justify-between px-6 py-3 bg-[#0d1321] border-b border-[#1e293b]">
      <div className="flex items-center gap-4">
        <div>
          <span className="text-[#3b82f6] font-bold text-lg tracking-tight font-mono">
            ⬡ POLYMARKET MM
          </span>
          <span className="text-[#64748b] text-xs ml-2 font-mono">v1.0.0</span>
        </div>
        <div className="flex gap-3">
          <StatusDot connected={wsStatus === "connected"} label="WS" />
          <StatusDot connected={!!metrics?.btc_price} label="Binance" />
          <StatusDot connected={!!metrics?.active_orders} label="CLOB" />
        </div>
      </div>
      <div className="flex items-center gap-4">
        <span className="text-[#64748b] text-xs font-mono">
          Uptime: {fmtUptime(metrics?.uptime_secs)}
        </span>
        {isPaused ? (
          <button
            onClick={onResume}
            className="px-3 py-1.5 bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-mono rounded-lg transition"
          >
            ▶ RESUME
          </button>
        ) : (
          <button
            onClick={onPause}
            className="px-3 py-1.5 bg-yellow-600 hover:bg-yellow-500 text-white text-xs font-mono rounded-lg transition"
          >
            ⏸ PAUSE
          </button>
        )}
      </div>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// PnL Card
// ─────────────────────────────────────────────────────────────────────────────

function PnlCard({ metrics }) {
  return (
    <Card title="P&L">
      <div className="flex justify-between items-start">
        <div>
          <div className="text-3xl font-bold font-mono tracking-tight">
            <span className={pnlColor(metrics?.daily_pnl)}>
              {fmtPnl(metrics?.daily_pnl)} USDC
            </span>
          </div>
          <div className="text-xs text-[#64748b] mt-0.5">Today</div>
        </div>
        <div className="text-right">
          <div className={`text-lg font-mono font-semibold ${pnlColor(metrics?.total_pnl)}`}>
            {fmtPnl(metrics?.total_pnl)}
          </div>
          <div className="text-xs text-[#64748b]">All-time</div>
        </div>
      </div>
      <div className="mt-3 flex gap-4">
        <div>
          <div className="text-emerald-400 font-mono text-sm">+{fmt(metrics?.rebate_est)} USDC</div>
          <div className="text-xs text-[#64748b]">Rebate est.</div>
        </div>
        <div>
          <div className="text-[#e2e8f0] font-mono text-sm">{fmtPct(metrics?.win_rate)}</div>
          <div className="text-xs text-[#64748b]">Win rate</div>
        </div>
        <div>
          <div className="text-[#e2e8f0] font-mono text-sm">{metrics?.fills_today ?? 0}</div>
          <div className="text-xs text-[#64748b]">Fills today</div>
        </div>
      </div>
    </Card>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// BTC Price Card
// ─────────────────────────────────────────────────────────────────────────────

function BtcCard({ metrics }) {
  const delta = metrics?.delta_pct ?? 0;
  return (
    <Card title="BTC Price">
      <div className="text-2xl font-bold font-mono text-[#e2e8f0]">
        ${fmt(metrics?.btc_price, 0)}
      </div>
      <div className="flex gap-4 mt-2">
        <div>
          <div className={`font-mono text-sm ${delta >= 0 ? "text-emerald-400" : "text-red-400"}`}>
            {delta >= 0 ? "▲" : "▼"} {Math.abs(delta).toFixed(2)}%
          </div>
          <div className="text-xs text-[#64748b]">Window Δ</div>
        </div>
        <div>
          <div className="font-mono text-sm text-[#64748b]">
            ${fmt(metrics?.btc_price ? metrics.btc_price / (1 + delta / 100) : 0, 0)}
          </div>
          <div className="text-xs text-[#64748b]">Open</div>
        </div>
      </div>
    </Card>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Market Status
// ─────────────────────────────────────────────────────────────────────────────

function MarketStatus({ metrics }) {
  const phase = metrics?.current_phase || "IDLE";
  const regime = metrics?.vol_regime || "MEDIUM";
  return (
    <Card title="Market Status">
      <div className="flex items-center gap-2 mb-2">
        <Badge label={phase} className={`${phaseColor(phase)} text-white`} />
        <Badge label={regime} className={regimeBadge(regime)} />
      </div>
      <div className="grid grid-cols-2 gap-x-4 text-xs font-mono">
        <div className="text-[#64748b]">Phase</div>
        <div className="text-[#e2e8f0]">{phase}</div>
        <div className="text-[#64748b]">Vol Regime</div>
        <div className="text-[#e2e8f0]">{regime}</div>
        <div className="text-[#64748b]">Active Orders</div>
        <div className="text-[#e2e8f0]">{metrics?.active_orders ?? 0}</div>
      </div>
    </Card>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Inventory Panel
// ─────────────────────────────────────────────────────────────────────────────

function InventoryPanel({ metrics }) {
  const up = metrics?.inv_up ?? 0;
  const down = metrics?.inv_down ?? 0;
  const total = up + down;
  const upPct = total > 0 ? (up / total) * 100 : 50;
  const ratio = metrics?.ratio ?? 0.5;

  return (
    <Card title="Inventory">
      <div className="flex justify-between font-mono text-sm mb-2">
        <div>
          <span className="text-emerald-400">▲ UP</span>
          <span className="text-[#e2e8f0] ml-2">{fmt(up, 1)} shares</span>
        </div>
        <div>
          <span className="text-red-400">▼ DOWN</span>
          <span className="text-[#e2e8f0] ml-2">{fmt(down, 1)} shares</span>
        </div>
      </div>
      {/* Ratio bar */}
      <div className="w-full h-2.5 bg-[#1e293b] rounded-full overflow-hidden">
        <div
          className="h-full bg-gradient-to-r from-emerald-500 to-red-500 rounded-full transition-all"
          style={{ width: `${upPct}%` }}
        />
      </div>
      <div className="flex justify-between text-xs text-[#64748b] mt-1 font-mono">
        <span>UP {upPct.toFixed(0)}%</span>
        <span>Ratio {(ratio * 100).toFixed(0)}:{((1 - ratio) * 100).toFixed(0)}</span>
        <span>DOWN {(100 - upPct).toFixed(0)}%</span>
      </div>
    </Card>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Risk Panel
// ─────────────────────────────────────────────────────────────────────────────

function RiskPanel({ metrics }) {
  const losses = metrics?.consecutive_losses ?? 0;
  const paused = metrics?.is_paused;

  return (
    <Card title="Risk">
      <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs font-mono">
        <div className="text-[#64748b]">Status</div>
        <div>
          <Badge
            label={paused ? "PAUSED" : "ACTIVE"}
            className={paused ? "bg-red-700 text-red-200" : "bg-emerald-700 text-emerald-200"}
          />
        </div>
        <div className="text-[#64748b]">Consec. Losses</div>
        <div className={losses >= 3 ? "text-red-400" : "text-[#e2e8f0]"}>{losses}</div>
        <div className="text-[#64748b]">USDC Balance</div>
        <div className="text-[#e2e8f0]">${fmt(metrics?.usdc_balance)}</div>
      </div>
    </Card>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// PnL Chart
// ─────────────────────────────────────────────────────────────────────────────

function PnlChart() {
  const raw = useApiData("/api/pnl?days=7", 10000);
  const data = React.useMemo(() => {
    if (!raw) return [];
    return raw.map((d) => ({
      t: new Date(d.timestamp * 1000).toLocaleTimeString(),
      pnl: Number(d.cumulative_pnl).toFixed(4),
    }));
  }, [raw]);

  if (!window.Recharts) {
    return (
      <Card title="Cumulative PnL" className="col-span-2">
        <div className="text-[#64748b] text-xs font-mono text-center py-6">
          Recharts not loaded. Add CDN script.
        </div>
      </Card>
    );
  }

  const { LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, ReferenceLine } =
    window.Recharts;

  return (
    <Card title="Cumulative PnL" className="col-span-2">
      {data.length === 0 ? (
        <div className="text-[#64748b] text-xs font-mono text-center py-8">
          No PnL data yet...
        </div>
      ) : (
        <ResponsiveContainer width="100%" height={160}>
          <LineChart data={data} margin={{ top: 4, right: 8, bottom: 4, left: 8 }}>
            <XAxis dataKey="t" tick={{ fill: "#64748b", fontSize: 10 }} tickLine={false} />
            <YAxis tick={{ fill: "#64748b", fontSize: 10 }} tickLine={false} axisLine={false} />
            <Tooltip
              contentStyle={{
                background: "#111827",
                border: "1px solid #1e293b",
                borderRadius: 6,
                color: "#e2e8f0",
                fontSize: 11,
                fontFamily: "monospace",
              }}
            />
            <ReferenceLine y={0} stroke="#1e293b" strokeDasharray="3 3" />
            <Line
              type="monotone"
              dataKey="pnl"
              stroke="#3b82f6"
              strokeWidth={1.5}
              dot={false}
              isAnimationActive={false}
            />
          </LineChart>
        </ResponsiveContainer>
      )}
    </Card>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Active Orders Table
// ─────────────────────────────────────────────────────────────────────────────

function OrdersTable() {
  const orders = useApiData("/api/orders", 2000) || [];

  return (
    <Card title="Active Orders">
      <div className="overflow-auto max-h-40">
        <table className="w-full text-xs font-mono">
          <thead>
            <tr className="text-[#64748b] border-b border-[#1e293b]">
              <th className="text-left pb-1">Outcome</th>
              <th className="text-left pb-1">Side</th>
              <th className="text-right pb-1">Price</th>
              <th className="text-right pb-1">Size</th>
              <th className="text-right pb-1">Age</th>
            </tr>
          </thead>
          <tbody>
            {orders.length === 0 ? (
              <tr>
                <td colSpan={5} className="text-center text-[#64748b] py-3">
                  No active orders
                </td>
              </tr>
            ) : (
              orders.map((o, i) => (
                <tr key={i} className="border-b border-[#1e293b]/50">
                  <td className={o.outcome === "UP" ? "text-emerald-400" : "text-red-400"}>
                    {o.outcome}
                  </td>
                  <td className="text-[#e2e8f0]">{o.side}</td>
                  <td className="text-right text-[#e2e8f0]">{fmt(o.price, 4)}</td>
                  <td className="text-right text-[#e2e8f0]">{o.size}</td>
                  <td className="text-right text-[#64748b]">{Math.floor(o.age_secs)}s</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Recent Trades Table
// ─────────────────────────────────────────────────────────────────────────────

function TradesTable() {
  const trades = useApiData("/api/trades?limit=20", 5000) || [];

  return (
    <Card title="Recent Trades" className="col-span-2">
      <div className="overflow-auto max-h-48">
        <table className="w-full text-xs font-mono">
          <thead>
            <tr className="text-[#64748b] border-b border-[#1e293b]">
              <th className="text-left pb-1">Time</th>
              <th className="text-left pb-1">Market</th>
              <th className="text-left pb-1">Outcome</th>
              <th className="text-left pb-1">Side</th>
              <th className="text-right pb-1">Price</th>
              <th className="text-right pb-1">Size</th>
              <th className="text-right pb-1">Status</th>
            </tr>
          </thead>
          <tbody>
            {trades.length === 0 ? (
              <tr>
                <td colSpan={7} className="text-center text-[#64748b] py-3">
                  No trades yet
                </td>
              </tr>
            ) : (
              trades.map((t, i) => (
                <tr key={i} className="border-b border-[#1e293b]/50 hover:bg-[#1e293b]/30">
                  <td className="text-[#64748b]">
                    {new Date(t.timestamp * 1000).toLocaleTimeString()}
                  </td>
                  <td className="text-[#64748b] truncate max-w-[80px]">{t.market_slug}</td>
                  <td className={t.outcome === "UP" ? "text-emerald-400" : "text-red-400"}>
                    {t.outcome}
                  </td>
                  <td className="text-[#e2e8f0]">{t.side}</td>
                  <td className="text-right text-[#e2e8f0]">{fmt(t.price, 4)}</td>
                  <td className="text-right text-[#e2e8f0]">{fmt(t.size, 1)}</td>
                  <td className="text-right">
                    <Badge
                      label={t.status}
                      className={
                        t.status === "filled"
                          ? "bg-emerald-900 text-emerald-300"
                          : "bg-slate-700 text-slate-300"
                      }
                    />
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Settlements Table
// ─────────────────────────────────────────────────────────────────────────────

function SettlementsTable() {
  const settlements = useApiData("/api/settlements?limit=10", 10000) || [];

  return (
    <Card title="Settlements">
      <div className="overflow-auto max-h-40">
        <table className="w-full text-xs font-mono">
          <thead>
            <tr className="text-[#64748b] border-b border-[#1e293b]">
              <th className="text-left pb-1">Time</th>
              <th className="text-left pb-1">Winner</th>
              <th className="text-right pb-1">Inv UP</th>
              <th className="text-right pb-1">Inv DOWN</th>
              <th className="text-right pb-1">PnL</th>
            </tr>
          </thead>
          <tbody>
            {settlements.length === 0 ? (
              <tr>
                <td colSpan={5} className="text-center text-[#64748b] py-3">
                  No settlements yet
                </td>
              </tr>
            ) : (
              settlements.map((s, i) => (
                <tr key={i} className="border-b border-[#1e293b]/50">
                  <td className="text-[#64748b]">
                    {new Date(s.timestamp * 1000).toLocaleTimeString()}
                  </td>
                  <td className={s.winning_outcome === "UP" ? "text-emerald-400" : "text-red-400"}>
                    {s.winning_outcome}
                  </td>
                  <td className="text-right text-[#e2e8f0]">{fmt(s.inv_up, 1)}</td>
                  <td className="text-right text-[#e2e8f0]">{fmt(s.inv_down, 1)}</td>
                  <td className={`text-right ${pnlColor(s.pnl)}`}>{fmtPnl(s.pnl)}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Main App
// ─────────────────────────────────────────────────────────────────────────────

function App() {
  const { metrics, wsStatus } = useMetrics();

  const handlePause = async () => {
    await fetch(`${API_BASE}/api/pause`, { method: "POST" });
  };

  const handleResume = async () => {
    await fetch(`${API_BASE}/api/resume`, { method: "POST" });
  };

  return (
    <div
      className="min-h-screen bg-[#0a0e17] text-[#e2e8f0]"
      style={{ fontFamily: "'JetBrains Mono', 'Space Grotesk', monospace" }}
    >
      <Header
        metrics={metrics}
        wsStatus={wsStatus}
        onPause={handlePause}
        onResume={handleResume}
      />

      <div className="p-4 grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
        {/* Row 1 */}
        <PnlCard metrics={metrics} />
        <BtcCard metrics={metrics} />
        <MarketStatus metrics={metrics} />

        {/* Row 2 */}
        <InventoryPanel metrics={metrics} />
        <RiskPanel metrics={metrics} />
        <OrdersTable />

        {/* Row 3 — wide */}
        <PnlChart />

        {/* Row 4 — wide */}
        <TradesTable />

        {/* Row 5 */}
        <SettlementsTable />
      </div>

      <div className="text-center text-[#1e293b] text-xs font-mono pb-4">
        WS: {wsStatus} · {new Date().toLocaleTimeString()}
      </div>
    </div>
  );
}

// Mount
const root = ReactDOM.createRoot(document.getElementById("root"));
root.render(React.createElement(App));
