// Where to land after signing in. Pages that send anonymous learners to /login?next=… are listed here;
// anything else (other hosts, "//", odd characters, unknown paths) falls back to the role's home page.
const memberPaths: RegExp[] = [
  /^\/(?:dashboard|bookmarks|dictation|flashcards|translation-practice|speaking|courses)$/u,
  /^\/grammar(?:\?focus=(?:sva|tense|form|number|article|prep))?$/u,
  /^\/grammar\/go-cau(?:\/[a-z0-9-]{1,40}\/[a-z0-9-]{1,40}|\?focus=(?:sva|tense|form|number|article|prep))?$/u,
  /^\/speaking\/sounds(?:\/[a-z0-9-]{1,40})?$/u,
  /^\/courses\/[1-9]\d{0,9}(?:\/lessons\/[1-9]\d{0,9}\/(?:listening|grammar|reading|writing))?$/u,
];
const adminPath = /^\/admin(?:\/[a-z0-9-]+){0,3}$/u;

/** Safe destination for the `next` query after login; never returns an arbitrary URL. */
export function loginDestination(next: unknown, role: unknown): string {
  const value = typeof next === "string" && next.length <= 200 ? next : "";
  // Course and lesson IDs above the SQL int range cannot exist; do not send the learner to a guaranteed 404.
  const idsFit = !value.startsWith("/courses/") || (value.match(/\d+/gu) ?? []).every(id => Number(id) <= 2147483647);
  if (idsFit && memberPaths.some(pattern => pattern.test(value))) return value;
  if (role === "admin") return adminPath.test(value) ? value : "/admin";
  return "/account";
}
