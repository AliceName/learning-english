import type { Metadata } from "next";
import { notFound, redirect } from "next/navigation";
import { Suspense } from "react";
import MemberShell from "@/components/navigation/member-shell";
import { getCurrentUser } from "@/lib/server-auth";
import SentenceBuilderPractice from "./practice";

export const metadata: Metadata = { title: "Gõ câu | LEWA" };

const key = /^[a-z0-9-]{1,40}$/u;

async function PracticeContent({ params }: PageProps<"/grammar/go-cau/[point]/[lesson]">) {
  const { point, lesson } = await params;
  if (!key.test(point) || !key.test(lesson)) notFound();
  const session = await getCurrentUser();
  if (session.status === "anonymous") redirect("/login?next=" + encodeURIComponent(`/grammar/go-cau/${point}/${lesson}`));
  if (session.status === "unavailable") return <MemberShell>
    <main id="main-content" tabIndex={-1}><h1>Chưa thể mở bài gõ câu</h1><p>Vui lòng tải lại trang.</p></main>
  </MemberShell>;
  const { user } = session;
  return <MemberShell user={user}>
    <SentenceBuilderPractice key={`${point}/${lesson}`} account={`${user.userId}:${user.createdAt}`} pointKey={point} lessonKey={lesson} />
  </MemberShell>;
}

export default function SentenceBuilderLessonPage(props: PageProps<"/grammar/go-cau/[point]/[lesson]">) {
  return <Suspense fallback={<p role="status">Đang mở bài gõ câu…</p>}><PracticeContent {...props} /></Suspense>;
}
