import Link from "next/link";
import type { ReactNode } from "react";
import Brand from "@/components/navigation/brand";
import AuthMascot, { type MascotReaction } from "./auth-mascot";
import styles from "./auth-screen.module.css";

export default function AuthFrame({ children, reaction = null }: { children: ReactNode; reaction?: MascotReaction | null }) {
  return (
    <div className={styles.shell}>
      <header className={styles.header}>
        <Brand />
        <Link href="/" className={styles.backLink}>← <span>Quay lại trang chủ</span></Link>
      </header>
      <main className={styles.main}>
        <div className={styles.card}>
          <aside className={styles.story}>
            <AuthMascot reaction={reaction} />
            <h2>Học tiếng Anh thông minh</h2>
            <p>Người bạn đồng hành AI giúp bạn tự tin giao tiếp mỗi ngày</p>
          </aside>
          <section className={styles.formPanel} aria-label="Tài khoản LEWA">
            {children}
          </section>
        </div>
      </main>
      <footer className={styles.footer}>LEWA · Học tiếng Anh theo cách của bạn.</footer>
    </div>
  );
}
