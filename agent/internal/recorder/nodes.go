package recorder

import (
	"encoding/json"
	"fmt"
	"os/exec"
	"strings"
)

// Node is the small part of a PipeWire node the agent cares about.
type Node struct {
	ID     int
	Name   string
	Class  string
	Desc   string
	IsBlue bool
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
		out = append(out, Node{
			ID:     e.ID,
			Name:   name,
			Class:  class,
			Desc:   str(p, "node.description"),
			IsBlue: strings.HasPrefix(name, "bluez_") || str(p, "device.api") == "bluez5",
		})
	}
	return out, nil
}

// FindFarEnd picks the node that carries the caller's voice: a Bluetooth node
// that produces audio and is not a plain A2DP output sink. Output streams from
// the phone are preferred over generic sources. It returns false when no
// phone-call node exists, which is normal when no call is active.
func FindFarEnd(nodes []Node) (Node, bool) {
	var fallback *Node
	for i := range nodes {
		n := nodes[i]
		if !n.IsBlue {
			continue
		}
		switch n.Class {
		case "Stream/Output/Audio":
			return n, true
		case "Audio/Source":
			if fallback == nil {
				fallback = &nodes[i]
			}
		}
	}
	if fallback != nil {
		return *fallback, true
	}
	return Node{}, false
}

// Dump runs pw-dump.
func Dump() ([]byte, error) {
	out, err := exec.Command("pw-dump").Output()
	if err != nil {
		return nil, fmt.Errorf("pw-dump: %w", err)
	}
	return out, nil
}
