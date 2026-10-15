#!/usr/bin/env bash
# Run scripts/cli_research.py inside the bot pod: DATABASE_URL and GPTR_WS_URL come from the pod's own env,
# so no secret is read on the host and runs are written to the cluster database.
# Usage: scripts/run_in_bot_pod.sh "<topic>" --profile systems --tone Analytical --mode research_report
set -euo pipefail

NS="${NS:-researchlab}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
POD="$(kubectl -n "$NS" get pod -l app.kubernetes.io/component=telegram-bot -o jsonpath='{.items[0].metadata.name}')"

kubectl -n "$NS" cp -c telegram-bot "$ROOT/scripts/cli_research.py" "$POD:/tmp/cli_research.py"
exec kubectl -n "$NS" exec -c telegram-bot "$POD" -- env PYTHONPATH=/app python /tmp/cli_research.py "$@"
