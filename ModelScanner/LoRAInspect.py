#!/usr/bin/env python3
"""Entry point for LoRAInspect; the code lives in the lorainspect/ package."""

import sys

from lorainspect.cli import main

if __name__ == "__main__":
    sys.exit(main())
