"""Drop all tables in data/kirana.db and reseed demo data."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from seed import seed  # noqa: E402

if __name__ == "__main__":
    seed(reset=True)
