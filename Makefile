CC = gcc
CFLAGS = -std=c11 -O2 -Wall -Wextra -Wpedantic -pthread
GO = go
CARGO = cargo

.PHONY: all clean samples test benchmark
all: build/file_organizer build/java/FileOrganizer.class build/file_organizer_go build/file_organizer_rust build/file_organizer_cgo

build/file_organizer: c/file_organizer.c
	mkdir -p build
	$(CC) $(CFLAGS) $< -o $@

build/java/FileOrganizer.class: java/FileOrganizer.java
	mkdir -p build/java
	javac -source 8 -target 8 -d build/java $<

build/file_organizer_go: go/file_organizer.go go/go.mod
	mkdir -p build
	cd go && $(GO) build -o ../build/file_organizer_go .

build/file_organizer_rust: rust/src/main.rs rust/Cargo.toml
	mkdir -p build
	cd rust && $(CARGO) build --release
	cp rust/target/release/file_organizer_rust build/file_organizer_rust

build/file_organizer_cgo: cgo/file_organizer.go cgo/hash.c cgo/hash.h cgo/go.mod
	mkdir -p build
	cd cgo && CGO_ENABLED=1 $(GO) build -o ../build/file_organizer_cgo .

samples:
	python3 scripts/generate_samples.py

test: all
	python3 scripts/test_project.py

benchmark: all samples
	python3 scripts/benchmark.py

clean:
	rm -f build/file_organizer build/file_organizer_go build/file_organizer_rust build/file_organizer_cgo build/java/*.class
	rm -rf rust/target
