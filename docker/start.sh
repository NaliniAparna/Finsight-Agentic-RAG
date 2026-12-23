#!/bin/sh
# Start the FinSight API, the web app, or both (FINSIGHT_MODE = api | ui | all).
set -e
API_PORT="${API_PORT:-8000}"
UI_PORT="${PORT:-8501}"

start_api() {
  exec uvicorn finsight.api.main:app --host 0.0.0.0 --port "$API_PORT"
}

start_ui() {
  exec streamlit run src/finsight/ui/streamlit_app.py \
    --server.port "$UI_PORT" --server.address 0.0.0.0 --server.headless true \
    --browser.gatherUsageStats false
}

case "${FINSIGHT_MODE:-all}" in
  api) start_api ;;
  ui) start_ui ;;
  all)
    # The API starts in the background; the web app shows "not reachable" until it is ready (a minute or two).
    uvicorn finsight.api.main:app --host 127.0.0.1 --port "$API_PORT" &
    export FINSIGHT_API_URL="http://127.0.0.1:$API_PORT"
    start_ui ;;
  *) echo "FINSIGHT_MODE must be api, ui or all" >&2; exit 1 ;;
esac
