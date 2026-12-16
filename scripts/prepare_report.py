"""Prepare the LaTeX report from recorded measurements, without rerunning timings."""
import csv
from pathlib import Path
import shutil
from common import ROOT, commands, run


def table(caption, label, headers, rows, columns):
    return ("\\begin{table}[H]\\centering\n"
            f"\\caption{{{caption}}}\\label{{{label}}}\n"
            f"\\begin{{tabular}}{{{columns}}}\\toprule\n"
            + " & ".join("\\textbf{" + h + "}" for h in headers) + "\\\\\\midrule\n"
            + "\n".join(" & ".join(row) + "\\\\" for row in rows)
            + "\n\\bottomrule\\end{tabular}\\end{table}\n")


def main():
    report = ROOT / "report"
    data = report / "data"
    data.mkdir(parents=True, exist_ok=True)
    (report / "code").mkdir(exist_ok=True)
    for source, destination in (("c/file_organizer.c", "code/file_organizer.c"),
                                ("java/FileOrganizer.java", "code/FileOrganizer.java"),
                                ("results/raw.csv", "data/raw.csv"),
                                ("results/summary.csv", "data/summary.csv")):
        shutil.copyfile(ROOT / source, report / destination)
    with (data / "summary.csv").open() as stream:
        summary = list(csv.DictReader(stream))
    with (data / "raw.csv").open() as stream:
        raw = list(csv.DictReader(stream))
    tables = []
    raw_tables = []
    for task in ("scan", "organize"):
        rows = []
        raw_rows = []
        for row in summary:
            if row["task"] != task:
                continue
            workers = int(row["threads"])
            rows.append([row["language"], "Sequential" if not workers else str(workers),
                         f"{float(row['total_ms']):.3f}", f"{float(row['speedup']):.3f}",
                         "--" if not workers else f"{float(row['efficiency_pct']):.1f}\\%",
                         f"{float(row['process_wall_ms']):.3f}"])
            trials = [r for r in raw if r["task"] == task and r["language"] == row["language"] and r["threads"] == row["threads"]]
            raw_rows.append([row["language"], "Sequential" if not workers else str(workers),
                             *[f"{float(r['total_ms']):.3f}" for r in trials], f"{float(row['total_ms']):.3f}"])
        title = "Duplicate scanning" if task == "scan" else "Batch organization"
        tables.append(table(title + ": median of three trials", "tab:" + task,
                            ["Language", "Workers", "Time (ms)", "Speedup", "Efficiency", "Wall (ms)"],
                            rows, "@{}llrrrr@{}"))
        raw_tables.append(table(title + ": all recorded internal times (ms)", "tab:raw-" + task,
                                ["Language", "Workers", "Trial 1", "Trial 2", "Trial 3", "Median"],
                                raw_rows, "@{}llrrrr@{}"))
    (data / "results-tables.tex").write_text("\n".join(tables))
    (data / "raw-tables.tex").write_text("\n".join(raw_tables))
    rows = []
    for row in summary:
        if row["threads"] != "0":
            continue
        s = (float(row["prepare_ms"]) + float(row["finish_ms"])) / float(row["total_ms"])
        rows.append([row["task"].capitalize(), row["language"], f"{s:.4f}",
                     f"{1/(s+(1-s)/2):.3f}", f"{1/(s+(1-s)/4):.3f}", f"{1/s:.3f}"])
    (data / "amdahl-table.tex").write_text(table("Amdahl estimates from sequential phase medians", "tab:amdahl",
                ["Task", "Language", "$s$", "Ideal $S_2$", "Ideal $S_4$", "$S_\\infty$"], rows, "@{}llrrrr@{}"))
    charts = []
    for metric, ylabel, caption, label in (
            ("total_ms", "Time (ms)", "Median execution time against worker configuration; lower is faster", "fig:time"),
            ("speedup", "Speedup", "Speedup relative to each language's sequential baseline; higher is faster", "fig:speedup")):
        charts.append("\\begin{figure}[H]\\centering")
        for task in ("scan", "organize"):
            legend = "at={(0.97,0.03)},anchor=south east" if metric == "speedup" else "at={(0.97,0.97)},anchor=north east"
            charts.append("\\begin{minipage}{0.48\\linewidth}\\centering\n\\begin{tikzpicture}\n"
                          "\\begin{axis}[width=\\linewidth,height=57mm,scale only axis=false,"
                          f"title={{{task.capitalize()}}},ylabel={{{ylabel}}},"
                          "xmin=0.8,xmax=4.2,ymin=0,xtick={1,2,4},xticklabels={Seq.,2,4},"
                          "xlabel={Worker configuration},grid=major,grid style={gray!18},"
                          "tick label style={font=\\small},label style={font=\\small},"
                          "title style={font=\\bfseries\\small},"
                          f"legend style={{font=\\scriptsize,{legend},draw=none,fill=white}}]")
            for language, color, marker in (("C", "navy", "*"), ("Java", "teal", "square*")):
                rows = [r for r in summary if r["task"] == task and r["language"] == language]
                coordinates = " ".join(f"({int(r['threads']) or 1},{float(r[metric]):.6f})" for r in rows)
                charts.append(f"\\addplot[color={color},mark={marker},thick] coordinates {{{coordinates}}};\n"
                              f"\\addlegendentry{{{language}}}")
            charts.append("\\end{axis}\n\\end{tikzpicture}\n\\end{minipage}")
            if task == "scan":
                charts.append("\\hfill")
        charts.append(f"\\caption{{{caption}}}\\label{{{label}}}\n\\end{{figure}}")
    (data / "charts.tex").write_text("\n".join(charts))
    c_lines = (report / "code/file_organizer.c").read_text().splitlines()
    java_lines = (report / "code/FileOrganizer.java").read_text().splitlines()
    c_start = next(i for i, line in enumerate(c_lines, 1) if line.startswith("static void *worker_main"))
    c_end = next(i for i, line in enumerate(c_lines, 1) if line.startswith("static int equal_files")) - 2
    j_start = next(i for i, line in enumerate(java_lines, 1) if "@Override public void run()" in line)
    j_end = j_start + 7
    (data / "worker-listings.tex").write_text(
        f"\\lstinputlisting[language=C,firstline={c_start},lastline={c_end},firstnumber={c_start},"
        "caption={C worker loop: mutex-protected job claiming},label={lst:c-worker}]{code/file_organizer.c}\n"
        f"\\lstinputlisting[language=Java,firstline={j_start},lastline={j_end},firstnumber={j_start},"
        "caption={Java worker loop: synchronized queue claiming},label={lst:java-worker}]{code/FileOrganizer.java}\n")
    if not (data / "tui-c.txt").exists():
        result = run(commands()["C"], "scan", ROOT / "samples/input", "--threads", 4)
        excerpt = [line.replace("\t", "    ") for line in result.stdout.splitlines()
                   if line.startswith(("Worker ", "SUMMARY\t", "TIME\t"))]
        (data / "tui-c.txt").write_text("\n".join(excerpt) + "\n")
    print("Prepared report tables, PGFPlots figures, exact source listings and actual TUI excerpt.")


if __name__ == "__main__":
    main()
