"""Entry point used for the Windows .exe build (PyInstaller needs a script outside the package)."""
from folio.app import main

if __name__ == "__main__":
    main()
