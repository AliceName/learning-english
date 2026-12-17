import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import MemberShell from "@/components/navigation/member-shell";
import { getCurrentUser } from "@/lib/server-auth";
import SoundCatalogue from "./sound-catalogue";
import styles from "./sounds.module.css";

export const metadata: Metadata = { title: "Phát âm theo âm | LEWA" };

async function Content() {
  const session = await getCurrentUser();
  if (session.status === "anonymous") redirect("/login?next=%2Fspeaking%2Fsounds");
  if (session.status === "unavailable") return <MemberShell><main id="main-content"><h1>Chưa thể mở trang Phát âm</h1><p>Vui lòng tải lại trang.</p></main></MemberShell>;
  const { user } = session;
  return <MemberShell user={user} contentClassName={styles.workspaceContent}>
    <SoundCatalogue account={`${user.userId}:${user.createdAt}`} />
  </MemberShell>;
}

export default function SoundsPage() {
  return <Suspense fallback={<p role="status">Đang mở trang Phát âm…</p>}><Content /></Suspense>;
}
