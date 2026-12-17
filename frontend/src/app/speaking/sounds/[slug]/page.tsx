import type { Metadata } from "next";
import { notFound, redirect } from "next/navigation";
import { Suspense } from "react";
import MemberShell from "@/components/navigation/member-shell";
import { findSound } from "@/lib/pronunciation-sounds";
import { getCurrentUser } from "@/lib/server-auth";
import SoundPractice from "../sound-practice";
import styles from "../sounds.module.css";

type Params = Promise<{ slug: string }>;

export async function generateMetadata({ params }: { params: Params }): Promise<Metadata> {
  const sound = findSound((await params).slug);
  return { title: sound ? `Âm /${sound.ipa}/ | LEWA` : "Phát âm | LEWA" };
}

async function Content({ params }: { params: Params }) {
  const { slug } = await params;
  const sound = findSound(slug);
  if (!sound) notFound();
  const session = await getCurrentUser();
  if (session.status === "anonymous") redirect(`/login?next=${encodeURIComponent(`/speaking/sounds/${slug}`)}`);
  if (session.status === "unavailable") return <MemberShell><main id="main-content"><h1>Chưa thể mở trang Phát âm</h1><p>Vui lòng tải lại trang.</p></main></MemberShell>;
  const { user } = session;
  return <MemberShell user={user} contentClassName={styles.workspaceContent}>
    <SoundPractice key={slug} slug={slug} account={`${user.userId}:${user.createdAt}`} />
  </MemberShell>;
}

export default function SoundPage({ params }: { params: Params }) {
  return <Suspense fallback={<p role="status">Đang mở bài phát âm…</p>}><Content params={params} /></Suspense>;
}
