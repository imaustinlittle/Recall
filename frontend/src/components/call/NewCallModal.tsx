"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { meetings as meetingsApi, uploadMedia } from "@/lib/api";
import { Meeting } from "@/lib/types";
import { Spinner } from "@/components/ui/Spinner";
import { PhoneIcon, UploadIcon } from "@/components/ui/icons";
import { CallFields } from "./CallFields";
import { CallDraft, draftToPayload, emptyDraft } from "./callFields";

const ACCEPTED = ".mp3,.wav,.m4a,.mp4,.mov,.webm,.ogg,.flac,.aac,.amr,.3gp,.opus";

/**
 * "New call" form. Creates a call record and, if a recording was attached,
 * uploads it so it goes through the same transcription pipeline as a meeting.
 */
export function NewCallModal({ onClose }: { onClose: () => void }) {
  const router = useRouter();
  const [draft, setDraft] = useState<CallDraft>(emptyDraft);
  const [file, setFile] = useState<File | null>(null);
  const [saving, setSaving] = useState(false);
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !saving) onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose, saving]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    let payload;
    try {
      payload = draftToPayload(draft);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Check the form");
      return;
    }
    setSaving(true);
    let call: Meeting | null = null;
    try {
      call = (await meetingsApi.create({ kind: "call", ...payload })) as Meeting;
      if (file) {
        setProgress(0);
        const job = await uploadMedia(call.id, file, setProgress);
        router.push(`/meetings/${call.id}?job=${job.id}`);
      } else {
        router.push(`/meetings/${call.id}`);
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Could not save the call";
      // The call record exists even if the upload failed: open it so the
      // recording can be retried from the call page.
      if (call) {
        alert(`Call saved, but the recording upload failed: ${msg}`);
        router.push(`/meetings/${call.id}`);
      } else {
        setError(msg);
        setSaving(false);
        setProgress(null);
      }
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/40 px-4 py-10"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && !saving) onClose();
      }}
    >
      <form
        onSubmit={submit}
        className="w-full max-w-[620px] rounded-[18px] border border-line bg-surface p-6 shadow-card"
      >
        <div className="mb-5 flex items-center gap-3">
          <span className="flex h-10 w-10 items-center justify-center rounded-[12px] bg-accent-weak text-accent">
            <PhoneIcon size={19} />
          </span>
          <div>
            <h2 className="font-display text-[20px] font-bold text-ink">New call</h2>
            <p className="text-[13px] text-ink-2">Log a phone call. Add the recording now or later.</p>
          </div>
        </div>

        <CallFields draft={draft} onChange={(p) => setDraft((d) => ({ ...d, ...p }))} autoFocus />

        {/* Optional recording */}
        <div className="mt-4">
          <input
            ref={fileRef}
            type="file"
            accept={ACCEPTED}
            className="hidden"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
          {file ? (
            <div className="flex items-center gap-3 rounded-[12px] border border-line bg-inset px-3.5 py-2.5 text-[13.5px]">
              <UploadIcon size={16} className="text-accent" />
              <span className="min-w-0 flex-1 truncate text-ink">{file.name}</span>
              {progress !== null ? (
                <span className="font-mono text-[12px] text-ink-2">{Math.round(progress * 100)}%</span>
              ) : (
                <button type="button" onClick={() => setFile(null)} className="text-[12.5px] font-semibold text-ink-3 hover:text-ink">
                  Remove
                </button>
              )}
            </div>
          ) : (
            <button
              type="button"
              onClick={() => fileRef.current?.click()}
              className="flex w-full items-center justify-center gap-2 rounded-[12px] border border-dashed border-line-strong bg-surface-2 px-4 py-3 text-[13.5px] font-semibold text-ink-2 transition-colors hover:border-accent hover:text-accent"
            >
              <UploadIcon size={16} />
              Attach call recording (optional)
            </button>
          )}
        </div>

        {error && <p className="mt-3 text-[13px] text-status-red">{error}</p>}

        <div className="mt-6 flex justify-end gap-2.5">
          <button
            type="button"
            onClick={onClose}
            disabled={saving}
            className="rounded-[11px] border border-line bg-surface px-4 py-2.5 text-[13.5px] font-semibold text-ink-2 transition-colors hover:text-ink disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={saving}
            className="inline-flex items-center gap-2 rounded-[11px] bg-accent px-5 py-2.5 text-[13.5px] font-bold text-on-accent shadow-glow transition-opacity disabled:opacity-60"
          >
            {saving && <Spinner size="sm" className="border-on-accent/40 border-t-on-accent" />}
            {file ? "Save & transcribe" : "Save call"}
          </button>
        </div>
      </form>
    </div>
  );
}
