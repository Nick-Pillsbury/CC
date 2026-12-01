# Video Capture and Streaming Container

Part of **CC — Cellular-Controlled Car**. This document covers the tools, design decisions, configuration, and architecture of the Video Capture and Streaming Container.

---

## Overview

This stack runs on the car's Raspberry Pi 5 and consists of two containers:

- **video-api**: a FastAPI service that starts and stops FFmpeg. FFmpeg captures video from a USB webcam, encodes it to H.264, and publishes it to MediaMTX.
- **camera-mediamtx**: ingests the RTSP feed from FFmpeg (locally) and serves it to the driver over **WebRTC**.

The stream reaches the driver through the **WireGuard tunnel** over the car's cellular connection. The design priority is **lowest possible latency for a single driver**. Multi-viewer scaling was intentionally dropped in favor of speed.

The Frontend calls this API directly to start and stop the stream. The Master API can do the same through its `/api/v1/video/*` routes.

---

## Functionality

This container is responsible for:

- Capturing live video from a USB webcam (MJPEG, 1920x1080 @ 30 fps)
- Encoding video to H.264 (tuned for low latency)
- Streaming video via WebRTC to the Frontend
- Starting and stopping the stream on request, and reporting whether it is running

---

## Tools and Technology Stack

### 1. Python FastAPI
Matches the other services so all of them use the same patterns. Easy to develop and maintain, and well supported.

### 2. FFmpeg
Captures from V4L2, encodes H.264 with low-latency tuning, and publishes over RTSP.

### 3. MediaMTX
- Built-in WebRTC (WHEP) support, so the Frontend can play the stream in a browser with no extra client
- Low resource usage (important on a Raspberry Pi)
- Ingests RTSP from FFmpeg and re-serves it over WebRTC

### 4. WebRTC
- Designed for sub-200 ms latency, which matters when driving
- Media runs over UDP, which handles cellular jitter and packet loss better than TCP-based protocols
- Plays natively in browsers

### 5. RTSP (local ingest only)
FFmpeg publishes to MediaMTX over RTSP on the Pi itself, so this hop adds no meaningful latency. The latency-sensitive leg is the WebRTC connection over cellular.

- **Ingest URL:** `rtsp://127.0.0.1:8554/stream`
- RTSP is bound to `127.0.0.1` and is not reachable from other devices.

### 6. H.264
High compression efficiency, low bandwidth, and wide WebRTC support. WebRTC does not carry MJPEG, so the camera's MJPEG output is always transcoded to H.264.

### 7. WireGuard
Carries the stream and API traffic between the car and the rest of the system over the cellular network. Encrypted, and reachable from anywhere with cell coverage. Viewers are WireGuard peers and connect directly to the Pi's tunnel IP.

### 8. Docker
- Hardware device access (`/dev/video0`)
- Service isolation between system components
- Consistent environment across development and deployment

---

## Camera Input

The webcam outputs **MJPEG at 1920x1080 @ 30 fps** (discrete, 0.033 s interval). It is connected over USB 2 (480M), which is more than enough for compressed MJPEG, so a USB 3 port is not required.

Check what your camera supports:

```bash
v4l2-ctl --list-devices
v4l2-ctl -d /dev/video0 --list-formats-ext
```

A UVC camera usually creates two device nodes. The first (`/dev/video0`) is the capture node, the second is metadata.

---

## Encoding on the Raspberry Pi 5

The Pi 5 has **no hardware H.264 encoder**, so encoding is done in software (x264) on the CPU. The settings below keep latency low:

| Setting | Value | Why |
|---|---|---|
| Input format | `mjpeg`, `VIDEO_SIZE` @ `FRAMERATE` | What the camera provides natively |
| Preset | `veryfast` | Low encode time with better quality than `ultrafast` |
| Tune | `zerolatency` | Disables lookahead and frame reordering |
| Profile | `main` | Supported by browser WebRTC |
| B-frames | `-bf 0` | No frame reordering, lowest latency |
| Keyframe interval | `-g` = frame rate (~1 second) | Fast recovery after packet loss |
| Repeat headers | `repeat-headers=1` | SPS/PPS on every keyframe so viewers can join mid-stream |
| Timestamps | `-use_wallclock_as_timestamps 1` | Avoids V4L2 MJPEG timestamp drift |
| Bitrate | `BITRATE` cap, `BUFSIZE` buffer | Limits bandwidth on cellular |

The command the API runs, with the values from `docker-compose.yml`:

```bash
ffmpeg -loglevel error \
  -fflags nobuffer -flags low_delay -use_wallclock_as_timestamps 1 \
  -f v4l2 -input_format mjpeg -video_size 1920x1080 -framerate 30 \
  -i /dev/video0 -an \
  -c:v libx264 -preset veryfast -tune zerolatency \
  -profile:v main -pix_fmt yuv420p \
  -g 30 -bf 0 -x264-params repeat-headers=1 \
  -b:v 6M -maxrate 6M -bufsize 6M \
  -f rtsp -rtsp_transport tcp rtsp://127.0.0.1:8554/stream
```

**If CPU use or bandwidth is too high**, lower the load with environment variables:

- `VIDEO_SIZE=1280x720` cuts encode cost and bitrate needs significantly
- `BITRATE=1.5M` for weak cellular signal

---

## Stream Architecture

```plaintext
      USB Webcam (/dev/video0, MJPEG 1080p30)
                    ↓
        FFmpeg (x264, low-latency)
                    ↓
        RTSP (local, 127.0.0.1:8554)
                    ↓
                 MediaMTX
                    ↓
        WebRTC over WireGuard
        (cellular connection)
                    ↓
        Frontend (Driver view)
```

---

## API Reference

The service listens on port `8001`.

| Method | Endpoint | Response |
|---|---|---|
| `POST` | `/stream/start` | `{"status": "started"}` or `{"status": "already running"}`. Returns `500` if FFmpeg exits within 1 s of launch (camera busy, unsupported format) |
| `POST` | `/stream/stop` | `{"status": "stopped"}` or `{"status": "not running"}` |
| `GET` | `/status` | `{"stream": "running"}` or `{"stream": "stopped"}` |

Notes:

- **The stream must be started before anyone can watch it.** The WebRTC page loads with no stream, but no video appears until `POST /stream/start` is called. The Frontend does this on launch.
- If FFmpeg crashes later (for example, the camera is unplugged), `/status` reports `stopped` and `POST /stream/start` launches it again.
- FFmpeg is stopped when the API shuts down.
- The API has **no authentication**. Access control is the WireGuard tunnel, so only give the tunnel to trusted peers.

---

## Deployment

### Project layout

```
video-container/
├── Dockerfile
├── mediamtx.yml
├── reqs.txt            # runtime dependencies (pinned)
├── pytest.ini
├── app/                # everything here is copied into the image
│   ├── main.py         # HTTP API (routes only)
│   ├── stream.py       # FFmpeg process management
│   ├── models.py       # API response models
│   └── config.py       # settings from environment variables
└── tests/
    ├── test_offline.py     # no hardware needed, FFmpeg is faked
    └── test_deployment.py  # runs against the live containers
```

### Tests

```bash
pip install -r reqs.txt

# Offline: runs anywhere
pytest tests/test_offline.py

# Deployment: hits the running containers (starts the real stream, then restores its previous state)
VIDEO_API_URL=http://10.0.0.51:8001 MEDIAMTX_URL=http://10.0.0.51:8889 pytest tests/test_deployment.py
```

### Services

Both services use `network_mode: host`. The API talks to MediaMTX at `127.0.0.1:8554`, and WebRTC needs UDP ports, so host networking is the simplest setup.

| Service | Container | Image | Ports (host) |
|---|---|---|---|
| `camera-mediamtx` | `mediamtx-container` | `bluenviron/mediamtx:latest` | `8889/tcp` (WebRTC signaling), `8189/udp` (WebRTC media), `8554/tcp` (RTSP, localhost only) |
| `video-api` | `video-api-container` | built from `Dockerfile` | `8001/tcp` (API) |

### Configuration (environment variables)

Set these on `video-api` in the root `docker-compose.yml`.

| Variable | Code default | Compose value | Description |
|---|---|---|---|
| `CAMERA_DEVICE` | `/dev/video0` | `/dev/video0` | Camera device path |
| `VIDEO_SIZE` | `1920x1080` | `1920x1080` | Capture resolution |
| `FRAMERATE` | `30` | `30` | Capture frame rate (also sets keyframe interval) |
| `BITRATE` | `3M` | `6M` | Video bitrate cap |
| `BUFSIZE` | `1500k` | `6M` | Encoder buffer size |
| `RTSP_PORT` | `8554` | `8554` | Local RTSP ingest port |

### MediaMTX key settings

From `mediamtx.yml`:

```yaml
rtspAddress: 127.0.0.1:8554          # local ingest only
webrtcAddress: 10.0.0.51:8889
webrtcLocalUDPAddress: 10.0.0.51:8189
webrtcIPsFromInterfaces: no          # don't advertise cellular/LAN IPs
webrtcAdditionalHosts: [10.0.0.51]   # the only address clients should try

paths:
  stream:
    source: publisher
```

`10.0.0.51` is the Pi's WireGuard IP. `webrtcAdditionalHosts` is the address the viewer's browser is told to send WebRTC media to, so it must be the Pi's tunnel address. Because MediaMTX binds to that address, WireGuard must be up before MediaMTX starts; `restart: unless-stopped` retries until it is.

### Run

From the repo root:

```bash
docker compose up -d --build camera-mediamtx video-api
docker compose logs -f video-api
```

### Stable camera path

`/dev/video0` can change between reboots or when the camera is replugged. For a fixed path, map the stable symlink from the host while keeping `/dev/video0` inside the container:

```yaml
devices:
  - /dev/v4l/by-id/usb-YourCamera-video-index0:/dev/video0
```

Find the right name with `ls -l /dev/v4l/by-id/`.

---

## Viewing the Stream

The viewer must be connected to the WireGuard tunnel.

| Method | URL |
|---|---|
| Browser (WebRTC player) | `http://10.0.0.51:8889/stream` |
| WHEP endpoint | `http://10.0.0.51:8889/stream/whep` |

RTSP viewers (VLC, ffplay) are not enabled. To use them, set `rtspAddress: :8554` in `mediamtx.yml` and restart MediaMTX. This exposes RTSP to the whole tunnel.

---

## Troubleshooting

**Page loads but no video**

1. Confirm the stream is running: `curl http://10.0.0.51:8001/status`. If it is stopped, call `curl -X POST http://10.0.0.51:8001/stream/start`.
2. Watch MediaMTX logs while opening the page: `docker compose logs -f camera-mediamtx`.
   - `no stream is available on path 'stream'` means the stream was not started.
   - `peer connection established` followed by `closed` means ICE or UDP is failing.
3. WebRTC media is UDP, so SSH working over the tunnel does not prove media will. If UDP is blocked, enable the TCP fallback in `mediamtx.yml` and restart:
   ```yaml
   webrtcLocalTCPAddress: 10.0.0.51:8189
   ```
4. Packets larger than the tunnel MTU are dropped silently. Set `MTU = 1280` in the `[Interface]` section of the Pi and viewer WireGuard configs.
5. In Chrome, open `chrome://webrtc-internals` and check that `10.0.0.51:8189` appears among the ICE candidates.

**Stream fails to start (`500` from `/stream/start`)**

- Check FFmpeg's error in `docker compose logs video-api`.
- Camera busy or wrong format: confirm the camera lists MJPG at the configured size with `v4l2-ctl --list-formats-ext`.
- Camera not found: check `ls /dev/video*` and the `devices:` entry in the compose file.

**High CPU**

- Check with `htop` while streaming. Reduce `VIDEO_SIZE` to `1280x720` if needed.

---

## Docker Commands

> Container Controls
> ```
> docker start <container>
> docker stop <container>
> docker restart <container>
> docker rm <container>
> docker logs <container>
> docker exec -it <container> bash
> ```
>
> List containers
> ```
> docker ps
> ```
>
> Compose
> ```
> docker compose up -d
> docker compose down
> docker compose restart
> docker compose logs -f
> ```
