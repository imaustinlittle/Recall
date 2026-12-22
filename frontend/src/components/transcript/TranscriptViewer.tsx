"use client";

import { useRef, useState, useEffect, forwardRef, useImperativeHandle } from "react";
import { TranscriptSegment, Speaker, NoteType } from "@/lib/types";
import { formatTime } from "@/lib/utils";

// ── Types ──────────────────────────────────────────────────────────────────────

interface Props {
  segments: TranscriptSegment[];
  speakers: Speaker[];
  meetingId: string;
  currentTime: number;
  onSeek: (t: number) => void;
  onSegmentUpdate: (segmentId: string, content: string) => Promise<void>;
  onSpeakerRename: (speakerId: string, name: string) => Promise<void>;
  onSaveVoiceProfile?: (speakerId: string, name: string) => Promise<void>;
  onAddNote?: (timestamp: number, body: string, type: NoteType) => Promise<void>;
  /** Move every line of sourceId to targetId and delete sourceId. */
  onSpeakerMerge?: (sourceId: string, targetId: string) => Promise<void>;
  /** Give these segments a different speaker. */
  onReassignSegments?: (segmentIds: string[], speakerId: string) => Promise<void>;
  /** Stop treating this speaker as a saved voice (the profile itself stays). */
  onUnlinkVoiceProfile?: (speakerId: string) => Promise<void>;
  /** Delete the saved voice profile everywhere. */
  onDeleteVoiceProfile?: (profileId: string) => Promise<void>;
}

export interface TranscriptViewerHandle {
  openNoteForActiveBlock: () => void;
  editActiveSpeaker: () => void;
}

interface SpeechBlock {
  key: string;
  speakerId: string | null;
  speakerName: string;
  speakerColor: string;
  segments: TranscriptSegment[];
  start_time: number;
  end_time: number;
}

// ── Helpers ────────────────────────────────────────────────────────────────────

const speakerName = (sp: Speaker) => sp.display_name || sp.label;

// ── Small dropdown menu ────────────────────────────────────────────────────────

function PopMenu({
  open,
  onClose,
  children,
  align = "left",
}: {
  open: boolean;
  onClose: () => void;
  children: React.ReactNode;
  align?: "left" | "right";
}) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    // Clicks inside the wrapper (which holds the toggle button) are left to the
    // toggle, so clicking it again closes the menu instead of reopening it.
    const onDown = (e: MouseEvent) => {
      const scope = ref.current?.parentElement ?? ref.current;
      if (scope && !scope.contains(e.target as Node)) onClose();
    };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div
      ref={ref}
      className={`absolute top-full z-30 mt-1.5 min-w-[200px] rounded-[12px] border border-line bg-surface p-1.5 text-left shadow-card ${align === "right" ? "right-0" : "left-0"}`}
    >
      {children}
    </div>
  );
}

function MenuLabel({ children }: { children: React.ReactNode }) {
  return (
    <p className="px-2.5 pb-1 pt-1.5 font-mono text-[10px] font-semibold uppercase tracking-[.08em] text-ink-3">
      {children}
    </p>
  );
}

function MenuItem({
  onClick,
  children,
  danger,
  disabled,
}: {
  onClick: () => void;
  children: React.ReactNode;
  danger?: boolean;
  disabled?: boolean;
}) {
  return (
    <button
      onClick={onClick}
      disabled={disabled}
      className={`flex w-full items-center gap-2 whitespace-nowrap rounded-[8px] px-2.5 py-1.5 text-left text-[13px] font-medium transition-colors disabled:opacity-50 ${
        danger ? "text-status-red hover:bg-surface-2" : "text-ink hover:bg-accent-weak hover:text-accent"
      }`}
    >
      {children}
    </button>
  );
}

function SpeakerDot({ color }: { color: string }) {
  return <span className="h-[9px] w-[9px] shrink-0 rounded-full" style={{ backgroundColor: color }} />;
}

function Chevron() {
  return (
    <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
      <path d="M6 9l6 6 6-6" />
    </svg>
  );
}

function buildBlocks(segments: TranscriptSegment[]): SpeechBlock[] {
  const blocks: SpeechBlock[] = [];
  for (const seg of segments) {
    const last = blocks[blocks.length - 1];
    if (last && last.speakerId === (seg.speaker_id ?? null)) {
      last.segments.push(seg);
      last.end_time = seg.end_time;
    } else {
      blocks.push({
        key: seg.id,
        speakerId: seg.speaker_id ?? null,
        speakerName: seg.speaker?.display_name || seg.speaker?.label || "Unknown",
        speakerColor: seg.speaker?.color_hex ?? "var(--ink-3)",
        segments: [seg],
        start_time: seg.start_time,
        end_time: seg.end_time,
      });
    }
  }
  return blocks;
}

function overlaps(a: SpeechBlock, b: SpeechBlock): boolean {
  const TOLERANCE = 0.5;
  return a.end_time - TOLERANCE > b.start_time;
}

// ── Inline note form ───────────────────────────────────────────────────────────

const NOTE_TYPES: { key: NoteType; label: string; icon: string }[] = [
  { key: "general", label: "Note", icon: "📝" },
  { key: "action_item", label: "Action Item", icon: "✅" },
  { key: "decision", label: "Decision", icon: "⚡" },
  { key: "question", label: "Question", icon: "❓" },
];

function InlineNoteForm({
  timestamp,
  onSave,
  onClose,
}: {
  timestamp: number;
  onSave: (body: string, type: NoteType) => Promise<void>;
  onClose: () => void;
}) {
  const [body, setBody] = useState("");
  const [type, setType] = useState<NoteType>("general");
  const [saving, setSaving] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => { textareaRef.current?.focus(); }, []);

  const handleSave = async () => {
    if (!body.trim()) return;
    setSaving(true);
    await onSave(body.trim(), type);
    setSaving(false);
    onClose();
  };

  return (
    <div className="mt-3 space-y-2 rounded-[12px] border border-accent-line bg-accent-weak p-3">
      <div className="flex items-center gap-2">
        <span className="font-mono text-[11px] font-semibold text-accent">@ {formatTime(timestamp)}</span>
        <select
          value={type}
          onChange={(e) => setType(e.target.value as NoteType)}
          className="ml-auto rounded-[8px] border border-line bg-surface px-2 py-1 text-xs text-ink focus:outline-none"
        >
          {NOTE_TYPES.map((t) => (
            <option key={t.key} value={t.key}>{t.icon} {t.label}</option>
          ))}
        </select>
      </div>
      <textarea
        ref={textareaRef}
        value={body}
        onChange={(e) => setBody(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) handleSave();
          if (e.key === "Escape") onClose();
        }}
        placeholder="Add a note… (Ctrl+Enter to save)"
        rows={2}
        className="w-full resize-none rounded-[10px] border border-line bg-surface px-3 py-2 text-sm text-ink focus:border-accent focus:outline-none"
      />
      <div className="flex gap-2">
        <button
          onClick={handleSave}
          disabled={saving || !body.trim()}
          className="rounded-[9px] bg-accent px-4 py-1.5 text-xs font-semibold text-on-accent disabled:opacity-50"
        >
          {saving ? "Saving…" : "Add Note"}
        </button>
        <button onClick={onClose} className="px-2 py-1.5 text-xs font-semibold text-ink-2 hover:text-ink">
          Cancel
        </button>
      </div>
    </div>
  );
}

// ── Edit area ──────────────────────────────────────────────────────────────────

function EditArea({
  draft,
  saving,
  onDraftChange,
  onSave,
  onCancel,
}: {
  draft: string;
  saving: boolean;
  onDraftChange: (v: string) => void;
  onSave: () => void;
  onCancel: () => void;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
    el.setSelectionRange(0, 0);
    el.scrollTop = 0;
  }, []);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  }, [draft]);

  return (
    <div className="space-y-2" onMouseDown={(e) => e.stopPropagation()}>
      <textarea
        ref={ref}
        autoFocus
        value={draft}
        onChange={(e) => onDraftChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") onCancel();
          if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) onSave();
        }}
        className="w-full resize-none overflow-hidden rounded-[10px] border border-accent bg-inset px-3 py-2 text-[14.5px] leading-[1.6] text-ink focus:outline-none focus:shadow-[0_0_0_3px_var(--accent-weak)]"
        style={{ minHeight: "4rem" }}
      />
      <div className="flex items-center gap-2">
        <button
          onClick={onSave}
          disabled={saving}
          className="rounded-[9px] bg-accent px-4 py-1.5 text-xs font-semibold text-on-accent disabled:opacity-60"
        >
          {saving ? "Saving…" : "Save"}
        </button>
        <button onClick={onCancel} className="rounded-[9px] px-3 py-1.5 text-xs font-semibold text-ink-2 hover:bg-surface-2">
          Cancel
        </button>
        <span className="ml-1 font-mono text-[10px] text-ink-3">Ctrl+Enter to save · Esc to cancel</span>
      </div>
    </div>
  );
}

// ── Single speech block ────────────────────────────────────────────────────────

function SpeechBlockCard({
  block,
  isActive,
  activeSegmentId,
  activeSegRef,
  editingId,
  editDraft,
  saving,
  blockRef,
  forceNoteOpen,
  onNoteOpened,
  onSeek,
  onStartEdit,
  onCancelEdit,
  onSaveEdit,
  onDraftChange,
  onAddNote,
  dimmed,
  speakers,
  onReassign,
}: {
  block: SpeechBlock;
  isActive: boolean;
  activeSegmentId: string | null;
  activeSegRef?: React.Ref<HTMLSpanElement>;
  editingId: string | null;
  editDraft: string;
  saving: boolean;
  blockRef?: React.Ref<HTMLDivElement>;
  forceNoteOpen?: boolean;
  onNoteOpened?: () => void;
  onSeek: (t: number) => void;
  onStartEdit: (seg: TranscriptSegment) => void;
  onCancelEdit: () => void;
  onSaveEdit: (segmentId: string) => void;
  onDraftChange: (v: string) => void;
  onAddNote?: (timestamp: number, body: string, type: NoteType) => Promise<void>;
  dimmed?: boolean;
  speakers?: Speaker[];
  onReassign?: (segmentIds: string[], speakerId: string) => Promise<void>;
}) {
  const [noteOpen, setNoteOpen] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [reassigning, setReassigning] = useState(false);
  const otherSpeakers = (speakers ?? []).filter((sp) => sp.id !== block.speakerId);

  const reassignTo = async (speakerId: string) => {
    if (!onReassign) return;
    setPickerOpen(false);
    setReassigning(true);
    try {
      await onReassign(block.segments.map((s) => s.id), speakerId);
    } finally {
      setReassigning(false);
    }
  };

  useEffect(() => {
    if (forceNoteOpen && !noteOpen) {
      setNoteOpen(true);
      onNoteOpened?.();
    }
  }, [forceNoteOpen]);

  const combinedText = block.segments.map((s) => s.content.trim()).filter(Boolean).join(" ");
  const hasEdit = block.segments.some((s) => s.is_edited);
  const editingSeg = block.segments.find((s) => s.id === editingId) ?? null;

  return (
    <div
      ref={blockRef}
      className={`group relative rounded-[14px] p-4 transition-colors ${dimmed ? "opacity-60" : ""}`}
      style={{ backgroundColor: isActive ? "var(--accent-weak)" : "transparent" }}
    >
      {/* Speaker header */}
      <div className="mb-1.5 flex items-center gap-2">
        <button
          onClick={() => onSeek(block.start_time)}
          className="group/ts flex items-center gap-2"
          title={`Jump to ${formatTime(block.start_time)}`}
        >
          <span className="h-2 w-2 shrink-0 rounded-full" style={{ backgroundColor: block.speakerColor }} />
          <span className="text-[12.5px] font-bold" style={{ color: block.speakerColor }}>
            {block.speakerName}
          </span>
          <span className="font-mono text-[12px] text-ink-3 transition-colors group-hover/ts:text-accent">
            {formatTime(block.start_time)}
          </span>
        </button>

        {onReassign && otherSpeakers.length > 0 && (
          <span className="relative">
            <button
              onClick={() => setPickerOpen((o) => !o)}
              disabled={reassigning}
              title="Change who said this"
              className="flex h-5 w-5 items-center justify-center rounded-[6px] text-ink-3 opacity-0 transition-opacity hover:bg-surface-2 hover:text-ink focus-visible:opacity-100 group-hover:opacity-100 disabled:opacity-100"
            >
              {reassigning ? (
                <span className="h-2.5 w-2.5 animate-spin rounded-full border border-ink-3 border-t-transparent" />
              ) : (
                <Chevron />
              )}
            </button>
            <PopMenu open={pickerOpen} onClose={() => setPickerOpen(false)}>
              <MenuLabel>Said by</MenuLabel>
              {otherSpeakers.map((sp) => (
                <MenuItem key={sp.id} onClick={() => reassignTo(sp.id)}>
                  <SpeakerDot color={sp.color_hex} />
                  {speakerName(sp)}
                </MenuItem>
              ))}
            </PopMenu>
          </span>
        )}

        {hasEdit && (
          <span className="font-mono text-[10px] uppercase tracking-[.05em] text-ink-3">· edited</span>
        )}

        {onAddNote && !noteOpen && (
          <button
            onClick={() => setNoteOpen(true)}
            className="ml-auto flex items-center gap-1 rounded-[8px] border border-dashed border-line px-2 py-1 text-xs text-ink-3 transition-colors hover:border-accent hover:bg-accent-weak hover:text-accent"
            title="Add a note (D)"
          >
            + note
          </button>
        )}
      </div>

      {/* Content */}
      {editingSeg ? (
        <EditArea
          draft={editDraft}
          saving={saving}
          onDraftChange={onDraftChange}
          onSave={() => onSaveEdit(editingSeg.id)}
          onCancel={onCancelEdit}
        />
      ) : (
        <p
          onClick={() => onStartEdit(block.segments[block.segments.length - 1])}
          className="cursor-text text-[14.5px] leading-[1.62] text-ink transition-colors hover:text-accent"
          title="Click to edit"
        >
          {combinedText ? (
            block.segments.map((s, i) => {
              const txt = s.content.trim();
              if (!txt) return null;
              const isActiveSeg = s.id === activeSegmentId;
              return (
                <span
                  key={s.id}
                  ref={isActiveSeg ? activeSegRef : undefined}
                  className={isActiveSeg ? "rounded bg-accent px-0.5 text-on-accent" : undefined}
                >
                  {txt}
                  {i < block.segments.length - 1 ? " " : ""}
                </span>
              );
            })
          ) : (
            <span className="italic text-ink-3">empty</span>
          )}
        </p>
      )}

      {noteOpen && onAddNote && (
        <InlineNoteForm
          timestamp={block.start_time}
          onSave={async (body, type) => { await onAddNote(block.start_time, body, type); }}
          onClose={() => setNoteOpen(false)}
        />
      )}
    </div>
  );
}

// ── Overlap row ────────────────────────────────────────────────────────────────

function OverlapRow({
  left,
  right,
  isActiveLeft,
  isActiveRight,
  activeSegmentId,
  activeSegRef,
  editingId,
  editDraft,
  saving,
  activeRef,
  forceNoteOpenKey,
  onNoteOpened,
  onSeek,
  onStartEdit,
  onCancelEdit,
  onSaveEdit,
  onDraftChange,
  onAddNote,
  speakers,
  onReassign,
}: {
  left: SpeechBlock;
  right: SpeechBlock;
  isActiveLeft: boolean;
  isActiveRight: boolean;
  activeSegmentId: string | null;
  activeSegRef?: React.Ref<HTMLSpanElement>;
  editingId: string | null;
  editDraft: string;
  saving: boolean;
  activeRef?: React.Ref<HTMLDivElement>;
  forceNoteOpenKey: string | null;
  onNoteOpened: () => void;
  onSeek: (t: number) => void;
  onStartEdit: (seg: TranscriptSegment) => void;
  onCancelEdit: () => void;
  onSaveEdit: (segmentId: string) => void;
  onDraftChange: (v: string) => void;
  onAddNote?: (timestamp: number, body: string, type: NoteType) => Promise<void>;
  speakers?: Speaker[];
  onReassign?: (segmentIds: string[], speakerId: string) => Promise<void>;
}) {
  const sharedBlockProps = {
    activeSegmentId,
    activeSegRef,
    editingId,
    editDraft,
    saving,
    onSeek,
    onStartEdit,
    onCancelEdit,
    onSaveEdit,
    onDraftChange,
    onAddNote,
    speakers,
    onReassign,
  };
  return (
    <div className="relative">
      <div className="absolute -top-2 left-1/2 z-10 -translate-x-1/2">
        <span className="whitespace-nowrap rounded-full border border-line bg-surface px-2 py-0.5 font-mono text-[10px] uppercase tracking-[.05em] text-ink-3 shadow-card-sm">
          speaking simultaneously
        </span>
      </div>
      <div className="mt-2 flex gap-3">
        <div className="flex-1">
          <SpeechBlockCard
            block={left}
            isActive={isActiveLeft}
            blockRef={isActiveLeft ? activeRef : undefined}
            forceNoteOpen={forceNoteOpenKey === left.key}
            onNoteOpened={onNoteOpened}
            {...sharedBlockProps}
          />
        </div>
        <div className="w-px self-stretch bg-line" />
        <div className="flex-1">
          <SpeechBlockCard
            block={right}
            isActive={isActiveRight}
            blockRef={isActiveRight ? activeRef : undefined}
            forceNoteOpen={forceNoteOpenKey === right.key}
            onNoteOpened={onNoteOpened}
            {...sharedBlockProps}
          />
        </div>
      </div>
    </div>
  );
}

// ── Main component ─────────────────────────────────────────────────────────────

export const TranscriptViewer = forwardRef<TranscriptViewerHandle, Props>(function TranscriptViewer({
  segments,
  speakers,
  currentTime,
  onSeek,
  onSegmentUpdate,
  onSpeakerRename,
  onSaveVoiceProfile,
  onAddNote,
  onSpeakerMerge,
  onReassignSegments,
  onUnlinkVoiceProfile,
  onDeleteVoiceProfile,
}, ref) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const [noteOpenKey, setNoteOpenKey] = useState<string | null>(null);
  const [editSpeakerId, setEditSpeakerId] = useState<string | null>(null);
  const [search, setSearch] = useState("");

  const activeSegment = segments.findLast((s) => s.start_time <= currentTime);
  const activeSegmentId = activeSegment?.id ?? null;
  const activeSegRef = useRef<HTMLSpanElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  const blocks = buildBlocks(segments);

  // A speaker left with no lines (after its lines were moved) is hidden from the legend.
  const usedSpeakerIds = new Set(segments.map((s) => s.speaker_id).filter(Boolean));
  const visibleSpeakers =
    segments.length > 0 ? speakers.filter((sp) => usedSpeakerIds.has(sp.id)) : speakers;
  const activeBlock = blocks.find((b) => b.segments.some((s) => s.id === activeSegment?.id));

  const startEdit = (seg: TranscriptSegment) => {
    const block = blocks.find((b) => b.segments.some((s) => s.id === seg.id));
    const combinedText = block
      ? block.segments.map((s) => s.content.trim()).filter(Boolean).join(" ")
      : seg.content;
    setEditingId(seg.id);
    setDraft(combinedText);
  };

  const cancelEdit = () => { setEditingId(null); setDraft(""); };

  const saveEdit = async (segmentId: string) => {
    setSaving(true);
    try {
      await onSegmentUpdate(segmentId, draft);
      setEditingId(null);
    } finally {
      setSaving(false);
    }
  };

  useImperativeHandle(ref, () => ({
    openNoteForActiveBlock: () => {
      if (activeBlock) setNoteOpenKey(activeBlock.key);
    },
    editActiveSpeaker: () => {
      if (activeBlock?.speakerId) setEditSpeakerId(activeBlock.speakerId);
    },
  }), [activeBlock]);

  useEffect(() => {
    if (!editingId) return;
    const handler = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        cancelEdit();
      }
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [editingId]);

  // Follow playback — keep the active segment scrolled into view.
  useEffect(() => {
    if (editingId) return; // don't yank the view while the user is editing
    activeSegRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [activeSegmentId, editingId]);

  // Search filter — match against text or speaker name (case-insensitive)
  const q = search.trim().toLowerCase();
  const matchBlock = (b: SpeechBlock) =>
    !q ||
    b.speakerName.toLowerCase().includes(q) ||
    b.segments.some((s) => s.content.toLowerCase().includes(q));
  const visibleBlocks = blocks.filter(matchBlock);

  type RenderItem =
    | { type: "single"; block: SpeechBlock }
    | { type: "overlap"; left: SpeechBlock; right: SpeechBlock };

  const items: RenderItem[] = [];
  let i = 0;
  while (i < visibleBlocks.length) {
    const cur = visibleBlocks[i];
    const next = visibleBlocks[i + 1];
    if (!q && next && overlaps(cur, next)) {
      items.push({ type: "overlap", left: cur, right: next });
      i += 2;
    } else {
      items.push({ type: "single", block: cur });
      i += 1;
    }
  }

  const sharedEditProps = {
    activeSegmentId,
    activeSegRef,
    editingId,
    editDraft: draft,
    saving,
    onSeek,
    onStartEdit: startEdit,
    onCancelEdit: cancelEdit,
    onSaveEdit: saveEdit,
    onDraftChange: setDraft,
    onAddNote,
    speakers: visibleSpeakers,
    onReassign: onReassignSegments,
  };

  return (
    <div className="flex flex-col gap-3.5">
      {/* Speaker legend + search */}
      <div className="flex flex-wrap items-center gap-3">
        <div className="flex flex-1 flex-wrap items-center gap-[7px]">
          {visibleSpeakers.map((sp) => (
            <SpeakerChip
              key={sp.id}
              speaker={sp}
              otherSpeakers={visibleSpeakers.filter((o) => o.id !== sp.id)}
              onMerge={onSpeakerMerge ? (targetId) => onSpeakerMerge(sp.id, targetId) : undefined}
              onUnlinkVoiceProfile={onUnlinkVoiceProfile ? () => onUnlinkVoiceProfile(sp.id) : undefined}
              onDeleteVoiceProfile={onDeleteVoiceProfile}
              forceEdit={editSpeakerId === sp.id}
              onForceEditDone={() => setEditSpeakerId(null)}
              onRename={(name) => onSpeakerRename(sp.id, name)}
              onSaveVoiceProfile={
                onSaveVoiceProfile ? (name) => onSaveVoiceProfile(sp.id, name) : undefined
              }
            />
          ))}
        </div>
        <div className="relative flex w-[230px] items-center">
          <span className="absolute left-3 flex text-ink-3">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <circle cx="11" cy="11" r="7" /><path d="M21 21l-4-4" />
            </svg>
          </span>
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search transcript"
            className="w-full rounded-[11px] border border-line bg-surface py-[9px] pl-9 pr-12 text-[13.5px] text-ink focus:border-accent focus:outline-none focus:shadow-[0_0_0_3px_var(--accent-weak)]"
          />
          {q && (
            <span className="absolute right-3 font-mono text-[11px] font-semibold text-accent">
              {visibleBlocks.length}
            </span>
          )}
        </div>
      </div>

      {/* Segments */}
      <div
        ref={containerRef}
        className="scrollbar-thin max-h-[60vh] overflow-y-auto rounded-[18px] border border-line bg-surface p-2 shadow-card"
      >
        {items.length === 0 ? (
          <p className="py-10 text-center text-sm text-ink-3">No segments match “{search}”.</p>
        ) : (
          items.map((item) => {
            if (item.type === "single") {
              const isActive = item.block.segments.some((s) => s.id === activeSegment?.id);
              return (
                <SpeechBlockCard
                  key={item.block.key}
                  block={item.block}
                  isActive={isActive}
                  forceNoteOpen={noteOpenKey === item.block.key}
                  onNoteOpened={() => setNoteOpenKey(null)}
                  {...sharedEditProps}
                />
              );
            }
            const isActiveLeft = item.left.segments.some((s) => s.id === activeSegment?.id);
            const isActiveRight = item.right.segments.some((s) => s.id === activeSegment?.id);
            return (
              <OverlapRow
                key={`${item.left.key}-${item.right.key}`}
                left={item.left}
                right={item.right}
                isActiveLeft={isActiveLeft}
                isActiveRight={isActiveRight}
                forceNoteOpenKey={noteOpenKey}
                onNoteOpened={() => setNoteOpenKey(null)}
                {...sharedEditProps}
              />
            );
          })
        )}
      </div>
    </div>
  );
});

// ── Speaker chip ───────────────────────────────────────────────────────────────

function SpeakerChip({
  speaker,
  otherSpeakers,
  forceEdit,
  onForceEditDone,
  onRename,
  onSaveVoiceProfile,
  onMerge,
  onUnlinkVoiceProfile,
  onDeleteVoiceProfile,
}: {
  speaker: Speaker;
  otherSpeakers: Speaker[];
  forceEdit?: boolean;
  onForceEditDone?: () => void;
  onRename: (name: string) => Promise<void>;
  onSaveVoiceProfile?: (name: string) => Promise<void>;
  onMerge?: (targetId: string) => Promise<void>;
  onUnlinkVoiceProfile?: () => Promise<void>;
  onDeleteVoiceProfile?: (profileId: string) => Promise<void>;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(speaker.display_name || speaker.label);
  const [savingProfile, setSavingProfile] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (forceEdit && !editing) {
      setEditing(true);
      onForceEditDone?.();
    }
  }, [forceEdit]);

  const save = async () => {
    setEditing(false);
    if (draft.trim() && draft !== (speaker.display_name || speaker.label)) {
      await onRename(draft.trim());
    }
  };

  const name = speakerName(speaker);
  const profileId = speaker.voice_profile_id;
  const matched = !!profileId;
  const named = (speaker.display_name || "").trim();
  // Only offer enrollment once the speaker has a real name (not "Speaker N").
  const canEnroll = !!onSaveVoiceProfile && !!named && !/^speaker \d+$/i.test(named);
  const canMerge = !!onMerge && otherSpeakers.length > 0;
  const hasMenu = canMerge || (matched && (!!onUnlinkVoiceProfile || !!onDeleteVoiceProfile));

  const handleSaveProfile = async (e: React.MouseEvent) => {
    e.stopPropagation();
    if (!onSaveVoiceProfile || savingProfile) return;
    setSavingProfile(true);
    try {
      await onSaveVoiceProfile(named);
    } finally {
      setSavingProfile(false);
    }
  };

  const run = async (fn: () => Promise<void>) => {
    setMenuOpen(false);
    setBusy(true);
    try {
      await fn();
    } finally {
      setBusy(false);
    }
  };

  const mergeInto = (target: Speaker) => {
    if (!onMerge) return;
    const ok = window.confirm(
      `Merge "${name}" into "${speakerName(target)}"?\n\nAll of ${name}'s lines move to ${speakerName(target)}, and ${name} is removed from this transcript.`
    );
    if (ok) run(() => onMerge(target.id));
  };

  const unlink = () => {
    if (onUnlinkVoiceProfile) run(onUnlinkVoiceProfile);
  };

  const deleteProfile = () => {
    if (!onDeleteVoiceProfile || !profileId) return;
    const ok = window.confirm(
      `Delete the saved voice profile for "${name}"?\n\nRecall stops recognizing this voice in other meetings. Speaker names already set stay as they are.`
    );
    if (ok) run(() => onDeleteVoiceProfile(profileId));
  };

  if (editing) {
    return (
      <input
        autoFocus
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={save}
        onKeyDown={(e) => { if (e.key === "Enter") save(); if (e.key === "Escape") setEditing(false); }}
        className="w-28 rounded-full border border-accent bg-surface px-3 py-1 text-[12.5px] text-ink focus:outline-none focus:shadow-[0_0_0_3px_var(--accent-weak)]"
      />
    );
  }

  return (
    <span className="group relative inline-flex items-center gap-1 whitespace-nowrap rounded-full border border-line bg-surface py-[5px] pl-[9px] pr-2 text-[12.5px] font-semibold text-ink transition-colors hover:border-line-strong">
      <button
        onClick={() => setEditing(true)}
        className="inline-flex items-center gap-[7px]"
        title="Click to rename speaker (Q)"
      >
        <SpeakerDot color={speaker.color_hex} />
        {name}
      </button>

      {matched ? (
        <button
          onClick={() => setMenuOpen((o) => !o)}
          title="Saved voice profile. Click for options"
          className="ml-0.5 inline-flex h-[15px] w-[15px] items-center justify-center rounded-full bg-accent text-on-accent"
        >
          <svg width="9" height="9" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3.5" strokeLinecap="round" strokeLinejoin="round">
            <path d="M20 6L9 17l-5-5" />
          </svg>
        </button>
      ) : canEnroll ? (
        <button
          onClick={handleSaveProfile}
          disabled={savingProfile}
          title={`Save "${named}" as a voice profile to recognize them in future meetings`}
          className="ml-0.5 inline-flex h-[15px] w-[15px] items-center justify-center rounded-full text-ink-3 transition-colors hover:text-accent disabled:opacity-50"
        >
          {savingProfile ? (
            <span className="h-2.5 w-2.5 animate-spin rounded-full border border-ink-3 border-t-transparent" />
          ) : (
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <circle cx="9" cy="8" r="3.5" />
              <path d="M3.5 19a6 6 0 0 1 11 0" />
              <path d="M18 8v6M21 11h-6" />
            </svg>
          )}
        </button>
      ) : null}

      {hasMenu && (
        <button
          onClick={() => setMenuOpen((o) => !o)}
          disabled={busy}
          title="Speaker options"
          className="inline-flex h-[15px] w-[15px] items-center justify-center rounded-full text-ink-3 transition-colors hover:text-ink"
        >
          {busy ? (
            <span className="h-2.5 w-2.5 animate-spin rounded-full border border-ink-3 border-t-transparent" />
          ) : (
            <Chevron />
          )}
        </button>
      )}

      <PopMenu open={menuOpen} onClose={() => setMenuOpen(false)}>
        {canMerge && (
          <>
            <MenuLabel>Merge into</MenuLabel>
            {otherSpeakers.map((sp) => (
              <MenuItem key={sp.id} onClick={() => mergeInto(sp)}>
                <SpeakerDot color={sp.color_hex} />
                {speakerName(sp)}
              </MenuItem>
            ))}
          </>
        )}
        {matched && (onUnlinkVoiceProfile || onDeleteVoiceProfile) && (
          <>
            <MenuLabel>Voice profile</MenuLabel>
            {onUnlinkVoiceProfile && (
              <MenuItem onClick={unlink}>Not this voice (unlink here)</MenuItem>
            )}
            {onDeleteVoiceProfile && (
              <MenuItem danger onClick={deleteProfile}>Delete saved voice profile</MenuItem>
            )}
          </>
        )}
      </PopMenu>
    </span>
  );
}
