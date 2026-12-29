// Package uploader sends finished recordings to Recall and keeps a spool
// of anything that could not be sent yet.
package uploader

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"mime/multipart"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

// Meta describes one recorded call. It is stored next to the audio file.
type Meta struct {
	Phone     string    `json:"phone,omitempty"`
	Direction string    `json:"direction,omitempty"`
	StartedAt time.Time `json:"started_at"`
	Seconds   int       `json:"seconds"`
}

type Client struct {
	BaseURL string
	Token   string
	HTTP    *http.Client
}

func New(baseURL, token string) *Client {
	return &Client{BaseURL: baseURL, Token: token, HTTP: &http.Client{Timeout: 10 * time.Minute}}
}

// PermanentError means retrying will not help (bad token, rejected file).
type PermanentError struct {
	Status int
	Body   string
}

func (e *PermanentError) Error() string {
	return fmt.Sprintf("upload rejected (%d): %s", e.Status, e.Body)
}

// Form builds the multipart body for a call upload.
func Form(audioPath string, m Meta) (body *bytes.Buffer, contentType string, err error) {
	body = &bytes.Buffer{}
	w := multipart.NewWriter(body)
	if m.Phone != "" {
		_ = w.WriteField("contact_phone", m.Phone)
	}
	if m.Direction != "" {
		_ = w.WriteField("call_direction", m.Direction)
	}
	_ = w.WriteField("started_at", m.StartedAt.UTC().Format(time.RFC3339))
	_ = w.WriteField("duration_seconds", strconv.Itoa(m.Seconds))
	fw, err := w.CreateFormFile("file", filepath.Base(audioPath))
	if err != nil {
		return nil, "", err
	}
	f, err := os.Open(audioPath)
	if err != nil {
		return nil, "", err
	}
	defer f.Close()
	if _, err := io.Copy(fw, f); err != nil {
		return nil, "", err
	}
	if err := w.Close(); err != nil {
		return nil, "", err
	}
	return body, w.FormDataContentType(), nil
}

// Upload sends one recording. Network errors and 5xx/429 are retryable;
// other 4xx are a PermanentError.
func (c *Client) Upload(ctx context.Context, audioPath string, m Meta) error {
	body, ct, err := Form(audioPath, m)
	if err != nil {
		return err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, c.BaseURL+"/api/agent/calls", body)
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", ct)
	req.Header.Set("Authorization", "Bearer "+c.Token)
	resp, err := c.HTTP.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode >= 200 && resp.StatusCode < 300 {
		return nil
	}
	b, _ := io.ReadAll(io.LimitReader(resp.Body, 512))
	if resp.StatusCode == http.StatusTooManyRequests || resp.StatusCode >= 500 {
		return fmt.Errorf("server returned %d", resp.StatusCode)
	}
	return &PermanentError{Status: resp.StatusCode, Body: strings.TrimSpace(string(b))}
}

// Spool saves metadata beside the audio file so an upload can be retried later.
func Spool(audioPath string, m Meta) error {
	b, err := json.Marshal(m)
	if err != nil {
		return err
	}
	return os.WriteFile(strings.TrimSuffix(audioPath, filepath.Ext(audioPath))+".json", b, 0o600)
}

// Pending lists audio files in dir that have metadata.
func Pending(dir string) ([]string, error) {
	metas, err := filepath.Glob(filepath.Join(dir, "*.json"))
	if err != nil {
		return nil, err
	}
	var out []string
	for _, m := range metas {
		audio := strings.TrimSuffix(m, ".json") + ".ogg"
		if _, err := os.Stat(audio); err == nil {
			out = append(out, audio)
		}
	}
	return out, nil
}

func ReadMeta(audioPath string) (Meta, error) {
	var m Meta
	b, err := os.ReadFile(strings.TrimSuffix(audioPath, filepath.Ext(audioPath)) + ".json")
	if err != nil {
		return m, err
	}
	return m, json.Unmarshal(b, &m)
}

// Remove deletes an uploaded recording and its metadata.
func Remove(audioPath string) {
	_ = os.Remove(audioPath)
	_ = os.Remove(strings.TrimSuffix(audioPath, filepath.Ext(audioPath)) + ".json")
}

// Flush tries every spooled recording once. Uploaded ones are removed. Files the
// server rejects permanently are renamed to *.rejected so they stop retrying.
func (c *Client) Flush(ctx context.Context, dir string, logf func(string, ...any)) {
	files, _ := Pending(dir)
	for _, f := range files {
		m, err := ReadMeta(f)
		if err != nil {
			logf("skip %s: %v", filepath.Base(f), err)
			continue
		}
		err = c.Upload(ctx, f, m)
		var perm *PermanentError
		switch {
		case err == nil:
			logf("uploaded %s", filepath.Base(f))
			Remove(f)
		case asPermanent(err, &perm):
			logf("server rejected %s: %v; keeping it as .rejected", filepath.Base(f), perm)
			_ = os.Rename(f, f+".rejected")
		default:
			logf("upload of %s failed, will retry: %v", filepath.Base(f), err)
		}
	}
}

func asPermanent(err error, target **PermanentError) bool {
	p, ok := err.(*PermanentError)
	if ok {
		*target = p
	}
	return ok
}
