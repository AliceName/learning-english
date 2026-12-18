"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { safeDictionaryUrl, type DictionaryPhonetic, type VocabularyResponse } from "@/lib/vocabulary";
import { stopDictionaryAudio, useBrowserSpeech } from "./dictionary-browser-speech";
import styles from "./dictionary.module.css";

const maxFileBytes = 5 * 1024 * 1024;
const maxMemoryBytes = 24 * 1024 * 1024;
const maxTracks = 16;

export type AudioAttribution = { provider: string; sourceUrl: string | null; fileUrl: string; author: string | null; licenseName: string | null; licenseUrl: string | null; locale: string | null };
export type PreparedAudioAsset = { status: "preparing" | "loaded" | "error"; url?: string; attribution?: AudioAttribution; error?: string; retryable?: boolean };
type Selection = { key: string; entry: number; phonetic: number };

export function dictionaryAudioKey(phonetic: DictionaryPhonetic) {
  const source = safeDictionaryUrl(phonetic.sourceUrl);
  if (source) {
    const uri = new URL(source);
    if (uri.hostname === "commons.wikimedia.org") {
      const id = uri.searchParams.get("curid");
      if (uri.pathname === "/w/index.php" && id && /^[1-9]\d*$/.test(id)) return `commons:page:${id}`;
      if (uri.pathname.toLowerCase().startsWith("/wiki/file:")) {
        try { return `commons:title:${decodeURIComponent(uri.pathname.slice(6)).replaceAll("_", " ").normalize()}`; } catch { /* Fall back to a valid audio URL. */ }
      }
    }
  }
  return safeDictionaryUrl(phonetic.audio);
}

async function problem(response: Response) {
  const body = await response.json().catch(() => null);
  return new Error(typeof body?.title === "string" ? body.title : "Chưa chuẩn bị được âm thanh. Vui lòng thử lại.");
}

export async function audioBlob(response: Response, expectedBytes: number, token: AbortSignal) {
  const reader = response.body?.getReader();
  if (!reader) throw new Error("Chưa đọc được bản thu.");
  const chunks: ArrayBuffer[] = []; let total = 0;
  try {
    while (true) {
      token.throwIfAborted();
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > maxFileBytes || total > expectedBytes) throw new Error("Bản thu vượt quá kích thước cho phép.");
      chunks.push(value.slice().buffer as ArrayBuffer);
    }
  } catch (error) { await reader.cancel().catch(() => {}); throw error; }
  finally { reader.releaseLock(); }
  if (total !== expectedBytes || total < 32) throw new Error("Bản thu chưa tải đủ. Vui lòng thử lại.");
  return new Blob(chunks, { type: response.headers.get("content-type")?.split(";")[0] });
}

export function usePreparedDictionaryAudio(result: VocabularyResponse, onUnauthorized: () => void) {
  const [assets, setAssets] = useState<Record<string, PreparedAudioAsset>>({});
  const retryRef = useRef<(key: string) => void>(() => {});

  useEffect(() => {
    if (result.direction && result.direction !== "en-en") return;
    const selections = new Map<string, Selection>();
    result.entries.forEach((entry, entryIndex) => entry.phonetics.forEach((phonetic, phoneticIndex) => {
      const key = dictionaryAudioKey(phonetic);
      if (key && !selections.has(key)) selections.set(key, { key, entry: entryIndex, phonetic: phoneticIndex });
    }));
    const controller = new AbortController();
    const retryTimes = new Map<string, number>();
    const urls = new Map<string, { url: string; size: number }>();
    const queue = [...selections.values()].slice(0, maxTracks);
    const queued = new Set(queue.map(selection => selection.key));
    let disposed = false, running = 0, bytesInMemory = 0;
    const release = (key: string) => {
      const file = urls.get(key);
      if (file) { URL.revokeObjectURL(file.url); bytesInMemory -= file.size; urls.delete(key); }
    };
    const prepare = async (selection: Selection) => {
      const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(165_000)]);
      const response = await fetch("/api/vocabulary/audio/prepare", { method: "POST", cache: "no-store", signal,
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({ word: result.word, entry: selection.entry, phonetic: selection.phonetic }) });
      signal.throwIfAborted();
      if (response.status === 401) onUnauthorized();
      const retryAfter = response.headers.get("retry-after");
      if (!response.ok && retryAfter && /^\d+$/.test(retryAfter)) {
        retryTimes.set(selection.key, Date.now() + Number(retryAfter) * 1000);
      }
      if (!response.ok) throw await problem(response);
      const ready = await response.json();
      signal.throwIfAborted();
      if (ready.status !== "ready" || typeof ready.playbackUrl !== "string" || !Number.isInteger(ready.sizeBytes) || ready.sizeBytes < 32 || ready.sizeBytes > maxFileBytes)
        throw new Error("Bản thu chưa sẵn sàng để tải.");
      const target = new URL(ready.playbackUrl, window.location.origin);
      if (target.origin !== window.location.origin || target.pathname !== "/api/vocabulary/audio") throw new Error("Đường dẫn phát âm chưa hợp lệ.");
      const file = await fetch(target, { cache: "no-store", signal });
      signal.throwIfAborted();
      if (file.status === 401) onUnauthorized();
      if (!file.ok) throw await problem(file);
      const type = file.headers.get("content-type")?.split(";")[0];
      if (!["audio/ogg", "audio/mpeg", "audio/wav"].includes(type ?? "") || type !== ready.contentType)
        throw new Error("Nguồn chưa trả tệp âm thanh hợp lệ.");
      const blob = await audioBlob(file, ready.sizeBytes, signal);
      if (disposed) return;
      if (bytesInMemory + blob.size > maxMemoryBytes) throw new Error("Đã đạt giới hạn bộ nhớ âm thanh của kết quả này.");
      release(selection.key);
      const url = URL.createObjectURL(blob); bytesInMemory += blob.size; urls.set(selection.key, { url, size: blob.size });
      setAssets(values => ({ ...values, [selection.key]: { status: "loaded", url, attribution: ready.attribution } }));
    };
    const pump = () => {
      while (!disposed && running < 2 && queue.length) {
        const selection = queue.shift()!; running++;
        void (async () => {
          try { await prepare(selection); }
          catch (error) {
            if (!disposed) setAssets(values => ({ ...values, [selection.key]: { status: "error", error: error instanceof Error && error.name === "Error" ? error.message : error instanceof Error && error.name === "TimeoutError" ? "Chuẩn bị âm thanh quá thời gian chờ. Hãy thử lại." : "Chưa tải được âm thanh. Vui lòng thử lại." } }));
          } finally { running--; queued.delete(selection.key); pump(); }
        })();
      }
    };
    retryRef.current = key => {
      const selection = selections.get(key);
      if (!selection || [...selections.keys()].indexOf(key) >= maxTracks || queued.has(key) || disposed ||
          (retryTimes.get(key) ?? 0) > Date.now()) return;
      release(key); setAssets(values => ({ ...values, [key]: { status: "preparing" } }));
      queued.add(key); queue.push(selection); pump();
    };
    // Let a Strict Mode setup/cleanup cycle finish before starting network work.
    queueMicrotask(pump);
    return () => {
      disposed = true; controller.abort(); retryRef.current = () => {};
      for (const file of urls.values()) URL.revokeObjectURL(file.url);
      urls.clear();
    };
  }, [result, onUnauthorized]);

  const retry = useCallback((key: string) => retryRef.current(key), []);
  const fail = useCallback((key: string) => setAssets(values => ({ ...values, [key]: { status: "error", error: "Trình duyệt chưa phát được bản thu này. Vui lòng thử lại." } })), []);
  const keys = [...new Set(result.entries.flatMap(entry => entry.phonetics.map(dictionaryAudioKey).filter((key): key is string => !!key)))];
  const get = (key: string): PreparedAudioAsset => keys.indexOf(key) >= maxTracks
    ? { status: "error", retryable: false, error: "Kết quả này có nhiều bản thu. Hãy tra cụ thể hơn để chuẩn bị âm thanh." }
    : assets[key] ?? { status: "preparing" };
  return { get, retry, fail };
}

export function PreparedDictionaryAudio({ asset, word, timeoutMs, fallback, label, onRetry, onFailure }: {
  asset: PreparedAudioAsset; word: string; timeoutMs: number; fallback: boolean;
  label: string; onRetry: () => void; onFailure: () => void;
}) {
  const audio = useRef<HTMLAudioElement>(null);
  const pending = useRef<number | null>(null);
  const [readyUrl, setReadyUrl] = useState<string>();
  const [waiting, setWaiting] = useState(false);
  const [playing, setPlaying] = useState(false);
  const speech = useBrowserSpeech(word, "en-US");

  function clearWait() {
    if (pending.current !== null) window.clearTimeout(pending.current);
    pending.current = null;
    setWaiting(false);
  }

  useEffect(() => {
    function stop() {
      clearWait();
      audio.current?.pause();
      setPlaying(false);
    }
    window.addEventListener("lewa:stop-dictionary-audio", stop);
    return () => { window.removeEventListener("lewa:stop-dictionary-audio", stop); stop(); };
  }, []);

  function speakInstead() {
    if (pending.current === null) return;
    clearWait();
    audio.current?.pause();
    if (fallback) speech.play();
  }

  // Preparation may finish after the user's click or after the deadline.
  useEffect(() => {
    if (asset.status === "error" && pending.current !== null) {
      const timer = window.setTimeout(speakInstead, 0);
      return () => window.clearTimeout(timer);
    }
  });

  function startRecording() {
    const node = audio.current;
    const attempt = pending.current;
    if (!node || attempt === null) return;
    if (node.currentTime > 0) node.currentTime = 0;
    void node.play().catch(() => {
      if (pending.current === attempt) { onFailure(); speakInstead(); }
    });
  }

  function toggle() {
    const wasActive = playing || waiting || speech.speaking;
    stopDictionaryAudio();
    if (wasActive) return;
    if (asset.status === "error" || speech.message) { speech.play(); return; }
    pending.current = window.setTimeout(speakInstead, timeoutMs);
    setWaiting(true);
    if ((audio.current?.readyState ?? 0) >= 3) startRecording();
  }

  const active = playing || waiting || speech.speaking;
  const title = speech.speaking ? "Dừng giọng trình duyệt" : waiting ? "Hủy chờ bản thu"
    : playing ? "Dừng " + label : asset.status === "error" || speech.message ? "Nghe bằng giọng trình duyệt"
    : asset.url && readyUrl === asset.url ? "Nghe " + label : "Đang chuẩn bị " + label + " · Nhấn để nghe";

  return <div className={styles.audioPlayer}>
    {asset.url && <audio ref={audio} src={asset.url} preload="auto" aria-hidden="true"
      onCanPlay={() => { setReadyUrl(asset.url); startRecording(); }} onPlaying={event => {
        if (pending.current === null) { if (!playing) event.currentTarget.pause(); return; }
        clearWait(); setPlaying(true);
      }}
      onEnded={() => setPlaying(false)} onPause={() => setPlaying(false)}
      onError={() => { onFailure(); if (playing && fallback) speech.play(); else speakInstead(); }} />}
    {(asset.status !== "error" || fallback) && <button type="button" aria-label={title} aria-pressed={active} onClick={toggle}>
      <span aria-hidden="true">{active ? "■" : "▶"}</span>{title}
    </button>}
    {asset.status === "error" && <div className={styles.audioError}>
      <p role="status">{asset.error}</p>
      {asset.retryable !== false && <button type="button" onClick={onRetry}>Thử lại âm thanh</button>}
    </div>}
    {speech.message && <p role="status">{speech.message}</p>}
  </div>;
}
