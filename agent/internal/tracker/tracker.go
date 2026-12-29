// Package tracker turns phone-call state changes into "start recording" and
// "stop recording" decisions. It has no D-Bus or audio code, so it is easy to test.
package tracker

import "time"

type Direction string

const (
	DirectionUnknown  Direction = ""
	DirectionIncoming Direction = "incoming"
	DirectionOutgoing Direction = "outgoing"
)

// Call states as reported by org.pipewire.Telephony.Call1.
const (
	StateIncoming     = "incoming"
	StateWaiting      = "waiting"
	StateDialing      = "dialing"
	StateAlerting     = "alerting"
	StateActive       = "active"
	StateHeld         = "held"
	StateDisconnected = "disconnected"
)

// Event is one observation about a call.
type Event struct {
	Path    string // D-Bus object path of the call
	State   string // empty when the event carries no state
	Number  string // caller ID, empty when unchanged
	Removed bool   // the call object disappeared
	Reset   bool   // the telephony service went away; forget everything
	At      time.Time
}

// Session describes a call that is being recorded.
type Session struct {
	Path      string
	Number    string
	Direction Direction
	StartedAt time.Time
}

type ActionKind int

const (
	Start ActionKind = iota + 1
	Stop
)

type Action struct {
	Kind    ActionKind
	Session Session
	EndedAt time.Time // set on Stop
}

type call struct {
	direction Direction
	number    string
}

// Tracker follows calls and records at most one at a time.
type Tracker struct {
	calls   map[string]*call
	current *Session
}

func New() *Tracker { return &Tracker{calls: map[string]*call{}} }

func directionFor(state string) Direction {
	switch state {
	case StateIncoming, StateWaiting:
		return DirectionIncoming
	case StateDialing, StateAlerting:
		return DirectionOutgoing
	}
	return DirectionUnknown
}

// Update feeds one event in and returns what the caller should do.
func (t *Tracker) Update(ev Event) []Action {
	if ev.Reset {
		t.calls = map[string]*call{}
		return t.stop(ev.At)
	}

	c := t.calls[ev.Path]
	if c == nil && !ev.Removed {
		c = &call{}
		t.calls[ev.Path] = c
	}

	if ev.Removed {
		delete(t.calls, ev.Path)
		if t.current != nil && t.current.Path == ev.Path {
			return t.stop(ev.At)
		}
		return nil
	}

	if ev.Number != "" {
		c.number = ev.Number
		if t.current != nil && t.current.Path == ev.Path {
			t.current.Number = ev.Number
		}
	}
	if c.direction == DirectionUnknown {
		c.direction = directionFor(ev.State)
	}

	switch ev.State {
	case StateActive:
		if t.current == nil {
			t.current = &Session{
				Path:      ev.Path,
				Number:    c.number,
				Direction: c.direction,
				StartedAt: ev.At,
			}
			return []Action{{Kind: Start, Session: *t.current}}
		}
	case StateDisconnected:
		delete(t.calls, ev.Path)
		if t.current != nil && t.current.Path == ev.Path {
			return t.stop(ev.At)
		}
	}
	return nil
}

func (t *Tracker) stop(at time.Time) []Action {
	if t.current == nil {
		return nil
	}
	s := *t.current
	t.current = nil
	return []Action{{Kind: Stop, Session: s, EndedAt: at}}
}
