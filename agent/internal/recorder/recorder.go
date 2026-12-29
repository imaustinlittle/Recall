// Package recorder captures the two sides of a call with pw-record and merges
// them into one stereo file: microphone on the left, the caller on the right.
package recorder

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"time"
)

const sampleRate = "16000"

// RecordArgs builds the pw-record command line for one mono capture.
// An empty target records from the default device.
func RecordArgs(target, outFile string) []string {
	args := []string{"--rate", sampleRate, "--channels", "1", "--format", "s16"}
	if target != "" {
		args = append(args, "--target", target)
	}
	return append(args, outFile)
}

// MergeArgs builds the ffmpeg command line that puts `me` on the left channel
// and `them` on the right, and encodes to Opus in an Ogg container.
func MergeArgs(me, them, out string) []string {
	return []string{
		"-y", "-loglevel", "error",
		"-i", me, "-i", them,
		"-filter_complex", "[0:a][1:a]join=inputs=2:channel_layout=stereo:map=0.0-FL|1.0-FR[a]",
		"-map", "[a]",
		"-c:a", "libopus", "-b:a", "48k",
		out,
	}
}

// Recording is one call in progress.
type Recording struct {
	dir      string
	me, them string
	meCmd    *exec.Cmd
	themCmd  *exec.Cmd
	Started  time.Time
}

// Start begins capturing. micTarget and farTarget may be empty to use the
// default microphone; farTarget must name the phone's audio node.
func Start(dir, id, micTarget, farTarget string) (*Recording, error) {
	if farTarget == "" {
		return nil, fmt.Errorf("no node found for the caller's audio")
	}
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return nil, err
	}
	r := &Recording{
		dir:     dir,
		me:      filepath.Join(dir, id+".me.wav"),
		them:    filepath.Join(dir, id+".them.wav"),
		Started: time.Now(),
	}
	r.meCmd = exec.Command("pw-record", RecordArgs(micTarget, r.me)...)
	r.themCmd = exec.Command("pw-record", RecordArgs(farTarget, r.them)...)
	if err := r.meCmd.Start(); err != nil {
		return nil, fmt.Errorf("start microphone capture: %w", err)
	}
	if err := r.themCmd.Start(); err != nil {
		_ = r.meCmd.Process.Kill()
		return nil, fmt.Errorf("start call capture: %w", err)
	}
	return r, nil
}

// Stop ends both captures, merges them, and returns the stereo file's path.
func (r *Recording) Stop(id string) (string, error) {
	for _, c := range []*exec.Cmd{r.meCmd, r.themCmd} {
		if c != nil && c.Process != nil {
			_ = c.Process.Signal(syscall.SIGINT) // pw-record finalizes the WAV on SIGINT
		}
	}
	for _, c := range []*exec.Cmd{r.meCmd, r.themCmd} {
		if c != nil {
			_ = c.Wait()
		}
	}
	defer os.Remove(r.me)
	defer os.Remove(r.them)

	out := filepath.Join(r.dir, id+".ogg")
	cmd := exec.Command("ffmpeg", MergeArgs(r.me, r.them, out)...)
	if msg, err := cmd.CombinedOutput(); err != nil {
		return "", fmt.Errorf("merge channels: %w: %s", err, msg)
	}
	return out, nil
}
