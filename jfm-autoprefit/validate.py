"""Build the experiment bytecode and run its entire self-check suite."""
from pathlib import Path
import os
import py_compile
import traceback
from selfcheck import main as check

def main():
    root = Path(__file__).resolve().parent
    build = root.parent / "build/jfm-autoprefit"
    build.mkdir(parents=True, exist_ok=True)
    try:
        sources = list(root.glob("*.py"))
        for source in sources:
            py_compile.compile(str(source), cfile=str(build / (source.stem + ".pyc")), doraise=True)
        print("BUILD:", build)
        os.chdir(build)
        check()
    except Exception:
        (root / "validation.log").write_text(traceback.format_exc(), encoding="utf-8")
        raise
    (root / "validation.log").write_text(
        f"PASS: bytecode build ({len(sources)} scripts) in {build}\n"
        f"TEST_CWD: {Path.cwd()}\n"
        "PASS: entire experiment selfcheck.py suite (residual structure, validation, parameter recovery, degeneracy, JSON, series)\n",
        encoding="utf-8")


if __name__ == "__main__":
    main()
