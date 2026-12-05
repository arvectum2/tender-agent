"""Bounded, synthetic decoder interruption witnesses."""
import os
import sys
import time

import pytest

from scripts.research.technical_document_evidence import archive_stream


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
@pytest.mark.parametrize("mode", ["timeout", "overflow", "parent_exit"])
def test_interruption_stops_same_group_descendant(tmp_path, mode):
    ready = tmp_path / "ready"
    late = tmp_path / "late"
    child = (
        "from pathlib import Path;import sys,time;"
        "Path(sys.argv[1]).touch();time.sleep(1.8);Path(sys.argv[2]).touch()"
    )
    parent = """
import subprocess,sys,time
from pathlib import Path
subprocess.Popen([sys.executable, "-I", "-B", "-c", sys.argv[1], sys.argv[2], sys.argv[3]])
deadline=time.monotonic()+0.5
while not Path(sys.argv[2]).exists() and time.monotonic()<deadline:
 time.sleep(0.01)
assert Path(sys.argv[2]).exists()
if sys.argv[4]=="overflow":
 print("X"*200,flush=True)
elif sys.argv[4]=="parent_exit":
 sys.exit(0)
time.sleep(3)
"""
    with pytest.raises(ValueError, match="size bound" if mode == "overflow" else "timeout"):
        archive_stream([sys.executable, "-I", "-B", "-c", parent, child,
                        str(ready), str(late), mode], 64, timeout=1.0)
    assert ready.exists()
    # Even on the pre-fix implementation the synthetic child self-terminates.
    time.sleep(2.0)
    assert not late.exists()
