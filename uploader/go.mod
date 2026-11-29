module github.com/arieleven/qasight/uploader

go 1.22

// The release binaries are built with this Go: a patched one, since an old
// toolchain ships the standard library's known vulnerabilities inside them.
toolchain go1.26.11
