"""CLI: compute business insights from smb_leads.csv -> data/ground_truth/leads_insights.json."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.data import ground_truth_path  # noqa: E402
from app.ml.insights import INSIGHTS_FILE, write_insights  # noqa: E402

if __name__ == "__main__":
    d = write_insights()
    print("wrote", ground_truth_path(INSIGHTS_FILE))
    print(json.dumps({"funnel": [(f["stage"], f["leads"]) for f in d["funnel"]], "kpis": d["kpis"]}, indent=1))
