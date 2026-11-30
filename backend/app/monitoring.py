import os
import secrets
import threading
import time

import pika
import psycopg

from fastapi import (
    Depends,
    Header,
    HTTPException,
    Query,
    Request,
)
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field


LOCK = threading.Lock()

COUNTERS = {
    "received": 0,
    "accepted": 0,
    "failed": 0,
    "duration": 0.0,
}


class CameraHeartbeat(BaseModel):
    camera_id: str = Field(min_length=1, max_length=100)
    name: str | None = Field(default=None, max_length=100)
    location: str | None = Field(default=None, max_length=200)
    status: str = Field(default="online", max_length=30)


def queue_depth():
    connection = None

    try:
        credentials = pika.PlainCredentials(
            os.environ["RABBITMQ_USER"],
            os.environ["RABBITMQ_PASSWORD"],
        )

        connection = pika.BlockingConnection(
            pika.ConnectionParameters(
                host="rabbitmq",
                credentials=credentials,
                connection_attempts=1,
                socket_timeout=3,
                stack_timeout=5,
                blocked_connection_timeout=3,
            )
        )

        channel = connection.channel()

        result = channel.queue_declare(
            queue="drone.detections",
            passive=True,
        )

        return result.method.message_count

    except (pika.exceptions.AMQPError, OSError):
        return None

    finally:
        if connection is not None and connection.is_open:
            connection.close()


def install_monitoring(
    app,
    open_database,
    require_api_key,
):
    auth = [Depends(require_api_key)]

    def query(sql, params=(), one=False):
        try:
            with open_database() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(sql, params)

                    if cursor.description is None:
                        return None

                    if one:
                        return cursor.fetchone()

                    return cursor.fetchall()

        except psycopg.Error as exc:
            raise HTTPException(
                status_code=503,
                detail="Database unavailable",
            ) from exc

    def latency_summary(window_seconds, scope):
        return query(
            """
            WITH samples AS (
                SELECT
                    EXTRACT(EPOCH FROM
                        (queued_at - received_at)
                    ) * 1000 AS api_ms,

                    EXTRACT(EPOCH FROM
                        (worker_received_at - queued_at)
                    ) * 1000 AS queue_ms,

                    EXTRACT(EPOCH FROM
                        (persisted_at - worker_received_at)
                    ) * 1000 AS worker_ms,

                    EXTRACT(EPOCH FROM
                        (persisted_at - detected_at)
                    ) * 1000 AS total_ms

                FROM detections

                WHERE persisted_at >=
                    NOW() - (%s * INTERVAL '1 second')

                AND (
                    %s = 'all'
                    OR (
                        %s = 'test'
                        AND LEFT(camera_id, 5) = 'test-'
                    )
                    OR (
                        %s = 'real'
                        AND LEFT(camera_id, 5) <> 'test-'
                    )
                )

                AND received_at IS NOT NULL
                AND queued_at >= received_at
                AND worker_received_at >= queued_at
                AND persisted_at >= worker_received_at
                AND persisted_at >= detected_at
            )

            SELECT
                COUNT(*) AS sample_count,
                AVG(api_ms)::float AS average_api_ms,
                AVG(queue_ms)::float AS average_queue_ms,
                AVG(worker_ms)::float AS average_worker_ms,
                AVG(total_ms)::float AS average_latency_ms,
                MIN(total_ms)::float AS minimum_latency_ms,
                MAX(total_ms)::float AS maximum_latency_ms,

                percentile_cont(0.50)
                    WITHIN GROUP (ORDER BY total_ms)
                    AS p50_latency_ms,

                percentile_cont(0.95)
                    WITHIN GROUP (ORDER BY total_ms)
                    AS p95_latency_ms,

                percentile_cont(0.99)
                    WITHIN GROUP (ORDER BY total_ms)
                    AS p99_latency_ms

            FROM samples
            """,
            (window_seconds, scope, scope, scope),
            one=True,
        )

    @app.middleware("http")
    async def monitor_ingestion(request: Request, call_next):
        tracked = (
            request.method == "POST"
            and request.url.path == "/events"
        )

        if not tracked:
            return await call_next(request)

        started = time.monotonic()

        with LOCK:
            COUNTERS["received"] += 1

        accepted = False

        try:
            response = await call_next(request)
            accepted = response.status_code == 202
            return response

        finally:
            elapsed = time.monotonic() - started

            with LOCK:
                COUNTERS["duration"] += elapsed

                if accepted:
                    COUNTERS["accepted"] += 1
                else:
                    COUNTERS["failed"] += 1

    @app.get("/detections/{event_id}", dependencies=auth)
    def detection_by_id(event_id: str):
        result = query(
            """
            SELECT *
            FROM detections
            WHERE event_id = %s
            """,
            (event_id,),
            one=True,
        )

        if result is None:
            raise HTTPException(
                status_code=404,
                detail="Detection not found",
            )

        return result

    @app.get("/statistics", dependencies=auth)
    def statistics():
        result = query(
            """
            SELECT
                COUNT(*) AS total_detections,

                COUNT(DISTINCT camera_id)
                    AS total_detection_cameras,

                COUNT(tracking_id)
                    AS detections_with_tracking,

                COUNT(image_path)
                    AS detections_with_media,

                AVG(confidence)::float
                    AS average_confidence,

                COUNT(*) FILTER (
                    WHERE LEFT(camera_id, 5) = 'test-'
                ) AS synthetic_detections,

                COUNT(*) FILTER (
                    WHERE LEFT(camera_id, 5) <> 'test-'
                ) AS non_test_detections,

                COUNT(*) FILTER (
                    WHERE persisted_at IS NOT NULL
                ) AS instrumented_detections

            FROM detections
            """,
            one=True,
        )

        result["queue_ready_messages"] = queue_depth()
        return result

    @app.get("/statistics/latency", dependencies=auth)
    def latency(
        window_seconds: int = Query(
            default=3600,
            ge=1,
            le=604800,
        ),
        scope: str = Query(
            default="all",
            pattern="^(all|real|test)$",
        ),
    ):
        result = latency_summary(window_seconds, scope)

        result["window_seconds"] = window_seconds
        result["scope"] = scope

        return result

    @app.get("/statistics/throughput", dependencies=auth)
    def throughput(
        window_seconds: int = Query(
            default=60,
            ge=1,
            le=604800,
        ),
        scope: str = Query(
            default="all",
            pattern="^(all|real|test)$",
        ),
    ):
        result = query(
            """
            SELECT COUNT(*) AS stored_events

            FROM detections

            WHERE persisted_at >=
                NOW() - (%s * INTERVAL '1 second')

            AND (
                %s = 'all'
                OR (
                    %s = 'test'
                    AND LEFT(camera_id, 5) = 'test-'
                )
                OR (
                    %s = 'real'
                    AND LEFT(camera_id, 5) <> 'test-'
                )
            )
            """,
            (window_seconds, scope, scope, scope),
            one=True,
        )

        result["events_per_second"] = (
            result["stored_events"] / window_seconds
        )

        result["window_seconds"] = window_seconds
        result["scope"] = scope
        result["queue_ready_messages"] = queue_depth()

        return result

    @app.get("/cameras", dependencies=auth)
    def cameras():
        return query(
            """
            SELECT *,
                CASE

                    WHEN heartbeat_at >=
                        NOW() - INTERVAL '60 seconds'
                    THEN COALESCE(reported_status, 'online')

                    WHEN heartbeat_at IS NOT NULL
                    THEN 'heartbeat_stale'

                    WHEN last_seen_at >=
                        NOW() - INTERVAL '60 seconds'
                    THEN 'recent_detection'

                    ELSE 'unknown'

                END AS status

            FROM cameras

            ORDER BY camera_id
            """
        )

    @app.get("/cameras/{camera_id}/status", dependencies=auth)
    def camera_status(camera_id: str):
        for camera in cameras():
            if camera["camera_id"] == camera_id:
                return camera

        raise HTTPException(
            status_code=404,
            detail="Unknown camera",
        )

    @app.post("/cameras/heartbeat", dependencies=auth)
    def heartbeat(payload: CameraHeartbeat):
        query(
            """
            INSERT INTO cameras (
                camera_id,
                name,
                location,
                heartbeat_at,
                reported_status
            )

            VALUES (
                %s, %s, %s,
                clock_timestamp(), %s
            )

            ON CONFLICT (camera_id) DO UPDATE

            SET heartbeat_at = clock_timestamp(),
                reported_status = EXCLUDED.reported_status,
                name = COALESCE(%s, cameras.name),
                location = COALESCE(
                    EXCLUDED.location,
                    cameras.location
                )
            """,
            (
                payload.camera_id,
                payload.name or payload.camera_id,
                payload.location,
                payload.status,
                payload.name,
            ),
        )

        return {
            "accepted": True,
            "camera_id": payload.camera_id,
        }

    @app.get("/metrics", response_class=PlainTextResponse)
    def metrics(
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ):
        expected = os.environ.get(
            "METRICS_TOKEN",
            os.environ["API_KEY"],
        )

        provided = x_api_key or ""

        if authorization and authorization.startswith("Bearer "):
            provided = authorization[7:]

        if not provided or not secrets.compare_digest(
            provided,
            expected,
        ):
            raise HTTPException(
                status_code=401,
                detail="Invalid metrics token",
            )

        with LOCK:
            counts = dict(COUNTERS)

        lines = []

        def metric(name, value, kind="gauge"):
            lines.append(f"# TYPE {name} {kind}")
            lines.append(f"{name} {value}")

        metric(
            "drone_events_received_total",
            counts["received"],
            "counter",
        )

        metric(
            "drone_events_published_total",
            counts["accepted"],
            "counter",
        )

        metric(
            "drone_events_failed_total",
            counts["failed"],
            "counter",
        )

        lines.extend([
            "# TYPE drone_ingestion_duration_seconds summary",
            "drone_ingestion_duration_seconds_sum "
            + str(counts["duration"]),
            "drone_ingestion_duration_seconds_count "
            + str(counts["received"]),
        ])

        result = query(
            """
            SELECT
                COUNT(*) AS stored,

                COUNT(*) FILTER (
                    WHERE LEFT(camera_id, 5) = 'test-'
                ) AS synthetic,

                COUNT(*) FILTER (
                    WHERE persisted_at >=
                        NOW() - INTERVAL '60 seconds'
                ) AS last_minute

            FROM detections
            """,
            one=True,
        )

        metric(
            "drone_detections_stored",
            result["stored"],
        )

        metric(
            "drone_synthetic_detections_stored",
            result["synthetic"],
        )

        metric(
            "drone_storage_events_per_second",
            result["last_minute"] / 60,
        )

        active = query(
            """
            SELECT COUNT(*) AS active

            FROM cameras

            WHERE heartbeat_at >=
                NOW() - INTERVAL '60 seconds'

            AND reported_status = 'online'
            """,
            one=True,
        )

        metric(
            "drone_active_cameras",
            active["active"],
        )

        depth = queue_depth()

        metric(
            "drone_queue_metric_available",
            int(depth is not None),
        )

        if depth is not None:
            metric(
                "drone_queue_messages",
                depth,
            )

        summary = latency_summary(300, "all")

        metric(
            "drone_latency_sample_count",
            summary["sample_count"],
        )

        for field in (
            "average_latency_ms",
            "average_api_ms",
            "average_queue_ms",
            "average_worker_ms",
            "p95_latency_ms",
        ):
            value = summary[field]

            if value is not None:
                metric(f"drone_{field}", value)

        return PlainTextResponse(
            "\n".join(lines) + "\n",
            media_type="text/plain; version=0.0.4",
        )
