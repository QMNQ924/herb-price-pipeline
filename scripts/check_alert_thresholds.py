"""Compare simple magnitude screens on exactly the same observed change days."""
import argparse
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path

from run_alert_study import save_csv, metrics


def check(study, output):
    manifest = json.loads((study / "manifest.json").read_text("utf8"))
    raw = (study / "cases.json").read_bytes()
    if sha256(raw).hexdigest() != manifest["cases.json"]:
        raise ValueError("case snapshot has changed")
    cases = json.loads(raw)
    rows = []
    for name, threshold in [("daily-returns-v1", None), ("3sigma_with_5pct_floor", None),
                            ("magnitude", 3), ("magnitude", 4), ("magnitude", 5),
                            ("magnitude", 6), ("magnitude", 8)]:
        def predicts(r):
            if threshold is None:
                return r["hit"] if name == "daily-returns-v1" else "3sigma" in r["rules"]
            baseline = Decimal(str(r["previous"]))
            return abs(Decimal(str(r["price"]))-baseline)*100 >= threshold*baseline

        for key in ["persistent", "retention"]:
            pairs = []
            unchanged = 0
            for r in cases:
                if r["after"] is None:
                    continue
                this = r["persistent"] if key=="persistent" else r["state"]=="retained"
                pairs.append((predicts(r), this))
                unchanged += r["price"] == r["after"]
            rows.append(dict(screen=name, threshold_pct=threshold or 5, target=key,
                             differing_decisions=sum(predicts(r)!=r["hit"] for r in cases),
                             same_price_after_7d=unchanged, **metrics(pairs)))
    if output.exists():
        raise FileExistsError(output)
    save_csv(output, rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    check(args.study, args.output)
