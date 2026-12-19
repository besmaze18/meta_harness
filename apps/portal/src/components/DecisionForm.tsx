import { useId, useState } from "react";
import { type DecisionKind, type Packet, api } from "../api";
import { CheckIcon, CrossIcon, EditIcon, UpIcon } from "./icons";

interface Props {
  packet: Packet;
  actor: string;
  onActor: (name: string) => void;
  onDecided: () => void;
  compact?: boolean;
}

/** The four decisions on one pending approval (FR-04). */
export function DecisionForm({ packet, actor, onActor, onDecided, compact = false }: Props) {
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState<DecisionKind | null>(null);
  const [fieldError, setFieldError] = useState<{ actor?: string; comment?: string }>({});
  const [error, setError] = useState<string | null>(null);
  const actorId = useId();
  const commentId = useId();

  async function decide(decision: DecisionKind) {
    const problems: { actor?: string; comment?: string } = {};
    if (!actor.trim()) problems.actor = "Enter your name so the decision is recorded against you.";
    if (decision !== "approve" && !comment.trim())
      problems.comment = "Say why, so the next attempt knows what to change.";
    setFieldError(problems);
    if (problems.actor || problems.comment) return;

    setBusy(decision);
    setError(null);
    try {
      await api.decide(packet.run_id, packet.approval_id, decision, actor.trim(), comment.trim());
      setComment("");
      onDecided();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setBusy(null);
    }
  }

  return (
    <form className="decision" onSubmit={(event) => event.preventDefault()} noValidate>
      {!compact && (
        <div className="field">
          <label htmlFor={actorId}>Your name</label>
          <input
            id={actorId}
            value={actor}
            onChange={(event) => onActor(event.target.value)}
            placeholder="e.g. dana@example.org"
            aria-invalid={fieldError.actor ? true : undefined}
            aria-describedby={fieldError.actor ? `${actorId}-error` : undefined}
            autoComplete="name"
          />
          {fieldError.actor && (
            <p className="field-error" id={`${actorId}-error`} role="alert">
              {fieldError.actor}
            </p>
          )}
        </div>
      )}
      <div className="field">
        <label htmlFor={commentId}>
          Comment <span className="hint">needed for anything but approve</span>
        </label>
        <textarea
          id={commentId}
          rows={compact ? 2 : 3}
          value={comment}
          onChange={(event) => setComment(event.target.value)}
          aria-invalid={fieldError.comment ? true : undefined}
          aria-describedby={fieldError.comment ? `${commentId}-error` : undefined}
        />
        {fieldError.comment && (
          <p className="field-error" id={`${commentId}-error`} role="alert">
            {fieldError.comment}
          </p>
        )}
        {compact && fieldError.actor && (
          <p className="field-error" role="alert">
            {fieldError.actor} Set it at the bottom of the side bar.
          </p>
        )}
      </div>
      {error && (
        <p className="banner tone-bad" role="alert">
          The decision was not recorded: {error}
        </p>
      )}
      <div className="actions">
        <button
          type="button"
          className="btn primary"
          disabled={busy !== null}
          onClick={() => void decide("approve")}
        >
          <CheckIcon /> {busy === "approve" ? "Approving…" : "Approve"}
        </button>
        <button
          type="button"
          className="btn"
          disabled={busy !== null}
          onClick={() => void decide("request_changes")}
        >
          <EditIcon /> Request changes
        </button>
        <button
          type="button"
          className="btn"
          disabled={busy !== null}
          onClick={() => void decide("send_upstream")}
        >
          <UpIcon /> Send upstream
        </button>
        <button
          type="button"
          className="btn danger"
          disabled={busy !== null}
          onClick={() => void decide("reject")}
        >
          <CrossIcon /> Reject
        </button>
      </div>
    </form>
  );
}
