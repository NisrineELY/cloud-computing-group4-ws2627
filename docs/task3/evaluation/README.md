# Backend Performance Evaluation

## Test information

- Date: 1 December 2026
- Project: Cloud Computing Group 4
- Backend version: 4
- Infrastructure: Raspberry Pi Docker Swarm cluster
- API replicas: 2
- Worker replicas: 2
- Message broker: RabbitMQ cluster
- Database: PostgreSQL
- Media storage: SeaweedFS
- Monitoring: Prometheus and Grafana

## Objective

Evaluate backend reliability, detection processing latency,
throughput and media storage under increasing synthetic workloads.

## Benchmark scenarios

| Scenario | Cameras | Target events/s | Duration | Planned events | Media |
|---|---:|---:|---:|---:|---|
| Baseline | 1 | 1 | 20s | 20 | No |
| Low load | 2 | 2 | 30s | 60 | No |
| Medium load | 4 | 5 | 30s | 150 | No |
| High load | 4 | 10 | 30s | 300 | No |
| Image load | 4 | 2 | 30s | 60 | PNG |

## Results

| Scenario | Accepted | Stored | Failed | Success rate |
|---|---:|---:|---:|---:|
| Baseline | 20 | 20 | 0 | 100% |
| Low load | 60 | 60 | 0 | 100% |
| Medium load | 150 | 150 | 0 | 100% |
| High load | 300 | 300 | 0 | 100% |
| Image load | 60 | 60 | 0 | 100% |
| Total | 590 | 590 | 0 | 100% |

## Latency measurements

All values are in milliseconds.

| Scenario | Average HTTP | Minimum persistence | Average persistence | P95 | P99 | Maximum |
|---|---:|---:|---:|---:|---:|---:|
| Baseline | 101.94 | 124.19 | 190.37 | 248.25 | 731.12 | 851.84 |
| Low load | 95.02 | 118.87 | 150.20 | 195.74 | 200.58 | 202.64 |
| Medium load | 97.14 | 117.67 | 149.56 | 193.71 | 213.45 | 232.24 |
| High load | 98.40 | 119.59 | 149.63 | 221.41 | 379.95 | 458.32 |
| Image load | 237.06 | 198.28 | 292.99 | 500.36 | 1284.94 | 1756.82 |

## Throughput

| Scenario | Target events/s | Accepted events/s | Observed stored events/s |
|---|---:|---:|---:|
| Baseline | 1 | 1.047 | 0.961 |
| Low load | 2 | 2.027 | 1.758 |
| Medium load | 5 | 5.015 | 3.584 |
| High load | 10 | 10.008 | 5.642 |
| Image load | 2 | 2.004 | 1.738 |

The observed storage throughput includes the retrieval polling phase.
It must not be interpreted as the maximum database write throughput.

## RabbitMQ queue monitoring

| Scenario | Before ingestion | After ingestion | After drain |
|---|---:|---:|---:|
| Baseline | 0 | 0 | 0 |
| Low load | 0 | 0 | 0 |
| Medium load | 0 | 0 | 0 |
| High load | 0 | 0 | 0 |
| Image load | 0 | 0 | 0 |

## Findings

- All 590 planned synthetic events were submitted and stored.
- No failed requests or skipped client submissions were reported.
- Average persistence latency remained approximately 150 ms
  between two and ten events per second without media.
- All five scenarios achieved their target acceptance rates.
- Image processing increased average persistence latency
  compared with the non-media low-load scenario.
- No queued messages remained at the measured checkpoints.
- Both API replicas were monitored individually.
- Camera heartbeat registration was tested successfully.
- Image upload and retrieval were verified using SHA-256 hashes.
- Existing monitoring jobs remained operational.

## Measurement limitations

- The workload consists of synthetic detections, not actual camera footage.
- The image workload uses generated PNG files.
- Tests lasted between 20 and 30 seconds of event submission.
- These results do not establish maximum sustained cluster capacity.
- Node4 clock synchronization could not be independently verified.
- Persistence timestamps represent insertion rather than the exact commit time.
- Queue depth was sampled at specific checkpoints.
- Client observation latency includes delayed retrieval polling.
- Image and non-image workloads used different client concurrency
  and camera counts.
- Fault tolerance was not independently retested in this evaluation.

## Raw evaluation data

Each scenario directory contains its original JSON summary and CSV records.

- baseline/
- low-load/
- medium-load/
- high-load/
- image-load/

The downloaded files were checked against their JSON summaries.
A total of 590 CSV records was verified.

## Conclusion

Backend version 4 successfully processed all five planned workloads
without reported event loss or failed requests.

The highest tested workload achieved approximately ten accepted events
per second while maintaining an average persistence latency of 149.63 ms.

The results provide a preliminary performance evaluation of the
integrated backend and monitoring infrastructure.
