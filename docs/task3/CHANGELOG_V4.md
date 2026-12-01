# Backend Version 4 - Technical Change Log

## Overview

Backend version 4 integrates the Task 3 backend with the Task 4
monitoring and evaluation requirements while preserving the existing
Docker Swarm high-availability architecture.

## Source code changes

### backend/app/main.py

- Added event processing timestamps.
- Extended detection responses with processing timestamps.
- Registered additional monitoring endpoints.
- Preserved compatibility with the RabbitMQ cluster connection helper.

### backend/app/worker.py

- Added worker reception and persistence timestamps.
- Extended PostgreSQL persistence logic.
- Added camera activity tracking.
- Preserved message acknowledgement after successful database processing.

### backend/app/broker.py

- Integrated the RabbitMQ connection helper from the swarm-ha branch.
- Supports multiple RabbitMQ hosts.
- Attempts alternative hosts if a connection fails.

### backend/app/monitoring.py

Added endpoints for:

- Detection lookup by event ID.
- Detection statistics.
- Latency statistics.
- Throughput statistics.
- Camera listing.
- Camera status.
- Camera heartbeat registration.
- Prometheus metrics.

RabbitMQ queue monitoring uses the shared broker connection helper
instead of relying on a single hardcoded RabbitMQ host.

### backend/scripts/benchmark.py

- Generates synthetic detection workloads.
- Supports configurable event rates and test durations.
- Supports multiple simulated cameras.
- Supports concurrent submissions.
- Supports synthetic images and supplied media files.
- Exports JSON summaries and individual CSV records.
- Reports latency, throughput and persistence results.

### backend/sql/database.sql

Updated the initial database schema with monitoring fields.

### backend/sql/migrations/002_monitoring.sql

Added seven database columns:

Detections:

- received_at
- queued_at
- worker_received_at
- persisted_at

Cameras:

- last_seen_at
- reported_status
- heartbeat_at

Added indexes:

- idx_detections_persisted_at
- idx_detections_detected_at

The migration was tested against an isolated restored database before
being applied to the live PostgreSQL primary.

Existing database records were preserved.

### backend/Dockerfile

- Increased dependency download timeout.
- Increased pip retry count.
- Added BuildKit dependency caching.
- Resolved dependency download failures on the Raspberry Pi.

### swarm/app.yml

- Updated backend image from version 3 to version 4.
- Pinned the tested image digest.
- Configured sequential rolling updates.
- Configured a 15-second update delay.
- Configured a 60-second update monitoring period.
- Enabled automatic rollback for failed updates.
- Preserved two API replicas and two worker replicas.
- Preserved the existing network and Docker secrets.

## Monitoring infrastructure

### docs/task3/monitoring/prometheus-backend.yml

Configuration for the dedicated backend Prometheus instance.

- Uses Docker DNS discovery.
- Discovers individual API replicas.
- Authenticates with the existing Docker API secret.
- Scrapes each replica every 30 seconds.

### docs/task3/monitoring/federation_proxy.py

Lightweight Python federation forwarding service.

- Connects to the drone-net overlay network.
- Forwards backend Prometheus metrics.
- Publishes the host port on localhost only.
- Restricts HTTP requests to the federation endpoint.
- Does not require Docker socket access.

### docs/task3/monitoring/prometheus-host.yml

Updated host Prometheus configuration.

Preserves the original Node Exporter and cAdvisor jobs and adds
the backend federation scrape job.

The configuration was validated and reloaded without restarting
the original Prometheus container.

### docs/task3/monitoring/grafana/drone-dashboard.json

New Grafana dashboard containing 16 panels.

Includes detection counts, API availability, event rates,
camera activity, RabbitMQ queue depth and API ingestion duration.

Shared database metrics use max aggregation to avoid double counting.
Per-process event counters are aggregated across API replicas.

### docs/task3/monitoring/grafana/provider.yml

Dashboard provisioning configuration for the existing Grafana instance.

## Deployment and verification

- PostgreSQL backup created and checked.
- Isolated database restoration test completed.
- Database migration applied successfully.
- Backend version 4 image built and uploaded to the registry.
- Worker replicas updated before API replicas.
- Both rolling updates completed.
- All seven authenticated API checks passed.
- End-to-end detection processing verified.
- Camera heartbeat verified.
- Media upload and retrieval verified.
- SHA-256 image integrity verified.
- Both API replicas monitored independently.
- Prometheus federation verified.
- Grafana dashboard installed and opened successfully.
- All five planned performance benchmarks completed.
- All 590 benchmark detections accepted and stored.

## Existing architecture

The following components were preserved:

- Docker Swarm cluster
- RabbitMQ cluster
- PostgreSQL primary and replica
- SeaweedFS storage cluster
- Caddy reverse proxy
- Existing Docker secrets
- Existing Node Exporter monitoring
- Existing cAdvisor monitoring
- Existing Grafana data sources

## Known limitations and follow-up work

- Docker memory and swap limits are not supported by the current
  backend Raspberry Pi kernel configuration.
- Grafana does not currently have persistent volume storage.
- Grafana data and configuration backups exist on the backend node.
- Node4 logs could not be reliably retrieved through the Swarm manager.
- Node4 clock synchronization remains unverified.
- Backend health checks confirm process availability, not every dependency.
- Full end-to-end latency percentiles are available through the
  statistics API but are not directly exported as Prometheus metrics.
- Maximum sustained workload and fault tolerance require separate testing.
- Benchmark records remain stored as identifiable synthetic detections.
- The live monitoring deployment requires reproducibility documentation.

## Evaluation data

Performance results are available under docs/task3/evaluation/.

The raw benchmark reports contain 590 synthetic detection records.

All changes are maintained in the feature/task3-task4-integration
branch for review before merging into main.
