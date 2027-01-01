"""RA7 CONTROL main entry point.

Run with:
    python main.py

The existing application logic remains in app.py.
"""
import os
import traceback

import app


if __name__ == "__main__":
    try:
        app.main()
    except KeyboardInterrupt:
        print("\nShutdown")
        os._exit(0)
    except Exception as exc:
        print(f"Startup error: {exc}")
        traceback.print_exc()
