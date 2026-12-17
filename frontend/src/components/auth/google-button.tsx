"use client";

import { useEffect, useEffectEvent, useRef, useState } from "react";
import styles from "./google-button.module.css";
import authStyles from "./auth-screen.module.css";

type Purpose = "signIn" | "link" | "password";
type GoogleApi = {
  initialize(options: {
    client_id: string; nonce: string; ux_mode: "popup"; auto_select: false;
    callback: (response: { credential?: string }) => void;
  }): void;
  renderButton(element: HTMLElement, options: {
    theme: "outline"; size: "large"; text: "continue_with"; locale: "vi"; width: number;
  }): void;
};
type Challenge = { clientId: string; nonce: string; expiresAt: string; canRegister?: boolean };
type SignIn = (body: { nonce: string; credential: string; createIfMissing?: boolean }) => Promise<void>;

const messages: Record<string, string> = {
  not_linked: "Google chưa được liên kết. Hãy đăng nhập hoặc đăng ký bằng email rồi vào Hồ sơ → Bảo mật tài khoản để liên kết.",
  expired: "Yêu cầu Google đã hết hạn. Hãy tải lại trang để thử lại.",
  invalid: "Không xác minh được tài khoản Google. Hãy tải lại trang và thử lại.",
  denied: "Không thể dùng tài khoản Google này. Hãy đăng nhập bằng mật khẩu hoặc liên hệ hỗ trợ.",
  conflict: "Không thể liên kết tài khoản này. Hãy chọn Google có cùng email với hồ sơ LEWA và chưa liên kết với tài khoản khác.",
  password: "Mật khẩu hiện tại chưa đúng.",
  new_password: "Cần hai mật khẩu giống nhau, dài từ 8 đến 128 ký tự.",
  name_required: "Hãy cập nhật họ tên trên tài khoản Google (tối đa 150 ký tự) rồi thử lại.",
  email_proof: "Để tạo mới bằng Google, hãy dùng Gmail hoặc Google Workspace. Với địa chỉ khác, hãy đăng ký bằng email rồi liên kết Google.",
  session: "Phiên đã thay đổi. Vui lòng đăng nhập lại.",
  limited: "Bạn đã thử nhiều lần. Hãy đợi một phút rồi thử lại.",
};

export function googleError(code?: string) {
  return messages[code ?? ""] ?? "Chưa thể kết nối với Google. Vui lòng thử lại sau.";
}

export function googlePost(url: string, body: object = {}) {
  return fetch(url, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    cache: "no-store", signal: AbortSignal.timeout(25_000),
  });
}

// GIS accepts one initialization per document. React can remount the login tab
// while the script or challenge is still loading.
let setup: Promise<{ api: GoogleApi; challenge: Challenge } | null> | undefined;
let owner: Purpose | undefined;
let receive: ((credential?: string) => void) | undefined;
let used = false;

async function prepare(purpose: Purpose) {
  const path = {
    signIn: "/api/auth/google/challenge",
    link: "/api/account/google/challenge",
    password: "/api/account/google/password/challenge",
  }[purpose];
  const response = await googlePost(path);
  const challenge = await response.json();
  if (!response.ok) {
    if (challenge.code === "disabled" && purpose === "signIn") return null;
    throw new Error(googleError(challenge.code));
  }
  const api = await new Promise<GoogleApi>((resolve, reject) => {
    const script = document.createElement("script");
    const fail = () => reject(new Error("Không tải được nút Google. Hãy kiểm tra kết nối hoặc trình chặn nội dung."));
    const timeout = setTimeout(fail, 10000);
    script.src = "https://accounts.google.com/gsi/client?hl=vi";
    script.async = true;
    script.onload = () => {
      clearTimeout(timeout);
      const id = (window as Window & { google?: { accounts?: { id?: GoogleApi } } }).google?.accounts?.id;
      if (id) resolve(id);
      else fail();
    };
    script.onerror = () => { clearTimeout(timeout); fail(); };
    document.head.appendChild(script);
  });
  api.initialize({
    client_id: challenge.clientId, nonce: challenge.nonce, ux_mode: "popup", auto_select: false,
    callback: ({ credential }) => receive?.(credential),
  });
  return { api, challenge: challenge as Challenge };
}

export default function GoogleButton({ purpose, disabled, onCredential }: {
  purpose: Purpose; disabled: boolean; onCredential: SignIn;
}) {
  const container = useRef<HTMLDivElement>(null);
  const [message, setMessage] = useState("");
  const [ready, setReady] = useState(false);
  const submit = useEffectEvent(async (challenge: Challenge, credential?: string) => {
    if (disabled || used) return;
    used = true;
    setReady(false);
    if (!credential) { setMessage(googleError("invalid")); return; }
    try {
      await onCredential({
        nonce: challenge.nonce, credential,
        ...(purpose === "signIn" && challenge.canRegister ? { createIfMissing: true } : {}),
      });
    } catch (error) {
      setMessage(error instanceof Error ? error.message : googleError());
    }
  });

  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const target = container.current!;
    async function render() {
      owner ??= purpose;
      if (owner !== purpose || used) throw new Error(googleError("expired"));
      setup ??= prepare(purpose);
      const result = await setup;
      if (!active || !result) return;
      const { challenge, api } = result;
      const remaining = Date.parse(challenge.expiresAt) - Date.now();
      if (remaining <= 0) throw new Error(googleError("expired"));
      receive = (credential) => {
        clearTimeout(timer);
        void submit(challenge, credential);
      };
      timer = setTimeout(() => {
        receive = undefined;
        setReady(false);
        setMessage(googleError("expired"));
      }, remaining);
      api.renderButton(target, {
        theme: "outline", size: "large", text: "continue_with", locale: "vi",
        width: Math.min(400, target.parentElement?.clientWidth || 280),
      });
      setReady(true);
    }
    render().catch(error => {
      if (active) setMessage(error?.name === "Error" ? error.message : googleError());
    });
    return () => { active = false; clearTimeout(timer); receive = undefined; target.replaceChildren(); };
  }, [purpose]);

  return <>
    <div className={styles.button} ref={container} inert={disabled || !ready} style={ready ? undefined : { display: "none" }} />
    {message && <p role="alert" className={styles.message}>{message}{" "}
      <button type="button" disabled={disabled} onClick={() => window.location.reload()}>Tải lại trang</button>
    </p>}
    {ready && purpose === "signIn" && <div className={authStyles.divider}>Hoặc bằng email</div>}
  </>;
}
