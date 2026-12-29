"use client";

import { useState, useRef, useCallback, useEffect } from "react";
import { uploadMedia } from "./api";
import { openStereoCapture, StereoCapture } from "./stereoCapture";
import { Job } from "./types";

export type RecorderState = "idle" | "requesting" | "recording" | "processing";

interface UseRecorderOptions {
  meetingId: string;
  onUploaded: (job: Job) => void;
  /**
   * Call mode: record the microphone on the left channel and the far end on
   * the right, and tell the server the file is a dual-channel call. Needs both
   * sources, so the source toggles are ignored.
   */
  stereo?: boolean;
  /** Microphone to use in stereo mode (default device when omitted). */
  micDeviceId?: string;
}

export interface UseRecorderReturn {
  state: RecorderState;
  duration: number;       // elapsed seconds
  audioLevel: number;     // 0–1, for level meter display
  levels: { me: number; them: number }; // stereo mode only, 0–1 each
  useMic: boolean;
  useSystemAudio: boolean;
  setUseMic: (v: boolean) => void;
  setUseSystemAudio: (v: boolean) => void;
  start: () => Promise<void>;
  stop: () => void;
  error: string | null;
}

/** Best-supported MIME type for the current browser */
function pickMimeType(): string {
  const candidates = [
    "audio/webm;codecs=opus",
    "audio/webm",
    "audio/ogg;codecs=opus",
    "audio/ogg",
  ];
  return candidates.find((t) => MediaRecorder.isTypeSupported(t)) ?? "audio/webm";
}

export function useRecorder({
  meetingId,
  onUploaded,
  stereo = false,
  micDeviceId,
}: UseRecorderOptions): UseRecorderReturn {
  const [state, setState] = useState<RecorderState>("idle");
  const [duration, setDuration] = useState(0);
  const [audioLevel, setAudioLevel] = useState(0);
  const [levels, setLevels] = useState({ me: 0, them: 0 });
  const [error, setError] = useState<string | null>(null);
  const [useMic, setUseMic] = useState(true);
  const [useSystemAudio, setUseSystemAudio] = useState(true);

  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const streamsRef = useRef<MediaStream[]>([]);
  const captureRef = useRef<StereoCapture | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const rafRef = useRef<number | null>(null);
  const durationRef = useRef(0);

  /** Stop all tracks and close audio context */
  const cleanup = useCallback(() => {
    if (timerRef.current !== null) clearInterval(timerRef.current);
    if (rafRef.current !== null) cancelAnimationFrame(rafRef.current);
    streamsRef.current.forEach((s) => s.getTracks().forEach((t) => t.stop()));
    streamsRef.current = [];
    if (audioCtxRef.current && audioCtxRef.current.state !== "closed") {
      audioCtxRef.current.close();
    }
    captureRef.current?.close();
    captureRef.current = null;
    audioCtxRef.current = null;
    analyserRef.current = null;
    timerRef.current = null;
    rafRef.current = null;
    durationRef.current = 0;
    setDuration(0);
    setAudioLevel(0);
    setLevels({ me: 0, them: 0 });
  }, []);

  /** Start a MediaRecorder on `stream`, upload on stop, and drive the timer and meter. */
  const beginRecording = useCallback(
    (
      stream: MediaStream,
      layout: "dual" | undefined,
      readLevels: () => { me: number; them: number; all: number }
    ) => {
      const mimeType = pickMimeType();
      const recorder = new MediaRecorder(stream, {
        mimeType,
        // Two-channel opus needs enough bitrate to keep both sides clean.
        audioBitsPerSecond: layout === "dual" ? 128000 : undefined,
      });
      recorderRef.current = recorder;
      chunksRef.current = [];

      recorder.ondataavailable = (e) => {
        if (e.data.size > 0) chunksRef.current.push(e.data);
      };

      recorder.onstop = async () => {
        cleanup();
        setState("processing");
        const blob = new Blob(chunksRef.current, { type: mimeType });
        const ext = mimeType.startsWith("audio/ogg") ? "ogg" : "webm";
        const file = new File([blob], `recording-${Date.now()}.${ext}`, {
          type: mimeType,
        });
        try {
          const job = (await uploadMedia(meetingId, file, undefined, layout)) as unknown as Job;
          onUploaded(job);
        } catch (uploadErr: unknown) {
          const e = uploadErr as Error;
          setError(e.message ?? "Upload failed");
        } finally {
          setState("idle");
        }
      };

      recorder.start(1000); // emit a chunk every second
      setState("recording");

      timerRef.current = setInterval(() => {
        durationRef.current += 1;
        setDuration(durationRef.current);
      }, 1000);

      const tick = () => {
        const l = readLevels();
        setAudioLevel(l.all);
        setLevels({ me: l.me, them: l.them });
        rafRef.current = requestAnimationFrame(tick);
      };
      rafRef.current = requestAnimationFrame(tick);
    },
    [meetingId, onUploaded, cleanup]
  );

  const start = useCallback(async () => {
    setError(null);

    // ── Call mode: stereo, me on the left and them on the right ─────────────
    if (stereo) {
      setState("requesting");
      try {
        const capture = await openStereoCapture({ micDeviceId });
        captureRef.current = capture;
        beginRecording(capture.stream, "dual", () => {
          const l = capture.levels();
          return { ...l, all: Math.max(l.me, l.them) };
        });
      } catch (err: unknown) {
        cleanup();
        setState("idle");
        const e = err as DOMException & { message?: string };
        if (e.name === "NotAllowedError" || e.name === "AbortError") {
          setError(
            "Call recording needs both the microphone and shared system audio. " +
              "Allow the microphone, then choose a tab or screen and check “Share system audio”."
          );
        } else {
          setError(e.message ?? "Could not start recording.");
        }
      }
      return;
    }

    if (!useMic && !useSystemAudio) {
      setError("Enable at least one audio source before recording.");
      return;
    }

    setState("requesting");

    const audioCtx = new AudioContext();
    audioCtxRef.current = audioCtx;
    const destination = audioCtx.createMediaStreamDestination();

    // Analyser for the level meter — sits in parallel, not in the output chain
    const analyser = audioCtx.createAnalyser();
    analyser.fftSize = 256;
    analyserRef.current = analyser;

    try {
      // ── 1. Microphone ────────────────────────────────────────────────────
      if (useMic) {
        const micStream = await navigator.mediaDevices.getUserMedia({
          audio: {
            echoCancellation: true,
            noiseSuppression: true,
            sampleRate: 48000,
          },
          video: false,
        });
        streamsRef.current.push(micStream);
        const src = audioCtx.createMediaStreamSource(micStream);
        src.connect(destination);
        src.connect(analyser);
      }

      // ── 2. System audio via getDisplayMedia ──────────────────────────────
      // We request video too because some browsers reject audio-only getDisplayMedia.
      // The video track is stopped immediately after acquiring the stream.
      if (useSystemAudio) {
        let displayStream: MediaStream | null = null;
        try {
          displayStream = await navigator.mediaDevices.getDisplayMedia({
            audio: true,
            video: true,
          });
          // Drop video — we only care about the audio track
          displayStream.getVideoTracks().forEach((t) => t.stop());

          if (displayStream.getAudioTracks().length === 0) {
            // User forgot to check "Share system audio" in the browser dialog
            throw new Error(
              'No system audio stream was shared. In the browser dialog, check ' +
              '"Share system audio" (Chrome/Edge) before clicking Share.'
            );
          }

          streamsRef.current.push(displayStream);
          const src = audioCtx.createMediaStreamSource(displayStream);
          src.connect(destination);
          src.connect(analyser);
        } catch (err: unknown) {
          const e = err as DOMException;
          // If the user cancelled the picker (NotAllowedError / AbortError)
          // and the mic is active, we can continue with mic-only.
          if (e.name === "NotAllowedError" || e.name === "AbortError") {
            if (!useMic) throw err; // no sources at all — rethrow
            // else: fall through with mic only
          } else {
            throw err;
          }
        }
      }

      // ── 3. Start MediaRecorder on the mixed stream ────────────────────────
      const data = new Uint8Array(analyser.frequencyBinCount);
      beginRecording(destination.stream, undefined, () => {
        analyser.getByteFrequencyData(data);
        const rms = Math.sqrt(data.reduce((sum, v) => sum + v * v, 0) / data.length);
        const all = Math.min(rms / 128, 1); // normalise to 0–1
        return { me: all, them: all, all };
      });
    } catch (err: unknown) {
      cleanup();
      setState("idle");
      const e = err as DOMException & { message?: string };
      if (e.name === "NotAllowedError") {
        setError(
          "Microphone permission was denied. " +
          "Allow microphone access in your browser's site settings and try again."
        );
      } else {
        setError((e as Error).message ?? "Could not start recording.");
      }
    }
  }, [stereo, micDeviceId, useMic, useSystemAudio, beginRecording, cleanup]);

  const stop = useCallback(() => {
    if (recorderRef.current?.state === "recording") {
      recorderRef.current.stop();
    }
  }, []);

  // Clean up on unmount
  useEffect(() => () => cleanup(), [cleanup]);

  return {
    state,
    duration,
    audioLevel,
    levels,
    useMic,
    useSystemAudio,
    setUseMic,
    setUseSystemAudio,
    start,
    stop,
    error,
  };
}
