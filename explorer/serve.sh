#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
# Run the GesetzGraph Explorer as a background service on this server (see README.md).
#
#   bundesrecht-kg/explorer/serve.sh start      start it (detached; survives closing the terminal)
#   bundesrecht-kg/explorer/serve.sh stop       stop it
#   bundesrecht-kg/explorer/serve.sh restart    stop + start (e.g. after a new build of the graph)
#   bundesrecht-kg/explorer/serve.sh status     running or not, and the addresses
#   bundesrecht-kg/explorer/serve.sh run        run in the foreground (Ctrl-C stops it)
#
# Settings (environment variables):
#   EXPLORER_HOST      default 0.0.0.0 (reachable from other machines); 127.0.0.1 = this server only
#   EXPLORER_PORT      default 8050
#   EXPLORER_DATA      default bundesrecht-kg/data/kg (codes_graph.pkl + citation_spans.jsonl)
#   EXPLORER_PASSWORD  if set, the browser asks for it (any user name)
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"            # bundesrecht-kg/explorer/
if [ -f "$HERE/../../env.sh" ]; then source "$HERE/../../env.sh"; fi   # optional local setup: venv + caches, sets BGKG_DATA
BGKG_DATA="${BGKG_DATA:-$HERE/../data}"
HOST="${EXPLORER_HOST:-0.0.0.0}"
PORT="${EXPLORER_PORT:-8050}"
DATA_DIR="${EXPLORER_DATA:-$BGKG_DATA/kg}"
LOGS="$BGKG_DATA/logs"
PID_FILE="$LOGS/explorer.pid"
LOG_FILE="$LOGS/explorer.log"
mkdir -p "$LOGS"

running() { [[ -f "$PID_FILE" ]] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; }

addresses() {
  echo "  http://127.0.0.1:$PORT   (on this server, or through port forwarding)"
  if [[ "$HOST" == "0.0.0.0" ]]; then
    for ip in $(hostname -I); do [[ "$ip" == *:* ]] || echo "  http://$ip:$PORT"; done
    echo "  http://$(hostname):$PORT   (where the server's name is known)"
  fi
}

case "${1:-status}" in
  start)
    if running; then echo "already running (pid $(cat "$PID_FILE"))"; addresses; exit 0; fi
    nohup setsid python "$HERE/server.py" --data "$DATA_DIR" --host "$HOST" --port "$PORT" >> "$LOG_FILE" 2>&1 &
    echo $! > "$PID_FILE"
    echo -n "starting (pid $!), loading the graph "
    for _ in $(seq 60); do                                         # wait until it answers (loading takes ~10 s)
      if curl -s -o /dev/null "http://127.0.0.1:$PORT/" ${EXPLORER_PASSWORD:+-u "x:$EXPLORER_PASSWORD"}; then
        echo; echo "GesetzGraph Explorer is running:"; addresses; echo "log: $LOG_FILE"; exit 0
      fi
      running || { echo; echo "it stopped; last lines of $LOG_FILE:"; tail -5 "$LOG_FILE"; exit 1; }
      echo -n "."; sleep 1
    done
    echo; echo "not answering after 60 s; see $LOG_FILE"; exit 1 ;;
  stop)
    if running; then kill "$(cat "$PID_FILE")" && rm -f "$PID_FILE" && echo "stopped"; else echo "not running"; rm -f "$PID_FILE"; fi ;;
  restart)
    "$0" stop; sleep 1; "$0" start ;;
  status)
    if running; then echo "running (pid $(cat "$PID_FILE")):"; addresses; else echo "not running"; fi ;;
  run)
    exec python "$HERE/server.py" --data "$DATA_DIR" --host "$HOST" --port "$PORT" ;;
  *)
    echo "usage: $0 start|stop|restart|status|run"; exit 2 ;;
esac
