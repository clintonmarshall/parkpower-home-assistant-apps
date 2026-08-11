import sys
from pathlib import Path


EDGE_PACKAGE = Path(__file__).resolve().parents[1] / "parkpower_edge"
sys.path.insert(0, str(EDGE_PACKAGE))
