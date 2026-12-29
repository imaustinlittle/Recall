package recorder

import (
	"reflect"
	"strings"
	"testing"
)

func TestRecordArgs(t *testing.T) {
	got := RecordArgs("bluez_output.AA", "/tmp/x.wav")
	want := []string{"--rate", "16000", "--channels", "1", "--format", "s16", "--target", "bluez_output.AA", "/tmp/x.wav"}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("got %v", got)
	}
	if strings.Contains(strings.Join(RecordArgs("", "/tmp/y.wav"), " "), "--target") {
		t.Fatal("empty target must record from the default device")
	}
}

func TestMergeArgsPutsMeLeftAndThemRight(t *testing.T) {
	a := MergeArgs("me.wav", "them.wav", "out.ogg")
	joined := strings.Join(a, " ")
	// me is the first input and maps to the front-left channel; them is second and maps to front-right
	if !strings.Contains(joined, "-i me.wav -i them.wav") {
		t.Fatalf("input order wrong: %s", joined)
	}
	if !strings.Contains(joined, "map=0.0-FL|1.0-FR") {
		t.Fatalf("channel map wrong: %s", joined)
	}
	if a[len(a)-1] != "out.ogg" {
		t.Fatal("output must be last")
	}
}

// Shaped like a real capture taken during a call on the target phone.
const callDump = `[
 {"id":72,"type":"PipeWire:Interface:Node","info":{"props":{"node.name":"alsa_output.pci-0000.speaker","media.class":"Audio/Sink"}}},
 {"id":114,"type":"PipeWire:Interface:Node","info":{"props":{"node.name":"bluez_input.B0_D5_FB_BC_32_AA.0","media.class":"Stream/Output/Audio"}}},
 {"id":107,"type":"PipeWire:Interface:Node","info":{"props":{"node.name":"bluez_output.B0_D5_FB_BC_32_AA.1","media.class":"Stream/Input/Audio"}}},
 {"id":120,"type":"PipeWire:Interface:Node","info":{"props":{"node.name":"bluez_input.C0_86_B3_63_C2_EA.0","media.class":"Stream/Output/Audio"}}},
 {"id":5,"type":"PipeWire:Interface:Device","info":{"props":{"device.name":"x"}}}
]`

func TestPhoneCallNeedsBothDirectionsForThatPhone(t *testing.T) {
	nodes, err := ParseNodes([]byte(callDump))
	if err != nil {
		t.Fatal(err)
	}
	far, ok := PhoneCall(nodes, "B0:D5:FB:BC:32:AA")
	if !ok || far.Name != "bluez_input.B0_D5_FB_BC_32_AA.0" {
		t.Fatalf("got %+v ok=%v", far, ok)
	}
	// The other Bluetooth device only has the one-way (music-shaped) stream.
	if _, ok := PhoneCall(nodes, "C0:86:B3:63:C2:EA"); ok {
		t.Fatal("a one-way stream must not count as a call")
	}
	if _, ok := PhoneCall(nodes, "00:11:22:33:44:55"); ok {
		t.Fatal("unknown phone must not match")
	}
}

func TestCallAddresses(t *testing.T) {
	nodes, _ := ParseNodes([]byte(callDump))
	got := CallAddresses(nodes)
	if len(got) != 1 || got[0] != "B0:D5:FB:BC:32:AA" {
		t.Fatalf("got %v", got)
	}
}
