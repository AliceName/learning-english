/**
 * Plays pre-generated practice audio (DictationAudio, served by /api/dictation/audio/{id}) when it exists for the voice,
 * otherwise, or when it fails to load, the browser voice. Shared by dictation and the sentence builder.
 */
export type PracticeVoice = "us" | "gb";
export type PracticePlayer = { current: HTMLAudioElement | null };

const lang = { us: "en-US", gb: "en-GB" } as const;

export function stopPracticeAudio(player: PracticePlayer) {
  player.current?.pause();
  player.current = null;
  if (typeof window !== "undefined" && "speechSynthesis" in window) window.speechSynthesis.cancel();
}

export function playPracticeAudio({ id, text, voices, voice, rate, player, onError }: {
  id: string; text: string; voices: readonly string[]; voice: PracticeVoice; rate: number; player: PracticePlayer;
  onError: (message: string) => void;
}) {
  stopPracticeAudio(player);
  if (!voices.includes(voice)) { speakWithBrowser(text, voice, rate, onError); return; }
  const audio = new Audio(`/api/dictation/audio/${id}?voice=${voice}`);
  audio.playbackRate = rate;
  player.current = audio;
  let fellBack = false;
  const fallBack = () => { if (!fellBack && player.current === audio) { fellBack = true; speakWithBrowser(text, voice, rate, onError); } };
  audio.onerror = fallBack;
  audio.play().catch(error => { if (!(error instanceof DOMException && error.name === "AbortError")) fallBack(); });
}

export function speakWithBrowser(text: string, voice: PracticeVoice, rate: number, onError: (message: string) => void) {
  if (!("speechSynthesis" in window)) { onError("Trình duyệt chưa hỗ trợ đọc câu. Hãy dùng Chrome hoặc Edge."); return; }
  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = lang[voice];
  utterance.rate = Math.max(.5, Math.min(1.5, rate * .95));
  const match = window.speechSynthesis.getVoices().find(item => item.lang === lang[voice]);
  if (match) utterance.voice = match;
  utterance.onerror = event => { if (event.error !== "canceled" && event.error !== "interrupted") onError("Chưa phát được câu. Hãy thử lại."); };
  window.speechSynthesis.speak(utterance);
}
