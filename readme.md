# CC — Cellular-Controlled Car
 
A cellular-enabled RC car run by a Raspberry Pi, driven remotely from anywhere with cell coverage. The driver wears a Meta Quest (HDMI passthrough) and steers with an Xbox controller while watching the car's live camera feed.
 
## How It Works
 
The system has four modular parts:
 
| Component | What it does |
|---|---|
| **Hardware Control Container** | Controls the steering servo and drive motor. Handles motion smoothing, calibration, speed presets, and safety limits (e-stop, max steering angle, request rate limits). |
| **Video Capture & Streaming Container** | Captures the camera, streams it live over the internet, records video, and reports stream health. |
| **Master API** | Central orchestrator. Routes commands, enforces a state machine, allows only one driver at a time (session tokens), and logs telemetry. |
| **Frontend** | Windows driver station. Relays the Xbox controller to the car and opens the live stream in a browser window, which the driver sees in the Quest through HDMI passthrough. Planned: a spectator view and on-screen steering, speed, and recording status. |

## Repository Layout

| Folder | Contents |
|---|---|
| [`controller-container/`](controller-container/) | Hardware control API: steering servo and drive motor over a PCA9685 PWM board (port 8002) |
| [`video-container/`](video-container/) | Camera capture, WebRTC streaming through MediaMTX, and recording (API on port 8001, stream on 8889). See its [README](video-container/Readme.md) |
| [`master-container/`](master-container/) | Master API: command routing, state machine, driver lease, and telemetry. Design notes are in [`Files/`](master-container/Files/) |
| [`Frontend/`](Frontend/) | Driver station: Xbox controller relay and stream viewer. See its [README](Frontend/README.md) |
| [`Physical_Build_Info/`](Physical_Build_Info/) | [Hardware build](Physical_Build_Info/readme.md): parts, wiring, power, and assembly |
| [`System_Setup_Info/`](System_Setup_Info/) | [Software and network setup](System_Setup_Info/readme.md): Raspberry Pi OS, I2C, cellular hotspot, and WireGuard |
| [`docker-compose.yml`](docker-compose.yml) | Runs the containers on the car's Pi |
| [`CC_Proposal.pdf`](CC_Proposal.pdf) | Original project proposal |

## Getting Started

1. **Build the car:** follow the [Physical Build Documentation](Physical_Build_Info/readme.md).
2. **Set up the Pi and network:** follow the [System Setup Documentation](System_Setup_Info/readme.md).
3. **Start the containers on the Pi**, from the repo root:
   ```sh
   docker compose up -d --build
   ```
4. **Drive from a Windows PC:** plug in an Xbox controller, then from `Frontend/app` run:
   ```sh
   python main.py
   ```
   Set `CAR_HOST` if the car isn't at `10.0.0.51`. See the [Frontend README](Frontend/README.md) for controls and settings.

## Tech Stack

- **Raspberry Pi 5** + Python (motor control, video capture/streaming)
- **FastAPI** (Master API, controller API, video API)
- **MediaMTX** + **FFmpeg** (WebRTC live stream)
- **Controller-relay script** (Xbox input through XInput → car control API)
- **Meta Quest** in HDMI passthrough (driver display)
- **Docker** for containers, **WireGuard** for networking
## Milestones
 
| When | Goal |
|---|---|
| Sept – early Oct | Pi, WireGuard, and Git repo setup; research tools; initial design docs |
| End of Oct | Basic wiring and test setup; servo/motor movement; static video stream; skeleton API; controller inputs hitting mock API |
| End of Nov | Core functionality: motor/servo control, live streaming and recording, state machine, single-user control, live status in frontend |
| End of Dec | All features finished and polished: safety limits, e-stop, session tokens, telemetry, spectator/driver modes, gamification |
| Presentation day | Working demo and final documentation |
 
## Team
 
| Name | Role | Email |
|---|---|---|
| Nick Pillsbury | Lead | pillsn@rpi.edu |
| Mark Evans | Contributor | evansm2@rpi.edu |
| Keith Wilfert | Contributor | wilfek@rpi.edu |