"""Network settings. Set CAR_HOST to point everything at a different car."""

import os

CAR_HOST = os.getenv("CAR_HOST", "10.0.0.51")

CAR_API_URL = os.getenv("CAR_API_URL", f"http://{CAR_HOST}:8002")
VIDEO_API_URL = os.getenv("VIDEO_API_URL", f"http://{CAR_HOST}:8001")
STREAM_URL = os.getenv("STREAM_URL", f"http://{CAR_HOST}:8889/stream")
