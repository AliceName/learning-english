import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import MemberShell from "@/components/navigation/member-shell";
import { grammarFocus } from "@/lib/grammar-library";
import { getCurrentUser } from "@/lib/server-auth";
import { getGrammarLibrary } from "@/lib/server-grammar";
import GrammarLibraryView from "./grammar-library-view";
import styles from "./grammar-library.module.css";

export const metadata: Metadata = { title: "Thư viện ngữ pháp | LEWA" };

async function LibraryContent({ searchParams }: PageProps<"/grammar">) {
  const focusParam = (await searchParams).focus;
  const focus = typeof focusParam === "string" && Object.hasOwn(grammarFocus, focusParam) ? focusParam : null;
  const next = "/login?next=" + encodeURIComponent(focus ? `/grammar?focus=${focus}` : "/grammar");
  const session = await getCurrentUser();
  if (session.status === "anonymous") redirect(next);
  const library = session.status === "authenticated" ? await getGrammarLibrary() : null;
  if (library?.status === "anonymous") redirect(next);
  if (session.status !== "authenticated" || library?.status !== "ok") return <MemberShell user={session.status === "authenticated" ? session.user : undefined}>
    <main id="main-content" tabIndex={-1}><h1>Chưa thể mở thư viện ngữ pháp</h1><p>Kiểm tra kết nối rồi tải lại trang.</p></main>
  </MemberShell>;
  return <MemberShell user={session.user} contentClassName={styles.workspaceContent}>
    <GrammarLibraryView key={focus ?? "all"} library={library.data} focus={focus} />
  </MemberShell>;
}

export default function GrammarLibraryPage(props: PageProps<"/grammar">) {
  return <Suspense fallback={<p role="status">Đang mở thư viện ngữ pháp…</p>}><LibraryContent {...props} /></Suspense>;
}
