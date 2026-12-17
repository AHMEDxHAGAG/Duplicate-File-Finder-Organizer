# Report source

This report adapts the supplied academic template, retaining the AAST cover, crest, navy/teal palette, typography, tables, page numbering and listing style. The content and measurements describe the C/Java Operating Systems project.

The abstract has its own page. The cover lists the team's short names in alphabetical order and uses the submission date `12/17/2026`.

Compile `main.tex` using pdfLaTeX three times, or `latexmk -pdf main.tex`. The `assets/`, `code/` and `data/` directories make this report self-contained. Upload the report source ZIP to Overleaf and select `main.tex` as the main document. PGFPlots draws the graphs directly from the recorded values.

The complete C and Java implementations are included in `code/`, with sequential and multithreaded modes in each file. The complete project submission ZIP also includes the application launchers, scripts, documentation, measurements and all 640 sample files.

The updated PDF is in `../output/pdf/Duplicate-File-Finder-Cross-Device-Report.pdf`. The raw and summary CSVs document the shuffled Windows run. `data/device-screenshot-medians.csv` and the original screenshots document the separate CachyOS and Windows comparison.

Run `python scripts/prepare_report.py` from the project root to refresh data tables and source snapshots. This uses the existing measurements; it does not rerun benchmarks.
