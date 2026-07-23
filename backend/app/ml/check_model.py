"""Exit 0 if the on-disk model loads and matches the current feature schema.

Used by the Docker entrypoint to decide whether startup can skip retraining:

    python -m app.ml.check_model && echo "model OK" || python -m app.ml.train

``Predictor.load`` already enforces feature-name and feature-version
compatibility, so "loaded" implies "servable".
"""

from __future__ import annotations

import sys

from app.core.logging import configure_logging
from app.ml.predictor import Predictor


def main() -> int:
    configure_logging()
    predictor = Predictor()
    predictor.load()
    return 0 if predictor.loaded else 1


if __name__ == "__main__":
    sys.exit(main())
