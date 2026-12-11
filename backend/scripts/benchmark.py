import argparse
import concurrent.futures
import csv
import json
import mimetypes
import os
import random
import statistics
import struct
import time
import urllib.error
import urllib.request
import uuid
import zlib

from datetime import datetime, timezone
from pathlib import Path


def png_chunk(kind, data):
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(
            ">I",
            zlib.crc32(kind + data) & 0xFFFFFFFF,
        )
    )


def synthetic_png():
    width = 320
    height = 180
    raw = bytearray()

    for y in range(height):
        raw.append(0)

        for x in range(width):
            grid = x % 40 == 0 or y % 40 == 0

            if grid:
                rgb = (90, 110, 125)
            elif 120 < x < 200 and 60 < y < 120:
                rgb = (230, 160, 45)
            else:
                rgb = (35, 55, 75)

            raw.extend(rgb)

    return (
        b"\x89PNG\r\n\x1a\n"
        + png_chunk(
            b"IHDR",
            struct.pack(
                ">IIBBBBB",
                width, height, 8, 2, 0, 0, 0,
            ),
        )
        + png_chunk(b"IDAT", zlib.compress(bytes(raw)))
        + png_chunk(b"IEND", b"")
    )


def request(base, key, path, data=None, content_type=None):
    headers = {"X-API-Key": key}

    if content_type:
        headers["Content-Type"] = content_type

    req = urllib.request.Request(
        base.rstrip("/") + path,
        data=data,
        headers=headers,
    )

    with urllib.request.urlopen(req, timeout=15) as response:
        return json.loads(response.read())


def multipart(fields, media=None):
    boundary = uuid.uuid4().hex
    parts = []

    for name, value in fields.items():
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{name}"'
                f"\r\n\r\n{value}\r\n"
            ).encode()
        )

    if media is not None:
        filename, mime, content = media

        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="media"; '
                f'filename="{filename}"\r\n'
                f"Content-Type: {mime}\r\n\r\n"
            ).encode()
            + content
            + b"\r\n"
        )

    parts.append(f"--{boundary}--\r\n".encode())

    return (
        b"".join(parts),
        f"multipart/form-data; boundary={boundary}",
    )


def send_event(args, key, index, media):
    event_id = str(uuid.uuid4())

    fields = {
        "event_id": event_id,
        "camera_id": (
            f"test-camera-{index % args.cameras + 1:02d}"
        ),
        "object_type": "drone",
        "confidence": round(random.uniform(0.65, 0.99), 3),
        "tracking_id": f"TEST-{index // 5:06d}",
        "detected_at": datetime.now(
            timezone.utc
        ).isoformat(),
    }

    started = time.monotonic()

    result = {
        **fields,
        "accepted": False,
        "stored": False,
        "http_ms": None,
        "retrieval_ms": None,
        "error": None,
    }

    try:
        body, content_type = multipart(fields, media)

        response = request(
            args.url,
            key,
            "/events",
            body,
            content_type,
        )

        result["accepted"] = bool(
            response.get("accepted")
        )

    except Exception as exc:
        result["error"] = str(exc)

    result["http_ms"] = round(
        (time.monotonic() - started) * 1000,
        3,
    )

    result["_start"] = started

    return result


def percentile(values, fraction):
    if not values:
        return None

    values = sorted(values)

    position = (len(values) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(values) - 1)

    return values[lower] + (
        values[upper] - values[lower]
    ) * (position - lower)


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--url",
        default="http://127.0.0.1:8000",
    )

    parser.add_argument("--rate", type=float, default=1)
    parser.add_argument("--duration", type=int, default=10)
    parser.add_argument("--cameras", type=int, default=4)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--drain-timeout", type=int, default=60)
    parser.add_argument("--image", action="store_true")
    parser.add_argument("--media", type=Path)
    parser.add_argument("--output", default="benchmark-results")

    args = parser.parse_args()

    key = os.environ.get("DRONE_API_KEY")

    if not key:
        raise SystemExit("Set DRONE_API_KEY first.")

    if not 0 < args.rate <= 100:
        parser.error("Rate must be greater than 0 and at most 100.")

    if not 1 <= args.duration <= 600:
        parser.error("Duration must be between 1 and 600 seconds.")

    if not 1 <= args.workers <= 32:
        parser.error("Workers must be between 1 and 32.")

    if not 1 <= args.cameras <= 100:
        parser.error("Cameras must be between 1 and 100.")

    if args.image and args.media:
        parser.error("Use --image or --media, not both.")

    if args.drain_timeout < 1:
        parser.error("Drain timeout must be positive.")

    media = None

    if args.image:
        media = (
            "synthetic.png",
            "image/png",
            synthetic_png(),
        )

    elif args.media:
        mime = mimetypes.guess_type(args.media.name)[0]

        if mime not in (
            "image/jpeg",
            "image/png",
            "video/mp4",
        ):
            parser.error("Media must be JPEG, PNG or MP4.")

        if args.media.stat().st_size > 10 * 1024 * 1024:
            parser.error("Media must not exceed 10 MiB.")

        media = (
            "sample" + args.media.suffix.lower(),
            mime,
            args.media.read_bytes(),
        )

    total = max(1, int(args.rate * args.duration))

    print(f"Planned synthetic events: {total}")
    print(f"Target rate: {args.rate}/second")

    initial = request(
        args.url,
        key,
        "/statistics/throughput",
    )

    started = time.monotonic()

    futures = set()
    results = []
    skipped = 0

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=args.workers
    ) as executor:

        for index in range(total):
            target = started + index / args.rate

            delay = target - time.monotonic()

            if delay > 0:
                time.sleep(delay)

            finished = {
                f for f in futures if f.done()
            }

            for future in finished:
                results.append(future.result())

            futures -= finished

            if len(futures) >= args.workers:
                skipped += 1
                continue

            futures.add(
                executor.submit(
                    send_event,
                    args,
                    key,
                    index,
                    media,
                )
            )

        for future in concurrent.futures.as_completed(futures):
            results.append(future.result())

    ingestion_seconds = time.monotonic() - started

    after_ingestion = request(
        args.url,
        key,
        "/statistics/throughput",
    )

    accepted = [
        row for row in results if row["accepted"]
    ]

    pending = {
        row["event_id"]: row for row in accepted
    }

    deadline = time.monotonic() + args.drain_timeout

    while pending and time.monotonic() < deadline:
        for event_id in list(pending):
            if time.monotonic() >= deadline:
                break

            try:
                detection = request(
                    args.url,
                    key,
                    f"/detections/{event_id}",
                )

                row = pending.pop(event_id)
                row["stored"] = True

                row["retrieval_ms"] = round(
                    (time.monotonic() - row["_start"]) * 1000,
                    3,
                )

                for field in (
                    "received_at",
                    "queued_at",
                    "worker_received_at",
                    "persisted_at",
                ):
                    row[field] = detection.get(field)

            except urllib.error.HTTPError as exc:
                if exc.code != 404:
                    pending[event_id]["error"] = str(exc)

            except Exception as exc:
                pending[event_id]["error"] = str(exc)

        if pending:
            time.sleep(0.25)

    for row in pending.values():
        row["error"] = (
            row["error"] or "Not observed before timeout"
        )

    total_seconds = time.monotonic() - started

    http_latencies = [
        row["http_ms"]
        for row in accepted
    ]

    retrieval_latencies = [
        row["retrieval_ms"]
        for row in results
        if row["retrieval_ms"] is not None
    ]

    persistence_latencies = []

    for row in results:
        if row.get("persisted_at"):
            generated = datetime.fromisoformat(
                row["detected_at"].replace("Z", "+00:00")
            )

            persisted = datetime.fromisoformat(
                row["persisted_at"].replace("Z", "+00:00")
            )

            milliseconds = (
                persisted - generated
            ).total_seconds() * 1000

            if milliseconds >= 0:
                persistence_latencies.append(milliseconds)

        row.pop("_start", None)

    final = request(
        args.url,
        key,
        "/statistics/throughput",
    )

    stored = sum(row["stored"] for row in results)

    summary = {
        "data_type": "synthetic",
        "target_rate": args.rate,
        "planned_events": total,
        "submitted_events": len(results),
        "skipped_client_capacity": skipped,
        "accepted_events": len(accepted),
        "failed_requests": len(results) - len(accepted),
        "observed_stored_events": stored,
        "not_observed_events": len(accepted) - stored,
        "ingestion_seconds": ingestion_seconds,
        "total_seconds": total_seconds,
        "accepted_events_per_second": (
            len(accepted) / max(ingestion_seconds, 0.001)
        ),
        "observed_stored_events_per_second": (
            stored / max(total_seconds, 0.001)
        ),
        "average_http_ms": (
            statistics.mean(http_latencies)
            if http_latencies else None
        ),
        "minimum_persistence_ms": (
            min(persistence_latencies)
            if persistence_latencies else None
        ),
        "maximum_persistence_ms": (
            max(persistence_latencies)
            if persistence_latencies else None
        ),
        "average_persistence_ms": (
            statistics.mean(persistence_latencies)
            if persistence_latencies else None
        ),
        "p95_persistence_ms": percentile(
            persistence_latencies, 0.95
        ),
        "p99_persistence_ms": percentile(
            persistence_latencies, 0.99
        ),
        "p95_client_observation_ms": percentile(
            retrieval_latencies, 0.95
        ),
        "queue_before": initial.get("queue_ready_messages"),
        "queue_after_ingestion": after_ingestion.get(
            "queue_ready_messages"
        ),
        "queue_after_drain": final.get(
            "queue_ready_messages"
        ),
        "observation_note": (
            "Retrieval polling begins after ingestion, "
            "so client observation time includes waiting "
            "for the benchmark polling phase."
        ),
    }

    folder = Path(args.output)
    folder.mkdir(parents=True, exist_ok=True)

    run_id = datetime.now(timezone.utc).strftime(
        "%Y%m%d-%H%M%S"
    ) + "-" + uuid.uuid4().hex[:8]

    json_path = folder / f"{run_id}.json"
    csv_path = folder / f"{run_id}.csv"

    json_path.write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8",
    )

    columns = sorted({
        key
        for row in results
        for key in row
    })

    with csv_path.open(
        "w",
        newline="",
        encoding="utf-8",
    ) as output:

        writer = csv.DictWriter(
            output,
            fieldnames=columns,
        )

        writer.writeheader()
        writer.writerows(results)

    print(json.dumps(summary, indent=2))
    print(f"JSON: {json_path}")
    print(f"CSV: {csv_path}")


if __name__ == "__main__":
    main()
