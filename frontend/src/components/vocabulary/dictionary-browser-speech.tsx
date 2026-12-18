"use client";

import { useEffect, useRef, useState } from "react";
import styles from "./dictionary.module.css";

export function stopDictionaryAudio() {
  window.dispatchEvent(new Event("lewa:stop-dictionary-audio"));
}

export function useBrowserSpeech(text: string, language: "en-US" | "vi-VN") {
  const utterance = useRef<SpeechSynthesisUtterance | null>(null);
  const [speaking, setSpeaking] = useState(false);
  const [message, setMessage] = useState("");

  useEffect(() => {
    function stop() {
      const active = utterance.current;
      if (!active) return;
      active.onend = null;
      active.onerror = null;
      utterance.current = null;
      window.speechSynthesis.cancel();
      setSpeaking(false);
    }
    window.addEventListener("lewa:stop-dictionary-audio", stop);
    return () => { window.removeEventListener("lewa:stop-dictionary-audio", stop); stop(); };
  }, []);

  function play() {
    const synthesis = window.speechSynthesis;
    if (!synthesis || typeof SpeechSynthesisUtterance !== "function") {
      setMessage("Trình duyệt chưa hỗ trợ giọng đọc.");
      return;
    }
    if (utterance.current) {
      synthesis.cancel();
      utterance.current = null;
      setSpeaking(false);
      return;
    }

    setMessage("");
    const voices = synthesis.getVoices();
    const voice = voices.find(item => item.lang === language) ??
      voices.find(item => item.lang.split("-")[0] === language.split("-")[0]);
    if (voices.length && !voice) {
      setMessage(language === "vi-VN" ? "Thiết bị chưa có giọng đọc tiếng Việt." : "Thiết bị chưa có giọng đọc tiếng Anh.");
      return;
    }
    stopDictionaryAudio();
    const next = new SpeechSynthesisUtterance(text);
    next.lang = language;
    next.voice = voice ?? null;
    next.rate = .9;
    function finish() {
      if (utterance.current !== next) return false;
      utterance.current = null;
      setSpeaking(false);
      return true;
    }
    next.onend = finish;
    next.onerror = event => {
      if (finish() && event.error !== "canceled" && event.error !== "interrupted")
        setMessage("Chưa phát được giọng đọc trên trình duyệt.");
    };
    utterance.current = next;
    setSpeaking(true);
    try { synthesis.speak(next); } catch { finish(); setMessage("Hãy nhấn lại để nghe bằng giọng trình duyệt."); }
  }

  return { play, message, speaking };
}

export default function DictionaryBrowserSpeech({ text, language, label }: {
  text: string;
  language: "en-US" | "vi-VN";
  label: string;
}) {
  const { play, message, speaking } = useBrowserSpeech(text, language);
  return <div className={styles.definitionAudio}>
    <button type="button" aria-pressed={speaking} onClick={play}>
      {speaking ? "Dừng giọng trình duyệt" : label}
    </button>
    {message && <p role="status">{message}</p>}
  </div>;
}
