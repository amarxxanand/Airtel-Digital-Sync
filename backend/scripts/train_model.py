"""CLI: train the propensity model and write the artifact + model card."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ml.train import card_path, train  # noqa: E402

if __name__ == "__main__":
    card = train()
    print(json.dumps({"version": card["model_version"], "metrics": card["metrics"], "tiers_oof": card["tiers_oof"]}, indent=2))
    print("model card:", card_path())
