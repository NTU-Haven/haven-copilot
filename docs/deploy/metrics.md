# Metrics for a pilot (`/metrics`)

Haven does not ship Prometheus or Grafana. During a pilot a vendor can point a **local** Prometheus at
`GET /metrics` to size the clinic's hardware (request times, job queue, agent durations, disk).

## What it answers

- Plain text in the Prometheus exposition format, every metric with `# HELP` and `# TYPE`.
- Outside `/api`: no `X-Haven` header, no sign-in. It is read-only and writes nothing (not even an audit row).
- Only for a request the server trusts as coming from this machine (`HAVEN_TRUST_LOOPBACK`, not
  `0`, no `Forwarded` / `X-Forwarded-*` / `X-Real-IP` header). Anyone else gets the same 404 as an unknown path.
- **Locked mode:** it is served. Job counts are left out of the output while locked (the database is not readable yet).
- Labels come only from fixed sets: route templates (as in the access log), job kinds and statuses, health
  check ids, agent names (`asr`, `speaker`, `writer`, `verifier`), rate-limit kinds, status codes. Never a session,
  client or job id, and nothing clinical.

Metrics: `haven_http_requests_total`, `haven_http_request_duration_seconds`, `haven_jobs`,
`haven_job_queue_length`, `haven_agent_duration_seconds`, `haven_health_check_level` (0 ok, 1 warn, 2 critical),
`haven_ratelimit_refusals_total`, `haven_refused_outbound_connections_total`, `haven_disk_free_bytes`.
Counters and histograms live in memory and restart from zero when Haven restarts.

## Pointing Prometheus at it

Run Prometheus on the **same machine** as Haven, bound to loopback, and do not open its port to the network:

```
prometheus --web.listen-address=127.0.0.1:9090 --config.file=prometheus.yml
```

```yaml
scrape_configs:
  - job_name: haven
    scrape_interval: 15s
    scheme: https            # http if Haven runs without TLS on loopback
    tls_config:
      insecure_skip_verify: true   # Haven's own certificate is for the clinic hostname, not "localhost"
    static_configs:
      - targets: ["localhost:8765"]
```

Scrape `localhost`, not the LAN name: a request through a reverse proxy or from another PC is refused with 404.
Remove the Prometheus service when the pilot ends.
