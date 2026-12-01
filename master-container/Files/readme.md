# Master container

The Master API runs on port 8000 and sends steering, motor, and stream
commands to the existing Controller and Video APIs. The Docker image uses
real HTTP connections by default. No code changes are needed in those containers.

On startup, Master checks both services and enters `READY` when they respond.
It also checks them every second while running. If either becomes unavailable
during a driving lease, Master revokes control, latches emergency stop, and
attempts neutralization.
If either service starts later, requesting a control lease checks again.
You do not need to call a health endpoint before driving.
`GET /ping` returns `{"status":"ok"}`; it checks the Master process only.

## Deploy and test on the Pi

From the project root on the Pi, rebuild and restart only Master:

```bash
cd /home/nick/CC
docker compose up -d --build --no-deps --wait master-api
```

Controller and Video must already be running. The initial image build may need
internet access to obtain Python and packages.

To run the offline tests after building the image:

```bash
python3 /home/nick/CC/master-container/offline_test.py --docker
```

This uses the existing `master-api-image:latest` image for dependencies and
tests the uploaded source with simulated Controller and Video services. It
does not pull images, publish ports, access devices, or contact the running
stack. Docker networking is disabled. Use `--image IMAGE_NAME` if your image
has a different name.

On a computer where `requirements.txt` is already installed, you can also run
`python offline_test.py` from `master-container`. Tests cover motion forwarding,
leases, expiry, emergency stop, video commands, telemetry, and startup recovery.
A passing offline test does not prove physical movement, camera output, or Pi
networking.

## Server connections

The root `docker-compose.yml` uses these connections:

| Service | How the Master reaches it |
| --- | --- |
| Controller (`controller-api`) | Docker network, `http://controller-api:8002` |
| Video (`video-api`, host networking) | Host gateway, `http://host.docker.internal:8001` |
| Master (`master-api`) | Published port `8000` |

The root Compose file already sets HTTP mode, the two URLs, the host gateway
mapping, and the history volume. To check Master after a deploy:

```bash
cd /home/nick/CC
docker compose up -d --build --no-deps --wait master-api
docker compose logs --tail=50 master-api
curl http://127.0.0.1:8000/ping
curl http://127.0.0.1:8000/api/v1/health/ready
```

## Endpoints and code

Open `http://SERVER_WIREGUARD_IP:8000/docs` for request schemas.

| Master endpoint | Behavior |
| --- | --- |
| `GET /ping` | Master reachability |
| `GET /api/v1/health/ready` | Checks both services; returns `503` with component details when unavailable |
| `POST /api/v1/control/lease` | Takes `{"client_id":"driver"}` and grants one driver control |
| `POST /api/v1/control/lease/heartbeat` | Renews control using `X-Control-Lease` |
| `PUT /api/v1/control/motion` | Requires lease; sends Controller `/steer` and `/forward`, `/backward`, or `/neutral` |
| `DELETE /api/v1/control/lease` | Requires lease; sends `/neutral` and releases control |
| `POST /api/v1/control/emergency-stop` | Invalidates control and sends `/neutral` |
| `POST /api/v1/control/emergency-stop/reset` | Checks dependencies and sends neutral before clearing the latch |
| `GET /api/v1/video/status` | Calls Video `/status` |
| `POST /api/v1/video/stream/start` | Calls Video `/stream/start` |
| `POST /api/v1/video/stream/stop` | Calls Video `/stream/stop` |
| `GET /api/v1/telemetry` | Combines controller state and video status |
| `GET /api/v1/telemetry/history` | Saved telemetry samples |
| `WS /api/v1/telemetry/ws` | Live samples for spectators |
| `GET /api/v1/system/events` | Saved request outcomes, errors, and state changes |
| `GET /api/v1/system/monitoring` | Background polling status and latest dependency checks |
| `GET /api/v1/video/recordings/current` | Recording status or `unsupported` for the current Video API |
| `POST /api/v1/video/recordings` | Requires lease and a UUID `request_id`; forwards a recording start |
| `DELETE /api/v1/video/recordings/{recording_id}` | Requires lease; stops that recording only |

For frontend integration, motion contains `steering` and `throttle` in [-1, 1],
an increasing `sequence`, and a `client_sent_at` timestamp. Renew the lease
every 0.5 seconds during driving; motion itself does not renew it. The default
lease expires after two seconds. Startup and lease acquisition handle readiness
automatically.

Read the implementation in this order:

1. `master_api/main.py`: registers routes and selects HTTP or mock clients.
2. `master_api/api/control.py` and `api/video.py`: public endpoints.
3. `master_api/clients/http.py`: actual outgoing HTTP requests.
4. `master_api/lease.py`: ownership, sequence checks, and stop requests.
5. `master_api/dependencies.py` and `journal.py`: background monitoring and history.

## History and live telemetry

The Compose file mounts a Docker volume at `/data`. Master saves events
and telemetry in `/data/master-history.sqlite3`, retaining the newest 10,000 of
each. The volume survives a Master restart or rebuild. Direct Python runs use
in-memory history unless `MASTER_API_HISTORY_PATH` is set.

Events include state transitions, dependency changes, request outcomes, and
downstream errors. Request bodies, query strings, lease tokens, and authorization
headers are not stored. Responses include `X-Request-ID` to find the corresponding
request event. History endpoints accept `after` (the last returned row ID) and
`limit` (1–1000); use `next_after` for the next page. Rows are oldest first.

Telemetry is sampled every second and pushed to WebSocket viewers. Slow viewers
receive the latest sample. When a component fails, its previous value is retained
and listed in `stale_components`; `observed_at` keeps the last successful fetch
time. With no previous sample the value is null. These timestamps describe Master
fetches, not sensor sampling times. Clients must check the stale flags. A snapshot
can return HTTP 200 with stale data; readiness still returns 503 on dependency failure.

Configure the polling interval with `MASTER_API_MONITOR_INTERVAL_SECONDS` and
retention with `MASTER_API_HISTORY_LIMIT`. Monitoring reports disk-write failures
without preventing a stop request.

## Recording integration

The current Video service only supports streaming. Master now has recording
routes, but actual recording requires its owner to implement the contract in
[VIDEO_RECORDING_CONTRACT.md](VIDEO_RECORDING_CONTRACT.md). Until then, recording
status is `unsupported` and recording mutations return HTTP 501. No Controller
or Video changes are included in this Master update.

Use the active `X-Control-Lease` for recording mutations. Send a fresh UUID as
`request_id` when starting; reuse it when retrying the same request. Stop using
the returned `recording_id`. After an ambiguous timeout, Master checks recording
status once instead of blindly repeating the command. Idempotency and persistent
video files are the Video service's responsibility.

## Configuration and limits

The Docker image and the root Compose file enable HTTP mode. Running Python
directly defaults to mocks unless `MASTER_API_CLIENT_MODE=http` is set.
Set `MASTER_API_CLIENT_MODE=mock` explicitly to use mocks in Docker.

Controller HTTP deadlines default to 0.5 seconds per phase. Video start/stop
use an 8-second read timeout because the Video API waits for ffmpeg. These
longer waits do not change controller deadlines.

Use one Uvicorn worker and one Master instance: leases live in process memory.
The API has no user authentication; keep access limited to trusted WireGuard
peers. Lease expiry, release, shutdown with an active lease, and failed motion
attempt neutralization. They cannot stop hardware across a broken network or
after the Master is killed. The Controller has its own watchdog for that: it
returns the motor to neutral if no drive command arrives for 0.5 seconds, so a
Master client must send motion at least that often while the car is moving.
Set `WATCHDOG_TIMEOUT_S` on the controller container to change the timeout, or
`0` to turn it off.
Heartbeat renewal alone does not detect a frozen joystick. These are bench-test
safeguards, not a verified complete driving safety system.

## Local checks

```bash
cd master-container
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m uvicorn master_api.main:app
```

Tests exercise API routes and HTTP adapters with simulated peers. They do not
verify Raspberry Pi devices, WireGuard routing, or physical car movement.
