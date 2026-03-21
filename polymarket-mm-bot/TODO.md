# Polymarket MM Bot — TODO

## Completed
- [x] Project structure + pyproject.toml
- [x] Config system (Pydantic + TOML)
- [x] Types, enums, dataclasses
- [x] Thread-safe BotState
- [x] Binance WS feed (price + 1m klines for ATR) — BTC/ETH/SOL
- [x] Polymarket WS feed (orderbook + fills)
- [x] Gamma API client (market discovery)
- [x] Settlement resolution from Gamma API (poll with timeout)
- [x] Auto fee-rate refresh (every 30 quote cycles)
- [x] CLOB client wrapper (py-clob-client) + postOnly via GTX order type
- [x] Order manager (place/cancel/replace + rate limit)
- [x] Signal generation (delta, momentum, book imbalance)
- [x] Volatility regime (ATR-based LOW/MEDIUM/HIGH)
- [x] Pricing engine (Phase A/B/C quotes + inventory skew)
- [x] Core MarketMaker (4-phase loop)
- [x] Multi-asset parallel quoting (asyncio.gather, max_concurrent_markets cap)
- [x] Risk: position sizer (Half-Kelly)
- [x] Risk: inventory manager
- [x] Risk: circuit breaker (auto-pause)
- [x] Fill rate monitoring (warn if < 10%, tracked per quote placement)
- [x] SQLite trade log (orders, settlements, PnL series)
- [x] Rich console logger
- [x] aiohttp REST API (dashboard backend)
- [x] Prometheus /metrics endpoint (all key metrics)
- [x] WebSocket push (real-time metrics)
- [x] React dashboard (single App.jsx, dark terminal aesthetic)
- [x] Telegram + Discord alerts (startup, settlement, circuit breaker, low fill rate)
- [x] main.py (graceful shutdown, signal handlers)
- [x] Dockerfile + docker-compose (bot + Prometheus + Grafana)
- [x] Grafana provisioning (datasource + pre-built dashboard)
- [x] run.sh helper (run/sim/test/backtest/docker/status/cancel-all/pause/resume)
- [x] SystemD service file
- [x] Backtest runner (Binance REST history → full strategy simulation → JSON results)
- [x] Unit tests: pricing, signals, volatility, risk, time_utils (57 tests)
- [x] Integration tests: mock CLOB → full place/cancel/fill flow (13 tests)

## Total: 70 tests passing

## Possible Future Enhancements
- [ ] Web-based backtest UI (upload candles, visualise PnL curve)
- [ ] Cross-asset correlation signals (BTC volatility → ETH spread adjustment)
- [ ] Auto-tune spread via Bayesian optimisation over backtest
- [ ] Grafana alerting rules (native Grafana alerts on drawdown / paused state)
- [ ] Fill-rate anomaly detection (sudden drop = market structure change)
- [ ] MEV / arb protection (detect and avoid toxic flow)
- [ ] Multi-key rotation (spread across wallets for rate-limit headroom)
