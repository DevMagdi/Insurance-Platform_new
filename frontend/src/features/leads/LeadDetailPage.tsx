/**
 * Screen 9 — lead detail: stepper, needs, timeline, conversion CTA.
 * The convert button is the only way to reach `won` (spec §5.3) and it is green `#05603A`
 * because it is a money event, not a navigation event.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarPlus, MessageSquare, PhoneCall, Search, StickyNote, Users, X } from "lucide-react";
import type { TFunction } from "i18next";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate, useParams } from "react-router-dom";

import { Modal } from "@/components/Modal";
import { Avatar, Badge, Button, Card, PageHeader, SectionTitle, StateBlock } from "@/components/ui";
import { useToast } from "@/components/Toast";
import { Stepper } from "@/components/Stepper";
import { api } from "@/lib/api/client";
import { useAuth } from "@/lib/auth";
import { formatDateTime, formatMoney, formatNumber, relativeTime } from "@/lib/format";
import type { LeadActivity, LeadAssignee, LeadDetail as LeadDetailType } from "@/lib/api/views";

const STEPS = ["new", "contacted", "meeting_scheduled", "quote_sent", "won"] as const;

export default function LeadDetailPage() {
  const { leadId = "" } = useParams();
  const { t } = useTranslation();
  const navigate = useNavigate();
  const { isManager } = useAuth();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [convertOpen, setConvertOpen] = useState(false);
  const [lostOpen, setLostOpen] = useState(false);
  const [note, setNote] = useState("");
  const [meeting, setMeeting] = useState<{ when: string; where: string }>({ when: "", where: "" });

  const lead = useQuery({ queryKey: ["leads", leadId], queryFn: () => api.get<LeadDetailType>(`/leads/${leadId}`) });
  const activities = useQuery({
    queryKey: ["leads", leadId, "activities"],
    queryFn: () => api.get<LeadActivity[]>(`/leads/${leadId}/activities`),
  });
  // the picker's own list: every seat a lead may be handed to (anyone but customer service), not the sales
  // board — that payload is counts and stage bars, and using it here is why only reps could be picked
  const seats = useQuery({
    queryKey: ["leads", "assignees"],
    queryFn: () => api.get<LeadAssignee[]>("/leads/assignees"),
    enabled: isManager,
  });
  const [assignTo, setAssignTo] = useState<string>("");

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ["leads"] });
    void queryClient.invalidateQueries({ queryKey: ["clients"] });
    // an assignment moves a number on the team screen's workload cards, so those are re-read too
    void queryClient.invalidateQueries({ queryKey: ["sales"] });
    void queryClient.invalidateQueries({ queryKey: ["sales-team"] });
  };

  const setStatus = useMutation({
    mutationFn: (status: string) => api.post(`/leads/${leadId}/status`, { status }),
    onSuccess: () => {
      invalidate();
      toast(t("leads.moved"));
    },
    onError: (error: Error) => toast(error.message, "error"),
  });

  const convert = useMutation({
    mutationFn: () => api.post<{ client_id: string }>(`/leads/${leadId}/convert`),
    onSuccess: (result) => {
      invalidate();
      setConvertOpen(false);
      toast(t("leads.convertDone"));
      navigate(`/clients/${result.client_id}`);
    },
    onError: (error: Error) => toast(error.message, "error"),
  });

  const addNote = useMutation({
    mutationFn: () => api.post(`/leads/${leadId}/activities`, { body: note.trim() }),
    onSuccess: () => {
      setNote("");
      void queryClient.invalidateQueries({ queryKey: ["leads", leadId, "activities"] });
      toast(t("leads.noteSaved"));
    },
    onError: (error: Error) => toast(error.message, "error"),
  });

  const addMeeting = useMutation({
    mutationFn: () =>
      api.post(`/leads/${leadId}/meetings`, {
        scheduled_at: (parseWhen(meeting.when) ?? new Date()).toISOString(),
        location: meeting.where || null,
      }),
    onSuccess: () => {
      setMeeting({ when: "", where: "" });
      void queryClient.invalidateQueries({ queryKey: ["leads", leadId, "activities"] });
      toast(t("leads.meetingSaved"));
    },
    onError: (error: Error) => toast(error.message, "error"),
  });

  const assign = useMutation({
    // the target is the argument, not the select's state: "unassign" is a real choice (a lead goes back to
    // the pool), and reading the state there would have sent whatever was still selected
    mutationFn: (target: string | null) => api.post(`/leads/${leadId}/assign`, { assigned_to: target }),
    onSuccess: () => {
      setAssignTo("");
      invalidate();
      toast(t("leads.assignSaved"));
    },
    onError: (error: Error) => toast(error.message, "error"),
  });

  const lose = useMutation({
    mutationFn: (payload: { lost_reason_id: string; note: string | null }) => api.post(`/leads/${leadId}/lose`, payload),
    onSuccess: () => {
      setLostOpen(false);
      invalidate();
      toast(t("leads.lost"), "warn");
    },
    onError: (error: Error) => toast(error.message, "error"),
  });

  if (lead.isPending) return <StateBlock kind="loading" />;
  if (lead.isError) {
    return (
      <StateBlock
        kind={lead.error instanceof Error && "status" in lead.error && (lead.error as { status: number }).status === 404 ? "notfound" : "error"}
        action={<Button onClick={() => void lead.refetch()}>{t("common.retry")}</Button>}
      />
    );
  }
  const data = lead.data;
  const index = STEPS.indexOf(data.status as (typeof STEPS)[number]);
  const nextStatus = index >= 0 && index < STEPS.length - 1 ? STEPS[index + 1] : null;
  const prevStatus = index > 0 ? STEPS[index - 1] : null;
  const isWon = data.status === "won";

  return (
    <>
      <PageHeader
        title={t("leads.leadTitle")}
        subtitle={
          <button type="button" className="text-primary hover:underline" onClick={() => navigate("/leads")}>
            {t("leads.allLeads")}
          </button>
        }
        actions={
          <>
            {prevStatus ? <Button onClick={() => setStatus.mutate(prevStatus)}>{t("leads.followup")}</Button> : null}
            {nextStatus && !isWon ? (
              <Button
                onClick={() => {
                  if (nextStatus === "won") setConvertOpen(true);
                  else setStatus.mutate(nextStatus);
                }}
              >
                {t("leads.moved")}
              </Button>
            ) : null}
            {!isWon && data.status !== "lost" ? (
              <Button variant="danger" icon={<X size={15} strokeWidth={2} />} onClick={() => setLostOpen(true)}>
                {t("leads.lost")}
              </Button>
            ) : null}
            {isWon && data.converted_client_id ? (
              <Button variant="primary" icon={<Users size={16} strokeWidth={1.8} />} onClick={() => navigate(`/clients/${data.converted_client_id}`)}>
                {t("clients.openFile")}
              </Button>
            ) : null}
          </>
        }
      />

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1fr)_320px]">
        <div className="space-y-5">
          <Card>
            <div className="flex items-start gap-3.5">
              <Avatar name={data.name} size={48} />
              <div className="min-w-0 flex-1">
                <h2 className="truncate text-[20px] font-bold text-ink">{data.name}</h2>
                <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[12.5px] text-muted">
                  <Badge tone={isWon ? "g" : data.status === "lost" ? "r" : "b"}>{t(`leadStatus.${data.status}`)}</Badge>
                  {data.source ? <span>{data.source}</span> : null}
                  {data.followup_overdue ? <Badge tone="a">{t("leads.followupLate")}</Badge> : null}
                </div>
              </div>
            </div>
            <div className="mt-5">
              <Stepper status={data.status} />
            </div>
            {!isWon ? (
              <button
                type="button"
                className="mt-5 flex w-full items-center justify-center gap-2 rounded-btn px-[18px] py-[11px] text-[14px] font-semibold text-white transition duration-150 disabled:opacity-60"
                style={{ background: "#05603A" }}
                onClick={() => setConvertOpen(true)}
                disabled={convert.isPending}
              >
                {t("leads.convertCta")}
              </button>
            ) : (
              <p className="mt-4 text-[13px] font-semibold text-[var(--g-ink)]">{t("leads.movedToClients")}</p>
            )}
          </Card>

          <Card>
            <SectionTitle>{t("leads.needTitle")}</SectionTitle>
            <p className="text-[13.5px] leading-[22px] text-ink">{data.needs_text ?? "—"}</p>
            <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-3 text-[13px] sm:grid-cols-3">
              <Field label={t("leads.needHeadcount")} value={formatNumber(data.headcount ?? 0)} />
              <Field label={t("leads.needInsuranceType")} value={data.insurance_type ?? "—"} />
              <Field label={t("leads.needCurrent")} value={data.insurer ?? "—"} />
              <Field label={t("leads.needBudget")} value={data.budget ? formatMoney(data.budget) : "—"} />
              <Field label={t("leads.needExpiry")} value={data.current_policy_expiry ? formatDateTime(data.current_policy_expiry) : "—"} />
              <Field label={t("leads.lastActivity")} value={relativeTime(data.last_activity_at)} />
            </dl>
          </Card>

          <Card>
            <SectionTitle action={<span className="text-[12px] text-muted">{t("leads.last30")}</span>}>{t("leads.timeline")}</SectionTitle>
            {activities.isPending ? (
              <StateBlock kind="loading" />
            ) : (activities.data ?? []).length === 0 ? (
              <p className="py-2 text-[13px] text-muted">{t("leads.timelineEmpty")}</p>
            ) : (
              <ol className="space-y-3">
                {(activities.data ?? []).map((row) => (
                  <li key={row.id} className="flex gap-3">
                    <span className="mt-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-full bg-[var(--primary-soft)] text-[var(--primary-ink)]">
                      {row.type === "call" ? (
                        <PhoneCall size={14} strokeWidth={1.8} />
                      ) : row.type === "meeting" ? (
                        <CalendarPlus size={14} strokeWidth={1.8} />
                      ) : row.type === "whatsapp" ? (
                        <MessageSquare size={14} strokeWidth={1.8} />
                      ) : (
                        <StickyNote size={14} strokeWidth={1.8} />
                      )}
                    </span>
                    <div className="min-w-0 flex-1 border-b border-line pb-3">
                      <div className="flex flex-wrap items-center gap-2 text-[12px] text-muted">
                        <span className="font-semibold text-ink">{t(`activity.${row.type}`, { defaultValue: row.type })}</span>
                        <span>{row.actor_name ?? "—"}</span>
                        <span>·</span>
                        <span>{relativeTime(row.occurred_at)}</span>
                      </div>
                      {row.body ? <p className="mt-1 text-[13px] leading-[21px] text-ink">{activityText(row, t)}</p> : null}
                    </div>
                  </li>
                ))}
              </ol>
            )}

            <div className="mt-4 flex flex-col gap-2 sm:flex-row">
              <input
                className="field flex-1"
                value={note}
                onChange={(event) => setNote(event.target.value)}
                placeholder={t("leads.addNote")}
                aria-label={t("leads.addNote")}
              />
              <Button variant="primary" busy={addNote.isPending} disabled={note.trim().length === 0} onClick={() => addNote.mutate()}>
                {t("common.save")}
              </Button>
            </div>
          </Card>
        </div>

        <div className="space-y-5">
          <Card>
            <SectionTitle>{t("leads.colContact")}</SectionTitle>
            <p className="text-[13px] font-semibold text-ink">{data.contact_name ?? "—"}</p>
            <a href={`tel:${data.mobile ?? ""}`} className="mt-2 flex items-center justify-between rounded-btn border border-line px-3 py-2 text-[13px]" dir="ltr">
              <span className="tabular-nums text-ink">{data.mobile ?? "—"}</span>
              <PhoneCall size={15} strokeWidth={1.8} className="text-[var(--g-ink)]" />
            </a>
            {data.email ? <p className="mt-2 truncate text-[12.5px] text-muted">{data.email}</p> : null}
          </Card>

          <Card>
            <SectionTitle>{t("leads.scheduleMeeting")}</SectionTitle>
            <label className="label" htmlFor="meeting-when">
              {t("leads.meetingWhen")}
            </label>
            {/* A native `datetime-local` paints the browser's own placeholder — `mm/dd/yyyy, --:-- --` on an
                Arabic screen, which reads as an American form (found on this card). The office writes
                day/month/year, so the field takes that, states it, and refuses anything else. */}
            <input
              id="meeting-when"
              className="field"
              dir="ltr"
              inputMode="numeric"
              placeholder="15/12/2026 14:30"
              value={meeting.when}
              onChange={(event) => setMeeting((current) => ({ ...current, when: event.target.value }))}
            />
            <p className="mt-1 text-[11.5px] text-muted">{t("leads.meetingWhenHint")}</p>
            {meeting.when.trim().length > 0 && !parseWhen(meeting.when) ? (
              <p className="mt-1 text-[11.5px] font-semibold text-[var(--r-ink)]">{t("leads.meetingWhenInvalid")}</p>
            ) : null}
            <label className="label mt-3" htmlFor="meeting-where">
              {t("leads.meetingLocation")}
            </label>
            <input
              id="meeting-where"
              className="field"
              value={meeting.where}
              onChange={(event) => setMeeting((current) => ({ ...current, where: event.target.value }))}
            />
            <Button variant="primary" full busy={addMeeting.isPending} disabled={!parseWhen(meeting.when)} onClick={() => addMeeting.mutate()}>
              <span>{t("leads.scheduleMeeting")}</span>
            </Button>
          </Card>

          {isManager ? (
            <Card>
              <SectionTitle>{t("leads.assignedTo")}</SectionTitle>
              <p className="mb-2 text-[12.5px] text-muted">{t("leads.assignHint")}</p>
              <select className="field" value={assignTo} onChange={(event) => setAssignTo(event.target.value)} aria-label={t("leads.assign")}>
                <option value="">{data.assignee_name ?? t("leads.unassigned")}</option>
                {(seats.data ?? [])
                  .filter((seat) => seat.is_active && seat.user_id !== data.assignee_id)
                  .map((seat) => (
                    <option key={seat.user_id} value={seat.user_id}>
                      {seat.role_name ? `${seat.full_name} — ${seat.role_name}` : seat.full_name}
                    </option>
                  ))}
              </select>
              <Button full busy={assign.isPending} disabled={assignTo.length === 0} onClick={() => assign.mutate(assignTo)}>
                {t("leads.saveAssign")}
              </Button>
              {data.assignee_id ? (
                <Button full variant="danger" busy={assign.isPending} onClick={() => assign.mutate(null)}>
                  {t("leads.unassign")}
                </Button>
              ) : null}
            </Card>
          ) : null}
        </div>
      </div>

      {convertOpen ? (
        <Modal
          title={t("leads.confirmWon")}
          onClose={() => setConvertOpen(false)}
          actions={
            <>
              <Button onClick={() => setConvertOpen(false)}>{t("common.cancel")}</Button>
              <Button variant="primary" busy={convert.isPending} onClick={() => convert.mutate()}>
                {t("leads.convert")}
              </Button>
            </>
          }
        >
          <p className="text-[13px] leading-[21px] text-muted">{t("leads.convertBody")}</p>
        </Modal>
      ) : null}

      {lostOpen ? <LostDialog onClose={() => setLostOpen(false)} busy={lose.isPending} onSubmit={(payload) => lose.mutate(payload)} /> : null}
    </>
  );
}

/**
 * `dd/mm/yyyy hh:mm` (or `yyyy-mm-dd hh:mm`) — the format the field states. A picker that shows the
 * browser's locale placeholder cannot be fixed from the page, so the page owns the format instead.
 */
function parseWhen(value: string): Date | null {
  const text = value.trim();
  const build = (year: number, month: number, day: number, hour: number, minute: number): Date | null => {
    const date = new Date(year, month - 1, day, hour, minute);
    const valid =
      date.getFullYear() === year && date.getMonth() === month - 1 && date.getDate() === day && hour < 24 && minute < 60;
    return valid ? date : null;
  };
  const dmy = /^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})(?:[ T]+(\d{1,2}):(\d{2}))?$/.exec(text);
  if (dmy) return build(Number(dmy[3]), Number(dmy[2]), Number(dmy[1]), Number(dmy[4] ?? 9), Number(dmy[5] ?? 0));
  const iso = /^(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T]+(\d{1,2}):(\d{2}))?$/.exec(text);
  if (iso) return build(Number(iso[1]), Number(iso[2]), Number(iso[3]), Number(iso[4] ?? 9), Number(iso[5] ?? 0));
  return null;
}

/**
 * One timeline line, in the reader's language. The assignment and status-change rows are written by the
 * server as machine facts (`meta.from/to`), so the sentence around them belongs to the client: storing an
 * English sentence in the row put "assigned: unassigned → حسام" inside an Arabic timeline.
 */
function activityText(row: LeadActivity, t: TFunction): string {
  const meta = (row.meta ?? {}) as Record<string, unknown>;
  const name = (key: string): string | null => (typeof meta[key] === "string" && meta[key] ? (meta[key] as string) : null);
  if (row.type === "assignment") {
    const from = name("from_name");
    const to = name("to_name");
    if (from && to) return t("activity.assignedLine", { from, to });
    if (from && !meta.to) return t("activity.unassignedLine", { from });
    if (!from && to) return t("activity.assignedLine", { from: t("activity.nobody"), to });
  }
  if (row.type === "status_change" && typeof meta.from === "string" && typeof meta.to === "string") {
    const from = t(`leadStatus.${String(meta.from)}`, { defaultValue: String(meta.from) });
    const to = t(`leadStatus.${String(meta.to)}`, { defaultValue: String(meta.to) });
    return t("activity.statusLine", { from, to });
  }
  return row.body ?? "";
}

function Field({ label, value }: { label: string; value: string }) {  return (
    <div>
      <dt className="text-[12px] text-muted">{label}</dt>
      <dd className="mt-0.5 font-semibold text-ink">{value}</dd>
    </div>
  );
}

function LostDialog({
  onClose,
  onSubmit,
  busy,
}: {
  onClose: () => void;
  onSubmit: (payload: { lost_reason_id: string; note: string | null }) => void;
  busy: boolean;
}) {
  const { t } = useTranslation();
  const reasons = useQuery({ queryKey: ["lost-reasons"], queryFn: () => api.get<{ id: string; name: string }[]>("/lost-reasons") });
  const [reason, setReason] = useState("");
  const [note, setNote] = useState("");
  const [touched, setTouched] = useState(false);

  return (
    <Modal
      title={t("leads.confirmLost")}
      onClose={onClose}
      actions={
        <>
          <Button onClick={onClose}>{t("common.cancel")}</Button>
          <Button
            variant="danger"
            busy={busy}
            onClick={() => {
              setTouched(true);
              if (reason) onSubmit({ lost_reason_id: reason, note: note.trim() || null });
            }}
          >
            {t("leads.lost")}
          </Button>
        </>
      }
    >
      <label className="label" htmlFor="detail-lost-reason">
        {t("leads.reason")}
      </label>
      <select id="detail-lost-reason" className="field" value={reason} onChange={(event) => setReason(event.target.value)}>
        <option value="">{reasons.isPending ? t("common.loading") : t("common.none")}</option>
        {(reasons.data ?? []).map((row) => (
          <option key={row.id} value={row.id}>
            {row.name}
          </option>
        ))}
      </select>
      {touched && !reason ? (
        <p className="mt-2 flex items-center gap-1 text-[12px] font-semibold text-[var(--r-ink)]">
          <Search size={13} strokeWidth={1.8} />
          {t("leads.reason")}
        </p>
      ) : null}
      <label className="label mt-4" htmlFor="detail-lost-note">
        {t("leads.lostNoteLabel")}
      </label>
      <textarea id="detail-lost-note" className="field min-h-[80px]" value={note} onChange={(event) => setNote(event.target.value)} />
    </Modal>
  );
}

