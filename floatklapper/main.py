"""PyInstaller entry point for FloatKlapper (see FloatKlapper.spec)."""

import sys

from floatklapper.app import main

if __name__ == "__main__":
    sys.exit(main())
