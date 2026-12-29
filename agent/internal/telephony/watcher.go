// Package telephony watches org.pipewire.Telephony on the session bus and turns
// what it sees into tracker events.
package telephony

import (
	"context"
	"fmt"
	"strings"
	"time"

	"github.com/godbus/dbus/v5"

	"github.com/imaustin/recall/agent/internal/tracker"
)

const (
	busName      = "org.pipewire.Telephony"
	rootPath     = "/org/pipewire/Telephony"
	callIface    = "org.pipewire.Telephony.Call1"
	agIface      = "org.pipewire.Telephony.AudioGateway1"
	objMgrIface  = "org.freedesktop.DBus.ObjectManager"
	propsIface   = "org.freedesktop.DBus.Properties"
	withheldText = "withheld"
)

type managed = map[dbus.ObjectPath]map[string]map[string]dbus.Variant

// Watch connects to the session bus and sends events until ctx ends. If the
// telephony service restarts (WirePlumber restart), it sends a Reset and rescans.
func Watch(ctx context.Context, out chan<- tracker.Event) error {
	conn, err := dbus.ConnectSessionBus()
	if err != nil {
		return fmt.Errorf("connect to session bus: %w", err)
	}
	defer conn.Close()

	ns := dbus.WithMatchPathNamespace(dbus.ObjectPath(rootPath))
	for _, m := range [][]dbus.MatchOption{
		{ns, dbus.WithMatchInterface(propsIface), dbus.WithMatchMember("PropertiesChanged")},
		{ns, dbus.WithMatchInterface(objMgrIface), dbus.WithMatchMember("InterfacesAdded")},
		{ns, dbus.WithMatchInterface(objMgrIface), dbus.WithMatchMember("InterfacesRemoved")},
	} {
		if err := conn.AddMatchSignal(m...); err != nil {
			return fmt.Errorf("add match: %w", err)
		}
	}
	if err := conn.AddMatchSignal(
		dbus.WithMatchSender("org.freedesktop.DBus"),
		dbus.WithMatchInterface("org.freedesktop.DBus"),
		dbus.WithMatchMember("NameOwnerChanged"),
		dbus.WithMatchArg(0, busName),
	); err != nil {
		return fmt.Errorf("add match: %w", err)
	}

	sig := make(chan *dbus.Signal, 64)
	conn.Signal(sig)
	defer conn.RemoveSignal(sig)

	send := func(ev tracker.Event) {
		if ev.At.IsZero() {
			ev.At = time.Now()
		}
		select {
		case out <- ev:
		case <-ctx.Done():
		}
	}

	scan := func() { scanExisting(conn, send) }
	scan()

	for {
		select {
		case <-ctx.Done():
			return nil
		case s, ok := <-sig:
			if !ok {
				return fmt.Errorf("session bus connection closed")
			}
			if s.Name == "org.freedesktop.DBus.NameOwnerChanged" {
				send(tracker.Event{Reset: true})
				if len(s.Body) == 3 {
					if newOwner, _ := s.Body[2].(string); newOwner != "" {
						time.Sleep(500 * time.Millisecond) // let the service publish its objects
						scan()
					}
				}
				continue
			}
			if ev, ok := eventFromSignal(s); ok {
				send(ev)
			}
		}
	}
}

func scanExisting(conn *dbus.Conn, send func(tracker.Event)) {
	seen := map[dbus.ObjectPath]bool{}
	var visit func(path dbus.ObjectPath)
	visit = func(path dbus.ObjectPath) {
		if seen[path] {
			return
		}
		seen[path] = true
		var objs managed
		call := conn.Object(busName, path).Call(objMgrIface+".GetManagedObjects", 0)
		if call.Err != nil || call.Store(&objs) != nil {
			return
		}
		for p, ifaces := range objs {
			if props, ok := ifaces[callIface]; ok {
				send(eventFromProps(string(p), props))
			}
			if _, ok := ifaces[agIface]; ok {
				visit(p)
			}
		}
	}
	visit(rootPath)
}

func eventFromSignal(s *dbus.Signal) (tracker.Event, bool) {
	switch s.Name {
	case propsIface + ".PropertiesChanged":
		if len(s.Body) < 2 {
			return tracker.Event{}, false
		}
		iface, _ := s.Body[0].(string)
		props, _ := s.Body[1].(map[string]dbus.Variant)
		if iface != callIface {
			return tracker.Event{}, false
		}
		return eventFromProps(string(s.Path), props), true
	case objMgrIface + ".InterfacesAdded":
		if len(s.Body) < 2 {
			return tracker.Event{}, false
		}
		path, _ := s.Body[0].(dbus.ObjectPath)
		ifaces, _ := s.Body[1].(map[string]map[string]dbus.Variant)
		props, ok := ifaces[callIface]
		if !ok {
			return tracker.Event{}, false
		}
		return eventFromProps(string(path), props), true
	case objMgrIface + ".InterfacesRemoved":
		if len(s.Body) < 2 {
			return tracker.Event{}, false
		}
		path, _ := s.Body[0].(dbus.ObjectPath)
		names, _ := s.Body[1].([]string)
		for _, n := range names {
			if n == callIface {
				return tracker.Event{Path: string(path), Removed: true}, true
			}
		}
	}
	return tracker.Event{}, false
}

func eventFromProps(path string, props map[string]dbus.Variant) tracker.Event {
	ev := tracker.Event{Path: path}
	if v, ok := props["State"]; ok {
		ev.State, _ = v.Value().(string)
	}
	if v, ok := props["LineIdentification"]; ok {
		ev.Number = CleanNumber(v.Value())
	}
	return ev
}

// CleanNumber returns a usable phone number, or "" for withheld or empty values.
func CleanNumber(v any) string {
	s, _ := v.(string)
	s = strings.TrimSpace(s)
	if s == "" || strings.EqualFold(s, withheldText) {
		return ""
	}
	return s
}
