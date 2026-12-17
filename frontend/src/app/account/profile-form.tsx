"use client";

import Link from "next/link";
import MemberShell from "@/components/navigation/member-shell";
import ProfileAvatar from "@/components/profile-avatar";
import Icon, { type SiteIconName } from "@/components/site-icon";
import { avatarParts } from "@/lib/profile-avatar";
import ProfileHeading from "./profile-heading";
import StreakCalendar from "./streak-calendar";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type CSSProperties, type FormEvent, type ReactNode } from "react";
import type { PublicUser } from "@/lib/server-auth";
import { levels, localToday, optionLabel, profileDraft, profilePayload, purposes, skills, validateProfile, type ProfileDraft, type ProfileErrors } from "@/lib/profile";
import { PROFILE_LEAVE } from "@/lib/profile-navigation";
import { notifySessionChanged } from "@/lib/session-events";
import AvatarPicker from "./avatar-picker";
import SecuritySettings from "./security-settings";
import styles from "./profile.module.css";

const fieldIds: Record<string, string> = {
  FullName: "profile-name", TargetLevel: "profile-level", AvatarUrl: "profile-avatar",
  "PersonalDetails.PhoneNumber": "profile-phone", "PersonalDetails.DateOfBirth": "profile-birth",
  "PersonalDetails.Address": "profile-address", "LearningPreferences.LearningPurpose": "profile-purpose",
  "LearningPreferences.PreferredSkill": "profile-skill", "LearningPreferences.DailyGoalMinutes": "profile-minutes",
};
const showDate = (date: string) => date ? new Intl.DateTimeFormat("vi-VN", { timeZone: "Asia/Bangkok", day: "2-digit", month: "2-digit", year: "numeric" }).format(new Date(date)) : "Chưa cập nhật";

function ProfileRow({ id, label, icon, error, value, children }: {
  id: string; label: string; icon: SiteIconName; error?: string[]; value: string; children: ReactNode;
}) {
  return <div className={styles.row}>
    <Icon name={icon} />
    {children ? <label htmlFor={id}>{label}</label> : <span>{label}</span>}
    {children ? <div className={styles.field}>
      {children}
      {error && <p id={`${id}-error`} className={styles.fieldError}>{error.join(" ")}</p>}
    </div> : <strong className={value ? undefined : styles.empty}>{value || "Chưa cập nhật"}</strong>}
  </div>;
}

export default function ProfileForm({ user }: { user: PublicUser }) {
  const router = useRouter();
  const [saved, setSaved] = useState(user);
  const [draft, setDraft] = useState(() => profileDraft(user));
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);
  const [notice, setNotice] = useState("");
  const [success, setSuccess] = useState("");
  const [errors, setErrors] = useState<ProfileErrors>({});
  const confirmDialog = useRef<HTMLDialogElement>(null);
  const afterConfirm = useRef<(() => void) | null>(null);
  const bypassLeave = useRef(false);
  const dirty = editing && JSON.stringify(draft) !== JSON.stringify(profileDraft(saved));
  const shown = editing ? draft : profileDraft(saved);
  const { palette } = avatarParts(shown.avatarUrl);

  function change<K extends keyof ProfileDraft>(key: K, value: ProfileDraft[K]) {
    setDraft(previous => ({ ...previous, [key]: value })); setSuccess("");
  }
  function confirmLeave(action: () => void) { afterConfirm.current = action; confirmDialog.current?.showModal(); }
  useEffect(() => {
    if (!dirty) return;
    const unload = (event: BeforeUnloadEvent) => {
      if (bypassLeave.current) return;
      event.preventDefault(); event.returnValue = "";
    };
    const click = (event: MouseEvent) => {
      if (bypassLeave.current || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const link = event.target instanceof Element ? event.target.closest<HTMLAnchorElement>("a[href]") : null;
      if (!link || link.download || link.target && link.target !== "_self") return;
      const url = new URL(link.href, location.href);
      if (url.pathname === location.pathname && url.search === location.search && url.hash) return;
      if (!["http:", "https:"].includes(url.protocol)) return;
      event.preventDefault(); event.stopPropagation();
      confirmLeave(() => { bypassLeave.current = true; window.location.assign(link.href); });
    };
    const requested = (event: Event) => {
      event.preventDefault(); confirmLeave(() => {
        setDraft(profileDraft(saved)); setEditing(false); setErrors({}); setNotice("");
        (event as CustomEvent<() => void>).detail();
      });
    };
    const submit = (event: SubmitEvent) => {
      const form = event.target;
      if (bypassLeave.current || !(form instanceof HTMLFormElement) || form.id === "profile-edit-form") return;
      event.preventDefault(); event.stopPropagation();
      confirmLeave(() => { bypassLeave.current = true; form.requestSubmit(event.submitter); });
    };
    window.addEventListener("beforeunload", unload); document.addEventListener("click", click, true); window.addEventListener(PROFILE_LEAVE, requested); document.addEventListener("submit", submit, true);
    return () => { window.removeEventListener("beforeunload", unload); document.removeEventListener("click", click, true); window.removeEventListener(PROFILE_LEAVE, requested); document.removeEventListener("submit", submit, true); };
  }, [dirty, saved]);

  function cancel() {
    const reset = () => { setDraft(profileDraft(saved)); setEditing(false); setErrors({}); setNotice(""); };
    if (dirty) confirmLeave(reset); else reset();
  }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (inFlight.current || !dirty) return;
    const invalid = validateProfile(draft); setErrors(invalid); setNotice(""); setSuccess("");
    if (Object.keys(invalid).length) { document.getElementById(fieldIds[Object.keys(invalid)[0]])?.focus(); return; }
    inFlight.current = true; setBusy(true);
    try {
      const response = await fetch("/api/account/profile", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(profilePayload(draft)) });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        if (data.errors) setErrors(data.errors);
        setNotice(response.status === 401 ? "Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại." : data.title || "Chưa lưu được hồ sơ.");
        document.getElementById(fieldIds[Object.keys(data.errors ?? {})[0]])?.focus(); return;
      }
      setSaved(data); setDraft(profileDraft(data)); setEditing(false);
      setSuccess("Đã lưu hồ sơ của bạn."); notifySessionChanged(); router.refresh();
    } catch { setNotice("Kết nối bị gián đoạn. Hãy tải lại để kiểm tra hồ sơ trước khi thử lại."); }
    finally { inFlight.current = false; setBusy(false); }
  }
  const invalidProps = (key: string) => ({ "aria-invalid": !!errors[key], "aria-describedby": errors[key] ? `${fieldIds[key]}-error` : undefined });

  function edit(focusId?: string) {
    bypassLeave.current = false;
    setEditing(true);
    setSuccess("");
    if (focusId) requestAnimationFrame(() => document.getElementById(focusId)?.focus());
  }

  function changeAvatar(value: string | null) {
    if (!editing) edit();
    change("avatarUrl", value);
  }

  return <MemberShell user={{ ...saved, avatarUrl: shown.avatarUrl }} contentClassName={styles.workspace}>
    <main id="main-content" tabIndex={-1} className={styles.main}
      style={{ "--profile-color": palette.hex } as CSSProperties}>
      <div id="profile" className={styles.profile}>
        <ProfileHeading />
        <div aria-live="polite">{success && <p className={styles.success}>✓ {success}</p>}</div>
        {notice && <p className={styles.error} role="alert">{notice}</p>}
        <form id="profile-edit-form" onSubmit={submit} noValidate aria-busy={busy}>
          <fieldset className={styles.formFields} disabled={busy}>
            <legend className={styles.srOnly}>Thông tin hồ sơ</legend>
            <div className={styles.layout}>
              <section className={styles.card} aria-labelledby="personal-heading">
                <div className={styles.sectionHeading}>
                  <div><h2 id="personal-heading">Thông tin cá nhân</h2><p>Thông tin cơ bản của bạn.</p></div>
                  {!editing && <button type="button" onClick={() => edit("profile-name")} aria-label="Chỉnh sửa hồ sơ">
                    <Icon name="edit" /> Chỉnh sửa
                  </button>}
                </div>
                <div className={styles.personal}>
                  <div className={styles.identity}>
                    <div className={styles.portrait}>
                      <div className={styles.avatar}>
                        <ProfileAvatar value={shown.avatarUrl} name={shown.fullName} size={112} alt="Ảnh đại diện của bạn" />
                      </div>
                      {!editing && <button type="button" className={styles.camera} aria-label="Đổi ảnh đại diện"
                        onClick={() => edit("profile-avatar")}><Icon name="camera" /></button>}
                    </div>
                    <strong>{saved.role === "admin" ? "Quản trị viên" : "Thành viên LEWA"}</strong>
                    <span>Tham gia từ<br />{showDate(saved.createdAt)}</span>
                  </div>
                  <AvatarPicker value={shown.avatarUrl} saved={saved.avatarUrl ?? null} editing={editing} onChange={changeAvatar} />
                  <div className={styles.rows}>
                    <ProfileRow id="profile-name" label={editing ? "Họ và tên *" : "Họ và tên"} icon="person" error={errors.FullName} value={saved.fullName}>
                      {editing && <input id="profile-name" value={draft.fullName} onChange={e => change("fullName", e.target.value)} maxLength={150} autoComplete="name" required {...invalidProps("FullName")} />}
                    </ProfileRow>
                    <ProfileRow id="profile-email" label="Email" icon="mail" value={saved.email}>
                      {editing && <input id="profile-email" type="email" value={saved.email} readOnly autoComplete="email" />}
                    </ProfileRow>
                    <ProfileRow id="profile-phone" label="Số điện thoại" icon="phone" error={errors["PersonalDetails.PhoneNumber"]} value={shown.phoneNumber}>
                      {editing && <input id="profile-phone" type="tel" value={draft.phoneNumber} onChange={e => change("phoneNumber", e.target.value)} placeholder="Ví dụ: 0912 345 678" maxLength={25} autoComplete="tel" {...invalidProps("PersonalDetails.PhoneNumber")} />}
                    </ProfileRow>
                    <ProfileRow id="profile-birth" label="Ngày sinh" icon="calendar" error={errors["PersonalDetails.DateOfBirth"]} value={shown.dateOfBirth && showDate(shown.dateOfBirth)}>
                      {editing && <input id="profile-birth" type="date" min="1900-01-01" max={localToday()} value={draft.dateOfBirth} onChange={e => change("dateOfBirth", e.target.value)} onInput={e => change("dateOfBirth", e.currentTarget.value)} autoComplete="bday" {...invalidProps("PersonalDetails.DateOfBirth")} />}
                    </ProfileRow>
                    <ProfileRow id="profile-address" label="Địa chỉ nơi ở" icon="pin" error={errors["PersonalDetails.Address"]} value={shown.address}>
                      {editing && <input id="profile-address" value={draft.address} onChange={e => change("address", e.target.value)} placeholder="Địa chỉ hoặc tỉnh/thành phố" maxLength={500} autoComplete="street-address" {...invalidProps("PersonalDetails.Address")} />}
                    </ProfileRow>
                  </div>
                </div>
                {errors.AvatarUrl && <p className={styles.fieldError}>{errors.AvatarUrl.join(" ")}</p>}
              </section>
              <section className={`${styles.card} ${styles.goals}`} aria-labelledby="goals-heading">
                <div className={styles.sectionHeading}>
                  <div><h2 id="goals-heading">Mục tiêu học tập</h2><p>Bạn muốn tiếng Anh đưa mình đến đâu?</p></div>
                  {!editing && <button type="button" aria-label="Chỉnh sửa mục tiêu học tập" onClick={() => edit("profile-purpose")}><Icon name="edit" /></button>}
                </div>
                <div className={styles.rows}>
                  <ProfileRow id="profile-purpose" label="Mục đích học" icon="target" error={errors["LearningPreferences.LearningPurpose"]} value={optionLabel(purposes, shown.learningPurpose)}>
                    {editing && <select id="profile-purpose" value={draft.learningPurpose} onChange={e => change("learningPurpose", e.target.value)} {...invalidProps("LearningPreferences.LearningPurpose")}>
                      <option value="">Chưa chọn</option>{purposes.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                    </select>}
                  </ProfileRow>
                  <ProfileRow id="profile-skill" label="Kỹ năng ưu tiên" icon="star" error={errors["LearningPreferences.PreferredSkill"]} value={optionLabel(skills, shown.preferredSkill)}>
                    {editing && <select id="profile-skill" value={draft.preferredSkill} onChange={e => change("preferredSkill", e.target.value)} {...invalidProps("LearningPreferences.PreferredSkill")}>
                      <option value="">Chưa chọn</option>{skills.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                    </select>}
                  </ProfileRow>
                  <ProfileRow id="profile-minutes" label="Học mỗi ngày" icon="clock" error={errors["LearningPreferences.DailyGoalMinutes"]} value={shown.dailyGoalMinutes ? `${shown.dailyGoalMinutes} phút` : "Chưa chọn"}>
                    {editing && <div className={styles.minutesInput}>
                      <input id="profile-minutes" type="number" inputMode="numeric" min={5} max={180} step={1} value={draft.dailyGoalMinutes} placeholder="15" onChange={e => change("dailyGoalMinutes", e.target.value)} {...invalidProps("LearningPreferences.DailyGoalMinutes")} />
                      <span>phút / ngày</span>
                    </div>}
                  </ProfileRow>
                  <ProfileRow id="profile-level" label="Mục tiêu CEFR" icon="trend" error={errors.TargetLevel} value={shown.targetLevel ? `${shown.targetLevel} — ${optionLabel(levels, shown.targetLevel)}` : "Chưa chọn"}>
                    {editing && <select id="profile-level" value={draft.targetLevel} onChange={e => change("targetLevel", e.target.value)} {...invalidProps("TargetLevel")}>
                      <option value="">Chưa chọn mục tiêu</option>{levels.map(([key, label]) => <option key={key} value={key}>{key} — {label}</option>)}
                    </select>}
                  </ProfileRow>
                </div>
                <p className={styles.hint}>Mức CEFR là mục tiêu bạn tự chọn.</p>
                {!editing && <Link href="/courses" className={styles.homeLink}><Icon name="book" />Khám phá khóa học<Icon name="arrow" /></Link>}
              </section>
              {editing && <div className={`${styles.card} ${styles.editBar}`}>
                <button type="button" onClick={cancel}>Hủy thay đổi</button>
                <button type="submit" className={styles.primary} disabled={busy || !dirty}>
                  <Icon name="save" />{busy ? "Đang lưu…" : "Lưu thay đổi"}
                </button>
              </div>}
            </div>
          </fieldset>
        </form>
      </div>
      <div className={styles.lower}>
        <SecuritySettings disabled={editing} />
        <StreakCalendar />
      </div>
      <dialog ref={confirmDialog} className={styles.dialog} aria-labelledby="leave-title" aria-describedby="leave-description" onClose={() => { afterConfirm.current = null; }}>
        <h2 id="leave-title">Bạn có thay đổi chưa lưu</h2><p id="leave-description">Nếu tiếp tục, những thay đổi này sẽ bị bỏ.</p><div className={styles.dialogActions}><button type="button" onClick={() => confirmDialog.current?.close()} autoFocus>Tiếp tục chỉnh sửa</button><button type="button" className={styles.primary} onClick={() => { const action = afterConfirm.current; confirmDialog.current?.close(); action?.(); }}>Bỏ thay đổi</button></div>
      </dialog>
    </main>
  </MemberShell>;
}
