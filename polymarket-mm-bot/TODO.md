# Polymarket MM Bot — TODO

## Ready to Deploy
- [x] Project structure + pyproject.toml
- [x] Config system (Pydantic + TOML)
- [x] Types, enums, dataclasses
- [x] Thread-safe BotState
- [x] Binance WS feed (price + 1m klines for ATR)
- [x] Polymarket WS feed (orderbook + fills)
- [x] Gamma API client (market discovery)
- [x] CLOB client wrapper (py-clob-client)
- [x] Order manager (place/cancel/replace + rate limit)
- [x] Signal generation (delta, momentum, book imbalance)
- [x] Volatility regime (ATR-based LOW/MEDIUM/HIGH)
- [x] Pricing engine (Phase A/B/C quotes + inventory skew)
- [x] Core MarketMaker (4-phase loop)
- [x] Risk: position sizer (Half-Kelly)
- [x] Risk: inventory manager
- [x] Risk: circuit breaker (auto-pause)
- [x] SQLite trade log (orders, settlements, PnL series)
- [x] Rich console logger
- [x] aiohttp REST API (dashboard backend)
- [x] WebSocket push (real-time metrics)
- [x] React dashboard (single App.jsx)
- [x] main.py (graceful shutdown, signal handlers)
- [x] Dockerfile + docker-compose
- [x] run.sh helper
- [x] SystemD service file
- [x] Unit tests (pricing, signals, volatility, risk, time_utils)

## Remaining / Nice-to-Have
- [ ] Settlement resolution from Gamma API (currently skipped)
- [ ] ETH / SOL price feeds (only BTC wired currently)
- [ ] Multi-asset parallel quoting (groundwork done, needs testing)
- [ ] Backtest runner (replay historical Binance candles)
- [ ] Grafana dashboard integration
- [ ] Telegram / Discord alerts for critical events
- [ ] Order fill rate monitoring (alert if < 10%)
- [ ] Auto fee-rate refresh (currently static from market discovery)
- [ ] py-clob-client postOnly flag support (verify SDK behavior)
- [ ] Integration tests (mock CLOB client + full trade flow)
