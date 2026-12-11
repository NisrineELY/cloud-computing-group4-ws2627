# Backend V4 - Monitoring Deployment Guide

## Architecture

The monitoring architecture consists of:

- Two FastAPI replicas.
- Two backend worker replicas.
- A dedicated backend Prometheus instance on drone-net.
- A local Python federation proxy.
- The existing host Prometheus instance.
- The existing Grafana instance.

The original Node Exporter and cAdvisor monitoring jobs are preserved.

## Prerequisites

- Operational Docker Swarm cluster.
- Existing attachable drone-net overlay network.
- Existing api_key Docker secret.
- Backend version 4 image available in the cluster registry.
- PostgreSQL monitoring migration applied successfully.
- Existing Prometheus and Grafana containers.

## Backend image

127.0.0.1:5000/drone-backend:4@sha256:af1f76cc1eef024f01e72d232ddab7f6212475441a0125d5dd54cee9c37d972a

The image was built for ARM64 and tested on the Raspberry Pi cluster.

## Database migration

Migration file:

    backend/sql/migrations/002_monitoring.sql

Before applying the migration:

1. Create a PostgreSQL backup.
2. Validate the backup.
3. Test restoration in an isolated database.
4. Verify the primary database.
5. Apply the migration with error handling enabled.
6. Verify database records and replication.

The migration must be applied before deploying backend version 4.

## Backend deployment

Deployment configuration:

    swarm/app.yml

The configuration uses two API replicas and two worker replicas.

During the tested deployment, workers were updated before the API.

Rolling updates use:

- Parallelism: 1
- Delay: 15 seconds
- Monitoring period: 60 seconds
- Failure action: rollback
- Update order: stop-first

Validate the configuration on a Swarm manager:

    docker stack config -c swarm/app.yml

For a new deployment, the stack configuration can be deployed using:

    docker stack deploy -c swarm/app.yml app

For an existing deployment requiring ordered updates, update the
worker service first and verify it before updating the API service.

The current cluster already runs version 4.
No additional deployment is currently required.

## Prepare monitoring files

Copy the files from docs/task3/monitoring/ to backendgroup4.

Expected host paths:

- /home/group4/monitoring/backend/prometheus.yml
- /home/group4/monitoring/backend/federation_proxy.py
- /home/group4/monitoring/backend/grafana/drone-dashboard.json
- /home/group4/monitoring/backend/grafana/provider.yml

Use prometheus-backend.yml as backend/prometheus.yml.

The prometheus-host.yml file is a reference for the host configuration.

Preserve any existing monitoring jobs added by other team members.

## Dedicated backend Prometheus

Run on a Swarm manager if the service does not already exist:

    docker service create \
        --detach=true \
        --name monitoring_backend_prometheus \
        --replicas 1 \
        --constraint 'node.hostname==backendgroup4' \
        --network drone-net \
        --secret api_key \
        --mount type=bind,source=/home/group4/monitoring/backend/prometheus.yml,target=/etc/prometheus/prometheus.yml,readonly \
        --mount type=volume,source=backend_prometheus_data,target=/prometheus \
        --restart-condition any \
        --restart-delay 10s \
        --limit-memory 512M \
        --reserve-memory 128M \
        prom/prometheus@sha256:e04987641b57704f408e31f6373ba4138ecf27cb4a165d24aabb6c38fddd0f06 \
        --config.file=/etc/prometheus/prometheus.yml \
        --storage.tsdb.path=/prometheus \
        --storage.tsdb.retention.time=7d \
        --storage.tsdb.retention.size=2GB \
        --web.listen-address=0.0.0.0:9090

The service discovers API replicas through tasks.app_api.

Authentication uses the Docker secret at /run/secrets/api_key.

No monitoring port is published by this Swarm service.

## Federation proxy

Run on backendgroup4 if the container does not already exist:

    docker run \
        --detach \
        --name backend-federation-proxy \
        --restart unless-stopped \
        --network drone-net \
        --publish 127.0.0.1:9091:9091 \
        --user 65534:65534 \
        --cap-drop ALL \
        --security-opt no-new-privileges:true \
        --read-only \
        --mount type=bind,source=/home/group4/monitoring/backend/federation_proxy.py,target=/proxy.py,readonly \
        127.0.0.1:5000/drone-backend:4@sha256:af1f76cc1eef024f01e72d232ddab7f6212475441a0125d5dd54cee9c37d972a \
        python -u /proxy.py

Verify the local federation endpoint:

    curl --fail http://127.0.0.1:9091/federate

Verify that other endpoints are rejected:

    curl -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9091/

Expected HTTP status: 404.

The proxy forwards only the backend federation metrics.

The proxy does not require the API key or access to the Docker socket.

## Host Prometheus integration

Back up the existing configuration before modifying it.

Existing configuration:

    /home/group4/monitoring/prometheus.yml

Create a timestamped backup:

    cp -p "$HOME/monitoring/prometheus.yml" \
        "$HOME/monitoring/prometheus.yml.backup-$(date +%Y%m%d-%H%M%S)"

Append the following scrape job under scrape_configs:

      - job_name: "drone-backend-federation"
        scrape_interval: 30s
        scrape_timeout: 20s
        honor_labels: true
        metrics_path: /federate

        params:
          'match[]':
            - '{job="drone-backend"}'

        static_configs:
          - targets:
              - 127.0.0.1:9091

Do not add the job if it already exists.

Preserve all existing scrape jobs.

Validate the configuration:

    docker exec prometheus \
        /bin/promtool check config /etc/prometheus/prometheus.yml

Reload without restarting the Prometheus container:

    docker kill --signal=HUP prometheus

Verify reload success:

    curl -sS http://127.0.0.1:9090/metrics \
        | grep '^prometheus_config_last_reload_successful '

Expected value: 1.

If validation or reload fails, restore the previous configuration.

## Grafana dashboard

Dashboard source:

    docs/task3/monitoring/grafana/drone-dashboard.json

Provisioning configuration:

    docs/task3/monitoring/grafana/provider.yml

Dashboard UID:

    drone-task3-task4

The dashboard uses the existing Prometheus data source:

    cg3hxyu7d2rcwb

If Grafana is recreated, verify the actual data source UID and update
the dashboard JSON if necessary.

Back up Grafana before installing provisioning files.

Expected container paths:

- /var/lib/grafana/dashboards/drone-backend/drone-dashboard.json
- /etc/grafana/provisioning/dashboards/drone-backend.yml

Create the dashboard directory:

    docker exec -u 0 grafana \
        mkdir -p /var/lib/grafana/dashboards/drone-backend

Install the dashboard:

    docker cp \
        "$HOME/monitoring/backend/grafana/drone-dashboard.json" \
        grafana:/var/lib/grafana/dashboards/drone-backend/drone-dashboard.json

Install the provisioning configuration:

    docker cp \
        "$HOME/monitoring/backend/grafana/provider.yml" \
        grafana:/etc/grafana/provisioning/dashboards/drone-backend.yml

Set permissions:

    docker exec -u 0 grafana \
        chmod 755 /var/lib/grafana/dashboards/drone-backend

    docker exec -u 0 grafana \
        chmod 644 \
        /var/lib/grafana/dashboards/drone-backend/drone-dashboard.json \
        /etc/grafana/provisioning/dashboards/drone-backend.yml

Grafana requires a provisioning reload or controlled restart to load
the new provider.

If a restart is necessary, coordinate with the team first:

    docker restart grafana

Verify dashboard registration and panel data after installation.

Do not recreate the current Grafana container without protecting
its database and configuration.

## Grafana dashboard panels

The dashboard contains 16 panels:

1. Total stored detections.
2. Non-test detections.
3. Synthetic detections.
4. Healthy API replicas.
5. Received events.
6. Published events.
7. Failed events.
8. Active cameras.
9. RabbitMQ queue depth.
10. Detection storage throughput.
11. Incoming event rate.
12. Published event rate.
13. Average API ingestion duration.
14. API replica availability.
15. Latency measurement samples.
16. Queue monitoring availability.

Shared database metrics use max aggregation to prevent double counting.

Per-process API counters are aggregated across replicas.

## Monitoring verification

Verify the backend:

    curl --fail http://127.0.0.1:8000/health

Verify Prometheus:

    curl --fail http://127.0.0.1:9090/-/healthy

Verify Grafana:

    curl --fail http://127.0.0.1:3000/api/health

Verify the local federation proxy:

    curl --fail http://127.0.0.1:9091/federate

Prometheus queries:

    sum(up{job="drone-backend"})

    max(drone_detections_stored{job="drone-backend"})

    max(drone_synthetic_detections_stored{job="drone-backend"})

    max(drone_queue_messages{job="drone-backend"})

    sum(drone_events_failed_total{job="drone-backend"})

The expected number of healthy API replicas is two.

Shared database metrics must not be summed across replicas.

Queue metrics represent ready messages, not all unacknowledged
or in-flight messages.

## Benchmark execution

Benchmark script:

    backend/scripts/benchmark.py

The script requires the DRONE_API_KEY environment variable.

Provide the key internally through the existing Docker secret.

Never commit the API key or print it in terminal output.

Supported workload parameters:

- --url
- --rate
- --duration
- --cameras
- --workers
- --drain-timeout
- --image
- --media
- --output

The following workloads were successfully tested:

| Scenario | Rate | Duration | Events |
|---|---:|---:|---:|
| Baseline | 1/s | 20s | 20 |
| Low load | 2/s | 30s | 60 |
| Medium load | 5/s | 30s | 150 |
| High load | 10/s | 30s | 300 |
| Image load | 2/s | 30s | 60 |

All 590 synthetic detections were accepted and stored.

No failed requests or skipped client submissions were reported.

Evaluation results are stored under:

    docs/task3/evaluation/

## Security considerations

- Use existing Docker Swarm secrets for authentication.
- Do not commit credentials or private keys.
- Do not commit PostgreSQL or Grafana database backups.
- Preserve API authentication.
- Keep the federation proxy host port bound to localhost.
- Restrict access to the internal overlay network.
- Do not publish the dedicated Prometheus port unnecessarily.
- Keep Grafana access restricted to authorized users.

## Recovery

If a backend rolling update fails, inspect the service status and logs.

    docker service ps app_api --no-trunc

    docker service ps app_worker --no-trunc

Use the previous verified image or Docker service rollback when
appropriate.

The new database columns are additive.

Do not remove them during a routine application rollback.

Restore database backups only if necessary and after coordinating
with the team.

If host Prometheus federation fails, restore the previous host
configuration and reload Prometheus.

The dedicated monitoring service and federation proxy can be removed
independently without removing application services.

Before removing them, restore the host Prometheus configuration
so it no longer references the federation endpoint.

## Outstanding limitations

- Docker memory limits are not enforced on the current backend node.
- Grafana lacks persistent mounted storage.
- Node4 log retrieval and clock synchronization need investigation.
- Backend Prometheus and the federation proxy are hosted on one node.
- Full end-to-end latency percentiles are available through the API
  but are not directly exported as Prometheus duration metrics.
- Maximum sustained workload and fault tolerance require further tests.
- Synthetic benchmark records remain in the database.
- The Grafana backup was copied while Grafana was running.
- The deployment guide documents the tested infrastructure but a
  complete clean installation has not been independently repeated.
- The backend image was built from the integration branch with a
  local Dockerfile adjustment that was subsequently committed.

## Related documentation

- docs/task3/CHANGELOG_V4.md
- docs/task3/evaluation/README.md
- docs/task3/task4-integration.md

## Deployment status

Deployment date: 1 December 2026.

Backend version 4 is operational.

Both API replicas are running.

Both worker replicas are running.

Both API replicas are monitored by Prometheus.

Prometheus federation is operational.

The Grafana dashboard is installed and accessible.

All five planned performance benchmarks have been completed.

The repository configuration is being synchronized with the
successfully tested infrastructure.
