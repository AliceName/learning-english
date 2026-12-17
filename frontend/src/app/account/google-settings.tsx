"use client";

import { useRef, useState, type FormEvent } from "react";
import GoogleButton, { googleError, googlePost } from "@/components/auth/google-button";
import Icon from "@/components/site-icon";
import { notifySessionChanged } from "@/lib/session-events";
import styles from "./profile.module.css";

export type GoogleStatus = { linked: boolean; canLink: boolean; hasPassword: boolean };

export default function GoogleSettings({ status, disabled, onBusyChange }: {
  status: GoogleStatus; disabled: boolean; onBusyChange: (busy: boolean) => void;
}) {
  const [open, setOpen] = useState(false);
  const [choose, setChoose] = useState(false);
  const [error, setError] = useState("");
  const password = useRef<HTMLInputElement>(null);
  const confirmation = useRef<HTMLInputElement>(null);
  const sending = useRef(false);

  if (!status.linked && !status.canLink) return null;
  const { linked, hasPassword } = status;
  const initial = !hasPassword;

  async function update(google?: { credential: string; nonce: string }) {
    if (disabled || sending.current) return;
    sending.current = true;
    onBusyChange(true);
    setError("");
    try {
      const url = initial ? "/api/account/google/password" : linked ? "/api/account/google/unlink" : "/api/account/google/link";
      const response = await googlePost(url, {
        ...google, password: password.current?.value, confirmPassword: confirmation.current?.value,
      });
      if (response.ok) {
        notifySessionChanged();
        window.location.replace("/login");
        return;
      }
      const data = await response.json();
      throw new Error(googleError(data.code));
    } catch (cause) {
      const message = cause instanceof Error && cause.name === "Error" ? cause.message : googleError();
      if (google) throw new Error(message);
      setError(message);
    } finally {
      sending.current = false;
      onBusyChange(false);
    }
  }

  function confirm(event: FormEvent) {
    event.preventDefault();
    if (disabled) return;
    setError("");
    if (initial && (!password.current?.value.trim() || password.current.value.length < 8 ||
        password.current.value !== confirmation.current?.value)) {
      setError(googleError("new_password"));
      return;
    }
    if (linked && !initial) void update();
    else setChoose(true);
  }

  return <>
    <div className={styles.securityRow}>
      <Icon name="mail" />
      <div><h3>Tài khoản Google</h3>
        <p>{initial ? "Google là cách đăng nhập duy nhất. Hãy đặt mật khẩu dự phòng trước khi gỡ liên kết." :
          linked ? "Đã liên kết. Bạn có thể đăng nhập bằng Google hoặc mật khẩu LEWA." :
          "Dùng tài khoản Google có cùng địa chỉ email để đăng nhập vào LEWA."}</p>
      </div>
      <button type="button" aria-expanded={open} aria-controls="google-settings"
        onClick={() => { setOpen(!open); setChoose(false); setError(""); }}>
        {open ? "Đóng" : initial ? "Đặt mật khẩu lần đầu" : linked ? "Gỡ liên kết" : "Liên kết Google"}
      </button>
    </div>
    {open && <div className={styles.passwordForm} id="google-settings">
      <p className={styles.hint}>{initial && "Xác minh lại bằng đúng tài khoản Google đã liên kết. "}
        Sau khi {initial ? "đặt mật khẩu" : linked ? "gỡ liên kết" : "liên kết"}, bạn sẽ cần đăng nhập lại trên tất cả thiết bị.</p>
      <form onSubmit={confirm} className={styles.inputGrid}>
        <div className={styles.field}>
          <label htmlFor="google-password">{initial ? "Mật khẩu mới (8–128 ký tự)" : "Mật khẩu LEWA hiện tại"}</label>
          <input id="google-password" type="password" autoComplete={initial ? "new-password" : "current-password"}
            ref={password} maxLength={128} required readOnly={choose} />
        </div>
        {initial && <div className={styles.field}>
          <label htmlFor="google-confirm">Nhập lại mật khẩu mới</label>
          <input id="google-confirm" type="password" autoComplete="new-password"
            ref={confirmation} maxLength={128} required readOnly={choose} />
        </div>}
        {!choose && <button className={styles.primary} type="submit">
          {initial ? "Xác minh với Google" : linked ? "Xác nhận gỡ liên kết" : "Chọn tài khoản Google"}
        </button>}
      </form>
      {choose && <GoogleButton purpose={initial ? "password" : "link"} disabled={disabled} onCredential={update} />}
      {error && <p className={styles.error} role="alert">{error}</p>}
    </div>}
  </>;
}
