// A small Rust file finder and organizer. Standard library only.
//
// This is an independent implementation of the same algorithm as the C
// (Pthreads), Java (Thread), and Go (goroutine) programs: recursive
// collection, 64-bit FNV-1a filtering, byte verification, a shared work
// queue, and deterministic output ordering. Scoped threads play the
// worker role, a Mutex guards the queue index, and joining the thread
// handles is the join.
use std::env;
use std::fs::{self, File, OpenOptions};
use std::io::{self, BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process;
use std::sync::Mutex;
use std::time::Instant;

const BUFFER_SIZE: usize = 65536;
const MAX_THREADS: i32 = 32;

struct FileJob {
    path: PathBuf,
    relative: String, // slash-separated path relative to the source root
    size: u64,
    hash: u64,
    duplicate_of: Option<String>, // relative path of keeper; None when unique
    ok: bool,
}

// What one worker produced: its id, how many files it completed, and the
// hash/ok result for each result slot it claimed. The worker owns these
// while running; the main thread merges them after joining.
struct WorkerOutcome {
    id: usize,
    completed: usize,
    results: Vec<(usize, u64, bool)>,
}

fn fail(message: &str) -> ! {
    eprintln!("Error: {message}");
    process::exit(1);
}

// canonical_dir resolves an existing folder so aliases cannot bypass the
// source/output overlap check. Returns an error instead of exiting so
// run can report it uniformly.
fn canonical_dir(input: &str) -> Result<PathBuf, String> {
    let resolved =
        fs::canonicalize(input).map_err(|_| format!("folder does not exist: {input}"))?;
    match fs::metadata(&resolved) {
        Ok(info) if info.is_dir() => Ok(resolved),
        _ => Err(format!("expected a folder: {input}")),
    }
}

fn contains_path(parent: &Path, child: &Path) -> bool {
    if parent == child {
        return true;
    }
    // Component-wise prefix check: /tmp/foo does not contain /tmp/foobar.
    child.strip_prefix(parent).is_ok()
}

// collect walks root without following symbolic links and returns the
// regular files sorted by relative path. Rust string ordering of the
// slash-separated relative path is bytewise, matching the C strcmp order.
fn collect(root: &Path) -> Result<Vec<FileJob>, String> {
    let mut files = Vec::new();
    collect_into(root, "", &mut files)?;
    files.sort_by(|a, b| a.relative.as_bytes().cmp(b.relative.as_bytes()));
    Ok(files)
}

fn collect_into(dir: &Path, prefix: &str, files: &mut Vec<FileJob>) -> Result<(), String> {
    let entries = fs::read_dir(dir).map_err(|e| e.to_string())?;
    for entry in entries {
        let entry = entry.map_err(|e| e.to_string())?;
        let path = entry.path();
        let metadata = fs::symlink_metadata(&path).map_err(|e| e.to_string())?;
        let file_type = metadata.file_type();
        // Symbolic links (files and directories) are skipped, as in C/Java/Go.
        if file_type.is_symlink() {
            continue;
        }
        let name = entry.file_name().to_string_lossy().into_owned();
        let relative = if prefix.is_empty() {
            name
        } else {
            format!("{prefix}/{name}")
        };
        if file_type.is_dir() {
            collect_into(&path, &relative, files)?;
        } else if file_type.is_file() {
            if relative.contains(['\t', '\n', '\r']) {
                return Err(format!(
                    "names with tabs/newlines are unsupported: {relative}"
                ));
            }
            files.push(FileJob {
                path,
                relative,
                size: metadata.len(),
                hash: 0,
                duplicate_of: None,
                ok: false,
            });
        }
        // Non-regular files (fifos, sockets, devices) are skipped.
    }
    Ok(())
}

fn category(relative: &str) -> String {
    let name = match relative.rfind('/') {
        Some(index) => &relative[index + 1..],
        None => relative,
    };
    let dot = match name.rfind('.') {
        Some(index) => index,
        None => return "other".to_string(),
    };
    if dot == 0 || dot == name.len() - 1 {
        return "other".to_string();
    }
    let ext = &name[dot + 1..];
    if ext.len() > 16 {
        return "other".to_string();
    }
    for &c in ext.as_bytes() {
        if !(c.is_ascii_lowercase() || c.is_ascii_uppercase() || c.is_ascii_digit()) {
            return "other".to_string();
        }
    }
    ext.to_ascii_lowercase()
}

fn target_path(destination: &Path, file: &FileJob) -> PathBuf {
    let mut target = destination.join(category(&file.relative));
    for part in file.relative.split('/') {
        target.push(part);
    }
    target
}

// make_parents creates the output subfolders for one target, rejecting
// links and non-folders, mirroring the C/Java/Go checks. It runs on the
// main thread during preparation, before workers start.
fn make_parents(destination: &Path, target: &Path) -> Result<(), String> {
    let parent = target
        .parent()
        .ok_or_else(|| format!("cannot create output folder: {}", target.display()))?;
    let rel = parent
        .strip_prefix(destination)
        .map_err(|_| format!("cannot create output folder: {}", target.display()))?;
    let mut current = destination.to_path_buf();
    for part in rel.components() {
        let part = part.as_os_str();
        if part.to_str() == Some(".") {
            continue;
        }
        current.push(part);
        match fs::create_dir(&current) {
            Ok(()) => {}
            Err(e) if e.kind() == io::ErrorKind::AlreadyExists => {}
            Err(_) => {
                return Err(format!(
                    "cannot create output folder: {}",
                    current.display()
                ))
            }
        }
        match fs::symlink_metadata(&current) {
            Ok(info) if info.is_dir() && !info.file_type().is_symlink() => {}
            _ => {
                return Err(format!(
                    "output paths must be regular folders, not links: {}",
                    current.display()
                ))
            }
        }
        match fs::canonicalize(&current) {
            Ok(resolved) if contains_path(destination, &resolved) => {}
            _ => {
                return Err(format!(
                    "output paths must be regular folders, not links: {}",
                    current.display()
                ))
            }
        }
    }
    Ok(())
}

fn hash_file(file: &FileJob) -> (u64, bool) {
    let mut input = match File::open(&file.path) {
        Ok(input) => input,
        Err(_) => return (0, false),
    };
    let mut buf = vec![0u8; BUFFER_SIZE];
    // FNV-1a is only a candidate filter. Duplicates are byte-verified.
    let mut hash: u64 = 14695981039346656037;
    let mut bytes: u64 = 0;
    loop {
        match input.read(&mut buf) {
            Ok(0) => break,
            Ok(n) => {
                bytes += n as u64;
                for &byte in &buf[..n] {
                    hash ^= u64::from(byte);
                    hash = hash.wrapping_mul(1099511628211);
                }
            }
            Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
            Err(_) => return (0, false),
        }
    }
    (hash, bytes == file.size)
}

fn copy_file(destination: &Path, file: &FileJob) -> bool {
    let to = target_path(destination, file);
    let mut input = match File::open(&file.path) {
        Ok(input) => input,
        Err(_) => return false,
    };
    // create_new: never overwrite, and never follow an existing
    // (even dangling) symbolic link at the destination.
    let mut out = match OpenOptions::new().write(true).create_new(true).open(&to) {
        Ok(out) => out,
        Err(_) => return false,
    };
    // On any failure below, remove only the incomplete file this worker created.
    let mut buf = vec![0u8; BUFFER_SIZE];
    let mut bytes: u64 = 0;
    let mut failed: bool;
    loop {
        match input.read(&mut buf) {
            Ok(0) => {
                failed = bytes != file.size; // source grew/shrank mid-copy
                break;
            }
            Ok(n) => {
                if out.write_all(&buf[..n]).is_err() {
                    failed = true;
                    break;
                }
                bytes += n as u64;
            }
            Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
            Err(_) => {
                failed = true;
                break;
            }
        }
    }
    if out.flush().is_err() {
        failed = true;
    }
    drop(out);
    if !failed && bytes != file.size {
        failed = true;
    }
    if failed {
        let _ = fs::remove_file(&to);
    }
    !failed
}

fn process_file(file: &FileJob, destination: Option<&Path>, copying: bool) -> (u64, bool) {
    match (copying, destination) {
        (true, Some(destination)) => (0, copy_file(destination, file)),
        (true, None) => (0, false),
        (false, _) => hash_file(file),
    }
}

// read_full fills buf unless EOF is hit, like fread / Go's readFull.
fn read_full(input: &mut File, buf: &mut [u8]) -> io::Result<usize> {
    let mut used = 0;
    while used < buf.len() {
        match input.read(&mut buf[used..]) {
            Ok(0) => break,
            Ok(n) => used += n,
            Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
            Err(e) => return Err(e),
        }
    }
    Ok(used)
}

// equal_files reports whether two files have identical bytes (and the
// expected size). It fills each buffer fully, like fread/readBlock.
fn equal_files(a: &FileJob, b: &FileJob) -> Result<bool, String> {
    let mut fa = File::open(&a.path).map_err(|e| format!("cannot verify duplicates: {e}"))?;
    let mut fb = File::open(&b.path).map_err(|e| format!("cannot verify duplicates: {e}"))?;
    let mut x = vec![0u8; BUFFER_SIZE];
    let mut y = vec![0u8; BUFFER_SIZE];
    let mut total: u64 = 0;
    loop {
        let n =
            read_full(&mut fa, &mut x).map_err(|_| "read error during verification".to_string())?;
        let m =
            read_full(&mut fb, &mut y).map_err(|_| "read error during verification".to_string())?;
        if n != m || x[..n] != y[..m] {
            return Ok(false);
        }
        total += n as u64;
        if n == 0 {
            break;
        }
    }
    Ok(total == a.size)
}

fn elapsed_ms(start: Instant, end: Instant) -> f64 {
    end.duration_since(start).as_secs_f64() * 1000.0
}

fn run(
    command: &str,
    root_name: &str,
    output_name: &str,
    threads: i32,
    apply: bool,
    quiet: bool,
) -> Result<(), String> {
    if !(0..=MAX_THREADS).contains(&threads) {
        return Err(format!("threads must be 0..{MAX_THREADS} (0 = sequential)"));
    }
    let copying = command == "organize" && apply;
    let source = canonical_dir(root_name)?;
    let start = Instant::now();
    let mut files = collect(&source).map_err(|e| format!("cannot read the source folder: {e}"))?;
    let mut destination: Option<PathBuf> = None;
    if command == "organize" {
        let dest = canonical_dir(output_name)?;
        if contains_path(&source, &dest) || contains_path(&dest, &source) {
            return Err(
                "source and output folders must be separate, with neither inside the other"
                    .to_string(),
            );
        }
        for file in &files {
            if !quiet {
                println!(
                    "PLAN\t{}\t{}/{}",
                    file.relative,
                    category(&file.relative),
                    file.relative
                );
            }
            if apply {
                make_parents(&dest, &target_path(&dest, file))?;
            }
        }
        if !apply {
            println!(
                "PREVIEW\t{}\tNo files copied. Use --apply or confirm in the menu.",
                files.len()
            );
            return Ok(());
        }
        destination = Some(dest);
    }
    let prepared = Instant::now();
    let thread_count = threads as usize;
    let mut worker_counts: Vec<(usize, usize)> = Vec::new();
    if threads == 0 {
        // Genuine sequential baseline: no worker threads or queue locking.
        for file in &mut files {
            let (hash, ok) = process_file(file, destination.as_deref(), copying);
            file.hash = hash;
            file.ok = ok;
        }
    } else {
        // Only next_file is shared and modified by multiple workers.
        let next_file: Mutex<usize> = Mutex::new(0);
        let outcomes: Vec<WorkerOutcome> = std::thread::scope(|scope| {
            let mut handles = Vec::with_capacity(thread_count);
            for id in 1..=thread_count {
                let next_file = &next_file;
                let files = &files;
                let destination = destination.as_deref();
                handles.push(scope.spawn(move || {
                    let mut completed = 0usize;
                    let mut results: Vec<(usize, u64, bool)> = Vec::new();
                    loop {
                        // Critical section: claim one job, then release
                        // the lock before any file I/O.
                        let index = {
                            let mut guard = next_file.lock().unwrap();
                            let index = *guard;
                            *guard += 1;
                            index
                        };
                        if index >= files.len() {
                            break;
                        }
                        // Each worker writes a different result slot.
                        let (hash, ok) = process_file(&files[index], destination, copying);
                        results.push((index, hash, ok));
                        completed += 1;
                    }
                    WorkerOutcome {
                        id,
                        completed,
                        results,
                    }
                }));
            }
            // Join; also makes worker writes visible here.
            let mut outcomes = Vec::with_capacity(handles.len());
            for handle in handles {
                outcomes.push(handle.join().unwrap());
            }
            outcomes
        });
        for outcome in outcomes {
            worker_counts.push((outcome.id, outcome.completed));
            for (index, hash, ok) in outcome.results {
                files[index].hash = hash;
                files[index].ok = ok;
            }
        }
    }
    let worked = Instant::now();
    for file in &files {
        if !file.ok {
            eprintln!("Failed: {}", file.relative);
            return Err("operation incomplete".to_string());
        }
    }
    let mut duplicates = 0usize;
    let mut duplicate_bytes: u64 = 0;
    // Deterministic grouping; the lexicographically first equal file is kept.
    if !copying {
        for i in 0..files.len() {
            for j in 0..i {
                if files[i].size == files[j].size && files[i].hash == files[j].hash {
                    let equal = equal_files(&files[i], &files[j])?;
                    if equal {
                        let keeper = files[j].relative.clone();
                        files[i].duplicate_of = Some(keeper);
                        duplicates += 1;
                        duplicate_bytes += files[i].size;
                        break;
                    }
                }
            }
        }
    }
    let finished = Instant::now();
    for file in &files {
        if let Some(keeper) = &file.duplicate_of {
            println!("DUPLICATE\t{keeper}\t{}\t{}", file.relative, file.size);
        }
    }
    if !quiet {
        if threads == 0 {
            println!("Main thread processed {} files sequentially.", files.len());
        }
        for (id, completed) in &worker_counts {
            println!("Worker {id} processed {completed} files.");
        }
    }
    let copied = if copying { files.len() } else { 0 };
    println!(
        "SUMMARY\t{}\t{duplicates}\t{duplicate_bytes}\t{copied}",
        files.len()
    );
    println!(
        "TIME\t{:.3}\t{:.3}\t{:.3}\t{:.3}",
        elapsed_ms(start, finished),
        elapsed_ms(start, prepared),
        elapsed_ms(prepared, worked),
        elapsed_ms(worked, finished)
    );
    Ok(())
}

fn ask<R: BufRead>(reader: &mut R, prompt: &str) -> Option<String> {
    print!("{prompt}");
    let _ = io::stdout().flush();
    let mut line = String::new();
    match reader.read_line(&mut line) {
        Ok(0) => None,
        Ok(_) => Some(line.trim_end_matches(['\r', '\n']).to_string()),
        Err(_) if line.is_empty() => None,
        Err(_) => Some(line.trim_end_matches(['\r', '\n']).to_string()),
    }
}

fn menu() {
    let stdin = io::stdin();
    let mut reader = BufReader::new(stdin);
    loop {
        println!("\n+--------------------------------------+\n| FILE FINDER + ORGANIZER  /  RUST      |\n+--------------------------------------+\n  1  Find duplicates\n  2  Preview / copy files by extension\n  0  Exit");
        let choice = match ask(&mut reader, "Choice: ") {
            Some(choice) => choice,
            None => return,
        };
        if choice == "0" {
            return;
        }
        if choice != "1" && choice != "2" {
            continue;
        }
        let root = match ask(&mut reader, "Source folder: ") {
            Some(root) => root,
            None => return,
        };
        let count = match ask(
            &mut reader,
            "Workers (0 = sequential, 2 or 4 recommended): ",
        ) {
            Some(count) => count,
            None => return,
        };
        let threads = match count.parse::<i32>() {
            Ok(n) if (0..=MAX_THREADS).contains(&n) => n,
            _ => {
                println!("Enter 0..32.");
                continue;
            }
        };
        if choice == "1" {
            if let Err(e) = run("scan", &root, "", threads, false, false) {
                fail(&e);
            }
        } else {
            let dest = match ask(
                &mut reader,
                "Existing output folder (separate from source): ",
            ) {
                Some(dest) => dest,
                None => return,
            };
            if let Err(e) = run("organize", &root, &dest, threads, false, false) {
                fail(&e);
            }
            let answer = match ask(&mut reader, "Type COPY to apply this plan: ") {
                Some(answer) => answer,
                None => return,
            };
            if answer == "COPY" {
                if let Err(e) = run("organize", &root, &dest, threads, true, false) {
                    fail(&e);
                }
            }
        }
    }
}

fn main() {
    let args: Vec<String> = env::args_os()
        .map(|arg| arg.to_string_lossy().into_owned())
        .collect();
    if args.len() == 1 {
        menu();
        return;
    }
    if args.len() < 3 || (args[1] != "scan" && args[1] != "organize") {
        eprintln!(
            "Usage: file_organizer_rust scan SOURCE [--threads 0|2|4] [--quiet]\n       file_organizer_rust organize SOURCE EXISTING_OUTPUT [--threads N] [--apply] [--quiet]"
        );
        process::exit(1);
    }
    let command = args[1].clone();
    let mut pos = 2usize;
    let mut threads: i32 = 2;
    let mut apply = false;
    let mut quiet = false;
    let mut dest = String::new();
    if command == "organize" {
        if args.len() < 4 {
            fail("output folder is required");
        }
        dest = args[pos + 1].clone();
        pos += 2; // skip SOURCE and EXISTING_OUTPUT
    } else {
        pos += 1; // skip SOURCE, options start after it
    }
    while pos < args.len() {
        match args[pos].as_str() {
            "--quiet" => {
                quiet = true;
                pos += 1;
            }
            "--apply" => {
                apply = true;
                pos += 1;
            }
            "--threads" => {
                if pos + 1 >= args.len() {
                    fail("missing thread count");
                }
                let raw = &args[pos + 1];
                match raw.parse::<i32>() {
                    Ok(n) => threads = n,
                    Err(_) => fail(&format!("invalid thread count: {raw}")),
                }
                pos += 2;
            }
            other => fail(&format!("unknown or incomplete option: {other}")),
        }
    }
    if apply && command != "organize" {
        fail("--apply is only for organize");
    }
    if let Err(e) = run(&command, &args[2], &dest, threads, apply, quiet) {
        fail(&e);
    }
}
