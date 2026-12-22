import { CallDirection, Meeting } from "@/lib/types";

/** Editable state for a call's details, as plain strings for form inputs. */
export interface CallDraft {
  contact_name: string;
  contact_phone: string;
  contact_org: string;
  call_direction: CallDirection | "";
  /** datetime-local value (local time, "YYYY-MM-DDTHH:mm") */
  when: string;
  /** "m:ss", "h:mm:ss" or plain minutes */
  duration: string;
  notes: string;
}

function pad(n: number) {
  return String(n).padStart(2, "0");
}

/** Date -> value for an <input type="datetime-local"> in the browser's zone. */
export function toLocalInput(d: Date): string {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** Seconds -> "m:ss" / "h:mm:ss" for display in the duration field. */
export function formatDurationInput(seconds: number | null): string {
  if (!seconds) return "";
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = Math.floor(seconds % 60);
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
}

/**
 * Parse the duration field. Accepts "h:mm:ss", "m:ss" or a plain number of
 * minutes ("12" or "12.5"). Returns null for blank, undefined for invalid.
 */
export function parseDuration(raw: string): number | null | undefined {
  const v = raw.trim();
  if (!v) return null;
  if (/^\d+(\.\d+)?$/.test(v)) return Math.round(parseFloat(v) * 60);
  const parts = v.split(":");
  if (parts.length < 2 || parts.length > 3 || !parts.every((p) => /^\d+$/.test(p))) return undefined;
  const nums = parts.map(Number);
  const [h, m, s] = nums.length === 3 ? nums : [0, nums[0], nums[1]];
  if (s >= 60 || (nums.length === 3 && m >= 60)) return undefined;
  return h * 3600 + m * 60 + s;
}

export function emptyDraft(): CallDraft {
  return {
    contact_name: "",
    contact_phone: "",
    contact_org: "",
    call_direction: "",
    when: toLocalInput(new Date()),
    duration: "",
    notes: "",
  };
}

export function draftFromMeeting(m: Meeting): CallDraft {
  return {
    contact_name: m.contact_name ?? "",
    contact_phone: m.contact_phone ?? "",
    contact_org: m.contact_org ?? "",
    call_direction: m.call_direction ?? "",
    when: m.recorded_at ? toLocalInput(new Date(m.recorded_at)) : "",
    duration: formatDurationInput(m.duration_seconds),
    notes: m.description ?? "",
  };
}

/** Draft -> API payload. Throws with a readable message on invalid input. */
export function draftToPayload(d: CallDraft) {
  const duration = parseDuration(d.duration);
  if (duration === undefined) {
    throw new Error("Duration must look like 12:30, 1:02:00, or a number of minutes.");
  }
  const blank = (s: string) => (s.trim() ? s.trim() : null);
  return {
    contact_name: blank(d.contact_name),
    contact_phone: blank(d.contact_phone),
    contact_org: blank(d.contact_org),
    call_direction: d.call_direction || null,
    recorded_at: d.when ? new Date(d.when).toISOString() : null,
    duration_seconds: duration,
    description: blank(d.notes),
  };
}

/** The entries of `next` whose value differs from `prev`. */
export function changedFields<T extends Record<string, unknown>>(prev: T, next: T): Partial<T> {
  const out: Partial<T> = {};
  for (const key of Object.keys(next) as (keyof T)[]) {
    if (next[key] !== prev[key]) out[key] = next[key];
  }
  return out;
}

/**
 * Display form of a North American number, "(678) 413-8400" ("+1 (678) 413-8400"
 * when typed with a leading +). Mirrors format_us_phone in the backend, so
 * numbers saved before the backend formatter existed still display formatted.
 * Anything else (other countries, extensions, short codes) is shown as stored.
 */
export function formatUsPhone(raw: string): string {
  if (/[#*x]/.test(raw)) return raw;
  const plus = raw.trimStart().startsWith("+");
  let digits = raw.replace(/\D/g, "");
  if (digits.length === 11 && digits[0] === "1") digits = digits.slice(1);
  else if (digits.length !== 10 || plus) return raw;
  const national = `(${digits.slice(0, 3)}) ${digits.slice(3, 6)}-${digits.slice(6)}`;
  return plus ? `+1 ${national}` : national;
}
