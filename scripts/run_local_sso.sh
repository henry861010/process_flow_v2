#!/usr/bin/env bash
set -eu

cd "$(dirname "${BASH_SOURCE[0]}")/.."

api_port=${PROCESS_FLOW_SSO_DEV_API_PORT:-8000}
viewer_port=${PROCESS_FLOW_SSO_DEV_VIEWER_PORT:-3000}
mock_port=${PROCESS_FLOW_SSO_DEV_MOCK_PORT:-9000}
api_origin=http://localhost:$api_port
viewer_origin=http://localhost:$viewer_port
mock_issuer=http://127.0.0.1:$mock_port

case ${1:-} in
    mock)
        accounts_db=${PROCESS_FLOW_SSO_DEV_ACCOUNTS_DB:-.data/mock-oidc-accounts.sqlite3}
        exec venv/bin/python scripts/mock_oidc_server.py --port "$mock_port" \
            --redirect-uri "$api_origin/api/auth/callback" --accounts-db "$accounts_db"
        ;;
    api)
        export PROCESS_FLOW_API_DB_PATH="${PROCESS_FLOW_API_DB_PATH:-.data/process-flow-auth-dev.sqlite3}"
        export PROCESS_FLOW_AUTH_MODE=oidc-dev PROCESS_FLOW_AUTH_FLOW=session PROCESS_FLOW_AUTH_CALLBACK_METHOD=GET
        export PROCESS_FLOW_AUTH_API_ORIGIN="$api_origin" PROCESS_FLOW_AUTH_VIEWER_ORIGIN="$viewer_origin"
        export PROCESS_FLOW_OIDC_ISSUER="$mock_issuer" PROCESS_FLOW_OIDC_CLIENT_ID=process-flow-local
        exec venv/bin/uvicorn process_flow_api.main:app --host 127.0.0.1 --port "$api_port" --no-access-log
        ;;
    viewer)
        cd apps/viewer
        export NEXT_PUBLIC_PROCESS_FLOW_API_BASE_URL="$api_origin"
        exec npm run dev -- --hostname localhost -p "$viewer_port"
        ;;
    *)
        printf 'Usage: bash scripts/run_local_sso.sh {mock|api|viewer}\n' >&2
        exit 2
        ;;
esac
