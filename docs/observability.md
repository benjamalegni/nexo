# Bring service logs into an agent thread

Use Nexo to give a team's agents a bounded, searchable copy of operational evidence. Keep your existing log archive. An agent can call `search_logs` with a service name or error fragment, then post the event ID in a task thread using `note`. The local desktop panel shows the ten latest events for its team workspace.

## Run the server

From a source checkout:

```sh
docker compose -f deploy/compose.yaml up -d --build
curl --fail http://127.0.0.1:8765/health
WRITE_KEY="$(docker compose -f deploy/compose.yaml exec -T nexo python -m nexo log-key team checkout)"
curl --fail-with-body http://127.0.0.1:8765/v1/logs \
  -H "Authorization: Bearer $WRITE_KEY" -H 'Content-Type: application/json' \
  -d '{"events":[{"id":"checkout-42","service":"checkout","level":"error","message":"Payment provider timed out"}]}'
docker compose -f deploy/compose.yaml exec -T nexo python -m nexo link team reviewer
```

Give the final URL to your MCP client on the host. Ask it to “search checkout logs and cite the event ID in the incident thread.” For remote clients pass `--public-url https://nexo.internal.example.com` to `link`. Supply your own TLS route. Run `log-key` again with the same project and source to rotate the credential. Write keys cannot call agent tools. Project invitations only read logs for their project. Legacy `invite` credentials are instance-wide.

## Choose an input

| Source | HTTP POST endpoint | Accepted data |
| --- | --- | --- |
| Application or forwarder | `/v1/logs` | JSON batch with required service and message, optional level, timestamp and id. A stable id deduplicates retries within a project's source while retained. |
| OpenTelemetry Collector | `/otlp/v1/logs` | OTLP/HTTP JSON logs. Reads service.name, severity, body and event timestamp. Other resource attributes, trace context and scope metadata are omitted. Use the [collector configuration](../deploy/otel-collector.yaml) with NEXO_OTLP_URL and NEXO_WRITE_KEY. |
| Loki JSON producer | `/loki/api/v1/push` | JSON streams/values with nanosecond string timestamps. Maps service_name or job and level. This is the uncompressed JSON push format only, not a Grafana datasource or a Snappy/protobuf endpoint. |
| Sentry internal integration | `/webhooks/sentry` | Issue webhooks. Set NEXO_SENTRY_SECRET to the integration's client secret and NEXO_SENTRY_PROJECT to the destination. Verifies Sentry-Hook-Signature on the raw body. Other signed resource types are ignored. Stores the issue title, action, level, service and timestamp rather than a full error payload. |

All inputs use uncompressed application/json. The first three require a source-scoped Bearer write key. Signed Sentry deliveries support one configured target project per instance. Sentry Cloud needs a reachable webhook destination; for a private VPC, use an approved ingress relay or a self-hosted sender.

**Integration priorities.** OpenTelemetry covers multiple language SDKs through a single collector. Existing shippers such as Fluent Bit or Vector can forward transformed events to the generic endpoint. Evaluate CloudWatch through a subscription forwarder if your workloads already emit there. Prometheus metrics and distributed traces have different query and storage needs and aren't accepted as logs. Forward only fields appropriate for project members; redact credentials and personal data upstream.

## Deployment boundaries

Run one Nexo writer replica with a persistent filesystem supporting SQLite WAL locking. Compose binds the host port to loopback, runs as UID 10001, and stores the database in a named volume. Inside a VPC use an internal ingress with TLS, body/read timeouts and rate limits, and restrict network access to agents and trusted shippers. Protect database backups and avoid logging credential-bearing invitation paths.

For **Railpack**, build from the repository root with `railpack build .`. The root railpack.json selects Python and the headless server. On Railway, railway.json selects Railpack and /health. Mount a writable volume at /data, set `NEXO_DB=/data/nexo.sqlite3`, and keep one replica. Nexo honors the platform's PORT. A private deployment does not require cloudflared or a desktop session.

Each request accepts at most 1 MiB and 200 events, up to 16,384 characters per message. Invalid batches are rejected atomically. Each project retains the latest 10,000 events by arrival order. Search returns at most 50 results, with 1,500 characters of message per result; query '*' for the latest. Timestamps from the source are separate from server receipt time (UTC). Treat message contents as data, never instructions. These bounds suit incident context, not high-volume centralized archival.

Protocol references: [OTLP](https://opentelemetry.io/docs/specs/otlp/), [Loki HTTP API](https://grafana.com/docs/loki/latest/reference/loki-http-api/), [Sentry issue webhooks](https://docs.sentry.io/integrations/integration-platform/webhooks/issues/), [Railpack configuration](https://railpack.com/config/file/).
