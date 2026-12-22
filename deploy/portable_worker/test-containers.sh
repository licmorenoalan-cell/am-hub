#!/usr/bin/env bash
# Only an isolated local Docker daemon or disposable CI runner.
set -euo pipefail
if [[ -n ${DOCKER_HOST:-} || $(docker context show) != default ]]; then
  echo "Use the default local Docker daemon (no remote endpoint)." >&2
  exit 2
fi
cd "$(dirname "$0")/../.."
run_id="amhub-fixture-$$-${RANDOM}"
network="$run_id-net"
image="$run_id:local"
tmp=$(mktemp -d)
containers=("$run_id-db" "$run_id-mail" "$run_id-one" "$run_id-two" "$run_id-restart"
            "$run_id-portal" "$run_id-full-mail")
cleanup() {
  docker rm -f -v "${containers[@]}" >/dev/null 2>&1 || true
  docker network rm "$network" >/dev/null 2>&1 || true
  docker image rm "$image" >/dev/null 2>&1 || true
  for p in one.log two.log; do if [[ -f $tmp/$p ]]; then unlink "$tmp/$p"; fi; done
  rmdir "$tmp"
}
trap cleanup EXIT

docker build -f deploy/portable_worker/Dockerfile -t "$image" .
[[ $(docker run --rm --network none --read-only "$image") == worker_disabled ]]
[[ $(docker run --rm --network none --read-only "$image" --lost-response-fixture) == worker_disabled ]]
[[ $(docker run --rm --network none --read-only --entrypoint id "$image" -u) == 10001 ]]

docker network create --internal "$network" >/dev/null
docker run -d --name "$run_id-db" --network "$network" --network-alias fixture-db \
  -e POSTGRES_USER=worker_fixture -e POSTGRES_DB=worker_fixture \
  -e POSTGRES_PASSWORD=synthetic-fixture-only \
  -v "$PWD/deploy/portable_worker/fixture_schema.sql:/docker-entrypoint-initdb.d/fixture.sql:ro" \
  postgres:16-bookworm >/dev/null
for attempt in {1..40}; do
  if docker exec -e PGPASSWORD=synthetic-fixture-only "$run_id-db" psql -h 127.0.0.1 -U worker_fixture -d worker_fixture \
    -tAq -c "SELECT count(*) FROM draft_claim" 2>/dev/null | grep -qx 0; then break; fi
  if [[ $attempt == 40 ]]; then echo "Fixture database not ready" >&2; exit 1; fi
  sleep 1
done
docker exec -i "$run_id-db" psql -U worker_fixture -d worker_fixture -v ON_ERROR_STOP=1 \
  < deploy/portable_worker/approval_registry_fixture.sql >/dev/null
docker exec -i "$run_id-db" psql -U worker_fixture -d worker_fixture -v ON_ERROR_STOP=1 -tAq \
  < deploy/portable_worker/approval_registry_test.sql
docker run -d --name "$run_id-mail" --network "$network" --network-alias fixture-mail \
  --read-only --cap-drop ALL --security-opt no-new-privileges \
  --entrypoint python -v "$PWD/deploy/portable_worker/fixture_mail.py:/fixture_mail.py:ro" \
  "$image" /fixture_mail.py >/dev/null
status() {
  docker exec "$run_id-mail" python -c \
    'import http.client,json; c=http.client.HTTPConnection("127.0.0.1",8080,timeout=1); c.request("GET","/status"); print(json.load(c.getresponse())["accepted_posts"])'
}
for attempt in {1..20}; do
  if [[ $(status 2>/dev/null || true) == 0 ]]; then break; fi
  if [[ $attempt == 20 ]]; then echo "Fixture mail not ready" >&2; exit 1; fi
  sleep 1
done
worker() {
  docker run --name "$1" --network "$network" --read-only --cap-drop ALL \
    --security-opt no-new-privileges -e AMHUB_PORTABLE_FIXTURE=1 "$image" --lost-response-fixture
}
docker run --rm --network "$network" --read-only --cap-drop ALL \
  --security-opt no-new-privileges -e AMHUB_PORTABLE_FIXTURE=1 "$image" --seed-fixture-order
docker run --rm --network "$network" --read-only --cap-drop ALL \
  --security-opt no-new-privileges -e AMHUB_PORTABLE_FIXTURE=1 "$image" --check-fixture-rollback
[[ $(status) == 0 ]]
worker "$run_id-one" >"$tmp/one.log" &
first=$!
for attempt in {1..30}; do
  if [[ $(status) == 1 ]]; then break; fi
  if [[ $attempt == 30 ]]; then echo "First POST did not reach fixture" >&2; exit 1; fi
  sleep 0.15
done
worker "$run_id-two" >"$tmp/two.log"
grep -qx draft_needs_manual_reconciliation "$tmp/two.log"
[[ $(docker exec "$run_id-db" psql -U worker_fixture -d worker_fixture -tAq \
  -c "SELECT state FROM draft_claim") == pending ]]
docker exec "$run_id-mail" python -c \
  'import http.client; c=http.client.HTTPConnection("127.0.0.1",8080,timeout=1); c.request("GET","/release"); assert c.getresponse().status==200'
wait "$first"
grep -qx draft_needs_manual_reconciliation "$tmp/one.log"
docker rm "$run_id-one" "$run_id-two" >/dev/null
# Neither worker survives. Restart PostgreSQL with the same volume; do not
# rebuild/seed a fresh ledger before dispatching a new instance.
docker restart "$run_id-db" >/dev/null
for attempt in {1..40}; do
  if docker exec -e PGPASSWORD=synthetic-fixture-only "$run_id-db" psql -h 127.0.0.1 \
    -U worker_fixture -d worker_fixture -tAq -c "SELECT state FROM draft_claim" 2>/dev/null | grep -qx uncertain; then break; fi
  if [[ $attempt == 40 ]]; then echo "Durable claim did not survive PostgreSQL restart" >&2; exit 1; fi
  sleep 1
done
[[ $(worker "$run_id-restart") == draft_needs_manual_reconciliation ]]
docker run --rm --network "$network" --read-only --cap-drop ALL \
  --security-opt no-new-privileges -e AMHUB_PORTABLE_FIXTURE=1 "$image" --check-fixture-revocation
[[ $(status) == 1 ]]
[[ $(docker exec "$run_id-db" psql -U worker_fixture -d worker_fixture -tAq \
  -c "SELECT state || ':' || (message_id IS NULL)::text FROM draft_claim") == uncertain:true ]]
echo "Container checks passed: two concurrent tasks, PostgreSQL restart and cold replay; one accepted POST; one durable uncertain state."

for role in portal mail; do
  name="$run_id-$role"
  if [[ $role == mail ]]; then name="$run_id-full-mail"; fi
  docker run -d --name "$name" --network "$network" --network-alias "fixture-${name#"$run_id-"}" \
    --read-only --cap-drop ALL --security-opt no-new-privileges --entrypoint python \
    -v "$PWD/deploy/portable_worker/full_fixture_server.py:/fixture_full.py:ro" "$image" /fixture_full.py "$role" >/dev/null
done
full_status() {
  docker exec "$1" python -c \
    'import http.client,json; c=http.client.HTTPConnection("127.0.0.1",8080,timeout=1); c.request("GET","/status"); j=json.load(c.getresponse()); print("{}:{}".format(j["reads"],j["saves"]))'
}
for attempt in {1..20}; do
  if [[ $(full_status "$run_id-portal" 2>/dev/null || true) == 0:0 && $(full_status "$run_id-full-mail" 2>/dev/null || true) == 0:0 ]]; then break; fi
  if [[ $attempt == 20 ]]; then echo "Full synthetic services not ready" >&2; exit 1; fi
  sleep 1
done
full_worker() {
  docker run --rm --network "$network" --read-only --tmpfs /tmp:rw,noexec,nosuid,size=4m \
    --cap-drop ALL --security-opt no-new-privileges -e AMHUB_PORTABLE_FIXTURE=1 "$image" "$1"
}
[[ $(full_worker --full-fixture-before-due) == fixture_waiting_for_due_event ]]
[[ $(full_worker --full-fixture-wrong-agenda) == fixture_order_not_authorized ]]
[[ $(full_status "$run_id-portal") == 0:0 && $(full_status "$run_id-full-mail") == 0:0 ]]
[[ $(full_worker --full-fixture) == draft_verified ]]
[[ $(full_worker --full-fixture) == draft_verified ]]
[[ $(full_worker --full-fixture-wrong-agenda) == fixture_order_not_authorized ]]
[[ $(full_status "$run_id-portal") == 1:0 && $(full_status "$run_id-full-mail") == 2:1 ]]
[[ $(docker exec "$run_id-db" psql -U worker_fixture -d worker_fixture -tAq \
  -c "SELECT state || ':' || message_id FROM draft_claim WHERE message_id='700'") == created:700 ]]
[[ $(docker exec "$run_id-db" psql -U worker_fixture -d worker_fixture -tAq \
  -c "SELECT count(*) FROM fiscal_approval_fixture.claim a JOIN draft_claim d USING (obligation, revision) WHERE d.message_id='700'") == 1 ]]
echo "Full fixture passed: due gate, approved claim, one existing VEP read, PDF hash, one draft, two readbacks, no reissue."
