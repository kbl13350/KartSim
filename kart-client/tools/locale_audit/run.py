"""Exercise language switching and render the exported windows in an isolated Unity project."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

CLIENT = Path(__file__).resolve().parents[2]
OUT = CLIENT / ".work/locale-ui-check"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--unity", default=os.getenv("UNITY"), help="path to the Unity Editor executable")
    args = parser.parse_args()
    if not args.unity:
        parser.error("pass --unity or set UNITY")
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUT) as temp:
        stage = Path(temp)
        project = stage / "Unity"
        for folder in ("Assets", "Packages", "ProjectSettings"):
            shutil.copytree(CLIENT / "Unity" / folder, project / folder)
        shutil.copyfile(Path(__file__).with_name("LocalUiCheck.cs"), project / "Assets/Scripts/LocalUiCheck.cs")
        env = dict(os.environ, KART_UI_SMOKE=str(CLIENT), LANG="en_US.UTF-8", LC_ALL="en_US.UTF-8")
        result = subprocess.run([args.unity, "-batchmode", "-projectPath", str(project),
                                 "-buildTarget", "StandaloneOSX" if os.sys.platform == "darwin" else "Win64",
                                 "-logFile", str(OUT / "editor.log"), "-executeMethod", "KartClient.LocalUiCheck.Begin"],
                                cwd=stage, env=env)
        for path in stage.iterdir():
            if path.is_file() and path.suffix in (".tsv", ".txt", ".png"):
                shutil.copyfile(path, OUT / path.name)
        result.check_returncode()
        if not (stage / "screen-test.txt").read_text("utf-8").rstrip().endswith("PASS"):
            raise RuntimeError(f"check {OUT}/editor.log")
        print("PASS", OUT)


if __name__ == "__main__":
    main()
