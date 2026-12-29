package callwatch

import (
	"testing"
	"time"

	"github.com/imaustin/recall/agent/internal/recorder"
	"github.com/imaustin/recall/agent/internal/tracker"
)

const addr = "B0:D5:FB:BC:32:AA"

var t0 = time.Date(2026, 12, 29, 18, 0, 0, 0, time.UTC)

func at(s int) time.Time { return t0.Add(time.Duration(s) * time.Second) }

var inCall = []recorder.Node{
	{Name: "bluez_input.B0_D5_FB_BC_32_AA.0", Class: "Stream/Output/Audio", IsBlue: true, Address: addr},
	{Name: "bluez_output.B0_D5_FB_BC_32_AA.1", Class: "Stream/Input/Audio", IsBlue: true, Address: addr},
}
var musicOnly = inCall[:1]
var idle = []recorder.Node{{Name: "alsa_output.speaker", Class: "Audio/Sink"}}

func TestCallStartsAfterTwoPollsAndEndsAfterThree(t *testing.T) {
	d := New(addr)
	if ev := d.Observe(at(0), inCall); len(ev) != 0 {
		t.Fatalf("one poll must not start: %v", ev)
	}
	ev := d.Observe(at(1), inCall)
	if len(ev) != 1 || ev[0].State != tracker.StateActive || !ev[0].At.Equal(at(1)) {
		t.Fatalf("want active at 1s, got %v", ev)
	}
	if d.Far().Name != "bluez_input.B0_D5_FB_BC_32_AA.0" {
		t.Fatalf("far = %q", d.Far().Name)
	}
	d.Observe(at(2), inCall)
	d.Observe(at(30), idle)
	d.Observe(at(31), idle)
	ev = d.Observe(at(32), idle)
	if len(ev) != 1 || ev[0].State != tracker.StateDisconnected || !ev[0].At.Equal(at(30)) {
		t.Fatalf("want disconnect stamped at first miss (30s), got %v", ev)
	}
}

func TestBriefDropoutDoesNotEndTheCall(t *testing.T) {
	d := New(addr)
	d.Observe(at(0), inCall)
	d.Observe(at(1), inCall)
	d.Observe(at(2), idle)
	d.Observe(at(3), idle)
	if ev := d.Observe(at(4), inCall); len(ev) != 0 {
		t.Fatalf("call resumed, nothing should be emitted: %v", ev)
	}
	// Misses restart from zero after the call resumes.
	d.Observe(at(5), idle)
	d.Observe(at(6), idle)
	if ev := d.Observe(at(7), idle); len(ev) != 1 || !ev[0].At.Equal(at(5)) {
		t.Fatalf("got %v", ev)
	}
}

func TestMusicNeverStartsACall(t *testing.T) {
	d := New(addr)
	for i := 0; i < 10; i++ {
		if ev := d.Observe(at(i), musicOnly); len(ev) != 0 {
			t.Fatalf("music started a call: %v", ev)
		}
	}
}

func TestOtherDevicesAreIgnored(t *testing.T) {
	d := New("00:11:22:33:44:55")
	for i := 0; i < 5; i++ {
		if ev := d.Observe(at(i), inCall); len(ev) != 0 {
			t.Fatalf("a different phone's call was picked up: %v", ev)
		}
	}
}

func TestEventsDriveTheTracker(t *testing.T) {
	d, tr := New(addr), tracker.New()
	var starts, stops int
	feed := func(sec int, nodes []recorder.Node) {
		for _, ev := range d.Observe(at(sec), nodes) {
			for _, a := range tr.Update(ev) {
				if a.Kind == tracker.Start {
					starts++
				} else {
					stops++
				}
			}
		}
	}
	feed(0, inCall)
	feed(1, inCall)
	feed(2, idle)
	feed(3, idle)
	feed(4, idle)
	if starts != 1 || stops != 1 {
		t.Fatalf("starts=%d stops=%d", starts, stops)
	}
}
