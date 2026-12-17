import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import MemberShell from "@/components/navigation/member-shell";
import layout from "@/components/translation-practice/translation-practice.module.css";
import { getCurrentUser } from "@/lib/server-auth";
import DictationPractice from "./dictation-practice";

export const metadata: Metadata = { title: "Chép chính tả | LEWA" };

async function DictationContent() {
  const session = await getCurrentUser();
  if (session.status === "anonymous") redirect("/login?next=%2Fdictation");
  if (session.status === "unavailable") return <MemberShell>
    <main id="main-content" tabIndex={-1}><h1>Chưa thể mở trang Chép chính tả</h1><p>Vui lòng tải lại trang.</p></main>
  </MemberShell>;
  const { user } = session;
  const level = ["A1", "A2", "B1", "B2", "C1"].includes(user.targetLevel ?? "") ? user.targetLevel! : "A2";
  return <MemberShell user={user} contentClassName={layout.workspaceContent}>
    <DictationPractice key={user.userId} account={`${user.userId}:${user.createdAt}`} initialLevel={level} />
  </MemberShell>;
}

export default function DictationPage() {
  return <Suspense fallback={<p role="status">Đang mở trang Chép chính tả…</p>}><DictationContent /></Suspense>;
}
