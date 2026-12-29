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

const dump = `[
 {"id":40,"type":"PipeWire:Interface:Node","info":{"props":{"node.name":"alsa_output.pci-0000.speaker","media.class":"Audio/Sink"}}},
 {"id":77,"type":"PipeWire:Interface:Node","info":{"props":{"node.name":"bluez_input.AA_BB.0","media.class":"Audio/Source","device.api":"bluez5"}}},
 {"id":78,"type":"PipeWire:Interface:Node","info":{"props":{"node.name":"bluez_output.AA_BB.1","media.class":"Stream/Output/Audio","device.api":"bluez5"}}},
 {"id":79,"type":"PipeWire:Interface:Node","info":{"props":{"node.name":"bluez_output.AA_BB.2","media.class":"Audio/Sink","device.api":"bluez5"}}},
 {"id":5,"type":"PipeWire:Interface:Device","info":{"props":{"device.name":"x"}}}
]`

func TestFindFarEndPrefersOutputStream(t *testing.T) {
	nodes, err := ParseNodes([]byte(dump))
	if err != nil {
		t.Fatal(err)
	}
	if len(nodes) != 4 {
		t.Fatalf("nodes = %d", len(nodes))
	}
	n, ok := FindFarEnd(nodes)
	if !ok || n.Name != "bluez_output.AA_BB.1" {
		t.Fatalf("got %+v ok=%v", n, ok)
	}
}

func TestFindFarEndSkipsA2DPSinkAndNonBluetooth(t *testing.T) {
	nodes := []Node{
		{Name: "alsa_input.mic", Class: "Audio/Source"},
		{Name: "bluez_output.AA.2", Class: "Audio/Sink", IsBlue: true},
	}
	if _, ok := FindFarEnd(nodes); ok {
		t.Fatal("should find nothing")
	}
}

func TestFindFarEndFallsBackToSource(t *testing.T) {
	n, ok := FindFarEnd([]Node{{Name: "bluez_input.AA.0", Class: "Audio/Source", IsBlue: true}})
	if !ok || n.Name != "bluez_input.AA.0" {
		t.Fatalf("got %+v ok=%v", n, ok)
	}
}
