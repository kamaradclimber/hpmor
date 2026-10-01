#!/bin/sh

# Build the 6 volumes in parallel, then the dust jackets in parallel
# (they embed the volume PDFs, so they need the volumes built first).
# One capture log per build, then a per-build summary.
# Exits non-zero if any build failed.

VOLUMES="hpmor-1 hpmor-2 hpmor-3 hpmor-4 hpmor-5 hpmor-6"
JACKETS="hpmor-dust-jacket-1 hpmor-dust-jacket-2 hpmor-dust-jacket-3 hpmor-dust-jacket-4 hpmor-dust-jacket-5 hpmor-dust-jacket-6"

failed=""

build_all() {
    running=""
    for book in $1; do
        echo "[build] $book: compiling..."
        latexmk -interaction=nonstopmode "$book" > "$book.build.log" 2>&1 &
        running="$running $book@$!"
    done
    for entry in $running; do
        book=${entry%@*}
        pid=${entry#*@}
        if wait "$pid" && [ -f "$book.pdf" ]; then
            echo "[build] $book: OK ($(du -h "$book.pdf" | cut -f1))"
        else
            failed="$failed $book"
            echo "[build] $book: FAILED"
        fi
    done
}

build_all "$VOLUMES"
build_all "$JACKETS"

for book in $failed; do
    echo "----- errors from $book -----"
    if grep -q '^!' "$book.log"; then
        grep -m 10 -B 1 -A 4 '^!' "$book.log"
    else
        tail -n 30 "$book.build.log"
    fi
    echo "----- full output in $book.build.log -----"
done

[ -z "$failed" ]
