"use client";

import Image from "next/image";
import { useEffect, useState } from "react";
import { avatarParts } from "@/lib/profile-avatar";

// The six original silhouette SVGs also change the figure's colour between
// files. Keep the exact figure and let the selected colour show through it.
function LegacyAvatar({ src, background, size, alt }: { src: string; background?: string; size: number; alt: string }) {
  const [foreground, setForeground] = useState<string>();
  useEffect(() => {
    const controller = new AbortController();
    void fetch(src, { signal: controller.signal, cache: "force-cache" })
      .then(response => response.ok ? response.text() : "")
      .then(svg => {
        if (!controller.signal.aborted && svg.startsWith("<svg ")) {
          const transparent = svg.replace(/(<rect\b[^>]*\bfill=")[^"]+"/, '$1none"');
          setForeground(`data:image/svg+xml,${encodeURIComponent(transparent)}`);
        }
      })
      .catch(() => { /* Keep displaying the original image. */ });
    return () => controller.abort();
  }, [src]);
  return <Image src={background && foreground ? foreground : src} width={size} height={size}
    style={{ backgroundColor: background }} alt={alt} unoptimized />;
}

export default function ProfileAvatar({ value, name, size, alt = "" }: {
  value?: string | null; name: string; size: number; alt?: string;
}) {
  const { src, character, hasOverride, palette } = avatarParts(value);
  if (character) return <Image src={src} width={size} height={size} alt={alt} unoptimized />;
  if (src) return <LegacyAvatar key={src} src={src} background={hasOverride ? palette.hex : undefined} size={size} alt={alt} />;
  const initials = name.trim().split(/\s+/).slice(-2).map(part => Array.from(part)[0]).join("").toUpperCase() || "?";
  return hasOverride
    ? <span style={{ display: "grid", placeItems: "center", width: "100%", height: "100%", borderRadius: "inherit", background: palette.hex, color: "#345ce6" }}>{initials}</span>
    : <span>{initials}</span>;
}
