"""Tests run without network or real keys, in a throwaway home folder (so your real settings are never touched)."""
import os
import sys
import tempfile
from pathlib import Path

os.environ["HOME"] = tempfile.mkdtemp(prefix="earful-test-")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
