#!/usr/bin/env bash
# Runs the test suite with uploads in S3, using a throwaway SeaweedFS container
# (Linux and macOS; scripts/test-s3.ps1 is the Windows version). Needs Docker,
# and the project's virtual environment activated (or python on the PATH).
#
# Usage:
#   ./scripts/test-s3.sh
#   ./scripts/test-s3.sh --port 58334 tracker.tests.test_resume_upload_file
#
# Any arguments after the options are passed on to `manage.py test`.
set -euo pipefail

port=58333
if [[ "${1:-}" == "--port" ]]; then
    if [[ -z "${2:-}" || ! "$2" =~ ^[0-9]+$ ]]; then
        echo "--port needs a port number." >&2
        exit 2
    fi
    port="$2"
    shift 2
fi

# Run from the project root, wherever the script is called from.
cd "$(dirname "$0")/.."

if command -v python >/dev/null 2>&1; then
    python=python
elif command -v python3 >/dev/null 2>&1; then
    python=python3
else
    echo "Couldn't find python: activate the project's virtual environment." >&2
    exit 1
fi

name="job-hunter-web-test-s3-${port}"
bucket="job-hunter-web-test"
key="job_hunter_web_test"
secret="job_hunter_web_test_secret"

docker run --detach --rm --name "$name" \
    --env AWS_ACCESS_KEY_ID="$key" \
    --env AWS_SECRET_ACCESS_KEY="$secret" \
    --env S3_BUCKET="$bucket" \
    --publish "127.0.0.1:${port}:8333" \
    chrislusf/seaweedfs:4.57 \
    mini -dir=/data -webdav=false -admin.ui=false -vector=false -master.telemetry=false >/dev/null

# Remove the container however the script ends (including Ctrl+C).
trap 'docker stop "$name" >/dev/null 2>&1 || true' EXIT

echo "Waiting for SeaweedFS on port ${port}..."
ready=false
for _ in $(seq 1 60); do
    if docker exec "$name" curl -fsS -o /dev/null http://127.0.0.1:8333/healthz 2>/dev/null; then
        ready=true
        break
    fi
    sleep 1
done
if [[ "$ready" != true ]]; then
    echo "SeaweedFS didn't become ready within 60 seconds." >&2
    exit 1
fi

# ${@+"$@"}: the arguments, if any (an empty "$@" trips `set -u` in the bash
# 3.2 that macOS ships).
DJANGO_S3_BUCKET="$bucket" DJANGO_S3_ENDPOINT_URL="http://127.0.0.1:${port}" \
    DJANGO_S3_ACCESS_KEY_ID="$key" DJANGO_S3_SECRET_ACCESS_KEY="$secret" \
    "$python" manage.py test ${@+"$@"}
