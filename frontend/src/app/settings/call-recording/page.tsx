"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/useAuth";
import { AppShell } from "@/components/layout/AppShell";
import { Spinner } from "@/components/ui/Spinner";
import { PhoneIcon, MicIcon, CheckIcon, AlertIcon } from "@/components/ui/icons";
import { listMicrophones, openStereoCapture } from "@/lib/stereoCapture";

const TEST_SECONDS = 5;
/** Below this peak level a side is treated as silent. */
const SILENT = 0.04;

type TestResult = { me: number; them: number } | null;

function Badge({ tone, children }: { tone: "ready" | "soon"; children: React.ReactNode }) {
  return (
    <span
      className={[
        "rounded-full px-2.5 py-1 font-mono text-[11px] font-semibold uppercase tracking-[.06em]",
        tone === "ready" ? "bg-accent-weak text-accent" : "bg-inset text-ink-3",
      ].join(" ")}
    >
      {children}
    </span>
  );
}

function Tier({
  step,
  title,
  badge,
  summary,
  children,
}: {
  step: number;
  title: string;
  badge: React.ReactNode;
  summary: string;
  children?: React.ReactNode;
}) {
  return (
    <section className="overflow-hidden rounded-[16px] border border-line bg-surface shadow-card-sm">
      <div className="flex items-start gap-4 border-b border-line bg-surface-2 px-5 py-4">
        <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-accent font-mono text-[13px] font-bold text-on-accent">
          {step}
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="text-[15.5px] font-semibold text-ink">{title}</h2>
          <p className="mt-0.5 text-[13.5px] text-ink-2">{summary}</p>
        </div>
        {badge}
      </div>
      {children && <div className="flex flex-col gap-4 p-5">{children}</div>}
    </section>
  );
}

function Verdict({ label, peak }: { label: string; peak: number }) {
  const ok = peak >= SILENT;
  return (
    <div className="flex items-center gap-2 text-[13.5px]">
      <span className={ok ? "text-accent" : "text-record"}>
        {ok ? <CheckIcon size={15} strokeWidth={3} /> : <AlertIcon size={15} />}
      </span>
      <span className="font-semibold text-ink">{label}</span>
      <span className="text-ink-2">
        {ok ? "heard it" : "silent, nothing came through"}
      </span>
      <span className="ml-auto font-mono text-[12px] text-ink-3">{Math.round(peak * 100)}%</span>
    </div>
  );
}

export default function CallRecordingSetupPage() {
  const router = useRouter();
  const { user, loading: authLoading } = useAuth();

  const [mics, setMics] = useState<MediaDeviceInfo[]>([]);
  const [micId, setMicId] = useState("");
  const [testing, setTesting] = useState(false);
  const [remaining, setRemaining] = useState(TEST_SECONDS);
  const [result, setResult] = useState<TestResult>(null);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    if (!authLoading && !user) router.push("/login");
  }, [user, authLoading, router]);

  useEffect(() => {
    listMicrophones().then(setMics).catch(() => {});
    return () => {
      if (timer.current) clearInterval(timer.current);
    };
  }, []);

  async function runTest() {
    setError(null);
    setResult(null);
    setTesting(true);
    setRemaining(TEST_SECONDS);
    try {
      const capture = await openStereoCapture({ micDeviceId: micId || undefined });
      // Permission is granted now, so device names are available.
      listMicrophones().then(setMics).catch(() => {});

      let me = 0;
      let them = 0;
      const sample = setInterval(() => {
        const l = capture.levels();
        me = Math.max(me, l.me);
        them = Math.max(them, l.them);
      }, 50);
      let left = TEST_SECONDS;
      timer.current = setInterval(() => {
        left -= 1;
        setRemaining(left);
        if (left <= 0) {
          if (timer.current) clearInterval(timer.current);
          clearInterval(sample);
          capture.close();
          setResult({ me, them });
          setTesting(false);
        }
      }, 1000);
    } catch (err: unknown) {
      setTesting(false);
      const e = err as DOMException & { message?: string };
      setError(
        e.name === "NotAllowedError" || e.name === "AbortError"
          ? "Both the microphone and shared system audio are needed. Allow the microphone, then pick a tab or screen and check “Share system audio”."
          : e.message ?? "Could not start the test."
      );
    }
  }

  if (authLoading || !user) {
    return (
      <AppShell>
        <div className="flex h-full items-center justify-center">
          <Spinner />
        </div>
      </AppShell>
    );
  }

  return (
    <AppShell>
      <main className="mx-auto w-full max-w-[860px] px-[26px] pb-20 pt-10">
        <p className="font-mono text-[12px] font-semibold uppercase tracking-[.1em] text-accent">Settings</p>
        <h1 className="mt-1.5 flex items-center gap-3 font-display text-[34px] font-bold tracking-[-.02em] text-ink">
          <PhoneIcon size={28} /> Call recording
        </h1>
        <p className="mt-1 text-[14px] text-ink-2">
          Three ways to get a call into Recall, easiest first. Each one records you and the
          caller on separate channels, so the transcript says who said what.
        </p>

        <div className="mt-7 flex flex-col gap-5">
          <Tier
            step={1}
            title="Record from this browser"
            badge={<Badge tone="ready">Ready</Badge>}
            summary="Nothing to install. Open a call entry and press “Start recording call” while the call plays on this computer."
          >
            <p className="text-[13.5px] text-ink-2">
              Your microphone is one side. The other side is whatever this computer plays, which
              you share from the browser prompt (Chrome or Edge, with “Share system audio”
              checked). Linux and Windows work. macOS needs a virtual audio device such as
              BlackHole.
            </p>

            <div className="flex flex-wrap items-end gap-3">
              <label className="flex min-w-[240px] flex-1 flex-col gap-1 text-[12.5px] font-semibold text-ink-2">
                Microphone
                <select
                  value={micId}
                  onChange={(e) => setMicId(e.target.value)}
                  disabled={testing}
                  className="rounded-[10px] border border-line bg-inset px-3 py-2 text-[14px] font-normal text-ink"
                >
                  <option value="">Default microphone</option>
                  {mics.map((m, i) => (
                    <option key={m.deviceId || i} value={m.deviceId}>
                      {m.label || `Microphone ${i + 1}`}
                    </option>
                  ))}
                </select>
              </label>
              <button
                onClick={runTest}
                disabled={testing}
                className="flex items-center gap-2 rounded-[10px] bg-accent px-4 py-2.5 text-[14px] font-bold text-on-accent disabled:opacity-60"
              >
                {testing ? <Spinner size="sm" /> : <MicIcon size={16} />}
                {testing ? `Listening… ${remaining}s` : `Test for ${TEST_SECONDS} seconds`}
              </button>
            </div>

            <p className="text-[13px] text-ink-3">
              During the test, speak and play some audio (a YouTube tab works) so both sides have
              something to hear.
            </p>

            {error && (
              <div
                className="rounded-[10px] px-4 py-3 text-sm"
                style={{ background: "color-mix(in srgb, #E0533A 10%, transparent)", color: "#E0533A" }}
              >
                {error}
              </div>
            )}

            {result && (
              <div className="flex flex-col gap-2 rounded-[12px] bg-inset px-4 py-3.5">
                <Verdict label="Me (left)" peak={result.me} />
                <Verdict label="Them (right)" peak={result.them} />
                {result.me >= SILENT && result.them >= SILENT ? (
                  <p className="pt-1 text-[13px] text-ink-2">
                    Both sides are coming through. You are set.
                  </p>
                ) : (
                  <p className="pt-1 text-[13px] text-ink-2">
                    {result.me < SILENT
                      ? "Your microphone was silent: check the device above and that it is not muted. "
                      : ""}
                    {result.them < SILENT
                      ? "No system audio arrived: pick a tab or screen in the browser prompt and check “Share system audio”."
                      : ""}
                  </p>
                )}
              </div>
            )}

            <div className="rounded-[12px] border border-line px-4 py-3 text-[13px] text-ink-2">
              <p className="font-semibold text-ink">Use a headset</p>
              <p className="mt-0.5">
                On speakerphone the caller leaks into your microphone and can appear in your
                channel. Recall filters most of that out, but a headset removes the problem.
              </p>
            </div>
          </Tier>

          <Tier
            step={2}
            title="Desktop agent"
            badge={<Badge tone="soon">Coming next</Badge>}
            summary="A small background app that starts recording when your phone call connects, then files it under Calls on its own."
          >
            <p className="text-[13.5px] text-ink-2">
              Linux first, by watching the Bluetooth call service in PipeWire, then Windows. It
              works alongside any app that answers the call. Needs a Recall access token, which
              ships with the agent.
            </p>
          </Tier>

          <Tier
            step={3}
            title="Your own call number"
            badge={<Badge tone="soon">Coming later</Badge>}
            summary="A number from a SIP provider (Twilio, voip.ms and similar) that records calls on the server, with no computer involved."
          >
            <p className="text-[13.5px] text-ink-2">
              Best for calls you place or take through that number. Needs a public webhook and a
              provider account, so it comes last.
            </p>
          </Tier>
        </div>

        <p className="mt-8 text-[12.5px] text-ink-3">
          Recording laws differ by place. Some require every person on the call to agree. Tell
          people they are being recorded unless you are sure you do not need to.
        </p>
      </main>
    </AppShell>
  );
}
