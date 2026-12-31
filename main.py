import os
import sys
import threading

# Keep imports and project files relative to this file.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE_DIR)
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

def main():
    try:
        import app as project

        print("\\n[RA7] Starting Free Fire project...")
        print(f"[RA7] Project directory: {BASE_DIR}")

        accounts_file = os.path.join(BASE_DIR, "accounts.json")
        if not os.path.isfile(accounts_file):
            print("[RA7] WARNING: accounts.json was not found.")
        else:
            print("[RA7] accounts.json found.")

        # Start the account workers once, then serve the existing API.
        threading.Thread(
            target=project.start_accounts,
            name="account-loader",
            daemon=True
        ).start()

        host = "0.0.0.0"
        port = int(os.environ.get("PORT", "5019"))
        print(f"[RA7] API listening on {host}:{port}")
        project.app.run(
            host=host,
            port=port,
            debug=False,
            threaded=True,
            use_reloader=False
        )

    except KeyboardInterrupt:
        print("\\n[RA7] Shutdown requested.")
    except Exception as exc:
        print(f"[RA7] Startup failed: {type(exc).__name__}: {exc}")
        raise

if __name__ == "__main__":
    main()
