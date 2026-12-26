"""sessionview - a sidebar for tmux.

The tools are the scripts shipped under _data/ (bin, lib, config, tmux,
plugins, macos), laid out as in the repo. The one console script,
sessionview, runs _data/bin/sessionview, with SESSIONVIEW_ROOT pointing
there and SESSIONVIEW_PYTHON set to this interpreter (3.11+), so no tool
depends on which python3 comes first on PATH. Every other tool is reached
through it (`sessionview config`, `sessionview session`, ...), never by its
own name: whatever argv[0] says, this runs bin/sessionview.

An editable install (`uv tool install -e .` in a checkout) builds no _data/:
only a wheel has it. There the tools are the checkout's own, two levels up
from this file and laid out the same, so that is where this looks. Only when
the checkout has bin/sessionview: else DATA stays _data, so a wheel that lost
it names the folder that is missing.
"""
import os
import sys
from pathlib import Path

__version__ = "0.5.0"

PUBLIC = ("sessionview",)
HERE = Path(__file__).resolve().parent
CHECKOUT = HERE.parents[1]
DATA = HERE / "_data"
if not DATA.is_dir() and (CHECKOUT / "bin" / PUBLIC[0]).is_file():
    DATA = CHECKOUT


def main() -> None:
    tool = DATA / "bin" / PUBLIC[0]
    os.environ["SESSIONVIEW_ROOT"] = str(DATA)
    os.environ.setdefault("SESSIONVIEW_PYTHON", sys.executable)
    os.execv(str(tool), [str(tool), *sys.argv[1:]])
