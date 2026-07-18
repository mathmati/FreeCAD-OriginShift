# SPDX-License-Identifier: MIT
"""App-side entry for the namespace-package addon loader.

OriginShift registers nothing on the App side (no observers, no document
hooks); it acts only on explicit command invocation. This file exists so
both loader layouts find a correctly capitalised ``Init.py``: a
lowercase-only name is never executed on Linux.
"""
