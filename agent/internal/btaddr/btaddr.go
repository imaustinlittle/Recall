// Package btaddr handles Bluetooth device addresses in the spellings that
// BlueZ (AA:BB:...), PipeWire node names (AA_BB_...) and people use.
package btaddr

import (
	"regexp"
	"strings"
)

var (
	full     = regexp.MustCompile(`^[0-9A-Fa-f]{2}([:_-][0-9A-Fa-f]{2}){5}$`)
	nodeName = regexp.MustCompile(`^bluez_(?:input|output)\.([0-9A-Fa-f]{2}(?:_[0-9A-Fa-f]{2}){5})(?:\.|$)`)
)

// Normalize returns the address as upper case AA:BB:CC:DD:EE:FF.
func Normalize(s string) (string, bool) {
	s = strings.TrimSpace(s)
	if !full.MatchString(s) {
		return "", false
	}
	r := strings.NewReplacer("_", ":", "-", ":")
	return strings.ToUpper(r.Replace(s)), true
}

// FromNodeName extracts the address from a PipeWire node name such as
// bluez_input.B0_D5_FB_BC_32_AA.0.
func FromNodeName(name string) (string, bool) {
	m := nodeName.FindStringSubmatch(name)
	if m == nil {
		return "", false
	}
	return Normalize(m[1])
}
