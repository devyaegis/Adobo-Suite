"""Entry point used for the Windows .exe build (PyInstaller needs a script outside the package).

`Kulo.exe --kulo-worker <module> ...` runs a background worker (OCR, printing) instead of the window: the
frozen build has no Python to start them with (see kulo.render.worker_command)."""
import sys

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--kulo-worker":
        from kulo.render_worker import run_frozen_worker
        sys.exit(run_frozen_worker(sys.argv[2:]))
    from kulo.app import main
    main()
