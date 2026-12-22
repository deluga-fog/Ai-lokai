"""Shared-namespace source sections for the legacy ``agent`` facade.

The application imports its stable API from ``agent``. The code sections here
are deliberately installed into that module's globals so downstream monkeypatches
of ``agent`` names continue to affect the moved implementations.
"""
