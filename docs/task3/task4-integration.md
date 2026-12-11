# Task 3 and Task 4 Integration

## Purpose

The backend provides synthetic event generation,
monitoring metrics, latency measurements, throughput
measurements and camera status information.

## Authentication

API requests require the X-API-Key header.

Never commit real API keys or credentials to GitHub.

## Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| GET | /health | API process health |
| POST | /events | Submit multipart detection |
| GET | /detections | Latest detections |
| GET | /detections/{event_id} | Individual detection |
| GET | /detections/{event_id}/media | Retrieve media |
| GET | /statistics | Detection statistics |
| GET | /statistics/latency | Latency distribution |
| GET | /statistics/throughput | Stored event rate |
| GET | /cameras | Camera overview |
| GET | /cameras/{camera_id}/status | Camera status |
| POST | /cameras/heartbeat | Report sensor status |
| GET | /metrics | Prometheus metrics |

## Example detection

POST /events accepts multipart form data.

Required fields:

- camera_id
- object_type
- confidence

Optional fields:

- event_id: UUID
- detected_at: timezone-aware ISO 8601 timestamp
- tracking_id
- media: JPEG, PNG or MP4 up to 10 MiB

## Synthetic detections

All synthetic camera IDs begin with test-.

The test benchmark generates synthetic confidence values,
object labels and tracking IDs.

These values are not real AI results.

## Latency definitions

detected_at: timestamp supplied by the detection client.

received_at: entry into the API event handler.

queued_at: timestamp immediately before calling
the RabbitMQ publishing function.

worker_received_at: timestamp when the worker receives
the decoded event.

persisted_at: PostgreSQL timestamp when the insertion
statement executes, not the exact transaction commit time.

Client observation time also includes polling delay.

Historical records retain NULL for new timestamps.

Synchronize clocks before distributed latency measurements.

## Benchmark

Set DRONE_API_KEY in the local environment.

Run from the repository root:

    python backend/scripts/benchmark.py --rate 1 --duration 10

Optional synthetic PNG:

    python backend/scripts/benchmark.py --image

Optional existing media:

    python backend/scripts/benchmark.py --media sample.mp4

The script exports CSV and JSON.

Start with small workloads on the shared cluster.
Agree with teammates before increasing the rate.

## Database migration

Apply backend/sql/migrations/002_monitoring.sql to the
existing PostgreSQL database before rebuilding the API
and worker.

Do not delete the existing database volume.

## Prometheus

The metrics endpoint requires authentication.

Add the example scrape job to the existing Prometheus
configuration.

Store the API key in a local credentials file outside Git.

Adapt the target to the actual Prometheus network.
If Prometheus runs in a container, localhost may refer
to that container rather than the backend host.

Example Grafana queries:

    rate(drone_events_received_total[5m])

    rate(drone_events_published_total[5m])

    rate(drone_events_failed_total[5m])

    drone_storage_events_per_second

    drone_queue_messages

    drone_average_latency_ms

    drone_p95_latency_ms

    drone_active_cameras

API counters reset when the API process restarts.

The queue metric reports ready messages, not unacknowledged
messages or the complete RabbitMQ backlog.

Storage throughput is a rolling database observation.

## Camera monitoring

Sensor nodes should send a heartbeat every 20 seconds.

A heartbeat becomes stale after 60 seconds.

Recent detections indicate activity but do not prove
the camera is healthy.

Example JSON heartbeat:

    {
      "camera_id": "test-camera-01",
      "name": "Test camera",
      "location": "Laboratory",
      "status": "online"
    }

## Remaining dependencies

Task 1 must provide real camera status and actual media.

Task 2 must provide real confidence values, object classes
and tracking IDs.

The backend and monitoring teams must run coordinated
measurements on the Raspberry Pi cluster.

Synthetic measurements must be distinguished from real
detection evaluation results.
