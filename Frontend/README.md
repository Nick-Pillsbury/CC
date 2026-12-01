# Frontend: Driver Station

Runs on a Windows PC. It reads an Xbox controller, sends drive commands to the car's API, and opens the car's camera stream in a browser window.

## Requirements

- Windows (the controller is read through the XInput API)
- Python 3.10+
- An Xbox controller (or any XInput controller), plugged in or paired
- Microsoft Edge or Google Chrome
- The PC on the same network as the car

The app only uses the Python standard library, so there is nothing to install to run it. `reqs.txt` only has pytest, for the tests.

## Running

From the `Frontend/app` folder:

```sh
python main.py            # opens the stream in a window and starts the controller
python main.py --kiosk    # opens the stream full screen (Alt+F4 to close)
python main.py --no-view  # controller only, no stream window
```

On launch the app asks the video service to start the stream. Press `Ctrl+C` to quit. The car is sent to neutral on exit.

You can also run the pieces on their own:

```sh
python controller.py      # controller only
python viewer.py          # stream window only
```

## Controls

| Input | Action |
|---|---|
| Left stick (left/right) | Steer |
| Right trigger | Forward (pressure sets speed) |
| Left trigger | Reverse |
| A | Start stream |
| B | Stop stream |
| X | Neutral. Hold it to keep the car stopped, sticks are ignored while held |

If the controller disconnects while the car is moving, the car is sent to neutral.

## Configuration

Set these environment variables to override the defaults:

| Variable | Default | What it does |
|---|---|---|
| `CAR_HOST` | `10.0.0.51` | The car's IP. The three URLs below are built from it |
| `CAR_API_URL` | `http://<CAR_HOST>:8002` | Car control API (controller-container) |
| `VIDEO_API_URL` | `http://<CAR_HOST>:8001` | Video service that starts/stops the stream |
| `STREAM_URL` | `http://<CAR_HOST>:8889/stream` | Page opened in the browser |
| `MAX_THROTTLE_US` | `350` | Largest motor pulse change sent at full trigger. Lower it to limit top speed |
| `STEER_INVERT` | `1` | Set to `0` if the wheels turn the opposite way from the stick |
| `BROWSER_PATH` | Edge, then Chrome | Browser to open the stream with |

If no browser is found, the app logs a warning and runs without the stream window.

PowerShell example:

```powershell
$env:CAR_HOST = "192.168.1.20"
$env:MAX_THROTTLE_US = "200"
python main.py
```

## How it works

| File | Role |
|---|---|
| `app/main.py` | Entry point. Starts the stream, opens the viewer, runs the controller loop |
| `app/config.py` | Car address and service URLs |
| `app/controller.py` | Polls the controller at 30 Hz and sends only the commands that changed |
| `app/viewer.py` | Finds Edge or Chrome and opens the stream in an app window or kiosk mode |

Each poll, the controller turns the stick and triggers into API calls on the car:

- Steering: `POST /steer?deg=<angle>`, from −45 to 45 (the car's limit)
- Throttle: `POST /forward?delta=<us>` or `POST /backward?delta=<us>`. Throttle is rounded to 10 µs steps so trigger jitter doesn't flood the API. `forward?delta=0` stops the motor without re-centering the steering.
- Neutral: `POST /neutral`
- Stream: `POST /stream/start` and `POST /stream/stop` on the video service

While the car is moving, the throttle command is resent every 0.2 s even if the trigger hasn't moved. The car's watchdog stops the motor if it hears nothing for 0.5 s, so a dropped connection or a crashed relay can't leave it driving.

If a car request fails, the controller resends the current steering and throttle on the next poll. Stream requests run in the background so they never stall steering or throttle.

## Tests

```sh
pip install -r reqs.txt
python -m pytest tests
```

The tests cover the controller logic and don't need a controller or a car.
