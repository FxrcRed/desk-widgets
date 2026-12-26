"""Import the existing health sources under a private package name."""
from pathlib import Path

__path__.append(str(Path(__file__).resolve().parents[2] / "health-widget"))
