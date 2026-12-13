"""Limits shared by recipe search, export, and the HTTP API."""

# Bounds the three-component recipe grid to 69,256 candidates at 5% steps.
MAX_FILAMENTS = 16

# Compressed 3MF bytes accepted by the reader and HTTP upload endpoints.
MAX_MODEL_BYTES = 64 * 1024 * 1024
