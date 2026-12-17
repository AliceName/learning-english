import { Suspense } from "react";
import { cookies } from "next/headers";
import Image from "next/image";
import { redirect } from "next/navigation";
import MemberShell from "@/components/navigation/member-shell";
import { BookmarkProvider } from "@/components/bookmarks/bookmark-provider";
import Icon from "@/components/site-icon";
import { backendRequestSignal } from "@/lib/backend-request";
import type { Bookmark } from "@/lib/bookmarks";
import { backendUrl, getCurrentUser, SESSION_COOKIE } from "@/lib/server-auth";
import BookmarkList from "./bookmark-list";
import styles from "./bookmarks.module.css";

export const metadata = { title: "Dấu trang | LEWA" };

async function Content() {
  const session = await getCurrentUser();
  if (session.status === "anonymous") redirect("/login?next=%2Fbookmarks");
  let items: Bookmark[] | null = null;
  if (session.status === "authenticated") {
    const token = (await cookies()).get(SESSION_COOKIE)?.value;
    const response = await fetch(backendUrl("/api/v1/bookmarks"), {
      headers: { Authorization: "Bearer " + token }, cache: "no-store", signal: backendRequestSignal(),
    }).catch(() => null);
    if (response?.status === 401) redirect("/login?next=%2Fbookmarks");
    if (response?.ok) {
      const value: unknown = await response.json().catch(() => null);
      if (Array.isArray(value)) items = value;
    }
  }

  const user = session.status === "authenticated" ? session.user : undefined;
  const account = user && `${user.userId}:${user.createdAt}`;
  return <MemberShell user={user} contentClassName={styles.workspaceContent}>
    <main id="main-content" tabIndex={-1} className={styles.page}>
      <header className={styles.heading}>
        <svg className={styles.waves} viewBox="0 0 1100 180" preserveAspectRatio="none" aria-hidden="true">
          <path fill="#bddaff" opacity=".46" d="M0 180Q88 135 185 160C415 231 446 50 596 123S906 15 1100 64V180Z" />
          <path fill="#90c1ff" opacity=".32" d="M458 180C676 116 660 27 892 108S1048 129 1100 105V180Z" />
        </svg>
        <span className={styles.headingIcon}><Icon name="bookmark" /></span>
        <div><h1>Dấu trang</h1><p>Mở lại nội dung bạn đã đánh dấu để học tiếp.</p></div>
        <Image className={styles.art} src="/illustrations/bookmarks.webp" width={960} height={458} alt="" loading="eager" unoptimized />
      </header>
      {account
        ? <BookmarkProvider key={account} initialItems={items}><BookmarkList account={account} /></BookmarkProvider>
        : <BookmarkList />}
    </main>
  </MemberShell>;
}

export default function BookmarksPage() {
  return <Suspense fallback={<p className={styles.loading} role="status">Đang tải dấu trang…</p>}>
    <Content />
  </Suspense>;
}
