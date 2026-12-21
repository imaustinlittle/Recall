"use client";

import { CallDraft } from "./callFields";

const inputCls =
  "w-full rounded-[10px] border border-line bg-inset px-3 py-2 text-[14px] text-ink placeholder:text-ink-3 focus:border-accent focus:outline-none";
const labelCls = "mb-1 block text-[12px] font-semibold uppercase tracking-[.06em] text-ink-3";

/** The shared form fields for a call: who, number, when, direction, notes. */
export function CallFields({
  draft,
  onChange,
  autoFocus = false,
}: {
  draft: CallDraft;
  onChange: (patch: Partial<CallDraft>) => void;
  autoFocus?: boolean;
}) {
  return (
    <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
      <label className="block">
        <span className={labelCls}>Who</span>
        <input
          autoFocus={autoFocus}
          value={draft.contact_name}
          onChange={(e) => onChange({ contact_name: e.target.value })}
          placeholder="Name"
          maxLength={200}
          className={inputCls}
        />
      </label>

      <label className="block">
        <span className={labelCls}>Phone number</span>
        <input
          type="tel"
          value={draft.contact_phone}
          onChange={(e) => onChange({ contact_phone: e.target.value })}
          placeholder="+1 404 555 0100"
          maxLength={50}
          className={inputCls}
        />
      </label>

      <label className="block">
        <span className={labelCls}>Organization</span>
        <input
          value={draft.contact_org}
          onChange={(e) => onChange({ contact_org: e.target.value })}
          placeholder="Optional"
          maxLength={200}
          className={inputCls}
        />
      </label>

      <div>
        <span className={labelCls}>Direction</span>
        <div className="flex gap-2">
          {(["incoming", "outgoing"] as const).map((d) => (
            <button
              key={d}
              type="button"
              onClick={() => onChange({ call_direction: draft.call_direction === d ? "" : d })}
              className={[
                "flex-1 rounded-[10px] border px-3 py-2 text-[13.5px] font-semibold capitalize transition-colors",
                draft.call_direction === d
                  ? "border-accent bg-accent-weak text-accent"
                  : "border-line bg-inset text-ink-2 hover:text-ink",
              ].join(" ")}
            >
              {d === "incoming" ? "↙ Incoming" : "↗ Outgoing"}
            </button>
          ))}
        </div>
      </div>

      <label className="block">
        <span className={labelCls}>Date &amp; time</span>
        <input
          type="datetime-local"
          value={draft.when}
          onChange={(e) => onChange({ when: e.target.value })}
          className={inputCls}
        />
      </label>

      <label className="block">
        <span className={labelCls}>Duration</span>
        <input
          value={draft.duration}
          onChange={(e) => onChange({ duration: e.target.value })}
          placeholder="12:30, or filled from the recording"
          className={inputCls}
        />
      </label>

      <label className="block sm:col-span-2">
        <span className={labelCls}>Notes</span>
        <textarea
          value={draft.notes}
          onChange={(e) => onChange({ notes: e.target.value })}
          placeholder="What it was about, reference numbers, anything to remember"
          rows={4}
          maxLength={10000}
          className={`${inputCls} resize-y`}
        />
      </label>
    </div>
  );
}
