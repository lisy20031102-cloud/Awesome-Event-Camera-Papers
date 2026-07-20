"""Release smoke test: installed distributions must carry their Jinja templates."""

from pathlib import Path
import shutil
import subprocess
import sys
import venv


def test_built_wheel_renders_and_validates_in_a_clean_environment(tmp_path: Path) -> None:
    root = Path(__file__).parents[2]
    dist = tmp_path / "dist"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "wheel",
            "--no-deps",
            "--wheel-dir",
            str(dist),
            str(root),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    wheel = next(dist.glob("event_camera_papers-*.whl"))
    environment = tmp_path / "venv"
    venv.EnvBuilder(with_pip=True).create(environment)
    python = environment / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    command = environment / (
        "Scripts/event-papers.exe" if sys.platform == "win32" else "bin/event-papers"
    )
    subprocess.run(
        [str(python), "-m", "pip", "install", str(wheel)],
        check=True,
        capture_output=True,
        text=True,
    )
    project = tmp_path / "project"
    for relative in ("config", "data"):
        shutil.copytree(root / relative, project / relative)
    subprocess.run(
        [str(command), "render", "--output-root", str(project)],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        [str(command), "validate", "--output-root", str(project)],
        check=True,
        capture_output=True,
        text=True,
    )
    assert (project / "README.md").is_file()
    assert (project / "README.zh-CN.md").is_file()
