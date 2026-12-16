import java.io.*;
import java.nio.file.*;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.*;

/** Independent Java implementation of the same algorithm as the C program. */
public class FileOrganizer {
    private static final int BUFFER_SIZE = 65536;
    private static final Scanner INPUT = new Scanner(System.in);

    private static class FileJob {
        final Path path;
        final String relative;
        final long size;
        long hash;
        String duplicateOf;
        boolean ok;
        FileJob(Path path, String relative, long size) {
            this.path = path;
            this.relative = relative;
            this.size = size;
        }
    }

    private static class WorkQueue {
        private int next;
        // A synchronized method is the Java equivalent of the C queue mutex.
        synchronized int take() { return next++; }
    }

    private static class Worker extends Thread {
        final List<FileJob> files;
        final WorkQueue queue;
        final Path output;
        final boolean copying;
        int completed;
        Worker(int id, List<FileJob> files, WorkQueue queue, Path output, boolean copying) {
            super("Worker " + id);
            this.files = files;
            this.queue = queue;
            this.output = output;
            this.copying = copying;
        }
        @Override public void run() {
            for (;;) {
                int index = queue.take(); // Lock is released before file I/O.
                if (index >= files.size()) return;
                process(files.get(index), output, copying);
                completed++;
            }
        }
    }

    private static List<FileJob> collect(Path root) throws IOException {
        List<FileJob> files = new ArrayList<>();
        // walkFileTree does not follow symbolic links by default.
        Files.walkFileTree(root, new SimpleFileVisitor<Path>() {
            @Override public FileVisitResult preVisitDirectory(Path dir, BasicFileAttributes attrs) {
                return !dir.equals(root) && Files.isSymbolicLink(dir)
                        ? FileVisitResult.SKIP_SUBTREE : FileVisitResult.CONTINUE;
            }
            @Override public FileVisitResult visitFile(Path path, BasicFileAttributes attrs) throws IOException {
                if (attrs.isRegularFile() && !attrs.isOther() && !Files.isSymbolicLink(path)) {
                    String relative = root.relativize(path).toString().replace(File.separatorChar, '/');
                    if (relative.indexOf('\t') >= 0 || relative.indexOf('\n') >= 0 || relative.indexOf('\r') >= 0)
                        throw new IOException("Names with tabs/newlines are unsupported.");
                    files.add(new FileJob(path, relative, attrs.size()));
                }
                return FileVisitResult.CONTINUE;
            }
        });
        // Match C's byte ordering for the portable UTF-8 path representation.
        files.sort((a, b) -> compareUtf8(a.relative, b.relative));
        return files;
    }

    private static int compareUtf8(String a, String b) {
        byte[] x = a.getBytes(java.nio.charset.StandardCharsets.UTF_8);
        byte[] y = b.getBytes(java.nio.charset.StandardCharsets.UTF_8);
        for (int i = 0; i < Math.min(x.length, y.length); i++) {
            int difference = (x[i] & 255) - (y[i] & 255);
            if (difference != 0) return difference;
        }
        return Integer.compare(x.length, y.length);
    }

    private static String category(String relative) {
        String name = relative.substring(relative.lastIndexOf('/') + 1);
        int dot = name.lastIndexOf('.');
        if (dot <= 0 || dot == name.length() - 1) return "other";
        String ext = name.substring(dot + 1);
        return ext.matches("[a-zA-Z0-9]{1,16}") ? ext.toLowerCase(Locale.ROOT) : "other";
    }

    private static Path target(Path output, FileJob file) {
        return output.resolve(category(file.relative)).resolve(file.relative);
    }

    private static void makeParents(Path output, Path file) throws IOException {
        Path current = output;
        for (Path part : output.relativize(file.getParent())) {
            current = current.resolve(part);
            try { Files.createDirectory(current); }
            catch (FileAlreadyExistsException e) { /* Validate the existing entry below. */ }
            if (!Files.isDirectory(current, LinkOption.NOFOLLOW_LINKS) || Files.isSymbolicLink(current)
                    || !current.toRealPath().startsWith(output))
                throw new IOException("Output paths must be regular folders, not links.");
        }
    }

    private static void process(FileJob file, Path output, boolean copying) {
        byte[] buffer = new byte[BUFFER_SIZE];
        Path to = copying ? target(output, file) : null;
        boolean created = false;
        try (InputStream in = new BufferedInputStream(Files.newInputStream(file.path))) {
            if (copying) {
                try (OutputStream out = Files.newOutputStream(to, StandardOpenOption.CREATE_NEW,
                        StandardOpenOption.WRITE)) {
                    created = true;
                    int n;
                    long bytes = 0;
                    while ((n = in.read(buffer)) != -1) { out.write(buffer, 0, n); bytes += n; }
                    if (bytes != file.size) throw new IOException("Source size changed.");
                }
            } else {
                // long overflow deliberately gives the same 64-bit FNV-1a as C.
                long hash = 0xcbf29ce484222325L, bytes = 0;
                int n;
                while ((n = in.read(buffer)) != -1) {
                    bytes += n;
                    for (int i = 0; i < n; i++) { hash ^= buffer[i] & 255; hash *= 0x100000001b3L; }
                }
                if (bytes != file.size) throw new IOException("Source size changed.");
                file.hash = hash;
            }
            file.ok = true;
        } catch (IOException e) {
            file.ok = false;
            if (created) {
                try { Files.delete(to); }
                catch (IOException cleanupError) { System.err.println("Cannot remove incomplete file: " + to); }
            }
        }
    }

    private static boolean equalFiles(FileJob a, FileJob b) throws IOException {
        try (InputStream x = new BufferedInputStream(Files.newInputStream(a.path));
             InputStream y = new BufferedInputStream(Files.newInputStream(b.path))) {
            byte[] left = new byte[BUFFER_SIZE], right = new byte[BUFFER_SIZE];
            long total = 0;
            for (;;) {
                int n = readBlock(x, left), m = readBlock(y, right);
                if (n != m) return false;
                for (int i = 0; i < n; i++) if (left[i] != right[i]) return false;
                total += n;
                if (n == 0) return total == a.size;
            }
        }
    }

    private static int readBlock(InputStream in, byte[] block) throws IOException {
        int used = 0, n;
        while (used < block.length && (n = in.read(block, used, block.length - used)) != -1) used += n;
        return used;
    }

    private static void run(String command, String rootName, String outputName,
                            int threadCount, boolean apply, boolean quiet) throws Exception {
        if (threadCount < 0 || threadCount > 32) throw new IllegalArgumentException("Threads must be 0..32.");
        Path root = Paths.get(rootName).toRealPath();
        if (!Files.isDirectory(root)) throw new IOException("Expected a source folder.");
        boolean copying = command.equals("organize") && apply;
        long start = System.nanoTime();
        List<FileJob> files = collect(root);
        Path output = null;
        if (command.equals("organize")) {
            output = Paths.get(outputName).toRealPath();
            if (!Files.isDirectory(output)) throw new IOException("Expected an existing output folder.");
            if (root.startsWith(output) || output.startsWith(root))
                throw new IOException("Source and output folders must be separate, with neither inside the other.");
            for (FileJob file : files) {
                if (!quiet) System.out.printf("PLAN\t%s\t%s/%s%n", file.relative, category(file.relative), file.relative);
                if (apply) makeParents(output, target(output, file));
            }
            if (!apply) {
                System.out.printf("PREVIEW\t%d\tNo files copied. Use --apply or confirm in the menu.%n", files.size());
                return;
            }
        }
        long prepared = System.nanoTime();
        Worker[] workers = new Worker[threadCount];
        if (threadCount == 0) {
            // Genuine sequential baseline: no extra threads or queue locking.
            for (FileJob file : files) process(file, output, copying);
        } else {
            WorkQueue queue = new WorkQueue();
            for (int i = 0; i < threadCount; i++) {
                workers[i] = new Worker(i + 1, files, queue, output, copying);
                workers[i].start();
            }
            for (Worker worker : workers) worker.join(); // Wait; also makes result writes visible.
        }
        long worked = System.nanoTime();
        for (FileJob file : files) if (!file.ok) throw new IOException("Operation incomplete: " + file.relative);
        int duplicates = 0;
        long duplicateBytes = 0;
        if (!copying) {
            for (int i = 0; i < files.size(); i++) {
                FileJob current = files.get(i);
                for (int j = 0; j < i; j++) {
                    FileJob previous = files.get(j);
                    if (current.size == previous.size && current.hash == previous.hash && equalFiles(current, previous)) {
                        current.duplicateOf = previous.relative;
                        duplicates++;
                        duplicateBytes += current.size;
                        break;
                    }
                }
            }
        }
        long finished = System.nanoTime();
        for (FileJob file : files)
            if (file.duplicateOf != null)
                System.out.printf("DUPLICATE\t%s\t%s\t%d%n", file.duplicateOf, file.relative, file.size);
        if (!quiet) {
            if (threadCount == 0) System.out.printf("Main thread processed %d files sequentially.%n", files.size());
            for (Worker worker : workers) System.out.printf("%s processed %d files.%n", worker.getName(), worker.completed);
        }
        System.out.printf("SUMMARY\t%d\t%d\t%d\t%d%n", files.size(), duplicates, duplicateBytes, copying ? files.size() : 0);
        System.out.printf(Locale.ROOT, "TIME\t%.3f\t%.3f\t%.3f\t%.3f%n", (finished - start) / 1e6,
                (prepared - start) / 1e6, (worked - prepared) / 1e6, (finished - worked) / 1e6);
    }

    private static String ask(String prompt) {
        System.out.print(prompt);
        if (!INPUT.hasNextLine()) System.exit(0);
        return INPUT.nextLine();
    }

    public static void main(String[] args) {
        try {
            if (args.length == 0) {
                for (;;) {
                    System.out.println("\n+--------------------------------------+\n| FILE FINDER + ORGANIZER  /  JAVA      |\n+--------------------------------------+\n  1  Find duplicates\n  2  Preview / copy files by extension\n  0  Exit");
                    String choice = ask("Choice: ");
                    if (choice.equals("0")) return;
                    if (!choice.equals("1") && !choice.equals("2")) continue;
                    String root = ask("Source folder: ");
                    int threads = Integer.parseInt(ask("Workers (0 = sequential, 2 or 4 recommended): "));
                    if (choice.equals("1")) run("scan", root, null, threads, false, false);
                    else {
                        String output = ask("Existing output folder (separate from source): ");
                        run("organize", root, output, threads, false, false);
                        if (ask("Type COPY to apply this plan: ").equals("COPY"))
                            run("organize", root, output, threads, true, false);
                    }
                }
            }
            if (args.length < 2 || !(args[0].equals("scan") || args[0].equals("organize")))
                throw new IllegalArgumentException("Usage: FileOrganizer scan SOURCE [--threads N] [--quiet]\n"
                        + "       FileOrganizer organize SOURCE EXISTING_OUTPUT [--threads N] [--apply] [--quiet]");
            int position = 2, threads = 2;
            String output = null;
            boolean apply = false, quiet = false;
            if (args[0].equals("organize")) {
                if (args.length < 3) throw new IllegalArgumentException("Output folder is required.");
                output = args[position++];
            }
            while (position < args.length) {
                switch (args[position++]) {
                    case "--quiet": quiet = true; break;
                    case "--apply": apply = true; break;
                    case "--threads":
                        if (position == args.length) throw new IllegalArgumentException("Missing thread count.");
                        threads = Integer.parseInt(args[position++]); break;
                    default: throw new IllegalArgumentException("Unknown option.");
                }
            }
            if (apply && !args[0].equals("organize")) throw new IllegalArgumentException("--apply is only for organize.");
            run(args[0], args[1], output, threads, apply, quiet);
        } catch (Exception e) {
            System.err.println("Error: " + e.getMessage());
            System.exit(1);
        }
    }
}
