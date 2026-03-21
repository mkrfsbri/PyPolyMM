#!/usr/bin/env bash
# Helper script for common bot operations

set -euo pipefail

CMD="${1:-help}"

case "$CMD" in
  run)
    echo "▶ Starting Polymarket MM Bot..."
    python -m bot.main
    ;;

  sim)
    echo "▶ Starting in SIMULATION mode..."
    SIMULATION_ENABLED=true python -m bot.main
    ;;

  install)
    echo "▶ Installing dependencies..."
    pip install -r requirements.txt
    ;;

  test)
    echo "▶ Running tests..."
    pytest tests/ -v
    ;;

  backtest)
    echo "▶ Running backtest (7 days, BTC, 5m)..."
    python -m bot.backtest "${@:2}"
    ;;

  docker-build)
    echo "▶ Building Docker image..."
    docker build -t polymarket-mm-bot .
    ;;

  docker-run)
    echo "▶ Starting with Docker Compose..."
    docker compose up -d
    ;;

  docker-logs)
    docker compose logs -f bot
    ;;

  docker-stop)
    docker compose down
    ;;

  status)
    echo "▶ Bot status:"
    curl -s http://localhost:8080/api/metrics | python -m json.tool 2>/dev/null || echo "Bot not running"
    ;;

  cancel-all)
    echo "▶ Cancelling all orders..."
    curl -s -X POST http://localhost:8080/api/cancel-all | python -m json.tool
    ;;

  pause)
    curl -s -X POST http://localhost:8080/api/pause | python -m json.tool
    ;;

  resume)
    curl -s -X POST http://localhost:8080/api/resume | python -m json.tool
    ;;

  help|*)
    echo ""
    echo "Polymarket MM Bot — run.sh"
    echo ""
    echo "Usage: ./run.sh <command>"
    echo ""
    echo "Commands:"
    echo "  run          Start the bot"
    echo "  sim          Start in simulation mode (no real orders)"
    echo "  install      Install Python dependencies"
    echo "  test         Run unit tests"
    echo "  docker-build Build Docker image"
    echo "  docker-run   Start with Docker Compose"
    echo "  docker-logs  Tail Docker logs"
    echo "  docker-stop  Stop Docker Compose"
    echo "  status       Show current bot metrics"
    echo "  cancel-all   Emergency cancel all orders"
    echo "  pause        Pause trading"
    echo "  resume       Resume trading"
    echo ""
    ;;
esac
