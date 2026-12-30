# recall-agent

Records phone calls that your computer handles over Bluetooth and uploads them to Recall as call entries.
Linux only for now (PipeWire with WirePlumber). A Windows agent is planned.

## How it works

1. Your phone is paired to the computer and call audio (HFP) is allowed.
2. The agent polls the PipeWire graph once a second. A call is flowing when your phone has both a caller stream (`bluez_input.<address>`) and a microphone stream (`bluez_output.<address>`). Music from the phone opens only the first one, so it never starts a recording.
3. When a call is detected, it records your microphone and the caller as two mono streams with `pw-record`.
4. When the call ends, `ffmpeg` merges them into one stereo Opus file (left is you, right is the caller).
5. The file is uploaded to `POST /api/agent/calls` with a bearer token. Recall transcribes each side separately, so the transcript is labeled Me and Them without speaker diarization.

Failed uploads stay in the spool directory and are retried every two minutes and on startup.

## Limits

Calls are titled "Call with unknown" because the caller's number and direction are not available from PipeWire on every setup. The `org.pipewire.Telephony` D-Bus API was tried first and reported no calls on a Pixel over HFP.

## Requirements

PipeWire 1.x with WirePlumber, `pw-record`, `pw-dump`, `ffmpeg` (with libopus), and optionally `notify-send`.

## Install

```sh
install -Dm755 recall-agent ~/.local/bin/recall-agent
install -Dm644 packaging/recall-agent.service ~/.config/systemd/user/recall-agent.service
mkdir -p ~/.config/recall-agent
cp packaging/config.example.json ~/.config/recall-agent/config.json
chmod 600 ~/.config/recall-agent/config.json
```

Create a token on the Call setup page in Recall (step 2), put it in `config.json`, and set `url`. Set `phone_address` to your phone's Bluetooth address (`bluetoothctl devices` lists it). The agent refuses to start without it, so calls on other Bluetooth devices, such as a headset in a video meeting, are never recorded.

You must set `acknowledge_recording_laws` to `true`. Some places require every person on a call to agree to recording. The agent shows a desktop notification whenever it starts recording.

```sh
systemctl --user daemon-reload
systemctl --user enable --now recall-agent
journalctl --user -u recall-agent -f
```

## Check it sees your call audio

Answer a call on the paired phone with the audio routed to this computer, then run:

```sh
recall-agent --probe
```

It lists audio nodes and prints the phone address that has a call flowing, which is the value for `phone_address`. If it picks the wrong one, set `far_target` in the config to the node name. Set `mic_target` the same way to use a headset microphone instead of the default.

## Config

| Key | Meaning |
| --- | --- |
| `url` | Recall base address |
| `token` | Agent token (starts with `rcl_`) |
| `phone_address` | Bluetooth address of your phone, like `B0:D5:FB:BC:32:AA` (required) |
| `acknowledge_recording_laws` | Must be `true` |
| `mic_target` | PipeWire node name of your microphone, empty for the default |
| `far_target` | PipeWire node name for the caller, empty to auto-detect |
| `min_seconds` | Calls shorter than this are discarded (default 10) |
| `spool_dir` | Where recordings wait for upload |
| `notify` | `false` turns desktop notifications off |

## Build and test

```sh
go vet ./... && go test ./...
CGO_ENABLED=0 go build -ldflags "-s -w -X main.version=0.1.0" -o recall-agent ./cmd/recall-agent
```

## Security notes

The token only allows uploading call recordings. It cannot read anything. Revoke it on the Call setup page. The config file must be mode 600 or the agent refuses to start.
