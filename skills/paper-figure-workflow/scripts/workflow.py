"""Run directly from an installed Skill; all imports are relative to this directory."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')
from paperfigure.cli import main

if __name__ == '__main__':
    raise SystemExit(main())
