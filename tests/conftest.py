import os
import sys
from pathlib import Path

os.environ.setdefault("SCRAPER_FAST", "1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
