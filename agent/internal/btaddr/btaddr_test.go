package btaddr

import "testing"

func TestNormalize(t *testing.T) {
	for in, want := range map[string]string{
		"b0:d5:fb:bc:32:aa":   "B0:D5:FB:BC:32:AA",
		"B0_D5_FB_BC_32_AA":   "B0:D5:FB:BC:32:AA",
		" B0-D5-FB-BC-32-AA ": "B0:D5:FB:BC:32:AA",
	} {
		got, ok := Normalize(in)
		if !ok || got != want {
			t.Errorf("Normalize(%q) = %q, %v", in, got, ok)
		}
	}
	for _, bad := range []string{"", "B0:D5:FB:BC:32", "ZZ:D5:FB:BC:32:AA", "B0:D5:FB:BC:32:AA:11"} {
		if _, ok := Normalize(bad); ok {
			t.Errorf("Normalize(%q) should fail", bad)
		}
	}
}

func TestFromNodeName(t *testing.T) {
	got, ok := FromNodeName("bluez_input.B0_D5_FB_BC_32_AA.0")
	if !ok || got != "B0:D5:FB:BC:32:AA" {
		t.Fatalf("got %q %v", got, ok)
	}
	if got, ok := FromNodeName("bluez_output.B0_D5_FB_BC_32_AA.1"); !ok || got != "B0:D5:FB:BC:32:AA" {
		t.Fatalf("output: %q %v", got, ok)
	}
	for _, n := range []string{"alsa_output.pci-0000", "bluez_midi.server", "bluez_input.nothex"} {
		if _, ok := FromNodeName(n); ok {
			t.Errorf("%q should not parse", n)
		}
	}
}
