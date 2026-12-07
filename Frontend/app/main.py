import argparse
import logging

import controller
import viewer
from config import VIDEO_API_URL

log = logging.getLogger("main")


def main() -> None:
    parser = argparse.ArgumentParser(description="CC driver station")
    parser.add_argument("--kiosk", action="store_true", help="open the stream full screen")
    parser.add_argument("--no-view", action="store_true", help="don't open the stream")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")

    controller.post_request(VIDEO_API_URL, "/stream/start", timeout=5.0)

    browser = None
    if not args.no_view:
        try:
            browser = viewer.open_stream(kiosk=args.kiosk)
        except OSError as exc:
            log.warning("Could not open the stream: %s", exc)

    try:
        controller.run(start_stream=False)
    except KeyboardInterrupt:
        pass
    finally:
        if browser:
            browser.terminate()


if __name__ == "__main__":
    main()