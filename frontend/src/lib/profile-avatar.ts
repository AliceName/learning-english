export const avatarColors = [
  { value: "blue", label: "Xanh dương", hex: "#dce8ff" },
  { value: "purple", label: "Tím", hex: "#e9defa" },
  { value: "green", label: "Xanh lá", hex: "#dcf0dd" },
  { value: "orange", label: "Cam", hex: "#ffe8cd" },
  { value: "pink", label: "Hồng", hex: "#fbdde8" },
  { value: "teal", label: "Xanh ngọc", hex: "#d5efeb" },
] as const;
export const avatarCharacters = [
  { value: "cat", label: "Mèo" }, { value: "bear", label: "Gấu" }, { value: "fox", label: "Cáo" },
] as const;

type AvatarColor = (typeof avatarColors)[number]["value"];
type Mascot = (typeof avatarCharacters)[number]["value"];
const mascot = /^\/avatars\/mascot-(cat|bear|fox)-(blue|purple|green|orange|pink|teal)\.svg$/;
const legacy = /^\/avatars\/profile-(blue|purple|green|orange|pink|teal)\.svg$/;
const background = /#bg=(blue|purple|green|orange|pink|teal)$/;

// Mascots have matching assets. For initials and legacy icons a local fragment
// records a background independently of the original foreground.
export function isProfileAvatar(url: string | null | undefined): url is string {
  if (!url) return false;
  if (mascot.test(url) || legacy.test(url)) return true;
  const suffix = url.match(background);
  return !!suffix && (suffix.index === 0 || legacy.test(url.slice(0, suffix.index)));
}

export function avatarParts(url: string | null | undefined) {
  const value = isProfileAvatar(url) ? url : "";
  const [src, override] = value.split("#bg=");
  const match = src.match(mascot);
  const original = match?.[2] ?? src.match(legacy)?.[1] ?? "blue";
  const color = (override ?? original) as AvatarColor;
  const palette = avatarColors.find(item => item.value === color)!;
  return {
    src, character: match?.[1] as Mascot | undefined, original, color,
    palette, hasOverride: !!override,
  };
}

export const mascotAvatar = (character: Mascot, color: AvatarColor) => `/avatars/mascot-${character}-${color}.svg`;

export function withAvatarColor(url: string | null, color: AvatarColor) {
  const { character, src, original } = avatarParts(url);
  if (character) return mascotAvatar(character, color);
  if (color === original) return src || null;
  return `${src}#bg=${color}`;
}
