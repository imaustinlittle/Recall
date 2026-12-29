// Package callwatch turns snapshots of the PipeWire graph into call start and
// end events, with a little debouncing so a one-poll blip is not a call.
package callwatch

import (
	"time"

	"github.com/imaustin/recall/agent/internal/recorder"
	"github.com/imaustin/recall/agent/internal/tracker"
)

type Detector struct {
	Addr       string // normalized phone address
	StartAfter int    // consecutive polls with a call before it counts
	StopAfter  int    // consecutive polls without one before it ends

	hits, misses int
	active       bool
	firstMiss    time.Time
	far          recorder.Node
}

func New(addr string) *Detector {
	return &Detector{Addr: addr, StartAfter: 2, StopAfter: 3}
}

// Far is the node carrying the caller's voice, from the latest poll that saw a call.
func (d *Detector) Far() recorder.Node { return d.far }

func (d *Detector) path() string { return "pipewire/" + d.Addr }

// Observe takes one snapshot and returns any tracker events it caused. The end
// event is stamped with the first poll that missed the call, so the recorded
// duration does not include the debounce wait.
func (d *Detector) Observe(now time.Time, nodes []recorder.Node) []tracker.Event {
	far, ok := recorder.PhoneCall(nodes, d.Addr)
	if ok {
		d.far = far
		d.misses = 0
		if !d.active {
			d.hits++
			if d.hits >= d.StartAfter {
				d.active = true
				return []tracker.Event{{Path: d.path(), State: tracker.StateActive, At: now}}
			}
		}
		return nil
	}
	d.hits = 0
	if d.active {
		if d.misses == 0 {
			d.firstMiss = now
		}
		d.misses++
		if d.misses >= d.StopAfter {
			d.active = false
			d.misses = 0
			return []tracker.Event{{Path: d.path(), State: tracker.StateDisconnected, At: d.firstMiss}}
		}
	}
	return nil
}
