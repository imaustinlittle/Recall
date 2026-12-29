package uploader

import (
	"context"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func writeCall(t *testing.T, dir, id string) string {
	t.Helper()
	p := filepath.Join(dir, id+".ogg")
	if err := os.WriteFile(p, []byte("OggS fake"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := Spool(p, Meta{Phone: "+14045550100", Direction: "incoming", StartedAt: time.Date(2026, 12, 29, 12, 0, 0, 0, time.UTC), Seconds: 42}); err != nil {
		t.Fatal(err)
	}
	return p
}

func TestUploadSendsBearerTokenAndFields(t *testing.T) {
	var gotAuth, gotPhone, gotDir, gotDur, gotFile string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/api/agent/calls" || r.Method != "POST" {
			t.Errorf("bad request %s %s", r.Method, r.URL.Path)
		}
		gotAuth = r.Header.Get("Authorization")
		_ = r.ParseMultipartForm(1 << 20)
		gotPhone = r.FormValue("contact_phone")
		gotDir = r.FormValue("call_direction")
		gotDur = r.FormValue("duration_seconds")
		if f, h, err := r.FormFile("file"); err == nil {
			gotFile = h.Filename
			f.Close()
		}
		w.WriteHeader(201)
	}))
	defer srv.Close()
	dir := t.TempDir()
	p := writeCall(t, dir, "c1")
	m, _ := ReadMeta(p)
	if err := New(srv.URL, "rcl_x").Upload(context.Background(), p, m); err != nil {
		t.Fatal(err)
	}
	if gotAuth != "Bearer rcl_x" || gotPhone != "+14045550100" || gotDir != "incoming" || gotDur != "42" || gotFile != "c1.ogg" {
		t.Fatalf("auth=%q phone=%q dir=%q dur=%q file=%q", gotAuth, gotPhone, gotDir, gotDur, gotFile)
	}
}

func TestFlushRemovesUploadedKeepsFailedAndParksRejected(t *testing.T) {
	status := map[string]int{}
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_ = r.ParseMultipartForm(1 << 20)
		_, h, _ := r.FormFile("file")
		w.WriteHeader(status[h.Filename])
	}))
	defer srv.Close()
	dir := t.TempDir()
	ok := writeCall(t, dir, "ok")
	retry := writeCall(t, dir, "retry")
	bad := writeCall(t, dir, "bad")
	status["ok.ogg"], status["retry.ogg"], status["bad.ogg"] = 201, 503, 401

	New(srv.URL, "rcl_x").Flush(context.Background(), dir, func(string, ...any) {})

	if _, err := os.Stat(ok); !os.IsNotExist(err) {
		t.Error("uploaded file should be removed")
	}
	if _, err := os.Stat(retry); err != nil {
		t.Error("retryable file must stay")
	}
	if _, err := os.Stat(bad); !os.IsNotExist(err) {
		t.Error("rejected file should be renamed")
	}
	if _, err := os.Stat(bad + ".rejected"); err != nil {
		t.Error("rejected file should exist as .rejected")
	}
	if left, _ := Pending(dir); len(left) != 1 {
		t.Errorf("pending = %v", left)
	}
}
