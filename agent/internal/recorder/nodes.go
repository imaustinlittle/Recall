package recorder

import (
	"encoding/json"
	"fmt"
	"os/exec"
	"strings"

	"github.com/imaustin/recall/agent/internal/btaddr"
)

// Node is the small part of a PipeWire node the agent cares about.
type Node struct {
	ID    int
	Name  string
	Class string
	Desc  string
	// IsBlue is true for Bluetooth nodes. Address is the device address
	// (AA:BB:CC:DD:EE:FF) when it can be read from the node name.
	IsBlue  bool
	Address string
}

type dumpEntry struct {
	ID   int    `json:"id"`
	Type string `json:"type"`
	Info struct {
		Props map[string]any `json:"props"`
	} `json:"info"`
}

func str(m map[string]any, k string) string {
	if v, ok := m[k]; ok {
		switch t := v.(type) {
		case string:
			return t
		case float64:
			return fmt.Sprint(int64(t))
		}
	}
	return ""
}

// ParseNodes reads `pw-dump` JSON and returns its audio nodes.
func ParseNodes(dump []byte) ([]Node, error) {
	var entries []dumpEntry
	if err := json.Unmarshal(dump, &entries); err != nil {
		return nil, fmt.Errorf("parse pw-dump: %w", err)
	}
	var out []Node
	for _, e := range entries {
		if e.Type != "PipeWire:Interface:Node" {
			continue
		}
		p := e.Info.Props
		class := str(p, "media.class")
		if !strings.Contains(class, "Audio") {
			continue
		}
		name := str(p, "node.name")
		addr, _ := btaddr.FromNodeName(name)
		out = append(out, Node{
			ID:      e.ID,
			Name:    name,
			Class:   class,
			Desc:    str(p, "node.description"),
			IsBlue:  strings.HasPrefix(name, "bluez_") || str(p, "device.api") == "bluez5",
			Address: addr,
		})
	}
	return out, nil
}

const (
	classFar = "Stream/Output/Audio" // the caller's voice, flowing out of the phone link
	classMic = "Stream/Input/Audio"  // your voice, flowing into the phone link
)

// PhoneCall reports whether a phone call is flowing for the phone at addr
// (already normalized) and returns the node that carries the caller's voice.
//
// A call opens a stream in both directions. Music played from the phone opens
// only the caller-side stream, so requiring both keeps music from looking like a call.
func PhoneCall(nodes []Node, addr string) (Node, bool) {
	var far Node
	var haveFar, haveMic bool
	for _, n := range nodes {
		if !n.IsBlue || n.Address != addr {
			continue
		}
		switch n.Class {
		case classFar:
			far, haveFar = n, true
		case classMic:
			haveMic = true
		}
	}
	return far, haveFar && haveMic
}

// CallAddresses lists every Bluetooth device that currently has a call-shaped
// pair of streams. It is for the --probe command.
func CallAddresses(nodes []Node) []string {
	seen := map[string]bool{}
	var out []string
	for _, n := range nodes {
		if n.IsBlue && n.Address != "" && !seen[n.Address] {
			seen[n.Address] = true
			if _, ok := PhoneCall(nodes, n.Address); ok {
				out = append(out, n.Address)
			}
		}
	}
	return out
}

// Dump runs pw-dump.
func Dump() ([]byte, error) {
	out, err := exec.Command("pw-dump").Output()
	if err != nil {
		return nil, fmt.Errorf("pw-dump: %w", err)
	}
	return out, nil
}
