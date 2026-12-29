package config

import (
	"os"
	"path/filepath"
	"testing"
)

const good = `{"url":"https://recall.example.com/","token":"rcl_abc","acknowledge_recording_laws":true}`

func TestParseDefaultsAndTrim(t *testing.T) {
	c, err := Parse([]byte(good))
	if err != nil {
		t.Fatal(err)
	}
	if c.URL != "https://recall.example.com" || c.MinSeconds != 10 || c.SpoolDir == "" || !c.NotifyEnabled() {
		t.Fatalf("%+v", c)
	}
}

func TestParseRejectsBadInput(t *testing.T) {
	cases := map[string]string{
		"no ack":    `{"url":"https://x","token":"rcl_a"}`,
		"bad token": `{"url":"https://x","token":"abc","acknowledge_recording_laws":true}`,
		"bad url":   `{"url":"recall.local","token":"rcl_a","acknowledge_recording_laws":true}`,
		"bad json":  `{`,
	}
	for name, in := range cases {
		if _, err := Parse([]byte(in)); err == nil {
			t.Errorf("%s: expected an error", name)
		}
	}
}

func TestLoadRefusesWorldReadableFile(t *testing.T) {
	p := filepath.Join(t.TempDir(), "config.json")
	if err := os.WriteFile(p, []byte(good), 0o644); err != nil {
		t.Fatal(err)
	}
	if _, err := Load(p); err == nil {
		t.Fatal("expected a permissions error")
	}
	if err := os.Chmod(p, 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := Load(p); err != nil {
		t.Fatal(err)
	}
}
