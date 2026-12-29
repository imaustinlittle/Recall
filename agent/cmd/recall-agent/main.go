// recall-agent records phone calls handled by your computer and uploads them to Recall.
package main

import (
	"context"
	"flag"
	"fmt"
	"log"
	"os"
	"os/exec"
	"os/signal"
	"syscall"
	"time"

	"github.com/imaustin/recall/agent/internal/callwatch"
	"github.com/imaustin/recall/agent/internal/config"
	"github.com/imaustin/recall/agent/internal/recorder"
	"github.com/imaustin/recall/agent/internal/tracker"
	"github.com/imaustin/recall/agent/internal/uploader"
)

var version = "dev"

func main() {
	cfgPath := flag.String("config", config.DefaultPath(), "path to config.json")
	probe := flag.Bool("probe", false, "print the Bluetooth audio nodes and whether a call is flowing, then exit")
	showVersion := flag.Bool("version", false, "print the version and exit")
	flag.Parse()

	if *showVersion {
		fmt.Println(version)
		return
	}
	if *probe {
		runProbe()
		return
	}

	cfg, err := config.Load(*cfgPath)
	if err != nil {
		log.Fatalf("config: %v", err)
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	if err := run(ctx, cfg); err != nil {
		log.Fatal(err)
	}
}

func runProbe() {
	dump, err := recorder.Dump()
	if err != nil {
		fmt.Println("pw-dump failed:", err)
		os.Exit(1)
	}
	nodes, err := recorder.ParseNodes(dump)
	if err != nil {
		fmt.Println(err)
		os.Exit(1)
	}
	fmt.Println("Audio nodes (Bluetooth ones are marked *):")
	for _, n := range nodes {
		mark := " "
		if n.IsBlue {
			mark = "*"
		}
		fmt.Printf(" %s %-45s %-22s %s\n", mark, n.Name, n.Class, n.Desc)
	}
	if addrs := recorder.CallAddresses(nodes); len(addrs) > 0 {
		for _, a := range addrs {
			fmt.Printf("\nA call is flowing for %s. Put this address in phone_address.\n", a)
		}
	} else {
		fmt.Println("\nNo call-shaped audio right now. This is normal when no call is active.")
		fmt.Println("Answer a call on the paired phone with the audio routed to this computer, then run --probe again.")
	}
}

func run(ctx context.Context, cfg *config.Config) error {
	up := uploader.New(cfg.URL, cfg.Token)
	if err := os.MkdirAll(cfg.SpoolDir, 0o700); err != nil {
		return err
	}

	// Retry anything left over from earlier runs, and keep retrying in the background.
	go func() {
		t := time.NewTicker(2 * time.Minute)
		defer t.Stop()
		for {
			up.Flush(ctx, cfg.SpoolDir, log.Printf)
			select {
			case <-ctx.Done():
				return
			case <-t.C:
			}
		}
	}()

	events := make(chan tracker.Event, 64)
	go watchCalls(ctx, cfg.PhoneAddress, events)

	tr := tracker.New()
	var rec *recorder.Recording
	var sessionID string

	notify(cfg, "Recall agent", "Watching for calls on "+cfg.PhoneAddress)
	log.Printf("recall-agent %s watching for calls on %s", version, cfg.PhoneAddress)

	for {
		select {
		case <-ctx.Done():
			if rec != nil {
				finish(cfg, up, rec, sessionID, tracker.Session{}, time.Now())
			}
			return nil
		case ev := <-events:
			for _, a := range tr.Update(ev) {
				switch a.Kind {
				case tracker.Start:
					if rec != nil {
						continue
					}
					sessionID = a.Session.StartedAt.Format("20060102-150405")
					r, err := begin(cfg, sessionID)
					if err != nil {
						log.Printf("could not start recording: %v", err)
						notify(cfg, "Recall agent", "Could not record this call: "+err.Error())
						continue
					}
					rec = r
					log.Printf("recording started (%s %s)", a.Session.Direction, a.Session.Number)
					notify(cfg, "Recording call", "This call is being recorded and sent to Recall")
				case tracker.Stop:
					if rec == nil {
						continue
					}
					r, id := rec, sessionID
					rec = nil
					go finish(cfg, up, r, id, a.Session, a.EndedAt)
				}
			}
		}
	}
}

// begin finds the caller's audio node and starts capturing. The node can take a
// moment to appear after the call goes active, so it retries briefly.
func begin(cfg *config.Config, id string) (*recorder.Recording, error) {
	far := cfg.FarTarget
	var lastErr error
	for i := 0; i < 10 && far == ""; i++ {
		dump, err := recorder.Dump()
		if err == nil {
			nodes, perr := recorder.ParseNodes(dump)
			if perr == nil {
				if n, ok := recorder.PhoneCall(nodes, cfg.PhoneAddress); ok {
					far = n.Name
					break
				}
			} else {
				lastErr = perr
			}
		} else {
			lastErr = err
		}
		time.Sleep(500 * time.Millisecond)
	}
	if far == "" {
		if lastErr != nil {
			return nil, lastErr
		}
		return nil, fmt.Errorf("no phone-call audio node appeared; is the call audio on this computer?")
	}
	return recorder.Start(cfg.SpoolDir, id, cfg.MicTarget, far)
}

func finish(cfg *config.Config, up *uploader.Client, rec *recorder.Recording, id string, s tracker.Session, ended time.Time) {
	secs := int(ended.Sub(rec.Started).Seconds())
	out, err := rec.Stop(id)
	if err != nil {
		log.Printf("could not finish recording: %v", err)
		notify(cfg, "Recall agent", "Recording failed: "+err.Error())
		return
	}
	if secs < cfg.MinSeconds {
		log.Printf("call lasted %ds, shorter than %ds; discarding", secs, cfg.MinSeconds)
		_ = os.Remove(out)
		return
	}
	meta := uploader.Meta{Phone: s.Number, Direction: string(s.Direction), StartedAt: rec.Started, Seconds: secs}
	if err := uploader.Spool(out, meta); err != nil {
		log.Printf("could not write metadata: %v", err)
		return
	}
	up.Flush(context.Background(), cfg.SpoolDir, log.Printf)
	notify(cfg, "Call saved", fmt.Sprintf("%d second call sent to Recall", secs))
}

func notify(cfg *config.Config, title, body string) {
	if !cfg.NotifyEnabled() {
		return
	}
	if p, err := exec.LookPath("notify-send"); err == nil {
		_ = exec.Command(p, "--app-name=Recall", title, body).Run()
	}
}

// watchCalls polls the PipeWire graph and turns call-shaped stream pairs for the
// configured phone into tracker events.
func watchCalls(ctx context.Context, addr string, out chan<- tracker.Event) {
	d := callwatch.New(addr)
	t := time.NewTicker(time.Second)
	defer t.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case now := <-t.C:
			dump, err := recorder.Dump()
			if err != nil {
				continue
			}
			nodes, err := recorder.ParseNodes(dump)
			if err != nil {
				continue
			}
			for _, ev := range d.Observe(now, nodes) {
				select {
				case out <- ev:
				case <-ctx.Done():
					return
				}
			}
		}
	}
}
