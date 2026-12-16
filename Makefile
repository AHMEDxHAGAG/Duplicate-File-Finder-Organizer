CC = gcc
CFLAGS = -std=c11 -O2 -Wall -Wextra -Wpedantic -pthread
GO = go

.PHONY: all clean samples test benchmark
all: build/file_organizer build/java/FileOrganizer.class build/file_organizer_go

build/file_organizer: c/file_organizer.c
	mkdir -p build
	$(CC) $(CFLAGS) $< -o $@

build/java/FileOrganizer.class: java/FileOrganizer.java
	mkdir -p build/java
	javac -source 8 -target 8 -d build/java $<

build/file_organizer_go: go/file_organizer.go go/go.mod
	mkdir -p build
	cd go && $(GO) build -o ../build/file_organizer_go .

samples:
	python3 scripts/generate_samples.py

test: all
	python3 scripts/test_project.py

benchmark: all samples
	python3 scripts/benchmark.py

clean:
	rm -f build/file_organizer build/file_organizer_go build/java/*.class
