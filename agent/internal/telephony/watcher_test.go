package telephony

import (
	"testing"

	"github.com/godbus/dbus/v5"

	"github.com/imaustin/recall/agent/internal/tracker"
)

func TestCleanNumber(t *testing.T) {
	cases := map[string]string{"+14045550100": "+14045550100", "  5551234 ": "5551234", "withheld": "", "WITHHELD": "", "": ""}
	for in, want := range cases {
		if got := CleanNumber(in); got != want {
			t.Errorf("CleanNumber(%q) = %q, want %q", in, got, want)
		}
	}
	if CleanNumber(42) != "" {
		t.Error("non-string should give empty")
	}
}

func TestEventFromPropertiesChanged(t *testing.T) {
	s := &dbus.Signal{
		Path: "/org/pipewire/Telephony/ag0/call1",
		Name: propsIface + ".PropertiesChanged",
		Body: []any{callIface, map[string]dbus.Variant{"State": dbus.MakeVariant("active")}, []string{}},
	}
	ev, ok := eventFromSignal(s)
	if !ok || ev.State != tracker.StateActive || ev.Path != "/org/pipewire/Telephony/ag0/call1" {
		t.Fatalf("got %+v ok=%v", ev, ok)
	}
}

func TestOtherInterfacesAreIgnored(t *testing.T) {
	s := &dbus.Signal{
		Path: "/org/pipewire/Telephony/ag0",
		Name: propsIface + ".PropertiesChanged",
		Body: []any{agIface, map[string]dbus.Variant{"SpeakerVolume": dbus.MakeVariant(byte(5))}, []string{}},
	}
	if _, ok := eventFromSignal(s); ok {
		t.Fatal("audio gateway property change must be ignored")
	}
}

func TestInterfacesAddedAndRemoved(t *testing.T) {
	added := &dbus.Signal{
		Name: objMgrIface + ".InterfacesAdded",
		Body: []any{dbus.ObjectPath("/org/pipewire/Telephony/ag0/call2"), map[string]map[string]dbus.Variant{
			callIface: {"State": dbus.MakeVariant("incoming"), "LineIdentification": dbus.MakeVariant("+14045550100")},
		}},
	}
	ev, ok := eventFromSignal(added)
	if !ok || ev.State != tracker.StateIncoming || ev.Number != "+14045550100" {
		t.Fatalf("added: %+v ok=%v", ev, ok)
	}
	removed := &dbus.Signal{
		Name: objMgrIface + ".InterfacesRemoved",
		Body: []any{dbus.ObjectPath("/org/pipewire/Telephony/ag0/call2"), []string{callIface, "org.ofono.VoiceCall"}},
	}
	ev, ok = eventFromSignal(removed)
	if !ok || !ev.Removed || ev.Path != "/org/pipewire/Telephony/ag0/call2" {
		t.Fatalf("removed: %+v ok=%v", ev, ok)
	}
}
