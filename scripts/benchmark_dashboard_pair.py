"""Paired diagnostic at 20 clients. Launch each arm in its own local process."""
import sys
from pathlib import Path
import benchmark_local_api as api

if __name__ == "__main__":
    parent = Path(sys.argv[1]).resolve()
    parent.mkdir(parents=True, exist_ok=False)
    api.PLAN = [("load20", 20, 6, 35)]
    routes = api.ROUTES.copy()
    for arm in ["without_dashboard", "mixed"]:
        api.ROUTES = routes.copy()
        if arm == "without_dashboard":
            del api.ROUTES["dashboard"]
        sys.argv[1:] = ["--output", str(parent/arm)]
        api.main()
