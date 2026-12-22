"use client";

import { useState } from "react";
import { meetings as meetingsApi } from "@/lib/api";
import { Meeting } from "@/lib/types";
import { Spinner } from "@/components/ui/Spinner";
import { PhoneIcon } from "@/components/ui/icons";
import { formatDate, formatTime } from "@/lib/utils";
import { CallFields } from "./CallFields";
import { CallDraft, changedFields, draftFromMeeting, draftToPayload, formatUsPhone } from "./callFields";

/** Contact header for a call, with inline editing of the call details. */
export function CallDetailsCard({
  meeting,
  onChange,
}: {
  meeting: Meeting;
  onChange: (updated: Meeting) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<CallDraft>(() => draftFromMeeting(meeting));
  // What the form showed when editing began. Only fields that differ from it
  // are sent, so an edit made on a page that was opened before processing
  // finished cannot blank out a value the worker filled in (e.g. duration).
  const [original, setOriginal] = useState<CallDraft>(() => draftFromMeeting(meeting));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const startEdit = () => {
    const current = draftFromMeeting(meeting);
    setDraft(current);
    setOriginal(current);
    setError(null);
    setEditing(true);
  };

  const save = async () => {
    setError(null);
    let payload;
    try {
      payload = changedFields(draftToPayload(original), draftToPayload(draft));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Check the form");
      return;
    }
    if (Object.keys(payload).length === 0) {
      setEditing(false);
      return;
    }
    setSaving(true);
    try {
      const updated = (await meetingsApi.update(meeting.id, payload)) as Meeting;
      onChange(updated);
      setEditing(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save");
    } finally {
      setSaving(false);
    }
  };

  if (editing) {
    return (
      <div className="rounded-[16px] border border-accent-line bg-surface p-5 shadow-card-sm">
        <CallFields draft={draft} onChange={(p) => setDraft((d) => ({ ...d, ...p }))} autoFocus />
        {error && <p className="mt-3 text-[13px] text-status-red">{error}</p>}
        <div className="mt-4 flex justify-end gap-2.5">
          <button
            onClick={() => setEditing(false)}
            disabled={saving}
            className="rounded-[10px] border border-line bg-surface px-3.5 py-2 text-[13px] font-semibold text-ink-2 hover:text-ink disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            onClick={save}
            disabled={saving}
            className="inline-flex items-center gap-2 rounded-[10px] bg-accent px-4 py-2 text-[13px] font-bold text-on-accent disabled:opacity-60"
          >
            {saving && <Spinner size="sm" className="border-on-accent/40 border-t-on-accent" />}
            Save
          </button>
        </div>
      </div>
    );
  }

  const facts: { label: string; value: React.ReactNode }[] = [];
  if (meeting.contact_phone) {
    facts.push({
      label: "Phone",
      value: (
        <a href={`tel:${meeting.contact_phone.replace(/[^\d+#*]/g, "")}`} className="text-accent hover:underline">
          {formatUsPhone(meeting.contact_phone)}
        </a>
      ),
    });
  }
  if (meeting.contact_org) facts.push({ label: "Organization", value: meeting.contact_org });
  if (meeting.call_direction) {
    facts.push({ label: "Direction", value: meeting.call_direction === "incoming" ? "↙ Incoming" : "↗ Outgoing" });
  }
  if (meeting.recorded_at) facts.push({ label: "When", value: formatDate(meeting.recorded_at) });
  if (meeting.duration_seconds) facts.push({ label: "Duration", value: formatTime(meeting.duration_seconds) });

  return (
    <div className="rounded-[16px] border border-line bg-surface p-5 shadow-card-sm">
      <div className="flex items-start gap-3.5">
        <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-[12px] bg-accent-weak text-accent">
          <PhoneIcon size={20} />
        </span>
        <div className="min-w-0 flex-1">
          <p className="font-mono text-[11px] font-semibold uppercase tracking-[.1em] text-accent">Phone call</p>
          <p className="mt-0.5 truncate text-[17px] font-semibold text-ink">
            {meeting.contact_name || (meeting.contact_phone && formatUsPhone(meeting.contact_phone)) || "Unknown caller"}
          </p>
        </div>
        <button
          onClick={startEdit}
          className="rounded-[10px] border border-line bg-surface px-3 py-1.5 text-[12.5px] font-semibold text-ink-2 transition-colors hover:text-ink"
        >
          Edit
        </button>
      </div>

      {facts.length > 0 && (
        <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-2.5 sm:grid-cols-3">
          {facts.map((f) => (
            <div key={f.label} className="min-w-0">
              <dt className="text-[11px] font-semibold uppercase tracking-[.06em] text-ink-3">{f.label}</dt>
              <dd className="truncate text-[14px] text-ink">{f.value}</dd>
            </div>
          ))}
        </dl>
      )}

      {meeting.description && (
        <div className="mt-4 border-t border-line pt-3.5">
          <p className="text-[11px] font-semibold uppercase tracking-[.06em] text-ink-3">Notes</p>
          <p className="mt-1 whitespace-pre-wrap text-[14px] leading-relaxed text-ink-2">{meeting.description}</p>
        </div>
      )}
    </div>
  );
}
