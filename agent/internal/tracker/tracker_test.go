package tracker

import (
	"testing"
	"time"
)

var t0 = time.Date(2026, 12, 29, 12, 0, 0, 0, time.UTC)

func at(s int) time.Time { return t0.Add(time.Duration(s) * time.Second) }

func TestIncomingCallRecordsFromAnswerToHangup(t *testing.T) {
	tr := New()
	if a := tr.Update(Event{Path: "/c1", State: StateIncoming, Number: "+14045550100", At: at(0)}); len(a) != 0 {
		t.Fatalf("ringing must not record: %v", a)
	}
	a := tr.Update(Event{Path: "/c1", State: StateActive, At: at(5)})
	if len(a) != 1 || a[0].Kind != Start {
		t.Fatalf("want Start, got %v", a)
	}
	s := a[0].Session
	if s.Direction != DirectionIncoming || s.Number != "+14045550100" || !s.StartedAt.Equal(at(5)) {
		t.Fatalf("bad session: %+v", s)
	}
	a = tr.Update(Event{Path: "/c1", State: StateDisconnected, At: at(65)})
	if len(a) != 1 || a[0].Kind != Stop || !a[0].EndedAt.Equal(at(65)) {
		t.Fatalf("want Stop, got %v", a)
	}
}

func TestOutgoingDirection(t *testing.T) {
	tr := New()
	tr.Update(Event{Path: "/c1", State: StateDialing, Number: "5551234", At: at(0)})
	tr.Update(Event{Path: "/c1", State: StateAlerting, At: at(1)})
	a := tr.Update(Event{Path: "/c1", State: StateActive, At: at(4)})
	if a[0].Session.Direction != DirectionOutgoing {
		t.Fatalf("direction = %q", a[0].Session.Direction)
	}
}

func TestHoldDoesNotStopRecording(t *testing.T) {
	tr := New()
	tr.Update(Event{Path: "/c1", State: StateIncoming, At: at(0)})
	tr.Update(Event{Path: "/c1", State: StateActive, At: at(1)})
	if a := tr.Update(Event{Path: "/c1", State: StateHeld, At: at(10)}); len(a) != 0 {
		t.Fatalf("held must not stop: %v", a)
	}
	if a := tr.Update(Event{Path: "/c1", State: StateActive, At: at(20)}); len(a) != 0 {
		t.Fatalf("resuming must not restart: %v", a)
	}
}

func TestRemovedObjectStopsRecording(t *testing.T) {
	tr := New()
	tr.Update(Event{Path: "/c1", State: StateActive, At: at(0)})
	a := tr.Update(Event{Path: "/c1", Removed: true, At: at(30)})
	if len(a) != 1 || a[0].Kind != Stop {
		t.Fatalf("want Stop, got %v", a)
	}
}

func TestOnlyOneRecordingAtATime(t *testing.T) {
	tr := New()
	tr.Update(Event{Path: "/c1", State: StateActive, At: at(0)})
	if a := tr.Update(Event{Path: "/c2", State: StateActive, At: at(5)}); len(a) != 0 {
		t.Fatalf("second call must not start a second recording: %v", a)
	}
	// Ending the second call does not stop the first recording.
	if a := tr.Update(Event{Path: "/c2", State: StateDisconnected, At: at(9)}); len(a) != 0 {
		t.Fatalf("unrelated hangup stopped recording: %v", a)
	}
	if a := tr.Update(Event{Path: "/c1", State: StateDisconnected, At: at(20)}); len(a) != 1 {
		t.Fatalf("want Stop for the first call, got %v", a)
	}
}

func TestNumberArrivingLateIsKept(t *testing.T) {
	tr := New()
	tr.Update(Event{Path: "/c1", State: StateIncoming, At: at(0)})
	tr.Update(Event{Path: "/c1", State: StateActive, At: at(2)})
	tr.Update(Event{Path: "/c1", Number: "+14045550100", At: at(3)})
	a := tr.Update(Event{Path: "/c1", State: StateDisconnected, At: at(9)})
	if a[0].Session.Number != "+14045550100" {
		t.Fatalf("number = %q", a[0].Session.Number)
	}
}

func TestResetStopsRecording(t *testing.T) {
	tr := New()
	tr.Update(Event{Path: "/c1", State: StateActive, At: at(0)})
	a := tr.Update(Event{Reset: true, At: at(12)})
	if len(a) != 1 || a[0].Kind != Stop {
		t.Fatalf("want Stop on reset, got %v", a)
	}
	if a := tr.Update(Event{Reset: true, At: at(13)}); len(a) != 0 {
		t.Fatalf("second reset should do nothing: %v", a)
	}
}

func TestCallAlreadyActiveWhenAgentStarts(t *testing.T) {
	tr := New()
	a := tr.Update(Event{Path: "/c1", State: StateActive, Number: "x", At: at(0)})
	if len(a) != 1 || a[0].Session.Direction != DirectionUnknown {
		t.Fatalf("want Start with unknown direction, got %v", a)
	}
}
