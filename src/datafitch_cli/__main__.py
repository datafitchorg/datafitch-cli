"""Lets ``python -m datafitch_cli`` work where the ``datafitch`` script is not on PATH."""
import sys

from .cli import main

sys.exit(main())
