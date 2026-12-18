"use client";

import Link from "next/link";
import { useState, useSyncExternalStore, type FormEvent, type ReactNode } from "react";
import Icon from "@/components/auth-icon";
import AuthFrame from "./auth-frame";
import styles from "./auth-screen.module.css";

function RecoveryFrame({ children, sent = false }: { children: ReactNode; sent?: boolean }) {
  return (
    <AuthFrame reaction={sent ? { expression: "delighted", sequence: 1 } : null}>
      <div className={styles.recovery}>
        <Link href="/login" className={styles.returnLink}><Icon name="arrow" />Quay lại đăng nhập</Link>
        {children}
      </div>
    </AuthFrame>
  );
}

function Heading({ title, icon, children }: { title: string; icon: "mail" | "lock" | "check"; children: ReactNode }) {
  return (
    <div className={styles.formHeading}>
      <div className={icon === "check" ? styles.successIcon : styles.recoveryIcon}><Icon name={icon} /></div>
      <h1>{title}</h1>
      <p>{children}</p>
    </div>
  );
}

async function submit(action: "forgot-password" | "reset-password", body: Record<string, string>) {
  try {
    const response = await fetch(`/api/auth/${action}`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    if (response.status === (action === "forgot-password" ? 202 : 204)) return "";
    const result = await response.json();
    if (result.code === "invalid_reset_link") return "invalid_reset_link";
    if (result.code === "same_password") return "Mật khẩu mới phải khác mật khẩu hiện tại.";
    if (result.code === "rate_limited") return "Bạn đã thử quá nhiều lần. Hãy đợi một phút rồi thử lại.";
    if (result.code === "email_unavailable") return "Dịch vụ gửi email chưa sẵn sàng. Vui lòng thử lại sau hoặc liên hệ quản trị viên.";
    if (result.code === "invalid_request") return action === "forgot-password"
      ? "Vui lòng nhập địa chỉ email hợp lệ." : "Vui lòng kiểm tra lại mật khẩu mới và mật khẩu xác nhận.";
  } catch { /* Network failures leave the fields intact for a retry. */ }
  return "Chưa kết nối được với LEWA. Vui lòng thử lại sau.";
}

export function ForgotPassword() {
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [email, setEmail] = useState("");

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
      setError("Vui lòng nhập địa chỉ email hợp lệ.");
      document.getElementById("recovery-email")?.focus();
      return;
    }
    setBusy(true);
    setError("");
    const message = await submit("forgot-password", { email: email.trim() });
    setBusy(false);
    if (message) setError(message);
    else setSent(true);
  }

  return (
    <RecoveryFrame sent={sent}>
      {sent ? (
        <div role="status">
          <Heading title="Kiểm tra hộp thư" icon="check">
            Nếu <strong>{email.trim()}</strong> là email của tài khoản có mật khẩu, bạn sẽ nhận được liên kết đặt lại mật khẩu. Liên kết có hiệu lực trong 15 phút.
          </Heading>
          <p className={styles.help}>Chưa thấy email? Hãy kiểm tra thư rác hoặc đợi một phút rồi gửi lại.</p>
          <button className={styles.textButton} type="button" onClick={() => setSent(false)}>Nhập lại email hoặc gửi lại</button>
        </div>
      ) : (
        <>
          <Heading title="Quên mật khẩu?" icon="mail">Nhập email bạn đã dùng để đăng ký LEWA. Chúng mình sẽ gửi liên kết để bạn đặt lại mật khẩu.</Heading>
          <form method="post" onSubmit={handleSubmit} noValidate aria-busy={busy}>
            <fieldset className={styles.fields} disabled={busy}>
              <div>
                <label htmlFor="recovery-email">Địa chỉ email</label>
                <div className={styles.inputWrap}>
                  <input id="recovery-email" name="email" type="email" placeholder="name@example.com" autoComplete="email"
                    required maxLength={255} value={email} onChange={event => { setEmail(event.target.value); setError(""); }}
                    aria-describedby={error ? "recovery-error" : undefined} />
                </div>
              </div>
              {error && <div id="recovery-error" role="alert" className={styles.fieldError}>{error}</div>}
              <button className={styles.submit} type="submit">{busy ? "Đang gửi…" : "Gửi liên kết"} <Icon name="arrow" /></button>
            </fieldset>
          </form>
          <p className={styles.recoveryHint}>Nếu bạn chỉ đăng nhập bằng Google, hãy chọn “Đăng nhập bằng Google” ở trang đăng nhập.</p>
        </>
      )}
    </RecoveryFrame>
  );
}

function PasswordField({ name, label }: { name: "newPassword" | "confirmPassword"; label: string }) {
  const [visible, setVisible] = useState(false);
  return (
    <div>
      <label htmlFor={`recovery-${name}`}>{label}</label>
      <div className={styles.inputWrap}>
        <input id={`recovery-${name}`} name={name} type={visible ? "text" : "password"} autoComplete="new-password"
          placeholder={name === "newPassword" ? "Nhập mật khẩu mới" : "Nhập lại mật khẩu mới"}
          required minLength={8} maxLength={128} className={styles.passwordInput} />
        <button type="button" className={styles.reveal} aria-label={`${visible ? "Ẩn" : "Hiện"} ${label.toLowerCase()}`}
          aria-pressed={visible} onClick={() => setVisible(!visible)}>
          <Icon name={visible ? "hidden" : "eye"} />
        </button>
      </div>
    </div>
  );
}

function subscribeToLink(onChange: () => void) {
  window.addEventListener("hashchange", onChange);
  return () => window.removeEventListener("hashchange", onChange);
}

function readToken() {
  return new URLSearchParams(window.location.hash.slice(1)).get("token") ?? "";
}

export function ResetPassword() {
  const token = useSyncExternalStore(subscribeToLink, readToken, () => null);
  if (token === null) return <RecoveryFrame><p role="status">Đang mở liên kết…</p></RecoveryFrame>;
  return <ResetForm key={token} token={token} />;
}

function ResetForm({ token }: { token: string }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const values = new FormData(event.currentTarget);
    const newPassword = String(values.get("newPassword") ?? "");
    const confirmPassword = String(values.get("confirmPassword") ?? "");
    if (!newPassword.trim() || newPassword.length < 8 || newPassword.length > 128) {
      setError("Mật khẩu mới phải có từ 8 đến 128 ký tự.");
      document.getElementById("recovery-newPassword")?.focus();
      return;
    }
    if (newPassword !== confirmPassword) {
      setError("Mật khẩu xác nhận không khớp.");
      document.getElementById("recovery-confirmPassword")?.focus();
      return;
    }
    setBusy(true);
    setError("");
    const message = await submit("reset-password", { token, newPassword, confirmPassword });
    if (!message) {
      window.location.replace("/login?reset=success");
      return;
    }
    setError(message);
    setBusy(false);
  }

  if (!/^[a-zA-Z0-9_-]{32,2048}$/.test(token) || error === "invalid_reset_link") {
    return (
      <RecoveryFrame>
        <Heading title="Liên kết không còn hiệu lực" icon="lock">Liên kết có thể đã hết hạn, đã được sử dụng hoặc chưa được sao chép đầy đủ.</Heading>
        <Link href="/forgot-password" className={styles.submit}>Yêu cầu liên kết mới</Link>
      </RecoveryFrame>
    );
  }

  return (
    <RecoveryFrame>
      <Heading title="Đặt lại mật khẩu" icon="lock">Chọn mật khẩu mới từ 8 đến 128 ký tự, khác với mật khẩu hiện tại.</Heading>
      <form method="post" onSubmit={handleSubmit} noValidate aria-busy={busy}>
        <fieldset className={styles.fields} disabled={busy}>
          <PasswordField name="newPassword" label="Mật khẩu mới" />
          <PasswordField name="confirmPassword" label="Xác nhận mật khẩu mới" />
          {error && <div className={styles.fieldError} role="alert">{error}</div>}
          <button className={styles.submit} type="submit">{busy ? "Đang đặt lại…" : "Đặt lại mật khẩu"}</button>
        </fieldset>
      </form>
      <p className={styles.recoveryHint}>Sau khi đặt lại mật khẩu, bạn cần đăng nhập lại trên các thiết bị của mình.</p>
    </RecoveryFrame>
  );
}
