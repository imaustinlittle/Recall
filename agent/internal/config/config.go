// Package config loads the agent's settings from a JSON file.
package config

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"github.com/imaustin/recall/agent/internal/btaddr"
)

type Config struct {
	// URL is the Recall base address, for example https://recall.example.com
	URL string `json:"url"`
	// Token is an agent token created in Recall (starts with rcl_).
	Token string `json:"token"`
	// AcknowledgeRecordingLaws must be true. It records that you know that
	// recording calls may need the consent of everyone on the line.
	AcknowledgeRecordingLaws bool `json:"acknowledge_recording_laws"`
	// PhoneAddress is the Bluetooth address of the phone whose calls get recorded,
	// for example B0:D5:FB:BC:32:AA. Required, so calls on other Bluetooth
	// devices (a headset in a video meeting, say) are never recorded.
	PhoneAddress string `json:"phone_address"`
	// MicTarget is the PipeWire node name of your microphone. Empty means the default.
	MicTarget string `json:"mic_target"`
	// FarTarget forces the PipeWire node that carries the caller. Empty means auto-detect.
	FarTarget string `json:"far_target"`
	// MinSeconds is the shortest call that gets uploaded.
	MinSeconds int `json:"min_seconds"`
	// SpoolDir holds recordings until they are uploaded.
	SpoolDir string `json:"spool_dir"`
	// Notify turns desktop notifications on or off. Default is on.
	Notify *bool `json:"notify"`
}

func DefaultPath() string {
	if d, err := os.UserConfigDir(); err == nil {
		return filepath.Join(d, "recall-agent", "config.json")
	}
	return "config.json"
}

func DefaultSpoolDir() string {
	if d := os.Getenv("XDG_STATE_HOME"); d != "" {
		return filepath.Join(d, "recall-agent", "spool")
	}
	if h, err := os.UserHomeDir(); err == nil {
		return filepath.Join(h, ".local", "state", "recall-agent", "spool")
	}
	return "spool"
}

// Load reads and validates the file. The file must not be readable by others
// because it holds the token.
func Load(path string) (*Config, error) {
	st, err := os.Stat(path)
	if err != nil {
		return nil, err
	}
	if st.Mode().Perm()&0o077 != 0 {
		return nil, fmt.Errorf("%s is readable by other users; run: chmod 600 %s", path, path)
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	return Parse(raw)
}

func Parse(raw []byte) (*Config, error) {
	var c Config
	if err := json.Unmarshal(raw, &c); err != nil {
		return nil, fmt.Errorf("parse config: %w", err)
	}
	c.URL = strings.TrimRight(strings.TrimSpace(c.URL), "/")
	c.Token = strings.TrimSpace(c.Token)
	if a, ok := btaddr.Normalize(c.PhoneAddress); ok {
		c.PhoneAddress = a
	}
	if c.MinSeconds <= 0 {
		c.MinSeconds = 10
	}
	if c.SpoolDir == "" {
		c.SpoolDir = DefaultSpoolDir()
	}
	return &c, c.Validate()
}

func (c *Config) Validate() error {
	switch {
	case !strings.HasPrefix(c.URL, "https://") && !strings.HasPrefix(c.URL, "http://"):
		return errors.New("url must start with https:// (or http:// for a local test)")
	case !strings.HasPrefix(c.Token, "rcl_"):
		return errors.New("token must be an agent token that starts with rcl_")
	case c.PhoneAddress == "":
		return errors.New("set phone_address to your phone's Bluetooth address (find it with: bluetoothctl devices)")
	case !validAddr(c.PhoneAddress):
		return fmt.Errorf("phone_address %q is not a Bluetooth address like B0:D5:FB:BC:32:AA", c.PhoneAddress)
	case !c.AcknowledgeRecordingLaws:
		return errors.New("set acknowledge_recording_laws to true after you have read your local call recording rules")
	}
	return nil
}

func (c *Config) NotifyEnabled() bool { return c.Notify == nil || *c.Notify }

func validAddr(s string) bool {
	a, ok := btaddr.Normalize(s)
	return ok && a == s
}
