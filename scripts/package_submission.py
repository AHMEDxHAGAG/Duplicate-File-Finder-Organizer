"""Package the report source and complete project, excluding build/temp files."""
import argparse
from pathlib import Path
import zipfile
from common import ROOT


def write_zip(path, files, base):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for file in sorted(set(files)):
            archive.write(file, file.relative_to(base).as_posix())
    with zipfile.ZipFile(path) as archive:
        assert archive.testzip() is None
        return archive.namelist()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pdf', type=Path, default=ROOT / 'output/pdf/Duplicate-File-Finder-Cross-Device-Report.pdf')
    args = parser.parse_args()
    output = ROOT / "output"
    pdf = args.pdf.resolve()
    if not pdf.exists():
        raise SystemExit("Compile the final PDF first.")
    report = ROOT / "report"
    report_files = [p for p in report.rglob("*") if p.is_file()
                    and p.suffix in (".tex", ".md", ".png", ".c", ".java", ".csv", ".txt")]
    source_names = write_zip(output / "Duplicate-File-Finder-Report-Source.zip", report_files, report)
    assert {"main.tex", "code/file_organizer.c", "code/FileOrganizer.java", "assets/aast-crest.png"} <= set(source_names)
    files = [ROOT / name for name in ("README.md", "Makefile", "build.cmd", "run.cmd", "build.ps1", "run.ps1", ".gitignore", ".gitattributes")]
    for folder in ("c", "java", "docs", "results", "scripts", "samples"):
        files += [p for p in (ROOT / folder).rglob("*") if p.is_file()
                  and "__pycache__" not in p.parts and p.suffix != ".pyc"]
    files += report_files + [pdf]
    names = write_zip(output / "Duplicate-File-Finder-Submission.zip", files, ROOT)
    assert sum(name.startswith("samples/input/") for name in names) == 640
    assert {"c/file_organizer.c", "java/FileOrganizer.java", "results/raw.csv", "results/summary.csv"} <= set(names)
    for path in sorted(output.glob("*.zip")):
        print(f"Verified: {path.name} ({path.stat().st_size / 2**20:.2f} MiB)")


if __name__ == "__main__":
    main()
