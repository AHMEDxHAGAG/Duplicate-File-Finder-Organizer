// A small Go file finder and organizer. Standard library only.
//
// This is an independent implementation of the same algorithm as the C
// (Pthreads) and Java (Thread) programs: recursive collection, 64-bit
// FNV-1a filtering, byte verification, a shared work queue, and
// deterministic output ordering. Goroutines play the worker role,
// a sync.Mutex guards the queue index, and a sync.WaitGroup is the join.
package main

import (
	"bufio"
	"bytes"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"runtime"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
)

const bufferSize = 65536
const maxThreads = 32

type fileJob struct {
	path        string // full path, as walked
	relative    string // slash-separated path relative to the source root
	size        int64
	hash        uint64
	duplicateOf string // relative path of keeper; "" when unique
	ok          bool
}

// workQueue is the shared next-job index. take is the critical section:
// only one goroutine at a time can read-and-increment nextFile.
type workQueue struct {
	mu       sync.Mutex
	nextFile int
}

func (q *workQueue) take() int {
	q.mu.Lock()
	index := q.nextFile
	q.nextFile++
	q.mu.Unlock() // lock released before any file I/O
	return index
}

type worker struct {
	id        int
	completed int // written only by this goroutine; read after wg.Wait()
}

func fail(format string, args ...any) {
	fmt.Fprintf(os.Stderr, "Error: "+format+"\n", args...)
	os.Exit(1)
}

// canonicalDir resolves an existing folder so aliases cannot bypass the
// source/output overlap check. Returns an error instead of exiting so
// run can report it uniformly.
func canonicalDir(input string) (string, error) {
	resolved, err := filepath.EvalSymlinks(input)
	if err != nil {
		return "", fmt.Errorf("folder does not exist: %s", input)
	}
	abs, err := filepath.Abs(resolved)
	if err != nil {
		return "", fmt.Errorf("cannot resolve folder: %s", input)
	}
	info, err := os.Stat(abs)
	if err != nil || !info.IsDir() {
		return "", fmt.Errorf("expected a folder: %s", input)
	}
	return filepath.Clean(abs), nil
}

func containsPath(parent, child string) bool {
	if parent == child {
		return true
	}
	sep := string(filepath.Separator)
	if runtime.GOOS == "windows" { // Windows paths are case-insensitive.
		if strings.EqualFold(parent, child) {
			return true
		}
		return len(child) > len(parent) && strings.EqualFold(child[:len(parent)], parent) && child[len(parent):len(parent)+1] == sep
	}
	return strings.HasPrefix(child, parent+sep)
}

// collect walks root without following symbolic links (WalkDir never
// follows them) and returns the regular files sorted by relative path.
// Go string ordering is bytewise, matching the C strcmp order.
func collect(root string) ([]*fileJob, error) {
	var files []*fileJob
	err := filepath.WalkDir(root, func(path string, entry os.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if path == root {
			return nil
		}
		// Symbolic links (files and directories) are skipped, as in C/Java.
		// WalkDir never descends into a symlinked directory.
		if entry.Type()&os.ModeSymlink != 0 {
			return nil
		}
		if entry.IsDir() {
			return nil
		}
		if !entry.Type().IsRegular() {
			return nil
		}
		relative, err := filepath.Rel(root, path)
		if err != nil {
			return err
		}
		relative = filepath.ToSlash(relative)
		if strings.ContainsAny(relative, "\t\n\r") {
			return fmt.Errorf("names with tabs/newlines are unsupported: %s", relative)
		}
		info, err := entry.Info()
		if err != nil {
			return err
		}
		files = append(files, &fileJob{path: path, relative: relative, size: info.Size()})
		return nil
	})
	if err != nil {
		return nil, err
	}
	sort.Slice(files, func(i, j int) bool { return files[i].relative < files[j].relative })
	return files, nil
}

func category(relative string) string {
	name := relative[strings.LastIndex(relative, "/")+1:]
	dot := strings.LastIndex(name, ".")
	if dot <= 0 || dot == len(name)-1 {
		return "other"
	}
	ext := name[dot+1:]
	if len(ext) > 16 {
		return "other"
	}
	for i := 0; i < len(ext); i++ {
		c := ext[i]
		if !(c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z' || c >= '0' && c <= '9') {
			return "other"
		}
	}
	return strings.ToLower(ext)
}

func targetPath(destination string, file *fileJob) string {
	return filepath.Join(destination, category(file.relative), filepath.FromSlash(file.relative))
}

// makeParents creates the output subfolders for one target, rejecting
// links and non-folders, mirroring the C/Java checks. It runs on the
// main goroutine during preparation, before workers start.
func makeParents(destination, target string) error {
	parent := filepath.Dir(target)
	rel, err := filepath.Rel(destination, parent)
	if err != nil {
		return err
	}
	current := destination
	for _, part := range strings.Split(rel, string(filepath.Separator)) {
		if part == "." {
			continue
		}
		current = filepath.Join(current, part)
		if err := os.Mkdir(current, 0o777); err != nil && !os.IsExist(err) {
			return fmt.Errorf("cannot create output folder: %s", current)
		}
		info, err := os.Lstat(current)
		if err != nil || !info.IsDir() || info.Mode()&os.ModeSymlink != 0 {
			return fmt.Errorf("output paths must be regular folders, not links: %s", current)
		}
		resolved, err := filepath.EvalSymlinks(current)
		if err != nil || !containsPath(destination, resolved) {
			return fmt.Errorf("output paths must be regular folders, not links: %s", current)
		}
	}
	return nil
}

func hashFile(file *fileJob) {
	f, err := os.Open(file.path)
	if err != nil {
		return
	}
	defer f.Close()
	buf := make([]byte, bufferSize)
	// FNV-1a is only a candidate filter. Duplicates are byte-verified.
	hash := uint64(14695981039346656037)
	var bytes int64
	for {
		n, err := f.Read(buf)
		for i := 0; i < n; i++ {
			hash ^= uint64(buf[i])
			hash *= 1099511628211
		}
		bytes += int64(n)
		if err == io.EOF {
			break
		}
		if err != nil {
			return
		}
	}
	file.hash = hash
	file.ok = bytes == file.size
}

func copyFile(destination string, file *fileJob) {
	to := targetPath(destination, file)
	in, err := os.Open(file.path)
	if err != nil {
		return
	}
	defer in.Close()
	// O_CREATE|O_EXCL: never overwrite, and never follow an existing
	// (even dangling) symbolic link at the destination.
	out, err := os.OpenFile(to, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o666)
	if err != nil {
		return
	}
	// On any failure below, remove only the incomplete file this worker created.
	buf := make([]byte, bufferSize)
	var bytes int64
	failed := true
	for {
		n, err := in.Read(buf)
		if n > 0 {
			if _, werr := out.Write(buf[:n]); werr != nil {
				break
			}
			bytes += int64(n)
		}
		if err == io.EOF {
			failed = bytes != file.size // source grew/shrank mid-copy
			break
		}
		if err != nil {
			break
		}
	}
	if closeErr := out.Close(); closeErr != nil {
		failed = true
	}
	if !failed {
		if bytes != file.size {
			failed = true
		}
	}
	file.ok = !failed
	if !file.ok {
		os.Remove(to)
	}
}

func processFile(files []*fileJob, index int, destination string, copying bool) {
	if copying {
		copyFile(destination, files[index])
	} else {
		hashFile(files[index])
	}
}

// equalFiles reports whether two files have identical bytes (and the
// expected size). It fills each buffer fully, like fread/readBlock.
func equalFiles(a, b *fileJob) (bool, error) {
	fa, err := os.Open(a.path)
	if err != nil {
		return false, fmt.Errorf("cannot verify duplicates: %w", err)
	}
	defer fa.Close()
	fb, err := os.Open(b.path)
	if err != nil {
		return false, fmt.Errorf("cannot verify duplicates: %w", err)
	}
	defer fb.Close()
	x := make([]byte, bufferSize)
	y := make([]byte, bufferSize)
	var total int64
	for {
		n, errA := readFull(fa, x)
		m, errB := readFull(fb, y)
		bad := func(err error) bool {
			return err != nil && err != io.EOF && err != io.ErrUnexpectedEOF
		}
		if bad(errA) || bad(errB) {
			return false, fmt.Errorf("read error during verification")
		}
		if n != m || !bytes.Equal(x[:n], y[:m]) {
			return false, nil
		}
		total += int64(n)
		if n == 0 {
			break
		}
	}
	return total == a.size, nil
}

// readFull fills buf unless EOF is hit, like fread / Java's readBlock.
func readFull(f *os.File, buf []byte) (int, error) {
	used := 0
	for used < len(buf) {
		n, err := f.Read(buf[used:])
		used += n
		if err != nil {
			return used, err
		}
	}
	return used, nil
}

func run(command, rootName, outputName string, threads int, apply, quiet bool) error {
	if threads < 0 || threads > maxThreads {
		return fmt.Errorf("threads must be 0..%d (0 = sequential)", maxThreads)
	}
	copying := command == "organize" && apply
	source, err := canonicalDir(rootName)
	if err != nil {
		return err
	}
	start := time.Now()
	files, err := collect(source)
	if err != nil {
		return fmt.Errorf("cannot read the source folder: %w", err)
	}
	var destination string
	if command == "organize" {
		destination, err = canonicalDir(outputName)
		if err != nil {
			return err
		}
		if containsPath(source, destination) || containsPath(destination, source) {
			return fmt.Errorf("source and output folders must be separate, with neither inside the other")
		}
		for _, file := range files {
			if !quiet {
				fmt.Printf("PLAN\t%s\t%s/%s\n", file.relative, category(file.relative), file.relative)
			}
			if apply {
				if err := makeParents(destination, targetPath(destination, file)); err != nil {
					return err
				}
			}
		}
		if !apply {
			fmt.Printf("PREVIEW\t%d\tNo files copied. Use --apply or confirm in the menu.\n", len(files))
			return nil
		}
	}
	prepared := time.Now()
	workers := make([]worker, threads)
	if threads == 0 {
		// Genuine sequential baseline: no goroutines or queue locking.
		for i := range files {
			processFile(files, i, destination, copying)
		}
	} else {
		queue := &workQueue{}
		var wg sync.WaitGroup
		for id := 0; id < threads; id++ {
			workers[id].id = id + 1
			wg.Add(1)
			go func(w *worker) {
				defer wg.Done()
				for {
					index := queue.take() // lock released before file I/O
					if index >= len(files) {
						return
					}
					processFile(files, index, destination, copying)
					w.completed++
				}
			}(&workers[id])
		}
		wg.Wait() // join; also makes worker writes visible here
	}
	worked := time.Now()
	for _, file := range files {
		if !file.ok {
			fmt.Fprintf(os.Stderr, "Failed: %s\n", file.relative)
			return fmt.Errorf("operation incomplete")
		}
	}
	duplicates := 0
	var duplicateBytes int64
	// Deterministic grouping; the lexicographically first equal file is kept.
	if !copying {
		for i := range files {
			for j := 0; j < i; j++ {
				if files[i].size == files[j].size && files[i].hash == files[j].hash {
					equal, err := equalFiles(files[i], files[j])
					if err != nil {
						return err
					}
					if equal {
						files[i].duplicateOf = files[j].relative
						duplicates++
						duplicateBytes += files[i].size
						break
					}
				}
			}
		}
	}
	finished := time.Now()
	for _, file := range files {
		if file.duplicateOf != "" {
			fmt.Printf("DUPLICATE\t%s\t%s\t%d\n", file.duplicateOf, file.relative, file.size)
		}
	}
	if !quiet {
		if threads == 0 {
			fmt.Printf("Main thread processed %d files sequentially.\n", len(files))
		}
		for _, w := range workers {
			fmt.Printf("Worker %d processed %d files.\n", w.id, w.completed)
		}
	}
	copied := 0
	if copying {
		copied = len(files)
	}
	fmt.Printf("SUMMARY\t%d\t%d\t%d\t%d\n", len(files), duplicates, duplicateBytes, copied)
	fmt.Printf("TIME\t%.3f\t%.3f\t%.3f\t%.3f\n",
		finished.Sub(start).Seconds()*1000,
		prepared.Sub(start).Seconds()*1000,
		worked.Sub(prepared).Seconds()*1000,
		finished.Sub(worked).Seconds()*1000)
	return nil
}

func ask(reader *bufio.Reader, prompt string) (string, bool) {
	fmt.Print(prompt)
	line, err := reader.ReadString('\n')
	if err != nil && line == "" {
		return "", false
	}
	return strings.TrimRight(line, "\r\n"), true
}

func menu() {
	reader := bufio.NewReader(os.Stdin)
	for {
		fmt.Println("\n+--------------------------------------+\n| FILE FINDER + ORGANIZER  /  GO        |\n+--------------------------------------+\n  1  Find duplicates\n  2  Preview / copy files by extension\n  0  Exit")
		choice, ok := ask(reader, "Choice: ")
		if !ok || choice == "0" {
			return
		}
		if choice != "1" && choice != "2" {
			continue
		}
		root, ok := ask(reader, "Source folder: ")
		if !ok {
			return
		}
		count, ok := ask(reader, "Workers (0 = sequential, 2 or 4 recommended): ")
		if !ok {
			return
		}
		n, err := strconv.Atoi(count)
		if err != nil || n < 0 || n > maxThreads {
			fmt.Println("Enter 0..32.")
			continue
		}
		if choice == "1" {
			if err := run("scan", root, "", n, false, false); err != nil {
				fail("%v", err)
			}
		} else {
			dest, ok := ask(reader, "Existing output folder (separate from source): ")
			if !ok {
				return
			}
			if err := run("organize", root, dest, n, false, false); err != nil {
				fail("%v", err)
			}
			answer, ok := ask(reader, "Type COPY to apply this plan: ")
			if !ok {
				return
			}
			if answer == "COPY" {
				if err := run("organize", root, dest, n, true, false); err != nil {
					fail("%v", err)
				}
			}
		}
	}
}

func main() {
	if len(os.Args) == 1 {
		menu()
		return
	}
	args := os.Args[1:]
	if len(args) < 2 || (args[0] != "scan" && args[0] != "organize") {
		fmt.Fprintln(os.Stderr, "Usage: file_organizer_go scan SOURCE [--threads 0|2|4] [--quiet]\n"+
			"       file_organizer_go organize SOURCE EXISTING_OUTPUT [--threads N] [--apply] [--quiet]")
		os.Exit(1)
	}
	command := args[0]
	pos := 2
	threads := 2
	apply := false
	quiet := false
	var dest string
	if command == "organize" {
		if len(args) < 3 {
			fail("output folder is required")
		}
		dest = args[pos]
		pos++
	}
	for pos < len(args) {
		switch args[pos] {
		case "--quiet":
			quiet = true
			pos++
		case "--apply":
			apply = true
			pos++
		case "--threads":
			if pos+1 >= len(args) {
				fail("missing thread count")
			}
			n, err := strconv.Atoi(args[pos+1])
			if err != nil {
				fail("invalid thread count: %s", args[pos+1])
			}
			threads = n
			pos += 2
		default:
			fail("unknown or incomplete option: %s", args[pos])
		}
	}
	if apply && command != "organize" {
		fail("--apply is only for organize")
	}
	if err := run(command, args[1], dest, threads, apply, quiet); err != nil {
		fail("%v", err)
	}
}
